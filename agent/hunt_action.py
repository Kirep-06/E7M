import re

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent_common import KEY_BACK, parse_strict_param
from battle_common import (
    BattleError,
    BattleOptions,
    BattleSession,
    BattleStopped,
    RepeatedBattle,
    bool_param,
    int_param,
    merge_config_attach,
)
from weak_net import NAVIGATION_MAX_AGE


HUNT_CONFIG_NODES = (
    "HuntTypeConfig",
    "HuntDifficultyConfig",
    "HuntMaxRunsConfig",
    "HuntRefillModeConfig",
    "HuntFullBagConfig",
)


HUNT_NAMES = {
    "wyvern": "双足飞龙",
    "golem": "魔像",
    "banshee": "报丧妖",
    "azimanak": "阿吉玛纳克",
    "caides": "卡戴斯",
    "ogre": "食人魔",
}

HUNT_FIXED_DIFFICULTY = {
    "ogre": "otherworldly",
}

DIFFICULTY_NAMES = {
    "intermediate": "讨伐中级",
    "advanced": "讨伐上级",
    "hell": "讨伐地狱级",
    "otherworldly": "讨伐异界",
}


def resolve_difficulty(param: dict, hunt_type: str | None = None) -> str:
    if hunt_type is not None:
        fixed_key = HUNT_FIXED_DIFFICULTY.get(str(hunt_type).strip().lower())
        if fixed_key is not None:
            return DIFFICULTY_NAMES[fixed_key]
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

    def on_target_preparation(self, image):
        return (self.ui.recognize("OCR_HuntPrepTitle", image)
                and self._match("OCR_HuntPrepType", image)
                and self._match("OCR_HuntPrepDifficulty", image))

    def prepare(self):
        type_cooldown = 1.1
        diff_cooldown = 3.0
        max_clicks = 3
        select_type = True
        type_clicks = 0
        type_click_at = float("-inf")
        diff_clicks = 0
        diff_click_at = float("-inf")
        toggle_clicks = 0
        toggle_click_at = 0.0
        scrolls = 0
        for image in self.ui.frames(60, expected=("OCR_HuntPrepTitle", "OCR_HuntHeader")):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if self.ui.recognize("OCR_BattleStaminaPopup", image):
                raise BattleStopped("准备阶段行动力或光谱核心不足，停止连刷")
            if self.ui.recognize("HomeFlag", image):
                raise BattleError("已离开讨伐界面并返回主页")
            now = image.captured_at

            if self.ui.recognize("OCR_HuntPrepTitle", image):
                type_matches = self._match("OCR_HuntPrepType", image)
                if type_matches and self._match("OCR_HuntPrepDifficulty", image):
                    if self.ui.recognize("OCR_HuntStartButton", image):
                        return image
                    if self.ui.recognize("OCR_HuntQuickBattleButton", image):
                        if toggle_clicks < 2 and now - toggle_click_at >= 2.0:
                            point = (1855, 975, 0, 0)
                            def reverify(check):
                                if (self.on_target_preparation(check)
                                        and self.ui.recognize("OCR_HuntQuickBattleButton", check)
                                        and not self.ui.recognize("OCR_HuntStartButton", check)):
                                    return point

                            if self.ui.sent(self.ui.screen.dispatch_box(image, point, reverify=reverify)):
                                toggle_clicks += 1
                                toggle_click_at = self.ui.clock()
                                self.ui.sleep(0.8)
                        continue
                # 停留在非目标讨伐或难度的准备页，退回讨伐主界面重选。
                if self.ui.sent(self.ui.screen.dispatch_key(
                    image, "post_click_key", KEY_BACK,
                    reverify=lambda check: self.ui.recognize("OCR_HuntPrepTitle", check)
                    and not (self._match("OCR_HuntPrepType", check)
                             and self._match("OCR_HuntPrepDifficulty", check)),
                )):
                    select_type = not type_matches
                    self.ui.sleep(1.0)
                continue

            if not self.ui.recognize("OCR_HuntHeader", image):
                continue

            if not select_type:
                if now - diff_click_at < diff_cooldown:
                    continue
                if diff_clicks >= max_clicks:
                    break
                diff_row = self._match("OCR_HuntDifficultyRow", image)
                if diff_row is not None and diff_row.box is not None:
                    if self.ui.sent(self.ui.dispatch_result(
                        image, diff_row, lambda check: self._match("OCR_HuntDifficultyRow", check),
                        max_age=NAVIGATION_MAX_AGE,
                    )):
                        diff_clicks += 1
                        diff_click_at = self.ui.clock()
                    continue
                if now - type_click_at < type_cooldown or type_clicks >= max_clicks:
                    continue
                if self.ui.recognize("OCR_HuntDifficultyList", image):
                    continue

            if now - type_click_at < type_cooldown or type_clicks >= max_clicks:
                continue
            match = self._match("OCR_HuntTypeEntry", image)
            if match is not None and match.box is not None:
                if self.ui.sent(self.ui.dispatch_result(
                    image, match, lambda check: self._match("OCR_HuntTypeEntry", check),
                    max_age=NAVIGATION_MAX_AGE,
                )):
                    type_clicks += 1
                    type_click_at = self.ui.clock()
                    select_type = False
            elif select_type and scrolls < 6:
                self.ui.scroll_types(image, down=scrolls < 3, duration=450)
                scrolls += 1
                self.ui.sleep(0.7)
            elif select_type:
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
            param = merge_config_attach(
                context, parse_strict_param(argv.custom_action_param), HUNT_CONFIG_NODES
            )
            if bool_param(param.get("return_only", False), "return_only"):
                succeeded = True
            else:
                hunt_type = str(param.get("hunt_type", "wyvern")).strip().lower()
                if hunt_type not in HUNT_NAMES:
                    raise ValueError("hunt_type 必须为 wyvern、golem、banshee、azimanak、caides 或 ogre")
                difficulty_name = resolve_difficulty(param, hunt_type)
                fixed_key = HUNT_FIXED_DIFFICULTY.get(hunt_type)
                raw_diff = str(param.get("difficulty") or "").strip().lower()
                if fixed_key is not None and raw_diff and raw_diff != fixed_key:
                    print(f"[Hunt] {HUNT_NAMES[hunt_type]}仅支持{difficulty_name}，已自动切换")
                options = BattleOptions.from_param(param)
                preparation = HuntPreparation(session, HUNT_NAMES[hunt_type], difficulty_name)
                print(f"[Hunt] {HUNT_NAMES[hunt_type]}（{difficulty_name}），最多 {options.max_runs} 场")
                RepeatedBattle(session, options).run(
                    preparation.prepare,
                    "OCR_HuntStartButton",
                    "OCR_HuntReturned",
                    retry_prepare_nodes=("OCR_HuntQuickBattleButton",),
                    reverify_start=preparation.on_target_preparation,
                )
                succeeded = True
        except BattleStopped as error:
            print(f"[Hunt] {error}")
            succeeded = True
        except (BattleError, ValueError) as error:
            print(f"[Hunt] {error}")
        finally:
            if session.can_return_home:
                try:
                    returned = session.return_home()
                except BattleError as error:
                    print(f"[Hunt] 返回主页失败：{error}")
                if not returned:
                    print("[Hunt] 收尾时未能确认主页")
        return succeeded and returned and not context.tasker.stopping
