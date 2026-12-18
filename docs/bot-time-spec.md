# Optional Time Bot Specification (OPT-04)

## 1. Scope and Optional Status

This document specifies one small, isolated, strictly optional bot responder
for `ft_irc` (`!time`).

- **Optional only:** The bot is **disabled by default**. Leaving it disabled
  restores 100% unchanged mandatory `ircserv` behavior.
- **CLI unchanged:** The server executable keeps its strict 2-argument
  interface: `./ircserv <port> <password>`.
- **Zero extra I/O or libraries:** Implemented in strict C++98 using only the
  standard library (`<ctime>`, `<cstdlib>`, `<string>`, `<vector>`) and the
  existing protocol/output hooks (`ClientRegistry`, `Reply`, `transport::enqueueLine`).
  No extra sockets, threads, timers, external libraries, or filesystem I/O are
  introduced (CORE-04).

---

## 2. Bot Identity and Nickname Reservation

| Property | Value |
| --- | --- |
| Nickname | `TimeBot` |
| Username | `bot` |
| Host | `ircserv` |
| Wire prefix | `:TimeBot!bot@ircserv` |

- `TimeBot` is an internal responder, **not** a network peer:
  - It owns no socket, no file descriptor, and no `irc::ClientId`.
  - It is never inserted into `ClientRegistry` or any `Channel::members` set,
    so it never appears in `NAMES`/`WHO`, never holds channel operator status,
    and never affects empty-channel deletion or last-operator policy.
- **Nickname reservation:**
  - When **enabled**, `NickHandler` reserves `TimeBot` case-insensitively using
    the shared RFC1459 casemapping (`irc::canonicalizeIrcName`, matching
    `TimeBot`, `timebot`, `TIMEBOT`, etc.). Any client attempting to register
    or rename to a matching spelling receives the standard numeric:
    `:ircserv 433 <recipient> <nick> :Nickname is already in use`.
  - When **disabled**, `TimeBot` is **not** reserved and behaves like any
    ordinary nickname.

---

## 3. Activation and Configuration

The bot is configured exclusively through process environment variables read at
server startup:

| Variable | Behavior | Default |
| --- | --- | --- |
| `IRC_ENABLE_BOT` | Enables the bot **only** when set to the exact string `"1"`. Any other value (unset, empty, `"0"`, `"true"`, etc.) keeps the bot disabled. | Disabled |
| `IRC_BOT_LOCATION` | Optional server location label appended to the `!time` reply (` a <location>`). Ignored when the bot is disabled. | Unset (no location suffix) |

### `IRC_BOT_LOCATION` Sanitization Rules

To prevent IRC line injection and preserve RFC 2812 framing bounds, the raw
`IRC_BOT_LOCATION` value is sanitized deterministically at startup:

1. **Line-break cutoff:** Scan from the start and stop at the first `\r` or
   `\n` (discarding any trailing newline or injected line payload).
2. **Control-byte stripping:** Drop any remaining ASCII control characters
   (`byte < 0x20` or `byte == 0x7F`).
3. **Edge whitespace trimming:** Trim leading and trailing ASCII spaces (`' '`).
4. **Length bound:** Truncate to at most **64 bytes**.
5. **Empty fallback:** If the sanitized result is empty, omit the location
   suffix completely.

---

## 4. Trigger Rules

The bot triggers **only** on `PRIVMSG` commands from an **already registered**
client (`PASS`, `NICK`, and `USER` completed) whose message text (`params[1]`)
matches `"!time"` **exactly** (byte-for-byte, case-sensitive, no leading or
trailing spaces, no extra arguments).

### Triggering Inputs (when `IRC_ENABLE_BOT=1`)

1. **Private trigger:** `PRIVMSG TimeBot :!time` (target matched
   case-insensitively via `irc::canonicalizeIrcName`).
