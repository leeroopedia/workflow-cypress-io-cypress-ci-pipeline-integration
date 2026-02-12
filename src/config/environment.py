"""
CI environment detection and configuration.

Detects the active CI provider and extracts environment variables needed for
Cypress Cloud recording, parallelization, and build identification.

Reference: cli/lib/exec/run.ts:L38-169 (processRunOptions)
"""

import logging
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Optional

logger = logging.getLogger("cypress_ci.config.environment")


class CIProvider(Enum):
    """Supported CI/CD platforms with auto-detection."""

    CIRCLECI = "circleci"
    GITHUB_ACTIONS = "github_actions"
    GITLAB_CI = "gitlab_ci"
    JENKINS = "jenkins"
    TRAVIS_CI = "travis_ci"
    BITBUCKET = "bitbucket"
    AZURE_DEVOPS = "azure_devops"
    UNKNOWN = "unknown"


# Environment variable signatures used to detect CI providers
_CI_DETECTION_MAP = {
    CIProvider.CIRCLECI: "CIRCLECI",
    CIProvider.GITHUB_ACTIONS: "GITHUB_ACTIONS",
    CIProvider.GITLAB_CI: "GITLAB_CI",
    CIProvider.JENKINS: "JENKINS_URL",
    CIProvider.TRAVIS_CI: "TRAVIS",
    CIProvider.BITBUCKET: "BITBUCKET_PIPELINE_UUID",
    CIProvider.AZURE_DEVOPS: "TF_BUILD",
}

# Maps CI providers to their native build ID environment variables
_CI_BUILD_ID_MAP = {
    CIProvider.CIRCLECI: "CIRCLE_WORKFLOW_ID",
    CIProvider.GITHUB_ACTIONS: "GITHUB_RUN_ID",
    CIProvider.GITLAB_CI: "CI_PIPELINE_ID",
    CIProvider.JENKINS: "BUILD_TAG",
    CIProvider.TRAVIS_CI: "TRAVIS_BUILD_ID",
    CIProvider.BITBUCKET: "BITBUCKET_PIPELINE_UUID",
    CIProvider.AZURE_DEVOPS: "BUILD_BUILDID",
}


@dataclass
class CIEnvironment:
    """Detects and holds CI environment configuration.

    Automatically detects the CI provider and extracts relevant environment
    variables for Cypress Cloud integration.

    Attributes:
        provider: Detected CI provider.
        record_key: Cypress Cloud record key (from CYPRESS_RECORD_KEY).
        ci_build_id: Unique identifier for the CI build run.
        is_ci: Whether running in a CI environment.
        branch: Git branch name if available.
        commit_sha: Git commit SHA if available.
        env_vars: Raw dictionary of all Cypress-related environment variables.
    """

    provider: CIProvider = field(default_factory=lambda: CIProvider.UNKNOWN)
    record_key: Optional[str] = None
    ci_build_id: Optional[str] = None
    is_ci: bool = False
    branch: Optional[str] = None
    commit_sha: Optional[str] = None
    env_vars: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._detect()

    def _detect(self) -> None:
        """Auto-detect CI provider and extract environment variables."""
        self.is_ci = os.environ.get("CI", "").lower() in ("true", "1", "yes")

        # Detect provider
        for provider, env_var in _CI_DETECTION_MAP.items():
            if os.environ.get(env_var):
                self.provider = provider
                self.is_ci = True
                logger.info("Detected CI provider: %s", provider.value)
                break

        # Extract record key
        self.record_key = os.environ.get(
            "CYPRESS_RECORD_KEY",
            os.environ.get("CYPRESS_CI_KEY"),  # Legacy fallback
        )
        if self.record_key:
            logger.info("Record key found (CYPRESS_RECORD_KEY)")
        else:
            logger.debug("No record key found in environment")

        # Extract or derive CI build ID
        self.ci_build_id = os.environ.get("CYPRESS_CI_BUILD_ID")
        if not self.ci_build_id and self.provider != CIProvider.UNKNOWN:
            build_id_var = _CI_BUILD_ID_MAP.get(self.provider)
            if build_id_var:
                self.ci_build_id = os.environ.get(build_id_var)

        if self.ci_build_id:
            logger.info("CI build ID: %s", self.ci_build_id)

        # Extract git info
        self.branch = (
            os.environ.get("CIRCLE_BRANCH")
            or os.environ.get("GITHUB_REF_NAME")
            or os.environ.get("CI_COMMIT_BRANCH")
            or os.environ.get("GIT_BRANCH")
            or os.environ.get("TRAVIS_BRANCH")
        )

        self.commit_sha = (
            os.environ.get("CIRCLE_SHA1")
            or os.environ.get("GITHUB_SHA")
            or os.environ.get("CI_COMMIT_SHA")
            or os.environ.get("GIT_COMMIT")
            or os.environ.get("TRAVIS_COMMIT")
        )

        # Collect all CYPRESS_ prefixed environment variables
        self.env_vars = {
            k: v for k, v in os.environ.items() if k.startswith("CYPRESS_")
        }

    def validate(self) -> list:
        """Validate the CI environment configuration.

        Returns:
            List of warning/error messages. Empty list means all is valid.
        """
        issues = []

        if not self.is_ci:
            issues.append(
                "WARNING: Not running in a detected CI environment. "
                "Set CI=true if this is a CI pipeline."
            )

        if not self.record_key:
            issues.append(
                "INFO: No CYPRESS_RECORD_KEY set. Recording to Cypress Cloud "
                "will be disabled."
            )

        return issues

    def to_cli_args(self) -> Dict[str, str]:
        """Convert environment config to Cypress CLI-compatible arguments.

        Returns:
            Dictionary of argument name -> value for the Cypress CLI.
        """
        args = {}

        if self.record_key:
            args["key"] = self.record_key

        if self.ci_build_id:
            args["ci-build-id"] = self.ci_build_id

        return args
