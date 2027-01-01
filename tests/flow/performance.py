"""Offline CI budgets per named action. Measure from the previous action start through this one.

Include nested recognition calls once by recognition ID. Duplicate node visits share a budget.
The elapsed baseline (ms) only emits warnings because CI runner speed varies.
"""

from collections import Counter

# (maximum screenshots, maximum OCR evaluations, reference elapsed ms)
ENERGY = {
    "ShopEnergy": (1, 0, 16),
    "ScenePrepareHomeStart": (0, 0, 23),
    "__ScenePrivateHomeStartKnown": (1, 0, 12),
    "__ShopEnergyStart": (0, 0, 7),
    "SceneEnterShopOrHome": (0, 0, 19),
    # The first frame distinguishes an open store from the lobby without OCR.
    "SceneAnyEnterHome": (1, 0, 23),
    "__ScenePrivateReturnHomeSeen": (1, 0, 1100),
    "__ScenePrivateAnyEnterHomeSuccess": (2, 0, 3348),
    "__ShopEnergyOpen": (2, 2, 921),
    "__ShopEnergyToGeneral": (3, 5, 627),
    "__ShopEnergyFree": (3, 16, 1436),
    "__ShopEnergyCloseReward": (3, 7, 979),
    "__ShopEnergyFriendshipCard": (2, 5, 892),
    "__ShopEnergyFriendship": (2, 11, 856),
    "__ShopEnergyBuyFriendship": (3, 12, 1110),
    "__ShopEnergyFriendshipReward": (2, 5, 715),
    "__ShopEnergyToExchange": (2, 4, 317),
    "__ShopEnergyConquestCard": (2, 6, 659),
    "__ShopEnergyOpenThree": (2, 11, 918),
    "__ShopEnergyMax": (3, 21, 1507),
    "__ShopEnergyBuyMax": (3, 17, 1477),
    "__ShopEnergyConquestReward": (2, 5, 709),
    "__ScenePrivateAnyExit": (2, 6, 597),
    "end": (0, 0, 23),
}

ARENA = {
    "ArenaNpcStart": (1, 0, 17),
    "ScenePrepareHomeStart": (0, 0, 18),
    "__ScenePrivateHomeStartKnown": (1, 0, 7),
    "ArenaNpc": (0, 0, 6),
    "SceneEnterArenaNpc": (0, 0, 5),
    "SceneEnterArena": (1, 0, 54),
    "__ScenePrivateArenaOpen": (2, 0, 209),
    "__ScenePrivateEnterNormal": (3, 0, 342),
    "__ScenePrivateArenaRankClose": (3, 3, 1272),
    "__ScenePrivateArenaListReached": (2, 0, 580),
    "__ScenePrivateArenaSelectNpc": (2, 0, 93),
    "InArenaNpc": (2, 0, 292),
    "__ArenaNpcList": (5, 0, 1861),
    "__ArenaNpcPick": (4, 0, 375),
    "__ArenaNpcChallenge": (6, 0, 1717),
    "__ArenaNpcPrepare": (2, 0, 586),
    "__ArenaDisableQuick": (2, 0, 186),
    "__ArenaNpcStart": (3, 0, 685),
    "__ArenaMissingHeroConfirm": (3, 0, 686),
    "__ArenaEquipConfirm": (3, 0, 700),
    "__ArenaEnableAuto": (4, 0, 1226),
    "__ArenaWon": (5, 0, 1730),
    "__ArenaFlagOffer": (2, 0, 596),
    "__ArenaCancelFlags": (2, 0, 186),
    "__ArenaLeaveList": (2, 0, 567),
    "__ArenaFinish": (1, 0, 20),
    "SceneAnyEnterHome": (0, 0, 4),
    # List and hub each require a fresh arrow check before returning.
    "__ScenePrivateAnyExit": (4, 0, 3524),
    "__ScenePrivateReturnHomeSeen": (1, 0, 1100),
    "__ScenePrivateAnyEnterHomeSuccess": (1, 0, 3178),
    "end": (0, 0, 28),
}

