"""Stonebridge (Quinn step 3b, 2026-12-14): the KPI posts' PC half, run on the box.

The posts themselves still run on GitHub (kpi-posts.yml) with the KPI code unchanged. The PC did three
small things (kpi-engine/trigger_kpi_post.ps1 + archive_kpi_posts.ps1, Windows only); this file does
the same three on the box:

  1. press "Run workflow" for every weekday whose post time (7:00 AM CT the NEXT weekday) has passed and
     that has not been posted yet; Friday posts "both" (daily + weekly). At most 7 days back.
  2. work out the text KPIs from the SMS agent's database (kpi-engine/sms_kpis.py, unchanged) and send
     them in as the workflow's `texts` input.
  3. keep the exact text of every post: each finished run's artifact kpi-posts-<run id> is saved to
     /data/kpi/archive (the PC's nightly backup copies it into the Stonebridge OneDrive "KPI Posts").

Jeff, 2026-12-14: the box never sleeps, so no 15-minute check. It acts at 7:00 AM on weekdays; if GitHub
fails it tries again once an hour. If GitHub REFUSES (an HTTP 4xx, as on 2026-11-02 when Actions was
off), the same steps run on the box (run_kpi_local.ps1's order: sheet fill, daily post, Friday weekly
summary + sheet bot), each step at most once per day; if that fails too, one Slack alert a day.

AGENTS_KPI_KEEPER: off (default) | live. The GitHub key is the secret KPI_GITHUB_TOKEN (fine-grained,
SiftStack only, Actions read and write). The KPI settings live in /data/kpi (never in the image):
  kpi.env               DATASIFT_API_KEY, KPI_SPREADSHEET_ID, KPI_SLACK_WEBHOOK_URL, KPI_COMPANY_NAME
  kpi-bot.env           the PC's kpi-bot/.env with box paths (fill_sheet.py reads only that file)
  service_account.json  the Google Sheet login
  kpi_post_last.txt     the last day posted (copied from the PC at the switch-over)
"""
from __future__ import annotations

import io
import logging
import os
import subprocess
import sys
import threading
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

TZ = ZoneInfo("America/Chicago")
APP = Path(os.environ.get("AGENTS_SMS_APP_DIR", "/app"))
KPI = Path(os.environ.get("AGENTS_KPI_DATA_DIR", "/data/kpi"))
SMS = Path(os.environ.get("AGENTS_SMS_DATA_DIR", "/data/sms_agent"))
REPO = "dsongstonebridge/SiftStack"
WORKFLOW = "kpi-posts.yml"
API = "https://api.github.com/repos/%s/actions" % REPO
RETRY = timedelta(hours=1)
GAP_S = 90
TICK_S = 60


def mode() -> str:
    m = (os.environ.get("AGENTS_KPI_KEEPER") or "off").strip().lower()
    return m if m in ("off", "live") else "off"


def via() -> str:
    """Who sends the posts. Jeff 2026-12-15 (option A): "box" = the box runs the KPI steps itself and posts
    them under Quinn's name in AGENTS_KPI_CHANNEL; GitHub is only the backup when the box run fails before
    anything was posted. "github" (default) = the old way, GitHub posts through the webhook."""
    v = (os.environ.get("AGENTS_KPI_VIA") or "github").strip().lower()
    return v if v in ("github", "box") else "github"


def kpi_channel() -> str:
    return (os.environ.get("AGENTS_KPI_CHANNEL") or "").strip()


def ops_name() -> str:
    """The ops employee's name in the roster (Jeff 2026-12-16: Quinn became Micah), for text that names him."""
    try:
        from .autopilot import kpisinks
        return kpisinks._employee("ops").display_name or "Micah"
    except Exception:  # noqa: BLE001
        return "Micah"


def quinn_env() -> dict:
    """What the KPI scripts need to post as Quinn (kpi-engine/pull_kpis.post_as_quinn). Empty unless via box."""
    if via() != "box" or not kpi_channel():
        return {}
    from . import config, slack_app
    from .autopilot import kpisinks
    if not config.SLACK_BOT_TOKEN:
        return {}
    out = {"KPI_POST_BOT_TOKEN": config.SLACK_BOT_TOKEN, "KPI_POST_CHANNEL": kpi_channel()}
    who = slack_app.identity(kpisinks._employee("ops"))
    if who.get("username"):
        out["KPI_POST_USERNAME"] = who["username"]
    if who.get("icon_url"):
        out["KPI_POST_ICON_URL"] = who["icon_url"]
    return out


