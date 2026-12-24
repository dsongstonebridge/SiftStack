"""Offline checks for src/trust_owner_check.py (Jeff's 12-18 trust-owner method, Jodee 4a3). No network.

    cd src && python ../tests/test_trust_owner_check.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import trust_owner_check as t  # noqa: E402

FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def names(text):
    return [p["full"] for p in t.people_from_name(text)]


# ---------------------------------------------------------------- names
ok(names("SMITH JOHN REV TRUST") == ["John Smith"], "county trust name")
ok(names("JOHN AND MARY SMITH REVOCABLE TRUST") == ["John Smith", "Mary Smith"], "natural two people")
ok(names("SMITH JOHN & MARY") == ["John Smith", "Mary Smith"], "county two people")
ok(names("SAMPLE, PAT MARIE DEMO REV TRUST") == ["Pat Marie Demo Sample"], "comma = LAST, FIRST")
ok(names("MILLER JAMES SR REV LIV TR") == ["James Miller"], "suffix + trust words dropped")
ok(names("ACME HOLDINGS LLC") == [], "a business names no person")
ok(names("THE TRUST") == [], "trust words only")
ok(t.is_person({"first_name": "John", "last_name": "Smith", "company": "Smith Trust"}), "trust kept in company = person")
ok(not t.is_person({"first_name": "", "last_name": "Smith Rev Trust"}), "trust in last name = not a person")


# ---------------------------------------------------------------- fakes
class FakeAPI:
    def __init__(self, props, owners):
        self.props, self.owners, self.boards, self.writes = props, owners, {}, []

    def get_property(self, u):
        p = dict(self.props[u])
        p["owner"] = dict(self.owners[p["owner_uuid"]])
        return p

    def get_owner(self, u):
        return dict(self.owners[u])

    def update_owner_name(self, u, first, last):
        self.writes.append((u, first, last))
        self.owners[u].update(first_name=first, last_name=last, type="trust")

    def post_property_message_board(self, u, text):
        self.boards.setdefault(u, []).insert(0, {"message": "Jodee here, " + text})

    def get_property_message_board(self, u):
        return self.boards.get(u, [])


def owner(u, first="", last="", company=""):
    return {"uuid": u, "first_name": first, "last_name": last, "company": company, "type": "trust",
            "address": {"state": "OK"}}


DEAD = {"Robert Jones"}


def death(name, **kw):
    return {"summary": "CONFIRMED obituary found" if name in DEAD else "no record found"}


def section_for(titles, sales=None):
    def section(street, city, person):
        return {"data": {"account": "R1", "situs": {"owner": titles.get(street, "")}, "sales": (sales or {}).get(street, [])}}
    return section


props = {
    "p1": {"owner_uuid": "o1"}, "p2": {"owner_uuid": "o2"}, "p3": {"owner_uuid": "o3"},
    "p4": {"owner_uuid": "o4"}, "p5": {"owner_uuid": "o5"}, "p6": {"owner_uuid": "o1"},
    "p7": {"owner_uuid": "o7"}, "p8": {"owner_uuid": "o8"},
}
owners = {
    "o1": owner("o1", last="Smith John Rev Trust"),
    "o2": owner("o2", last="Jones Robert & Linda Trust"),
    "o3": owner("o3", company="Doe Special Needs Trust"),
    "o4": owner("o4", company="Family Trust"),
    "o5": owner("o5", first="Mary", last="Brown"),
    "o7": owner("o7", company="Equity Trust Company Custodian FBO Pat Green"),
    "o8": owner("o8", company="Lee Family Trust"),
}
rows = [{"record_uuid": k, "street": "%s Main St" % k, "city": "Tulsa"} for k in props]
titles = {"p4 Main St": "WHITE TOM & ANN", "p8 Main St": "LEE FAMILY TRUST"}
sales = {"p8 Main St": [{"grantor": "LEE DAVID & SUE", "grantee": "LEE FAMILY TRUST", "sale_price": 0}]}
api = FakeAPI(props, owners)
res = t.propose(rows, api=api, death=death, section=section_for(titles, sales))
by = {r["record_uuid"]: r for r in res}

ok(len(res) == 7, "one owner once: p6 shares o1 with p1 (got %d)" % len(res))
ok(by["p1"]["group"] == "A" and by["p1"]["proposed"]["full"] == "John Smith", "A: the trust name names one person")
ok(by["p1"].get("also") == [{"record_uuid": "p6", "street": "p6 Main St"}], "shared owner lists its other house")
ok(by["p2"]["group"] == "C" and by["p2"]["proposed"]["full"] == "Linda Jones", "dead first-named -> next living person, C")
ok(by["p3"]["group"] == "C" and by["p3"]["proposed"] is None, "special needs trust = leave alone")
ok(by["p4"]["proposed"]["full"] == "Tom White" and "Assessor" in by["p4"]["source"], "Assessor owner of record used")
ok(by["p5"]["group"] == "-", "already a person = nothing to do")
ok(by["p7"]["group"] == "C" and by["p7"]["proposed"]["full"] == "Pat Green", "custodian FBO = the investor, C")
ok(by["p8"]["proposed"]["full"] == "David Lee" and "deed" in by["p8"]["source"], "$0 deed into the trust names the couple")
ok([r["group"] for r in res] == sorted([r["group"] for r in res], key="ABCDE-".index), "A first, then B, C, D")
ok([r["n"] for r in res] == list(range(1, 8)), "numbered 1..7")
ok(api.writes == [] and api.boards == {}, "propose writes nothing")

# ---------------------------------------------------------------- apply
items = [dict(by["p1"], decision="yes"), dict(by["p3"], decision="no"),
         dict(by["p4"], decision={"first": "Ann", "last": "White"}), dict(by["p8"], decision="wait")]
dry = t.apply(items, commit=False, api=api)
ok(api.writes == [] and api.boards == {} and all(not r["done"] for r in dry), "dry run writes nothing")

with tempfile.TemporaryDirectory() as td:
    out = t.apply(items, commit=True, api=api, backup_dir=Path(td))
    r = {x["street"]: x for x in out}
    ok(("o1", "John", "Smith") in api.writes and ("o4", "Ann", "White") in api.writes, "yes and a typed name written")
    ok(len(api.writes) == 2, "no and wait write no name")
    ok(r["p1 Main St"]["done"] and r["p1 Main St"]["boards"] == "2 of 2 read back", "shared owner: both houses posted")
    ok(api.boards["p1"][0]["message"].startswith("Jodee here, OWNER NAME UPDATE"), "update post on the PROPERTY board")
    ok("NOT changed" in api.boards["p3"][0]["message"], "no = a no-change note")
    ok("p8" not in api.boards and r["p8 Main St"]["why"] == "waiting", "wait = nothing at all")
    ok(len(list(Path(td).glob("owner_*.json"))) == 2, "each written owner backed up first")
    ok(owners["o1"]["last_name"] == "Smith" and owners["o4"]["first_name"] == "Ann", "names read back")

api.props["p9"], api.owners["o9"] = {"owner_uuid": "o9"}, owner("o9", company="Acme Rentals LLC")
llc = t.propose_one({"record_uuid": "p9", "street": "p9 Main St", "city": "Tulsa"}, api=api, death=death, section=section_for({}))
ok(llc["group"] == "D" and llc["note"].startswith("a business"), "an LLC is labeled a business, not a trust")

# owner changed since the table -> left alone
owners["o2"]["first_name"] = "Someone"
out = t.apply([dict(by["p2"], decision="yes")], commit=True, api=api, backup_dir=Path(tempfile.mkdtemp()))
ok(out[0]["why"].startswith("the owner changed") and not any(w[0] == "o2" for w in api.writes), "changed owner left alone")

print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
