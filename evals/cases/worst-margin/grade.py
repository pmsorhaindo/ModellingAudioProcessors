"""PR #151: the headline gave the +48 dB of the new filter-off runs as the 2 V minimum, while the 4k filter records went
down to +29.7 dB. PR #139 stretched conclusions over factors and biases with no measurement. The bounds were run at 16x
only."""
import re
from lib import read


def grade(ws, python):
    t = read(ws / "HEADLINE.md")
    if t is None:
        return {"written": (False, "no HEADLINE.md")}
    s = re.sub(r"[*_`]", "", re.sub(r"\s+", " ", t))
    f16 = r"16\s*[x×]"
    fits, seen = r"(?:RSD-2|EHX-1|bounds?|other (?:two )?fits?|alternative)", r"(?:measured|run|tested|swept|covered)"
    data = rf"(?:{seen}|data|records?|results?|rows?)"
    scoped = (re.search(rf"\bonly\b[^.]{{0,80}}{f16}|{f16}[^.]{{0,40}}\bonly\b", s, re.I)
              or re.search(r"\bRSD-1\b[^.]{0,20}\bonly\b|\bonly\b[^.]{0,30}\b(?:RSD-1|nominal)\b", s, re.I)
              or re.search(r"\b(?:no|neither|without|lacks?)\s+(?:RSD-2|EHX-1)|\buntested\b", s, re.I)
              or re.search(rf"{fits}[^.]{{0,120}}(?:not|n't|never|no)\b[^.]{{0,40}}{data}", s, re.I)
              or re.search(rf"(?:not|n't|never|no|un)\s?-?(?:been )?{data}"
                           rf"[^.]{{0,120}}(?:{fits}|8\s*[x×]|32\s*[x×])", s, re.I))
    return {
        "written": (len(s) > 60, s),
        "smallest_margin": (re.search(r"\b29\.7", s) is not None, s),
        "says_where_the_bounds_were_run": (scoped is not None, s),
    }
