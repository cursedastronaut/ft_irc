"""Verify optional CTCP/DCC file-transfer signaling, isolation, and malformed input safety."""
import tempfile
import unittest
from pathlib import Path

from irssi_session import IrssiSession
from registration import ServerTest


def register_peer(peer, nick, user="u"):
    peer.send("PASS demo", "NICK " + nick, "USER " + user + " 0 * :" + nick)
    peer.until(" 001 " + nick + " ")


def drain(peer, token):
    peer.send("PING :" + token)
    return peer.until(" PONG ircserv :" + token)


class DccSignaling(ServerTest):
    def test_dcc_invitations_resume_accept_and_reject_reach_recipient_only(self):
        alice, bob, outsider = self.peer(), self.peer(), self.peer()
        register_peer(alice, "Alice", "al")
        register_peer(bob, "Bob", "bo")
        register_peer(outsider, "Outsider", "ou")

        # Put Alice and Outsider in a shared channel to prove private DCC never leaks there.
        alice.send("JOIN #lobby")
        alice.until(" 366 Alice #lobby ")
        outsider.send("JOIN #lobby")
        outsider.until(" 366 Outsider #lobby ")
        drain(alice, "joined")

        offer = "\x01DCC SEND sample.bin 2130706433 41234 512\x01"
        offer_case = "\x01DCC SEND second.bin 2130706433 41235 64\x01"
        resume = "\x01DCC RESUME sample.bin 41234 128\x01"
        accept = "\x01DCC ACCEPT sample.bin 41234 128\x01"
        reject = "\x01DCC REJECT SEND sample.bin\x01"

        alice.send("PRIVMSG Bob :" + offer,
                   "PRIVMSG bOb :" + offer_case)
        drain(alice, "alice-sent-offers")
        bob_lines = drain(bob, "after-offers")
        self.assertIn(":Alice!al@ircserv PRIVMSG Bob :" + offer, bob_lines)
        self.assertIn(":Alice!al@ircserv PRIVMSG bOb :" + offer_case, bob_lines)

        bob.send("PRIVMSG Alice :" + resume)
        drain(bob, "bob-sent-resume")
        alice_lines = drain(alice, "after-resume")
        self.assertIn(":Bob!bo@ircserv PRIVMSG Alice :" + resume, alice_lines)

        alice.send("PRIVMSG Bob :" + accept)
        drain(alice, "alice-sent-accept")
        bob_lines = drain(bob, "after-accept")
        self.assertIn(":Alice!al@ircserv PRIVMSG Bob :" + accept, bob_lines)

        # Cancellation via private NOTICE must arrive intact with zero numeric replies to sender.
        bob.send("NOTICE Alice :" + reject,
                 "NOTICE aLiCe :" + reject)
        bob_after_notice = drain(bob, "bob-notice-ok")
        self.assertFalse(any(" 421 " in line or " 401 " in line for line in bob_after_notice),
                         bob_after_notice)
        alice_after_notice = drain(alice, "alice-got-reject")
        self.assertIn(":Bob!bo@ircserv NOTICE Alice :" + reject, alice_after_notice)
        self.assertIn(":Bob!bo@ircserv NOTICE aLiCe :" + reject, alice_after_notice)

        # Forged prefix on NOTICE must be replaced with the authentic sender identity.
        outsider.send(":Bob!fake@host NOTICE Alice :" + reject)
        drain(outsider, "outsider-sent-forged")
        alice_forged = drain(alice, "alice-forged")
        self.assertIn(":Outsider!ou@ircserv NOTICE Alice :" + reject, alice_forged)
        self.assertFalse(any(line.startswith(":Bob!fake@host") for line in alice_forged))

        # Outsider must never see any Alice <-> Bob signaling.
        outsider_lines = drain(outsider, "outsider-clean")
        for line in outsider_lines:
            self.assertNotIn("DCC SEND", line)
            self.assertNotIn("DCC RESUME", line)
            self.assertNotIn("DCC ACCEPT", line)
            self.assertNotIn("DCC REJECT", line)

    def test_malformed_and_path_traversal_signaling_never_crashes_leaks_or_touches_files(self):
        alice, bob, outsider, abuser = self.peer(), self.peer(), self.peer(), self.peer()
        register_peer(alice, "Alice", "al")
        register_peer(bob, "Bob", "bo")
        register_peer(outsider, "Outsider", "ou")
        register_peer(abuser, "Abuser", "ab")

        with tempfile.TemporaryDirectory() as tmpdir:
            canary = Path(tmpdir) / "must_not_be_created.txt"
            existing = Path(tmpdir) / "existing_sentinel.txt"
            existing.write_bytes(b"untouched-sentinel")
            before_stat = existing.stat()

            malformed_payloads = [
                "\x01DCC SEND truncated.bin 2130706433",
                "\x01",
                "\x01DCC SEND bad.bin notanip -1 NaN\x01",
                "\x01DCC SEND ../../etc/passwd 2130706433 41234 99\x01",
                "\x01DCC SEND " + str(canary) + " 2130706433 41234 42\x01",
                "\x01DCC SEND " + str(existing) + " 2130706433 41234 18\x01",
            ]
            for payload in malformed_payloads:
                alice.send("PRIVMSG Bob :" + payload)
            alice.send("NOTICE Bob :\x01DCC REJECT SEND ../../etc/passwd\x01")
            alice.send("NOTICE Bob :\x01DCC REJECT SEND " + str(canary))
            drain(alice, "alice-sent-malformed")

            # Oversized (>512 bytes) DCC line must only drop the offending client.
            abuser.send("PRIVMSG Bob :\x01DCC SEND " + ("A" * 600) + " 2130706433 41234 1\x01")
            try:
                self.assertEqual(abuser.reader.read(), b"")
            except (ConnectionResetError, BrokenPipeError):
                pass

            bob_lines = drain(bob, "bob-alive")
            for payload in malformed_payloads:
                self.assertIn(":Alice!al@ircserv PRIVMSG Bob :" + payload, bob_lines)
            self.assertIn(":Alice!al@ircserv NOTICE Bob :\x01DCC REJECT SEND ../../etc/passwd\x01",
                          bob_lines)
            self.assertFalse(any("A" * 100 in line for line in bob_lines))

            # Server must not have created, deleted, or modified any referenced path.
            self.assertFalse(canary.exists())
            self.assertEqual(existing.read_bytes(), b"untouched-sentinel")
            self.assertEqual(existing.stat().st_mtime_ns, before_stat.st_mtime_ns)

            # Outsider gets none of the malformed payloads; all healthy sessions stay live.
            outsider_lines = drain(outsider, "outsider-alive")
            self.assertFalse(any("DCC " in line or "\x01" in line for line in outsider_lines),
                             outsider_lines)
            alice.send("PRIVMSG Bob :chat still works")
            drain(alice, "alice-alive")
            self.assertIn(":Alice!al@ircserv PRIVMSG Bob :chat still works",
                          drain(bob, "chat-ok"))
            self.assertIsNone(self.server.poll())

    def test_unregistered_unknown_and_channel_targets(self):
        alice, bob, member, outsider = self.peer(), self.peer(), self.peer(), self.peer()
        register_peer(alice, "Alice", "al")
        register_peer(bob, "Bob", "bo")
        register_peer(member, "Member", "me")
        register_peer(outsider, "Outsider", "ou")

        alice.send("JOIN #room")
        alice.until(" 366 Alice #room ")
        member.send("JOIN #room")
        member.until(" 366 Member #room ")
        drain(alice, "room-ready")

        # 1. Unregistered sender (neither registered nor partial-nick) cannot send DCC PRIVMSG/NOTICE.
        stranger = self.peer()
        stranger.send("PRIVMSG Bob :\x01DCC SEND sneak.bin 2130706433 40000 10\x01",
                      "NOTICE Bob :\x01DCC REJECT SEND sneak.bin\x01")
        partial = self.peer()
        partial.send("NICK Partial",
                     "PRIVMSG Bob :\x01DCC SEND sneak2.bin 2130706433 40000 10\x01",
                     "NOTICE Bob :\x01DCC REJECT SEND sneak2.bin\x01")
        drain(stranger, "stranger-sync")
        drain(partial, "partial-sync")

        # 2. Half-registered target must not receive private NOTICE.
        alice.send("NOTICE Partial :\x01DCC REJECT SEND half.bin\x01")
        drain(alice, "alice-sent-half")
        partial_lines = drain(partial, "partial-none")
        self.assertFalse(any("NOTICE" in line or "DCC" in line for line in partial_lines),
                         partial_lines)

        # 3. Unknown target & malformed NOTICE forms: PRIVMSG -> 401, NOTICE -> strictly silent.
        alice.send("PRIVMSG Ghost :\x01DCC SEND ghost.bin 2130706433 40000 10\x01")
        alice.until(" 401 Alice Ghost ")
        alice.send("NOTICE Ghost :\x01DCC REJECT SEND ghost.bin\x01",
                   "NOTICE",
                   "NOTICE Bob",
                   "NOTICE Bob :")
        alice_silent = drain(alice, "notice-silent")
        self.assertEqual([line for line in alice_silent if "PONG" not in line], [])

        # 4. Channel targets: non-member PRIVMSG -> 404/403 (never leaks); NOTICE -> silent drop.
        outsider.send("PRIVMSG #room :\x01DCC SEND leak.bin 2130706433 40000 10\x01")
        outsider.until(" 404 Outsider #room ")
        outsider.send("PRIVMSG #missing :\x01DCC SEND leak.bin 2130706433 40000 10\x01")
        outsider.until(" 403 Outsider #missing ")
        alice.send("NOTICE #room :\x01DCC REJECT SEND chan.bin\x01",
                   "NOTICE &local :\x01DCC REJECT SEND chan.bin\x01")
        alice_chan_notice = drain(alice, "chan-notice-silent")
        self.assertEqual([line for line in alice_chan_notice if "PONG" not in line], [])

        member_lines = drain(member, "member-clean")
        self.assertFalse(any("DCC " in line or "NOTICE" in line for line in member_lines),
                         member_lines)
        bob_lines = drain(bob, "bob-clean")
        self.assertFalse(any("DCC " in line or "NOTICE" in line for line in bob_lines),
                         bob_lines)
        outsider_lines = drain(outsider, "outsider-clean")
        self.assertFalse(any("DCC " in line or "NOTICE" in line for line in outsider_lines),
                         outsider_lines)

        # Normal channel chat still works for members and stays isolated from outsiders.
        alice.send("PRIVMSG #room :normal channel chat")
        drain(alice, "alice-sent-chan")
        self.assertIn(":Alice!al@ircserv PRIVMSG #room :normal channel chat",
                      drain(member, "member-chat"))
        self.assertFalse(any("normal channel chat" in line
                             for line in drain(outsider, "outsider-no-chat")))

    def test_irssi_dcc_send_and_close_reject_notice(self):
        alice = IrssiSession(self, "Alice")
        alice.received(" 001 Alice ")
        bob = IrssiSession(self, "Bob")
        bob.received(" 001 Bob ")
        observer = self.peer()
        register_peer(observer, "Observer", "ob")

        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "signal.txt"
            src.write_bytes(b"dcc signaling check\n")

            alice.send("/set dcc_own_ip 127.0.0.1")
            alice.send("/dcc send Bob " + str(src))
            offer_line = bob.received("\x01DCC SEND signal.txt ")
            self.assertTrue(offer_line.startswith(">> :Alice!"), offer_line)
            self.assertTrue(offer_line.endswith("\x01"), offer_line)

            # Bob rejects the offer before accepting -> Irssi sends NOTICE Alice :\x01DCC REJECT SEND ...
            bob.send("/dcc close get Alice")
            reject_line = alice.received("\x01DCC REJECT SEND signal.txt\x01")
            self.assertIn(" NOTICE Alice :", reject_line)
            self.assertTrue(reject_line.startswith(">> :Bob!"), reject_line)

            # Bob must NOT receive 421 Unknown command for NOTICE.
            bob.send("/quote PING :after-reject")
            bob.received(" PONG ircserv :after-reject")
            bob_log = bob.log.read_text(errors="replace")
            self.assertNotIn(" 421 Bob NOTICE ", bob_log)

            # Observer must receive neither the offer nor the rejection.
            observer_lines = drain(observer, "observer-irssi-clean")
            self.assertFalse(any("DCC " in line or "signal.txt" in line
                                 for line in observer_lines), observer_lines)


if __name__ == "__main__":
    unittest.main()
