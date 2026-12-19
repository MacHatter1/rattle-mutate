"""Fresh source trees for the baseline, proof probes and individual edits."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from typing import Callable

from .diagnostics import Run, Target, clean
from .mutations import Mutation, location
from .source import InputError


PROBE_NAME = "rattle_mutate_probe"
PROBE = """
#[total]
pub fn rattle_mutate_probe() -> u8
    ensures { result ≡ 1 }
{
    0
}
"""
MAX_LOG = 256 * 1024
MAX_EXCERPT = 8000
INCONCLUSIVE = {"other_goal", "compile_error", "timeout", "inconclusive", "not_run"}


def source_path(root: Path, file: str) -> Path:
    path = Path(file)
    if (path.is_absolute() or ".." in path.parts or path.suffix != ".rt"
            or file != path.as_posix() or re.search(r"[\x00-\x1f\\]", file)):
        raise InputError(f"Use a normalized relative .rt path: {file!r}")
    current = root
    for name in path.parts:
        current /= name
        if current.is_symlink():
            raise InputError(f"Symlink in source path: {file}")
    if not current.is_file():
        raise InputError(f"Source file not found: {file}")
    return current


def read_sources(root: Path, files: list[str]) -> dict[str, str]:
    sources = {}
    for file in sorted(set(files)):
        raw = source_path(root, file).read_bytes()
        if b"\0" in raw or b"\r" in raw.replace(b"\r\n", b""):
            raise InputError(f"Expected UTF-8 text with LF or CRLF in {file}")
        sources[file] = raw.decode("utf-8")
    return sources


def _snapshot(root: Path, output: Path) -> None:
    if output.is_relative_to(root):
        raise InputError("Set TMPDIR outside the project before running the verifier")

    def skip(folder, names):
        ignored = set()
        for name in names:
            path = Path(folder) / name
            mode = path.lstat().st_mode
            if name in {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"}:
                ignored.add(name)
            elif stat.S_ISLNK(mode) and path.parent == root and name.startswith("bazel-"):
                ignored.add(name)
            elif not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                raise InputError(f"Unsupported link or special file: {path.relative_to(root)}")
        return ignored

    shutil.copytree(root, output, ignore=skip)


def _inputs(folder: Path) -> dict[Path, bytes]:
    """The verifier should read, never rewrite, the checked-in proof inputs."""
    return {
        p.relative_to(folder): sha256(p.read_bytes()).digest()
        for p in folder.rglob("*")
        if p.is_file() and (p.suffix in {".rt", ".rs", ".antt", ".bazel", ".bzl"}
                            or p.name in {"BUILD", ".bazelrc", "WORKSPACE"})
    }


def _stop(proc: subprocess.Popen):
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except ProcessLookupError:
        pass
    proc.wait()


def invoke(argv: list[str], folder: Path, timeout: float) -> Run:
    """Use a bounded excerpt of a disk-backed log. Never use a shell."""
    started = time.monotonic()
    timed_out, problem = False, ""
    with tempfile.TemporaryFile() as log:
        try:
            proc = subprocess.Popen(
                argv, cwd=folder, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
        except OSError as exc:
            return Run(None, "", 0, problem=f"Cannot start verifier ({exc.strerror}).")
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop(proc)
        except BaseException:
            _stop(proc)
            raise
        elapsed = int((time.monotonic() - started) * 1000)
        length = log.tell()
        log.seek(0)
        if length > MAX_LOG:
            problem = f"Verifier output exceeded {MAX_LOG} bytes."
            output = log.read(MAX_EXCERPT // 2) + b"\n...\n"
            log.seek(-MAX_EXCERPT // 2, os.SEEK_END)
            output += log.read()
        else:
            output = log.read()
    text = clean(output.decode("utf-8", errors="replace"))
    # The tool may render /private/tmp under macOS even when TMPDIR uses /tmp.
    for path in (folder.resolve(), folder):
        text = text.replace(str(path) + os.sep, "")
    text = text.replace(str(folder.parent), "<temporary>")
    return Run(proc.returncode, text, elapsed, timed_out=timed_out, problem=problem)


def _attempt(snapshot: Path, argv: list[str], timeout: float, inputs: dict,
             file: str | None = None, source: str = "", target: Target | None = None) -> dict:
    with tempfile.TemporaryDirectory(dir=snapshot.parent, prefix="check-") as temp:
        folder = Path(temp)
        shutil.copytree(snapshot, folder, dirs_exist_ok=True)
        expected = inputs.copy()
        if file is not None:
            data = source.encode("utf-8")
            source_path(folder, file).write_bytes(data)
            expected[Path(file)] = sha256(data).digest()
        run = invoke(argv, folder, timeout)
        for rel, expected_hash in expected.items():
            p = folder / rel
            if (not p.is_file() or p.is_symlink() or p.resolve() != p
                    or sha256(p.read_bytes()).digest() != expected_hash):
                run.problem = f"The verifier rewrote an input file ({rel})."
                break
        result = run.result(target)
        if len(run.output) > MAX_EXCERPT:
            result["output"] = run.output[:MAX_EXCERPT // 2] + "\n...\n" + run.output[-MAX_EXCERPT // 2:]
        return result


def execute(root: Path, report: dict, sources: dict[str, str], edits: list[Mutation],
            argv: list[str], timeout: float, progress: Callable[[str], None]) -> None:
    """Populate the report, stopping before edits unless every control worked."""
    with tempfile.TemporaryDirectory(prefix="rattle-mutate-") as temp:
        snapshot = Path(temp).resolve() / "source"
        _snapshot(root, snapshot)
        if read_sources(snapshot, list(sources)) != sources:
            raise InputError("Source changed during planning")
        inputs = _inputs(snapshot)
        # A private disk cache reuses Bazel actions without keeping servers alive.
        if report["driver"] == "bazel":
            argv = [x.replace("{scratch}", str(snapshot.parent)) for x in argv]
        progress("Checking the unmodified project")
        report["baseline"] = baseline = _attempt(snapshot, argv, timeout, inputs)
        if baseline["status"] != "passed":
            report["blocked"] = "Clean baseline failed. No mutations ran."
            return
        for file in sorted({edit.file for edit in edits}):
            progress(f"Checking the proof probe for {file}")
            source = sources[file]
            if PROBE_NAME in source:
                raise InputError(f"{file} already uses reserved probe name {PROBE_NAME}")
            candidate = source + PROBE
            start = location(candidate, len(source) + PROBE.index("pub fn"))[0]
            target = Target(file, PROBE_NAME, start, candidate.count("\n"), "returns")
            control = _attempt(snapshot, argv, timeout, inputs, file, candidate, target)
            report["probes"].append(dict(file=file, **control))
            if control["status"] != "rejected":
                report["blocked"] = f"The verifier did not reject the proof probe as expected in {file}."
                return
        for i, (edit, row) in enumerate(zip(edits, report["mutations"]), 1):
            progress(f"[{i}/{len(edits)}] {edit.id} {edit.function.name}")
            text = sources[edit.file]
            target = Target(edit.file, edit.function.name, location(text, edit.function.start)[0],
                            location(text, edit.function.closing)[0], edit.goal)
            result = _attempt(snapshot, argv, timeout, inputs, edit.file, edit.apply(text), target)
            row.update(result)


def summarize(report: dict) -> dict:
    counts = {"rejected": 0, "survived": 0, **dict.fromkeys(sorted(INCONCLUSIVE), 0)}
    for row in report["mutations"]:
        counts[row["status"]] += 1
    decided = counts["rejected"] + counts["survived"]
    return {
        **counts, "total": len(report["mutations"]), "decided": decided,
        "unresolved": len(report["mutations"]) - decided,
    }
