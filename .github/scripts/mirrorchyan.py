"""Read-only checks shared by tag publication, MirrorChyan recovery and note edits."""

import json
import os
import re
import subprocess
import sys
from urllib.parse import urlencode
from urllib.request import urlopen

PLATFORMS = {"windows": ("amd64", "win-x64.zip"), "android": ("arm64", "android-arm64-v8a.apk")}
VERSION = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(alpha|beta|rc)\.([1-9]\d*))?", re.ASCII)


def version(tag):
    match = VERSION.fullmatch(tag)
    if not match:
        raise SystemExit(f"Unsupported version: {tag!r}")
    major, minor, patch, stage, serial = match.groups()
    return int(major), int(minor), int(patch), ("alpha", "beta", "rc", None).index(stage), int(serial or 0)


def latest(platform, channel, target):
    arch, _ = PLATFORMS[platform]
    query = urlencode({"os": platform, "arch": arch, "channel": channel, "user_agent": "e7m_ci", "cdk": ""})
    request = f"https://mirrorchyan.com/api/resources/E7M/latest?{query}"
    with urlopen(request, timeout=20) as response:
        result = json.load(response)
    data = result.get("data") or {}
    if (
        result.get("code") != 0
        or data.get("os") != platform
        or data.get("arch") != arch
        or data.get("channel") not in (channel, "stable")
    ):
        raise SystemExit(f"Cannot confirm {platform}/{channel}. Check the MirrorChyan dashboard.")
    print(f"{platform}/{channel}: {data['version_name']}")
    current = version(data["version_name"])
    if current == target and data["channel"] != channel:
        raise SystemExit(f"Expected the exact {platform}/{channel} record, got a fallback")
    return current


def check_release(tag):
    release = json.loads(subprocess.check_output(["gh", "api", f"repos/Kirep-06/E7M/releases/tags/{tag}"]))
    if release["draft"] or release["tag_name"] != tag or release["prerelease"] != ("-" in tag):
        raise SystemExit("Release tag, visibility or prerelease flag mismatch")
    required = {f"E7M-{tag}-{suffix}" for _, suffix in PLATFORMS.values()}
    required.update(f"E7M-{tag}-{platform}-host.tar.gz" for platform in PLATFORMS)
    uploaded = {a["name"] for a in release["assets"] if a["state"] == "uploaded" and a["size"] > 0}
    if missing := required - uploaded:
        raise SystemExit(f"Missing release assets: {sorted(missing)}")


def preflight(tag, operation):
    target = version(tag)
    major, minor, patch, stage, serial = target
    if not (2 <= major <= 20 and minor <= 99 and patch <= 99 and serial <= 999):
        raise SystemExit("Outside E7M V2 Android version range")
    channel = "stable" if stage == 3 else "beta"
    if operation == "prepare":
        # Allow a main hotfix while dev is testing the next minor release.
        # Beta clients also see stable. Alpha uploads are never automatic.
        first_stage = 3 if stage == 3 else min(stage, 1)
        for previous in subprocess.check_output(["git", "tag", "--list", "v*"], text=True).splitlines():
            if previous == tag or not VERSION.fullmatch(previous):
                continue
            prior = version(previous)
            if prior[3] >= first_stage and prior >= target:
                raise SystemExit(f"{tag} must follow {previous}")
        if stage == 0 or os.environ["DISTRIBUTE"] != "true":
            return
    else:
        if operation not in ("all", "notes", *PLATFORMS):
            raise SystemExit("Unsupported distribution operation")
        if stage == 0 and not (
            tag == "v2.0.0-alpha.1"
            and channel == "beta"
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_REF") == "refs/heads/dev"
        ):
            raise SystemExit("Only v2.0.0-alpha.1 may be manually distributed from dev to beta")
        check_release(tag)

    selected = [operation] if operation in PLATFORMS else PLATFORMS
    missing = []
    for platform in selected:
        current = latest(platform, channel, target)
        if current > target or (current == target and operation == "prepare"):
            raise SystemExit(f"{platform} already has {tag} or newer")
        if current < target:
            missing.append(platform)

    if operation == "prepare":
        return
    if missing and operation == "notes":
        raise SystemExit(f"Cannot sync notes before both uploads are visible: {missing}")
    if missing and (os.environ["GITHUB_RUN_ATTEMPT"] != "1" or os.environ["CONFIRMED"] != "true"):
        raise SystemExit(f"Confirm no pending upload for {missing} in MirrorChyan, then start a new manual run")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"channel={channel}", file=output)
        print(f"missing={json.dumps(missing)}", file=output)


if __name__ == "__main__":
    preflight(os.environ["TAG"], sys.argv[1])
