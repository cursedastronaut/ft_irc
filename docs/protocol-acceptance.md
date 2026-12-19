# Protocol and README review (PROTO-45)

Base tested: `test` at `5635733`, Linux, Irssi 1.4.5. Run from the repository root
with Python 3 and pexpect installed. Each runtime test starts a new server and
allocates its own port.

```sh
make
python3 tests/docs/readme.py
python3 tests/protocol/run.py
python3 tests/runtime/registration.py
python3 tests/runtime/private_chat.py
python3 tests/runtime/channel_disconnect.py
python3 tests/runtime/irssi_handshake.py
python3 tests/runtime/irssi_private.py
```

The protocol runner exercises parsing, identity and nickname indexing, registration
order, reply formatting, malformed input, QUIT and private-message routing. All
159 named checks passed locally. The TCP tests verify that private traffic reaches
only its recipient and that two clients sharing several channels see one rename.
Irssi received its welcome and a PONG after a second client joined. After Bob
changed nick to Bobby, sending to Bob returned 401 and Bobby received the message.

For the joint review, follow the README from a clean checkout and use the two
Irssi sessions to repeat the private-chat example. Confirm the attribution
line, platform limitations, resources and AI disclosure with the contributors.
Record the reviewing teammate and result on the PR before marking #143 complete.
