"""Verify the offline arm64 APK against the staged PI, runtimes and native inputs."""

import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import yaml
from check_android_profile import ProfileMatcher, parse_profile_yaml

# Independent inventory from the verified arm64 v6.1.0-rc.1 Release.
FRAMEWORK_LIBS = {
    "libMaaAdbControlUnit.so",
    "libMaaAgentClient.so",
    "libMaaAgentServer.so",
    "libMaaAndroidNativeControlUnit.so",
    "libMaaControlUnit.so",
    "libMaaCustomControlUnit.so",
    "libMaaFramework.so",
    "libMaaIpcControlUnit.so",
    "libMaaRecordControlUnit.so",
    "libMaaReplayControlUnit.so",
    "libMaaToolkit.so",
    "libMaaUtils.so",
    "libfastdeploy_ppocr.so",
    "libncnn.so",
    "libonnxruntime.so",
    "libopencv_world4.so",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def verify(apk_path: Path, inputs: Path, host: Path) -> None:
    profile = inputs / "Android/profile.yaml"
    assets, includes, excludes = parse_profile_yaml(profile)
    require(assets is not None and assets.resolve() == inputs / "assets", "Unexpected assets path")
    matcher = ProfileMatcher(includes, excludes)
    files = {
        path.relative_to(assets).as_posix(): path
        for path in assets.rglob("*")
        if path.is_file() and matcher.matches(path.relative_to(assets).as_posix())
    }
    agent = yaml.safe_load(profile.read_text(encoding="utf-8"))["agent"]
    abi = "arm64-v8a"
    agents = inputs / "Android/agent-dist" / abi / "jniLibs"
    framework = host / "app/src/main/jniLibs" / abi
    strip = (
        Path(os.environ["ANDROID_HOME"])
        / "ndk"
        / os.environ["BUILD_NDK_VERSION"]
        / "toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip"
    )
    with ZipFile(apk_path) as apk:
        require(apk.testzip() is None, "APK CRC mismatch")
        with ZipFile(io.BytesIO(apk.read("assets/pi.zip"))) as pi:
            entries = [item.filename for item in pi.infolist() if not item.is_dir()]
            require(sorted(entries) == sorted(files), "PI file set mismatch")
            for name, path in files.items():
                require(pi.read(name) == path.read_bytes(), f"PI mismatch: {name}")
        runtime = json.loads(apk.read("assets/agent/agent-runtime.json"))
        require(runtime["runtimes"] == agent["runtimes"], "Runtime configuration mismatch")
        names = ["libgo-service.so", "libcpp-algo.so"]
        require([r["executable"] for r in runtime["runtimes"]] == names, "Unexpected agents")
        libs = [name for name in apk.namelist() if name.startswith("lib/") and name.endswith(".so")]
        supplied = {path.name for path in framework.glob("*.so")}
        require(
            supplied == FRAMEWORK_LIBS,
            f"Framework inventory mismatch: missing={sorted(FRAMEWORK_LIBS - supplied)}, "
            f"unexpected={sorted(supplied - FRAMEWORK_LIBS)}",
        )
        other = [
            "libagentexec.so", "libandroidx.graphics.path.so", "libbridge.so",
            "libc++_shared.so", "libdatastore_shared_counter.so", "libjnidispatch.so",
            "liblauncher.so",
        ]
        expected = [f"lib/{abi}/{name}" for name in [*FRAMEWORK_LIBS, *names, *other]]
        require(f"lib/{abi}/libtracing_perfetto.so" not in libs, "Unexpected Perfetto")
        require(sorted(libs) == sorted(expected), "Check native library inventory")
        sources = [framework / name for name in sorted(FRAMEWORK_LIBS)]
        for source in sources + [agents / name for name in names]:
            data = apk.read(f"lib/{abi}/{source.name}")
            if data != source.read_bytes():
                stripped = subprocess.check_output([strip, "--strip-unneeded", "-o", "-", source])
                require(data == stripped, f"Native library mismatch: {source.name}")
        print(f"Verified {len(files)} PI files, runtimes, {len(libs)} libraries (16 framework + 2 agents compared)")
        print("PI SHA-256:", hashlib.sha256(apk.read("assets/pi.zip")).hexdigest())


if __name__ == "__main__":
    verify(*(Path(arg).resolve() for arg in sys.argv[1:]))
