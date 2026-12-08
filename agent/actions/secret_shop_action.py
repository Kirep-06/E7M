from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from agent.domains.secret_shop.runner import SecretShopRunner as _SecretShopRunner


__all__ = ["SecretShopCore"]


@AgentServer.custom_action("secret_shop_core")
class SecretShopCore(CustomAction):
    def run(self, context, argv):
        return _SecretShopRunner().run(context, argv)
