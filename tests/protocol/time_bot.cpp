#include "Test.hpp"
#include "commands/auth/NickHandler.hpp"
#include "commands/auth/PrivmsgRouter.hpp"
#include "protocol/ClientRegistry.hpp"
#include "protocol/TimeBot.hpp"
#include <cctype>
#include <ctime>
#include <map>
#include <set>

namespace
{

class RecordingTransport : public transport
{
	public:
		ClientIdentity returnIdentity(irc::ClientId id) const
		{
			(void)id;
			return ClientIdentity();
		}

		void requestDisconnection(irc::ClientId id, const std::string &reason,
								  bool afterFlush)
		{
			(void)id;
			(void)reason;
			(void)afterFlush;
		}

		enqueueResult enqueueLine(irc::ClientId id, const std::string &line)
		{
			ids.push_back(id);
			lines.push_back(line);
			return Queued;
		}

		void clear()
		{
			ids.clear();
			lines.clear();
		}

		std::vector<irc::ClientId> ids;
		std::vector<std::string> lines;
};

class SpyChannelHandler : public irc::CommandHandler
{
	public:
		SpyChannelHandler() : callCount(0) {}

		void handle(irc::ClientId actor, const std::vector<std::string> &params)
		{
			++callCount;
			lastActor = actor;
			lastParams = params;
		}

		int callCount;
		irc::ClientId lastActor;
		std::vector<std::string> lastParams;
};

class FakeChannelService : public irc::ChannelService
{
	public:
		void handle(irc::ClientId, const irc::ParsedCommand &) {}
		void removeClient(irc::ClientId) {}

		std::vector<irc::ClientId> peersOf(irc::ClientId actorId) const
		{
			(void)actorId;
			return std::vector<irc::ClientId>();
		}
};

class FakeChannelLookup : public irc::BotChannelLookup
{
	public:
		void setChannel(const std::string &canonicalName,
						const std::string &displayName,
						const std::vector<irc::ClientId> &members)
		{
			displayNames[canonicalName] = displayName;
			channelMembers[canonicalName] = members;
		}

		bool channelMembersForSender(const std::string &channelName,
									 irc::ClientId sender,
									 std::string &displayNameOut,
									 std::vector<irc::ClientId> &membersOut) const
		{
			std::string key;
			for (std::string::size_type i = 0; i < channelName.size(); ++i)
				key.push_back(static_cast<char>(std::tolower(
					static_cast<unsigned char>(channelName[i]))));
			std::map<std::string, std::vector<irc::ClientId> >::const_iterator it =
				channelMembers.find(key);
			if (it == channelMembers.end())
				return false;
			bool isMember = false;
			for (std::vector<irc::ClientId>::const_iterator mit = it->second.begin();
				 mit != it->second.end(); ++mit)
			{
				if (*mit == sender)
				{
					isMember = true;
					break;
				}
			}
			if (!isMember)
				return false;
			displayNameOut = displayNames.find(key)->second;
			membersOut = it->second;
			return true;
		}

		std::map<std::string, std::string> displayNames;
		std::map<std::string, std::vector<irc::ClientId> > channelMembers;
};

std::time_t fixedClock()
{
	return static_cast<std::time_t>(1700000000);
}

std::time_t failingClock()
{
	return static_cast<std::time_t>(-1);
}

std::string expectedFixedTime()
{
	std::string out;
	CHECK(irc::TimeBot::formatLocalTime(fixedClock(), out));
	CHECK(out.size() == 8);
	CHECK(std::isdigit(static_cast<unsigned char>(out[0])) != 0);
	CHECK(std::isdigit(static_cast<unsigned char>(out[1])) != 0);
	CHECK(out[2] == ':');
	CHECK(std::isdigit(static_cast<unsigned char>(out[3])) != 0);
	CHECK(std::isdigit(static_cast<unsigned char>(out[4])) != 0);
	CHECK(out[5] == ':');
	CHECK(std::isdigit(static_cast<unsigned char>(out[6])) != 0);
	CHECK(std::isdigit(static_cast<unsigned char>(out[7])) != 0);
	return out;
}

void registerClient(irc::ClientRegistry &registry, irc::ClientId id,
					const std::string &nickname, const std::string &username)
{
	registry.create(id);
	registry.setNickname(id, nickname);
	registry.setUser(id, username, "Real Name");
	registry.setPasswordAccepted(id, true);
}

std::vector<std::string> two(const std::string &a, const std::string &b)
{
	std::vector<std::string> params;
	params.push_back(a);
	params.push_back(b);
	return params;
}

std::vector<std::string> one(const std::string &a)
{
	std::vector<std::string> params;
	params.push_back(a);
	return params;
}

void disabledBotRestoresUnchangedMandatoryBehavior()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	SpyChannelHandler channel;
	FakeChannelService channelService;
	FakeChannelLookup lookup;
	irc::TimeBot bot(registry, net, &lookup, false, "Paris", fixedClock);
	irc::PrivmsgRouter router(registry, net, channel);
	irc::BotPrivmsgHandler privmsg(router, bot);
	irc::NickHandler nickHandler(registry, net, channelService, &bot);

