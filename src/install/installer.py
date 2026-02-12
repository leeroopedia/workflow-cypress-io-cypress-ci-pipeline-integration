"""
Cypress binary installer for CI environments.

Handles the full installation flow: version resolution, download, extraction,
and verification. Mirrors the logic from cli/lib/tasks/install.ts with
CI-specific optimizations like cache-first resolution and force-reinstall support.

Reference: cli/lib/tasks/install.ts:L195-369 (install.start)
"""

import logging
import os
import platform
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .cache import BinaryCache

logger = logging.getLogger("cypress_ci.install.installer")

# Supported OS/architecture combinations
SUPPORTED_PLATFORMS = {
    "linux-x64",
    "linux-arm64",
    "darwin-x64",
    "darwin-arm64",
    "win32-x64",
    "win32-arm64",
}


@dataclass
class InstallOptions:
    """Options controlling the Cypress installation process.

    Attributes:
        version: Cypress version to install (None = use package.json).
        force: Force reinstall even if already cached.
        cache_folder: Custom cache directory path.
        install_binary: Custom binary URL or path (CYPRESS_INSTALL_BINARY).
        verify_timeout: Timeout in seconds for binary verification.
    """

    version: Optional[str] = None
    force: bool = False
    cache_folder: Optional[str] = None
    install_binary: Optional[str] = None
    verify_timeout: int = 30


@dataclass
class InstallResult:
    """Result of a Cypress installation attempt.

    Attributes:
        success: Whether installation completed successfully.
        version: Installed version string.
        path: Path to the installed binary.
        from_cache: Whether the binary was restored from cache.
        message: Human-readable status message.
    """

    success: bool
    version: str = ""
    path: str = ""
    from_cache: bool = False
    message: str = ""


