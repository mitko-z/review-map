# review-map
A tool that compares a git branch against a base branch (default: main) and produces one self-contained, interactive HTML report. The report lets a reviewer judge AI-generated changes at the architecture level instead of reading every line. Primary question it answers: "What did this branch change in the structure and risk profile of the code?"

review-map is deterministic static analysis: it reads committed content through `git ls-tree` / `git cat-file`, never checks out, writes to or locks the analyzed repository, and never runs tests or mutants.

## How it fits together

review-map lives **outside** the project it analyzes. You install it once, then point it at any git repository:

1. **Install** review-map once, into its own virtual environment (`.venv` inside the review-map folder).
2. **Prepare your project** (optional, recommended): commit your branch and produce a coverage report with *your project's* tools. See [Producing coverage](#producing-coverage-python).
3. **Run** `review-map` from inside your project's repository.
4. **Open** the HTML file it writes.

## Quick start

```powershell
# One time: install (in the folder where you cloned review-map)
cd C:\path\to\review-map
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .

# Every time: analyze your project (in a terminal where the .venv is activated)
cd C:\path\to\your-project
git switch my-feature-branch
review-map --base main --head HEAD --out review-map.html
Invoke-Item review-map.html
```

macOS/Linux: use `source .venv/bin/activate` instead of `Activate.ps1`, and `open` / `xdg-open` instead of `Invoke-Item`.

## Install

Requires Python ≥ 3.10 (`python --version`) and git (`git --version`) on `PATH`.

1. Open a terminal in the review-map folder (the one containing `pyproject.toml`):
   ```powershell
   cd C:\path\to\review-map
   ```
2. Create the virtual environment (once):
   ```powershell
   python -m venv .venv
   ```
3. Activate it. The prompt then starts with `(.venv)`:
   ```powershell
   .\.venv\Scripts\Activate.ps1          # PowerShell
   .venv\Scripts\activate.bat            # cmd.exe
   source .venv/bin/activate             # macOS / Linux
   ```
   If PowerShell says *running scripts is disabled on this system*, allow scripts for this window only and retry:
   `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`
4. Install review-map into it:
   ```powershell
   python -m pip install -e .
   ```
   Add `--index-url https://pypi.org/simple` if your default package index needs authentication. The `-e` (editable) install links to this folder, so do not move or delete it. Use `".[dev]"` instead of `.` only if you want to develop review-map itself (adds pytest and coverage).
5. Check it works:
   ```powershell
   review-map --version
   ```

### Making `review-map` runnable from your project

Installing creates `.venv\Scripts\review-map.exe`. The command is only found by name while that folder is on `PATH`, and activating the environment does exactly that, but **only for the current terminal window**. In a new window, pick one:

| Option | How |
|---|---|
| Activate the environment | `C:\path\to\review-map\.venv\Scripts\Activate.ps1`, then `review-map ...` works from any folder |
| Call the executable by its full path (no activation) | `C:\path\to\review-map\.venv\Scripts\review-map.exe --base main ...` |
| Add it to `PATH` for this window | `$env:Path = "C:\path\to\review-map\.venv\Scripts;$env:Path"` (to make it permanent, add that folder to your user `Path` in *Environment Variables*) |
| Install into your project's own environment | with your project's venv active: `python -m pip install C:\path\to\review-map`, so tests, coverage and review-map all use one environment |

## Run

### Before you run

- **Work from your project's repository**, not from the review-map folder: `cd C:\path\to\your-project` (any folder inside the repository works; or pass `--repo PATH` from anywhere).
- **Commit your changes.** review-map compares commits; uncommitted changes in the working tree are ignored.
- **Make sure the base branch exists.** `git branch -a` lists what you have. If your base is `master`, or only exists as `origin/main`, pass it with `--base`. Run `git fetch origin` first so it is up to date.
- **Do not use a shallow clone** (typical in CI). review-map needs the history to find the merge-base: `git fetch --unshallow`, or `fetch-depth: 0` in GitHub Actions.

### Run it

