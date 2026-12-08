#include "Test.hpp"
#include "channels/ChannelRegistry.hpp"
#include "commands/auth/NickHandler.hpp"
#include "commands/auth/PassHandler.hpp"
#include "commands/auth/PrivmsgRouter.hpp"
#include "commands/auth/QuitHandler.hpp"
#include "commands/auth/UserHandler.hpp"
#include "commands/channel/ChannelMessage.hpp"
#include "net/ScopedSocket.hpp"
#include "net/ServerConfig.hpp"
#include "protocol/DispatchProtocol.hpp"
#include "protocol/Dispatcher.hpp"

#include <arpa/inet.h>
#include <csignal>
#include <cstddef>
#include <cstring>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sstream>
#include <string>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

#ifdef MSG_NOSIGNAL
# define FIXTURE_SEND_FLAGS MSG_NOSIGNAL
#else
# define FIXTURE_SEND_FLAGS 0
#endif

namespace
{

const char *const kSmokePassword = "net40_smoke_secret";

class ScopedFd
{
private:
	int	_fd;

	ScopedFd(const ScopedFd &);
	ScopedFd &operator=(const ScopedFd &);

public:
	explicit ScopedFd(int fd = -1) : _fd(fd) {}
	~ScopedFd() { reset(-1); }

	int	get() const { return _fd; }

	void	reset(int new_fd = -1)
	{
		if (_fd >= 0 && _fd != new_fd)
			::close(_fd);
		_fd = new_fd;
	}
};

class ServerProtocol : public irc::DispatchProtocol
{
private:
	irc::ServerConfig		&_server;
	irc::ChannelRegistry	&_channels;
	irc::QuitHandler		&_quit;

public:
	ServerProtocol(irc::Dispatcher &dispatcher, irc::ClientRegistry &users,
				   irc::ServerConfig &server, irc::ChannelRegistry &channels,
				   irc::QuitHandler &quit)
		: irc::DispatchProtocol(dispatcher, users, server),
		  _server(server), _channels(channels), _quit(quit)
	{
		_server.setProtocol(this);
	}

	virtual ~ServerProtocol() { _server.setProtocol(0); }

	virtual void	disconnected(irc::ClientId id, const std::string &reason)
	{
		_quit.disconnected(id, reason);
		_channels.removeClient(id);
		irc::DispatchProtocol::disconnected(id, reason);
	}
};

class ChannelServiceAdapter : public irc::ChannelService
{
private:
	irc::ChannelRegistry	&_registry;

public:
	explicit ChannelServiceAdapter(irc::ChannelRegistry &registry)
		: _registry(registry) {}
	virtual ~ChannelServiceAdapter() {}

	virtual void	handle(irc::ClientId, const irc::ParsedCommand &) {}
	virtual void	removeClient(irc::ClientId actorId) { _registry.removeClient(actorId); }

