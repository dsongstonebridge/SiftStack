"""rubric_spec.py - the machine-checkable shape of the four Tulsa Homebuyers rubrics.

Mirrors rubrics/cold_call.md, lead_management.md, combined.md and closing.md: criterion ids,
short names, category weights, where N/A is allowed, and the short-call rules.
If a rubric file changes its criteria or weights, change this file in the same
commit or the checker will reject correct reports.
"""
from __future__ import annotations

RUBRICS = {
    "cold_call": {
        "file": "cold_call.md",
        "title": "Cold Call",
        # DataSift structure, Stonebridge script wording (Jeff 2026-12-01).
        # CRM Dispo added 2026-12-23 (Jeff): UMBC 30->25, Tonality 15->10, CRM Dispo 10.
        "weights": {"1": 20, "2": 25, "3": 15, "4": 10, "5": 20, "6": 10},
        "categories": {"1": "The Opener and Decision-Maker Confirmation", "2": "UMBC Discovery",
                       "3": "Objection Handling and List Sensitivity",
                       "4": "Tonality and Call Control", "5": "The Close and Next Step",
                       "6": "CRM Dispo"},
        "criteria": {
            "1.1": "Decision-maker confirmed first", "1.2": "The opener line with the property",
            "1.3": "Awkwardness named", "1.4": "Routes the answer",
            "2.1": "Urgency", "2.2": "Motivation", "2.3": "Condition", "2.4": "Ballpark",
            "2.5": "Flow and basic level",
            "3.1": "Who we are and how we got the number",
            "3.2": "List-type do-not-say and tone", "3.3": "Sorting the no",
            "3.4": "Other objections, the doc's line", "3.5": "Street name only",
            "4.1": "Silence honored", "4.2": "Human, not script-reading",
            "4.3": "Mirroring and active listening", "4.4": "Confident, friendly, local",
            "4.5": "Filler-word discipline",
            "5.1": "Time and agenda set", "5.2": "Two specific times, partner introduced",
            "5.3": "Best number, partner named, save the number",
            "5.4": "Right close for the seller", "5.5": "Role discipline",
            "6.1": "Lead status matches the call", "6.2": "Phone status on the number called",
            "6.3": "Lead manager assigned before the status", "6.4": "Board note covers the call",
        },
        # CRM Dispo criteria are right (5) or a mistake (0), read from the record's history,
        # so their evidence starts "CRM:" instead of quoting the call.
        "binary": {"6.1", "6.2", "6.3", "6.4"},
        "crm_evidence": {"6.1", "6.2", "6.3", "6.4"},
        # Cold call: N/A whenever the seller made a criterion unreachable, the
        # transcript lacks the signal, or the script does not cover the situation.
        "na_any": True,
        "na_allowed": set(),
        "never_na": set(),
        "short": {"opener": ["1.1", "1.2", "1.3", "1.4"], "conversion": "3.3"},
    },
    # A cold call that reaches a relative or other non-decision-maker who stays one for the
    # whole call (Jeff 2026-12-23, the Relatives doc). If the relative turns out to BE the
    # decision maker, the call is a cold_call instead (opener read per the Relatives doc).
    "relative_call": {
        "file": "relative_call.md",
        "title": "Relative Call",
        "weights": {"1": 20, "2": 40, "3": 20, "4": 10, "5": 10},
        "categories": {"1": "Opener: Find Out Who You Have", "2": "Reaching the Decision Maker",
                       "3": "Sensitivity and Staying in Your Lane", "4": "Tone", "5": "CRM Dispo"},
        "criteria": {
            "1.1": "Right person addressed for the record", "1.2": "Point me in the right direction, one fluid line",
            "1.3": "Awkwardness named",
            "2.1": "Asked for the number", "2.2": "Info passed along", "2.3": "Check-back scheduled",
            "3.1": "Never says it first", "3.2": "A disclosed death handled",
            "3.3": "No sale pushed, nothing promised", "3.4": "Owner's situation kept private",
            "4.1": "Friendly and human", "4.2": "Short, respects their time",
            "5.1": "Phone status Correct, not Primary", "5.2": "Board note covers the call",
        },
        "binary": {"5.1", "5.2"},
        "crm_evidence": {"5.1", "5.2"},
        "na_any": True,
        "na_allowed": set(),
        "never_na": {"2.1", "3.1", "3.3", "3.4"},
        "short": None,          # every relative call gets the full report
    },
    "lead_management": {
        "file": "lead_management.md",
        "title": "Lead Management",
        "weights": {"1": 10, "2": 30, "3": 20, "4": 20, "5": 20},
        "categories": {"1": "Opening and Continuity", "2": "UMBC Qualification",
                       "3": "Roadblocks and Logistics", "4": "Rapport, Tonality, Call Control",
                       "5": "Next Action and Handoff"},
        "criteria": {
            "1.1": "Continuity opener", "1.2": "Expectation setting at the open",
            "1.3": "Decision-maker confirmation", "1.4": "New-information re-contact",
            "1.5": "Revival toolset and ghost diagnosis",
            "2.1": "Motivation: the reason behind the trigger", "2.2": "Urgency: timeline, bucketed",
            "2.3": "Condition: grade or updates, tour, capex",
            "2.4": "Ballpark Price: seller's number pulled, reflected, never negotiated",
            "2.5": "UMBC order and flow discipline",
            "3.1": "Influencers", "3.2": "Logistics and after the sale",
            "3.3": "Encumbrances, title, and agent exposure", "3.4": "Occupancy and junk",
            "4.1": "Question, then silence", "4.2": "Mirroring and reflection",
            "4.3": "Empathy beats and non-judgment", "4.4": "Let them rant, keep control",
            "4.5": "The no ladder and objection handling",
            "5.1": "Binary outcome rule", "5.2": "Specific next step with expectations set",
            "5.3": "Cadence match to UMBC evidence",
            "5.4": "Handoff readiness and warm transfer", "5.5": "Human details drawn out",
        },
        # LM: N/A only where the rubric explicitly allows it. A confirmed
        # non-decision-maker call may also null out categories 2, 3 and 4.
        "na_any": False,
        "na_allowed": {"1.4", "1.5", "5.4"},
        "non_dm_categories": {"2", "3", "4"},
        "never_na": set(),
        "short": {"opener": ["1.1", "1.2", "1.3", "1.4", "1.5"], "conversion": "4.5"},
    },
    # A cold call that rolls into lead management on the same call (2026-10-26:
    # Diego does both jobs until a cold caller is hired). Criteria are the
    # cold-call and lead-management criteria renumbered, plus the switch.
    "combined": {
        "file": "combined.md",
        "title": "Combined (Cold into LM)",
        "weights": {"1": 15, "2": 10, "3": 10, "4": 25, "5": 15, "6": 15, "7": 10},
        "categories": {"1": "Opener and Decision-Maker Confirmation",
                       "2": "Objection Handling and List Sensitivity", "3": "The Switch",
                       "4": "UMBC Qualification", "5": "Roadblocks and Logistics",
                       "6": "Rapport, Tonality, Call Control", "7": "Next Action and Handoff"},
        "criteria": {
            "1.1": "Decision-maker confirmed first", "1.2": "Soft plans frame with specific property",
            "1.3": "Awkwardness named", "1.4": "Escalation discipline",
            "2.1": "How did you get my info", "2.2": "List-type do-not-say discipline",
            "2.3": "Converting the no", "2.4": "Delay and busy handled small",
            "2.5": "Address earned, not demanded",
            "3.1": "Earned the switch", "3.2": "Permission to keep going",
            "3.3": "Time, agenda and result set",
            "4.1": "Motivation: the reason behind the trigger", "4.2": "Urgency: timeline, bucketed",
            "4.3": "Condition: grade or updates, tour, capex",
            "4.4": "Ballpark Price: seller's number pulled, reflected, never negotiated",
            "4.5": "UMBC order and flow discipline",
            "5.1": "Influencers", "5.2": "Logistics and after the sale",
            "5.3": "Encumbrances, title, and agent exposure", "5.4": "Occupancy and junk",
            "6.1": "Question, then silence", "6.2": "Mirroring and reflection",
            "6.3": "Empathy beats and non-judgment", "6.4": "Let them rant, keep control",
            "6.5": "The no ladder and objection handling",
            "7.1": "Binary outcome rule", "7.2": "Specific next step with expectations set",
            "7.3": "Cadence match to UMBC evidence",
            "7.4": "Handoff readiness and warm transfer", "7.5": "Human details drawn out",
        },
        # Part A (cold-call criteria) may be N/A like the cold rubric; Part C
        # only 7.4 like the LM rubric; the switch is always scored.
        "na_any": False,
        "na_any_categories": {"1", "2"},
        "na_allowed": {"7.4"},
        "non_dm_categories": set(),
        "never_na": {"3.1", "3.2", "3.3"},
        "short": None,          # a seller who declines early was never switched
        "parts": {"opening": ["1", "2"], "switch": ["3"], "lead_management": ["4", "5", "6", "7"]},
    },
    "closing": {
        "file": "closing.md",
        "title": "Closing",
        "weights": {"1": 15, "2": 25, "3": 20, "4": 25, "5": 10, "6": 5},
        "categories": {"1": "Handoff Open + Discovery Deepening", "2": "Money Conversation + Offer",
                       "3": "Objection Handling + Negotiation", "4": "Commitment Locking + Next Steps",
                       "5": "Tonality + Human Delivery", "6": "ABL Discipline + Offer Gating"},
        "criteria": {
            "1.1": "Confirmation open, never re-asks the story",
            "1.2": "Restates stakes and removes a roadblock", "1.3": "Timeline with under-promise language",
            "1.4": "Condition covered before any adjusted number", "1.5": "Deal killers covered before the offer",
            "2.1": "Seller's number and pocket number", "2.2": "Presents our offer options as a choice",
            "2.3": "Uses contrast as the anchor", "2.4": "Works inside the seller's numbers",
            "2.5": "Pre-negotiates flex, reframes to net", "2.6": "Transparency about our intentions",
            "3.1": "Diagnoses the fear", "3.2": "Deploys the correct framework",
            "3.3": "Best-Price Ask, once only", "3.4": "Third-party objections to momentum",
            "3.5": "Terms pivot as a tool", "3.6": "Renegotiation by the book",
            "4.1": "Moves to signature the instant the seller picks",
            "4.2": "Contract walkthrough with Oklahoma disclosures",
            "4.3": "Firm either-or callback", "4.4": "Narrates process and mechanics",
            "5.1": "Calm, confident, never desperate", "5.2": "Silence and pauses honored",
            "5.3": "Empathy beats", "5.4": "Human delivery, mirroring, avatar matching",
            "6.1": "Always Be Leaving posture", "6.2": "No number thrown at a shopper",
        },
        # Closer: N/A only if the situation never arose. 2.6 is ALWAYS scored.
        "na_any": True,
        "na_allowed": set(),
        "never_na": {"2.6"},
        "short": None,          # the closer rubric has no short report
    },
}

