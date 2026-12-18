# Optional File-Transfer Architecture

This document defines and approves the optional file-transfer architecture for
`ft_irc`. File transfer is an **optional bonus** capability that operates
strictly without violating any mandatory server constraint (`CORE-04`, strict
C++98, zero external libraries, single `poll()` loop, no custom IRC client, and
zero server filesystem access).

## 1. Architectural Decision: Standard DCC Signaling + Direct Client-to-Client P2P Data

`ft_irc` adopts **standard IRC CTCP/DCC** (Direct Client-to-Client) as used by
existing IRC clients, targeting the project's reference client **Irssi 1.4.5**
(see `docs/reference-client.md`).

The architecture splits file transfer into two strictly isolated planes:

1. **Control / Signaling Plane (through `ircserv`)**:
   - Standard single-line IRC messages carrying CTCP-framed (`0x01` / `\x01`)
     DCC control directives between two registered users.
   - `ircserv` forwards these signaling lines through its existing non-blocking
     `poll()` transport and protocol routing without inspecting or acting on the
     payload contents.
2. **Data Plane (direct client-to-client P2P TCP)**:
   - File bytes and 4-byte big-endian cumulative ACK counters flow **directly**
     between the sender's client socket and the receiver's client socket.
   - `ircserv` **never** opens a DCC listening socket, **never** connects to a
     client's DCC port, **never** proxies or relays file bytes, and **never**
     reads or writes transferred files on the server host.

```text
Sender (Irssi 1.4.5)                   ircserv (single poll())                Receiver (Irssi 1.4.5)
--------------------                   -----------------------                ----------------------
1. Bind local P2P TCP listener
   (ip_u32, ephemeral port)
2. PRIVMSG Recv :\x01DCC SEND          --[validate <=512B, verify nick]--->   3. Receive offer line
   <file> <ip_u32> <port> <size>\x01      enqueueLine(Recv, event)               (exact \x01 payload)
                                                                              4. /dcc get Sender
5. <======================== Direct P2P TCP connection (file bytes + 4B ACKs) ======================>
   (bypasses ircserv completely: 0 server FDs, 0 server file-data bytes, 0 poll() load)

Alternative: Cancellation / rejection (/dcc close get|send <peer>):
7. Close local P2P socket              <--[private NOTICE forwarding]------   6. NOTICE <peer> :\x01DCC
   upon receiving DCC REJECT              (silent on invalid/missing/chan)       REJECT SEND|GET <file>\x01

Optional resume (/dcc resume Sender):
   PRIVMSG Sender :\x01DCC RESUME <file> <port> <pos>\x01  (via ircserv)
   PRIVMSG Recv   :\x01DCC ACCEPT <file> <port> <pos>\x01  (via ircserv)
```

## 2. Signaling Protocol & Explicit `NOTICE` Decision

### What `PRIVMSG` Already Covers

Inspection of the mandatory pipeline confirms that `PRIVMSG` already preserves
CTCP `\x01` (`0x01`) framing intact end-to-end:

- `ServerConfig::validateIncomingInput_` (`src/net/ServerConfig.cpp`) enforces
  line/buffer byte bounds (`512` / `8192`) without stripping `0x01`.
- `parseCommand` (`src/protocol/Parser.cpp`) extracts the trailing parameter
  verbatim after `:`.
- `buildEventLine` (`src/protocol/Reply.cpp`) and `ServerConfig::enqueueLine`
  reject only `\r` and `\n`, preserving `0x01`.
- `PrivmsgRouter::handle` (`src/commands/auth/PrivmsgRouter.cpp`) delivers
  private `PRIVMSG` strictly to the single resolved registered target nickname
  with the server-verified `:nick!user@ircserv` prefix.

Therefore, `DCC SEND`, `DCC RESUME`, and `DCC ACCEPT` already travel over
existing private `PRIVMSG` without server-side DCC parsing.

### Decision on `NOTICE`: Minimal Private `NOTICE` Forwarding IS Required

**Decision:** `ft_irc` is **not** `PRIVMSG`-only for DCC signaling; minimal
**private user-to-user `NOTICE` forwarding**.

**Rationale:**
- Verified live against Irssi 1.4.5: when either peer cancels a pending offer
  with `/dcc close` (`/dcc close get <sender>` or `/dcc close send <receiver>`),
  Irssi transmits `NOTICE <peer> :\x01DCC REJECT SEND|GET <filename>\x01`.
