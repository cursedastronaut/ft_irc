# Optional Features Constraints Audit (OPT-03)

This audit verifies that all nine optional bonus branches (`OPT-01` through
`OPT-09`) combine with zero file collisions and preserve every mandatory
`ft_irc` constraint (`CORE-04`, strict C++98, zero external libraries, single
`poll()` loop, zero `errno`/`EAGAIN`/`EWOULDBLOCK` inspection, no custom IRC
client, and zero arbitrary server filesystem access).

Reproducible audit script: `tests/release/optional_audit.sh`.

## 1. Combined 9-Branch Disjointness & Git State Audit

All 9 worktrees branch cleanly from `test` at `959401d` with **zero**
commits, **zero** pushes, **zero** build artifacts inside any worktree, and
**20 strictly disjoint files** across all 9 branches (zero merge conflicts when
merged in order into `test`):

| Ticket | Branch | Worktree | Files Touched | Peer Review |
| --- | --- | --- | --- | --- |
| OPT-01 | `docs/opt-01-file-transfer-architecture` | `.worktrees/opt-01` | `docs/file-transfer-architecture.md` | Approved (Person 2) |
| OPT-02 | `qa/opt-02-transport-responsiveness-transfer` | `.worktrees/opt-02` | `tests/runtime/transfer_responsiveness.py` | Approved (Person 2) |
| OPT-03 | `qa/opt-03-audit-optional-constraints` | `.worktrees/opt-03` | `docs/optional-audit.md`, `tests/release/optional_audit.sh` | Approved (Person 2) |
| OPT-04 | `docs/opt-04-bot-time-spec` | `.worktrees/opt-04` | `docs/bot-time-spec.md` | Approved (Person 3) |
| OPT-05 | `feat/opt-05-bot-time-implementation` | `.worktrees/opt-05` | `Makefile`, `src/main.cpp`, `include/commands/auth/NickHandler.hpp`, `src/commands/auth/NickHandler.cpp`, `include/protocol/TimeBot.hpp`, `src/protocol/TimeBot.cpp` | Approved (Person 3) |
| OPT-06 | `qa/opt-06-bot-time-tests-docs` | `.worktrees/opt-06` | `tests/protocol/run.py`, `tests/protocol/time_bot.cpp`, `tests/runtime/bot_time.py`, `docs/bot-time.md` | Approved (Person 3) |
| OPT-07 | `feat/opt-07-file-transfer-signaling` | `.worktrees/opt-07` | `src/protocol/DispatchProtocol.cpp`, `tests/runtime/dcc_signaling.py` | Approved (Person 1) |
| OPT-08 | `qa/opt-08-file-transfer-demo-cancel` | `.worktrees/opt-08` | `tests/runtime/file_transfer.py` | Approved (Person 1) |
| OPT-09 | `docs/opt-09-transfer-topology-setup` | `.worktrees/opt-09` | `docs/file-transfer-setup.md`, `README.md` | Approved (Person 1) |

- **Collision count across all 9 worktrees:** `0`
- **Commits/pushes beyond `959401d` across main repo and all 9 worktrees:** `0`

## 2. Compiler & Strict C++98 Build Verification

Verified in an isolated combined overlay (`/tmp/ft_irc_p1_audit`, removed after
testing) on Ubuntu 24.04 (WSL) using
`CXXFLAGS="-O3 -Wall -Wextra -Werror -pedantic-errors -Iinclude -Isrc -std=c++98 -MMD -MP"`:

| Compiler | Version | Result |
| --- | --- | --- |
| `g++` | `g++ (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0` | **PASS** (0 warnings, 0 errors) |
| `clang++` | `Ubuntu clang version 18.1.3 (1ubuntu1)` | **PASS** (0 warnings, 0 errors) |

## 3. Dynamic Library & Imported Symbol Audit

### `readelf -d ircserv | grep NEEDED`

```text
 0x0000000000000001 (NEEDED)             Shared library: [libstdc++.so.6]
 0x0000000000000001 (NEEDED)             Shared library: [libgcc_s.so.1]
 0x0000000000000001 (NEEDED)             Shared library: [libc.so.6]
```

Result: **Zero external libraries linked.**

### `nm -u ircserv | c++filt` (C / POSIX Import Surface)

- **Permitted transport/signal calls (strictly in `src/net/`):**
  `accept`, `bind`, `close`, `fcntl`, `listen`, `poll`, `recv`, `send`,
  `setsockopt`, `sigaction`, `sigemptyset`, `socket`.
