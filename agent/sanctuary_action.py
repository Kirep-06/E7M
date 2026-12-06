import gc
import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent_common import KEY_BACK, _ControllerActionFailed, _parse_param, _sent, safe_return_home
from network_recovery import _NeedReenterHome, _NetGuard, _NetRecoveryFailed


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
        succeeded = controller_failed = False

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
                    succeeded = not context.tasker.stopping
                    return succeeded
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
            controller_failed = isinstance(exc, _ControllerActionFailed)
            print(f"[Sanctuary] 页面恢复或操作失败：{exc}")
            return False
        finally:
            if not succeeded and not controller_failed and not context.tasker.stopping:
                safe_return_home(context)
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
                self._net_guard.mark_progress()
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
                self._net_guard.mark_progress()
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

            self._net_guard.mark_progress()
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
                self._net_guard.mark_progress()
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
