#ifndef IRC_PROTOCOL_TIME_BOT_HPP
# define IRC_PROTOCOL_TIME_BOT_HPP

# include "contracts/Protocol.hpp"
# include "protocol/ClientRegistry.hpp"
# include "protocol/Dispatcher.hpp"
# include <ctime>
# include <string>
# include <vector>

namespace irc
{
	class BotChannelLookup
	{
		public:
			virtual ~BotChannelLookup() {}
			virtual bool	channelMembersForSender(const std::string &channelName,
								ClientId sender,
								std::string &displayNameOut,
								std::vector<ClientId> &membersOut) const = 0;
	};

	class BotResponder
	{
		public:
			virtual ~BotResponder() {}
			virtual bool	isEnabled() const = 0;
			virtual bool	isReservedNickname(const std::string &nickname) const = 0;
			virtual bool	handlePrivateMessage(ClientId actor,
								const std::string &targetNick,
								const std::string &text) = 0;
			virtual void	onChannelMessage(ClientId actor,
								const std::string &channelTarget,
								const std::string &text) = 0;
	};

	class TimeBot : public BotResponder
	{
		public:
			enum { kMaxLocationLength = 64 };
			typedef std::time_t	(*ClockFn)();

			TimeBot(const ClientRegistry &registry,
				transport &net,
				const BotChannelLookup *channelLookup,
				bool enabled,
				const std::string &rawLocation,
				ClockFn clockFn = 0);

			bool				isEnabled() const;
			const std::string	&location() const;
			bool				isReservedNickname(const std::string &nickname) const;
			bool				handlePrivateMessage(ClientId actor,
									const std::string &targetNick,
									const std::string &text);
			void				onChannelMessage(ClientId actor,
									const std::string &channelTarget,
									const std::string &text);
			bool				buildReplyText(const std::string &nickname,
									std::string &out) const;

			static bool			isEnabledFromEnv();
			static std::string	locationFromEnv();
			static std::string	sanitizeLocation(const std::string &raw);
			static bool			formatLocalTime(std::time_t now, std::string &out);
			static ClientIdentity	botIdentity();

		private:
			TimeBot(const TimeBot &other);
			TimeBot	&operator=(const TimeBot &other);

			const ClientRegistry	&_registry;
			transport				&_transport;
			const BotChannelLookup	*_channelLookup;
			bool					_enabled;
			std::string				_location;
			ClockFn					_clockFn;
	};

	class BotPrivmsgHandler : public CommandHandler
	{
		public:
			BotPrivmsgHandler(CommandHandler &innerPrivmsg, BotResponder &bot);

			void	handle(ClientId actor, const std::vector<std::string> &params);

		private:
			BotPrivmsgHandler(const BotPrivmsgHandler &other);
			BotPrivmsgHandler	&operator=(const BotPrivmsgHandler &other);

			CommandHandler	&_innerPrivmsg;
			BotResponder	&_bot;
	};
}

#endif
