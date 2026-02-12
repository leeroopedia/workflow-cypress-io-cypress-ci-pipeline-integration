"""
CI Pipeline orchestrator.

Coordinates the complete CI pipeline workflow: installation, configuration,
execution, recording, parallelization, and result processing. This is the
central module that ties all pipeline stages together.
"""

import logging
import sys
import time
from dataclasses import dataclass
from typing import Optional

from .install.installer import CypressInstaller, InstallOptions
from .config.environment import CIEnvironment
from .config.options import RunOptions
from .runner.executor import TestExecutor, RunResult
from .recording.cloud_recorder import CloudRecorder, CloudConfig
from .parallel.coordinator import ParallelCoordinator, ParallelConfig
from .reporting.reporter import ResultReporter

logger = logging.getLogger("cypress_ci.pipeline")


@dataclass
class PipelineConfig:
    """Top-level configuration for the CI pipeline.

    Attributes:
        project_dir: Path to the Cypress project.
        run_options: Options for test execution.
        install_options: Options for binary installation.
        cloud_config: Configuration for Cypress Cloud recording.
        parallel_config: Configuration for parallel execution.
        reporter_format: Output format (spec, junit, json).
        reporter_output_dir: Directory for report files.
        posix_exit_codes: Use POSIX-compatible exit codes.
    """

    project_dir: str = "."
    run_options: Optional[RunOptions] = None
    install_options: Optional[InstallOptions] = None
    cloud_config: Optional[CloudConfig] = None
    parallel_config: Optional[ParallelConfig] = None
    reporter_format: str = "spec"
    reporter_output_dir: Optional[str] = None
    posix_exit_codes: bool = False


