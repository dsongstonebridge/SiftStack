#!/usr/bin/env python3
"""Build four personalized text touches per record from a DataSift CSV export.

Self-contained (Python 3.8+, standard library only). Reads the CSV you exported
from your filter preset, generates Text Touch 1-4 for every record following the
message recipe (see references/message-recipe.md), and writes an import-ready
CSV you upload back into DataSift with the four columns mapped to your
Text Touch custom fields.

Variant selection is seeded by the record's address + owner, so:
- neighboring records get DIFFERENT message sequences (cold-email style rotation)
- re-running on a grown export regenerates IDENTICAL text for existing records

Usage:
  python build_text_touches.py exported_records.csv
  python build_text_touches.py export.csv --out touches.csv --sender Maria
  python build_text_touches.py export.csv --col-street "Street" --col-first "First Name"

Sign-off resolution: the "Assigned To" column when present (first name only),
else --sender. Records with neither are skipped and reported.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path

MAX_CHARS = 320  # 2 SMS segments; pools aim well under 160

ENTITY_RX = re.compile(
    r"\b(llc|l\.l\.c|inc|corp|trust|trustee|estate|properties|property|holdings|"
    r"investments|ventures|partners|lp|llp|company|bank|assoc|church|city of|county)\b",
    re.I,
)

# {first} owner first name, {addr} street line, {city} city, {sender} caller name.
# Rewrite these in YOUR voice; keep the structure (see references/message-recipe.md).
TOUCH1 = [
    "Hi {first}! I hope your week is going great. My name is {sender}, I was looking at {addr} and was wondering if it's yours? Thanks so much!",
    "Hi {first}, I pray all is well your way! I'm {sender}, and I know this is random, but does {addr} happen to be yours? Do I have the right person?",
    "Hey {first}, I hope you are doing great! I'm not even sure I have the right number, but is {addr} yours? Thank you! {sender}",
    "Hi {first}! My name is {sender}. I've been looking at {addr} in {city} and was wondering, does it belong to you by any chance? Have a great day!",
]
TOUCH1_NONAME = [
    "Hi! I hope your week is going great. My name is {sender}, I'm trying to reach the owner of {addr}. Did I get the right number? Thanks so much!",
    "Hi there! This is {sender}. I know this is random, but I'm hoping to reach whoever handles {addr} in {city}. Do I have the right contact?",
]
TOUCH2 = [
    "Hey, sorry to bother you! Did you get my message about {addr}? Just want to make sure I have the right contact. I'm {sender}.",
    "Hi {first}! {sender} again. Sometimes my texts don't go through, so I wanted to try once more. Is {addr} yours?",
    "Hey {first}, bumping my last message in case it got lost. Is {addr} yours by chance? Thanks! {sender}",
    "Hey {first}, hope your week's off to a good start! {sender} here, trying you one more time. Does {addr} belong to you?",
]
TOUCH2_NONAME = [
    "Hi, {sender} here again. I texted the other day about {addr} and wasn't sure it went through. Is this the right contact for that property?",
    "Hey, sorry to double text! Did my message about {addr} come through? Just making sure I have the right contact. I'm {sender}.",
]
TOUCH3 = [
    "Hi {first}, {sender} again about {addr}. If it's yours, have you ever thought about selling it? No pressure at all, just curious!",
    # RETIRED FOR GOOD 2026-10-12 (Jeff: "stop using it"): "I hope I'm not being a bother ... Would a
    # short call work?" Blocked as spam (30007) 16 of 19 times without a sender name, and 2 of 2 on
    # 10/12 WITH "This is {sender}." added. Do not bring it back in any form.
    "Hi {first}, this is {sender}. I work with homeowners in {city} and I'd love to chat about {addr} for a minute or two. Would you be open to that?",
    "Hey {first}, me again! If you've ever considered an offer on {addr}, I'd love to be the one you talk to first. Can I give you a quick call?",
]
TOUCH3_NONAME = [
    "Hi, {sender} again. If {addr} is one of yours, would you be open to a quick conversation about it? Happy to work around your schedule!",
    "Hey there, this is {sender}. I'm interested in {addr} in {city}. If you handle that property, would a short call sometime work for you?",
]
TOUCH4 = [
    "Hi {first}, I've sent a few texts about {addr} and haven't heard back. Did you decide to keep it instead? Either way, wishing you the best! {sender}",
    "Hey {first}, last one from me, I promise! If selling {addr} is ever on your mind, I'd love to be your first call. Take care! {sender}",
    "Hi {first}, I'll stop bugging you after this! Just wanted to leave my number in case {addr} ever becomes something you'd like to talk about. {sender}",
    "Hey {first}, {sender} here one more time. If I have the wrong number, I'm so sorry! If not, I'd still love to connect about {addr} whenever works for you.",
]
TOUCH4_NONAME = [
    "Hi, {sender} here one last time about {addr}. If there's a better contact for that property, I'd be grateful for a point in the right direction. Thanks!",
    "Hey there, last text from me! If {addr} is ever something you'd consider selling, I'd love to be your first call. All the best! {sender}",
]
POOLS = [(TOUCH1, TOUCH1_NONAME), (TOUCH2, TOUCH2_NONAME),
         (TOUCH3, TOUCH3_NONAME), (TOUCH4, TOUCH4_NONAME)]

# ---------------------------------------------------------------------------
# OPTIONAL: Tier 2 SMS prospecting (touches 5-10). For records still not
# reached after the call attempts: six more texts over two weeks (e.g. Mon,
# Wed, Fri). Touch 4 must not promise "last text from me" if you run these,
# so the *_V2 touch 4 lines below replace the promising ones. KNOWN = a number
# you confirmed from the voicemail greeting (no "is this yours?"), UNKNOWN =
# not confirmed yet, HEIR = a relative's number (never mention a death).
# Each entry is (named variants, no-name variants). Not written to the Text
# Touch 1-4 fields; they are audited here so a bad line is caught early.
TOUCH4_V2 = [
    "Hi {first}, I've sent a few texts about {addr} and haven't heard back. Did you decide to keep it instead? Either way, wishing you the best! {sender}",
    "Hey {first}, it's {sender} again. If selling {addr} is ever on your mind, I'd love to be your first call. Is that something you'd think about?",
    "Hi {first}, {sender} here. Just leaving my number in case {addr} ever becomes something you'd like to talk about. Would that be alright?",
    "Hey {first}, {sender} here one more time. If I have the wrong number, I'm so sorry! If not, I'd still love to connect about {addr} whenever works for you.",
]
TOUCH4_V2_NONAME = [
    "Hi, {sender} here again about {addr}. If there's a better contact for that property, I'd be grateful for a point in the right direction. Thanks!",
    "Hey there, {sender} again! If {addr} is ever something you'd consider selling, I'd love to be your first call. All the best!",
]
HEIR_TOUCH4_V2 = [
    "Hi {first}, {sender} here. If {addr} ever comes up down the road, I'm around. Take care!",
    'Hey {first}, {sender} again about {addr}. If anything changes, just text me back. Thanks for your time!',
    "Hi {first}, {sender} here once more. If I've got the wrong person for {addr}, no worries at all. Wishing you well!",
]
HEIR_TOUCH4_V2_NONAME = [
    "Hi, {sender} here again about {addr}. If there's a better person to ask, I'd be grateful for a pointer. Thank you!",
    "Hello, {sender} again! If {addr} is ever something your family would sell, I'd love to be the first call. All the best!",
]
ROUND_UNKNOWN = [
    (  # touch 5
        [
            "Hi {first}, it's {sender}. I texted a couple weeks back about {addr} and never caught you. Is that one still yours?",
            'Hey {first}! {sender} here. Hope the last couple weeks have treated you well. Do you still own {addr}?',
            'Hi {first}, {sender} again. I know I texted a while ago about {addr}. Did I ever have the right person for it?',
        ], [
            "Hi, it's {sender}. I texted a couple weeks back about {addr} and never heard either way. Is this still the right contact for it?",
            "Hello! {sender} here. Still hoping to find whoever owns {addr} in {city}. Any chance that's you?",
        ]),
    (  # touch 6
        [
            "Hi {first}, {sender} here. If {addr} is yours, I'd buy it just as it sits, no repairs and no cleaning out. Would that ever interest you?",
            "Hey {first}! It's {sender}. Just so you know, I buy houses as is, so nothing about {addr} would need fixing. Is selling something you'd think about?",
            "Hi {first}, {sender} again. No pressure, but if {addr} ever needed work you didn't want to do, I'd take it as is. Worth talking about?",
        ], [
            "Hi, {sender} here. If you own {addr}, I'd buy it just as it sits, no repairs needed. Would that be worth a conversation?",
            "Hello, it's {sender}. I buy houses in {city} as is. If {addr} is yours, would you ever think about selling?",
        ]),
    (  # touch 7
        [
            "Hi {first}, it's {sender}. Maybe now just isn't the right time for {addr}, and that's totally fine. Would later this year be better?",
            "Hey {first}, {sender} here. I'm in no rush on {addr}. Is it something you might look at down the road?",
            "Hi {first}! {sender} again. If {addr} is a maybe someday, I'm happy to wait. Would it help if I checked back in a few months?",
        ], [
            "Hi, {sender} here. If now isn't the time for {addr}, that's okay. Would checking back in a few months be alright?",
            "Hello! It's {sender}. No rush at all on {addr}. Is it something the owner might consider later on?",
        ]),
    (  # touch 8
        [
            "Hi {first}, {sender} here. If {addr} isn't yours, do you happen to know who I should talk to about it?",
            "Hey {first}, it's {sender}. I might have the wrong person for {addr}. If so, is there someone else I should ask?",
            'Hi {first}! {sender} again. Is someone else the best person to talk to about {addr}?',
        ], [
            'Hi, {sender} here. If I have the wrong number for {addr}, do you know who the owner might be?',
            "Hello, it's {sender}. Am I texting the right person about {addr}, or is there someone better to ask?",
        ]),
    (  # touch 9
        [
            "Hi {first}, it's {sender}. Quick one about {addr}: would you ever sell it for the right offer?",
            'Hey {first}, {sender} here. Even a quick no on {addr} helps me out. Would you ever consider selling it?',
            'Hi {first}! {sender} again. Is {addr} a hard no, or a maybe someday?',
        ], [
            'Hi, {sender} here. Even a quick no helps me out. Would the owner of {addr} ever consider selling?',
            "Hello! It's {sender}. Is {addr} a hard no, or a maybe someday?",
        ]),
    (  # touch 10
        [
            "Hi {first}, {sender} here. I'll keep {addr} in mind in case anything changes. Would you text me if selling ever comes up?",
            "Hey {first}, it's {sender}. Thanks for bearing with my texts about {addr}. If you ever want an offer, would you let me know?",
            'Hi {first}! {sender} again. Wishing you the best with {addr}. Could you keep my number in case you ever think about selling?',
        ], [
            "Hi, {sender} here. I'll keep {addr} in mind in case anything changes. If the owner ever wants to sell, would you pass my number along?",
            "Hello, it's {sender}. Thanks for bearing with me about {addr}. If selling ever comes up, could you keep my number?",
        ]),
]
ROUND_KNOWN = [
    (  # touch 5
        [
            "Hi {first}, it's {sender}. I tried you a few times about {addr} and kept missing you. Is this a better week to talk?",
            'Hey {first}! {sender} here. Sorry we keep missing each other. Are you still open to hearing an offer on {addr}?',
            'Hi {first}, {sender} again. Hope things are good. Would you still be open to an offer on {addr}?',
        ], [
            "Hi, it's {sender}. I tried a few times about {addr} and kept missing you. Would you be open to hearing an offer?",
            "Hello! {sender} here. Sorry we keep missing each other. Is {addr} still something you'd sell?",
        ]),
    (  # touch 6
        [
            "Hi {first}, {sender} here. I'd buy {addr} just as it sits, no repairs and no cleaning out. Would that make things easier?",
            "Hey {first}, it's {sender}. I can close on {addr} on whatever timeline works for you. Is that something you'd want to hear more about?",
            "Hi {first}! {sender} again. With me there's no fixing up {addr} and no showings. Would that help?",
        ], [
            "Hi, {sender} here. I'd buy {addr} as it sits, no repairs and no showings. Would that make things easier?",
            "Hello, it's {sender}. I can close on {addr} on your timeline. Is that worth a quick talk?",
        ]),
    (  # touch 7
        [
            "Hi {first}, it's {sender}. If now isn't the time for {addr}, no worries. Would a few months from now be better?",
            'Hey {first}, {sender} here. No rush on my end about {addr}. Is there a better time of day to catch you?',
            'Hi {first}! {sender} again. If texting is easier than talking, that works for me. Are you still thinking about {addr}?',
        ], [
            'Hi, {sender} here. No rush about {addr}. Is there a better time of day to catch you?',
            "Hello! It's {sender}. If texting is easier than talking, that works for me. Are you still thinking about {addr}?",
        ]),
    (  # touch 8
        [
            'Hi {first}, {sender} here. Do you have a number in mind for {addr}? Even a ballpark helps me.',
            "Hey {first}, it's {sender}. What would it take for selling {addr} to make sense for you?",
            'Hi {first}! {sender} again. If I made you an offer on {addr}, what would you want it to cover?',
        ], [
            'Hi, {sender} here. Do you have a number in mind for {addr}? A ballpark is fine.',
            "Hello, it's {sender}. What would make selling {addr} worth it for you?",
        ]),
    (  # touch 9
        [
            "Hi {first}, it's {sender}. Even a quick no on {addr} helps me out. Is selling off the table for now?",
            'Hey {first}, {sender} here. Is {addr} a hard no, or a maybe someday?',
            "Hi {first}! {sender} again. Totally fine if you'd rather keep {addr}. Is that where you've landed?",
        ], [
            'Hi, {sender} here. Even a quick no helps. Is selling {addr} off the table for now?',
            "Hello! It's {sender}. Is {addr} a hard no, or a maybe someday?",
        ]),
    (  # touch 10
        [
            "Hi {first}, {sender} here. I'll keep {addr} in mind in case anything changes. Would you text me if selling ever comes up?",
            "Hey {first}, it's {sender}. Thanks for bearing with my texts about {addr}. If you ever want an offer, would you let me know?",
            'Hi {first}! {sender} again. Wishing you the best with {addr}. Could you keep my number in case you ever think about selling?',
        ], [
            "Hi, {sender} here. I'll keep {addr} in mind in case anything changes. Would you text me if selling ever comes up?",
            "Hello, it's {sender}. Thanks for bearing with me about {addr}. If selling ever comes up, could you keep my number?",
        ]),
]
ROUND_HEIR = [
    (  # touch 5
        [
            "Hi {first}, it's {sender}. I texted a while back about {addr}. Do you know who looks after it these days?",
            'Hey {first}! {sender} here. Still trying to find who takes care of {addr}. Would you know?',
        ], [
            "Hi, it's {sender}. I texted a while back about {addr}. Do you know who looks after it now?",
            "Hello! {sender} here. Still trying to find who takes care of {addr}. Any chance you'd know?",
        ]),
    (  # touch 6
        [
            "Hi {first}, {sender} here. If your family ever wanted to sell {addr}, I'd take it just as it sits. Would that be useful to know?",
            "Hey {first}, it's {sender}. Nothing at {addr} would need fixing or cleaning out if it ever sold to me. Worth passing along?",
        ], [
            "Hi, {sender} here. If {addr} ever sold, I'd take it as it sits, nothing to fix. Could you pass that along?",
            "Hello, it's {sender}. I buy houses in {city} as is. Would whoever handles {addr} want to know that?",
        ]),
    (  # touch 7
        [
            "Hi {first}, it's {sender}. No rush at all on {addr}. Would it be alright if I checked back in a few months?",
            "Hey {first}, {sender} here. If now isn't a good time to think about {addr}, I understand. Would later on be better?",
        ], [
            'Hi, {sender} here. No rush on {addr}. Would it be okay to check back in a few months?',
            "Hello! It's {sender}. If now isn't a good time to think about {addr}, that's fine. Would later be better?",
        ]),
    (  # touch 8
        [
            'Hi {first}, {sender} here. Is there someone else I should be talking to about {addr}?',
            "Hey {first}, it's {sender}. If I've got the wrong person for {addr}, could you point me to the right one?",
        ], [
            'Hi, {sender} here. Is there someone better to talk to about {addr}?',
            "Hello, it's {sender}. If I have the wrong person for {addr}, would you know the right one?",
        ]),
    (  # touch 9
        [
            "Hi {first}, it's {sender}. Even a quick no about {addr} helps me out. Is selling off the table?",
            'Hey {first}, {sender} here. Is {addr} something your family plans to keep?',
        ], [
            'Hi, {sender} here. Even a quick no helps. Is {addr} being kept for now?',
            "Hello! It's {sender}. Is {addr} something that might be sold someday, or is it staying put?",
        ]),
    (  # touch 10
        [
            "Hi {first}, {sender} here. I'll keep {addr} in mind in case anything changes. Would you pass my number along if it ever comes up?",
            "Hey {first}, it's {sender}. Thanks for bearing with my texts about {addr}. Could you keep my number in case it ever comes up?",
        ], [
            "Hi, {sender} here. I'll keep {addr} in mind in case anything changes. Could you pass my number along if it ever comes up?",
            "Hello, it's {sender}. Thanks for bearing with me about {addr}. Would you keep my number in case it ever comes up?",
        ]),
]

# common DataSift export header spellings, first match wins (case-insensitive)
COLUMN_GUESSES = {
    "street": ["property street", "street address", "property address", "street", "address"],
    "city": ["property city", "city"],
    "state": ["property state", "state"],
    "zip": ["property zip", "property zip code", "zip", "zip code", "postal code"],
    "first": ["owner first name", "first name", "owner 1 first name"],
    "last": ["owner last name", "last name", "owner 1 last name"],
    "owner": ["owner name", "owner full name", "owner"],
    "assigned": ["assigned to", "assignee", "assigned"],
}


def detect(headers: list[str], key: str, override: str) -> str:
    if override:
        for h in headers:
            if h.strip().lower() == override.strip().lower():
                return h
        sys.exit(f"FATAL: column {override!r} not found in the CSV. Headers: {headers}")
    lower = {h.strip().lower(): h for h in headers}
    for guess in COLUMN_GUESSES[key]:
        if guess in lower:
            return lower[guess]
    return ""


def _is_name_token(tok: str) -> bool:
    return len(tok) >= 2 and tok.replace("'", "").replace("-", "").isalpha()


def clean_first(raw: str) -> str:
    """Usable first name, or '' when there is none.

    'C Eugene Suthard' -> 'Eugene'. 'E A Henry' -> '' (no-name variants).

    The second case is the subtle one and was wrong until 2026-08: taking "the
    first token of length 2 or more" walks past the initials and lands on the
    SURNAME, so an initials-only owner got greeted by their last name ("Hi
    Henry!"). The fix is positional. On a multi-token name only the tokens
    BEFORE the surname can supply a first name; if they are all initials, we do
    not have one.
    """
    tokens = (raw or "").replace(".", " ").split()
    if not tokens:
        return ""
    if len(tokens) == 1:
        return tokens[0].title() if _is_name_token(tokens[0]) else ""
    for tok in tokens[:-1]:  # everything except the surname
        if _is_name_token(tok):
            return tok.title()
    return ""


# ---------------------------------------------------------------------------
# Human-voice check. Runs on every generated message AND on the variant pools
# themselves, so a tell that gets pasted into a pool is caught before it ever
# reaches a seller rather than after.
#
# The em dash is the single clearest signal that text was machine-written. Real
# people texting from a phone do not produce one. Same for the en dash, the
# semicolon (nobody uses a semicolon in a text message), and the corporate
# vocabulary below.
AI_TELLS = [
    (re.compile(r"[—–]"), "em or en dash (the clearest machine-written tell)"),
    (re.compile(r";"), "semicolon (nobody uses one in a text message)"),
    (re.compile(r"\bI hope this (message|email) finds you well\b", re.I), "form-letter opener"),
    (re.compile(r"\b(I wanted to |just wanted to )?reach out\b", re.I), "reach out"),
    (re.compile(r"\b(circle back|touch base|at your earliest convenience)\b", re.I), "corporate filler"),
    (re.compile(r"\b(please )?do(n't| not) hesitate\b", re.I), "do not hesitate"),
    (re.compile(r"\bfeel free to\b", re.I), "feel free to"),
    (re.compile(r"^\s*(Absolutely|Certainly|Indeed|Great question)\b", re.I), "assistant-style opener"),
    (re.compile(r"\b(Additionally|Furthermore|Moreover|Nevertheless)\b", re.I), "essay connective"),
    (re.compile(r"\b(delve|navigate|landscape|streamline|robust|leverage|utilize|"
                r"seamless|elevate|unlock|empower|tailored|curated|comprehensive|"
                r"myriad|holistic|synerg\w+)\b", re.I), "AI vocabulary"),
    (re.compile(r"\b(no obligation|zero obligation|100% free|act now|limited time)\b", re.I),
     "pitch language"),
    (re.compile(r"(https?://|www\.)", re.I), "link (gets the number filtered)"),
    (re.compile(r"[\U0001F300-\U0001FAFF☀-➿]"), "emoji"),
    (re.compile(r"!{2,}"), "stacked exclamation marks"),
    (re.compile(r"\b[A-Z]{4,}\b"), "shouting in all caps"),
]


def human_voice_problems(text: str) -> list[str]:
    """Every reason this message does not read like a person wrote it."""
    return [why for rx, why in AI_TELLS if rx.search(text)]


def audit_pools() -> list[str]:
    """Check the variant pools before generating anything.

    A bad variant is worse than a bad record: it goes to everyone who hashes
    onto it.
    """
    problems = []
    for name, pool in (("TOUCH1", TOUCH1), ("TOUCH1_NONAME", TOUCH1_NONAME),
                       ("TOUCH2", TOUCH2), ("TOUCH2_NONAME", TOUCH2_NONAME),
                       ("TOUCH3", TOUCH3), ("TOUCH3_NONAME", TOUCH3_NONAME),
                       ("TOUCH4", TOUCH4), ("TOUCH4_NONAME", TOUCH4_NONAME),
                       ("TOUCH4_V2", TOUCH4_V2), ("TOUCH4_V2_NONAME", TOUCH4_V2_NONAME),
                       ("HEIR_TOUCH4_V2", HEIR_TOUCH4_V2),
                       ("HEIR_TOUCH4_V2_NONAME", HEIR_TOUCH4_V2_NONAME)):
        for i, variant in enumerate(pool):
            for why in human_voice_problems(variant):
                problems.append(f"{name}[{i}]: {why} -> {variant[:70]}")
    for name, rounds in (("ROUND_UNKNOWN", ROUND_UNKNOWN), ("ROUND_KNOWN", ROUND_KNOWN),
                         ("ROUND_HEIR", ROUND_HEIR)):
        for touch, (named, noname) in enumerate(rounds, start=5):
            for i, variant in enumerate(list(named) + list(noname)):
                for why in human_voice_problems(variant):
                    problems.append(f"{name} touch {touch}[{i}]: {why} -> {variant[:70]}")
    return problems


def render(seed_text: str, first: str, addr: str, city: str, sender: str,
           no_name: bool) -> list[str]:
    s = int(hashlib.md5(seed_text.encode()).hexdigest(), 16)
    out = []
    for i, (pool, noname_pool) in enumerate(POOLS):
        p = noname_pool if (no_name or not first) else pool
        msg = p[(s // (7 ** i)) % len(p)].format(
            first=first, addr=addr, city=city, sender=sender)
        out.append(re.sub(r"\s+", " ", msg).strip())
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csv_in", nargs="?", help="CSV exported from your DataSift filter preset")
    ap.add_argument("--check-pools", action="store_true",
                    help="audit the variant pools for AI tells and exit")
    ap.add_argument("--out", default="text_touches_import.csv")
    ap.add_argument("--sender", default="", help="fallback signer when no Assigned To column/value")
    ap.add_argument("--show", type=int, default=3, help="sample records to print")
    for k in ("street", "city", "first", "last", "owner", "assigned"):
        ap.add_argument(f"--col-{k}", default="", help=f"exact header of the {k} column")
    a = ap.parse_args()

    # Audit the variant pools first. A tell in a pool reaches everyone who
    # hashes onto it, so this runs on every invocation, not just on request.
    pool_problems = audit_pools()
    if pool_problems:
        print("POOL PROBLEMS (fix these before sending anything):")
        for problem in pool_problems:
            print("  " + problem)
        if not a.check_pools:
            sys.exit("FATAL: variant pools contain machine-written tells.")
    elif a.check_pools:
        print("All variant pools read human. No em dashes, no AI tells.")
    if a.check_pools:
        return 0
    if not a.csv_in:
        sys.exit("FATAL: a CSV is required (or pass --check-pools).")

    rows = list(csv.DictReader(open(a.csv_in, encoding="utf-8-sig")))
    if not rows:
        sys.exit("FATAL: no rows in the input CSV")
    headers = list(rows[0].keys())

    col = {k: detect(headers, k, getattr(a, f"col_{k}", ""))
           for k in COLUMN_GUESSES}
    if not col["street"]:
        sys.exit(f"FATAL: could not find a street address column. Headers: {headers}\n"
                 "Pass it explicitly with --col-street \"Your Header\"")
    print("column mapping:", {k: v for k, v in col.items() if v})

    out_rows, skipped = [], []
    for r in rows:
        street = (r.get(col["street"]) or "").strip()
        if not street:
            skipped.append(("(blank street)", "no street address"))
            continue
        city = (r.get(col["city"]) or "").strip() if col["city"] else ""
        raw_first = (r.get(col["first"]) or "") if col["first"] else ""
        if not raw_first and col["owner"]:
            raw_first = (r.get(col["owner"]) or "").split(" ")[0]
        owner_full = " ".join(x.strip() for x in [
            r.get(col["first"], "") if col["first"] else "",
            r.get(col["last"], "") if col["last"] else ""] if x.strip()) \
            or (r.get(col["owner"], "") if col["owner"] else "")
        no_name = bool(ENTITY_RX.search(owner_full or raw_first))
        first = "" if no_name else clean_first(raw_first)

        sender = ""
        if col["assigned"]:
            sender = clean_first(r.get(col["assigned"]) or "")
        if not sender:
            sender = a.sender.strip().title()
        if not sender:
            skipped.append((street, "no Assigned To value and no --sender"))
            continue

        touches = render(f"{street}|{owner_full}".lower(), first, street,
                         city or "the area", sender, no_name)
        if any(len(t) > MAX_CHARS for t in touches):
            skipped.append((street, f"a touch exceeded {MAX_CHARS} chars"))
            continue
        # A message that reads as machine-written is worse than no message.
        tells = [w for t in touches for w in human_voice_problems(t)]
        if tells:
            skipped.append((street, "does not read human: " + "; ".join(sorted(set(tells)))))
            continue
        out = {col["street"]: street}
        for k in ("city", "state", "zip"):
            if col[k]:
                out[col[k]] = (r.get(col[k]) or "").strip()
        for i, t in enumerate(touches, 1):
            out[f"Text Touch {i}"] = t
        out["_sender"] = sender
        out_rows.append(out)

    if not out_rows:
        sys.exit("FATAL: nothing renderable. Check the column mapping.")

    fields = [c for c in (col["street"], col["city"], col["state"], col["zip"]) if c]
    fields += [f"Text Touch {i}" for i in range(1, 5)]
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in out_rows:
            w.writerow(r)

    senders: dict[str, int] = {}
    for r in out_rows:
        senders[r["_sender"]] = senders.get(r["_sender"], 0) + 1
    print(f"\nrendered {len(out_rows)} records -> {a.out}")
    print(f"skipped {len(skipped)}", f"e.g. {skipped[:5]}" if skipped else "")
    print(f"signer distribution: {senders}")
    print("\nsamples:")
    for r in out_rows[: a.show]:
        print(f"\n  {r[col['street']]}  (signer: {r['_sender']})")
        for i in range(1, 5):
            t = r[f"Text Touch {i}"]
            print(f"    T{i} ({len(t)}c): {t}")
    print("\nNext: upload this CSV via Add Data into the SAME list (upserts by address),"
          "\nand drag Text Touch 1-4 onto your custom fields in the mapping step.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
