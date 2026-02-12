"""
Process and command utilities for spawning Cypress and managing subprocesses.

Mirrors the spawn patterns from cli/lib/exec/spawn.ts, handling platform-specific
stdio strategies, Xvfb requirements on Linux, and graceful process termination.
"""

import logging
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("cypress_ci.utils.process")


def run_command(
    command: List[str],
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    capture_output: bool = False,
    timeout: Optional[int] = None,
) -> subprocess.CompletedProcess:
    """Execute a command as a subprocess with CI-appropriate defaults.

    Args:
        command: Command and arguments to execute.
        cwd: Working directory for the command.
        env: Environment variables (merged with os.environ).
        capture_output: Whether to capture stdout/stderr.
        timeout: Maximum seconds to wait for the process.

    Returns:
        CompletedProcess with return code and optional output.

    Raises:
        subprocess.TimeoutExpired: If the command exceeds the timeout.
        FileNotFoundError: If the command executable is not found.
    """
    merged_env = {**os.environ, **(env or {})}

    logger.debug("Running command: %s", " ".join(command))
    logger.debug("Working directory: %s", cwd or os.getcwd())

    result = subprocess.run(
        command,
        cwd=cwd,
        env=merged_env,
        capture_output=capture_output,
        text=True,
        timeout=timeout,
    )

    if result.returncode != 0:
        logger.warning(
            "Command exited with code %d: %s", result.returncode, " ".join(command)
        )

    return result


def check_binary(binary_name: str = "cypress") -> Optional[str]:
    """Locate the Cypress binary on the system PATH or in common cache locations.

    Checks in order:
    1. npx resolution (node_modules/.bin/cypress)
    2. System PATH
    3. Default Cypress cache (~/.cache/Cypress/)

    Args:
        binary_name: Name of the binary to find.

    Returns:
        Absolute path to the binary, or None if not found.
    """
    # Check npx / node_modules
    npx_path = shutil.which("npx")
    if npx_path:
        try:
            result = subprocess.run(
                ["npx", "which", binary_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0 and result.stdout.strip():
                path = result.stdout.strip()
                logger.debug("Found %s via npx: %s", binary_name, path)
                return path
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass

    # Check system PATH
    system_path = shutil.which(binary_name)
    if system_path:
        logger.debug("Found %s on PATH: %s", binary_name, system_path)
        return system_path

    # Check default cache directory
    cache_dir = os.environ.get(
        "CYPRESS_CACHE_FOLDER",
        os.path.expanduser("~/.cache/Cypress"),
    )
    cache_path = Path(cache_dir)
    if cache_path.exists():
        versions = sorted(cache_path.iterdir(), reverse=True)
        for version_dir in versions:
            binary = version_dir / "Cypress" / binary_name
            if binary.exists():
                logger.debug("Found %s in cache: %s", binary_name, binary)
                return str(binary)

    logger.warning("Could not locate %s binary", binary_name)
    return None


def needs_xvfb() -> bool:
    """Determine if Xvfb is needed for headless execution.

    Xvfb is required on Linux when no display server is available.
    Mirrors the logic from cli/lib/exec/spawn.ts.

    Returns:
        True if Xvfb should be used.
    """
    if platform.system() != "Linux":
        return False

    display = os.environ.get("DISPLAY")
    if display:
        return False

    # No display set on Linux - Xvfb is needed
    logger.info("No DISPLAY set on Linux; Xvfb will be required")
    return True


def get_stdio_strategy() -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """Determine the appropriate stdio strategy for the current platform.

    Mirrors the getStdioStrategy from spawn.ts:
    - Windows: pipe everything
    - Linux without display: inherit stdout/stderr, pipe stderr for filtering
    - Default: inherit all

    Returns:
        Tuple of (stdin, stdout, stderr) values for subprocess.Popen.
    """
    system = platform.system()

    if system == "Windows":
        return (subprocess.PIPE, subprocess.PIPE, subprocess.PIPE)

    if system == "Linux" and needs_xvfb():
        return (None, None, subprocess.PIPE)

    return (None, None, None)
