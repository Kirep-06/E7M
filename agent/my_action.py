import json
import random
import re
import time

import cv2
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.context import Context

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
    job = context.tasker.controller.post_screencap()
    return job.wait().get()


def _find_and_click(context: Context, node_name: str, image) -> bool:
    """识别并点击匹配区域的中心。"""
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.box is not None:
        box = result.box
        cx = box[0] + box[2] // 2
        cy = box[1] + box[3] // 2
        context.tasker.controller.post_click(cx, cy).wait()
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


def _click_box(context: Context, box: tuple[int, int, int, int]):
    """点击识别框中心。"""
    cx = box[0] + box[2] // 2
    cy = box[1] + box[3] // 2
    context.tasker.controller.post_click(cx, cy).wait()


def _click_with_jitter(context: Context, x: int, y: int, jitter: int = 6):
    """带轻微随机偏移的点击，坐标裁剪在 1920x1080 内。"""
    tx = max(0, min(1919, int(x) + random.randint(-jitter, jitter)))
    ty = max(0, min(1079, int(y) + random.randint(-jitter, jitter)))
    context.tasker.controller.post_click(tx, ty).wait()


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
NET_TITLE_TAP_X = 540
NET_TITLE_TAP_Y = 960


class _NeedReenterHome(Exception):
    """内部控制信号：断线后已重连回大厅，需从大厅重新进入当前任务并续跑。"""


class _NetRecoveryFailed(Exception):
    """内部控制信号：断线重连超过上限或收到停止信号，需干净退出任务。"""


