"""Offline tests for the Ancestry free death-index check (Jeff, 2026-12-09:
death searches use Ancestry's free search in addition to Find a Grave).
Fixture = a trimmed copy of a real logged-out results page for Darrell Soward
(d. 2023, Tulsa County), which also carries the look-alike Darrel Gene Soward
(b. California, d. 2024). No network.
Run: python tests/test_ancestry_free.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import ancestry_free  # noqa: E402
import obituary_check as oc  # noqa: E402

failures = 0


def check(name, cond):
    global failures
    print(("PASS " if cond else "FAIL ") + name)
    failures += not cond


HERE = os.path.dirname(__file__)
html = open(os.path.join(HERE, "fixtures", "ancestry_soward.html"), encoding="utf-8").read()
res = ancestry_free.parse(html)
check("parse: page data read", res["ok"] and res["items"])
fag = res["items"][0]
check("parse: Find a Grave row name, death year + county, day/month hidden placeholders dropped",
      fag["name"] == "Darrell Raymond Soward"
      and fag["death"].startswith("2023") and "Tulsa County, Oklahoma" in fag["death"]
      and "dd" not in fag["death"])
check("parse: record link built", fag.get("url", "").endswith("226331716:60525"))

# A sign-up wall is "could not run", never "no records".
wall = ancestry_free.parse("<html><title>Sign up</title><body>Create a free account</body></html>")
check("sign-up wall -> ok False with a reason", not wall["ok"] and "Sign up" in wall["reason"])

m = oc.ancestry_matches("Darrell Raymond Soward", res["items"], state="OK")
names = {x["name"] for x in m}
check("match: the real Darrell Raymond Soward", "Darrell Raymond Soward" in names)
check("match: look-alike Darrel Gene Soward (CA, 2024) ruled out",
      not any("Gene" in n for n in names))
check("match: dated death record sorted first", m and m[0]["death_record"])
check("match: wrong state finds nothing", oc.ancestry_matches("Darrell Raymond Soward",
                                                              res["items"], state="TX") == [])
check("match: different middle name ruled out",
      oc.ancestry_matches("Darrell Wayne Soward", res["items"], state="OK") == [])

# check(): offline, pages given -> Ancestry is NOT fetched unless passed in.
calls = []
real_search = ancestry_free.search
ancestry_free.search = lambda *a, **k: calls.append(a) or {"ok": True, "items": []}
try:
    out = oc.check("Darrell Raymond Soward", city="Tulsa", pages=[])
    check("check(pages=...) makes no Ancestry call", calls == [])
    check("check(pages=[]) without ancestry stays NO OBITUARY FOUND",
          out["summary"] == "NO OBITUARY FOUND" and out["ancestry"]["ran"] is False)

    out = oc.check("Darrell Raymond Soward", city="Tulsa", pages=[], ancestry=res)
    check("Ancestry death record lifts NO OBITUARY FOUND to POSSIBLE (assume dead)",
          out["summary"].startswith("POSSIBLE (Ancestry death index: Darrell Raymond Soward"))
    check("never CONFIRMED from the index alone", "CONFIRMED" not in out["summary"])
    rep = oc.report(out)
    check("report shows the Ancestry section", "ANCESTRY (free index" in rep
          and "2023, Tulsa County" in rep)

    blocked = {"ok": False, "reason": "HTTP 403", "items": []}
    out = oc.check("Darrell Raymond Soward", city="Tulsa", pages=[], ancestry=blocked)
    check("blocked Ancestry leaves the verdict alone", out["summary"] == "NO OBITUARY FOUND")
    check("blocked Ancestry reported as could not run, not 'no records'",
          "could not run (HTTP 403)" in oc.report(out))

    empty = {"ok": True, "items": [], "hit_count": 0}
    out = oc.check("Darrell Raymond Soward", city="Tulsa", pages=[], ancestry=empty)
    check("empty Ancestry result proves nothing", "proves nothing" in oc.report(out)
          and out["summary"] == "NO OBITUARY FOUND")
finally:
    ancestry_free.search = real_search

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
