"""Offline: "I do not want to sell" / "not looking to sell" is a clear no
(Jeff, 2026-12-11). Real replies that fell through to OTHER, plus conditional
phrasings that must NOT be read as a no. Never calls a model.

    python tests/test_sms_classify_dont_want_to_sell.py
"""
import os
import sys
from pathlib import Path

os.environ["ANTHROPIC_API_KEY"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sms_agent import classify, config, engine  # noqa: E402

config.ANTHROPIC_API_KEY = ""   # belt and braces: no model call from a test

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


NO = [
    "Hi\nYes i am the right contact \nBut i do not want to sell the property",   # 1201 N Cheyenne, 12-11
    "I do. But I am not looking to sell at this time.",                          # 11-19
    "We are not looking to sell. Thank you for your interest",                   # 10-27
    "We don't plan on selling",
    "We have no plans to sell",
    "My dad doesn't want to sell it",
]
NOT_A_NO = [
    "I don't want to sell for less than 250k",
    "Don't want to sell unless the price is right",
    "I'm not looking to sell to an investor",
    "Who is this?",
]

for text in NO:
    r = classify.classify(text)
    check(f"no: {' '.join(text.split())[:50]}", r.intent == "NOT_INTERESTED", r.intent)
    check(f"  marks Correct + stops the record", engine._alert_intent(r, text) in engine.MARK_CORRECT_INTENTS)
for text in NOT_A_NO:
    r = classify.classify(text)
    check(f"not a no: {text[:50]}", r.intent != "NOT_INTERESTED", r.intent)

print()
print(f"{len(FAILS)} failure(s)" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