def join_channel() -> bool:
    """Quinn joins the KPI channel once (public channel, channels:join); a post there needs it."""
    try:
        from .autopilot import kpisinks
        return bool(kpisinks._slack("conversations.join", {"channel": kpi_channel()}).get("ok"))
    except Exception as exc:  # noqa: BLE001
        _log("could not join the KPI channel: %s" % exc)
        return False


def _read_env(path: Path) -> dict:
    from .sms_keeper import read_env_file
    return read_env_file(path)


def child_env() -> dict:
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL") if k in os.environ}
    env.update(_read_env(KPI / "kpi.env"))
    env.update({
        "TZ": "America/Chicago", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
        "KPI_SMS_DB": str(SMS / "sms_agent.db"),
        "SMRTPHONE_STATE_FILE": str(SMS / "smrtphone_state.json"),
        "KPI_POST_ARCHIVE": str(KPI / "archive"),
        "KPI_SERVICE_ACCOUNT_FILE": str(KPI / "service_account.json"),
    })
    env.update(quinn_env())
    return env


def link_files() -> None:
    """The KPI scripts keep files beside themselves; on the box those folders are rebuilt by every
    deploy, so point them at the volume (the same trick as the number health state)."""
    pairs = [(APP / "kpi-bot" / ".env", KPI / "kpi-bot.env"),
             (APP / "kpi-bot" / "service_account.json", KPI / "service_account.json"),
             (APP / "kpi-engine" / "reports", KPI / "reports"),
             (APP / "kpi-bot" / "posts", KPI / "bot_posts")]
    (KPI / "reports").mkdir(parents=True, exist_ok=True)
    (KPI / "bot_posts").mkdir(parents=True, exist_ok=True)
    (KPI / "archive").mkdir(parents=True, exist_ok=True)
    for link, target in pairs:
        try:
            if link.is_symlink():
                continue
            if link.is_dir():
                import shutil
                shutil.rmtree(link)
            elif link.exists():
                link.unlink()
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
        except OSError as exc:
            log.warning("kpi keeper: could not link %s: %s", link.name, exc)


# ---------------------------------------------------------------- which days are due (the PC's rules)
def post_time(day: date) -> datetime:
    """7:00 AM CT the next weekday (Friday's posts on Monday)."""
    t = day + timedelta(days=1)
    while t.weekday() >= 5:
        t += timedelta(days=1)
    return datetime(t.year, t.month, t.day, 7, 0, tzinfo=TZ)


