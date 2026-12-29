"""Fetch an immutable original build without running downloaded code."""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from zipfile import ZipFile


def download(artifact):
    archive = Path(os.environ["RUNNER_TEMP"]) / f"{int(artifact)}.zip"
    with archive.open("xb") as output:
        subprocess.run(
            ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/artifacts/{int(artifact)}/zip"],
            stdout=output,
            check=True,
            timeout=90,
        )
    return archive


def main():
    artifact, expected, record, fingerprint, commit, tree, run = os.environ["CANDIDATE"].split(":")
    with ZipFile(download(record)) as receipt:
        payload = receipt.read("build-proof.json")
    if hashlib.sha256(payload).hexdigest() != fingerprint:
        raise ValueError("Build record digest mismatch")
    data = json.loads(payload)
    target = os.environ["PLATFORM"]
    if (
        data["GITHUB_SHA"] != commit
        or data["tree"] != tree
        or data["GITHUB_RUN_ID"] != run
        or data["PACKAGE_ID"] != artifact
        or data["PACKAGE_DIGEST"].removeprefix("sha256:") != expected
        or data["target"] != target
        or not all(data.values())
        or not {"ImageVersion", "RUNNER_OS", "RUNNER_ARCH", "host", "dependencies", "agents", "sdk"} <= data.keys()
    ):
        raise ValueError("Inconsistent build identity")
    archive = download(artifact)
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Candidate digest mismatch")
    with ZipFile(archive) as package:
        names = package.namelist()
        if len(set(names)) != len(names) or any(
            name.startswith("/") or ".." in name.split("/") or "\\" in name or ":" in name for name in names
        ):
            raise ValueError("Invalid archive")
        if os.environ["PLATFORM"] == "android":
            if names != ["app-debug.apk"]:
                raise ValueError("Unexpected Android candidate")
        elif not {
            "E7M.exe",
            "MFAAvalonia.dll",
            "interface.json",
            "agent/go-service.exe",
            "agent/cpp-algo.exe",
            "maafw/MaaFramework.dll",
            "runtimes/win-x64/native/MaaFramework.dll",
        } <= set(names):
            raise ValueError("Incomplete Windows candidate")
        package.extractall("candidate")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(
            f"{target} original run {int(run)}, commit `{commit}`, tree `{tree}`, build record `{fingerprint}`",
            file=summary,
        )
    print(f"Verified original build {artifact} sha256:{expected}")


if __name__ == "__main__":
    main()
