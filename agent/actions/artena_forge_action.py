import re
import time
from dataclasses import dataclass

import numpy as np
from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.agent_common import _ControllerActionFailed, parse_strict_param
from agent.core.config import int_param, merge_config_attach
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.weak_net import FrameSession, FrameView, RecoveryStatus, wait_until


FAST_POLL = 0.22
IDLE_POLL = 2.0
TASK_INTERVAL = 30.0
PAGES = (
    "Main", "ShopUpgradePopup", "UpgradePanel", "Storage",
    "ChallengeFailure", "ChallengeSuccess", "ChallengeConfirm",
    "ChallengeBattle", "LobbyAnvil",
)
AFTER_CHALLENGE_START = ("ChallengeBattle", "ChallengeSuccess")
CARD_ROI = (286, 893, 54, 62)
CARD_PITCH = 337.5
CARD_COUNT = 5


def parse_bag_count(text: str) -> tuple[int, int] | None:
    match = re.fullmatch(r"([0-9]{1,3})\s*/\s*([0-9]{1,3})", text)
    if match is None:
        return None
    current, capacity = map(int, match.groups())
    return (current, capacity) if 0 <= current <= capacity and capacity > 0 else None


def sale_due(current: int, capacity: int, threshold: int) -> bool:
    if threshold == 0:
        return current == capacity
    limit = threshold if capacity >= threshold else (capacity + 1) // 2
    return current >= limit


@dataclass
class Transition:
    operation: str
    pages: tuple[str, ...]
    earliest: float
    deadline: float
    price: tuple[int, np.ndarray] | None = None
    retry_target: tuple[int, int] | None = None
    retry_at: float | None = None
    retries_left: int = 0


