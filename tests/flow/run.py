"""Run production tasks against scripted, offline screens.

Agent setup adapted from MaaEnd/MaaEnd@bd22e81 tests/MapLocateAssertLocation/map_locate.py
(AGPL-3.0). E7M runs the task itself and validates every controller input.
"""

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path

import daily
import forge
import numpy as np
import performance
import shop_date
from controller import ScreenController
from maa.agent_client import AgentClient
from maa.context import ContextEventSink
from maa.define import LoggingLevelEnum
from maa.event_sink import NotificationType
from maa.library import Library
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import Toolkit
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "install"
LIB = INSTALL / "maafw"
ASSETS = ROOT / "assets"


def read(path):
    source = path.read_text(encoding="utf-8")
    try:
        return json.loads(source)
    except json.JSONDecodeError:
        import json5

        return json5.loads(source)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Events(ContextEventSink):
    def __init__(self, device, suite, case):
        super().__init__()
        self.device = device
        self.suite = suite
        self.observe = case.get("attach", {})
        self.forge_starts = [] if case["name"] in ("forge-relogin", "forge-skills-level-lobby-video91") else None
        self.sold_frame = f"Shop{case.get('item', 'Book')}Sold.png"
        self.receipt_frames = []
        self.gain_frames = []
        self.attach = {}
        self.nodes = []
        self.failures = []
        self.gains = []
        self.messages = []
        self.scores = []
        self.actions = []
        self.press_events = []
        self.profile = case["name"] in performance.BUDGETS
        self.recognitions = {}
        self.segments = []

    def on_node_recognition(self, context, noti_type, detail):
        if self.profile and noti_type == NotificationType.Starting:
            self.recognitions[detail.reco_id] = self.device.index

    def on_raw_notification(self, context, msg, details):
        # The typed NodeActionDetail omits the actual action and its parameters.
        if self.suite == "EpisodePush" and msg.startswith("Node.Action.") and details.get("name") in ("", "__RepeatUntilActionInner"):
            self.press_events.append((msg, details))

    def on_node_action(self, context, noti_type, detail):
        # Direct RunAction focus events carry an empty node name in MaaFramework 6.1.0-rc.1.
        gains = []
        if noti_type == NotificationType.Starting and detail.name in ("", "_GO_SERVICE_FOCUS_"):
            text = (detail.focus or {}).get("Node.Action.Starting", "")
            # Recovery and purchase can be separate lines in one notification.
            for line in re.split(r"<br\s*/?>|\n", text):
                message = re.sub(r"<[^>]+>", "", line).strip()
                self.messages.append((self.screen(), message))
                if message.startswith("已购买"):
                    gains.append(message)
                if re.search(r"共 \d+ 场|战斗胜利|战斗失败", message):
                    self.scores.append((self.screen(), message))
        if noti_type == NotificationType.Starting and detail.name:
            self.actions.append((self.screen(), detail.name))
            if self.suite in ("EpisodePush", "ArtenaForge", "Mailbox") and detail.name == "SceneObserveUnknown":
                with self.device.lock:
                    step = self.device.steps[self.device.index]
                    if step.get("afterNode") == detail.name:
                        step["hold"] = self.device.reads + 1
            if self.profile:
                self.segments.append((detail.name, time.monotonic(), sum(self.device.captures), len(self.recognitions)))
            if self.forge_starts is not None and detail.name == "__ForgeOpenSkills":
                data = context.get_node_data("ArtenaForge") or {}
                self.forge_starts.append((data.get("attach") or {}).get("Started"))
            if detail.name in self.observe and (self.forge_starts is None or detail.name not in self.attach):
                data = context.get_node_data(detail.name) or {}
                self.attach[detail.name] = data.get("attach")
        receipt = noti_type == NotificationType.Succeeded and detail.name == "__SecretShopPurchased"
        if self.suite == "SecretShop" and (gains or receipt):
            # The Go notification may precede the host callback. Both need a sold frame.
            with self.device.lock:
                screen = self.device.steps[self.device.index]["image"]
                if not self.device.reads or screen != self.sold_frame:
                    self.device.error = self.device.error or f"premature purchase on {screen}"
                if receipt:
                    self.receipt_frames.append(self.device.index)
                self.gain_frames.extend([self.device.index] * len(gains))
        self.gains.extend(gains)
        if noti_type == NotificationType.Failed:
            self.failures.append(detail.name)
        if noti_type == NotificationType.Succeeded:
            self.nodes.append(detail.name)
            if self.suite == "Arena" and detail.name == "__ArenaRefreshWatch":
                with self.device.lock:
                    step = self.device.steps[self.device.index]
                    quote = step.get("untilQuote")
                    if quote and context.get_anchor("ArenaRefreshNext") == quote:
                        step["hold"] = self.device.reads
            if self.suite in ("SecretShop", "Mailbox", "EpisodePush", "DailyFreeSummon") and detail.name:
                # Switch on the next capture, without guessing how many frames OCR needs.
                with self.device.lock:
                    step = self.device.steps[self.device.index]
                    if step.get("afterNode") == detail.name and self.device.reads:
                        step["hold"] = self.device.reads

    def screen(self):
        with self.device.lock:
            return self.device.index if self.device.reads else None


def exit_status(code):
    if os.name == "nt":
        return f"exit code {code} (0x{code & 0xFFFFFFFF:08X})"
    if code < 0:
        try:
            signame = signal.Signals(-code).name
        except ValueError:
            signame = f"signal {-code}"
        return f"return code {code} ({signame})"
    return f"exit code {code}"


