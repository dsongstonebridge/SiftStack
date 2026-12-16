"""Stonebridge (Quinn step 3, 2026-12-14): the SMS agent and the Number health post, run on the box
exactly as the PC's two Windows tasks ran them, so nothing depends on Jeff's PC.

  "SMS agent weekdays"  (src/sms_agent/windows_task.ps1)   ->  _tick_worker
  "Number health post"  (src/sms_agent/number_health_task.ps1)  ->  _tick_health

The SMS code itself is unchanged (src/sms_agent, the live copy from sms-agent-diego). This file only
starts it, in its own process, with its own settings: the box's secrets are NOT passed through (the
box's REISIFT_API_KEY and ANTHROPIC_API_KEY differ from the PC's, and a box-wide SMS_AGENT_* secret
would also change what the team's own sms_agent imports see). The child gets a minimal environment
plus /data/sms_agent/sms.env, a copy of the PC's .env lines the SMS code reads.

AGENTS_SMS_KEEPER:
  off       (default) nothing runs
  practice  runs on the PC's schedule with SMS_AGENT_DRY_RUN=1 and no smrtPhone key or Slack links in
            the child, so it cannot send, write a do-not-text entry, write DataSift or post to Slack;
            Number health runs with --dry-run
  live      the settings file as it is, the way the PC ran it

Schedule (business time, America/Chicago, the PC's rules):
  worker   Mon-Fri 08:00-19:00: one worker started today must be running; a worker from an earlier
           day is stopped first (never run on yesterday's settings, Jeff 2026-10-09); a crashed one is
           started again on the next tick. The worker stops itself at 7 PM.
  health   every day 07:45-19:00, every 15 minutes; number_health_post.py decides what is due.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

TZ = ZoneInfo("America/Chicago")
APP = Path(os.environ.get("AGENTS_SMS_APP_DIR", "/app"))
DATA = Path(os.environ.get("AGENTS_SMS_DATA_DIR", "/data/sms_agent"))
ENV_FILE = DATA / "sms.env"
LOGS = DATA / "logs"
TICK_S = 60

# Never handed to the child in practice mode: the send key and every Slack link.
PRACTICE_DROP = ("SMRTPHONE_API_KEY", "SMS_AGENT_SLACK_WEBHOOK", "NUMBER_HEALTH_SLACK_WEBHOOK",
                 "SLACK_WEBHOOK_URL", "SMS_AGENT_DISPO_SLACK_WEBHOOK", "TEAM_COMMUNICATION_SLACK_WEBHOOK",
                 "NUMBER_HEALTH_BOT_TOKEN", "SMS_AGENT_QUINN_BOT_TOKEN",
                 "SMS_AGENT_PROPOSAL_API_KEY")

# Number health posts as Quinn in #ai-team once live (Jeff, 2026-12-15).
NUMBER_HEALTH_CHANNEL = os.environ.get("AGENTS_NUMBER_HEALTH_CHANNEL", "C0CPC8TFMH8")


def quinn_number_health_env() -> dict:
    """What number_health_post.post_as_quinn needs. Empty if the box has no Slack bot token."""
    try:
        from . import config, slack_app
        from .autopilot import kpisinks
    except Exception:  # noqa: BLE001
        return {}
    if not config.SLACK_BOT_TOKEN or not NUMBER_HEALTH_CHANNEL:
        return {}
    out = {"NUMBER_HEALTH_BOT_TOKEN": config.SLACK_BOT_TOKEN, "NUMBER_HEALTH_CHANNEL": NUMBER_HEALTH_CHANNEL}
    try:
        who = slack_app.identity(kpisinks._employee("ops"))
    except Exception:  # noqa: BLE001
        who = {}
    if who.get("username"):
        out["NUMBER_HEALTH_USERNAME"] = who["username"]
    if who.get("icon_url"):
        out["NUMBER_HEALTH_ICON_URL"] = who["icon_url"]
    return out


# Jeff 2026-12-16: Quinn owns texting, so the texting agent's Slack posts (replies, the daily summary,
# undelivered texts, cap alerts) go to #quinn-ops under Quinn's name. "" (AGENTS_SMS_ALERTS_CHANNEL=) = the
# old #SMS webhook only. Dispo/buyer traffic is not touched (it keeps its own webhook).
SMS_ALERTS_CHANNEL = os.environ.get("AGENTS_SMS_ALERTS_CHANNEL", "C0CSNQU9Z2Q")


def quinn_sms_alerts_env() -> dict:
    """What sms_agent.escalate needs to post as Quinn. Empty if the box has no Slack bot token."""
    nh = quinn_number_health_env()
    if not nh or not SMS_ALERTS_CHANNEL:
        return {}
    out = {"SMS_AGENT_QUINN_BOT_TOKEN": nh["NUMBER_HEALTH_BOT_TOKEN"], "SMS_AGENT_QUINN_CHANNEL": SMS_ALERTS_CHANNEL}
    for k in ("USERNAME", "ICON_URL"):
        if nh.get("NUMBER_HEALTH_" + k):
            out["SMS_AGENT_QUINN_" + k] = nh["NUMBER_HEALTH_" + k]
    return out


def proposal_env() -> dict:
    """Jeff 2026-12-16: when a blocked wording is retired, Quinn proposes a replacement. The texting agent's own
    AI key is not valid, so it borrows the team's (one call per retirement, rare)."""
    try:
        from . import config
    except Exception:  # noqa: BLE001
        return {}
    if not config.ANTHROPIC_API_KEY:
        return {}
    return {"SMS_AGENT_PROPOSAL_API_KEY": config.ANTHROPIC_API_KEY,
            "SMS_AGENT_PROPOSAL_MODEL": os.environ.get("AGENTS_WORDING_MODEL", "claude-sonnet-5-5")}


