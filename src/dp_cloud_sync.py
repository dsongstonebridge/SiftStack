"""Copy deep prospect run folders up to the cloud box, where the SMS agent now runs.

The SMS agent reads each DP run folder (state.json, the SmartSkip export, obituary_check.json,
the research notes) to find the new numbers to text and the people who are dead and must never be
named. DP runs happen on the PC, so every run folder that changes is copied to the box
(Jeff, 2026-12-14: option A, copied up automatically after each DP run).

    python src/dp_cloud_sync.py sync              # copy every folder that changed since the last copy
    python src/dp_cloud_sync.py sync --dry-run    # list what would be copied
    python src/dp_cloud_sync.py push <folder>     # copy one folder now (deep_prospect_run finish calls this)

Needs DP_CLOUD_APP (the Fly app name) in .env and flyctl logged in. Without DP_CLOUD_APP it does
nothing and says so. One tar per copy, unpacked over the box's copy of that folder (files the PC no
longer has are left on the box: the SMS agent only reads, and a stray old file is harmless).
State (what was copied, by size + time) is kept in ~/.siftstack/dp_cloud_sync.json.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402

RUNS_DIR = Path(os.getenv("SMS_AGENT_DP_RUNS_DIR") or Path(config.OUTPUT_DIR) / "deep_prospect")
BOX_DIR = "/data/sms_agent/dp_runs"
BOX_TMP = "/data/tmp"
STATE = Path.home() / ".siftstack" / "dp_cloud_sync.json"


def _app() -> str:
    return (os.getenv("DP_CLOUD_APP") or "").strip()


def _fly() -> str:
    home = Path.home() / ".fly" / "bin" / "flyctl.exe"
    return shutil.which("fly") or shutil.which("flyctl") or (str(home) if home.exists() else "")


def signature(folder: Path) -> str:
    files = [f for f in folder.rglob("*") if f.is_file()]
    return "%d:%d:%d" % (len(files), sum(f.stat().st_size for f in files),
                         int(max((f.stat().st_mtime for f in files), default=0)))


def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")


def _run(args: list[str], timeout: int = 300) -> str:
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (" ".join(args[:3]), (r.stderr or r.stdout).strip()[-300:]))
    return r.stdout


def changed(state: dict | None = None) -> list[Path]:
    state = _load() if state is None else state
    return [d for d in sorted(RUNS_DIR.iterdir()) if d.is_dir() and state.get(d.name) != signature(d)]


def push(folders: list[Path]) -> list[str]:
    """Copy these run folders to the box in ONE tar. Returns the names copied. Raises on failure."""
    app, fly = _app(), _fly()
    if not app:
        raise RuntimeError("DP_CLOUD_APP is not set in .env: nothing copied to the cloud")
    if not fly:
        raise RuntimeError("flyctl is not installed on this PC: nothing copied to the cloud")
    folders = [Path(f) for f in folders]
    if not folders:
        return []
    sigs = {f.name: signature(f) for f in folders}
    name = "dp_sync_%d.tgz" % os.getpid()
    with tempfile.TemporaryDirectory() as tmp:
        tgz = Path(tmp) / name
        with tarfile.open(tgz, "w:gz") as t:
            for f in folders:
                t.add(str(f), arcname=f.name)
        _run([fly, "ssh", "console", "-a", app, "-C", "sh -c 'mkdir -p %s; rm -f %s/%s'" % (BOX_TMP, BOX_TMP, name)])
        _run([fly, "sftp", "put", "-a", app, str(tgz), "%s/%s" % (BOX_TMP, name)], timeout=900)
    out = _run([fly, "ssh", "console", "-a", app, "-C",
                "sh -c 'tar xzf %s/%s -C %s && rm -f %s/%s && echo UNPACKED'" % (BOX_TMP, name, BOX_DIR, BOX_TMP, name)])
    if "UNPACKED" not in out:
        raise RuntimeError("the box did not confirm the unpack: %s" % out.strip()[-200:])
    state = _load()
    state.update(sigs)
    _save(state)
    return sorted(sigs)


def push_after_finish(run: Path) -> None:
    """Called by deep_prospect_run finish --commit. Never fails the finish: a miss is printed and the
    nightly `sync` copies it."""
    try:
        done = push([Path(run)])
        print("Cloud copy: %s copied to the cloud (the SMS agent there can see it now)." % ", ".join(done))
    except Exception as exc:  # noqa: BLE001
        print("WARNING: cloud copy FAILED (%s). Run `python src/dp_cloud_sync.py sync` "
              "(the nightly backup also runs it)." % exc)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", help="copy every run folder that changed since the last copy")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--mark-current", action="store_true",
                   help="record every folder as already copied, copying nothing (first setup only)")
    p = sub.add_parser("push", help="copy named run folders now")
    p.add_argument("folders", nargs="+")
    a = ap.parse_args(argv)
    if a.cmd == "push":
        print("copied:", ", ".join(push([Path(f) if Path(f).is_absolute() else RUNS_DIR / f for f in a.folders])))
        return 0
    todo = changed()
    if a.mark_current:
        state = _load()
        state.update({d.name: signature(d) for d in RUNS_DIR.iterdir() if d.is_dir()})
        _save(state)
        print("marked %d folders as already on the cloud" % len(state))
        return 0
    print("%d run folder(s) changed since the last copy%s" % (len(todo), ": " + ", ".join(d.name for d in todo) if todo else ""))
    if a.dry_run or not todo:
        return 0
    print("copied %d folder(s)" % len(push(todo)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
