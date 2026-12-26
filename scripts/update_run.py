"""
update_run.py — what everyone can know about the update that is running now.

Only one update.py runs at a time, but it can be started from two places: the
dashboard, or Windows' nightly task. This is how the dashboard sees one it
didn't start. In the data folder:

    update.lock       held (an OS file lock) for as long as the update lives
    update.json       which run it is, and how it ended:
                      {id, name, started_at, finished_at, exit_code, stopped}
    update.stop       the id of the run somebody wants stopped
    logs/update.log   that run's output, each line "<time>\\t<text>"

A run killed outright never writes its ending, so "running" always means
unfinished in update.json AND the lock is held.
"""

import json
import os
import time
from datetime import datetime
from pathlib import Path

# update.py's exit code when another update holds the lock: nothing was done.
ALREADY_RUNNING = 3


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _lock(handle, on):
    if os.name == "nt":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, (fcntl.LOCK_EX | fcntl.LOCK_NB) if on else fcntl.LOCK_UN)


def only_one(lock_path, wait=0.0):
    """Hold a lock for as long as this run lives, or return None if another
    update (the nightly one, or the dashboard's) already holds it. Two at once
    would double the requests each site gets and earn a rate limit. `wait`:
    seconds to keep trying, since is_locked() holds it for a moment too."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+")
    end = time.monotonic() + wait
    while True:
        try:
            _lock(handle, True)
            return handle
        except OSError:
            if time.monotonic() >= end:
                handle.close()
                return None
            time.sleep(0.1)


def is_locked(folder):
    """True while an update is alive."""
    path = Path(folder) / "update.lock"
    if not path.exists():
        return False
    handle = only_one(path)
    if handle is None:
        return True
    _lock(handle, False)
    handle.close()
    return False


def read_state(folder):
    """The latest run's update.json, or None if there is none (or it is being
    written this very moment)."""
    try:
        state = json.loads((Path(folder) / "update.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) and state.get("id") else None


def request_stop(folder, run_id):
    (Path(folder) / "update.stop").write_text(run_id, encoding="utf-8")


def read_log(folder, offset):
    """The complete lines written since `offset`, as ([(time, text)], new offset)."""
    try:
        with open(Path(folder) / "logs" / "update.log", "rb") as fh:
            fh.seek(offset)
            data = fh.read()
    except OSError:
        return [], offset
    data = data[:data.rfind(b"\n") + 1]              # leave a half-written line for later
    lines = [line.partition("\t") for line in
             data.decode("utf-8", errors="replace").replace("\r\n", "\n").split("\n")[:-1]]
    return [(at, text) for at, _, text in lines], offset + len(data)


class Run:
    """The update's own side: made once it holds the lock."""

    def __init__(self, folder, name):
        self.folder = Path(folder)
        (self.folder / "logs").mkdir(parents=True, exist_ok=True)
        self._log = open(self.folder / "logs" / "update.log", "w", encoding="utf-8")
        self.state = {"id": f"{os.getpid()}-{time.time_ns()}", "name": name,
                      "started_at": now(), "finished_at": None, "exit_code": None,
                      "stopped": False}
        self._save()

    def _save(self):
        # Written in place: Windows refuses to replace a file somebody has open.
        (self.folder / "update.json").write_text(json.dumps(self.state), encoding="utf-8")

    def write(self, text):
        at = now()
        self._log.write("".join(f"{at}\t{line}\n" for line in text.split("\n")))
        self._log.flush()

    def stop_requested(self):
        try:
            wanted = (self.folder / "update.stop").read_text(encoding="utf-8")
        except (OSError, ValueError):
            return False
        return wanted.strip() == self.state["id"]

    def finish(self, exit_code, stopped):
        self._log.close()
        self.state.update(finished_at=now(), exit_code=exit_code, stopped=stopped)
        self._save()