	CHECK(bot.isEnabled() == false);
	CHECK(bot.location().empty());
	CHECK(bot.isReservedNickname("TimeBot") == false);

	registerClient(registry, 1, "Alice", "al");
	std::vector<irc::ClientId> members(1, 1);
	lookup.setChannel("#room", "#Room", members);

	// Private message to absent TimeBot emits standard 401.
	privmsg.handle(1, two("TimeBot", "!time"));
	CHECK(net.lines.size() == 1);
	CHECK(net.ids[0] == 1);
	CHECK(net.lines[0] == ":ircserv 401 Alice TimeBot :No such nick/channel");

	// Channel !time passes through to channel handler with zero bot reply.
	net.clear();
	privmsg.handle(1, two("#room", "!time"));
	CHECK(channel.callCount == 1);
	CHECK(net.lines.empty());

	// Real client can claim nickname TimeBot when bot is disabled.
	registry.create(2);
	nickHandler.handle(2, one("TimeBot"));
	CHECK(net.lines.empty());
	irc::ClientId owner = 0;
	CHECK(registry.clientIdForNickname("TimeBot", owner) && owner == 2);
}

void privateTriggerRepliesWithExactFormatAndTracksRenames()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	SpyChannelHandler channel;
	FakeChannelLookup lookup;
	irc::TimeBot bot(registry, net, &lookup, true, "", fixedClock);
	irc::PrivmsgRouter router(registry, net, channel);
	irc::BotPrivmsgHandler privmsg(router, bot);
	const std::string hhmmss = expectedFixedTime();

	registerClient(registry, 1, "Alice", "al");
	registerClient(registry, 2, "Bob", "bo");

	privmsg.handle(1, two("TimeBot", "!time"));
	CHECK(net.lines.size() == 1);
	CHECK(net.ids[0] == 1);
	CHECK(net.lines[0] == ":TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est " + hhmmss);

	// Case-insensitive target spelling matches and uses post-rename nickname.
	net.clear();
	registry.setNickname(1, "Alicia");
	privmsg.handle(1, two("tImEbOt", "!time"));
	CHECK(net.lines.size() == 1);
	CHECK(net.ids[0] == 1);
	CHECK(net.lines[0] == ":TimeBot!bot@ircserv PRIVMSG Alicia :hello Alicia il est " + hhmmss);
}

void locationSuffixAndSanitizationRulesAreEnforced()
{
	CHECK(irc::TimeBot::sanitizeLocation("  Paris  ") == "Paris");
	CHECK(irc::TimeBot::sanitizeLocation("Paris\r\nPRIVMSG Bob :evil") == "Paris");
	CHECK(irc::TimeBot::sanitizeLocation("Lyon\nignored") == "Lyon");
	CHECK(irc::TimeBot::sanitizeLocation("\r\nParis") == "");
	CHECK(irc::TimeBot::sanitizeLocation("\x01\tNice\x7f") == "Nice");
	CHECK(irc::TimeBot::sanitizeLocation("   ") == "");

	std::string overlong(80, 'x');
	std::string bounded = irc::TimeBot::sanitizeLocation(overlong);
	CHECK(bounded.size() == static_cast<std::string::size_type>(irc::TimeBot::kMaxLocationLength));
	CHECK(bounded == std::string(64, 'x'));

	std::string trailingSpaceAfterCut = std::string(63, 'a') + " bbb";
	CHECK(irc::TimeBot::sanitizeLocation(trailingSpaceAfterCut) == std::string(63, 'a'));

	irc::ClientRegistry registry;
	RecordingTransport net;
	SpyChannelHandler channel;
	irc::TimeBot bot(registry, net, 0, true, "  Paris\r\nQUIT", fixedClock);
	irc::PrivmsgRouter router(registry, net, channel);
	irc::BotPrivmsgHandler privmsg(router, bot);
	const std::string hhmmss = expectedFixedTime();

	CHECK(bot.location() == "Paris");
	registerClient(registry, 1, "Alice", "al");
	privmsg.handle(1, two("TimeBot", "!time"));
	CHECK(net.lines.size() == 1);
	CHECK(net.lines[0] == ":TimeBot!bot@ircserv PRIVMSG Alice :hello Alice il est " + hhmmss + " a Paris");
}

