"""Tests for CI environment detection."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config.environment import CIEnvironment, CIProvider


class TestCIDetection:
    """Test CI provider auto-detection."""

    def test_detect_github_actions(self):
        """Should detect GitHub Actions from GITHUB_ACTIONS env var."""
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "CI": "true"}, clear=True):
            env = CIEnvironment()
            assert env.provider == CIProvider.GITHUB_ACTIONS
            assert env.is_ci is True

    def test_detect_circleci(self):
        """Should detect CircleCI from CIRCLECI env var."""
        with patch.dict(os.environ, {"CIRCLECI": "true", "CI": "true"}, clear=True):
            env = CIEnvironment()
            assert env.provider == CIProvider.CIRCLECI
            assert env.is_ci is True

    def test_detect_gitlab(self):
        """Should detect GitLab CI from GITLAB_CI env var."""
        with patch.dict(os.environ, {"GITLAB_CI": "true", "CI": "true"}, clear=True):
            env = CIEnvironment()
            assert env.provider == CIProvider.GITLAB_CI

    def test_no_ci(self):
        """Should return UNKNOWN when not in CI."""
        with patch.dict(os.environ, {}, clear=True):
            env = CIEnvironment()
            assert env.provider == CIProvider.UNKNOWN
            assert env.is_ci is False

    def test_record_key_from_env(self):
        """Should extract CYPRESS_RECORD_KEY from environment."""
        with patch.dict(os.environ, {"CYPRESS_RECORD_KEY": "abc-123", "CI": "true"}, clear=True):
            env = CIEnvironment()
            assert env.record_key == "abc-123"

    def test_build_id_from_github(self):
        """Should extract CI build ID from GitHub Actions env."""
        with patch.dict(os.environ, {
            "GITHUB_ACTIONS": "true",
            "GITHUB_RUN_ID": "12345",
            "CI": "true",
        }, clear=True):
            env = CIEnvironment()
            assert env.ci_build_id == "12345"

    def test_branch_from_github(self):
        """Should extract branch from GITHUB_REF_NAME."""
        with patch.dict(os.environ, {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REF_NAME": "feature/my-branch",
            "CI": "true",
        }, clear=True):
            env = CIEnvironment()
            assert env.branch == "feature/my-branch"


class TestCIValidation:
    """Test CI environment validation."""

    def test_warns_not_ci(self):
        """Should warn when not in a CI environment."""
        with patch.dict(os.environ, {}, clear=True):
            env = CIEnvironment()
            issues = env.validate()
            assert any("Not running in" in i for i in issues)

    def test_warns_no_record_key(self):
        """Should inform when no record key is set."""
        with patch.dict(os.environ, {"CI": "true"}, clear=True):
            env = CIEnvironment()
            issues = env.validate()
            assert any("CYPRESS_RECORD_KEY" in i for i in issues)
