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
    merge_config_attach,
)
from weak_net import NAVIGATION_MAX_AGE


ALTAR_CONFIG_NODES = (
    "AltarTypeConfig",
    "AltarDifficultyConfig",
    "AltarMaxRunsConfig",
    "AltarRefillModeConfig",
    "AltarFullBagConfig",
)


ALTAR_NAMES = {
    "dark": "暗黑",
    "fire": "火焰",
    "ice": "寒气",
    "earth": "自然",
    "light": "光明",
}

DIFFICULTY_NAMES = {
    "beginner": "初级",
    "intermediate": "中级",
    "advanced": "上级",
    "hell": "地狱级",
}

PARAM_NAMES = {
    "altar_type",
    "difficulty",
    "max_runs",
    "refill_mode",
    "stop_on_full_bag",
    "return_only",
}

ELEMENT_RE = re.compile("|".join(ALTAR_NAMES.values()))
DIFFICULTY_RE = re.compile(r"(初级|中级|上级|地狱级)$")
MAX_SELECTION_ATTEMPTS = 2


def resolve_difficulty(value):
    if isinstance(value, str):
        value = value.strip().lower()
        if value in DIFFICULTY_NAMES:
            return DIFFICULTY_NAMES[value]
        label = value.removeprefix("精灵祭坛").strip()
        if label in DIFFICULTY_NAMES.values():
            return label
    raise ValueError("difficulty 必须为 beginner、intermediate、advanced、hell 或对应的中文难度")


def matched_text(result):
    return getattr(result.best_result, "text", "").strip() if result else ""


class AltarSession(BattleSession):
    exit_back_nodes = ("Find_CommonBackArrow", "OCR_AltarHeader", "OCR_AltarPrepTitle", "OCR_AltarBattleMenu", "Find_BattlePauseIcon")

    def recognize(self, node, image, override=None):
        result = super().recognize(node, image, override)
        if result is None and node == "HomeFlag" and override is None:
            return super().recognize("OCR_AltarLobby", image)
        return result

    def back(self, image, allowed):
        return self.sent(self.screen.dispatch_key(image, "post_click_key", KEY_BACK, reverify=allowed))

    def dismiss_closed_popup(self, image):
        popup = "OCR_AltarClosedPopup"
        allowed = lambda check: self.recognize(popup, check)
        if self.recognize("OCR_BattlePopupCancel", image):
            sent = self.sent(self.dispatch_click("OCR_BattlePopupCancel", image, allowed=allowed))
        else:
            sent = self.back(image, allowed)
        if not sent:
            return False

        clear_frames = 0
        for image in self.frames(4, interval=0.35, expected=("OCR_AltarReturned", "OCR_AltarClosedPopup")):
            self.check_stopping()
            if self.recognize("OCR_AltarClosedPopup", image):
                clear_frames = 0
                continue
            if self.recognize("OCR_AltarReturned", image) or self.recognize("HomeFlag", image):
                clear_frames += 1
                if clear_frames == 2:
                    return True
            else:
                clear_frames = 0
        raise BattleError("未能确认祭坛开启弹窗已关闭")

    def _exit_dialog(self, image):
        if self.recognize("OCR_AltarClosedPopup", image):
            return "OCR_AltarClosedPopup", "OCR_BattlePopupCancel"
        return super()._exit_dialog(image)


