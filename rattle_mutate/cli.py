"""Rattle Mutate's public command line."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

from . import __version__
from .mutations import GOAL, OPERATORS, digest, generate, read_plan, scripted
from .runner import execute, read_sources, summarize
from .source import InputError


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="rattle-mutate", allow_abbrev=False,
        description="Change one Rattle implementation at a time while keeping its contracts fixed.",
        epilog="Run only on trusted code. Instead of --target, pass a verifier argv after --. "
               "Each call runs in its own temporary project copy.",
    )
    p.add_argument("root", type=Path, help="trusted workspace root to copy")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--source", action="append", metavar="FILE",
                   help="relative .rt path (repeatable, default src/lib.rt)")
    p.add_argument("--function", action="append", default=[], metavar="NAME",
                   help="only edit a named function (repeatable)")
    p.add_argument("--operator", action="append", choices=OPERATORS, default=[],
                   help="only use these edits (repeatable)")
    p.add_argument("--plan", type=Path, help="read explicit one-line edits from this JSON file")
    p.add_argument("--goal", default="returns", help="expected goal name, returns (default) or any")
    p.add_argument("--only", action="append", metavar="ID", default=[], help="select IDs from --list")
    p.add_argument("--limit", type=int, metavar="N", help="run only the first N selected edits")
    p.add_argument("--list", action="store_true", help="preview edits without invoking any tool")
    p.add_argument("--target", help="Bazel target such as //:levels, built with proofs enabled")
    p.add_argument("--rattle", type=Path, help="local Rattle Bazel module, e.g. /src/rattle/rattle")
    p.add_argument("--bazel", default="bazel", help="path to Bazel or Bazelisk")
    p.add_argument("--timeout", type=float, default=600, metavar="SECONDS", help="per call (default 600)")
    p.add_argument("--json", help="JSON output path or - for stdout")
    p.add_argument("--html", type=Path, help="single-file offline HTML report")
    p.add_argument("--fail-on-survivor", action="store_true", help="exit 1 on a complete run with survivors")
    p.add_argument("--quiet", action="store_true", help="suppress live progress on stderr")
    return p


def _driver(args, custom: list[str]) -> tuple[str, list[str]]:
    if args.list:
        if custom or args.target or args.rattle:
            raise InputError("Use --list without a verifier")
        return "preview", []
    if custom:
        if args.target or args.rattle:
            raise InputError("Choose either --target or a verifier command after --")
        if any(arg in {"--trial", "--unproved", "--nobuild"} or arg.endswith(".dev")
               for arg in custom):
            raise InputError("A trial, unproved build or .dev run cannot give a verifier verdict")
        return "custom", custom
    if not args.target or not re.fullmatch(r"//[\w./-]*:[\w.+-]+", args.target):
        raise InputError("Use --list, --target //package:name, or -- followed by verifier arguments")
    if args.target.endswith(".dev"):
        raise InputError("Choose a proof-enabled build target")
    argv = [
        args.bazel, "--batch", "--output_base={scratch}/bazel", "build",
        "--disk_cache={scratch}/cache", "--color=no", "--curses=no",
    ]
    if args.rattle:
        module = args.rattle.resolve()
        if not (module / "MODULE.bazel").is_file():
            raise InputError("--rattle must name the directory with Rattle's MODULE.bazel")
        argv.append("--override_module=rattle=" + str(module))
    return "bazel", [*argv, args.target]


def _edits(args, root: Path):
    if not GOAL.fullmatch(args.goal):
        raise InputError("Use an exact goal name or any")
    if args.plan:
        if args.function or args.source or args.operator:
            raise InputError("The plan supplies the source, function and edits")
        plan = read_plan(args.plan)
        sources = read_sources(root, [row["file"] for row in plan])
        edits = list(scripted(sources, plan, args.goal))
    else:
        sources = read_sources(root, args.source or ["src/lib.rt"])
        edits = list(generate(sources, args.function, list(dict.fromkeys(args.operator)), args.goal))
    if not edits:
        raise InputError("No supported edits found for this selection")
    ids = {edit.id for edit in edits}
    if len(ids) < len(edits):
        raise InputError("Duplicate mutation ID")
    if missing := set(args.only) - ids:
        raise InputError("Unknown mutation IDs: " + ", ".join(sorted(missing)))
    available = len(edits)
    if args.only:
        edits = [edit for edit in edits if edit.id in args.only]
    if args.limit is not None:
        if args.limit <= 0:
            raise InputError("--limit must be positive")
        edits = edits[:args.limit]
    return sources, edits, available


def _outputs(args) -> None:
    paths = [p for p in (Path(args.json) if args.json and args.json != "-" else None, args.html) if p]
    if len({p.resolve() for p in paths}) != len(paths):
        raise InputError("Choose different paths for the HTML and JSON reports")
    for p in paths:
        if (p.is_symlink() or (p.exists() and not p.is_file()) or p.suffix in {".rt", ".antt", ".bazel", ".bzl", ".rs"}
                or p.name in {"BUILD", ".bazelrc", "WORKSPACE", "-"}
                or (args.plan and p.resolve() == args.plan.resolve())):
            raise InputError(f"Unsafe report destination: {p}")
        if not p.parent.is_dir():
            raise InputError(f"Missing output directory: {p.parent}")


def _write(path: Path, content: str):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = Path(temp.name)
        try:
            temp.write(content.encode("utf-8"))
            temp.close()
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


def _show(report: dict):
    print("Kingsnake", "·", report["project"], "·", report["driver"])
    for entry in report["mutations"]:
        old, new = entry["old"], entry["new"] or "∅"
        print(f"{entry['id']}  {entry['status']:14}  {entry['function']}  "
              f"{entry['file']}:{entry['line']}:{entry['column']}  {old} → {new}")
    if report["driver"] == "preview":
        print(f"{len(report['mutations'])} edits planned. No verifier ran.")
        return
    counts = report["summary"]
    print(f"{counts['rejected']} rejected · {counts['survived']} survived · "
          f"{counts['unresolved']} unresolved")
    if report["blocked"]:
        detail = (report["probes"] or [report["baseline"]])[-1]
        print(report["blocked"], detail["reason"], file=sys.stderr)
        if detail["output"]:
            print(detail["output"][-1800:], file=sys.stderr)


def main(argv: list[str] | None = None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cut = argv.index("--") if "--" in argv else len(argv)
    args = parser().parse_args(argv[:cut])
    try:
        root = args.root.resolve()
        if not root.is_dir():
            raise InputError("Expected a project directory")
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise InputError("--timeout must be a finite positive number")
        if cut + 1 == len(argv):
            raise InputError("Missing verifier command after --")
        driver, cmd = _driver(args, argv[cut + 1:])
        _outputs(args)
        sources, edits, available = _edits(args, root)
        report = {
            "schema_version": 1, "version": __version__, "project": root.name,
            "driver": driver, "target": args.target, "timeout_seconds": args.timeout,
            "sources": {name: digest(text) for name, text in sources.items()},
            "available": available, "blocked": None, "baseline": None, "probes": [],
            "mutations": [
                dict(**edit.describe(sources[edit.file]), status="not_run", reason="No attempt.",
                     code=None, elapsed_ms=None, timed_out=False, problem="", output="", goals=[])
                for edit in edits
            ],
        }

        def progress(message: str):
            if not args.quiet:
                print(message, file=sys.stderr, flush=True)

        if not args.list:
            execute(root, report, sources, edits, cmd, args.timeout, progress)
        report["summary"] = summarize(report)
        if args.html:
            from .report import render
            _write(args.html, render(report))
        if args.json:
            content = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            if args.json == "-":
                sys.stdout.buffer.write(content.encode("utf-8"))
            else:
                _write(Path(args.json), content)
        if args.json != "-":
            _show(report)
        if not args.list and (report["blocked"] or report["summary"]["unresolved"]):
            return 2
        return int(bool(args.fail_on_survivor and report["summary"]["survived"]))
    except (InputError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"rattle-mutate: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted. Temporary project copies removed.", file=sys.stderr)
        return 130
