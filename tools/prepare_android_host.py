"""Apply E7M changes to a clean MaaFwApp checkout and print the APK version code."""

import argparse
import os
import re
import subprocess
from pathlib import Path


def version_code(tag: str) -> int:
    # 旧版 v1.3.4 和 v1.3.5-beta.1 均为 1119。按版本排序，避免由宿主提交或重跑次数决定。
    match = re.fullmatch(
        r"v([2-9]|1[0-9]|20)\.(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)(?:-(alpha|beta|rc)\.([1-9][0-9]{0,2}))?",
        tag,
    )
    if not match:
        raise ValueError(f"Unsupported Android release version: {tag}")
    major, minor, patch, stage, serial = match.groups()
    release = (int(major) * 100 + int(minor)) * 100 + int(patch)
    return release * 10000 + {"alpha": 0, "beta": 1000, "rc": 2000, None: 9999}[stage] + int(serial or 0)


def replace(path: Path, old: str, new: str) -> None:
    source = path.read_text(encoding="utf-8")
    if source.count(old) != 1:
        raise ValueError(f"Unexpected MaaFwApp source in {path}: {old!r}")
    path.write_text(source.replace(old, new), encoding="utf-8", newline="\n")


def prepare(host: Path, *, with_tests: bool = False) -> None:
    patches = Path(__file__).resolve().parents[1] / "Android"
    # 本地打包通过 git archive 展开宿主，没有独立 .git。禁止 git apply
    # 向上找到 E7M 仓库后按外层路径过滤并静默跳过宿主补丁。
    patch_env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(host.resolve().parent))
    for name in (
        "clicker.patch",
        "host-pip.patch",
        "host-wait.patch",
        "host-permissions.patch",
        "host-logs.patch",
        "host-startup.patch",
        "host-debug-recording.patch",
    ):
        subprocess.run(["git", "apply", str(patches / name)], cwd=host, env=patch_env, check=True)
    if with_tests:
        subprocess.run(["git", "apply", str(patches / "host-profile-tests.patch")], cwd=host, env=patch_env, check=True)
    app = host / "app/src/main/java/com/aliothmoon/maafw"
    gradle = host / "build-logic/convention/src/main/kotlin/com/aliothmoon/maafw/gradle"
    replace(app / "constant/MiscConstants.kt", 'const val UA = "MaaFwApp"', 'const val UA = "e7m_android"')
    replace(
        app / "ui/home/UpdateSection.kt",
        'MIRRORCHYAN_SITE = "https://mirrorchyan.com/?source=MaaFwApp"',
        'MIRRORCHYAN_SITE = "https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_android"',
    )

    # 沿用 E7M v1.3.4 android/maafwapp-build.patch 的版本覆盖和 PI 修订标记。
    convention = gradle / "AndroidApplicationConventionPlugin.kt"
    replace(
        convention,
        "versionCode = gitVersionCode()",
        'versionCode = requireNotNull(textSetting("build.versionCode", "BUILD_VERSION_CODE")).toInt()',
    )
    # 调试签名不能覆盖正式版。只隔离 debug，保留 release 的升级路径。
    replace(
        convention,
        'const val DEBUG_APP_ID_SUFFIX = ".dev"',
        'const val DEBUG_APP_ID_SUFFIX = ".debug"',
    )
    installer = app / "project/PiInstaller.kt"
    replace(
        installer,
        "    private val versionCode: Int,",
        "    versionCode: Int,",
    )
    replace(
        installer,
        "    private val now: () -> Long = System::currentTimeMillis,\n) {",
        "    private val now: () -> Long = System::currentTimeMillis,\n"
        "    piRevision: String? = null,\n) {\n"
        '    private val installMarker = if (piRevision == null) versionCode.toString() else "$versionCode:$piRevision"',
    )
    replace(installer, "trim() == versionCode.toString()", "trim() == installMarker")
    replace(installer, "marker.writeText(versionCode.toString())", "marker.writeText(installMarker)")
    replace(
        app / "di/ProjectModule.kt",
        "            versionCode = BuildConfig.VERSION_CODE,",
        "            versionCode = BuildConfig.VERSION_CODE,\n"
        "            piRevision = java.util.zip.ZipFile(androidContext().applicationInfo.sourceDir).use {\n"
        '                requireNotNull(it.getEntry("assets/pi.zip")).crc.toString()\n'
        "            },",
    )

    # 复用应用设置，保留旧数据原件。独立任务库避免覆盖升级时恢复旧配置和自动排程。
    replace(app / "constant/DataStoreFile.kt", '"user_configuration.json"', '"e7m_v2_user_configuration.json"')
    replace(app / "schedule/ScheduleStrategyStore.kt", '"schedule_strategies"', '"e7m_v2_schedule_strategies"')
    replace(app / "constant/AppFiles.kt", 'PI_DIR = "pi"', 'PI_DIR = "e7m_v2_pi"')
    for suffix in ("roots", "version", "fingerprint"):
        replace(installer, f'"pi.{suffix}"', f'"e7m_v2_pi.{suffix}"')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    parser.add_argument("tag")
    parser.add_argument("--with-tests", action="store_true", help="Adapt upstream unit tests to the E7M profile")
    args = parser.parse_args()
    code = version_code(args.tag)
    prepare(args.host, with_tests=args.with_tests)
    print(code)
