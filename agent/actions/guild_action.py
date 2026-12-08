from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from agent.domains.guild import runner as _runner


@AgentServer.custom_action("guild_core")
class GuildCore(CustomAction):
    def run(self, context, argv):
        return _runner._GuildRun().run(context, argv)
