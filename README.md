*This project has been created as part of the 42 curriculum by galmarti, vcucuiet, and nd-angel.*
# ft_irc

## Channels in Irssi

Start `./ircserv 6667 demo` after running `make`. Open two Irssi sessions.
Connect with `/connect 127.0.0.1 6667 demo Owner` and
`/connect 127.0.0.1 6667 demo Member`. Use a fresh channel for this walkthrough.

| Who | Irssi command | Expected result |
| --- | --- | --- |
| Owner | `/join #room`, then `/mode #room +it` | The first member gets operator status. Invitations and topic changes now require an operator. |
| Owner | `/topic #room smoke test` | The topic becomes “smoke test”. |
| Member | `/join #room` | The server refuses entry until invited (473). |
| Owner | `/invite Member #room` | Member receives the invitation. |
| Member | `/join #room`, then `/names #room` | Irssi shows the topic and lists @Owner and Member. |
| Member | `/msg #room hello everyone` | Owner receives the message in #room. |
| Member | `/topic #room denied` | The server refuses the change (482). |
| Owner | `/mode #room +o Member` | Member gains operator status and can run `/topic #room now allowed`. |
| Owner | `/kick #room Member finished` | Member sees the reason and leaves the channel. The connection stays open. |
| Owner | `/part #room` | The empty channel disappears. The next join creates a fresh channel. |

Operators can combine modes. Arguments follow their flags from left to right.

| Mode | Set | Unset |
| --- | --- | --- |
| Invite only | `+i` | `-i` |
| Restrict topic edits to operators | `+t` | `-t` |
| Channel key | `+k secret` | `-k` |
| Operator status | `+o Member` | `-o Member` |
| Member limit | `+l 4` (positive integer) | `-l` |

For example, `/mode #room +kl secret 4` requires new members to use
`/join #room secret` and limits the channel to four members. An invitation
is consumed on a successful join. The key and limit still apply to invited
users. Use `/quote MODE #room` to query modes; ordinary members see a masked
key. An operator leaving a populated channel does not promote a successor.
When everyone leaves, the topic, modes and invitations disappear with the channel.

Run `python3 tests/runtime/irssi_channels.py` after building, with Irssi and
pexpect installed, to repeat the two-client checks through KICK and PONG.