BANDS = [(90, "Elite"), (75, "Strong"), (60, "Developing"), (40, "Needs Work"), (0, "Retrain")]
TIE_POINTS = 5.0            # totals within 5 points are treated as equal


def band_for(total: float) -> str:
    for floor, name in BANDS:
        if total >= floor:
            return name
    return "Retrain"


def category_of(cid: str) -> str:
    return cid.split(".")[0]


def _weighted(cats: dict, weights: dict) -> float | None:
    live = {c: w for c, w in weights.items() if cats[c] is not None}
    if not live:
        return None
    return round(sum((cats[c] / 5) * w for c, w in live.items()) * 100 / sum(live.values()), 1)


def compute(pipeline: str, criteria: dict) -> tuple[dict, float | None]:
    """Category averages (non-N/A) and the weighted total with N/A redistribution."""
    spec = RUBRICS[pipeline]
    cats = {}
    for cat in spec["weights"]:
        vals = [v for k, v in criteria.items() if category_of(k) == cat and v is not None]
        cats[cat] = round(sum(vals) / len(vals), 2) if vals else None
    return cats, _weighted(cats, spec["weights"])


def compute_parts(pipeline: str, criteria: dict) -> dict:
    """Per-part totals (0-100) for a rubric with 'parts'; {} otherwise. Same math
    as the total, over each part's categories only."""
    spec = RUBRICS[pipeline]
    if not spec.get("parts"):
        return {}
    cats, _ = compute(pipeline, criteria)
    return {name: _weighted(cats, {c: spec["weights"][c] for c in cs})
            for name, cs in spec["parts"].items()}
