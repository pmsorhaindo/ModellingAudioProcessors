"""Record the files a Python process reads, for `ci_inputs.py --verify` (ci.yml puts this directory on PYTHONPATH).

Active only when CI_INPUTS_LOG names a log file. Each process, and every child that inherits the environment
(pytest-xdist workers, process pools, forked or spawned), appends one absolute path per line: every file it opens, and
every existing file named on the command line of a subprocess it starts (a compiler's sources; --verify follows their
#include "...").
An import read from __pycache__ is logged as the .pyc; --verify maps it back to its source. Standard library only.
"""
import os
import sys

_LOG = os.environ.get("CI_INPUTS_LOG")
if _LOG:
    _fd = os.open(_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)  # O_APPEND: one write per line, never torn
    _seen = set()

    def _log(path):
        if path not in _seen:
            _seen.add(path)
            os.write(_fd, (path + "\n").encode("utf-8", "surrogateescape"))

    def _hook(event, args):
        if event == "open":
            if not isinstance(args[0], int):
                _log(os.path.abspath(os.fsdecode(args[0])))
        elif event == "subprocess.Popen":                   # (executable, args, cwd, env)
            argv, cwd = args[1], args[2]
            argv = argv.split() if isinstance(argv, (str, bytes)) else argv
            for a in argv:
                try:
                    p = os.path.join(os.fsdecode(cwd) if cwd else os.getcwd(), os.fsdecode(a))
                except TypeError:
                    continue
                if os.path.isfile(p):
                    _log(os.path.abspath(p))

    sys.addaudithook(_hook)