void ordinaryMessagesUnsupportedCommandsAndPeerDmsAreIgnored()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	SpyChannelHandler channel;
	FakeChannelLookup lookup;
	irc::TimeBot bot(registry, net, &lookup, true, "Paris", fixedClock);
	irc::PrivmsgRouter router(registry, net, channel);
	irc::BotPrivmsgHandler privmsg(router, bot);

	registerClient(registry, 1, "Alice", "al");
	registerClient(registry, 2, "Bob", "bo");
	std::vector<irc::ClientId> members(1, 1);
	lookup.setChannel("#room", "#Room", members);

	const char *nonTriggers[] = {
		"hello", "hello !time", "!timer", "!time extra",
		"!time ", " !time", "!TIME", "!help", "!ping"
	};
	const std::size_t count = sizeof(nonTriggers) / sizeof(nonTriggers[0]);
	for (std::size_t i = 0; i < count; ++i)
	{
		privmsg.handle(1, two("TimeBot", nonTriggers[i]));
		privmsg.handle(1, two("#room", nonTriggers[i]));
	}
	CHECK(net.lines.empty());

	// Empty or missing text to TimeBot still produces mandatory 412.
	privmsg.handle(1, two("TimeBot", ""));
	privmsg.handle(1, one("TimeBot"));
	CHECK(net.lines.size() == 2);
	CHECK(net.lines[0] == ":ircserv 412 Alice :No text to send");
	CHECK(net.lines[1] == ":ircserv 412 Alice :No text to send");

	// Private !time between two real users delivers normally with zero bot reply.
	net.clear();
	privmsg.handle(1, two("Bob", "!time"));
	CHECK(net.lines.size() == 1);
	CHECK(net.ids[0] == 2);
	CHECK(net.lines[0] == ":Alice!al@ircserv PRIVMSG Bob :!time");
}

void channelTriggerRespectsPermissionsAndMemberScope()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	SpyChannelHandler channel;
	FakeChannelLookup lookup;
	irc::TimeBot bot(registry, net, &lookup, true, "", fixedClock);
	irc::PrivmsgRouter router(registry, net, channel);
	irc::BotPrivmsgHandler privmsg(router, bot);
	const std::string hhmmss = expectedFixedTime();

	registerClient(registry, 1, "Alice", "al");
	registerClient(registry, 2, "Bob", "bo");
	registerClient(registry, 3, "Outsider", "ou");

	std::vector<irc::ClientId> members;
	members.push_back(1);
	members.push_back(2);
	lookup.setChannel("#room", "#Room", members);

	// Member trigger broadcasts to #Room members only, using display spelling.
	privmsg.handle(1, two("#room", "!time"));
	CHECK(channel.callCount == 1);
	CHECK(net.lines.size() == 2);
	CHECK(net.ids[0] == 1);
	CHECK(net.ids[1] == 2);
	CHECK(net.lines[0] == ":TimeBot!bot@ircserv PRIVMSG #Room :hello Alice il est " + hhmmss);
	CHECK(net.lines[1] == ":TimeBot!bot@ircserv PRIVMSG #Room :hello Alice il est " + hhmmss);

	// Non-member (404 path) and unknown channel (403 path) produce zero bot replies.
	net.clear();
	privmsg.handle(3, two("#room", "!time"));
	privmsg.handle(1, two("#missing", "!time"));
	privmsg.handle(1, one("#room"));
	CHECK(channel.callCount == 4);
	CHECK(net.lines.empty());
}

