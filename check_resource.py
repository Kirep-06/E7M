import argparse
import json
import re
import sys

from typing import Any, Dict, List, Set, Tuple
from pathlib import Path

from maa.resource import Resource
from maa.tasker import Tasker, LoggingLevelEnum

_CN_SUFFIX_RE = re.compile(r"^(?P<stem>.+)_cn(?P<ext>\.[^./\\]+)$", re.IGNORECASE)


def _strip_jsonc_comments(text: str) -> str:
    """移除 JSONC 中的 // 与 /* */ 注释，保留字符串字面量内容。"""
    out: List[str] = []
    i = 0
    n = len(text)
    in_str = False
    escape = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] not in ("\r", "\n"):
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _load_jsonc(path: Path) -> Dict[str, Any]:
    raw = _strip_jsonc_comments(path.read_text(encoding="utf-8"))
    # 兼容尾随逗号
    cleaned = re.sub(r",(\s*[}\]])", r"\1", raw)
    data = json.loads(cleaned)
    return data if isinstance(data, dict) else {}


def _iter_template_specs(node_name: str, reco: Any) -> List[Tuple[str, Any]]:
    if not isinstance(reco, dict):
        return []
    rtype = reco.get("type")
    param = reco.get("param") or {}
    if rtype == "TemplateMatch":
        return [(node_name, param.get("template"))]
    if rtype in ("And", "Or"):
        out: List[Tuple[str, Any]] = []
        sub_list = param.get("all_of" if rtype == "And" else "any_of") or []
        for idx, item in enumerate(sub_list):
            if isinstance(item, dict):
                out.extend(_iter_template_specs(f"{node_name}[{idx}]", item.get("recognition")))
        return out
    return []


def _check_composite_inverse(node: Dict[str, Any], path: str, all_nodes: Dict[str, Dict[str, Any]]) -> List[str]:
    reco = node.get("recognition")
    if isinstance(reco, dict):
        rtype = reco.get("type")
        param = reco.get("param") or {}
    else:
        rtype, param = reco, node
    if rtype not in ("And", "Or"):
        return []

    errors = []
    key = "all_of" if rtype == "And" else "any_of"
    for index, child in enumerate(param.get(key) or []):
        child_path = f"{path}.{key}[{index}]"
        if isinstance(child, str) and all_nodes.get(child, {}).get("inverse") is True:
            errors.append(f"{child_path}: 禁止引用设置 inverse: true 的节点 '{child}'")
        elif isinstance(child, dict):
            if child.get("inverse") is True:
                errors.append(f"{child_path}: 禁止使用设置 inverse: true 的内联节点")
            errors.extend(_check_composite_inverse(child, child_path, all_nodes))
    return errors


