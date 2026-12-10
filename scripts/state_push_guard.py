"""Git pre-push hook. A checkpoint must follow the tip advertised for this update."""

import os
import sys


def allowed(rows, expected, child):
    return len(rows) == 1 and rows[0].split()[1:] == [child, "refs/heads/casares-state", expected]


if __name__ == "__main__":
    if not allowed(sys.stdin.readlines(), os.environ["CASARES_STATE_PARENT"], os.environ["CASARES_STATE_CHILD"]):
        print("Checkpoint push withheld: expected one append from the advertised state tip.", file=sys.stderr)
        raise SystemExit(1)
