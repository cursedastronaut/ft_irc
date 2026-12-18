"""Demonstrate complete P2P DCC file transfer, byte-for-byte check, and cancellations."""
import os
import re
import socket
import struct
import tempfile
import time
import unittest
from pathlib import Path

from irssi_session import IrssiSession
from registration import ServerTest

DCC_SEND_RE = re.compile(
    r"\x01DCC SEND (\S+) (\d+) (\d+) (\d+)\x01"
)


def register_peer(peer, nick, user="u"):
    peer.send("PASS demo", "NICK " + nick, "USER " + user + " 0 * :" + nick)
    peer.until(" 001 " + nick + " ")


def drain(peer, token):
    peer.send("PING :" + token)
    return peer.until(" PONG ircserv :" + token)


def assert_server_has_no_path_fds(test_case, pid, forbidden_substrings):
    fd_dir = Path("/proc") / str(pid) / "fd"
    if not fd_dir.is_dir():
        return
    for entry in fd_dir.iterdir():
        try:
            target = str(entry.readlink())
        except OSError:
            continue
        for forbidden in forbidden_substrings:
            test_case.assertNotIn(forbidden, target,
                                  "ircserv unexpectedly opened transfer path: " + target)


class FileTransferDemo(ServerTest):
    def test_irssi_complete_file_transfer_byte_for_byte(self):
        alice = IrssiSession(self, "Alice")
        alice.received(" 001 Alice ")
        bob = IrssiSession(self, "Bob")
        bob.received(" 001 Bob ")

        cwd_before = sorted(os.listdir("."))
        marker = b"FT_IRC_P2P_ONLY_PAYLOAD_MARKER_987654321"
        fixture_bytes = (
            b"ft_irc DCC P2P binary+text fixture\r\n"
            + marker + b"\n"
            + bytes(range(256)) * 32
            + b"\x01embedded-ctcp-byte\x00nul-byte\r\nEND\n"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "fixture.bin"
            dl_dir = tmp / "downloads"
            dl_dir.mkdir()
            sentinel = tmp / "server_untouched.txt"
            src.write_bytes(fixture_bytes)
            sentinel.write_bytes(b"keep-me-intact")
            sentinel_mtime = sentinel.stat().st_mtime_ns

            alice.send("/set dcc_own_ip 127.0.0.1")
            bob.send("/set dcc_download_path " + str(dl_dir))
            bob.send("/quote PING :bob-ready")
            bob.received(" PONG ircserv :bob-ready")

            alice.send("/dcc send Bob " + str(src))
            offer = bob.received("\x01DCC SEND fixture.bin ")
            match = DCC_SEND_RE.search(offer)
            self.assertIsNotNone(match, offer)
            self.assertEqual(match.group(1), "fixture.bin")
            self.assertEqual(int(match.group(4)), len(fixture_bytes))

            bob.send("/dcc get Alice")
            received = dl_dir / "fixture.bin"
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if received.exists() and received.stat().st_size == len(fixture_bytes):
                    if received.read_bytes() == fixture_bytes:
                        break
                time.sleep(0.05)

            self.assertTrue(received.exists(), "Downloaded file was never created")
            self.assertEqual(received.read_bytes(), fixture_bytes,
                             "Transferred bytes differ from source fixture")

            # Verify ircserv never opened the fixture or download directory and no bytes crossed IRC.
            assert_server_has_no_path_fds(self, self.server.pid,
                                          [str(tmp), "fixture.bin", str(dl_dir)])
            alice.send("/msg Bob transfer verified")
            bob.received(" PRIVMSG Bob :transfer verified")
            bob.send("/msg Alice byte-for-byte ok")
            alice.received(" PRIVMSG Alice :byte-for-byte ok")
            alice.send("/quote PING :post-transfer-a")
            alice.received(" PONG ircserv :post-transfer-a")
            bob.send("/quote PING :post-transfer-b")
            bob.received(" PONG ircserv :post-transfer-b")

            self.assertNotIn(marker.decode("ascii"), alice.log.read_text(errors="replace"))
            self.assertNotIn(marker.decode("ascii"), bob.log.read_text(errors="replace"))
            self.assertEqual(sentinel.read_bytes(), b"keep-me-intact")
            self.assertEqual(sentinel.stat().st_mtime_ns, sentinel_mtime)
            self.assertEqual(sorted(os.listdir(".")), cwd_before)

    def test_irssi_cancel_before_accept_keeps_sessions_healthy(self):
        alice = IrssiSession(self, "Alice")
        alice.received(" 001 Alice ")
        bob = IrssiSession(self, "Bob")
        bob.received(" 001 Bob ")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "cancel_before.bin"
            dl_dir = tmp / "downloads"
            dl_dir.mkdir()
            src.write_bytes(b"cancel before accept payload\n" * 32)

            alice.send("/set dcc_own_ip 127.0.0.1")
            bob.send("/set dcc_download_path " + str(dl_dir))
            bob.send("/quote PING :ready-cancel")
            bob.received(" PONG ircserv :ready-cancel")

            alice.send("/dcc send Bob " + str(src))
            bob.received("\x01DCC SEND cancel_before.bin ")

            # Bob cancels before accepting; Irssi sends private NOTICE DCC REJECT SEND.
            bob.send("/dcc close get Alice")
            reject = alice.received("\x01DCC REJECT SEND cancel_before.bin\x01")
            self.assertIn(" NOTICE Alice :", reject)
            self.assertFalse((dl_dir / "cancel_before.bin").exists())

            # Chat and keepalive must stay healthy on both sessions with zero 421 error.
            alice.send("/msg Bob chat after pre-accept cancel")
            bob.received(" PRIVMSG Bob :chat after pre-accept cancel")
            bob.send("/msg Alice confirmed alive")
            alice.received(" PRIVMSG Alice :confirmed alive")
            alice.send("/quote PING :after-pre-cancel-a")
            alice.received(" PONG ircserv :after-pre-cancel-a")
            bob.send("/quote PING :after-pre-cancel-b")
            bob.received(" PONG ircserv :after-pre-cancel-b")
            self.assertNotIn(" 421 Bob NOTICE ", bob.log.read_text(errors="replace"))

    def test_mid_flight_cancellation_and_server_isolation(self):
        alice = IrssiSession(self, "Alice")
        alice.received(" 001 Alice ")
        bob = self.peer()
        register_peer(bob, "Bob", "bo")

        cwd_before = sorted(os.listdir("."))
        total_size = 256 * 1024
        fixture_bytes = bytes((i * 31 + 7) % 256 for i in range(total_size))

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            src = tmp / "midflight.bin"
            sentinel = tmp / "untouched_midflight.txt"
            src.write_bytes(fixture_bytes)
            sentinel.write_bytes(b"still-untouched")
            sentinel_mtime = sentinel.stat().st_mtime_ns

            alice.send("/set dcc_own_ip 127.0.0.1")
            alice.send("/quote PING :alice-ready")
            alice.received(" PONG ircserv :alice-ready")
            alice.send("/dcc send Bob " + str(src))
            alice.send("/quote PING :alice-sent")
            alice.received(" PONG ircserv :alice-sent")
            lines = bob.until("\x01DCC SEND midflight.bin ")
            offer_line = lines[-1]
            match = DCC_SEND_RE.search(offer_line)
            self.assertIsNotNone(match, offer_line)
            filename, ip_u32, port_str, size_str = match.groups()
            self.assertEqual(filename, "midflight.bin")
            self.assertEqual(int(size_str), total_size)

            host = socket.inet_ntoa(struct.pack("!I", int(ip_u32)))
            port = int(port_str)
            self.assertEqual(host, "127.0.0.1")

            # Connect directly to Irssi's P2P DCC listener, read a partial prefix, ACK it, then abort mid-flight.
            received_chunks = bytearray()
            with socket.create_connection((host, port), timeout=5) as data_sock:
                chunk = data_sock.recv(4096)
                self.assertTrue(len(chunk) > 0, "Expected initial P2P bytes from Irssi sender")
                received_chunks.extend(chunk)
                self.assertLess(len(received_chunks), total_size)
                self.assertEqual(bytes(received_chunks), fixture_bytes[:len(received_chunks)])
                assert_server_has_no_path_fds(self, self.server.pid, [str(tmp), "midflight.bin"])
                data_sock.sendall(struct.pack("!I", len(received_chunks)))
                # Closing data_sock here aborts the transfer mid-flight.

            # Also notify sender over IRC and ensure sender cleans up cleanly.
            bob.send("NOTICE Alice :\x01DCC REJECT SEND midflight.bin\x01")
            alice.received("\x01DCC REJECT SEND midflight.bin\x01")
            alice.send("/dcc close send Bob")

            # Both IRC sessions must still pass chat (PRIVMSG) and keepalive (PING/PONG).
            bob.send("PRIVMSG Alice :chat works after mid-flight abort")
            alice.received(" PRIVMSG Alice :chat works after mid-flight abort")
            alice.send("/msg Bob reply after mid-flight abort")
            alice.send("/quote PING :after-midflight-a")
            alice.received(" PONG ircserv :after-midflight-a")
            bob.until(" PRIVMSG Bob :reply after mid-flight abort")
            drain(bob, "after-midflight-b")

            self.assertIsNone(self.server.poll())
            self.assertEqual(sentinel.read_bytes(), b"still-untouched")
            self.assertEqual(sentinel.stat().st_mtime_ns, sentinel_mtime)
            self.assertEqual(sorted(os.listdir(".")), cwd_before)


if __name__ == "__main__":
    unittest.main()
