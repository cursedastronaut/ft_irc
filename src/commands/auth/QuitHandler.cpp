/* ************************************************************************** */
/*                                                                            */
/*                                                        :::      ::::::::   */
/*   QuitHandler.cpp                                    :+:      :+:    :+:   */
/*                                                    +:+ +:+         +:+     */
/*   By: nehuen <nehuen@student.42.fr>              +#+  +:+       +#+        */
/*                                                +#+#+#+#+#+   +#+           */
/*   Created: 2026/11/26 00:00:00 by nehuen            #+#    #+#             */
/*   Updated: 2026/11/27 16:09:18 by nehuen           ###   ########.fr       */
/*                                                                            */
/* ************************************************************************** */

#include "commands/auth/QuitHandler.hpp"
#include "protocol/Reply.hpp"

namespace irc
{
	QuitHandler::QuitHandler(ClientRegistry &registry, transport &net,
			ChannelService &channels)
		: _registry(registry), _transport(net), _channels(channels)
	{
	}

	void	QuitHandler::handle(ClientId actor, const std::vector<std::string> &params)
	{
		ClientRecord record;
		if (!_registry.find(actor, record))
			return ;
		const std::string reason = (params.empty() || params[0].empty())
			? "Client Quit" : params[0];
		if (_explicitQuits.insert(actor).second)
			announce(actor, reason);
		_transport.requestDisconnection(actor, reason, true);
	}

	void QuitHandler::disconnected(ClientId actor, const std::string &reason)
	{
		if (_explicitQuits.erase(actor) == 0)
			announce(actor, reason.empty() ? "Connection closed" : reason);
	}

	void QuitHandler::announce(ClientId actor, const std::string &reason)
	{
		ClientIdentity identity;
		std::string line;
		if (!_registry.identityOf(actor, identity)
			|| buildEventLine(identity, "QUIT", std::vector<std::string>(),
				reason, line) != ReplySuccess)
			return;
		const std::vector<ClientId> peers = _channels.peersOf(actor);
		for (std::vector<ClientId>::const_iterator it = peers.begin();
			it != peers.end(); ++it)
			_transport.enqueueLine(*it, line);
	}
}
