import unittest

from irssi_session import IrssiSession
from registration import ServerTest


class Handshake(ServerTest):
    def test_registration_and_keepalive_with_second_connection(self):
        first = IrssiSession(self, "RevBot")
        first.received(" CAP * LS :")
        first.received(" 001 RevBot ")
        first.received(" MODE RevBot :+i")
        self.assertNotIn(" 403 RevBot RevBot ", first.log.read_text(errors="replace"))
        first.send("/quote PING :before-join")
        first.received(" PONG ircserv :before-join")
        first.send("/join #hello")
        first.received(" 366 RevBot #hello ")
        second = IrssiSession(self, "Visitor")
        second.received(" 001 Visitor ")
        second.send("/join #hello")
        second.received(" 366 Visitor #hello ")
        second.send("/msg RevBot hello from visitor")
        first.received(" PRIVMSG RevBot :hello from visitor")
        first.send("/msg Visitor hello back")
        second.received(" PRIVMSG Visitor :hello back")
        first.send("/quote PING :after-join")
        first.received(" PONG ircserv :after-join")


if __name__ == "__main__":
    unittest.main()
