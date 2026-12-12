"""只在任务确认失败后写入提前留存的原分辨率局部画面。"""

from datetime import datetime
from pathlib import Path
import re
import struct
import zlib

import numpy as np

from agent.core.telemetry import detect_platform


MAX_BYTES = 5 * 1024 * 1024
MAX_PER_REASON = 3
_NAME = re.compile(r"\d{4}\.\d\d\.\d\d-\d\d\.\d\d\.\d\d\.\d{6}_EntryMiss_([A-Za-z0-9]+)\.png")


def _directory():
    root = Path(__file__).resolve().parents[2]
    if detect_platform() == "android":
        return root.parent / "log" / "on_error"
    return root / "debug" / "on_error"


def _encode_png(bgr):
    # Android 精简版 OpenCV 没有 imgcodecs，用标准库写 RGB PNG。
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    height, width, _ = bgr.shape
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = np.empty((height, width * 3 + 1), dtype=np.uint8)
    rows[:, 0] = 0
    rows[:, 1:].reshape(height, width, 3)[:] = bgr[:, :, ::-1]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(rows, level=3)) + chunk(b"IEND", b""))


def _trim(directory):
    counts = {}
    total = 0
    for path in sorted(directory.glob("*_EntryMiss_*.png"), reverse=True):
        match = _NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        reason = match[1]
        size = path.stat().st_size
        if counts.get(reason, 0) >= MAX_PER_REASON or total + size > MAX_BYTES:
            path.unlink()
        else:
            counts[reason] = counts.get(reason, 0) + 1
            total += size


def save_entry_miss(reason, image):
    """诊断写入失败不得覆盖原任务错误。"""
    try:
        stamp = datetime.now().strftime("%Y.%m.%d-%H.%M.%S.%f")
        name = f"{stamp}_EntryMiss_{reason}.png"
        if not _NAME.fullmatch(name):
            raise ValueError("无效的截图标识")
        data = _encode_png(image)
        if len(data) > MAX_BYTES:
            raise ValueError("截图超过容量限制")
        directory = _directory()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        with path.open("xb") as stream:
            stream.write(data)
        _trim(directory)
        print(f"[{reason}] 大厅入口漏识别截图 {name}（{len(data)} 字节）")
    except Exception as error:
        print(f"[{reason}] 入口截图保存失败 {error}")
