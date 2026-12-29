"""Fetch an immutable original build without running downloaded code."""

import hashlib
import os
import subprocess
from pathlib import Path
from zipfile import ZipFile


def main():
    artifact, expected = os.environ["CANDIDATE"].split(":")
    archive = Path(os.environ["RUNNER_TEMP"]) / "candidate.zip"
    with archive.open("xb") as output:
        subprocess.run(
            ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/artifacts/{int(artifact)}/zip"],
            stdout=output,
            check=True,
            timeout=90,
        )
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
    print(f"Verified original build {artifact} sha256:{expected}")


if __name__ == "__main__":
    main()