	virtual std::vector<irc::ClientId>	peersOf(irc::ClientId actorId) const
	{
		return _registry.peersOf(actorId);
	}
};

bool	writeAllFd(int fd, const char *data, std::size_t len)
{
	std::size_t	written = 0;
	while (written < len)
	{
		const ssize_t	n = ::write(fd, data + written, len - written);
		if (n <= 0)
			return false;
		written += static_cast<std::size_t>(n);
	}
	return true;
}

bool	readAllPipeWithTimeout(int fd, std::string &out, int timeout_ms)
{
	int		remaining = timeout_ms;
	char	buf[256];
	while (remaining > 0)
	{
		struct pollfd	pfd;
		pfd.fd = fd;
		pfd.events = POLLIN;
		pfd.revents = 0;
		const int	step = (remaining > 20) ? 20 : remaining;
		const int	r = ::poll(&pfd, 1, step);
		if (r < 0)
			return false;
		if (r == 0)
		{
			remaining -= step;
			continue;
		}
		const ssize_t	n = ::read(fd, buf, sizeof(buf));
		if (n > 0)
			out.append(buf, static_cast<std::size_t>(n));
		else if (n == 0)
			return true;
		else
			return false;
	}
	return false;
}

int	runRegisteredServerChild(int ready_write_fd)
{
	try
	{
		if (!irc::ServerConfig::installShutdownSignals())
			return 2;

		irc::ServerConfig		serv(0, kSmokePassword);
		irc::ClientRegistry		registry;
		irc::Dispatcher			dispatcher;
		irc::ChannelRegistry	channels;
		ChannelServiceAdapter	channelService(channels);
		irc::QuitHandler		quitHandler(registry, serv, channelService);
		ServerProtocol			proto(dispatcher, registry, serv, channels, quitHandler);
		irc::ChannelContext		channelContext(channels, registry, serv);

		irc::PassHandler		passHandler(registry, serv, serv);
		dispatcher.registerHandler("PASS", &passHandler, 1);
		irc::NickHandler		nickHandler(registry, serv, channelService);
		dispatcher.registerHandler("NICK", &nickHandler, 0);
		irc::UserHandler		userHandler(registry, serv);
		dispatcher.registerHandler("USER", &userHandler, 4);

		irc::ChannelMessage		channelMessage(channelContext);
		irc::PrivmsgRouter		privmsgRouter(registry, serv, channelMessage);
		dispatcher.registerHandler("PRIVMSG", &privmsgRouter);
		dispatcher.registerHandler("QUIT", &quitHandler);

		serv.initListener(INADDR_LOOPBACK, LISTEN_BACKLOG);

		struct sockaddr_in	addr;
		socklen_t			len = sizeof(addr);
		std::memset(&addr, 0, sizeof(addr));
		if (::getsockname(serv.getListenFd(),
				reinterpret_cast<struct sockaddr *>(&addr), &len) < 0)
		{
			serv.closeListener();
			return 3;
		}
		const unsigned short	port = ntohs(addr.sin_port);
		std::ostringstream		oss;
		oss << port << '\n';
		const std::string		port_line = oss.str();
		if (!writeAllFd(ready_write_fd, port_line.data(), port_line.size()))
		{
			serv.closeListener();
			return 4;
		}
		::close(ready_write_fd);
		ready_write_fd = -1;

		while (serv.isListening() && !irc::ServerConfig::isStopRequested())
		{
			const int	timeout = serv.getEffectivePollTimeout(POLL_TIMEOUT_MS);
			const int	ready = serv.waitForEvents(timeout);
			if (irc::ServerConfig::isStopRequested())
				break;
			if (ready > 0)
			{
				if (serv.isListenerReady())
				{
					const int	client_fd = serv.acceptReadyClient();
					(void)client_fd;
				}
				serv.readAllReadyClients();
				serv.writeAllReadyClients();
			}
			if (irc::ServerConfig::isStopRequested())
				break;
			serv.dispatchAllReadyLines();
			serv.markErroredClientsForCleanup();
			serv.enforceFlushCloseBounds();
			serv.cleanupMarkedClients();
		}
		serv.closeListener();
		return 0;
	}
	catch (...)
	{
		if (ready_write_fd >= 0)
			::close(ready_write_fd);
		return 5;
	}
}

class ScopedRegisteredServer
{
private:
	pid_t			_pid;
	unsigned short	_port;
	bool			_reaped;

	ScopedRegisteredServer(const ScopedRegisteredServer &);
	ScopedRegisteredServer &operator=(const ScopedRegisteredServer &);

	int	terminateAndWait(int grace_ms)
	{
		if (_pid <= 0 || _reaped)
			return 0;
		::kill(_pid, SIGTERM);
		int	status = 0;
		int	remaining = grace_ms;
		while (remaining > 0)
		{
			const pid_t	res = ::waitpid(_pid, &status, WNOHANG);
			if (res == _pid)
			{
				_reaped = true;
				return status;
			}
			if (res < 0)
			{
				_reaped = true;
				return -1;
			}
			const int	step = (remaining > 20) ? 20 : remaining;
			::poll(0, 0, step);
			remaining -= step;
		}
		::kill(_pid, SIGKILL);
		::waitpid(_pid, &status, 0);
		_reaped = true;
		return status;
	}

public:
	ScopedRegisteredServer() : _pid(-1), _port(0), _reaped(false) {}

