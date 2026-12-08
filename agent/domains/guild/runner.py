import gc

from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.action_lifecycle import run_session_action
from agent.core.agent_common import _ControllerActionFailed, _parse_param, safe_return_home
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed

from .aid import _GuildAid
from .rewards import _GuildRewards


class _GuildRun(_GuildAid, _GuildRewards):
    """骑士团签到、援助和每周任务。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        from agent.core.weak_net import FrameSession

        self._frames = FrameSession(context, _ControllerActionFailed)
        self._net_guard = self._frames.net
        self._request_attempted = False
        self._entry_cleanup_failed = False

        def execute():
            while True:
                if context.tasker.stopping:
                    return False
                try:
                    try:
                        entered = self._enter_guild(context)
                    except _NetRecoveryFailed:
                        self._entry_cleanup_failed = self._cleanup_failed_entry(context)
                        raise
                    if not entered:
                        self._entry_cleanup_failed = self._cleanup_failed_entry(context)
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
                                if self._visible(frame, "OCR_GuildMain"):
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
                        succeeded = self._back_until(context, "HomeFlag", 6)
                    else:
                        succeeded = self._back_until(context, "OCR_GuildMain", 3)
                    return succeeded
                except _NeedReenterHome:
                    self._net_guard.require_budget()
                    print("[Guild] 断线重连已回大厅，重新进入骑士团，检查签到、支援和奖励")
                    continue

        def fallback_home(succeeded, error):
            if not succeeded and not isinstance(error, _ControllerActionFailed) and not context.tasker.stopping:
                if not self._entry_cleanup_failed:
                    safe_return_home(context)
            return True

        def cleanup():
            self._frames.clear()
            self._frames = self._net_guard = None
            gc.collect()

        return run_session_action(
            execute, errors=(_NetRecoveryFailed, _ControllerActionFailed),
            on_error=lambda exc: print(f"[Guild] 页面恢复或操作失败：{exc}"),
            fallback_home_policy=fallback_home, cleanup=cleanup,
        )
