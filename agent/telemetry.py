"""Anonymous daily active user telemetry for E7M (Windows & Android)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import urllib.request
import uuid

DEFAULT_ENDPOINT = "https://e7m.kirep.top/ping"
REQUEST_TIMEOUT_SECONDS = 3.0
_TZ_SHANGHAI = timezone(timedelta(hours=8))
_VERSION_RE = re.compile(r'"version"\s*:\s*"([^"]+)"')
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _is_disabled_by_env() -> bool:
    return os.environ.get("E7M_NO_TELEMETRY", "").strip().lower() in _TRUTHY


def _today_shanghai() -> str:
    return datetime.now(_TZ_SHANGHAI).strftime("%Y-%m-%d")


def detect_platform() -> str:
    if (
        sys.platform == "android"
        or os.environ.get("ANDROID_ROOT")
        or os.environ.get("ANDROID_DATA")
        or os.environ.get("ANDROID_ARGUMENT")
    ):
        return "android"
    if sys.platform == "win32":
        return "windows"
    return "other"


def detect_version(base_dir: Path | None = None) -> str:
    root = base_dir if base_dir is not None else Path(__file__).resolve().parent.parent
    candidates = (
        root / "interface.json",
        root / "assets" / "interface.json",
    )
    for path in candidates:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        try:
            data = json.loads(text)
            version = data.get("version")
            if isinstance(version, str) and version.strip():
                return version.strip()[:32]
        except ValueError:
            match = _VERSION_RE.search(text)
            if match:
                return match.group(1).strip()[:32]
    return "unknown"


def _candidate_state_paths() -> list[Path]:
    override = os.environ.get("E7M_TELEMETRY_STATE_FILE", "").strip()
    if override:
        return [Path(override)]

    paths: list[Path] = []
    if detect_platform() == "windows":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            paths.append(Path(local_app_data) / "E7M" / "telemetry.json")
    try:
        paths.append(Path.home() / ".e7m_telemetry.json")
    except RuntimeError:
        pass
    paths.append(Path.cwd() / ".e7m_telemetry.json")
    paths.append(Path(tempfile.gettempdir()) / "e7m_telemetry.json")
    return paths


def _load_state(paths: list[Path]) -> tuple[Path | None, dict]:
    for path in paths:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return path, data
            except (OSError, ValueError):
                continue
    return None, {}


def _save_state(paths: list[Path], state: dict) -> Path | None:
    payload = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    for path in paths:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(payload, encoding="utf-8")
            return path
        except OSError:
            continue
    return None


def _send_ping(endpoint: str, payload: dict, timeout: float) -> bool:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": f"E7M/{payload.get('version', 'unknown')}",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return 200 <= getattr(response, "status", 0) < 300


def report_daily_active(
    *,
    endpoint: str | None = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
    async_mode: bool = True,
) -> bool:
    """Send at most one anonymous daily active ping per day.

    Returns True if a ping was dispatched (or succeeded in sync mode), False if skipped/failed.
    """
    try:
        if _is_disabled_by_env():
            return False

        paths = _candidate_state_paths()
        existing_path, state = _load_state(paths)
        if state.get("disabled") is True:
            return False

        today = _today_shanghai()
        if state.get("last_date") == today:
            return False

        uid = state.get("uid")
        if not isinstance(uid, str) or not uid.strip():
            uid = str(uuid.uuid4())
            state["uid"] = uid

        save_targets = [existing_path, *paths] if existing_path is not None else paths
        # Persist the generated uid before networking so repeated failures keep a stable id.
        _save_state(save_targets, state)

        target_url = (
            endpoint
            or os.environ.get("E7M_TELEMETRY_ENDPOINT", "").strip()
            or DEFAULT_ENDPOINT
        )
        payload = {
            "uid": uid,
            "platform": detect_platform(),
            "version": detect_version(),
        }

        def _worker() -> bool:
            try:
                if _send_ping(target_url, payload, timeout):
                    state["last_date"] = today
                    _save_state(save_targets, state)
                    return True
            except Exception:
                pass
            return False

        if async_mode:
            thread = threading.Thread(
                target=_worker,
                name="e7m-telemetry",
                daemon=True,
            )
            thread.start()
            return True

        return _worker()
    except Exception:
        return False