	~ScopedRegisteredServer()
	{
		if (_pid > 0 && !_reaped)
			terminateAndWait(1000);
	}

	void	start()
	{
		int	ready_pipe[2];
		CHECK(::pipe(ready_pipe) == 0);
		ScopedFd	read_end(ready_pipe[0]);
		ScopedFd	write_end(ready_pipe[1]);

		_pid = ::fork();
		CHECK(_pid >= 0);
		if (_pid == 0)
		{
			read_end.reset(-1);
			const int	rc = runRegisteredServerChild(write_end.get());
			::_exit(rc);
		}
		write_end.reset(-1);

		std::string	port_text;
		CHECK(readAllPipeWithTimeout(read_end.get(), port_text, 2000));
		read_end.reset(-1);

		std::istringstream	iss(port_text);
		unsigned int		parsed_port = 0;
		CHECK((iss >> parsed_port) && parsed_port > 0 && parsed_port <= 65535);
		_port = static_cast<unsigned short>(parsed_port);
	}

	unsigned short	port() const { return _port; }

	void	stopCleanly()
	{
		const int	status = terminateAndWait(2000);
		CHECK(WIFEXITED(status));
		CHECK(WEXITSTATUS(status) == 0);
	}
};

void	connectClient(irc::ScopedSocket &sock, unsigned short port)
{
	sock.openTcp(AF_INET);
	int	one = 1;
	::setsockopt(sock.get(), IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	struct sockaddr_in	addr;
	std::memset(&addr, 0, sizeof(addr));
	addr.sin_family = AF_INET;
	addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	addr.sin_port = htons(port);
	CHECK(::connect(sock.get(),
			reinterpret_cast<struct sockaddr *>(&addr), sizeof(addr)) == 0);
}

bool	tryConnectLoopback(unsigned short port)
{
	irc::ScopedSocket	probe;
	probe.openTcp(AF_INET);
	struct sockaddr_in	addr;
	std::memset(&addr, 0, sizeof(addr));
	addr.sin_family = AF_INET;
	addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	addr.sin_port = htons(port);
	return (::connect(probe.get(),
			reinterpret_cast<struct sockaddr *>(&addr), sizeof(addr)) == 0);
}

void	sendAll(int fd, const std::string &payload, int timeout_ms = 2000)
{
	std::size_t	offset = 0;
	int			remaining = timeout_ms;
	while (offset < payload.size())
	{
		struct pollfd	pfd;
		pfd.fd = fd;
		pfd.events = POLLOUT;
		pfd.revents = 0;
		const int	step = (remaining > 20) ? 20 : remaining;
		CHECK(step > 0);
		const int	r = ::poll(&pfd, 1, step);
		CHECK(r >= 0);
		if (r == 0)
		{
			remaining -= step;
			continue;
		}
		const ssize_t	n = ::send(fd, payload.data() + offset,
				payload.size() - offset, FIXTURE_SEND_FLAGS);
		CHECK(n > 0);
		offset += static_cast<std::size_t>(n);
	}
}

bool	readWireLine(int fd, std::string &buffer, std::string &out_line,
			int timeout_ms = 2000)
{
	int		remaining = timeout_ms;
	char	chunk[256];
	while (buffer.find('\n') == std::string::npos)
	{
		if (remaining <= 0)
			return false;
		struct pollfd	pfd;
		pfd.fd = fd;
		pfd.events = POLLIN;
		pfd.revents = 0;
		const int	step = (remaining > 20) ? 20 : remaining;
		const int	r = ::poll(&pfd, 1, step);
		if (r < 0)
			return false;
		if (r == 0)
		{
			remaining -= step;
			continue;
		}
		const ssize_t	n = ::recv(fd, chunk, sizeof(chunk), 0);
		if (n <= 0)
			return false;
		buffer.append(chunk, static_cast<std::size_t>(n));
	}
	const std::string::size_type	pos = buffer.find('\n');
	out_line.assign(buffer, 0, pos + 1);
	buffer.erase(0, pos + 1);
	return true;
}

bool	readUntilContaining(int fd, std::string &buffer,
			const std::string &needle, std::string &matched_line,
			int timeout_ms = 2000)
{
	int	remaining = timeout_ms;
	while (remaining > 0)
	{
		const int	step = (remaining > 100) ? 100 : remaining;
		std::string	line;
		if (readWireLine(fd, buffer, line, step))
		{
			if (line.find(needle) != std::string::npos)
			{
				matched_line = line;
				return true;
			}
		}
		else
		{
			remaining -= step;
		}
	}
	return false;
}

bool	expectNoLineContaining(int fd, std::string &buffer,
			const std::string &needle, int wait_ms = 80)
{
	std::string	unexpected;
	return !readUntilContaining(fd, buffer, needle, unexpected, wait_ms);
}

static void	twoClientsRegisterAndExchangePrivateMessage()
{
	ScopedRegisteredServer	server;
	server.start();

	irc::ScopedSocket	alice;
	irc::ScopedSocket	bob;
	irc::ScopedSocket	unregistered;
	std::string			alice_buf;
	std::string			bob_buf;
	std::string			unreg_buf;

	connectClient(alice, server.port());
	connectClient(bob, server.port());
	connectClient(unregistered, server.port());

	// 1. Register two real clients under the real protocol dispatcher
	sendAll(alice.get(), std::string("PASS ") + kSmokePassword + "\r\n");
	sendAll(alice.get(), "NICK Alice\r\n");
	sendAll(alice.get(), "USER alice 0 * :Alice Smoke\r\n");
	std::string	alice_welcome;
	CHECK(readUntilContaining(alice.get(), alice_buf, " 001 Alice ", alice_welcome));

	sendAll(bob.get(), std::string("PASS ") + kSmokePassword + "\r\n");
	sendAll(bob.get(), "NICK Bob\r\n");
	sendAll(bob.get(), "USER bob 0 * :Bob Smoke\r\n");
	std::string	bob_welcome;
	CHECK(readUntilContaining(bob.get(), bob_buf, " 001 Bob ", bob_welcome));

	// 2. Normal case: Alice -> Bob private message delivered with sender prefix
	sendAll(alice.get(), "PRIVMSG Bob :hello from net40 smoke\r\n");
	std::string	delivered;
	CHECK(readUntilContaining(bob.get(), bob_buf,
			" PRIVMSG Bob :hello from net40 smoke\r\n", delivered));
	CHECK(delivered.find(":Alice!") == 0);

	// 3. Normal case: Bob -> Alice reply confirms bidirectional transport I/O
	sendAll(bob.get(), "PRIVMSG Alice :ack from bob\r\n");
	std::string	reply_back;
	CHECK(readUntilContaining(alice.get(), alice_buf,
			" PRIVMSG Alice :ack from bob\r\n", reply_back));
	CHECK(reply_back.find(":Bob!") == 0);

	// 4. Rejected case: unregistered client cannot send PRIVMSG to Bob
	sendAll(unregistered.get(), "PRIVMSG Bob :unregistered_leak\r\n");
	CHECK(expectNoLineContaining(bob.get(), bob_buf, "unregistered_leak", 80));

	// 5. Rejected case: unknown nickname returns 401 to sender only
	sendAll(alice.get(), "PRIVMSG Ghost :nobody here\r\n");
	std::string	err_401;
	CHECK(readUntilContaining(alice.get(), alice_buf, " 401 Alice Ghost ", err_401));
	CHECK(expectNoLineContaining(bob.get(), bob_buf, "nobody here", 60));

	// Clean teardown
	sendAll(alice.get(), "QUIT :done\r\n");
	sendAll(bob.get(), "QUIT :done\r\n");
	unregistered.reset(-1);
	bob.reset(-1);
	alice.reset(-1);

	const unsigned short	bound_port = server.port();
	server.stopCleanly();
	CHECK(!tryConnectLoopback(bound_port));
}

} // namespace

int	main()
{
	irc::ServerConfig::ignoreSigpipe();
	return runTests("NET-40 transport under registered protocol smoke",
			twoClientsRegisterAndExchangePrivateMessage);
}
