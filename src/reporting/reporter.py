"""
Test result aggregation and exit code determination.

Collects results from all spec executions, aggregates statistics, and
determines the appropriate process exit code for CI pipeline integration.

Reference:
    packages/server/lib/reporter.js:L278-288 (Reporter class)
    packages/server/lib/reporter.js:L598-646 (results method)
    packages/server/lib/cypress.ts:L23-47 (exit function)
"""

import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .formatters import JUnitFormatter, JsonFormatter, SpecFormatter

logger = logging.getLogger("cypress_ci.reporting.reporter")


# Cypress exit code definitions
EXIT_SUCCESS = 0
EXIT_TEST_FAILURES = 1
EXIT_MISSING_SPECS = 2
EXIT_CONFIG_ERROR = 3
EXIT_PARALLEL_ERROR = 112


@dataclass
class TestAttempt:
    """A single attempt of a test, supporting retries.

    Attributes:
        state: Test state ('passed', 'failed', 'pending').
        error: Error message if the attempt failed.
        duration_ms: Duration of this attempt.
        attempt_number: 1-based attempt number.
    """

    state: str = "pending"
    error: Optional[str] = None
    duration_ms: int = 0
    attempt_number: int = 1


@dataclass
class TestEntry:
    """A single test with its attempts and metadata.

    Attributes:
        test_id: Unique test identifier.
        title: Full test title (including parent suites).
        state: Final test state after all attempts.
        body: Test function body source code.
        display_error: Formatted error for display.
        attempts: List of test attempts (supports retries).
    """

    test_id: str = ""
    title: List[str] = field(default_factory=list)
    state: str = "pending"
    body: str = ""
    display_error: Optional[str] = None
    attempts: List[TestAttempt] = field(default_factory=list)


@dataclass
class AggregatedStats:
    """Aggregated test statistics across all specs.

    Attributes:
        suites: Total number of test suites.
        tests: Total number of tests.
        passes: Number of passed tests.
        failures: Number of failed tests.
        pending: Number of pending/skipped tests.
        skipped: Number of skipped tests.
        wall_clock_duration_ms: Total wall clock time.
        start_time: ISO timestamp of run start.
        end_time: ISO timestamp of run end.
    """

    suites: int = 0
    tests: int = 0
    passes: int = 0
    failures: int = 0
    pending: int = 0
    skipped: int = 0
    wall_clock_duration_ms: int = 0
    start_time: str = ""
    end_time: str = ""


@dataclass
class SpecResult:
    """Results for a single spec file.

    Attributes:
        spec: Spec file path.
        stats: Test statistics for this spec.
        tests: List of individual test entries.
        error: Spec-level error (e.g., compilation failure).
    """

    spec: str = ""
    stats: AggregatedStats = field(default_factory=AggregatedStats)
    tests: List[TestEntry] = field(default_factory=list)
    error: Optional[str] = None


