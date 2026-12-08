from dataclasses import dataclass

from agent.core.config import bool_param, int_param
from agent.core.weak_net import ActionOutcome, PendingOperation

from .helpers import BattleError, BattleStopped
from .resources import _BattleResources
from .round import _BattleRound
from .session import BattleSession


@dataclass(frozen=True)
class BattleOptions:
    max_runs: int
    refill_mode: str
    stop_on_full_bag: bool

    @classmethod
    def from_param(cls, param: dict):
        max_runs = int_param(param.get("max_runs", 1), "max_runs", 0)
        refill_mode = str(param.get("refill_mode", "none")).strip().lower()
        if refill_mode not in ("none", "leif", "skystone"):
            raise ValueError("refill_mode 必须为 none、leif 或 skystone")
        # 0 使用保底上限，避免任务无限占用设备。
        return cls(
            max_runs or 100,
            refill_mode,
            bool_param(param.get("stop_on_full_bag", True), "stop_on_full_bag"),
        )


@dataclass
class LaunchState:
    target: str
    before: tuple | None
    evidence: dict
    kind = "开战"


class RepeatedBattle(_BattleRound, _BattleResources):
    """调用方负责确认关卡和队伍准备页，底座负责开战、计数与结算。"""

    blocker_check_seconds = 25.0
    field_check_seconds = 5.0
    round_timeout_per_run = 600
    refill_extend_seconds = 600
    settlement_extend_seconds = 60
    max_extra_timeout = 600

    def __init__(self, session: BattleSession, options: BattleOptions):
        self.ui = session
        self.options = options
        self.completed = 0
        self._start_node = None
        self._reverify_start = None
        self._retry_prepare_nodes = ()
        self._retry_returns = 0
        self._round_won = False
        self._round_returned = False
        self._next_debit_check = 0.0
        self._auto_recovery_count = 0

    def run(self, prepare, start_node, returned_node, *, retry_prepare_nodes=(), reverify_start=None):
        """prepare 返回已验证的准备页截图，returned_node 识别离开结算后的页面。"""
        self._reverify_start = reverify_start
        try:
            self._run(prepare, start_node, returned_node, retry_prepare_nodes)
        except BattleStopped as stopped:
            if self.ui.pending is not None:
                raise BattleError("仍有未决操作，无法确认战斗已停止") from stopped
            raise
        finally:
            if isinstance(self.ui.pending, PendingOperation):
                print(self.ui.pending.log())

    def _run(self, prepare, start_node, returned_node, retry_prepare_nodes=()):
        self._start_node = start_node
        self._retry_prepare_nodes = tuple(retry_prepare_nodes)
        retry_intent = None
        self._retry_returns = 0
        deferred_until = None
        while self.completed < self.options.max_runs:
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if retry_intent is None:
                image = prepare()
                launch_node = start_node
            else:
                launch_node, image = retry_intent

            self._round_won = False
            self._round_returned = False
            if self._launch(launch_node, image) is ActionOutcome.DEFERRED:
                if deferred_until is None:
                    deferred_until = self.ui.clock() + 12
                elif self.ui.clock() >= deferred_until:
                    raise BattleError("未能复核开战按钮")
                self.ui.sleep(0.25)
                continue
            deferred_until = None
            try:
                count, result_image = self._wait_round(launch_node, returned_node)
            except BattleStopped as stopped:
                if stopped.completed > 0:
                    self.completed += stopped.completed
                    print(f"[Battle] 中断前已确认结算 {self.completed}/{self.options.max_runs} 场")
                raise
            if count is None:
                self._retry_returns += 1
                if self._retry_returns >= 3:
                    raise BattleError("连续多次点击重新进行后均返回准备战斗页，停止连刷")
                retry_intent = None
                continue
            self.completed += count
            print(f"[Battle] 已确认结算 {self.completed}/{self.options.max_runs} 场")

            # 重新开战后再次战败，仍可能延续同一串回退。
            if self._round_won or launch_node == "OCR_BattleRetry":
                self._retry_returns = 0
            retry_intent = None
            if self._round_returned:
                self._retry_returns = 0
                continue
            if self.completed < self.options.max_runs:
                if self.ui.recognize("OCR_BattleRetry", result_image):
                    # 保存分辨本轮按钮所用的帧，实际发送前仍需通过帧门禁。
                    retry_intent = "OCR_BattleRetry", result_image
                    continue
            self._retry_returns = 0
            self._finish_settlement(returned_node)

    def _launch(self, node, image):
        if self.ui.pending is not None:
            raise BattleError("上一次开战结果未核实")
        refresh = node == "OCR_BattleRetry" and not self.ui.screen.is_current(image)
        stamina = self._read_stamina(image) if not refresh and node != "OCR_RiftResume" else None
        allowed = self._reverify_start if node == self._start_node else None
        outcome = self.ui.dispatch_click(node, image, refresh=refresh, allowed=allowed)
        if outcome is ActionOutcome.DEFERRED:
            return outcome
        self.ui.pending = LaunchState(node, stamina, {"发送成功": outcome is ActionOutcome.DISPATCHED})
        self._next_debit_check = self.ui.clock()
        return outcome

    def _resolve_pending(self, status, evidence):
        if isinstance(self.ui.pending, PendingOperation):
            self.ui.pending.status = status
            self.ui.pending.evidence["界面"] = evidence
        self.ui.pending = None
