"""Runtime integration tests for the optional !time bot (OPT-06)."""
import os
import re
import socket
import subprocess
import time
import unittest
from pathlib import Path

from registration import Peer

ROOT = Path(__file__).resolve().parents[2]
TIME_RE = r"\d\d:\d\d:\d\d"


class BotServer:
    def __init__(self, env_overrides=None):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        env = os.environ.copy()
        env.pop("IRC_ENABLE_BOT", None)
        env.pop("IRC_BOT_LOCATION", None)
        if env_overrides:
            env.update(env_overrides)
        self.process = subprocess.Popen(
            [str(ROOT / "ircserv"), str(self.port), "demo"],
            env=env,
            stdout=subprocess.DEVNULL,
        )
        for _ in range(100):
            if self.process.poll() is not None:
                raise RuntimeError("ircserv exited during startup")
            try:
                probe = Peer(self.port)
                probe.close()
                return
            except ConnectionRefusedError:
                time.sleep(0.02)
        self.stop()
        raise RuntimeError("ircserv did not start listening")

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=3)


class BotTimeRuntimeTests(unittest.TestCase):
    def start_server(self, env_overrides=None):
        server = BotServer(env_overrides)
        self.addCleanup(server.stop)
        return server

    def connect(self, server):
        peer = Peer(server.port)
        self.addCleanup(peer.close)
        return peer

    def register(self, server, nick, user="u"):
        peer = self.connect(server)
        peer.send("PASS demo", "NICK " + nick, "USER " + user + " 0 * :Test User")
        peer.until(" 001 " + nick + " ")
        peer.until(" 422 " + nick + " ")
        return peer

    def sync(self, peer, marker, *commands):
        if commands:
            peer.send(*commands, "PING :" + marker)
        else:
            peer.send("PING :" + marker)
        return peer.until(" PONG ircserv :" + marker)[:-1]

    def test_disabled_bot_restores_unchanged_mandatory_behavior(self):
        for overrides in (None, {"IRC_ENABLE_BOT": "0", "IRC_BOT_LOCATION": "Paris"}):
            with self.subTest(overrides=overrides):
                server = self.start_server(overrides)
                alice = self.register(server, "Alice", "al")
                bob = self.register(server, "Bob", "bo")
                self.sync(alice, "j1", "JOIN #room")
                self.sync(bob, "j2", "JOIN #room")
                self.sync(alice, "drain1")

                replies = self.sync(alice, "pm", "PRIVMSG TimeBot :!time")
                self.assertTrue(any(" 401 Alice TimeBot " in line for line in replies), replies)
                self.assertFalse(any("TimeBot!bot@ircserv" in line for line in replies), replies)

                self.sync(alice, "ch", "PRIVMSG #room :!time")
                bob_lines = self.sync(bob, "bch")
                self.assertIn(":Alice!al@ircserv PRIVMSG #room :!time", bob_lines)
                self.assertFalse(any("TimeBot!bot@ircserv" in line for line in bob_lines), bob_lines)

                # Real client can register nickname TimeBot when bot is disabled.
                human_bot = self.register(server, "TimeBot", "hb")
                self.sync(alice, "dm", "PRIVMSG TimeBot :!time")
                hb_lines = self.sync(human_bot, "hbcheck")
                self.assertIn(":Alice!al@ircserv PRIVMSG TimeBot :!time", hb_lines)
                self.assertFalse(any("TimeBot!bot@ircserv" in line for line in hb_lines), hb_lines)

    def test_enabled_private_and_channel_trigger_without_location(self):
        server = self.start_server({"IRC_ENABLE_BOT": "1"})

        # Unregistered client cannot trigger bot or claim TimeBot.
        unreg = self.connect(server)
        unreg_lines = self.sync(
            unreg,
            "unreg",
            "PASS demo",
            "NICK TimeBot",
            "PRIVMSG TimeBot :!time",
            "PRIVMSG #Room :!time",
        )
        self.assertTrue(any(" 433 * TimeBot " in line for line in unreg_lines), unreg_lines)
        self.assertFalse(any("TimeBot!bot@ircserv" in line for line in unreg_lines), unreg_lines)

        alice = self.register(server, "Alice", "al")
        bob = self.register(server, "Bob", "bo")
        outsider = self.register(server, "Outsider", "ou")

        # Rename attempt to TimeBot (case-insensitive) fails with 433.
        rename_lines = self.sync(alice, "rn1", "NICK timebot")
        self.assertTrue(any(" 433 Alice timebot " in line for line in rename_lines), rename_lines)

        # Private trigger delivers exact reply to requester only.
        priv_lines = self.sync(alice, "priv1", "PRIVMSG TimeBot :!time")
        pattern = re.compile(r"^:TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est " + TIME_RE + r"$")
        self.assertEqual([line for line in priv_lines if pattern.match(line)], priv_lines)
        self.assertEqual(self.sync(bob, "bobquiet"), [])

        # Current nickname after rename is reflected in reply.
        self.sync(alice, "rn2", "NICK Alicia")
        priv_lines2 = self.sync(alice, "priv2", "PRIVMSG TIMEBOT :!time")
        pattern2 = re.compile(r"^:TimeBot!bot@ircserv PRIVMSG Alicia :hello Alicia il est " + TIME_RE + r"$")
        self.assertEqual([line for line in priv_lines2 if pattern2.match(line)], priv_lines2)

        # Private DM between two real users containing !time is never intercepted by bot.
        self.sync(alice, "dm", "PRIVMSG Bob :!time")
        bob_dm = self.sync(bob, "bobdm")
        self.assertEqual(bob_dm, [":Alicia!al@ircserv PRIVMSG Bob :!time"])
        self.assertEqual(self.sync(alice, "alicedm"), [])

        # Channel trigger replies to all members of #Room (display spelling) and never outsiders.
        self.sync(alice, "j1", "JOIN #Room")
        self.sync(bob, "j2", "JOIN #room")
        self.sync(alice, "drain-join")
        self.sync(outsider, "drain-out")

        chan_alice = self.sync(alice, "ch1", "PRIVMSG #room :!time")
        chan_pattern = re.compile(r"^:TimeBot!bot@ircserv PRIVMSG #Room :hello Alicia il est " + TIME_RE + r"$")
        self.assertEqual(len(chan_alice), 1, chan_alice)
        self.assertRegex(chan_alice[0], chan_pattern)

        chan_bob = self.sync(bob, "ch2")
        self.assertEqual(len(chan_bob), 2, chan_bob)
        self.assertEqual(chan_bob[0], ":Alicia!al@ircserv PRIVMSG #Room :!time")
        self.assertRegex(chan_bob[1], chan_pattern)

        self.assertEqual(self.sync(outsider, "ch3"), [])

    def test_enabled_with_location_and_sanitization(self):
        server = self.start_server({
            "IRC_ENABLE_BOT": "1",
            "IRC_BOT_LOCATION": "  Paris\r\nPRIVMSG Alice :forged",
        })
        alice = self.register(server, "Alice", "al")
        self.sync(alice, "j1", "JOIN #room")

        priv_lines = self.sync(alice, "loc1", "PRIVMSG TimeBot :!time")
        self.assertEqual(len(priv_lines), 1, priv_lines)
        self.assertRegex(
            priv_lines[0],
            r"^:TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est " + TIME_RE + r" a Paris$",
        )
        self.assertFalse(any("forged" in line for line in priv_lines), priv_lines)

        chan_lines = self.sync(alice, "loc2", "PRIVMSG #room :!time")
        self.assertEqual(len(chan_lines), 1, chan_lines)
        self.assertRegex(
            chan_lines[0],
            r"^:TimeBot!bot@ircserv PRIVMSG #room :hello Alice il est " + TIME_RE + r" a Paris$",
        )

    def test_ordinary_messages_and_unsupported_commands_ignored(self):
        server = self.start_server({"IRC_ENABLE_BOT": "1", "IRC_BOT_LOCATION": "Paris"})
        alice = self.register(server, "Alice", "al")
        self.sync(alice, "j1", "JOIN #room")

        non_triggers = (
            "hello",
            "hello !time",
            "!timer",
            "!time extra",
            "!time ",
            " !time",
            "!TIME",
            "!help",
            "!ping",
        )
        cmds = []
        for text in non_triggers:
            cmds.append("PRIVMSG TimeBot :" + text)
            cmds.append("PRIVMSG #room :" + text)
        replies = self.sync(alice, "ignore", *cmds)
        self.assertEqual(replies, [])

        empty_reply = self.sync(alice, "empty", "PRIVMSG TimeBot :")
        self.assertEqual(empty_reply, [":ircserv 412 Alice :No text to send"])

    def test_channel_permissions_preserved_403_404_and_after_departure(self):
        server = self.start_server({"IRC_ENABLE_BOT": "1"})
        alice = self.register(server, "Alice", "al")
        bob = self.register(server, "Bob", "bo")
        outsider = self.register(server, "Outsider", "ou")

        self.sync(alice, "j1", "JOIN #room")

        # Unknown channel -> 403, zero bot reply.
        res_403 = self.sync(outsider, "m403", "PRIVMSG #missing :!time")
        self.assertTrue(any(" 403 Outsider #missing " in line for line in res_403), res_403)
        self.assertFalse(any("TimeBot!bot@ircserv" in line for line in res_403), res_403)

        # Non-member -> 404, zero bot reply to outsider or member Alice.
        res_404 = self.sync(outsider, "m404", "PRIVMSG #room :!time")
        self.assertTrue(any(" 404 Outsider #room " in line for line in res_404), res_404)
        self.assertFalse(any("TimeBot!bot@ircserv" in line for line in res_404), res_404)
        self.assertEqual(self.sync(alice, "a404"), [])

        # Member can trigger, then after PART gets 404 and zero bot reply.
        self.sync(bob, "jb", "JOIN #room")
        self.sync(alice, "drain-jb")
        bob_ok = self.sync(bob, "bok", "PRIVMSG #room :!time")
        self.assertTrue(any("TimeBot!bot@ircserv PRIVMSG #room :hello Bob il est " in line for line in bob_ok), bob_ok)
        self.sync(alice, "drain-bok")

        self.sync(bob, "pb", "PART #room")
        self.sync(alice, "drain-pb")
        after_part = self.sync(bob, "ap", "PRIVMSG #room :!time")
        self.assertTrue(any(" 404 Bob #room " in line for line in after_part), after_part)
        self.assertFalse(any("TimeBot!bot@ircserv" in line for line in after_part), after_part)
        self.assertEqual(self.sync(alice, "aap"), [])

        # After KICK, kicked user gets 404 and zero bot reply.
        self.sync(bob, "jb2", "JOIN #room")
        self.sync(alice, "kick", "KICK #room Bob :out")
        self.sync(bob, "drain-kick")
        after_kick = self.sync(bob, "ak", "PRIVMSG #room :!time")
        self.assertTrue(any(" 404 Bob #room " in line for line in after_kick), after_kick)
        self.assertFalse(any("TimeBot!bot@ircserv" in line for line in after_kick), after_kick)
        self.assertEqual(self.sync(alice, "aak"), [])

    def test_repeated_messages_and_self_loop_prevention(self):
        server = self.start_server({"IRC_ENABLE_BOT": "1", "IRC_BOT_LOCATION": "Paris"})
        alice = self.register(server, "Alice", "al")
        bob = self.register(server, "Bob", "bo")
        self.sync(alice, "j1", "JOIN #room")

        burst = ["PRIVMSG TimeBot :!time"] * 15
        replies = self.sync(alice, "burst", *burst)
        pattern = re.compile(r"^:TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est " + TIME_RE + r" a Paris$")
        self.assertEqual(len(replies), 15, replies)
        for line in replies:
            self.assertRegex(line, pattern)

        # Echoing the bot's own reply text back must never retrigger the bot.
        echo_text = replies[0].split(" :", 1)[1]
        after_echo = self.sync(
            alice,
            "echo",
            "PRIVMSG TimeBot :" + echo_text,
            "PRIVMSG #room :" + echo_text,
        )
        self.assertEqual(after_echo, [])

        # Ordinary chat remains responsive.
        self.sync(alice, "chat", "PRIVMSG Bob :still healthy")
        self.assertEqual(self.sync(bob, "bchat"), [":Alice!al@ircserv PRIVMSG Bob :still healthy"])


if __name__ == "__main__":
    unittest.main()
