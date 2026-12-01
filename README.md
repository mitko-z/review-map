# review-map
A tool that compares a git branch against a base branch (default: main) and produces one self-contained, interactive HTML report. The report lets a reviewer judge AI-generated changes at the architecture level instead of reading every line. Primary question it answers: "What did this branch change in the structure and risk profile of the code?"

review-map is deterministic static analysis: it reads committed content through `git ls-tree` / `git cat-file`, never checks out, writes to or locks the analyzed repository, and never runs tests or mutants.

## Install

Requires Python ≥ 3.10 and git on `PATH`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"     # add --index-url https://pypi.org/simple if your default index needs auth
```

## Run

```powershell
review-map --base main --head HEAD --out review-map.html [--coverage PATH...] [--config review-map.json]
```

| Option | Meaning |
|---|---|
| `--repo PATH` | repository to analyze (default: current directory) |
| `--base REF` / `--head REF` | compared revisions; the report diffs the merge-base against head (default `main` / `HEAD`) |
| `--out FILE` | output HTML (default `review-map.html`) |
| `--coverage PATH...` | Cobertura XML report(s) produced **for the head commit** |
| `--base-coverage PATH...` | Cobertura XML report(s) produced for the merge-base commit (enables before/after CRAP) |
| `--mutation PATH...` / `--base-mutation PATH...` | optional [mutation-testing-elements](https://github.com/stryker-mutator/mutation-testing-elements) JSON report(s) |
| `--config FILE` | configuration, see below |

Exit code 0 on success, 2 on a git, config, coverage or mutation report error. A short summary is printed to stdout.

### Coverage for Python

review-map only reads coverage. Produce it yourself, on the commit you analyze:

```powershell
python -m coverage run -m pytest
python -m coverage xml -o head.xml
review-map --base main --head HEAD --coverage head.xml
```

Without coverage, CRAP is shown as unavailable ("no coverage data") and never estimated.
CRAP = complexity² × (1 − coverage)³ + complexity, using the function's own executable lines; values above `crapThreshold` are flagged red.

### Mutation data (optional)

Any tool that writes the mutation-testing-elements JSON (Stryker, Stryker.NET, Infection, ...) can be used. Score = (Killed + Timeout) / (Killed + Timeout + Survived + NoCoverage). Files whose recorded `source` differs from the analyzed commit are marked stale. Without reports, every metric says "no mutation data". mutmut (Python) does not export this format.

## Configuration (`review-map.json`)

```json
{
  "crapThreshold": 30,
  "exclude": ["generated/*", "*_pb2.py"],
  "layers": [
    {"name": "api", "paths": ["shop/api/*"]},
    {"name": "services", "paths": ["shop/services/*"]},
    {"name": "db", "paths": ["shop/db/*"]}
  ],
  "layerRule": "down",
  "allow": [["db", "api"]]
}
```

- `layers` are ordered top to bottom; `layerRule` `down` allows any lower layer, `adjacent` only the next one. `allow` lists extra permitted `[from, to]` pairs.
- Always on: within every module (folder/package), its direct children must not depend on each other cyclically; the acyclic order at the merge-base is the inferred layering, so an import that closes a cycle is flagged.
- Patterns use `fnmatch` (`*` also matches `/`).

## Reading the report

- Tree: language → module → file → function, with dependency arrows. Green = added, yellow = modified, red = problem, grey = unchanged (collapsed by default).
- Clicking a node shows its path and before/after metrics.
- Layering violations and CRAP problems are classified as *introduced* or *worsened* by the branch, or *pre-existing* (shown dimmed, toggleable).
- The availability panel states per language which metrics are available; the footer lists the known limitations.

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

`tests/fixtures/py_shop` is built into a real git repository during the tests: its `feature` branch adds an upward dependency that creates a cycle, plus a complex untested function. The fixture's own tests run under coverage.py on both branches.

Language support is provided by adapters (`review_map.adapters.base.LanguageAdapter`) registered under the `review_map.adapters` entry point group; the core does not change when a language is added. Python (stdlib `ast` + lizard) is built in.
