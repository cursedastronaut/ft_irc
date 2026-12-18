"""Verify ircserv transport responsiveness, zero FD leaks, and clean shutdown during DCC P2P transfers."""
import hashlib
import os
import signal
import socket
import struct
import threading
import time
import unittest
from pathlib import Path

from registration import Peer, ServerTest

LOOPBACK_IP = "127.0.0.1"
LOOPBACK_U32 = struct.unpack("!I", socket.inet_aton(LOOPBACK_IP))[0]
RTT_LIMIT_SEC = 0.5
CHUNK_SIZE = 16384


def register_peer(peer, nick, user="u"):
    peer.send("PASS demo", "NICK " + nick, "USER " + user + " 0 * :" + nick)
    peer.until(" 001 " + nick + " ")


def ping_rtt(peer, token):
    start = time.monotonic()
    peer.send("PING :" + token)
    lines = peer.until(" PONG ircserv :" + token)
    return time.monotonic() - start, lines


def parse_dcc_send(line):
    marker = "\x01DCC SEND "
    pos = line.find(marker)
    if pos < 0 or not line.endswith("\x01"):
        raise AssertionError("Not a DCC SEND line: " + repr(line))
    fields = line[pos + len(marker):-1].split()
    if len(fields) != 4:
        raise AssertionError("Unexpected DCC SEND fields: " + repr(fields))
    filename, ip_str, port_str, size_str = fields
    ip_addr = socket.inet_ntoa(struct.pack("!I", int(ip_str)))
    return filename, ip_addr, int(port_str), int(size_str)


def recv_exact(sock, count):
    chunks = []
    remaining = count
    while remaining > 0:
        data = sock.recv(remaining)
        if not data:
            raise EOFError("Unexpected EOF on P2P socket")
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


