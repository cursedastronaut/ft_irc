# Optional File-Transfer Setup and Topology (OPT-09)

File transfer in `ft_irc` is an **optional bonus** built on standard IRC
CTCP/DCC signaling with existing IRC clients. It follows the architecture
approved in [docs/file-transfer-architecture.md](file-transfer-architecture.md)
and has been verified on Linux (including WSL Ubuntu) with the project's
reference client **Irssi 1.4.5** ([docs/reference-client.md](reference-client.md)).

## 1. Transfer Topology: Direct Client-to-Client (Not Through `ircserv`)

File data **does not travel through `ircserv`**. The transfer uses two separate
paths:

1. **IRC signaling plane (through `ircserv`):**
   - `PRIVMSG <nick> :\x01DCC SEND <filename> <ip_u32> <port> <size>\x01`
   - `PRIVMSG <nick> :\x01DCC RESUME <filename> <port> <pos>\x01`
   - `PRIVMSG <nick> :\x01DCC ACCEPT <filename> <port> <pos>\x01`
   - `NOTICE <nick> :\x01DCC REJECT SEND|GET <filename>\x01` (sent by Irssi on `/dcc close`)
   - `ircserv` routes these bounded (<=512-byte) private IRC lines verbatim to
     the single named registered recipient without parsing CTCP/DCC payloads,
     without opening any transfer sockets, and without reading or writing any
     files on the server host.
2. **P2P data plane (directly client-to-client):**
   - The sending client opens a local TCP listening socket and advertises its
     IPv4 address and ephemeral port inside the `DCC SEND` offer.
   - When the receiver accepts (`/dcc get`), the receiving client opens a
     **direct TCP connection to the sender's client** and streams file bytes
     plus 4-byte big-endian cumulative ACKs directly between the two clients.
   - Zero file bytes and zero extra server file descriptors ever touch
     `ircserv`.

## 2. Signaling vs. Verified Transfer Completion

Successful IRC signaling and verified file-transfer completion are distinct
milestones and must be verified separately:

- **Signaling succeeded** means only that `ircserv` delivered the `PRIVMSG`
  (`DCC SEND`, `DCC RESUME`, `DCC ACCEPT`) or private `NOTICE` (`DCC REJECT`)
  line intact to the intended registered recipient. It does **not** guarantee
  that the receiver can reach the sender's TCP socket or that any file bytes
  transferred.
- **Transfer completion verified** means the direct client-to-client TCP
  connection succeeded, the sender streamed all bytes, the receiver saved the
  file locally, **and** the downloaded file matches the source fixture
  **byte-for-byte** (for example via `cmp` or `sha256sum`).

## 3. Reproducible Local Setup (Irssi 1.4.5 on Loopback)

### Prerequisites

- Linux (or WSL Ubuntu) with a C++98 compiler, `make`, `irssi` 1.4.5, and
  Python 3 + `pexpect` (for automated verification).
- From the repository root, build and start `ircserv` in Terminal 1:

```sh
make
./ircserv 6667 demo
```

Prepare a small local fixture file and a separate download directory so sender
and receiver paths stay distinct:

```sh
mkdir -p /tmp/ft_irc_dcc_src /tmp/ft_irc_dcc_dl
printf 'ft_irc optional DCC transfer check\n' > /tmp/ft_irc_dcc_src/sample.txt
sha256sum /tmp/ft_irc_dcc_src/sample.txt
```

### Step-by-Step Two-Client Walkthrough

Open two clean Irssi sessions (Terminals 2 and 3) connected to `127.0.0.1`:

- **Sender (`Alice`):**
  ```text
  /connect 127.0.0.1 6667 demo Alice
  /set dcc_own_ip 127.0.0.1
  ```
- **Receiver (`Bob`):**
  ```text
  /connect 127.0.0.1 6667 demo Bob
  /set dcc_download_path /tmp/ft_irc_dcc_dl
  ```

*(Note: when connected to `127.0.0.1`, Irssi 1.4.5 already advertises `127.0.0.1`
/ `2130706433` automatically, but setting `/set dcc_own_ip 127.0.0.1` explicitly
eliminates ambiguity on hosts with multiple interfaces or container/WSL routing.)*

#### A. Complete Transfer and Byte-for-Byte Verification

1. **Alice** offers the file:
   ```text
   /dcc send Bob /tmp/ft_irc_dcc_src/sample.txt
   ```
   Bob sees the incoming `DCC SEND` request from `Alice` (`sample.txt`).
2. **Bob** accepts the transfer:
   ```text
   /dcc get Alice
   ```
   Use `/dcc` (or `/dcc list`) in either session to observe status.
3. Verify **byte-for-byte completion** in a shell:
   ```sh
   cmp -s /tmp/ft_irc_dcc_src/sample.txt /tmp/ft_irc_dcc_dl/sample.txt && echo "EXACT MATCH"
   sha256sum /tmp/ft_irc_dcc_src/sample.txt /tmp/ft_irc_dcc_dl/sample.txt
   ```