def mode() -> str:
    m = (os.environ.get("AGENTS_SMS_KEEPER") or "off").strip().lower()
    return m if m in ("off", "practice", "live") else "off"


def read_env_file(path: Path = ENV_FILE) -> dict:
    """KEY=VALUE lines, # comments, optional quotes. Values are never logged."""
    out: dict = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k] = v
    return out


def child_env(m: str, file_env: dict | None = None) -> dict:
    """The SMS process's whole environment: no box secrets, the PC's settings, box paths."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL") if k in os.environ}
    env.update(file_env if file_env is not None else read_env_file())
    env.update({
        "TZ": "America/Chicago",            # the SMS code reads the plain local clock in places
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "SMS_AGENT_DATA_DIR": str(DATA),
        "SMS_AGENT_DB": str(DATA / "sms_agent.db"),
        "SMRTPHONE_STATE_FILE": str(DATA / "smrtphone_state.json"),
        "SMS_AGENT_SENDERS_FILE": str(DATA / "sms_senders.json"),
        "SMS_AGENT_DP_RUNS_DIR": str(DATA / "dp_runs"),
        # the PC fell back to a browser once (2026-11-23, a network blip); the box has no browser
        "SMS_AGENT_TRANSPORT": "api",
        "NUMBER_HEALTH_START_HOUR": "7",      # posts from 7:45 (the keeper starts it then)
    })
    if m == "live":
        env.update(quinn_number_health_env())
        env.update(quinn_sms_alerts_env())
        env.update(proposal_env())
    if m != "live":
        for k in PRACTICE_DROP:
            env.pop(k, None)
        env["SMS_AGENT_DRY_RUN"] = "1"
        env["SMS_AGENT_SLACK_FALLBACK"] = "0"
    return env


def _link_health_state() -> None:
    """number_health_post.py keeps its state at <repo>/output/number_health_post_state.json; on the
    box that folder is rebuilt by every deploy, so point that one file at the volume."""
    target = DATA / "number_health_post_state.json"
    link = APP / "output" / "number_health_post_state.json"
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.is_symlink():
            if link.exists():
                link.unlink()
            link.symlink_to(target)
    except OSError as exc:
        log.warning("sms keeper: could not link the number health state: %s", exc)


class Keeper:
    def __init__(self) -> None:
        self.worker: subprocess.Popen | None = None
        self.worker_day: str = ""
        self.health: subprocess.Popen | None = None
        self.health_slot: str = ""

    def _spawn(self, args: list[str], logfile: Path, m: str) -> subprocess.Popen:
        LOGS.mkdir(parents=True, exist_ok=True)
        fh = open(logfile, "a", encoding="utf-8")
        return subprocess.Popen([sys.executable, *args], cwd=str(APP), env=child_env(m),
                                stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)

    def tick(self, now: datetime | None = None) -> None:
        m = mode()
        if m == "off":
            return
        now = (now or datetime.now(TZ)).astimezone(TZ)
        if not ENV_FILE.exists():
            log.warning("sms keeper (%s): %s is missing, nothing started", m, ENV_FILE)
            return
        self._tick_worker(now, m)
        self._tick_health(now, m)

    def _tick_worker(self, now: datetime, m: str) -> None:
        today = now.date().isoformat()
        alive = self.worker is not None and self.worker.poll() is None
        # Practice starts 30 minutes after the PC's 8 AM build: the PC and the practice run share one
        # DataSift key and the account's request limit, and the practice must never slow the real texts.
        start = (8, 30) if m == "practice" else (8, 0)
        if now.weekday() >= 5 or not (start <= (now.hour, now.minute) and now.hour < 19):
            return
        if alive and self.worker_day == today:
            return
        if alive:
            log.info("sms keeper: stopping a worker from %s", self.worker_day)
            self.worker.terminate()
            try:
                self.worker.wait(30)
            except subprocess.TimeoutExpired:
                self.worker.kill()
        logfile = LOGS / ("sms_agent_%s.log" % today)
        self.worker = self._spawn(["src/sms_agent/cli.py", "work", "--loop"], logfile, m)
        self.worker_day = today
        log.info("sms keeper (%s): started the SMS worker, pid %s", m, self.worker.pid)

    def _tick_health(self, now: datetime, m: str) -> None:
        # 7:45 AM (Jeff 2026-12-16): the number health post goes out before the 8 AM texts start.
        if not ((7, 45) <= (now.hour, now.minute) and now.hour < 19):
            return
        slot = now.strftime("%Y-%m-%d %H:") + "%02d" % (now.minute // 15 * 15)
        if slot == self.health_slot:
            return
        if self.health is not None and self.health.poll() is None:
            return                                  # the last check is still running
        _link_health_state()
        args = ["src/sms_agent/number_health_post.py"] + (["--dry-run"] if m != "live" else [])
        self.health = self._spawn(args, LOGS / "number_health_post.log", m)
        self.health_slot = slot

    def status(self) -> dict:
        return {"mode": mode(),
                "worker": "running since %s" % self.worker_day
                if self.worker is not None and self.worker.poll() is None else "not running",
                "settings_file": ENV_FILE.exists()}


KEEPER = Keeper()


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            KEEPER.tick()
        except Exception:  # noqa: BLE001 - the keeper must outlive any one bad tick
            log.exception("sms keeper tick failed")
        stop.wait(TICK_S)


def start_thread() -> tuple[threading.Thread, threading.Event]:
    stop = threading.Event()
    t = threading.Thread(target=_loop, args=(stop,), name="sms-keeper", daemon=True)
    t.start()
    log.info("sms keeper thread on, mode %s", mode())
    return t, stop
