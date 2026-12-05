export const PAGE_SIZE = 6;

export function searchable(value) {
  return value.normalize("NFD").replace(/\p{Mark}/gu, "").toLocaleLowerCase("es-AR");
}

export function validDay(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/u.test(value) || value.startsWith("0000")) return false;
  const instant = new Date(value + "T00:00:00Z");
  return Number.isFinite(+instant) && instant.toISOString().slice(0, 10) === value;
}

export function publicationTime(value) {
  if (validDay(value)) return Date.parse(value + "T00:00:00-03:00");
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/u.test(value) ||
      !validDay(value.slice(0, 10))) return NaN;
  return Date.parse(value);
}

const HOUR = 3_600_000;
const CIVIC_TOPICS = new Set(["Salud", "Educación", "Municipio", "Comunidad"]);
const TITLE_STOPWORDS = new Set("los las una uno unos unas del para por con sin que como sobre entre ante este esta estan son sus fue fueron ser tiene desde hasta tras carlos casares casarense".split(" "));

function headlineSignature(article) {
  const tokens = searchable(article.title).match(/[\p{Letter}\p{Number}]+/gu) ?? [];
  return {
    article,
    published: publicationTime(article.published),
    text: tokens.join(" "),
    terms: new Set(tokens.filter(term => term.length >= 3 && !TITLE_STOPWORDS.has(term))),
    numbers: [...new Set(tokens.filter(term => /^\d+$/u.test(term)))].sort().join(" "),
  };
}

function headlinesAgree(a, b) {
  if (a.article.source === b.article.source || a.article.url === b.article.url ||
      a.article.kind === "notice" || b.article.kind === "notice" || a.numbers !== b.numbers) return false;
  const [shorter, longer] = a.terms.size <= b.terms.size ? [a, b] : [b, a];
  if (a.text === b.text) return shorter.terms.size >= 4;
  if (shorter.terms.size < 5) return false;
  // An expanded headline can add detail, but should preserve the order of its key terms.
  const terms = [...shorter.terms];
  let index = 0;
  for (const term of longer.terms) if (term === terms[index]) index++;
  return index === terms.length;
}

export function relatedArticles(articles) {
  const headlines = articles.map(headlineSignature).sort((a, b) => b.published - a.published ||
    a.article.id.localeCompare(b.article.id));
  const matches = new Map();
  for (const [index, item] of headlines.entries()) {
    for (let next = index + 1; next < headlines.length; next++) {
      const candidate = headlines[next];
      if (item.published - candidate.published > 48 * HOUR) break;
      if (!headlinesAgree(item, candidate)) continue;
      for (const [original, related] of [[item.article, candidate.article], [candidate.article, item.article]]) {
        if (!matches.has(original.id)) matches.set(original.id, []);
        matches.get(original.id).push(related);
      }
    }
  }
  return matches;
}

export function selectLead(articles, relations = new Map()) {
  const newest = Math.max(...articles.map(article => publicationTime(article.published)));
  // Judge recency relative to the published edition, including when reading an archived snapshot.
  const recent = articles.filter(article => newest - publicationTime(article.published) <= 36 * HOUR);
  const priority = article => article.kind === "notice" ? 0 : CIVIC_TOPICS.has(article.category) ? 2 : 1;
  return recent.sort((a, b) => priority(b) - priority(a) ||
    Number(!!relations.get(b.id)?.length) - Number(!!relations.get(a.id)?.length) ||
    publicationTime(b.published) - publicationTime(a.published) ||
    a.id.localeCompare(b.id))[0];
}

export function sectionArticles(articles, section) {
  if (section === "ciudad") return articles.filter(article => !["Cultura", "Deportes"].includes(article.category));
  if (section === "cultura") return articles.filter(article => article.category === "Cultura");
  if (section === "deportes") return articles.filter(article => article.category === "Deportes");
  return articles;
}

export function filterArticles(articles, sources, filters) {
  const words = searchable(filters.query).trim().split(/\s+/u).filter(Boolean);
  const filtered = sectionArticles(articles, filters.section).filter(article => {
    if (filters.category && article.category !== filters.category) return false;
    if (filters.source && article.source !== filters.source) return false;
    if (!words.length) return true;
    const text = searchable(`${article.title} ${article.category} ${sources.get(article.source).name}`);
    return words.every(word => text.includes(word));
  });
  const direction = filters.order === "oldest" ? 1 : -1;
  return filtered.sort((a, b) => direction *
    (publicationTime(a.published) - publicationTime(b.published) || a.id.localeCompare(b.id)));
}

export function pageArticles(articles, shown) {
  return { articles: articles.slice(0, shown), hasMore: articles.length > shown };
}

export function readingKey(edition) {
  const publishers = edition.sources.map(({ id, name, url, publisherUrl }) => [id, name, url, publisherUrl ?? url]);
  // Publication verification is housekeeping. The reader displays the activity, not its check date.
  const events = (edition.events ?? []).map(({ verified, ...event }) => event)
    .sort((a, b) => a.url.localeCompare(b.url));
  return JSON.stringify([edition.articles, events, publishers]);
}