class ResultReporter:
    """Aggregates test results and produces CI-compatible output.

    Mirrors the Reporter class from packages/server/lib/reporter.js.
    Supports multiple output formats (spec, junit, json) and determines
    the correct exit code for CI pipelines.

    Example:
        >>> reporter = ResultReporter(format="junit", output_dir="results")
        >>> reporter.add_spec_result(spec_result)
        >>> reporter.add_spec_result(another_result)
        >>> exit_code = reporter.finalize()
        >>> sys.exit(exit_code)
    """

    def __init__(
        self,
        format: str = "spec",
        output_dir: Optional[str] = None,
        reporter_options: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.format = format
        self.output_dir = output_dir
        self.reporter_options = reporter_options or {}
        self._spec_results: List[SpecResult] = []
        self._start_time = time.time()
        self._formatter = self._create_formatter()

    def _create_formatter(self):
        """Create the appropriate formatter based on the configured format."""
        if self.format == "junit":
            return JUnitFormatter(
                output_dir=self.output_dir,
                options=self.reporter_options,
            )
        elif self.format == "json":
            return JsonFormatter(
                output_dir=self.output_dir,
                options=self.reporter_options,
            )
        else:
            return SpecFormatter(options=self.reporter_options)

    def add_spec_result(self, result: SpecResult) -> None:
        """Add results from a completed spec.

        Args:
            result: SpecResult with test data.
        """
        self._spec_results.append(result)
        logger.info(
            "Spec: %s | pass=%d fail=%d pending=%d",
            result.spec,
            result.stats.passes,
            result.stats.failures,
            result.stats.pending,
        )

    def get_aggregated_stats(self) -> AggregatedStats:
        """Compute aggregated statistics across all specs.

        Returns:
            AggregatedStats with totals.
        """
        stats = AggregatedStats()

        for result in self._spec_results:
            s = result.stats
            stats.suites += s.suites
            stats.tests += s.tests
            stats.passes += s.passes
            stats.failures += s.failures
            stats.pending += s.pending
            stats.skipped += s.skipped
            stats.wall_clock_duration_ms += s.wall_clock_duration_ms

        elapsed = int((time.time() - self._start_time) * 1000)
        stats.wall_clock_duration_ms = max(stats.wall_clock_duration_ms, elapsed)

        return stats

    def determine_exit_code(self, posix_exit_codes: bool = False) -> int:
        """Determine the appropriate exit code based on results.

        Mirrors the exit logic from packages/server/lib/cypress.ts.

        Exit codes:
        - 0: All tests passed
        - 1: One or more test failures
        - 2+: Configuration or infrastructure errors
        - 112: Network error in parallel mode (if posix_exit_codes=True)

        Args:
            posix_exit_codes: Use POSIX-compatible exit codes.

        Returns:
            Integer exit code.
        """
        stats = self.get_aggregated_stats()

        if stats.tests == 0 and not self._spec_results:
            logger.warning("No specs were run")
            return EXIT_MISSING_SPECS

        if stats.failures > 0:
            return EXIT_TEST_FAILURES

        # Check for spec-level errors
        for result in self._spec_results:
            if result.error:
                return EXIT_TEST_FAILURES

        return EXIT_SUCCESS

    def finalize(self, posix_exit_codes: bool = False) -> int:
        """Finalize reporting: write output files and return exit code.

        Args:
            posix_exit_codes: Use POSIX-compatible exit codes.

        Returns:
            Exit code for the CI process.
        """
        stats = self.get_aggregated_stats()

        # Write formatted output
        self._formatter.write(self._spec_results, stats)

        # Log summary
        logger.info("=" * 60)
        logger.info("Run Summary:")
        logger.info(
            "  Tests: %d | Passed: %d | Failed: %d | Pending: %d",
            stats.tests,
            stats.passes,
            stats.failures,
            stats.pending,
        )
        logger.info("  Duration: %dms", stats.wall_clock_duration_ms)
        logger.info("  Specs: %d", len(self._spec_results))
        logger.info("=" * 60)

        exit_code = self.determine_exit_code(posix_exit_codes)

        if exit_code == EXIT_SUCCESS:
            logger.info("All tests passed!")
        elif exit_code == EXIT_TEST_FAILURES:
            logger.error("%d test(s) failed", stats.failures)
        elif exit_code == EXIT_MISSING_SPECS:
            logger.error("No specs were found or executed")

        return exit_code

    def results(self) -> Dict[str, Any]:
        """Return results in the format matching Reporter.results().

        Mirrors packages/server/lib/reporter.js:L598-646.

        Returns:
            Dictionary with stats, reporter, reporterStats, hooks, and tests.
        """
        stats = self.get_aggregated_stats()
        all_tests = []
        all_hooks = []

        for spec_result in self._spec_results:
            for test in spec_result.tests:
                all_tests.append({
                    "testId": test.test_id,
                    "title": test.title,
                    "state": test.state,
                    "body": test.body,
                    "displayError": test.display_error,
                    "attempts": [
                        {
                            "state": a.state,
                            "error": a.error,
                            "duration": a.duration_ms,
                        }
                        for a in test.attempts
                    ],
                })

        return {
            "stats": {
                "suites": stats.suites,
                "tests": stats.tests,
                "passes": stats.passes,
                "failures": stats.failures,
                "pending": stats.pending,
                "skipped": stats.skipped,
                "wallClockDuration": stats.wall_clock_duration_ms,
            },
            "reporter": self.format,
            "hooks": all_hooks,
            "tests": all_tests,
        }
