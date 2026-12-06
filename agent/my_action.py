import gc
import json
import random
import re
import time

import cv2
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.context import Context

from auto_battle import AutoBattleGuard
from weak_net import ActionOutcome, Frame, PendingOperation, Session

from lucky_sprint_strategy import (
    ACTION_RUN,
    ACTION_PROTECT,
    ACTION_BOOST,
    ACTION_LUCKY,
    get_action,
    get_lv5_action,
)


# ============================================================
# 通用工具
# ============================================================

def _parse_param(custom_action_param) -> dict:
    if custom_action_param is None:
        return {}
    if isinstance(custom_action_param, str):
        try:
            parsed = json.loads(custom_action_param)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    if isinstance(custom_action_param, dict):
        return custom_action_param
    return {}


def _screencap(context: Context):
    job = context.tasker.controller.post_screencap().wait()
    return job.get() if job.succeeded else None


def _find_and_click(context: Context, node_name: str, image) -> bool:
    """识别并点击匹配区域的中心。"""
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.box is not None:
        box = result.box
        cx = box[0] + box[2] // 2
        cy = box[1] + box[3] // 2
        _checked_click(context, cx, cy)
        return True
    return False


def _ocr_int(context: Context, node_name: str, image) -> int | None:
    """运行 OCR 节点，提取首个整数。"""
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.best_result:
        text = getattr(result.best_result, "text", "")
        nums = re.findall(r'\d+', str(text))
        if nums:
            return int(nums[0])
    return None


def _ocr_text(context: Context, node_name: str, image) -> str:
    """运行 OCR 节点，返回文本。"""
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.best_result:
        return str(getattr(result.best_result, "text", "")).strip()
    return ""


def _find_box(context: Context, node_name: str, image) -> tuple[int, int, int, int] | None:
    """运行识别节点，命中时返回 (x, y, w, h)。"""
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.box is not None:
        return tuple(result.box)
    return None


class _ControllerActionFailed(RuntimeError):
    """控制器未确认完成动作。"""


def _checked_click(context: Context, x: int, y: int):
    session = Session(context)
    frame = Frame(None, time.monotonic(), session.generation)
    if not session.click(frame, x, y):
        raise _ControllerActionFailed("控制器点击失败或任务已停止")
    return True


def _click_box(context: Context, box: tuple[int, int, int, int]):
    """点击识别框中心。"""
    cx = box[0] + box[2] // 2
    cy = box[1] + box[3] // 2
    return _checked_click(context, cx, cy)


def _click_with_jitter(context: Context, x: int, y: int, jitter: int = 6):
    """带轻微随机偏移的点击，坐标裁剪在 1920x1080 内。"""
    tx = max(0, min(1919, int(x) + random.randint(-jitter, jitter)))
    ty = max(0, min(1079, int(y) + random.randint(-jitter, jitter)))
    return _checked_click(context, tx, ty)


def _check_visible(context: Context, node_name: str, image) -> bool:
    """检查识别节点是否命中。"""
    result = context.run_recognition(node_name, image)
    return result is not None and result.hit


# ============================================================
# 全局网络波动与断线重连恢复辅助层
# ============================================================

NET_OK = "ok"
NET_RECOVERED_INPLACE = "recovered_inplace"
NET_RECOVERED_HOME = "recovered_home"
NET_FAILED = "failed"

# 标题页安全点击坐标（避开右上角修复资源与底部版权区）
NET_TITLE_TAP_X = 960
NET_TITLE_TAP_Y = 540


class _NeedReenterHome(Exception):
    """内部控制信号：断线后已重连回大厅，需从大厅重新进入当前任务并续跑。"""


class _NetRecoveryFailed(Exception):
    """内部控制信号：断线重连超过上限或收到停止信号，需干净退出任务。"""


def _is_login_or_title_state(context: Context, image) -> bool:
    """判定当前画面是否处于标题页、登录公告或协议页。"""
    return (
        _check_visible(context, "OCR_NetTitleScreen", image)
        or _check_visible(context, "WaitAnnouncement", image)
        or _check_visible(context, "Find_NetAgreement", image)
    )


def _try_dismiss_network_popup(context: Context, image) -> str | None:
    """
    同帧校验断线弹窗正文与确认/关闭按钮，避免误点普通业务弹窗。
    返回：
      - "system" / "ingame"             : 已识别并点击对应断线弹窗按钮
      - "system_no_btn" / "ingame_no_btn": 识别到弹窗正文但本帧未识别到按钮
      - None                            : 未检测到断线弹窗
    """
    if image is None or context.tasker.stopping:
        return None
    if _check_visible(context, "OCR_NetSystemErrorPopup", image):
        if _find_and_click(context, "OCR_NetSystemConfirmBtn", image):
            print("[Network] 检测到系统网络出错弹窗，已点击确定")
            return "system"
        return "system_no_btn"

    if _check_visible(context, "OCR_NetInGameDisconnect", image):
        if _find_and_click(context, "OCR_NetPopupActionBtn", image):
            print("[Network] 检测到游戏内断线弹窗，已点击关闭/重试")
            return "ingame"
        return "ingame_no_btn"

    return None


def _relogin_to_home(context: Context, max_retries: int = 3) -> bool:
    """
    从标题页/公告/协议状态自动重连回大厅 HomeFlag（不触发冷启动 LaunchGame）。
    """
    for attempt in range(1, max_retries + 1):
        if context.tasker.stopping:
            return False
        print(f"[Network] 开始自动重连登录回大厅（第 {attempt}/{max_retries} 次）...")
        deadline = time.monotonic() + 75.0
        last_tap = float("-inf")
        popup_hits = 0
        home_frames = 0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False

            img = _screencap(context)
            if img is None:
                home_frames = 0
                time.sleep(0.5)
                continue

            # 1. 优先处理登录途中再次弹出的断线弹窗
            popup = _try_dismiss_network_popup(context, img)
            if popup is not None:
                home_frames = 0
            if popup in ("system", "ingame"):
                popup_hits += 1
                time.sleep(1.2)
                if popup_hits >= 6:
                    print("[Network] 本轮重连连续出现断线弹窗过多，切换下一轮重试")
                    break
                continue
            if popup in ("system_no_btn", "ingame_no_btn"):
                time.sleep(0.5)
                continue

            # 两帧都必须通过启动流程的大厅及遮挡校验。
            if any(_find_and_click(context, node, img) for node in (
                "CloseAnnouncement", "CloseFriendPoints", "CloseCheckinReward", "CloseLobbyClickClose",
            )):
                home_frames = 0
                time.sleep(0.3)
                continue
            if _check_visible(context, "HomeFlag", img):
                home_frames += 1
                if home_frames >= 2:
                    print("[Network] 自动重连登录成功，已回到大厅")
                    return True
                time.sleep(0.3)
                continue
            home_frames = 0

            # 标题页辅助特征用于识别退回登录，出现入场提示后才点击。
            if (_check_visible(context, "Find_StartupLobbyUncovered", img)
                    and (_check_visible(context, "Find_NetAgreement", img)
                         or _check_visible(context, "OCR_NetTitleTapToStart", img))):
                now = time.monotonic()
                if now - last_tap >= 2.5:
                    print(f"[Network] 检测到标题/登录页，点击 ({NET_TITLE_TAP_X}, {NET_TITLE_TAP_Y}) 进入游戏")
                    _checked_click(context, NET_TITLE_TAP_X, NET_TITLE_TAP_Y)
                    last_tap = time.monotonic()
                    continue

            time.sleep(0.5)

        print(f"[Network] 第 {attempt}/{max_retries} 次重连超时，准备重试")

    print(f"[Network] 重连回大厅失败（已达最大重试次数 {max_retries}）")
    return False


def _recover_network(
    context: Context,
    image=None,
    *,
    expected_node: str | None = None,
    max_retries: int = 3,
) -> str:
    """
    统一网络断线检测与恢复入口（复用调用方已截取的帧，无异常时快速返回 NET_OK）。
    """
    if context.tasker.stopping:
        return NET_FAILED

    img = _screencap(context) if image is None else image
    if img is None:
        return NET_OK

    popup = _try_dismiss_network_popup(context, img)
    if popup is None:
        if _is_login_or_title_state(context, img):
            print("[Network] 检测到已退回标题/登录页，开始自动重连...")
            return (
                NET_RECOVERED_HOME
                if _relogin_to_home(context, max_retries=max_retries)
                else NET_FAILED
            )
        return NET_OK

    # 检测到断线弹窗正文但首帧未点到按钮 → 短重试最多 3 帧
    if popup in ("system_no_btn", "ingame_no_btn"):
        clicked = False
        for _ in range(3):
            if context.tasker.stopping:
                return NET_FAILED
            time.sleep(0.35)
            retry_img = _screencap(context)
            if retry_img is None:
                continue
            res = _try_dismiss_network_popup(context, retry_img)
            if res in ("system", "ingame"):
                clicked = True
                break
            if res is None:
                clicked = True
                break
        if not clicked:
            print("[Network] 检测到断线弹窗但未能定位关闭按钮")
            return NET_FAILED

    # 关闭弹窗后有界复检：区分原地重连成功 vs 退回标题页
    time.sleep(0.9)
    clean_frames = 0
    extra_popups = 0
    post_deadline = time.monotonic() + 4.5
    while time.monotonic() < post_deadline:
        if context.tasker.stopping:
            return NET_FAILED
        chk_img = _screencap(context)
        if chk_img is None:
            time.sleep(0.35)
            continue

        again = _try_dismiss_network_popup(context, chk_img)
        if again in ("system", "ingame"):
            clean_frames = 0
            extra_popups += 1
            if extra_popups >= 4:
                print("[Network] 关闭断线弹窗后持续反复弹窗，中止恢复")
                return NET_FAILED
            time.sleep(1.0)
            continue
        if again in ("system_no_btn", "ingame_no_btn"):
            clean_frames = 0
            time.sleep(0.35)
            continue

        if _is_login_or_title_state(context, chk_img):
            print("[Network] 断线弹窗关闭后退回标题/登录页，开始自动重连...")
            return (
                NET_RECOVERED_HOME
                if _relogin_to_home(context, max_retries=max_retries)
                else NET_FAILED
            )

        if expected_node and expected_node != "HomeFlag" and _check_visible(context, expected_node, chk_img):
            print("[Network] 断线弹窗已关闭，原页面已恢复")
            return NET_RECOVERED_INPLACE

        if _check_visible(context, "HomeFlag", chk_img):
            if expected_node == "HomeFlag":
                print("[Network] 断线弹窗已关闭，大厅已恢复")
                return NET_RECOVERED_INPLACE
            print("[Network] 断线弹窗关闭后已回到大厅")
            return NET_RECOVERED_HOME

        clean_frames += 1
        if expected_node is None and clean_frames >= 3:
            print("[Network] 断线弹窗已关闭，继续当前流程")
            return NET_RECOVERED_INPLACE
        time.sleep(0.35)

    print("[Network] 断线弹窗关闭后未能验证页面，停止恢复")
    return NET_FAILED


class _NetGuard:
    """按时间节流且防重入的轻量网络守卫，仅在业务元素未命中时复用同帧检查。"""

    def __init__(self, min_interval: float = 2.5):
        self.min_interval = min_interval
        self._last_check = float("-inf")
        self._in_recovery = False
        self._recoveries = 0

    def check(
        self,
        context: Context,
        image=None,
        *,
        expected_node: str | None = None,
        force: bool = False,
        max_retries: int = 3,
    ) -> str:
        if context.tasker.stopping:
            return NET_FAILED
        if self._in_recovery:
            return NET_OK
        now = time.monotonic()
        if not force and (now - self._last_check) < self.min_interval:
            return NET_OK
        if self._recoveries >= max_retries:
            return NET_FAILED
        self._last_check = now
        self._in_recovery = True
        try:
            status = _recover_network(
                context,
                image,
                expected_node=expected_node,
                max_retries=max_retries,
            )
            if status in (NET_RECOVERED_INPLACE, NET_RECOVERED_HOME):
                self._recoveries += 1
            return status
        finally:
            self._in_recovery = False

    def check_or_raise(
        self,
        context: Context,
        image=None,
        *,
        expected_node: str | None = None,
        force: bool = False,
        max_retries: int = 3,
    ) -> bool:
        """
        返回 True 表示发生了原地恢复（调用方应重截继续）；
        若重连回大厅则抛出 _NeedReenterHome，恢复失败则抛出 _NetRecoveryFailed。
        """
        status = self.check(
            context,
            image,
            expected_node=expected_node,
            force=force,
            max_retries=max_retries,
        )
        if status == NET_RECOVERED_HOME:
            raise _NeedReenterHome()
        if status == NET_FAILED:
            raise _NetRecoveryFailed()
        return status == NET_RECOVERED_INPLACE


