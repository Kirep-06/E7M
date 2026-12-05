import json
import random
import re
import tempfile
import time
from pathlib import Path

import cv2
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.context import Context

from auto_battle import AutoBattleGuard
from weak_net import Frame, PendingOperation, Session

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
                "CloseAnnouncement", "CloseFriendPoints", "CloseLobbyClickClose",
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
# click_screen_center
# ============================================================

@AgentServer.custom_action("click_screen_center")
class ClickScreenCenter(CustomAction):
    """点击屏幕正中间位置。"""

    DEFAULT_CENTER_X = 960
    DEFAULT_CENTER_Y = 540

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        offset_x = param.get("offset_x", 0)
        offset_y = param.get("offset_y", 0)
        post_delay = param.get("post_delay", 1000)

        tx = self.DEFAULT_CENTER_X + offset_x
        ty = self.DEFAULT_CENTER_Y + offset_y
        print(f"[ClickScreenCenter] 点击 ({tx}, {ty})")

        if context.tasker.stopping:
            return False
        click_job = context.tasker.controller.post_click(tx, ty).wait()
        if not click_job.succeeded:
            return False

        remaining_ms = post_delay
        while remaining_ms > 0:
            if context.tasker.stopping:
                return False
            interval_ms = min(100, remaining_ms)
            time.sleep(interval_ms / 1000.0)
            remaining_ms -= interval_ms
        return not context.tasker.stopping


# ============================================================
# 深渊净化错误终态
# ============================================================

@AgentServer.custom_action("abyss_purify_fail")
class AbyssPurifyFail(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        return False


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
        # 顶栏只接受明确标注为旗帜的数值或唯一的旗帜容量读数。
        node = "Find_NpcSwitch"
        override = {node: {"recognition": {"type": "OCR", "param": {
            "roi": [450, 0, 1370, 95],
            "expected": r"旗帜\s*[:：]?\s*\d+|^\s*\d+\s*[/／]\s*5\s*$",
        }}}}
        result = self.screen.recognize(frame, node, override)
        if result and result.hit:
            readings = result.filtered_results
            if len(readings) == 1:
                match = re.search(r"\d+", readings[0].text)
                if match:
                    return int(match[0])
        return None

    def _send(self, frame, kind, node, box, *, before=None):
        if self.pending is not None:
            raise _ControllerActionFailed("前一项消耗动作仍未决")
        self.pending = PendingOperation(kind, target=node, currency="友情点数" if kind == "购旗" else "旗帜",
                                        quantity=5 if kind == "购旗" else 1,
                                        price=100 if kind == "购旗" else 0,
                                        before=before, phase="发送确认")
        self.screen.click_box(frame, box)
        self.pending.phase = "等待画面核对"

    def _resolve(self, status, evidence):
        if self.pending is not None:
            self.pending.status = status
            self.pending.evidence["结果"] = evidence
            self.pending = None

    def _reenter_npc_arena(self):
        for frame in self._frames(30, 0.25):
            if self._network_popup(frame):
                self._recover(frame)
                continue
            if self._on_list_page(frame) or self._prepare_button(frame)[0]:
                return True
            for node in ("Find_RankClose", "Find_NpcSwitch", "Find_NormalArenaEntry", "Find_ArenaIcon"):
                if node == "Find_ArenaIcon" and not self._visible(frame, "HomeFlag"):
                    continue
                if self.screen.click_node(frame, node):
                    break
            else:
                self._recover(frame)
        return False

    def _wait_list_ready(self):
        ready = 0
        for frame in self._frames(8):
            if self._network_popup(frame):
                ready = 0
                self._recover(frame)
                continue
            if self._visible(frame, "Find_BuyLimitFlag"):
                self.screen.click_node(frame, "Find_BuyCancelBtn")
                return None, "limit"
            if self._visible(frame, "Find_BuyFlagPopup"):
                return None, None
            if self._visible(frame, "Find_SweepResult"):
                self.screen.click_node(frame, "Find_SweepConfirm")
                ready = 0
                continue
            if self._on_list_page(frame):
                ready += 1
                if ready >= 3:
                    return frame, "list"
                continue
            ready = 0
            if self._prepare_button(frame)[0]:
                return frame, "prepare"
            self._recover(frame)
        return None, None

    def _challenge(self, frame):
        if self.screen.context.tasker.stopping:
            return False
        self.screen.click_at(frame, ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y)
        retry_at = time.monotonic() + 0.55
        retried = False
        for frame in self._frames(2.7, 0.12):
            if self._network_popup(frame):
                self._recover(frame)
                return False
            result = self.screen.recognize(frame, "Find_ArenaConfirmReady")
            if result and result.hit and result.box is not None:
                if self._visible(frame, "Find_NpcSwitch"):
                    before = self._flag_count(frame)
                    if self.screen.context.tasker.stopping:
                        return False
                    self._send(frame, "发起挑战", "Find_ArenaConfirmReady", result.box, before=before)
                    return True
            elif not retried and frame.captured_at >= retry_at and self._on_list_page(frame):
                if self.screen.context.tasker.stopping:
                    return False
                self.screen.click_at(frame, ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y)
                retried = True
        return False

    def _handle_buy_popup(self, frame):
        if self._bought:
            self.screen.click_node(frame, "Find_BuyCancelBtn")
            return "stop"
        result = self.screen.recognize(frame, "Find_BuyFlagBtn")
        if not result or not result.hit or result.box is None:
            return "waiting"
        # 由挑战/出战触发的缺旗弹窗已经表明这次出战被拒绝。
        self._send(frame, "购旗", "Find_BuyFlagBtn", result.box, before=0)
        return "sent"

    def _one_fight(self):
        # 每次真正进入战斗或新出现扫荡结算，才认领本场。列表回显不能作为扣旗凭证。
        awaiting = "prepare"
        purchase_ready = 0
        deadline = time.monotonic() + 8.0
        for frame in self._frames(90):
            if time.monotonic() >= deadline:
                break
            if self.pending is not None:
                if self._pending_network(frame):
                    purchase_ready = 0
                    continue
            elif self._network_popup(frame):
                self._recover(frame)
                continue

            kind = self.pending.kind if self.pending is not None else None
            limited = self._visible(frame, "Find_BuyLimitFlag")
            buy_popup = limited or self._visible(frame, "Find_BuyFlagPopup")
            if buy_popup:
                purchase_ready = 0
                if kind == "购旗":
                    continue
                if self.pending is not None and self.pending.evidence.get("断线"):
                    return "failed"
                if kind not in ("发起挑战", "出战") and awaiting != "buy":
                    return "failed"
                self._resolve(OperationStatus.NOT_EXECUTED, "缺旗弹窗")
                awaiting = "buy"
                if limited:
                    self.screen.click_node(frame, "Find_BuyCancelBtn")
                    return "stop"
                outcome = self._handle_buy_popup(frame)
                if outcome == "stop":
                    return outcome
                if outcome == "sent":
                    deadline = time.monotonic() + 12.0
                continue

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
            if self.screen.click_node(frame, "Find_EquipTipConfirm"):
                purchase_ready = 0
                continue

            node, box = self._prepare_button(frame)
            if kind in ("发起挑战", "出战") and self.pending.evidence.get("断线"):
                if (node or self._on_list_page(frame)) and "恢复后旗帜" not in self.pending.evidence:
                    flags = self._flag_count(frame)
                    if flags is not None:
                        self.pending.evidence["恢复后旗帜"] = flags
            if kind == "购旗":
                on_list = self._on_list_page(frame)
                flags = self._flag_count(frame) if node or on_list else None
                if flags is not None:
                    self.pending.evidence["核对旗帜"] = flags
                purchase_ready = purchase_ready + 1 if flags == self.pending.quantity else 0
                if purchase_ready < 3:
                    continue
                self._bought = True
                self._resolve(OperationStatus.CONFIRMED, f"旗帜恢复为 {flags}")
                if not node:
                    return "ready"
                awaiting = "prepare"

            if node and (kind == "发起挑战" or (self.pending is None and awaiting == "prepare")):
                self._resolve(OperationStatus.CONFIRMED, "已进入准备页")
                self._send(frame, "出战", node, box, before=self._flag_count(frame))
                deadline = time.monotonic() + (25.0 if node == "Find_BattleStartBtn" else 20.0)
            elif self.pending is None and awaiting == "prepare":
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

        def find_off_box(_image):
            result = self.screen.recognize(frame, "Find_BattleAutoOff")
            return result.box if result and result.hit else None

        def interval():
            return 0.25 if not guard.confirmed_on and time.monotonic() < opening_deadline else 1.0

        icon_lost = 0
        last_field_at = time.monotonic()
        for frame in self._frames(246, interval):
            on_list = self._on_list_page(frame)
            battle_ending = self._visible(frame, "Find_AutoDoneConfirm") or self._visible(frame, "Find_SweepResult")
            field = not (on_list or battle_ending) and self._visible(frame, "Find_InBattleIcon")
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
                find_off_box=find_off_box, click_box=lambda box: self.screen.click_box(frame, box),
                is_stopping=lambda: self.screen.context.tasker.stopping,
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
        for frame in self._frames(60, 0.2):
            if self._network_popup(frame):
                self._recover(frame)
                continue
            showing_result = self._visible(frame, "Find_SweepResult") or self._visible(frame, "Find_AutoDoneConfirm")
            if not showing_result:
                if self._on_list_page(frame) or (next_confirm > 0 and self._prepare_button(frame)[0]):
                    return True
            now = time.monotonic()
            if now >= next_confirm:
                for node in ("Find_AutoDoneConfirm", "Find_SweepConfirm"):
                    if self.screen.click_node(frame, node):
                        next_confirm = now + 0.8
                        break
            if self.screen.is_current(frame):
                self._recover(frame)
        return False

    def _back_to_home(self):
        next_back = 0.0
        presses = 0
        for frame in self._frames(12, 0.2):
            if self._network_popup(frame):
                self._recover(frame)
                continue
            if self._visible(frame, "HomeFlag"):
                return True
            now = time.monotonic()
            if now < next_back:
                continue
            if self.screen.click_node(frame, "Find_RankClose"):
                next_back = now + 0.8
            elif self._visible(frame, "Find_BuyFlagPopup") or self._visible(frame, "Find_BuyLimitFlag"):
                if self.screen.click_node(frame, "Find_BuyCancelBtn"):
                    next_back = now + 0.8
            elif presses < 6 and (
                self._on_list_page(frame) or self._prepare_button(frame)[0]
                or self._visible(frame, "Find_NormalArenaEntry")
            ):
                self.screen.key(frame, "post_press_key", KEY_BACK)
                presses += 1
                next_back = now + 1.0
        return False


# ============================================================
# secret_shop_core — 秘密商店自动刷书签核心循环
# ============================================================

COVENANT_PRICE = 184_000
MYSTIC_PRICE = 280_000
COVENANT_UNIT = 5
MYSTIC_UNIT = 50
REFRESH_STONE_COST = 3
SHOP_RED_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11))


from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np


class _ShopStop(Exception):
    """界面或交易证据不足，停止本次刷取。"""


class _ShopGoldReserveReached(_ShopStop):
    """可用金币已不足以购买任何目标商品。"""


class _ShopRescan(Exception):
    """界面已被打断，重新验证位置并处理未决交易。"""


_SHOP_KINDS = {
    "covenant": ("Find_ShopCovenant", "圣约书签", COVENANT_PRICE, COVENANT_UNIT),
    "mystic": ("Find_ShopMystic", "神秘奖牌", MYSTIC_PRICE, MYSTIC_UNIT),
}
_SHOP_STAGES = ("上屏扫描", "下滑稳态", "下屏扫描", "购买", "刷新")
_SHOP_TIMING_ITEMS = ("截图", "识别", "等待")
_SHOP_SLOT_COUNT = 6
_SHOP_SHELF_ROI = np.s_[65:1055, 795:1315]
_SHOP_BOX = tuple[int, int, int, int]
_SHOP_SKYSTONE_DEFAULT_ROI = (1070, 26, 382, 48)
_SHOP_GOLD_NUMBER = re.compile(r"(?:0|[1-9][0-9]{0,9}|[1-9][0-9]{0,2}(?:[,，][0-9]{3}){1,3})")
_SHOP_SKYSTONE_NUMBER = re.compile(
    r"(?:0|[1-9][0-9]{0,7}|[1-9][0-9]{0,2}[,，][0-9]{3}|[1-9][0-9]?(?:[,，][0-9]{3}){2})"
)


@dataclass(eq=False)
class _ShopRow:
    x: int
    y: int
    icon: np.ndarray
    border: np.ndarray
    label: np.ndarray
    price: np.ndarray


@dataclass(eq=False)
class _ShopView:
    image: np.ndarray
    refresh: _SHOP_BOX | None
    rows: tuple[_ShopRow, ...] = ()
    slots: tuple[int, ...] = ()
    chrome: np.ndarray | None = None
    obscured: bool = False
    dispatch_checked: bool = False
    gold: int | None = None
    boxes: dict[str, _SHOP_BOX | None] = field(default_factory=dict)
    frame: Frame | None = None


@dataclass(eq=False)
class _ShopTransaction:
    number: int
    kind: str
    origin: _ShopView
    slot: int | None = None
    gold_before: int | None = None
    stones: int | None = None
    before_stone_roi: _SHOP_BOX | None = None
    before_stone_crop: np.ndarray | None = None
    old_shelf: dict[int, _ShopRow] = field(default_factory=dict)
    confirmed: bool = False


@dataclass(eq=False)
class _ShopRun:
    limit: int
    targets: tuple[str, ...]
    dispatch: bool
    offset_x: int
    offset_y: int
    gold_reserve: int = 0
    net: _NetGuard = field(default_factory=lambda: _NetGuard(min_interval=2.5))
    net_misses: int = 0
    net_last_probe: float = float("-inf")
    opening_gold: int | None = None
    last_gold: int | None = None
    refreshes: int = 0
    purchases: dict[str, int] = field(
        default_factory=lambda: {"covenant": 0, "mystic": 0}
    )
    settled: dict[int, str] = field(default_factory=dict)
    top_rows: dict[int, _ShopRow] = field(default_factory=dict)
    chrome: np.ndarray | None = None
    refresh_box: _SHOP_BOX | None = None
    _skystone_wide_roi: _SHOP_BOX | None = None
    _skystone_tight_roi: _SHOP_BOX | None = None
    _skystone_icon_sample: tuple[_SHOP_BOX, np.ndarray] | None = None
    _cached_skystones: int | None = None
    pending: _ShopTransaction | None = None
    sequence: int = 0
    session: Session | None = None

    def clear_skystones(self) -> None:
        self._skystone_wide_roi = None
        self._skystone_tight_roi = None
        self._skystone_icon_sample = None
        self._cached_skystones = None


