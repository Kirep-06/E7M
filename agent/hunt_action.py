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

DIFFICULTY_NAMES = {
    "intermediate": "讨伐中级",
    "advanced": "讨伐上级",
    "hell": "讨伐地狱级",
    "otherworldly": "讨伐异界",
}


def resolve_difficulty(param: dict) -> str:
    raw_diff = param.get("difficulty")
    if raw_diff is not None and str(raw_diff).strip():
        key = str(raw_diff).strip().lower()
        if key not in DIFFICULTY_NAMES:
            raise ValueError("difficulty 必须为 intermediate、advanced、hell 或 otherworldly")
        return DIFFICULTY_NAMES[key]
    stage = int_param(param.get("stage", 13), "stage", 1)
    if stage > 13:
        raise ValueError("讨伐阶段必须在 1 至 13 之间")
    if stage <= 5:
        return DIFFICULTY_NAMES["intermediate"]
    if stage <= 10:
        return DIFFICULTY_NAMES["advanced"]
    return DIFFICULTY_NAMES["hell"]


class HuntPreparation:
    def __init__(self, session: BattleSession, hunt_name: str, difficulty_name: str):
        self.ui = session
        name = re.escape(hunt_name)
        diff = re.escape(difficulty_name)
        self.patterns = {
            "OCR_HuntTypeEntry": rf"^(?:讨伐)?{name}$",
            "OCR_HuntDifficultyRow": rf"^{diff}$",
            "OCR_HuntPrepType": rf"^(?:讨伐)?{name}$",
            "OCR_HuntPrepDifficulty": rf"^{diff}$",
        }

    def _match(self, node, image):
        return self.ui.recognize(node, image, {
            node: {"recognition": {"type": "OCR", "param": {"expected": self.patterns[node]}}}
        })

    def prepare(self):
        type_selected = False
        diff_clicks = 0
        diff_click_at = 0.0
        toggle_clicks = 0
        toggle_click_at = 0.0
        scrolls = 0
        for image in self.ui.frames(60):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if self.ui.recognize("HomeFlag", image):
                raise BattleError("已离开讨伐界面并返回主页")
            now = time.monotonic()

            if self.ui.recognize("OCR_HuntPrepTitle", image):
                if self._match("OCR_HuntPrepType", image) and self._match("OCR_HuntPrepDifficulty", image):
                    if self.ui.recognize("OCR_HuntStartButton", image):
                        return image
                    if self.ui.recognize("OCR_HuntQuickBattleButton", image):
                        if toggle_clicks < 2 and now - toggle_click_at >= 2.0:
                            self.ui.run_action("HuntToggleNormalBattle")
                            toggle_clicks += 1
                            toggle_click_at = now
                            self.ui.sleep(0.8)
                        continue
                # 停留在非目标讨伐或难度的准备页，退回讨伐主界面重选。
                if not self.ui.context.tasker.controller.post_click_key(4).wait().succeeded:
                    raise BattleError("安卓返回键执行失败")
                self.ui.sleep(1.0)
                continue

            if not self.ui.recognize("OCR_HuntHeader", image):
                continue

            if not type_selected:
                match = self._match("OCR_HuntTypeEntry", image)
                if match is not None and match.box is not None:
                    self.ui.run_action("HuntClickType", match.box)
                    type_selected = True
                    self.ui.sleep(0.8)
                    continue
                if scrolls < 6:
                    direction = "Down" if scrolls < 3 else "Up"
                    self.ui.run_action(f"HuntScrollTypes{direction}")
                    scrolls += 1
                    self.ui.sleep(0.7)
                    continue
                break

            if diff_clicks < 2 and now - diff_click_at >= 3.0:
                diff_row = self._match("OCR_HuntDifficultyRow", image)
                if diff_row is not None and diff_row.box is not None:
                    self.ui.run_action("HuntClickDifficulty", diff_row.box)
                    diff_clicks += 1
                    diff_click_at = now
                    self.ui.sleep(1.0)
                    continue
            elif diff_clicks >= 2 and now - diff_click_at >= 3.0:
                break

        raise BattleError("未能确认指定讨伐、难度及队伍准备界面")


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
                difficulty_name = resolve_difficulty(param)
                options = BattleOptions.from_param(param)
                preparation = HuntPreparation(session, HUNT_NAMES[hunt_type], difficulty_name)
                print(f"[Hunt] {HUNT_NAMES[hunt_type]}（{difficulty_name}），最多 {options.max_runs} 场")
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
