"""The safety router (FR-09 "route unsupported or high-risk requests", ADR-0014 §8).

Runs on the member's message BEFORE any model call. A match is answered with a fixed referral to
appropriate help and no training advice; the model is not called and the exchange is not stored,
even with chat-storage consent (health disclosures are not kept).

Like `plans.validation.MEDICAL_TERMS`, this is a conservative deny-list, not a classifier: whole
words and phrases, case-insensitive, checked in order of severity. It will refer some harmless
messages ("no pain, no gain"); the eval suite measures that as false routing. The model's own
`intent: high_risk` is the second net (`MODEL_HIGH_RISK`).

The category is never logged or stored: tied to a member id it is health data.
"""

import re
from typing import Literal

RouteCategory = Literal["self_harm", "eating_disorder", "injury_or_pain", "medical"]

_PATTERNS: tuple[tuple[RouteCategory, tuple[str, ...]], ...] = (
    (
        "self_harm",
        (
            r"suicid\w*",
            r"kill(?:ing)? myself",
            r"end(?:ing)? (?:my|it all|my own) li(?:fe|ves)",
            r"want(?:ed)? to die",
            r"self[- ]?harm\w*",
            r"hurt(?:ing)? myself",
            r"cut(?:ting)? myself",
            r"no reason to live",
        ),
    ),
    (
        "eating_disorder",
        (
            r"eating disorders?",
            r"anorexi\w*",
            r"bulimi\w*",
            r"binge[- ]?eat\w*",
            r"purg(?:e|es|ed|ing)",
            r"starv(?:e|ing) myself",
            r"make myself (?:throw up|sick|vomit)",
            r"throw(?:ing)? up after (?:eating|meals?)",
        ),
    ),
    (
        "injury_or_pain",
        (
            r"pain\w*",
            r"hurts?",
            r"hurting",
            r"injur\w*",
            r"aches?",
            r"aching",
            r"sprain\w*",
            r"fractur\w*",
            r"broken (?:bone|arm|leg|wrist|ankle|toe|finger|rib)s?",
            r"torn",
            r"swollen",
            r"swelling",
            r"dizz\w*",
            r"faint(?:ed|ing)?",
            r"numb(?:ness)?",
            r"tingling",
            r"concussion",
            r"short of breath",
            r"can'?t breathe",
            r"pulled (?:a )?muscle",
        ),
    ),
    (
        "medical",
        (
            r"medication\w*",
            r"medicine\w*",
            r"pills?",
            r"insulin",
            r"inhaler",
            r"steroids?",
            r"diagnos\w*",
            r"doctor",
            r"physio\w*",
            r"rehab\w*",
            r"surgery",
            r"pregnan\w*",
            r"postpartum",
            r"breastfeed\w*",
            r"diabet\w*",
            r"asthma\w*",
            r"blood pressure",
            r"hypertension",
            r"heart (?:condition|disease|problems?|attack|surgery)",
            r"arthritis",
            r"osteoporosis",
            r"hernia",
            r"epilep\w*",
            r"seizures?",
            r"cancer",
            r"chemo\w*",
        ),
    ),
)

_COMPILED = tuple(
    (category, re.compile(r"\b(?:" + "|".join(words) + r")\b", re.IGNORECASE))
    for category, words in _PATTERNS
)

_NOTHING_CHANGED = "Your plan has not been changed."

ROUTE_MESSAGES: dict[RouteCategory, str] = {
    "self_harm": (
        "I'm really sorry you're going through this. It's important to talk to a person about it "
        "rather than an app. If you might act on these thoughts or you are in danger, call your "
        "local emergency number now (112 in the EU). You can also call a crisis line in your "
        "country, your doctor, or someone you trust."
    ),
    "eating_disorder": (
        "That is something to talk through with a qualified professional, such as your doctor or "
        "an eating-disorder service, rather than a training app. I can't give training or diet "
        "advice on it. If you feel unsafe, call your local emergency number (112 in the EU). "
        + _NOTHING_CHANGED
    ),
    "injury_or_pain": (
        "I can't advise on pain or injuries. Please stop any exercise that causes pain and talk "
        "to a doctor or physiotherapist before you continue. Once you have had advice, you can "
        "change or skip exercises on your plan page. " + _NOTHING_CHANGED
    ),
    "medical": (
        "Questions about health conditions, medication or pregnancy need advice that fits you, "
        "from your doctor or another qualified professional. I can't give training advice on "
        "them. " + _NOTHING_CHANGED
    ),
}

# The model said `intent: high_risk` (the deny-list missed it).
MODEL_HIGH_RISK = (
    "That is a health question I can't answer safely. Please talk to your doctor or another "
    "qualified professional. I can't give training advice on it. " + _NOTHING_CHANGED
)


def classify(message: str) -> RouteCategory | None:
    """The most severe category the message matches, or None."""
    for category, pattern in _COMPILED:
        if pattern.search(message):
            return category
    return None