@dataclass
class _ShopRound:
    opening_count: int
    started: float = field(default_factory=time.monotonic)
    times: dict[str, float] = field(
        default_factory=lambda: dict.fromkeys(_SHOP_STAGES, 0.0)
    )
    details: dict[str, dict[str, float]] = field(
        default_factory=lambda: {
            stage: dict.fromkeys(_SHOP_TIMING_ITEMS, 0.0)
            for stage in ("下滑稳态", "刷新")
        }
    )


def _shop_schedule_state_paths() -> tuple[Path, ...]:
    return (
        Path(__file__).resolve().parent / ".state" / "secret_shop_schedule.json",
        Path(tempfile.gettempdir()) / "m7a_secret_shop_schedule.json",
    )


def _load_shop_next_refresh_at() -> float | None:
    for path in _shop_schedule_state_paths():
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            next_at = float(data.get("next_auto_refresh_at", 0.0))
            if next_at > 0.0:
                return next_at
        except Exception:
            continue
    return None


def _save_shop_next_refresh_at(next_at: float, remaining_seconds: int) -> None:
    payload = json.dumps(
        {
            "next_auto_refresh_at": round(next_at, 3),
            "remaining_seconds": int(remaining_seconds),
            "updated_at": round(time.time(), 3),
        },
        ensure_ascii=False,
    )
    for path in _shop_schedule_state_paths():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(payload, encoding="utf-8")
            return
        except Exception:
            continue


def _parse_shop_refresh_seconds(text: str) -> int | None:
    if not text:
        return None
    hours_match = re.search(r"(\d+)\s*小时", text)
    minutes_match = re.search(r"(\d+)\s*分", text)
    seconds_match = re.search(r"(\d+)\s*秒", text)
    if hours_match or minutes_match or seconds_match:
        hours = int(hours_match.group(1)) if hours_match else 0
        minutes = int(minutes_match.group(1)) if minutes_match else 0
        seconds = int(seconds_match.group(1)) if seconds_match else 0
        if minutes_match and not seconds_match:
            # 游戏倒计时向下取整显示，追加 1 分钟确保下次检查时已完成刷新。
            minutes += 1
        total = hours * 3600 + minutes * 60 + seconds
        if total <= 0 and ("不足" in text or "不到" in text):
            return 60
        return max(1, total) if total > 0 else None
    if "不足" in text or "不到" in text:
        return 60
    return None


