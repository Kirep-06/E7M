"""Plan CI shards. Timings size the matrix, never decide which live cases exist."""

import json
import math
import os
import posixpath
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
FLOW = ROOT / "tests/flow"
GO = {
    "arena": "Arena",
    "episode": "EpisodePush",
    "equipmentenhance": "EquipmentEnhance",
    "exploration": "DimensionalExploration",
    "forge": "ArtenaForge",
    "secretshop": "SecretShop",
    "shopenergy": "ShopEnergy",
    "worldboss": "WorldBoss",
}
CPP = {"Arena": "Arena", "ShopGrid": "ShopEnergy", "EquipmentGrid": "EquipmentEnhance"}
MODULES = {*GO.values(), "DailyFreeSummon", "Mailbox", "Forest"}
# These modules also supply negative predicates to shared recovery, battle and navigation.
# A false positive can block a different module on a frame outside the owner's directory.
SHARED = {"Arena", "EpisodePush", "SecretShop", "ShopEnergy", "DimensionalExploration", "Mailbox", "WorldBoss"}
SUITES = MODULES | {"AndroidOpenGame", "CloseGame"}


def agent_module(path):
    p = PurePosixPath(path)
    if (
        p.parts[:2] == ("agent", "go-service")
        and len(p.parts) == 4
        and p.suffix == ".go"
        and p.name not in ("register.go", "registry.go")
        and not p.name.endswith("_test.go")
    ):
        return GO.get(p.parts[2])
    if p.parts[:3] == ("agent", "cpp-algo", "source") and len(p.parts) == 5 and p.suffix in (".cpp", ".h"):
        return CPP.get(p.parts[3])
    return None


def owner(path):
    p = PurePosixPath(path)
    if p.parent == PurePosixPath("tests/flow"):
        if p.name == "forge.py":
            return "ArtenaForge"
        if p.suffix == ".json" and p.stem in SUITES and (ROOT / p).is_file():
            return p.stem
    if suite := agent_module(path):
        return None if suite in SHARED else suite
    if p.match("tests/*/test_*.json") and len(p.parts) == 3 and p.parts[1] in MODULES:
        return p.parts[1]
    if len(p.parts) == 5 and p.parts[:2] == ("assets", "resource") and p.parts[3] in MODULES:
        if p.parts[3] in SHARED:
            return None
        if p.parts[2] == "pipeline" and p.suffix == ".json":
            return p.parts[3]
        if p.parts[2] == "image" and p.suffix == ".png":
            # BattleAuto and shared scene handlers consume otherwise module-local images.
            pipeline = ROOT / "assets/resource/pipeline"
            template = "/".join(p.parts[3:])
            consumers = {
                f.relative_to(pipeline).parts[0]
                for f in pipeline.rglob("*.json")
                if template in f.read_text(encoding="utf-8")
            }
            if consumers == {p.parts[3]}:
                return p.parts[3]
    return None


def coverage(paths):
    suites = {owner(path) for path in paths}
    if not suites or None in suites:
        return "all"
    selection = "modules:" + ",".join(sorted(suites))
    try:
        # The live runner also supports JSON5. The bare scope job cannot parse
        # those files, so let the full suite resolve them with its own parser.
        flow_count(selection)
    except (OSError, ValueError, TypeError, KeyError):
        return "all"
    return selection


def modules(selection):
    if selection in ("all", "flow", "nodes"):
        return set()
    prefix, _, names = selection.partition(":")
    suites = set(names.split(","))
    if prefix != "modules" or not suites <= SUITES or names != ",".join(sorted(suites)):
        raise ValueError(f"Invalid test selection: {selection}")
    return suites


def affected_cases(suites):
    # Recovery may start in another module, e.g. Explore leaves the forge.
    # Follow the frame paths even when the names of these cases change.
    folders = {"Forge" if s == "ArtenaForge" else s for s in suites}
    for file in FLOW.glob("*.json"):
        config = json.loads(file.read_text(encoding="utf-8"))
        frames = set()
        for key, step in config["steps"].items():
            image = posixpath.join(config.get("imageRoot", "Scene"), step.get("image", ""))
            if posixpath.normpath(image).split("/")[0] in folders:
                frames.add(key)
        for case in config["cases"]:
            if not case.get("local") and (file.stem in suites or frames.intersection(case.get("steps", ()))):
                yield case["name"]


def flow_count(selection):
    suites = modules(selection)
    if not suites:
        return 12
    names = list(affected_cases(suites))
    if not names:
        raise ValueError("No CI cases for selected suites")
    timings = (FLOW / "ci_seconds.tsv").read_text(encoding="utf-8").splitlines()
    seconds = dict(line.split("\t") for line in timings if not line.startswith("#"))
    weight = sum(int(seconds.get(name, 8)) for name in names)
    # Budget about 145 s of replay per runner, leaving time for agent builds and setup.
    return min(12, len(names), max(1, math.ceil(weight / 145)))


def shards(selection):
    # Small module runs leave room to split expensive grid recognition without
    # expanding the already wide nightly and release matrices.
    count = flow_count(selection)
    nodes = 5 if selection.startswith("modules:") and count <= 6 else 3
    return [
        {"suite": suite, "index": index, "total": total}
        for suite, total in (("flow", count), ("nodes", nodes))
        if selection in ("all", suite) or selection.startswith("modules:")
        for index in range(total)
    ]


def expected(selection):
    return {f"{s['suite']}-{s['index']}" for s in shards(selection)}


if __name__ == "__main__":
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("shards=" + json.dumps(shards(os.environ["COVERAGE"])), file=output)
