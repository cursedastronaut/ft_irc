# Mandatory release verification (NET-41 and NET-45)

Run the following on the candidate merged into test, from a clean Linux
checkout with a C++98 compiler, Irssi and python3-pexpect installed:

```sh
bash tests/release/mandatory.sh
python3 tests/runtime/resources.py
```

The first command rebuilds ircserv and stops on the first failure. It covers
the contracts, transport, protocol, channels, fixtures, README, authentication
order, private and channel traffic, operator permissions, disconnects and
the reference-client walkthroughs. A client with the wrong password must
receive no welcome; after a valid registration and an eligible kick the
same Irssi session can rejoin and answer a keepalive. The second command is
provided by NET-43. The NET CI job also runs it with heap instrumentation.

## Compiler and transport audit

A clean build of the combined candidate passed locally on Linux with GCC 14.2
and the flags below. The CI compiler matrix repeats it with GCC and Clang.

```sh
make fclean
make -j2 ircserv CXXFLAGS='-std=c++98 -Wall -Wextra -Werror -pedantic-errors -Iinclude -Isrc'
readelf -d ircserv
nm -u ircserv | c++filt
grep -nE '::(poll|accept|recv|send|fcntl)\(' src/net/ServerConfig.cpp
```

The linked libraries were libc, libstdc++ and libgcc_s. The Linux binary
imports the subject-listed socket, poll, fcntl and signal functions plus
C/C++ runtime functions. There is one poll call site. Both fcntl calls use
F_SETFL with O_NONBLOCK. Native macOS execution was not covered.

## Integration and release decision

Local integration started at test commit 084245d and included 8417fc0
(bounds and slow readers), 85355b3 (allocation failure) and acce2e8
(descriptor reuse and resource checks). The project lead reported the
previous work reviewed. Record the merged commit and its CI result on #144
when making the release decision for these additional changes.

One cross-subsystem example for the review: a private message resolves
the target nickname in the registry. PrivmsgRouter enqueues the formatted
line for that client ID. The transport checks the pending byte limit before
queueing the frame and resumes partial writes on POLLOUT. The output fixture
checks the bytes at the receiving socket and the cleanup of an over-limit
peer independently.

The combined candidate passed the complete checklist, including all 37
permission cases and all five Irssi walkthroughs. The separate Linux resource
check also passed. See the NET-43 notes for the local LeakSanitizer limitation.
