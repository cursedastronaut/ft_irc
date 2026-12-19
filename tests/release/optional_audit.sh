#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1

STRICT_FLAGS="-O3 -Wall -Wextra -Werror -pedantic-errors -Iinclude -Isrc -std=c++98 -MMD -MP"

! grep -rnE '\b(select|epoll_|kqueue|fork|vfork|pthread_create|system|popen|errno|EAGAIN|EWOULDBLOCK)\b' src/ include/
! grep -rnE '\b(recv|send|accept|socket|bind|listen|connect)\s*\(' src/ include/ | grep -v '^src/net/'

make fclean
make -j2 CXX=g++ CXXFLAGS="$STRICT_FLAGS" ircserv
command -v clang++ >/dev/null 2>&1 && { make fclean; make -j2 CXX=clang++ CXXFLAGS="$STRICT_FLAGS" ircserv; }
make fclean
make -j2 CXX=g++ CXXFLAGS="$STRICT_FLAGS" ircserv

readelf -d ircserv | grep -E '\(NEEDED\)' | grep -vE 'libstdc\+\+|libgcc_s|libc\.|libm\.' && exit 1 || true

env -u IRC_ENABLE_BOT -u IRC_BOT_LOCATION bash tests/release/mandatory.sh
env IRC_ENABLE_BOT=1 IRC_BOT_LOCATION=Paris bash tests/release/mandatory.sh

python3 tests/protocol/run.py --suite time_bot
for scenario in bot_time dcc_signaling file_transfer transfer_responsiveness; do
    python3 "tests/runtime/$scenario.py"
done
python3 tests/runtime/resources.py