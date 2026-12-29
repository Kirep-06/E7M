"""Frame assertions for daily tasks. Watch risky actions even on paths that skip them."""

from collections import Counter

SUITES = (
    "Mailbox",
    "EquipmentEnhance",
    "DimensionalExploration",
    "DailyFreeSummon",
    "Forest",
    "WorldBoss",
    "ShopEnergy",
    "EpisodePush",
    "ArtenaForge",
    "AndroidOpenGame",
    "CloseGame",
)
CPP = {"EquipmentEnhance": "EquipmentGridRecognition", "ShopEnergy": "ShopGrid"}
WATCH = {
    "DimensionalExploration": {
        "__ExploreResumeMap",
        "__ExploreStart",
        "__ExploreContractCard",
        "__ExploreChooseTheme",
        "__ExploreOpenSlot",
        "__ExploreJoin",
        "__ExploreHire",
        "__ExploreOpenOffer",
        "__ExploreBuy",
        "__ExploreCancelPurchase",
        "__ExploreExitShop",
        "__ExploreCheckBalance",
        "__ExploreExitBought",
        "__ExploreConfirmExit",
    },
    "EquipmentEnhance": {
        "__EquipmentStartItem",
        "__EquipmentSale",
        "__EquipmentConfirm",
        "__EquipmentAuto",
        "__EquipmentTier",
        "__EquipmentSubmit",
        "__EquipmentSelect",
        "__EquipmentBack",
        "__EquipmentDone",
    },
    "DailyFreeSummon": {"__SummonDraw", "__SummonLogArtifact", "__SummonLogHero"},
    "Mailbox": {"__MailboxClaim", "__MailboxConfirm", "__MailboxClose", "__MailboxEmpty", "__MailboxReturn"},
    "Forest": {
        "__ForestClaimPenguin",
        "__ForestClaimFlower",
        "__ForestClaimMola",
        "__ForestCare",
        "__ForestCareFrom0",
        "__ForestCareFrom1",
        "__ForestCareFrom2",
    },
    "WorldBoss": {"__ScenePrivateOpenWorldBoss"},
    "AndroidOpenGame": {"__ScenePrivateLoginContinue", "StartUpGame", "CloseGame"},
    "CloseGame": {"StartUpGame", "CloseGame"},
    "EpisodePush": {
        "EpisodePrepare", "EpisodeReadStory", "EpisodeStart", "EpisodePreview", "CloseGame", "StartUpGame",
        "__ScenePrivateLoginContinue", "EpisodeStarterCast", "EpisodeStarterUnlocked",
    },
    "ArtenaForge": {"__ForgeSell", "__ForgeUnderLimit"},
    "ShopEnergy": {
        "__ShopEnergyFree",
        "__ShopEnergyBuyFriendship",
        "__ShopEnergyBuyOne",
        "__ShopEnergyBuyTwo",
        "__ShopEnergyBuySingle",
        "__ShopEnergyBuyMax",
    },
}


def check(suite, case, steps, events):
    for message in case.get("messages", []):
        if events.messages.count((len(steps) - 1, message)) != 1:
            raise AssertionError(f"wrong final report: {events.messages}")
    if case.get("failureNode") in ("OpenGameLoginRequired", "SceneLoginRequired") and case.get("messages"):
        hints = [msg for _, msg in events.messages if msg in ("请手动登录后重试", "当前 IP 受限，请检查网络、代理或加速器后重试", "启动游戏失败，未确认进入大厅")]
        if hints != case["messages"]:
            raise AssertionError(f"unexpected login hints: {hints}")
    if events.attach != case.get("attach", {}):
        raise AssertionError(f"unexpected runtime attach: {events.attach}")
    expected = [(i, name) for i, step in enumerate(steps) for name in step.get("actions", [])]
    watched = WATCH[suite] | {name for _, name in expected}
    actual = [(i, name) for i, name in events.actions if name in watched]
    if actual != expected:
        raise AssertionError(f"{suite} actions by frame: {actual} != {expected}")
    completed = [n for n in events.nodes if n in watched]
    # A button that never disappears must exhaust its own attempts and fail exactly once.
    failed = case.get("failureNode")
    if suite == "EpisodePush" and case["name"].startswith("episode-start-"):
        errors = [i for i, step in enumerate(steps) if step.get("driverError")]
        if events.failures.count("EpisodeStart") != len(errors):
            raise AssertionError(f"unexpected driver failures: {events.failures}")
        expected = [(i, node) for i, node in expected if i not in errors]
        starts = events.nodes.count("EpisodeStart") + len(errors)
        if events.nodes.count("__EpisodeAwaitStart") != starts:
            raise AssertionError(f"expected one wait per start: {events.nodes}")
        if case["name"] == "episode-start-exhausted":
            failures = [n for n in events.failures if n in watched or n in {failed, "__EpisodeSubmitExpired"}]
            if starts != 3 or failures != [failed] or failed in events.nodes:
                raise AssertionError(f"expected three starts and one terminal failure: {starts}, {failures}")
            progressed = {"__EpisodeInCombat", "EpisodeWaitBattleResult", "EpisodeDefeatStop",
                          "EpisodeVictoryConfirmed", "EpisodeAdvanced"}.intersection(events.nodes)
            if progressed:
                raise AssertionError(f"battle progressed after exhausted starts: {progressed}")
    exhausted = (suite == "ShopEnergy" and failed in {
        "__ShopEnergyFree",
        "__ShopEnergyBuyFriendship",
        "__ShopEnergyBuyMax",
    }) or (suite == "EpisodePush" and failed in {"EpisodeSkipStory", "EpisodeConfirmMvp"})
    if case.get("result") == "failure" and exhausted:
        failures = [n for n in events.failures if n in watched]
        if failures != [failed] or not expected or expected[-1][1] != failed or failed in completed:
            raise AssertionError(f"expected only the final {failed} to fail: {failures}")
        expected = expected[:-1]
    # A navigation action remains active while its nested network retry has already completed.
    running = case.get("stopDuring")
    if running in watched:
        if case.get("result") != "stop" or [n for _, n in expected].count(running) != 1 or running in completed:
            raise AssertionError(f"expected one unfinished {running}: {completed}")
        expected = [(i, n) for i, n in expected if n != running]
    if suite == "Mailbox":
        if completed != [name for _, name in expected]:
            raise AssertionError(f"incomplete or out-of-order mailbox actions: {completed}")
        return
    # SubTask completes after its children, so completion order differs from start order.
    if Counter(completed) != Counter(n for _, n in expected):
        raise AssertionError(f"incomplete {suite} actions: {completed}")
