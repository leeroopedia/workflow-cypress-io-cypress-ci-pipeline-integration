"""Tests for RunOptions validation and CLI argument generation."""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config.options import RunOptions


class TestRunOptionsValidation:
    """Test RunOptions.validate()."""

    def test_valid_defaults(self, tmp_path):
        """Default options with existing project dir should validate."""
        options = RunOptions(project=str(tmp_path))
        errors = options.validate()
        assert errors == []

    def test_invalid_project_dir(self):
        """Non-existent project directory should produce an error."""
        options = RunOptions(project="/nonexistent/path")
        errors = options.validate()
        assert any("does not exist" in e for e in errors)

    def test_parallel_without_record(self, tmp_path):
        """--parallel without --record should produce an error."""
        options = RunOptions(project=str(tmp_path), parallel=True, record=False)
        errors = options.validate()
        assert any("--parallel requires --record" in e for e in errors)

    def test_group_without_record(self, tmp_path):
        """--group without --record should produce an error."""
        options = RunOptions(project=str(tmp_path), group="e2e", record=False)
        errors = options.validate()
        assert any("--group requires --record" in e for e in errors)

    def test_record_with_env_key(self, tmp_path):
        """--record should pick up CYPRESS_RECORD_KEY from environment."""
        with patch.dict(os.environ, {"CYPRESS_RECORD_KEY": "test-key"}):
            options = RunOptions(project=str(tmp_path), record=True)
            errors = options.validate()
            assert options.key == "test-key"
            assert not any("record key" in e for e in errors)

    def test_record_without_key(self, tmp_path):
        """--record without any key should produce an error."""
        with patch.dict(os.environ, {}, clear=True):
            # Remove the env var if it exists
            env = dict(os.environ)
            env.pop("CYPRESS_RECORD_KEY", None)
            with patch.dict(os.environ, env, clear=True):
                options = RunOptions(project=str(tmp_path), record=True)
                errors = options.validate()
                assert any("record key" in e for e in errors)


class TestRunOptionsCLIArgs:
    """Test RunOptions.to_cli_args()."""

    def test_default_args(self):
        """Default options should produce minimal CLI args."""
        options = RunOptions(project="/app")
        args = options.to_cli_args()
        assert "--project" in args
        assert "/app" in args
        # Default browser is electron, so --browser should not appear
        assert "--browser" not in args

    def test_full_args(self):
        """All options set should produce complete CLI args."""
        options = RunOptions(
            project="/app",
            browser="chrome",
            spec="cypress/e2e/**/*.cy.ts",
            record=True,
            key="test-key",
            parallel=True,
            group="e2e-chrome",
            tag="nightly,smoke",
            ci_build_id="build-123",
            reporter="junit",
            quiet=True,
        )
        args = options.to_cli_args()

        assert "--browser" in args
        assert "chrome" in args
        assert "--spec" in args
        assert "--record" in args
        assert "--key" in args
        assert "--parallel" in args
        assert "--group" in args
        assert "--tag" in args
        assert "--ci-build-id" in args
        assert "--reporter" in args
        assert "--quiet" in args

    def test_auto_cancel(self):
        """auto_cancel_after_failures should appear in CLI args."""
        options = RunOptions(project="/app", auto_cancel_after_failures=5)
        args = options.to_cli_args()
        assert "--auto-cancel-after-failures" in args
        assert "5" in args


class TestRunOptionsEnvDict:
    """Test RunOptions.to_env_dict()."""

    def test_env_with_key(self):
        """Record key should be included in env dict."""
        options = RunOptions(key="my-key", ci_build_id="build-1")
        env = options.to_env_dict()
        assert env["CYPRESS_RECORD_KEY"] == "my-key"
        assert env["CYPRESS_CI_BUILD_ID"] == "build-1"

    def test_env_without_key(self):
        """Missing key should not appear in env dict."""
        options = RunOptions()
        env = options.to_env_dict()
        assert "CYPRESS_RECORD_KEY" not in env