- **Standard C++98 library calls (`<cstdlib>`, `<ctime>`, `<cctype>`, `<cstring>`):**
  `getenv`, `localtime`, `strftime`, `time`, `isalnum`, `isalpha`, `memcmp`,
  `memcpy`, `memmove`, `memset`, `strlen`, `toupper`, plus standard C++98
  `libstdc++` / `CXXABI` runtime symbols.
- **Forbidden symbols confirmed absent:**
  `__errno_location`, `select`, `epoll_*`, `kqueue`, `fork`, `vfork`,
  `pthread_create`, `system`, `popen`, `connect`, `open`, `open64`, `openat`,
  `fopen`, `freopen`, `stat`, `lstat`, `unlink`, `rename`, `mkdir`, `opendir`,
  `std::basic_filebuf`.

## 4. Static Mandatory-Constraint Source Checks

| Constraint | Verification | Result |
| --- | --- | --- |
| Single `poll()` call site | `grep -rn 'poll(' src/ include/` -> `src/net/ServerConfig.cpp:757` (`::poll(...)`) only | **PASS** (1 site) |
| Raw socket I/O confined to `src/net/` | `grep -rnE '\b(recv\|send\|accept\|socket\|bind\|listen\|connect)\s*\(' src/ include/` -> `ServerConfig.cpp` & `ScopedSocket.cpp` only (`0` outside `src/net/`) | **PASS** |
| Zero `errno`/`EAGAIN`/`EWOULDBLOCK` | `grep -rnE '\b(errno\|EAGAIN\|EWOULDBLOCK)\b\|<c?errno(\.h)?>' src/ include/` -> 0 hits | **PASS** |
| Zero `select`/`epoll`/`fork`/`pthread` | `grep -rnE '\b(select\|epoll_.*\|kqueue\|fork\|pthread_create\|system\|popen)\s*\(' src/ include/` -> 0 hits | **PASS** |
| Zero arbitrary server FS access | `grep -rnE '<fstream>\|\b(ifstream\|ofstream\|fopen\|open\|openat\|stat\|unlink\|mkdir\|opendir)\s*\(' src/ include/` -> 0 hits | **PASS** |
| CLI & client rules | `./ircserv <port> <password>` unchanged (`argc == 3`); file transfer uses existing Irssi 1.4.5 with direct P2P data sockets | **PASS** |

## 5. End-to-End Test Matrix (Combined 9-Branch Overlay)

Executed end-to-end via `bash tests/release/optional_audit.sh`:

| Suite / Check | Mode / Scope | Result |
| --- | --- | --- |
| `tests/release/mandatory.sh` | Optional bot **DISABLED** (`IRC_ENABLE_BOT` unset) | **PASS** (contracts, net, protocol, channels, fixtures, support, readme, 5 raw TCP runtime + 5 Irssi 1.4.5 runtime suites) |
| `tests/release/mandatory.sh` | Optional bot **ENABLED** (`IRC_ENABLE_BOT=1 IRC_BOT_LOCATION=Paris`) | **PASS** (all mandatory unit + raw TCP + Irssi suites unchanged) |
| `tests/protocol/run.py --suite time_bot` | OPT-06 C++98 unit suite | **PASS** (9/9) |
| `tests/runtime/bot_time.py` | OPT-06 live TCP bot isolation & trigger tests | **PASS** (6/6, 0.51s) |
| `tests/runtime/dcc_signaling.py` | OPT-07 DCC `PRIVMSG`/`NOTICE` signaling & safety | **PASS** (4/4, 9.51s) |
| `tests/runtime/file_transfer.py` | OPT-08 Irssi 1.4.5 byte-for-byte P2P transfer & cancels | **PASS** (3/3, 40.12s) |
| `tests/runtime/transfer_responsiveness.py` | OPT-02 chat/PING latency, zero FD leaks, mid-transfer SIGTERM | **PASS** (3/3, 2.13s) |
| `tests/runtime/resources.py` | Linux `/proc/<pid>/fd` descriptor ownership & shutdown | **PASS** (1/1, 0.03s) |
| `tests/docs/readme.py` | 42 README header, headings, and all local doc/test links | **PASS** (2/2, 0.001s) |

## 6. Reproduce

From a merged repository root (with Linux, `g++`, optional `clang++`, binutils,
`irssi` 1.4.5, and `python3-pexpect`):

```sh
bash tests/release/optional_audit.sh
```