class ArtenaForgeRunner:
    def __init__(self, context: Context, sell_threshold: int, *, clock=time.monotonic):
        self.context = context
        self.clock = clock
        self.screen = FrameSession(context, _ControllerActionFailed, clock=clock, cache_misses=True)
        self.sell_threshold = sell_threshold
        self.pending = None
        self.last_page_at = clock()
        self.last_network_probe = float("-inf")
        self.task_due_at = float("-inf")
        self.check_fever = True
        self.force_sale = False
        self.force_upgrade = False
        self.want_sale = False
        self.sale_before = None
        self.sale_verify_by = None
        self.inspect_challenge = False
        self.challenge_blocked = False
        self.challenge_authorized = False
        self.upgrade_empty_polls = 0
        self.upgrade_acted = False

    def _visible(self, frame, name):
        return self.screen.visible(frame, "Find_Artena" + name)

    def _page(self, frame):
        return next((name for name in PAGES if self._visible(frame, name)), None)

    def _tap(self, frame, target, operation, pages, *, settle=0.3, timeout=8.0, price=None, retry=0):
        self.screen.click_at(frame, *target)
        now = self.clock()
        retry_target = target if retry > 0 else None
        retry_at = now + 2.0 if retry > 0 else None
        self.pending = Transition(
            operation, pages, now + settle, now + timeout, price,
            retry_target=retry_target, retry_at=retry_at, retries_left=retry,
        )
        return FAST_POLL

    @staticmethod
    def _price_pixels(frame, x):
        # 只对比点击位置的价格图块变化，避免在同一旧帧上重复花费银币。
        return frame.image[927:958, x - 49:x + 47].astype(np.int16)

    def _transition_complete(self, frame, page):
        pending = self.pending
        now = frame.captured_at
        if now >= pending.deadline:
            raise RuntimeError(f"{pending.operation}后未确认画面变化")
        if now < pending.earliest or page not in pending.pages:
            if (
                pending.retry_target is not None
                and pending.retry_at is not None
                and pending.retries_left > 0
                and now >= pending.retry_at
            ):
                self.screen.click_at(frame, *pending.retry_target)
                pending.retries_left -= 1
                pending.retry_at = now + 2.0
            return False
        if pending.operation == "打开保管箱" and page == "Storage":
            if not self._visible(frame, "StorageSell"):
                return False
        if pending.price is not None and page == "UpgradePanel":
            x, previous = pending.price
            diff = np.abs(self._price_pixels(frame, x) - previous)
            if np.count_nonzero(np.any(diff > 28, axis=2)) < 28:
                return False
        if pending.operation == "一键出售":
            if page == "Storage" and now < pending.earliest + 0.8:
                return False
            self.sale_verify_by = pending.deadline
        self.pending = None
        self.screen.net.mark_progress()
        return True

    def _bag_count(self, frame):
        return parse_bag_count(self.screen.view(frame).text("OCR_ArtenaBagCount"))

    def _open_bag(self, frame, current):
        self.sale_before = current
        self.want_sale = True
        return self._tap(frame, (1246, 933), "打开保管箱", ("Storage", "ShopUpgradePopup"), retry=2)

    def _sale_done(self):
        self.want_sale = False
        self.sale_verify_by = None
        self.force_sale = False
        self.check_fever = True
        self.challenge_blocked = False
        self.challenge_authorized = False
        self.upgrade_empty_polls = 0
        self.upgrade_acted = False
        self.task_due_at = float("-inf")

    def _storage(self, frame):
        if self.want_sale and self.sale_verify_by is None:
            if not self._visible(frame, "StorageSell"):
                return FAST_POLL
            # 如果出售后弹窗仍留在屏幕上，关闭后在主界面核对库存。
            return self._tap(frame, (960, 930), "一键出售", ("Storage", "Main", "ShopUpgradePopup"), settle=0.45)
        return self._tap(frame, (960, 1046), "关闭保管箱", ("Main", "ShopUpgradePopup"))

    def _open_upgrades(self, frame):
        self.inspect_challenge = not self.challenge_blocked and self._visible(frame, "ChallengeReady")
        self.challenge_authorized = False
        self.force_upgrade = False
        self.upgrade_empty_polls = 0
        self.upgrade_acted = False
        return self._tap(frame, (104, 678), "打开升级页", ("UpgradePanel", "ShopUpgradePopup"), settle=0.5, retry=2)

    def _upgrade(self, frame):
        x, y, w, h = CARD_ROI
        for slot in range(CARD_COUNT):
            if self.context.tasker.stopping:
                return FAST_POLL
            roi = (x + round(slot * CARD_PITCH), y, w, h)
            override = FrameView.ocr_override("Find_ArtenaCardArrowShape", roi, "TemplateMatch")
            result = self.screen.recognize(frame, "Find_ArtenaCardArrow", override)
            if result and result.hit and result.box is not None:
                self.upgrade_empty_polls = 0
                self.upgrade_acted = True
                arrow_x, _, arrow_w, _ = result.box
                button_x = arrow_x + arrow_w // 2 - 89
                price = (button_x, self._price_pixels(frame, button_x))
                return self._tap(
                    frame, (button_x, 942), "能力升级",
                    ("UpgradePanel", "ShopUpgradePopup"), price=price,
                )
        has_lock = self._visible(frame, "CardLock")
        has_silver = not has_lock and self._visible(frame, "CardSilver")
        if not self.upgrade_acted and not has_lock and not has_silver and self.upgrade_empty_polls < 2:
            self.upgrade_empty_polls += 1
            return FAST_POLL
        self.upgrade_empty_polls = 0
        if self.inspect_challenge:
            if has_lock:
                self.challenge_authorized = True
            elif has_silver:
                self.challenge_blocked = True
            # 未识别首卡时先退出并重新核验，避免将过渡帧误当成全锁。
        self.inspect_challenge = False
        return self._tap(frame, (655, 258), "关闭升级页", ("Main", "ShopUpgradePopup"))

    def _main(self, frame):
        if self.sale_verify_by is not None:
            if not self._visible(frame, "BagFull"):
                bag = self._bag_count(frame)
                if bag is not None:
                    current, capacity = bag
                    previous = capacity if self.sale_before is None else self.sale_before
                    if current < previous:
                        self._sale_done()
            if self.sale_verify_by is not None:
                if frame.captured_at >= self.sale_verify_by:
                    raise RuntimeError("待核查未决交易：出售后未确认装备数量减少")
                return FAST_POLL

        if self.force_sale:
            if self._visible(frame, "BagFull"):
                return self._open_bag(frame, None)
            bag = self._bag_count(frame)
            if bag is None:
                return IDLE_POLL
            if bag[0] > 0:
                return self._open_bag(frame, bag[0])
            self.force_sale = False

        if self.check_fever:
            self.check_fever = False
            if self._visible(frame, "FeverReady") and not self._visible(frame, "FeverFlames"):
                return self._tap(frame, (1547, 980), "开启狂热", ("Main", "ShopUpgradePopup"))

        if frame.captured_at >= self.task_due_at:
            self.task_due_at = frame.captured_at + TASK_INTERVAL
            if self._visible(frame, "TaskGlow"):
                return self._tap(frame, (1685, 180), "领取任务银币", ("Main", "ShopUpgradePopup"))

        if self._visible(frame, "BagFull"):
            return self._open_bag(frame, None)
        if self.force_upgrade or self._visible(frame, "MainUpgrade"):
            return self._open_upgrades(frame)
        bag = self._bag_count(frame)
        if bag is not None and sale_due(*bag, self.sell_threshold):
            return self._open_bag(frame, bag[0])

        if not self.challenge_blocked and self._visible(frame, "ChallengeReady"):
            if self.challenge_authorized:
                return self._tap(frame, (960, 198), "打开突破确认", ("ChallengeConfirm", "ShopUpgradePopup"), retry=2)
            return self._open_upgrades(frame)
        self.challenge_authorized = False
        return IDLE_POLL

    def _step(self, frame, page):
        if page == "Main":
            return self._main(frame)
        if page == "ShopUpgradePopup":
            self.force_sale = self.force_upgrade = True
            self.want_sale = self.inspect_challenge = self.challenge_authorized = False
            return self._tap(
                frame, (960, 1046), "关闭铁匠铺升级弹窗",
                ("Main", "UpgradePanel", "Storage"), settle=0.5, retry=2,
            )
        if page == "UpgradePanel":
            if self.check_fever or self.force_sale:
                self.force_upgrade = True
                return self._tap(frame, (655, 258), "返回主界面", ("Main", "ShopUpgradePopup"))
            return self._upgrade(frame)
        if page == "Storage":
            return self._storage(frame)
        if page == "ChallengeConfirm":
            if self.challenge_authorized:
                self.challenge_authorized = False
                return self._tap(frame, (960, 950), "确认挑战", AFTER_CHALLENGE_START, timeout=15.0)
            return self._tap(frame, (960, 1046), "关闭未核验的挑战弹窗", ("Main",))
        if page == "ChallengeFailure":
            return self._tap(frame, (1053, 776), "重新挑战", AFTER_CHALLENGE_START, timeout=15.0)
        if page == "ChallengeSuccess":
            return self._tap(frame, (960, 773), "确认挑战成功", ("Main", "ShopUpgradePopup"))
        if page == "LobbyAnvil":
            box = self.screen.find_box(frame, "Find_ArtenaLobbyAnvil")
            if box is not None:
                x, y, w, h = box
                return self._tap(frame, (x + w // 2, y + h // 2), "进入铁匠铺", PAGES[:-1], timeout=15.0)
        return 0.45

    def _returned_home(self):
        if self.sale_verify_by is not None or (
            self.pending and self.pending.operation in ("一键出售", "能力升级")
        ):
            raise RuntimeError("网络恢复后已回到大厅，无法确认上次出售或升级结果")
        self.pending = None
        self.want_sale = self.inspect_challenge = self.challenge_authorized = False
        self.last_page_at = self.clock()

    def _tick(self, frame):
        if frame.blocked:
            status = self.screen.recover_blocked(frame, "Find_ArtenaMain")
            if status is RecoveryStatus.RETURNED_HOME:
                self._returned_home()
            return FAST_POLL
        page = self._page(frame) if frame.image is not None else None
        if page is None:
            now = self.clock()
            if now - self.last_page_at >= 4.0 and now - self.last_network_probe >= 4.0:
                self.last_network_probe = now
                if frame.image is not None:
                    try:
                        if self.screen.recover(frame, self.screen.net.check_or_raise, full_body=True):
                            return FAST_POLL
                    except _NeedReenterHome:
                        self._returned_home()
                        return FAST_POLL
            if self.pending:
                self._transition_complete(frame, None)
            if now - self.last_page_at >= 15.0:
                raise RuntimeError("未识别到铁匠铺页面或大厅入口")
            return FAST_POLL

        self.last_page_at = frame.captured_at
        if self.pending and not self._transition_complete(frame, page):
            return FAST_POLL
        return self._step(frame, page)

    def run(self) -> bool:
        while not self.context.tasker.stopping:
            cached_frame = self.screen.capture()
            if self.context.tasker.stopping:
                break
            delay = self._tick(cached_frame)
            ready_at = self.clock() + delay
            wait_until(self.context, lambda: self.clock() >= ready_at, delay, interval=0.05, clock=self.clock)
        return True


@AgentServer.custom_action("artena_forge_core")
class ArtenaForgeCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        try:
            config = merge_config_attach(
                context, parse_strict_param(argv.custom_action_param), ("ArtenaForgeConfig",),
            )
            threshold = int_param(config.get("sell_threshold", 10), "出售件数阈值", 0)
            return ArtenaForgeRunner(context, threshold).run()
        except (RuntimeError, ValueError, _NetRecoveryFailed) as error:
            if context.tasker.stopping:
                return True
            print(f"[ArtenaForge] {error}")
            return False
