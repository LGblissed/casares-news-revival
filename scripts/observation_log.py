"""Small, versioned records carried by the existing Actions logs."""

import json
import sys
from threading import Lock


PREFIX = "CASARES_OBSERVATION "
_LOCK = Lock()


def emit_observation(kind, **fields):
    line = PREFIX + json.dumps({"version": 1, "kind": kind, **fields}, separators=(",", ":"), ensure_ascii=True)
    with _LOCK:
        print(line, file=sys.stderr, flush=True)
