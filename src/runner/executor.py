"""
Headless test executor for Cypress in CI environments.

Manages the spawning of the Cypress process, handles platform-specific
requirements (Xvfb on Linux), and captures execution results.

Reference:
    cli/lib/exec/run.ts:L175-209 (runModule.start)
    cli/lib/exec/spawn.ts:L286-322 (spawn.start)
    packages/server/lib/modes/run.ts:L1040-1195 (ready function)
"""

import json
import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..config.options import RunOptions
from ..utils.process import needs_xvfb

logger = logging.getLogger("cypress_ci.runner.executor")


@dataclass
class TestResult:
    """Results from a single spec file execution.

    Attributes:
        spec: Path to the spec file.
        passed: Number of passed tests.
        failed: Number of failed tests.
        pending: Number of pending/skipped tests.
        duration_ms: Total execution duration in milliseconds.
        error: Error message if the spec failed to execute.
        screenshots: List of screenshot file paths.
        video: Path to the recorded video (if any).
    """

    spec: str = ""
    passed: int = 0
    failed: int = 0
    pending: int = 0
    duration_ms: int = 0
    error: Optional[str] = None
    screenshots: List[str] = field(default_factory=list)
    video: Optional[str] = None

    @property
    def total(self) -> int:
        return self.passed + self.failed + self.pending

    @property
    def success(self) -> bool:
        return self.failed == 0 and self.error is None


@dataclass
class RunResult:
    """Aggregated results from a complete Cypress run.

    Attributes:
        total_tests: Total number of tests across all specs.
        total_passed: Total passed tests.
        total_failed: Total failed tests.
        total_pending: Total pending/skipped tests.
        total_duration_ms: Total wall clock duration.
        specs: List of per-spec results.
        exit_code: Process exit code.
        run_url: Cypress Cloud run URL (if recorded).
    """

    total_tests: int = 0
    total_passed: int = 0
    total_failed: int = 0
    total_pending: int = 0
    total_duration_ms: int = 0
    specs: List[TestResult] = field(default_factory=list)
    exit_code: int = 0
    run_url: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.exit_code == 0


