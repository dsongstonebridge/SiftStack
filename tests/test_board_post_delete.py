"""Offline tests for datasift_api.delete_property_message_board_post (2026-12-11).

All API calls are stubbed -- nothing touches the CRM.
Run: python tests/test_board_post_delete.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import datasift_api as d  # noqa: E402

PROP = "prop-1"
failures = 0


def check(name, cond):
    global failures
    print(("PASS " if cond else "FAIL ") + name)
    failures += not cond


class Board:
    """A fake property board. `bad_delete` simulates the server removing the
    wrong post or nothing at all."""

    def __init__(self, posts, bad_delete=None):
        self.posts = [dict(p) for p in posts]
        self.deletes = []
        self.bad_delete = bad_delete

    def get(self, prop):
        assert prop == PROP
        return [dict(p) for p in self.posts]

    def request(self, method, url, **kw):
        assert method == "DELETE", method
        self.deletes.append(url)
        target = url.rstrip("/").rsplit("/", 1)[-1]
        if self.bad_delete == "nothing":
            return None
        if self.bad_delete == "all":
            self.posts = []
            return None
        self.posts = [p for p in self.posts if p["uuid"] != target]
        return None


POSTS = [
    {"uuid": "m1", "message": "TITLE UPDATE (12-11, evening)\n1. something"},
    {"uuid": "m2", "message": "Spoke with Crystal. 144th home is not the one"},
    {"uuid": "m3", "message": "SMS reply from 5392152841: hello"},
]


def run(posts, *args, bad_delete=None, dry=False):
    b = Board(posts, bad_delete)
    d.get_property_message_board = b.get
    d._request = b.request
    d.set_dry_run(dry)
    try:
        return b, d.delete_property_message_board_post(PROP, *args), None
    except Exception as e:  # noqa: BLE001
        return b, None, e
    finally:
        d.set_dry_run(False)


# 1. Happy path: exactly the one post goes
b, res, err = run(POSTS, "m1", "TITLE UPDATE (12-11, evening)")
check("deletes the named post", err is None and res["uuid"] == "m1")
check("one DELETE call, on that uuid", len(b.deletes) == 1 and b.deletes[0].endswith("/m1/"))
check("other posts untouched", [p["uuid"] for p in b.posts] == ["m2", "m3"])

# 2. Text does not match -> nothing deleted
b, res, err = run(POSTS, "m2", "TITLE UPDATE (12-11, evening)")
check("wrong text refuses", err is not None and b.deletes == [])

# 3. uuid not on the board -> nothing deleted
b, res, err = run(POSTS, "zzz", "TITLE UPDATE (12-11, evening)")
check("unknown uuid refuses", err is not None and b.deletes == [])

# 4. Too-short expected text -> refused before any read or delete
b, res, err = run(POSTS, "m1", "TITLE")
check("short expected_start refuses", isinstance(err, ValueError) and b.deletes == [])
b, res, err = run(POSTS, "m1", "")
check("empty expected_start refuses", isinstance(err, ValueError) and b.deletes == [])

# 5. Bulk shapes are refused
b, res, err = run(POSTS, ["m1", "m2"], "TITLE UPDATE (12-11, evening)")
check("a list of uuids refuses", isinstance(err, ValueError) and b.deletes == [])
b, res, err = run(POSTS, "m1,m2", "TITLE UPDATE (12-11, evening)")
check("comma-joined uuids refuse", isinstance(err, ValueError) and b.deletes == [])

# 6. Server removed nothing -> raises
b, res, err = run(POSTS, "m1", "TITLE UPDATE (12-11, evening)", bad_delete="nothing")
check("raises if the post is still there", err is not None)

# 7. Server removed more than the one post -> raises
b, res, err = run(POSTS, "m1", "TITLE UPDATE (12-11, evening)", bad_delete="all")
check("raises if other posts vanished", err is not None)

# 8. Dry run deletes nothing
b, res, err = run(POSTS, "m1", "TITLE UPDATE (12-11, evening)", dry=True)
check("dry run deletes nothing", err is None and b.deletes == [] and len(b.posts) == 3)

# 9. No bulk delete helper exists for property boards
check("no bulk property-board delete in datasift_api",
      not [n for n in dir(d) if "delete" in n and "message" in n and
           ("bulk" in n or "posts" in n or n.endswith("_all"))])

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