BUDGETS = {
    "energy-buy": ENERGY,
    "arena-npc-ready": ARENA,
    # Delayed screens are counted separately from the normal three captures below.
    "arena-npc-win": {
        **ARENA,
        "__ArenaMissingHeroConfirm": (3, 0, 2500),
        "__ArenaEquipConfirm": (3, 0, 2500),
    },
}


def recognition_counts(tasker, events):
    """Resolve And/Or sub-results after timing, including missed OCR and inline children."""
    seen = set()
    cumulative = [0]
    frames = Counter()

    def visit(key, algorithm, raw, frame):
        if key in seen:
            return
        seen.add(key)
        if algorithm == "OCR":
            frames[frame] += 1
        elif algorithm in ("And", "Or"):
            for child in raw or []:
                visit(child["reco_id"], child["algorithm"], child["detail"], frame)

    for key, frame in events.recognitions.items():
        if key not in seen:
            result = tasker.get_recognition_detail(key)
            if result is None:
                raise AssertionError(f"missing recognition {key}")
            algorithm = getattr(result.algorithm, "value", result.algorithm)
            visit(key, algorithm, result.raw_detail, frame)
        cumulative.append(frames.total())
    if not frames:
        raise AssertionError("missing OCR events")
    return frames, cumulative, len(seen)


def check(tasker, case, device, events, started, ended):
    ocr, cumulative, recognized = recognition_counts(tasker, events)
    print("PERF_TOTAL", case["name"], sum(device.captures), recognized, ocr.total(),
          round((ended - started) * 1000), flush=True)
    stamp, captures, reads = started, 0, 0
    totals = {}
    last = ("end", ended, sum(device.captures), len(events.recognitions))
    for name, now, total, offset in [*events.segments, last]:
        sample = (total - captures, cumulative[offset] - reads, round((now - stamp) * 1000))
        print("NODE", name, *sample, flush=True)
        prior = totals.get(name, (0, 0, 0))
        totals[name] = tuple(a + b for a, b in zip(prior, sample, strict=True))
        stamp, captures, reads = now, total, cumulative[offset]

    # Group scripted holds into the following click, matching user-visible steps.
    begin = 0
    for index, end in [*device.boundaries, (len(device.steps) - 1, ended)]:
        step = case["steps"][index]
        nodes = [name for i, name in events.actions if i is not None and begin <= i <= index]
        shots = sum(device.captures[begin:index + 1])
        reads = sum(ocr[i] for i in range(begin, index + 1))
        print("PERF", case["name"], step, shots, reads, round((end - started) * 1000), ",".join(nodes), flush=True)
        started, begin = end, index + 1

    budget = BUDGETS[case["name"]]
    unexpected = totals.keys() - budget.keys()
    if unexpected:
        raise AssertionError(f"unbudgeted action nodes: {sorted(unexpected)}")
    for name, (shots, reads, ms) in totals.items():
        allowed, ocr_limit, reference = budget[name]
        if case["name"] == "arena-npc-win" and name in ("__ArenaMissingHeroConfirm", "__ArenaEquipConfirm"):
            # At 250 ms then every 500 ms, at most four polls see the two-second hold.
            # Only actual held frames count as extra. Keep the ready-screen and input checks intact.
            delay = "launchDelay" if name == "__ArenaMissingHeroConfirm" else "confirmDelay"
            held = device.captures[case["steps"].index(delay)]
            if held > 4:
                raise AssertionError(f"{delay}: captures {held}/4")
            allowed += held
        if shots > allowed or reads > ocr_limit:
            raise AssertionError(f"{name}: captures {shots}/{allowed}, OCR {reads}/{ocr_limit}")
        if ms > max(1000, 2 * reference):
            print(f"::warning::{name} took {ms} ms, reference {reference} ms", flush=True)
