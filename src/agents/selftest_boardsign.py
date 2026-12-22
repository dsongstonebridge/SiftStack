"""Message board posts a program makes are signed with its name (Jeff, 2026-12-21; src/board_sign.py).

Zero network: the CRM clients are driven with their HTTP layer swapped for a fake that records what
would have been sent and answers like the board would.
"""
from __future__ import annotations

import io
import json
import os
import threading
from pathlib import Path


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def run(check, tmp: Path) -> None:
    import board_sign as bs

    old_env = {k: os.environ.get(k) for k in ("AGENTS_BOARD_SIGNER", "FLY_APP_NAME")}
    try:
        os.environ.pop("AGENTS_BOARD_SIGNER", None)
        os.environ.pop("FLY_APP_NAME", None)
        check(bs.signer() == "Claude", "off the box, a program signs as Claude")
        os.environ["FLY_APP_NAME"] = "box"
        check(bs.signer() == "Micah", "on the box, a job with no agent signs as Micah")
        with bs.signing_as("Russell"):
            check(bs.signer() == "Russell", "inside a task, the task's agent signs")
            seen = []
            t = threading.Thread(target=lambda: seen.append(bs.signer()))
            t.start(), t.join()
            check(seen == ["Micah"], "another thread keeps its own signer")
        check(bs.signer() == "Micah", "the signer goes back after the task")
        os.environ["AGENTS_BOARD_SIGNER"] = "Diggs"
        check(bs.signer() == "Diggs", "AGENTS_BOARD_SIGNER sets a process's signer (a released script)")
        os.environ.pop("AGENTS_BOARD_SIGNER")

        s = bs.sign("OWNER NAME UPDATE 12-21. was X, now Y", "Russell")
        check(s == "Russell here,\nOWNER NAME UPDATE 12-21. was X, now Y", "a post starts with '<name> here,' on its own line")
        check(bs.sign(s, "Atlas") == s, "a post already signed by one of us is not signed twice")
        check(bs.strip(s) == "OWNER NAME UPDATE 12-21. was X, now Y", "a read takes our signature back off")
        human = "Diego here, talked to the son, call back Tuesday"
        check(bs.strip(human) == human and bs.signed_by(human) == "", "a person's post is never stripped")
        check(len(bs.sign("x" * 4000, "Micah")) == 4000, "a full-length post stays inside the board's limit")
        check(bs.sign("", "Micah") == "", "an empty message is left alone")

        P = "/api/internal/property/abc/message/"
        check(bs.sign_request("POST", P, {"message": "hi"})["message"].startswith("Micah here,"), "a property board post is signed")
        check(bs.sign_request("POST", "/api/internal/owner/o1/message/", {"message": "hi"})["message"].startswith("Micah here,"),
              "an owner board post is signed")
        check(bs.sign_request("PATCH", P + "m1/", {"message": "hi"})["message"].startswith("Micah here,"), "an edit is signed")
        check(bs.sign_request("POST", P + "m1/pin/", {}) == {}, "a pin is not touched")
        check(bs.sign_request("POST", "/api/internal/property/abc/", {"message": "x"}) == {"message": "x"},
              "a write that is not a board post is not touched")
        check(bs.sign_request("GET", P, None) is None, "a read sends nothing new")
        body = {"message": "hi", "pinned": True}
        bs.sign_request("POST", P, body)
        check(body == {"message": "hi", "pinned": True}, "the caller's own body is not changed in place")

        got = bs.strip_response("GET", P + "?limit=100", {"results": [{"message": "Micah here,\nabc"}, {"message": human}]})
        check([r["message"] for r in got["results"]] == ["abc", human] and got["results"][0]["signed_by"] == "Micah",
              "a board read: our posts come back bare with signed_by, a person's untouched")
        check(bs.strip_response("GET", P, [{"message": "Claude here,\nabc"}])[0]["message"] == "abc", "a list reply is stripped too")
        check(bs.strip_response("GET", "/api/internal/property/abc/", {"message": "Claude here,\nabc"})["message"]
              == "Claude here,\nabc", "a non-board read is never changed")

        # Ty's uploader client (every box CRM call goes through it): the post leaves signed, the read comes back bare,
        # so an "is my post already on the board?" check still finds an old unsigned post AND a new signed one.
        import datasift_api_upload as up
        sent = []
        board = [{"uuid": "m0", "message": "OLD POST"}]

        def fake_open(req, timeout=0):
            sent.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None))
            if req.get_method() == "POST":
                msg = json.loads(req.data)["message"]
                board.append({"uuid": "m%d" % len(board), "message": msg})
                return _Resp(json.dumps(board[-1]).encode())
            return _Resp(json.dumps({"results": board}).encode())

        real = up.urllib.request.urlopen
        up.urllib.request.urlopen = fake_open
        try:
            api = up.Api.__new__(up.Api)
            api.api_key, api.minted = "k", 0
            with bs.signing_as("Atlas"):
                r = api.call(P, "POST", {"message": "NEW POST"})
            check(sent[-1][2]["message"] == "Atlas here,\nNEW POST", "Ty's client sends the post signed by the task's agent")
            check(r["message"] == "NEW POST", "the post's own reply comes back bare")
            msgs = [m["message"] for m in api.call(P + "?limit=100")["results"]]
            check(msgs == ["OLD POST", "NEW POST"], "a read finds the old unsigned post and the new one by their bare text")
        finally:
            up.urllib.request.urlopen = real

        # Every client that writes a board goes through board_sign (a new client must too).
        root = Path(__file__).resolve().parents[1]
        for rel in ("datasift_api_upload.py", "datasift_api.py", "sms_agent/crm_standalone.py"):
            text = (root / rel).read_text(encoding="utf-8")
            check("board_sign.sign_request" in text and "board_sign.strip_response" in text,
                  "%s signs board posts and strips board reads" % rel)
        w = (root / "agents" / "worker.py").read_text(encoding="utf-8")
        check("board_sign.signing_as" in w, "each task runs signed as its agent")
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
