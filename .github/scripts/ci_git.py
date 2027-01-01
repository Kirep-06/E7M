"""Bound network waits for Git transfers. Never retry builds or test assertions."""

import os
import subprocess
import sys
import time


def main():
    env = dict(os.environ, GIT_HTTP_LOW_SPEED_LIMIT="1024", GIT_HTTP_LOW_SPEED_TIME="30", GIT_TERMINAL_PROMPT="0")
    for attempt in range(3):
        if attempt:
            time.sleep(3 * attempt)
        process = subprocess.Popen(["git", *sys.argv[1:]], env=env, start_new_session=os.name != "nt")
        try:
            if process.wait(timeout=75) == 0:
                return
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=False)
            else:
                import signal

                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
        print(f"Git transfer attempt {attempt + 1}/3 failed", flush=True)
    raise SystemExit(1)


if __name__ == "__main__":
    main()
