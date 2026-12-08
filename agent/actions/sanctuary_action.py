import gc
import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.action_lifecycle import run_session_action
from agent.core.navigation import is_at_home
from agent.core.agent_common import KEY_BACK, _ControllerActionFailed, _parse_param, _sent, safe_return_home
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.polling import recover_after_miss, reenter_from_home


@AgentServer.custom_action("sanctuary_core")
class SanctuaryCore(CustomAction):
    def run(self, context, argv):
        return _SanctuaryRun().run(context, argv)


class _SanctuaryRun:
    """收取精灵之森已完成的资源。"""

    _FOREST_SLOT_RE = re.compile(r"(?:企[鹅鵝]|精[灵靈]之泉|魔[罗羅]戈拉|\d{1,3}:\d{2}:\d{2})")

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        from agent.core.weak_net import FrameSession

        self._frames = FrameSession(context, _ControllerActionFailed)
        self._net_guard = self._frames.net

        def execute():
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
                    succeeded = not context.tasker.stopping
                    return succeeded
                except _NeedReenterHome:
                    self._net_guard.require_budget()
                    print("[Sanctuary] 断线重连已回大厅，重新进入圣域，检查可收取资源")
                    continue

        def fallback_home(succeeded, error):
            if not succeeded and not isinstance(error, _ControllerActionFailed) and not context.tasker.stopping:
                safe_return_home(context)
            return True

        def cleanup():
            self._frames.clear()
            self._frames = self._net_guard = None
            gc.collect()

        return run_session_action(
            execute, errors=(_NetRecoveryFailed, _ControllerActionFailed),
            on_error=lambda exc: print(f"[Sanctuary] 页面恢复或操作失败：{exc}"),
            fallback_home_policy=fallback_home, cleanup=cleanup,
        )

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
                    if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryLobbyEntry")):
                        last_click = time.monotonic()
                        time.sleep(0.35)
                        continue
                else:
                    if missing_since is None:
                        missing_since = frame.captured_at
                    elif recover_after_miss(
                        self._frames, frame, elapsed=frame.captured_at - missing_since, miss_threshold=3.0,
                        can_recover=lambda: True, on_returned_home=reenter_from_home, expected_node="OCR_SanctuaryMain",
                    ):
                        missing_since = None
                        continue
            elif self._on_home(frame):
                self._net_guard.mark_progress()
                missing_since = None
                if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryLobbyEntry")):
                    clicked_entry = True
                    last_click = time.monotonic()
                    time.sleep(0.35)
                    continue
            elif self._frames.visible(frame, "OCR_SanctuaryMain"):
                return frame
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif recover_after_miss(
                    self._frames, frame, elapsed=frame.captured_at - missing_since, miss_threshold=1.5,
                    can_recover=lambda: True, on_returned_home=reenter_from_home, expected_node="OCR_SanctuaryMain",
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
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            if reuse_frame is not None:
                frame = reuse_frame
                reuse_frame = None
                if _sent(self._frames.dispatch_node(frame, entry)):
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
                self._net_guard.mark_progress()
                return frame
            now = frame.captured_at
            if (not clicked_entry or now - last_click >= 2.0) and self._frames.visible(frame, "OCR_SanctuaryMain"):
                missing_since = None
                if _sent(self._frames.dispatch_node(frame, entry)):
                    clicked_entry = True
                    last_click = time.monotonic()
                    time.sleep(0.3)
                    continue
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif recover_after_miss(
                    self._frames, frame, elapsed=frame.captured_at - missing_since, miss_threshold=1.5,
                    can_recover=lambda: True, on_returned_home=reenter_from_home, expected_node=page,
                ):
                    missing_since = None
                    continue
            time.sleep(0.15)
        return None

    def _collect(self, context: Context, initial_frame=None):
        page = "OCR_SanctuaryForestPage"
        deadline = time.monotonic() + 20
        harvested = False
        saw_slots = False
        occluded_since = None
        last_dismiss = 0.0
        dismiss_count = 0
        idle_frames = 0
        idle_since = None
        missing_since = None
        reuse_frame = initial_frame if self._frames.is_current(initial_frame) else None

        def scan_harvest(check):
            result = self._frames.recognize(check, "OCR_SanctuaryForestHarvest")
            slots_visible = bool(
                result and any(
                    item and item.text and self._FOREST_SLOT_RE.search(item.text)
                    for item in (result.all_results or ())
                )
            )
            if result and result.hit:
                match = min(
                    (item for item in (result.filtered_results or (result.best_result,)) if item and item.box),
                    key=lambda item: re.match(r"^(?:[一1]?[键鍵]|全部)", item.text) is None,
                    default=None,
                )
                return (match.box if match else None), slots_visible
            return None, slots_visible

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
                    occluded_since = None
                    missing_since = None
                    if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryRewardClose")):
                        last_dismiss = time.monotonic()
                        time.sleep(0.3)
                    else:
                        time.sleep(0.15)
                    continue
                on_page = self._frames.visible(frame, page)

            if not on_page:
                idle_frames = 0
                idle_since = None
                occluded_since = None
                if not harvested and self._frames.visible(frame, "OCR_SanctuaryRewardPopup"):
                    missing_since = None
                    if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryRewardClose")):
                        harvested = True
                        last_dismiss = time.monotonic()
                        time.sleep(0.3)
                    else:
                        time.sleep(0.15)
                    continue
                if missing_since is None:
                    missing_since = frame.captured_at
                elif recover_after_miss(
                    self._frames, frame, elapsed=frame.captured_at - missing_since, miss_threshold=1.2,
                    can_recover=lambda: True, on_returned_home=reenter_from_home, expected_node=page,
                ):
                    missing_since = None
                    continue
                time.sleep(0.15)
                continue

            self._net_guard.mark_progress()
            missing_since = None
            if context.tasker.stopping:
                return None
            box, slots_visible = scan_harvest(frame)
            if slots_visible:
                saw_slots = True
                occluded_since = None
                dismiss_count = 0
            if box is not None:
                if _sent(self._frames.dispatch_box(frame, box, max_age=None)):
                    harvested = True
                    last_dismiss = time.monotonic()
                    idle_frames = 0
                    idle_since = None
                time.sleep(0.3)
                continue
            now = frame.captured_at
            if harvested and saw_slots and not slots_visible:
                # 领奖弹窗或动画遮挡右侧栏位时，先收起弹窗并等待栏位重新露出，避免漏领后续栏位。
                idle_frames = 0
                idle_since = None
                if occluded_since is None:
                    occluded_since = now
                if now - occluded_since < 4.5 and dismiss_count < 4:
                    if _sent(self._frames.dispatch_node(frame, "OCR_SanctuaryRewardClose")):
                        dismiss_count += 1
                        last_dismiss = time.monotonic()
                        time.sleep(0.3)
                        continue
                    if now - last_dismiss >= 0.7:
                        if _sent(self._frames.dispatch_key(frame, "post_press_key", KEY_BACK)):
                            dismiss_count += 1
                            last_dismiss = time.monotonic()
                            time.sleep(0.3)
                            continue
                    time.sleep(0.15)
                    continue
            idle_frames += 1
            if idle_since is None:
                idle_since = now
            if (
                (not harvested and idle_frames >= 2)
                or (harvested and saw_slots and slots_visible and idle_frames >= 2)
                or (harvested and idle_frames >= 2 and now - idle_since >= 0.8)
            ):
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

        def back(frame):
            return _sent(self._frames.dispatch_key(frame, "post_press_key", KEY_BACK))

        if initial_page is not None and self._frames.is_current(initial_frame):
            if initial_page == target and self._frames.is_fresh(initial_frame):
                return True
            if initial_page in exit_pages and initial_page != target and back(initial_frame):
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
                    self._net_guard.budget.unproductive += 1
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
                self._net_guard.mark_progress()
                missing_since = None
                if page != last_back_page or now >= next_back:
                    if back_count >= 4:
                        break
                    if back(frame):
                        back_count += 1
                        last_back_page = page
                        next_back = time.monotonic() + 2.5
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif recover_after_miss(
                    self._frames, frame, elapsed=frame.captured_at - missing_since, miss_threshold=2.0,
                    can_recover=lambda: True, on_returned_home=reenter_from_home, expected_node=target,
                ):
                    missing_since = None
                    continue
            time.sleep(0.2)
        return False

    def _on_home(self, frame) -> bool:
        # 大厅背景变化会影响 HomeFlag，补查左右两侧的固定菜单文字。
        return is_at_home(self._frames, frame, text_fallback=(
            "OCR_SanctuaryLobbyEntry", "OCR_SanctuaryLobbyEpisode", "OCR_SanctuaryLobbyArena",
        ))
