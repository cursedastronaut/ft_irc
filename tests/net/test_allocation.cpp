#include "Test.hpp"
#include "net/ServerConfig.hpp"
#include <new>
#include <cstdlib>

namespace {
int remaining = -1;
}

void *operator new(std::size_t bytes) throw(std::bad_alloc)
{
	if (remaining == 0)
		throw std::bad_alloc();
	if (remaining > 0)
		--remaining;
	void *ptr = std::malloc(bytes ? bytes : 1);
	if (!ptr)
		throw std::bad_alloc();
	return ptr;
}

void operator delete(void *ptr) throw() { std::free(ptr); }

namespace {
enum Stage { Admission, Buffer };

bool exercise(Stage stage, int budget)
{
	irc::ScopedSocket peer;
	peer.openTcp(AF_INET);
	bool failed = false;
	const std::string message(100, 'a');
	try {
		irc::ServerConfig server(0, "test");
		server.initListener(INADDR_LOOPBACK, LISTEN_BACKLOG);
		struct sockaddr_in addr;
		socklen_t size = sizeof(addr);
		CHECK(::getsockname(server.getListenFd(), reinterpret_cast<sockaddr *>(&addr), &size) == 0);
		CHECK(::connect(peer.get(), reinterpret_cast<sockaddr *>(&addr), size) == 0);
		CHECK(server.waitForEvents(500) > 0);
		if (stage == Admission)
			remaining = budget;
		CHECK(server.acceptReadyClient() >= 0);
		if (stage == Buffer) {
			remaining = budget;
			CHECK(server.enqueueLine(server.getLastAcceptedClientId(), message) == Queued);
		}
		remaining = -1;
	} catch (const std::bad_alloc &) {
		remaining = -1;
		failed = true;
	}
	// The listening socket and all accepted sockets have unwound.
	struct pollfd fd = {peer.get(), POLLIN, 0};
	CHECK(::poll(&fd, 1, 500) > 0);
	char byte;
	CHECK(::recv(peer.get(), &byte, 1, 0) == 0);
	return failed;
}

void allocationCases()
{
	for (int stage = Admission; stage <= Buffer; ++stage) {
		int budget = 0;
		while (budget < 32 && exercise(static_cast<Stage>(stage), budget))
			++budget;
		CHECK(budget > 0 && budget < 32);
	}
}
}

int main() { return runTests("NET-35 allocation cleanup", allocationCases); }