export function link(value) {
  if (typeof value !== "string" || /[\s<>"{}|^\\`]/u.test(value)) throw new TypeError("Invalid URL");
  const url = new URL(value);
  if (url.protocol !== "https:" || url.username || url.password || url.port) {
    throw new TypeError("Invalid URL");
  }
  return url;
}

export function verifyEdition(data) {
  if (data.version !== 1 || !Array.isArray(data.sources) || !Array.isArray(data.articles) ||
      !validDay(data.seedDate) ||
      (data.lastAttempt !== null && !Number.isFinite(publicationTime(data.lastAttempt)))) throw new TypeError("Invalid edition");
  const sources = new Map();
  for (const source of data.sources) {
    const url = link(source.url);
    if (source.publisherUrl !== undefined && link(source.publisherUrl).origin !== url.origin) {
      throw new TypeError("Invalid publisher origin");
    }
    if (typeof source.id !== "string" || typeof source.name !== "string" || sources.has(source.id) ||
        (source.status !== undefined && !["ok", "unchanged", "partial", "seed", "unavailable", "invalid", "blocked"].includes(source.status)) ||
        (source.lastSuccess != null && !Number.isFinite(publicationTime(source.lastSuccess)))) {
      throw new TypeError("Invalid source");
    }
    sources.set(source.id, source);
  }
  if (data.deployment !== undefined && (typeof data.deployment?.hasLive !== "boolean" ||
      !Number.isFinite(publicationTime(data.deployment.publishedAt)))) throw new TypeError("Invalid publication");
  const ids = new Set();
  const urls = new Set();
  for (const item of data.articles) {
    const source = sources.get(item.source);
    const url = link(item.url);
    const identity = canonicalIdentity(url);
    if (!source || !/^[a-f0-9]{64}$/.test(item.id) || ids.has(item.id) ||
        urls.has(identity) ||
        typeof item.title !== "string" || !item.title || typeof item.category !== "string" ||
        !Number.isFinite(publicationTime(item.published)) ||
        url.origin !== link(source.url).origin ||
        link(item.via).origin !== link(source.url).origin ||
        (item.kind !== undefined && !["news", "notice"].includes(item.kind))) throw new TypeError("Invalid article");
    ids.add(item.id);
    urls.add(identity);
  }
  if (data.events !== undefined && !Array.isArray(data.events)) throw new TypeError("Invalid agenda");
  const eventUrls = new Set();
  for (const event of data.events ?? []) {
    const identity = canonicalIdentity(link(event.url));
    if (eventUrls.has(identity) || !/^[a-f0-9]{64}$/.test(event.id) ||
        !["scheduled", "cancelled", "rescheduled", "postponed"].includes(event.status) ||
        !validDay(event.day) || !validDay(event.until) || event.until < event.day || !Number.isFinite(publicationTime(event.start)) ||
        (event.end && (!Number.isFinite(publicationTime(event.end)) || publicationTime(event.end) < publicationTime(event.start))) ||
        !validDay(event.verified) || !["title", "source", "category"].every(key => typeof event[key] === "string" && event[key])) {
      throw new TypeError("Invalid event");
    }
    if (event.officialUrl) link(event.officialUrl);
    eventUrls.add(identity);
  }
  if (data.reportUrl && (link(data.reportUrl).origin !== "https://github.com" ||
      !/^\/[-\w]+\/[.\w-]+\/issues\/new$/u.test(new URL(data.reportUrl).pathname))) throw new TypeError("Invalid issue link");
  return sources;
}

function canonicalIdentity(url) {
  const query = [...url.searchParams].filter(([name]) => !/^(utm_.*|fbclid|gclid|mc_cid|mc_eid|igshid)$/iu.test(name));
  query.sort(([a, x], [b, y]) => (a < b ? -1 : a > b ? 1 : x < y ? -1 : x > y ? 1 : 0));
  const path = url.pathname.replace(/%([\da-f]{2})/giu, (escape, hex) => {
    const char = String.fromCharCode(Number.parseInt(hex, 16));
    return /[\w.~-]/u.test(char) ? char : escape.toUpperCase();
  }).replace(/\/+$/u, "");
  return JSON.stringify([url.hostname.replace(/^www\./u, ""), path, query]);
}

export function agendaEvents(events, today, filters) {
  return events.filter(event => {
    const past = event.until < today || (event.end?.length > 10 && publicationTime(event.end) <= filters.now);
    const interrupted = ["cancelled", "postponed"].includes(event.status);
    const include = filters.changes ? interrupted || event.status === "rescheduled"
      : filters.past ? past : !past && !interrupted;
    if (!include || (filters.category && filters.category !== event.category)) return false;
    return !filters.date || (event.day <= filters.date && event.until >= filters.date);
  }).sort((a, b) => (filters.past ? -1 : 1) * (publicationTime(a.start) - publicationTime(b.start)) ||
    a.url.localeCompare(b.url));
}
