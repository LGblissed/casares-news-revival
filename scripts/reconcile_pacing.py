"""Offline plan only. Review is external. No command line path writes state."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

from edition import authorized_sources
from scripts.acquisition_pacing import (CLOCK_MARGIN, KNOWN_FLOORS, KNOWN_WINDOWS, STOP,
                                        PublisherPacing, add, aware, pacing_policy, quiet_after,
                                        validate_ledger, visit_due)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def plan(parent, state, origin, evidence=None, *, now):
    """A review candidate cannot establish the authenticity of its own evidence."""
    if not re.fullmatch("[0-9a-f]{40}", parent):
        raise ValueError("invalid parent")
    sources = json.loads((Path(__file__).resolve().parents[1] / "data/sources.json").read_bytes())
    source, = [s for s in authorized_sources(sources) if PublisherPacing.origin(s["url"]) == origin]
    ledger = state["publisherPacing"]
    validate_ledger(ledger, now)
    record = ledger[origin]
    collector = state["collectors"][source["id"]]
    if collector.get("feed") != source["feed"] or aware(record["until"]) != STOP:
        raise ValueError("feed mismatch or no indefinite hold")
    rules = collector.get("robotsRules", "").encode()
    binding = dict(parent=parent, origin=origin, sourceId=source["id"], record=digest(record),
                   policy=sha256(rules).hexdigest(), source=digest(source))
    reason = ("unresolved delivery and any lost Retry-After" if record["reserved"]
              else "unknown policy or unbounded deadline")
    required = ("publisher clearance covering " + reason +
                ", current matching policy, permission to resume via robots, "
                "absolute notBefore, verifiedAt, artifact SHA256 and reviewer")
    result = dict(binding=binding, before=deepcopy(record), required=required, status="blocked")
    if evidence is None:
        return result
    try:
        if (set(evidence) != {"binding", "scope", "notBefore", "verifiedAt", "artifact", "reviewer"}
                or evidence["binding"] != binding
                or evidence["scope"] != "publisher-clears-all-prior-limits-after-deadline-and-confirms-policy"
                or not re.fullmatch("[a-f0-9]{64}", evidence["artifact"])
                or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", evidence["reviewer"])
                or not rules.strip() or rules.lstrip().startswith(b"<")):
            return result
        verified = aware(evidence["verifiedAt"])
        deadline = aware(evidence["notBefore"])
        if not aware(record["at"]) < verified <= now or deadline < verified:
            return result
        delay, window = pacing_policy(rules)
        if origin in KNOWN_WINDOWS and window not in (None, KNOWN_WINDOWS[origin]):
            return result
        delay = max(delay, KNOWN_FLOORS.get(origin, 0), record["delaySeconds"] or 0)
        due = max(quiet_after(verified, delay), add(deadline, CLOCK_MARGIN))
        for key in ("retryAfter", "detailRetryAfter"):
            if collector.get(key):
                due = max(due, add(aware(collector[key]), CLOCK_MARGIN))
        due = visit_due(due, window or KNOWN_WINDOWS.get(origin))
        if due == STOP:
            return result
    except (TypeError, ValueError, KeyError, OverflowError):
        return result
    after = {**record, "reserved": False, "until": due.isoformat(), "delaySeconds": delay}
    return dict(result, status="review-required", after=after, evidence=deepcopy(evidence))


def reconcile(candidate, *, review, load_checkpoint, save_checkpoint, now):
    """Only for an independently approved writer. The CLI never calls this.

    review must authenticate the publisher artifact and separate operator approval
    for this exact plan digest. Use production.load_checkpoint/save_checkpoint
    together, under exclusive collector admission. Never retry an ambiguous CAS.
    """
    parent, state = load_checkpoint()
    origin = candidate["binding"]["origin"]
    fresh = plan(parent, state, origin, candidate.get("evidence"), now=now)
    if fresh["status"] != "review-required" or digest(fresh) != digest(candidate):
        raise ValueError("blocked or stale plan")
    approval = digest(fresh)
    if review(approval) is not True:
        raise PermissionError("missing independent approval")
    updated = deepcopy(state)
    updated["publisherPacing"][origin] = fresh["after"]
    # Retain cached rules for the pacing floor but require a new robots decision.
    updated["collectors"][fresh["binding"]["sourceId"]].pop("robotsChecked", None)
    updated.setdefault("pacingReconciliations", []).append(
        dict(plan=fresh, approvedDigest=approval, at=now.isoformat()))
    return save_checkpoint(parent, updated)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint")
    parser.add_argument("origin")
    parser.add_argument("state", type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    proposal = plan(args.checkpoint, json.loads(args.state.read_bytes()), args.origin,
                    json.loads(args.evidence.read_bytes()) if args.evidence else None,
                    now=datetime.now(timezone.utc))
    print(json.dumps(dict(plan=proposal, digest=digest(proposal)), indent=2))
