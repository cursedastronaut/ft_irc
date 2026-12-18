*This project has been created as part of the 42 curriculum by galmarti, vcucuiet, and nd-angel.*
# ft_irc

## Description

ft_irc is a C++98 IRC server. Multiple clients can connect over TCP, register
with a password and nickname, exchange private messages, and join channels.
Each channel has its own topic, operators and admission rules. A single
`poll()` loop handles the IPv4 listener and non-blocking client sockets.
This build covers the mandatory project and adds two strictly optional bonuses:
direct client-to-client DCC file transfer and an opt-in `!time` responder bot
(disabled by default so mandatory server behavior stays unchanged).

## Instructions

On Linux, build with Make and a C++98 compiler. The server requires no
external libraries. From the repository root, start a local example with:

```sh
make
./ircserv 6667 demo
```

The port must be available (decimal 1–65535) and the password must be
non-empty. The listener binds to all IPv4 interfaces. Use your own password
for a shared server. Stop it with Ctrl+C. Use `make clean` to remove object
files, `make fclean` to remove the binary too, and `make re` to rebuild.
Linux is the CI platform. The macOS socket and signal handling needs a local
check on that platform. See the [build and networking notes](docs/readme-net.md).

Install Irssi to connect. For private chat, connect two instances using the
example below, then enter `/msg Member hello there` as Owner. The recipient
can reply directly with `/msg Owner hello back`. For nickname changes, see
the [private-chat walkthrough](docs/irssi-private-chat.md).

### Channels in Irssi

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

### Optional bonuses

Both bonuses below are **optional** and leave `./ircserv <port> <password>`
unchanged:

- **Optional file transfer (DCC):** Uses existing IRC clients (tested with
  Irssi 1.4.5). File bytes travel **directly client-to-client** over P2P TCP
  and never pass through `ircserv`; the server only forwards bounded private
  `PRIVMSG` and `NOTICE` signaling lines and never accesses transfer files.
  Successful signaling confirms only that the offer or rejection reached the
  peer — verify completion by comparing transferred bytes directly. On loopback,
  connect two Irssi sessions to `127.0.0.1`, set `/set dcc_own_ip 127.0.0.1`
  and `/set dcc_download_path <dir>`, then use `/dcc send <nick> <path>`,
  `/dcc get <nick>`, and `/dcc close get|send <nick>`. Direct P2P requires TCP
  reachability between peers (symmetric NAT without port forwarding is not
  relayed). See the [file-transfer setup and topology guide](docs/file-transfer-setup.md)
  and [file-transfer architecture](docs/file-transfer-architecture.md).
- **Optional time bot (`!time`):** **Disabled by default**; leaving
  `IRC_ENABLE_BOT` unset keeps 100% unchanged mandatory behavior. Start with
  `IRC_ENABLE_BOT=1 ./ircserv 6667 demo` (and optionally
  `IRC_BOT_LOCATION=Paris`) to enable `TimeBot`. See the
  [optional time-bot guide](docs/bot-time.md) and
  [time-bot specification](docs/bot-time-spec.md).

### Run the tests

From the repository root, build the binary and run the suites with Python 3:

```sh
make
python3 tests/net/run.py
python3 tests/protocol/run.py
python3 tests/channels/run.py
python3 tests/runtime/private_chat.py
```

The runtime tests start a separate local server on a free port, so you can
leave the manual demo running. With Irssi and Python pexpect installed, run
the client acceptance tests:

```sh
python3 tests/runtime/irssi_handshake.py
python3 tests/runtime/irssi_private.py
python3 tests/runtime/irssi_channels.py
```

To run the optional bonus verification suites (file transfer and `!time` bot):

```sh
python3 tests/runtime/dcc_signaling.py
python3 tests/runtime/file_transfer.py
python3 tests/runtime/transfer_responsiveness.py
python3 tests/runtime/bot_time.py
```

## Resources

- [RFC 2812, Internet Relay Chat Client Protocol](https://www.rfc-editor.org/rfc/rfc2812) describes the message format, registration, commands and numeric replies used by the project.
- [Linux poll(2)](https://man7.org/linux/man-pages/man2/poll.2.html) describes socket readiness. The [I/O audit](docs/net-io-audit.md) traces the implementation.
- [Irssi documentation](https://irssi.org/documentation/) covers client commands. The [reference-client notes](docs/reference-client.md) record the tested version and local settings.

### AI use

AI assistance was used to develop channel handlers and regression tests,
diagnose channel synchronization after KICK, and reproduce the missing NICK
confirmation in two Irssi sessions. It also helped assemble these build and
usage instructions from the transport notes and tested client commands.
