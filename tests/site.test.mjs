import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import test from "node:test";
import { agendaEvents, filterArticles, pageArticles, PAGE_SIZE, publicationTime, readingKey, sectionArticles, verifyEdition } from "../site/assets/model.mjs";
import { formats, serialize } from "../site/assets/semantic.mjs";
import { desktopDate, partitionEdition } from "../site/assets/desktop.mjs";

const edition = JSON.parse(readFileSync(new URL("../dist/news.json", import.meta.url), "utf8"));
const sources = verifyEdition(edition);
const defaults = { query: "", category: "", source: "", order: "newest" };

const mobileFiles = ["index.html", "assets/app.mjs", "assets/model.mjs", "assets/style.css",
    "assets/theme.js", "assets/cover-casares.webp", "assets/favicon.ico"];

test("the initial mobile resources fit 300 KiB for demo and representative public snapshots", () => {
  const files = Object.fromEntries(mobileFiles.map(name => [name, statSync(new URL(`../dist/${name}`, import.meta.url)).size]));
  const counts = { demo: statSync(new URL("../dist/news.json", import.meta.url)).size };
  for (const size of [34, 41]) {
    const publicEdition = {
      ...edition,
      sources: edition.sources.map(({ id, name, url }) => ({ id, name, url })),
      articles: Array.from({ length: size }, (_, index) => {
        const item = edition.articles[index % edition.articles.length];
        const url = new URL(item.url);
        url.pathname = `${url.pathname.replace(/\/$/, "")}-muestra-${index + 1}/`;
        return { ...item, url: url.href, id: index.toString(16).padStart(64, "0"),
          via: new URL("/feed/", item.url).href };
      }),
      deployment: { commit: "a".repeat(40), digest: "a".repeat(64),
        hasLive: true, publishedAt: "2026-12-04T21:40:10Z" },
    };
    verifyEdition(publicEdition);
    counts[`${size} headlines`] = Buffer.byteLength(JSON.stringify(publicEdition) + "\n");
  }
  for (const [fixture, bytes] of Object.entries(counts)) {
    const total = Object.values(files).reduce((sum, size) => sum + size, bytes);
    assert.ok(total <= 300 * 1024, `Mobile ${fixture} uses ${total} bytes: ${JSON.stringify(files)}, news.json: ${bytes}`);
  }
});

test("desktop desks account for every record, with chronological order inside each desk", () => {
  const cases = [0, 1, 2, 4, 5, 6, 17, 150].map(size => Array.from({ length: size }, (_, index) => ({
    id: String(index), url: `https://example.test/${index}`,
    category: ["Educación", "General", "Deportes", "Comunidad", "Cultura", "Salud", "Campo", "Municipio", "Futura"][index % 9],
  })));
  for (const items of [...cases, edition.articles, cases.at(-1).map(item => ({ ...item, category: "Futura" }))]) {
    const { lead, central, desks } = partitionEdition(items);
    assert.equal(lead, items[0]);
    assert.deepEqual(central, items.slice(1, 5));
    const presented = [...(lead ? [lead] : []), ...central, ...desks.flatMap(desk => desk.articles)];
    assert.equal(presented.length, items.length);
    assert.deepEqual(new Set(presented.map(item => `${item.id} ${item.url}`)), new Set(items.map(item => `${item.id} ${item.url}`)));
    for (const { id, articles } of desks) {
      assert.deepEqual(articles, items.filter(item => articles.includes(item)));
      if (articles.some(item => ["General", "Futura"].includes(item.category))) assert.equal(id, "city");
    }
  }
});

test("desktop dates distinguish local midnight, a different year and dates without a time", () => {
  const now = Date.parse("2027-01-01T03:00:00Z");
  assert.equal(desktopDate("2027-01-01T02:50:00Z", now).label, "31 dic 2026 · 23:50");
  assert.equal(desktopDate("2027-01-01T03:00:00Z", now).label, "1 ene · 00:00");
  assert.equal(desktopDate("2027-01-01", now).label, "1 ene");
  assert.equal(desktopDate("2024-02-29", now).label, "29 feb 2024");
  assert.match(desktopDate("2027-01-01T02:50:00Z", now).full, /31 de diciembre de 2026 · 23:50 h/);
});