class AltarPreparation:
    def __init__(self, session, altar_type, difficulty):
        self.ui = session
        self.candidates = (ALTAR_NAMES[altar_type],)
        self.difficulty = difficulty
        self.preferred = None
        self.closed = set()

    def _ocr(self, node, image, **param):
        return self.ui.recognize(node, image, {
            node: {"recognition": {"type": "OCR", "param": param}}
        })

    def _prepared_altar(self, image):
        text = matched_text(self.ui.recognize("OCR_AltarPrepType", image))
        element = ELEMENT_RE.search(text)
        if element is None:
            return None
        difficulty = DIFFICULTY_RE.search(text)
        if difficulty is None:
            text = matched_text(self.ui.recognize("OCR_AltarPrepDifficulty", image))
            difficulty = DIFFICULTY_RE.search(text)
        if difficulty is not None and difficulty.group() == self.difficulty:
            return element.group()
        return None

    def _entries(self, image):
        result = self.ui.recognize("OCR_AltarTypeEntry", image)
        if result is None:
            return []

        entries = []
        for match in result.filtered_results or (result.best_result,):
            self.ui.check_stopping()
            element = ELEMENT_RE.search(getattr(match, "text", ""))
            box = getattr(match, "box", None)
            if element is not None and box is not None:
                entries.append((element.group(), box))
        return sorted(entries, key=lambda entry: entry[1][1])

    def _find_candidate(self, image, attempts, *, record_closed=True):
        entries = self._entries(image)
        priority = sorted(self.candidates, key=lambda name: name != self.preferred)
        for name in priority:
            self.ui.check_stopping()
            if name in self.closed or attempts.get(name, 0) >= MAX_SELECTION_ATTEMPTS:
                continue
            for index, (element, box) in enumerate(entries):
                self.ui.check_stopping()
                if element != name:
                    continue
                _, y, _, height = box
                top = max(170, y - 28)
                bottom = min(1070, y + height + 48)
                if index:
                    previous = entries[index - 1][1]
                    top = max(top, (previous[1] + previous[3] + y) // 2)
                if index + 1 < len(entries):
                    bottom = min(bottom, (y + height + entries[index + 1][1][1]) // 2)
                if bottom <= top:
                    continue
                roi = [1530, top, 380, bottom - top]
                if self._ocr("OCR_AltarRowUnavailable", image, roi=roi):
                    if record_closed:
                        self.closed.add(name)
                        print(f"[Altar] {name}祭坛今日未开放或处于锁定状态")
                    break

                # 未命中锁定/未开放提示即视为可进入祭坛（新版开放卡片无独立“今日开放”文案，仅位于可进入区域）。
                return name, box
        return None

    def _difficulty_row(self, image, selected, *, check_owner=True):
        expected = rf"^{selected}(?:精灵)?祭坛\s*{self.difficulty}$"
        row = self._ocr("OCR_AltarDifficultyRow", image, expected=expected)
        if row is not None or not check_owner:
            return row
        owner = matched_text(self.ui.recognize("OCR_AltarPanelOwner", image))
        element = ELEMENT_RE.search(owner)
        if element is None or element.group() != selected:
            return None
        fallback = rf"^(?:精灵祭坛\s*)?{self.difficulty}$"
        return self._ocr("OCR_AltarDifficultyRow", image, expected=fallback)

    def _difficulty_locked(self, image, row):
        _, y, _, height = row.box
        top = max(190, y - 20)
        bottom = min(910, y + height + 36)
        return self._ocr("OCR_AltarRowUnavailable", image, roi=[1130, top, 390, bottom - top])

    def _open_difficulty(self, image, row, selected):
        def available_row(check):
            latest = self._difficulty_row(check, selected)
            if latest and latest.box is not None and not self._difficulty_locked(check, latest):
                return latest

        return self.ui.sent(self.ui.dispatch_result(
            image, row, available_row,
            max_age=NAVIGATION_MAX_AGE,
        ))

    def on_target_preparation(self, image):
        return (self.ui.recognize("OCR_AltarPrepTitle", image)
                and self._prepared_altar(image) == self.preferred)

    def _unavailable(self):
        if len(self.candidates) == 1:
            name = self.candidates[0]
            if name in self.closed:
                raise BattleError(f"{name}祭坛今日未开放或处于锁定状态")
            raise BattleError(f"无法确认{name}祭坛已开放且可进入{self.difficulty}")
        raise BattleError(f"未能确认当前有开放且可进入{self.difficulty}的精灵祭坛")

    def prepare(self):
        attempts = {}
        selected = None
        select_deadline = 0.0
        difficulty_clicked = False
        prep_deadline = None
        backs = 0
        toggles = 0
        next_toggle = 0.0
        scrolls = 0

        for image in self.ui.frames(55, interval=0.22, expected=(
            "OCR_AltarPrepTitle", "OCR_AltarHeader", "OCR_AltarClosedPopup",
        )):
            self.ui.check_stopping()
            now = image.captured_at

            if self.ui.recognize("OCR_AltarClosedPopup", image):
                if not self.ui.dismiss_closed_popup(image):
                    continue
                if selected is not None:
                    self.closed.add(selected)
                    print(f"[Altar] {selected}祭坛弹出未开放、锁定或付费开启提示")
                if selected is None:
                    raise BattleError("已关闭祭坛锁定或开启弹窗，无法确认所属属性")
                if len(self.candidates) == 1:
                    self._unavailable()
                selected = None
                continue

            if self.ui.recognize("OCR_AltarPrepTitle", image):
                ready = self._prepared_altar(image)
                expected = selected or self.preferred
                if ready in self.candidates and ready not in self.closed and (expected is None or ready == expected):
                    prep_deadline = None
                    if self.ui.recognize("OCR_AltarStartButton", image):
                        self.preferred = ready
                        return image
                    if self.ui.recognize("OCR_AltarQuickBattle", image) and now >= next_toggle:
                        if toggles >= 2:
                            raise BattleError("未能从快速战斗切换到普通战斗")
                        point = (1855, 975, 0, 0)
                        def reverify(check):
                            if (self.ui.recognize("OCR_AltarPrepTitle", check) and self._prepared_altar(check) == ready
                                    and self.ui.recognize("OCR_AltarQuickBattle", check)
                                    and not self.ui.recognize("OCR_AltarStartButton", check)):
                                return point

                        if self.ui.sent(self.ui.screen.dispatch_box(image, point, reverify=reverify)):
                            toggles += 1
                            next_toggle = self.ui.clock() + 2
                    continue

                if prep_deadline is None:
                    prep_deadline = now + 1.5
                if now >= prep_deadline:
                    if backs >= 4:
                        raise BattleError("未能核对准备页的祭坛属性与难度")
                    if not self.ui.back(image, lambda check: self.ui.recognize("OCR_AltarPrepTitle", check)
                                        and self._prepared_altar(check) not in self.candidates):
                        continue
                    backs += 1
                    selected = None
                    toggles = 0
                    next_toggle = 0.0
                    prep_deadline = self.ui.clock() + 2
                continue

            if not self.ui.recognize("OCR_AltarHeader", image):
                if self.ui.recognize("HomeFlag", image):
                    raise BattleError("已离开精灵祭坛并返回主页")
                continue

            prep_deadline = None
            if selected is not None:
                if now >= select_deadline:
                    print(f"[Altar] 未能核对{selected}祭坛的难度面板或准备页")
                    selected = None
                    continue
                if not difficulty_clicked:
                    row = self._difficulty_row(image, selected)
                    if row is not None and row.box is not None:
                        if self._difficulty_locked(image, row):
                            print(f"[Altar] {selected}祭坛的{self.difficulty}显示锁定或未开放")
                            attempts[selected] = MAX_SELECTION_ATTEMPTS
                            selected = None
                            continue
                        if self._open_difficulty(image, row, selected):
                            difficulty_clicked = True
                            select_deadline = self.ui.clock() + 5
                continue

            candidate = self._find_candidate(image, attempts)
            if candidate is not None:
                name, box = candidate
                row = self._difficulty_row(image, name, check_owner=False)
                if row is not None and row.box is not None and not self._difficulty_locked(image, row):
                    if self._open_difficulty(image, row, name):
                        selected = name
                        attempts[name] = attempts.get(name, 0) + 1
                        difficulty_clicked = True
                        select_deadline = self.ui.clock() + 5
                    continue

                def reverify(check):
                    if (self.ui.recognize("OCR_AltarHeader", check)
                            and not self.ui.recognize("OCR_AltarClosedPopup", check)):
                        latest = self._find_candidate(check, attempts, record_closed=False)
                        if latest and latest[0] == name:
                            return latest[1]

                if self.ui.sent(self.ui.screen.dispatch_box(image, box, reverify=reverify, max_age=NAVIGATION_MAX_AGE)):
                    selected = name
                    attempts[name] = attempts.get(name, 0) + 1
                    difficulty_clicked = False
                    select_deadline = self.ui.clock() + 3
                continue

            if scrolls >= 6 or all(
                name in self.closed or attempts.get(name, 0) >= MAX_SELECTION_ATTEMPTS
                for name in self.candidates
            ):
                self._unavailable()
            self.ui.scroll_types(image, down=scrolls < 3, duration=400)
            self.ui.sleep(0.45)
            scrolls += 1

        self._unavailable()


@AgentServer.custom_action("altar_core")
class AltarCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        session = AltarSession(context)
        succeeded = False
        returned = False
        try:
            session.check_stopping()
            param = merge_config_attach(
                context, parse_strict_param(argv.custom_action_param), ALTAR_CONFIG_NODES
            )
            unknown = param.keys() - PARAM_NAMES
            if unknown:
                raise ValueError(f"不支持的精灵祭坛参数：{', '.join(sorted(map(str, unknown)))}")

            altar_type = param.get("altar_type", "fire")
            if isinstance(altar_type, str):
                altar_type = altar_type.strip().lower()
            if not isinstance(altar_type, str) or altar_type not in ALTAR_NAMES:
                raise ValueError("altar_type 必须为 dark、fire、ice、earth 或 light")

            difficulty = resolve_difficulty(param.get("difficulty", "hell"))
            options = BattleOptions.from_param(param)
            if not bool_param(param.get("return_only", False), "return_only"):
                preparation = AltarPreparation(session, altar_type, difficulty)
                label = ALTAR_NAMES[altar_type]
                print(f"[Altar] {label}（{difficulty}），最多 {options.max_runs} 场")
                RepeatedBattle(session, options).run(
                    preparation.prepare,
                    "OCR_AltarStartButton",
                    "OCR_AltarReturned",
                    retry_prepare_nodes=("OCR_AltarQuickBattle",),
                    reverify_start=preparation.on_target_preparation,
                )
            succeeded = True
        except BattleStopped as error:
            print(f"[Altar] {error}")
            succeeded = True
        except (BattleError, ValueError) as error:
            print(f"[Altar] {error}")
        finally:
            if session.can_return_home:
                try:
                    returned = session.return_home()
                except BattleError as error:
                    print(f"[Altar] 返回主页失败：{error}")
                if not returned and not context.tasker.stopping:
                    print("[Altar] 收尾时未能确认主页")
        return succeeded and returned and not context.tasker.stopping
