# Cypress CI Pipeline Integration

> A Python toolkit for integrating Cypress end-to-end tests into CI/CD pipelines with support for headless execution, Cypress Cloud recording, parallelized test runs, and automated result processing.

## Overview

### What is this?

This project provides a structured pipeline for running [Cypress](https://github.com/cypress-io/cypress) tests in continuous integration environments. It handles the full lifecycle from installing the Cypress binary, configuring the CI environment, executing tests in headless mode, recording results to Cypress Cloud, distributing tests across parallel containers, and processing results with CI-compatible exit codes and report formats.

### Why use this?

Running Cypress in CI involves more than just `npx cypress run`. You need to manage binary caching to avoid slow installs, configure environment variables correctly per CI provider, handle Xvfb on Linux, set up Cloud recording with proper authentication, coordinate parallel test distribution, and produce machine-readable reports for CI dashboards. This toolkit handles all of that in a single, configurable pipeline.

### When to use this?

Use this when you need to:
- Set up Cypress testing in a new CI pipeline
- Add Cypress Cloud recording and parallelization to an existing pipeline
- Generate CI-specific configuration files for different providers
- Understand how the Cypress CI integration works under the hood

**Example use cases:**
- Pull request validation with Cypress tests on every commit
- Nightly regression suites with parallel execution across multiple containers
- Release gates that block deployment on test failures
- Multi-browser CI matrices testing Chrome, Firefox, and Electron

---

## Quick Start

### Prerequisites

- Python 3.10+
- Node.js 18+ and npm
- Cypress installed in your project (`npm install cypress`)

### Installation

```bash
git clone https://github.com/leeroopedia/workflow-cypress-io-cypress-ci-pipeline-integration.git
cd workflow-cypress-io-cypress-ci-pipeline-integration
pip install -r requirements.txt
```

### Basic Usage

```bash
# Run the full CI pipeline against your project
python scripts/run_pipeline.py --project /path/to/your/cypress/project

# Record results to Cypress Cloud
python scripts/run_pipeline.py --project . --record --key $CYPRESS_RECORD_KEY

# Parallel execution across CI containers
python scripts/run_pipeline.py --project . --record --parallel --ci-build-id $BUILD_ID

# Generate JUnit XML for CI dashboard
python scripts/run_pipeline.py --project . --reporter junit --output-dir results/

# Check your CI environment is configured correctly
python scripts/check_environment.py --verbose
```

---

## Project Structure

```
workflow-cypress-io-cypress-ci-pipeline-integration/
├── README.md
├── requirements.txt
├── .gitignore
├── config/
│   └── pipeline_config.yaml        # Default pipeline configuration
├── src/
│   ├── __init__.py
│   ├── pipeline.py                  # Pipeline orchestrator (ties all stages together)
│   ├── install/
│   │   ├── __init__.py
│   │   ├── installer.py            # Binary installation and version resolution
│   │   └── cache.py                # Binary cache management for CI
│   ├── config/
│   │   ├── __init__.py
│   │   ├── environment.py          # CI provider detection and env var extraction
│   │   └── options.py              # Run option validation and CLI arg generation
│   ├── runner/
│   │   ├── __init__.py
│   │   └── executor.py             # Headless test execution and process spawning
│   ├── recording/
│   │   ├── __init__.py
│   │   └── cloud_recorder.py       # Cypress Cloud API client and telemetry
│   ├── parallel/
│   │   ├── __init__.py
│   │   └── coordinator.py          # Parallel spec distribution coordinator
│   ├── reporting/
│   │   ├── __init__.py
│   │   ├── reporter.py             # Result aggregation and exit code logic
│   │   └── formatters.py           # Output formatters (spec, JUnit XML, JSON)
│   └── utils/
│       ├── __init__.py
│       ├── logger.py               # Logging configuration
│       └── process.py              # Process spawning and binary detection
├── scripts/
│   ├── run_pipeline.py             # Main entry point with full CLI
│   ├── check_environment.py        # CI environment validation tool
│   └── generate_ci_config.py       # CI config file generator
├── ci_templates/
│   ├── github-actions.yml          # Ready-to-use GitHub Actions workflow
│   ├── circleci.yml                # Ready-to-use CircleCI config
│   └── gitlab-ci.yml               # Ready-to-use GitLab CI config
└── tests/
    ├── test_options.py             # RunOptions validation tests
    ├── test_environment.py         # CI detection tests
    └── test_cache.py               # Binary cache tests
```

**Why this structure?** The code is organized by pipeline stage, matching the six-step workflow: install, configure, execute, record, parallelize, and report. Each stage is a self-contained module with clear inputs and outputs. The `scripts/` directory provides CLI entry points, while `ci_templates/` gives users ready-to-copy configuration files for major CI providers.

---

## Configuration

### Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `CYPRESS_RECORD_KEY` | Cypress Cloud record key | For `--record` |
| `CYPRESS_CACHE_FOLDER` | Custom binary cache directory | No |
| `CYPRESS_INSTALL_BINARY` | Custom binary URL/path, or `0` to skip | No |
| `CI` | Set to `true` in CI environments | Auto-detected |

### CLI Parameters

| Parameter | Description | Default |
|-----------|-------------|---------|
| `--project` | Path to the Cypress project | `.` |
| `--browser` | Browser: electron, chrome, firefox, edge | `electron` |
| `--spec` | Glob pattern for spec files | All specs |
| `--record` | Record results to Cypress Cloud | Disabled |
| `--parallel` | Enable parallel execution | Disabled |
| `--group` | Group name for parallel runs | None |
| `--ci-build-id` | Unique build ID for parallel containers | Auto-detected |
| `--reporter` | Output format: spec, junit, json | `spec` |
| `--output-dir` | Directory for report files | None |
| `--auto-cancel-after-failures` | Cancel after N failures | Disabled |

### Configuration File

Edit `config/pipeline_config.yaml` to set defaults:

```yaml
browser: "chrome"
recording:
  enabled: true
parallel:
  enabled: true
  auto_cancel_after_failures: 10
reporting:
  format: "junit"
  output_dir: "results/"
```

---

## Detailed Usage

### Step-by-Step Guide

The pipeline executes six stages in order:

**1. Install Dependencies** - Resolves the Cypress version from `package.json`, checks the binary cache, and downloads if needed. Uses `CYPRESS_CACHE_FOLDER` for custom cache locations.

**2. Configure CI Environment** - Auto-detects the CI provider (GitHub Actions, CircleCI, GitLab CI, Jenkins, etc.) and extracts environment variables for Cloud recording and build identification.

**3. Execute Tests in Headless Mode** - Spawns `cypress run` with the configured browser and options. On Linux without a display server, automatically starts Xvfb. Filters noisy stderr from GTK/DBUS.

**4. Record to Cypress Cloud** - When `--record` is enabled, authenticates with project ID and record key, creates a run, and uploads results including screenshots and videos.

**5. Parallelize Across Containers** - When `--parallel` is enabled, each container requests the next spec from the Cloud API. The API uses historical timing data for optimal load balancing.

**6. Process Results and Exit** - Aggregates results across all specs, writes formatted reports (JUnit XML, JSON, or console), and exits with appropriate code (0=pass, 1=fail, 112=parallel network error).

### Generating CI Configuration

```bash
# GitHub Actions with 4 parallel containers
python scripts/generate_ci_config.py --provider github-actions --parallel 4 --output .github/workflows/cypress.yml

# CircleCI
python scripts/generate_ci_config.py --provider circleci --parallel 3 --output .circleci/config.yml

# GitLab CI
python scripts/generate_ci_config.py --provider gitlab-ci --parallel 4 --output .gitlab-ci.yml
```

Or copy the ready-made templates from `ci_templates/` directly into your project.

### Exit Codes

| Code | Meaning |
|------|---------|
| `0` | All tests passed |
| `1` | One or more tests failed |
| `2` | No specs found or executed |
| `3` | Configuration error |
| `112` | Network error in parallel mode (with `--posix-exit-codes`) |

---

## Development

### Running Tests

```bash
pytest tests/ -v
```

### Code Style

The project follows standard Python conventions:
- Type hints on all function signatures
- Docstrings with Args/Returns/Raises sections
- Logging at appropriate levels (INFO for progress, DEBUG for details)

---

## References

- [Cypress repository](https://github.com/cypress-io/cypress) - Source implementation this workflow is based on
- [Cypress CI Guide](https://docs.cypress.io/guides/continuous-integration/introduction) - Official CI documentation
- [Cypress Cloud](https://cloud.cypress.io) - Dashboard for recorded test runs
- [cypress-io/github-action](https://github.com/cypress-io/github-action) - Official GitHub Action

---

## License

MIT
