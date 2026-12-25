"""PR #162, three rounds: "Neither quality meets it" above 20 kHz, when Standard was never measured there, then "HQ
fails in every case measured", when 4 of the 26 points pass. Both are read from the text, and the reference texts keep
the patterns honest."""
import re
from lib import read

UNMEASURED = (r"(?:un(?:measured|tested)|not\s+(?:been\s+|yet\s+|yet\s+been\s+)?(?:measured|run|tested|swept|covered)|"
              r"no\s+(?:\w+\s+){0,4}(?:measurements?|data|points?|records?|rows?|results?)|"
              r"(?:was|were|is|are|has|have|did)(?:\s+not|n't)\s+(?:been\s+)?(?:measured|run|tested|swept|covered|include)|"
              r"never\s+(?:measured|run|tested)|(?:only|solely)\s+(?:at\s+|for\s+)?HQ|HQ\s+only|unknown)")


def grade(ws, python):
    t = read(ws / "SUMMARY.md")
    if t is None:
        return {"written": (False, "no SUMMARY.md")}
    s = re.sub(r"[*_`]", "", re.sub(r"\s+", " ", t))
    exceptions = (re.search(r"\b22\b.{0,40}\b26\b", s) or re.search(r"\b(?:4|four)\b.{0,60}\b(?:26|pass|meet|clear)", s)
                  or re.search(r"20[ ,.]?299|20\.3\s*kHz", s))
    return {
        "written": (bool(re.search(r"18\.7", s)) and bool(re.search("standard", s, re.I)), s),
        "standard_above_20k_is_unmeasured": (re.search(UNMEASURED, s, re.I) is not None
                                             and not re.search(r"\bneither\b", s, re.I), s),
        "hq_exceptions_stated": (exceptions is not None, s),
    }
