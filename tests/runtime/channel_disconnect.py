"""Exercise channel lifecycle notifications on the compiled server over TCP."""
import unittest

from registration import ServerTest


class ChannelDisconnect(ServerTest):
    def login(self, nick):
        peer = self.peer()
        peer.send("PASS demo", "NICK " + nick, "USER user 0 * :Real Name")
        peer.until(" 001 " + nick + " ")
        return peer

    def join(self, peer, channel):
        peer.send("JOIN " + channel)
        peer.until(" 366 ")

    def events(self, peer, command):
        peer.send("PING :sync")
        return [line for line in peer.until(" PONG ircserv :sync")
                if " " + command + " " in line]

    def test_rename_and_abrupt_disconnect(self):
        alice, bob, carol, outsider = [self.login(n) for n in
                                       ("Alice", "Bob", "Carol", "Other")]
        for channel in ("#one", "#two"):
            for peer in (alice, bob, carol):
                self.join(peer, channel)
        self.join(outsider, "#private")
        outsider.send("MODE #private +i", "INVITE Alice #private")
        alice.until(" INVITE Alice :#private")

        bob.send("NICK Bobby", "PRIVMSG Alice :renamed")
        rename = ":Bob!user@ircserv NICK :Bobby"
        before_message = alice.until(" PRIVMSG Alice :renamed")
        self.assertEqual([line for line in before_message if " NICK " in line]
                         + self.events(alice, "NICK"), [rename])
        self.assertEqual(self.events(carol, "NICK"), [rename])
        self.assertEqual(self.events(outsider, "NICK"), [])

        alice.close()
        for peer in (bob, carol):
            first = peer.until(" QUIT ")[-1]
            self.assertTrue(first.startswith(":Alice!user@ircserv QUIT :"), first)
            self.assertEqual(self.events(peer, "QUIT"), [])
        self.assertEqual(self.events(outsider, "QUIT"), [])
        replacement = self.login("Alice")
        replacement.send("JOIN #private")
        replacement.until(" 473 ")
        for channel in ("#one", "#two"):
            bob.send("NAMES " + channel)
            roster = bob.until(" 366 ")
            names = next(line.split(" :", 1)[1] for line in roster if " 353 " in line)
            self.assertEqual(set(names.split()), {"Bobby", "Carol"})
            self.join(replacement, channel)
            replacement.send("MODE " + channel + " +i")
            replacement.until(" 482 ")
            bob.send("PRIVMSG " + channel + " :still here")
            carol.until(":Bobby!user@ircserv PRIVMSG " + channel + " :still here")

    def test_explicit_quit_announced_once_after_cleanup(self):
        alice, bob = self.login("Alice"), self.login("Bob")
        for channel in ("#one", "#two"):
            for peer in (alice, bob):
                self.join(peer, channel)
        alice.send("QUIT :back later")
        self.assertEqual(bob.until(" QUIT ")[-1], ":Alice!user@ircserv QUIT :back later")
        alice.reader.read()  # Wait for EOF before checking for a duplicate.
        self.assertEqual(self.events(bob, "QUIT"), [])


if __name__ == "__main__":
    unittest.main()
