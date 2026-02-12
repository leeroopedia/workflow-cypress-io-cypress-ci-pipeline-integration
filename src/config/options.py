"""
Run options processing for Cypress headless execution.

Converts user-provided CLI arguments and environment variables into a
validated set of options for the Cypress run command. Mirrors the logic
from cli/lib/exec/run.ts processRunOptions().

Reference: cli/lib/exec/run.ts:L38-169
"""

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger("cypress_ci.config.options")


@dataclass
class RunOptions:
    """Validated options for a Cypress test run.

    Mirrors the options accepted by `cypress run` with validation and
    default resolution.

    Attributes:
        project: Path to the Cypress project directory.
        browser: Browser to use (electron, chrome, firefox, edge).
        spec: Glob pattern for spec files to run.
        config: Inline config overrides (key=value format).
        config_file: Path to a custom config file.
        env: Inline environment variable overrides.
        record: Whether to record results to Cypress Cloud.
        key: Cypress Cloud record key.
        parallel: Enable parallel test execution.
        group: Group name for organizing parallel runs.
        tag: Comma-separated tags for the run.
        ci_build_id: Unique identifier linking parallel containers.
        headed: Run in headed mode (visible browser).
        quiet: Suppress Cypress output.
        reporter: Reporter to use (spec, junit, json, etc.).
        reporter_options: Options to pass to the reporter.
        output_path: Path to write results output.
        auto_cancel_after_failures: Cancel run after N failures.
        port: Override the default port.
        exit_code: Whether to exit with test failure count.
    """

    project: str = field(default_factory=os.getcwd)
    browser: str = "electron"
    spec: Optional[str] = None
    config: Optional[str] = None
    config_file: Optional[str] = None
    env: Optional[str] = None
    record: bool = False
    key: Optional[str] = None
    parallel: bool = False
    group: Optional[str] = None
    tag: Optional[str] = None
    ci_build_id: Optional[str] = None
    headed: bool = False
    quiet: bool = False
    reporter: str = "spec"
    reporter_options: Optional[str] = None
    output_path: Optional[str] = None
    auto_cancel_after_failures: Optional[int] = None
    port: Optional[int] = None
    exit_code: bool = True

    def validate(self) -> List[str]:
        """Validate the run options for consistency and correctness.

        Mirrors the validation in processRunOptions from run.ts.

        Returns:
            List of error messages. Empty list means all valid.
        """
        errors = []

        # Validate project path
        project_path = Path(self.project)
        if not project_path.exists():
            errors.append(f"Project directory does not exist: {self.project}")
        elif not project_path.is_dir():
            errors.append(f"Project path is not a directory: {self.project}")

        # Headed and headless are mutually exclusive
        # (headed=False is the default headless mode)
        if self.headed and self.quiet:
            logger.warning("--headed and --quiet used together; output may be confusing")

        # Parallel requires record mode
        if self.parallel and not self.record:
            errors.append("--parallel requires --record to be enabled")

        # Group requires record mode
        if self.group and not self.record:
            errors.append("--group requires --record to be enabled")

        # Parallel requires ci-build-id
        if self.parallel and not self.ci_build_id:
            logger.warning(
                "No --ci-build-id provided with --parallel. "
                "Cypress Cloud will attempt to auto-detect it."
            )

        # Record requires a key
        if self.record and not self.key:
            env_key = os.environ.get("CYPRESS_RECORD_KEY")
            if env_key:
                self.key = env_key
                logger.info("Using record key from CYPRESS_RECORD_KEY env var")
            else:
                errors.append(
                    "--record requires a record key. Set CYPRESS_RECORD_KEY or use --key."
                )

        # Validate config file if specified
        if self.config_file:
            cfg_path = Path(self.config_file)
            if not cfg_path.exists():
                errors.append(f"Config file not found: {self.config_file}")

        # Validate reporter
        valid_reporters = {"spec", "dot", "nyan", "tap", "list", "json",
                           "min", "junit", "teamcity"}
        if self.reporter not in valid_reporters and not os.path.exists(self.reporter):
            logger.debug(
                "Reporter '%s' is not a built-in reporter; assuming custom",
                self.reporter,
            )

        return errors

    def to_cli_args(self) -> List[str]:
        """Convert options into Cypress CLI argument list.

        Returns:
            List of CLI argument strings for subprocess invocation.
        """
        args = ["--project", self.project]

        if self.browser != "electron":
            args.extend(["--browser", self.browser])

        if self.spec:
            args.extend(["--spec", self.spec])

        if self.config:
            args.extend(["--config", self.config])

        if self.config_file:
            args.extend(["--config-file", self.config_file])

        if self.env:
            args.extend(["--env", self.env])

        if self.record:
            args.append("--record")

        if self.key:
            args.extend(["--key", self.key])

        if self.parallel:
            args.append("--parallel")

        if self.group:
            args.extend(["--group", self.group])

        if self.tag:
            args.extend(["--tag", self.tag])

        if self.ci_build_id:
            args.extend(["--ci-build-id", self.ci_build_id])

        if self.headed:
            args.append("--headed")

        if self.quiet:
            args.append("--quiet")

        if self.reporter != "spec":
            args.extend(["--reporter", self.reporter])

        if self.reporter_options:
            args.extend(["--reporter-options", self.reporter_options])

        if self.output_path:
            args.extend(["--output-path", self.output_path])

        if self.auto_cancel_after_failures is not None:
            args.extend([
                "--auto-cancel-after-failures",
                str(self.auto_cancel_after_failures),
            ])

        if self.port is not None:
            args.extend(["--port", str(self.port)])

        if not self.exit_code:
            args.append("--no-exit")

        return args

    def to_env_dict(self) -> Dict[str, str]:
        """Generate environment variables for the Cypress process.

        Returns:
            Dictionary of environment variable name -> value.
        """
        env = {}

        if self.key:
            env["CYPRESS_RECORD_KEY"] = self.key

        if self.ci_build_id:
            env["CYPRESS_CI_BUILD_ID"] = self.ci_build_id

        return env
