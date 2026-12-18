#include <iostream>
#include <new>

#include "net/ServerConfig.hpp"
#include "protocol/Dispatcher.hpp"
#include "protocol/DispatchProtocol.hpp"
#include "protocol/TimeBot.hpp"
#include "commands/auth/PassHandler.hpp"
#include "commands/auth/NickHandler.hpp"
#include "commands/auth/UserHandler.hpp"
#include "commands/auth/PrivmsgRouter.hpp"
#include "commands/auth/QuitHandler.hpp"
#include "commands/channel/Join.hpp"
#include "commands/channel/Names.hpp"
#include "commands/channel/Who.hpp"
#include "commands/channel/Mode.hpp"
#include "commands/channel/Part.hpp"
#include "commands/channel/Topic.hpp"
#include "commands/channel/Kick.hpp"
#include "commands/channel/Invite.hpp"
#include "commands/channel/ChannelMessage.hpp"

namespace
{
class ServerProtocol : public irc::DispatchProtocol
{
public:
    ServerProtocol(irc::Dispatcher &dispatcher, irc::ClientRegistry &users,
                   irc::ServerConfig &server, irc::ChannelRegistry &channels,
                   irc::QuitHandler &quit)
        : irc::DispatchProtocol(dispatcher, users, server), server_(server), channels_(channels), quit_(quit)
    {
        server_.setProtocol(this);
    }
    ~ServerProtocol() { server_.setProtocol(0); }
    void disconnected(irc::ClientId id, const std::string &reason)
    {
        quit_.disconnected(id, reason);
        channels_.removeClient(id);
        irc::DispatchProtocol::disconnected(id, reason);
    }
private:
    irc::ServerConfig &server_;
    irc::ChannelRegistry &channels_;
    irc::QuitHandler &quit_;
};

class ChannelServiceAdapter : public irc::ChannelService
{
public:
    explicit ChannelServiceAdapter(irc::ChannelRegistry &registry) : registry_(registry) {}
    void handle(irc::ClientId, const irc::ParsedCommand &) {}
    void removeClient(irc::ClientId actorId) { registry_.removeClient(actorId); }
    std::vector<irc::ClientId> peersOf(irc::ClientId actorId) const { return registry_.peersOf(actorId); }
private:
    irc::ChannelRegistry &registry_;
};

class BotChannelLookupAdapter : public irc::BotChannelLookup
{
public:
    explicit BotChannelLookupAdapter(const irc::ChannelRegistry &registry) : registry_(registry) {}
    bool channelMembersForSender(const std::string &channelName,
                                 irc::ClientId sender,
                                 std::string &displayNameOut,
                                 std::vector<irc::ClientId> &membersOut) const
    {
        const irc::Channel *room = registry_.find(channelName);
        if (!room || !room->containsMember(sender))
            return false;
        displayNameOut = room->displayName();
        membersOut.assign(room->members.begin(), room->members.end());
        return true;
    }
private:
    const irc::ChannelRegistry &registry_;
};
}

int	main(int ac, char **av) {
	if (ac != 3){
		std::cerr << "Error: Bad argument" << std::endl;
		std::cerr << "Must use: ./ircserv <port> <password>" << std::endl;
		return (1);
	}

	try {
		
		if (!irc::ServerConfig::installShutdownSignals()) {
			std::cerr << "Error: Failed to install shutdown signal handlers" << std::endl;
			return (1);
		}
		
		int						port = irc::port_parser(av[1]);
		std::string				psw = irc::psw_parser(av[2]);
		irc::ServerConfig		serv(port, psw);
		irc::ClientRegistry		registry;
		irc::Dispatcher			dispatcher;
		irc::ChannelRegistry channels;
        ChannelServiceAdapter channelService(channels);
        irc::QuitHandler quitHandler(registry, serv, channelService);
        ServerProtocol protocol(dispatcher, registry, serv, channels, quitHandler);
        irc::ChannelContext channelContext(channels, registry, serv);
        BotChannelLookupAdapter botChannelLookup(channels);
        irc::TimeBot timeBot(registry, serv, &botChannelLookup,
                             irc::TimeBot::isEnabledFromEnv(),
                             irc::TimeBot::locationFromEnv());

		irc::PassHandler passHandler(registry, serv, serv);
		dispatcher.registerHandler("PASS", &passHandler, 1);
		irc::NickHandler nickHandler(registry, serv, channelService, &timeBot);
		dispatcher.registerHandler("NICK", &nickHandler, 0);
		irc::UserHandler userHandler(registry, serv);
		dispatcher.registerHandler("USER", &userHandler, 4);

        irc::Who who(channelContext);
        dispatcher.registerHandler("WHO", &who);
        irc::Names names(channelContext);
        dispatcher.registerHandler("NAMES", &names);
        irc::Join join(channelContext);
        dispatcher.registerHandler("JOIN", &join);
        irc::Mode mode(channelContext);
        dispatcher.registerHandler("MODE", &mode);
        irc::Part part(channelContext);
        dispatcher.registerHandler("PART", &part);
        irc::Topic topic(channelContext);
        dispatcher.registerHandler("TOPIC", &topic);
        irc::Kick kick(channelContext);
        dispatcher.registerHandler("KICK", &kick);
        irc::ChannelMessage channelMessage(channelContext);
        irc::PrivmsgRouter privmsgRouter(registry, serv, channelMessage);
        irc::BotPrivmsgHandler botPrivmsgHandler(privmsgRouter, timeBot);
        dispatcher.registerHandler("PRIVMSG", &botPrivmsgHandler);
        irc::Invite invite(channelContext);
        dispatcher.registerHandler("INVITE", &invite);

        dispatcher.registerHandler("QUIT", &quitHandler);

		serv.initListener(INADDR_ANY, LISTEN_BACKLOG);
		std::cout << serv << std::endl;

		while (serv.isListening() && !irc::ServerConfig::isStopRequested()) {
			int	timeout = serv.getEffectivePollTimeout(POLL_TIMEOUT_MS);
			int ready = serv.waitForEvents(timeout);
			if (irc::ServerConfig::isStopRequested())
				break ;
			if (ready > 0) {
				if (serv.isListenerReady()) {
					int	client_fd = serv.acceptReadyClient();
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
	}
	catch (const std::bad_alloc &) {
		std::cerr << "Error: insufficient memory" << std::endl;
		return (1);
	}
	catch (std::exception &e) {
		std::cerr << e.what() << std::endl;
		//	Close ircserv
		return (1);
	}
	//	Close ircserv
	return (0);
}