@AgentServer.custom_action("net_relogin_to_home")
class NetReloginToHome(CustomAction):
    """供纯 Pipeline 导航节点在被踢回标题页时调用的重连动作。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        max_retries = max(1, int(param.get("max_retries", 3)))
        return _relogin_to_home(context, max_retries=max_retries)


# ============================================================
# lucky_sprint_core — 幸运冲刺核心循环
# ============================================================

ITEM_NODES = {
    ACTION_PROTECT: ("Find_ProtectBtn", "Find_ProtectUse"),
    ACTION_BOOST:   ("Find_BoostBtn",   "Find_BoostUse"),
    ACTION_LUCKY:   ("Find_LuckyBtn",   "Find_LuckyUse"),
}


@AgentServer.custom_action("lucky_sprint_core")
class LuckySprintCore(CustomAction):
    """
    幸运冲刺核心循环。

    Pipeline 参数 (custom_action_param):
        max_rounds   (int): 最大轮次，默认 100
        min_drinks   (int): 饮料低于此值停止，默认 1
        loop_forever (bool): 无视饮料数量一直循环，默认 false
    """

    def __init__(self):
        super().__init__()
        self._first_pass_checked = False
        self._is_first_pass = False
        self._round = 0
        self._distance = 0
        self._low_drink_count = 0  # 连续低饮料计数

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        try:
            return self._run(context, _parse_param(argv.custom_action_param))
        except RuntimeError as exc:
            print(f"[LuckySprint] {exc}")
            return False

    @staticmethod
    def _check_running(context: Context):
        if context.tasker.stopping:
            raise _ControllerActionFailed("收到停止信号，退出")

    def _capture(self, context: Context):
        self._check_running(context)
        job = context.tasker.controller.post_screencap().wait()
        self._check_running(context)
        image = job.get() if job.succeeded else None
        if image is None:
            raise _ControllerActionFailed("截图失败")
        return image

    @staticmethod
    def _require_click(context: Context, node: str, image):
        if not _find_and_click(context, node, image):
            raise _ControllerActionFailed(f"未找到按钮：{node}")

    def _run(self, context: Context, param: dict) -> bool:
        max_rounds = param.get("max_rounds", 100)
        min_drinks = param.get("min_drinks", 1)
        loop_forever = param.get("loop_forever", False)

        # 进入活动后先领一次饮料
        print("[LuckySprint] 首次检测饮料...")
        img = self._capture(context)
        self._claim_drink(context, img)

        for self._round in range(max_rounds):
            print(f"\n[LuckySprint] === 第 {self._round + 1} 轮 ===")

            # ── OCR ──
            img = self._capture(context)
            ocr_dist = _ocr_int(context, "OCR_Distance", img)

            # 首通已判过 → 不再 OCR 等级，节省时间
            if not self._first_pass_checked:
                level = _ocr_int(context, "OCR_Level", img) or 0
            else:
                level = 5  # 已确认过，固定走 Lv5 分支

            drinks = self._read_drinks(context, img)

            if ocr_dist is not None:
                self._distance = ocr_dist
            distance = self._distance

            print(f"[LuckySprint] 距离={distance}m  等级={level}  饮料={drinks}")

            # ── 终止检查 ──
            if not loop_forever and drinks is not None and drinks < min_drinks:
                self._low_drink_count += 1
                if self._low_drink_count >= 2:
                    print(f"[LuckySprint] 饮料不足({drinks}<{min_drinks})，结束")
                    break
            else:
                self._low_drink_count = 0

            # ── Lv5 首通检测 ──
            if level >= 5 and not self._first_pass_checked:
                self._is_first_pass = self._check_first_pass(context)
                self._first_pass_checked = True
                print(f"[LuckySprint] 首通={'未领' if self._is_first_pass else '已领'}")

            # ── 策略 ──
            if level >= 5:
                action = get_lv5_action(distance, self._is_first_pass)
            else:
                action = get_action(level, distance)
            print(f"[LuckySprint] 策略 → {action}")

            # ── 执行 ──
            img = self._capture(context)
            self._execute_action(context, img, action)

            # ── 等结果 ──
            self._handle_result(context)

            # ── 领饮料 ──
            img = self._capture(context)
            self._claim_drink(context, img)

        self._check_running(context)
        print(f"[LuckySprint] 完成，共 {self._round + 1} 轮")
        return True

    # ── 动作执行 ──

    def _execute_action(self, context: Context, image, action: str):
        if action == ACTION_RUN:
            self._require_click(context, "Find_RunBtn", image)
            return

        find_btn, use_btn = ITEM_NODES[action]

        # 点道具
        if not _find_and_click(context, find_btn, image):
            print(f"[LuckySprint] 未找到道具按钮，改普通奔跑")
            self._require_click(context, "Find_RunBtn", image)
            return

        time.sleep(0.3)
        img2 = self._capture(context)

        if _check_visible(context, use_btn, img2):
            print(f"[LuckySprint] 道具已激活 → 奔跑")
        else:
            print(f"[LuckySprint] 道具未激活(已耗尽) → 普通奔跑")

        self._require_click(context, "Find_RunBtn", img2)

    # ── 结果处理 ──

    def _handle_result(self, context: Context):
        """等待前进结果（奖励弹窗 / 摔倒结算），最多等 3 秒。"""
        for _ in range(10):
            self._check_running(context)
            time.sleep(0.3)
            img = self._capture(context)

            if _check_visible(context, "Find_RewardResult", img):
                print("[LuckySprint] 奖励弹窗 → 关闭")
                self._require_click(context, "Find_RewardClose", img)
                return

            if _check_visible(context, "Find_Settlement", img):
                print("[LuckySprint] 摔倒结算 → 重置 0m")
                self._require_click(context, "Find_SettlementOK", img)
                self._distance = 0
                return

    # ── 饮料 ──

    def _claim_drink(self, context: Context, image):
        text = _ocr_text(context, "OCR_DrinkAvailable", image)
        if not re.search(r'\d', text):
            return

        print("[LuckySprint] 领取饮料")
        if _find_and_click(context, "Find_DrinkClaim", image):
            time.sleep(0.5)
            img2 = self._capture(context)
            if _check_visible(context, "Find_RewardResult", img2):
                self._require_click(context, "Find_RewardClose", img2)

    def _read_drinks(self, context: Context, image) -> int | None:
        """读取剩余饮料数。格式: 1/xxx → 返回 xxx。OCR 失败返回 None。"""
        text = _ocr_text(context, "OCR_DrinkCount", image)
        print(f"[LuckySprint] OCR_DrinkCount 原始文本: '{text}'")
        # 期望格式: "1/99"
        if "/" in text:
            parts = text.split("/")
            if len(parts) >= 2:
                nums = re.findall(r'\d+', parts[1])
                if nums:
                    return int(nums[0])
        # 兜底: 至少要有两位数才采信（避免把单个"0"当作结果）
        nums = re.findall(r'\d+', text)
        if len(nums) >= 2:
            return int(nums[-1])  # 取最后一个数字（剩余数）
        # OCR 不可靠，返回 None 跳过本轮终止检查
        return None

    # ── Lv5 首通 ──

    def _check_first_pass(self, context: Context) -> bool:
        """Lv5 首通检测：True = 未领(需首通模式)  False = 已领。只执行一次。"""
        print("[LuckySprint] Lv5 首通检测...")
        img = self._capture(context)

        if not _find_and_click(context, "Find_InfoBtn", img):
            return True  # 保守：没找到按钮就当需要首通

        time.sleep(0.5)
        img2 = self._capture(context)
        if not _find_and_click(context, "Find_FirstRewardDetail", img2):
            self._close_detail_popup(context)
            return True

        time.sleep(0.5)
        img3 = self._capture(context)
        is_done = _check_visible(context, "Find_300mFirstPassDone", img3)
        self._close_detail_popup(context)
        return not is_done

    def _close_detail_popup(self, context: Context):
        """点击 ROI 区域关闭弹窗，然后等待按钮消失确认退出。"""
        # 在 ROI 内随机点击关闭
        roi = [31, 919, 283, 131]
        cx = roi[0] + roi[2] // 2
        cy = roi[1] + roi[3] // 2
        for _ in range(2):
            _checked_click(context, cx, cy)
            for _ in range(6):
                time.sleep(0.3)
                img = self._capture(context)
                if not _check_visible(context, "Find_FirstRewardDetail", img):
                    print("[LuckySprint] 详情弹窗已关闭")
                    return
        raise _ControllerActionFailed("未能确认详情弹窗已关闭")


# ============================================================
# arena_core — 竞技场(NPC 对战)核心循环
# ============================================================

# NPC 列表页固定选位（ROI [459,265,461,141] 的中心），不识别直接点
ARENA_NPC_SLOT_X = 690
ARENA_NPC_SLOT_Y = 336
KEY_BACK = 4  # Android 返回键 keyevent


from weak_net import FrameSession, OperationStatus


def _recognition_box(result):
    return result.box if result and result.hit else None


def _sent(outcome):
    if outcome is ActionOutcome.UNCERTAIN:
        raise _ControllerActionFailed("控制器点击或按键结果不明")
    return outcome is ActionOutcome.DISPATCHED


def _dispatch_node(screen, frame, node, allowed):
    return screen.dispatch_node(frame, node, allowed=allowed)


def _dispatch_point(screen, frame, point, allowed):
    box = (*point, 0, 0)
    return screen.dispatch_box(frame, box, reverify=lambda fresh: box if allowed(fresh) else None)


@AgentServer.custom_action("arena_core")
class ArenaCore(CustomAction):
    """在 NPC 竞技场发起挑战、扫荡或自动战斗，并核对消耗动作的结果。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        max_rounds = _parse_param(argv.custom_action_param).get("max_rounds", 20)
        return ArenaCore()._run(context, max_rounds)

    def _run(self, context, max_rounds):
        self.screen = FrameSession(context, _ControllerActionFailed)
        self._net_guard = _NetGuard()
        self._bought = False
        self.pending = None
        done = 0
        reentries = 0
        try:
            while done < max_rounds and not context.tasker.stopping:
                try:
                    frame, page = self._wait_list_ready()
                    if page == "limit":
                        break
                    if page is None:
                        return False
                    if page == "list" and not self._challenge(frame):
                        return False
                    result = self._one_fight()
                    if result == "ok":
                        done += 1
                    elif result == "stop":
                        break
                    elif result != "ready":
                        return False
                except _NeedReenterHome:
                    if self.pending is not None or reentries >= 3:
                        return False
                    reentries += 1
                    if not self._reenter_npc_arena():
                        return False
            if self.pending is not None or context.tasker.stopping:
                return False
            print(f"[Arena] 完成，共进行 {done} 场")
            return self._back_to_home()
        except (_ControllerActionFailed, _NetRecoveryFailed, _NeedReenterHome) as exc:
            print(f"[Arena] 动作或网络恢复失败：{exc}")
            return False
        finally:
            if self.pending is not None:
                print(self.pending.log())

    def _frames(self, timeout, interval=0.15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.screen.context.tasker.stopping:
            frame = self.screen.capture()
            if self.screen.is_current(frame):
                yield frame
            time.sleep(interval() if callable(interval) else interval)

    def _visible(self, frame, node):
        return self.screen.visible(frame, node)

    def _prepare_button(self, frame):
        for node in ("Find_SweepBtn", "Find_BattleStartBtn"):
            result = self.screen.recognize(frame, node)
            if result and result.hit and result.box is not None:
                return node, result.box
        return None, None

    def _on_list_page(self, frame):
        return self._visible(frame, "Find_NpcSwitch") and self._visible(frame, "Find_ArenaConfirm")

    def _network_popup(self, frame):
        for node, button in (
            ("OCR_NetSystemErrorPopup", "OCR_NetSystemConfirmBtn"),
            ("OCR_NetInGameDisconnect", "OCR_NetPopupActionBtn"),
        ):
            if self._visible(frame, node):
                return button
        return None

    def _recover(self, frame):
        return self.screen.recover(frame, self._net_guard.check_or_raise)

    def _pending_network(self, frame):
        button = self._network_popup(frame)
        if button is None:
            if any(self._visible(frame, node) for node in (
                "HomeFlag", "OCR_NetTitleScreen", "Find_NetLoginAnnouncement", "Find_NetAgreement",
            )):
                raise _NetRecoveryFailed("消耗动作发出后离开竞技场，无法核对结果")
            return False
        self.pending.evidence["断线"] = True
        return True

    def _flag_count(self, frame):
        # 容量 5 后允许粘连按千位分隔的征服点数。
        capacity = r"\s*[/／]\s*5(?:\s*\d{1,3}(?:[,，]\d{3})+)?"
        expected = rf"^\s*(?:旗帜\s*[:：]?\s*(\d+)(?:{capacity})?|(\d+){capacity})\s*$"
        node = "Find_NpcSwitch"
        override = {node: {"recognition": {"type": "OCR", "param": {
            "roi": [660, 0, 240, 95],
            "expected": expected,
        }}}}
        result = self.screen.recognize(frame, node, override)
        if result and result.hit:
            readings = result.filtered_results
            if len(readings) == 1:
                match = re.fullmatch(expected, readings[0].text)
                if match:
                    return int(match[1] or match[2])
        return None

    def _send(self, frame, kind, node, box, *, before=None):
        if self.pending is not None:
            raise _ControllerActionFailed("前一项消耗动作仍未决")
        if kind == "购旗":
            reverify = self._recheck_flag_offer
        elif kind == "发起挑战":
            def reverify(check):
                if self._visible(check, "Find_NpcSwitch"):
                    return _recognition_box(self.screen.recognize(check, node))
        else:
            def reverify(check):
                latest, target = self._prepare_button(check)
                if latest == node and not any(self._visible(check, blocker) for blocker in (
                    "HomeFlag", "Find_InBattleIcon", "Find_BuyFlagPopup", "Find_BuyLimitFlag",
                )):
                    return target

        outcome = self.screen.dispatch_box(frame, box, reverify=reverify)
        if outcome is ActionOutcome.DEFERRED:
            return False
        self.pending = PendingOperation(kind, target=node, currency="友情点数" if kind == "购旗" else "旗帜",
                                        quantity=5 if kind == "购旗" else 1,
                                        price=100 if kind == "购旗" else 0,
                                        before=before, phase="发送确认")
        if outcome is ActionOutcome.UNCERTAIN:
            self.pending.evidence["发送失败"] = "控制器发送结果未知"
            if kind != "购旗":
                raise _ControllerActionFailed("控制器发送结果未知")
        self.pending.phase = "等待画面核对"
        return True

    def _recheck_flag_offer(self, frame):
        # 商品模板包含友情点 100 和 5 面旗帜。
        if not self._visible(frame, "Find_BuyFlagPopup") or any(self._visible(frame, node) for node in (
            "Find_BuyLimitFlag", "OCR_ArenaPvpFriendshipShortage",
            "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
        )):
            return None
        return _recognition_box(self.screen.recognize(frame, "Find_BuyFlagBtn"))

    def _resolve(self, status, evidence):
        if self.pending is not None:
            self.pending.status = status
            self.pending.evidence["结果"] = evidence
            self.pending = None

    def _reenter_npc_arena(self):
        for frame in self._frames(30, 0.25):
            if self._on_list_page(frame) or self._prepare_button(frame)[0]:
                return True
            for node in ("Find_RankClose", "Find_NpcSwitch", "Find_NormalArenaEntry", "Find_ArenaIcon"):
                if node == "Find_ArenaIcon" and not self._visible(frame, "HomeFlag"):
                    continue
                if _sent(self.screen.dispatch_node(
                    frame, node, allowed=(lambda check: self._visible(check, "HomeFlag"))
                    if node == "Find_ArenaIcon" else None,
                )):
                    break
            else:
                self._recover(frame)
        return False

    def _wait_list_ready(self):
        ready = 0
        missing_since = None
        for frame in self._frames(8):
            if self._visible(frame, "Find_BuyLimitFlag"):
                _sent(self.screen.dispatch_node(frame, "Find_BuyCancelBtn"))
                return None, "limit"
            if self._visible(frame, "Find_BuyFlagPopup"):
                return None, None
            if self._visible(frame, "Find_SweepResult"):
                _sent(self.screen.dispatch_node(frame, "Find_SweepConfirm"))
                ready = 0
                missing_since = None
                continue
            if self._on_list_page(frame):
                ready += 1
                missing_since = None
                if ready >= 2:
                    return frame, "list"
                continue
            ready = 0
            if self._prepare_button(frame)[0]:
                return frame, "prepare"
            if missing_since is None:
                missing_since = frame.captured_at
            elif frame.captured_at - missing_since >= 1.2:
                self._recover(frame)
        return None, None

    def _challenge(self, frame):
        if self.screen.context.tasker.stopping:
            return False
        point = ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y
        sent = int(_sent(_dispatch_point(self.screen, frame, point, self._on_list_page)))
        retry_at = time.monotonic() + 0.55 if sent else float("-inf")
        missing_since = None
        for frame in self._frames(2.7, 0.12):
            result = self.screen.recognize(frame, "Find_ArenaConfirmReady")
            if result and result.hit and result.box is not None:
                if self._visible(frame, "Find_NpcSwitch"):
                    before = self._flag_count(frame)
                    if self.screen.context.tasker.stopping:
                        return False
                    if self._send(frame, "发起挑战", "Find_ArenaConfirmReady", result.box, before=before):
                        return True
                    continue
            on_list = self._on_list_page(frame)
            if on_list:
                missing_since = None
                if sent < 2 and frame.captured_at >= retry_at:
                    if self.screen.context.tasker.stopping:
                        return False
                    if _sent(_dispatch_point(self.screen, frame, point, self._on_list_page)):
                        sent += 1
                        retry_at = time.monotonic() + 0.55
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 1.2:
                    if self._network_popup(frame):
                        self._recover(frame)
                        return False
                    self._recover(frame)
        return False

    def _handle_buy_popup(self, frame):
        if self._bought:
            _sent(self.screen.dispatch_node(frame, "Find_BuyCancelBtn"))
            return "stop"
        result = self.screen.recognize(frame, "Find_BuyFlagBtn")
        if not result or not result.hit or result.box is None:
            return "waiting"
        # 由挑战/出战触发的缺旗弹窗已经表明这次出战被拒绝。
        return "sent" if self._send(frame, "购旗", "Find_BuyFlagBtn", result.box, before=0) else "deferred"

    def _one_fight(self):
        # 每次真正进入战斗或新出现扫荡结算，才认领本场。列表回显不能作为扣旗凭证。
        awaiting = "prepare"
        purchase_ready = 0
        deadline = time.monotonic() + 8.0
        missing_since = None
        stalled_since = None
        last_net_check = float("-inf")
        for frame in self._frames(90):
            now = frame.captured_at
            if time.monotonic() >= deadline:
                break

            kind = self.pending.kind if self.pending is not None else None
            limited = self._visible(frame, "Find_BuyLimitFlag")
            buy_popup = limited or self._visible(frame, "Find_BuyFlagPopup")
            if buy_popup:
                purchase_ready = 0
                missing_since = None
                if kind == "购旗":
                    if stalled_since is None:
                        stalled_since = now
                    elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                        last_net_check = now
                        self._pending_network(frame)
                    continue
                stalled_since = None
                if self.pending is not None and self.pending.evidence.get("断线"):
                    return "failed"
                if kind not in ("发起挑战", "出战") and awaiting != "buy":
                    return "failed"
                self._resolve(OperationStatus.NOT_EXECUTED, "缺旗弹窗")
                awaiting = "buy"
                if limited:
                    _sent(self.screen.dispatch_node(frame, "Find_BuyCancelBtn"))
                    return "stop"
                outcome = self._handle_buy_popup(frame)
                if outcome == "stop":
                    return outcome
                if outcome == "deferred":
                    return "failed"
                if outcome == "sent":
                    deadline = time.monotonic() + 12.0
                    stalled_since = None
                continue

            if kind != "发起挑战":
                if self._visible(frame, "Find_SweepResult"):
                    if kind not in ("出战", "购旗"):
                        return "failed"
                    return self._complete_battle(kind, "扫荡结算", self._settle_battle)
                if self._visible(frame, "Find_AutoDoneConfirm"):
                    if kind not in ("出战", "购旗"):
                        return "failed"
                    return self._complete_battle(kind, "自动战斗完成", self._settle_battle)
                if self._visible(frame, "Find_InBattleIcon"):
                    if kind not in ("出战", "购旗"):
                        return "failed"
                    return self._complete_battle(kind, "局内图标", self._fight_real)
                if _sent(self.screen.dispatch_node(frame, "Find_EquipTipConfirm")):
                    purchase_ready = 0
                    missing_since = None
                    stalled_since = None
                    continue

            node, box = self._prepare_button(frame)
            if kind in ("发起挑战", "出战") and self.pending.evidence.get("断线"):
                if (node or self._on_list_page(frame)) and "恢复后旗帜" not in self.pending.evidence:
                    flags = self._flag_count(frame)
                    if flags is not None:
                        self.pending.evidence["恢复后旗帜"] = flags
            if kind == "购旗":
                on_list = self._on_list_page(frame)
                if node or on_list:
                    missing_since = None
                    flags = self._flag_count(frame)
                    if flags is not None:
                        self.pending.evidence["核对旗帜"] = flags
                    purchase_ready = purchase_ready + 1 if flags == self.pending.quantity else 0
                    if purchase_ready < 3:
                        if stalled_since is None:
                            stalled_since = now
                        elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                            last_net_check = now
                            self._pending_network(frame)
                        continue
                    self._bought = True
                    self._resolve(OperationStatus.CONFIRMED, f"旗帜恢复为 {flags}")
                    stalled_since = None
                    if not node:
                        return "ready"
                    awaiting = "prepare"
                else:
                    purchase_ready = 0

            if node and (kind == "发起挑战" or (self.pending is None and awaiting == "prepare")):
                missing_since = None
                stalled_since = None
                cached_before = self.pending.before if kind == "发起挑战" and self.pending is not None else None
                self._resolve(OperationStatus.CONFIRMED, "已进入准备页")
                before = cached_before if cached_before is not None else self._flag_count(frame)
                awaiting = "prepare"
                if self._send(frame, "出战", node, box, before=before):
                    deadline = time.monotonic() + (25.0 if node == "Find_BattleStartBtn" else 20.0)
                continue

            if node:
                missing_since = None
                if stalled_since is None:
                    stalled_since = now
                elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if self.pending is not None:
                        if self._pending_network(frame):
                            purchase_ready = 0
                    else:
                        self._recover(frame)
                continue

            stalled_since = None
            if missing_since is None:
                missing_since = now
            elif now - missing_since >= 1.0 and now - last_net_check >= 1.5:
                last_net_check = now
                if self.pending is not None:
                    if self._pending_network(frame):
                        purchase_ready = 0
                else:
                    self._recover(frame)
        return "failed"

    def _complete_battle(self, kind, evidence, settle):
        if kind == "购旗":
            self._bought = True
        self._resolve(OperationStatus.CONFIRMED, evidence)
        try:
            return "ok" if settle() else "failed"
        except _NeedReenterHome:
            return "failed"

    def _fight_real(self):
        guard = AutoBattleGuard()
        opening_deadline = time.monotonic() + 6.0

        def off_box(check):
            result = self.screen.recognize(check, "Find_BattleAutoOff")
            return result.box if result and result.hit else None

        def interval():
            return 0.25 if not guard.confirmed_on and time.monotonic() < opening_deadline else 1.0

        icon_lost = 0
        last_field_at = time.monotonic()
        for frame in self._frames(246, interval):
            in_battle = self._visible(frame, "Find_InBattleIcon")
            battle_ending = self._visible(frame, "Find_AutoDoneConfirm") or self._visible(frame, "Find_SweepResult")
            field = in_battle and not battle_ending
            on_list = not field and self._on_list_page(frame)
            if on_list or battle_ending or (field and not guard.confirmed_on):
                if self._network_popup(frame):
                    guard.interrupt()
                    if frame.captured_at - last_field_at >= 1.2:
                        self._recover(frame)
                    continue
            if on_list:
                return True
            guard.step(
                frame.image, battle_ready=field, battle_ending=battle_ending,
                find_off_box=lambda _: off_box(frame),
                click_box=lambda box: self.screen.dispatch_box(frame, box, reverify=off_box),
                is_stopping=lambda: self.screen.context.tasker.stopping,
                captured_at=frame.captured_at, clock=self.screen.clock,
            )
            if battle_ending:
                break
            if field:
                icon_lost = 0
                last_field_at = frame.captured_at
            elif frame.captured_at >= opening_deadline and frame.captured_at - last_field_at >= 1.2:
                self._recover(frame)
                icon_lost += 1
                if icon_lost >= 3:
                    break
        else:
            return False
        return self._settle_battle()

    def _settle_battle(self):
        next_confirm = 0.0
        missing_since = None
        for frame in self._frames(60, 0.2):
            showing_result = self._visible(frame, "Find_SweepResult") or self._visible(frame, "Find_AutoDoneConfirm")
            if not showing_result:
                if self._on_list_page(frame) or (next_confirm > 0 and self._prepare_button(frame)[0]):
                    return True
            if frame.captured_at >= next_confirm:
                for node in ("Find_AutoDoneConfirm", "Find_SweepConfirm"):
                    if _sent(self.screen.dispatch_node(frame, node)):
                        next_confirm = self.screen.clock() + 0.8
                        missing_since = None
                        break
            if showing_result:
                missing_since = None
                continue
            if self.screen.is_current(frame):
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 1.2:
                    self._recover(frame)
        return False

    def _exit_page(self, frame, *, check_rank=True):
        if check_rank and self._visible(frame, "Find_RankClose"):
            return "rank"
        if self._visible(frame, "Find_BuyFlagPopup") or self._visible(frame, "Find_BuyLimitFlag"):
            return "buy"
        if self._prepare_button(frame)[0]:
            return "prepare"
        if self._on_list_page(frame):
            return "list"
        if self._visible(frame, "Find_NormalArenaEntry"):
            return "entry"
        return None

    def _back_to_home(self):
        confirm_until = 0.0
        next_network_check = 0.0
        last_page = None
        presses = 0
        for frame in self._frames(25, 0.2):
            if self._visible(frame, "HomeFlag"):
                return True

            close = self.screen.recognize(frame, "Find_RankClose")
            if close and close.hit:
                page = "rank"
            else:
                page = self._exit_page(frame, check_rank=False)
                if page == "buy":
                    close = self.screen.recognize(frame, "Find_BuyCancelBtn")

            close_box = close.box if close and close.hit else None
            can_back = presses < 6 and page in ("prepare", "list", "entry")
            now = frame.captured_at
            if (page is None or page == last_page) and now < confirm_until:
                continue
            # 页面迟迟未变化时，断线弹窗可能盖在仍可识别的竞技场页面上。
            if (page == last_page or (close_box is None and not can_back)) and now >= next_network_check:
                popup = self._network_popup(frame)
                next_network_check = time.monotonic() + 2.5
                if popup:
                    try:
                        recovered = self._recover(frame)
                    except _NeedReenterHome:
                        recovered = True
                    if recovered:
                        last_page = None
                        confirm_until = time.monotonic() + 3.0
                    continue

            if close_box is not None:
                node = "Find_RankClose" if page == "rank" else "Find_BuyCancelBtn"
                outcome = self.screen.dispatch_box(
                    frame, close_box, reverify=lambda check: _recognition_box(self.screen.recognize(check, node))
                    if page == "rank" or self._exit_page(check) == page else None,
                )
            elif can_back:
                outcome = self.screen.dispatch_key(
                    frame, "post_press_key", KEY_BACK,
                    reverify=lambda check: not self._visible(check, "HomeFlag")
                    and not self._network_popup(check) and self._exit_page(check) == page,
                )
            else:
                continue
            if not _sent(outcome):
                continue
            presses += int(can_back)
            last_page = page
            confirm_until = time.monotonic() + 3.0

        # 最后一次返回可能贴近总超时，保留剩余的大厅确认时间。
        for frame in self._frames(confirm_until - time.monotonic(), 0.2):
            if self._visible(frame, "HomeFlag"):
                return True
        return False


@AgentServer.custom_action("sanctuary_core")
class SanctuaryCore(CustomAction):
    """收取精灵之森已完成的资源。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        from weak_net import FrameSession

        self._frames = FrameSession(context, _ControllerActionFailed)
        self._net_guard = _NetGuard(min_interval=2.5)
        reentries = 0
        max_reentries = 2

        try:
            while True:
                if context.tasker.stopping:
                    return False
                try:
                    frame = self._enter_sanctuary(context)
                    if frame is None:
                        print("[Sanctuary] 未能从大厅进入圣域或识别圣域主界面")
                        return False

                    if param.get("do_forest", True):
                        frame = self._open_building(
                            context, "OCR_SanctuaryForestEntry", "OCR_SanctuaryForestPage", frame
                        )
                        if frame is None:
                            print("[Sanctuary] 精灵之森未能进入或完成收取")
                            return False
                        frame = self._collect(context, frame)
                        if frame is None:
                            print("[Sanctuary] 精灵之森未能进入或完成收取")
                            return False

                    target = "HomeFlag" if param.get("back_to_home", True) else "OCR_SanctuaryMain"
                    initial_page = "OCR_SanctuaryForestPage" if param.get("do_forest", True) else "OCR_SanctuaryMain"
                    if not self._return_to(context, target, frame, initial_page=initial_page):
                        print("[Sanctuary] 未能确认返回目标界面")
                        return False
                    return not context.tasker.stopping
                except _NeedReenterHome:
                    reentries += 1
                    if reentries > max_reentries:
                        print(f"[Sanctuary] 断线重进圣域超过上限({max_reentries})，中止任务")
                        return False
                    print(
                        f"[Sanctuary] 断线重连已回大厅，重新检查可收取资源，"
                        f"重新进入圣域({reentries}/{max_reentries})..."
                    )
                    continue
        except (_NetRecoveryFailed, _ControllerActionFailed) as exc:
            print(f"[Sanctuary] 页面恢复或操作失败：{exc}")
            return False
        finally:
            if getattr(self, "_frames", None) is not None:
                self._frames.clear()
            self._frames = None
            self._net_guard = None
            gc.collect()

    def _enter_sanctuary(self, context: Context):
        deadline = time.monotonic() + 15
        clicked_entry = False
        last_click = 0.0
        missing_since = None
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            frame = self._frames.capture()
            if clicked_entry:
                if self._frames.visible(frame, "OCR_SanctuaryMain"):
                    return frame
                now = frame.captured_at
                if now - last_click >= 2.5 and self._on_home(frame):
                    missing_since = None
                    if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryLobbyEntry", allowed=self._on_home)):
                        last_click = time.monotonic()
                        time.sleep(0.35)
                        continue
                else:
                    if missing_since is None:
                        missing_since = frame.captured_at
                    elif frame.captured_at - missing_since >= 3.0 and self._frames.recover(
                        frame, self._net_guard.check_or_raise, expected_node="OCR_SanctuaryMain"
                    ):
                        missing_since = None
                        continue
            elif self._on_home(frame):
                missing_since = None
                if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryLobbyEntry", allowed=self._on_home)):
                    clicked_entry = True
                    last_click = time.monotonic()
                    time.sleep(0.35)
                    continue
            elif self._frames.visible(frame, "OCR_SanctuaryMain"):
                return frame
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 1.5 and self._frames.recover(
                    frame, self._net_guard.check_or_raise, expected_node="OCR_SanctuaryMain"
                ):
                    missing_since = None
                    continue
            time.sleep(0.15)
        return None

    def _open_building(self, context: Context, entry: str, page: str, initial_frame=None):
        deadline = time.monotonic() + 8
        clicked_entry = False
        last_click = 0.0
        missing_since = None
        reuse_frame = initial_frame if self._frames.is_current(initial_frame) else None
        def on_main(check):
            return self._frames.visible(check, "OCR_SanctuaryMain") and not self._frames.visible(check, page)

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            if reuse_frame is not None:
                frame = reuse_frame
                reuse_frame = None
                if _sent(self._frames.dispatch_node(frame, entry, allowed=on_main)):
                    clicked_entry = True
                    last_click = time.monotonic()
                    time.sleep(0.3)
                    continue
                if self._frames.visible(frame, page):
                    return frame
                time.sleep(0.15)
                continue

            frame = self._frames.capture()
            if self._frames.visible(frame, page):
                return frame
            now = frame.captured_at
            if (not clicked_entry or now - last_click >= 2.0) and self._frames.visible(frame, "OCR_SanctuaryMain"):
                missing_since = None
                if _sent(self._frames.dispatch_node(frame, entry, allowed=on_main)):
                    clicked_entry = True
                    last_click = time.monotonic()
                    time.sleep(0.3)
                    continue
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 1.5 and self._frames.recover(
                    frame, self._net_guard.check_or_raise, expected_node=page
                ):
                    missing_since = None
                    continue
            time.sleep(0.15)
        return None

    def _collect(self, context: Context, initial_frame=None):
        page = "OCR_SanctuaryForestPage"
        deadline = time.monotonic() + 20
        harvested = False
        idle_frames = 0
        idle_since = None
        missing_since = None
        reuse_frame = initial_frame if self._frames.is_current(initial_frame) else None

        def harvest_box(check):
            result = self._frames.recognize(check, "OCR_SanctuaryForestHarvest")
            if result and result.hit:
                match = min(
                    (item for item in (result.filtered_results or (result.best_result,)) if item and item.box),
                    key=lambda item: re.match(r"^(?:[一1]?[键鍵]|全部)", item.text) is None,
                    default=None,
                )
                return match.box if match else None

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            if reuse_frame is not None:
                frame = reuse_frame
                reuse_frame = None
                on_page = True
            else:
                frame = self._frames.capture()
                if harvested and self._frames.visible(frame, "OCR_SanctuaryRewardPopup"):
                    idle_frames = 0
                    idle_since = None
                    missing_since = None
                    if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryRewardClose")):
                        time.sleep(0.3)
                    else:
                        time.sleep(0.15)
                    continue
                on_page = self._frames.visible(frame, page)

            if not on_page:
                idle_frames = 0
                idle_since = None
                if not harvested and self._frames.visible(frame, "OCR_SanctuaryRewardPopup"):
                    missing_since = None
                    if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryRewardClose")):
                        harvested = True
                        time.sleep(0.3)
                    else:
                        time.sleep(0.15)
                    continue
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 1.2 and self._frames.recover(
                    frame, self._net_guard.check_or_raise, expected_node=page
                ):
                    missing_since = None
                    continue
                time.sleep(0.15)
                continue

            missing_since = None
            if context.tasker.stopping:
                return None
            box = harvest_box(frame)
            if box is not None:
                outcome = self._frames.dispatch_box(
                    frame, box, reverify=lambda check: harvest_box(check)
                    if self._frames.visible(check, page) else None,
                )
                if _sent(outcome):
                    harvested = True
                    idle_frames = 0
                    idle_since = None
                time.sleep(0.3)
                continue
            now = frame.captured_at
            idle_frames += 1
            if idle_since is None:
                idle_since = now
            if (not harvested and idle_frames >= 2) or (harvested and idle_frames >= 2 and now - idle_since >= 0.8):
                return frame
            time.sleep(0.15)
        return None

    def _return_to(self, context: Context, target: str, initial_frame=None, initial_page: str | None = None) -> bool:
        deadline = time.monotonic() + 20
        exit_pages = ("OCR_SanctuaryForestPage",)
        if target == "HomeFlag":
            exit_pages += ("OCR_SanctuaryMain",)
        last_back_page = None
        next_back = 0.0
        back_count = 0
        missing_since = None

        def back(frame, page):
            return _sent(self._frames.dispatch_key(
                frame, "post_press_key", KEY_BACK,
                reverify=lambda check: self._frames.visible(check, page)
                and not self._on_home(check) and not self._frames.visible(check, "OCR_SanctuaryRewardPopup"),
            ))

        if initial_page is not None and self._frames.is_current(initial_frame):
            if initial_page == target and self._frames.is_fresh(initial_frame):
                return True
            if initial_page in exit_pages and initial_page != target and back(initial_frame, initial_page):
                back_count = 1
                last_back_page = initial_page
                next_back = time.monotonic() + 2.5
                time.sleep(0.2)

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            if self._on_home(frame):
                if target != "HomeFlag":
                    raise _NeedReenterHome()
                return True
            if target != "HomeFlag" and self._frames.visible(frame, target):
                return True
            now = frame.captured_at
            if last_back_page == exit_pages[-1] and now < next_back:
                page = None
            else:
                page = next((page for page in exit_pages if self._frames.visible(frame, page)), None)
            if page is not None:
                missing_since = None
                if page != last_back_page or now >= next_back:
                    if back_count >= 4:
                        break
                    if back(frame, page):
                        back_count += 1
                        last_back_page = page
                        next_back = time.monotonic() + 2.5
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 2.0 and self._frames.recover(
                    frame, self._net_guard.check_or_raise, expected_node=target
                ):
                    missing_since = None
                    continue
            time.sleep(0.2)
        return False

    def _on_home(self, frame) -> bool:
        # 大厅背景变化会影响 HomeFlag，补查左右两侧的固定菜单文字。
        return self._frames.visible(frame, "HomeFlag") or (
            self._frames.visible(frame, "OCR_SanctuaryLobbyEntry")
            and self._frames.visible(frame, "OCR_SanctuaryLobbyEpisode")
            and self._frames.visible(frame, "OCR_SanctuaryLobbyArena")
        )


# ============================================================
# guild_core — 骑士团日常签到、支援与每周领奖
# ============================================================

@AgentServer.custom_action("guild_core")
class GuildCore(CustomAction):
    """骑士团签到、援助和每周任务。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        from weak_net import FrameSession

        self._frames = FrameSession(context, _ControllerActionFailed)
        self._net_guard = _NetGuard(min_interval=2.5)
        self._request_attempted = False
        self._aid_pending = None
        reentries = 0
        max_reentries = 2

        try:
            while True:
                if context.tasker.stopping:
                    return False
                try:
                    if not self._enter_guild(context):
                        return False

                    main_frame = self._check_in(context)

                    for enabled, name, step in (
                        (param.get("do_aid", True), "援助", lambda f: self._aid(context, param.get("do_request_aid", False), frame=f)),
                        (param.get("do_weekly_task", True), "每周任务", lambda f: self._weekly(context, frame=f)),
                    ):
                        if context.tasker.stopping:
                            return False
                        if enabled:
                            if name == "每周任务":
                                frame = main_frame or self._frames.capture()
                                main_frame = None
                                if self._frames.visible(frame, "OCR_GuildAidPage"):
                                    weekly = self._open_page(
                                        context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame
                                    )
                                    if weekly is not None:
                                        self._weekly(context, weekly)
                                        continue
                                if self._frames.visible(frame, "OCR_GuildMain"):
                                    step(frame)
                                    continue
                            elif main_frame is not None:
                                frame = main_frame
                                main_frame = None
                                step(frame)
                                continue
                            if self._back_until(context, "OCR_GuildMain", 3):
                                step(None)
                            else:
                                print(f"[Guild] 未确认骑士团主界面，跳过{name}")

                    if param.get("back_to_home", True):
                        return self._back_until(context, "HomeFlag", 6)
                    return self._back_until(context, "OCR_GuildMain", 3)
                except _NeedReenterHome:
                    reentries += 1
                    if reentries > max_reentries:
                        print(f"[Guild] 断线重进骑士团超过上限({max_reentries})，中止任务")
                        return False
                    print(
                        f"[Guild] 断线重连已回大厅，重新检查签到、支援和奖励，"
                        f"重新进入骑士团({reentries}/{max_reentries})..."
                    )
                    continue
        except (_NetRecoveryFailed, _ControllerActionFailed) as exc:
            if self._aid_pending is not None:
                print(self._aid_pending.log())
            else:
                print(f"[Guild] 页面恢复或操作失败：{exc}")
            return False
        finally:
            if getattr(self, "_frames", None) is not None:
                self._frames.clear()
            self._frames = None
            self._net_guard = None
            gc.collect()

    def _enter_guild(self, context: Context) -> bool:
        menu_opened = False
        last_menu_click = 0.0
        last_entry_click = 0.0
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            on_home = self._frames.visible(frame, "HomeFlag")
            if not on_home and (
                self._frames.visible(frame, "OCR_GuildSigninPopup")
                or self._frames.visible(frame, "OCR_GuildMain")
            ):
                return True
            if on_home or menu_opened:
                now = frame.captured_at
                if now - last_entry_click >= 2.5:
                    if _sent(self._frames.dispatch_node(frame, "OCR_GuildLobbyEntry", dy=-45, min_y=120)):
                        last_entry_click = time.monotonic()
                        time.sleep(0.25)
                        continue
                if self._frames.is_current(frame) and on_home and (not menu_opened or now - last_menu_click >= 2.0):
                    # 大厅总菜单只有图标，确认 HomeFlag 后才使用固定坐标；未展开时允许重试。
                    if _sent(_dispatch_point(self._frames, frame, (1860, 52), lambda check: (
                        self._frames.visible(check, "HomeFlag")
                        and not self._frames.visible(check, "OCR_GuildLobbyEntry")
                    ))):
                        menu_opened = True
                        last_menu_click = time.monotonic()
                        time.sleep(0.2)
                        continue
            last_action = max(last_entry_click, last_menu_click)
            if not on_home and frame.captured_at - last_action >= 1.5:
                if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildMain"):
                    menu_opened = False
                    continue
            time.sleep(0.2)
        print("[Guild] 未找到骑士团入口或未确认进入骑士团")
        return False

    def _check_in(self, context: Context):
        deadline = time.monotonic() + 3
        clean_main_frames = 0
        clean_main_since = None
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_GuildSigninPopup"):
                self._settle(context, signin=True)
                return None
            if self._frames.visible(frame, "OCR_GuildMain"):
                if _sent(self._frames.dispatch_node(frame, "OCR_GuildSignin")):
                    self._settle(context, signin=True)
                    return None
                clean_main_frames += 1
                now = time.monotonic()
                if clean_main_since is None:
                    clean_main_since = now
                elif clean_main_frames >= 2 and now - clean_main_since >= 0.4:
                    return frame
                time.sleep(0.22)
                continue
            clean_main_frames = 0
            clean_main_since = None
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildMain"):
                continue
            time.sleep(0.3)
        return None

    def _open_activity_modal(self, context: Context, frame=None):
        """打开新版骑士团「骑士团活动」弹窗（内含资源支援与每周任务）。"""
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildActivityModal"):
            return frame
        if _sent(self._frames.dispatch_node(
            frame, "OCR_GuildActivityEntry", dy=-35, min_y=120,
            allowed=lambda check: not self._frames.visible(check, "OCR_GuildActivityModal"),
        )):
            return self._wait_visible(
                context, "OCR_GuildActivityModal", 5,
                retry_entry="OCR_GuildActivityEntry", retry_dy=-35, retry_min_y=120,
            )
        return None

    def _aid(self, context: Context, do_request: bool = False, frame=None):
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildAidPage"):
            frame = self._wait_aid_page(context)
        elif self._frames.visible(frame, "OCR_GuildActivityEntry") or self._frames.visible(frame, "OCR_GuildActivityModal"):
            frame = self._open_activity_modal(context, frame=frame)
            if frame is not None and not self._frames.visible(frame, "OCR_GuildAidPage"):
                frame = self._open_page(context, "OCR_GuildAidEntry", "OCR_GuildAidPage", frame)
        else:
            if not self._frames.visible(frame, "OCR_GuildAidEntry"):
                frame = self._open_page(context, "OCR_GuildMembersEntry", "OCR_GuildMembersPage", frame)
            if frame is not None:
                frame = self._open_page(context, "OCR_GuildAidEntry", "OCR_GuildAidPage", frame)
        if frame is None:
            print("[Guild] 未确认援助页面，跳过")
            return
        if do_request and not context.tasker.stopping:
            frame = self._request_aid(context, frame)
            if self._request_attempted or frame is None:
                frame = self._wait_aid_page(context, hidden_node="OCR_GuildRequestTitle")
                if context.tasker.stopping:
                    return
                if frame is None:
                    raise _NetRecoveryFailed("请求后未确认返回资源支援页面")
                self._aid_pending = None
        settled = []
        for _ in range(24):
            if context.tasker.stopping:
                return
            page_res = self._frames.recognize(frame, "OCR_GuildAidPage")
            quota = self._aid_quota(page_res)
            if quota and quota[0] >= quota[1]:
                print(f"[Guild] 今日支援已达上限({quota[0]}/{quota[1]})，结束支援")
                break
            rows = self._aid_buttons(frame)
            next_row = next((row for row in rows if not any(
                self._same_aid_position(row[0], old_box) and row[1] == old_label
                for old_box, old_label in settled
            )), None)
            if next_row is None:
                break

            box, label, chroma = next_row
            outcome, dismissed_at = self._send_aid(context, frame, box, label, chroma, quota=quota)
            if outcome == "deferred":
                return
            if outcome in ("dimmed", "quota_exceeded"):
                settled.append((box, label))
            elif outcome == "confirmed":
                # 支援成功会重排列表，原位置可能已经是另一位团员。
                settled.clear()
            frame = self._wait_aid_page(
                context,
                timeout=4.5 if outcome in ("confirmed", "limit") else 3,
                stable=outcome in ("confirmed", "limit"),
                dismissed_at=dismissed_at,
            )
            if frame is None:
                raise _NetRecoveryFailed("支援后未确认返回资源支援页面")
            if outcome == "limit":
                break

    def _aid_buttons(self, frame):
        result = self._frames.recognize(frame, "OCR_GuildAidSupport")
        if not result or not result.hit:
            return []
        matches = [(item.box, item.text) for item in (result.filtered_results or ()) if item.box]
        if not matches and result.box:
            matches = [(result.box, getattr(result.best_result, "text", ""))]
        return [
            (tuple(box), label, self._aid_button_chroma(frame, box))
            for box, label in matches if box[2] > 0 and box[3] > 0
        ]

    def _wait_aid_page(
        self, context: Context, *, timeout=3, stable=False,
        retry_entry: str | None = None, dismissed_at: float | None = None,
        hidden_node: str | None = None,
    ):
        page = "OCR_GuildAidPage"
        deadline = time.monotonic() + timeout
        missing_since = None
        clear_frame = False
        last_dismiss_at = dismissed_at if dismissed_at is not None else float("-inf")
        max_dismiss_retries = 2 if dismissed_at is not None else 3
        dismiss_retries = 0
        last_entry_at = time.monotonic()
        entry_retries = 0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            confirm = self._frames.visible(frame, "OCR_GuildAidConfirm")
            close = self._frames.recognize(frame, "OCR_GuildAidRewardClose")
            if close and close.hit:
                clear_frame = False
                missing_since = None
                if (close.box is not None and dismiss_retries < max_dismiss_retries
                        and frame.captured_at - last_dismiss_at >= 0.6
                        and _sent(self._frames.dispatch_box(
                            frame, close.box, reverify=lambda check: _recognition_box(
                                self._frames.recognize(check, "OCR_GuildAidRewardClose")
                            ),
                        ))):
                    last_dismiss_at = time.monotonic()
                    dismiss_retries += 1
                time.sleep(0.11)
                continue
            reward_or_limit = (
                self._frames.visible(frame, "OCR_GuildAidSuccess")
                or self._frames.visible(frame, "OCR_GuildLimit")
            )
            popup = confirm or reward_or_limit
            if (not popup and self._frames.visible(frame, page)
                    and (hidden_node is None or not self._frames.visible(frame, hidden_node))):
                if clear_frame or not stable:
                    return frame
                clear_frame = True
                missing_since = None
            else:
                clear_frame = False
                if popup:
                    missing_since = None
                    if (not confirm and reward_or_limit and dismiss_retries < max_dismiss_retries
                            and frame.captured_at - last_dismiss_at >= 0.6):
                        dismiss = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
                        if (
                            dismiss and dismiss.hit and dismiss.box is not None
                            and re.fullmatch(
                                r"(?:确认|确定|好的|(?:点击\s*(?:任意处|空白处|画面)?\s*)?关闭)",
                                getattr(dismiss.best_result, "text", ""),
                            )
                        ) and self._close_guild_popup(frame, dismiss, ("OCR_GuildAidSuccess", "OCR_GuildLimit")):
                            last_dismiss_at = time.monotonic()
                            dismiss_retries += 1
                else:
                    if retry_entry and entry_retries < 2 and frame.captured_at - last_entry_at >= 1.2:
                        if not self._aid_entry_blocked(frame) and _sent(self._frames.dispatch_node(
                            frame, retry_entry, allowed=lambda check: not self._aid_entry_blocked(check),
                        )):
                            last_entry_at = time.monotonic()
                            entry_retries += 1
                            missing_since = None
                            time.sleep(0.11)
                            continue
                    if missing_since is None:
                        missing_since = frame.captured_at
                    elif frame.captured_at - missing_since >= 1.2 and self._frames.recover(
                        frame, self._net_guard.check_or_raise, expected_node=page,
                    ):
                        missing_since = None
                        continue
            time.sleep(0.11)
        return None

    def _aid_entry_blocked(self, frame):
        return any(self._frames.visible(frame, node) for node in (
            "OCR_GuildRequestTitle", "OCR_GuildRewardPopup", "OCR_GuildSigninPopup",
            "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
        ))

    def _close_guild_popup(self, frame, button, pages):
        label = getattr(button.best_result, "text", "")

        def reverify(check):
            if any(self._frames.visible(check, node) for node in pages):
                result = self._frames.recognize(check, "OCR_GuildPopupConfirm")
                if result and result.hit and getattr(result.best_result, "text", "") == label:
                    return result.box

        return _sent(self._frames.dispatch_box(frame, button.box, reverify=reverify))

    def _guild_spend_prompt(self, frame):
        node = "OCR_GuildAidConfirm"
        result = self._frames.recognize(frame, node, {node: {"recognition": {"param": {
            "roi": [430, 175, 1060, 765], "expected": r"天空石|金币不足|金币购买|购买|付费|消耗",
        }}}})
        return bool(result and result.hit)

    def _recheck_aid_row(self, frame, box, label, chroma, quota):
        if (self._aid_entry_blocked(frame) or self._guild_spend_prompt(frame)
                or any(self._frames.visible(frame, node) for node in (
                    "OCR_GuildAidConfirm", "OCR_GuildAidRewardClose", "OCR_GuildAidSuccess", "OCR_GuildLimit",
                ))):
            return None
        page = self._frames.recognize(frame, "OCR_GuildAidPage")
        if not page or not page.hit or (quota is not None and self._aid_quota(page) != quota):
            return None
        matches = [current for current, text, color in self._aid_buttons(frame)
                   if text == label and self._same_aid_position(box, current)
                   and (chroma is None or (color is not None and color >= chroma * 0.75))]
        return matches[0] if len(matches) == 1 else None

    def _recheck_aid_confirm(self, frame, expected):
        confirm = self._frames.recognize(frame, "OCR_GuildAidConfirm")
        if (not confirm or not confirm.hit or getattr(confirm.best_result, "text", "") != expected
                or self._aid_entry_blocked(frame) or self._guild_spend_prompt(frame)
                or any(self._frames.visible(frame, node) for node in (
                    "OCR_GuildLimit", "OCR_GuildAidSuccess", "OCR_GuildAidRewardClose",
                ))):
            return None
        return _recognition_box(self._frames.recognize(frame, "OCR_GuildAidSubmit"))

    @staticmethod
    def _aid_button_chroma(frame, box):
        image = frame.image
        if getattr(image, "ndim", 0) != 3:
            return None
        x, y, w, h = box
        crop = image[y:y + h, max(0, x - 16):x + w + 16, :3]
        if not crop.size:
            return None
        return round(float((crop.max(axis=2) - crop.min(axis=2)).mean()))

    @staticmethod
    def _same_aid_position(first, second):
        x, y, w, h = first
        nx, ny, nw, nh = second
        return abs(2 * x + w - 2 * nx - nw) < 60 and abs(2 * y + h - 2 * ny - nh) < 48

    _MAX_SINGLE_AID_POINTS = 30

    @staticmethod
    def _aid_quota(result) -> tuple[int, int] | None:
        if not result or not result.hit:
            return None
        texts = [
            getattr(item, "text", "")
            for item in (getattr(result, "all_results", None) or ())
            if getattr(item, "text", "")
        ]
        best_text = getattr(getattr(result, "best_result", None), "text", "")
        if best_text and best_text not in texts:
            texts.append(best_text)
        if not texts:
            return None
        joined = " ".join(texts)
        match = re.search(r"(?:今日|每日)\s*支援\s*上限\s*[:：]?\s*(\d+)\s*[/／]\s*(\d+)", joined)
        if match:
            cur, cap = int(match[1]), int(match[2])
            return (cur, cap) if cap > 0 else None
        if re.search(r"支援\s*上限", joined):
            for text in texts:
                pair = re.fullmatch(r"\s*(\d+)\s*[/／]\s*(\d+)\s*", text)
                if pair:
                    cur, cap = int(pair[1]), int(pair[2])
                    if cap > 0:
                        return cur, cap
        return None

    def _send_aid(self, context: Context, frame, box, label: str, chroma, *, quota=None):
        def reverify(fresh):
            return self._recheck_aid_row(fresh, box, label, chroma, quota)

        if self._frames.dispatch_box(frame, box, reverify=reverify) is ActionOutcome.DEFERRED:
            return "deferred", None
        operation = PendingOperation(
            kind="骑士团捐赠/支援", target=box, before={"按钮": label, "色度": chroma},
            phase="等待支援结果",
        )
        self._aid_pending = operation

        deadline = time.monotonic() + 6
        last_change = None
        confirmed_dialog = False
        missing_since = None
        unchanged_since = None
        last_probe = float("-inf")
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            close_node = "OCR_GuildAidRewardClose"
            close = self._frames.recognize(frame, close_node)
            reward = self._frames.recognize(frame, "OCR_GuildAidSuccess")
            dialog = None
            confirm = None
            if reward and reward.hit and not (close and close.hit):
                dialog = self._frames.recognize(frame, "OCR_GuildAidConfirm")
                confirm = bool(dialog and dialog.hit)
                if not confirm:
                    legacy = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
                    if legacy and legacy.hit and re.fullmatch(
                        r"(?:点击\s*(?:任意处|空白处|画面)?\s*)?关闭",
                        getattr(legacy.best_result, "text", ""),
                    ):
                        close = legacy
                        close_node = "OCR_GuildPopupConfirm"
            if close and close.hit and close.box is not None:
                reward_quota = self._aid_quota(reward)
                self._aid_pending = None
                if close_node == "OCR_GuildPopupConfirm":
                    sent = self._close_guild_popup(frame, close, ("OCR_GuildAidSuccess",))
                else:
                    sent = _sent(self._frames.dispatch_box(
                        frame, close.box,
                        reverify=lambda check: _recognition_box(self._frames.recognize(check, close_node)),
                    ))
                outcome = "limit" if reward_quota and reward_quota[0] >= reward_quota[1] else "confirmed"
                return outcome, self._frames.clock() if sent else None

            limit = self._frames.visible(frame, "OCR_GuildLimit")
            if confirm is None:
                dialog = self._frames.recognize(frame, "OCR_GuildAidConfirm")
                confirm = bool(dialog and dialog.hit)
            if limit and not confirm:
                self._aid_pending = None
                dismissed_at = None
                dismiss = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
                if dismiss and dismiss.hit and dismiss.box is not None and re.fullmatch(
                    r"确认|确定|好的|关闭", getattr(dismiss.best_result, "text", ""),
                ) and self._close_guild_popup(frame, dismiss, ("OCR_GuildLimit",)):
                    dismissed_at = self._frames.clock()
                return "limit", dismissed_at
            if confirm or limit or (reward and reward.hit):
                last_change = None
                missing_since = None
                unchanged_since = None
                if confirm and not (limit or (reward and reward.hit)) and not confirmed_dialog:
                    self._aid_pending = None
                    submit = _recognition_box(self._frames.recognize(frame, "OCR_GuildAidSubmit"))
                    if submit is not None:
                        expected = getattr(dialog.best_result, "text", "")
                        outcome = self._frames.dispatch_box(
                            frame, submit, reverify=lambda fresh: self._recheck_aid_confirm(fresh, expected),
                        )
                        if outcome is ActionOutcome.DEFERRED:
                            return "deferred", None
                        confirmed_dialog = True
                        self._aid_pending = operation
                        continue
                time.sleep(0.11)
                continue
            if self._aid_pending is None:
                return "deferred", None
            page_res = self._frames.recognize(frame, "OCR_GuildAidPage")
            if not (page_res and page_res.hit):
                last_change = None
                unchanged_since = None
                if missing_since is None:
                    missing_since = frame.captured_at
                if (frame.image is not None and frame.captured_at - missing_since >= 1.2
                        and frame.captured_at - last_probe >= 2.5):
                    last_probe = frame.captured_at
                    # 支援结果待确认，保留现场，避免网络弹窗重放支援请求。
                    if any(self._frames.visible(frame, node) for node in (
                        "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect", "OCR_NetTitleScreen",
                    )):
                        self._aid_pending.evidence["界面"] = "出现断线或登录提示"
                time.sleep(0.11)
                continue

            missing_since = None
            current_quota = self._aid_quota(page_res) or quota
            if current_quota and current_quota[0] >= current_quota[1]:
                self._aid_pending = None
                print(f"[Guild] 今日支援已达上限({current_quota[0]}/{current_quota[1]})，结束支援")
                return "limit", None
            rows = self._aid_buttons(frame)
            current = next((row for row in rows if self._same_aid_position(box, row[0])), None)
            current_chroma = self._aid_button_chroma(frame, box)
            dimmed = (
                chroma is not None and current_chroma is not None
                and chroma >= 24 and current_chroma <= chroma * 0.45
            )
            count_before = re.search(r"\d+", label)
            count_after = re.search(r"\d+", current[1]) if current else None
            decremented = count_before and count_after and int(count_after[0]) < int(count_before[0])
            self._aid_pending.evidence = {
                "按钮": current[1] if current else None, "色度": current_chroma,
            }
            change = None
            if current is None or decremented:
                change = "changed"
            elif dimmed:
                change = "dimmed"
            if change is not None and change == last_change:
                self._aid_pending = None
                return change, None
            last_change = change
            if (
                change is None
                and not confirmed_dialog
                and current_quota is not None
                and 0 < current_quota[1] - current_quota[0] < self._MAX_SINGLE_AID_POINTS
            ):
                if unchanged_since is None:
                    unchanged_since = frame.captured_at
                elif frame.captured_at - unchanged_since >= 2.5:
                    self._aid_pending = None
                    print(
                        f"[Guild] 今日剩余支援上限({current_quota[0]}/{current_quota[1]})"
                        f"不足以支援该项，跳过"
                    )
                    return "quota_exceeded", None
            else:
                unchanged_since = None
            time.sleep(0.11)
        if self._aid_pending is None:
            return "deferred", None
        raise _NetRecoveryFailed("支援点击后未能确认结果")

    def _request_aid(self, context: Context, frame):
        if self._request_attempted or context.tasker.stopping:
            return frame
        page = "OCR_GuildAidPage"
        title = "OCR_GuildRequestTitle"
        entry = "OCR_GuildRequestEntry"
        penguin = "Find_GuildInitialPenguin"
        close = "OCR_GuildActivityClose"

        def request_retry_allowed(frame, source):
            return self._frames.visible(frame, source) and not any(
                self._frames.visible(frame, node) for node in (
                    "OCR_GuildAidConfirm", "OCR_GuildAidRewardClose", "OCR_GuildAidSuccess",
                    "OCR_GuildLimit", "OCR_GuildRewardPopup",
                    "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
                )
            )

        def entry_allowed(frame):
            return (request_retry_allowed(frame, page) and not self._frames.visible(frame, title)
                    and not self._guild_spend_prompt(frame))

        def select_allowed(frame):
            return request_retry_allowed(frame, title) and not self._guild_spend_prompt(frame)

        if _dispatch_node(self._frames, frame, entry, entry_allowed) is ActionOutcome.DEFERRED:
            return frame if self._frames.is_current(frame) else None
        frame = self._wait_visible(
            context, title, 2.5, retry_entry=entry, retry_interval=1.0,
            retry_if=lambda frame: request_retry_allowed(frame, page), retry_guard=entry_allowed,
        )
        if frame is None:
            print("[Guild] 请求支援入口不可用或未打开，跳过")
        elif _dispatch_node(self._frames, frame, penguin, select_allowed) is ActionOutcome.DEFERRED:
            print("[Guild] 未找到初始企鹅，跳过请求")
        else:
            frame = self._wait_visible(
                context, "OCR_GuildSelectedPenguin", 2.5, retry_entry=penguin,
                retry_interval=1.0, retry_if=lambda frame: request_retry_allowed(frame, title),
                retry_guard=select_allowed,
            )
            if frame is not None and not self._frames.visible(frame, "OCR_GuildAidConfirm"):
                def submit_allowed(fresh):
                    return select_allowed(fresh) and self._frames.visible(fresh, "OCR_GuildSelectedPenguin")

                outcome = _dispatch_node(self._frames, frame, "OCR_GuildRequestSubmit", submit_allowed)
                if outcome is not ActionOutcome.DEFERRED:
                    self._request_attempted = True
                    self._aid_pending = PendingOperation(
                        "骑士团请求支援", "初始企鹅", phase="等待返回资源支援页面",
                    )
                    print("[Guild] 已点击请求支援，等待返回资源支援页面")
                    return
            print("[Guild] 未确认所选资源为初始企鹅，跳过请求")
        if context.tasker.stopping:
            return
        if not self._frames.is_current(frame):
            frame = self._frames.capture()
        if self._frames.visible(frame, title):
            if _sent(self._frames.dispatch_node(frame, close)):
                return self._wait_visible(
                    context, page, 2.5, hidden_node=title, retry_entry=close, retry_interval=0.6,
                    retry_if=lambda frame: request_retry_allowed(frame, title),
                )
        elif self._frames.visible(frame, page):
            return frame

    def _weekly(self, context: Context, frame=None):
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildWeeklyPage"):
            pass
        elif self._frames.visible(frame, "OCR_GuildActivityEntry") or self._frames.visible(frame, "OCR_GuildActivityModal"):
            frame = self._open_activity_modal(context, frame=frame)
            if frame is not None and not self._frames.visible(frame, "OCR_GuildWeeklyPage"):
                frame = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame)
        else:
            frame = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame)
        if frame is None:
            print("[Guild] 未确认每周任务页面，跳过")
            return
        if _sent(self._frames.dispatch_node(frame, "OCR_GuildWeeklyClaimAll")):
            self._settle(context)
        self._click_rows(context, "OCR_GuildWeeklyPage", "OCR_GuildWeeklyClaim")

    def _click_rows(self, context: Context, page: str, button: str):
        attempted = []
        for _ in range(24):
            if context.tasker.stopping:
                return
            frame = self._wait_visible(context, page, 2.5)
            if frame is None:
                return
            result = self._frames.recognize(frame, button)
            if not result or not result.hit:
                return
            for match in result.filtered_results:
                if context.tasker.stopping:
                    return
                x, y, w, h = match.box
                cx, cy = x + w // 2, y + h // 2
                if any(abs(cx - px) < 30 and abs(cy - py) < 24 for px, py in attempted):
                    continue
                attempted.append((cx, cy))
                self._frames.click_at(frame, cx, cy)
                break
            else:
                return
            if self._settle(context):
                # 领取后列表可能重排，当前坐标可能已是下一条。
                attempted.clear()

    def _settle(self, context: Context, signin: bool = False) -> bool:
        rewarded = False
        deadline = time.monotonic() + 7
        quiet_until = time.monotonic() + 2.2
        while time.monotonic() < min(deadline, quiet_until):
            if context.tasker.stopping:
                return rewarded
            time.sleep(0.35)
            if context.tasker.stopping:
                return rewarded
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_GuildRewardPopup") or (
                signin and self._frames.visible(frame, "OCR_GuildSigninPopup")
            ):
                if _sent(self._frames.dispatch_node(frame, "OCR_GuildPopupConfirm")):
                    rewarded = True
                    quiet_until = time.monotonic() + 2.2
            else:
                if self._frames.recover(frame, self._net_guard.check_or_raise):
                    quiet_until = time.monotonic() + 2.2
                    continue
            time.sleep(0.15)
        return rewarded

    def _open_page(self, context: Context, entry: str, page: str, frame):
        if context.tasker.stopping or not _sent(self._frames.dispatch_node(frame, entry)):
            return None
        if page == "OCR_GuildAidPage":
            return self._wait_aid_page(context, timeout=5, retry_entry=entry)
        return self._wait_visible(context, page, 5, retry_entry=entry)

    def _wait_visible(
        self, context: Context, node: str, timeout: float, *,
        retry_entry: str | None = None, retry_dy: int = 0, retry_min_y: int = 0,
        retry_interval: float = 1.2, max_retries: int = 2, retry_if=None,
        retry_guard=None,
        hidden_node: str | None = None,
    ):
        deadline = time.monotonic() + timeout
        last_entry_at = time.monotonic()
        retries = 0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            frame = self._frames.capture()
            if self._frames.visible(frame, node) and (
                hidden_node is None or not self._frames.visible(frame, hidden_node)
            ):
                return frame
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=node):
                last_entry_at = time.monotonic()
                continue
            if (retry_entry and retries < max_retries and frame.captured_at - last_entry_at >= retry_interval
                    and (retry_if is None or retry_if(frame))):
                def allowed(check):
                    return ((retry_guard is None or retry_guard(check))
                            and (retry_if is None or retry_if(check))
                            and (not self._frames.visible(check, node)
                                 or (hidden_node is not None and self._frames.visible(check, hidden_node))))

                outcome = self._frames.dispatch_node(
                    frame, retry_entry, allowed=allowed, dy=retry_dy, min_y=retry_min_y,
                )
                sent = outcome is not ActionOutcome.DEFERRED if retry_guard else _sent(outcome)
                if sent:
                    last_entry_at = time.monotonic()
                    retries += 1
                    continue
            time.sleep(0.4)
        return None

    def _back_until(self, context: Context, target: str, max_presses: int) -> bool:
        presses = 0
        deadline = time.monotonic() + 3.5 * (max_presses + 1)
        next_back = float("-inf")
        modal = "OCR_GuildActivityModal"
        close = "OCR_GuildActivityClose"
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            activity_open = target == "OCR_GuildMain" and self._frames.visible(frame, modal)
            if self._frames.visible(frame, target) and not activity_open:
                return True
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=target):
                continue
            if target != "HomeFlag" and self._frames.visible(frame, "HomeFlag"):
                raise _NeedReenterHome()
            if presses >= max_presses:
                return False
            if frame.image is None or frame.captured_at < next_back:
                time.sleep(0.25)
                continue
            close_box = _recognition_box(self._frames.recognize(frame, close))
            if activity_open or close_box is not None:
                outcome = self._frames.dispatch_box(
                    frame, close_box, reverify=lambda check: _recognition_box(self._frames.recognize(check, close)),
                ) if close_box is not None else ActionOutcome.DEFERRED
            elif target == "HomeFlag" and self._frames.visible(frame, "OCR_GuildHeader"):
                outcome = _dispatch_point(self._frames, frame, (55, 50), lambda check: (
                    self._frames.visible(check, "OCR_GuildHeader")
                    and not self._frames.visible(check, target) and not self._frames.visible(check, modal)
                ))
            else:
                outcome = self._frames.dispatch_key(
                    frame, "post_click_key", KEY_BACK,
                    reverify=lambda check: not any(self._frames.visible(check, node) for node in (target, modal, "HomeFlag")),
                )
            if not _sent(outcome):
                time.sleep(0.25)
                continue
            presses += 1
            next_back = self._frames.clock() + 0.5
            time.sleep(0.5)
            found = self._wait_visible(context, target, 2.5)
            if found is not None and not (
                target == "OCR_GuildMain" and self._frames.visible(found, "OCR_GuildActivityModal")
            ):
                return True
        return False


