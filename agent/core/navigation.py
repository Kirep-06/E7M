from agent.core.weak_net import ActionOutcome


def is_at_home(screen, frame, *, exclude_nodes=(), text_fallback=False):
    """Use the daily menu fallback or require every node in a supplied tuple."""
    if frame is None or frame.blocked:
        return False
    home = screen.visible(frame, "HomeFlag")
    if not home and text_fallback:
        nodes = ("OCR_DailyHomeMenu",) if text_fallback is True else text_fallback
        home = all(screen.visible(frame, node) for node in nodes)
    return home and not any(screen.visible(frame, node) for node in exclude_nodes)


def cancel_exit_prompt(screen, frame, *, prompt="OCR_ExitGamePrompt", cancel="Find_ExitGameCancel"):
    """Return None when absent, otherwise the guarded cancel dispatch outcome."""
    def present(check):
        return screen.visible(check, prompt)

    if frame is None or frame.blocked:
        return ActionOutcome.DEFERRED
    if present(frame):
        return screen.dispatch_node(frame, cancel, allowed=present)
