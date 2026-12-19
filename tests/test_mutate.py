"""End-to-end subprocess checks use a fixture driver with recorded Rattle output."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from rattle_mutate.diagnostics import Run, Target, classify, clean
from rattle_mutate.mutations import generate, read_plan, scripted
from rattle_mutate.report import render
from rattle_mutate.source import functions, InputError

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/levels"
FILE = "src/lib.rt"
CODE = (DEMO / FILE).read_text(encoding="utf-8")
FIXTURES = ROOT / "tests/fixtures"


def fixture(name):
    return (FIXTURES / (name + ".log")).read_text(encoding="utf-8")


class PlannerTests(unittest.TestCase):
    def edits(self, text=CODE):
        return list(generate({FILE: text}, [], [], "returns"))

    def test_edits_are_one_splice(self):
        edits = self.edits()
        self.assertEqual(len(edits), 11)
        self.assertEqual(len({e.id for e in edits}), len(edits))
        self.assertEqual([e.id for e in edits], [e.id for e in self.edits()])
        for edit in edits:
            after = edit.apply(CODE)
            self.assertEqual([fn.header for fn in functions(after)], [fn.header for fn in functions(CODE)])
            self.assertEqual(after[:edit.start], CODE[:edit.start])
            self.assertEqual(after[edit.start + len(edit.new):], CODE[edit.start + len(edit.old):])

    def test_contracts_comments_macro_literals(self):
        text = r'''
        /* fn nope() { 2 } /* } */ */ // fn bogus() { 1 }
        macro_rules! ghost_api { () => { fn ignored() { 4 } } }
        fn sample(a: u8) -> u8
          requires* { a < 30 {- } {- inner -} -} }
          ensures named { -- anything } ignored
            result ≡ «a}» }
          always io { specs.fixed 7 }
          ghost bound: { ℕ }
          spec { λ run. quote "}" }
        {
            let txt = br##"} > 1 {"##;
            let c = b'}';
            assert!(3 > 1);
            prove! { a < 7 };
            let read = |n: u8| -> u8 requires { n < 12 } ensures { result ≡ n } { n };
            a + 2u8
        }
        '''
        self.assertEqual([(e.old, e.new) for e in self.edits(text)], [("+", "-"), ("2u8", "0u8")])

    def test_trait_and_nested_patterns(self):
        text = "trait A { fn f(x: u8) ensures { result ≡ 0 }; } impl B { fn g() -> u8 { 11 } }"
        self.assertEqual([e.function.name for e in self.edits(text)], ["g"])
        self.assertEqual(self.edits("fn outer() { fn inner() { 1 } }"), [])

    def test_literal_projection_and_lifetime(self):
        text = "fn f<'a>(p: &'a (u8,u8)) -> bool { p.0 != p.1 && false }"
        self.assertEqual([e.old for e in self.edits(text)], ["!=", "&&", "false"])

    def test_patch_uses_exact_line(self):
        patch = self.edits()[7].describe(CODE)
        self.assertEqual((patch["line"], patch["column"]), (14, 22))
        self.assertIn("@@ -12,5 +12,5 @@", patch["diff"])
        self.assertIn("+    if volume > 96 { 0 } else { volume }", patch["diff"])

    def test_manual(self):
        plan = read_plan(ROOT / "examples/edits.json")
        edits = list(scripted({FILE: CODE}, plan, "returns"))
        self.assertEqual([e.function.name for e in edits], ["ceiling", "limiter", "gate"])

    def test_reject_ineligible_plan(self):
        for old, new in [("96", "0"), ("result ≤ 96", "result ≤ 0"), ("olume","1"),
                         ("{ 96 }", "{ 0 } ensures { result ≡ 0 }"), ("{ 96 }", "/* */")]:
            row = {"file": FILE, "function": "ceiling", "from": old, "to": new}
            with self.subTest(old=old, new=new), self.assertRaises(InputError):
                list(scripted({FILE: CODE}, [row], "returns"))

    def test_malformed_fails_closed(self):
        for text in ["fn a(){/*", "fn a() ensures { 1", 'fn a(){r#"bad"}', "fn a(){]"]:
            with self.assertRaises(InputError):
                self.edits(text)


class DiagnosticTests(unittest.TestCase):
    def status(self, output, goal="returns", code=1, function="limiter", **options):
        target = Target(FILE, function, 11, 23, goal)
        return classify(Run(code, clean(output), 7, **options), target)[0]

    def test_expected_failure(self):
        self.assertEqual(self.status(fixture("limiter")), "rejected")
        self.assertEqual(self.status(fixture("gate"), function="gate"), "compile_error")

    def test_named_and_unexpected_goals(self):
        log = fixture("limiter").replace("goal returns,", "goal returns-clause-min,")
        self.assertEqual(self.status(log), "rejected")
        self.assertEqual(self.status(log, "returns-clause-max"), "other_goal")
        log = log.replace("goal returns-clause-min,", "goal overflow_add-result,")
        self.assertEqual(self.status(log), "other_goal")
        self.assertEqual(self.status(log, "any"), "rejected")

    def test_wrong_failure_is_never_credited(self):
        log = fixture("limiter")
        for output in [log.replace("limiter", "different"), log.replace(FILE, "other.rt"),
                       log.replace(":11:", ":2:"), log + "\nerror: failed", "goal returns",
                       log.replace("goal returns", "other returns"), "compiler bug: " + log,
                       "error: out of memory", "missing tool", log + "\nResourceLimit"]:
            with self.subTest(output=output[:60]):
                self.assertEqual(self.status(output), "inconclusive")

    def test_inconsistent_or_interrupted(self):
        self.assertEqual(self.status(fixture("limiter"), code=0), "inconclusive")
        self.assertEqual(self.status(fixture("limiter"), code=-9), "inconclusive")
        self.assertEqual(self.status(fixture("limiter"), code=137), "inconclusive")
        self.assertEqual(self.status("", timed_out=True), "timeout")
        self.assertEqual(self.status(fixture("baseline"), code=0), "survived")


# Exercises failure policy, not proof search. The shipped HTML uses a real verifier run.
DRIVER = """
import sys, time
from pathlib import Path
log, mode, fixtures = sys.argv[1:]
p=Path('src/lib.rt')
s=p.read_text()
with open(log,'a') as f: print(Path.cwd(),file=f)
assert not Path('stale').exists()
Path('stale').touch()
def emit(name):
    print((Path(fixtures)/(name+'.log')).read_text().replace('src/lib.rt',str(p.resolve())))
    sys.exit(1)