class TransferResponsiveness(ServerTest):
    def server_fds(self):
        fd_dir = Path("/proc") / str(self.server.pid) / "fd"
        descriptors = {}
        for entry in fd_dir.iterdir():
            try:
                descriptors[entry.name] = entry.readlink()
            except FileNotFoundError:
                continue  # The server closed this fd during the snapshot.
        return descriptors

    def await_fds(self, expected, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.server_fds() == expected:
                return
            time.sleep(0.01)
        self.assertEqual(self.server_fds(), expected)

    def assert_chat_and_ping_responsive(self, chatter_a, chatter_b, room, step):
        token_a = "ping-a-" + str(step)
        token_b = "ping-b-" + str(step)
        rtt_a, _ = ping_rtt(chatter_a, token_a)
        rtt_b, _ = ping_rtt(chatter_b, token_b)
        self.assertLess(rtt_a, RTT_LIMIT_SEC, "PING RTT degraded for ChatterA")
        self.assertLess(rtt_b, RTT_LIMIT_SEC, "PING RTT degraded for ChatterB")

        chan_msg = "chan-live-" + str(step)
        priv_msg = "priv-live-" + str(step)
        t0 = time.monotonic()
        chatter_a.send("PRIVMSG " + room + " :" + chan_msg,
                       "PRIVMSG ChatterB :" + priv_msg)
        _, b_lines = ping_rtt(chatter_b, "chat-sync-" + str(step))
        chat_rtt = time.monotonic() - t0
        self.assertLess(chat_rtt, RTT_LIMIT_SEC, "Chat delivery RTT degraded")
        self.assertIn(":ChatterA!ca@ircserv PRIVMSG " + room + " :" + chan_msg, b_lines)
        self.assertIn(":ChatterA!ca@ircserv PRIVMSG ChatterB :" + priv_msg, b_lines)

    def test_chat_and_keepalive_stay_responsive_during_active_p2p_transfer(self):
        sender = self.peer()
        receiver = self.peer()
        chatter_a = self.peer()
        chatter_b = self.peer()
        register_peer(sender, "Sender", "sn")
        register_peer(receiver, "Receiver", "rc")
        register_peer(chatter_a, "ChatterA", "ca")
        register_peer(chatter_b, "ChatterB", "cb")

        for peer in (sender, receiver, chatter_a, chatter_b):
            peer.send("JOIN #live")
            peer.until(" 366 ")
        for peer, tag in ((sender, "s0"), (receiver, "r0"),
                          (chatter_a, "a0"), (chatter_b, "b0")):
            ping_rtt(peer, tag)

        baseline_fds = self.server_fds()
        payload = bytes((i * 37 + 13) % 256 for i in range(CHUNK_SIZE * 16))
        expected_digest = hashlib.sha256(payload).hexdigest()

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind((LOOPBACK_IP, 0))
        listener.listen(1)
        listener.settimeout(3.0)
        self.addCleanup(listener.close)
        dcc_port = listener.getsockname()[1]

        offer = "\x01DCC SEND fixture.bin %d %d %d\x01" % (
            LOOPBACK_U32, dcc_port, len(payload))
        sender.send("PRIVMSG Receiver :" + offer)
        offer_lines = receiver.until("\x01DCC SEND fixture.bin ")
        fname, peer_ip, peer_port, peer_size = parse_dcc_send(offer_lines[-1])
        self.assertEqual((fname, peer_ip, peer_port, peer_size),
                         ("fixture.bin", LOOPBACK_IP, dcc_port, len(payload)))

        # Direct P2P TCP handshake must allocate zero server-owned FDs.
        recv_sock = socket.create_connection((peer_ip, peer_port), timeout=3.0)
        self.addCleanup(recv_sock.close)
        send_sock, _ = listener.accept()
        send_sock.settimeout(3.0)
        self.addCleanup(send_sock.close)
        self.assertEqual(self.server_fds(), baseline_fds)

        received = bytearray()
        offset = 0
        chunk_index = 0
        while offset < len(payload):
            chunk = payload[offset:offset + CHUNK_SIZE]
            send_sock.sendall(chunk)
            got = recv_exact(recv_sock, len(chunk))
            received.extend(got)
            offset += len(chunk)
            # Standard 4-byte big-endian cumulative DCC ACK.
            recv_sock.sendall(struct.pack("!I", offset & 0xFFFFFFFF))
            ack = struct.unpack("!I", recv_exact(send_sock, 4))[0]
            self.assertEqual(ack, offset & 0xFFFFFFFF)

            # Interleave real IRC chat and keepalive while the transfer is active.
            self.assert_chat_and_ping_responsive(chatter_a, chatter_b, "#live", chunk_index)
            rtt_s, s_lines = ping_rtt(sender, "sender-mid-" + str(chunk_index))
            rtt_r, r_lines = ping_rtt(receiver, "recv-mid-" + str(chunk_index))
            self.assertLess(rtt_s, RTT_LIMIT_SEC)
            self.assertLess(rtt_r, RTT_LIMIT_SEC)
            self.assertIn(":ChatterA!ca@ircserv PRIVMSG #live :chan-live-" + str(chunk_index),
                          s_lines)
            self.assertIn(":ChatterA!ca@ircserv PRIVMSG #live :chan-live-" + str(chunk_index),
                          r_lines)
            self.assertEqual(self.server_fds(), baseline_fds)
            chunk_index += 1

        send_sock.close()
        recv_sock.close()
        listener.close()

        self.assertEqual(bytes(received), payload)
        self.assertEqual(hashlib.sha256(received).hexdigest(), expected_digest)
        self.assertEqual(self.server_fds(), baseline_fds)

    def test_cancelled_transfers_and_midflight_shutdown_leak_zero_fds(self):
        sender = self.peer()
        receiver = self.peer()
        chatter_a = self.peer()
        chatter_b = self.peer()
        register_peer(sender, "Sender", "sn")
        register_peer(receiver, "Receiver", "rc")
        register_peer(chatter_a, "ChatterA", "ca")
        register_peer(chatter_b, "ChatterB", "cb")

        for peer in (chatter_a, chatter_b):
            peer.send("JOIN #watch")
            peer.until(" 366 ")
        ping_rtt(chatter_a, "w0")
        ping_rtt(chatter_b, "w1")
        baseline_fds = self.server_fds()

        # 1. Pre-accept rejection via NOTICE DCC REJECT.
        for idx in range(4):
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                listener.bind((LOOPBACK_IP, 0))
                listener.listen(1)
                port = listener.getsockname()[1]
                sender.send("PRIVMSG Receiver :\x01DCC SEND reject%d.bin %d %d 65536\x01"
                            % (idx, LOOPBACK_U32, port))
                receiver.until("\x01DCC SEND reject%d.bin " % idx)
                receiver.send("NOTICE Sender :\x01DCC REJECT SEND reject%d.bin\x01" % idx)
                _, r_lines = ping_rtt(receiver, "rej-check-" + str(idx))
                self.assertFalse(any(" 421 " in line for line in r_lines), r_lines)
                sender.until(" NOTICE Sender :\x01DCC REJECT SEND reject%d.bin\x01" % idx)
            finally:
                listener.close()
            self.assertEqual(self.server_fds(), baseline_fds)
            self.assert_chat_and_ping_responsive(chatter_a, chatter_b, "#watch", "rej-" + str(idx))

        # 2. Mid-flight P2P cancellations (receiver drop, then sender drop).
        for drop_side in ("receiver", "sender"):
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.bind((LOOPBACK_IP, 0))
            listener.listen(1)
            listener.settimeout(3.0)
            recv_sock = None
            send_sock = None
            try:
                port = listener.getsockname()[1]
                sender.send("PRIVMSG Receiver :\x01DCC SEND abort_%s.bin %d %d 131072\x01"
                            % (drop_side, LOOPBACK_U32, port))
                receiver.until("\x01DCC SEND abort_%s.bin " % drop_side)
                recv_sock = socket.create_connection((LOOPBACK_IP, port), timeout=3.0)
                send_sock, _ = listener.accept()
                send_sock.settimeout(3.0)

                send_sock.sendall(b"X" * CHUNK_SIZE)
                self.assertEqual(len(recv_exact(recv_sock, CHUNK_SIZE)), CHUNK_SIZE)
                recv_sock.sendall(struct.pack("!I", CHUNK_SIZE))
                self.assertEqual(struct.unpack("!I", recv_exact(send_sock, 4))[0], CHUNK_SIZE)

                # Abruptly cancel mid-flight on the chosen side.
                if drop_side == "receiver":
                    recv_sock.close()
                    recv_sock = None
                    receiver.send("NOTICE Sender :\x01DCC REJECT SEND abort_receiver.bin\x01")
                    sender.until(" NOTICE Sender :\x01DCC REJECT SEND abort_receiver.bin\x01")
                else:
                    send_sock.close()
                    send_sock = None
                    sender.send("NOTICE Receiver :\x01DCC REJECT GET abort_sender.bin\x01")
                    receiver.until(" NOTICE Receiver :\x01DCC REJECT GET abort_sender.bin\x01")
            finally:
                if recv_sock is not None:
                    recv_sock.close()
                if send_sock is not None:
                    send_sock.close()
                listener.close()
            self.assertEqual(self.server_fds(), baseline_fds)
            self.assert_chat_and_ping_responsive(chatter_a, chatter_b, "#watch", drop_side)

        # 3. Transient IRC client drops both P2P and IRC sockets abruptly mid-transfer.
        for idx in range(4):
            temp_peer = Peer(self.port)
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            recv_sock = None
            send_sock = None
            try:
                register_peer(temp_peer, "Temp" + str(idx), "tp")
                self.assertEqual(len(self.server_fds()), len(baseline_fds) + 1)
                listener.bind((LOOPBACK_IP, 0))
                listener.listen(1)
                listener.settimeout(3.0)
                port = listener.getsockname()[1]
                temp_peer.send("PRIVMSG Receiver :\x01DCC SEND drop%d.bin %d %d 65536\x01"
                               % (idx, LOOPBACK_U32, port))
                receiver.until("\x01DCC SEND drop%d.bin " % idx)
                recv_sock = socket.create_connection((LOOPBACK_IP, port), timeout=3.0)
                send_sock, _ = listener.accept()
                send_sock.settimeout(3.0)
                send_sock.sendall(b"Z" * 4096)
                self.assertEqual(len(recv_exact(recv_sock, 4096)), 4096)
            finally:
                if recv_sock is not None:
                    recv_sock.close()
                if send_sock is not None:
                    send_sock.close()
                listener.close()
                temp_peer.close()
            self.await_fds(baseline_fds)
            self.assert_chat_and_ping_responsive(chatter_a, chatter_b, "#watch", "drop-" + str(idx))

        # 4. SIGTERM while a P2P transfer socket is still open must not hang shutdown.
        open_listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        open_listener.bind((LOOPBACK_IP, 0))
        open_listener.listen(1)
        open_listener.settimeout(3.0)
        self.addCleanup(open_listener.close)
        open_port = open_listener.getsockname()[1]
        sender.send("PRIVMSG Receiver :\x01DCC SEND inflight.bin %d %d 65536\x01"
                    % (LOOPBACK_U32, open_port))
        receiver.until("\x01DCC SEND inflight.bin ")
        open_recv = socket.create_connection((LOOPBACK_IP, open_port), timeout=3.0)
        self.addCleanup(open_recv.close)
        open_send, _ = open_listener.accept()
        self.addCleanup(open_send.close)
        open_send.sendall(b"M" * 4096)
        self.assertEqual(len(recv_exact(open_recv, 4096)), 4096)

        t_stop = time.monotonic()
        self.server.send_signal(signal.SIGTERM)
        rc = self.server.wait(timeout=3.0)
        self.assertEqual(rc, 0)
        self.assertLess(time.monotonic() - t_stop, 2.0, "Shutdown hung during active transfer")
        self.assertEqual(chatter_a.reader.read(), b"")
        self.assertEqual(chatter_b.reader.read(), b"")

    def test_concurrent_background_transfer_and_evicted_abuser_keep_chat_healthy(self):
        sender = self.peer()
        receiver = self.peer()
        chatter_a = self.peer()
        chatter_b = self.peer()
        register_peer(sender, "Sender", "sn")
        register_peer(receiver, "Receiver", "rc")
        register_peer(chatter_a, "ChatterA", "ca")
        register_peer(chatter_b, "ChatterB", "cb")
        for peer in (chatter_a, chatter_b):
            peer.send("JOIN #steady")
            peer.until(" 366 ")
        ping_rtt(chatter_a, "s0")
        ping_rtt(chatter_b, "s1")
        baseline_fds = self.server_fds()

        # Start an asynchronous paced P2P transfer (512 KiB) while chat and an oversized DCC line run.
        payload = os.urandom(CHUNK_SIZE * 32)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind((LOOPBACK_IP, 0))
        listener.listen(1)
        listener.settimeout(5.0)
        self.addCleanup(listener.close)
        port = listener.getsockname()[1]

        sender.send("PRIVMSG Receiver :\x01DCC SEND async.bin %d %d %d\x01"
                    % (LOOPBACK_U32, port, len(payload)))
        receiver.until("\x01DCC SEND async.bin ")

        transfer_errors = []
        started = threading.Event()
        received_digest = []

        def run_sender():
            try:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(5.0)
                    started.set()
                    sent = 0
                    while sent < len(payload):
                        chunk = payload[sent:sent + CHUNK_SIZE]
                        conn.sendall(chunk)
                        sent += len(chunk)
                        ack = struct.unpack("!I", recv_exact(conn, 4))[0]
                        if ack != (sent & 0xFFFFFFFF):
                            raise AssertionError("Bad ACK: %d != %d" % (ack, sent))
                        time.sleep(0.005)
            except Exception as exc:
                transfer_errors.append(("sender", exc))

        def run_receiver():
            try:
                with socket.create_connection((LOOPBACK_IP, port), timeout=5.0) as conn:
                    conn.settimeout(5.0)
                    hasher = hashlib.sha256()
                    total = 0
                    while total < len(payload):
                        chunk = recv_exact(conn, min(CHUNK_SIZE, len(payload) - total))
                        hasher.update(chunk)
                        total += len(chunk)
                        conn.sendall(struct.pack("!I", total & 0xFFFFFFFF))
                    received_digest.append(hasher.hexdigest())
            except Exception as exc:
                transfer_errors.append(("receiver", exc))

        t_send = threading.Thread(target=run_sender)
        t_recv = threading.Thread(target=run_receiver)
        t_send.start()
        t_recv.start()
        self.assertTrue(started.wait(timeout=3.0), "P2P transfer did not start")

        # Evict an abusive peer sending an oversized (>512B) DCC line mid-transfer.
        abuser = Peer(self.port)
        try:
            register_peer(abuser, "Abuser", "ab")
            self.assertEqual(len(self.server_fds()), len(baseline_fds) + 1)
            abuser.send("PRIVMSG Receiver :\x01DCC SEND " + ("X" * 600) + " 2130706433 9999 1\x01")
            try:
                self.assertEqual(abuser.reader.read(), b"")
            except (ConnectionResetError, BrokenPipeError):
                pass
        finally:
            abuser.close()
        self.await_fds(baseline_fds)

        # Keep driving chat + PING/PONG continuously while background P2P transfer runs.
        for step in range(12):
            self.assert_chat_and_ping_responsive(chatter_a, chatter_b, "#steady", step)
            self.assertEqual(self.server_fds(), baseline_fds)

        t_send.join(timeout=10.0)
        t_recv.join(timeout=10.0)
        self.assertFalse(t_send.is_alive(), "Sender thread timed out")
        self.assertFalse(t_recv.is_alive(), "Receiver thread timed out")
        self.assertEqual(transfer_errors, [])
        self.assertEqual(received_digest, [hashlib.sha256(payload).hexdigest()])
        self.assertEqual(self.server_fds(), baseline_fds)


if __name__ == "__main__":
    unittest.main()
