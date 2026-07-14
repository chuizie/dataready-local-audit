# DataReady Local Audit

[English](README.md) | [简体中文](README.zh-CN.md)

DataReady Local Audit is an offline data-readiness gate for tabular classification and
regression projects. It inspects local CSV and XLSX files, runs a versioned rule catalog, and
produces reviewable reports without modifying source data.

## What it does

- Supports single-dataset and train/test workflows.
- Covers schema, target quality, duplicates, missingness, semantic types, split integrity,
  leakage candidates, drift, reproducibility, and custom constraints.
- Runs 68 versioned P0 rules in `quick` or `standard` mode.
- Returns `PASS`, `CONDITIONAL_PASS`, or `FAIL` instead of an opaque quality score.
- Exports self-contained HTML, stable JSON, formula-safe XLSX, a text summary, a sanitized
  configuration snapshot, and a run manifest.
- Compares rescans with stable finding fingerprints: resolved, new, unchanged, changed, or
  suppressed.
- Provides both a Typer CLI and a six-step local Streamlit workspace.

## Supported inputs

| Area | Supported |
|---|---|
| Files | Local `.csv` and single-sheet `.xlsx` |
| Tasks | Classification and regression |
| Layout | Single dataset or train/test pair |
| Default limits | 50 MiB, 500,000 rows, 100 columns |
| Platforms | Python 3.11-3.13; developed against Python 3.12 |

Legacy Excel files, macros, encrypted workbooks, remote URLs, archives, databases, multi-table
joins, and unstructured media are outside the current scope.

## Install

Using the lockfile:

```bash
python -m pip install uv
uv sync --locked --all-extras
uv run dataready version
```

Using a standard virtual environment:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
```

## Quick start

```bash
dataready init --dir demo --mode single --task classification
# Update demo/dataready.yaml with the input path, target, and column roles.
dataready validate-config --config demo/dataready.yaml
dataready scan --config demo/dataready.yaml
```

Open `demo/output/<project_slug>/<run_id>/report.html` after the scan completes.

To run the included example:

```bash
dataready validate-config --config configs/example_single.yaml
dataready scan --config configs/example_single.yaml
```

## CLI

```text
dataready init             Create a project configuration
dataready inspect          Inspect structure and parsing without a readiness result
dataready validate-config  Validate configuration, paths, roles, and custom rules
dataready scan             Run a quick or standard audit
dataready rules list       List the versioned rule catalog
dataready rules show       Explain one rule
dataready rescan           Compare a new run with a baseline
dataready report render    Rebuild HTML from a validated report.json
dataready serve            Start the local Streamlit workspace
```

`scan --fail-on blocker|high|never` is suitable for CI pipelines. Use `--json` for stable
machine-readable output.

## Local workspace

```bash
dataready serve
```

The server binds to `127.0.0.1` by default. On Windows, `run_app.bat` starts the same workflow.
The interface covers input selection, project context, rule review, execution, results, report
download, and rescans.

## Configuration

See [configs/example_single.yaml](configs/example_single.yaml) and
[configs/example_train_test.yaml](configs/example_train_test.yaml). Relative input paths are
resolved from the configuration file directory.

Thresholds and resource limits are centralized. Rules can be disabled, assigned severity or
threshold overrides, or explicitly suppressed with a reason and optional expiry. The custom-rule
DSL supports:

- `required_column`
- `not_null`
- `unique`
- `numeric_range`
- `allowed_values`
- `regex`
- `datetime_range`

The DSL is declarative and does not execute user-provided code.

## Report package

Each successful scan creates a new immutable run directory:

```text
output/<project_slug>/<run_id>/
├── report.html
├── report.json
├── findings.xlsx
├── summary.txt
├── config.snapshot.yaml
├── manifest.json
├── logs/run.log
├── charts/
└── assets/
```

Reports store aggregate metrics, rule results, masked evidence, file hashes, and runtime metadata.
They do not contain source-file copies, full data rows, or absolute input paths.

## Security and privacy

- Scan and report generation do not require network access or telemetry.
- Input files are opened read-only and are never overwritten.
- XLSX preflight checks cover suspicious ZIP/XML structures, macros, encryption, and external
  links.
- HTML output is escaped; spreadsheet strings are neutralized against formula injection.
- Logs accept only a fixed set of metadata fields and never record cell values.
- Uploaded UI files are isolated in per-session temporary directories.

DataReady is a screening tool, not a sandbox or a substitute for domain review. Drift, outlier,
and leakage checks identify candidates that require interpretation. See [SECURITY.md](SECURITY.md)
and [PRIVACY.md](PRIVACY.md) before processing sensitive datasets.

## Development

```bash
python -m pytest -q
python -m pytest --cov=dataready --cov-report=term-missing
python -m ruff check .
python -m ruff format --check .
python -m mypy src/dataready
python -m scripts.verify_synthetic_fixtures
python -m scripts.verify_no_network
```

The deterministic F01-F20 acceptance catalog covers clean data, target failures, duplicates,
leakage, split overlap, drift, injection safety, corrupt XLSX handling, and resolved rescans.

## Documentation

- [User guide](docs/USER_GUIDE.md)
- [Rule catalog](docs/RULE_CATALOG.md)
- [Report schema](docs/REPORT_SCHEMA.md)
- [Security model](docs/SECURITY_MODEL.md)
- [Performance results](docs/PERFORMANCE_RESULTS.md)
- [Contributing](CONTRIBUTING.md)

## License

No open-source license is currently granted. See [LICENSE_DECISION.md](LICENSE_DECISION.md) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