@contextmanager
def agent(name, resource, device, tasker, env):
    client = AgentClient("flow-" + uuid.uuid4().hex)
    require(client.bind(resource), "cannot bind resource")
    if name == "go-service":
        require(client.register_sink(resource, device, tasker), "cannot forward agent events")
    require(client.set_timeout(30000), "cannot configure agent")
    exe = INSTALL / "agent" / (f"{name}.exe" if os.name == "nt" else name)
    process = subprocess.Popen(
        [str(exe), client.identifier], cwd=INSTALL, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    label = f"{Path(env['PI_USER_DATA_DIR']).name}: worker pid={os.getpid()} {name} pid={process.pid}"
    try:
        require(client.connect(), f"{name} connection failed")
        yield client
        require(process.poll() is None, f"{name} exited during task")
    finally:
        try:
            print(f"{label} disconnect begin", file=sys.stderr, flush=True)
            result = client.disconnect()
            print(f"{label} disconnect returned {result!r}", file=sys.stderr, flush=True)
        finally:
            try:
                status = process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
            require(status == 0, f"{label} {exit_status(status)}")


HIDDEN_TASKS = {"EquipmentEnhance", "DimensionalExploration"}


def check_task_unlisted(interface, suite):
    pending = [interface]
    seen = set()
    while pending:
        data = pending.pop()
        for task in data.get("task", []):
            require(task["name"] != suite, f"{suite} registered")
            require(task["entry"] != f"{suite}Start", f"{suite} entry registered")
        for path in data.get("import", []):
            require(path != f"tasks/{suite}.json", f"{suite} imported")
            if path not in seen:
                seen.add(path)
                pending.append(read(ASSETS / path))


@contextmanager
def engine(device, events, directory, suite, region):
    resource, tasker = Resource(), Tasker()
    interface = read(ASSETS / "interface.json")
    if suite in HIDDEN_TASKS:
        check_task_unlisted(interface, suite)
    else:
        require(f"tasks/{suite}.json" in interface["import"], f"missing {suite} import")
    ctrl = next(c for c in interface["controller"] if c["name"] == "ADB")
    bundle = next(b for b in interface["resource"] if b["name"] == region)
    require(device.post_connection().wait().succeeded, "offline controller unavailable")
    env = dict(
        os.environ,
        PI_CLIENT_LANGUAGE="zh_cn",
        PI_CONTROLLER=json.dumps(ctrl),
        PI_RESOURCE=json.dumps(bundle),
        PI_USER_DATA_DIR=str(directory),
        MAAFW_BINARY_PATH=str(LIB),
    )
    for key in ("PATH", "LD_LIBRARY_PATH"):
        env[key] = os.pathsep.join([str(LIB), env.get(key, "")])
    with ExitStack() as stack:
        client = stack.enter_context(agent("go-service", resource, device, tasker, env))
        if suite in daily.CPP:
            cpp = stack.enter_context(agent("cpp-algo", resource, device, tasker, env))
            require(daily.CPP[suite] in cpp.custom_recognition_list, f"missing {suite} recognition")
        require({"SubTask", "ClearHitCount"} <= set(client.custom_action_list), "missing Go actions")
        recognition = {
            "SecretShop": {"SecretShopStableTop", "SecretShopRememberRows", "SecretShopStableBottom", "SecretShopOfferRow"},
            "Arena": {"ArenaOpponentAim", "ArenaPvpTab", "ArenaNpcTab", "ArenaNewOpponents", "ArenaRefreshTarget"},
        }.get(suite, set())
        require(recognition <= set(client.custom_recognition_list), f"missing {suite} recognition")
        for path in bundle["path"] + ctrl["attach_resource_path"]:
            require(resource.post_bundle(ASSETS / path).wait().succeeded, f"load {path}")
        if suite == "AndroidOpenGame":
            title = resource.get_node_data("__ScenePrivateTitle")["recognition"]["param"]
            cn_title = region not in ("Default", "Huawei")
            templates = ["SceneManager/TitleCN.png"] if cn_title else [
                "SceneManager/Title.png", "SceneManager/TitleSky.png",
            ]
            require(title["template"] == templates and title["green_mask"] == cn_title,
                    f"unexpected {region} title: {title}")
        require(tasker.bind(resource, device) and tasker.inited, "cannot bind tasker")
        require(tasker.add_context_sink(events), "cannot observe task events")
        try:
            yield tasker
        except Exception:
            print(f"captures by step={device.captures}", file=sys.stderr)
            print(f"failures={events.failures} recent_nodes={events.nodes[-6:]}", file=sys.stderr)
            print(f"inputs={device.inputs} nodes={events.nodes}", file=sys.stderr)
            raise
    require(not device.error, device.error)


def options(suite, case):
    config = read(ASSETS / f"tasks/{suite}.json")
    if suite == "SecretShop":
        if "items" in case:
            items = case["items"]
            require("book" not in case and "item" not in case and isinstance(items, list), "invalid shop items")
        elif "item" in case:
            require("book" not in case and case["item"] in ("Medal", "Points"), "invalid shop item")
            items = [case["item"]]
        else:
            items = ["Book"] if case["book"] == "Yes" else []
        selected = {
            "SecretShopItems": items,
            "SecretShopRed": case.get("red", "Ignore"), "SecretShopTimes": case.get("refreshes", 0),
        }
    else:
        selected = dict(case.get("options", {}))
    entry = case.get("entry", "SecretShopStart")
    task = next(t for t in config["task"] if t["entry"] == entry)
    if suite in HIDDEN_TASKS:
        require(task["name"] == suite and entry == f"{suite}Start", f"unexpected {suite} task or entry")
    require("ADB" in task["controller"], f"ADB unavailable for {entry}")
    override = task.get("pipeline_override", {})
    if suite == "EpisodePush" and case.get("previewFixture"):
        # Historical preview fixtures explicitly exercise the disabled preview path.
        for key in override:
            override[key]["enabled"] = not override[key]["enabled"]
    if suite == "Arena":
        require(override["StuckRepairAction"]["enabled"] is False, "unexpected arena repair override")
    active = list(task.get("option", []))
    for name in active:
        option = config["option"][name]
        if option["type"] == "checkbox":
            values = selected.pop(name, option["default_case"])
            choices = {c["name"]: c for c in option["cases"]}
            require(set(values) <= choices.keys(), f"invalid {name}")
            for value in values:
                choice = choices[value]
                active.extend(choice.get("option", []))
                for node, fields in choice["pipeline_override"].items():
                    override.setdefault(node, {}).update(fields)
            continue
        if option["type"] == "input":
            field, = option["inputs"]
            count = str(selected.pop(name, field["default"]))
            require(field["pipeline_type"] == "int" and re.fullmatch(field["verify"], count), f"invalid {name}")
            patch = option["pipeline_override"]
            target, = patch.values()
            binding = target.get("attach", target)
            key, = binding
            require("attach" in target or key == "max_hit", f"unexpected {name} target")
            require(binding[key] == "{" + field["name"] + "}", f"unexpected {name} binding")
            binding[key] = int(count)
        else:
            value = selected.pop(name, option.get("default_case"))
            choice = next(c for c in option["cases"] if c["name"] == value)
            active.extend(choice.get("option", []))
            patch = choice["pipeline_override"]
        for node, fields in patch.items():
            current = override.setdefault(node, {})
            # Multiple task options can target different fields on the same node.
            for key, value in fields.items():
                if key == "attach":
                    current.setdefault(key, {}).update(value)
                else:
                    current[key] = value
    require(not selected, f"inactive options for {entry}: {selected}")
    # Replay isolated forge branches with the production recognizer and the real task options.
    if "startAt" in case:
        require(suite == "ArtenaForge" and case["startAt"] in {
            "__ForgeUnderLimit", "__ForgeLeaveGate", "__ForgeStartBattle",
        }, "unexpected isolated flow entry")
        entry = case["startAt"]
    return entry, override


def stop_task(tasker):
    stop = tasker.post_stop()
    deadline = time.monotonic() + 5
    while not stop.done and time.monotonic() < deadline:
        time.sleep(0.02)
    # The stop request runs after the cancelled task and has its own terminal callbacks.
    require(stop.done, "stop timed out")
    stop.wait()
    require(stop.succeeded, "stop failed or timed out")


def check_arena(events, steps, result, case):
    # Check both the reason for a click and its frame. Different purchases share one button.
    expected = []
    for i, step in enumerate(steps):
        if "before" in step:
            expected.append((i, step["before"]))
        if "node" in step:
            expected.append((i, step["node"]))
    watched = {name for _, name in expected} | {
        "__ArenaBuyFriendship", "__ArenaBuySky", "__ArenaRefreshFree", "__ArenaRefreshGold",
        "__ArenaNpcStart", "__ArenaPvpStart", "__ArenaMissingHeroConfirm", "__ArenaEquipConfirm",
        "__ArenaWon", "__ArenaLost", "__ArenaQuickWon", "__ArenaChanged", "__ArenaSkyReady",
    }
    # The polling node runs once per observation. Only its terminal failure is a business event.
    actions = [(i, name) for i, name in events.actions if name in watched and name != "__ArenaRefreshWatch"]
    if case.get("failedAction") == "__ArenaRefreshWatch":
        actions.append(next(e for e in reversed(events.actions) if e[1] == "__ArenaRefreshWatch"))
    require(actions == expected, f"arena actions by frame: {actions} != {expected}")
    completed = [n for _, n in expected]
    if "stopDuring" in case:
        # Cancellation during RepeatUntil can end without a terminal event for the outer action.
        require(result == "stop" and completed.pop() == case["stopDuring"], "wrong interrupted action")
    if "failedAction" in case:
        failed = case["failedAction"]
        require(events.failures.count(failed) == 1, f"expected exhausted {failed}")
        require(completed.pop() == failed, "wrong final failed arena action")
    actual = [n for n in events.nodes if n in watched and n != "__ArenaRefreshWatch"]
    require(actual == completed, f"completed arena actions: {actual} != {completed}")
    wins = losses = 0
    scores = []
    for i, step in enumerate(steps):
        if step.get("node") == "__ArenaWon":
            wins += 1
            label = "战斗胜利"
        elif step.get("node") == "__ArenaLost":
            losses += 1
            label = "战斗失败"
        else:
            continue
        scores.append((i, f"{label} · 共 {wins + losses} 场，{wins} 胜 {losses} 负"))
    if result == "success":
        scores.append((len(steps) - 1, f"共 {wins + losses} 场，{wins} 胜 {losses} 负"))
    require(events.scores == scores, f"arena scores by frame: {events.scores} != {scores}")
    require(not events.gains, "unexpected purchase receipt")
    require(events.nodes.count("__ArenaFinish") == int(result == "success"), "wrong arena finish count")


def check_long_press(events, steps):
    expected = [step["longPress"] for step in steps if "longPress" in step]
    if not expected:
        return
    starts = {d["action_id"] for msg, d in events.press_events if msg == "Node.Action.Starting"}
    presses = [d for msg, d in events.press_events if msg == "Node.Action.Succeeded"
               and d["action_details"]["action"] == "LongPress"]
    require(len(presses) == len(expected), f"unexpected long presses: {presses}")
    downs = []
    for end, target in zip(presses, expected, strict=True):
        action = end["action_details"]
        params = action["detail"]
        require(end["action_id"] in starts and end["action_id"] == action["action_id"] > 0, "wrong long press action ID")
        require(action["success"] is True and action["name"] == "__RepeatUntilActionInner", f"wrong long press: {action}")
        require(params["point"] == target["point"] and params["duration"] == target["duration"],
                f"wrong long press parameters: {params}")
        downs.append(("touch_down", params["contact"], *params["point"], params["pressure"]))
    require([event for event in events.device.inputs if event[0] == "touch_down"] == downs, "wrong long press touches")


# These end-to-end replays include several full-screen, multi-scale forbidden
# item scans, then continue through the boss and settlement. Bound the whole
# replay separately from the production deadlines for each input.
LONG_EXPLORATION = {
    "explore-rest-rank-recover", "explore-event-rank-recover",
    "explore-investment-clip-retry", "explore-investment-clip-network",
    "explore-battle-rank-complete", "explore-battle-rank-recover", "explore-battle-english-loot-login",
    "explore-investment-popups", "explore-investment-popup-groups", "explore-investment-battle-popups",
    "explore-investment-insufficient", "explore-event-warning-return",
    "explore-investment-insufficient-after-pay", "explore-investment-wrong-item",
}


# Two verified Back attempts, observation and a possible restart share the real production timeouts.
HOME_RECOVERY = {
    "start-back-unchanged", "start-login-back-restart", "start-back-exhausted",
    "mailbox-unknown-progress", "mailbox-unknown-stop", "mailbox-unknown-unchanged",
}


def run(suite, case, steps, images, directory):
    device = ScreenController(steps, images)
    events = Events(device, suite, case)
    refreshes = case.get("refreshes", 0)
    result = case.get("result", "success")
    entry, override = options(suite, case)
    if case["name"].startswith("arena-pvp-only-row-no-points-"):
        row = int(case["name"][-1])
        override[f"__ArenaPoints{row}"] = {"roi": [380, 85, 88, 48]}
        # Leave only the intended row available in the unselected list.
        for other in range(row + 1, 4):
            override[f"__ArenaAvailable{other}"] = {"roi": [20, 110, 80, 40]}
    if case["name"] == "arena-pvp-refresh-points-missing":
        # Exclude the points icon from row 3 before and after a paid refresh.
        override["__ArenaPoints3"] = {"roi": [380, 85, 88, 48]}
    if case["name"] == "arena-pvp-unknown-first":
        # Use an entirely masked part of Players.png to make row 1 unknown.
        # Its normal red detector also misses. Leave points and the other rows intact.
        override["__ArenaAvailable1"] = {"roi": [20, 110, 80, 40]}
    if case["name"] == "arena-pvp-two-marks":
        # Reuse the actual gold edge to reproduce two simultaneous selection hits.
        override["__ArenaSelected2"] = {"roi": [440, 261, 376, 17]}
    if case["name"] == "episode-star-close-retry":
        # Only the log survived the missed close prompt. Separate two real frames
        # (1.0 vs 0.99975) for this test only, keeping the popup body detector intact.
        override["SceneRewardClickToClose"] = {"threshold": 0.9999}
    if case["name"] == "start-back-exhausted":
        # Simulate a root task with no remaining close attempts.
        startup = read(ASSETS / "resource/pipeline/OpenGame.json")
        require(startup["__RestartClose"]["max_hit"] == 3, "unexpected root close budget")
        override["__RestartClose"] = {"max_hit": 0}
    if suite == "AndroidOpenGame" and case.get("shortStartupWait"):
        # Exercise the real timeout path within the worker's 60-second limit.
        startup = read(ASSETS / "resource/pipeline/OpenGame.json")
        require(startup["StartUpGameWait"]["timeout"] == 90000, "unexpected startup budget")
        override["StartUpGameWait"] = {"timeout": 2000}
    with engine(device, events, directory, suite, case.get("resource", "Default")) as tasker:
        started = time.monotonic()
        job = tasker.post_task(entry, override)
        # The shortest enabled forge timer takes a full minute after reaching the forge.
        deadline = time.monotonic() + {
            **dict.fromkeys(forge.TIMED, 85),
            "shop-refresh-31": 1200, "episode-repair-exhausted": 90, "episode-story-restart-limit": 90,
            # Keep the initial wait and the full 90 s recovery window inside the replay deadline.
            "mailbox-navigation-timeout": 150, "episode-start-exhausted": 150,
        }.get(case["name"], 120 if case["name"].startswith("shop-date-") or case["name"] in LONG_EXPLORATION | HOME_RECOVERY else 60)
        stopped = False
        while not job.done:
            if device.error or time.monotonic() >= deadline:
                stop_task(tasker)
                raise AssertionError(device.error or "test timeout")
            with device.lock:
                last = device.index == len(steps) - 1
                stop = last and device.reads >= steps[-1].get("stopAfter", float("inf"))
            if stop:
                inputs_before_stop = len(device.inputs)
                # Cancellation itself may emit Failed. Snapshot first and always stop before asserting.
                target = case.get("stopDuring")
                active = not target or (
                    bool(events.actions)
                    and (events.actions[-1][1] == target or (
                        suite in daily.SUITES and any(name == target for _, name in events.actions)
                    ))
                    and target not in events.nodes
                    and target not in events.failures
                )
                stop_task(tasker)
                require(active, f"{target} was not running when stop was requested")
                stopped = True
                break
            time.sleep(0.02)
        ended = time.monotonic()
        if not stopped:
            # The terminal status is visible before callbacks finish. Drain them before disconnecting the Agent.
            job.wait()
        captures = sum(device.captures)
        elapsed = round((ended - started) * 1000)
        print(f"METRIC {suite} {case['name']} captures={captures} elapsed_ms={elapsed}", flush=True)
        if case["name"] in forge.TIMED:
            require(elapsed >= 60000, "forge finished before the configured minute")
        if "expectedCaptures" in case:
            # Include the previous action's read-only receipt on the next screen.
            require(device.captures == case["expectedCaptures"], f"unexpected captures by step: {device.captures}")
        if "maxCaptures" in case:
            limit = case["maxCaptures"]
            require(type(limit) is int and limit > 0, "invalid capture budget")
            require(captures <= limit, f"{case['name']}: {captures} captures exceeded {limit}")
        if events.profile:
            performance.check(tasker, case, device, events, started, ended)
        print(f"{case['name']}: inputs={device.inputs} receipts={events.scores or events.gains}", flush=True)
        require(not device.error, device.error)
        require(device.pressed is None, "touch not released")
        require(device.index == len(steps) - 1, "incomplete path")
        check_long_press(events, steps)
        if suite == "SecretShop" and case["name"] == "shop-empty":
            require(job.succeeded and not stopped and not device.inputs, "empty shop selection must finish without input")
            require(not events.gains and events.nodes == ["SecretShopStart"], f"unexpected shop activity: {events.nodes}")
            return
        if suite == "CloseGame":
            # The standalone StopApp ends the task without capturing another frame.
            require(not device.reads, "unexpected capture after close")
            require(device.inputs == [("stop_app", steps[0]["stop_app"])], "expected one app close")
        else:
            require(device.reads, "terminal screen was not read")
        if result == "stop":
            require(stopped and job.status.cancelled, "expected user stop")
            require(len(device.inputs) == inputs_before_stop, "input after stop request")
        elif result == "failure":
            failure = case.get("failureNode", "SceneLoginRequired")
            require(job.failed and failure in events.failures, f"expected failure at {failure}")
        else:
            require(job.succeeded and not stopped, "task failed")
            if suite in ("SecretShop", "Arena", "Mailbox") and not case.get("redStop"):
                require("__ScenePrivateAnyEnterHomeSuccess" in events.nodes, "no return to home")
        if "homeVisits" in case:
            require(events.nodes.count("__ScenePrivateAnyEnterHomeSuccess") == case["homeVisits"], "wrong home visits")
        for node, count in Counter(case.get("expectedNodes", [])).items():
            require(events.nodes.count(node) == count, f"expected {node} {count} times, got {events.nodes.count(node)}")
        if suite == "DailyFreeSummon":
            for frame, node in events.actions:
                if node in ("__SummonLogHero", "__SummonLogArtifact"):
                    kind = "英雄" if node == "__SummonLogHero" else "神器"
                    names = [msg for i, msg in events.messages if i == frame and re.fullmatch(
                        rf"每日免费召唤获得{kind}「[^」]+」", msg
                    )]
                    require(len(names) == 1, f"missing or repeated {kind} result on frame {frame}")
        if events.forge_starts is not None:
            starts = events.forge_starts
            require(len(starts) == 2 and starts[0] == starts[1] and (starts[0] or 0) > 0,
                    f"forge timer changed across relogin: {starts}")
        if suite in daily.SUITES:
            daily.check(suite, case, steps, events)
            return
        if suite == "Arena":
            if case.get("failureNode") == "__ArenaRefreshWatch":
                # The batch deadline starts at opening, including a reconnect or a persistent quote.
                opened, = (at for index, at in device.boundaries if steps[index].get("node") == "__ArenaRefresh")
                require(29 <= ended - opened < 40, f"unexpected refresh batch duration: {ended - opened:.2f}s")
            check_arena(events, steps, result, case)
            return
        if result == "success":
            finish = case.get("redStop", "__SecretShopFinish")
            require(finish in events.nodes, f"missing {finish}")
        if case["name"] == "shop-date-red-marked":
            require(events.nodes.count("__SecretShopMarkRed") == 2, "red gear not marked again")
        openings = {
            "offer": "__SecretShopBookBuy", "refresh": "__SecretShopOpenRefresh",
            "pointsOffer": "__SecretShopPointsBuy", "medalOffer": "__SecretShopMedalBuy",
            "cnPointsOffer": "__SecretShopPointsBuy",
        }
        # The controller validates each click including retries. Each opening has one outer action.
        expected = [(i, openings[key]) for i, key in enumerate(case["steps"]) if key in openings]
        actual = [(i, name) for i, name in events.actions if name in openings.values()]
        require(actual == expected, f"shop openings by frame: {actual} != {expected}")
        require(events.nodes.count("__SecretShopRefresh") == refreshes, "wrong reservation count")
        submits = {
            "pay": "__SecretShopBookPay", "confirm": "__SecretShopConfirmRefresh",
            "medalPay": "__SecretShopMedalPay", "pointsPay": "__SecretShopPointsPay",
        }
        watched = set(submits.values())
        expected = [(i, submits[key]) for i, key in enumerate(case["steps"]) if key in submits]
        actions = [(i, name) for i, name in events.actions if name in watched]
        require(actions == expected, f"shop actions by frame: {actions} != {expected}")
        completed = [name for _, name in expected]
        interrupted = case.get("failureNode") or case.get("stopDuring")
        openings_count = case["steps"].count("refresh")
        require(openings_count == refreshes + int(case.get("interruptedOpen", False)), "unexpected number of refresh openings")
        expected_confirms = refreshes - int(interrupted == "__SecretShopOpenRefresh")
        require(completed.count(submits["confirm"]) == expected_confirms, "wrong refresh attempts")
        if case.get("stopDuring") in watched:
            require(result == "stop" and completed.pop() == case["stopDuring"], "wrong interrupted action")
        elif case.get("failureNode") in watched:
            failed = case["failureNode"]
            require(result == "failure" and completed.pop() == failed, "wrong failed submission")
            require(events.failures.count(failed) == 1, f"expected one failure at {failed}")
        actual = [name for name in events.nodes if name in watched]
        require(actual == completed, f"shop completions: {actual} != {completed}")
        require(events.nodes.count("__SecretShopPurchased") == case["purchases"], "wrong receipt count")
        if case["purchases"]:
            # An already sold listing before payment must never count as a new purchase.
            frames = []
            pending = False
            for i, key in enumerate(case["steps"]):
                if key in ("pay", "medalPay", "pointsPay"):
                    pending = True
                elif pending and steps[i]["image"] == events.sold_frame:
                    frames.append(i)
                    pending = False
            require(events.receipt_frames == events.gain_frames == frames,
                    f"shop receipt frames {events.receipt_frames}, gains {events.gain_frames}, expected {frames}")
        goods = {"Book": "圣约书签 ×5", "Medal": "神秘奖牌 ×50", "Points": "友情点数 ×50"}
        message = "已购买" + goods[case.get("item", "Book")]
        require(events.gains == [message] * case["purchases"], "incorrect purchase notification")
        fresh = completed.count(submits["confirm"]) - int(case.get("interruptedConfirm", False))
        require(events.nodes.count("__SecretShopFresh") == fresh, "wrong refresh results")
        if refreshes and ("dateChange" in case["steps"] or "continueTitle" in case["steps"]):
            totals = [msg for _, msg in events.messages if msg.startswith("本次提交刷新")]
            require(totals == [f"本次提交刷新 {refreshes}/{refreshes} 次（100%）"], f"wrong total: {totals}")
            missing = [msg for _, msg in events.messages if msg.startswith("其中未确认")]
            require(missing == (["其中未确认 1 次"] if fresh < refreshes else []), f"wrong unconfirmed: {missing}")
        require(not any(msg.startswith(("金币余额", "天空石余额")) for _, msg in events.messages), "unexpected balance")
        if "skySpent" in case:
            costs = [msg for _, msg in events.messages if msg.startswith("已确认天空石支出")]
            require(costs == [f"已确认天空石支出 {case['skySpent']:,}"], f"unexpected sky summary: {costs}")
        if "goldSpent" in case:
            costs = [msg for _, msg in events.messages if msg.startswith("金币支出")]
            require(costs == [f"金币支出（按货架标价）{case['goldSpent']:,}"], f"unexpected gold summary: {costs}")
        slides = ("__SecretShopSlide", "__SecretShopRetrySlide", "__SecretShopLastSlide")
        frames = [i for i, step in enumerate(steps) if "swipe" in step and case["steps"][i] not in ("align", "retryAlign")]
        require([i for i, name in events.actions if name == "__SecretShopAlign"] ==
                [i for i, key in enumerate(case["steps"]) if key == "align"], "unexpected shop alignment")
        attempt = 0
        for i, name in events.actions:
            require(name not in ("__SecretShopReenter", "__SecretShopRestart"), f"unexpected recovery: {name}")
            if name in ("__SecretShopFresh", "__SecretShopTopReady"):
                attempt = 0
            elif name in slides:
                require(attempt < len(slides), "fourth slide in the same scan")
                require(frames and (i, name) == (frames[0], slides[attempt]), f"unexpected slide: {i} {name}")
                frames.pop(0)
                attempt += 1
        require(not frames, f"missing slides on frames {frames}")


def check_duplicate(steps, images, point):
    """Exercise the binding itself with two payments while the dialog stays visible."""
    device = ScreenController(steps, images)
    require(device.post_connection().wait().succeeded, "cannot connect test controller")
    for attempt in range(2):
        require(device.post_screencap().wait().succeeded, "cannot show dialog")
        accepted = device.post_click(*point).wait().succeeded
        require(accepted == (attempt == 0), f"wrong click status for attempt {attempt + 1}")
    require(device.error and len(device.inputs) == 2, "repeated payment went undetected")


def worker(suite, config, case):
    name = case["name"]
    if name == "shop-refresh-31":
        # Replay all fifty reservations from the formal entry. Only the 31st opening misses.
        cycle = ["sold", "refresh", "confirm"]
        case = {**case, "steps": cycle * 30 + ["sold", "refresh", "retryOpenRefresh", "confirm"]
                + cycle * 19 + ["sold", "back", "home"]}
    steps = []
    for key in case["steps"]:
        step = config["steps"][key]
        if suite == "SecretShop" and case.get("driverErrorAt") == key:
            step = {**step, "driverError": True}
        if "retry" in step:
            # A retry may follow the network recovery input, which is counted separately.
            original = config["steps"][step["retry"]]
            previous = -2 if suite == "SecretShop" and steps and steps[-1] == config["steps"]["network"] else -1
            require(
                len(steps) >= -previous and steps[previous]["image"] == original["image"]
                and steps[previous].get("click") == original["click"],
                f"retry without matching button: {key}",
            )
            # A parent re-entry must also execute the same public action on the retry frame.
            retry = {"image": original["image"], "click": original["click"], "minDelay": 3}
            if "minDelay" in step:
                require(step["minDelay"] >= 3, "retry delay below the default observation window")
                retry["minDelay"] = step["minDelay"]
            if "actions" in step:
                require(step["actions"] == original["actions"], f"different retry action: {key}")
                retry["actions"] = original["actions"]
            step = retry
        steps.append(dict(step) if "afterNode" in step else step)
    if suite == "CloseGame":
        require(
            case["entry"] == "CloseGame"
            and case.get("result", "success") == "success"
            and len(steps) == 2
            and set(steps[0]) == {"image", "stop_app", "actions"}
            and steps[0]["actions"] == ["CloseGame"]
            and steps[1] == {"closed": True},
            "expected a single standalone CloseGame action followed by the closed state",
        )
    images = {}
    for step in steps:
        if suite == "CloseGame" and step is steps[-1]:
            continue
        image = step["image"]
        if image in images:
            continue
        if image in config.get("local", {}):
            # Local account frames stay outside the repository. Verify the full digest before use.
            digest = config["local"][image]
            if suite == "DimensionalExploration":
                path = Path(os.environ["E7M_EXPLORE_RAW"]) / image
            else:
                path, = Path(os.environ["E7M_ARENA_RAW"]).glob(f"*-{digest[:8]}.png")
            require(hashlib.sha256(path.read_bytes()).hexdigest() == digest.lower(), f"wrong frame {image}")
        else:
            region = step.get("imageResource", case.get("imageResource", case.get("resource", "Default")))
            path = ROOT / "tests/E7MTestset/ADB" / region / config.get("imageRoot", "Scene") / image
        with Image.open(path) as img:
            require(img.size == (1280, 720), f"wrong size: {image}")
            images[image] = np.asarray(img.convert("RGB"))[:, :, ::-1].copy()
    Library.open(LIB)
    directory = ROOT / "tests/maatools/flow" / name
    directory.mkdir(parents=True, exist_ok=True)
    Toolkit.init_option(directory)
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    if name in ("duplicate", "arena-duplicate"):
        print("MaaFramework", Library.version(), flush=True)
        check_duplicate(steps, images, case["duplicateClick"])
        return
    require(case.get("result", "success") in ("success", "failure", "stop"), "unknown result")
    advances = {"click_key", "click", "swipe", "longPress", "start_app", "stop_app", "hold", "holdSeconds"}
    require(not (advances & steps[-1].keys()), "last screen must be terminal")
    # Production frames use cumulative offsets from the initiating click, not retry windows.
    last_click = None
    offset = 0
    for i, step in enumerate(steps):
        if "click" in step:
            last_click = step
        if "holdSeconds" in step and name in forge.TIMED:
            offset = forge.production_offset(case, case["steps"][i], config, last_click, offset, step["holdSeconds"])
        elif "holdSeconds" in step and suite == "SecretShop" and case["steps"][i] in ("slowDateBlack", "slowDateNetwork"):
            expected = 12 if case["steps"][i] == "slowDateBlack" else 21
            require(last_click == config["steps"]["dateChange"] and offset < step["holdSeconds"] == expected,
                    "invalid date rollover timing")
            offset = step["holdSeconds"]
        elif "holdSeconds" in step and suite == "SecretShop" and name in (
            "shop-countdown-long", "shop-diamond-long", "shop-payment-countdown-long",
        ):
            # Reproduce the 20 s timeout after a shelf swipe or inside a Go input action.
            require(i and ("click" in steps[i - 1] or "swipe" in steps[i - 1])
                    and step["image"] in ("Countdown.png", "Diamond.png") and step["holdSeconds"] == 24,
                    "expected a prolonged network overlay after input")
        elif "holdSeconds" in step and name == "episode-dialogue-story":
            require(i == 1 and case["steps"][0] == "read" and step["image"] == "EpisodePush/Dialogue.png"
                    and step["holdSeconds"] == 23, "expected dialogue beyond the 20 s timeout")
        elif "holdSeconds" in step and suite == "Arena" and case["steps"][i] == "networkThroughDeadline":
            require(last_click == config["steps"]["refresh"] and steps[i - 1].get("untilQuote")
                    and step["holdSeconds"] == 31, "expected network interruption after quote selection")
        elif "holdSeconds" in step and name == "forge-fever-next-charge":
            require(i and case["steps"][i] == "stillCharged" and step["holdSeconds"] == 7
                    and step["image"] == steps[i - 1]["image"] and steps[i - 1].get("minDelay") == 5,
                    "keep the same charged button beyond the five-second retry interval")
        elif "holdSeconds" in step:
            require(i and "click" in steps[i - 1] and 0 < step["holdSeconds"] < 3, "invalid short delay")
    run(suite, case, steps, images, directory)


def home_suites():
    # Independently marked click regions, not the recognition boxes under test.
    buttons = [
        ("Arena", "arena", "ArenaNpcStart", [1154, 365, 92, 50], {}),
        ("ArtenaForge", "forge", "ArtenaForgeStart", [776, 615, 64, 52], {
            "options": {"ForgeThreshold": 999, "ForgeMinutes": 3},
            "attach": {"ArtenaForge": {"count": 999, "minutes": 3}},
        }),
        ("DailyFreeSummon", "summon", "DailyFreeSummon", [1193, 445, 33, 18], {}),
        ("DimensionalExploration", "explore", "DimensionalExplorationStart", [1186, 311, 50, 25], {}),
        ("EpisodePush", "episode", "EpisodePushStart", [1126, 155, 122, 57], {}),
        ("Forest", "forest", "ForestStart", [36, 141, 42, 43], {}),
        ("Mailbox", "mailbox", "MailboxClaimAll", [1104, 18, 43, 34], {}),
        ("SecretShop", "shop", "SecretShopStart", [30, 297, 51, 42], {"book": "Yes", "purchases": 0}),
        ("ShopEnergy", "energy", "ShopEnergy", [1180, 495, 63, 45], {}),
        ("WorldBoss", "boss", "WorldBossStart", [1216, 7, 46, 47], {}),
    ]
    for region, tag in (("Default", ""), ("CN", "cn-")):
        scene = ROOT / "tests/E7MTestset/ADB" / region / "Scene"
        images = sorted(p.name for p in scene.glob("HomeBackground-*.png", case_sensitive=True)
                        if p.is_file() and not p.is_symlink())
        require(images, f"no HomeBackground-*.png images in {scene}")
        for image in images:
            background = Path(image).stem.removeprefix("HomeBackground-")
            require(re.fullmatch(r"[a-z0-9-]+", background), f"invalid background name: {image}")
            for suite, prefix, entry, click, params in buttons:
                if region == "CN" and suite == "ArtenaForge":
                    click = [701, 620, 41, 41]
                case = {"name": f"{prefix}-home-{tag}{background}", "entry": entry, "resource": region,
                        "steps": ["home", "pending"], "result": "stop", **params}
                steps = {"home": {"image": image, "click": click}, "pending": {"image": image, "stopAfter": 1}}
                yield suite, {"steps": steps, "cases": [case]}


def balanced_shards(queue, total):
    # Timings are estimates only. The live suite is the sole source of case names.
    timings = Path(__file__).with_name("ci_seconds.tsv").read_text(encoding="utf-8")
    seconds = {}
    for line in timings.splitlines():
        if line.startswith("#"):
            continue
        name, value = line.split("\t")
        require(name not in seconds and int(value) > 0, f"invalid timing for {name}")
        seconds[name] = int(value)
    loads = [0] * total
    owners = {}
    for name in sorted(queue, key=lambda item: (-seconds.get(item, 8), item)):
        index = min(range(total), key=loads.__getitem__)
        owners[name] = index
        loads[index] += seconds.get(name, 8)
    # Preserve the original relative order within each serial worker.
    plan = [[name for name in queue if owners[name] == index] for index in range(total)]
    flat = [name for group in plan for name in group]
    require(all(plan) and len(flat) == len(set(flat)) and sorted(flat) == sorted(queue), "invalid CI partition")
    return plan


def main():
    shop = read(Path(__file__).with_name("SecretShop.json"))
    shop_date.add_cases(shop)
    arena = read(Path(__file__).with_name("Arena.json"))
    checks = {
        "duplicate": ("SecretShop", shop, {"name": "duplicate", "steps": ["pay", "wait", "sold"],
                                          "duplicateClick": (812, 508)}),
        # Same live button as the positive retry case, but no three-second observation window.
        "arena-duplicate": ("Arena", arena, {"name": "arena-duplicate", "steps": ["friend", "retryFriend", "waitFriend"],
                                            "duplicateClick": (744, 550)}),
    }
    cases = dict(checks)
    names = []
    extra = [(suite, read(Path(__file__).with_name(f"{suite}.json"))) for suite in daily.SUITES]
    for suite, config in (("SecretShop", shop), ("Arena", arena), *extra, *home_suites()):
        if suite == "AndroidOpenGame":
            # Replay the two verified title sequences with each channel's actual resource bundle.
            by_name = {case["name"]: case for case in config["cases"]}
            for channel in ("Bilibili", "Xiaomi", "Vivo", "OPPO", "HuaweiCN", "Honor", "Huawei"):
                base = by_name["start-ready-title" if channel == "Huawei" else "start-cn-title"]
                config["cases"].append({**base, "name": f"start-{channel.lower()}-title", "resource": channel,
                                        "imageResource": base.get("resource", "Default")})
        require(config["cases"], f"empty {suite} suite")
        for case in config["cases"]:
            name = case["name"]
            require(name not in cases, f"duplicate case {name}")
            cases[name] = (suite, config, case)
            names.append(name)
    require(all(re.fullmatch(r"[a-z0-9-]+", name) for name in names), "invalid case name")
    if sys.argv[1:2] == ["--worker"]:
        require(len(sys.argv) == 3 and sys.argv[2] in cases, "unknown worker case")
        worker(*cases[sys.argv[2]])
        return
    requested = sys.argv[1:]
    plan_only = requested[:1] == ["--ci-plan"]
    shard = None
    total = 12
    suites = set()
    if plan_only or requested[:1] == ["--ci-shard"]:
        if requested[-1].startswith("modules:"):
            sys.path.insert(0, str(ROOT / ".github/scripts"))
            import ci_plan

            selection = requested.pop()
            suites = ci_plan.modules(selection)
            total = ci_plan.flow_count(selection)
        if plan_only:
            require(len(requested) == 1, "usage: --ci-plan [modules:SUITES]")
        else:
            require(len(requested) == 3, "usage: --ci-shard INDEX TOTAL [modules:SUITES]")
            shard, count = map(int, requested[1:])
            require(0 <= shard < count and (count == total if suites else count in (4, 12)), "invalid CI shard")
            total = count
        requested = []
    selected = requested or names.copy()
    require(set(selected) <= set(names), f"unknown case, available: {names}")
    for suite, key in (("Arena", "E7M_ARENA_RAW"), ("DimensionalExploration", "E7M_EXPLORE_RAW")):
        local = [name for name in selected if cases[name][0] == suite and cases[name][2].get("local")]
        if local and not os.getenv(key):
            require(not requested, f"set {key} to the local frame directory")
            print(f"SKIP (no {key})", *local, flush=True)
            selected = [name for name in selected if name not in local]
    queue = [*checks, *selected]
    if suites:
        # Keep generated home, date and channel cases, plus dependent recovery paths.
        related = set(ci_plan.affected_cases(suites))
        queue = [name for name in queue if cases[name][0] in suites or name in related]
        require(related <= set(queue) and suites <= {cases[name][0] for name in queue}, "missing selected tests")
    if plan_only or suites or (shard is not None and total == 12 and os.getenv("E7M_BALANCE_FLOW") == "true"):
        plan = balanced_shards(queue, total)
        encoded = json.dumps(plan, separators=(",", ":"))
        if plan_only:
            print(encoded)
            return
        actual = hashlib.sha256(encoded.encode()).hexdigest()
        require(os.getenv("E7M_FLOW_PLAN", actual) == actual, "CI shard manifest changed")
        print(f"CI manifest {actual}, {len(queue)} unique cases", flush=True)
        queue = plan[shard]
    elif shard is not None:
        queue = queue[shard::total]
    if shard is not None:
        require(queue, "empty CI shard")
        print(f"CI shard {shard}/{total} ({len(queue)} cases)", *queue, flush=True)
    # Each child owns its framework and Agent. Bound even native connect/stop/disconnect hangs.
    failed = []
    for name in queue:
        try:
            command = [sys.executable, "-B", "-X", "faulthandler", __file__, "--worker", name]
            timeout = 1250 if name == "shop-refresh-31" else 160 if name.startswith("shop-date-") or name in LONG_EXPLORATION | HOME_RECOVERY else 100
            if name in ("mailbox-navigation-timeout", "episode-start-exhausted"):
                timeout = 190
            result = subprocess.run(command, timeout=timeout)
            if not result.returncode:
                print("PASS", name, flush=True)
                continue
            print(f"{name}: worker {exit_status(result.returncode)}", file=sys.stderr, flush=True)
        except subprocess.TimeoutExpired:
            print(f"{name} exceeded {timeout}s", file=sys.stderr)
        failed.append(name)
    require(not failed, f"failed: {failed}")


if __name__ == "__main__":
    main()
