from dataclasses import dataclass, field

import numpy as np

from agent.core.config import bool_param, merge_config_attach
from agent.core.network_recovery import _NetGuard
from agent.core.weak_net import PendingOperation


_KINDS = {
    "covenant": ("Find_ShopCovenant", "圣约书签", 184_000, 5),
    "mystic": ("Find_ShopMystic", "神秘奖牌", 280_000, 50),
    "friendship": ("Find_ShopFriendship", "友情点数", 18_000, 50),
}
_KIND_ALIASES = {
    "covenant": ("圣约书签", "誓约书签"),
    "mystic": ("神秘奖牌", "神秘书签"),
    "friendship": ("友情点数",),
}
_PURCHASE_CONFIG_NODES = (
    "SecretShopPurchaseSelectionConfig",
    "SecretShopCovenantConfig",
    "SecretShopMysticConfig",
    "SecretShopFriendshipConfig",
)
_REFRESH = "Find_ShopRefreshBtn"
_REFRESH_CONFIRM = "Find_ShopRefreshConfirm"
_REFRESH_DETAILS = "OCR_ShopRefreshDetails"
_REFRESH_DETAIL_NODES = ("OCR_ShopRefreshDetailsNarrow", "OCR_ShopRefreshDetailsWide")
_BUY_CONFIRM = "OCR_ShopBuyConfirm"
_STONE_COST = 3


class _ShopStop(RuntimeError):
    pass


class _GoldShortage(_ShopStop):
    def __init__(self, balance, kind):
        _, name, price, _ = _KINDS[kind]
        super().__init__(f"金币不足，当前 {balance:,}，购买{name}需 {price:,}，已停止刷商店")


@dataclass
class _Run:
    targets: tuple[str, ...]
    offset_x: int = 800
    offset_y: int = 30
    net: _NetGuard = field(default_factory=_NetGuard)
    stones: int | None = None
    gold: int | None = None
    gold_seq: int = 0
    last_verdict: str = ""
    refreshes: int = 0
    purchases: dict[str, int] = field(default_factory=lambda: dict.fromkeys(_KINDS, 0))
    pending: PendingOperation | None = None
    button_light: float | None = None
    button_box: tuple[int, int, int, int] | None = None
    button_patch: np.ndarray | None = None
    refresh_detail_nodes: tuple[str, ...] = (_REFRESH_DETAILS,)
    last_target_ys: tuple[int, ...] = ()
    deferred_buy_confirms: int = 0
    unexecuted_buys: int = 0


def _option(context, param, node, key, default):
    if key in param:
        return param[key]
    return merge_config_attach(context, param, (node,)).get(key, default)


def _bool(value, default=True):
    return bool_param(value, "", strict=False, default=default)


def _refresh_detail_nodes(context):
    try:
        data = context.get_node_data(_REFRESH_DETAILS)
    except Exception:
        return (_REFRESH_DETAILS,)
    if (isinstance(data, dict) and data.get("enabled", True) and not data.get("inverse")
            and data.get("recognition") == {
                "type": "Or", "param": {"any_of": list(_REFRESH_DETAIL_NODES)},
            }):
        return _REFRESH_DETAIL_NODES
    return (_REFRESH_DETAILS,)


def _targets_from_options(context, param):
    selection = merge_config_attach(context, {}, _PURCHASE_CONFIG_NODES)
    if _bool(selection.get("use_purchase_selection"), False) or any(
        f"buy_{kind}" in selection for kind in _KINDS
    ):
        return tuple(kind for kind in _KINDS if _bool(selection.get(f"buy_{kind}"), False))
    if _bool(_option(context, param, "SecretShopPurchaseModeConfig", "mystic_only", False), False):
        return ("mystic",)
    return tuple(kind for kind in _KINDS if _bool(param.get(f"buy_{kind}"), kind != "friendship"))
