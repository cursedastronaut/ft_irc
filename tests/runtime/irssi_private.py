import unittest

from irssi_session import IrssiSession
from registration import ServerTest


class PrivateChat(ServerTest):
    def test_private_messages_follow_the_new_nickname(self):
        alice = IrssiSession(self, "Alice")
        alice.received(" 001 Alice ")
        bob = IrssiSession(self, "Bob")
        bob.received(" 001 Bob ")
        alice.send("/msg Bob first private message")
        bob.received(" PRIVMSG Bob :first private message")
        bob.send("/nick Bobby")
        bob.received(" NICK :Bobby")
        alice.send("/msg Bob previous nickname")
        alice.received(" 401 Alice Bob ")
        alice.send("/msg Bobby second private message")
        bob.received(" PRIVMSG Bobby :second private message")
        bob.send("/msg Alice received after rename")
        line = alice.received(" PRIVMSG Alice :received after rename")
        self.assertTrue(line.startswith(">> :Bobby!"), line)


if __name__ == "__main__":
    unittest.main()
