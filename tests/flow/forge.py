"""Timing assertions specific to the forge production queue."""

TIMED = {"forge-timed-sale", "forge-finish-skills-retry", "forge-skills-level-finish-video91"}


def production_offset(case, key, config, last_click, offset, hold):
    origin = "fever"
    if case["name"] == "forge-skills-level-finish-video91":
        origin = "claim8" if key in ("stock8Video91", "stock15Video91") else "claim17"
        if key == "stock17Video91":
            offset = 0
    if last_click != config["steps"][origin] or not offset < hold < 60:
        raise AssertionError("invalid forge production time")
    return hold