class CypressInstaller:
    """Manages Cypress binary installation in CI environments.

    Handles the complete installation lifecycle:
    1. Resolve target version from options, env vars, or package.json
    2. Check cache for existing installation
    3. Download and extract if needed
    4. Verify the installed binary
    5. Report installation status

    Example:
        >>> installer = CypressInstaller()
        >>> result = installer.install(InstallOptions(version="13.6.0"))
        >>> print(result.message)
        Cypress 13.6.0 installed successfully
    """

    def __init__(self, project_dir: Optional[str] = None) -> None:
        self.project_dir = Path(project_dir or os.getcwd())
        self.cache = BinaryCache()

    def get_current_platform(self) -> str:
        """Detect the current OS and architecture combination.

        Returns:
            Platform string (e.g., 'linux-x64', 'darwin-arm64').

        Raises:
            RuntimeError: If the current platform is not supported.
        """
        system_map = {
            "Linux": "linux",
            "Darwin": "darwin",
            "Windows": "win32",
        }
        arch_map = {
            "x86_64": "x64",
            "AMD64": "x64",
            "aarch64": "arm64",
            "arm64": "arm64",
        }

        system = system_map.get(platform.system())
        arch = arch_map.get(platform.machine())

        if not system or not arch:
            raise RuntimeError(
                f"Unsupported platform: {platform.system()}-{platform.machine()}"
            )

        platform_id = f"{system}-{arch}"
        if platform_id not in SUPPORTED_PLATFORMS:
            raise RuntimeError(f"Unsupported platform: {platform_id}")

        return platform_id

    def resolve_version(self, options: InstallOptions) -> str:
        """Determine which Cypress version to install.

        Resolution order:
        1. Explicit version in options
        2. CYPRESS_INSTALL_BINARY environment variable (if it's a version string)
        3. Version from project's package.json

        Args:
            options: Installation options.

        Returns:
            Version string to install.

        Raises:
            RuntimeError: If no version can be determined.
        """
        if options.version:
            logger.info("Using explicit version: %s", options.version)
            return options.version

        env_binary = os.environ.get("CYPRESS_INSTALL_BINARY", "")
        if env_binary and env_binary != "0" and not env_binary.startswith(("/", "http")):
            logger.info("Using version from CYPRESS_INSTALL_BINARY: %s", env_binary)
            return env_binary

        # Try to read from package.json
        pkg_json = self.project_dir / "package.json"
        if pkg_json.exists():
            import json

            with open(pkg_json) as f:
                pkg = json.load(f)

            for deps_key in ("devDependencies", "dependencies"):
                deps = pkg.get(deps_key, {})
                if "cypress" in deps:
                    version = deps["cypress"].lstrip("^~>=<")
                    logger.info("Resolved version from package.json: %s", version)
                    return version

        raise RuntimeError(
            "Could not determine Cypress version. Specify --version or add "
            "cypress to your package.json dependencies."
        )

    def install(self, options: Optional[InstallOptions] = None) -> InstallResult:
        """Install Cypress binary for the current environment.

        Args:
            options: Installation options. Defaults to InstallOptions().

        Returns:
            InstallResult with status and details.
        """
        options = options or InstallOptions()

        # Check for skip flag
        if os.environ.get("CYPRESS_INSTALL_BINARY") == "0":
            logger.info("Skipping Cypress binary installation (CYPRESS_INSTALL_BINARY=0)")
            return InstallResult(
                success=True,
                message="Installation skipped (CYPRESS_INSTALL_BINARY=0)",
            )

        try:
            self.get_current_platform()
        except RuntimeError as e:
            return InstallResult(success=False, message=str(e))

        try:
            version = self.resolve_version(options)
        except RuntimeError as e:
            return InstallResult(success=False, message=str(e))

        # Check cache unless force-reinstalling
        if not options.force and self.cache.has_version(version):
            cache_path = self.cache.get_version_path(version)
            logger.info("Cypress %s found in cache at %s", version, cache_path)
            return InstallResult(
                success=True,
                version=version,
                path=str(cache_path),
                from_cache=True,
                message=f"Cypress {version} restored from cache",
            )

        # Run npm install / npx cypress install
        logger.info("Installing Cypress %s...", version)
        return self._run_install(version, options)

    def _run_install(self, version: str, options: InstallOptions) -> InstallResult:
        """Execute the actual installation via npm/npx.

        Args:
            version: Version to install.
            options: Installation options.

        Returns:
            InstallResult with outcome.
        """
        env = dict(os.environ)

        if options.cache_folder:
            env["CYPRESS_CACHE_FOLDER"] = options.cache_folder

        # Use npx cypress install for targeted binary installation
        cmd = ["npx", "cypress", "install"]
        if options.force:
            cmd.append("--force")

        try:
            result = subprocess.run(
                cmd,
                cwd=str(self.project_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=600,  # 10 minute timeout for download
            )

            if result.returncode == 0:
                logger.info("Cypress %s installed successfully", version)
                return InstallResult(
                    success=True,
                    version=version,
                    message=f"Cypress {version} installed successfully",
                )
            else:
                error_msg = result.stderr.strip() or result.stdout.strip()
                logger.error("Installation failed: %s", error_msg)
                return InstallResult(
                    success=False,
                    version=version,
                    message=f"Installation failed: {error_msg}",
                )

        except subprocess.TimeoutExpired:
            return InstallResult(
                success=False,
                version=version,
                message="Installation timed out after 600 seconds",
            )
        except FileNotFoundError:
            return InstallResult(
                success=False,
                version=version,
                message="npx not found. Ensure Node.js and npm are installed.",
            )

    def verify(self) -> bool:
        """Verify the Cypress binary is installed and functional.

        Runs 'npx cypress verify' to check binary integrity.

        Returns:
            True if verification passes.
        """
        logger.info("Verifying Cypress installation...")
        try:
            result = subprocess.run(
                ["npx", "cypress", "verify"],
                cwd=str(self.project_dir),
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode == 0:
                logger.info("Cypress verification passed")
                return True
            else:
                logger.error("Cypress verification failed: %s", result.stderr.strip())
                return False
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            logger.error("Cypress verification error: %s", e)
            return False
