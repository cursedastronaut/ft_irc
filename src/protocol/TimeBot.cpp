#include "protocol/TimeBot.hpp"
#include "contracts/IrcCaseMapping.hpp"
#include "protocol/Reply.hpp"
#include <cstddef>
#include <cstdlib>

namespace irc
{
	TimeBot::TimeBot(const ClientRegistry &registry,
		transport &net,
		const BotChannelLookup *channelLookup,
		bool enabled,
		const std::string &rawLocation,
		ClockFn clockFn)
		: _registry(registry),
		  _transport(net),
		  _channelLookup(channelLookup),
		  _enabled(enabled),
		  _location(enabled ? sanitizeLocation(rawLocation) : std::string()),
		  _clockFn(clockFn)
	{
	}

	bool	TimeBot::isEnabled() const
	{
		return _enabled;
	}

	const std::string	&TimeBot::location() const
	{
		return _location;
	}

	bool	TimeBot::isEnabledFromEnv()
	{
		const char	*value = std::getenv("IRC_ENABLE_BOT");

		return value != 0 && std::string(value) == "1";
	}

	std::string	TimeBot::locationFromEnv()
	{
		const char	*value = std::getenv("IRC_BOT_LOCATION");

		if (value == 0)
			return std::string();
		return sanitizeLocation(std::string(value));
	}

	std::string	TimeBot::sanitizeLocation(const std::string &raw)
	{
		std::string	cleaned;

		for (std::string::size_type i = 0; i < raw.size(); ++i)
		{
			unsigned char	c = static_cast<unsigned char>(raw[i]);

			if (c == '\r' || c == '\n')
				break;
			if (c < 0x20 || c == 0x7F)
				continue;
			cleaned.push_back(static_cast<char>(c));
		}
		std::string::size_type	start = 0;
		while (start < cleaned.size() && cleaned[start] == ' ')
			++start;
		std::string::size_type	end = cleaned.size();
		while (end > start && cleaned[end - 1] == ' ')
			--end;
		std::string	trimmed = cleaned.substr(start, end - start);
		if (trimmed.size() > static_cast<std::string::size_type>(kMaxLocationLength))
		{
			trimmed.resize(static_cast<std::string::size_type>(kMaxLocationLength));
			while (!trimmed.empty() && trimmed[trimmed.size() - 1] == ' ')
				trimmed.erase(trimmed.size() - 1);
		}
		return trimmed;
	}

	bool	TimeBot::formatLocalTime(std::time_t now, std::string &out)
	{
		const std::tm	*local = std::localtime(&now);

		if (local == 0)
			return false;
		char		buffer[16];
		std::size_t	written = std::strftime(buffer, sizeof(buffer), "%H:%M:%S", local);

		if (written != 8)
			return false;
		out.assign(buffer, written);
		return true;
	}

	ClientIdentity	TimeBot::botIdentity()
	{
		ClientIdentity	identity;

		identity.nickname = "TimeBot";
		identity.username = "bot";
		identity.host = "ircserv";
		return identity;
	}

	bool	TimeBot::isReservedNickname(const std::string &nickname) const
	{
		if (!_enabled)
			return false;
		return canonicalizeIrcName(nickname) == "timebot";
	}

	bool	TimeBot::buildReplyText(const std::string &nickname, std::string &out) const
	{
		std::time_t	now = _clockFn != 0 ? _clockFn() : std::time(0);

		if (now == static_cast<std::time_t>(-1))
			return false;
		std::string	formattedTime;
		if (!formatLocalTime(now, formattedTime))
			return false;
		out = "hello " + nickname + " il est " + formattedTime;
		if (!_location.empty())
			out += " a " + _location;
		return true;
	}

	bool	TimeBot::handlePrivateMessage(ClientId actor,
				const std::string &targetNick,
				const std::string &text)
	{
		if (!_enabled || !isReservedNickname(targetNick))
			return false;
		if (text != "!time")
			return true;
		ClientIdentity	actorIdentity;
		if (!_registry.identityOf(actor, actorIdentity))
			return true;
		std::string	replyText;
		if (!buildReplyText(actorIdentity.nickname, replyText))
			return true;
		std::string	line;
		if (buildEventLine(botIdentity(), "PRIVMSG",
				std::vector<std::string>(1, actorIdentity.nickname),
				replyText, line) == ReplySuccess)
			_transport.enqueueLine(actor, line);
		return true;
	}

	void	TimeBot::onChannelMessage(ClientId actor,
				const std::string &channelTarget,
				const std::string &text)
	{
		if (!_enabled || _channelLookup == 0 || text != "!time")
			return;
		ClientIdentity	actorIdentity;
		if (!_registry.identityOf(actor, actorIdentity))
			return;
		std::string				displayName;
		std::vector<ClientId>	members;
		if (!_channelLookup->channelMembersForSender(channelTarget, actor,
				displayName, members))
			return;
		std::string	replyText;
		if (!buildReplyText(actorIdentity.nickname, replyText))
			return;
		std::string	line;
		if (buildEventLine(botIdentity(), "PRIVMSG",
				std::vector<std::string>(1, displayName),
				replyText, line) != ReplySuccess)
			return;
		for (std::vector<ClientId>::const_iterator it = members.begin();
			it != members.end(); ++it)
			_transport.enqueueLine(*it, line);
	}

	BotPrivmsgHandler::BotPrivmsgHandler(CommandHandler &innerPrivmsg,
		BotResponder &bot)
		: _innerPrivmsg(innerPrivmsg), _bot(bot)
	{
	}

	void	BotPrivmsgHandler::handle(ClientId actor,
				const std::vector<std::string> &params)
	{
		if (!_bot.isEnabled() || params.empty() || params[0].empty())
		{
			_innerPrivmsg.handle(actor, params);
			return;
		}
		if (params[0][0] == '#' || params[0][0] == '&')
		{
			_innerPrivmsg.handle(actor, params);
			if (params.size() >= 2)
				_bot.onChannelMessage(actor, params[0], params[1]);
			return;
		}
		if (params.size() >= 2 && !params[1].empty()
			&& _bot.handlePrivateMessage(actor, params[0], params[1]))
			return;
		_innerPrivmsg.handle(actor, params);
	}
}
