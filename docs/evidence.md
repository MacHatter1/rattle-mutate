# Evidence and limits

## Recorded run

[levels.json](../examples/levels.json) contains the result of a real CLI run against [the three functions](../examples/levels/src/lib.rt) on x86-64 Linux. The compiler came from the [community toolchain](https://github.com/rattle-tools/rattle-toolchain) release 0.1.0. It was prebuilt. The archive SHA-256 was `94dc2f19f27feeee0e90350d67dbfc0f532b18d9d28e5c50a3641145bb983963`. The upstream [Rattle source revision](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56) supplied the logic and core library.

An environment-specific driver for this small, core-only library called the real compiler's `contracts`, `theorem` and `typing` stages in order. Each successful stage had to emit a nonempty artifact. The driver used freshly prepared checked logic and core inputs. It stopped at the first rejected stage. No trial flag was used. The recorded run concerns this library's obligations only. It does not certify the toolchain, emitted machine code, CLI or web report. Timings reflect emulated Linux and concurrent work, so they cannot serve as a speed comparison.

A second campaign used the Rattle Bazel wrapper with target `//:levels` and a 4,500-second per-invocation timeout. Its baseline passed. The input source digest, all 11 patches and each classification matched the recorded run. Both paths rejected seven edits, accepted four and left zero unresolved. They share the same compiler.

The [README](../README.md) provides a portable Bazel invocation to repeat the experiment on a configured toolchain. Different wrapper output, times or source revisions may change the recorded diagnostics. [Recorded fixtures](../tests/fixtures) are from separate real controls with temporary source directory prefixes removed.

`scripts/build_demo.py` first checks the example source digest, all 11 edit IDs, their patches and the recorded control outcomes. It removes the contracts and compiles only the checked-in sample's original and edited function bodies with `rustc` and overflow checks enabled. It calls both versions on each possible byte and cross-checks the example's two mathematical contracts against the observations. The plot displays those measurements. It never compiles data supplied by the report. The CLI makes no attempt to execute arbitrary mutants or determine semantic equivalence.

| Mutation | Survived | Outputs changed in the replay |
| --- | --- | --- |
| `ceiling`, include the boundary | Yes | 0 of 256 |
| `ceiling`, compare against zero | Yes | 95 of 256 |
| `ceiling`, emit zero above the ceiling | Yes | 159 of 256 |
| `limiter`, include the boundary | Yes | 0 of 256 |

## Scope

The planner uses a lexical subset of Rattle. It finds named functions and methods and avoids their signatures. It skips literals containing text, macro bodies, attributes, AnTT clauses, `prove!` expressions and functions containing nested item declarations. Decimal integer mutations replace nonzero values by zero and zero by one. It does not expand macros, resolve types, infer preconditions or analyze every grammar extension. Some edits can be equivalent, inactive, ill-typed or absent from the active build. Review the `--list` preview and the resulting patch. A proof probe checks file reachability, not whether every individual body is covered by the proof target. Audit proof exclusions, conditional compilation, unproved dependencies and axioms separately.

The custom JSON plan is a list of objects with `file`, `function`, `from` and `to` strings. Optional `line` and `goal` choose an exact line and expected proof name. Use a unique run of complete tokens on a single line. Deletion is supported with an empty `to`. Headers and protected expressions must compare equal after the edit. For a shared proof suite with manually chosen cases, see also [Certus's project-specific mutations](https://github.com/relationalproof/certus/blob/main/tests/mutations.py).

A clean snapshot excludes `.git`, `.venv`, `node_modules`, `__pycache__`, `.pytest_cache` and root Bazel output links. Other links and special files are rejected. Keep the temporary directory outside the project, with room for a snapshot, a working copy and the build cache. External tools may maintain their own caches or write outside the project. On POSIX systems timeout handling terminates the verifier's process group. On other systems only the direct process is terminated.

The verifier must exit with code 1 and a single Rattle failure must identify the correct file, a line in the selected function, its name and a matching open goal. A module prefix is allowed. An unexpected goal alone is unresolved. Multiple diagnostics, unfamiliar compiler wording or more than 256 KiB of output are handled conservatively. Saved output excerpts are bounded. Source lines, headers and diagnostic output are included in the HTML and JSON, so keep private reports local. The self-contained HTML displays escaped text and can export JSON or a patch. It makes no network requests.

## Development checks

```sh
python3 -B -m unittest discover -s tests
python3 -B scripts/build_demo.py --check
npm install --ignore-scripts --no-save playwright@1.66.1 @axe-core/playwright@4.14.1
npx playwright install chromium webkit firefox
node tests/browser.cjs
BROWSER=webkit node tests/browser.cjs
BROWSER=firefox node tests/browser.cjs
```

The Python tests check the planner, exact goal classification and orchestration using subprocess fixtures. The second command replays the saved campaign with Rust. Run the actual trusted verification separately. CI deliberately limits pull requests to portable tests.
