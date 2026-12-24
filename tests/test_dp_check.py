"""deep_prospect_run check (Jodee's free intake, Jeff 2026-12-24): offline, every CRM call faked.

    python tests/test_dp_check.py
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import deep_prospect_run as dpr  # noqa: E402

failures = []


def check(cond, msg):
    print(("  ok    " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


seen = []


def fake_prepare(a):
    seen.append(a)
    if a.street == "2 Demo St":
        print("SKIPPED 2 Demo St, nothing created or charged: Primary number found")
        return None
    if a.street == "3 Demo St":
        return {"street": a.street, "run": Path("runs/3-demo-st"), "gate": {"verdict": "review", "reason": "not on title"}}
    if a.street == "4 Demo St":
        raise SystemExit("no DataSift record found for 4 Demo St, Demotown - create it first")
    return {"run": Path("runs/" + dpr.slug(a.street)), "row": {"First Name": "x"}, "gate": {"verdict": "clean"},
            "state": {"searched": a.search_person or "Pat Owner", "searched_at": "property" if a.search_at == "property" else "mailing"}}


dpr._prepare = fake_prepare
dpr.dps._resolve = lambda street, city, state: ("prop-" + street, "own-" + street, {})
dpr.decedent_from_board = lambda owner_uuid, uuid: "Mary Ann Example" if "5 Demo" in owner_uuid else ""
_smartskip_called = []
dpr._smartskip = lambda: _smartskip_called.append(1)

tmp = Path(tempfile.mkdtemp())
lst, out = tmp / "in.json", tmp / "out.json"
lst.write_text(json.dumps([{"street": s, "city": "Demotown"} for s in
                           ("1 Demo St", "2 Demo St", "3 Demo St", "4 Demo St", "5 Demo St")]), encoding="utf-8")
rc = dpr.cmd_check(argparse.Namespace(list=str(lst), out=str(out)))
res = {r["street"]: r for r in json.loads(out.read_text(encoding="utf-8"))}

check(rc == 0 and len(res) == 5, "every record gets a result, even after one stops with no DataSift record")
check(not _smartskip_called, "check never logs in to SmartSkip or opens an order")
check(res["1 Demo St"]["status"] == "ready" and res["1 Demo St"]["how"] == "owner of record"
      and res["1 Demo St"]["searched"] == "Pat Owner", "no Decedent line: the owner is searched")
check(res["2 Demo St"]["status"] == "skipped" and "Primary number" in res["2 Demo St"]["why"],
      "a skip keeps the runner's own reason")
check(res["3 Demo St"]["status"] == "held" and res["3 Demo St"]["why"] == "not on title", "a title hold is held, with why")
check(res["4 Demo St"]["status"] == "error" and "no DataSift record" in res["4 Demo St"]["why"],
      "a record that is not in DataSift is an error, not a crash")
five = next(a for a in seen if a.street == "5 Demo St")
check(res["5 Demo St"]["status"] == "ready" and five.search_person == "Mary Ann Example" and five.search_at == "property"
      and five.root_owner and "decedent" in res["5 Demo St"]["how"],
      "a Decedent line on the board: the decedent is searched at the property (probate rule)")
check(all(not a.restart for a in seen), "check never asks for a second search of a property")

print("%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)