def _is_login_or_title_state(context: Context, image) -> bool:
    """判定当前画面是否处于标题页、登录公告或协议页。"""
    return (
        _check_visible(context, "OCR_NetTitleScreen", image)
        or _check_visible(context, "Find_NetLoginAnnouncement", image)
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
        last_tap = 0.0
        popup_hits = 0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False

            img = _screencap(context)
            if img is None:
                time.sleep(0.5)
                continue

            # 1. 优先处理登录途中再次弹出的断线弹窗
            popup = _try_dismiss_network_popup(context, img)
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

            # 2. 登录后友情点弹窗
            if _check_visible(context, "Find_NetFriendPoints", img):
                if _find_and_click(context, "Find_NetFriendPointsClose", img):
                    print("[Network] 重连后关闭友情点弹窗")
                    time.sleep(0.8)
                    continue

            # 3. 到达大厅 HomeFlag：二帧确认稳定
            if _check_visible(context, "HomeFlag", img):
                time.sleep(0.4)
                if context.tasker.stopping:
                    return False
                confirm_img = _screencap(context)
                if _check_visible(context, "Find_NetFriendPoints", confirm_img):
                    _find_and_click(context, "Find_NetFriendPointsClose", confirm_img)
                    time.sleep(0.8)
                    continue
                if _check_visible(context, "HomeFlag", confirm_img):
                    print("[Network] 自动重连登录成功，已回到大厅")
                    return True

            # 4. 登录公告弹窗
            if _check_visible(context, "Find_NetLoginAnnouncement", img):
                if _find_and_click(context, "Find_NetLoginCancel", img):
                    print("[Network] 关闭登录公告弹窗")
                    time.sleep(0.8)
                    continue

            # 5. 协议勾选框或标题页 → 节流点击安全区域触发登录
            if _check_visible(context, "Find_NetAgreement", img) or _check_visible(
                context, "OCR_NetTitleScreen", img
            ):
                now = time.monotonic()
                if now - last_tap >= 2.5:
                    print(f"[Network] 检测到标题/登录页，点击 ({NET_TITLE_TAP_X}, {NET_TITLE_TAP_Y}) 进入游戏")
                    context.tasker.controller.post_click(
                        NET_TITLE_TAP_X, NET_TITLE_TAP_Y
                    ).wait()
                    last_tap = time.monotonic()
                    time.sleep(1.0)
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

        if expected_node and _check_visible(context, expected_node, chk_img):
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

    print("[Network] 断线弹窗已关闭（复检结束），尝试原地继续")
    return NET_RECOVERED_INPLACE


class _NetGuard:
    """按时间节流且防重入的轻量网络守卫，仅在业务元素未命中时复用同帧检查。"""

    def __init__(self, min_interval: float = 2.5):
        self.min_interval = min_interval
        self._last_check = 0.0
        self._in_recovery = False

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
        self._last_check = now
        self._in_recovery = True
        try:
            return _recover_network(
                context,
                image,
                expected_node=expected_node,
                max_retries=max_retries,
            )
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
        param = _parse_param(argv.custom_action_param)
        max_rounds = param.get("max_rounds", 100)
        min_drinks = param.get("min_drinks", 1)
        loop_forever = param.get("loop_forever", False)

        # 等待活动页面加载完成
        time.sleep(2.0)

        # 进入活动后先领一次饮料
        print("[LuckySprint] 首次检测饮料...")
        img = _screencap(context)
        self._claim_drink(context, img)

        for self._round in range(max_rounds):
            # 检查停止信号
            if context.tasker.stopping:
                print("[LuckySprint] 收到停止信号，退出")
                break

            print(f"\n[LuckySprint] === 第 {self._round + 1} 轮 ===")

            # ── OCR ──
            img = _screencap(context)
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
            img = _screencap(context)
            self._execute_action(context, img, action)

            # ── 等结果 ──
            self._handle_result(context)

            # ── 领饮料 ──
            img = _screencap(context)
            self._claim_drink(context, img)

        print(f"[LuckySprint] 完成，共 {self._round + 1} 轮")
        return True

    # ── 动作执行 ──

    def _execute_action(self, context: Context, image, action: str):
        if action == ACTION_RUN:
            _find_and_click(context, "Find_RunBtn", image)
            return

        find_btn, use_btn = ITEM_NODES[action]

        # 点道具
        if not _find_and_click(context, find_btn, image):
            print(f"[LuckySprint] 未找到道具按钮，改普通奔跑")
            _find_and_click(context, "Find_RunBtn", image)
            return

        time.sleep(0.3)
        img2 = _screencap(context)

        if _check_visible(context, use_btn, img2):
            print(f"[LuckySprint] 道具已激活 → 奔跑")
        else:
            print(f"[LuckySprint] 道具未激活(已耗尽) → 普通奔跑")

        _find_and_click(context, "Find_RunBtn", img2)

    # ── 结果处理 ──

    def _handle_result(self, context: Context):
        """等待前进结果（奖励弹窗 / 摔倒结算），最多等 3 秒。"""
        for _ in range(10):
            if context.tasker.stopping:
                return
            time.sleep(0.3)
            img = _screencap(context)

            if _check_visible(context, "Find_RewardResult", img):
                print("[LuckySprint] 奖励弹窗 → 关闭")
                _find_and_click(context, "Find_RewardClose", img)
                return

            if _check_visible(context, "Find_Settlement", img):
                print("[LuckySprint] 摔倒结算 → 重置 0m")
                _find_and_click(context, "Find_SettlementOK", img)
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
            img2 = _screencap(context)
            if _check_visible(context, "Find_RewardResult", img2):
                _find_and_click(context, "Find_RewardClose", img2)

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
        img = _screencap(context)

        if not _find_and_click(context, "Find_InfoBtn", img):
            return True  # 保守：没找到按钮就当需要首通

        time.sleep(0.5)
        img2 = _screencap(context)
        if not _find_and_click(context, "Find_FirstRewardDetail", img2):
            self._close_detail_popup(context)
            return True

        time.sleep(0.5)
        img3 = _screencap(context)
        is_done = _check_visible(context, "Find_300mFirstPassDone", img3)
        self._close_detail_popup(context)
        return not is_done

    def _close_detail_popup(self, context: Context):
        """点击 ROI 区域关闭弹窗，然后等待按钮消失确认退出。"""
        # 在 ROI 内随机点击关闭
        roi = [31, 919, 283, 131]
        cx = roi[0] + roi[2] // 2
        cy = roi[1] + roi[3] // 2
        context.tasker.controller.post_click(cx, cy).wait()

        # 等待按钮消失
        for _ in range(6):
            time.sleep(0.3)
            img = _screencap(context)
            if not _check_visible(context, "Find_FirstRewardDetail", img):
                print("[LuckySprint] 详情弹窗已关闭")
                return
        # 兜底再点一次
        context.tasker.controller.post_click(cx, cy).wait()
        time.sleep(0.3)


# ============================================================
# arena_core — 竞技场(NPC 对战)核心循环
# ============================================================

# NPC 列表页固定选位（ROI [459,265,461,141] 的中心），不识别直接点
ARENA_NPC_SLOT_X = 690
ARENA_NPC_SLOT_Y = 336
KEY_BACK = 4  # Android 返回键 keyevent


@AgentServer.custom_action("arena_core")
class ArenaCore(CustomAction):
    """
    竞技场 NPC 对战主循环。

    前提：已在 NPC 对战列表页（由 arena.json 导航到达）。
    流程（每轮）：
      等 NPC 对战页就绪(npc 切换按钮 + 挑战按钮双信号) →
      固定点选 NPC → 点确定挑战 → 处理弹窗（购买旗帜/装备提示）→
      走战斗分支：
        有扫荡次数 → 主按钮是"扫荡键" → 点击秒结算；
        扫荡次数用尽(每日 10 次) → 主按钮变成"战斗开始键" →
          点击进入真实战斗 → 局内图标确认在战场 →
          点一次"开始自动战斗"(AI 托管,相当于扫荡) → 等战斗结束结算。
      分支内各阶段异常(挑战未生效/超时) → 快速重试,每场最多 3 次。
    终止：再次弹出购买窗（已购买过）→ 结束，系统返回键逐级回主页。

    Pipeline 参数 (custom_action_param):
        max_rounds (int): 轮次上限，默认 20（免费 5 + 购买 5 后留余量）
    """

    def __init__(self):
        super().__init__()
        self._bought = False   # 是否已用友情点购买过额外次数
        self._stop_flag = False  # 正常终止标记（第二次弹购买窗时置位）
        self._net_guard = _NetGuard(min_interval=3.0)

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        max_rounds = param.get("max_rounds", 20)
        self._stop_flag = False
        self._bought = False
        self._net_guard = _NetGuard(min_interval=3.0)
        done = 0  # 实际完成的场数
        reentries = 0
        max_reentries = 3

        try:
            for self._round in range(max_rounds):
                if context.tasker.stopping:
                    print("[Arena] 收到停止信号，退出")
                    break

                print(f"\n[Arena] === 第 {self._round + 1} 场 ===")

                # 每场最多尝试 3 次：点挑战后没进入战斗 → 快速回到列表页重试。
                started = False
                for attempt in range(1, 4):
                    if context.tasker.stopping:
                        break

                    try:
                        print(f"[Arena] 本场尝试 {attempt}/3：等待回到 NPC 对战页...")
                        if not self._wait_list_ready(context, 8):
                            if self._stop_flag:
                                break  # 第二次购买窗 → 正常终止
                            print("[Arena] 未检测到 NPC 对战页（加载/过渡中），稍候重试")
                            time.sleep(0.5)
                            continue

                        if not self._challenge(context):
                            print("[Arena] 发起挑战失败，重试本场")
                            continue

                        # 点完挑战 → 完整战斗流程（扫荡 或 真实战斗+自动战斗）
                        result = self._one_fight(context)
                        if result == "ok":
                            started = True
                            done += 1
                            break
                        if result == "stop" or context.tasker.stopping:
                            break  # 第二次购买窗/停止信号 → 正常终止
                    except _NeedReenterHome:
                        reentries += 1
                        if reentries > max_reentries:
                            print(f"[Arena] 断线重进大厅超过上限({max_reentries})，中止任务")
                            return False
                        print(
                            f"[Arena] 断线重连已回大厅，保留进度(已完成 {done} 场)，"
                            f"重新进入 NPC 对战({reentries}/{max_reentries})..."
                        )
                        if not self._reenter_npc_arena(context):
                            print("[Arena] 重进 NPC 对战失败，中止任务")
                            return False
                        continue

                if not started:
                    break  # 尝试耗尽或正常终止
        except _NetRecoveryFailed:
            print(f"[Arena] 网络断线恢复失败，已干净退出（本次已完成 {done} 场）")
            return False

        # 循环结束 → 返回主页
        self._back_to_home(context)
        print(f"[Arena] 完成，共进行 {done} 场")
        return True

    def _reenter_npc_arena(self, context: Context) -> bool:
        """断线重连回大厅后，重新导航进入竞技场 NPC 对战列表页。"""
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if self._on_list_page(context, img):
                return True
            if _find_and_click(context, "Find_RankClose", img):
                time.sleep(0.8)
                continue
            if _find_and_click(context, "Find_NpcSwitch", img):
                time.sleep(1.5)
                continue
            if _find_and_click(context, "Find_NormalArenaEntry", img):
                time.sleep(1.2)
                continue
            if _check_visible(context, "HomeFlag", img) and _find_and_click(
                context, "Find_ArenaIcon", img
            ):
                time.sleep(1.5)
                continue
            if self._net_guard.check_or_raise(context, img, expected_node="HomeFlag"):
                continue
            time.sleep(0.5)
        return False

    # ── 列表页就绪 / 发起挑战 ──

    def _wait_list_ready(self, context: Context, timeout_s: float) -> bool:
        """等 NPC 对战列表页就绪。
        单看挑战按钮不可靠——按钮随页面先渲染,列表数据还在刷新时点它会无效。
        改用页面强标志 npc 切换按钮(只有 NPC 对战页有它)+ 挑战按钮双信号,
        连续 2 帧稳定 + 缓冲后才放行,保证点下去的时机不会太早。"""
        ok = 0
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            # 上限弹窗兜底:列表页被挡无法就绪时 → 点取消直接结束
            if self._handle_limit_popup(context, img):
                return False
            if _check_visible(context, "Find_NpcSwitch", img) and \
                    _check_visible(context, "Find_ArenaConfirm", img):
                ok += 1
                if ok >= 2:  # 连续 2 帧 ≈ 1s,画面稳定不是动画瞬闪
                    time.sleep(0.5)  # 列表卡片就位缓冲
                    return True
            else:
                ok = 0
                if self._net_guard.check_or_raise(context, img, expected_node="Find_NpcSwitch"):
                    continue
            time.sleep(0.5)
        return False

    def _challenge(self, context: Context) -> bool:
        """固定点选 NPC 槽位，再点确定挑战。返回 False 表示本场无法开始。"""
        img = _screencap(context)
        if not _check_visible(context, "Find_ArenaConfirm", img):
            return False

        print(f"[Arena] 固定点击 NPC 槽位 ({ARENA_NPC_SLOT_X}, {ARENA_NPC_SLOT_Y})")
        context.tasker.controller.post_click(ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y).wait()
        time.sleep(0.5)

        # 点确定挑战（点击后可能触发购买窗/装备提示,由 _one_fight 处理）
        img = _screencap(context)
        if _find_and_click(context, "Find_ArenaConfirm", img):
            return True

        # 选中动画/列表仍在加载 → 等待重试
        for _ in range(6):  # ~3 秒
            if context.tasker.stopping:
                return False
            time.sleep(0.5)
            img = _screencap(context)
            if _find_and_click(context, "Find_ArenaConfirm", img):
                return True
        print("[Arena] 挑战按钮迟迟不可用，本场结束")
        return False

    # ── 弹窗处理 + 进入战斗页 ──

    def _handle_limit_popup(self, context: Context, img) -> bool:
        """购买次数上限弹窗处理（样式与可购买弹窗不同,需独立识别）。
        命中 → 点取消键回到 NPC 列表页 → 置终止标记。返回 True = 已处理并应结束。"""
        if not _check_visible(context, "Find_BuyLimitFlag", img):
            return False
        print("[Arena] 购买次数已达上限 → 点取消,结束挑战")
        _find_and_click(context, "Find_BuyCancelBtn", img)
        self._stop_flag = True
        time.sleep(0.8)
        return True

    def _handle_buy_popup(self, context: Context) -> bool:
        """处理购买旗帜弹窗。返回 False = 应结束任务。
        弹窗有两种状态,以"购买次数上限"提示图判断还能不能买：
          - 上限提示可见 → 友情点购买次数已用完 → 点取消键回到
            NPC 列表页 → 结束（挑战次数 + 购买次数都耗尽,任务完成）
          - 无上限提示 → 点购买键用友情点买一次额外次数（+5）
        """
        img = _screencap(context)

        # 购买次数已达上限 → 点取消,回列表页后结束任务
        if self._handle_limit_popup(context, img):
            return False

        # 兜底保险：没显示上限提示但本会话已买过（理论上不会同时出现）
        if self._bought:
            print("[Arena] 额外次数已购买过,再次弹购买窗 → 点取消结束")
            _find_and_click(context, "Find_BuyCancelBtn", img)
            self._stop_flag = True
            time.sleep(0.8)
            return False

        clicked = _find_and_click(context, "Find_BuyFlagBtn", img)
        if not clicked:
            # 兜底：尝试通用确认按钮
            _find_and_click(context, "Find_EquipTipConfirm", img)
        self._bought = True
        print("[Arena] 友情点购买额外挑战次数 → 进入战斗")
        time.sleep(0.8)
        return True

    def _handle_equip_tip(self, context: Context, img) -> bool:
        """处理"未配戴装备的英雄"弹窗:直接限定 ROI 匹配右下角"不再显示"按钮并点击。"""
        if not _find_and_click(context, "Find_EquipTipConfirm", img):
            return False
        print("[Arena] 未配戴装备提示弹窗 → 点击不再显示")
        time.sleep(0.5)
        return True

    def _one_fight(self, context: Context) -> str:
        """点完确定挑战后的完整战斗流程。返回：
          'ok'    本场完成（扫荡结算 或 真实战斗自动打完）
          'retry' 挑战未生效/画面异常,应回到列表页重新点（主循环接手）
          'stop'  第二次购买窗/停止信号 → 终止全部

        点挑战后可能出现的画面：
          - 弹窗：购买旗帜（挑战次数用尽）/ 装备提示（每日首次）
          - 准备页主按钮：有扫荡次数 → 扫荡键(点后秒结算)；
            无扫荡次数(每日 10 次用尽) → "战斗开始"键 → 进真实战斗
        弹窗全排除仍能看到 npc 切换按钮 = 挑战点击没生效、
        画面还停在 NPC 列表页 → 连续 3 帧确认后快速返回 'retry',
        主循环重新点 NPC,不等满超时——"点快了"时的快速自救路径。
        """
        on_list = 0  # 连续观测到"停在列表页"的帧数
        for _ in range(32):  # 32 × 0.25s ≈ 8s
            if context.tasker.stopping:
                return "stop"
            img = _screencap(context)

            # 购买次数上限弹窗（样式不同需独立识别,优先级最高）
            if self._handle_limit_popup(context, img):
                return "stop"

            # 购买旗帜弹窗（扫荡/真实战斗前都可能弹）
            if _check_visible(context, "Find_BuyFlagPopup", img):
                if not self._handle_buy_popup(context):
                    return "stop"
                on_list = 0
                continue

            # 装备提示弹窗（每日首次,直接匹配限定 ROI 的"不再显示"按钮）
            if self._handle_equip_tip(context, img):
                on_list = 0
                continue

            # 扫荡键在 → 扫荡路径（秒结算）
            if _check_visible(context, "Find_SweepBtn", img):
                return self._fight_sweep(context)

            # 战斗开始键在（扫荡次数用尽）→ 真实战斗路径
            if _check_visible(context, "Find_BattleStartBtn", img):
                print("[Arena] 扫荡次数用尽 → 点战斗开始,进真实战斗")
                if not _find_and_click(context, "Find_BattleStartBtn", img):
                    continue  # 按钮动画帧没点上 → 下一帧再试
                return self._fight_real(context)

            # 无弹窗无主按钮仍见切换钮 → 挑战未生效,还停在列表页
            if _check_visible(context, "Find_NpcSwitch", img):
                on_list += 1
                if on_list >= 3:  # 连续 ~0.75s,过滤弹窗关闭等动画帧
                    print("[Arena] 挑战未生效仍停在列表页,快速重试")
                    return "retry"
            else:
                on_list = 0
                if self._net_guard.check_or_raise(context, img):
                    continue

            time.sleep(0.25)
        print("[Arena] 点挑战后 ~8s 未出现主按钮/弹窗,重试本场")
        return "retry"

    # ── 扫荡路径 / 真实战斗路径 ──

    def _fight_sweep(self, context: Context) -> str:
        """扫荡路径：点扫荡键 → 等结算弹窗 → 关闭（回列表由下一轮把关）。"""
        print("[Arena] 扫荡作战")
        img = _screencap(context)
        if not _find_and_click(context, "Find_SweepBtn", img):
            for _ in range(20):  # ~10s 等待按钮可点
                if context.tasker.stopping:
                    return "stop"
                time.sleep(0.5)
                img = _screencap(context)
                if _find_and_click(context, "Find_SweepBtn", img):
                    break
            else:
                print("[Arena] 找不到扫荡按钮,重试本场")
                return "retry"

        # 等扫荡结算弹窗并关闭（点扫荡后可能弹出购买旗帜/次数上限/未配戴装备提示）
        for _ in range(60):  # 60 × 0.3s ≈ 30s（扫荡通常瞬时完成）
            if context.tasker.stopping:
                return "stop"
            time.sleep(0.3)
            img = _screencap(context)
            if self._handle_limit_popup(context, img):
                return "stop"
            if _check_visible(context, "Find_BuyFlagPopup", img):
                if not self._handle_buy_popup(context):
                    return "stop"
                # 购旗后若留在准备页而非自动开打,补点一次扫荡键
                img_after = _screencap(context)
                if _check_visible(context, "Find_SweepBtn", img_after):
                    _find_and_click(context, "Find_SweepBtn", img_after)
                continue
            if self._handle_equip_tip(context, img):
                continue
            if _check_visible(context, "Find_SweepResult", img):
                time.sleep(0.3)
                _find_and_click(context, "Find_SweepConfirm", img)
                print("[Arena] 扫荡结算关闭")
                time.sleep(1.5)  # 列表刷新缓冲（下一场仍由 _wait_list_ready 把关）
                return "ok"
            if self._net_guard.check_or_raise(context, img, expected_node="Find_SweepResult"):
                continue
        print("[Arena] 等待扫荡结算超时,重试本场")
        return "retry"

    def _fight_real(self, context: Context) -> str:
        """真实战斗路径（战斗开始键已点击,扫荡次数用尽时）：
        等战场加载（局内图标） → 点一次"开始自动战斗"(AI 托管≈扫荡)
        → 战斗进行中等结束信号 → 处理结算 → 回列表。"""
        # ── 阶段1: 等战场(局内图标),途中弹窗一并处理 ≤25s ──
        in_field = False
        for _ in range(50):  # 50 × 0.5s = 25s
            if context.tasker.stopping:
                return "stop"
            img = _screencap(context)

            # 上限弹窗独立识别(优先级最高,样式与可购买弹窗不同)
            if self._handle_limit_popup(context, img):
                return "stop"

            if _check_visible(context, "Find_BuyFlagPopup", img):
                if not self._handle_buy_popup(context):
                    return "stop"
                continue
            if self._handle_equip_tip(context, img):
                continue
            if self._on_list_page(context, img):
                print("[Arena] 未进战场已回列表页")
                return "ok"
            if _check_visible(context, "Find_InBattleIcon", img):
                in_field = True
                break
            if self._net_guard.check_or_raise(context, img, expected_node="Find_InBattleIcon"):
                continue
            time.sleep(0.5)
        if not in_field:
            print("[Arena] 点战斗开始后 25s 未进入战场,重试本场")
            return "retry"

        # ── 阶段2: 点"开始自动战斗"(AI 托管),按钮动画中可重试 ~6s ──
        for _ in range(6):
            if context.tasker.stopping:
                return "stop"
            img = _screencap(context)
            if _find_and_click(context, "Find_AutoBattleBtn", img):
                print("[Arena] 已点击开始自动战斗")
                break
            time.sleep(1.0)
        else:
            print("[Arena] 未找到开始自动战斗按钮,仍按战斗流程继续等待")

        # ── 阶段3: 战斗进行中(慢轮询),等结束信号 ≤240s ──
        # 结束信号：自动战斗完成确认图标 / 局内图标消失 / 直接回列表
        icon_lost = 0
        fight_deadline = time.time() + 240
        while time.time() < fight_deadline:
            if context.tasker.stopping:
                return "stop"
            time.sleep(1.5)
            img = _screencap(context)

            # 上限弹窗独立识别(战斗结束后若挑战额度也尽可能再弹)
            if self._handle_limit_popup(context, img):
                return "stop"

            if _check_visible(context, "Find_BuyFlagPopup", img):
                if not self._handle_buy_popup(context):
                    return "stop"
                continue
            if self._on_list_page(context, img):
                print("[Arena] 战斗结束,已回列表页")
                return "ok"
            if _check_visible(context, "Find_AutoDoneConfirm", img):
                print("[Arena] 自动战斗完成,出现确认图标")
                break
            if _check_visible(context, "Find_InBattleIcon", img):
                icon_lost = 0
            else:
                if self._net_guard.check_or_raise(context, img, expected_node="Find_InBattleIcon"):
                    icon_lost = 0
                    continue
                icon_lost += 1
                if icon_lost >= 2:  # 局内图标消失 ~3s → 战斗结束流程启动
                    print("[Arena] 局内图标消失,等待结算")
                    break
        else:
            print("[Arena] 等待战斗结束超时(240s),重试本场")
            return "retry"

        # ── 阶段4: 结算段(高频轮询):点确认图标/结算弹窗 → 等回列表 ≤60s ──
        settle_deadline = time.time() + 60
        while time.time() < settle_deadline:
            if context.tasker.stopping:
                return "stop"
            time.sleep(0.5)
            img = _screencap(context)

            if self._on_list_page(context, img):
                print("[Arena] 结算完毕,已回列表页")
                return "ok"
            # 上限弹窗独立识别
            if self._handle_limit_popup(context, img):
                return "stop"
            if _check_visible(context, "Find_BuyFlagPopup", img):
                if not self._handle_buy_popup(context):
                    return "stop"
                continue
            if self._handle_equip_tip(context, img):
                continue
            # 自动战斗完成确认:真实战斗结算(与扫荡弹窗二选一,优先级更高)
            if _check_visible(context, "Find_AutoDoneConfirm", img):
                time.sleep(0.3)
                _find_and_click(context, "Find_AutoDoneConfirm", img)
                print("[Arena] 自动战斗确认已点击,返回列表页")
                time.sleep(1.5)
                continue
            # 扫荡同款结算弹窗(兜底兼容)
            if _check_visible(context, "Find_SweepResult", img):
                time.sleep(0.3)
                _find_and_click(context, "Find_SweepConfirm", img)
                print("[Arena] 战斗结算关闭")
                time.sleep(1.5)
        print("[Arena] 结算 60s 未见回列表,重试本场")
        return "retry"

    def _on_list_page(self, context: Context, img) -> bool:
        """NPC 对战列表页判定:切换按钮 + 挑战按钮双信号（见 _wait_list_ready）。"""
        return _check_visible(context, "Find_NpcSwitch", img) and \
            _check_visible(context, "Find_ArenaConfirm", img)

    # ── 返回主页 ──

    def _back_to_home(self, context: Context):
        """按一次返回键 → 轮询检测主页最多 ~2.5s，确认已回主页才停；
        未回主页才按下一次，避免在主页多按弹出"退出游戏"确认框。"""
        print("[Arena] 逐级返回主页...")
        img = _screencap(context)
        if _check_visible(context, "HomeFlag", img):
            return

        for i in range(6):
            if context.tasker.stopping:
                return
            context.tasker.controller.post_press_key(KEY_BACK).wait()
            # 按键后轮询：页面动画/加载需要时间，多截几次确认是否已回主页
            back_home = False
            for _ in range(6):  # 6 × 0.4s ≈ 2.5s
                if context.tasker.stopping:
                    return
                time.sleep(0.4)
                img = _screencap(context)
                if _check_visible(context, "HomeFlag", img):
                    back_home = True
                    break
            if back_home:
                print("[Arena] 已回到主页")
                return
            print(f"[Arena] 第 {i + 1} 次返回未到主页，继续")
        print("[Arena] 返回键按完仍未检测到主页，可能已停在游戏内某层界面")


# ============================================================
# secret_shop_core — 秘密商店自动刷书签核心循环
# ============================================================

COVENANT_PRICE = 184_000
MYSTIC_PRICE = 280_000
COVENANT_UNIT = 5
MYSTIC_UNIT = 50
REFRESH_STONE_COST = 3


@AgentServer.custom_action("secret_shop_core")
class SecretShopCore(CustomAction):
    """
    秘密商店刷书签核心循环（需先进入秘密商店界面）：
      1. 扫描上半屏，发现圣约书签/神秘奖牌即按相对偏移点击购买并确认
      2. 可选检测 85 级传说装备（红装），命中即停止刷新并通知用户手动操作
      3. 上滑列表露出下半屏，再次扫描（本轮已买项去重）并检测 85 级传说装备
      4. 点击刷新并确认，计数 +1，直到达到刷新上限或资源不足/手动停止
      5. 全程通过 MFA 日志区实时播报刷新进度、购入商品统计与最终结算
    """

    def _notify_ui(self, context: Context, html_msg: str) -> None:
        """通过独立克隆上下文推送 Pipeline focus 彩色消息至 MFA 任务日志面板。"""
        if context.tasker.stopping:
            return
        try:
            detail = context.clone().run_task(
                "SecretShopNotify",
                {
                    "SecretShopNotify": {
                        "recognition": {"type": "DirectHit"},
                        "action": "DoNothing",
                        "focus": {
                            "Node.Action.Starting": html_msg,
                        },
                    }
                },
            )
            if detail is None:
                print("[SecretShop] UI 播报未返回任务详情")
        except Exception as e:
            print(f"[SecretShop] UI 播报跳过: {e}")

    @staticmethod
    def _calc_totals(
        refresh_count: int, covenant_count: int, mystic_count: int
    ) -> tuple[int, int, int, int]:
        total_stones = refresh_count * REFRESH_STONE_COST
        covenant_qty = covenant_count * COVENANT_UNIT
        mystic_qty = mystic_count * MYSTIC_UNIT
        total_gold = covenant_count * COVENANT_PRICE + mystic_count * MYSTIC_PRICE
        return total_stones, covenant_qty, mystic_qty, total_gold

    def _notify_purchase(
        self,
        context: Context,
        item_name: str,
        item_color: str,
        refresh_count: int,
        max_refresh: int,
        covenant_count: int,
        mystic_count: int,
    ) -> None:
        _, cov_qty, mys_qty, total_gold = self._calc_totals(
            refresh_count, covenant_count, mystic_count
        )
        self._notify_ui(
            context,
            f'<span style="color:{item_color};"><b>[秘密商店]</b> 购入 <b>{item_name}</b>'
            f" | 已刷 {refresh_count}/{max_refresh} 次"
            f" | 累计：圣约 {covenant_count} 次({cov_qty}个)、神秘 {mystic_count} 次({mys_qty}个)"
            f" | 金币 {total_gold:,}</span>",
        )

    def _notify_progress(
        self,
        context: Context,
        refresh_count: int,
        max_refresh: int,
        covenant_count: int,
        mystic_count: int,
    ) -> None:
        total_stones, cov_qty, mys_qty, total_gold = self._calc_totals(
            refresh_count, covenant_count, mystic_count
        )
        self._notify_ui(
            context,
            f'<span style="color:#455a64;">[秘密商店] 进度 {refresh_count}/{max_refresh} 次'
            f"（耗石 {total_stones}）"
            f" | 圣约 {covenant_count} 次({cov_qty}个) / 神秘 {mystic_count} 次({mys_qty}个)"
            f" | 预计金币 {total_gold:,}</span>",
        )

    @staticmethod
    def _find_legendary_red_boxes(img) -> list[tuple[int, int, int, int]]:
        """
        低开销 HSV 预筛：单次扫描商品图标列，提取满足边缘红色连续性的传说装备候选框。
        常规无红装货架耗时 < 1ms，直接跳过后续全部装备 OCR。
        """
        if img is None or getattr(img, "ndim", 0) < 3:
            return []
        img_h, img_w = img.shape[:2]
        col_x0, col_y0 = 780, 60
        col_x1, col_y1 = min(img_w, 1000), min(img_h, 1020)
        if col_x1 - col_x0 < 80 or col_y1 - col_y0 < 80:
            return []

        col_patch = img[col_y0:col_y1, col_x0:col_x1]
        hsv = cv2.cvtColor(col_patch, cv2.COLOR_BGR2HSV)
        mask_low = cv2.inRange(hsv, (0, 130, 110), (10, 255, 255))
        mask_high = cv2.inRange(hsv, (170, 130, 110), (179, 255, 255))
        red_mask = cv2.bitwise_or(mask_low, mask_high)

        if int(cv2.countNonZero(red_mask)) < 180:
            return []

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11))
        closed = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(
            closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        candidates: list[tuple[int, int, int, int]] = []
        for cnt in contours:
            rx, ry, rw, rh = cv2.boundingRect(cnt)
            if not (65 <= rw <= 190 and 65 <= rh <= 190):
                continue
            sub_mask = red_mask[ry : ry + rh, rx : rx + rw]
            red_pixels = int(cv2.countNonZero(sub_mask))
            ratio = red_pixels / max(1, rw * rh)
            if red_pixels < 220 or not (0.04 <= ratio <= 0.60):
                continue

            # 校验四条边带的红色连续性（至少 2 条边覆盖率 >= 22%，过滤普通红底小图案）
            band = max(8, min(14, rw // 6, rh // 6))
            edges = (
                sub_mask[:band, :],
                sub_mask[-band:, :],
                sub_mask[:, :band],
                sub_mask[:, -band:],
            )
            red_edges = sum(
                1
                for e in edges
                if int(cv2.countNonZero(e)) / max(1, e.shape[0] * e.shape[1]) >= 0.22
            )
            if red_edges < 2:
                continue

            candidates.append((col_x0 + rx, col_y0 + ry, rw, rh))

        candidates.sort(key=lambda b: b[1])
        return candidates

    def _is_equip_row_sold_out(
        self, context: Context, img, icon_box: tuple[int, int, int, int]
    ) -> bool:
        """严格在当前装备行右侧按钮区域内检测售罄，避免邻行状态串扰。"""
        _, iy, _, ih = icon_box
        rx = 1420
        ry = max(0, iy - 8)
        rw = min(440, 1920 - rx)
        rh = min(1080 - ry, ih + 24)
        override = {
            "OCR_ShopRowStatus": {
                "recognition": {
                    "type": "OCR",
                    "param": {
                        "roi": [rx, ry, rw, rh],
                    },
                }
            }
        }
        result = context.run_recognition("OCR_ShopRowStatus", img, override)
        return result is not None and result.hit

    def _detect_85_red_equip(
        self, context: Context, img
    ) -> tuple[bool, str]:
        """
        检测当前货架是否存在未售罄的 85 级传说装备（红装）：
          1. 单次 HSV 预筛商品图标列，无传说红框直接返回（0 次 OCR）
          2. 仅对候选红框的精确局部 ROI 做交叉验证：
             - 左上角小 ROI 命中等级角标 ^85$
             - 或同行右侧小 ROI 整串命中价格 1,400,000
          3. 确认命中后最后再检查该行未售罄
        """
        candidates = self._find_legendary_red_boxes(img)
        if not candidates:
            return False, ""

        for ix, iy, iw, ih in candidates:
            # 先查该图标左上角小 ROI 是否存在 85 等级角标
            lv_x = max(0, ix - 8)
            lv_y = max(0, iy - 8)
            lv_w = min(1920 - lv_x, max(64, iw // 2 + 16))
            lv_h = min(1080 - lv_y, max(54, ih // 2 + 12))
            lv_res = context.run_recognition(
                "OCR_ShopEquipLevel85",
                img,
                {
                    "OCR_ShopEquipLevel85": {
                        "recognition": {
                            "type": "OCR",
                            "param": {"roi": [lv_x, lv_y, lv_w, lv_h]},
                        }
                    }
                },
            )
            matched_reason = ""
            if lv_res is not None and lv_res.hit:
                matched_reason = f"传说红框 + 等级 85 角标 (y={iy})"
            else:
                # 角标漏识时兜底查该行右侧精确价格小 ROI（整串匹配 1,400,000）
                pr_x = 1420
                pr_y = max(0, iy - 12)
                pr_w = min(440, 1920 - pr_x)
                pr_h = min(1080 - pr_y, ih + 36)
                price_res = context.run_recognition(
                    "OCR_ShopEquipRedPrice",
                    img,
                    {
                        "OCR_ShopEquipRedPrice": {
                            "recognition": {
                                "type": "OCR",
                                "param": {"roi": [pr_x, pr_y, pr_w, pr_h]},
                            }
                        }
                    },
                )
                if price_res is not None and price_res.hit:
                    matched_reason = f"传说红框 + 价格 1,400,000 (y={iy})"

            if not matched_reason:
                continue
            if self._is_equip_row_sold_out(context, img, (ix, iy, iw, ih)):
                continue
            return True, matched_reason

        return False, ""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        max_refresh = max(0, int(param.get("max_refresh", 100)))
        buy_covenant = bool(param.get("buy_covenant", True))
        buy_mystic = bool(param.get("buy_mystic", True))
        stop_on_85_red_equip = bool(param.get("stop_on_85_red_equip", True))
        progress_interval = max(1, int(param.get("progress_interval", 5)))
        if max_refresh <= 10:
            progress_interval = 1
        auto_restart_dispatch = bool(param.get("auto_restart_dispatch", True))
        back_to_home = bool(param.get("back_to_home", True))
        buy_offset_x = int(param.get("buy_offset_x", 800))
        buy_offset_y = int(param.get("buy_offset_y", 40))

        print(
            f"[SecretShop] 启动: max_refresh={max_refresh}, "
            f"covenant={buy_covenant}, mystic={buy_mystic}, "
            f"stop_on_85_red_equip={stop_on_85_red_equip}, "
            f"dispatch={auto_restart_dispatch}"
        )
        self._notify_ui(
            context,
            f'<span style="color:#1565c0;"><b>[秘密商店]</b> 启动：目标刷新 {max_refresh} 次'
            f" | 圣约 {'✓' if buy_covenant else '✗'}"
            f" / 神秘 {'✓' if buy_mystic else '✗'}"
            f" / 85红装提醒 {'✓' if stop_on_85_red_equip else '✗'}</span>",
        )

        refresh_count = 0
        covenant_count = 0
        mystic_count = 0
        found_85_red_equip = False
        red_equip_reason = ""
        completed_all = False
        aborted = False
        net_failed = False
        reentries = 0
        max_reentries = 3
        refreshed_img = None
        self._net_guard = _NetGuard(min_interval=2.5)

        # 若从已滚动过的商店直接启动，先清派遣弹窗再上滑回顶，避免手势被弹窗吞掉
        if not context.tasker.stopping:
            if auto_restart_dispatch:
                self._handle_dispatch_popup(context)
            if not context.tasker.stopping:
                context.tasker.controller.post_swipe(1400, 300, 1400, 800, 220).wait()
                time.sleep(0.35)

        try:
            while True:
                if context.tasker.stopping:
                    print("[SecretShop] 收到停止信号，退出循环")
                    break

                try:
                    bought_this_page = {"covenant": False, "mystic": False}

                    # ── 上半屏扫描（前 4 件商品）──
                    img = refreshed_img
                    refreshed_img = None
                    if img is None:
                        img = _screencap(context)
                        if auto_restart_dispatch:
                            _, img = self._handle_dispatch_popup(context, img)
                    if context.tasker.stopping:
                        break
                    # 轻量模板门卫：刷新按钮不可见时才触发断线检测，正常态零 OCR 开销
                    if not _check_visible(context, "Find_ShopRefreshBtn", img):
                        if self._net_guard.check_or_raise(
                            context,
                            img,
                            expected_node="Find_ShopRefreshBtn",
                            force=True,
                        ):
                            continue

                    c_inc, m_inc, ok, top_latest_img = self._scan_and_buy(
                        context,
                        buy_covenant=buy_covenant,
                        buy_mystic=buy_mystic,
                        bought_flags=bought_this_page,
                        auto_restart_dispatch=auto_restart_dispatch,
                        buy_offset_x=buy_offset_x,
                        buy_offset_y=buy_offset_y,
                        img=img,
                    )
                    if c_inc > 0:
                        covenant_count += c_inc
                        self._notify_purchase(
                            context,
                            f"圣约书签 ×{c_inc * COVENANT_UNIT}",
                            "#2e7d32",
                            refresh_count,
                            max_refresh,
                            covenant_count,
                            mystic_count,
                        )
                    if m_inc > 0:
                        mystic_count += m_inc
                        self._notify_purchase(
                            context,
                            f"神秘奖牌 ×{m_inc * MYSTIC_UNIT}",
                            "#7b1fa2",
                            refresh_count,
                            max_refresh,
                            covenant_count,
                            mystic_count,
                        )
                    if not ok:
                        if not context.tasker.stopping:
                            aborted = True
                            print("[SecretShop] 购买未完成（可能金币不足或界面异常），提前结束")
                        break

                    pending_top_red_reason = ""
                    if stop_on_85_red_equip and not context.tasker.stopping:
                        equip_img = top_latest_img
                        if equip_img is None:
                            equip_img = _screencap(context)
                            if auto_restart_dispatch:
                                _, equip_img = self._handle_dispatch_popup(context, equip_img)
                        hit_red, reason = self._detect_85_red_equip(context, equip_img)
                        if hit_red:
                            pending_top_red_reason = reason
                            print(
                                f"[SecretShop] 上半屏发现 85 级传说装备（{reason}），"
                                "先完成本轮下半屏书签扫描再停靠提醒"
                            )

                    if context.tasker.stopping:
                        break

                    # ── 下滑列表露出下半屏（后 2 件商品）──
                    context.tasker.controller.post_swipe(1400, 750, 1400, 250, 220).wait()
                    time.sleep(0.45)

                    if context.tasker.stopping:
                        break

                    img = _screencap(context)
                    if auto_restart_dispatch:
                        _, img = self._handle_dispatch_popup(context, img)
                    if context.tasker.stopping:
                        break
                    if not _check_visible(context, "Find_ShopRefreshBtn", img):
                        if self._net_guard.check_or_raise(
                            context,
                            img,
                            expected_node="Find_ShopRefreshBtn",
                            force=True,
                        ):
                            continue

                    # ── 下半屏扫描 ──
                    c_inc, m_inc, ok, latest_img = self._scan_and_buy(
                        context,
                        buy_covenant=buy_covenant,
                        buy_mystic=buy_mystic,
                        bought_flags=bought_this_page,
                        auto_restart_dispatch=auto_restart_dispatch,
                        buy_offset_x=buy_offset_x,
                        buy_offset_y=buy_offset_y,
                        img=img,
                    )
                    if c_inc > 0:
                        covenant_count += c_inc
                        self._notify_purchase(
                            context,
                            f"圣约书签 ×{c_inc * COVENANT_UNIT}",
                            "#2e7d32",
                            refresh_count,
                            max_refresh,
                            covenant_count,
                            mystic_count,
                        )
                    if m_inc > 0:
                        mystic_count += m_inc
                        self._notify_purchase(
                            context,
                            f"神秘奖牌 ×{m_inc * MYSTIC_UNIT}",
                            "#7b1fa2",
                            refresh_count,
                            max_refresh,
                            covenant_count,
                            mystic_count,
                        )
                    if not ok:
                        if not context.tasker.stopping:
                            aborted = True
                            print("[SecretShop] 购买未完成（可能金币不足或界面异常），提前结束")
                        break

                    if stop_on_85_red_equip and not context.tasker.stopping:
                        equip_img = latest_img
                        if equip_img is None:
                            equip_img = _screencap(context)
                            if auto_restart_dispatch:
                                _, equip_img = self._handle_dispatch_popup(context, equip_img)
                            latest_img = equip_img
                        hit_red, reason = self._detect_85_red_equip(context, equip_img)
                        if hit_red:
                            found_85_red_equip = True
                            red_equip_reason = reason
                            print(f"[SecretShop] 下半屏发现 85 级传说装备（{reason}），停止刷新等待用户操作")
                            self._notify_ui(
                                context,
                                '<span style="color:#d84315;"><b>[秘密商店] 发现 85 级传说装备（下半屏）！'
                                "已停止刷新并停留在当前界面，请在游戏中查看并决定是否购买。</b></span>",
                            )
                            break
                        if pending_top_red_reason:
                            # 滑回上半屏展示目标红装，避免用户还需手动翻页寻找
                            context.tasker.controller.post_swipe(1400, 300, 1400, 800, 220).wait()
                            time.sleep(0.35)
                            found_85_red_equip = True
                            red_equip_reason = pending_top_red_reason
                            print(
                                f"[SecretShop] 已买齐本轮书签并回到上半屏，等待用户处理 85 级传说装备"
                                f"（{pending_top_red_reason}）"
                            )
                            self._notify_ui(
                                context,
                                '<span style="color:#d84315;"><b>[秘密商店] 发现 85 级传说装备（上半屏）！'
                                "已停止刷新并回到上半屏，请在游戏中查看并决定是否购买。</b></span>",
                            )
                            break

                    # ── 判断是否已达刷新上限 ──
                    if refresh_count >= max_refresh:
                        completed_all = True
                        print(f"[SecretShop] 已完成全部 {max_refresh} 次刷新")
                        break

                    if context.tasker.stopping:
                        break

                    # ── 执行刷新（下半屏未发生购买时直接复用当前帧找刷新按钮）──
                    refreshed_img = self._refresh_shop(
                        context, auto_restart_dispatch, initial_img=latest_img
                    )
                    if refreshed_img is None:
                        if not context.tasker.stopping:
                            aborted = True
                            print("[SecretShop] 刷新失败（可能天空石不足或界面异常），提前结束")
                        break

                    refresh_count += 1
                    print(
                        f"[SecretShop] 第 {refresh_count}/{max_refresh} 次刷新完成 "
                        f"(圣约={covenant_count}, 神秘={mystic_count})"
                    )
                    if (
                        refresh_count % progress_interval == 0
                        or refresh_count == max_refresh
                    ):
                        self._notify_progress(
                            context,
                            refresh_count,
                            max_refresh,
                            covenant_count,
                            mystic_count,
                        )
                except _NeedReenterHome:
                    refreshed_img = None
                    reentries += 1
                    if reentries > max_reentries:
                        aborted = True
                        print(f"[SecretShop] 断线重进商店超过上限({max_reentries})，提前结束")
                        break
                    print(
                        f"[SecretShop] 断线重连已回大厅，保留进度"
                        f"(已刷新 {refresh_count}/{max_refresh}, 圣约={covenant_count}, 神秘={mystic_count})，"
                        f"重新进店({reentries}/{max_reentries})..."
                    )
                    if not self._reenter_shop_from_home(context, auto_restart_dispatch):
                        aborted = True
                        print("[SecretShop] 从大厅重新进入秘密商店失败，提前结束")
                        break
                    context.tasker.controller.post_swipe(1400, 300, 1400, 800, 220).wait()
                    time.sleep(0.35)
                    continue
        except _NetRecoveryFailed:
            aborted = True
            net_failed = True
            print("[SecretShop] 网络断线恢复失败，已干净退出")
        finally:
            total_stones, cov_qty, mys_qty, total_gold = self._calc_totals(
                refresh_count, covenant_count, mystic_count
            )
            if found_85_red_equip:
                status_text = "发现 85 级传说装备（已停留在商店）"
                status_color = "#d84315"
            elif context.tasker.stopping:
                status_text = "手动停止"
                status_color = "#616161"
            elif completed_all:
                status_text = "已完成全部刷新"
                status_color = "#1b5e20"
            elif aborted:
                status_text = "资源不足或异常提前结束"
                status_color = "crimson"
            else:
                status_text = "异常中断结束"
                status_color = "crimson"

            print("========== [SecretShop] 结算 ==========")
            print(f"结束状态: {status_text}" + (f" ({red_equip_reason})" if red_equip_reason else ""))
            print(f"刷新次数: {refresh_count}/{max_refresh} 次 (消耗天空石: {total_stones})")
            print(
                f"圣约书签: {covenant_count} 次 ({cov_qty} 个) | "
                f"神秘奖牌: {mystic_count} 次 ({mys_qty} 个)"
            )
            print(f"预计消耗金币: {total_gold:,}")
            print("======================================")

            self._notify_ui(
                context,
                f'<span style="color:{status_color};"><b>[秘密商店结算]</b> {status_text}'
                f" | 已刷 {refresh_count}/{max_refresh} 次（耗石 {total_stones}）"
                f" | 圣约书签 {covenant_count} 次({cov_qty}个)"
                f" | 神秘奖牌 {mystic_count} 次({mys_qty}个)"
                f" | 预计金币 {total_gold:,}</span>",
            )

        if (
            back_to_home
            and not found_85_red_equip
            and not net_failed
            and not context.tasker.stopping
        ):
            self._back_to_home(context)

        return not aborted

    def _reenter_shop_from_home(
        self, context: Context, auto_restart_dispatch: bool
    ) -> bool:
        """断线重连回大厅后重新进入秘密商店。"""
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if auto_restart_dispatch:
                _, img = self._handle_dispatch_popup(context, img)
            if _check_visible(context, "Find_ShopRefreshBtn", img):
                return True
            box = _find_box(context, "OCR_ShopHomeEntry", img)
            if box is not None:
                cx = box[0] + box[2] // 2
                cy = max(20, box[1] + box[3] // 2 - 35)
                context.tasker.controller.post_click(cx, cy).wait()
                time.sleep(1.5)
                continue
            if self._net_guard.check_or_raise(context, img, expected_node="HomeFlag"):
                continue
            time.sleep(0.5)
        return False

    def _handle_dispatch_popup(self, context: Context, img=None) -> tuple[bool, object]:
        """检测并关闭派遣任务完成弹窗，复用传入截图避免无弹窗时的冗余截屏。"""
        handled = False
        cur_img = img
        for _ in range(4):
            if context.tasker.stopping:
                return handled, cur_img
            if cur_img is None:
                cur_img = _screencap(context)
            if not _find_and_click(context, "Find_ShopDispatchRestart", cur_img):
                break
            handled = True
            print("[SecretShop] 检测到派遣完成弹窗，已点击重新开始")
            time.sleep(0.5)
            cur_img = None
        if cur_img is None and not context.tasker.stopping:
            cur_img = _screencap(context)
        return handled, cur_img

    def _is_row_sold_out(
        self, context: Context, img, icon_box: tuple[int, int, int, int]
    ) -> bool:
        """通过动态 ROI OCR 检测该行右侧购买区是否已显示「购买完成 / 售罄 / 0/1」。"""
        rx = min(1900, icon_box[0] + 580)
        ry = max(0, icon_box[1] - 30)
        rw = max(10, min(520, 1920 - rx))
        rh = min(1080 - ry, icon_box[3] + 80)
        override = {
            "OCR_ShopRowStatus": {
                "recognition": {
                    "type": "OCR",
                    "param": {
                        "roi": [rx, ry, rw, rh],
                    },
                }
            }
        }
        result = context.run_recognition("OCR_ShopRowStatus", img, override)
        return result is not None and result.hit

    def _scan_and_buy(
        self,
        context: Context,
        buy_covenant: bool,
        buy_mystic: bool,
        bought_flags: dict,
        auto_restart_dispatch: bool,
        buy_offset_x: int,
        buy_offset_y: int,
        img=None,
    ) -> tuple[int, int, bool, object]:
        """扫描当前屏幕并购买目标书签，返回 (圣约增量, 神秘增量, 是否正常继续, 可复用最新帧)。"""
        covenant_inc = 0
        mystic_inc = 0
        cur_img = _screencap(context) if img is None else img
        frame_dirty = False

        if buy_covenant and not bought_flags["covenant"]:
            box = _find_box(context, "Find_ShopCovenant", cur_img)
            if box is not None:
                if self._is_row_sold_out(context, cur_img, box):
                    print("[SecretShop] 检测到圣约书签已购买/售罄，跳过")
                    bought_flags["covenant"] = True
                else:
                    print("[SecretShop] 发现圣约书签，准备购买")
                    status, post_img = self._buy_item(
                        context, box, buy_offset_x, buy_offset_y, auto_restart_dispatch
                    )
                    if status == "abort":
                        return covenant_inc, mystic_inc, False, None
                    bought_flags["covenant"] = True
                    if status == "bought":
                        covenant_inc += 1
                    if post_img is not None:
                        cur_img = post_img
                        frame_dirty = False
                    else:
                        frame_dirty = True
                        if buy_mystic and not bought_flags["mystic"]:
                            cur_img = _screencap(context)
                            if auto_restart_dispatch:
                                _, cur_img = self._handle_dispatch_popup(context, cur_img)
                            if context.tasker.stopping:
                                return covenant_inc, mystic_inc, False, None
                            frame_dirty = False

        if buy_mystic and not bought_flags["mystic"]:
            box = _find_box(context, "Find_ShopMystic", cur_img)
            if box is not None:
                if self._is_row_sold_out(context, cur_img, box):
                    print("[SecretShop] 检测到神秘奖牌已购买/售罄，跳过")
                    bought_flags["mystic"] = True
                else:
                    print("[SecretShop] 发现神秘奖牌，准备购买")
                    status, post_img = self._buy_item(
                        context, box, buy_offset_x, buy_offset_y, auto_restart_dispatch
                    )
                    if status == "abort":
                        return covenant_inc, mystic_inc, False, None
                    bought_flags["mystic"] = True
                    if status == "bought":
                        mystic_inc += 1
                    if post_img is not None:
                        cur_img = post_img
                        frame_dirty = False
                    else:
                        frame_dirty = True

        return covenant_inc, mystic_inc, True, (None if frame_dirty else cur_img)

    def _buy_item(
        self,
        context: Context,
        icon_box: tuple[int, int, int, int],
        offset_x: int,
        offset_y: int,
        auto_restart_dispatch: bool,
    ) -> tuple[str, object | None]:
        """
        根据商品图标位置偏移点击该行购买按钮，并确认购买弹窗。
        返回 (status, reusable_img):
          - "bought"   : 购买成功（弹窗关闭且商店恢复可操作/该行已售罄）
          - "sold_out" : 明确识别到该行已售罄，跳过继续
          - "abort"    : 未弹出确认窗且非售罄、弹窗无法关闭（可能金币不足）或收到停止信号
        """
        buy_x = icon_box[0] + icon_box[2] // 2 + offset_x
        buy_y = icon_box[1] + icon_box[3] // 2 + offset_y

        confirm_box = None
        last_img = None
        for attempt in range(3):
            if context.tasker.stopping:
                return "abort", None
            if attempt > 0:
                pre_img = _screencap(context)
                if auto_restart_dispatch:
                    _, pre_img = self._handle_dispatch_popup(context, pre_img)
                if context.tasker.stopping:
                    return "abort", None
                confirm_box = _find_box(context, "OCR_ShopBuyConfirm", pre_img)
                if confirm_box is not None:
                    break

            _click_with_jitter(context, buy_x, buy_y)
            time.sleep(0.2)

            for _ in range(5):
                if context.tasker.stopping:
                    return "abort", None
                last_img = _screencap(context)
                if auto_restart_dispatch:
                    _, last_img = self._handle_dispatch_popup(context, last_img)
                if context.tasker.stopping:
                    return "abort", None
                confirm_box = _find_box(context, "OCR_ShopBuyConfirm", last_img)
                if confirm_box is not None:
                    break
                time.sleep(0.15)
            if confirm_box is not None:
                break

        if confirm_box is None:
            if last_img is not None:
                self._net_guard.check_or_raise(
                    context, last_img, expected_node="Find_ShopRefreshBtn", force=True
                )
            if last_img is not None and self._is_row_sold_out(
                context, last_img, icon_box
            ):
                print("[SecretShop] 复检该行已显示售罄，跳过")
                return "sold_out", last_img
            print("[SecretShop] 点击购买未见确认弹窗且未识别到售罄，提前中止以防漏买")
            return "abort", None

        # 弹窗已打开：直接复用已识别的确认按钮坐标点击，再按墙钟超时短轮询验证关闭
        confirm_clicked = False
        pending_box = confirm_box
        confirm_deadline = time.time() + 10.0
        while time.time() < confirm_deadline:
            if context.tasker.stopping:
                return "abort", None
            if pending_box is not None:
                _click_box(context, pending_box)
                pending_box = None
                confirm_clicked = True
                time.sleep(0.35)
            else:
                img = _screencap(context)
                if auto_restart_dispatch:
                    _, img = self._handle_dispatch_popup(context, img)
                if context.tasker.stopping:
                    return "abort", None
                box = _find_box(context, "OCR_ShopBuyConfirm", img)
                if box is not None:
                    _click_box(context, box)
                    confirm_clicked = True
                    time.sleep(0.45)
                else:
                    time.sleep(0.2)

            if not confirm_clicked:
                continue

            for _ in range(4):
                if context.tasker.stopping:
                    return "abort", None
                after_img = _screencap(context)
                if auto_restart_dispatch:
                    _, after_img = self._handle_dispatch_popup(context, after_img)
                if context.tasker.stopping:
                    return "abort", None
                still_box = _find_box(context, "OCR_ShopBuyConfirm", after_img)
                if still_box is not None:
                    pending_box = still_box
                    time.sleep(0.15)
                    break
                # 先查轻量模板刷新按钮（确认弹窗已关闭且商店稳定，可直接复用该帧），未命中再兜底 OCR 售罄状态
                if _check_visible(context, "Find_ShopRefreshBtn", after_img):
                    print("[SecretShop] 购买确认成功")
                    return "bought", after_img
                if self._is_row_sold_out(context, after_img, icon_box):
                    print("[SecretShop] 购买确认成功")
                    time.sleep(0.15)
                    return "bought", None
                if self._net_guard.check_or_raise(
                    context, after_img, expected_node="Find_ShopRefreshBtn"
                ):
                    break
                time.sleep(0.15)

        print("[SecretShop] 购买确认弹窗未消失，尝试关闭弹窗")
        self._net_guard.check_or_raise(
            context, _screencap(context), expected_node="Find_ShopRefreshBtn", force=True
        )
        if not context.tasker.stopping:
            context.tasker.controller.post_press_key(KEY_BACK).wait()
            time.sleep(0.5)
        return "abort", None

    def _refresh_shop(
        self,
        context: Context,
        auto_restart_dispatch: bool,
        initial_img=None,
    ) -> object | None:
        """刷新并等待新货架稳定，成功时返回可用于扫描的截图。"""
        # 取右侧商品列表核心区域，避开左侧立绘、倒计时及右下角转圈。
        shelf_y0, shelf_y1 = 120, 880
        shelf_x0, shelf_x1 = 820, 1800
        changed_threshold = 5.0
        stable_threshold = 1.0

        def _extract_shelf(frame):
            if frame is None or getattr(frame, "ndim", 0) < 2:
                return None
            if frame.shape[0] < shelf_y1 or frame.shape[1] < shelf_x1:
                return None
            return frame[shelf_y0:shelf_y1, shelf_x0:shelf_x1]

        before_shelf = None
        confirm_box = None
        dismissed_stale_confirm = False
        cur_img = initial_img
        open_deadline = time.monotonic() + 15.0
        while time.monotonic() < open_deadline:
            if context.tasker.stopping:
                return None
            if cur_img is None:
                cur_img = _screencap(context)
                if auto_restart_dispatch:
                    _, cur_img = self._handle_dispatch_popup(context, cur_img)
                if context.tasker.stopping:
                    return None

            # 先检查确认弹窗是否已弹出（防止迟到弹窗遮住刷新按钮导致死循环）
            confirm_box = _find_box(context, "Find_ShopRefreshConfirm", cur_img)
            if confirm_box is not None:
                if before_shelf is None and not dismissed_stale_confirm:
                    # 缺少刷新前货架快照时，先关闭残留确认框以重新采集无遮挡基准
                    dismissed_stale_confirm = True
                    confirm_box = None
                    cur_img = None
                    if context.tasker.stopping:
                        return None
                    context.tasker.controller.post_press_key(KEY_BACK).wait()
                    time.sleep(0.35)
                    continue
                break

            refresh_box = _find_box(context, "Find_ShopRefreshBtn", cur_img)
            if refresh_box is None:
                if self._net_guard.check_or_raise(
                    context, cur_img, expected_node="Find_ShopRefreshBtn"
                ):
                    cur_img = None
                    continue
                cur_img = None
                time.sleep(0.4)
                continue

            if before_shelf is None:
                shelf_snap = _extract_shelf(cur_img)
                if shelf_snap is None:
                    cur_img = None
                    time.sleep(0.2)
                    continue
                before_shelf = shelf_snap.copy()
            if context.tasker.stopping:
                return None
            _click_box(context, refresh_box)
            cur_img = None

            time.sleep(0.2)
            for _ in range(6):
                if context.tasker.stopping:
                    return None
                confirm_img = _screencap(context)
                if auto_restart_dispatch:
                    _, confirm_img = self._handle_dispatch_popup(context, confirm_img)
                if context.tasker.stopping:
                    return None
                confirm_box = _find_box(context, "Find_ShopRefreshConfirm", confirm_img)
                if confirm_box is not None:
                    break
                time.sleep(0.15)
            if confirm_box is not None:
                break

        if context.tasker.stopping:
            return None
        if confirm_box is None:
            timeout_img = _screencap(context)
            if context.tasker.stopping:
                return None
            self._net_guard.check_or_raise(
                context, timeout_img, expected_node="Find_ShopRefreshBtn", force=True
            )
            return None
        if before_shelf is None:
            print("[SecretShop] 警告：确认弹窗已打开，缺少刷新前货架截图，停止刷新")
            return None

        _click_box(context, confirm_box)
        confirmed_at = time.monotonic()
        confirm_deadline = confirmed_at + 12.0
        next_confirm_click = confirmed_at + 0.45
        confirm_closed = False
        recovery_extended = False
        previous_shelf = None
        shelf_diff = 0.0
        while time.monotonic() < confirm_deadline:
            if context.tasker.stopping:
                return None
            after_img = _screencap(context)
            if auto_restart_dispatch:
                handled, after_img = self._handle_dispatch_popup(context, after_img)
                if handled:
                    previous_shelf = None
            if context.tasker.stopping:
                return None
            if time.monotonic() >= confirm_deadline:
                break

            still_box = _find_box(context, "Find_ShopRefreshConfirm", after_img)
            if still_box is not None:
                previous_shelf = None
                if not confirm_closed and time.monotonic() >= next_confirm_click:
                    if context.tasker.stopping:
                        return None
                    _click_box(context, still_box)
                    next_confirm_click = time.monotonic() + 0.45
            elif _check_visible(context, "Find_ShopRefreshBtn", after_img):
                confirm_closed = True
                shelf = _extract_shelf(after_img)
                if (
                    shelf is None
                    or shelf.shape != before_shelf.shape
                    or shelf.dtype != before_shelf.dtype
                ):
                    previous_shelf = None
                else:
                    shelf_diff = float(cv2.absdiff(before_shelf, shelf).mean())
                    if shelf_diff < changed_threshold:
                        previous_shelf = None
                    else:
                        if previous_shelf is not None and (
                            float(cv2.absdiff(previous_shelf, shelf).mean())
                            <= stable_threshold
                        ):
                            # 接纳候选帧前确认无断线弹窗遮挡，防止把遮挡帧误判为新货架
                            if self._net_guard.check_or_raise(
                                context,
                                after_img,
                                expected_node="Find_ShopRefreshBtn",
                                force=True,
                            ):
                                previous_shelf = None
                                if not recovery_extended:
                                    confirm_deadline = max(
                                        confirm_deadline, time.monotonic() + 8.0
                                    )
                                    recovery_extended = True
                                continue
                            return after_img
                        previous_shelf = shelf
            else:
                previous_shelf = None
                if self._net_guard.check_or_raise(
                    context, after_img, expected_node="Find_ShopRefreshBtn"
                ):
                    if not recovery_extended:
                        confirm_deadline = max(
                            confirm_deadline, time.monotonic() + 8.0
                        )
                        recovery_extended = True
                    continue
            time.sleep(0.15)

        if context.tasker.stopping:
            return None
        timeout_img = _screencap(context)
        if context.tasker.stopping:
            return None
        self._net_guard.check_or_raise(
            context, timeout_img, expected_node="Find_ShopRefreshBtn", force=True
        )
        if not context.tasker.stopping:
            if confirm_closed:
                print(
                    "[SecretShop] 警告：刷新确认后 12 秒内未检测到稳定的新货架，"
                    f"最近一次货架平均像素差为 {shelf_diff:.2f}，停止刷新"
                )
            else:
                print("[SecretShop] 警告：刷新确认后 12 秒内未恢复商店界面，停止刷新")
        return None

    def _is_at_home(self, context: Context, img) -> bool:
        return _check_visible(context, "HomeFlag", img) or _check_visible(
            context, "OCR_ShopHomeEntry", img
        )

    def _back_to_home(self, context: Context):
        """逐级按返回键并轮询主页标记，防止在主页多按弹出退出窗。"""
        print("[SecretShop] 返回主页...")
        img = _screencap(context)
        if self._is_at_home(context, img):
            return

        for i in range(4):
            if context.tasker.stopping:
                return
            context.tasker.controller.post_press_key(KEY_BACK).wait()
            for _ in range(6):
                if context.tasker.stopping:
                    return
                time.sleep(0.4)
                img = _screencap(context)
                if self._is_at_home(context, img):
                    print("[SecretShop] 已回到主页")
                    return
            print(f"[SecretShop] 第 {i + 1} 次返回未到主页，继续")


# ============================================================
# sanctuary_core — 圣域一键收菜与派遣续派
# ============================================================

@AgentServer.custom_action("sanctuary_core")
class SanctuaryCore(CustomAction):
    """依次收取圣域资源并处理已完成的派遣任务。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        do_dispatch = param.get("do_dispatch", True)
        self._net_guard = _NetGuard(min_interval=2.5)
        buildings = (
            ("do_orbis", "欧勒毕斯之心", "OCR_SanctuaryOrbisEntry", "OCR_SanctuaryOrbisPage",
             ("OCR_SanctuaryOrbisCollect",)),
            ("do_forest", "精灵之森", "OCR_SanctuaryForestEntry", "OCR_SanctuaryForestPage",
             ("OCR_SanctuaryForestHarvestAll", "OCR_SanctuaryForestHarvest")),
            ("do_dispatch", "指挥总部", "OCR_SanctuaryDispatchEntry", "OCR_SanctuaryDispatchPage",
             ("OCR_SanctuaryDispatchRepeat", "OCR_SanctuaryDispatchClaim", "OCR_SanctuaryDispatchDone")),
        )
        completed: set[str] = set()
        reentries = 0
        max_reentries = 2

        try:
            while True:
                if context.tasker.stopping:
                    return False
                try:
                    if not self._enter_sanctuary(context, do_dispatch):
                        print("[Sanctuary] 未能从大厅进入圣域或识别圣域主界面")
                        return False

                    for option, title, entry, page, buttons in buildings:
                        if context.tasker.stopping:
                            return False
                        if not param.get(option, True) or option in completed:
                            continue

                        opened = self._open_building(context, entry, page, do_dispatch)
                        if not opened and option == "do_dispatch" and self._dispatch_unavailable(context):
                            print("[Sanctuary] 圣域主界面未提供指挥总部，跳过派遣")
                            completed.add(option)
                            continue
                        if not opened or not self._collect(context, page, buttons, do_dispatch):
                            print(f"[Sanctuary] {title}未能进入或完成收取")
                            return False
                        completed.add(option)
                        if not self._return_to(context, "OCR_SanctuaryMain", do_dispatch):
                            print(f"[Sanctuary] 未能从{title}返回圣域主界面")
                            return False

                    if param.get("back_to_home", True):
                        if not self._return_to(context, "HomeFlag", do_dispatch):
                            print("[Sanctuary] 未能确认已返回大厅")
                            return False
                    return not context.tasker.stopping
                except _NeedReenterHome:
                    reentries += 1
                    if reentries > max_reentries:
                        print(f"[Sanctuary] 断线重进圣域超过上限({max_reentries})，中止任务")
                        return False
                    print(
                        f"[Sanctuary] 断线重连已回大厅，保留已完成建筑({len(completed)})，"
                        f"重新进入圣域({reentries}/{max_reentries})..."
                    )
                    continue
        except _NetRecoveryFailed:
            print("[Sanctuary] 网络断线恢复失败，已干净退出")
            return False

    def _enter_sanctuary(self, context: Context, do_dispatch: bool) -> bool:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if self._handle_dispatch_popup(context, img, do_dispatch):
                continue
            if self._on_home(context, img):
                if _find_and_click(context, "OCR_SanctuaryLobbyEntry", img):
                    time.sleep(0.8)
                    continue
            elif _check_visible(context, "OCR_SanctuaryMain", img):
                return True
            else:
                if self._net_guard.check_or_raise(context, img, expected_node="OCR_SanctuaryMain"):
                    continue
            time.sleep(0.4)
        return False

    def _open_building(self, context: Context, entry: str, page: str, do_dispatch: bool) -> bool:
        deadline = time.monotonic() + 8
        clicked = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if self._handle_dispatch_popup(context, img, do_dispatch):
                continue
            if clicked and _ocr_text(context, page, img):
                return True
            if _check_visible(context, "OCR_SanctuaryMain", img) and _find_and_click(context, entry, img):
                clicked = True
                time.sleep(0.8)
            else:
                if self._net_guard.check_or_raise(context, img, expected_node=page):
                    continue
                time.sleep(0.4)
        return False

    def _dispatch_unavailable(self, context: Context) -> bool:
        if context.tasker.stopping:
            return False
        img = _screencap(context)
        return (
            _check_visible(context, "OCR_SanctuaryMain", img)
            and _check_visible(context, "OCR_SanctuaryAlchemyEntry", img)
            and not _check_visible(context, "OCR_SanctuaryLegacyWorkshop", img)
            and not _check_visible(context, "OCR_SanctuaryDispatchEntry", img)
            and not _check_visible(context, "OCR_SanctuaryDispatchPopup", img)
        )

    def _handle_dispatch_popup(self, context: Context, img, do_dispatch: bool) -> bool:
        if not _check_visible(context, "OCR_SanctuaryDispatchPopup", img):
            return False

        if not context.tasker.stopping:
            if do_dispatch:
                if not _find_and_click(context, "OCR_SanctuaryDispatchRepeat", img):
                    _find_and_click(context, "OCR_SanctuaryDispatchConfirm", img)
            elif not _find_and_click(context, "OCR_SanctuaryDispatchDismiss", img):
                context.tasker.controller.post_press_key(KEY_BACK).wait()
            time.sleep(0.7)
        return True

    def _collect(self, context: Context, page: str, buttons: tuple[str, ...], do_dispatch: bool) -> bool:
        deadline = time.monotonic() + 20
        idle_since = None
        altar_opened = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if self._handle_dispatch_popup(context, img, do_dispatch):
                idle_since = None
                continue
            if _check_visible(context, "OCR_SanctuaryRewardPopup", img):
                if not _find_and_click(context, "OCR_SanctuaryRewardClose", img):
                    context.tasker.controller.post_press_key(KEY_BACK).wait()
                idle_since = None
                time.sleep(0.7)
                continue

            if not _check_visible(context, page, img):
                idle_since = None
                if self._net_guard.check_or_raise(context, img, expected_node=page):
                    continue
                time.sleep(0.4)
                continue

            for button in buttons:
                if context.tasker.stopping:
                    return False
                if _find_and_click(context, button, img):
                    idle_since = None
                    time.sleep(0.7)
                    break
            else:
                now = time.monotonic()
                if idle_since is None:
                    idle_since = now
                elif now - idle_since >= 1.2:
                    if page == "OCR_SanctuaryForestPage" and not altar_opened:
                        altar_opened = _find_and_click(context, "OCR_SanctuaryForestAltar", img)
                        if altar_opened:
                            idle_since = None
                            time.sleep(0.7)
                            continue
                    return True
                time.sleep(0.4)
        return False

    def _return_to(self, context: Context, target: str, do_dispatch: bool) -> bool:
        deadline = time.monotonic() + 20
        next_back = time.monotonic()
        back_count = 0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if self._handle_dispatch_popup(context, img, do_dispatch):
                next_back = time.monotonic() + 2.5
                continue
            if self._on_home(context, img):
                return target == "HomeFlag"
            if target != "HomeFlag" and _check_visible(context, target, img):
                return True
            if self._net_guard.check_or_raise(context, img, expected_node=target):
                next_back = time.monotonic() + 1.5
                continue
            if img is not None and time.monotonic() >= next_back:
                if back_count >= 4:
                    break
                context.tasker.controller.post_press_key(KEY_BACK).wait()
                back_count += 1
                next_back = time.monotonic() + 2.5
            time.sleep(0.4)
        return False

    def _on_home(self, context: Context, img) -> bool:
        # 大厅背景变化会影响 HomeFlag，补查左右两侧的固定菜单文字。
        return _check_visible(context, "HomeFlag", img) or (
            _check_visible(context, "OCR_SanctuaryLobbyEntry", img)
            and _check_visible(context, "OCR_SanctuaryLobbyEpisode", img)
            and _check_visible(context, "OCR_SanctuaryLobbyArena", img)
        )


# ============================================================
# guild_core — 骑士团日常签到、捐赠、支援与每周领奖
# ============================================================

@AgentServer.custom_action("guild_core")
class GuildCore(CustomAction):
    """骑士团签到、捐赠、援助和每周任务。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        self._net_guard = _NetGuard(min_interval=2.5)
        gold = param.get("do_donate_gold", True)
        proof = param.get("do_donate_proof", True)
        completed: set[str] = set()
        reentries = 0
        max_reentries = 2

        try:
            while True:
                if context.tasker.stopping:
                    return False
                try:
                    if not self._enter_guild(context):
                        return False

                    if "checkin" not in completed:
                        self._check_in(context)
                        completed.add("checkin")

                    for enabled, name, step in (
                        (gold or proof, "捐赠", lambda: self._donate(context, gold, proof)),
                        (param.get("do_aid", True), "援助", lambda: self._aid(context)),
                        (param.get("do_weekly_task", True), "每周任务", lambda: self._weekly(context)),
                    ):
                        if context.tasker.stopping:
                            return False
                        if enabled and name not in completed:
                            if self._back_until(context, "OCR_GuildMain", 3):
                                step()
                                completed.add(name)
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
                        f"[Guild] 断线重连已回大厅，保留已完成步骤({len(completed)})，"
                        f"重新进入骑士团({reentries}/{max_reentries})..."
                    )
                    continue
        except _NetRecoveryFailed:
            print("[Guild] 网络断线恢复失败，已干净退出")
            return False

    def _enter_guild(self, context: Context) -> bool:
        menu_opened = False
        last_entry_click = 0.0
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = _screencap(context)
            on_home = _check_visible(context, "HomeFlag", image)
            if not on_home and (
                _check_visible(context, "OCR_GuildSigninPopup", image)
                or _check_visible(context, "OCR_GuildMain", image)
            ):
                return True
            if on_home or menu_opened:
                now = time.monotonic()
                if now - last_entry_click >= 2.5:
                    entry = context.run_recognition("OCR_GuildLobbyEntry", image)
                    if entry is not None and entry.hit and entry.box:
                        x, y, w, h = entry.box
                        # 侧边菜单的图标位于文字正上方约 45px，点击图标中心更稳妥
                        context.tasker.controller.post_click(
                            x + w // 2, max(120, y + h // 2 - 45)
                        ).wait()
                        last_entry_click = time.monotonic()
                        time.sleep(1.0)
                        continue
                if on_home and not menu_opened:
                    # 大厅总菜单只有图标，确认 HomeFlag 后才使用固定坐标。
                    context.tasker.controller.post_click(1860, 52).wait()
                    menu_opened = True
                    time.sleep(0.8)
                    continue
            else:
                if self._net_guard.check_or_raise(context, image, expected_node="OCR_GuildMain"):
                    continue
            time.sleep(0.4)
        print("[Guild] 未找到骑士团入口或未确认进入骑士团")
        return False

    def _check_in(self, context: Context):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return
            image = _screencap(context)
            if _check_visible(context, "OCR_GuildSigninPopup", image):
                self._settle(context, signin=True)
                return
            if _check_visible(context, "OCR_GuildMain", image) and _find_and_click(
                context, "OCR_GuildSignin", image
            ):
                self._settle(context, signin=True)
                return
            time.sleep(0.4)

    def _donate(self, context: Context, gold: bool, proof: bool):
        init_img = _screencap(context)
        if _check_visible(context, "OCR_GuildActivityEntry", init_img) and not _check_visible(
            context, "OCR_GuildDonateEntry", init_img
        ):
            print("[Guild] 新版骑士团主界面无旧版捐赠入口，跳过捐赠")
            return
        for enabled, name, button, label, row in (
            (gold, "金币", "OCR_GuildDonateGold", "OCR_GuildGoldLabel", "OCR_GuildDonateGoldRow"),
            (proof, "勇气证据", "OCR_GuildDonateProof", "OCR_GuildProofLabel", "OCR_GuildDonateProofRow"),
        ):
            if context.tasker.stopping:
                return
            if not enabled:
                continue
            image = self._donate_page(context)
            if image is None:
                print(f"[Guild] 未确认捐赠页面，跳过{name}捐赠")
                continue
            clicked = _find_and_click(context, button, image)
            if not clicked and _check_visible(context, label, image):
                clicked = _find_and_click(context, row, image)
            if clicked:
                self._settle(context, confirm="OCR_GuildDonateConfirm")
            else:
                print(f"[Guild] 未找到{name}捐赠按钮，跳过")

    def _donate_page(self, context: Context):
        if context.tasker.stopping:
            return None
        image = _screencap(context)
        if _check_visible(context, "OCR_GuildDonatePage", image):
            return image
        if not _check_visible(context, "OCR_GuildMembersPage", image):
            if not self._back_until(context, "OCR_GuildMain", 3):
                return None
            image = _screencap(context)
            if not _find_and_click(context, "OCR_GuildDonateEntry", image):
                image = self._open_page(context, "OCR_GuildMembersEntry", "OCR_GuildMembersPage", image)
                if image is None:
                    return None
            else:
                return self._wait_visible(context, "OCR_GuildDonatePage", 5)
        return self._open_page(context, "OCR_GuildDonateEntry", "OCR_GuildDonatePage", image)

    def _open_activity_modal(self, context: Context):
        """打开新版骑士团「骑士团活动」弹窗（内含资源支援与每周任务）。"""
        image = _screencap(context)
        if _check_visible(context, "OCR_GuildActivityModal", image):
            return image
        entry = context.run_recognition("OCR_GuildActivityEntry", image)
        if entry is not None and entry.hit and entry.box:
            x, y, w, h = entry.box
            context.tasker.controller.post_click(x + w // 2, max(120, y + h // 2 - 35)).wait()
            return self._wait_visible(context, "OCR_GuildActivityModal", 5)
        return None

    def _aid(self, context: Context):
        image = _screencap(context)
        if _check_visible(context, "OCR_GuildActivityEntry", image) or _check_visible(
            context, "OCR_GuildActivityModal", image
        ):
            image = self._open_activity_modal(context)
            if image is not None and not _check_visible(context, "OCR_GuildAidPage", image):
                image = self._open_page(context, "OCR_GuildAidEntry", "OCR_GuildAidPage", image)
        else:
            if not _check_visible(context, "OCR_GuildAidEntry", image):
                image = self._open_page(context, "OCR_GuildMembersEntry", "OCR_GuildMembersPage", image)
            if image is not None:
                image = self._open_page(context, "OCR_GuildAidEntry", "OCR_GuildAidPage", image)
        if image is None:
            print("[Guild] 未确认援助页面，跳过")
            return
        self._click_rows(context, "OCR_GuildAidPage", "OCR_GuildAidSupport", "OCR_GuildAidConfirm")

    def _weekly(self, context: Context):
        image = _screencap(context)
        if _check_visible(context, "OCR_GuildActivityEntry", image) or _check_visible(
            context, "OCR_GuildActivityModal", image
        ):
            image = self._open_activity_modal(context)
            if image is not None and not _check_visible(context, "OCR_GuildWeeklyPage", image):
                image = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", image)
        else:
            image = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", image)
        if image is None:
            print("[Guild] 未确认每周任务页面，跳过")
            return
        if _find_and_click(context, "OCR_GuildWeeklyClaimAll", image):
            self._settle(context)
        self._click_rows(context, "OCR_GuildWeeklyPage", "OCR_GuildWeeklyClaim")

    def _click_rows(self, context: Context, page: str, button: str, confirm: str | None = None):
        attempted = []
        for _ in range(24):
            if context.tasker.stopping:
                return
            image = self._wait_visible(context, page, 2.5)
            if image is None:
                return
            result = context.run_recognition(button, image)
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
                context.tasker.controller.post_click(cx, cy).wait()
                break
            else:
                return
            outcome = self._settle(context, confirm=confirm)
            if outcome == "limit":
                return
            if outcome == "reward":
                # 领取后列表可能重排，当前坐标可能已是下一条。
                attempted.clear()

    def _settle(self, context: Context, confirm: str | None = None, signin: bool = False) -> str:
        outcome = ""
        confirmed = False
        deadline = time.monotonic() + 7
        quiet_until = time.monotonic() + 2.2
        while time.monotonic() < min(deadline, quiet_until):
            if context.tasker.stopping:
                return outcome
            time.sleep(0.35)
            if context.tasker.stopping:
                return outcome
            image = _screencap(context)
            limit = _ocr_text(context, "OCR_GuildLimit", image) if confirm else ""
            if limit:
                print(f"[Guild] {limit}")
                if _find_and_click(context, "OCR_GuildPopupConfirm", image):
                    time.sleep(0.5)
                return "limit"
            if _check_visible(context, "OCR_GuildRewardPopup", image) or (
                signin and _check_visible(context, "OCR_GuildSigninPopup", image)
            ):
                if _find_and_click(context, "OCR_GuildPopupConfirm", image):
                    outcome = "reward"
                    quiet_until = time.monotonic() + 2.2
            elif confirm and not confirmed and _check_visible(context, confirm, image):
                if _find_and_click(context, "OCR_GuildPopupConfirm", image):
                    confirmed = True
                    quiet_until = time.monotonic() + 2.2
            else:
                if self._net_guard.check_or_raise(context, image):
                    quiet_until = time.monotonic() + 2.2
                    continue
            time.sleep(0.15)
        return outcome

    def _open_page(self, context: Context, entry: str, page: str, image):
        if context.tasker.stopping or not _find_and_click(context, entry, image):
            return None
        return self._wait_visible(context, page, 5)

    def _wait_visible(self, context: Context, node: str, timeout: float):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            image = _screencap(context)
            if _check_visible(context, node, image):
                return image
            if self._net_guard.check_or_raise(context, image, expected_node=node):
                continue
            time.sleep(0.4)
        return None

    def _back_until(self, context: Context, target: str, max_presses: int) -> bool:
        for attempt in range(max_presses + 1):
            if context.tasker.stopping:
                return False
            image = _screencap(context)
            if _check_visible(context, target, image):
                return True
            if attempt == max_presses or (target != "HomeFlag" and _check_visible(context, "HomeFlag", image)):
                return False
            if _find_and_click(context, "OCR_GuildActivityClose", image):
                pass
            elif target == "HomeFlag" and _check_visible(context, "OCR_GuildHeader", image):
                context.tasker.controller.post_click(55, 50).wait()
            else:
                context.tasker.controller.post_click_key(KEY_BACK).wait()
            time.sleep(0.5)
            if self._wait_visible(context, target, 2.5) is not None:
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
        self._net_guard = _NetGuard(min_interval=2.5)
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
                if context.tasker.stopping:
                    return False
                if param.get(option, True) is False:
                    continue

                while True:
                    if context.tasker.stopping:
                        return False
                    left_home = True
                    try:
                        msg, left_home = collect(context)
                        print(f"[DailyCollect] {name}：{msg}")
                    except _NeedReenterHome:
                        reentries += 1
                        if reentries > max_reentries:
                            print(f"[DailyCollect] 断线重进超过上限({max_reentries})，中止任务")
                            return False
                        print(
                            f"[DailyCollect] 断线重连已回大厅，重试当前子项「{name}」"
                            f"({reentries}/{max_reentries})..."
                        )
                        continue
                    except _NetRecoveryFailed:
                        raise
                    except Exception as exc:
                        print(f"[DailyCollect] {name}执行失败：{exc}")

                    try:
                        if not self._back_to_home(
                            context,
                            back_first=left_home,
                            check_summon_back=check_summon_back,
                        ):
                            if not context.tasker.stopping:
                                print("[DailyCollect] 未能确认返回大厅")
                            return False
                    except _NeedReenterHome:
                        # 返回大厅途中已通过重连回到大厅，当前子项已完成，直接进入下一项
                        print(f"[DailyCollect] 返回大厅途中触发断线重连，已回到大厅，继续后续子项")
                    break
        except _NetRecoveryFailed:
            print("[DailyCollect] 网络断线恢复失败，已干净退出")
            return False

        return not context.tasker.stopping

    @staticmethod
    def _click_box(context: Context, box, dy: int = 0):
        cx = box[0] + box[2] // 2
        cy = max(20, box[1] + box[3] // 2 + dy)
        context.tasker.controller.post_click(cx, cy).wait()

    def _wait_for(self, context: Context, node: str, timeout: float, *, click=False) -> bool:
        recognize = _find_and_click if click else _check_visible
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if recognize(context, node, img):
                return True
            if self._net_guard.check_or_raise(context, img, expected_node=node):
                continue
            time.sleep(0.25)
        return False

    def _free_summon(self, context: Context) -> tuple[str, bool]:
        if not self._wait_for(context, "OCR_DailySummonEntry", 3.5, click=True):
            return "未找到召唤入口", False
        time.sleep(0.5)

        # 同帧并行判断：已在圣约页则直接进入检测，否则点击左侧圣约召唤页签。
        tab_clicked = False
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return "已停止", True
            img = _screencap(context)
            if _check_visible(context, "OCR_DailyCovenantTitle", img):
                break
            tab_res = context.run_recognition("OCR_DailyCovenantTab", img)
            if tab_res and tab_res.hit and tab_res.box is not None:
                self._click_box(context, tab_res.box)
                tab_clicked = True
                time.sleep(0.55)
                break
            time.sleep(0.25)
        else:
            if not tab_clicked:
                return "未找到圣约召唤页签", True

        # 同帧识别免费态与付费态：看到付费单抽立即跳过，不再空等。
        deadline = time.monotonic() + 4.5
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return "已停止", True
            img = _screencap(context)
            if _check_visible(context, "OCR_DailyCovenantTitle", img):
                free_res = context.run_recognition("OCR_DailyFreeSingle", img)
                if free_res and free_res.hit and free_res.box is not None:
                    self._click_box(context, free_res.box)
                    time.sleep(0.6)
                    return self._finish_summon(context), True
                if _check_visible(context, "OCR_DailyPaidSingle", img):
                    return "确认无免费单抽，跳过", True
            time.sleep(0.25)
        return "未检测到可用的免费单抽，跳过", True

    def _finish_summon(self, context: Context) -> str:
        deadline = time.monotonic() + 20.0
        confirmed = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return "已停止"
            img = _screencap(context)
            if _check_visible(context, "OCR_DailySummonCost", img):
                return "出现消耗提示，跳过"
            if _check_visible(context, "OCR_DailyFreeSummonPrompt", img):
                if not confirmed:
                    confirmed = _find_and_click(context, "OCR_DailyDialogConfirm", img)
            elif (_check_visible(context, "OCR_DailySummonResult", img)
                  and _find_and_click(context, "OCR_DailyDialogConfirm", img)):
                time.sleep(0.5)
                return "已确认召唤结果"
            elif _find_and_click(context, "OCR_DailySummonBack", img):
                time.sleep(0.5)
                return "已确认召唤结果"
            elif _find_and_click(context, "OCR_DailySummonSkip", img):
                pass
            elif _find_and_click(context, "OCR_DailySummonTap", img):
                pass
            elif not _check_visible(context, "OCR_DailyCovenantTitle", img):
                if _check_visible(context, "Find_DailyHome", img):
                    return "已回大厅，未检测到召唤结果"
                if _check_visible(context, "OCR_DailyDialogConfirm", img):
                    return "未识别到免费确认，跳过"
                if _find_and_click(context, "OCR_DailySummonResultConfirm", img):
                    time.sleep(0.5)
                    return "已确认召唤结果"
                if self._net_guard.check_or_raise(context, img):
                    continue
            time.sleep(0.5)
        return "未确认召唤结果"

    def _reputation(self, context: Context) -> tuple[str, bool]:
        entered = False
        menu_opened = False
        for attempt in range(2):
            if context.tasker.stopping:
                return "已停止", menu_opened
            context.tasker.controller.post_click(*self.QUICK_MENU).wait()
            time.sleep(0.45)
            deadline = time.monotonic() + 1.8
            while time.monotonic() < deadline:
                if context.tasker.stopping:
                    return "已停止", True
                res = context.run_recognition("OCR_DailyReputationEntry", _screencap(context))
                if res and res.hit and res.box is not None:
                    menu_opened = True
                    self._click_box(context, res.box, dy=-45)
                    entered = True
                    break
                time.sleep(0.25)
            if entered:
                break
        if not entered:
            return "未找到声望/成就入口", menu_opened

        if not self._wait_for(context, "OCR_DailyReputationPage", 4.5):
            return "未确认进入声望/成就页面", True
        time.sleep(0.35)

        claimed = False
        # 新版成就页左侧为 5 个纯图标页签，直接按顺序检查；免去多次大 ROI 文字页签空扫。
        for idx, (tx, ty) in enumerate(self.REPUTATION_ICON_TABS):
            if context.tasker.stopping:
                return "已停止", True
            if idx > 0:
                context.tasker.controller.post_click(tx, ty).wait()
                time.sleep(0.35)
            if self._claim_reputation_page(context):
                claimed = True
        return ("已领取可领奖励" if claimed else "确认无可领取奖励"), True

    def _claim_reputation_page(self, context: Context) -> bool:
        if context.tasker.stopping:
            return False
        claimed = False
        img = _screencap(context)
        if not _check_visible(context, "OCR_DailyReputationClaim", img):
            return False
        if _find_and_click(context, "OCR_DailyReputationClaimAll", img):
            if self._wait_reward_popup(context, 2.5):
                claimed = self._finish_rewards(context) or True

        for _ in range(10):
            if context.tasker.stopping:
                break
            img = _screencap(context)
            if not _find_and_click(context, "OCR_DailyReputationClaim", img):
                break
            claimed = True
            if not self._finish_rewards(context):
                break
        return claimed

    def _wait_reward_popup(self, context: Context, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if (_check_visible(context, "OCR_DailyRewardPopup", img)
                    or _check_visible(context, "OCR_DailyRewardTap", img)
                    or _check_visible(context, "OCR_DailyDialogConfirm", img)):
                return True
            time.sleep(0.25)
        return False

    def _mail(self, context: Context) -> tuple[str, bool]:
        context.tasker.controller.post_click(*self.MAIL_ICON).wait()
        deadline = time.monotonic() + 4.5
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return "已停止", True
            img = _screencap(context)
            if _check_visible(context, "OCR_DailyMailEmpty", img):
                return "暂无可领取邮件，跳过", True
            claim_res = context.run_recognition("OCR_DailyMailClaimAll", img)
            if claim_res and claim_res.hit and claim_res.box is not None:
                self._click_box(context, claim_res.box)
                handled = self._finish_rewards(context)
                return ("已处理全部领取" if handled else "已点击全部领取（未见新弹窗）"), True
            if self._net_guard.check_or_raise(context, img, expected_node="OCR_DailyMailReady"):
                continue
            time.sleep(0.25)
        return "未确认进入邮箱或无全部领取按钮，跳过", True

    def _pet_gift(self, context: Context) -> tuple[str, bool]:
        context.tasker.controller.post_click(*self.PET_AREA).wait()
        if not self._wait_for(context, "OCR_DailyPetGift", 1.0):
            if context.tasker.stopping:
                return "已停止", False
            if not _check_visible(context, "Find_DailyHome", _screencap(context)):
                return "未检测到宠物礼物", True
            context.tasker.controller.post_click(*self.QUICK_MENU).wait()
            if not self._wait_for(context, "OCR_DailyPetGiftEntry", 1.0, click=True):
                return "未检测到宠物礼物", True
            if not self._wait_for(context, "OCR_DailyPetGift", 2.5):
                return "未确认宠物礼物弹窗", True

        if not self._wait_for(context, "OCR_DailyPetClaim", 2.0, click=True):
            return "未检测到可领取的宠物礼物", True
        handled = self._finish_rewards(context)
        return ("已处理礼物领取" if handled else "已点击礼物领取（未见新弹窗）"), True

    def _finish_rewards(self, context: Context) -> bool:
        # 领取后可能先弹确认，再弹奖励结果；返回是否真实关闭过弹窗。
        time.sleep(0.5)
        deadline = time.monotonic() + 4.5
        quiet_frames = 0
        handled = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            img = _screencap(context)
            if _check_visible(context, "OCR_DailyRewardPopup", img):
                quiet_frames = 0
                handled = True
                if not _find_and_click(context, "OCR_DailyDialogConfirm", img):
                    _find_and_click(context, "OCR_DailyRewardTap", img)
            elif _find_and_click(context, "OCR_DailyRewardTap", img):
                quiet_frames = 0
                handled = True
            else:
                quiet_frames += 1
                if quiet_frames >= 2:
                    return handled
            time.sleep(0.3)
        return handled

    def _back_to_home(
        self,
        context: Context,
        *,
        back_first: bool = True,
        check_summon_back: bool = False,
    ) -> bool:
        if back_first:
            if check_summon_back and _find_and_click(context, "OCR_DailySummonBack", _screencap(context)):
                time.sleep(0.4)
            else:
                context.tasker.controller.post_click_key(KEY_BACK).wait()
                time.sleep(0.35)

        for attempt in range(6):
            deadline = time.monotonic() + (1.8 if attempt else 1.2)
            while time.monotonic() < deadline:
                if context.tasker.stopping:
                    return False
                img = _screencap(context)
                if (_check_visible(context, "Find_DailyHome", img)
                        and not _check_visible(context, "OCR_DailyHomeOverlay", img)):
                    time.sleep(0.25)
                    return True
                if self._net_guard.check_or_raise(context, img, expected_node="Find_DailyHome"):
                    continue
                time.sleep(0.25)
            if context.tasker.stopping:
                return False
            if attempt < 5:
                if check_summon_back and _find_and_click(context, "OCR_DailySummonBack", _screencap(context)):
                    time.sleep(0.4)
                else:
                    context.tasker.controller.post_click_key(KEY_BACK).wait()
                    time.sleep(0.35)
        return False
