# Mandatory channel review (CHAN-45)

The following checks ran locally on Linux against the merged server at
`5635733`, with the additional mode-state assertions in this branch.
Run from the root with a C++98 compiler, Python 3, pexpect and Irssi.
The reference client used for this run was Irssi 1.4.5.

```sh
make
python3 tests/channels/run.py
python3 tests/runtime/permissions.py
python3 tests/runtime/channel_modes.py
python3 tests/runtime/channel_disconnect.py
python3 tests/runtime/irssi_channels.py
python3 tests/runtime/irssi_modes.py
python3 tests/runtime/irssi_kick.py
```

| Check | What the reviewer should observe |
| --- | --- |
| Permissions (37 cases) | Four TCP clients exercise #alpha and #beta with different operators. Accepted changes affect the intended channel. Each of +i/-i, +t/-t, +k/-k and +l/-l is checked through a MODE query, and +o/-o through NAMES. Rejected operations preserve the previous state. |
| Admission and departure | A key, invitation and member limit are enforced together. Removing the last operator leaves the other members in place. Recreating an empty channel starts fresh. |
| Rename and disconnect | Shared peers receive a single rename or QUIT. An outsider receives neither. Nickname reuse restores neither invitations nor operator privileges. |
| Irssi walkthroughs | Owner invites Member, changes the topic, grants operator status and kicks Member. The client can rejoin after an eligible kick and respond to keepalive on the same connection. Members see a masked key in MODE queries. |

For the joint run, the protocol owner can follow the README channel walkthrough
with the channel owner. Record both participants, the reviewed commit and any
discrepancies in the PR before handing approval to the NET-45 release lead.
