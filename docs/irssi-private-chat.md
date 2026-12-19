# Private chat in Irssi

Run `make && ./ircserv 6667 demo`. Start two Irssi instances in separate
terminals and connect with `/connect 127.0.0.1 6667 demo Alice` and
`/connect 127.0.0.1 6667 demo Bob`. No shared channel is required.

1. Alice sends `/msg Bob first private message`. Bob sees the full text from Alice.
2. Bob enters `/nick Bobby` and sees his own nickname change.
3. Alice sends `/msg Bob previous nickname`. The server reports 401 (no such nick).
4. Alice sends `/msg Bobby second private message`. Bobby receives it.
5. Bobby sends `/msg Alice received after rename`. Alice sees Bobby as the sender.

After building, run `python3 tests/runtime/private_chat.py` for recipient isolation
and `python3 tests/runtime/irssi_private.py` for the two-client walkthrough.
The latter requires Irssi and Python pexpect. Tested with Irssi 1.4.5 on Linux.
