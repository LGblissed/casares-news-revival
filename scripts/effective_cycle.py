"""Durable, non-editorial evidence; no network or external side effects."""
from datetime import datetime
import re

HEX40 = re.compile(r'[0-9a-f]{40}\Z')
HEX64 = re.compile(r'[0-9a-f]{64}\Z')
RUN = re.compile(r'[1-9][0-9]*\Z')


def identity_ok(record):
    return isinstance(record, dict) and all(isinstance(record.get(k), str) and p.fullmatch(record[k])
        for k, p in [('commit', HEX40), ('digest', HEX64), ('run', RUN), ('attempt', RUN)])


def prepared(outcome, active, run, attempt, at, deferrals, *, started_at=None):
    """Count legitimate deferrals only with an observed due time later than its decision."""
    if not outcome.get('collectionRequested') or outcome.get('collectionOutcome') not in {'valid', 'partial', 'deferred'}:
        return None
    polls, deferred = outcome['polledSources'], outcome['deferredSources']
    if set(polls) & set(deferred) or set(polls) | set(deferred) != set(active):
        return None
    if set(deferrals) != set(deferred):
        return None
    try:
        for event in deferrals.values():
            if event['reason'] not in {'minimum-interval', 'backoff', 'retry-after', 'origin-pacing'} or datetime.fromisoformat(event['due']) <= datetime.fromisoformat(event['at']):
                return None
    except (TypeError, ValueError, KeyError):
        return None
    record = dict(version=1, commit=outcome['commit'], digest=outcome['digest'], run=run, attempt=attempt,
                  preparedAt=at, acquisition=outcome['acquisition'], collectionOutcome=outcome['collectionOutcome'],
                  polledSources=polls, deferredSources=deferred)
    if started_at is not None:
        try:
            started, created = datetime.fromisoformat(started_at), datetime.fromisoformat(at)
            if started.tzinfo is None or created.tzinfo is None or started > created:
                return None
        except (ValueError, TypeError):
            return None
        record['startedAt'] = started_at
    return record if identity_ok(record) else None


def finish(state, record, release, at):
    """Only evidence for the exact release, never move heartbeat backwards."""
    if not identity_ok(record) or record.get('collectionOutcome') not in {'valid', 'partial', 'deferred'} or record.get('acquisition') not in {'healthy', 'degraded'} or not isinstance(release, dict) or not all(record[k] == release.get(k) for k in ('commit', 'digest')):
        return state
    manifest = release.get('manifestSha256')
    if not isinstance(manifest, str) or not HEX64.fullmatch(manifest):
        return state
    now = datetime.fromisoformat(at)
    start = datetime.fromisoformat(record['preparedAt'])
    if now < start:
        raise ValueError('effective cycle clock moved backwards')
    prior = state.get('lastEffectiveCycle')
    if prior and datetime.fromisoformat(prior['at']) >= now:
        return state
    result = {**state, 'lastEffectiveCycle': {**record, 'at': at, 'manifestSha256': manifest,
                                             'verification': 'exact-bundle'}}
    if record.get("startedAt"):
        start_ms = int(datetime.fromisoformat(record["startedAt"]).timestamp() * 1000)
        end_ms = int(now.timestamp() * 1000)
        result["cycleHistory"] = [*state.get("cycleHistory", [])[-1499:], [start_ms, end_ms]]
    return result
