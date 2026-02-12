"""Tests for the Cypress binary cache manager."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.install.cache import BinaryCache


class TestBinaryCache:
    """Test BinaryCache functionality."""

    def test_resolve_from_env(self, tmp_path):
        """Should use CYPRESS_CACHE_FOLDER when set."""
        with patch.dict(os.environ, {"CYPRESS_CACHE_FOLDER": str(tmp_path)}):
            cache = BinaryCache()
            assert cache.cache_dir == tmp_path

    def test_has_version_false(self, tmp_path):
        """Should return False for non-existent version."""
        cache = BinaryCache(cache_dir=tmp_path)
        assert cache.has_version("13.0.0") is False

    def test_has_version_true(self, tmp_path):
        """Should detect version from directory name."""
        (tmp_path / "13.6.0").mkdir()
        cache = BinaryCache(cache_dir=tmp_path)
        assert cache.has_version("13.6.0") is True

    def test_list_versions(self, tmp_path):
        """Should list cached versions sorted newest first."""
        (tmp_path / "12.0.0").mkdir()
        (tmp_path / "13.6.0").mkdir()
        (tmp_path / "13.1.0").mkdir()
        cache = BinaryCache(cache_dir=tmp_path)
        versions = cache.list_versions()
        assert versions[0] == "13.6.0"

    def test_get_cache_key(self, tmp_path):
        """Should generate a deterministic cache key."""
        cache = BinaryCache(cache_dir=tmp_path)
        key = cache.get_cache_key()
        assert key.startswith("cypress-cache-")

    def test_ensure_directory(self, tmp_path):
        """Should create cache directory if it doesn't exist."""
        cache_dir = tmp_path / "new_cache"
        cache = BinaryCache(cache_dir=cache_dir)
        cache.ensure_directory()
        assert cache_dir.exists()

    def test_empty_cache_dir(self, tmp_path):
        """Empty cache dir should have no versions."""
        cache = BinaryCache(cache_dir=tmp_path)
        assert cache.list_versions() == []