- Without `NOTICE` support, `ircserv` replies
  `:ircserv 421 <sender> NOTICE :Unknown command`. That violates RFC 2812
  Section 3.3.2 (*"automatic replies MUST NEVER be sent in response to a NOTICE
  message"*) and leaves the peer unaware that the transfer was rejected/cancelled,
  keeping its client-side DCC state open until manual close or timeout.

**Approved `NOTICE` Specification (strictly minimal scope):**
- **Registration required:** unregistered senders are dropped by the existing
  registration gate in `DispatchProtocol::online` with no reply.
- **Private nickname targets only:**
  - Must have at least 2 parameters (`<target>` and non-empty `<text>`).
  - Channel targets (`#...`, `&...`), empty targets, unknown nicknames, and
    missing/empty text are **silently ignored** (zero numeric replies, per
    RFC 2812 Section 3.3.2 — preventing reply loops and avoiding any channel
    broadcast surface).
- **Exact delivery:** builds `:sender!user@ircserv NOTICE <target> :<text>` via
  `buildEventLine` and queues it solely to the resolved recipient `ClientId` via
  `transport::enqueueLine`.
- **Opaque payload:** `ircserv` does not parse CTCP/DCC syntax inside `NOTICE`
  or `PRIVMSG`.
- **Channel `PRIVMSG` stays opaque:** `ChannelMessage.cpp` is left unchanged
  (mandatory behavior: opaque text broadcast to channel members only; `403` for
  unknown channel, `404` for non-members; never leaked to outsiders). DCC file
  transfer signaling is strictly private user-to-user (`PRIVMSG <nick>` and
  private `NOTICE <nick>`), and `ircserv` never inspects CTCP/DCC payloads in
  either private or channel `PRIVMSG`.
- **Bot isolation:** `NOTICE` must never trigger the optional `!time` bot.

## 3. Server vs. Client Responsibilities

| Concern | `ircserv` (Server) Responsibility | Existing IRC Client (Irssi 1.4.5) Responsibility |
| --- | --- | --- |
| Session & Identity | Enforce `PASS`/`NICK`/`USER` registration; stamp authentic `:nick!user@ircserv` prefix; prevent prefix spoofing. | Connect and authenticate using standard IRC commands. |
| DCC Signaling Transport | Route private `PRIVMSG` and private `NOTICE` lines verbatim (preserving `\x01`) to the single named registered recipient only. | Format and parse CTCP/DCC control messages (`DCC SEND`, `DCC RESUME`, `DCC ACCEPT`, `DCC REJECT`). |
| P2P Data Sockets | **None.** Never binds, accepts, connects, or proxies transfer sockets. | Sender binds/accepts local TCP data socket; receiver connects directly and streams file bytes + 4-byte ACKs. |
| Filesystem & Paths | **None.** Never interprets, validates, opens, reads, stats, or writes any filename or path. | Choose local source file, strip directory prefix when advertising filename, sanitize download paths (`dcc_download_path`), write output file. |
| Cancellation & Cleanup | Forward `NOTICE` (`DCC REJECT`) if sent; keep IRC control sessions healthy; clean up IRC client FD only if IRC session closes. | Close P2P TCP listening/transfer socket on `/dcc close send` or `/dcc close get`; enforce client-side DCC timeouts. |
| Integrity & Completion | **None.** Server delivery of a signaling line confirms signaling only, never file transfer completion. | Track transferred byte count, verify transfer completion, handle partial files/resume. |
| Line Bounds & Abuse Control | Enforce 512-byte line limit, bounded in/out buffers, CRLF rejection, and per-cycle work budgets. | Keep DCC signaling lines within RFC 2812's 512-byte limit. |

## 4. Network, Loopback, and NAT Assumptions

1. **Loopback / Same-Host Topology (Primary Reproducible Test Setup):**
   - Both Irssi instances (or standard DCC test peers) connect to `ircserv` on
     `127.0.0.1:<port>`.
   - The sender advertises `127.0.0.1` (`2130706433` as unsigned 32-bit IPv4
     integer). Verified with Irssi 1.4.5 over loopback: Irssi automatically uses
     `127.0.0.1` when connected to `127.0.0.1`; configure `/set dcc_own_ip 127.0.0.1`
     explicitly if a host's local routing/interface resolution selects a
     non-loopback address instead.
   - The receiver connects directly to `127.0.0.1:<ephemeral_port>`. No NAT
     traversal or firewall opening is required.
2. **Same-LAN Topology:**
   - Two hosts on the same routable IPv4 subnet connect to `ircserv` on the
     host's LAN IP.
   - The sender sets `/set dcc_own_ip <sender_lan_ip>` (and optionally
     `/set dcc_port <low> <high>`) and permits inbound TCP on those ports in its
     local firewall.
3. **NAT / Firewall Limitations (Explicitly Out of Scope for Server Relay):**
   - Standard active `DCC SEND` requires the receiver to connect to the sender's
     advertised IP and port. If the sender is behind NAT without port forwarding
     (or advertises an unroutable private/WSL address to an external host),
     IRC signaling succeeds while the direct P2P TCP connect fails or times out.
   - Reverse/passive DCC (`port = 0` with token) passes opaquely through
     `ircserv` as ordinary `PRIVMSG` lines, but still requires one peer to be
     directly reachable.
   - If both peers are behind symmetric NAT with no port forwarding, direct P2P
     transfer cannot complete; `ircserv` intentionally provides **no** relay,
     bounce, or proxy mode.
4. **Address Family:**
   - `ircserv` listens on IPv4 (`AF_INET`, `INADDR_ANY`), matching the project's
     mandatory transport (`docs/readme-net.md`). Because `ircserv` does not
     parse DCC address tokens, IPv4 integer addresses (and any client-supported
     IPv6 literal addresses where peers have IPv6 connectivity) pass through
     unchanged.

## 5. Security Limits & Mandatory Constraint Guarantees

All mandatory server guarantees remain strictly enforced:

1. **No Custom IRC Client or Custom Transfer Commands:**
   - File transfer relies solely on existing standard IRC clients (Irssi 1.4.5)
     and standard RFC 2812 `PRIVMSG` / `NOTICE` transport. No custom client
     binary and no proprietary file-transfer IRC verbs are permitted.
2. **Zero Arbitrary Server Filesystem Access:**
   - Client-supplied filenames (including path-traversal strings such as
     `../../etc/passwd`, absolute paths `/etc/shadow`, quoted names with spaces,
     or malformed tokens) are never interpreted as paths and never passed to any
     filesystem API (`open`, `fopen`, `stat`, `std::ifstream`, `std::ofstream`,
     etc.) inside `ircserv`.
   - The server binary contains zero file-transfer disk I/O code.
3. **Bounded 512-Byte IRC Lines & Buffer Caps:**
   - Every incoming signaling line is bounded by `DEFAULT_MAX_INPUT_LINE_BYTES`
     (`512` bytes) and `DEFAULT_MAX_INPUT_BUFFER_BYTES` (`8192` bytes) in
     `include/settings.hpp` (`ServerConfig::validateIncomingInput_`). Oversized
     or unterminated lines disconnect only the offending client.
   - Outgoing queues are bounded by `DEFAULT_MAX_OUTPUT_BUFFER_BYTES`
     (`262144` bytes). Embedded `\r` and `\n` are rejected in `Reply.cpp` and
     `ServerConfig::enqueueLine`, preventing CRLF line injection.
4. **Recipient Isolation & Identity Integrity:**
   - Unregistered clients cannot send `PRIVMSG` or `NOTICE`.
   - Private `PRIVMSG` and private `NOTICE` are enqueued exclusively to the
     single resolved recipient `ClientId`; outsiders and unrelated channels
     never receive private DCC offers or rejections.
   - Channel `PRIVMSG` continues to enforce existing membership rules (`403` /
     `404`) unchanged, and `NOTICE` ignores channel targets silently.
   - The server always overwrites any client-supplied prefix with the sender's
     authenticated `nick!user@ircserv` identity.
5. **Malformed Signaling Resilience:**
   - Truncated CTCP frames (missing trailing `\x01`), invalid numeric fields,
     unknown targets, rapid duplicate offers, and cancelled offers cannot crash
     `ircserv`, leak descriptors, or degrade other connected sessions.

## 6. Single-`poll()` Event Loop & Non-Blocking I/O Invariant

This architecture preserves every rule audited in `docs/net-io-audit.md`:

- **Single `poll()` call site:** `ServerConfig::waitForEvents` in
  `src/net/ServerConfig.cpp` remains the sole `::poll()` call in the codebase.
- **Transport-only raw I/O:** all `::accept`, `::recv`, and `::send` calls
  remain strictly confined to `src/net/ServerConfig.cpp`. File-transfer
  signaling uses exclusively `transport::enqueueLine`.
- **Zero `errno`/`EAGAIN`/`EWOULDBLOCK` inspection:** unchanged.
- **Zero blocking transfer paths:** `ircserv` performs no blocking socket I/O,
  no disk I/O, no `fork()`, and no background threads.
- **Responsiveness & clean teardown:** because file bytes bypass `ircserv`,
  active transfers, stalled P2P sockets, and mid-flight cancellations consume
  zero extra server file descriptors, cannot starve concurrent chat (`PRIVMSG`)
  or keepalive (`PING`/`PONG`), and cannot delay `SIGINT`/`SIGTERM` shutdown.
