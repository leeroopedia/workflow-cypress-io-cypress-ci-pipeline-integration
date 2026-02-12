#!/usr/bin/env python3
"""
Cypress CI Pipeline - Main Entry Point

Execute the complete Cypress CI pipeline workflow: install dependencies,
configure the environment, run tests in headless mode, record to Cloud,
parallelize across containers, and process results with appropriate exit codes.

Usage:
    # Basic run (defaults to spec reporter, electron browser)
    python scripts/run_pipeline.py --project /path/to/project

    # Record to Cypress Cloud
    python scripts/run_pipeline.py --project . --record --key $CYPRESS_RECORD_KEY

    # Parallel execution across CI containers
    python scripts/run_pipeline.py --project . --record --parallel --ci-build-id $BUILD_ID

    # With JUnit output for CI dashboard
    python scripts/run_pipeline.py --project . --reporter junit --output-dir results/

    # Run specific specs with Chrome
    python scripts/run_pipeline.py --project . --browser chrome --spec "cypress/e2e/login.cy.ts"

    # Full CI example
    python scripts/run_pipeline.py \\
        --project . \\
        --browser chrome \\
        --record \\
        --parallel \\
        --group "e2e-chrome" \\
        --tag "nightly" \\
        --reporter junit \\
        --output-dir test-results/ \\
        --auto-cancel-after-failures 5
"""

import argparse
import logging
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config.options import RunOptions
from src.install.installer import InstallOptions
from src.pipeline import CIPipeline, PipelineConfig
from src.recording.cloud_recorder import CloudConfig
from src.utils.logger import setup_logging


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Cypress CI Pipeline Integration",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    # Project settings
    parser.add_argument(
        "--project", "-p",
        default=".",
        help="Path to the Cypress project directory (default: current directory)",
    )

    # Browser settings
    parser.add_argument(
        "--browser", "-b",
        default="electron",
        help="Browser to use: electron, chrome, firefox, edge (default: electron)",
    )

    # Spec filtering
    parser.add_argument(
        "--spec", "-s",
        default=None,
        help="Glob pattern for spec files to run (e.g., 'cypress/e2e/**/*.cy.ts')",
    )

    # Configuration
    parser.add_argument(
        "--config",
        default=None,
        help="Inline config overrides (key=value,key2=value2)",
    )
    parser.add_argument(
        "--config-file",
        default=None,
        help="Path to a custom Cypress config file",
    )
    parser.add_argument(
        "--env",
        default=None,
        help="Inline environment variable overrides (key=value,key2=value2)",
    )

    # Recording
    parser.add_argument(
        "--record",
        action="store_true",
        help="Record results to Cypress Cloud",
    )
    parser.add_argument(
        "--key", "-k",
        default=None,
        help="Cypress Cloud record key (or set CYPRESS_RECORD_KEY env var)",
    )
    parser.add_argument(
        "--project-id",
        default=None,
        help="Cypress Cloud project ID",
    )

    # Parallelization
    parser.add_argument(
        "--parallel",
        action="store_true",
        help="Enable parallel test execution via Cypress Cloud",
    )
    parser.add_argument(
        "--group",
        default=None,
        help="Group name for organizing parallel runs",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="Comma-separated tags for the run",
    )
    parser.add_argument(
        "--ci-build-id",
        default=None,
        help="Unique CI build identifier (required for --parallel)",
    )

    # Reporting
    parser.add_argument(
        "--reporter",
        default="spec",
        choices=["spec", "junit", "json"],
        help="Reporter format (default: spec)",
    )
    parser.add_argument(
        "--reporter-options",
        default=None,
        help="Options to pass to the reporter (key=value format)",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Directory for report output files",
    )

    # Execution options
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Run in headed mode (visible browser window)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress Cypress output",
    )
    parser.add_argument(
        "--auto-cancel-after-failures",
        type=int,
        default=None,
        help="Cancel run after N consecutive failures",
    )

    # Installation
    parser.add_argument(
        "--cypress-version",
        default=None,
        help="Specific Cypress version to install",
    )
    parser.add_argument(
        "--force-install",
        action="store_true",
        help="Force reinstall of Cypress binary",
    )
    parser.add_argument(
        "--skip-install",
        action="store_true",
        help="Skip Cypress installation step",
    )

    # Pipeline options
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )
    parser.add_argument(
        "--log-file",
        default=None,
        help="Path to write log output to a file",
    )
    parser.add_argument(
        "--posix-exit-codes",
        action="store_true",
        help="Use POSIX-compatible exit codes (112 for parallel network errors)",
    )

    return parser.parse_args()


def main() -> int:
    """Execute the Cypress CI pipeline.

    Returns:
        Exit code (0 = success, non-zero = failure).
    """
    args = parse_args()

    # Set up logging
    setup_logging(level=args.log_level, log_file=args.log_file, quiet=args.quiet)
    logger = logging.getLogger("cypress_ci")

    logger.info("Cypress CI Pipeline Integration v1.0.0")

    # Build configuration
    run_options = RunOptions(
        project=args.project,
        browser=args.browser,
        spec=args.spec,
        config=args.config,
        config_file=args.config_file,
        env=args.env,
        record=args.record,
        key=args.key,
        parallel=args.parallel,
        group=args.group,
        tag=args.tag,
        ci_build_id=args.ci_build_id,
        headed=args.headed,
        quiet=args.quiet,
        reporter=args.reporter,
        reporter_options=args.reporter_options,
        auto_cancel_after_failures=args.auto_cancel_after_failures,
    )

    install_options = InstallOptions(
        version=args.cypress_version,
        force=args.force_install,
    )

    cloud_config = None
    if args.record:
        cloud_config = CloudConfig(
            project_id=args.project_id,
            record_key=args.key,
            parallel=args.parallel,
            group=args.group,
            tag=args.tag,
            ci_build_id=args.ci_build_id,
            auto_cancel_after_failures=args.auto_cancel_after_failures,
        )

    pipeline_config = PipelineConfig(
        project_dir=args.project,
        run_options=run_options,
        install_options=install_options if not args.skip_install else None,
        cloud_config=cloud_config,
        reporter_format=args.reporter,
        reporter_output_dir=args.output_dir,
        posix_exit_codes=args.posix_exit_codes,
    )

    # Execute pipeline
    pipeline = CIPipeline(pipeline_config)
    exit_code = pipeline.execute()

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
