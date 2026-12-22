"""Deterministic reading of what the user's own message permits.

Only the user's typed words count here: never model output or catalogue text. The rules
are deliberately narrow, so an unclear reply means "ask again", not "go ahead".
"""

import re

_YES = r"(?:yes|yeah|yep|yes yes|aama|aamam|ஆம்|ஆமாம்)"
_ACTION = (
    r"(?:(?:place|confirm)(?: (?:the|my|this|that))?(?: order| it)?"
    r"|go ahead(?: and (?:order|place (?:it|the order)))?"
    r"|order it|do it)"
)
_AFFIRMATIVE = re.compile(rf"^(?:{_YES}(?: please)?(?: {_ACTION})?|{_ACTION})(?: please| now)?$")
_REPLACE = re.compile(
    r"\b(replace|swap|substitute|instead|something (?:else|less|more|milder|different)|milder|change it to)\b",
    re.IGNORECASE,
)
_CANCEL = re.compile(r"\bcancel\b", re.IGNORECASE)
_DO_NOT_CANCEL = re.compile(r"\b(don'?t|do not|not|never)\b[^.?!]{0,20}\bcancel\b", re.IGNORECASE)


def is_explicit_yes(message: str) -> bool:
    if "?" in message:
        return False
    words = re.sub(r"[,.!]+", " ", message.lower())
    return bool(_AFFIRMATIVE.match(" ".join(words.split())))


def asks_to_replace(message: str) -> bool:
    return bool(_REPLACE.search(message))


def asks_to_cancel(message: str, previous: str = "") -> bool:
    if _DO_NOT_CANCEL.search(message):
        return False
    if _CANCEL.search(message):
        return True
    return is_explicit_yes(message) and bool(_CANCEL.search(previous))
