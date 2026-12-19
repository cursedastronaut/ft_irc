## Build, Networking, and Platform Setup (Person 1 Contribution)

### Build Requirements and Compiler Flags

`ircserv` targets ISO **C++98** with zero external libraries and no `fork()`.
The root `Makefile` compiles with:

* **Compiler:** `c++` (`CXX = c++`, verified with both `g++` and `clang++` in CI)

* **Flags:** `-O3 -Wall -Wextra -Werror -Iinclude -Isrc -std=c++98 -MMD -MP`

### Make Targets

| Target | Action |
| ----- | ----- |
| `make` / `make all` / `make ircserv` | Build the `ircserv` binary |
| `make clean` | Remove object and dependency files (`obj/`) |
| `make fclean` | Remove `obj/` and the `ircserv` binary |
| `make re` | Full clean rebuild |
| `make net_test` | Run transport unit and smoke tests (`tests/net/run.py`) |
| `make proto_test` | Run protocol parser/dispatcher unit tests (`tests/protocol/run.py`) |
| `make chan_test` | Run channel unit tests (`tests/channels/run.py`) |
| `make all_tests` | Run `net_test`, `proto_test`, and `chan_test` |
| `make net_mem_test` | Run transport tests with sanitizers / Valgrind |
| `make proto_mem_test` | Run protocol tests with sanitizers |
| `make chan_mem_test` | Run channel tests with sanitizers |
| `make all_mem_tests` | Run all memory/sanitizer test targets |

### CLI Usage and Startup

```sh
make
./ircserv <port> <password>
```

* **Arguments:** both `<port>` and `<password>` are required (`argc == 3`).
  * `<port>` must be an unsigned decimal integer in the range `1`–`65535`.
  * `<password>` must be non-empty (choose a local test password; never commit real secrets).

* **Startup output:** on success, `ircserv` binds and listens on all IPv4 interfaces (`INADDR_ANY`) and prints its listening status without echoing the password:

  ```text
  ircserv: Port: <port> | Listening: yes | Connected CLient: 0
  ```

* **Shutdown:** `SIGINT` (`Ctrl+C`) and `SIGTERM` trigger graceful shutdown, stopping new admissions, notifying protocol/channel layers, and closing all open sockets.

### Port Choice

* Although the parser accepts `1`–`65535`, ports `1`–`1023` are privileged on Unix-like systems and fail to bind without elevated privileges.

* Use an unprivileged port such as `6667` (standard IRC port) or any available port `>= 1024`.

* The listener sets `SO_REUSEADDR` to allow quick restarts on the same port.

### Single-`poll()` Transport Design

* **One event loop:** a single `poll()` call site (`ServerConfig::waitForEvents`) multiplexes the listening socket (`POLLIN`), client reads (`POLLIN`), and on-demand client writes (`POLLOUT`).

* **Non-blocking I/O:** both the listener and every accepted client socket are placed in non-blocking mode immediately via `fcntl(fd, F_SETFL, O_NONBLOCK)`.

* **Strict readiness and partial I/O:** each `poll()` cycle executes at most one `recv()` and one `send()` per ready client socket, never looping to drain or flush. Partial reads accumulate in per-client input buffers until `\r\n` or `\n` is received; partial writes advance an output offset and resume on the next `POLLOUT`.

* **Return-value-only error handling:** `errno` is never inspected after `recv()` or `send()`. A `recv()` returning `<= 0` or a `send()` returning `<= 0` marks the client for cleanup.

* **Fairness and bounds:** per-cycle read/write/dispatch budgets (`CLIENT_READ_BUF_SIZE = 512`, `DEFAULT_LINE_BUDGET = 4`, `DEFAULT_DISPATCH_BYTE_BUDGET = 2048`, `DEFAULT_WRITE_BYTE_BUDGET = 4096`, `DEFAULT_IN_BUF_HIGH_WATER = 4096`), a connection cap (`MAX_CLIENT = 10` by default in `include/settings.hpp`), and a bounded close-after-flush timeout (`DEFAULT_FLUSH_TIMEOUT_SEC = 3`) prevent a single slow or flooding peer from stalling the server.

### Platform Support and macOS Caveat

* **Linux (primary and CI-tested target):** automated CI builds and tests run on Linux (`ubuntu-24.04` / `ubuntu-latest`) with `g++`, `clang++`, sanitizers, Valgrind, and `irssi`.

* **macOS caveat:**
  * Per the 42 `ft_irc` subject, non-blocking sockets use strictly `fcntl(fd, F_SETFL, O_NONBLOCK)` (no `F_GETFL` or extra flags).
  * Because `MSG_NOSIGNAL` is unavailable on macOS, `ServerConfig.cpp` guards `MSG_NOSIGNAL` with `#ifdef` (falling back to `0`) and ignores `SIGPIPE` via `sigaction` so writes to closed peers do not terminate the process.
  * **No cross-platform CI guarantee:** macOS builds are not executed in the repository's GitHub Actions workflows, so macOS support is best-effort and must be verified locally on macOS when needed. Native Windows is not supported (use Linux or WSL).