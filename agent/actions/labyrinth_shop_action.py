from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from agent.domains.labyrinth_shop.runner import LabyrinthShopRun as _Runner


@AgentServer.custom_action('labyrinth_shop_core')
class LabyrinthShop(CustomAction):
    def run(self, context, argv):
        return _Runner().run(context, argv)