class TestExecutor:
    """Executes Cypress tests in headless mode for CI environments.

    Handles the full execution lifecycle:
    1. Build CLI arguments from RunOptions
    2. Set up environment (Xvfb if needed)
    3. Spawn the Cypress process
    4. Stream output to CI logs
    5. Parse and return results

    Example:
        >>> executor = TestExecutor()
        >>> options = RunOptions(project="/app", browser="chrome", record=True)
        >>> result = executor.run(options)
        >>> print(f"Tests: {result.total_passed}/{result.total_tests} passed")
    """

    def __init__(self) -> None:
        self._process: Optional[subprocess.Popen] = None
        self._xvfb_process: Optional[subprocess.Popen] = None

    def run(self, options: RunOptions) -> RunResult:
        """Execute Cypress tests with the given options.

        Args:
            options: Validated run options.

        Returns:
            RunResult with aggregated test results.
        """
        errors = options.validate()
        if errors:
            for error in errors:
                logger.error("Validation error: %s", error)
            return RunResult(exit_code=1)

        cli_args = self._build_command(options)
        env = self._build_env(options)

        logger.info("Starting Cypress run...")
        logger.info("  Project: %s", options.project)
        logger.info("  Browser: %s", options.browser)
        logger.info("  Record: %s", options.record)
        logger.info("  Parallel: %s", options.parallel)

        if options.spec:
            logger.info("  Spec: %s", options.spec)

        xvfb_started = False
        try:
            if needs_xvfb():
                xvfb_started = self._start_xvfb()

            start_time = time.time()
            exit_code, output = self._spawn_process(cli_args, env, options)
            duration_ms = int((time.time() - start_time) * 1000)

            result = self._parse_results(output, exit_code, duration_ms)
            return result

        except KeyboardInterrupt:
            logger.warning("Run interrupted by user")
            self._kill_process()
            return RunResult(exit_code=130)

        except Exception as e:
            logger.error("Unexpected error during test execution: %s", e)
            return RunResult(exit_code=1)

        finally:
            if xvfb_started:
                self._stop_xvfb()

    def _build_command(self, options: RunOptions) -> List[str]:
        """Build the full Cypress CLI command.

        Args:
            options: Run options.

        Returns:
            List of command arguments.
        """
        cmd = ["npx", "cypress", "run"]
        cmd.extend(options.to_cli_args())
        return cmd

    def _build_env(self, options: RunOptions) -> Dict[str, str]:
        """Build the environment variables for the Cypress process.

        Args:
            options: Run options.

        Returns:
            Merged environment dictionary.
        """
        env = dict(os.environ)
        env.update(options.to_env_dict())

        # Ensure CI mode is set
        env.setdefault("CI", "true")

        # Disable interactive prompts
        env["CYPRESS_INTERNAL_FORCE_NONINTERACTIVE"] = "1"

        return env

    def _spawn_process(
        self,
        command: List[str],
        env: Dict[str, str],
        options: RunOptions,
    ) -> tuple:
        """Spawn the Cypress process and stream output.

        Args:
            command: CLI command and arguments.
            env: Environment variables.
            options: Run options for controlling output.

        Returns:
            Tuple of (exit_code, captured_output).
        """
        logger.debug("Executing: %s", " ".join(command))

        stdout_target = subprocess.PIPE if options.quiet else None
        stderr_target = subprocess.PIPE

        self._process = subprocess.Popen(
            command,
            env=env,
            stdout=stdout_target,
            stderr=stderr_target,
            text=True,
        )

        output_lines = []
        try:
            if options.quiet:
                stdout, stderr = self._process.communicate()
                if stdout:
                    output_lines.append(stdout)
                if stderr:
                    # Filter DBUS/GTK noise on Linux
                    for line in stderr.splitlines():
                        if not self._is_noise(line):
                            logger.debug("stderr: %s", line)
            else:
                # In non-quiet mode, stdout goes directly to terminal.
                # We only capture stderr for filtering.
                _, stderr = self._process.communicate()
                if stderr:
                    for line in stderr.splitlines():
                        if not self._is_noise(line):
                            logger.debug("stderr: %s", line)

        except Exception as e:
            logger.error("Error reading process output: %s", e)

        exit_code = self._process.wait()
        self._process = None

        logger.info("Cypress exited with code %d", exit_code)
        return exit_code, "\n".join(output_lines)

    @staticmethod
    def _is_noise(line: str) -> bool:
        """Filter out noisy stderr lines from the browser/display stack."""
        noise_patterns = [
            "Gtk-WARNING",
            "dbus",
            "DISPLAY",
            "libGL",
            "fontconfig",
        ]
        return any(pattern.lower() in line.lower() for pattern in noise_patterns)

    def _parse_results(
        self,
        output: str,
        exit_code: int,
        duration_ms: int,
    ) -> RunResult:
        """Parse Cypress output into structured results.

        Args:
            output: Captured stdout (if quiet mode was used).
            exit_code: Process exit code.
            duration_ms: Total execution duration.

        Returns:
            RunResult with parsed data.
        """
        result = RunResult(
            exit_code=exit_code,
            total_duration_ms=duration_ms,
        )

        # Try to find JSON output if --reporter json was used
        if output:
            try:
                # Look for JSON block in output
                json_start = output.find("{")
                json_end = output.rfind("}") + 1
                if json_start >= 0 and json_end > json_start:
                    data = json.loads(output[json_start:json_end])
                    if "stats" in data:
                        stats = data["stats"]
                        result.total_tests = stats.get("tests", 0)
                        result.total_passed = stats.get("passes", 0)
                        result.total_failed = stats.get("failures", 0)
                        result.total_pending = stats.get("pending", 0)
            except (json.JSONDecodeError, KeyError):
                pass

        # Map exit codes per Cypress conventions
        if exit_code == 0:
            logger.info("All tests passed")
        elif exit_code == 1:
            logger.warning("Some tests failed (exit code 1)")
        elif exit_code == 112:
            logger.error("Network error in parallel mode (exit code 112)")
        else:
            logger.error("Cypress error (exit code %d)", exit_code)

        return result

    def _start_xvfb(self) -> bool:
        """Start Xvfb virtual display for headless Linux execution.

        Returns:
            True if Xvfb was started successfully.
        """
        try:
            self._xvfb_process = subprocess.Popen(
                ["Xvfb", ":99", "-screen", "0", "1280x1024x24"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            os.environ["DISPLAY"] = ":99"
            logger.info("Xvfb started on display :99")
            time.sleep(1)  # Give Xvfb time to initialize
            return True
        except FileNotFoundError:
            logger.warning(
                "Xvfb not found. Install xvfb for headless execution on Linux."
            )
            return False

    def _stop_xvfb(self) -> None:
        """Stop the Xvfb process if running."""
        if self._xvfb_process:
            self._xvfb_process.terminate()
            self._xvfb_process.wait(timeout=5)
            self._xvfb_process = None
            logger.debug("Xvfb stopped")

    def _kill_process(self) -> None:
        """Forcefully terminate the running Cypress process."""
        if self._process:
            try:
                self._process.send_signal(signal.SIGTERM)
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None
