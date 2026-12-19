# <img src="docs/icon.svg" width="42" alt=""> Kingsnake · Rattle Mutate

**Would the same contract accept a broken implementation?**

Kingsnake changes one piece of a [Rattle](https://github.com/anthropics/rattle) function in a temporary copy, checks it against the original contract and saves the exact patch and verifier output. Compare a rejected edit with one that slips through.

**[Explore 11 real mutations ↗](https://machatter1.github.io/rattle-mutate/demo.html)** &nbsp;·&nbsp; [Run your own check](#verify-a-trusted-project) &nbsp;·&nbsp; [Evidence](docs/evidence.md)

[![The same volume-limiter edit gets through a weak contract and fails a stronger one](docs/demo.gif)](https://machatter1.github.io/rattle-mutate/demo.html)

## Try the audio demo

[Download the interactive report](demo.html?raw=1) and open it locally. The report is a single HTML file. No compiler, server or network connection is needed to explore it.

Two volume limiters have identical code. One guarantees only that the output stays below a ceiling. The other specifies the exact output. Change the loud branch from `96` to `0`.

- [Edit 04](https://machatter1.github.io/rattle-mutate/demo.html#56cca49b5fd5) survives the ceiling contract. At volume **97**, the new output is **0**. The original is **96**. Drag the slider to inspect all 256 inputs.
- [Edit 08](https://machatter1.github.io/rattle-mutate/demo.html#4d698bd4276d) fails the exact contract. Expand **Verifier output** to see the actual `returns` obligation.
- [Edit 02](https://machatter1.github.io/rattle-mutate/demo.html#ce1f8ac58ae8) changes `>` to `>=`. All 256 outputs still match.

Rattle rejected **7 of 11** edits on the [recorded run](examples/levels.json). Four survived. In an independent replay, two survivors changed outputs and two matched on every input. The replay uses Rust on the same bodies with the Rattle headers removed. It is specific to this example. [How the evidence was collected](docs/evidence.md).

## Plan edits in seconds

Use Python 3.10 or newer from this directory. The CLI has no third-party runtime dependencies.

```sh
python3 -m rattle_mutate examples/levels --list
python3 -m rattle_mutate examples/levels --list --plan examples/edits.json --html preview.html
```

Install the `rattle-mutate` command in a virtual environment with `python3 -m pip install .`, or use `python3 -m rattle_mutate` throughout.

## Verify a trusted project

The upstream compiler is a research preview. Use trusted, reviewed projects, tools and caches in an isolated environment. A temporary copy protects against accidental source edits. It is **not a security sandbox**. Project build scripts and custom commands inherit your environment. Review the source excerpts and logs before sharing reports.

For the example, use x86-64 Linux with Bazel 9.3.1 and a [bootstrapped Rattle checkout](https://github.com/anthropics/rattle/blob/main/rattle/README.md). Set `RATTLE_HOME` to the checkout root, which contains `rattle/MODULE.bazel`.

```sh
python3 -m rattle_mutate examples/levels \
  --target //:levels --rattle "$RATTLE_HOME/rattle" \
  --timeout 1800 --json results.json --html report.html
```

The first build can be expensive. Try `--only 56cca49b5fd5` for one mutation. `--rattle` is optional when Bazel already resolves the module. Use absolute paths for external dependencies that would otherwise move relative to the copied project. The built-in driver uses batch builds and a private action cache during a run.

For a project with an existing proof wrapper, pass a command and its arguments after `--`.

```sh
rattle-mutate /path/to/project --source pkg/src/lib.rt --function limit \
  --operator boundary --fail-on-survivor --html review.html \
  -- ./verify-trusted-project //pkg:lib
```

The command runs from each copy, without a shell. It must verify that copy, return zero on acceptance and emit Rattle's source diagnostics with exit code 1 on refusal. Use a proof-enabled build. A `.dev` run or trial is insufficient.

### What each run checks

1. Verify the untouched snapshot. Stop on failure.
2. In a separate copy of each selected file, append a deliberately impossible function. Require a rejection of **its own return goal** at the expected source location. A verifier that always succeeds fails this control.
3. Start every edit from the original snapshot, preserving existing clauses, proof files and build settings. Compare the reported file, function, location and goal. Discard the temporary tree after each call.
4. Review accepted patches first. An unchanged output, an unobserved difference or an incomplete contract can all explain survival.

| Result | Interpretation |
| --- | --- |
| `rejected` | The edited function failed the requested proof obligation. An open goal does not establish that the property is false. |
| `survived` | The verifier accepted this edit under the current assumptions. |
| `other_goal` | A different obligation remained open. |
| `compile_error` | A recognized source diagnostic prevented compilation. |
| `timeout` | A single command exceeded its time budget. |
| `inconclusive` | Missing tools, crashes, unknown, conflicting or unrelated diagnostics, or a rewritten proof input. |
| `not_run` | Preview or blocked by a failed control. |

Only `rejected` and `survived` count as decided. Exit **0** for a complete report or preview, **1** for survivors with `--fail-on-survivor` on a complete run, **2** for invalid input, failed controls or any unresolved edit, **130** for interruption.

### Select a campaign

- `--source` selects a relative `.rt` file. Repeat for more. The default is `src/lib.rt`.
- `--function NAME` and `--operator comparison|boundary|literal|arithmetic|logic` are repeatable filters.
- `--goal returns` accepts return goals including named return clauses. Use an exact obligation such as `overflow_add-result` or `any` for any named goal at the target.
- `--plan FILE` loads an [explicit JSON list](examples/edits.json). Each edit must match exactly one code location. Add a 1-based `line` to resolve ambiguity and a `goal` to override the default.
- `--limit N` caps the selected edits. `--only ID` replays a specific ID from `--list`. `--json -` writes structured results to stdout.
- `--timeout SECONDS` applies independently to every command, defaulting to 600. Reports atomically replace the named output files.

See [scope, limitations and test commands](docs/evidence.md). This independent project uses the MIT license.

---

[Three-step tour](https://machatter1.github.io/rattle-arcade/guide/#mutate/1) · [Rattle Field Guide](https://machatter1.github.io/rattle-arcade/guide/) · [Related project · Sidewinder (Rattle Debug)](https://github.com/MacHatter1/rattle-debug)
