"""Build go-service with opt-in empty event elision. E7M_GO_EVENTS=0 uses stock Go.

Run from agent/go-service. Tests require `go mod vendor` first because test
fixtures are relative to the original source tree. Isolated builds use -o.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SDK = "github.com/MaaXYZ/maa-framework-go/v4"
VERSION = "v4.1.0"
EVENT_SHA = "52ad0ee316a7905a50580b32ff128413cbadad4859cb6fb8e91b889117dc7bda"
ANCHOR = b"\teventName, eventStatus := parseEvent(msg)\n"
FILTER = b"""\tif _, skip := c.sink.(interface{ E7MSkipEmptyNodeEvents() }); skip {
		switch Event(eventName) {
		case EventNodeRecognition, EventNodeRecognitionNode, EventNodeActionNode:
			return
		}
	}
"""


def main(go, command, *args):
    original = [go, command, *args]
    if os.environ.get("E7M_GO_EVENTS") == "0":
        return subprocess.call(original)

    with tempfile.TemporaryDirectory(prefix="e7m-go-") as directory:
        tmp = Path(directory)
        root = Path.cwd()
        # Desktop setup already populated vendor. For Android and Linux CI,
        # isolate vendoring so it cannot affect a simultaneous desktop build.
        if "-mod=readonly" in args or not (root / "vendor").is_dir():
            if command != "build" or "-o" not in args:
                sys.exit("Isolated Go builds require build -o. Run go mod vendor before tests.")
            root = tmp / "service"
            shutil.copytree(Path.cwd(), root, ignore=shutil.ignore_patterns(
                "vendor", "build", ".git", "*.exe", "*.test", "*.out", "*.log"))
            subprocess.run([go, "mod", "vendor"], cwd=root, check=True)
            args = [arg for arg in args if arg != "-mod=readonly"]
            idx = args.index("-o") + 1
            args[idx] = str(Path(args[idx]).absolute())

        vendor = root / "vendor"
        modules = (vendor / "modules.txt").read_text(encoding="utf-8").splitlines()
        event = vendor / SDK / "event.go"
        data = event.read_bytes() if event.is_file() else b""
        if (f"# {SDK} {VERSION}" not in modules
                or hashlib.sha256(data).hexdigest() != EVENT_SHA or data.count(ANCHOR) != 1):
            print("Unverified Go SDK, using stock events", flush=True)
            return subprocess.call(original)

        # Only redirect the compiler. Never edit vendor, module files or GOMODCACHE.
        private = tmp / "event.go"
        private.write_bytes(data.replace(ANCHOR, ANCHOR + FILTER))
        overlay = tmp / "overlay.json"
        overlay.write_text(json.dumps({"Replace": {str(event): str(private)}}), encoding="utf-8")
        print("Go events: opt-in empty callbacks", flush=True)
        return subprocess.call([go, command, "-mod=vendor", f"-overlay={overlay}", *args], cwd=root)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
