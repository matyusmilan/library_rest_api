"""A real uvicorn server in a subprocess, for the end-to-end tests.

The server starts from the real entry point (`asgi:app`) and gets its database from the
environment, exactly as in production. Nothing here imports `app`: the tests only talk to it
over HTTP. Its output goes to a log file, so a test can read what the process printed.
"""

import os
import signal
import socket
import subprocess  # nosec B404 - test infrastructure starts the project's own server
import sys
import time
from pathlib import Path

import httpx2

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STARTUP_TIMEOUT_SECONDS = 15
SHUTDOWN_TIMEOUT_SECONDS = 10


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Server:
    """One uvicorn process on a fixed port; `restart()` keeps the port and the database."""

    def __init__(self, database_path: Path, log_path: Path, **extra_env: str) -> None:
        self.database_path = database_path
        self.log_path = log_path
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self._extra_env = extra_env
        self._process: subprocess.Popen | None = None
        self.exit_code: int | None = None

    @property
    def log(self) -> str:
        return self.log_path.read_text() if self.log_path.exists() else ""

    def start(self) -> None:
        env = {
            **os.environ,
            "LIBRARY_DATABASE_URL": f"sqlite:///{self.database_path}",
            **self._extra_env,
        }
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "asgi:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
        ]
        with self.log_path.open("ab") as log:
            self._process = subprocess.Popen(  # nosec B603 - fixed command, no user input
                command, cwd=PROJECT_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
            )
        self._wait_until_ready()

    def stop(self) -> None:
        """Send SIGTERM, as a process manager would, and record the exit code."""
        if self._process is None:
            return
        if self._process.poll() is None:
            self._process.send_signal(signal.SIGTERM)
        try:
            self.exit_code = self._process.wait(timeout=SHUTDOWN_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self.exit_code = self._process.wait()
        self._process = None

    def restart(self) -> None:
        self.stop()
        self.start()

    def _wait_until_ready(self) -> None:
        deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            assert self._process is not None
            if self._process.poll() is not None:
                raise RuntimeError(f"The server exited during startup:\n{self.log}")
            try:
                if httpx2.get(f"{self.url}/health/ready", timeout=1).status_code == 200:
                    return
            except httpx2.TransportError:
                time.sleep(0.1)
        self.stop()
        raise RuntimeError(
            f"The server was not ready after {STARTUP_TIMEOUT_SECONDS}s:\n{self.log}"
        )
