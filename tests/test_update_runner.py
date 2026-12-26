"""The control page and an update it didn't start: shown, stoppable, and never
reported as a finished re-scrape."""

import os
import signal
import subprocess
import sys
import time

import pytest

import update_run
from conftest import ROOT
from web import admin

# A real second process running update.py's main(), with a scraper that never ends.
OUTSIDE = '''
import sys
from pathlib import Path
sys.path.insert(0, {scripts!r})
import update
folder = Path({folder!r})
update.DATA_DIR = update.SCRIPTS = folder
update.CANDIDATES = folder / "candidates.txt"
update.catalogue_missing = lambda path: False
sys.argv = ["update.py", *{args!r}]
sys.exit(update.main())
'''
SLOW = '''import sys, time
print("[" + sys.argv[2] + "] [1/2] audi/a3")
time.sleep({seconds})
'''


def until(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def outside(tmp_path):
    """outside(seconds, *args) starts an update.py nobody here owns."""
    started = []

    def start(seconds, *args):
        (tmp_path / "scrape.py").write_text(SLOW.format(seconds=seconds), encoding="utf-8")
        (tmp_path / "autoplius_stats.py").write_text("print('report built')", encoding="utf-8")
        code = OUTSIDE.format(scripts=str(ROOT / "scripts"), folder=str(tmp_path),
                              args=["--reads", "0", *args])
        started.append(subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL))
        return started[-1]
    yield start
    for process in started:
        if process.poll() is None:
            process.kill()
        process.wait()


def task(runner):
    return runner.snapshot()[0] or {}


def test_an_outside_update_is_shown_and_blocks_a_second(tmp_path, outside):
    runner = admin.UpdateRunner(tmp_path)
    assert runner.snapshot() == (None, [])
    outside(60, "--nightly")
    assert until(lambda: "[autogidas] [1/2] audi/a3\n" in runner.snapshot()[1])
    shown = task(runner)
    assert (shown["name"], shown["status"], shown["outside"]) == ("nightly update", "running", True)
    assert shown["sites"]["autoplius"]["state"] == "ok"
    for action in ("rescrape_all", "update", "build_report"):
        ok, message = runner.start(action)
        assert not ok and "nightly update is already running" in message
    assert runner.process is None                                  # nothing was spawned


def test_stop_ends_an_outside_update(tmp_path, outside):
    runner = admin.UpdateRunner(tmp_path)
    process = outside(60, "--nightly")
    assert until(lambda: "[autogidas] [1/2] audi/a3\n" in runner.snapshot()[1])
    assert runner.stop() == (True, "Stopped nightly update.")
    assert process.wait(5) == 1
    assert task(runner)["status"] == "stopped"
    assert not update_run.is_locked(tmp_path)
    assert runner.stop() == (False, "No task is running.")


def test_an_outside_update_that_finishes(tmp_path, outside):
    runner = admin.UpdateRunner(tmp_path)
    outside(1)
    assert until(lambda: task(runner).get("status") == "running")
    assert until(lambda: task(runner)["status"] != "running")
    shown, logs = runner.snapshot()
    assert shown["status"] == "completed" and shown["exit_code"] == 0
    assert "report built\n" in logs and "Update finished.\n" in logs
    # a dashboard started afterwards has nothing to show
    assert admin.UpdateRunner(tmp_path).snapshot() == (None, [])


@pytest.mark.skipif(os.name == "nt", reason="POSIX kill")
def test_a_killed_update_is_not_running_forever(tmp_path, outside):
    runner = admin.UpdateRunner(tmp_path)
    process = outside(3)
    assert until(lambda: task(runner).get("status") == "running")
    process.send_signal(signal.SIGKILL)
    process.wait()
    shown = task(runner)
    assert shown["status"] == "failed" and "without finishing" in shown["error"]


def test_a_lock_without_a_known_run_refuses_only_updates(tmp_path, monkeypatch):
    """An update.py from before update_run.py holds the lock but says nothing."""
    monkeypatch.setitem(admin.TASKS, "build_report", ("report build", [[sys.executable, "-c", ""]]))
    held = update_run.only_one(tmp_path / "update.lock")
    runner = admin.UpdateRunner(tmp_path)
    ok, message = runner.start("rescrape_all")
    assert not ok and "already running" in message
    assert runner.snapshot() == (None, [])
    assert runner.start("build_report")[0]
    held.close()
    assert until(lambda: task(runner)["status"] == "completed")
    assert task(runner)["outside"] is False