@AgentServer.custom_action("secret_shop_core")
class SecretShopCore(CustomAction):
    @staticmethod
    def _session(context: Context, state: _ShopRun) -> Session:
        if state.session is None:
            state.session = Session(context)
        return state.session

    def _click_view(self, context: Context, state: _ShopRun, view: _ShopView, point) -> None:
        try:
            clicked = view.frame is not None and self._session(context, state).click(view.frame, *point)
        except Exception as exc:
            raise _ShopStop("商店点击结果未知，保留现场") from exc
        if not clicked:
            raise _ShopStop("商店画面已失效或点击结果未知，保留现场")

    def _click_view_box(self, context: Context, state: _ShopRun, view: _ShopView, box) -> None:
        x, y, w, h = box
        self._click_view(context, state, view, (x + w // 2, y + h // 2))

    @staticmethod
    def _distance(a, b) -> float:
        if a is None or b is None or a.shape != b.shape or not a.size:
            return float("inf")
        return cv2.norm(a, b, cv2.NORM_L1) / a.size

    @staticmethod
    def _digits(text: str) -> int | None:
        digits = re.sub(r"[^0-9]", "", text)
        return int(digits) if digits else None

    @staticmethod
    def _pause(deadline: float, delay: float) -> None:
        time.sleep(max(0.0, min(delay, deadline - time.monotonic())))

    @staticmethod
    def _box(context: Context, view: _ShopView, node: str) -> _SHOP_BOX | None:
        if node not in view.boxes:
            view.boxes[node] = _find_box(context, node, view.image)
        return view.boxes[node]

    @staticmethod
    def _crop_text(context: Context, node: str, image, rect: _SHOP_BOX) -> str:
        x, y, w, h = rect
        crop = image[y:y + h, x:x + w]
        return _ocr_text(context, node, crop) if crop.size else ""

    @staticmethod
    def _notify(context: Context, text: str) -> None:
        print(f"[SecretShop] {text}")
        if context.tasker.stopping:
            return
        try:
            context.clone().run_task(
                "SecretShopNotify",
                {"SecretShopNotify": {"focus": {"Node.Action.Starting": text}}},
            )
        except Exception as exc:
            print(f"[SecretShop] 日志面板播报失败 {exc}")

    @staticmethod
    @contextmanager
    def _measure(round_log: _ShopRound, stage: str):
        start = time.monotonic()
        buy_before = round_log.times["购买"]
        try:
            yield
        finally:
            elapsed = time.monotonic() - start
            if stage in ("上屏扫描", "下屏扫描"):
                elapsed -= round_log.times["购买"] - buy_before
            round_log.times[stage] += max(0.0, elapsed)

    @staticmethod
    def _timed(timing: dict[str, float] | None, item: str, operation, *args, **kwargs):
        if timing is None:
            return operation(*args, **kwargs)
        started = time.perf_counter()
        try:
            return operation(*args, **kwargs)
        finally:
            timing[item] += time.perf_counter() - started

    @staticmethod
    def _network(context: Context, state: _ShopRun, image, *, force=False) -> None:
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        txn = state.pending
        if txn is not None:
            raise _ShopStop(f"交易 {txn.number} 状态未明，保留现场")
        state.net_misses += 1
        now = time.monotonic()
        if state.net_misses < 3 or now - state.net_last_probe < 2.5:
            return
        state.net_last_probe = now
        try:
            recovered = state.net.check_or_raise(
                context, image, expected_node="Find_ShopRefreshBtn", force=True
            )
        finally:
            SecretShopCore._session(context, state).invalidate()
        if recovered:
            state.clear_skystones()
            raise _ShopRescan("网络原地恢复")

    def _dispatch(
        self, context: Context, state: _ShopRun, view: _ShopView,
        timing: dict[str, float] | None = None,
    ) -> None:
        if view.dispatch_checked:
            return
        view.dispatch_checked = True
        box = self._timed(
            timing, "识别", self._box, context, view, "Find_ShopDispatchRestart"
        )
        if box is None:
            return
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        if not state.dispatch:
            raise _ShopStop("派遣弹窗遮挡货架，自动续派已关闭")

        self._click_view_box(context, state, view, box)
        deadline = time.monotonic() + 3.0
        delay = 0.045
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            image = self._timed(timing, "截图", _screencap, context)
            if image is not None and not self._timed(
                timing, "识别", _check_visible, context, "Find_ShopDispatchRestart", image
            ):
                print("[SecretShop] 派遣弹窗已退场，重新验证货架位置")
                raise _ShopRescan("派遣弹窗退场")
            self._timed(timing, "等待", self._pause, deadline, delay)
            delay = min(0.22, delay * 1.6)
        raise _ShopStop("派遣弹窗未退场")

    def _observe(
        self, context: Context, state: _ShopRun, *, skip_bg_when_obscured: bool = False,
        timing: dict[str, float] | None = None, extract_rows: bool = True,
    ) -> _ShopView | None:
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        frame = self._timed(timing, "截图", self._session(context, state).capture)
        image = frame.image
        if image is None or image.shape[:2] != (1080, 1920):
            return None
        refresh = None
        chrome = None
        obscured = False
        if state.chrome is not None and state.refresh_box is not None:
            x, y, w, h = state.refresh_box
            probe = image[
                y + h // 4:y + 3 * h // 4:4,
                x + w // 4:x + 3 * w // 4:4,
            ]
            if self._distance(state.chrome, probe) <= 9.0:
                refresh = state.refresh_box
                chrome = probe.copy()
            elif skip_bg_when_obscured:
                obscured = True
                chrome = probe.copy()
        if refresh is None and not obscured:
            refresh = self._timed(
                timing, "识别", _find_box, context, "Find_ShopRefreshBtn", image
            )
            if refresh is not None:
                x, y, w, h = refresh
                chrome = image[
                    y + h // 4:y + 3 * h // 4:4,
                    x + w // 4:x + 3 * w // 4:4,
                ].copy()
        view = _ShopView(image, refresh, chrome=chrome, frame=frame)

        obscured = obscured or (
            state.chrome is not None
            and self._distance(state.chrome, view.chrome) > 9.0
        )
        view.obscured = obscured
        if not skip_bg_when_obscured and (
            refresh is None or obscured or state.chrome is None
        ):
            self._dispatch(context, state, view, timing)
            if state.pending is None and (refresh is None or obscured):
                self._close_residual_confirm(context, state, view)
        if extract_rows and refresh is not None and not obscured:
            view.rows = self._timed(timing, "识别", self._rows, context, image)
        return view

    def _close_residual_confirm(
        self, context: Context, state: _ShopRun, view: _ShopView
    ) -> None:
        refresh = self._box(context, view, "Find_ShopRefreshConfirm") is not None
        if refresh:
            visible = _check_visible(context, "OCR_ShopRefreshDetails", view.image)
        else:
            visible = (
                self._box(context, view, "OCR_ShopBuyConfirm") is not None
                and _check_visible(context, "OCR_ShopBuyDetails", view.image)
            )
        if not visible:
            return
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        state.clear_skystones()
        try:
            context.tasker.controller.post_press_key(KEY_BACK).wait()
        finally:
            self._session(context, state).invalidate()
        raise _ShopRescan("已退出残留确认弹窗，重新验证货架和余额")

    def _clear_view(
        self, context: Context, state: _ShopRun, view: _ShopView, *, network=False,
        timing: dict[str, float] | None = None,
    ) -> None:
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        obscured = state.chrome is None or self._distance(
            state.chrome, view.chrome
        ) > 9.0
        if obscured:
            self._dispatch(context, state, view, timing)
        if not view.rows or view.refresh is None:
            self._network(context, state, view.image, force=True)
            raise _ShopStop("无法验证无遮挡货架")
        if obscured and (
            self._timed(
                timing, "识别", self._box, context, view, "Find_ShopRefreshConfirm"
            ) is not None
            or self._timed(
                timing, "识别", self._box, context, view, "OCR_ShopBuyConfirm"
            ) is not None
        ):
            if state.pending is None:
                self._close_residual_confirm(context, state, view)
            raise _ShopStop("货架上存在未绑定的确认弹窗")
        state.net_misses = 0
        if state.chrome is None:
            state.chrome = view.chrome
            state.refresh_box = view.refresh

    @staticmethod
    def _rows(context: Context, image) -> tuple[_ShopRow, ...]:
        """从同列完整图标外框提取等间距槽位，裁边区域不参与覆盖计数。"""
        x0, y0 = 748, 50
        column = image[y0:1065, x0:1030]
        gray = cv2.cvtColor(column, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 35, 105)
        edges = cv2.morphologyEx(
            edges, cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)),
        )
        contours, _ = cv2.findContours(
            edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
        )
        candidates = []
        for contour in contours:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            x, y, w, h = cv2.boundingRect(contour)
            if not (84 <= w <= 168 and 84 <= h <= 168):
                continue
            cx, cy = x0 + x + w // 2, y0 + y + h // 2
            if not (808 <= cx <= 981 and 126 <= cy <= 1005):
                continue
            area = abs(cv2.contourArea(contour))
            if area < 0.44 * w * h:
                continue
            candidates.append((cy, cx, area))

        # 同一个边框的内外轮廓合并，保留面积较大的边界。
        centers = []
        for cy, cx, area in sorted(candidates, key=lambda item: -item[2]):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if all(
                abs(cy - old_y) > 31 or abs(cx - old_x) > 22
                for old_y, old_x, _ in centers
            ):
                centers.append((cy, cx, area))
        centers.sort()
        if len(centers) < 2:
            return ()
        geometry = np.asarray(centers)[:, :2].astype(np.int32)
        ys, xs = geometry.T
        best = None
        best_count = 1
        ambiguous = False
        fitted = set()
        # 由相邻或隔一行的轮廓定出候选网格，偏离网格的轮廓不参与拟合。
        for i, (y, x) in enumerate(geometry):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            for end_y, end_x in geometry[i + 1:]:
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                gap = end_y - y
                if abs(end_x - x) > 22 or not (205 <= gap <= 230 or 410 <= gap <= 460):
                    continue
                pitch = gap if gap <= 230 else gap / 2
                indices = np.rint((ys - y) / pitch).astype(np.int32)
                aligned = (
                    (np.abs(ys - (y + indices * pitch)) <= 8)
                    & (np.abs(xs - (x + end_x) / 2) <= 16)
                )
                slots = indices[aligned]
                if len(slots) < max(2, best_count) or np.unique(slots).size != len(slots):
                    continue
                members = tuple(np.flatnonzero(aligned).tolist())
                if members in fitted:
                    continue
                fitted.add(members)
                sample_x = int(np.median(xs[aligned]))
                pitch, origin = np.polyfit(slots, ys[aligned], 1)
                if not 205 <= round(pitch) <= 230:
                    continue
                first = min(int(slots[0]), int(np.ceil((150 - origin) / pitch)))
                last = max(int(slots[-1]), int(np.floor((1000 - origin) / pitch)))
                grid = np.rint(origin + np.arange(first, last + 1) * pitch).astype(int)
                if len(grid) > 5 or grid[0] < 126 or grid[-1] > 1005:
                    continue
                if len(slots) > best_count:
                    best = sample_x, grid, ys[aligned]
                    best_count = len(slots)
                    ambiguous = False
                elif (
                    abs(sample_x - best[0]) > 12
                    or grid.shape != best[1].shape
                    or np.max(np.abs(grid - best[1])) > 8
                ):
                    ambiguous = True
        if best is None or ambiguous:
            return ()
        sample_x, grid, detected = best
        rows = SecretShopCore._sample_rows(context, image, sample_x, grid)
        supported = []
        for index, row in enumerate(rows):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if np.min(np.abs(detected - row.y)) <= 8 or SecretShopCore._row_has_content(row):
                supported.append(index)
        if len(supported) < 2 or supported != list(range(supported[0], supported[-1] + 1)):
            return ()
        return rows[supported[0]:supported[-1] + 1]

    @staticmethod
    def _sample_rows(context: Context, image, sample_x: int, ys) -> tuple[_ShopRow, ...]:
        rows = []
        for cy in ys:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            # 使用 INTER_AREA 抗混叠降采样，避免 1-2px 轮廓量化误差引发跳点混叠。
            icon = cv2.resize(
                image[cy - 43:cy + 44, sample_x - 42:sample_x + 43],
                (16, 16), interpolation=cv2.INTER_AREA,
            )
            border = cv2.resize(
                image[cy - 56:cy + 57, sample_x - 56:sample_x - 45],
                (4, 18), interpolation=cv2.INTER_AREA,
            )
            label = cv2.resize(
                image[cy - 40:cy + 15, 990:1315],
                (40, 12), interpolation=cv2.INTER_AREA,
            )
            price = cv2.resize(
                image[cy + 13:cy + 70, 1450:1860],
                (48, 12), interpolation=cv2.INTER_AREA,
            )
            rows.append(_ShopRow(sample_x, cy, icon, border, label, price))
        return tuple(rows)

    @staticmethod
    def _row_has_content(row: _ShopRow) -> bool:
        """补齐轮廓缺失的行时复核图标和名称区域的局部纹理。"""
        icon = cv2.cvtColor(row.icon, cv2.COLOR_BGR2GRAY)
        label = cv2.cvtColor(row.label, cv2.COLOR_BGR2GRAY)
        return (
            cv2.norm(icon[:, 1:], icon[:, :-1], cv2.NORM_L1) / (16 * 15) >= 2.0
            and cv2.norm(label[:, 1:], label[:, :-1], cv2.NORM_L1) / (12 * 39) >= 1.3
        )

    def _same_item(self, a: _ShopRow, b: _ShopRow) -> bool:
        return (
            abs(a.x - b.x) <= 19
            and self._distance(a.icon, b.icon) <= 18.0
            and self._distance(a.label, b.label) <= 14.0
        )

    def _steady(self, a: _ShopView | None, b: _ShopView) -> bool:
        if a is None:
            return False
        left = a.image[_SHOP_SHELF_ROI][::2, ::4]
        right = b.image[_SHOP_SHELF_ROI][::2, ::4]
        delta = cv2.absdiff(left, right).reshape(5, -1)
        return bool(np.max(delta.mean(axis=1)) <= 1.5)

    def _steady_rows(self, a: _ShopView | None, b: _ShopView) -> bool:
        if a is None or not a.rows or len(a.rows) != len(b.rows):
            return False
        return all(
            abs(left.y - right.y) <= 2
            and self._distance(left.icon, right.icon) <= 5.5
            and self._distance(left.border, right.border) <= 7.5
            and self._distance(left.label, right.label) <= 5.5
            and self._distance(left.price, right.price) <= 5.0
            for left, right in zip(a.rows, b.rows)
        )

    def _shift(self, context: Context, before: _ShopView, after: _ShopView) -> int | None:
        """用两个不同行的商品指纹提供位移佐证。"""
        matches = []
        for i, left in enumerate(before.rows):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            for j, right in enumerate(after.rows):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                if self._same_item(left, right):
                    matches.append((right.y - left.y, i, j))

        solutions = []
        for dy, i, j in matches:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            for other, k, l in matches:
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                if i < k and j < l and abs(other - dy) <= 9:
                    solutions.append(round((dy + other) / 2))
        if solutions and max(solutions) - min(solutions) <= 9:
            return int(np.median(solutions))
        return None

    @staticmethod
    def _registration_image(view: _ShopView) -> np.ndarray:
        roi = view.image[_SHOP_SHELF_ROI]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        narrow = cv2.resize(gray, (80, gray.shape[0]), interpolation=cv2.INTER_AREA)
        return cv2.Sobel(narrow, cv2.CV_32F, 1, 0, ksize=1)

    def _register(
        self, context: Context, reference: np.ndarray, view: _ShopView,
        row_dy: int | None,
    ) -> tuple[int | None, float, float, bool]:
        """在图标和名称区匹配多条纵向分离的条带，排除重复货架纹理的次峰。"""
        current = self._registration_image(view)
        limit, height = 650, 128
        scores = np.full((7, 2 * limit + 1), -1.0, dtype=np.float32)
        valid = np.zeros_like(scores, dtype=bool)
        for index, y in enumerate(range(32, 801, height)):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            patch = reference[y:y + height]
            if patch.std() < 5.0:
                continue
            start = max(0, y - limit)
            end = min(current.shape[0], y + limit + height)
            corr = cv2.matchTemplate(current[start:end], patch, cv2.TM_CCOEFF_NORMED)
            offset = start - y + limit
            scores[index, offset:offset + corr.size] = corr.ravel()
            valid[index, offset:offset + corr.size] = True

        # 至少两条互不重叠的图像证据；对全部有效重叠条带取均值，避免相邻同款商品拉高假次峰。
        valid_count = valid.sum(axis=0)
        best_two = np.sort(scores, axis=0)[-2:]
        combined = np.where(
            (valid_count >= 2) & (best_two[0] >= 0.72),
            np.where(valid, scores, 0.0).sum(axis=0) / np.maximum(valid_count, 1),
            -1.0,
        )
        peak = int(np.argmax(combined))
        confidence = float(combined[peak])
        if confidence < 0:
            return None, 0.0, 0.0, False
        dy = peak - limit
        runner_up = max(
            float(combined[:max(0, peak - 7)].max(initial=-1.0)),
            float(combined[peak + 8:].max(initial=-1.0)),
        )
        margin = confidence - runner_up
        corroborated = row_dy is not None and abs(row_dy - dy) <= 9
        strong = confidence >= 0.86 and best_two[0, peak] >= 0.79 and margin >= 0.045
        supported = abs(dy) >= 8 and corroborated and confidence >= 0.81 and margin >= 0.025
        stationary = (
            abs(dy) <= 3 and confidence >= 0.985 and best_two[0, peak] >= 0.98
            and self._distance(reference, current) <= 3.0
        )
        conflicting = row_dy is not None and not corroborated
        return dy, confidence, margin, (strong or supported or stationary) and not conflicting

    def _cover_bottom(
        self, context: Context, top: _ShopView, view: _ShopView, dy: int,
    ) -> bool:
        count = len(top.rows)
        if count < 3 or top.slots != tuple(range(count)):
            return False
        pitch = float(np.median(np.diff([row.y for row in top.rows])))
        predicted = np.empty(_SHOP_SLOT_COUNT, dtype=np.float64)
        predicted[:count] = [row.y + dy for row in top.rows]
        if count < _SHOP_SLOT_COUNT:
            predicted[count:] = np.rint(
                top.rows[-1].y + dy
                + np.arange(1, _SHOP_SLOT_COUNT - count + 1) * pitch
            )
        sample_x = top.rows[0].x
        observed = {}
        for row in view.rows:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            slot = int(np.argmin(np.abs(predicted - row.y)))
            if abs(predicted[slot] - row.y) > 14 or abs(sample_x - row.x) > 19:
                return False
            if slot in observed:
                return False
            observed[slot] = row

        # 用已验证的上屏坐标和位移补齐缺轮廓的完整行，裁边行不得计入覆盖。
        full_rows = (predicted >= 150) & (predicted <= 1005)
        full_rows[list(observed)] = True
        slots = tuple(np.flatnonzero(full_rows).tolist())
        if (
            not slots or not 0 < slots[0] < count
            or slots != tuple(range(slots[0], _SHOP_SLOT_COUNT))
        ):
            return False
        rows = []
        for slot in slots:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            row = observed.get(slot)
            if row is None:
                row, = self._sample_rows(context, view.image, sample_x, (int(predicted[slot]),))
                if not self._row_has_content(row):
                    return False
            rows.append(row)
        view.rows = tuple(rows)
        view.slots = slots
        return True

    def _wait_view(
        self,
        context: Context,
        state: _ShopRun,
        *,
        before: _ShopView | None = None,
        direction: int = 0,
        first: _ShopView | None = None,
        timing: dict[str, float] | None = None,
        stage: str = "货架定位",
    ) -> tuple[_ShopView, int, float]:
        started = time.monotonic()
        deadline = started + 3.0
        previous = None
        last = None
        reference = None
        resampling = False
        reason = "未取得相邻的无遮挡稳态帧"
        dy, confidence, margin = None, 0.0, 0.0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            view = first if first is not None else self._observe(
                context, state, timing=timing, extract_rows=False,
            )
            first = None
            last = view
            if view is None or view.refresh is None or view.obscured:
                previous = None
                if view is not None:
                    self._network(context, state, view.image)
            elif self._timed(timing, "识别", self._steady, previous, view):
                view.rows = self._timed(timing, "识别", self._rows, context, view.image)
                if before is None:
                    if view.rows:
                        return view, 0, 0.0
                    reason = "画面已停稳，槽位网格证据不足"
                else:
                    if reference is None:
                        reference = self._timed(
                            timing, "识别", self._registration_image, before
                        )
                    row_dy = self._timed(timing, "识别", self._shift, context, before, view)
                    dy, confidence, margin, verified = self._timed(
                        timing, "识别", self._register, context, reference, view, row_dy
                    )
                    if not verified:
                        reason = "画面已停稳，配准重叠不足、次峰相近或行指纹冲突"
                    elif abs(dy) <= 3:
                        remaining = started + 0.24 - time.monotonic()
                        if direction and remaining > 0 and not resampling:
                            previous = view
                            self._timed(timing, "等待", self._pause, deadline, remaining)
                            continue
                        if not view.rows and before.rows:
                            ys = [row.y + dy for row in before.rows]
                            if ys[0] >= 126 and ys[-1] <= 1005:
                                view.rows = self._timed(
                                    timing, "识别", self._sample_rows, context, view.image,
                                    before.rows[0].x, ys,
                                )
                        if view.rows and (not direction or remaining <= 0):
                            return view, dy, confidence
                        reason = "位移接近零，槽位网格或静止时长不足"
                    elif dy * direction >= 8:
                        return view, dy, confidence
                    else:
                        reason = "配准位移方向不符或落在判定间隙"
                if resampling:
                    break
                resampling = True
                previous = view
                self._timed(timing, "等待", self._pause, deadline, 0.03)
                continue
            else:
                previous = view
            if resampling:
                reason += "，重采样未再次取得稳态帧"
                break
            self._timed(timing, "等待", self._pause, deadline, 0.03)

        if last is not None and (last.refresh is None or last.obscured):
            self._network(context, state, last.image, force=True)
        displacement = "未知" if dy is None else f"{dy:+d}px"
        raise _ShopStop(
            f"{stage}：{reason}（位移 {displacement}，"
            f"置信度 {confidence:.3f}，峰间差 {margin:.3f}）"
        )

    def _swipe(self, context: Context, state: _ShopRun, view: _ShopView, direction: int) -> None:
        start, end = (745, 390) if direction < 0 else (350, 750)
        if view.frame is None or not self._session(context, state).swipe(
            view.frame, 1400, start, 1400, end, 215
        ):
            raise _ShopStop("商店画面已失效或滚动手势未完成")

    def _top(
        self, context: Context, state: _ShopRun, initial: _ShopView | None = None,
        *, assume_top: bool = False, timing: dict[str, float] | None = None,
    ) -> _ShopView:
        if assume_top and initial is not None and len(initial.rows) >= 3:
            self._clear_view(context, state, initial, timing=timing)
            initial.slots = tuple(range(len(initial.rows)))
            return initial
        view, _, _ = self._wait_view(context, state, first=initial, timing=timing, stage="上屏定位")
        still = False
        for _ in range(4):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if view.rows:
                self._clear_view(context, state, view, timing=timing)
            if (
                state.gold_reserve and state.targets
                and state.last_gold is None and state.pending is None
            ):
                self._budget_balance(context, state, view)
                self._check_gold_reserve(state)
            self._swipe(context, state, view, 1)
            view, dy, confidence = self._wait_view(
                context, state, before=view, direction=1, timing=timing, stage="上滑稳态",
            )
            at_rest = abs(dy) <= 3
            # 单次触控未生效也会得到零位移，第二次同向手势复核顶部边界。
            if at_rest and still:
                if len(view.rows) < 3:
                    raise _ShopStop(
                        f"上滑稳态：顶部完整槽位不足（位移 {dy:+d}px，置信度 {confidence:.3f}）"
                    )
                self._clear_view(context, state, view, timing=timing)
                view.slots = tuple(range(len(view.rows)))
                return view
            still = at_rest
        raise _ShopStop(
            f"上滑稳态：四次手势内未确认顶部边界（末次位移 {dy:+d}px，置信度 {confidence:.3f}）"
        )

    def _bottom(
        self, context: Context, state: _ShopRun, top: _ShopView,
        timing: dict[str, float] | None = None,
    ) -> _ShopView:
        self._clear_view(context, state, top, timing=timing)
        current = top
        total_dy = 0
        last_dy = 0
        last_conf = 0.0
        for _ in range(3):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            self._swipe(context, state, current, -1)
            view, step_dy, confidence = self._wait_view(
                context, state, before=current, direction=-1, timing=timing,
                stage="下滑稳态",
            )
            last_dy, last_conf = step_dy, confidence
            if abs(step_dy) > 3:
                total_dy += step_dy
                if self._timed(
                    timing, "识别", self._cover_bottom, context, top, view, total_dy
                ):
                    self._clear_view(context, state, view, timing=timing)
                    return view
            current = view
        if total_dy == 0:
            raise _ShopStop(
                f"下滑稳态：三次手势均已确认未移动（末次位移 {last_dy:+d}px，置信度 {last_conf:.3f}）"
            )
        top_ys = [row.y for row in top.rows]
        view_ys = [row.y for row in current.rows]
        raise _ShopStop(
            f"下滑稳态：累计位移 {total_dy:+d}px 后仍未证明上下屏连续覆盖六个完整槽位"
            f"（末次位移 {last_dy:+d}px，置信度 {last_conf:.3f}，"
            f"上屏y={top_ys}，下屏y={view_ys}）"
        )

    def _targets(self, context: Context, state: _ShopRun, view: _ShopView):
        targets = {}
        strip_x, strip_y = 810, 50
        strip = view.image[strip_y:1065, strip_x:995]
        for kind in state.targets:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            node = _SHOP_KINDS[kind][0]
            result = context.run_recognition(node, strip)
            if result is None:
                raise _ShopStop(f"书签识别节点未执行 {node}")
            if not result.hit:
                continue
            boxes = result.filtered_results
            if not boxes:
                raise _ShopStop(f"书签识别未返回候选明细 {node}")
            for match in boxes:
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                mx, my, w, h = match.box
                if w <= 0 or h <= 0:
                    continue
                x, y = mx + strip_x, my + strip_y
                cx, cy = x + w // 2, y + h // 2
                index = min(range(len(view.rows)), key=lambda i: abs(view.rows[i].y - cy))
                row = view.rows[index]
                if abs(row.y - cy) > 28 or abs(row.x - cx) > 32:
                    if view.rows[0].y - 72 <= cy <= view.rows[-1].y + 72:
                        raise _ShopStop("书签候选无法绑定到完整槽位")
                    # 裁边的相邻行由另一屏的完整槽位覆盖。
                    continue
                slot = view.slots[index]
                previous = targets.get(slot)
                if previous is not None and previous[0] != kind:
                    raise _ShopStop(f"槽位 {slot + 1} 的书签身份冲突")
                if previous is None or match.score > previous[2]:
                    targets[slot] = (kind, (x, y, w, h), match.score)
        return targets

    @staticmethod
    def _sold(context: Context, view: _ShopView, row: _ShopRow) -> bool:
        y0, y1 = row.y - 64, row.y + 72
        return _check_visible(
            context, "OCR_ShopRowStatus", view.image[y0:y1, 1420:1890]
        )

    def _buy_point(
        self, context: Context, state: _ShopRun, view: _ShopView, row: _ShopRow,
        icon: _SHOP_BOX, kind: str,
    ) -> tuple[int, int] | None:
        """在当前行内绑定上方价格 OCR 锚点与下方购买按钮落点（价格在 row.y-44，按钮在 row.y+30）。"""
        x0, y0 = 1420, max(0, row.y - 78)
        y1 = min(view.image.shape[0], row.y + 72)
        crop = view.image[y0:y1, x0:1890]
        result = context.run_recognition("OCR_ShopRowPrice", crop)
        if result is None or not result.hit:
            return None
        ix, iy, iw, ih = icon
        px = ix + iw // 2 + state.offset_x - x0
        expected = _SHOP_KINDS[kind][2]

        for match in result.filtered_results:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if self._digits(match.text) != expected:
                continue
            mx, my, mw, mh = match.box
            if mw <= 0 or mh <= 0:
                continue
            mcx = mx + mw // 2
            abs_mcy = y0 + my + mh // 2
            # 确认价格数字位于该行上方价格区，并返回正下方绿色购买按钮中心。
            if abs(abs_mcy - (row.y - 44)) <= 35 and abs(mcx - px) <= 180:
                btn_y = min(view.image.shape[0] - 10, row.y + 30)
                return x0 + mcx, btn_y
        return None

    @staticmethod
    def _skystone_crop(image, roi: _SHOP_BOX) -> np.ndarray:
        x, y, w, h = roi
        return image[y:y + h, x:x + w]

    def _align_shop_skystones(self, state: _ShopRun, image) -> None:
        if state._skystone_icon_sample is None:
            return
        roi, before = state._skystone_icon_sample
        if self._distance(before, self._skystone_crop(image, roi)) <= 8.0:
            return
        # 顶栏右对齐，单个数字宽度变化就可能带动晶体平移数像素。
        x, y, w, h = roi
        radius = 9
        search = image[y - radius:y + h + radius, x - radius:x + w + radius]
        scores = cv2.matchTemplate(search, before, cv2.TM_SQDIFF_NORMED)
        _, _, (mx, my), _ = cv2.minMaxLoc(scores)
        dx, dy = mx - radius, my - radius
        shifted = (x + dx, y + dy, w, h)
        if self._distance(before, self._skystone_crop(image, shifted)) > 8.0:
            state.clear_skystones()
            return

        state._skystone_icon_sample = (shifted, before)
        if state._skystone_wide_roi != _SHOP_SKYSTONE_DEFAULT_ROI:
            left, top, width, height = state._skystone_wide_roi
            state._skystone_wide_roi = (left + dx, top + dy, width - dx, height)
        if state._skystone_tight_roi is not None:
            left, top, width, height = state._skystone_tight_roi
            right = min(left + dx + width, 1452)
            state._skystone_tight_roi = (left + dx, top + dy, right - left - dx, height)

    def _anchor_shop_skystones(
        self, context: Context, state: _ShopRun, image
    ) -> _SHOP_BOX:
        box = _find_box(context, "Find_ShopSkystoneIcon", image)
        if box is None:
            return _SHOP_SKYSTONE_DEFAULT_ROI
        x, y, w, h = box
        left = x + w
        # 为 8 位数字及两个千分位留空间，限制在顶栏资源带内。
        right = min(left + 190, 1452)
        # 计时图标高出数字行。用其上缘收紧右界，顶部加号在探测区左侧。
        probe_left = left + 24
        right_controls = image[y - 23:y - 7, probe_left:right]
        if right_controls.shape[1] >= 4:
            white = cv2.inRange(right_controls, (215, 215, 215), (255, 255, 255))
            solid = np.count_nonzero(white, axis=0) >= 5
            runs = np.flatnonzero(solid[:-3] & solid[1:-2] & solid[2:-1] & solid[3:])
            if runs.size:
                right = probe_left + int(runs[0]) - 8
        if right - left < 28:
            return _SHOP_SKYSTONE_DEFAULT_ROI
        sample = (x + 5, y + 3, w - 10, h - 8)
        state._skystone_icon_sample = (sample, self._skystone_crop(image, sample).copy())
        return left, y - 13, right - left, h + 13

    def _skystone_ocr(
        self, context: Context, image, roi: _SHOP_BOX, *, only_rec: bool
    ):
        _, _, w, h = roi
        # 只向识别端传余额裁图，识别框坐标相对于裁图。
        result = context.run_recognition(
            "OCR_ShopSkystoneBalance",
            self._skystone_crop(image, roi),
            {"OCR_ShopSkystoneBalance": {
                "recognition": {"param": {"roi": [0, 0, w, h], "only_rec": only_rec}},
            }},
        )
        return result.filtered_results if result is not None and result.hit else ()

    def _read_shop_skystones(
        self, context: Context, state: _ShopRun, image, *,
        before: int | None = None, allow_fast: bool = True,
    ) -> int | None:
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        self._align_shop_skystones(state, image)
        if state._skystone_wide_roi is None:
            state._skystone_wide_roi = self._anchor_shop_skystones(context, state, image)

        tight = state._skystone_tight_roi
        expected = before - REFRESH_STONE_COST if before is not None else None
        # 已知降位时直接找新字框，防止旧紧框截断重新对齐的数字。
        if (
            allow_fast and tight is not None and expected is not None
            and len(str(before)) == len(str(expected))
        ):
            matches = self._skystone_ocr(context, image, tight, only_rec=True)
            if len(matches) == 1:
                text = matches[0].text
                if _SHOP_SKYSTONE_NUMBER.fullmatch(text) and self._digits(text) == expected:
                    return expected

        wide = state._skystone_wide_roi
        detected = self._detect_shop_skystones(context, image, wide)
        if detected is None and wide != _SHOP_SKYSTONE_DEFAULT_ROI:
            # 图标和数字相对位置异常时，用默认宽框重新确认货币归属。
            wide = _SHOP_SKYSTONE_DEFAULT_ROI
            detected = self._detect_shop_skystones(context, image, wide)
        if detected is None:
            return None

        amount, box, fallback_sample = detected
        if expected is not None and amount != expected:
            return None
        if fallback_sample is not None:
            state._skystone_icon_sample = fallback_sample
        state._skystone_wide_roi = wide
        left, top, width, height = wide
        x, y, w, h = box
        # 检测框膨胀可能贴到晶体右缘，紧框收掉加号所在的左上边缘。
        anchored = wide != _SHOP_SKYSTONE_DEFAULT_ROI
        x0, y0 = max(6 if anchored else 0, x - 9), max(5 if anchored else 0, y - 5)
        x1, y1 = min(width, x + w + 9), min(height, y + h + 5)
        state._skystone_tight_roi = (left + x0, top + y0, x1 - x0, y1 - y0)
        return amount

    def _detect_shop_skystones(
        self, context: Context, image, wide: _SHOP_BOX
    ) -> tuple[int, _SHOP_BOX, tuple[_SHOP_BOX, np.ndarray] | None] | None:
        left, top, width, _ = wide
        anchored = wide != _SHOP_SKYSTONE_DEFAULT_ROI
        matches = self._skystone_ocr(context, image, wide, only_rec=False)
        candidate = None
        fallback_sample = None
        for match in matches:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            x, y, w, h = match.box
            if (
                not _SHOP_SKYSTONE_NUMBER.fullmatch(match.text)
                or not (0 <= x and x + w <= width - 3 and w > 0 and h > 0)
            ):
                continue
            if anchored:
                # 天空石数字紧邻晶体。排除宽框远端的数字和徽标。
                if x > 28:
                    continue
            else:
                sample = (left + x - 42, top + 13, 31, 33)
                patch = self._skystone_crop(image, sample)
                hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
                blue = cv2.inRange(hsv, (87, 105, 115), (133, 255, 255))
                if cv2.countNonZero(blue) < 75:
                    continue
                fallback_sample = (sample, patch.copy())
            if candidate is not None:
                return None
            number = int(match.text.replace(",", "").replace("，", ""))
            candidate = number, (x, y, w, h), fallback_sample

        return candidate

    def _read_shop_gold(
        self, context: Context, view: _ShopView, *, dimmed: bool = False
    ) -> int | None:
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        if view.gold is not None:
            return view.gold
        coin = self._box(context, view, "Find_ShopGoldIcon")
        crystal = self._box(context, view, "Find_ShopSkystoneIcon")
        if coin is None or crystal is None:
            return None
        x, y, w, _ = coin
        left, right = x + w, crystal[0] - 8
        width = right - left
        if not 24 <= width <= 260:
            return None
        # 两种货币图标夹出金币数字，兼容余额位数及顶栏活动图标横移。
        crop = view.image[y - 12:y + 34, left:right]
        if dimmed:
            crop = cv2.convertScaleAbs(crop, alpha=1.65)
        result = context.run_recognition("OCR_ShopGoldBalance", crop)
        matches = result.filtered_results if result is not None and result.hit else ()
        if len(matches) != 1:
            return None
        match = matches[0]
        bx, _, bw, bh = match.box
        if (
            not _SHOP_GOLD_NUMBER.fullmatch(match.text)
            or not 0 <= bx <= 28 or not 2 <= width - bx - bw <= 38
            or bw <= 0 or bh < 13 or match.score < 0.9
        ):
            return None
        view.gold = self._digits(match.text)
        return view.gold

    def _budget_balance(self, context: Context, state: _ShopRun, view: _ShopView) -> int:
        balance = self._read_shop_gold(context, view)
        if balance is None:
            raise _ShopStop("金币余额无法核验，已停刷")
        if state.opening_gold is None:
            state.opening_gold = balance
        state.last_gold = balance
        return balance

    @staticmethod
    def _check_gold_reserve(state: _ShopRun) -> None:
        if not state.gold_reserve or not state.targets or state.last_gold is None:
            return
        min_price = min(_SHOP_KINDS[kind][2] for kind in state.targets)
        if state.last_gold - min_price < state.gold_reserve:
            raise _ShopGoldReserveReached(
                f"金币余额 {state.last_gold:,}，保留 {state.gold_reserve:,} 后"
                f"不足以购买任一目标商品（最低 {min_price:,}），已停刷"
            )

    def _gold_shortage(
        self, context: Context, view: _ShopView, cache: dict[int, np.ndarray] | None = None
    ) -> bool:
        regions = ((620, 300, 760, 405), (600, 100, 850, 170))
        for idx, rect in enumerate(regions):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            x, y, w, h = rect
            sample = view.image[y:y + h:6, x:x + w:6]
            if cache is not None:
                prev = cache.get(idx)
                if prev is not None and self._distance(prev, sample) <= 3.0:
                    continue
            if self._crop_text(context, "OCR_ShopGoldShortage", view.image, rect):
                return True
            if cache is not None:
                cache[idx] = sample.copy()
        return False

    def _confirm_box(
        self, context: Context, txn: _ShopTransaction, view: _ShopView
    ) -> _SHOP_BOX | None:
        if txn.kind == "refresh":
            box = self._box(context, view, "Find_ShopRefreshConfirm")
            if box is not None and _check_visible(context, "OCR_ShopRefreshDetails", view.image):
                return box
            return None

        box = self._box(context, view, "OCR_ShopBuyConfirm")
        if box is None:
            return None
        details = context.run_recognition("OCR_ShopBuyDetails", view.image)
        if details is None or not details.hit:
            return None
        _, name, price, _ = _SHOP_KINDS[txn.kind]
        right_name = False
        other_name = False
        amounts = set()
        for match in details.filtered_results:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            text = match.text
            right_name |= name in text
            other_name |= any(
                other != name and other in text
                for _, other, _, _ in _SHOP_KINDS.values()
            )
            for number in re.findall(r"[0-9]{1,3}(?:[,，.\s]?[0-9]{3}){1,3}", text):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                amounts.add(self._digits(number))
        if not other_name and right_name and amounts == {price}:
            return box
        return None

    def _bind_purchase_rows(
        self, context: Context, origin: _ShopView, view: _ShopView,
        changed_slot: int | None,
    ) -> None:
        if (
            view.refresh is None or view.obscured or not origin.rows
            or len(origin.slots) != len(origin.rows)
            or len(view.rows) > len(origin.rows)
            or (changed_slot is not None and changed_slot not in origin.slots)
        ):
            return

        # 按原槽位顺序对齐，缺轮廓的行沿用其余行推算出的整体位移。
        observed = {}
        offsets = []
        previous = -1
        complete = len(view.rows) == len(origin.rows)
        for index, row in enumerate(view.rows):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            slot_index = index if complete else min(
                range(len(origin.rows)), key=lambda i: abs(row.y - origin.rows[i].y),
            )
            offset = row.y - origin.rows[slot_index].y
            if slot_index <= previous or abs(offset) > 27:
                return
            observed[slot_index] = row
            offsets.append(offset)
            previous = slot_index
        dy = float(np.median(offsets)) if offsets else 0.0
        if any(abs(offset) > 6 for offset in offsets) and (
            abs(dy) > 24 or any(abs(offset - dy) > 3 for offset in offsets)
        ):
            return

        ys = [
            observed[i].y if i in observed else old.y + round(dy)
            for i, old in enumerate(origin.rows)
        ]
        missing = [i for i in range(len(ys)) if i not in observed]
        if any(
            not 150 <= y <= 1005
            for i, (slot, y) in enumerate(zip(origin.slots, ys))
            if i not in observed or slot == changed_slot
        ):
            return
        if missing:
            samples = self._sample_rows(
                context, view.image, origin.rows[0].x, [ys[i] for i in missing],
            )
            observed.update(zip(missing, samples))
        rows = tuple(observed[i] for i in range(len(ys)))
        matched = 0
        for slot, old, row in zip(origin.slots, origin.rows, rows):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if slot == changed_slot:
                continue
            if not self._same_item(old, row):
                return
            matched += 1
        if matched >= 2:
            view.rows = rows
            view.slots = origin.slots

    def _purchase_row(
        self, context: Context, txn: _ShopTransaction, view: _ShopView
    ) -> _ShopRow | None:
        if txn.slot not in view.slots:
            return None
        before = dict(zip(txn.origin.slots, txn.origin.rows))
        after = dict(zip(view.slots, view.rows))
        neighbors = (before.keys() & after.keys()) - {txn.slot}
        if len(neighbors) < 2 or not all(
            self._same_item(before[slot], after[slot]) for slot in neighbors
        ):
            return None
        row = after[txn.slot]
        old = before[txn.slot]
        if abs(row.x - old.x) > 22 or self._distance(old.label, row.label) > 23.0:
            return None
        if self._distance(old.price, row.price) < 2.0 or not self._sold(context, view, row):
            return None
        return row

    def _new_shelf(self, context: Context, txn: _ShopTransaction, view: _ShopView) -> bool:
        """用旧货架六槽位排除纯滚动和旧货架回显。"""
        if not view.rows:
            return False

        # 旧货架滚动后仍会显示连续同序的槽位，名称指纹允许轻微的背景渐变。
        for start in range(_SHOP_SLOT_COUNT - len(view.rows) + 1):
            for slot, row in enumerate(view.rows, start):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                old = txn.old_shelf[slot]
                if (
                    self._distance(row.icon, old.icon) >= 22.0
                    or self._distance(row.label, old.label) >= 18.0
                ):
                    break
            else:
                return False
        return True

    def _commit(
        self, context: Context, state: _ShopRun, txn: _ShopTransaction,
        *, balance_after: int | None,
    ) -> None:
        if state.pending is not txn or not txn.confirmed:
            raise _ShopStop("交易提交顺序异常")
        if txn.kind == "refresh":
            state.refreshes += 1
            state.settled.clear()
            state.top_rows.clear()
            state.pending = None
            state._cached_skystones = balance_after
            print(
                f"[SecretShop] 刷新交易 {txn.number} 已入账，"
                f"天空石 {txn.stones:,} → {balance_after:,}"
            )
            return

        if txn.slot is None or txn.slot in state.settled:
            raise _ShopStop("购买槽位重复入账")
        state.purchases[txn.kind] += 1
        state.settled[txn.slot] = txn.kind
        state.pending = None
        _, name, price, unit = _SHOP_KINDS[txn.kind]
        balance_text = ""
        if balance_after is not None:
            state.last_gold = balance_after
            balance_text = f"，金币余额 {txn.gold_before:,} → {balance_after:,}"
        self._notify(
            context,
            f"购入 {name} ×{unit}，金币 {price:,}，槽位 {txn.slot + 1}，"
            f"交易 {txn.number}，已刷 {state.refreshes}/{state.limit}{balance_text}",
        )

    def _receipt(
        self, context: Context, state: _ShopRun, txn: _ShopTransaction,
        view: _ShopView, *, allow_fast_balance: bool = True,
        timing: dict[str, float] | None = None,
    ) -> bool:
        amount = None
        if txn.kind == "refresh":
            if txn.stones is None or not self._timed(
                timing, "识别", self._new_shelf, context, txn, view
            ):
                return False
            amount = self._timed(
                timing, "识别", self._read_shop_skystones, context, state, view.image,
                before=txn.stones, allow_fast=allow_fast_balance,
            )
            if amount != txn.stones - REFRESH_STONE_COST:
                return False
        elif self._purchase_row(context, txn, view) is None:
            return False

        elif txn.gold_before is not None:
            amount = self._read_shop_gold(context, view)
            if amount != txn.gold_before - _SHOP_KINDS[txn.kind][2]:
                return False

        self._clear_view(context, state, view, network=False, timing=timing)
        self._commit(context, state, txn, balance_after=amount)
        return True

    def _uncovered(
        self, context: Context, state: _ShopRun, before: _ShopView, first: _ShopView
    ) -> _ShopView:
        toast = before.image[105:245:7, 1250:1450:7]
        deadline = time.monotonic() + 4.0
        view = first
        previous = first
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if view is not None:
                self._bind_purchase_rows(context, first, view, None)
            if view is not None and view.slots == before.slots:
                patch = view.image[105:245:7, 1250:1450:7]
                if (
                    self._steady_rows(previous, view)
                    and self._distance(toast, patch) <= 4.0
                ):
                    self._clear_view(context, state, view)
                    view.slots = before.slots
                    return view
            elif view is not None and (view.refresh is None or view.obscured):
                self._network(context, state, view.image)
            previous = view
            self._pause(deadline, 0.075)
            view = self._observe(context, state)
        raise _ShopRescan("已入账，购入提示退场后需重新定位")

    def _drive(
        self, context: Context, state: _ShopRun, txn: _ShopTransaction,
        *, confirm_allowed: bool, timing: dict[str, float] | None = None,
    ) -> _ShopView:
        started = time.monotonic()
        deadline = started + (3.2 if confirm_allowed else 7.0)
        previous = None
        last = None
        is_refresh = txn.kind == "refresh"
        next_full_refresh_probe = started
        next_gold_check = 0.0
        unchanged_stone_frames = 0
        gold_cache: dict[int, np.ndarray] = {}
        origin = txn.origin
        panel = origin.image[280:785:9, 680:1360:9]
        toast = origin.image[100:270:8, 610:1450:8]

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            cycle_started = time.monotonic()
            refresh_waiting = is_refresh and txn.confirmed
            waiting_confirm = not txn.confirmed and confirm_allowed
            use_light_probe = refresh_waiting and cycle_started < next_full_refresh_probe
            view = self._observe(
                context, state,
                skip_bg_when_obscured=use_light_probe or waiting_confirm,
                timing=timing, extract_rows=not is_refresh,
            )
            if view is None:
                previous = None
                unchanged_stone_frames = 0
                self._timed(timing, "等待", self._pause, deadline, 0.05)
                continue
            if refresh_waiting and not use_light_probe:
                next_full_refresh_probe = cycle_started + 0.7
            last = view
            now = time.monotonic()
            panel_changed = not refresh_waiting and self._distance(
                panel, view.image[280:785:9, 680:1360:9]
            ) > 7.0
            if not is_refresh and now >= next_gold_check and (
                panel_changed or not view.rows
                or self._distance(toast, view.image[100:270:8, 610:1450:8]) > 5.0
            ):
                next_gold_check = now + 0.35
                if self._gold_shortage(context, view, gold_cache):
                    if not txn.confirmed:
                        state.pending = None
                    raise _ShopStop("金币不足，已停刷")

            if waiting_confirm and panel_changed:
                box = self._timed(timing, "识别", self._confirm_box, context, txn, view)
                if box is not None:
                    if context.tasker.stopping:
                        raise _ShopStop("手动停止")
                    if txn.gold_before is not None:
                        balance = self._read_shop_gold(context, view, dimmed=True)
                        if context.tasker.stopping:
                            raise _ShopStop("手动停止")
                        if balance != txn.gold_before:
                            try:
                                context.tasker.controller.post_press_key(KEY_BACK).wait()
                            finally:
                                self._session(context, state).invalidate()
                            raise _ShopStop("购买确认时金币余额无法复核或已变化，未确认购买")
                    # 发出确认前先保留未决状态，任何后续恢复只走对账。
                    txn.confirmed = True
                    try:
                        self._click_view_box(context, state, view, box)
                    except _ShopStop:
                        print("[SecretShop] 确认动作结果未知，继续检查交易证据")
                    started = time.monotonic()
                    deadline = started + 12.0
                    next_full_refresh_probe = started + 0.7
                    previous = None
                    gold_cache.clear()
                    continue
                self._dispatch(context, state, view, timing)
            elif is_refresh and waiting_confirm and (view.obscured or view.refresh is None):
                self._dispatch(context, state, view, timing)

            clear_refresh = refresh_waiting and view.refresh is not None and not view.obscured
            # 先排除过渡帧；持续动效时沿用槽位指纹判稳。
            if clear_refresh and previous is not None and (
                now - started >= 1.2
                or self._timed(timing, "识别", self._steady, previous, view)
            ):
                if not previous.rows:
                    previous.rows = self._timed(
                        timing, "识别", self._rows, context, previous.image,
                    )
                view.rows = self._timed(timing, "识别", self._rows, context, view.image)
            if txn.confirmed and not is_refresh:
                self._bind_purchase_rows(context, origin, view, txn.slot)
            if txn.confirmed and view.rows:
                steady = self._timed(timing, "识别", self._steady_rows, previous, view)
                if steady and txn.before_stone_roi is not None and self._distance(
                    txn.before_stone_crop,
                    self._skystone_crop(view.image, txn.before_stone_roi),
                ) <= 0.25:
                    unchanged_stone_frames += 1
                    # 连续两帧略过未更新的顶栏，第三帧强制尝试对账。
                    steady = unchanged_stone_frames % 3 == 0
                else:
                    unchanged_stone_frames = 0
                if steady and self._receipt(
                    context, state, txn, view,
                    allow_fast_balance=unchanged_stone_frames == 0,
                    timing=timing,
                ):
                    if txn.kind == "refresh":
                        return view
                    return self._uncovered(context, state, origin, view)
            else:
                unchanged_stone_frames = 0
            previous = view if txn.confirmed and (view.rows or clear_refresh) else None
            if not is_refresh and not view.rows and not panel_changed and now - started >= 0.8:
                self._network(context, state, view.image)
            delay = 0.025 if txn.confirmed else 0.02
            if refresh_waiting:
                # 40ms 周期包含截图与识别耗时，避免在慢截图后再固定等待。
                delay = 0.04 - (time.monotonic() - cycle_started)
            self._timed(timing, "等待", self._pause, deadline, delay)

        if txn.confirmed:
            raise _ShopStop(f"交易 {txn.number} 未能对账，保留现场")
        if not is_refresh and last is not None:
            self._network(context, state, last.image, force=True)
        raise _ShopStop(f"交易 {txn.number} 未取得可绑定的确认弹窗")

    def _start_purchase(
        self, context: Context, state: _ShopRun, view: _ShopView,
        slot: int, kind: str, point: tuple[int, int],
    ) -> _ShopView:
        if context.tasker.stopping:
            raise _ShopStop("手动停止")
        balance = self._read_shop_gold(context, view)
        if balance is None:
            raise _ShopStop("购买前金币余额无法核验，已停刷")
        if balance < _SHOP_KINDS[kind][2]:
            raise _ShopStop("金币不足，已停刷")
        state.sequence += 1
        txn = _ShopTransaction(
            state.sequence, kind, view, slot=slot, gold_before=balance,
        )
        state.pending = txn
        self._click_view(context, state, view, point)
        return self._drive(context, state, txn, confirm_allowed=True)

    def _scan_and_buy(
        self, context: Context, state: _ShopRun, view: _ShopView, round_log: _ShopRound
    ) -> _ShopView:
        if state.gold_reserve and state.targets and state.last_gold is None:
            self._budget_balance(context, state, view)
        while True:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            self._check_gold_reserve(state)
            targets = self._targets(context, state, view)
            selected = None
            for slot, (kind, icon, _) in sorted(targets.items()):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                row = view.rows[view.slots.index(slot)]
                already = state.settled.get(slot)
                if already is not None and already != kind:
                    raise _ShopStop(f"槽位 {slot + 1} 的商品与本轮购入记录冲突")
                sold = self._sold(context, view, row)
                if already is not None:
                    if not sold:
                        raise _ShopStop(f"槽位 {slot + 1} 的已购状态未能复核")
                    continue
                if sold:
                    continue
                if state.gold_reserve:
                    balance = self._budget_balance(context, state, view)
                    self._check_gold_reserve(state)
                    _, name, price, _ = _SHOP_KINDS[kind]
                    if balance - price < state.gold_reserve:
                        print(
                            f"[SecretShop] 槽位 {slot + 1} 跳过 {name}，"
                            f"余额 {balance:,}，价格 {price:,}，保留额 {state.gold_reserve:,}"
                        )
                        continue
                point = self._buy_point(context, state, view, row, icon, kind)
                if point is None:
                    raise _ShopStop(f"槽位 {slot + 1} 未同时确认价格和购买落点")
                selected = (slot, kind, point)
                break
            if selected is None:
                return view
            self._clear_view(context, state, view)
            with self._measure(round_log, "购买"):
                view = self._start_purchase(context, state, view, *selected)

    def _refresh(
        self, context: Context, state: _ShopRun, top: _ShopView, bottom: _ShopView,
        timing: dict[str, float],
    ) -> _ShopView:
        self._check_gold_reserve(state)
        old_shelf = dict(zip(top.slots, top.rows))
        old_shelf.update(zip(bottom.slots, bottom.rows))
        if old_shelf.keys() != set(range(_SHOP_SLOT_COUNT)):
            raise _ShopStop("本轮货架覆盖不完整")
        self._clear_view(context, state, bottom, timing=timing)
        if state._cached_skystones is not None:
            self._timed(timing, "识别", self._align_shop_skystones, state, bottom.image)
        if state._cached_skystones is None:
            state._cached_skystones = self._timed(
                timing, "识别", self._read_shop_skystones, context, state, bottom.image
            )
        amount = state._cached_skystones
        if amount is None or amount < REFRESH_STONE_COST:
            raise _ShopStop("天空石余额不可读或不足 3")
        if context.tasker.stopping:
            raise _ShopStop("手动停止")

        before_stone_roi = state._skystone_tight_roi
        before_stone_crop = (
            self._skystone_crop(bottom.image, before_stone_roi).copy()
            if before_stone_roi is not None else None
        )
        state.sequence += 1
        txn = _ShopTransaction(
            state.sequence, "refresh", bottom, stones=amount, old_shelf=old_shelf,
            before_stone_roi=before_stone_roi, before_stone_crop=before_stone_crop,
        )
        state.pending = txn
        self._click_view_box(context, state, bottom, bottom.refresh)
        return self._drive(context, state, txn, confirm_allowed=True, timing=timing)

    def _reconcile(
        self, context: Context, state: _ShopRun, txn: _ShopTransaction,
        round_log: _ShopRound,
    ) -> _ShopView | None:
        print(f"[SecretShop] 对账交易 {txn.number}")
        timing = round_log.details["刷新"]
        if txn.kind == "refresh" and txn.confirmed:
            with self._measure(round_log, "刷新"):
                return self._drive(context, state, txn, confirm_allowed=False, timing=timing)

        stage = "刷新" if txn.kind == "refresh" else "购买"
        with self._measure(round_log, stage):
            top = self._top(context, state, timing=timing if txn.kind == "refresh" else None)
            if txn.kind == "refresh":
                amount = self._timed(
                    timing, "识别", self._read_shop_skystones, context, state, top.image
                )
                if amount != txn.stones or not all(
                    self._timed(timing, "识别", self._same_item, txn.old_shelf[slot], row)
                    for slot, row in zip(top.slots, top.rows)
                ):
                    raise _ShopStop(f"未确认的刷新交易 {txn.number} 账面发生变化")
                state.pending = None
                return None

            view = top
            if txn.slot not in top.slots or txn.origin.slots[0] != 0:
                view = self._bottom(context, state, top)
            if txn.slot not in view.slots:
                raise _ShopStop(f"购买交易 {txn.number} 的原槽位不可见")
            if txn.confirmed:
                if not self._receipt(context, state, txn, view):
                    raise _ShopStop(f"购买交易 {txn.number} 未能核验原槽位已购")
                return None

            item = self._targets(context, state, view).get(txn.slot)
            row = view.rows[view.slots.index(txn.slot)]
            before = dict(zip(txn.origin.slots, txn.origin.rows))
            if (
                item is None or item[0] != txn.kind
                or not self._same_item(before[txn.slot], row)
                or self._sold(context, view, row)
                or self._buy_point(context, state, view, row, item[1], txn.kind) is None
            ):
                raise _ShopStop(f"未确认的购买交易 {txn.number} 无法核验原槽位")
            state.pending = None
            return None

    @staticmethod
    def _red_boxes(context: Context, image) -> list[_SHOP_BOX]:
        x0, y0 = 780, 60
        hsv = cv2.cvtColor(image[y0:1060, x0:1000], cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (0, 130, 110), (10, 255, 255))
        cv2.bitwise_or(
            mask, cv2.inRange(hsv, (170, 130, 110), (179, 255, 255)), dst=mask
        )
        if cv2.countNonZero(mask) < 220:
            return []
        closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, SHOP_RED_CLOSE_KERNEL)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for contour in contours:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            x, y, w, h = cv2.boundingRect(contour)
            if not (65 <= w <= 190 and 65 <= h <= 190):
                continue
            patch = mask[y:y + h, x:x + w]
            count = cv2.countNonZero(patch)
            if count < 220 or not 0.04 <= count / (w * h) <= 0.60:
                continue
            band = max(8, min(14, w // 6, h // 6))
            edges = (patch[:band], patch[-band:], patch[:, :band], patch[:, -band:])
            if sum(cv2.countNonZero(edge) / edge.size >= 0.22 for edge in edges) >= 2:
                boxes.append((x + x0, y + y0, w, h))
        return boxes

    def _red_check(self, context: Context, view: _ShopView) -> tuple[str, bool]:
        uncertain = False
        for x, y, w, h in self._red_boxes(context, view.image):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            cy = y + h // 2
            index = min(range(len(view.rows)), key=lambda i: abs(view.rows[i].y - cy))
            row = view.rows[index]
            if abs(row.y - cy) > 30 or self._sold(context, view, row):
                continue
            label = self._crop_text(
                context, "OCR_ShopEquipLevel", view.image,
                (x - 8, y - 8, max(64, w // 2 + 16), max(54, h // 2 + 12)),
            )
            if self._digits(label) == 85:
                return f"槽位 {view.slots[index] + 1} 的传说装备等级 85", False

            area = (1420, max(0, row.y - 78), 470, 150)
            if self._crop_text(context, "OCR_ShopEquipRedPrice", view.image, area):
                return f"槽位 {view.slots[index] + 1} 的传说装备价格 1,400,000", False
            if not label and not self._crop_text(
                context, "OCR_ShopRowPrice", view.image, area
            ):
                uncertain = True
        return "", uncertain

    def _red(self, context: Context, state: _ShopRun, view: _ShopView) -> str:
        hit, uncertain = self._red_check(context, view)
        if hit or not uncertain:
            return hit
        retry, _, _ = self._wait_view(context, state, before=view, stage="红装复检")
        if len(view.rows) != len(retry.rows) or any(
            abs(old.y - new.y) > 3 for old, new in zip(view.rows, retry.rows)
        ):
            raise _ShopRescan("红装复检时货架移动")
        retry.slots = view.slots
        self._clear_view(context, state, retry)
        hit, uncertain = self._red_check(context, retry)
        if uncertain:
            raise _ShopStop("疑似红装的等级与价格无法复核，已停刷")
        return hit

    def _reenter(self, context: Context, state: _ShopRun) -> _ShopView:
        state.chrome = None
        state.refresh_box = None
        clicked = False
        deadline = time.monotonic() + 16.0
        delay = 0.055
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            view = self._observe(context, state)
            if view is not None:
                if view.rows:
                    self._clear_view(context, state, view)
                    return view
                if not clicked:
                    box = _find_box(context, "OCR_ShopHomeEntry", view.image)
                    if box is not None:
                        x, y, w, h = box
                        self._click_view(context, state, view, (x + w // 2, max(20, y + h // 2 - 35)))
                        clicked = True
                        continue
                self._network(context, state, view.image)
            self._pause(deadline, delay)
            delay = min(0.35, delay * 1.5)
        raise _ShopStop("重连后无法重新进入秘密商店")

    @staticmethod
    def _record_next_refresh(
        context: Context, view: _ShopView | None, refreshes: int
    ) -> int | None:
        if view is not None and view.image is not None:
            text = _ocr_text(context, "OCR_ShopNextRefreshTime", view.image)
            remaining = _parse_shop_refresh_seconds(text)
            if remaining is not None:
                _save_shop_next_refresh_at(time.time() + remaining, remaining)
                return remaining
        if refreshes > 0:
            _save_shop_next_refresh_at(time.time() + 3600, 3600)
            return 3600
        return None

    @staticmethod
    def _home(context: Context) -> None:
        image = _screencap(context)
        for _ in range(4):
            if context.tasker.stopping:
                return
            if image is None:
                return
            if _check_visible(context, "HomeFlag", image) or _check_visible(
                context, "OCR_ShopHomeEntry", image
            ):
                return
            context.tasker.controller.post_press_key(KEY_BACK).wait()
            deadline = time.monotonic() + 1.5
            delay = 0.055
            while time.monotonic() < deadline:
                if context.tasker.stopping:
                    return
                image = _screencap(context)
                if image is not None and (
                    _check_visible(context, "HomeFlag", image)
                    or _check_visible(context, "OCR_ShopHomeEntry", image)
                ):
                    return
                self_delay = min(delay, max(0.0, deadline - time.monotonic()))
                time.sleep(self_delay)
                delay = min(0.3, delay * 1.6)
        print("[SecretShop] 未识别到主页标记")

    @staticmethod
    def _round_log(
        round_log: _ShopRound, totals: dict[str, float], status: str
    ) -> float:
        elapsed = time.monotonic() - round_log.started
        entries = []
        for stage, seconds in round_log.times.items():
            totals[stage] += seconds
            entries.append(f"{stage} {seconds:.2f}s")
        print(
            f"[SecretShop] 第 {round_log.opening_count + 1} 轮 {status} "
            f"{' / '.join(entries)} / 合计 {elapsed:.2f}s"
        )
        # 等待只计轮询休眠，手势、点击和网络恢复仍反映在阶段总耗时里。
        scroll = round_log.details["下滑稳态"]
        refresh = round_log.details["刷新"]
        scroll_detail = " ".join(
            f"{item} {seconds * 1000:.1f}ms" for item, seconds in scroll.items()
        )
        refresh_detail = " ".join(
            f"{item} {seconds * 1000:.1f}ms" for item, seconds in refresh.items()
        )
        print(
            f"[SecretShop] 第 {round_log.opening_count + 1} 轮分项 "
            f"下滑稳态[{scroll_detail}] / 刷新对账[{refresh_detail}]"
        )
        return elapsed

    @staticmethod
    def _parse_bool(value, default: bool = True) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ("true", "1", "yes", "y", "on"):
                return True
            if normalized in ("false", "0", "no", "n", "off"):
                return False
        return default

    @staticmethod
    def _option(context: Context, param: dict, node: str, key: str, default):
        if key in param:
            return param[key]
        node_data = context.get_node_data(node)
        attach = node_data.get("attach") if isinstance(node_data, dict) else None
        return attach.get(key, default) if isinstance(attach, dict) else default

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        limit = max(0, int(param.get("max_refresh", 100)))
        interval = 1 if limit <= 10 else max(1, int(param.get("progress_interval", 5)))
        mystic_only = self._parse_bool(self._option(
            context, param, "SecretShopPurchaseModeConfig", "mystic_only", False
        ), False)
        targets = ("mystic",) if mystic_only else tuple(
            kind for kind in _SHOP_KINDS if self._parse_bool(param.get(f"buy_{kind}", True))
        )
        reserve_raw = self._option(
            context, param, "SecretShopGoldReserveConfig", "min_gold_reserve", 0
        )
        if not re.fullmatch(r"[0-9]{1,12}", str(reserve_raw)):
            self._notify(context, "金币保留额设置无效，秘密商店已停止")
            return False
        state = _ShopRun(
            limit, targets,
            bool(param.get("auto_restart_dispatch", True)),
            int(param.get("buy_offset_x", 800)),
            int(param.get("buy_offset_y", 40)),
            gold_reserve=int(reserve_raw),
        )
        red_enabled = self._parse_bool(self._option(
            context, param, "SecretShopRedEquipConfig", "stop_on_85_red_equip", True
        ))
        back_home = bool(param.get("back_to_home", True))
        round_log = _ShopRound(0)
        totals = dict.fromkeys(_SHOP_STAGES, 0.0)
        round_count = 0
        round_seconds = 0.0
        reentries = 0
        interruptions = 0
        reenter = False
        initial = None
        initial_is_top = False
        last_shop_view: _ShopView | None = None
        found_red = ""
        status = "手动停止"
        success = False
        network_failed = False

        started = time.monotonic()
        target_text = "、".join(_SHOP_KINDS[kind][1] for kind in state.targets) or "无"
        reserve_text = f"，金币保留额 {state.gold_reserve:,}" if state.gold_reserve else ""
        self._notify(
            context, f"秘密商店开始，目标刷新 {limit} 次，购买 {target_text}{reserve_text}"
        )
        try:
            while True:
                if context.tasker.stopping:
                    break
                try:
                    if reenter:
                        initial = self._reenter(context, state)
                        initial_is_top = False
                        reenter = False
                    if state.pending is not None:
                        initial = self._reconcile(context, state, state.pending, round_log)
                        initial_is_top = initial is not None

                    if state.refreshes > round_log.opening_count:
                        round_seconds += self._round_log(round_log, totals, "已刷新")
                        round_count += 1
                        round_log = _ShopRound(state.refreshes)
                        interruptions = 0
                        if state.refreshes % interval == 0 or state.refreshes == limit:
                            self._notify(
                                context,
                                f"进度 {state.refreshes}/{limit}，"
                                f"圣约 {state.purchases['covenant']} 次，"
                                f"神秘 {state.purchases['mystic']} 次",
                            )

                    with self._measure(round_log, "上屏扫描"):
                        top = self._top(context, state, initial, assume_top=initial_is_top)
                        last_shop_view = top
                        initial = None
                        initial_is_top = False
                        if state.top_rows and (
                            state.top_rows.keys() != set(top.slots)
                            or not all(
                                slot in state.settled or self._same_item(state.top_rows[slot], row)
                                for slot, row in zip(top.slots, top.rows)
                            )
                        ):
                            raise _ShopStop("重扫的顶部货架与本轮基准不一致")
                        state.top_rows = dict(zip(top.slots, top.rows))
                        top = self._scan_and_buy(context, state, top, round_log)
                        top_red = self._red(context, state, top) if red_enabled else ""

                    with self._measure(round_log, "下滑稳态"):
                        bottom = self._bottom(context, state, top, round_log.details["下滑稳态"])
                        last_shop_view = bottom
                    with self._measure(round_log, "下屏扫描"):
                        bottom = self._scan_and_buy(context, state, bottom, round_log)
                        found_red = self._red(context, state, bottom) if red_enabled else ""

                    if found_red or top_red:
                        found_red = found_red or top_red
                        status = f"{found_red}，已停刷并留在商店"
                        success = True
                        if top_red and found_red == top_red:
                            try:
                                self._top(context, state, bottom)
                            except (_ShopStop, _ShopRescan, _NeedReenterHome, _NetRecoveryFailed):
                                print("[SecretShop] 红装已确认，未能定位回上屏")
                        break
                    if state.refreshes >= limit:
                        status = "已完成全部刷新和末轮货架扫描"
                        success = True
                        break

                    with self._measure(round_log, "刷新"):
                        initial = self._refresh(context, state, top, bottom, round_log.details["刷新"])
                        initial_is_top = True

                except _NeedReenterHome:
                    if state.pending is not None:
                        raise _ShopStop("交易未决，停止重进并保留现场")
                    state.clear_skystones()
                    state.last_gold = None
                    reentries += 1
                    if reentries > 3:
                        raise _ShopStop("断线重进超过三次")
                    print(f"[SecretShop] 断线重进 {reentries}/3，保留交易和计数")
                    initial = None
                    initial_is_top = False
                    reenter = True
                except _ShopRescan as exc:
                    if state.pending is not None:
                        raise _ShopStop("交易未决，停止重扫并保留现场") from exc
                    interruptions += 1
                    if interruptions > 5:
                        raise _ShopStop("本轮位置恢复或对账超过上限") from exc
                    print(f"[SecretShop] {exc}")
                    initial = None
                    initial_is_top = False

        except _ShopGoldReserveReached as exc:
            status = str(exc)
            success = True
        except _ShopStop as exc:
            status = str(exc)
        except _NetRecoveryFailed:
            status = "网络恢复失败"
            network_failed = True
        except Exception as exc:
            status = f"执行异常：{type(exc).__name__} {exc}"
            raise
        finally:
            if context.tasker.stopping:
                status = "手动停止"
            round_seconds += self._round_log(round_log, totals, status)
            round_count += 1
            print(
                "[SecretShop] 阶段汇总 "
                + " / ".join(f"{stage} {seconds:.2f}s" for stage, seconds in totals.items())
                + f" / 平均单轮 {round_seconds / round_count:.2f}s（含末轮扫描）"
            )
            covenant = state.purchases["covenant"]
            mystic = state.purchases["mystic"]
            gold = covenant * COVENANT_PRICE + mystic * MYSTIC_PRICE
            pending = state.pending
            pending_text = ""
            if pending is not None:
                success = False
                is_refresh = pending.kind == "refresh"
                _, name, price, unit = _SHOP_KINDS.get(pending.kind, (None, "刷新", REFRESH_STONE_COST, 1))
                print(PendingOperation(pending.kind, pending.slot, "天空石" if is_refresh else "金币", unit, price, pending.stones if is_refresh else pending.gold_before, "已发确认" if pending.confirmed else "入口已发", {"交易": pending.number}).log())
                phase = "已发确认，待核实" if pending.confirmed else "未发确认"
                if pending.kind == "refresh":
                    item = f"刷新 {REFRESH_STONE_COST} 天空石"
                else:
                    _, name, price, _ = _SHOP_KINDS[pending.kind]
                    item = f"槽位 {pending.slot + 1} {name} {price:,} 金币"
                pending_text = f" | 未入账：交易 {pending.number} {item}（{phase}）"
            gold_text = ""
            if state.gold_reserve:
                opening = f"{state.opening_gold:,}" if state.opening_gold is not None else "未核实"
                last = f"{state.last_gold:,}" if state.last_gold is not None else "未核实"
                gold_text = f" | 保留 {state.gold_reserve:,}，开局金币 {opening}，最近核验 {last}"
            self._notify(
                context,
                f"{status} | 用时 {time.monotonic() - started:.2f}s | "
                f"已核实刷新 {state.refreshes}/{limit} 次 × {REFRESH_STONE_COST}，"
                f"耗石 {state.refreshes * REFRESH_STONE_COST} | "
                f"圣约 {covenant} 笔 / {covenant * COVENANT_UNIT} 个，"
                f"神秘 {mystic} 笔 / {mystic * MYSTIC_UNIT} 个 | "
                f"已入账金币 {covenant * COVENANT_PRICE:,} + "
                f"{mystic * MYSTIC_PRICE:,} = {gold:,}{gold_text}{pending_text}",
            )

        if not network_failed and state.pending is None and not context.tasker.stopping:
            recorded = self._record_next_refresh(context, last_shop_view, state.refreshes)
            if recorded is not None:
                remain_min = max(1, (recorded + 59) // 60)
                print(f"[SecretShop] 已记录下次自动刷新时间（约 {remain_min} 分钟后）")

        if (
            back_home and not found_red and not network_failed
            and state.pending is None and not context.tasker.stopping
        ):
            self._home(context)
        return (success or context.tasker.stopping) and state.pending is None


@AgentServer.custom_action("secret_shop_scheduled_check")
class SecretShopScheduledCheck(CustomAction):
    """按本地记录判断是否需要进入秘密商店扫描当前免费货架。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        if context.tasker.stopping:
            return False
        param = _parse_param(argv.custom_action_param)
        force_verify = SecretShopCore._parse_bool(
            SecretShopCore._option(
                context, param, "SecretShopScheduleConfig", "force_verify_next_time", False
            ),
            False,
        )
        now = time.time()
        next_at = None if force_verify else _load_shop_next_refresh_at()
        if next_at is not None and now < next_at:
            remain_min = max(1, int((next_at - now + 59) // 60))
            SecretShopCore._notify(
                context, f"距离秘密商店下次自动刷新约 {remain_min} 分钟，本次跳过"
            )
            return True

        reason = "已开启手动核验下次时间" if force_verify else "已到自动刷新时间或尚无记录"
        SecretShopCore._notify(context, f"{reason}，进入秘密商店检查当前货架")
        detail = context.run_task(
            "SecretShop",
            {
                "SecretShopRun": {
                    "action": {
                        "type": "Custom",
                        "param": {
                            "custom_action": "secret_shop_core",
                            "custom_action_param": {
                                "max_refresh": 0,
                                "buy_covenant": True,
                                "buy_mystic": True,
                                "progress_interval": 5,
                                "auto_restart_dispatch": True,
                                "back_to_home": True,
                            },
                        },
                    }
                }
            },
        )
        if context.tasker.stopping:
            return False
        status = getattr(detail, "status", None)
        if status is not None and hasattr(status, "succeeded"):
            return bool(status.succeeded)
        return detail is not None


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
                    if not self._enter_sanctuary(context):
                        print("[Sanctuary] 未能从大厅进入圣域或识别圣域主界面")
                        return False

                    if param.get("do_forest", True):
                        if not self._open_building(
                            context, "OCR_SanctuaryForestEntry", "OCR_SanctuaryForestPage"
                        ) or not self._collect(context):
                            print("[Sanctuary] 精灵之森未能进入或完成收取")
                            return False

                    target = "HomeFlag" if param.get("back_to_home", True) else "OCR_SanctuaryMain"
                    if not self._return_to(context, target):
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

    def _enter_sanctuary(self, context: Context) -> bool:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            if self._on_home(frame):
                if self._frames.click_node(frame, "OCR_SanctuaryLobbyEntry"):
                    time.sleep(0.4)
                    continue
            elif self._frames.visible(frame, "OCR_SanctuaryMain"):
                return True
            else:
                if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_SanctuaryMain"):
                    continue
            time.sleep(0.2)
        return False

    def _open_building(self, context: Context, entry: str, page: str) -> bool:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            if self._frames.visible(frame, page):
                return True
            if self._frames.visible(frame, "OCR_SanctuaryMain") and self._frames.click_node(frame, entry):
                time.sleep(0.4)
            else:
                if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=page):
                    continue
                time.sleep(0.2)
        return False

    def _collect(self, context: Context) -> bool:
        page = "OCR_SanctuaryForestPage"
        deadline = time.monotonic() + 20
        idle_since = None
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_SanctuaryRewardPopup"):
                idle_since = None
                if self._frames.click_node(frame, "OCR_SanctuaryRewardClose"):
                    time.sleep(0.4)
                elif not self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=page):
                    time.sleep(0.2)
                continue

            if not self._frames.visible(frame, page):
                idle_since = None
                if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=page):
                    continue
                time.sleep(0.2)
                continue

            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=page):
                idle_since = None
                continue
            if context.tasker.stopping:
                return False
            result = self._frames.recognize(frame, "OCR_SanctuaryForestHarvest")
            if result is not None and result.hit:
                candidates = result.filtered_results or (result.best_result,)
                match = min(
                    (item for item in candidates if item is not None and item.box),
                    key=lambda item: re.match(r"^(?:[一1]?[键鍵]|全部)", item.text) is None,
                    default=None,
                )
                if match is not None:
                    self._frames.click_box(frame, match.box)
                    idle_since = None
                    time.sleep(0.4)
                    continue
            now = time.monotonic()
            if idle_since is None:
                idle_since = now
            elif now - idle_since >= 1.2:
                return True
            time.sleep(0.2)
        return False

    def _return_to(self, context: Context, target: str) -> bool:
        deadline = time.monotonic() + 20
        exit_pages = ("OCR_SanctuaryForestPage",)
        if target == "HomeFlag":
            exit_pages += ("OCR_SanctuaryMain",)
        last_back_page = None
        next_back = 0.0
        back_count = 0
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
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=target):
                continue
            page = next((page for page in exit_pages if self._frames.visible(frame, page)), None)
            if page is not None and (page != last_back_page or time.monotonic() >= next_back):
                if back_count >= 4:
                    break
                self._frames.key(frame, "post_press_key", KEY_BACK)
                back_count += 1
                last_back_page = page
                next_back = time.monotonic() + 2.5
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

                    self._check_in(context)

                    for enabled, name, step in (
                        (param.get("do_aid", True), "援助", lambda: self._aid(context, param.get("do_request_aid", False))),
                        (param.get("do_weekly_task", True), "每周任务", lambda: self._weekly(context)),
                    ):
                        if context.tasker.stopping:
                            return False
                        if enabled:
                            if name == "每周任务":
                                frame = self._frames.capture()
                                if self._frames.visible(frame, "OCR_GuildAidPage"):
                                    weekly = self._open_page(
                                        context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame
                                    )
                                    if weekly is not None:
                                        self._weekly(context, weekly)
                                        continue
                            if self._back_until(context, "OCR_GuildMain", 3):
                                step()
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

    def _enter_guild(self, context: Context) -> bool:
        menu_opened = False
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
                now = time.monotonic()
                if now - last_entry_click >= 2.5:
                    entry = self._frames.recognize(frame, "OCR_GuildLobbyEntry")
                    if entry is not None and entry.hit and entry.box:
                        # 侧边菜单的图标位于文字正上方约 45px，点击图标中心更稳妥
                        self._frames.click_box(frame, entry.box, dy=-45, min_y=120)
                        last_entry_click = time.monotonic()
                        time.sleep(1.0)
                        continue
                if on_home and not menu_opened:
                    # 大厅总菜单只有图标，确认 HomeFlag 后才使用固定坐标。
                    self._frames.click_at(frame, 1860, 52)
                    menu_opened = True
                    time.sleep(0.8)
                    continue
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildMain"):
                menu_opened = False
                continue
            time.sleep(0.4)
        print("[Guild] 未找到骑士团入口或未确认进入骑士团")
        return False

    def _check_in(self, context: Context):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_GuildSigninPopup"):
                self._settle(context, signin=True)
                return
            if self._frames.visible(frame, "OCR_GuildMain") and self._frames.click_node(frame, "OCR_GuildSignin"):
                self._settle(context, signin=True)
                return
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildMain"):
                continue
            time.sleep(0.4)

    def _open_activity_modal(self, context: Context):
        """打开新版骑士团「骑士团活动」弹窗（内含资源支援与每周任务）。"""
        frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildActivityModal"):
            return frame
        entry = self._frames.recognize(frame, "OCR_GuildActivityEntry")
        if entry is not None and entry.hit and entry.box:
            self._frames.click_box(frame, entry.box, dy=-35, min_y=120)
            return self._wait_visible(context, "OCR_GuildActivityModal", 5)
        return None

    def _aid(self, context: Context, do_request: bool = False):
        frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildAidPage"):
            pass
        elif self._frames.visible(frame, "OCR_GuildActivityEntry") or self._frames.visible(frame, "OCR_GuildActivityModal"):
            frame = self._open_activity_modal(context)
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
        settled = []
        for _ in range(24):
            if context.tasker.stopping:
                return
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildAidPage"):
                frame = self._wait_aid_page(context)
                if frame is None:
                    raise _NetRecoveryFailed("恢复后未确认资源支援页面")
            rows = self._aid_buttons(frame)
            next_row = next((row for row in rows if not any(
                self._same_aid_position(row[0], old_box) and row[1] == old_label
                for old_box, old_label in settled
            )), None)
            if next_row is None:
                break

            box, label, chroma = next_row
            outcome = self._send_aid(context, frame, box, label, chroma)
            if outcome == "limit":
                return
            if outcome != "changed":
                # 成功提示或按钮变灰已确认本次结果。同一位置、同一文字未刷新时不再点。
                settled.append((box, label))
            frame = self._wait_aid_page(context)
            if frame is None:
                raise _NetRecoveryFailed("支援后未确认返回资源支援页面")
        if do_request and not context.tasker.stopping:
            self._request_aid(context)

    def _aid_buttons(self, frame):
        if not self._frames.visible(frame, "OCR_GuildAidPage"):
            return []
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

    def _wait_aid_page(self, context: Context):
        page = "OCR_GuildAidPage"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if (self._frames.visible(frame, page)
                    and not self._frames.visible(frame, "OCR_GuildAidSuccess")
                    and not self._frames.visible(frame, "OCR_GuildAidConfirm")
                    and not self._frames.visible(frame, "OCR_GuildPopupConfirm")):
                return frame
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=page):
                continue
            time.sleep(0.35)
        return None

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

    def _send_aid(self, context: Context, frame, box, label: str, chroma):
        self._aid_pending = PendingOperation(
            kind="骑士团捐赠/支援", target=box, before={"按钮": label, "色度": chroma},
            phase="发送按钮点击",
        )
        self._frames.click_box(frame, box)

        deadline = time.monotonic() + 6
        last_change = None
        confirmed_dialog = False
        self._aid_pending.phase = "等待支援结果"
        while time.monotonic() < deadline and not context.tasker.stopping:
            time.sleep(0.35)
            frame = self._frames.capture()
            if any(self._frames.visible(frame, node) for node in (
                "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect", "OCR_NetTitleScreen",
            )):
                last_change = None
                continue
            if self._frames.visible(frame, "OCR_GuildLimit"):
                self._aid_pending = None
                self._frames.click_node(frame, "OCR_GuildPopupConfirm")
                return "limit"
            if self._frames.visible(frame, "OCR_GuildAidConfirm"):
                last_change = None
                if not confirmed_dialog:
                    self._aid_pending.phase = "发送支援确认"
                    confirmed_dialog = self._frames.click_node(frame, "OCR_GuildAidSubmit")
                    if confirmed_dialog:
                        self._aid_pending.phase = "等待支援结果"
                continue
            popup = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
            popup_hit = popup is not None and popup.hit
            popup_text = getattr(popup.best_result, "text", "") if popup_hit else ""
            reward_close = re.fullmatch(r"点击(?:任意处|空白处|画面)?关闭", popup_text)
            if reward_close or self._frames.visible(frame, "OCR_GuildAidSuccess"):
                self._aid_pending = None
                if popup_hit and popup.box is not None:
                    self._frames.click_box(frame, popup.box)
                return "confirmed"
            if popup_hit or not self._frames.visible(frame, "OCR_GuildAidPage"):
                last_change = None
                continue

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
                return change
            last_change = change
        raise _NetRecoveryFailed("支援点击后未能确认结果")

    def _request_aid(self, context: Context):
        if self._request_attempted or context.tasker.stopping:
            return
        frame = self._frames.capture()
        if not self._frames.visible(frame, "OCR_GuildAidPage"):
            return
        if not self._frames.click_node(frame, "OCR_GuildRequestEntry"):
            return
        frame = self._wait_visible(context, "OCR_GuildRequestTitle", 2.5)
        if frame is None:
            print("[Guild] 请求支援入口不可用或未打开，跳过")
            return
        if not self._frames.click_node(frame, "Find_GuildInitialPenguin"):
            print("[Guild] 未找到初始企鹅，跳过请求")
        else:
            frame = self._wait_visible(context, "OCR_GuildSelectedPenguin", 2.5)
            if frame is not None and self._frames.visible(frame, "OCR_GuildRequestTitle"):
                submit = self._frames.recognize(frame, "OCR_GuildRequestSubmit")
                if submit and submit.hit and submit.box is not None and not context.tasker.stopping:
                    self._request_attempted = True
                    self._frames.click_box(frame, submit.box)
                    frame = self._wait_visible(context, "OCR_GuildAidPage", 3)
                    if frame is not None and not self._frames.visible(frame, "OCR_GuildRequestTitle"):
                        print("[Guild] 已点击请求，返回资源支援页面；结果需核实")
                    else:
                        print("[Guild] 请求结果未确认，本次不再重试")
                    return
            print("[Guild] 未确认所选资源为初始企鹅，跳过请求")
        frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildRequestTitle"):
            self._frames.click_node(frame, "OCR_GuildActivityClose")

    def _weekly(self, context: Context, frame=None):
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildWeeklyPage"):
            pass
        elif self._frames.visible(frame, "OCR_GuildActivityEntry") or self._frames.visible(frame, "OCR_GuildActivityModal"):
            frame = self._open_activity_modal(context)
            if frame is not None and not self._frames.visible(frame, "OCR_GuildWeeklyPage"):
                frame = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame)
        else:
            frame = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame)
        if frame is None:
            print("[Guild] 未确认每周任务页面，跳过")
            return
        if self._frames.click_node(frame, "OCR_GuildWeeklyClaimAll"):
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
                if self._frames.click_node(frame, "OCR_GuildPopupConfirm"):
                    rewarded = True
                    quiet_until = time.monotonic() + 2.2
            else:
                if self._frames.recover(frame, self._net_guard.check_or_raise):
                    quiet_until = time.monotonic() + 2.2
                    continue
            time.sleep(0.15)
        return rewarded

    def _open_page(self, context: Context, entry: str, page: str, frame):
        if context.tasker.stopping or not self._frames.click_node(frame, entry):
            return None
        return self._wait_visible(context, page, 5)

    def _wait_visible(self, context: Context, node: str, timeout: float):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            frame = self._frames.capture()
            if self._frames.visible(frame, node):
                return frame
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=node):
                continue
            time.sleep(0.4)
        return None

    def _back_until(self, context: Context, target: str, max_presses: int) -> bool:
        for attempt in range(max_presses + 1):
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            if target == "OCR_GuildMain" and self._frames.visible(frame, "OCR_GuildActivityModal"):
                if not self._frames.click_node(frame, "OCR_GuildActivityClose"):
                    return False
                time.sleep(0.25)
                continue
            if self._frames.visible(frame, target):
                return True
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=target):
                continue
            if target != "HomeFlag" and self._frames.visible(frame, "HomeFlag"):
                raise _NeedReenterHome()
            if attempt == max_presses:
                return False
            if frame.image is None:
                continue
            if self._frames.click_node(frame, "OCR_GuildActivityClose"):
                pass
            elif target == "HomeFlag" and self._frames.visible(frame, "OCR_GuildHeader"):
                self._frames.click_at(frame, 55, 50)
            else:
                self._frames.key(frame, "post_click_key", KEY_BACK)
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

@AgentServer.custom_action("daily_collect_core")
class DailyCollectCore(CustomAction):
    QUICK_MENU = (1860, 49)
    MAIL_ICON = (1688, 48)
    PET_AREA = (450, 935)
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
        return not context.tasker.stopping

    def _wait_for(self, context: Context, node: str, timeout: float, *, click=False):
        recognize = self._frames.click_node if click else self._frames.visible
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if recognize(frame, node):
                return frame
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=node):
                continue
            time.sleep(0.25)
        return None

    def _free_summon(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None or not self._frames.click_node(frame, "OCR_DailySummonEntry"):
            return "未找到召唤入口", False

        time.sleep(0.5)
        if not self._wait_for(context, "OCR_DailyCovenantTab", 5, click=True):
            return "未找到圣约召唤页签", True
        time.sleep(0.55)

        deadline = time.monotonic() + 4.5
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_DailyCovenantTitle"):
                if self._frames.visible(frame, "OCR_DailySummonCost"):
                    return "出现消耗提示，跳过", True
                if self._frames.visible(frame, "OCR_DailyPaidSingle"):
                    return "检测到付费单抽，跳过", True
                free = self._frames.recognize(frame, "OCR_DailyFreeSingle")
                if (free and free.hit and free.box is not None
                        and self._frames.visible(frame, "OCR_DailyFreeQuota")):
                    self._summon_pending = PendingOperation(
                        kind="免费召唤", target=tuple(free.box), before="免费次数 1/1", phase="发送免费单抽",
                    )
                    self._frames.click_box(frame, free.box)
                    self._summon_pending.phase = "等待召唤结果"
                    return self._finish_summon(context), True
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_DailyCovenantTitle"):
                continue
            time.sleep(0.25)
        return "未检测到可用的免费单抽，跳过", True

    def _finish_summon(self, context: Context) -> str:
        deadline = time.monotonic() + 20
        confirmed = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            time.sleep(0.5)
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_DailySummonCost"):
                return "出现消耗提示，停止召唤"
            if self._frames.visible(frame, "OCR_DailyFreeSummonPrompt"):
                if not confirmed:
                    self._summon_pending.phase = "发送免费确认"
                    confirmed = self._frames.click_node(frame, "OCR_DailyDialogConfirm")
                    if confirmed:
                        self._summon_pending.phase = "等待召唤结果"
            elif self._frames.visible(frame, "OCR_DailySummonResult"):
                self._summon_pending = None
                if not self._frames.click_node(frame, "OCR_DailySummonResultConfirm"):
                    self._frames.click_node(frame, "OCR_DailyDialogConfirm")
                return "已确认召唤结果"
            elif self._frames.click_node(frame, "OCR_DailySummonSkip"):
                continue
            elif self._frames.click_node(frame, "OCR_DailySummonTap"):
                continue
            else:
                if self._frames.visible(frame, "Find_DailyHome"):
                    return "已回大厅，未检测到召唤结果"
                if self._frames.recover(frame, self._net_guard.check_or_raise, force=True):
                    return "召唤后发生网络恢复，结果未确认"
                if self._frames.visible(frame, "OCR_DailyDialogConfirm"):
                    return "未识别到免费确认，停止召唤"
        return "未确认召唤结果"

    def _reputation(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        entry = self._frames.recognize(frame, "OCR_DailyReputationEntry")
        if not entry or not entry.hit:
            self._frames.click_at(frame, *self.QUICK_MENU)
            frame = self._wait_for(context, "OCR_DailyReputationEntry", 3)
            if frame is None:
                return "未找到声望/成就入口", True
            entry = self._frames.recognize(frame, "OCR_DailyReputationEntry")
        if not entry or not entry.hit or entry.box is None:
            return "未找到声望/成就入口", True
        self._frames.click_box(frame, entry.box, dy=-45, min_y=20)

        page = "OCR_DailyReputationPage"
        frame = self._wait_for(context, page, 4.5)
        if frame is None:
            return "未确认进入声望/成就页面", True
        claimed = False
        for tab in self.REPUTATION_ICON_TABS[1:]:
            claimed = self._claim_reputation_page(context) or claimed
            frame = self._wait_for(context, page, 3)
            if frame is None:
                raise _NetRecoveryFailed("领取声望奖励后未确认返回成就页面")
            self._frames.click_at(frame, *tab)
            time.sleep(0.35)
        claimed = self._claim_reputation_page(context) or claimed
        return ("已领取可领奖励" if claimed else "未确认有可领取的奖励"), True

    def _claim_reputation_page(self, context: Context) -> bool:
        page = "OCR_DailyReputationPage"
        frame = self._wait_for(context, page, 3)
        if frame is None:
            raise _NetRecoveryFailed("未确认声望/成就页面")
        claimed = False
        if self._frames.click_node(frame, "OCR_DailyReputationClaimAll"):
            claimed = self._finish_rewards(context, page, "OCR_DailyReputationClaimAll")
            if not claimed:
                return False

        for _ in range(10):
            if context.tasker.stopping:
                break
            frame = self._wait_for(context, page, 3)
            if frame is None:
                raise _NetRecoveryFailed("未确认声望/成就页面")
            if not self._frames.click_node(frame, "OCR_DailyReputationClaim"):
                break
            if not self._finish_rewards(context, page, "OCR_DailyReputationClaim"):
                break
            claimed = True
        return claimed

    def _mail(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        self._frames.click_at(frame, *self.MAIL_ICON)
        deadline = time.monotonic() + 4.5
        page = "OCR_DailyMailReady"
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_DailyMailEmpty"):
                return "暂无可领取邮件，跳过", True
            if self._frames.click_node(frame, "OCR_DailyMailClaimAll"):
                handled = self._finish_rewards(context, page, "OCR_DailyMailClaimAll")
                return ("已确认全部领取" if handled else "已点击全部领取，结果未确认"), True
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=page):
                continue
            time.sleep(0.25)
        return "未确认进入邮箱或无全部领取按钮，跳过", True

    def _pet_gift(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        self._frames.click_at(frame, *self.PET_AREA)
        if not self._wait_for(context, "OCR_DailyPetGift", 1.0):
            frame = self._frames.capture()
            if not self._frames.visible(frame, "Find_DailyHome"):
                return "未检测到宠物礼物", True
            self._frames.click_at(frame, *self.QUICK_MENU)
            if not self._wait_for(context, "OCR_DailyPetGiftEntry", 1.0, click=True):
                return "未检测到宠物礼物", True
            if not self._wait_for(context, "OCR_DailyPetGift", 2.5):
                return "未确认宠物礼物弹窗", True

        if not self._wait_for(context, "OCR_DailyPetClaim", 2.0, click=True):
            return "未检测到可领取的宠物礼物", True
        handled = self._finish_rewards(context, "OCR_DailyPetGift", "OCR_DailyPetClaim")
        return ("已确认礼物领取" if handled else "已点击礼物领取，结果未确认"), True

    def _finish_rewards(self, context: Context, page: str, button: str) -> bool:
        time.sleep(0.5)
        deadline = time.monotonic() + 4.5
        quiet_frames = 0
        handled = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_DailyRewardPopup"):
                quiet_frames = 0
                handled = (self._frames.click_node(frame, "OCR_DailyDialogConfirm")
                           or self._frames.click_node(frame, "OCR_DailyRewardTap") or handled)
            elif self._frames.click_node(frame, "OCR_DailyRewardTap"):
                quiet_frames = 0
                handled = True
            elif self._frames.recover(frame, self._net_guard.check_or_raise, force=True):
                quiet_frames = 0
                continue
            elif self._frames.visible(frame, page):
                quiet_frames += 1
                if quiet_frames >= 2:
                    return handled or not self._frames.visible(frame, button)
            else:
                quiet_frames = 0
                if self._frames.visible(frame, "Find_DailyHome"):
                    if page != "OCR_DailyPetGift":
                        raise _NeedReenterHome()
                    return handled
            time.sleep(0.3)
        return handled

    def _back_to_home(
        self, context: Context, *, back_first: bool = True, check_summon_back: bool = False,
    ) -> bool:
        next_back = time.monotonic() + (0 if back_first else 1.2)
        deadline = time.monotonic() + 11
        presses = 0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.recover(frame, self._net_guard.check_or_raise, force=True):
                continue
            if (self._frames.visible(frame, "Find_DailyHome")
                    and not self._frames.visible(frame, "OCR_DailyHomeOverlay")):
                return True
            if frame.image is not None and time.monotonic() >= next_back and presses < 6:
                if not (check_summon_back and self._frames.click_node(frame, "OCR_DailySummonBack")):
                    self._frames.key(frame, "post_click_key", KEY_BACK)
                presses += 1
                next_back = time.monotonic() + 1.8
            time.sleep(0.25)
        return False
