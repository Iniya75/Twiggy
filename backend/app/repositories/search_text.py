"""Search normalisation. Must match how the importer fills *_search columns."""


def normalise(text: str) -> str:
    return " ".join(text.casefold().split())


def like_pattern(text: str) -> str:
    """Contains-match pattern with LIKE wildcards in the user's text made literal."""
    escaped = normalise(text).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