if mode=='sleep':time.sleep(6)
if mode=='always':sys.exit(0)
if mode=='broken':sys.exit(3)
if mode=='rewrite':Path('proofs/Lib.antt').write_text('')
if 'rattle_mutate_probe' in s:emit('probe')
if mode=='crash' and s.count('> 96')!=2:sys.exit(55)
if '{ 0 }' in s.split('fn limiter')[1]:emit('limiter')
print('success')
"""


class CommandTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.project = self.folder / "levels with spaces"
        shutil.copytree(DEMO, self.project)
        self.log = self.folder / "runs.txt"
        self.json = self.folder / "out.json"
        self.html = self.folder / "out.html"

    def cli(self, *args, mode=None, expected=0):
        cmd = [sys.executable, "-B", "-m", "rattle_mutate", self.project, "--quiet",
               "--json", self.json, "--html", self.html, *args]
        if mode:
            cmd.extend(["--", sys.executable, "-B", "-c", DRIVER, self.log, mode, FIXTURES])
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, expected, (p.stdout, p.stderr))
        self.assertEqual((self.project / FILE).read_text(encoding="utf-8"), CODE)
        return json.loads(self.json.read_text(encoding="utf-8")) if self.json.exists() else None

    def test_preview(self):
        r = self.cli("--list", "--function", "ceiling", "--operator", "literal")
        self.assertEqual(r["summary"]["not_run"], 2)
        self.assertFalse(self.log.exists())
        html = self.html.read_text(encoding="utf-8")
        self.assertEqual(html, render(r))
        self.assertFalse("{{" in html.split("<style>")[0])

    def test_separate_workspaces_and_policy(self):
        r = self.cli("--plan", ROOT / "examples/edits.json", "--fail-on-survivor", mode="ok", expected=1)
        self.assertEqual(r["summary"]["rejected"], 1)
        self.assertEqual(r["summary"]["survived"], 2)
        paths = self.log.read_text().splitlines()
        self.assertEqual(len(set(paths)), 5)
        self.assertFalse(any(Path(p).exists() for p in paths))
        self.assertFalse((self.project / "stale").exists())
        self.assertNotIn(paths[1], self.json.read_text())
        self.assertEqual(r["probes"][0]["goals"], ["returns"])

    def test_project_checks_before_mutation(self):
        for mode, count in [("broken", 1), ("always", 2), ("rewrite", 1)]:
            self.log.unlink(missing_ok=True)
            r = self.cli("--limit", "1", mode=mode, expected=2)
            self.assertEqual(r["summary"]["not_run"], 1)
            self.assertTrue(r["blocked"])
            self.assertEqual(len(self.log.read_text().splitlines()), count)

    def test_tool_error_is_incomplete(self):
        r = self.cli("--limit", "1", mode="crash", expected=2)
        self.assertEqual(r["summary"]["inconclusive"], 1)
        self.assertFalse(r["summary"]["decided"])

    def test_timeout(self):
        r = self.cli("--timeout", "0.15", mode="sleep", expected=2)
        self.assertEqual(r["baseline"]["status"], "timeout")
        self.assertEqual(r["summary"]["not_run"], 11)

    def test_unknown_id_and_missing_tool(self):
        self.cli("--list", "--only", "n/a", expected=2)
        r = self.cli("--", self.folder / "absent", expected=2)
        self.assertIn("Cannot start", r["baseline"]["problem"])

    def test_unsafe_paths_and_trial(self):
        self.cli("--source", "../x.rt", "--list", expected=2)
        self.cli("--list","--html", self.project / FILE, expected=2)
        self.cli("--", "fake","--trial", expected=2)
        if os.name == "posix":
            (self.project / "link").symlink_to(self.folder)
            self.cli(mode="ok", expected=2)
            self.assertFalse(self.log.exists())

    def test_embedded_source_is_data(self):
        r = self.cli("--list")
        bad = "</script><script>alert(7)</script>"
        r["mutations"][0]["before"] = bad
        html = render(r)
        self.assertNotIn(bad, html)
        payload = re.search(r'id="evidence">(.*?)</script>', html, re.S)[1]
        self.assertEqual(json.loads(payload), r)


if __name__ == "__main__":
    unittest.main()