# ============================================================
# daily_collect_core — 日常领奖
# ============================================================

def _dismiss_daily_reward(screen, frame) -> bool | None:
    """返回 None 表示未识别到弹窗，False 表示弹窗还在等关闭按钮。"""
    node = "OCR_DailyRewardTap"
    box = _recognition_box(screen.recognize(frame, node))
    if box is not None:
        return _sent(screen.dispatch_box(
            frame, box, reverify=lambda check: _recognition_box(screen.recognize(check, node)),
        ))
    if screen.visible(frame, "OCR_DailyRewardPopup"):
        return _sent(screen.dispatch_node(
            frame, "OCR_DailyDialogConfirm", allowed=lambda check: screen.visible(check, "OCR_DailyRewardPopup"),
        ))
    return None


@AgentServer.custom_action("daily_collect_core")
class DailyCollectCore(CustomAction):
    QUICK_MENU = (1860, 49)
    MAIL_ICON = (1688, 48)
    REPUTATION_ICON_TABS = (
        (85, 165),
        (85, 285),
        (85, 405),
        (85, 520),
        (85, 640),
    )

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        from weak_net import FrameSession

        self._frames = FrameSession(context, _ControllerActionFailed)
        self._net_guard = _NetGuard(min_interval=2.5)
        self._summon_pending = None
        self._summon_exit_ready_at = 0.0
        steps = (
            ("do_free_summon", "免费圣约召唤", self._free_summon, True),
            ("do_reputation", "声望奖励", self._reputation, False),
            ("do_mail", "邮箱领奖", self._mail, False),
            ("do_pet_gift", "宠物礼物", self._pet_gift, False),
        )
        reentries = 0
        max_reentries = 2

        try:
            for option, name, collect, check_summon_back in steps:
                if param.get(option, True) is False:
                    continue

                while not context.tasker.stopping:
                    try:
                        msg, left_home = collect(context)
                        print(f"[DailyCollect] {name}：{msg}")
                        if self._summon_pending is not None:
                            print(self._summon_pending.log())
                            return False
                        if not self._back_to_home(
                            context, back_first=left_home, check_summon_back=check_summon_back,
                        ):
                            print("[DailyCollect] 未能确认返回大厅")
                            return False
                        break
                    except _NeedReenterHome:
                        if self._summon_pending is not None:
                            print(self._summon_pending.log())
                            return False
                        reentries += 1
                        if reentries > max_reentries:
                            print(f"[DailyCollect] 断线重进超过上限({max_reentries})，中止任务")
                            return False
                        print(f"[DailyCollect] 断线重连已回大厅，重新检查{name}({reentries}/{max_reentries})")
        except (_NetRecoveryFailed, _ControllerActionFailed) as exc:
            if self._summon_pending is not None:
                print(self._summon_pending.log())
            print(f"[DailyCollect] 页面恢复或操作失败：{exc}")
            return False
        finally:
            if getattr(self, "_frames", None) is not None:
                self._frames.clear()
            self._frames = None
            self._net_guard = None
            gc.collect()
        return not context.tasker.stopping

    def _wait_for(self, context: Context, node: str, timeout: float, *, click=False):
        recognize = lambda frame, node: _sent(self._frames.dispatch_node(frame, node)) if click else self._frames.visible(frame, node)
        start = time.monotonic()
        deadline = start + timeout
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if recognize(frame, node):
                return frame
            if self._recover_after_miss(frame, start, expected_node=node):
                start = time.monotonic()
                continue
            time.sleep(0.15)
        return None

    def _recover_after_miss(self, frame, since, *, expected_node=None):
        return time.monotonic() - since >= 1.2 and self._frames.recover(
            frame, self._net_guard.check_or_raise, expected_node=expected_node,
        )

    def _free_summon(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None or _dispatch_node(
            self._frames, frame, "OCR_DailySummonEntry",
            lambda fresh: self._frames.visible(fresh, "Find_DailyHome") and not self._summon_blocked(fresh),
        ) is ActionOutcome.DEFERRED:
            return "未找到召唤入口", False

        before = self._select_covenant_tab(context)
        if before is None:
            return "未找到圣约召唤页签", True

        tab = "OCR_DailyCovenantTab"
        start = time.monotonic()
        deadline = start + 4.5
        previous = None
        settled = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.visible(frame, tab):
                if not settled:
                    elapsed = frame.captured_at - start
                    panel = self._summon_panel(frame)
                    changed = cv2.absdiff(before, panel).mean() >= 1.5
                    settled = elapsed >= 0.8 or (
                        elapsed >= 0.35 and changed and previous is not None
                        and cv2.absdiff(previous, panel).mean() < 1
                    )
                    previous = panel if changed else None

                free = self._frames.recognize(frame, "OCR_DailyFreeSingle")
                free_label = free is not None and free.hit
                quota = self._frames.visible(frame, "OCR_DailyFreeQuota")
                if free_label or quota or settled:
                    if self._frames.visible(frame, "OCR_DailySummonCost"):
                        return "出现消耗提示，跳过", True
                    if self._frames.visible(frame, "OCR_DailySingleSummonPrice"):
                        if settled and not (free_label or quota):
                            return "检测到付费单抽，跳过", True
                    elif free_label or quota:
                        box = self._free_summon_box(frame, free, quota)
                        if box is not None:
                            outcome = self._frames.dispatch_box(frame, box, reverify=self._recheck_free_summon)
                            if outcome is ActionOutcome.DEFERRED:
                                return "当前画面无法复核免费单抽，跳过", True
                            self._summon_pending = PendingOperation(
                                kind="免费召唤", target=tuple(box), before="已识别免费单抽",
                                phase="等待召唤结果",
                            )
                            return self._finish_summon(context), True
            else:
                previous = None
            if self._recover_after_miss(frame, start, expected_node=tab):
                start = time.monotonic()
                previous = None
                settled = False
                continue
            time.sleep(0.15)
        return "无法核实单抽费用，跳过", True

    def _summon_blocked(self, frame):
        return any(self._frames.visible(frame, node) for node in (
            "OCR_DailySummonCost", "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
        ))

    def _free_summon_box(self, frame, free, quota):
        free_label = free is not None and free.hit
        if not (free_label or quota):
            return None
        if not free_label or (not quota and free.best_result.text.strip() == "免费"):
            free = self._frames.recognize(frame, "OCR_DailySingleSummonButton")
        return _recognition_box(free)

    def _recheck_free_summon(self, frame):
        if (not self._frames.visible(frame, "OCR_DailyCovenantTab")
                or self._summon_blocked(frame) or any(self._frames.visible(frame, node) for node in (
                    "OCR_DailySingleSummonPrice", "OCR_DailyFreeSummonPrompt",
                    "OCR_DailyDialogConfirm", "OCR_DailySummonResult",
                ))):
            return None
        return self._free_summon_box(
            frame, self._frames.recognize(frame, "OCR_DailyFreeSingle"),
            self._frames.visible(frame, "OCR_DailyFreeQuota"),
        )

    def _free_summon_confirm_allowed(self, frame):
        return (self._frames.visible(frame, "OCR_DailyFreeSummonPrompt")
                and not self._summon_blocked(frame)
                and not self._frames.visible(frame, "OCR_DailySingleSummonPrice")
                and not self._frames.visible(frame, "OCR_DailySummonResult"))

    @staticmethod
    def _summon_panel(frame):
        return cv2.resize(frame.image[120:940, 540:1900], (136, 82), interpolation=cv2.INTER_AREA)

    def _select_covenant_tab(self, context: Context):
        tab = "OCR_DailyCovenantTab"
        miss_since = time.monotonic()
        deadline = miss_since + 5
        next_swipe = miss_since
        swipes = 0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            result = self._frames.recognize(frame, tab)
            if result and result.hit and result.box is not None:
                before = self._summon_panel(frame)
                if context.tasker.stopping:
                    break
                if _sent(self._frames.dispatch_box(
                    frame, result.box, reverify=lambda check: _recognition_box(self._frames.recognize(check, tab)),
                )):
                    return before
                continue
            if self._recover_after_miss(frame, miss_since, expected_node=tab):
                miss_since = time.monotonic()
                continue
            if (swipes < 2 and frame.captured_at >= next_swipe
                    and self._frames.visible(frame, "OCR_DailyOtherSummonTab")):
                if context.tasker.stopping:
                    break
                if not self._frames.swipe(frame, 200, 780, 200, 260, 350):
                    if context.tasker.stopping:
                        break
                    raise _ControllerActionFailed("召唤页签上滑失败")
                swipes += 1
                time.sleep(0.45)
                next_swipe = time.monotonic() + 0.35
                continue
            time.sleep(0.15)
        return None

    def _finish_summon(self, context: Context) -> str:
        miss_since = time.monotonic()
        operation = self._summon_pending
        deadline = miss_since + 20
        confirmed = False
        in_anim = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            awaiting_free = not confirmed and not in_anim
            if awaiting_free and self._frames.visible(frame, "OCR_DailySummonCost"):
                return "出现消耗提示，停止召唤"
            if awaiting_free and self._frames.visible(frame, "OCR_DailyFreeSummonPrompt"):
                self._summon_pending = None
                box = _recognition_box(self._frames.recognize(frame, "OCR_DailyDialogConfirm"))
                if box is not None:
                    def reverify(fresh):
                        if self._free_summon_confirm_allowed(fresh):
                            return _recognition_box(self._frames.recognize(fresh, "OCR_DailyDialogConfirm"))

                    if self._frames.dispatch_box(frame, box, reverify=reverify) is ActionOutcome.DEFERRED:
                        return "当前画面无法复核免费确认，停止召唤"
                    confirmed = True
                    self._summon_pending = operation
                    miss_since = time.monotonic()
                    continue
            elif (_sent(self._frames.dispatch_node(frame, "OCR_DailySummonSkip"))
                    or _sent(self._frames.dispatch_node(frame, "OCR_DailySummonTap"))):
                in_anim = True
                miss_since = time.monotonic()
                continue
            elif self._frames.visible(frame, "OCR_DailySummonResult"):
                if (_sent(self._frames.dispatch_node(frame, "OCR_DailySummonResultConfirm"))
                        or _sent(self._frames.dispatch_node(frame, "OCR_DailyDialogConfirm"))):
                    self._summon_exit_ready_at = time.monotonic() + 0.45
                self._summon_pending = None
                return "已确认召唤结果"
            else:
                back = self._frames.recognize(frame, "OCR_DailySummonBack")
                if (back and back.hit and back.box is not None
                        and not self._frames.visible(frame, "OCR_DailyCovenantTab")
                        and not self._frames.visible(frame, "OCR_DailyDialogConfirm")
                        and not self._frames.visible(frame, "OCR_DailySummonResultConfirm")):
                    def recheck(check):
                        if not any(self._frames.visible(check, node) for node in (
                            "OCR_DailyCovenantTab", "OCR_DailyDialogConfirm", "OCR_DailySummonResultConfirm",
                        )):
                            return _recognition_box(self._frames.recognize(check, "OCR_DailySummonBack"))

                    if _sent(self._frames.dispatch_box(frame, back.box, reverify=recheck)):
                        self._summon_exit_ready_at = time.monotonic() + 0.45
                        self._summon_pending = None
                        return "已确认召唤结果"
                    continue

                if (awaiting_free and self._frames.visible(frame, "OCR_DailySingleSummonPrice")
                        and self._frames.visible(frame, "OCR_DailyCovenantTab")
                        and not self._frames.visible(frame, "OCR_DailyFreeSingle")
                        and not self._frames.visible(frame, "OCR_DailyFreeQuota")):
                    self._summon_pending = None
                    return "免费单抽已用完"
                if self._frames.visible(frame, "Find_DailyHome"):
                    return "已回大厅，未检测到召唤结果"
                if self._recover_after_miss(frame, miss_since):
                    return "召唤后发生网络恢复，结果未确认"
                if awaiting_free and self._frames.visible(frame, "OCR_DailyDialogConfirm"):
                    return "未识别到免费确认，停止召唤"
            time.sleep(0.12)
        return "未确认召唤结果"

    def _reputation(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        entry = self._frames.recognize(frame, "OCR_DailyReputationEntry")
        if not entry or not entry.hit:
            if not _sent(_dispatch_point(self._frames, frame, self.QUICK_MENU, lambda check: (
                self._frames.visible(check, "Find_DailyHome")
                and not self._frames.visible(check, "OCR_DailyReputationEntry")
            ))):
                return "未能复核快捷菜单入口", True
            frame = self._wait_for(context, "OCR_DailyReputationEntry", 3)
            if frame is None:
                return "未找到声望/成就入口", True
            entry = self._frames.recognize(frame, "OCR_DailyReputationEntry")
        if not entry or not entry.hit or entry.box is None:
            return "未找到声望/成就入口", True
        if not _sent(self._frames.dispatch_box(
            frame, entry.box, dy=-45, min_y=20,
            reverify=lambda check: _recognition_box(self._frames.recognize(check, "OCR_DailyReputationEntry")),
        )):
            return "未能复核声望/成就入口", True

        page = "OCR_DailyReputationPage"
        frame = self._wait_for(context, page, 4.5)
        if frame is None:
            return "未确认进入声望/成就页面", True
        claimed = False
        for tab in (*self.REPUTATION_ICON_TABS[1:], None):
            frame, collected = self._claim_reputation_page(context, frame)
            claimed = claimed or collected
            if tab is None or context.tasker.stopping:
                break
            before = self._reputation_panel(frame)
            if not _sent(_dispatch_point(self._frames, frame, tab, lambda check: (
                self._frames.visible(check, page) and not self._frames.visible(check, "OCR_DailyRewardPopup")
            ))):
                return "未能复核成就页签", True
            frame = self._wait_reputation_tab(context, before, page)
            if frame is None:
                raise _NetRecoveryFailed(f"未确认切换成就页签 {tab}")
        return ("已领取可领奖励" if claimed else "未确认有可领取的奖励"), True

    @staticmethod
    def _reputation_panel(frame):
        return cv2.resize(frame.image[115:865, 215:1810], (160, 75), interpolation=cv2.INTER_AREA)

    def _wait_reputation_tab(self, context, before, page):
        miss_since = time.monotonic()
        deadline = miss_since + 3
        previous = None
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if frame.image is not None:
                panel = self._reputation_panel(frame)
                if cv2.absdiff(before, panel).mean() >= 1.5:
                    if (previous is not None and cv2.absdiff(previous, panel).mean() < 1
                            and self._frames.visible(frame, page)):
                        return frame
                    previous = panel
                else:
                    previous = None
            if self._recover_after_miss(frame, miss_since, expected_node=page):
                miss_since = time.monotonic()
                previous = None
                continue
            time.sleep(0.12)
        return None

    def _claim_reputation_page(self, context: Context, frame):
        page = "OCR_DailyReputationPage"
        single = "OCR_DailyReputationClaim"
        bulk = "OCR_DailyReputationClaimAll"
        claimed = False
        for attempt in range(10):
            if context.tasker.stopping:
                break
            # 单项「领取」提供可领奖励的正向证据，灰态「全部领取」仍会被 OCR 命中。
            claim = self._frames.recognize(frame, single)
            if not claim or not claim.hit or claim.box is None:
                break
            if attempt or not _sent(self._frames.dispatch_node(frame, bulk, allowed=lambda check: (
                self._frames.visible(check, page) and self._frames.visible(check, single)
            ))):
                if not _sent(self._frames.dispatch_box(
                    frame, claim.box, reverify=lambda check: _recognition_box(self._frames.recognize(check, single))
                    if self._frames.visible(check, page) else None,
                )):
                    break
            frame = self._finish_rewards(context, page, single)
            if frame is None:
                raise _NetRecoveryFailed("声望领取结果未确认")
            claimed = True
        return frame, claimed

    def _mail(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        if not _sent(_dispatch_point(
            self._frames, frame, self.MAIL_ICON, lambda check: self._frames.visible(check, "Find_DailyHome"),
        )):
            return "未能复核邮箱入口", True
        frame = self._wait_for(context, "OCR_DailyMailReady", 4.5)
        if frame is None:
            return "未确认进入邮箱", True

        if self._frames.visible(frame, "OCR_DailyMailEmpty"):
            return "暂无可领取邮件", True
        count = self._mail_count(frame)
        if count == 0:
            return "暂无可领取邮件", True
        if context.tasker.stopping:
            return "任务已停止", True
        if not _sent(self._frames.dispatch_node(frame, "OCR_DailyMailClaimAll")):
            return "暂无可批量领取邮件", True
        try:
            return self._finish_mail_claim(context, count), True
        except _NeedReenterHome:
            return "已回大厅，邮件领取结果未确认", False

    def _mail_count(self, frame):
        count = self._frames.recognize(frame, "OCR_DailyMailCount")
        if count and count.hit:
            match = re.search(r"(\d+)\s*[/／]", count.best_result.text)
            if match:
                return int(match[1])
        return None

    def _finish_mail_claim(self, context, count) -> str:
        page = "OCR_DailyMailPage"
        miss_since = time.monotonic()
        deadline = miss_since + 4.5
        confirmed = rewarded = False
        quiet_since = None
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_DailyMailClaimPrompt"):
                quiet_since = None
                if not confirmed and _sent(self._frames.dispatch_node(frame, "OCR_DailyMailConfirm")):
                    confirmed = True
                    miss_since = time.monotonic()
                    continue
            else:
                popup = _dismiss_daily_reward(self._frames, frame)
                if popup is not None:
                    quiet_since = None
                    if popup:
                        rewarded = True
                        miss_since = time.monotonic()
                        continue
                elif self._frames.visible(frame, page):
                    if rewarded:
                        return "已领取可领邮件"
                    current = self._mail_count(frame)
                    if (current == 0 or (count is not None and current is not None and current < count)
                            or self._frames.visible(frame, "OCR_DailyMailEmpty")):
                        return "已领取可领邮件"
                    if count is None and current is not None:
                        count = current
                        quiet_since = None
                    if current == count:
                        if quiet_since is None:
                            quiet_since = frame.captured_at
                        elif frame.captured_at - quiet_since >= (1.5 if confirmed else 1.2):
                            return "暂无可批量领取邮件"
                    else:
                        quiet_since = None
                else:
                    quiet_since = None
                    if self._frames.visible(frame, "Find_DailyHome"):
                        raise _NeedReenterHome()
            if self._recover_after_miss(frame, miss_since, expected_node=page):
                miss_since = time.monotonic()
                quiet_since = None
                continue
            time.sleep(0.15)
        if context.tasker.stopping:
            return "任务已停止"
        raise _NetRecoveryFailed("邮件领取结果未确认")

    def _pet_gift(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        menu = "OCR_PetDailyMenuEntry"
        if not _sent(_dispatch_point(self._frames, frame, self.QUICK_MENU, lambda check: (
            self._frames.visible(check, "Find_DailyHome") and not self._frames.visible(check, menu)
        ))):
            return "未能复核快捷菜单入口", True
        frame = self._wait_for(context, menu, 1.8)
        if frame is None:
            return "未确认打开宠物礼物所在的快捷菜单", True
        bubble = "Find_PetDailyMenuGiftBubble"
        if not _sent(self._frames.dispatch_node(frame, bubble)):
            # 等待菜单展开后的第二帧，兼容礼物气泡晚于菜单文字出现。
            time.sleep(0.15)
            frame = self._frames.capture()
            if not self._frames.visible(frame, menu) or not _sent(self._frames.dispatch_node(frame, bubble)):
                return "暂无可领取的大厅宠物礼物", True
        settled = self._finish_rewards(context, menu, bubble, pet=True)
        return ("已确认礼物领取" if settled is not None else "礼物领取未确认"), True

    def _finish_rewards(self, context: Context, page: str, button: str, *, pet=False):
        miss_since = time.monotonic()
        deadline = miss_since + 4.5
        handled = False
        page_seen = False
        pet_clicked = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if pet and self._frames.visible(frame, "OCR_DailyPetGift"):
                if not pet_clicked and _sent(self._frames.dispatch_node(frame, "OCR_DailyPetClaim")):
                    pet_clicked = handled = True
                    miss_since = time.monotonic()
                page_seen = False
                time.sleep(0.15)
                continue
            popup = _dismiss_daily_reward(self._frames, frame)
            if popup is not None:
                page_seen = False
                if popup:
                    handled = True
                    miss_since = time.monotonic()
            elif self._frames.visible(frame, page) and (handled or not self._frames.visible(frame, button)):
                if page_seen:
                    return frame
                page_seen = True
            else:
                page_seen = False
                if self._frames.visible(frame, "Find_DailyHome"):
                    if pet:
                        return frame if handled else None
                    raise _NeedReenterHome()
                if self._recover_after_miss(frame, miss_since, expected_node=page):
                    miss_since = time.monotonic()
                    continue
            time.sleep(0.15)
        return None

    def _back_to_home(
        self, context: Context, *, back_first: bool = True, check_summon_back: bool = False,
    ) -> bool:
        miss_since = time.monotonic()
        next_back = miss_since + (0 if back_first else 1.2)
        if check_summon_back:
            next_back = max(next_back, self._summon_exit_ready_at)
            self._summon_exit_ready_at = 0.0
        deadline = miss_since + 11
        presses = 0

        def at_home(check):
            return (self._frames.visible(check, "Find_DailyHome")
                    and not self._frames.visible(check, "OCR_DailyHomeOverlay")
                    and not self._frames.visible(check, "OCR_PetDailyMenuEntry"))

        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if at_home(frame):
                return True
            if self._recover_after_miss(frame, miss_since):
                miss_since = time.monotonic()
                continue
            if frame.image is not None and frame.captured_at >= next_back and presses < 6:
                summon_back = "OCR_DailySummonBack"
                box = _recognition_box(self._frames.recognize(frame, summon_back)) if check_summon_back else None
                if box is not None:
                    outcome = self._frames.dispatch_box(
                        frame, box, reverify=lambda check: _recognition_box(self._frames.recognize(check, summon_back)),
                    )
                else:
                    outcome = self._frames.dispatch_key(
                        frame, "post_click_key", KEY_BACK,
                        reverify=lambda check: not at_home(check) and not self._frames.visible(check, "OCR_DailyRewardPopup")
                        and not (check_summon_back and self._frames.visible(check, summon_back)),
                    )
                if _sent(outcome):
                    presses += 1
                    next_back = self._frames.clock() + 1.1
            time.sleep(0.25)
        return False
