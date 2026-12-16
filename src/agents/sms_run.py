"""Run one SMS-agent script on the box with the same settings the keeper gives the worker.

    python -m agents.sms_run realtor_blast status
    python -m agents.sms_run realtor_blast stage --day 1
    setsid nohup python -m agents.sms_run realtor_blast send --day 1 --confirm \
        > /data/sms_agent/logs/realtor_blast.log 2>&1 &

Only scripts in src/sms_agent run, and only with the keeper's environment (sms.env plus the box
paths); in any mode other than live the send key is dropped and the run is dry, exactly as the
worker is. Nothing else is read from the box's own secrets.
"""
from __future__ import annotations

import re
import subprocess
import sys

from .sms_keeper import APP, child_env, mode

ALLOWED = re.compile(r"^[a-z_0-9]+$")


def main(argv: list[str]) -> int:
    if not argv or not ALLOWED.match(argv[0]):
        print(__doc__)
        return 2
    script = APP / "src" / "sms_agent" / f"{argv[0]}.py"
    if not script.exists():
        print(f"no such SMS script: {script}")
        return 2
    m = mode()
    if m == "off":
        print("the SMS keeper is off on this box (AGENTS_SMS_KEEPER); refusing to run")
        return 2
    print(f"sms_run: {script.name} {' '.join(argv[1:])} (keeper mode {m})", flush=True)
    return subprocess.call([sys.executable, str(script), *argv[1:]], cwd=str(APP), env=child_env(m))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
