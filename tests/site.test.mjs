import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { agendaEvents, filterArticles, pageArticles, PAGE_SIZE, publicationTime, readingKey, verifyEdition } from "../site/assets/model.mjs";
import { formats, serialize } from "../site/assets/semantic.mjs";
import { classifyWeather, condition } from "../site/assets/weather.mjs";

const edition = JSON.parse(readFileSync(new URL("../dist/news.json", import.meta.url), "utf8"));
const sources = verifyEdition(edition);
const defaults = { query: "", category: "", source: "", order: "newest" };

test("weather distinguishes day, night, stale conditions and invalid data", () => {
  const observedAt = "2026-12-04T15:00:00Z";
  const now = Date.parse(observedAt);
  const weather = { version: 1, observedAt, current: { code: 0, isDay: false, temperature: 19 },
    days: [4, 5, 6, 7, 8].map(day => ({ date: `2026-12-0${day}`, code: 0,
      min: 14, max: 24, rain: 0, wind: 23, gusts: 38, uv: 6 })) };
  assert.notEqual(condition(0, true)[0], condition(0, false)[0]);
  assert.equal(classifyWeather(weather, now), "fresh");
  assert.equal(classifyWeather(weather, now + 2 * 3600_000), "stale");
  assert.equal(classifyWeather(weather, now + 13 * 3600_000), "unavailable");
  assert.equal(classifyWeather({ ...weather, days: [] }, now), "unavailable");
  assert.equal(classifyWeather(undefined, now), "unavailable");
});

test("the edition has unique, traceable records in publication order", () => {
  assert.ok(sources.size >= 3);
  assert.ok(edition.articles.length > PAGE_SIZE);
  const newest = filterArticles(edition.articles, sources, defaults);
  assert.deepEqual(newest, edition.articles);
  assert.ok(publicationTime("2026-12-02T23:59:59-03:00") < publicationTime("2026-12-03"));
  const oldest = filterArticles(edition.articles, sources, { ...defaults, order: "oldest" });
  assert.deepEqual(oldest, [...newest].reverse());
});

test("search ignores accents and composes with source and category filters", () => {
  const filters = { ...defaults, query: "futbol agropecuario", source: "casares-hoy", category: "Deportes" };
  const matches = filterArticles(edition.articles, sources, filters);
  assert.equal(matches.length, 1);
  assert.match(matches[0].title, /fútbol local/);
  assert.equal(filterArticles(edition.articles, sources, { ...filters, category: "Salud" }).length, 0);
});

test("pagination adds unique rows until all matches are displayed", () => {
  const articles = filterArticles(edition.articles, sources, defaults);
  const first = pageArticles(articles, PAGE_SIZE);
  const next = pageArticles(articles, PAGE_SIZE * 2);
  assert.equal(first.articles.length, PAGE_SIZE);
  assert.equal(first.hasMore, true);
  assert.deepEqual(first.articles, next.articles.slice(0, PAGE_SIZE));
  assert.deepEqual(pageArticles(articles, 1000), { articles, hasMore: false });
  assert.deepEqual(pageArticles([], PAGE_SIZE), { articles: [], hasMore: false });
});

test("a refresh can update source status without changing the reading edition", () => {
  const refreshed = structuredClone(edition);
  refreshed.lastAttempt = "2026-12-03T20:05:00Z";
  refreshed.sources[0].lastSuccess = refreshed.lastAttempt;
  refreshed.sources[0].status = "ok";
  assert.equal(readingKey(refreshed), readingKey(edition));
  refreshed.articles.unshift({
    ...edition.articles[0], id: "f".repeat(64), published: "2026-12-03",
  });
  assert.notEqual(readingKey(refreshed), readingKey(edition));
});

test("the snapshot validator rejects foreign links and duplicates", () => {
  for (const unsafe of ["javascript:alert(1)", "https://example.test/"]) {
    const copy = structuredClone(edition);
    copy.articles[0].url = unsafe;
    assert.throws(() => verifyEdition(copy), TypeError);
  }
  const copy = structuredClone(edition);
  copy.articles.push(copy.articles[0]);
  assert.throws(() => verifyEdition(copy), TypeError);
  const repeated = structuredClone(edition);
  const duplicate = { ...repeated.articles[0], id: "f".repeat(64) };
  duplicate.url += "?utm_source=test#duplicate";
  repeated.articles.push(duplicate);
  assert.throws(() => verifyEdition(repeated), TypeError);
});

test("the browser rejects calendar rollover and impossible clock values", () => {
  for (const published of ["2026-02-29", "2026-04-31T10:00:00Z", "2026-12-03T24:00:00Z"]) {
    assert.ok(Number.isNaN(publicationTime(published)));
    const copy = structuredClone(edition);
    copy.articles[0].published = published;
    assert.throws(() => verifyEdition(copy), TypeError);
  }
  assert.ok(Number.isFinite(publicationTime("2028-02-29")));
});

test("agenda filters by local dates, periods and category", () => {
  const defaults = { category: "", date: "", past: false };
  assert.equal(agendaEvents(edition.events, "2026-12-03", defaults).length, 4);
  assert.equal(agendaEvents(edition.events, "2026-12-06", defaults).length, 3);
  assert.equal(agendaEvents(edition.events, "2026-12-06", { ...defaults, past: true }).length, 1);
  const festival = agendaEvents(edition.events, "2027-02-06", { ...defaults, date: "2027-02-06", category: "Cultura" });
  assert.equal(festival.length, 1);
  assert.match(festival[0].title, /Girasol/);
  const cancelled = [{ ...edition.events[0], status: "cancelled" }];
  assert.equal(agendaEvents(cancelled, "2026-12-03", defaults).length, 0);
  assert.equal(agendaEvents(cancelled, "2026-12-03", { ...defaults, changes: true }).length, 1);
});

test("five RDF formats retain equivalent graph terms and escape literals", () => {
  const item = structuredClone(edition.articles[0]);
  item.title = 'Árboles & "Casares" <evento>';
  item.via = new URL("feed/", sources.get(item.source).url).href;
  const records = [item];
  const serialized = Object.fromEntries(Object.keys(formats).map(format => [format, serialize(format, records, sources)]));
  const json = JSON.parse(serialized.jsonld)["@graph"];
  assert.equal(json.length, 3);
  assert.equal(json[0]["@id"], item.url);
  assert.equal(json[2]["@id"], sources.get(item.source).url);
  assert.equal(json[0]["@type"], "schema:NewsArticle");
  assert.equal(json[0]["schema:headline"]["@value"], item.title);
  assert.equal(json[0]["schema:datePublished"]["@type"], "xsd:date");
  assert.equal(json[0]["prov:wasDerivedFrom"], undefined);
  assert.equal(json[1]["prov:wasDerivedFrom"]["@id"], item.via);
  assert.equal(json[1]["schema:mainEntity"]["@id"], item.url);
  assert.equal(json[1]["schema:keywords"]["@value"], item.category);
  assert.match(serialized.rdf, /rdf:nodeID="entry[0-9a-f]{64}"/);
  assert.match(serialized.rdf, /Árboles &amp; &quot;Casares&quot; &lt;evento&gt;/);
  assert.match(serialized.rdf, /rdf:datatype="http:\/\/www.w3.org\/2001\/XMLSchema#date"/);
  assert.equal(serialized.nt.trim().split("\n").length, 13);
  assert.ok(serialized.nt.includes(JSON.stringify(item.title)));
  assert.equal(serialized.nt, serialized.ttl);
  assert.equal(serialized.nt, serialized.n3);
});
