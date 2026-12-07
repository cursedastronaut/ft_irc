import unittest

from registration import ServerTest


class PrivateDelivery(ServerTest):
    def test_only_the_named_recipient_receives_the_message(self):
        alice, bob, observer = [self.peer() for _ in range(3)]
        for peer, nick in ((alice, "Alice"), (bob, "Bob"), (observer, "Observer")):
            peer.send("PASS demo", "NICK " + nick, "USER u 0 * :Test")
            peer.until(" 001 ")
        alice.send("PRIVMSG Bob :ordinary message", "PRIVMSG Missing :private text")
        answers = alice.until(" 401 Alice Missing ")
        self.assertFalse(any(" PRIVMSG " in line for line in answers))
        bob.send("PING :done")
        lines = bob.until(" PONG ircserv :done")
        self.assertEqual([x for x in lines if " PRIVMSG " in x],
                         [":Alice!u@ircserv PRIVMSG Bob :ordinary message"])
        # A supplied prefix cannot make a delivery appear to come from Bob.
        alice.send(":Bob!fake@host PRIVMSG Observer :forged", "PING :processed")
        alice.until(" PONG ircserv :processed")
        observer.send("PING :done")
        replies = observer.until(" PONG ircserv :done")
        for line in replies:
            self.assertNotIn("ordinary message", line)
            self.assertNotIn("private text", line)
            if " PRIVMSG " in line:
                self.assertEqual(line, ":Alice!u@ircserv PRIVMSG Observer :forged")


if __name__ == "__main__":
    unittest.main()