class CIPipeline:
    """Orchestrates the complete Cypress CI pipeline.

    Executes the six-step CI workflow:
    1. Install dependencies
    2. Configure CI environment
    3. Execute tests in headless mode
    4. Record results to Cypress Cloud
    5. Parallelize across CI containers
    6. Process results and exit

    Example:
        >>> config = PipelineConfig(
        ...     project_dir="/app",
        ...     run_options=RunOptions(browser="chrome", record=True),
        ...     cloud_config=CloudConfig(project_id="abc", record_key="key"),
        ... )
        >>> pipeline = CIPipeline(config)
        >>> exit_code = pipeline.execute()
    """

    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.ci_env = CIEnvironment()
        self.installer = CypressInstaller(config.project_dir)
        self.executor = TestExecutor()
        self.reporter = ResultReporter(
            format=config.reporter_format,
            output_dir=config.reporter_output_dir,
        )
        self.cloud_recorder: Optional[CloudRecorder] = None
        self.parallel_coordinator: Optional[ParallelCoordinator] = None

    def execute(self) -> int:
        """Execute the full CI pipeline.

        Returns:
            Exit code (0 = success, non-zero = failure).
        """
        start_time = time.time()
        logger.info("=" * 60)
        logger.info("Cypress CI Pipeline Starting")
        logger.info("=" * 60)

        # Step 1: Install Dependencies
        logger.info("[Step 1/6] Installing dependencies...")
        if not self._step_install():
            return 1

        # Step 2: Configure CI Environment
        logger.info("[Step 2/6] Configuring CI environment...")
        run_options = self._step_configure()

        # Step 3 & 4 & 5: Execute, Record, Parallelize
        if run_options.parallel and self.cloud_recorder:
            logger.info("[Step 3-5/6] Executing tests with parallel recording...")
            run_result = self._step_execute_parallel(run_options)
        else:
            logger.info("[Step 3/6] Executing tests in headless mode...")
            run_result = self._step_execute(run_options)

            # Step 4: Record (if configured)
            if self.cloud_recorder and self.cloud_recorder.is_enabled:
                logger.info("[Step 4/6] Recording results to Cypress Cloud...")
                self._step_record(run_result)

        # Step 6: Process Results and Exit
        logger.info("[Step 6/6] Processing results...")
        exit_code = self._step_process_results(run_result)

        elapsed = time.time() - start_time
        logger.info("Pipeline completed in %.1fs with exit code %d", elapsed, exit_code)

        return exit_code

    def _step_install(self) -> bool:
        """Step 1: Install Cypress dependencies."""
        options = self.config.install_options or InstallOptions()
        result = self.installer.install(options)

        if not result.success:
            logger.error("Installation failed: %s", result.message)
            return False

        if result.from_cache:
            logger.info("✓ Cypress %s restored from cache", result.version)
        else:
            logger.info("✓ Cypress installed: %s", result.message)

        return True

    def _step_configure(self) -> RunOptions:
        """Step 2: Configure CI environment and run options."""
        # Log CI environment info
        if self.ci_env.is_ci:
            logger.info("CI Provider: %s", self.ci_env.provider.value)
            if self.ci_env.branch:
                logger.info("Branch: %s", self.ci_env.branch)
            if self.ci_env.commit_sha:
                logger.info("Commit: %s", self.ci_env.commit_sha[:8])

        # Validate environment
        issues = self.ci_env.validate()
        for issue in issues:
            logger.warning(issue)

        # Build run options
        run_options = self.config.run_options or RunOptions()
        run_options.project = self.config.project_dir

        # Apply CI environment overrides
        ci_args = self.ci_env.to_cli_args()
        if "key" in ci_args and not run_options.key:
            run_options.key = ci_args["key"]
        if "ci-build-id" in ci_args and not run_options.ci_build_id:
            run_options.ci_build_id = ci_args["ci-build-id"]

        # Set up Cloud recorder if recording is enabled
        if run_options.record:
            cloud_config = self.config.cloud_config or CloudConfig()
            if not cloud_config.record_key:
                cloud_config.record_key = run_options.key
            cloud_config.parallel = run_options.parallel
            cloud_config.group = run_options.group
            cloud_config.tag = run_options.tag
            cloud_config.ci_build_id = run_options.ci_build_id

            self.cloud_recorder = CloudRecorder(cloud_config)

        logger.info("✓ CI environment configured")
        return run_options

    def _step_execute(self, options: RunOptions) -> RunResult:
        """Step 3: Execute tests in headless mode."""
        result = self.executor.run(options)
        return result

    def _step_execute_parallel(self, options: RunOptions) -> RunResult:
        """Steps 3-5: Execute tests with Cloud-orchestrated parallelization."""
        if not self.cloud_recorder:
            logger.warning("Parallel mode requires Cloud recording; falling back")
            return self._step_execute(options)

        # Create the Cloud run
        ci_info = {
            "provider": self.ci_env.provider.value,
            "branch": self.ci_env.branch,
            "commit": self.ci_env.commit_sha,
        }
        run_metadata = self.cloud_recorder.create_run(ci_info)

        if not run_metadata.run_id:
            logger.warning("Failed to create Cloud run; falling back to sequential")
            return self._step_execute(options)

        # Set up parallel coordinator
        parallel_config = self.config.parallel_config or ParallelConfig()
        if not parallel_config.ci_build_id:
            parallel_config.ci_build_id = options.ci_build_id or ""

        self.parallel_coordinator = ParallelCoordinator(
            config=parallel_config,
            recorder=self.cloud_recorder,
        )

        # Execute specs as assigned by Cloud
        combined_result = RunResult()
        while True:
            assignment = self.parallel_coordinator.claim_next_spec()
            if assignment is None:
                break

            # Run the single spec
            spec_options = RunOptions(
                project=options.project,
                browser=options.browser,
                spec=assignment.spec,
                config=options.config,
                config_file=options.config_file,
                env=options.env,
                quiet=options.quiet,
            )

            spec_result = self.executor.run(spec_options)

            # Report completion
            self.parallel_coordinator.report_completion(
                assignment,
                {
                    "passes": spec_result.total_passed,
                    "failures": spec_result.total_failed,
                    "pending": spec_result.total_pending,
                },
            )

            # Accumulate results
            combined_result.total_tests += spec_result.total_tests
            combined_result.total_passed += spec_result.total_passed
            combined_result.total_failed += spec_result.total_failed
            combined_result.total_pending += spec_result.total_pending
            combined_result.total_duration_ms += spec_result.total_duration_ms

            if spec_result.exit_code != 0:
                combined_result.exit_code = max(
                    combined_result.exit_code, spec_result.exit_code
                )

        combined_result.run_url = run_metadata.run_url
        return combined_result

    def _step_record(self, run_result: RunResult) -> None:
        """Step 4: Record results to Cypress Cloud."""
        if not self.cloud_recorder or not self.cloud_recorder.is_enabled:
            return

        ci_info = {
            "provider": self.ci_env.provider.value,
            "branch": self.ci_env.branch,
            "commit": self.ci_env.commit_sha,
        }

        run_metadata = self.cloud_recorder.create_run(ci_info)
        if run_metadata.run_url:
            run_result.run_url = run_metadata.run_url
            logger.info("Cloud run URL: %s", run_metadata.run_url)

        self.cloud_recorder.finalize_run()

    def _step_process_results(self, run_result: RunResult) -> int:
        """Step 6: Process results, generate reports, and determine exit code."""
        exit_code = self.reporter.determine_exit_code(self.config.posix_exit_codes)

        # Use the executor's exit code if the reporter has no data
        if exit_code == 2 and run_result.exit_code != 0:
            exit_code = run_result.exit_code

        if run_result.exit_code != 0 and exit_code == 0:
            exit_code = run_result.exit_code

        if run_result.run_url:
            logger.info("View results: %s", run_result.run_url)

        stats = self.reporter.get_aggregated_stats()
        logger.info(
            "Results: %d tests | %d passed | %d failed | %d pending",
            run_result.total_tests or stats.tests,
            run_result.total_passed or stats.passes,
            run_result.total_failed or stats.failures,
            run_result.total_pending or stats.pending,
        )

        return exit_code