def due_days(now: datetime, last: date | None) -> list[date]:
    now = now.astimezone(TZ)
    d = (last or now.date() - timedelta(days=1)) + timedelta(days=1)
    d = max(d, now.date() - timedelta(days=7))
    out = []
    while d < now.date():
        if d.weekday() < 5 and now >= post_time(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _last_posted() -> date | None:
    f = KPI / "kpi_post_last.txt"
    try:
        return date.fromisoformat(f.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _set_last_posted(day: date) -> None:
    (KPI / "kpi_post_last.txt").write_text(day.isoformat(), encoding="ascii")


def _log(msg: str) -> None:
    log.info("kpi keeper: %s", msg)
    try:
        KPI.mkdir(parents=True, exist_ok=True)
        with open(KPI / "kpi_post_trigger.log", "a", encoding="utf-8") as fh:
            fh.write("%s  %s\n" % (datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


# ---------------------------------------------------------------- the three jobs
def text_stats(day: date, what: str) -> str:
    """sms_kpis.py's base64 JSON, or "" (a failure never blocks the post; the Texts section then says
    the stats are not available, as on the PC)."""
    out = KPI / "reports" / ("texts_%s.b64" % day.isoformat())
    try:
        out.unlink(missing_ok=True)
        args = [sys.executable, "sms_kpis.py", "--date", day.isoformat(), "--b64-out", str(out)]
        if what == "both":
            args.append("--week")
        with open(KPI / "reports" / "texts_last.log", "w", encoding="utf-8") as fh:
            subprocess.run(args, cwd=str(APP / "kpi-engine"), env=child_env(), stdout=fh,
                           stderr=subprocess.STDOUT, timeout=900)
        if out.exists():
            return out.read_text(encoding="utf-8").strip()
        _log("text stats for %s not worked out (see reports/texts_last.log)" % day)
    except Exception as exc:  # noqa: BLE001
        _log("text stats for %s failed: %s" % (day, exc))
    return ""


def _gh(method: str, url: str, **kw):
    import requests
    tok = os.environ.get("KPI_GITHUB_TOKEN", "").strip()
    headers = {"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    return requests.request(method, url, headers=headers, timeout=60, **kw)


def dispatch(day: date, what: str, texts: str) -> tuple[str, str]:
    """('ok'|'refused'|'retry', detail). A 4xx will not change by waiting (the PC's rule)."""
    inputs = {"what": what, "date": day.isoformat()}
    if texts:
        inputs["texts"] = texts
    try:
        r = _gh("POST", "%s/workflows/%s/dispatches" % (API, WORKFLOW), json={"ref": "main", "inputs": inputs})
    except Exception as exc:  # noqa: BLE001 - network: try again next hour
        return "retry", str(exc)[:200]
    if r.status_code in (200, 201, 204):
        return "ok", ""
    detail = "HTTP %s %s" % (r.status_code, r.text[:200].replace("\n", " "))
    return ("refused" if 400 <= r.status_code < 500 else "retry"), detail


def run_on_box(day: date, what: str, texts: str) -> bool:
    """run_kpi_local.ps1, step for step. Steps already done for that day are skipped, so a retry
    never posts twice. The sheet fill never blocks the posts."""
    d = day.isoformat()
    done_f = KPI / "reports" / ("kpi_local_done_%s.txt" % d)
    log_f = KPI / "reports" / ("kpi_local_%s.log" % d)
    done = set(done_f.read_text(encoding="ascii").split()) if done_f.exists() else set()
    ledger = "reports/ledger.json"

    def step(name: str, folder: str, args: list[str], extra: dict | None = None) -> bool:
        if name in done:
            return True
        env = child_env()
        env.update(extra or {})
        with open(log_f, "a", encoding="utf-8") as fh:
            fh.write("==== %s %s\n" % (datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), name))
            fh.flush()
            rc = subprocess.run([sys.executable, *args], cwd=str(APP / folder), env=env,
                                stdout=fh, stderr=subprocess.STDOUT, timeout=3600).returncode
            if rc != 0:
                fh.write("==== %s FAILED, exit %s\n" % (name, rc))
                return False
        with open(done_f, "a", encoding="ascii") as fh:
            fh.write(name + "\n")
        return True

    step("fill-sheet", "kpi-engine", ["fill_sheet.py", "--since", d])   # always an earlier day = catch-up
    if not step("daily-post", "kpi-engine",
                ["pull_kpis.py", "--from", d, "--to", d, "--slack", "auto", "--ledger", ledger],
                {"TEXT_KPIS": texts}):
        return False
    if what == "both":
        if not step("weekly-summary", "kpi-engine", ["pull_kpis.py", "--week-of", d, "--slack", "auto",
                                                     "--ledger", ledger, "--note", "Weekly summary"],
                    {"TEXT_KPIS": texts}):
            return False
        if not step("weekly-sheet-post", "kpi-bot", ["kpi_slack_bot.py"],
                    {"KPI_AS_OF": d, "TEXT_KPIS": texts}):
            return False
    return True


def posted_any(day: date) -> bool:
    """True once any Slack post step for that day finished on the box (a GitHub backup would repeat it)."""
    done_f = KPI / "reports" / ("kpi_local_done_%s.txt" % day.isoformat())
    done = set(done_f.read_text(encoding="ascii").split()) if done_f.exists() else set()
    return bool(done & {"daily-post", "weekly-summary", "weekly-sheet-post"})


def alert_once(msg: str, today: date) -> None:
    flag = KPI / ("kpi_alert_%s.txt" % today.isoformat())
    if flag.exists():
        return
    if via() == "box" and kpi_channel():
        try:
            from .autopilot import kpisinks
            ts, err = kpisinks._post(kpi_channel(), ":warning: " + msg, kpisinks._employee("ops"))
            if ts:
                flag.write_text(msg, encoding="utf-8")
                return
            _log("Slack alert as Quinn failed: %s" % err)
        except Exception as exc:  # noqa: BLE001
            _log("Slack alert as Quinn failed: %s" % exc)
    try:
        import requests
        hook = _read_env(KPI / "kpi.env").get("KPI_SLACK_WEBHOOK_URL", "")
        requests.post(hook, json={"text": ":warning: " + msg}, timeout=30)
        flag.write_text(msg, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _log("Slack alert failed: %s" % exc)


def archive() -> int:
    """archive_kpi_posts.ps1: each finished run's kpi-posts-<id> artifact, saved once."""
    done_f = KPI / "kpi_posts_archived.txt"
    handled = set(done_f.read_text(encoding="ascii").split()) if done_f.exists() else set()
    saved = 0
    try:
        runs = _gh("GET", "%s/workflows/%s/runs?per_page=20" % (API, WORKFLOW)).json().get("workflow_runs", [])
    except Exception as exc:  # noqa: BLE001
        _log("archive: could not list runs: %s" % exc)
        return 0
    for r in runs:
        rid = str(r.get("id"))
        if r.get("status") != "completed" or rid in handled:
            continue
        try:
            arts = _gh("GET", "%s/runs/%s/artifacts" % (API, rid)).json().get("artifacts", [])
            art = next((a for a in arts if a.get("name") == "kpi-posts-%s" % rid), None)
            if art is not None:
                z = _gh("GET", art["archive_download_url"])
                z.raise_for_status()
                with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
                    for n in zf.namelist():
                        if n.endswith(".txt"):
                            (KPI / "archive" / Path(n).name).write_bytes(zf.read(n))
                            saved += 1
            with open(done_f, "a", encoding="ascii") as fh:
                fh.write(rid + "\n")
            handled.add(rid)
        except Exception as exc:  # noqa: BLE001 - try again next time
            _log("archive: run %s not archived yet: %s" % (rid, exc))
    if saved:
        _log("archive: saved %d post(s)" % saved)
    return saved


class KpiKeeper:
    def __init__(self) -> None:
        self.next_try: datetime | None = None
        self.archive_until: datetime | None = None
        self.next_archive: datetime | None = None
        self.linked = False
        self.joined = False

    def tick(self, now: datetime | None = None) -> None:
        if mode() == "off":
            return
        now = (now or datetime.now(TZ)).astimezone(TZ)
        if not self.linked:
            link_files()
            self.linked = True
        due = due_days(now, _last_posted())
        if due and (self.next_try is None or now >= self.next_try):
            self.run_due(due, now)
        # the post's text: checked every 5 minutes for 2 hours after a run started
        if self.archive_until and now <= self.archive_until and (self.next_archive is None or now >= self.next_archive):
            archive()
            self.next_archive = now + timedelta(minutes=5)

    def run_due(self, due: list[date], now: datetime) -> None:
        _log("due: %s" % ", ".join(d.isoformat() for d in due))
        for i, day in enumerate(due):
            if i:
                time.sleep(GAP_S)          # one run at a time: GitHub keeps only one waiting run
            what = "both" if day.weekday() == 4 else "daily"
            texts = text_stats(day, what)
            if via() == "box":
                if not self.joined:
                    self.joined = join_channel()
                if run_on_box(day, what, texts):
                    _log("posted %s for %s from the box as Quinn" % (what, day))
                    _set_last_posted(day)
                    continue
                if posted_any(day):
                    # part of it is already in Slack: GitHub would post it twice, so the box finishes it
                    _log("FAILED part of %s for %s on the box (see reports/kpi_local_%s.log); retry in an hour"
                         % (what, day, day))
                    alert_once("Part of the KPI post for %s did not go out. %s tries again every hour." % (day, ops_name()),
                               now.date())
                    self.next_try = now + RETRY
                    return
                _log("box run for %s failed before posting; GitHub sends it instead" % day)
            status, detail = dispatch(day, what, texts)
            if status == "ok":
                _log("started %s for %s%s" % (what, day, " (catch-up)" if now.date() > post_time(day).date() else ""))
            elif status == "retry":
                _log("GitHub did not answer for %s (%s); trying again in an hour" % (day, detail))
                self.next_try = now + RETRY
                return
            else:
                _log("GitHub refused %s for %s (%s); running it on the box" % (what, day, detail))
                if not run_on_box(day, what, texts):
                    _log("FAILED: %s for %s on the box (see reports/kpi_local_%s.log)" % (what, day, day))
                    alert_once("KPI post for %s did not go out: GitHub refused it and the cloud run failed. "
                               "It tries again every hour." % day, now.date())
                    self.next_try = now + RETRY
                    return
                _log("posted %s for %s from the box" % (what, day))
            _set_last_posted(day)
            self.archive_until = now + timedelta(hours=2)
        self.next_try = None

    def status(self) -> dict:
        last = _last_posted()
        return {"mode": mode(), "via": via(), "last_posted": last.isoformat() if last else "",
                "github_key": bool(os.environ.get("KPI_GITHUB_TOKEN")),
                "settings_file": (KPI / "kpi.env").exists()}


KEEPER = KpiKeeper()


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            KEEPER.tick()
        except Exception:  # noqa: BLE001 - the keeper must outlive any one bad tick
            log.exception("kpi keeper tick failed")
        stop.wait(TICK_S)


def start_thread() -> tuple[threading.Thread, threading.Event]:
    stop = threading.Event()
    t = threading.Thread(target=_loop, args=(stop,), name="kpi-keeper", daemon=True)
    t.start()
    log.info("kpi keeper thread on, mode %s", mode())
    return t, stop
