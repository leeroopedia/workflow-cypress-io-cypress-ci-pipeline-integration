"""
Cypress binary cache management for CI environments.

Handles cache directory discovery, validation, and cleanup. In CI pipelines,
caching the Cypress binary between runs avoids repeated downloads and
significantly reduces pipeline setup time.

Reference: cli/lib/tasks/install.ts (downloadAndUnzip, cache verification)
"""

import hashlib
import json
import logging
import os
import platform
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger("cypress_ci.install.cache")

# Default cache locations per platform
_DEFAULT_CACHE_DIRS = {
    "Linux": "~/.cache/Cypress",
    "Darwin": "~/Library/Caches/Cypress",
    "Windows": "~/AppData/Local/Cypress/Cache",
}


@dataclass
class CachedBinary:
    """Represents a cached Cypress binary installation."""

    version: str
    path: Path
    verified: bool = False
    size_bytes: int = 0


@dataclass
class BinaryCache:
    """Manages the Cypress binary cache directory.

    Supports the CYPRESS_CACHE_FOLDER environment variable for custom cache
    locations, which is common in CI environments with mounted volumes or
    shared caches.

    Attributes:
        cache_dir: Path to the cache directory.
        cached_versions: Dictionary of version -> CachedBinary.
    """

    cache_dir: Path = field(default_factory=lambda: Path(""))
    cached_versions: Dict[str, CachedBinary] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.cache_dir or str(self.cache_dir) == "":
            self.cache_dir = self._resolve_cache_dir()
        self._scan_cache()

    @staticmethod
    def _resolve_cache_dir() -> Path:
        """Resolve the Cypress cache directory from environment or defaults.

        Priority:
        1. CYPRESS_CACHE_FOLDER environment variable
        2. Platform-specific default location

        Returns:
            Path to the cache directory.
        """
        env_dir = os.environ.get("CYPRESS_CACHE_FOLDER")
        if env_dir:
            path = Path(env_dir).expanduser()
            logger.info("Using custom cache directory: %s", path)
            return path

        system = platform.system()
        default = _DEFAULT_CACHE_DIRS.get(system, "~/.cache/Cypress")
        path = Path(default).expanduser()
        logger.debug("Using default cache directory for %s: %s", system, path)
        return path

    def _scan_cache(self) -> None:
        """Scan the cache directory for installed Cypress versions."""
        if not self.cache_dir.exists():
            logger.debug("Cache directory does not exist: %s", self.cache_dir)
            return

        for entry in self.cache_dir.iterdir():
            if entry.is_dir() and self._is_version_dir(entry):
                version = entry.name
                binary = CachedBinary(
                    version=version,
                    path=entry,
                    size_bytes=self._dir_size(entry),
                )
                self.cached_versions[version] = binary
                logger.debug("Found cached version %s at %s", version, entry)

    @staticmethod
    def _is_version_dir(path: Path) -> bool:
        """Check if a directory looks like a Cypress version directory."""
        parts = path.name.split(".")
        return len(parts) >= 2 and parts[0].isdigit()

    @staticmethod
    def _dir_size(path: Path) -> int:
        """Calculate the total size of a directory in bytes."""
        total = 0
        try:
            for f in path.rglob("*"):
                if f.is_file():
                    total += f.stat().st_size
        except OSError:
            pass
        return total

    def has_version(self, version: str) -> bool:
        """Check if a specific version is cached.

        Args:
            version: Semantic version string (e.g., '13.6.0').

        Returns:
            True if the version directory exists in the cache.
        """
        return version in self.cached_versions

    def get_version_path(self, version: str) -> Optional[Path]:
        """Get the path to a cached version.

        Args:
            version: Semantic version string.

        Returns:
            Path to the version directory, or None if not cached.
        """
        cached = self.cached_versions.get(version)
        return cached.path if cached else None

    def get_cache_key(self) -> str:
        """Generate a cache key for CI caching systems.

        The key includes the OS, architecture, and a hash of the cached
        versions, which CI systems can use to restore/save caches.

        Returns:
            String suitable for use as a CI cache key.
        """
        system = platform.system().lower()
        arch = platform.machine()
        versions = sorted(self.cached_versions.keys())
        content = f"{system}-{arch}-{json.dumps(versions)}"
        digest = hashlib.md5(content.encode()).hexdigest()[:12]
        return f"cypress-cache-{system}-{arch}-{digest}"

    def list_versions(self) -> List[str]:
        """List all cached Cypress versions, sorted newest first.

        Returns:
            List of version strings.
        """
        return sorted(self.cached_versions.keys(), reverse=True)

    def ensure_directory(self) -> Path:
        """Ensure the cache directory exists, creating it if necessary.

        Returns:
            Path to the cache directory.

        Raises:
            PermissionError: If the directory cannot be created.
        """
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Cache directory ready: %s", self.cache_dir)
        return self.cache_dir

    def clear_version(self, version: str) -> bool:
        """Remove a specific version from the cache.

        Args:
            version: Version to remove.

        Returns:
            True if the version was found and removed.
        """
        cached = self.cached_versions.pop(version, None)
        if cached is None:
            return False

        import shutil

        try:
            shutil.rmtree(cached.path)
            logger.info("Removed cached version %s", version)
            return True
        except OSError as e:
            logger.error("Failed to remove cached version %s: %s", version, e)
            return False