test("the built site uses the single local Casares cover", () => {
  const assets = new URL("../dist/assets/", import.meta.url);
  assert.deepEqual(readdirSync(assets).filter(file => /\.(?:jpg|png|webp)$/i.test(file)), ["cover-casares.webp"]);
  const bytes = readFileSync(new URL("cover-casares.webp", assets));
  assert.equal(bytes.toString("ascii", 0, 4), "RIFF");
  assert.equal(bytes.toString("ascii", 8, 12), "WEBP");
  const html = readFileSync(new URL("../dist/index.html", import.meta.url), "utf8");
  assert.deepEqual([...html.matchAll(/<img\b[^>]*\sdata-src="([^"]+)"/g)].map(match => match[1]), ["assets/cover-casares.webp"]);
  assert.doesNotMatch(html, /<img\b[^>]*\ssrc="/);
  assert.match(html, /<figcaption>Ilustración editorial · Carlos Casares al atardecer\.<\/figcaption>/);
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

test("section filter options contain the same articles that each section can display", () => {
  const city = sectionArticles(edition.articles, "ciudad");
  assert.ok(city.some(article => article.category === "Educación"));
  assert.ok(city.every(article => !["Cultura", "Deportes"].includes(article.category)));
  for (const section of ["ciudad", "cultura", "deportes"]) {
    const articles = sectionArticles(edition.articles, section);
    assert.ok(articles.length > 0);
    assert.deepEqual(filterArticles(edition.articles, sources, { ...defaults, section }), articles);
    for (const category of new Set(articles.map(article => article.category))) {
      assert.ok(filterArticles(edition.articles, sources, { ...defaults, section, category }).length > 0);
    }
  }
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
  refreshed.sources[0].status = "partial";
  verifyEdition(refreshed);
  assert.equal(readingKey(refreshed), readingKey(edition));
  refreshed.articles.unshift({
    ...edition.articles[0], id: "f".repeat(64), published: "2026-12-03",
  });
  assert.notEqual(readingKey(refreshed), readingKey(edition));
});

test("a refresh only announces changes to the displayed agenda", () => {
  const refreshed = structuredClone(edition);
  refreshed.events.reverse();
  refreshed.events[0].verified = "2026-12-04";
  assert.equal(readingKey(refreshed), readingKey(edition));
  refreshed.events[0].status = "cancelled";
  assert.notEqual(readingKey(refreshed), readingKey(edition));
});

test("the browser favicon has compact tab-sized ICO frames", () => {
  const bytes = readFileSync(new URL("../dist/assets/favicon.ico", import.meta.url));
  assert.equal(bytes.readUInt16LE(0), 0);
  assert.equal(bytes.readUInt16LE(2), 1);
  assert.equal(bytes.readUInt16LE(4), 2);
  assert.deepEqual([bytes[6], bytes[22]], [16, 32]);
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
  assert.deepEqual(json[0]["schema:publisher"], { "@id": sources.get(item.source).url });
  assert.equal(json[0]["schema:creator"], undefined);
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

test("RDF distinguishes the Ruta5 publisher from the editorial channel", () => {
  const ruta5 = "https://noticiasruta5.com/";
  const channel = "https://noticiasruta5.com/seccion/carlos-casares/";
  const article = edition.articles.find(item => item.source === "ruta5");
  const item = { ...article, via: channel };
  const nodes = JSON.parse(serialize("jsonld", [item], sources))["@graph"];
  const headline = nodes.find(node => node["@id"] === article.url);
  assert.deepEqual(headline["schema:publisher"], { "@id": ruta5 });
  assert.equal(headline["schema:creator"], undefined);
  assert.equal(nodes.find(node => node["prov:wasDerivedFrom"])["prov:wasDerivedFrom"]["@id"], channel);
  assert.ok(nodes.some(node => node["@id"] === ruta5 && node["@type"] === "schema:NewsMediaOrganization"));
  const triples = serialize("nt", [item], sources);
  assert.ok(triples.includes("<https://schema.org/publisher> <https://noticiasruta5.com/>"));
  assert.ok(triples.includes("<http://www.w3.org/ns/prov#wasDerivedFrom> <" + channel + ">"));
});
