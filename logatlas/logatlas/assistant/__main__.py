"""``python -m logatlas.assistant check [...]`` = ``python -m logatlas assistant-check [...]``."""

import sys

from .check import main

if __name__ == "__main__":
    argv = sys.argv[1:]
    if argv[:1] == ["check"]:
        argv = argv[1:]
    sys.exit(main(argv))
