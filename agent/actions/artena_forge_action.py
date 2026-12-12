import re
import time
from dataclasses import dataclass

import numpy as np
from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.agent_common import _ControllerActionFailed, parse_strict_param
from agent.core.config import int_param, merge_config_attach
from agent.core.failure_snapshot import save_entry_miss
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.weak_net import FrameSession, FrameView, RecoveryStatus, wait_until


FAST_POLL = 0.22
BATTLE_POLL = 1.0
IDLE_POLL = 2.0
TASK_INTERVAL = 30.0
FEVER_COOLDOWN = 2.0
LOBBY_WAKE_TARGET = (960, 120)
LOBBY_WAKE_INTERVAL = 3.0
LOBBY_WAKE_MAX_ATTEMPTS = 3
PAGES = (
    "Main", "ShopUpgradePopup", "UpgradePanel", "Storage",
    "ChallengeFailure", "ChallengeSuccess", "ChallengeConfirm",
    "ChallengeBattle", "LobbyAnvil",
)
AFTER_CHALLENGE_START = ("ChallengeBattle", "ChallengeSuccess")
CARD_ROI = (160, 925, 125, 35)
CARD_PITCH = 337.5
CARD_COUNT = 5
BAG_OCR_ROI = (1268, 916, 190, 43)


def parse_bag_count(text: str) -> tuple[int, int] | None:
    match = re.fullmatch(r"([0-9][0-9,]*)\s*/\s*([0-9][0-9,]*)", text.strip())
    if match is None:
        return None
    current, capacity = (int(part.replace(",", "")) for part in match.groups())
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
        self.lobby_snapshot = None
        self.lobby_verify_at = float("-inf")
        self.lobby_wake_attempts = 0
        self.lobby_wake_at = self.last_page_at + LOBBY_WAKE_INTERVAL
        self.task_due_at = float("-inf")
        self.fever_due_at = float("-inf")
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
        self.last_page = None
        self._bag_roi_sample = None
        self._bag_cached = None

    def _visible(self, frame, name):
        return self.screen.visible(frame, "Find_Artena" + name)

    def _page(self, frame):
        order = PAGES
        if self.last_page and self.last_page not in ("Main", "ShopUpgradePopup", "LobbyVerified"):
            priority = ("ShopUpgradePopup", self.last_page)
            order = priority + tuple(name for name in PAGES if name not in priority)
        page = next((name for name in order if self._visible(frame, name)), None)
        # 仅首次进入或网络回厅后复核低分图标，转场中不再跑文字识别。
        if page is None and self.last_page is None and frame.captured_at >= self.lobby_verify_at:
            self.lobby_verify_at = frame.captured_at + 2.0
            if self._visible(frame, "LobbyVerified"):
                return "LobbyVerified"
            # 底栏可能在超时前自动隐藏。仅保留首次确认大厅的原始像素，不持有整帧。
            if self.lobby_snapshot is None and self.screen.visible(frame, "HomeFlag"):
                self.lobby_snapshot = frame.image[900:1080, 600:1600].copy()
        return page

    def _tap(self, frame, target, operation, pages, *, settle=0.3, timeout=8.0, retry=0):
        self.screen.click_at(frame, *target)
        now = self.clock()
        retry_target = target if retry > 0 else None
        retry_at = now + 2.0 if retry > 0 else None
        self.pending = Transition(
            operation, pages, now + settle, now + timeout,
            retry_target=retry_target, retry_at=retry_at, retries_left=retry,
        )
        return max(FAST_POLL, settle)

    def _transition_complete(self, frame, page):
        pending = self.pending
        now = frame.captured_at
        if now >= pending.deadline:
            raise RuntimeError(f"{pending.operation}后未确认画面变化")
        if now < pending.earliest or page not in pending.pages:
            if (
                page is not None
                and pending.retry_target is not None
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
        if pending.operation == "一键出售":
            if page == "Storage" and now < pending.earliest + 0.8:
                return False
            self.sale_verify_by = pending.deadline
        self.pending = None
        self.screen.net.mark_progress()
        return True

    @staticmethod
    def _bag_roi_patch(frame):
        image = getattr(frame, "image", None)
        x, y, w, h = BAG_OCR_ROI
        if not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[0] < y + h or image.shape[1] < x + w:
            return None
        patch = image[y:y + h, x:x + w]
        if int(patch.max()) - int(patch.min()) < 30:
            return None
        return patch.astype(np.int16)

    def _clear_bag_cache(self):
        self._bag_roi_sample = None
        self._bag_cached = None

    def _bag_count(self, frame, *, allow_cache=False):
        patch = self._bag_roi_patch(frame) if allow_cache else None
        if patch is not None and self._bag_roi_sample is not None and self._bag_cached is not None:
            diff = np.abs(patch - self._bag_roi_sample)
            if np.count_nonzero(np.any(diff > 25, axis=2)) < 12:
                return self._bag_cached
        parsed = parse_bag_count(self.screen.view(frame).text("OCR_ArtenaBagCount"))
        if patch is not None and parsed is not None:
            self._bag_roi_sample = patch
            self._bag_cached = parsed
        else:
            self._clear_bag_cache()
        return parsed

    def _open_bag(self, frame, current):
        self._clear_bag_cache()
        self.sale_before = current
        self.want_sale = True
        return self._tap(frame, (1246, 933), "打开保管箱", ("Storage", "ShopUpgradePopup"), retry=2)

    def _sale_done(self):
        self._clear_bag_cache()
        self.want_sale = False
        self.sale_verify_by = None
        self.force_sale = False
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
        node = "Find_ArtenaCardUpgradeable"
        targets = []
        for slot in range(CARD_COUNT):
            if self.context.tasker.stopping:
                return FAST_POLL
            offset = round(slot * CARD_PITCH)
            override = FrameView.ocr_override(node, (x + offset, y, w, h), "ColorMatch")
            result = self.screen.recognize(frame, node, override)
            if result and result.hit:
                targets.append((222 + offset, 942))
        if self.context.tasker.stopping:
            return FAST_POLL
        if targets:
            self.screen.click_at(frame, *targets[0])
            for target in targets[1:]:
                if self.context.tasker.stopping:
                    break
                time.sleep(0.12)
                if self.context.tasker.stopping:
                    break
                # 首点已校验画面并使其失效，后续直接发送同一批的坐标。
                if not self.screen._post("post_click", *target):
                    if self.context.tasker.stopping:
                        break
                    raise _ControllerActionFailed("批量升级时控制器点击失败")
            self.upgrade_empty_polls = 0
            self.upgrade_acted = True
            now = self.clock()
            self.pending = Transition("能力升级", ("UpgradePanel", "ShopUpgradePopup"), now + 0.4, now + 8.0)
            return 0.4

        has_lock = self._visible(frame, "CardLock")
        has_silver = not has_lock and self._visible(frame, "CardSilver")
        if self.upgrade_empty_polls < 2 and (self.upgrade_acted or not (has_lock or has_silver)):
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
            if self.sale_verify_by is not None and frame.captured_at >= self.sale_verify_by:
                raise RuntimeError("待核查未决交易：出售后未确认装备数量减少")

        if (
            frame.captured_at >= self.fever_due_at
            and self._visible(frame, "FeverReady")
            and not self._visible(frame, "FeverFlames")
        ):
            self.fever_due_at = frame.captured_at + FEVER_COOLDOWN
            return self._tap(frame, (1547, 980), "开启狂热", ("Main", "ShopUpgradePopup"), settle=0.8)
        if self.sale_verify_by is not None:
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

        if frame.captured_at >= self.task_due_at:
            self.task_due_at = frame.captured_at + TASK_INTERVAL
            if self._visible(frame, "TaskGlow"):
                return self._tap(frame, (1685, 180), "领取任务银币", ("Main", "ShopUpgradePopup"))

        if self._visible(frame, "BagFull"):
            return self._open_bag(frame, None)
        if self.force_upgrade or self._visible(frame, "MainUpgrade"):
            return self._open_upgrades(frame)
        if self.sell_threshold > 0:
            bag = self._bag_count(frame, allow_cache=True)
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
            if self.force_sale:
                self.force_upgrade = True
                return self._tap(frame, (655, 258), "返回主界面", ("Main", "ShopUpgradePopup"))
            return self._upgrade(frame)
        if page == "Storage":
            return self._storage(frame)
        if page == "ChallengeConfirm":
            if self.challenge_authorized:
                self.challenge_authorized = False
                return self._tap(frame, (960, 950), "确认挑战", AFTER_CHALLENGE_START, timeout=15.0, retry=2)
            return self._tap(frame, (960, 1046), "关闭未核验的挑战弹窗", ("Main",), retry=2)
        if page == "ChallengeFailure":
            return self._tap(frame, (1053, 776), "重新挑战", AFTER_CHALLENGE_START, timeout=15.0, retry=2)
        if page == "ChallengeSuccess":
            return self._tap(frame, (960, 773), "确认挑战成功", ("Main", "ShopUpgradePopup"), retry=2)
        if page == "ChallengeBattle":
            return BATTLE_POLL
        if page in ("LobbyAnvil", "LobbyVerified"):
            box = self.screen.find_box(frame, "Find_Artena" + page)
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
        self.last_page = None
        self.lobby_snapshot = None
        self.lobby_verify_at = float("-inf")
        self._clear_bag_cache()
        self.want_sale = self.inspect_challenge = self.challenge_authorized = False
        self.last_page_at = self.clock()
        self.lobby_wake_attempts = 0
        self.lobby_wake_at = self.last_page_at + LOBBY_WAKE_INTERVAL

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
                if self.lobby_snapshot is not None and not self.context.tasker.stopping:
                    save_entry_miss("ArtenaForge", self.lobby_snapshot)
                    self.lobby_snapshot = None
                raise RuntimeError(
                    f"未识别到铁匠铺页面或大厅入口（上次页面={self.last_page or '无'}，"
                    f"等待={now - self.last_page_at:.1f}s，当前帧={'有图' if frame.image is not None else '无图'}）"
                )
            if (
                self.last_page is None
                and self.pending is None
                and frame.image is not None
                and self.lobby_wake_attempts < LOBBY_WAKE_MAX_ATTEMPTS
                and now >= self.lobby_wake_at
                and not self.screen.visible(frame, "HomeFlag")
            ):
                self.lobby_wake_attempts += 1
                self.lobby_wake_at = now + LOBBY_WAKE_INTERVAL
                self.lobby_verify_at = float("-inf")
                self.screen.click_at(frame, *LOBBY_WAKE_TARGET)
                return 0.5
            return FAST_POLL

        self.lobby_snapshot = None
        self.lobby_wake_attempts = 0
        self.last_page = page
        self.last_page_at = frame.captured_at
        if self.pending and not self._transition_complete(frame, page):
            if self.pending is not None:
                return max(FAST_POLL, self.pending.earliest - frame.captured_at)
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