4. Confirm ordinary IRC chat and keepalive still work on both sessions:
   - Alice: `/msg Bob transfer complete` and `/quote PING :after-transfer`
   - Bob: `/msg Alice confirmed` and `/quote PING :after-transfer`

#### B. Transfer Cancellation

1. **Alice** sends a second offer:
   ```text
   /dcc send Bob /tmp/ft_irc_dcc_src/sample.txt
   ```
2. **Bob** rejects/cancels before accepting (or during an active transfer):
   ```text
   /dcc close get Alice
   ```
   *(To cancel from the sender side instead, Alice runs `/dcc close send Bob`.)*
3. Irssi sends `NOTICE Alice :\x01DCC REJECT SEND sample.txt\x01` through
   `ircserv`, which forwards the private `NOTICE` verbatim to `Alice` without
   emitting `421 Unknown command`. Both sessions continue handling `/msg` and
   `/quote PING` normally.

#### C. Optional Resume (Existing Partial Download)

If `/tmp/ft_irc_dcc_dl/sample.txt` already contains a partial prefix of the
offered file, Bob can request resume instead of overwriting:

```text
/dcc resume Alice
```

`ircserv` forwards `PRIVMSG Alice :\x01DCC RESUME ...\x01` and
`PRIVMSG Bob :\x01DCC ACCEPT ...\x01`, after which Irssi completes the remaining
bytes directly over P2P TCP.

### Automated Reproducible Checks

From the repository root after running `make`:

```sh
python3 tests/runtime/dcc_signaling.py
python3 tests/runtime/file_transfer.py
python3 tests/runtime/transfer_responsiveness.py
```

- `tests/runtime/dcc_signaling.py` verifies `DCC SEND`/`RESUME`/`ACCEPT`/`NOTICE`
  `DCC REJECT` recipient isolation, malformed/truncated `\x01` and
  path-traversal payload safety, and unregistered/unknown/channel handling.
- `tests/runtime/file_transfer.py` runs an end-to-end Irssi 1.4.5 transfer with
  byte-for-byte comparison, pre-accept Irssi cancellation, and mid-flight P2P
  cancellation while checking IRC chat, `PING`/`PONG`, and server filesystem
  isolation.
- `tests/runtime/transfer_responsiveness.py` verifies chat/keepalive latency,
  zero leaked server FDs, and clean shutdown during active and cancelled P2P
  transfers.

## 4. Network and NAT Assumptions

| Topology | Settings Required | Reachability Requirement |
| --- | --- | --- |
| **Loopback (same host)** | Both clients connect to `127.0.0.1`; optionally `/set dcc_own_ip 127.0.0.1` on sender. | Direct `127.0.0.1:<ephemeral>` TCP reachability (works out of the box on Linux/WSL). |
| **Same IPv4 LAN** | Sender sets `/set dcc_own_ip <sender_lan_ip>` and optionally `/set dcc_port <low> <high>`. | Sender host firewall must allow inbound TCP from receiver on the chosen port(s). |
| **Across NAT / Internet** | Sender needs a public/forwarded IP in `/set dcc_own_ip <public_ip>` and port forwarding matching `/set dcc_port <low> <high>`. | At least one peer must accept inbound TCP; `ircserv` provides **no** relay/proxy. |

## 5. Known NAT, Security, and Client Limitations

- **No server-side relay or proxy:** If both peers sit behind symmetric NAT or
  strict firewalls without port forwarding, IRC signaling succeeds while the
  direct P2P TCP connection times out. This is an intentional boundary so
  `ircserv` stays non-blocking, single-`poll()`, and free of bulk transfer I/O.
- **Wrong auto-detected sender IP (NAT / WSL / Docker / VPN):** If the sender
  advertises an unroutable private address (such as a container or WSL internal
  IP to an external machine), `/dcc get` hangs until timeout. Set
  `/set dcc_own_ip <reachable_ipv4>` on the sender.
- **Sender-side filename sanitization is client-managed:** `ircserv` treats
  filenames as opaque IRC text and never touches the server filesystem. Irssi
  strips directory components when advertising and writes only inside
  `dcc_download_path`; other IRC clients enforce their own download-directory
  policies.
- **RFC 2812 512-byte line limit:** Very long filenames that push the full
  `PRIVMSG` or `NOTICE` line past 512 bytes are rejected by `ircserv`'s input
  bounds (disconnecting only the offending client).
- **Private-only `NOTICE` forwarding:** Per RFC 2812 Section 3.3.2 and
  `OPT-01`, `ircserv` forwards `NOTICE` only between registered users on
  private nickname targets and silently drops invalid, channel, or unknown
  `NOTICE` targets with zero numeric replies.
- **No automated confirmation on the server:** Because `ircserv` never observes
  P2P data sockets, only the participating clients (or an external byte-for-byte
  comparison such as `cmp`/`sha256sum`) can confirm transfer completion.
