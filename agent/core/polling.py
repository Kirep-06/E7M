from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed


def reenter_from_home(error):
    raise error


def abort_from_home(error):
    raise _NetRecoveryFailed(str(error)) from error


def recover_after_miss(screen, frame, *, elapsed, miss_threshold, can_recover,
                       on_returned_home, expected_node=None, probe=None):
    """Gate a phase mismatch before probing with the session's recovery budget.

    A custom probe may keep a phase-specific cadence and raise _NeedReenterHome.
    """
    if elapsed < miss_threshold or screen.context.tasker.stopping or not can_recover():
        return False
    try:
        if probe is not None:
            return probe(frame)
        return screen.recover(frame, screen.net.check_or_raise, expected_node=expected_node)
    except _NeedReenterHome as error:
        return on_returned_home(error)


def confirmed_after_close(previous_page, current_page):
    """Call once per observation, passing None for a popup or unrecognized page."""
    return current_page is not None and current_page == previous_page
