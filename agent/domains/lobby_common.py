import time
from dataclasses import dataclass

from agent.core.agent_common import _sent
from agent.core.weak_net import Frame


MENU_ENTRY = "OCR_PetDailyMenuEntry"
GIFT_BUBBLE = "Find_PetDailyMenuGiftBubble"


@dataclass(frozen=True)
class MenuResult:
    menu_frame: Frame | None = None
    handover_frame: Frame | None = None
    tapped: bool = False


def open_quick_menu(screen, *, capture, home_node, early_exit_check, verify_icon_patch,
                    recover_miss, timeout, interval, retry_limit, cooldown, home_frame=None):
    """Open the menu, or hand the current frame back when early_exit_check matches."""
    started = time.monotonic()
    deadline = started + timeout
    miss_since = started
    next_tap = started
    clicks = 0
    icon = None
    if home_frame is not None:
        if screen.context.tasker.stopping:
            return MenuResult()
        icon = verify_icon_patch(home_frame, None)
        if icon is None:
            return MenuResult()
        clicks = 1
        miss_since = time.monotonic()
        deadline = miss_since + timeout
        next_tap = miss_since + cooldown
    while not screen.context.tasker.stopping and time.monotonic() < deadline:
        frame = capture()
        if frame is not None:
            if screen.visible(frame, MENU_ENTRY):
                screen.net.mark_progress()
                return MenuResult(menu_frame=frame, tapped=bool(clicks))
            if clicks < retry_limit and (not clicks or frame.captured_at >= next_tap):
                if screen.visible(frame, home_node):
                    matched = verify_icon_patch(frame, icon)
                    if matched is not None:
                        icon = matched
                        clicks += 1
                        miss_since = time.monotonic()
                        next_tap = miss_since + cooldown
                        time.sleep(interval)
                        continue
                elif not clicks and early_exit_check(frame):
                    return MenuResult(handover_frame=frame)
            if recover_miss(frame, miss_since):
                miss_since = time.monotonic()
                if home_frame is not None:
                    continue
        time.sleep(interval)
    return MenuResult(tapped=bool(clicks))


def claim_lobby_pet_gift(screen, menu_frame, *, capture, interval, finish):
    """Return (bubble dispatched, handover frame). Only retry an absent bubble once."""
    if screen.context.tasker.stopping:
        return False, None
    if not _sent(screen.dispatch_node(menu_frame, GIFT_BUBBLE)):
        time.sleep(interval)
        if screen.context.tasker.stopping:
            return False, None
        frame = capture()
        if frame is None or not screen.visible(frame, MENU_ENTRY):
            return False, None
        if not _sent(screen.dispatch_node(frame, GIFT_BUBBLE)):
            return False, frame
    return True, finish()
