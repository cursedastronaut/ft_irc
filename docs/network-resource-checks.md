# Linux resource checks (NET-39 and NET-43)

From the repository root, run:

```sh
python3 tests/net/run.py --suite socket
make fclean && make -j2 ircserv
python3 tests/runtime/resources.py
```

The socket fixture repeats 48 admissions on a reused descriptor. It submits a
late disconnect for the previous client ID after the replacement connects,
checks that both buffers start empty, and compares transport and poll counts
with the listener-only baseline after each removal.

The process test keeps one registered witness online while 24 sessions use
the same nickname, join a channel, then alternate QUIT and socket close.
Each departure must restore the server's original descriptor numbers and
targets as observed through Linux procfs. The witness receives PONG before
SIGTERM, then observes EOF and a successful server exit.

For a heap check, use a fresh instrumented build (the Makefile does not
track flag changes):

```sh
make fclean
make -j2 ircserv CXXFLAGS='-std=c++98 -Wall -Wextra -Werror -Iinclude -Isrc -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer'
ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 python3 tests/runtime/resources.py
```

The descriptor check and ASan/UBSan run passed locally with GCC. The local
tracing environment prevents LeakSanitizer from scanning at exit. GitHub CI
runs this command with leak detection enabled on Linux.
