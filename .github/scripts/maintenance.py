"""E7M dev 巡检。参考 MaaEnd/MaaEnd@bd22e81 的 MaaUtils、Schema 和模板维护流程 (AGPL-3.0)。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

FRAMEWORK = "repos/MaaXYZ/MaaFramework"
UTILS = "agent/cpp-algo/MaaUtils"
SCHEMA = Path("tools/schema")
REVISION = SCHEMA / "maafw-revision.txt"
SCHEMAS = ["interface", "interface_config", "interface_import", "pipeline"]
IMAGES = Path("assets/resource/image")


def output(key, value):
    if path := os.getenv("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as stream:
            print(f"{key}={value}", file=stream)


def sha(value):
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError(f"无效 Git 对象 {value!r}")
    return value


def framework_version():
    versions = set()
    for name in ("install", "android"):
        workflow = Path(f".github/workflows/{name}.yml").read_text(encoding="utf-8")
        [version] = re.findall(r"^  MAAFW_VERSION: (v[\w.-]+)$", workflow, re.MULTILINE)
        versions.add(version)
    if len(versions) != 1:
        raise ValueError("Windows 和 Android 的 MaaFramework 版本不一致")
    return versions.pop()


def github(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", f"{FRAMEWORK}/{endpoint}"]))


def maautils(apply, verify):
    tag = framework_version()
    output("release", tag)
    upstream = github(f"contents/source/MaaUtils?ref={tag}")
    if upstream["type"] != "submodule":
        raise ValueError("MaaFramework 的 source/MaaUtils 不再是子模块")
    expected = sha(upstream["sha"])
    current = sha(subprocess.check_output(["git", "rev-parse", f"HEAD:{UTILS}"], text=True).strip())
    if current == expected:
        return "", f"MaaFramework {tag} 与 MaaUtils {current} 已对齐。"
    summary = f"MaaFramework {tag} 锁定的 MaaUtils 为 {expected}，当前为 {current}。"
    if verify:
        raise SystemExit(summary)
    if apply:
        subprocess.run(["git", "submodule", "update", "--init", "--depth=1", UTILS], check=True)
        subprocess.run(["git", "-C", UTILS, "fetch", "--depth=1", "origin", expected], check=True)
        subprocess.run(["git", "-C", UTILS, "checkout", "--detach", expected], check=True)
    return UTILS, summary


def schema_files(revision):
    tree = github(f"git/trees/{revision}?recursive=1")
    if tree["truncated"]:
        raise ValueError("上游文件列表不完整")
    return {entry["path"]: sha(entry["sha"]) for entry in tree["tree"] if entry["type"] == "blob"}


def schemas(apply):
    tag = framework_version()
    target = sha(github(f"commits/{tag}")["sha"])
    baseline = sha(REVISION.read_text(encoding="utf-8").strip())
    upstream = schema_files(target)
    original = upstream if target == baseline else schema_files(baseline)
    updates = {}
    # 只接受已知上游基线或目标版本。任何本地定制都保留原样并交给人工复核。
    for name in SCHEMAS:
        path = SCHEMA / f"{name}.schema.json"
        key = f"tools/{path.name}"
        current = subprocess.check_output(["git", "hash-object", str(path)], text=True).strip()
        if current == upstream[key]:
            continue
        if current != original[key]:
            raise ValueError(f"{path} 含基线外的改动，已停止同步以保留项目自定义内容")
        data = subprocess.check_output([
            "gh", "api", f"{FRAMEWORK}/contents/{key}?ref={target}", "-H", "Accept: application/vnd.github.raw+json"
        ])
        if subprocess.check_output(["git", "hash-object", "--stdin"], input=data).decode().strip() != upstream[key]:
            raise ValueError(f"{key} 与上游对象不一致")
        json.loads(data)
        updates[path] = data
    if not updates and baseline == target:
        return "", f"通用 Schema 与 MaaFramework {tag} 一致。"
    if apply:
        for path, data in updates.items():
            path.write_bytes(data)
        REVISION.write_text(target + "\n", encoding="utf-8")
    names = ", ".join(path.name for path in updates) or "仅更新来源记录"
    return ",".join(p.as_posix() for p in [*updates, REVISION]), f"对齐 MaaFramework {tag} ({target})。{names}。"


def pixels(path):
    from PIL import Image

    with Image.open(path) as image:
        if image.format != "PNG" or image.is_animated or path.read_bytes()[24] > 8:
            raise ValueError(f"仅支持 8 位及以下的静态 PNG 模板，已跳过写入 {path}")
        return image.size, image.convert("RGBA").tobytes()


def optimize(apply, cache):
    previous = set(cache.read_text().splitlines()) if cache and cache.is_file() else set()
    optimized = set()
    count = saved = 0
    with tempfile.TemporaryDirectory() as directory:
        candidate = Path(directory) / "candidate.png"
        for path in sorted(IMAGES.rglob("*.png")):
            if path.is_symlink() or not path.resolve().is_relative_to(Path.cwd() / IMAGES):
                raise ValueError(f"模板目录外的文件 {path}")
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if digest not in previous:
                subprocess.run(["oxipng", "-q", "-o", "2", "--out", candidate, path], check=True)
                result = candidate.read_bytes()
                if len(result) < len(data):
                    if pixels(path) != pixels(candidate):
                        raise ValueError(f"优化后尺寸或像素变化 {path}")
                    count += 1
                    saved += len(data) - len(result)
                    digest = hashlib.sha256(result).hexdigest()
                    if apply:
                        path.write_bytes(result)
                candidate.unlink()
            optimized.add(digest)
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("\n".join(sorted(optimized)), encoding="utf-8")
    return (IMAGES.as_posix() if count else ""), f"{count} 张模板可无损缩小共 {saved} 字节，已核对 RGBA 像素。"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["images", "verify", "maautils", "schema"])
    parser.add_argument("--apply", action="store_true", help="写入当前工作区，默认只检查")
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    if args.task == "images":
        paths, summary = optimize(args.apply, args.cache)
    elif args.task == "schema":
        paths, summary = schemas(args.apply)
    else:
        paths, summary = maautils(args.apply, args.task == "verify")
    print(summary)
    output("changed", "true" if paths else "false")
    output("paths", paths)
    output("summary", summary)
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as stream:
            print(summary, file=stream)


if __name__ == "__main__":
    main()
