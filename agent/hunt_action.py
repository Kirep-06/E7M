import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from battle_common import (
    BattleError,
    BattleOptions,
    BattleSession,
    BattleStopped,
    RepeatedBattle,
    bool_param,
    int_param,
    parse_strict_param,
)


HUNT_NAMES = {
    "wyvern": "双足飞龙",
    "golem": "魔像",
    "banshee": "报丧妖",
    "azimanak": "阿吉玛纳克",
    "caides": "凯戴斯",
}


class HuntPreparation:
    def __init__(self, session: BattleSession, hunt_name: str, stage: int):
        self.ui = session
        name = re.escape(hunt_name)
        stage_label = rf"(?:第?\s*{stage}\s*阶段|阶段\s*{stage})"
        separator = r"\s*[-·:：]?\s*"
        self.patterns = {
            "OCR_HuntTypeEntry": rf"^{name}$",
            "OCR_HuntTypeTitle": rf"^{name}(?:{separator}(?:第?\s*\d+\s*阶段|阶段\s*\d+))?$",
            "OCR_HuntStageRow": rf"^(?:{stage_label}|{stage})$",
            "OCR_HuntStageTitle": rf"^(?:{name}{separator})?{stage_label}$",
        }

    def _match(self, node, image):
        return self.ui.recognize(node, image, {
            node: {"recognition": {"type": "OCR", "param": {"expected": self.patterns[node]}}}
        })

    def prepare(self):
        type_clicks = 0
        type_click_at = 0.0
        stage_clicks = 0
        stage_click_at = 0.0
        prepare_clicks = 0
        prepare_click_at = 0.0
        scrolls = 0
        for image in self.ui.frames(60):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if self.ui.recognize("HomeFlag", image):
                raise BattleError("已离开讨伐界面并返回主页")
            now = time.monotonic()
            if not self._match("OCR_HuntTypeTitle", image):
                if type_clicks < 2 and now - type_click_at >= 3.0 and self.ui.recognize("OCR_HuntList", image):
                    match = self._match("OCR_HuntTypeEntry", image)
                    if match is not None and match.box is not None:
                        self.ui.run_action("HuntClickType", match.box)
                        type_clicks += 1
                        type_click_at = now
                        self.ui.sleep(0.8)
                continue

            if self._match("OCR_HuntStageTitle", image):
                if self.ui.recognize("OCR_HuntStartButton", image):
                    return image
                if prepare_clicks < 2 and now - prepare_click_at >= 3.0:
                    if self.ui.click("OCR_HuntPrepareButton", image):
                        prepare_clicks += 1
                        prepare_click_at = now
                        self.ui.sleep(0.8)
                        continue

            if prepare_clicks > 0 and now - prepare_click_at < 3.0:
                continue
            if stage_clicks > 0 and now - stage_click_at < 3.0:
                continue
            if not self.ui.recognize("OCR_HuntStageList", image):
                continue
            row = self._match("OCR_HuntStageRow", image)
            if row is not None and row.box is not None:
                if stage_clicks < 2:
                    self.ui.run_action("HuntClickStage", row.box)
                    stage_clicks += 1
                    stage_click_at = now
            elif stage_clicks == 0 and scrolls < 12:
                # 兼容阶段列表保留上一次滚动位置。
                direction = "Up" if scrolls < 5 else "Down"
                self.ui.run_action(f"HuntScrollStages{direction}")
                scrolls += 1
            elif stage_clicks >= 2 or scrolls >= 12:
                break
            self.ui.sleep(0.7)
        raise BattleError("未能确认指定讨伐、阶段及队伍准备界面")


@AgentServer.custom_action("hunt_core")
class HuntCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        session = BattleSession(context)
        succeeded = False
        returned = False
        try:
            session.check_stopping()
            param = parse_strict_param(argv.custom_action_param)
            if bool_param(param.get("return_only", False), "return_only"):
                succeeded = True
            else:
                hunt_type = str(param.get("hunt_type", "wyvern")).strip().lower()
                if hunt_type not in HUNT_NAMES:
                    raise ValueError("hunt_type 必须为 wyvern、golem、banshee、azimanak 或 caides")
                stage = int_param(param.get("stage", 13), "stage", 1)
                if stage > 13:
                    raise ValueError("讨伐阶段必须在 1 至 13 之间")
                options = BattleOptions.from_param(param)
                preparation = HuntPreparation(session, HUNT_NAMES[hunt_type], stage)
                print(f"[Hunt] {HUNT_NAMES[hunt_type]}第 {stage} 阶段，最多 {options.max_runs} 场")
                RepeatedBattle(session, options).run(
                    preparation.prepare, "OCR_HuntStartButton", "OCR_HuntReturned"
                )
                succeeded = True
        except BattleStopped as error:
            print(f"[Hunt] {error}")
            succeeded = True
        except (BattleError, ValueError) as error:
            print(f"[Hunt] {error}")
        finally:
            if not context.tasker.stopping:
                try:
                    returned = session.return_home()
                except BattleError as error:
                    print(f"[Hunt] 返回主页失败：{error}")
                if not returned:
                    print("[Hunt] 收尾时未能确认主页")
        return succeeded and returned and not context.tasker.stopping
