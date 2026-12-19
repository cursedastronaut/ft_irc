#!/usr/bin/env python3
"""Build/run PROTO-02 parser tests; links src/protocol/Parser.cpp, no Server/socket."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
SUITES = {
	"parser": ["src/protocol/Parser.cpp"],
	"client_registry": ["src/protocol/ClientRegistry.cpp"],
	"pass_handler": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
					 "src/commands/auth/PassHandler.cpp",
					 "src/commands/auth/Welcome.cpp"],
	"nick_handler": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
					 "src/commands/auth/NickHandler.cpp",
					 "src/commands/auth/Welcome.cpp"],
	"user_handler": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
					 "src/commands/auth/UserHandler.cpp",
					 "src/commands/auth/Welcome.cpp"],
	"welcome": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
				"src/commands/auth/Welcome.cpp"],
	"privmsg_router": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
						"src/commands/auth/PrivmsgRouter.cpp"],
	"time_bot": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
				  "src/protocol/TimeBot.cpp",
				  "src/commands/auth/PrivmsgRouter.cpp",
				  "src/commands/auth/NickHandler.cpp",
				  "src/commands/auth/Welcome.cpp"],
	"quit_handler": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
					  "src/commands/auth/QuitHandler.cpp"],
	"registration_flow": ["src/protocol/ClientRegistry.cpp", "src/protocol/Reply.cpp",
						   "src/commands/auth/PassHandler.cpp",
						   "src/commands/auth/NickHandler.cpp",
						   "src/commands/auth/UserHandler.cpp",
						   "src/commands/auth/Welcome.cpp"],
	"reply": ["src/protocol/Reply.cpp"],
	"reply_fixtures": ["src/protocol/Reply.cpp"],
	"dispatcher": ["src/protocol/Dispatcher.cpp"],
	"dispatch_protocol": ["src/protocol/Parser.cpp", "src/protocol/Dispatcher.cpp",
						   "src/protocol/DispatchProtocol.cpp",
						   "src/protocol/ClientRegistry.cpp", "src/protocol/Guards.cpp",
						   "src/protocol/Reply.cpp"],
	"malformed_input_matrix": ["src/protocol/Parser.cpp", "src/protocol/Dispatcher.cpp",
						   "src/protocol/DispatchProtocol.cpp",
						   "src/protocol/ClientRegistry.cpp", "src/protocol/Guards.cpp",
						   "src/protocol/Reply.cpp", "src/commands/auth/PassHandler.cpp",
						   "src/commands/auth/NickHandler.cpp",
						   "src/commands/auth/UserHandler.cpp",
						   "src/commands/auth/Welcome.cpp"],
}


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--suite", choices=sorted(SUITES))
	parser.add_argument("--sanitizers", action="store_true")
	parser.add_argument("--no-leak-check", action="store_true",
						help="disable LeakSanitizer only in restricted local environments")
	args = parser.parse_args()
	if args.no_leak_check and not args.sanitizers:
		parser.error("--no-leak-check requires --sanitizers")
	compiler = shlex.split(os.environ.get("CXX", "c++"))
	flags = shlex.split(os.environ.get("CXXFLAGS", ""))
	flags += ["-std=c++98", "-Wall", "-Wextra", "-Werror", "-pedantic-errors"]
	flags += ["-I", str(ROOT / "include")]
	environment = os.environ.copy()
	if args.sanitizers:
		flags += ["-g", "-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
		leak_check = "0" if args.no_leak_check else "1"
		environment["ASAN_OPTIONS"] = "detect_leaks=" + leak_check + ":halt_on_error=1"
		environment["UBSAN_OPTIONS"] = "halt_on_error=1:print_stacktrace=1"
	suites = [args.suite] if args.suite else sorted(SUITES)
	try:
		with tempfile.TemporaryDirectory(prefix="ft-irc-protocol-") as temporary:
			for suite in suites:
				executable = Path(temporary) / suite
				sources = [str(ROOT / source) for source in SUITES[suite]]
				sources.append(str(ROOT / "tests" / "protocol" / (suite + ".cpp")))
				print("BUILD " + suite + " (" + " ".join(compiler) + ")", flush=True)
				subprocess.run(compiler + flags + sources + ["-o", str(executable)],
							   check=True, timeout=60, cwd=ROOT)
				subprocess.run([str(executable)], check=True, timeout=10,
							   cwd=temporary, env=environment)
	except (OSError, subprocess.SubprocessError) as error:
		print("Protocol tests failed: " + str(error), file=sys.stderr)
		return 1
	return 0


if __name__ == "__main__":
	sys.exit(main())