2. **Channel trigger:** `PRIVMSG #room :!time` or `PRIVMSG &room :!time`,
   **only** when the channel exists and the sender is currently a member.

### Non-Triggering Inputs (MUST produce zero bot replies)

- Unregistered clients (pre-registration commands never reach `PRIVMSG`
  dispatch; `TimeBot` also verifies `ClientRegistry::identityOf` fails closed).
- Bot disabled (`IRC_ENABLE_BOT` unset or not `"1"`).
- Ordinary messages: `hello`, `what time is it?`, `hello !time`, `!time please`.
- Unsupported or malformed commands: `!timer`, `!time extra`, `!time `,
  ` !time`, `!TIME`, `!help`, `!ping`, `!date`.
- Empty message text (`PRIVMSG TimeBot :` or `PRIVMSG #room :` -> standard
  `412 <nick> :No text to send`).
- Private messages between two human users (`PRIVMSG Bob :!time` delivers
  normally to `Bob` with no bot reply; unknown human nick returns standard `401`).
- Non-`PRIVMSG` commands (`TOPIC`, `PART`, `KICK`, `QUIT`, `PING`, etc.).
- Denied channel messages (unknown channel -> `403`, non-member -> `404`; see
  Section 6).

---

## 5. Exact Reply Format

### Text Format

- **Without configured location:**
  ```text
  hello <user> il est <HH:MM:SS>
  ```
  Example: `hello Alice il est 14:32:05`

- **With sanitized non-empty `IRC_BOT_LOCATION`:**
  ```text
  hello <user> il est <HH:MM:SS> a <location>
  ```
  Example: `hello Alice il est 14:32:05 a Paris`

### Field Rules

- `<user>`: the requesting client's **current** nickname from
  `ClientRegistry::identityOf` (reflects nickname changes after `NICK`).
- `<HH:MM:SS>`: server local time formatted in 24-hour `HH:MM:SS` (`%H:%M:%S`)
  via C++98 `<ctime>` (`std::time`, `std::localtime`, `std::strftime`). If
  `std::localtime` returns null or `std::strftime` fails, fail closed (emit no
  reply).
- `<location>`: sanitized `IRC_BOT_LOCATION` (max 64 bytes, no `\r`/`\n` or
  control bytes).

### Wire Lines (CRLF appended once by transport)

- **Private trigger (`PRIVMSG TimeBot :!time` from `Alice`):**
  ```text
  :TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est 14:32:05
  ```
  Enqueued to `actor` (`Alice`) **only**.

- **Channel trigger (`PRIVMSG #Room :!time` from member `Alice`):**
  1. Mandatory channel delivery runs first: `ChannelMessage` broadcasts
     `:Alice!<user>@ircserv PRIVMSG #Room :!time` to all other members of `#Room`.
  2. The bot then enqueues:
     ```text
     :TimeBot!bot@ircserv PRIVMSG #Room :hello Alice il est 14:32:05
     ```
     to **every current member of `#Room`** (including `Alice`, excluding
     non-members), using the channel's canonical display spelling (`displayName()`).

### Line Length Guarantee

Worst-case wire line length (with 50-byte channel name, 9-byte nickname,
64-byte location, and `\r\n`):
`29 + 50 + 8 + 9 + 16 + 67 + 2 = 181 bytes`, well under the RFC 2812
512-byte limit.

---

## 6. Channel Permission Preservation and Recipient Isolation

- **Private target `TimeBot`:**
  - When enabled: missing/empty text emits standard `412`; exact `"!time"`
    replies only to `actor`; any other non-empty text to `TimeBot` is ignored
    silently (no bot reply, no `401`, no delivery to any other client).
  - When disabled: `PrivmsgRouter` runs unchanged mandatory lookup (`401` if no
    client holds nickname `TimeBot`).
- **Private target `<otherNick>`:**
  - Never inspected or answered by `TimeBot`; delivered solely to `<otherNick>`
    (or `401` if unknown).
