// The journal owns transitions and a bounded FIFO. An ACK applies only to the exact event.
const MINUTE = 60_000;
const LIMIT = 32;
export const MAX_ATTEMPTS = 5;
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const whole = n => Number.isSafeInteger(n) && n > 0;
const reason = r => r === null || (typeof r === 'string' && /^(?:[a-z_]{1,40}|prod:[a-z0-9][a-z0-9-]{0,47})$/.test(r));
export const newOutbox = stream => ({stream, next: 1, events: []});

export function validOutbox(box, lastTick) {
  if (!box || !UUID.test(box.stream) || !whole(box.next) || !Array.isArray(box.events)
      || box.events.length > LIMIT) return false;
  if (box.overflow !== undefined && (!box.overflow || !whole(box.overflow.count)
      || !whole(box.overflow.at) || box.overflow.at > lastTick)) return false;
  return box.events.every((event, i, events) => event && whole(event.seq) && event.seq < box.next
    && (i === 0 || event.seq > events[i - 1].seq)
    && event.id === `${box.stream}:${event.seq}` && whole(event.at) && event.at <= lastTick
    && ((event.kind === 'transition' && reason(event.from) && reason(event.to) && event.from !== event.to)
      || (event.kind === 'overflow' && whole(event.count)))
    && Number.isSafeInteger(event.attempts) && event.attempts >= 0 && event.attempts <= MAX_ATTEMPTS
    && whole(event.nextAt) && event.nextAt >= event.at);
}

function append(box, event) {
  return {...box, next: box.next + 1,
    events: [...box.events, {...event, id: `${box.stream}:${box.next}`, seq: box.next, attempts: 0, nextAt: event.at}]};
}

function recoverOverflow(box) {
  if (!box.overflow || box.events.length >= LIMIT || box.next >= Number.MAX_SAFE_INTEGER) return box;
  const {overflow, ...rest} = box;
  return append(rest, {kind: 'overflow', ...overflow});
}

export function addTransition(box, from, to, at) {
  const current = recoverOverflow(box);
  if (current.events.length < LIMIT && current.next < Number.MAX_SAFE_INTEGER) {
    return append(current, {kind: 'transition', from, to, at});
  }
  const count = Math.min(Number.MAX_SAFE_INTEGER, (current.overflow?.count ?? 0) + 1);
  return {...current, overflow: {at, count}};
}

// Caller serializes this with tick and other deliveries. ACK loss may redeliver the same ID.
export async function deliver({load, save, publish, now}) {
  if (typeof publish !== 'function') return 'destination_off';
  const journal = await load();
  if (!journal || !whole(now) || now < journal.lastTick || !validOutbox(journal.outbox, journal.lastTick)) {
    return 'invalid_outbox';
  }
  const [head, ...rest] = journal.outbox.events;
  if (!head) return 'empty';
  if (head.attempts >= MAX_ATTEMPTS) return 'delivery_exhausted';
  if (now < head.nextAt) return 'delivery_backoff';
  const attempts = head.attempts + 1;
  const reserved = {...journal, lastTick: now, outbox: {...journal.outbox,
    events: [{...head, attempts, nextAt: now + 15 * MINUTE * 2 ** (attempts - 1)}, ...rest]}};
  await save(reserved);
  const {id, seq, kind, at} = head;
  const notification = kind === 'transition' ? {id, seq, kind, at, from: head.from, to: head.to}
    : {id, seq, kind, at, count: head.count};
  let receipt;
  try {
    receipt = await publish(notification);
  } catch (error) {
    const [attempt, ...remaining] = reserved.outbox.events;
    if (whole(error?.retryAt) && error.retryAt > attempt.nextAt) {
      await save({...reserved, outbox: {...reserved.outbox,
        events: [{...attempt, nextAt: error.retryAt}, ...remaining]}});
    }
    return 'delivery_unconfirmed';
  }
  if (receipt?.ack !== head.id) return 'delivery_unconfirmed';
  await save({...reserved, outbox: recoverOverflow({...reserved.outbox, events: rest})});
  return 'acknowledged';
}
