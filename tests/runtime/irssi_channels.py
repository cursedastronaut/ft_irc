import unittest

from irssi_session import IrssiSession
from registration import ServerTest


class ChannelWalkthrough(ServerTest):
    def test_operator_and_invited_member(self):
        owner = IrssiSession(self, "Owner")
        owner.received(" 001 Owner ")
        owner.send("/join #room")
        owner.received(" 353 Owner = #room :@Owner")
        owner.send("/mode #room +it")
        owner.received(" MODE #room +t")
        owner.send("/topic #room smoke test")
        owner.received(" TOPIC #room :smoke test")

        member = IrssiSession(self, "Member")
        member.received(" 001 Member ")
        member.send("/join #room")
        member.received(" 473 Member #room ")
        owner.send("/invite Member #room")
        member.received(" INVITE Member :#room")
        member.send("/join #room")
        member.received(" 332 Member #room :smoke test")
        member.received(" 353 Member = #room :@Owner Member")
        member.send("/msg #room hello everyone")
        owner.received(" PRIVMSG #room :hello everyone")
        member.send("/topic #room denied")
        member.received(" 482 Member #room ")
        owner.send("/mode #room +o Member")
        member.received(" MODE #room +o Member")
        member.send("/topic #room now allowed")
        owner.received(" TOPIC #room :now allowed")
        owner.send("/kick #room Member finished")
        member.received(" KICK #room Member :finished")
        member.send("/quote PING :after-kick")
        member.received(" PONG ircserv :after-kick")


if __name__ == "__main__":
    unittest.main()
