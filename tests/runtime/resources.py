"""Check Linux server descriptor ownership over real TCP sessions and shutdown."""
import signal
import time
import unittest
from pathlib import Path

from registration import Peer, ServerTest


class Resources(ServerTest):
    def descriptors(self):
        descriptors = {}
        for entry in self.fd_dir.iterdir():
            try:
                descriptors[entry.name] = entry.readlink()
            except FileNotFoundError:
                continue  # The server closed this fd during the snapshot.
        return descriptors

    def await_baseline(self, baseline):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if self.descriptors() == baseline:
                return
            time.sleep(.01)
        self.assertEqual(self.descriptors(), baseline)

    def test_quit_eof_and_shutdown(self):
        self.fd_dir = Path("/proc") / str(self.server.pid) / "fd"
        witness = self.peer()
        witness.send("PASS demo", "NICK Witness", "USER w 0 * :Witness")
        witness.until(" 001 Witness ")
        baseline = self.descriptors()
        for index in range(24):
            guest = Peer(self.port)
            try:
                guest.send("PASS demo", "NICK Guest", "USER g 0 * :Guest", "JOIN #room")
                guest.until(" 366 Guest ")
                self.assertEqual(len(self.descriptors()), len(baseline) + 1)
                if index % 2 == 0:
                    guest.send("QUIT :done")
                    self.assertEqual(guest.reader.read(), b"")
            finally:
                guest.close()
            self.await_baseline(baseline)
        witness.send("PING :still-here")
        witness.until("PONG ircserv :still-here")
        self.server.send_signal(signal.SIGTERM)
        self.assertEqual(self.server.wait(timeout=5), 0)
        self.assertEqual(witness.reader.read(), b"")


if __name__ == "__main__":
    unittest.main()
