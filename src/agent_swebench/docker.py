import logging
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import uuid
from types import FrameType, TracebackType


logger = logging.getLogger(__name__)


LABEL = "agent-smith"
TESTBED = "/testbed"
PULL_TIMEOUT = 600
COMMAND_TIMEOUT = 60


def _docker(*args: str, timeout: int = COMMAND_TIMEOUT) -> str:
    result = subprocess.run(["docker", *args], capture_output=True,
                            text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"docker {args[0]}: {result.stderr.strip()}")
    return result.stdout.strip()


def remove_old_containers() -> None:
    ids = _docker("ps", "-aq", "--filter", f"label={LABEL}").split()
    if ids:
        logger.info("Removing %d old container(s)", len(ids))
        _docker("rm", "-f", *ids)


def _on_sigterm(signum: int, frame: FrameType | None) -> None:
    raise SystemExit(128 + signum)


def install_signal_handler() -> None:
    signal.signal(signal.SIGTERM, _on_sigterm)


class DockerEnv:
    def __init__(self, image: str, eval_script: str) -> None:
        self.image = image
        self.eval_script = eval_script
        self.name = f"{LABEL}-{uuid.uuid4().hex[:8]}"
        self.script_path = ""
        self.started = False

    def start(self) -> None:
        try:
            _docker("image", "inspect", self.image)
        except RuntimeError:
            logger.info("Pulling %s", self.image)
            _docker("pull", self.image, timeout=PULL_TIMEOUT)
        _docker("run", "-d", "--name", self.name, "--label", LABEL,
                self.image, "sleep", "infinity")
        self.started = True
        fd, self.script_path = tempfile.mkstemp(suffix=".sh")
        with os.fdopen(fd, "w") as f:
            f.write(self.eval_script)
        logger.info("Started container %s", self.name)

    def server_command(self, server_file: str) -> str:
        return shlex.join([
            "env",
            f"TESTBED_PATH={TESTBED}",
            f"SWEBENCH_CONTAINER={self.name}",
            f"SWEBENCH_EVAL_SCRIPT={self.script_path}",
            sys.executable,
            server_file
        ])

    def stop(self) -> None:
        if self.started:
            self.started = False
            try:
                _docker("rm", "-f", self.name)
                logger.info("Removed container %s", self.name)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                logger.error("Cleanup failed: %s", e)
        if self.script_path:
            try:
                os.remove(self.script_path)
            except OSError:
                pass
            self.script_path = ""

    def __enter__(self) -> "DockerEnv":
        try:
            self.start()
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, exc_type: type[BaseException] | None,
                 exc: BaseException | None, tb: TracebackType | None) -> None:
        self.stop()