```powershell
cd C:\path\to\your-project
review-map --base main --head HEAD --out review-map.html
```

With coverage and a config file (both optional, see below):

```powershell
review-map --base main --head HEAD --config review-map.json --coverage head.xml --base-coverage base.xml
```

Open the result: `Invoke-Item review-map.html` (PowerShell), `start review-map.html` (cmd), or double-click it. It is a single self-contained file that makes no network requests, so you can attach it to a pull request or an email.

> By default the report is written into the current folder, which shows up as an untracked file in your project. Write it elsewhere (`--out $env:TEMP\review-map.html`) or add `review-map.html` to `.git\info\exclude`.

| Option | Meaning |
|---|---|
| `--repo PATH` | any path inside the repository to analyze (default: current directory) |
| `--base REF` / `--head REF` | compared revisions (branch, tag or commit); the report diffs the merge-base against head (default `main` / `HEAD`) |
| `--out FILE` | output HTML (default `review-map.html`) |
| `--coverage PATH...` | Cobertura XML coverage report(s) produced **for the head commit** |
| `--base-coverage PATH...` | Cobertura XML coverage report(s) produced for the merge-base commit (enables before/after CRAP) |
| `--mutation PATH...` / `--base-mutation PATH...` | optional [mutation-testing-elements](https://github.com/stryker-mutator/mutation-testing-elements) JSON report(s) for head / merge-base |
| `--config FILE` | configuration, see below (not picked up automatically) |
| `--version`, `--help` | version / all options |

Several files can follow one option (`--coverage unit.xml integration.xml`); their hits are merged.

Exit code 0 on success, 2 on a git, config, coverage or mutation report error (the message is printed to stderr). A short summary is printed to stdout, for example:

```
review-map: HEAD vs main (merge-base 3f9c2a41de)
  files         +1 ~3 -1, 0 renamed, 8 unchanged
  functions     +2 ~1 -1
  dependencies  +2 -1
  layering      2 introduced, 0 worsened, 2 pre-existing, 0 resolved
  CRAP > 30     1 function(s) in changed code; 1 function(s) got worse
  coverage      python: head 12 of 14 files in the report; merge-base 12 of 13 files in the report
  mutation      python: head no mutation data; merge-base no mutation data
wrote review-map.html
```

## Producing coverage (Python)

**What it is.** *Coverage* is the share of your code's lines that your tests execute. review-map uses it to compute CRAP, which flags functions that are both complex and poorly tested, so they are the riskiest to change.

review-map never runs your tests. You run them with a coverage tool, which writes a Cobertura XML file, and pass that file with `--coverage`. Without it, CRAP shows "no coverage data" and is never estimated.

The report must come from **the same commit** that review-map analyzes. A report from another commit marks files as stale.

### Steps (pytest + coverage.py)

1. Open a terminal in **your project** and activate **your project's** environment, the one you use to run its tests. Do not use review-map's `.venv` here; coverage has to import your code and its dependencies. If review-map's environment is active, run `deactivate` first.
2. Install coverage.py there if needed: `python -m pip install coverage`
3. Check out your branch with no uncommitted changes:
   ```powershell
   git switch my-feature-branch
   git status                      # should be clean
   ```
4. Run the tests under coverage and export XML. Replace `mypackage` with the folder or package that holds your source code (not the tests):
   ```powershell
   python -m coverage run --source=mypackage -m pytest
   python -m coverage xml -o head.xml
   ```
   `--source` matters. Without it, source files that no test imports are missing from the report, and review-map can't compute CRAP for them ("file not in coverage report"), even though they are the worst-covered. With it, they count as 0%.
   Other test runners work the same way, for example `python -m coverage run --source=mypackage -m unittest discover`. With pytest-cov: `python -m pytest --cov=mypackage --cov-report=xml:head.xml`.
5. Pass it to review-map (see [Run](#run)):
   ```powershell
   review-map --base main --head HEAD --coverage head.xml
   ```

### Before/after comparison (optional)

To see whether the branch made a function riskier, also produce coverage for the commit where your branch started (the merge-base):

```powershell
$base = git merge-base main HEAD          # bash: base=$(git merge-base main HEAD)
git switch --detach $base                 # temporarily go back to that commit
python -m pip install -r requirements.txt # only if dependencies differ between the commits
python -m coverage run --source=mypackage -m pytest
python -m coverage xml -o base.xml
git switch -                              # return to your branch

review-map --base main --head HEAD --coverage head.xml --base-coverage base.xml
```

Untracked files such as `head.xml` and `.coverage` stay in place when you switch commits. Don't commit them.

### Check that it worked

In the report, open **Metric availability per language** and look at `coverage (head)`. It should read something like `12 of 14 files in the report`. If it says `no coverage data for python files in the given report(s)`, the XML doesn't match the repository. Common causes are a report from another project, or tests run from another folder.

## Mutation data (optional)

**What it is.** Mutation testing makes small deliberate changes to your code (`>` becomes `>=`, `+` becomes `-`) and re-runs your tests for each change. Each change is a *mutant*.

- If a test fails, the mutant is *killed*. Your tests notice that kind of bug.
- If every test still passes, the mutant *survived*. That is a gap: the line may run, but nothing checks its result.

The *mutation score* is the share of mutants your tests detect. Coverage tells you a line ran. The mutation score tells you whether the tests would notice if it were wrong. It is slow because it runs your test suite once per mutant, which is why it is optional. Without it, every mutation metric says "no mutation data".

Score = (Killed + Timeout) / (Killed + Timeout + Survived + NoCoverage). Files whose recorded `source` differs from the analyzed commit are marked stale.

review-map reads the [mutation-testing-elements](https://github.com/stryker-mutator/mutation-testing-elements) JSON format (schema version 1 or 2). It does not run any mutation tool. Only Python is supported for now.

### Producing mutation data (Python)

No common Python mutation tool writes this format directly (mutmut does not). One route is [Cosmic Ray](https://cosmic-ray.readthedocs.io/) plus a community converter (`cosmic-ray-to-mutation-elements-adapter`). The converter is a third-party package that this project does not maintain.

The run takes about (duration of your test command) × (number of mutants), so start with one or two files, for example the ones your branch changed (`git diff --name-only main...HEAD`), and the tests that cover them.

1. Open a terminal in the **root of your project's repository** and activate **your project's** environment (the one you run its tests with, not review-map's `.venv`). Check out your branch with all changes **committed**: Cosmic Ray edits your source files while it runs and restores them afterwards, so a clean `git status` is your safety net.
2. Install the tools there:
   ```powershell
   python -m pip install cosmic-ray cosmic-ray-to-mutation-elements-adapter
   ```
3. Create `mutation.toml` in the repository root:
   ```toml
   [cosmic-ray]
   module-path = "src/mypackage/calc.py"          # file(s) or folder(s) to mutate; a list is allowed: ["a.py", "pkg/"]
   timeout = 30.0                                  # seconds per test run; use several times the normal duration of your test command
   excluded-modules = []
   test-command = "python -m pytest -x -q tests/test_calc.py"

   [cosmic-ray.distributor]
   name = "local"
   ```
   (`cosmic-ray new-config mutation.toml` asks for the same values interactively.)
   - **Run `test-command` by hand first**, from the repository root, and make sure it passes.
   - **Never write backslashes in `test-command`.** Cosmic Ray splits it like a Unix shell, which swallows them: `.\.env\python.exe` becomes `..envpython.exe`, which doesn't exist. Every mutant then fails without running a single test. Write `python -m pytest ...` (environment active), or use forward slashes: `./.env/python.exe -m pytest ...`.
   - `cosmic-ray baseline mutation.toml` does **not** catch this problem, because it prints "Baseline passed" even if the command can't start.
4. Generate the mutants, run them (slow) and convert the result:
   ```powershell
   cosmic-ray init mutation.toml mutation.sqlite
   cosmic-ray exec mutation.toml mutation.sqlite
   cr-report mutation.sqlite
   cr-to-stryker-report mutation.sqlite -f json -o mutation.json -w .
   ```
   Run the converter from the repository root with `-w .`, so the file names in `mutation.json` are relative to the repository.
5. **Check that the tests really ran** before you use the result. `cr-report` must not contain `INCOMPETENT`:
   ```powershell
   cr-report mutation.sqlite | Select-String INCOMPETENT      # bash: cr-report mutation.sqlite | grep INCOMPETENT
   ```
   It should print nothing. `INCOMPETENT` means the test command could not be started (see the warning in step 3). A line such as `surviving mutants: 0 (0.00%)` looks like success, but isn't if the jobs are `INCOMPETENT`. The converter prints a lot of `Looking for file: ...` / `Test outcome in row: ...` lines. That is normal. Its last line, `Wrote Stryker report with N mutants across M files`, is the one to read.
6. Pass the file to review-map. The mutation report must come from **the same commit** that review-map analyzes:
   ```powershell
   review-map --base main --head HEAD --coverage head.xml --mutation mutation.json
   ```
   For a before/after comparison, repeat steps 1-5 on the merge-base commit (see [Before/after comparison](#beforeafter-comparison-optional)) and pass the result with `--base-mutation`.
7. Check the report. In **Changed functions** there is now a *Mutation* column, and selecting a file or function shows `Mutation score 45% (21/47 detected)`. A low score means many mutants survived: the tests run that code but would not notice if it were wrong.
   - `mutation (head)` in **Metric availability per language** only says how many files were found in the report (for example `1 of 160 files in the report`). It does not prove that the mutants ran.
   - `no valid mutants in the report` next to a file means that every mutant ended in an error (`RuntimeError` in the JSON) instead of killed or survived. Go back to step 5.

Keep `mutation.toml`, `mutation.sqlite` and `mutation.json` out of your commits (for example in `.git/info/exclude`).

## Configuration (`review-map.json`)

**This section is optional.** review-map works without any configuration. A config file lets you tell review-map things it cannot know about your project on its own:

| Setting | What it is for | Without it |
|---|---|---|
| `layers`, `layerRule`, `allow` | Describe your intended architecture (which part of the code may depend on which), so review-map flags imports that break it | no such check; only [dependency cycles](#always-on-dependency-cycles-no-configuration-needed) are checked |
| `exclude` | Leave out files that are not worth reviewing, such as generated code | every supported file is analyzed |
| `crapThreshold` | The CRAP value above which a function in changed code is flagged red | 30 |

A good way to start: run review-map once without a config and look at the report. Add a config when you want it to enforce your architecture or to ignore noise.

Create the file anywhere (the project root is a good place) and pass it explicitly with `--config review-map.json`. It is not picked up automatically, and it is read from disk, so it does not have to be committed. All keys are optional. Unknown keys and invalid values are rejected with an error (exit code 2), so a typo never passes silently.

A complete example:

```json
{
  "crapThreshold": 30,
  "exclude": ["*_pb2.py", "*/migrations/*"],
  "layers": [
    {"name": "api", "paths": ["shop/api/*"]},
    {"name": "services", "paths": ["shop/services/*"]},
    {"name": "db", "paths": ["shop/db/*"]}
  ],
  "layerRule": "adjacent",
  "allow": [["api", "db"]]
}
```

### Layers: `layers`, `layerRule`, `allow`

A *layer* is a group of files that play the same architectural role, such as "api", "services" and "database". In a layered architecture, code may use code **below** it but never code **above** it:

```
api        (top)      may use services and db
services              may use db
db         (bottom)   must not use api or services
```

When lower-level code starts importing higher-level code (for example the database code imports the API code), a change in one place can ripple everywhere, and import cycles usually follow. Such an import is a one-line change that is easy to miss in a diff, which is why review-map checks for it.

- **`layers`**: the list of layers, ordered **top to bottom**. Each has a `name` (any label; it is shown in the report) and `paths` (patterns that select its files, see [Patterns](#patterns)).
  - A file belongs to the **first** layer whose pattern matches it.
  - Files that match no layer (tests, scripts, `main.py`) are not checked by this rule.
  - Imports between two files of the same layer are always allowed.
- **`layerRule`**: how strict the order is.
  - `"down"` (default): a layer may use **any** layer below it (api may use services and db).
  - `"adjacent"`: a layer may only use the layer **directly** below it (api may use services, but not db).
- **`allow`**: a list of exceptions, as `[from, to]` pairs of layer names that are permitted although the rule forbids them. In the example above, `["api", "db"]` lets api use db directly even with `"adjacent"`. Use it for known, accepted exceptions, not to silence new problems. Both names must be defined in `layers`.

In the report, a breach appears under **Layering violations**, for example `Layer 'db' depends on 'api' (allowed: only lower layers)`, together with the import lines that cause it. Each violation is compared with the merge-base: *introduced* or *worsened* by the branch, *pre-existing*, or *resolved* by the branch. This way, old problems do not hide what the branch did.

Without `layers`, this check does not run.

### Always on: dependency cycles (no configuration needed)

This check runs for every analysis, even without a config file. In each folder (or package), review-map looks at its *direct children*: its sub-folders and the files directly inside it. These children must not depend on each other in a loop, whether directly (a imports b and b imports a) or through others (a → b → c → a).

Example: at the merge-base `shop/api` uses `shop/services`, and `shop/services` uses `shop/db`. If the branch makes `shop/db` import `shop/api`, the loop is closed and the report shows *Dependency cycle between api, db, services in shop*.

You do not have to declare layers for this: the direction in which the children depended on each other at the merge-base is taken as the intended order, and a new import that goes against it and closes a loop is flagged. Cycles that already exist at the merge-base are shown as *pre-existing* (dimmed), unless the branch adds more imports to them (*worsened*).

### `exclude`

A list of [patterns](#patterns) for files to leave out of the analysis completely: they are not parsed, do not appear in the map, and count for no dependency or metric. Use it for generated or third-party code (`*_pb2.py`, `*/migrations/*`, `vendor/*`). A changed file that is excluded is listed under **Changed files not analyzed** as "excluded by config".

### `crapThreshold`

A function that the branch added or changed is flagged red when its [CRAP](#reading-the-report) value is above this number (default 30; lower is stricter). It only has an effect when you pass coverage. As a rough guide with the default: a function of complexity 6 that no test runs is already flagged, complexity 10 needs about 42% line coverage to stay below 30, and complexity 20 needs about 71%.

### Patterns

`paths` (in `layers`) and `exclude` use the same kind of pattern: a glob such as `shop/api/*` (Python's `fnmatch`).

- It is matched against the **whole file path relative to the root of the git repository**, always written with `/`, also on Windows: `shop/api/routes.py`. It is not relative to the folder you run review-map from or to `--repo`.
- `*` matches any characters, **including `/`**, so `shop/api/*` covers every file inside `shop/api` and all its subfolders. `?` matches one character and `[abc]` one of the listed characters. There is no need for `**`.
- Because the whole path must match, a pattern is anchored at the repository root: `shop/api/*` does **not** match `src/shop/api/routes.py`. If your code lives under `src/`, write `src/shop/api/*`, or `*/shop/api/*` to match at any depth.
- Matching is case-sensitive, also on Windows.

| Pattern | Matches | Does not match |
|---|---|---|
| `shop/api/*` | `shop/api/routes.py`, `shop/api/v2/deep.py` | `src/shop/api/routes.py` |
| `*/shop/api/*` | `src/shop/api/routes.py` | `shop/api/routes.py` |
| `*_pb2.py` | `x_pb2.py`, `protobuf/x_pb2.py` | `x_pb2.pyi` |
| `*/migrations/*` | `app/migrations/0001.py` | `migrations/0001.py` |

If an expected layering violation does not show up, the usual cause is a pattern that does not match. Select the file in the report: its path is shown in the details panel, and the pattern has to match that path exactly as written there.

## Reading the report

The report has two views, switchable at the top:

- **Map** (default): modules as boxes with dependency arrows. Click a module to open it, click a file to list its functions, click the header of an open box to close it, drag to pan, Ctrl + wheel to zoom. Arrows point from the importing to the imported code; click an arrow to list the imports behind it.
- **Tree**: language → module → file → function, with the same arrows.

Green = added, yellow = modified, red = problem, grey = unchanged (collapsed by default). Use the search box to find a module, file or function. Clicking a node shows its path and before/after metrics.

Below the map:

- **Layering violations**: dependency cycles and layer-rule breaks. Each is classified *introduced* or *worsened* by the branch, or *pre-existing* (hidden by default; tick "pre-existing problems" to show them dimmed).
- **Changed functions**: complexity, coverage and CRAP before → after.
- **Metric availability per language**: which metrics could be computed and why not. Check this first when something shows "no data".
- **Changed files not analyzed**: changed files without a language adapter (for example non-Python files).
- The footer lists the known limitations.

Metrics:

- *Complexity* is cyclomatic complexity (lizard): the number of independent paths through a function.
- *Coverage* is the share of the function's own executable lines that tests ran.
- *CRAP* = complexity² × (1 − coverage)³ + complexity. Values above `crapThreshold` are flagged red. A complex function with no tests scores very high; a well-tested one stays near its complexity.
- *Mutation score* (only with `--mutation`) is the share of mutants the tests detected. 100% means every deliberate bug was noticed; a function with high coverage but a low score is executed by tests that do not really check its result.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `'review-map' is not recognized` | The environment isn't active in this window. Activate it, call the full path to `review-map.exe`, or add `.venv\Scripts` to `PATH` (see [Install](#making-review-map-runnable-from-your-project)). |
| `running scripts is disabled on this system` (Activate.ps1) | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, or use `activate.bat` in cmd. |
| `error: cannot resolve 'main' to a commit` | No local `main`. Use `--base master` or `--base origin/main` (`git branch -a`). |
| `error: main and HEAD have no common ancestor` | Shallow clone or unrelated histories. `git fetch --unshallow` / full-depth checkout. |
| `error: ... not a git repository` | Run from inside your project, or pass `--repo PATH`. |
| `error: cannot read coverage report head.xml` | Wrong path. Paths are relative to the current folder. |
| Everything says "no coverage data" | `--coverage` was not passed. |
| "file not in coverage report" | The file was never imported by tests. Re-run coverage with `--source=<your package>`. |
| "coverage report does not match this revision" (stale) | The report was produced on a different commit. Re-run coverage on exactly the analyzed commit. |
| Changes I haven't committed don't show up | Expected. Only committed content is analyzed. |
| A Python file shows a parse error | It uses syntax newer than the Python running review-map. Use a newer Python for the review-map `.venv`. |
| `pip` fails to authenticate | Add `--index-url https://pypi.org/simple`. |
| Mutation: `no valid mutants in the report` | All mutants ended in an error, usually because the tests never started. Run `cr-report mutation.sqlite \| Select-String INCOMPETENT`; if it matches, remove the backslashes from `test-command` in `mutation.toml` and run `init` and `exec` again (see [Producing mutation data](#producing-mutation-data-python)). |
| Mutation: `file not in mutation report` | The file was not mutated. Add it to `module-path` in `mutation.toml`. |
| Mutation: file marked stale ("the source recorded in the report differs") | `mutation.json` was produced on a different commit than the one analyzed. Regenerate it on exactly that commit. |

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

`tests/fixtures/py_shop` is built into a real git repository during the tests: its `feature` branch adds an upward dependency that creates a cycle, plus a complex untested function. The fixture's own tests run under coverage.py on both branches.

Language support is provided by adapters (`review_map.adapters.base.LanguageAdapter`) registered under the `review_map.adapters` entry point group; the core does not change when a language is added. Python (stdlib `ast` + lizard) is built in.
