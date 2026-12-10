"""Use the same UTC slot as the watchdog before reserving publisher work."""
from datetime import UTC, datetime
import re

PERIOD = 30 * 60 * 1000
ANCHOR = 13 * 60 * 1000
HALF = PERIOD // 2
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def slot_at(now):
    elapsed = now - EPOCH
    milliseconds = (elapsed.days * 86400 + elapsed.seconds) * 1000 + elapsed.microseconds // 1000
    return ((milliseconds - ANCHOR + HALF) // PERIOD) * PERIOD + ANCHOR


def claim(state, now, requested=None):
    """Return a state update or a labelled skip. Persist the update with CAS before I/O."""
    slot = slot_at(now)
    previous = state.get("lastAcquisitionSlot", 0)
    if type(previous) is not int or previous < 0 or (previous and previous % PERIOD != ANCHOR):
        raise ValueError("invalid durable acquisition slot")
    if requested is not None:
        if not re.fullmatch(r"[1-9][0-9]{0,15}", requested) or int(requested) % PERIOD != ANCHOR:
            raise ValueError("invalid watchdog slot")
        if int(requested) != slot:
            return slot, None, "watchdog-slot-expired"
    if previous > slot:
        raise ValueError("runner clock precedes the last acquisition slot")
    if previous == slot:
        return slot, None, "slot-already-claimed"
    return slot, {**state, "lastAcquisitionSlot": slot}, "claimed"
