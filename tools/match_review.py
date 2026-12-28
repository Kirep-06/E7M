"""Attach offline MaaFramework recognition results to an existing local match report.

Run with the flow-test Python environment, installed node dependencies and built agents:
python -B tools/match_review.py <index.html> --output <preview.html>
"""

import argparse
import collections
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import numpy as np
from maa.custom_action import CustomAction
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def read_json(page, marker):
    return json.JSONDecoder().raw_decode(page.split(marker, 1)[1])[0]


def has_template(node):
    if not isinstance(node, dict):
        return False
    children = node.get("all_of", []) + node.get("any_of", [])
    return "template" in node or any(map(has_template, children))


def samples(page, data):
    jobs = collections.defaultdict(set)
    for row in read_json(page, "D.push(..."):
        refs = {ref[0] for ref in row["cmp"]["refs"]}
        for sample in [row, *row["cmp"]["samples"]]:
            if sample.get("img"):
                jobs[sample["img"]].update(refs)
    for row in data["D"]:
        if not row.get("img"):
            continue
        key = row["k"]
        for name in [key, *data["A"][key].get("chain", [])]:
            if has_template(data["V"].get(name)):
                jobs[row["img"]].add(name)
    return jobs


def image(url):
    parsed = urlsplit(url)
    if parsed.scheme != "file" or parsed.netloc:
        raise ValueError("Only local screenshot files are supported")
    with Image.open(url2pathname(parsed.path)) as im:
        return np.ascontiguousarray(np.asarray(im.convert("RGB"))[:, :, ::-1])


def compact(detail):
    # Keep scores and counts only. Avoid copying OCR text and account data.
    if isinstance(detail, list):
        return [
            {"n": x["name"], "a": x["algorithm"], "b": x.get("box"), "d": compact(x.get("detail"))}
            for x in detail
        ]
    if isinstance(detail, dict):
        best = detail.get("best") or next(iter(detail.get("all", [])), {}) or {}
        return {k: best[k] for k in ("score", "count") if k in best}
    return {}


class Inspect(CustomAction):
    def __init__(self, jobs):
        super().__init__()
        self.jobs = jobs
        self.results = {}
        self.error = None

    def run(self, context, _arg):
        # One isolated recognition per named node, never run its action or next.
        try:
            for url, nodes in self.jobs.items():
                frame = image(url)
                if frame.shape[:2] != (720, 1280):
                    raise ValueError("Unexpected screenshot dimensions")
                output = self.results[url] = {}
                for name in sorted(nodes):
                    detail = context.run_recognition(name, frame)
                    output[name] = [detail.hit, compact(detail.raw_detail)] if detail else [None, {}]
            return True
        except Exception as exc:
            self.error = exc
            return False


def recognize(flow, jobs, directory):
    flow.Library.open(flow.LIB)
    flow.Toolkit.init_option(directory)
    flow.Tasker.set_stdout_level(flow.LoggingLevelEnum.Off)
    device = flow.ScreenController([{"image": "sample"}], {"sample": image(next(iter(jobs)))})
    inspect = Inspect(jobs)
    with flow.engine(device, flow.Events(device, "Arena", {}), directory, "Arena") as tasker:
        name = "ReportInspect"
        if not tasker.resource.register_custom_action(name, inspect):
            raise RuntimeError("Cannot register report recognition")
        job = tasker.post_task(name, {name: {"action": "Custom", "custom_action": name}}).wait()
        if inspect.error:
            raise inspect.error
        if not job.succeeded or device.inputs or inspect.results.keys() != jobs.keys():
            raise RuntimeError("Incomplete offline recognition")
    return inspect.results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("page", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, default=ROOT, help="Trusted built checkout used by the report")
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    if args.output.exists():
        parser.error("Use a new preview file to avoid overwriting a report")
    page = args.page.read_text(encoding="utf8")
    data = read_json(page, "const {D,A,F,V,base}=")

    # Verify nested and named conditions against both pipeline layers.
    read_nodes = """
    const fs=require('node:fs'), parse=require('jsonc-parser').parse, nodes={}
    for (const root of ['resource','resource_adb']) {
        for (const p of fs.globSync('assets/'+root+'/pipeline/**/*.json')) {
            for (const [k,v] of Object.entries(parse(fs.readFileSync(p,'utf8'))))
                nodes[k]={...nodes[k],...v}
        }
    }
    process.stdout.write(JSON.stringify(nodes))
    """
    nodes = json.loads(subprocess.check_output(["node", "-e", read_nodes], cwd=checkout))
    previous = {k: v for k, v in data["V"].items() if isinstance(v, dict)}
    if nodes.keys() != previous.keys():
        parser.error("Refresh the node inventory before measuring.")
    changed = {k: node for k, node in nodes.items() if previous[k] != node}
    version = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=checkout, text=True).strip()
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "assets", "agent"], cwd=checkout, check=True)
    sys.path.insert(0, str(checkout / "tests/flow"))
    import run as flow

    jobs = samples(page, data)
    directory = Path(tempfile.mkdtemp(prefix="maa-review-", dir=args.output.parent))
    results = recognize(flow, jobs, directory)
    start, end = "/* recognition-review:start */", "/* recognition-review:end */"
    if start in page:
        page = page[:page.index(start)] + page[page.index(end) + len(end):]
    anchor = "function drawCompare(z){"
    if page.count(anchor) != 1:
        raise ValueError("Unknown report layout")
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf8")
    report = {"version": version, "base": checkout.as_uri() + "/", "changed": changed, "results": results}
    payload = json.dumps(report, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    if script.count("/*RESULTS*/ {}") != 1:
        raise ValueError("Missing recognition result placeholder")
    script = script.replace("/*RESULTS*/ {}", payload)
    page = page.replace(anchor, start + script + end + anchor)
    args.output.write_text(page, encoding="utf8")
    print(flow.Library.version(), len(jobs), "screens,", sum(map(len, jobs.values())), "recognitions")


if __name__ == "__main__":
    main()
