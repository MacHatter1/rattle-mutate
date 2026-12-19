"""Pair a real verifier report with an independent replay of our tiny audio demo.

This script is intentionally limited to the checked-in example. Each measured
byte comes from rustc running the same body with the Rattle header removed.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rattle_mutate.mutations import digest, generate
from rattle_mutate.report import render
from rattle_mutate.source import functions

FILE = "src/lib.rt"
EXAMPLE = ROOT / "examples" / "levels" / FILE
HASH = "8c0513054bbf9a4050257f96ffd41f1cf12a8fd0f824fa1537efd2d73d65f570"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def measure(report):
    text = EXAMPLE.read_bytes().decode("utf-8")
    check(digest(text) == HASH and report["sources"] == {FILE: HASH}, "Changed demo source")
    rows = report["mutations"]
    edits = list(generate({FILE: text}, [], [], "returns"))
    check([e.id for e in edits] == [r["id"] for r in rows], "Unexpected mutation selection")
    rust = ["#![allow(unused_comparisons)]", "fn main() {"]
    original = {fn.name: fn for fn in functions(text)}
    for i, (edit, row) in enumerate(zip(edits, rows)):
        description = edit.describe(text)
        check(all(row[k] == v for k, v in description.items()), "Changed mutation details")
        mutated = next(f for f in functions(edit.apply(text)) if f.name == edit.function.name)
        for fn, source in [(original[mutated.name], text), (mutated, edit.apply(text))]:
            signature = fn.header.splitlines()[0]
            rust.append("{")
            rust.append(signature + " " + source[fn.opening:fn.closing + 1])
            rust.append("for x in 0..=255u8 {")
            rust.append('print!("{} ", ' + fn.name + "(x) as u8);")
            rust.append("} println!(); }")
    rust.append("}")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "bodies.rs").write_text("\n".join(rust), encoding="utf-8")
        subprocess.run(["rustc", "--edition=2021", "-C", "overflow-checks=on",
                        "bodies.rs", "-o", "replay"], cwd=path, check=True)
        output = subprocess.check_output([path / "replay"], cwd=path, text=True)
        values = [list(map(int, line.split())) for line in output.splitlines()]
    check(len(values) == 2 * len(rows) and all(len(v) == 256 for v in values), "Incomplete replay")
    for row, before, after in zip(rows, values[::2], values[1::2]):
        reference = [int(x >= 16) if row["function"] == "gate" else min(x, 96) for x in range(256)]
        check(before == reference, "Baseline disagrees with the audio reference")
        changed = [i for i in range(256) if before[i] != after[i]]
        row["replay"] = {"before": before, "after": after, "differences": changed}
    report["replay"] = {"input": "volume", "range": [0, 255],
                        "method": "Body-only Rust replay, with overflow checks enabled."}
    return report


def build():
    raw = (ROOT / "examples" / "levels.json").read_text(encoding="utf-8")
    report = json.loads(raw)
    check(report["baseline"]["status"] == "passed" and len(report["probes"]) == 1
          and report["probes"][0]["status"] == "rejected", "Missing verified controls")
    check(all(m["status"] in {"survived", "rejected"} for m in report["mutations"]),
          "An unresolved result needs review")
    report["provenance"] = ("Recorded with a checksum-pinned Rattle toolchain and upstream at 3237c1496bb7. "
                            "A core-only driver ran contracts, theorem and typing in sequence on Linux x86-64. "
                            "The Rust replay is independent.")
    report = measure(report)
    for row in report["mutations"]:
        replay = row["replay"]
        should_pass = (max(replay["after"]) <= 96 if row["function"] == "ceiling"
                       else not replay["differences"])
        check(should_pass == (row["status"] == "survived"), "Verifier and replay disagree")
    return render(report)


if __name__ == "__main__":
    target = ROOT / "demo.html"
    data = build().encode("utf-8")
    if sys.argv[1:] == ["--check"]:
        check(data == target.read_bytes(), "demo.html is stale")
        print("Matched the saved report and all 2,816 paired volume inputs.")
    else:
        target.write_bytes(data)
        print("Created", target)
