"""
Output formatters for test results.

Supports multiple CI-compatible output formats:
- spec: Human-readable console output (default Cypress reporter)
- junit: JUnit XML for CI dashboard integration
- json: Machine-readable JSON output

Reference: packages/server/lib/reporter.js (reporter loading and formatting)
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom.minidom import parseString

logger = logging.getLogger("cypress_ci.reporting.formatters")


class SpecFormatter:
    """Human-readable console output formatter.

    Produces output similar to Mocha's 'spec' reporter with pass/fail
    indicators and timing information.
    """

    def __init__(self, options: Optional[Dict[str, Any]] = None) -> None:
        self.options = options or {}

    def write(self, spec_results: list, stats: Any) -> None:
        """Write spec-formatted results to stdout.

        Args:
            spec_results: List of SpecResult objects.
            stats: AggregatedStats object.
        """
        for result in spec_results:
            print(f"\n  {result.spec}")
            for test in result.tests:
                title = " > ".join(test.title) if test.title else test.test_id
                if test.state == "passed":
                    print(f"    ✓ {title}")
                elif test.state == "failed":
                    print(f"    ✗ {title}")
                    if test.display_error:
                        for line in test.display_error.splitlines():
                            print(f"        {line}")
                elif test.state == "pending":
                    print(f"    - {title} (pending)")

        print(f"\n  {stats.passes} passing ({stats.wall_clock_duration_ms}ms)")
        if stats.failures > 0:
            print(f"  {stats.failures} failing")
        if stats.pending > 0:
            print(f"  {stats.pending} pending")


class JUnitFormatter:
    """JUnit XML output formatter for CI dashboard integration.

    Generates XML compatible with CircleCI, GitHub Actions, Jenkins, and
    other CI platforms that support JUnit test result parsing.
    """

    def __init__(
        self,
        output_dir: Optional[str] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.output_dir = output_dir or "."
        self.options = options or {}
        self.filename = self.options.get(
            "mochaFile", "cypress-results-[hash].xml"
        )

    def write(self, spec_results: list, stats: Any) -> None:
        """Write JUnit XML results to a file.

        Args:
            spec_results: List of SpecResult objects.
            stats: AggregatedStats object.
        """
        testsuites = Element("testsuites")
        testsuites.set("name", "Cypress Tests")
        testsuites.set("tests", str(stats.tests))
        testsuites.set("failures", str(stats.failures))
        testsuites.set("time", str(stats.wall_clock_duration_ms / 1000))

        for result in spec_results:
            suite = SubElement(testsuites, "testsuite")
            suite.set("name", result.spec)
            suite.set("tests", str(result.stats.tests))
            suite.set("failures", str(result.stats.failures))
            suite.set("skipped", str(result.stats.pending))
            suite.set("time", str(result.stats.wall_clock_duration_ms / 1000))

            for test in result.tests:
                testcase = SubElement(suite, "testcase")
                testcase.set(
                    "name",
                    " > ".join(test.title) if test.title else test.test_id,
                )
                testcase.set("classname", result.spec)

                if test.state == "failed":
                    failure = SubElement(testcase, "failure")
                    failure.set("type", "AssertionError")
                    failure.text = test.display_error or "Test failed"

                elif test.state == "pending":
                    SubElement(testcase, "skipped")

        # Write to file
        output_path = Path(self.output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        filename = self.filename.replace("[hash]", str(int(time.time())))
        filepath = output_path / filename

        xml_string = tostring(testsuites, encoding="unicode")
        pretty_xml = parseString(xml_string).toprettyxml(indent="  ")

        with open(filepath, "w") as f:
            f.write(pretty_xml)

        logger.info("JUnit XML written to: %s", filepath)


class JsonFormatter:
    """JSON output formatter for machine-readable results.

    Produces a structured JSON file with full test details, useful for
    custom CI integrations and result processing scripts.
    """

    def __init__(
        self,
        output_dir: Optional[str] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.output_dir = output_dir or "."
        self.options = options or {}

    def write(self, spec_results: list, stats: Any) -> None:
        """Write JSON results to a file.

        Args:
            spec_results: List of SpecResult objects.
            stats: AggregatedStats object.
        """
        output = {
            "stats": {
                "suites": stats.suites,
                "tests": stats.tests,
                "passes": stats.passes,
                "failures": stats.failures,
                "pending": stats.pending,
                "skipped": stats.skipped,
                "duration": stats.wall_clock_duration_ms,
            },
            "results": [],
        }

        for result in spec_results:
            spec_data = {
                "spec": result.spec,
                "stats": {
                    "tests": result.stats.tests,
                    "passes": result.stats.passes,
                    "failures": result.stats.failures,
                    "pending": result.stats.pending,
                },
                "tests": [
                    {
                        "title": test.title,
                        "state": test.state,
                        "error": test.display_error,
                        "attempts": len(test.attempts),
                    }
                    for test in result.tests
                ],
            }
            output["results"].append(spec_data)

        output_path = Path(self.output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        filepath = output_path / "cypress-results.json"
        with open(filepath, "w") as f:
            json.dump(output, f, indent=2)

        logger.info("JSON results written to: %s", filepath)
