#!/usr/bin/env bash
# Run from any directory. Requires a C++98 toolchain, Irssi and python3-pexpect.
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1
make fclean
make -j2 ircserv
for suite in contracts net protocol channels; do
    python3 "tests/$suite/run.py"
done
python3 -m unittest discover -s tests/fixtures -p 'test_*.py'
python3 -m unittest discover -s tests/support -p 'test_*.py'
python3 tests/docs/readme.py
for scenario in registration private_chat channel_disconnect channel_modes permissions \
                irssi_handshake irssi_private irssi_channels irssi_modes irssi_kick; do
    python3 "tests/runtime/$scenario.py"
done