- **Channel target (`#...` / `&...`):**
  - Always delegated to `ChannelMessage` first.
  - Unknown channel (`#missing`) -> `403` to `actor`, **zero** bot reply.
  - Non-member (`Outsider` -> `#room`) -> `404` to `actor`, **zero** bot reply.
  - After a member departs (`PART`) or is removed (`KICK`), subsequent
    `PRIVMSG #room :!time` returns `404` with **zero** bot reply.
  - When valid, bot reply goes only to current members of that specific channel;
    outsiders and members of other channels receive nothing.

---

## 7. Self-Loop Prevention and Resource Safety

1. **No dispatch re-entry:** Bot replies are built with `irc::buildEventLine`
   and queued directly through `transport::enqueueLine`. They never re-enter
   `DispatchProtocol::online`, `Dispatcher::dispatch`, `PrivmsgRouter::handle`,
   or `ChannelMessage::handle`.
2. **Non-triggering reply payload:** Bot replies always begin with `"hello "`
   and can never match the exact `"!time"` trigger.
3. **Reserved virtual identity:** `TimeBot` has no `ClientId` and cannot be
   claimed by a real client while enabled (`433`), preventing spoofing or echo
   loops.
4. **Stateless 1-for-1 response:** Repeated `!time` commands produce strictly
   one reply per valid trigger per intended recipient with zero persistent
   growth; existing transport output-buffer limits and slow-reader eviction
   govern every queued bot line automatically.

---

## 8. Integration Plan (CORE-01 Ownership & Zero-Conflict Boundaries)

- **Person 2 files (OPT-05):**
  - `include/protocol/TimeBot.hpp` — abstract `BotResponder`, read-only
    `BotChannelLookup`, and concrete `TimeBot` class (uses `include/` headers
    only; no dependency on `src/channels/`).
  - `src/protocol/TimeBot.cpp` — `TimeBot` implementation (`IRC_ENABLE_BOT`,
    `IRC_BOT_LOCATION` sanitization, `<ctime>` formatting, reply routing).
  - `include/commands/auth/PrivmsgRouter.hpp` & `src/commands/auth/PrivmsgRouter.cpp` —
    optional `BotResponder *bot = 0` constructor argument (pure virtual hook;
    zero link dependency on `TimeBot.cpp`, preserving all existing unit tests).
  - `include/commands/auth/NickHandler.hpp` & `src/commands/auth/NickHandler.cpp` —
    optional `const BotResponder *bot = 0` constructor argument for `433`
    reservation when enabled (zero link dependency on `TimeBot.cpp`).
- **Cross-boundary files (requires Person 1 approval; coordinate with Person 3
  so no other branch touches these files):**
  - `Makefile` — add `protocol/TimeBot.cpp` to `FILES`.
  - `src/main.cpp` — add a local `BotChannelLookupAdapter` (same pattern as
    `ChannelServiceAdapter`), construct `irc::TimeBot` from environment, and
    pass `&timeBot` to `NickHandler` and `PrivmsgRouter`.
- **Untouched boundaries:** `src/net/`, `include/contracts/`, `src/channels/`,
  and `src/commands/channel/` remain completely untouched by OPT-05.
- **Verification plan (OPT-06):**
  - Unit suite `tests/protocol/time_bot.cpp` (wired in `tests/protocol/run.py`)
    covering disabled mode, trigger matching, exact formatting with/without
    location, `IRC_BOT_LOCATION` sanitization/truncation, nick reservation,
    unregistered rejection, channel permission checks, and self-loop safety.
  - Runtime integration suite `tests/runtime/bot_time.py` covering disabled vs
    enabled `ircserv`, private & channel `!time`, location suffix, post-rename
    nickname, `403`/`404` permission denials, ignored commands/messages, and
    repeated-trigger bounded output.
  - Concise user/reviewer activation guide in `docs/bot-time.md`.
