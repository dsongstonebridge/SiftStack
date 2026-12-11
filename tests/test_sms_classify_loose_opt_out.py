"""Loosely worded stop requests are opt-outs (Jeff, 2026-12-11).

Every STOP case below is a real reply that was filed as OTHER, so the number
was never set DNC in DataSift. The KEEP cases must not become opt-outs.
Offline: the Anthropic key is blanked so nothing calls out.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sms_agent import classify, config  # noqa: E402

config.ANTHROPIC_API_KEY = ""

STOP = [
    "Please stop I'm not the person your looking for",
    "Please stop looking at it",
    "Do not call list applies to texts too. Get lost you scummy loser.",
    "স্টপ",  # Bengali "stop"
    "Go away diego",
    "quit texting me about this damn house",
    "diego please go away you have the wrong number",
    "We are not looking to sell. Thank you for your interest please take my number off your messages at this time.",
    "Do not contact again.",
    "Please remove my number from whatever list you are using.",
    "You are calling the wrong person please stop now",
    "Leave me the fuck alone and I mean that",
    "Do not contact will alert proper authorities",
    "Eric, STOP. We have no interest in talking to you. Quit contacting numerous family members.",
    "Wrong everything loose my info. You have also left phone messages",
    "STOP CALLINGGGGGG",
    "Not right address or person. Please stop!",
    "None of your business. This is ridiculous. Leave people alone",
    "Diego tiene numero equivocation quiteme de su lista por favor",
    # the old forms still work
    "STOP",
    "stop texting me",
    "don't text me",
]

KEEP = [
    "Feel free to stop by the house Saturday",
    "Please stop by anytime",
    "Don't text, call me at 918-555-0100",
    "they will take my name off the deed",
    "Welcome to QSROnline's Schedule-by-SMS service. To stop receiving messages text STOP, for a list of commands text HELP.",
    "I'm getting ready to list it Monday",
    "My brother said to contact a realtor.",
    "No, you do not have the right contact",
    "Yes it is",
    "I just want this foreclosure to go away",
    "Honestly I wish the whole house would go away",
    "Do not call before 5",
    "Don't call after noon, I work nights",
    "Don't call, text me instead",
    "How much would you offer?",
]


def main() -> int:
    bad = 0
    for text in STOP:
        r = classify.classify(text)
        if r.intent != "OPT_OUT":
            bad += 1
            print(f"FAIL (want OPT_OUT, got {r.intent}): {text!r}")
    for text in KEEP:
        r = classify.classify(text)
        if r.intent == "OPT_OUT":
            bad += 1
            print(f"FAIL (must not be OPT_OUT): {text!r}")
    total = len(STOP) + len(KEEP)
    print(f"{total - bad}/{total} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
