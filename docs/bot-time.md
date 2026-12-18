# Optional Time Bot (`!time`) — Activation & Isolation Guide (OPT-06)

`TimeBot` is an **optional bonus feature** for `ft_irc`. It is **disabled by
default** so mandatory server behavior and the 2-argument CLI
(`./ircserv <port> <password>`) remain completely unchanged unless explicitly
opted in.

For full protocol and hook specifications, see
[`docs/bot-time-spec.md`](bot-time-spec.md).

## Activation and Configuration

Build the server normally:

```sh
make
```

- **Default (bot disabled — 100% mandatory behavior):**
  ```sh
  ./ircserv 6667 demo
  ```
  (Leaving `IRC_ENABLE_BOT` unset or setting `IRC_ENABLE_BOT=0` disables the
  bot completely.)

- **Enable the bot (time only):**
  ```sh
  IRC_ENABLE_BOT=1 ./ircserv 6667 demo
  ```

- **Enable the bot with an optional server location:**
  ```sh
  IRC_ENABLE_BOT=1 IRC_BOT_LOCATION="Paris" ./ircserv 6667 demo
  ```
  `IRC_BOT_LOCATION` is sanitized at startup (stops before `\r`/`\n`, strips
  control characters, trims outer spaces, and caps length at 64 bytes).

## Trigger and Reply Format

Once registered (`PASS`, `NICK`, `USER`), send the exact message `!time` either
privately to `TimeBot` or inside any channel you have joined:

- **Private trigger:**
  ```text
  PRIVMSG TimeBot :!time
  ```
  Reply (to requester only):
  ```text
  :TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est 14:32:05
  ```
  or, when `IRC_BOT_LOCATION=Paris` is set:
  ```text
  :TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est 14:32:05 a Paris
  ```

- **Channel trigger (members only):**
  ```text
  PRIVMSG #room :!time
  ```
  After standard channel delivery to peers, `TimeBot` replies in `#room` to all
  current channel members (never to outsiders).

### Quick Manual Check in Irssi 1.4.5

```text
/connect 127.0.0.1 6667 demo Alice
/msg TimeBot !time
/join #room
!time
```

## Isolation Guarantees

- **Disabled by default:** when `IRC_ENABLE_BOT` is not `"1"`, `TimeBot` is not
  reserved (`NICK TimeBot` works normally), `PRIVMSG TimeBot :!time` returns
  standard `401` if absent, and channel `!time` produces no bot reply.
- **Registration enforced:** unregistered clients cannot trigger the bot.
- **Channel permissions preserved:** unknown channels return `403` and
  non-members (including after `PART` or `KICK`) return `404` with zero bot
  reply.
- **No accidental triggers:** ordinary messages, unsupported commands
  (`!help`, `!timer`, `!time extra`, `hello !time`, `!TIME`), and private
  messages between two real users (`PRIVMSG Bob :!time`) never trigger the bot.
- **Self-loop and resource safety:** replies go directly through
  `transport::enqueueLine` (never re-entering command dispatch), `TimeBot` is
  reserved with `433` only while enabled, and the bot adds zero sockets, file
  descriptors, threads, or filesystem I/O.

## Automated Verification

From the repository root (after `make`):

```sh
python3 tests/protocol/run.py --suite time_bot
python3 tests/protocol/run.py --suite time_bot --sanitizers --no-leak-check
python3 tests/runtime/bot_time.py
bash tests/release/mandatory.sh
IRC_ENABLE_BOT=1 IRC_BOT_LOCATION="Paris" bash tests/release/mandatory.sh
```
