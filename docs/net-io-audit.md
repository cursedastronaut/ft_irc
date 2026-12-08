# Transport I/O & Readiness Audit (NET-42)

This document audits every `poll`, `accept`, `recv`, and `send` call site in the
repository against `[CORE-04]` (`docs/io-policy.md`).

## Summary

- **Single `poll()` call site:** 1 (`ServerConfig::waitForEvents`).
- **Transport-only raw I/O:** all `accept`, `recv`, and `send` calls live inside
  `src/net/ServerConfig.cpp`. No protocol, auth, or channel handler performs raw
  socket I/O.
- **Zero `errno` inspection:** no code path reads `errno`, `EAGAIN`, or
  `EWOULDBLOCK` after `recv()` or `send()`.
- **Bounded close flushing:** `requestDisconnection(..., true)` performs no
  immediate `send()`, drains strictly via `POLLOUT` readiness, and enforces a
  hard timeout (`_flush_timeout_sec`).

## Allowed Call Sites

| Syscall | File & Function | Readiness Guard & Single-Step Guarantee | Return-Value Handling (No `errno`) |
| --- | --- | --- | --- |
| `::poll` | `src/net/ServerConfig.cpp` — `ServerConfig::waitForEvents` | Clears every `revents` entry before calling `::poll(&_poll_fds[0], _poll_fds.size(), timeout_ms)`. | Delegated to `handlePollResult`: checks signal stop flag, shuts down and throws `PollException` on unrecoverable error. |
| `::accept` | `src/net/ServerConfig.cpp` — `ServerConfig::acceptReadyClient` | Guarded by `isListenerReady()` (`_poll_fds[0].revents & POLLIN`), clears `POLLIN` before calling `::accept`. Configures `::fcntl(fd, F_SETFL, O_NONBLOCK)`. | Negative return simply aborts acceptance without reading `errno`. |
| `::recv` (2 mutually exclusive buffer branches) | `src/net/ServerConfig.cpp` — `ServerConfig::readReadyClient` | Reached from `main.cpp` via `readAllReadyClients()` only when `waitForEvents()` returned a positive count. Re-checks `(_poll_fds[i].revents & POLLIN) != 0`, clears `POLLIN` before the single `::recv` call (stack buffer when within `CLIENT_READ_BUF_SIZE`, vector otherwise). No drain loop. | Delegated to `handleRecvResult`: positive appends to `in_buf` and returns to `poll()`; `0` marks client for cleanup (`Peer closed connection`); negative marks client for cleanup (`Fatal read failure`). |
| `::send` | `src/net/ServerConfig.cpp` — `ServerConfig::writeReadyClient` | Reached from `main.cpp` via `writeAllReadyClients()` only when `waitForEvents()` returned a positive count. Verifies `hasPendingOutput()`, re-checks `(_poll_fds[i].revents & POLLOUT) != 0`, clears `POLLOUT` before the single `::send(..., IRC_SEND_FLAGS)` call. No flush loop. | Delegated to `handleSendResult`: positive advances `out_offset` (disabling `POLLOUT` when empty and marking for cleanup if `close_after_flush` is set); zero or negative marks client for cleanup (`Fatal write failure`). |

## Close-Flushing Trace

1. `ServerConfig::requestDisconnection(id, reason, true)` never invokes `::send`
   or `::recv`. If no output is queued, it marks the client for cleanup directly.
2. When output is queued, it sets `close_after_flush = true`, records
   `flush_started_at`, clears `in_buf`, disables `POLLIN`, and leaves `POLLOUT`
   enabled.
3. Pending bytes are written solely from subsequent `poll()` cycles via
   `writeAllReadyClients()` -> `writeReadyClient()`.
4. Once `out_buf` drains, `handleSendResult()` clears `POLLOUT` and calls
   `markClientForCleanup()`, finalized by `cleanupMarkedClients()`.
5. If the peer stops reading, `enforceFlushCloseBounds()` drops the remaining
   buffer and marks the client for cleanup after `_flush_timeout_sec` seconds
   (default: 3s), bounded by `FLUSH_POLL_TIMEOUT_MS` (100ms).

## Verification Commands

```sh
# 1. Confirm single poll() call site
grep -rn "poll(" src/ include/

# 2. Confirm all recv()/send()/accept() calls are in src/net/ServerConfig.cpp only
grep -rnE '\b(recv|send|accept)\s*\(' src/ include/

# 3. Confirm zero errno / EAGAIN / EWOULDBLOCK usage across src/ and include/
! grep -rnE '\b(errno|EAGAIN|EWOULDBLOCK)\b|<c?errno(\.h)?>' src/ include/

# 4. Run transport unit suites and registered-protocol smoke test
python3 tests/net/run.py
python3 tests/net/run.py --suite registered_protocol_smoke
```
