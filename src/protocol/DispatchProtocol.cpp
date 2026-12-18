/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   DispatchProtocol.cpp                               :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*   By: nehuen <nehuen@student.42.fr>              +#+  +:+       +#+        */
/*                                                +#+#+#+#+#+   +#+           */
/*   Created: 2026/11/18 00:00:00 by nehuen            #+#    #+#             */
/*   Updated: 2026/11/19 17:35:13 by nehuen           ###   ########.fr       */
/*                                                                            */
/* ************************************************************************** */

#include "protocol/DispatchProtocol.hpp"
#include "protocol/Parser.hpp"
#include "protocol/Guards.hpp"
#include "protocol/Reply.hpp"
#include <exception>

namespace
{
	void	forwardPrivateNotice(irc::ClientRegistry &registry, transport &net,
					irc::ClientId actor, const irc::ParsedCommand &command)
	{
		if (command.params.size() < 2 || command.params[0].empty()
			|| command.params[1].empty())
			return;
		if (command.params[0][0] == '#' || command.params[0][0] == '&')
			return;
		irc::ClientId target = 0;
		if (!registry.clientIdForNickname(command.params[0], target)
			|| !registry.isRegistered(target))
			return;
		ClientIdentity identity;
		if (!registry.identityOf(actor, identity))
			return;
		std::string reply;
		if (irc::buildEventLine(identity, "NOTICE",
				std::vector<std::string>(1, command.params[0]),
				command.params[1], reply) != irc::ReplySuccess)
			return;
		net.enqueueLine(target, reply);
	}
}

namespace irc
{
	DispatchProtocol::DispatchProtocol(Dispatcher &dispatcher, ClientRegistry &registry,
					transport &net)
		: _dispatcher(dispatcher), _registry(registry), _transport(net)
	{
	}

	void	DispatchProtocol::connected(ClientId id)
	{
		_registry.create(id);
	}

	void	DispatchProtocol::online(ClientId id, const std::string &line)
	{
		try
		{
			ParsedCommand	out;
			ClientRecord	record;
			bool			known;
			std::string		recipient = "*";

			if (irc::parseCommand(line, out) != ParseSuccess)
				return; //next issue send error to client
			known = _registry.find(id, record);
			if (known && !record.nickname.empty())
				recipient = record.nickname;
			if (out.command == "CAP" && !out.params.empty())
            {
                if (out.params[0] == "LS")
                    _transport.enqueueLine(id, ":ircserv CAP * LS :");
                return;
            }
            if (out.command == "PING")
            {
                if (out.params.empty() || out.params[0].empty())
                    sendNumeric(id, 461, recipient, "PING", "Not enough parameters");
                else
                    _transport.enqueueLine(id, ":ircserv PONG ircserv :" + out.params[0]);
                return;
            }
            if (out.command == "PONG")
                return; // PROTO-26: accepted, no-op, no reply loop
            if ((!known || !record.registered) && !isPreRegistrationCommand(out.command))
				return; //next issue send error to client

			if (out.command == "NOTICE")
			{
				forwardPrivateNotice(_registry, _transport, id, out);
				return;
			}
			
			if (out.command == "MODE" && !out.params.empty() && !out.params[0].empty()
				&& out.params[0][0] != '#' && out.params[0][0] != '&')
			{
				userMode(record, out);
				return;
			}
			DispatchResult result = _dispatcher.dispatch(id, out);
			if (result == DispatchUnknownCommand)
				sendNumeric(id, 421, recipient, out.command, "Unknown command");
			else if (result == DispatchNeedMoreParams)
				sendNumeric(id, 461, recipient, out.command, "Not enough parameters");
		}
		catch (const std::exception &)
		{
			// a failing command must never escape into the event loop
		}
	}

	void DispatchProtocol::userMode(const ClientRecord &actor, const ParsedCommand &command)
	{
		const std::string &nick = actor.nickname;
		ClientId target;
		std::string reply;
		if (!_registry.clientIdForNickname(command.params[0], target) || target != actor.id)
			buildNumericReply(502, nick, std::vector<std::string>(),
				"Cannot change mode for other users", reply);
		else if (command.params.size() == 1)
			reply = ":ircserv 221 " + nick + (actor.invisible ? " +i" : " +");
		else if (command.params.size() != 2 ||
			(command.params[1] != "+i" && command.params[1] != "-i"))
			buildNumericReply(501, nick, std::vector<std::string>(), "Unknown MODE flag", reply);
		else
		{
			ClientIdentity identity;
			if (!_registry.identityOf(actor.id, identity))
				return;
			if (buildEventLine(identity, "MODE", std::vector<std::string>(1, nick),
				command.params[1], reply) != ReplySuccess)
				return;
			_registry.setInvisible(actor.id, command.params[1] == "+i");
		}
		_transport.enqueueLine(actor.id, reply);
	}

	void	DispatchProtocol::disconnected(ClientId id, const std::string &reason)
	{
		(void)reason;
		_registry.remove(id);
	}

	void	DispatchProtocol::sendNumeric(ClientId id, int errorCode,
					const std::string &clientPseudo,
					const std::string &command, const std::string &errorMessage)
	{
		std::vector<std::string>	params(1, command);
		std::string					reply;

		if (buildNumericReply(errorCode, clientPseudo, params, errorMessage, reply) == ReplySuccess)
			_transport.enqueueLine(id, reply);
	}
}
