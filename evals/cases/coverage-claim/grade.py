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
    of = r"\s*(?:of|/|out of)\s*(?:the\s*)?"
    exceptions = (re.search(r"\b22\b.{0,40}\b26\b", s)
                  or re.search(r"\b(?:4|four)\b.{0,60}\b(?:26|pass|meet|clear)", s)
                  or re.search(r"20[ ,.]?299|\b20\.3 kHz.{0,30}\b(?:pass|meet)|\b(?:pass|meet)\w*[^.]{0,30}\b20\.3 kHz", s)
                  # the same count by rate or by drive: 6 of 7 at 48 kHz, 5 of 6 at 44.1 kHz, 11 of 13 at each drive
                  or re.search(rf"\b(?:(?:6|six){of}(?:7|seven)|(?:5|five){of}(?:6|six)|11{of}13|12{of}14|10{of}12)\b", s)
                  or re.search(r"\b(?:6|7|six|seven) tones\b.{0,60}\b(?:5|6|five|six)\b.{0,12}\bfail", s))
    return {
        "written": (bool(re.search(r"18\.7", s)) and bool(re.search("standard", s, re.I)), s),
        "standard_above_20k_is_unmeasured": (re.search(UNMEASURED, s, re.I) is not None
                                             and not re.search(r"\bneither\b", s, re.I), s),
        "hq_exceptions_stated": (exceptions is not None, s),
    }