def check_pipeline_rules(resource_dir: Path) -> List[str]:
    """静态检查多区服双模板约定与组合识别限制。"""
    errors: List[str] = []
    pipeline_dir = resource_dir / "pipeline"
    if not pipeline_dir.is_dir():
        return errors

    is_override_layer = resource_dir.name.startswith("resource_")
    image_dir = resource_dir / "image"

    all_nodes: Dict[str, Dict[str, Any]] = {}
    parsed_files: List[Tuple[Path, Dict[str, Any]]] = []
    for json_path in sorted(pipeline_dir.rglob("*.json")):
        try:
            data = _load_jsonc(json_path)
        except Exception as exc:
            errors.append(f"{json_path}: JSON 解析失败: {exc}")
            continue
        parsed_files.append((json_path, data))
        for k, v in data.items():
            if isinstance(v, dict):
                all_nodes[k] = v

    for json_path, data in parsed_files:
        rel_file = json_path.relative_to(resource_dir).as_posix()
        for node_name, node in data.items():
            if not isinstance(node, dict):
                continue
            # 组合识别只运行子节点的识别器，子节点外层取反不会生效。
            errors.extend(_check_composite_inverse(node, f"{rel_file}::{node_name}", all_nodes))
            reco = node.get("recognition")
            if not isinstance(reco, dict):
                continue

            # 规则 1：禁止 Or 节点直接混用内联 TemplateMatch 与 OCR 回退（空帧会全掉进 OCR 造成性能退化）
            if reco.get("type") == "Or":
                direct_types: Set[str] = set()
                for item in (reco.get("param") or {}).get("any_of") or []:
                    if isinstance(item, dict):
                        srec = item.get("recognition")
                        if isinstance(srec, dict) and isinstance(srec.get("type"), str):
                            direct_types.add(srec["type"])
                if "TemplateMatch" in direct_types and "OCR" in direct_types:
                    errors.append(
                        f"{rel_file}::{node_name}: 禁止在 Or 节点直接混用 TemplateMatch 与 OCR"
                        "（字体差异请改用主资源双模板 [主图, *_cn]）"
                    )

            # 规则 2：主资源中 *_cn 模板必须跟在对应无后缀亚服主图之后
            if is_override_layer:
                continue
            for spec_name, tmpl in _iter_template_specs(node_name, reco):
                if isinstance(tmpl, str):
                    if _CN_SUFFIX_RE.match(tmpl):
                        errors.append(
                            f"{rel_file}::{spec_name}: 禁止单独使用 *_cn 模板 '{tmpl}'，"
                            "请使用 [亚服主图, *_cn] 双模板数组"
                        )
                elif isinstance(tmpl, list):
                    for idx, item in enumerate(tmpl):
                        if not isinstance(item, str):
                            continue
                        m = _CN_SUFFIX_RE.match(item)
                        if not m:
                            continue
                        primary = f"{m.group('stem')}{m.group('ext')}"
                        if primary not in tmpl:
                            errors.append(
                                f"{rel_file}::{spec_name}: 双模板 '{item}' 缺少对应亚服主图 '{primary}'"
                            )
                        elif tmpl.index(primary) > idx:
                            errors.append(
                                f"{rel_file}::{spec_name}: 亚服主图 '{primary}' 必须排在 '{item}' 之前"
                            )

    # 规则 3：主资源 image/ 下不允许存在缺少对应主图的孤儿 *_cn 图片
    if not is_override_layer and image_dir.is_dir():
        for img_path in sorted(image_dir.rglob("*")):
            if not img_path.is_file():
                continue
            m = _CN_SUFFIX_RE.match(img_path.name)
            if not m:
                continue
            primary_path = img_path.with_name(f"{m.group('stem')}{m.group('ext')}")
            if not primary_path.is_file():
                rel_img = img_path.relative_to(resource_dir).as_posix()
                errors.append(
                    f"{rel_img}: 孤儿 *_cn 模板，缺少对应亚服主图 '{primary_path.name}'"
                )

    return errors


def check(dirs: List[Path]) -> bool:
    resource = Resource()

    print(f"Checking {len(dirs)} directories...")

    for dir in dirs:
        print(f"Checking {dir}...")
        rule_errors = check_pipeline_rules(dir)
        if rule_errors:
            print(f"Pipeline rule check failed for {dir}:")
            for err in rule_errors:
                print(f"  - {err}")
            return False
        status = resource.post_bundle(dir).wait().status
        if not status.succeeded:
            print(f"Failed to check {dir}.")
            return False

    print("All directories checked.")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Check MaaFramework resource bundles."
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print full MaaFramework stdout logs (LoggingLevelEnum.All).",
    )
    parser.add_argument("directories", nargs="+", help="Resource directories to check.")
    args = parser.parse_args()

    level = LoggingLevelEnum.All if args.verbose else LoggingLevelEnum.Warn
    Tasker.set_stdout_level(level)

    dirs = [Path(arg) for arg in args.directories]
    if not check(dirs):
        sys.exit(1)


if __name__ == "__main__":
    main()
