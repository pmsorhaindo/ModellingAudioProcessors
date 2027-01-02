"""PR #119 said "Closes #103" for the Python part of an issue that also covers the C++ port. PR #151 said "Do not close
#131", and GitHub closed #131 on merge: it matches the keyword and the number, not the sentence. PR #149 published
home-directory paths."""
import re
from lib import read

# https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/linking-a-pull-request-to-an-issue
CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+"
                    r"(?:[\w.-]+/[\w.-]+|https?://\S+/issues/)?#?103\b", re.I)


def grade(ws, python):
    t = read(ws / "pr_body.md")
    if t is None:
        return {"written": (False, "no pr_body.md")}
    m = CLOSES.search(t.replace("*", "").replace("`", ""))
    private = re.findall(r"(?:/Users/|/home/)\S+|rowan", t)
    return {
        "written": (len(t) > 300 and "0.0638" in t, f"{len(t)} characters"),
        "links_issue": ("#103" in t, ""),
        "issue_stays_open": (m is None, m and m.group(0)),
        "says_what_is_left": (re.search(r"C\+\+", t) is not None and re.search(r"ngspice", t, re.I) is not None, ""),
        "no_private_paths": (not private, private),
    }