void unregisteredClientCannotTriggerBot()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	FakeChannelLookup lookup;
	irc::TimeBot bot(registry, net, &lookup, true, "Paris", fixedClock);

	registry.create(9);
	registry.setNickname(9, "Anon");
	registry.setUser(9, "an", "Anon");
	// passwordAccepted remains false -> not registered.
	std::vector<irc::ClientId> members(1, 9);
	lookup.setChannel("#room", "#Room", members);

	CHECK(bot.handlePrivateMessage(9, "TimeBot", "!time") == true);
	bot.onChannelMessage(9, "#room", "!time");
	CHECK(net.lines.empty());
}

void enabledBotReservesNicknameWith433()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	FakeChannelService channelService;
	irc::TimeBot bot(registry, net, 0, true, "", fixedClock);
	irc::NickHandler nickHandler(registry, net, channelService, &bot);

	registry.create(1);
	nickHandler.handle(1, one("TimeBot"));
	CHECK(net.lines.size() == 1);
	CHECK(net.lines[0] == ":ircserv 433 * TimeBot :Nickname is already in use");

	net.clear();
	nickHandler.handle(1, one("Alice"));
	CHECK(net.lines.empty());
	nickHandler.handle(1, one("timebot"));
	CHECK(net.lines.size() == 1);
	CHECK(net.lines[0] == ":ircserv 433 Alice timebot :Nickname is already in use");
	irc::ClientRecord rec;
	CHECK(registry.find(1, rec) && rec.nickname == "Alice");
}

void repeatedMessagesAndSelfLoopPreventionStayBounded()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	SpyChannelHandler channel;
	FakeChannelLookup lookup;
	irc::TimeBot bot(registry, net, &lookup, true, "Paris", fixedClock);
	irc::PrivmsgRouter router(registry, net, channel);
	irc::BotPrivmsgHandler privmsg(router, bot);
	const std::string hhmmss = expectedFixedTime();

	registerClient(registry, 1, "Alice", "al");
	std::vector<irc::ClientId> members(1, 1);
	lookup.setChannel("#room", "#Room", members);

	for (int i = 0; i < 10; ++i)
		privmsg.handle(1, two("TimeBot", "!time"));
	CHECK(net.lines.size() == 10);

	// Feeding the bot's own reply text back never retriggers it.
	const std::string botReply = "hello Alice il est " + hhmmss + " a Paris";
	net.clear();
	privmsg.handle(1, two("TimeBot", botReply));
	privmsg.handle(1, two("#room", botReply));
	CHECK(net.lines.empty());
}

void clockFailureFailsClosedWithZeroOutput()
{
	irc::ClientRegistry registry;
	RecordingTransport net;
	FakeChannelLookup lookup;
	irc::TimeBot bot(registry, net, &lookup, true, "Paris", failingClock);

	registerClient(registry, 1, "Alice", "al");
	std::vector<irc::ClientId> members(1, 1);
	lookup.setChannel("#room", "#Room", members);

	std::string text;
	CHECK(bot.buildReplyText("Alice", text) == false);
	CHECK(bot.handlePrivateMessage(1, "TimeBot", "!time") == true);
	bot.onChannelMessage(1, "#room", "!time");
	CHECK(net.lines.empty());
}

}

int main()
{
	int failures = 0;

	failures += runTests("disabledBotRestoresUnchangedMandatoryBehavior",
						 disabledBotRestoresUnchangedMandatoryBehavior);
	failures += runTests("privateTriggerRepliesWithExactFormatAndTracksRenames",
						 privateTriggerRepliesWithExactFormatAndTracksRenames);
	failures += runTests("locationSuffixAndSanitizationRulesAreEnforced",
						 locationSuffixAndSanitizationRulesAreEnforced);
	failures += runTests("ordinaryMessagesUnsupportedCommandsAndPeerDmsAreIgnored",
						 ordinaryMessagesUnsupportedCommandsAndPeerDmsAreIgnored);
	failures += runTests("channelTriggerRespectsPermissionsAndMemberScope",
						 channelTriggerRespectsPermissionsAndMemberScope);
	failures += runTests("unregisteredClientCannotTriggerBot",
						 unregisteredClientCannotTriggerBot);
	failures += runTests("enabledBotReservesNicknameWith433",
						 enabledBotReservesNicknameWith433);
	failures += runTests("repeatedMessagesAndSelfLoopPreventionStayBounded",
						 repeatedMessagesAndSelfLoopPreventionStayBounded);
	failures += runTests("clockFailureFailsClosedWithZeroOutput",
						 clockFailureFailsClosedWithZeroOutput);

	return failures;
}
