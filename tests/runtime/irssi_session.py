"""Drive an isolated Irssi process and read incoming messages from its raw log."""
import os
import tempfile
import time
from pathlib import Path

import pexpect


class IrssiSession:
    def __init__(self, case, nick):
        home = tempfile.TemporaryDirectory()
        case.addCleanup(home.cleanup)
        self.log = Path(home.name) / "wire"
        self.client = pexpect.spawn(
            os.environ.get("IRSSI", "irssi"),
            ["--home=" + home.name, "-c", "127.0.0.1", "-p", str(case.port),
             "-w", "demo", "-n", nick],
            env=dict(os.environ, TERM="xterm"), encoding="utf-8",
            codec_errors="replace", dimensions=(40, 140))
        case.addCleanup(self.client.close, True)

    def send(self, command):
        self.client.send(command + "\r")

    def received(self, fragment):
        deadline = time.monotonic() + 20
        lines = []
        while time.monotonic() < deadline:
            self.send("/rawlog save " + str(self.log))
            try:
                self.client.read_nonblocking(32768, timeout=.2)
            except pexpect.TIMEOUT:
                pass
            if self.log.exists():
                lines = self.log.read_text(errors="replace").splitlines()
                for line in lines:
                    if line.startswith(">>") and fragment in line:
                        return line
            time.sleep(.15)
        raise AssertionError("Missing %r in raw log:\n%s" % (fragment, "\n".join(lines)))
