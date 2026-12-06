import json
import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from weak_net import ActionOutcome, Frame, Session


KEY_BACK = 4  # Android 返回键 keyevent


def _parse_param(custom_action_param) -> dict:
    return _decode_param(custom_action_param, strict=False)


def parse_strict_param(raw_param) -> dict:
    return _decode_param(raw_param, strict=True)


def _decode_param(raw_param, *, strict: bool) -> dict:
    if isinstance(raw_param, str):
        if strict:
            raw_param = raw_param.strip() or None
        if raw_param is not None:
            try:
                raw_param = json.loads(raw_param)
            except json.JSONDecodeError as error:
                if not strict:
                    return {}
                raise ValueError(f"custom_action_param 不是合法 JSON：{error.msg}") from error
    if isinstance(raw_param, dict):
        return raw_param
    if raw_param is None or not strict:
        return {}
    raise ValueError("custom_action_param 必须为 JSON 对象")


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


def _check_visible(context: Context, node_name: str, image) -> bool:
    """检查识别节点是否命中。"""
    result = context.run_recognition(node_name, image)
    return result is not None and result.hit


def safe_return_home(context: Context, *, max_steps=6, step_wait=0.45, blocked_nodes=()) -> bool:
    """仅用返回键尝试回到主页，最多按键 max_steps 次。"""
    try:
        for step in range(max_steps + 1):
            if context.tasker.stopping:
                return False
            image = _screencap(context)
            if image is None:
                return False
            if _check_visible(context, "HomeFlag", image):
                return True
            if any(_check_visible(context, node, image) for node in blocked_nodes):
                return False
            if step == max_steps or context.tasker.stopping:
                return False
            cancel_box = _find_box(context, "Find_ExitGameCancel", image)
            if cancel_box is not None:
                x, y, w, h = cancel_box
                if not context.tasker.controller.post_click(x + w // 2, y + h // 2).wait().succeeded:
                    return False
            elif not context.tasker.controller.post_click_key(KEY_BACK).wait().succeeded:
                return False
            deadline = time.monotonic() + step_wait
            while True:
                if context.tasker.stopping:
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(0.05, remaining))
    except Exception:
        return False
    return False


@AgentServer.custom_action("safe_return_home")
class SafeReturnHome(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        returned_home = safe_return_home(
            context,
            max_steps=param.get("max_steps", 6),
            step_wait=param.get("step_wait", 0.45),
            blocked_nodes=param.get("blocked_nodes", ()),
        )
        # on_error 中即使已回到主页，原任务仍应失败。
        return not param.get("fail_after_return", True) and returned_home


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
