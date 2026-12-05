import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { chromium, webkit } from "playwright";
import { relatedArticles, selectLead, verifyEdition } from "../site/assets/model.mjs";

const liveRoot = process.env.CASARES_LIVE_DIST;
const smokeOnly = process.env.CASARES_SMOKE_ONLY === "1";
const publishedUrl = process.env.CASARES_PUBLIC_URL;
const expectedManifest = process.env.CASARES_MANIFEST_SHA;
assert.ok(!smokeOnly || liveRoot, "CASARES_SMOKE_ONLY requires the packaged directory in CASARES_LIVE_DIST");
if (publishedUrl) {
  assert.equal(publishedUrl, "https://lgblissed.github.io/casares-news-revival/");
  assert.ok(smokeOnly && expectedManifest, "Public smoke requires the sealed package and its trusted manifest SHA");
}
const edition = smokeOnly ? null : JSON.parse(await readFile(new URL("../dist/news.json", import.meta.url), "utf8"));
const snapshots = resolve(process.env.CASARES_SCREENSHOTS || ".preview/screenshots");
const stories = "#list .story";
const featured = "#lead :is(h2, h3) a";
const serviceLinks = [
  ["Consultar farmacias de turno", "https://colfarma.org.ar/contacto-filiales/#:~:text=CARLOS%20CASARES"],
  ["Hospital Municipal Julio F. Ramos", "https://casares.gob.ar/hospital/"],
  ["Recolección de residuos", "https://casares.gob.ar/recoleccion/"],
  ["Trámites municipales", "https://casares.gob.ar/tramites/"],
  ["Teléfonos útiles", "https://casares.gob.ar/telefonos-utiles/"],
  ["Boletín Oficial Municipal", "https://boletin.casares.gob.ar/boletin-oficial/index.php"],
  ["Gobierno Abierto", "https://gobabierto.ar/carloscasares/"],
];
const frozenTime = new Date("2026-12-03T12:00:00-03:00");
const leadFor = articles => selectLead(articles, relatedArticles(articles));
const downloads = resolve(snapshots, "downloads");
if (!smokeOnly) await mkdir(downloads, { recursive: true });
const axePath = smokeOnly ? null : createRequire(import.meta.url).resolve("axe-core/axe.min.js");
const baselineRoot = process.env.CASARES_BASELINE_SITE;
const packaged = liveRoot ? await readPublicEdition() : null;

const extensions = { html: "text/html", mjs: "text/javascript", js: "text/javascript", css: "text/css",
  json: "application/json", webp: "image/webp", ico: "image/x-icon" };
const files = new Map([
  ["", "dist/index.html"], ["index.html", "dist/index.html"], ["news.json", "dist/news.json"],
  ["assets/style.css", "dist/assets/style.css"], ["assets/theme.js", "dist/assets/theme.js"],
  ["assets/app.mjs", "dist/assets/app.mjs"], ["assets/model.mjs", "dist/assets/model.mjs"],
  ["assets/desktop.mjs", "dist/assets/desktop.mjs"], ["assets/desktop.css", "dist/assets/desktop.css"],
  ["assets/semantic.mjs", "dist/assets/semantic.mjs"], ["assets/cover-casares.webp", "dist/assets/cover-casares.webp"],
  ["assets/cover-casares-mobile.webp", "dist/assets/cover-casares-mobile.webp"],
  ["assets/favicon.ico", "dist/assets/favicon.ico"], ["legacy", "tests/fixtures/historical.html"],
]);
const server = createServer(async (request, response) => {
  const relative = request.url.replace(/^\/(demo|casares-news-revival|baseline)\//, "");
  const asset = files.get(relative);
  let path = asset;
  if (request.url.startsWith("/casares-news-revival/")) {
    path = liveRoot && asset?.startsWith("dist/") && resolve(liveRoot, asset.slice(5));
  }
  if (request.url.startsWith("/baseline/") && relative !== "news.json") {
    path = baselineRoot && asset?.startsWith("dist/") && resolve(baselineRoot, asset.slice(5));
  }
  if (!path) {
    response.writeHead(404).end();
    return;
  }
  try {
    const type = extensions[path.split(".").at(-1)];
    const body = await readFile(path);
    response.writeHead(200, { "Content-Type": type }).end(body);
  } catch {
    response.writeHead(500).end();
  }
});
await new Promise(resolveReady => server.listen(0, "127.0.0.1", resolveReady));
const url = `http://127.0.0.1:${server.address().port}/demo/`;
const publicSite = publishedUrl || new URL("../casares-news-revival/", url).href;
let browser;

async function firstScreen(page) {
  return page.evaluate(() => {
    const nav = document.querySelector(".sections");
    const docked = getComputedStyle(nav).position === "fixed";
    const visibleHeight = window.visualViewport?.height ?? innerHeight;
    const limit = Math.min(visibleHeight, docked ? nav.getBoundingClientRect().top : visibleHeight);
    const box = element => {
      if (!element?.getClientRects().length) return null;
      const { top, bottom } = element.getBoundingClientRect();
      return { top, bottom, fits: top >= 0 && bottom <= limit };
    };
    const headings = [...document.querySelectorAll("#lead :is(h2, h3), #list h3")]
      .map(box).filter(Boolean);
    const featuredHeadline = box(document.querySelector("#lead :is(h2, h3)"));
    const firstListHeadline = box(document.querySelector("#list h3"));
    return {
      viewport: { width: innerWidth, height: innerHeight, visibleHeight, scrollWidth: document.documentElement.scrollWidth },
      theme: document.documentElement.dataset.theme,
      dockTop: docked ? nav.getBoundingClientRect().top : null,
      visibleBottom: limit,
      firstHeadlineY: headings[0]?.top ?? -1,
      firstCardY: box(document.querySelector("#list .story"))?.top ?? -1,
      visibleHeadlines: headings.filter(heading => heading.fits).length,
      featuredHeadline,
      firstListHeadline,
      introduction: Object.fromEntries([
        ["header", "header.container"], ["section", "#noticias .section-heading"],
        ["filters", "#filters"], ["categories", "#category-rail"],
        ["overview", "#edition-overview"], ["cover", "#cover"],
      ].map(([label, selector]) => [label, box(document.querySelector(selector))])),
      contentVisibleByMs: performance.now(),
      imageRequests: performance.getEntriesByType("resource").filter(entry => entry.name.endsWith(".webp")).length,
      encodedBodyBytes: [...performance.getEntriesByType("navigation"), ...performance.getEntriesByType("resource")]
        .reduce((sum, entry) => sum + entry.encodedBodySize, 0),
    };
  });
}

function viewportDiagnostic(label, metrics) {
  const { width, height } = metrics.viewport;
  return `${label} ${width}×${height} ${metrics.theme}: ${JSON.stringify(metrics)}`;
}

function assertFirstScreen(label, metrics, minimum) {
  const diagnostic = viewportDiagnostic(label, metrics);
  assert.ok(metrics.firstHeadlineY >= 0 && metrics.firstHeadlineY < metrics.viewport.height - 76,
    `The first headline must start above the bottom control area. ${diagnostic}`);
  assert.ok(metrics.visibleHeadlines >= minimum,
    `Expected at least ${minimum} complete headline(s) above the dock. ${diagnostic}`);
  assert.ok(metrics.featuredHeadline?.fits, `The complete cover headline must be above the dock. ${diagnostic}`);
  const { width, height } = metrics.viewport;
  if (width <= 360 && height <= 620 && height > width) {
    assert.ok(metrics.featuredHeadline.bottom <= metrics.visibleBottom - 10,
      `The cover headline needs 10 CSS px of clearance above the dock. ${diagnostic}`);
  }
  if (minimum === 2) {
    assert.ok(metrics.firstListHeadline?.fits, `The first list headline must also be above the dock. ${diagnostic}`);
  }
}

async function auditPage(page, label) {
  const results = await page.evaluate(async () => {
    await document.fonts.ready;
    const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
    const result = await window.axe.run(document, { runOnly: { type: "tag", values: tags } });
    return { violations: result.violations, incomplete: result.incomplete };
  });
  await writeFile(resolve(snapshots, `${label}-accessibility.json`), JSON.stringify(results, null, 2));
  return results.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) }));
}

async function measurePage(label, options) {
  const page = await browser.newPage(options);
  await page.addInitScript({ path: axePath });
  await page.addInitScript(() => {
    window.readinessMetrics = { lcpMs: null, layoutShiftSum: 0 };
    const types = PerformanceObserver.supportedEntryTypes;
    if (types.includes("largest-contentful-paint")) new PerformanceObserver(list => {
      for (const entry of list.getEntries()) window.readinessMetrics.lcpMs = entry.startTime;
    }).observe({ type: "largest-contentful-paint", buffered: true });
    if (types.includes("layout-shift")) new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        if (!entry.hadRecentInput) window.readinessMetrics.layoutShiftSum += entry.value;
      }
    }).observe({ type: "layout-shift", buffered: true });
  });
  const requests = [];
  const problems = [];
  page.on("request", request => requests.push(request.url()));
  page.on("response", response => { if (!response.ok()) problems.push(response.url()); });
  page.on("pageerror", error => problems.push(error.message));
  await page.goto(url);
  await page.locator(stories).first().waitFor();
  const initial = await firstScreen(page);
  await page.waitForFunction(() => Boolean(document.querySelector(".cover img").currentSrc));
  const artwork = await page.locator(".cover img").evaluate(async image => {
    await image.decode();
    return { width: image.naturalWidth, height: image.naturalHeight, alt: image.alt, url: image.currentSrc };
  });
  if (options.isMobile) {
    const diagnostic = viewportDiagnostic(label, initial);
    assert.equal(await page.locator(".cover img").getAttribute("loading"), "eager", diagnostic);
    assert.equal(await page.locator(".cover img").evaluate(image => getComputedStyle(image).objectFit), "cover", diagnostic);
  }
  await page.screenshot({ path: resolve(snapshots, `${label}-first-screen.png`) });
  assert.ok(Math.abs(artwork.width / artwork.height - 16 / 9) < 0.03);
  assert.match(artwork.alt, /Carlos Casares/);
  const cover = options.isMobile ? "cover-casares-mobile.webp" : "cover-casares.webp";
  assert.equal(artwork.url, new URL(`assets/${cover}`, url).href);
  assert.deepEqual([...new Set(requests.filter(path => /cover-casares(?:-mobile)?\.webp$/.test(path)))], [artwork.url]);
  assert.match(await page.locator(".cover figcaption").textContent(), /ChatGPT.*Lautaro Grondona/u);
  const metrics = await page.evaluate(async () => {
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const nav = performance.getEntriesByType("navigation")[0];
    const transfers = [nav, ...performance.getEntriesByType("resource")];
    return {
      ...window.readinessMetrics,
      viewport: { width: innerWidth, height: innerHeight },
      domContentLoadedMs: nav.domContentLoadedEventEnd,
      loadMs: nav.loadEventEnd,
      editionVisibleByMs: performance.now(),
      encodedBodyBytes: transfers.reduce((sum, entry) => sum + entry.encodedBodySize, 0),
      resources: transfers.map(({ name, encodedBodySize }) => ({ name, encodedBodySize })),
    };
  });
  metrics.requests = requests;
  metrics.errors = problems;
  metrics.firstScreen = initial;
  metrics.chromium = browser.version();
  await writeFile(resolve(snapshots, `${label}-performance.json`), JSON.stringify(metrics, null, 2));
  await page.screenshot({ path: resolve(snapshots, `${label}.png`), fullPage: true });
  if (options.isMobile) assertFirstScreen(label, initial, 2);
  const violations = await auditPage(page, label);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true,
    viewportDiagnostic(label, initial));
  await page.close();
  assert.deepEqual(problems, []);
  assert.ok(requests.every(request => request.startsWith(url)), "unexpected third-party request");
  assert.deepEqual(requests.filter(value => /\.(?:jpg|webp)$/.test(value)), [artwork.url]);
  const initialAssets = requests.map(value => new URL(value).pathname.split("/").at(-1));
  const desktopAssets = initialAssets.filter(name => ["desktop.css", "desktop.mjs"].includes(name));
  assert.deepEqual(desktopAssets.sort(), options.isMobile ? [] : ["desktop.css", "desktop.mjs"],
    viewportDiagnostic(`${label} desktop asset requests`, initial));
  assert.ok(!initialAssets.includes("semantic.mjs"), `${label} loaded the export module before a download`);
  const limit = (options.isMobile ? 300 : 336) * 1024;
  assert.ok(metrics.encodedBodyBytes > 0 && metrics.encodedBodyBytes <= limit,
    `${viewportDiagnostic(label, initial)} payload ${metrics.encodedBodyBytes} exceeds ${limit} bytes. ${JSON.stringify(metrics.resources)}`);
  return violations;
}

async function verifyResponsiveMatrix(variant = "demo") {
  const viewports = [[320, 568], [360, 640], [375, 667], [390, 844], [412, 732], [430, 932],
    [768, 1024], [1366, 768], [1920, 1080], [844, 390]];
  const results = [];
  const report = resolve(snapshots, variant === "demo" ? "responsive-matrix.json" : `responsive-matrix-${variant}.json`);
  const address = new URL(`../${variant}/`, url).href;
  const checkProfile = async (profile, options, check) => {
    const page = await browser.newPage(options);
    const row = { profile, requested: options.viewport, requestedTheme: options.colorScheme ?? "light" };
    results.push(row);
    try {
      await page.goto(address);
      await page.locator(stories).first().waitFor();
      row.metrics = await firstScreen(page);
      await check(page, row.metrics);
    } catch (error) {
      row.failure = `${profile} ${row.requested.width}×${row.requested.height} ${row.requestedTheme}: ${error.message}`;
      const { width, height } = row.requested;
      try {
        await page.screenshot({ path: resolve(snapshots, `responsive-${variant}-${profile}-${width}x${height}-${row.requestedTheme}.png`) });
      } catch (screenshotError) {
        row.screenshotError = screenshotError.message;
      }
    } finally {
      await writeFile(report, JSON.stringify(results, null, 2));
      await page.close();
    }
  };
  for (const [width, height] of viewports) {
    for (const colorScheme of ["light", "dark"]) {
      const phone = width <= 760 || height < 481;
      await checkProfile("matrix", { viewport: { width, height }, colorScheme, isMobile: phone, hasTouch: phone },
        async (page, metrics) => {
          const diagnostic = viewportDiagnostic("Responsive matrix", metrics);
          await assertTheme(page, colorScheme === "dark", true, diagnostic, variant === "baseline");
          assert.ok(metrics.viewport.scrollWidth <= metrics.viewport.width, `Horizontal document overflow. ${diagnostic}`);
          if (phone) assertFirstScreen("Responsive matrix", metrics, width === 390 && height === 844 ? 2 : 1);
          if (width !== 320) return;
          await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
          await page.getByRole("button", { name: "Filtros", exact: true }).tap();
          const magnified = viewportDiagnostic("Responsive matrix at 200% text size", await firstScreen(page));
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, magnified);
          assert.ok(await page.locator("#category").isVisible(), magnified);
          const lastSection = page.getByRole("link", { name: "Servicios", exact: true });
          await lastSection.tap();
          assert.ok(await page.locator("#servicios").isVisible(), magnified);
        });
    }
  }
  await checkProfile("narrow-pointer", { viewport: { width: 390, height: 844 }, colorScheme: "light" }, async (page, metrics) => {
    assert.equal(await page.locator(".sections").evaluate(nav => getComputedStyle(nav).position), "fixed",
      viewportDiagnostic("Narrow viewport with desktop pointer", metrics));
    assertFirstScreen("Narrow viewport with desktop pointer", metrics, 2);
  });
  await checkProfile("zoom-200-equivalent", { viewport: { width: 683, height: 450 }, deviceScaleFactor: 2 }, async (page, metrics) => {
    const diagnostic = viewportDiagnostic("200% zoom equivalent", metrics);
    assert.ok(await page.locator(featured).isVisible(), diagnostic);
    assert.ok(await page.evaluate(() => devicePixelRatio === 2 && innerWidth === 683 &&
      document.documentElement.scrollWidth <= innerWidth), diagnostic);
    await page.getByRole("navigation", { name: "Principal" }).getByRole("link", { name: "Servicios", exact: true }).press("Enter");
    assert.ok(await page.locator("#servicios").isVisible(), diagnostic);
    if (variant === "demo") await page.screenshot({ path: resolve(snapshots, "zoom-200-equivalent.png") });
  });
  const failures = results.filter(row => row.failure);
  for (const row of failures) console.error(`${variant}: ${row.failure}`);
  if (variant === "demo") {
    assert.equal(failures.length, 0, `Responsive matrix failed. Evidence: ${report}\n${failures.map(row => row.failure).join("\n")}`);
    await verifyCompactHeadlines();
  }
}

async function verifyCompactHeadlines() {
  const originalHeadline = "Entregaron certificados de la Diplomatura en Respuesta a Emergencias y Desastres";
  const cases = [
    { width: 320, height: 568, title: "Cierre de los talleres de cultura en el Centro Cultural", font: "system-ui", colorScheme: "light" },
    { width: 320, height: 568, title: originalHeadline, font: "monospace", colorScheme: "dark" },
    { width: 375, height: 568, title: originalHeadline, font: "monospace", colorScheme: "light" },
  ];
  const rows = [];
  try {
    for (const { width, height, title, font, colorScheme } of cases) {
      const page = await browser.newPage({ viewport: { width, height }, isMobile: true, hasTouch: true, colorScheme });
      try {
        const article = { ...edition.articles[0], title };
        await page.route("**/news.json", route => route.fulfill({ json: { ...edition, articles: [article] } }));
        await page.goto(url);
        const hero = page.locator(featured);
        await hero.waitFor();
        await hero.evaluate((link, family) => {
          link.closest("#lead").style.setProperty("--sans", family);
          return document.fonts.ready;
        }, font);
        const metrics = await firstScreen(page);
        rows.push({ title, font, colorScheme, metrics });
        assert.equal(await hero.textContent(), title);
        assertFirstScreen("Compact headline with an alternate font", metrics, 1);
        assert.ok(metrics.viewport.scrollWidth <= metrics.viewport.width);
        assert.ok(metrics.introduction.cover.bottom <= metrics.introduction.overview.top,
          "The compact edition overview must follow the cover visually");
        await hero.focus();
        await page.keyboard.press("Tab");
        assert.equal(await page.evaluate(() => document.activeElement?.id), "agenda-shortcut",
          "Keyboard reading order must place the edition overview after the cover");
      } finally {
        await page.close();
      }
    }
  } finally {
    await writeFile(resolve(snapshots, "compact-headlines.json"), JSON.stringify(rows, null, 2));
  }
}

async function editionCoverage(page) {
  const links = page.locator(`${featured}, ${stories} h3 a`);
  for (const summary of await page.locator(".mesa-expansion > summary").all()) {
    if (!await summary.evaluate(node => node.parentElement.open)) await summary.click();
  }
  const more = page.getByRole("button", { name: "Mostrar más noticias", exact: true });
  while (await more.isVisible()) {
    const previous = await links.count();
    await more.click();
    assert.ok(await links.count() > previous && await links.count() <= edition.articles.length);
  }
  return links.evaluateAll(items => items.map(item => ({ href: item.href, id: item.closest("article").dataset.articleId })));
}

async function loadComparablePage(path, settings) {
  const page = await browser.newPage(settings);
  await page.clock.setFixedTime(frozenTime);
  await page.goto(new URL(`../${path}/`, url).href);
  await page.locator(stories).first().waitFor();
  return page;
}

async function assertServiceGrid(page, selector, expectedRows) {
  const layout = await page.locator(selector).evaluate(grid => {
    const items = [...grid.children];
    return {
      links: items.map(card => [card.querySelector("h3").textContent,
        (card.matches("a") ? card : card.querySelector("h3 a")).href]),
      cards: items.map(card => card.getBoundingClientRect().toJSON()),
      width: document.documentElement.clientWidth,
      theme: document.documentElement.dataset.theme,
    };
  });
  const rows = new Map();
  const context = `${selector} ${layout.width}px ${layout.theme}: ${JSON.stringify(layout.cards)}`;
  for (const card of layout.cards) {
    const row = Math.round(card.top);
    rows.set(row, (rows.get(row) ?? 0) + 1);
  }
  assert.deepEqual(layout.links, serviceLinks, context);
  assert.deepEqual([...rows.values()], expectedRows, context);
  assert.ok(layout.cards.every(card => card.height > 0 && card.width > 0 && card.left >= 0 && card.right <= layout.width),
    context);
}

async function captureMobileSurfaces(page, prefix) {
  const capture = (name, locator) => locator.screenshot({ path: resolve(snapshots, `${prefix}-${name}.png`) });
  await page.locator("#cover img").scrollIntoViewIfNeeded();
  await page.waitForFunction(() => Boolean(document.querySelector("#cover img").currentSrc));
  await page.locator("#cover img").evaluate(image => image.decode());
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: resolve(snapshots, `${prefix}-introduccion.png`) });
  await capture("portada", page.locator("#cover"));
  await capture("lectura", page.locator("#list"));
  const toggle = page.locator("#filter-toggle");
  if (await toggle.isVisible()) await toggle.click();
  await capture("filtros", page.locator("#filters"));
  if (await toggle.isVisible()) await toggle.click();
  const nav = page.getByRole("navigation", { name: "Principal", exact: true });
  await capture("navegacion", nav);
  await nav.getByRole("link", { name: "Agenda", exact: true }).click();
  await capture("agenda", page.locator("#agenda"));
  await nav.getByRole("link", { name: "Servicios", exact: true }).click();
  await assertServiceGrid(page, "#servicios .service-list", [1, 1, 1, 1, 1, 1, 1]);
  await capture("servicios", page.locator("#servicios"));
  await capture("pie", page.locator("footer"));
}

async function verifyCoverageAndCapture() {
  const expected = edition.articles.map(({ id, url: href }) => ({ id, href }));
  const leadId = leadFor(edition.articles)?.id;
  const expectedCandidate = [...expected.filter(item => item.id === leadId), ...expected.filter(item => item.id !== leadId)];
  const metrics = {};
  for (const colorScheme of ["light", "dark"]) {
    const settings = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, colorScheme };
    const candidate = await loadComparablePage("demo", settings);
    const beforeInteraction = async page => {
      await page.locator("#cover img").evaluate(image => image.decode());
      return page.screenshot();
    };
    const candidateIntro = await beforeInteraction(candidate);
    metrics[`mobile-${colorScheme}-candidate`] = await firstScreen(candidate);
    await captureMobileSurfaces(candidate, `mobile-${colorScheme}-candidate`);
    await candidate.goto(url);
    await candidate.locator(stories).first().waitFor();
    assert.deepEqual(await editionCoverage(candidate), expectedCandidate);
    await candidate.close();

    if (!baselineRoot) continue;
    const baseline = await loadComparablePage("baseline", settings);
    const baselineIntro = await beforeInteraction(baseline);
    metrics[`mobile-${colorScheme}-baseline`] = await firstScreen(baseline);
    await captureMobileSurfaces(baseline, `mobile-${colorScheme}-baseline`);
    await baseline.goto(new URL("../baseline/", url).href);
    await baseline.locator(stories).first().waitFor();
    const oldCoverage = await editionCoverage(baseline);
    assert.deepEqual(oldCoverage.map(item => item.href), expected.map(item => item.href));
    assert.ok(baselineIntro.equals(candidateIntro), `mobile introduction pixels differ at 390×844 in ${colorScheme}`);
    await baseline.close();
  }
  if (baselineRoot) {
    for (const [width, height] of [[320, 568], [360, 640], [375, 667], [412, 732], [430, 932], [844, 390]]) {
      for (const colorScheme of ["light", "dark"]) {
        const settings = { viewport: { width, height }, isMobile: true, hasTouch: true, colorScheme };
        const capture = async path => {
          const page = await loadComparablePage(path, settings);
          await page.locator("#cover img").evaluate(image => image.decode());
          const metrics = await firstScreen(page);
          const image = await page.screenshot({ path: resolve(snapshots, `mobile-${width}x${height}-${colorScheme}-${path}.png`) });
          await page.close();
          return { image, metrics };
        };
        const previous = await capture("baseline");
        const candidate = await capture("demo");
        assert.ok(previous.image.equals(candidate.image), viewportDiagnostic("Mobile pixels differ", candidate.metrics));
      }
    }
    for (const colorScheme of ["light", "dark"]) {
      const settings = { viewport: { width: 1366, height: 900 }, colorScheme };
      const capture = async path => {
        const page = await loadComparablePage(path, settings);
        await page.locator("#cover img").evaluate(image => image.decode());
        await page.screenshot({ path: resolve(snapshots, `desktop-${colorScheme}-${path}.png`), fullPage: true });
        await page.close();
      };
      await capture("baseline");
      await capture("demo");
    }
  }
  await writeFile(resolve(snapshots, "comparison.json"), JSON.stringify({ articleCount: expected.length, metrics }, null, 2));
}

async function measureSlowConnection() {
  if (browser.browserType().name() !== "chromium") return;
  const results = {};
  for (const name of baselineRoot ? ["baseline", "demo"] : ["demo"]) {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const session = await page.context().newCDPSession(page);
    await session.send("Network.enable");
    await session.send("Network.setCacheDisabled", { cacheDisabled: true });
    await session.send("Network.emulateNetworkConditions", { offline: false, latency: 150,
      downloadThroughput: 200_000, uploadThroughput: 90_000, connectionType: "cellular3g" });
    await session.send("Emulation.setCPUThrottlingRate", { rate: 4 });
    await page.goto(new URL(`../${name}/`, url).href, { waitUntil: "domcontentloaded" });
    await page.locator(stories).first().waitFor();
    const firstPaint = await firstScreen(page);
    const filterMs = await page.evaluate(async () => {
      const search = document.querySelector("#search");
      const started = performance.now();
      search.value = "futbol";
      search.dispatchEvent(new Event("input", { bubbles: true }));
      await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      return performance.now() - started;
    });
    results[name] = { ...firstPaint, filterToPaintMs: filterMs };
    await page.close();
  }
  await writeFile(resolve(snapshots, "slow-connection.json"), JSON.stringify({
    latencyMs: 150, downloadBytesPerSecond: 200_000, uploadBytesPerSecond: 90_000, cpuSlowdown: 4, results,
  }, null, 2));
}

async function assertTheme(page, dark, withCards = true, diagnostic, baseline = false) {
  const button = page.getByRole("button", { name: "Modo oscuro", exact: true });
  const colors = await page.evaluate(selector => {
    const body = getComputedStyle(document.body);
    const desktop = document.documentElement.classList.contains("desktop-layout");
    const card = document.querySelector(desktop ? ".wire-card + .wire-card" : selector);
    const styles = card ? getComputedStyle(card) : null;
    return {
      mobile: getComputedStyle(document.querySelector(".sections")).position === "fixed",
      background: body.backgroundColor,
      text: body.color,
      card: styles && { background: styles.backgroundColor, text: styles.color,
        border: desktop ? styles.borderLeftColor : styles.borderBottomColor },
    };
  }, stories);
  const palettes = {
    mobileLight: { background: "rgb(251, 248, 239)", text: "rgb(31, 36, 25)", border: "rgb(223, 213, 186)" },
    mobileDark: { background: "rgb(19, 22, 16)", text: "rgb(243, 239, 223)", border: "rgb(49, 56, 39)" },
    desktopLight: { background: "rgb(249, 248, 243)", text: "rgb(22, 30, 25)", border: "rgb(216, 222, 213)" },
    desktopDark: { background: "rgb(16, 20, 17)", text: "rgb(238, 243, 239)", border: "rgb(39, 52, 44)" },
    baselineLight: { background: "rgb(255, 255, 255)", text: "rgb(21, 28, 25)", border: "rgb(223, 227, 223)" },
    baselineDark: { background: "rgb(17, 28, 25)", text: "rgb(238, 244, 238)", border: "rgb(58, 77, 68)" },
  };
  const palette = palettes[`${colors.mobile ? "mobile" : baseline ? "baseline" : "desktop"}${dark ? "Dark" : "Light"}`];
  assert.equal(await button.getAttribute("aria-pressed"), String(dark), diagnostic);
  assert.equal(colors.background, palette.background, diagnostic);
  assert.equal(colors.text, palette.text, diagnostic);
  if (withCards) {
    assert.deepEqual(colors.card, { background: "rgba(0, 0, 0, 0)", text: palette.text, border: palette.border }, diagnostic);
  }
}

async function verifyThemeWithoutNews() {
  for (const withSession of [true, false]) {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true,
      hasTouch: true, colorScheme: "dark" });
    await page.addInitScript(session => {
      const unavailable = { configurable: true, get() { throw new DOMException("Storage blocked", "SecurityError"); } };
      Object.defineProperty(window, "localStorage", unavailable);
      if (!session) Object.defineProperty(window, "sessionStorage", unavailable);
      const match = window.matchMedia.bind(window);
      window.matchMedia = query => {
        const result = match(query);
        return { get matches() { return result.matches; }, addListener(callback) { result.addListener(callback); } };
      };
    }, withSession);
    await page.route("**/assets/app.mjs", route => route.abort());
    await page.goto(url);
    const button = page.getByRole("button", { name: "Modo oscuro", exact: true });
    await assertTheme(page, true, false);
    await button.tap();
    await assertTheme(page, false, false);
    if (withSession) {
      await page.reload();
      await assertTheme(page, false, false);
    }
    await button.tap();
    await assertTheme(page, true, false);
    await page.close();
  }
}

async function verifyDesktopBootstrap() {
  const desktop = { viewport: { width: 1365, height: 768 } };
  const noScript = await browser.newPage({ ...desktop, javaScriptEnabled: false });
  try {
    await noScript.goto(url);
    assert.ok(await noScript.getByText(/Activá JavaScript para consultar la edición/).isVisible());
    assert.ok(await noScript.getByRole("navigation", { name: "Principal" }).isVisible());
  } finally { await noScript.close(); }

  for (const asset of ["desktop.css", "desktop.mjs"]) {
    const page = await browser.newPage(desktop);
    try {
      await page.route(`**/assets/${asset}`, route => route.abort());
      await page.goto(url);
      await page.locator(stories).first().waitFor();
      assert.equal(await page.locator(".desktop-layout").count(), 0, `${asset} must fall back gracefully`);
      assert.ok(await page.getByRole("navigation", { name: "Principal" }).isVisible());
    } finally { await page.close(); }
  }

  const page = await browser.newPage(desktop);
  let releaseModule;
  const moduleHeld = new Promise(release => { releaseModule = release; });
  const requests = [];
  page.on("request", request => {
    if (/\/desktop\.(css|mjs)$/.test(request.url())) requests.push(new URL(request.url()).pathname.split("/").at(-1));
  });
  try {
    await page.route("**/assets/desktop.mjs", async route => { await moduleHeld; await route.continue(); });
    await page.goto(url, { waitUntil: "commit" });
    await page.waitForFunction(() => document.getElementById("desktop-style")?.sheet && document.querySelector("header"));
    assert.equal(await page.locator("header").evaluate(el => getComputedStyle(el).position), "sticky");
    await page.setViewportSize({ width: 390, height: 844 });
    releaseModule();
    await page.locator(stories).first().waitFor();
    assert.equal(await page.locator(".desktop-layout").count(), 0, "mobile before desktop startup must not keep a desktop shell");
    await page.setViewportSize(desktop.viewport);
    await page.locator(".desktop-layout .wire-card").first().waitFor();
    assert.deepEqual(requests.sort(), ["desktop.css", "desktop.mjs"], "breakpoint changes must reuse the desktop assets");
  } finally {
    releaseModule();
    await page.close();
  }
}

async function verifyMobileReading() {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true,
    hasTouch: true, colorScheme: "light" });
  await page.clock.setFixedTime(frozenTime);
  let incoming = structuredClone(edition);
  const education = incoming.articles.find(article => !["Deportes", "Cultura"].includes(article.category));
  education.category = "Educación";
  await page.addInitScript(() => {
    Object.defineProperty(AbortSignal, "timeout", { value: undefined, configurable: true });
  });
  await page.route("**/news.json", route => route.fulfill({ json: incoming }));
  await page.goto(url);
  await page.locator(stories).first().waitFor();
  const dock = page.getByRole("navigation", { name: "Principal", exact: true });
  for (const width of [320, 390, 540]) {
    await page.setViewportSize({ width, height: 660 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.equal(await dock.evaluate(nav => getComputedStyle(nav).position), "fixed");
    assert.equal(await dock.getByRole("link").count(), 6);
    assert.ok(await dock.getByRole("link").evaluateAll(links => links.every(link => {
      const box = link.getBoundingClientRect();
      return box.height >= 44 && box.width >= 44 && box.bottom <= innerHeight + 1;
    })));
  }
  await page.setViewportSize({ width: 390, height: 740 });
  const search = page.getByRole("searchbox", { name: "Buscar titulares", exact: true });
  const filters = page.getByRole("button", { name: "Filtros", exact: true });
  const categoryRail = page.getByRole("group", { name: "Categorías", exact: true });
  const hero = page.locator("#lead h3 a");
  const homeLead = leadFor(edition.articles);
  assert.equal(await hero.getAttribute("href"), homeLead.url);
  assert.equal(await page.locator("#edition-articles").textContent(), String(edition.articles.length));
  assert.equal(await page.locator("#edition-sources").textContent(), String(new Set(edition.articles.map(article => article.source)).size));
  const upcomingCount = Number(await page.locator("#edition-events").textContent());
  await page.locator("#agenda-shortcut").tap();
  assert.equal(await page.locator("#agenda-period").inputValue(), "upcoming");
  assert.equal(await page.locator("#events article").count(), upcomingCount);
  await page.goBack();
  assert.equal(await filters.getAttribute("aria-expanded"), "false");
  assert.equal(await page.locator("#category").isVisible(), false);
  assert.ok(await page.evaluate(() => {
    const box = selector => document.querySelector(selector).getBoundingClientRect();
    return box("#category-rail").bottom <= box("#edition-overview").top &&
      box("#cover").bottom <= box("#list").top;
  }));
  await categoryRail.getByRole("button", { name: "Deportes", exact: true }).tap();
  assert.equal(await page.locator("#category").inputValue(), "Deportes");
  assert.equal(await page.locator("#cover").isVisible(), false);
  assert.equal(await page.locator("#edition-overview").isVisible(), false);
  await categoryRail.getByRole("button", { name: "Todas", exact: true }).tap();
  assert.equal(await page.locator("#category").inputValue(), "");
  assert.ok(await hero.isVisible());
  assert.equal(await search.evaluate(input => getComputedStyle(input).fontSize), "16px");
  await search.tap();
  assert.equal(await dock.isVisible(), false);
  await search.fill("futbol agropecuario");
  await search.press("Enter");
  assert.equal(await dock.isVisible(), true);
  await filters.tap();
  await page.locator("#category").selectOption("Deportes");
  assert.equal(await categoryRail.getByRole("button", { name: "Deportes", exact: true }).getAttribute("aria-pressed"), "true");
  await page.locator("#source").selectOption("casares-hoy");
  assert.equal(await page.locator(stories).count(), 1);
  await page.getByRole("button", { name: "Limpiar búsqueda y filtros", exact: true }).tap();
  assert.equal(await search.inputValue(), "");
  assert.equal(await page.locator("#source").inputValue(), "");
  assert.equal(await page.locator(stories).count(), 6);
  assert.equal(await hero.getAttribute("href"), homeLead.url);
  assert.equal(await page.locator(`${stories} h3 a`).first().getAttribute("href"), edition.articles.find(item => item.id !== homeLead.id).url);
  const date = page.locator("#lead time");
  assert.equal(await date.getAttribute("datetime"), homeLead.published);
  assert.match(await date.getAttribute("title"), /2026/);
  assert.equal(await page.locator(stories).first().getByRole("link").count(), 1);
  const articleUrl = await hero.getAttribute("href");
  await page.route(articleUrl, route => route.fulfill({ contentType: "text/html", body: "Medio original · fixture" }));
  await page.locator("#cover").tap({ position: { x: 12, y: 12 } });
  await page.waitForURL(articleUrl);
  await page.goBack();
  await page.locator(stories).first().waitFor();

  await dock.getByRole("link", { name: "Ciudad", exact: true }).tap();
  await filters.tap();
  assert.equal(await page.locator('#category option[value="Deportes"]').count(), 0);
  await page.locator("#category").selectOption("Educación");
  assert.ok(await page.locator(stories).count() >= 1);
  await dock.getByRole("link", { name: "Cultura", exact: true }).tap();
  assert.equal(await page.evaluate(() => document.activeElement.id), "news-heading");
  assert.equal(await page.locator("#news-heading").textContent(), "Cultura");
  await filters.tap();
  assert.equal(await page.locator("#category").isVisible(), false);
  await search.fill("agenda de cultura");
  await page.goBack();
  assert.equal(await page.locator("#category").inputValue(), "Educación");
  assert.equal(await page.locator("#category").isVisible(), true);
  assert.equal(await categoryRail.getByRole("button", { name: "Educación", exact: true }).getAttribute("aria-pressed"), "true");
  await page.goForward();
  assert.equal(await page.locator("#news-heading").textContent(), "Cultura");
  assert.equal(await search.inputValue(), "agenda de cultura");
  assert.equal(await filters.getAttribute("aria-expanded"), "true");
  await page.goBack();
  assert.equal(await page.locator("#category").inputValue(), "Educación");

  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await dock.getByRole("link", { name: "Cultura", exact: true }).tap();
  assert.equal(await page.locator("#news-heading").textContent(), "Cultura");
  assert.equal(await dock.getByRole("link", { name: "Cultura", exact: true }).getAttribute("aria-current"), "page");
  assert.ok(await page.locator("#noticias").evaluate(section => {
    const top = section.getBoundingClientRect().top;
    return top >= -3 && top < innerHeight / 2;
  }));
  await dock.getByRole("link", { name: "Últimas", exact: true }).tap();
  await page.getByRole("button", { name: "Mostrar más noticias", exact: true }).tap();
  await page.locator(stories).nth(7).evaluate(card => card.scrollIntoView());
  const before = await page.locator(stories).evaluateAll(cards => {
    const first = cards.find(card => card.getBoundingClientRect().bottom > 0);
    return { href: first.querySelector("h3 a").href, top: first.getBoundingClientRect().top };
  });
  const inserted = {
    ...edition.articles[0], id: "e".repeat(64), title: "Nueva publicación de prueba móvil",
    url: new URL("/mobile-browser-test-only/", edition.articles[0].url).href,
    published: "2026-12-04",
  };
  incoming = { ...edition, articles: [inserted, ...edition.articles] };
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  const apply = page.getByRole("button", { name: "Ver nueva edición", exact: true });
  await apply.waitFor();
  const offset = () => page.locator(stories).evaluateAll((cards, href) =>
    cards.find(card => card.querySelector("h3 a").href === href).getBoundingClientRect().top, before.href);
  assert.ok(Math.abs(await offset() - before.top) < 3, "pending edition shifted the story");
  await apply.tap();
  assert.ok(Math.abs(await offset() - before.top) < 3, "applying the edition shifted the story");
  assert.equal(await hero.getAttribute("href"), inserted.url);
  assert.equal(await page.locator("#edition-articles").textContent(), String(incoming.articles.length));
  await page.close();
}

async function verifyEditorialPresentation() {
  const options = { locale: "es-AR", timezoneId: "America/Argentina/Buenos_Aires" };
  const desktop = await browser.newPage({ ...options, viewport: { width: 1440, height: 900 } });
  const mobile = await browser.newPage({ ...options, viewport: { width: 375, height: 812 },
    isMobile: true, hasTouch: true, deviceScaleFactor: 3 });
  try {
    for (const page of [desktop, mobile]) {
      await page.clock.setFixedTime(frozenTime);
      await page.goto(url);
      const title = page.locator(featured);
      await title.waitFor();
      assert.equal(await page.title(), "Últimas noticias · Casares News");
      assert.equal(await title.getAttribute("aria-describedby"), "external-link-note");
      assert.match(await page.locator("#external-link-note").textContent(), /Enlace externo/u);
      assert.ok(await page.locator("#lead .source-tag").evaluate(node => parseFloat(getComputedStyle(node).fontSize) >= 14));
      assert.ok(await page.locator("#lead time").evaluate(node => parseFloat(getComputedStyle(node).fontSize) >= 14));
      assert.ok(await page.locator("#lead .label").evaluate(node => parseFloat(getComputedStyle(node).fontSize) >= 13));
      await title.focus();
      await page.keyboard.press("Tab");
      assert.equal(await page.evaluate(() => document.activeElement.classList.contains("source-tag")), false);
    }
    assert.equal(await desktop.locator("#lead time").textContent(), await mobile.locator("#lead time").textContent());
    const font = await desktop.locator("#lead h2").evaluate(node => parseFloat(getComputedStyle(node).fontSize));
    assert.ok(font >= 28 && font <= 32);
    const mobileImage = await mobile.locator("#cover img").evaluate(async img => {
      await img.decode();
      return { url: img.currentSrc, width: img.naturalWidth };
    });
    assert.ok(mobileImage.url.endsWith("/assets/cover-casares-mobile.webp"));
    assert.equal(mobileImage.width, 768);
    const sourcePanel = desktop.locator("#fuentes");
    if (!await sourcePanel.evaluate(node => node.open)) await sourcePanel.locator("summary").click();
    assert.ok(await sourcePanel.locator("li a").first().isVisible());
    assert.match(await sourcePanel.locator(".source-date").first().textContent(), /Última en esta edición|Sin titulares/u);
    await mobile.locator('.sections a[data-section="agenda"]').click();
    assert.equal(await mobile.title(), "Agenda · Casares News");
    const date = mobile.getByRole("textbox", { name: "Fecha (día/mes/año)", exact: true });
    assert.equal(await date.getAttribute("placeholder"), "dd/mm/aaaa");
    await date.fill("31/02/2026");
    await date.press("Enter");
    assert.equal(await date.getAttribute("aria-invalid"), "true");
    assert.match(await mobile.locator("#agenda-count").textContent(), /fecha válida/u);
    await date.fill("19/12/2026");
    await date.press("Tab");
    assert.equal(await date.inputValue(), "19/12/2026");
    assert.equal(await date.getAttribute("aria-invalid"), "false");
    assert.match(await mobile.locator("#events").textContent(), /Antonio Vivaldi/u);
    await date.fill("");
    await date.press("Enter");
    assert.ok(await mobile.locator("#events article").count() > 1);
    assert.equal(await mobile.evaluate(() => document.documentElement.lang), "es-AR");
  } finally {
    await Promise.all([desktop.close(), mobile.close()]);
  }
}

async function verifyMobileFeatureEdges() {
  const settings = { viewport: { width: 320, height: 568 }, isMobile: true, hasTouch: true };
  const singleton = await browser.newPage(settings);
  const longTitle = "Una publicación sobre actividades culturales de Carlos Casares ".repeat(4).trim();
  const onlyArticle = { ...edition.articles[0], title: longTitle };
  await singleton.route("**/news.json", route => route.fulfill({ json: { ...edition, articles: [onlyArticle] } }));
  await singleton.goto(url);
  const hero = singleton.locator(featured);
  await hero.waitFor();
  assert.equal(await hero.textContent(), longTitle);
  await hero.evaluate(link => link.closest("h3").scrollIntoView({ block: "center" }));
  const longHeadline = await firstScreen(singleton);
  assert.ok(longHeadline.featuredHeadline?.fits && longHeadline.featuredHeadline.bottom <= longHeadline.visibleBottom - 10,
    `The full long headline must be readable with 10 CSS px of clearance after scrolling. ${viewportDiagnostic("Long headline", longHeadline)}`);
  assert.equal(await singleton.locator(stories).count(), 0);
  assert.ok(await singleton.locator("#more").isHidden());
  assert.ok(await singleton.locator("#empty").isHidden());
  assert.ok(await singleton.locator("#download").isEnabled());
  assert.ok(await singleton.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await singleton.locator("#search").fill("sin resultados");
  assert.ok(await singleton.locator("#cover").isHidden());
  await singleton.getByRole("button", { name: "Limpiar filtros", exact: true }).click();
  assert.ok(await hero.isVisible());
  const normalFont = await hero.evaluate(link => parseFloat(getComputedStyle(link).fontSize));
  await singleton.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
  await hero.focus();
  const enlarged = await hero.evaluate(link => {
    const headline = link.closest("h3");
    const cover = link.closest("#cover");
    const range = document.createRange();
    range.selectNodeContents(link);
    const lines = [...range.getClientRects()];
    const end = lines.at(-1);
    const dock = document.querySelector(".sections").getBoundingClientRect().top;
    const bounds = cover.getBoundingClientRect();
    const withinCover = lines.every(rect =>
      rect.top >= bounds.top && rect.bottom <= bounds.bottom && rect.left >= bounds.left && rect.right <= bounds.right);
    window.scrollBy(0, end.bottom - dock + 12);
    const finalLine = range.getClientRects()[lines.length - 1];
    return {
      withinCover,
      visibleEnd: finalLine.top >= 0 && finalLine.bottom <= dock - 10,
      fontSize: parseFloat(getComputedStyle(headline).fontSize),
      horizontalOverflow: document.documentElement.scrollWidth > innerWidth,
      focused: document.activeElement === link,
    };
  });
  assert.ok(enlarged.fontSize >= normalFont * 1.99, JSON.stringify(enlarged));
  assert.ok(enlarged.withinCover && enlarged.visibleEnd && !enlarged.horizontalOverflow && enlarged.focused,
    `The full long headline must remain reachable at 200% text size. ${JSON.stringify(enlarged)}`);
  assert.equal(await hero.textContent(), longTitle);
  await singleton.close();

  const city = await browser.newPage(settings);
  const requested = [];
  city.on("request", request => requested.push(request.url()));
  await city.goto(`${url}#ciudad`);
  await city.locator(stories).first().waitFor();
  assert.ok(await city.locator("#cover").isHidden());
  assert.ok(!requested.some(request => request.endsWith(".webp")), "deep links should skip the editorial image");
  await city.close();
}

async function verifyDesktopMesas() {
  const rows = [];
  const failures = [];
  const report = resolve(snapshots, "desktop-matrix.json");
  const profiles = [[768, 1024], [1024, 768], [1280, 720], [1366, 768], [1440, 900], [1920, 1080], [2560, 1440]];
  for (const [width, height] of profiles) {
    for (const colorScheme of ["light", "dark"]) {
      const page = await loadComparablePage("demo", { viewport: { width, height }, colorScheme });
      const label = `desktop-${width}x${height}-${colorScheme}`;
      const capture = async name => page.screenshot({ path: resolve(snapshots, `${label}-${name}.png`) });
      const row = { label };
      rows.push(row);
      try {
        await page.locator("#cover img").evaluate(image => image.decode());
        row.metrics = await firstScreen(page);
        row.layout = await page.evaluate(() => {
          const box = selector => document.querySelector(selector).getBoundingClientRect().toJSON();
          return { section: location.hash || "noticias", heroFrame: box("#hero-frame"), hero: box("#cover"),
            header: box("header.container"), central: box(".wire-grid"), mesas: box("#list"),
            columns: getComputedStyle(document.querySelector(".wire-grid")).gridTemplateColumns.split(" ").length };
        });
        await capture("portada");
        const diagnostic = `${viewportDiagnostic(label, row.metrics)} ${JSON.stringify(row.layout)}`;
        assert.equal(row.metrics.viewport.scrollWidth, width, diagnostic);
        assert.ok(row.layout.hero.height >= 336 && row.layout.heroFrame.width <= 1360, diagnostic);
        assert.equal(row.layout.columns, width <= 1120 ? 2 : 4, diagnostic);
        assert.ok(row.metrics.featuredHeadline.fits, diagnostic);
        await assertTheme(page, colorScheme === "dark", true, diagnostic);
        if (width !== 1440) continue;
        const practical = page.locator("#desktop-practical");
        assert.ok(await practical.getByRole("group", { name: "Servicios", exact: true }).isVisible(), diagnostic);
        assert.ok(await practical.getByRole("group", { name: "Próximas actividades", exact: true }).isVisible(), diagnostic);
        await assertServiceGrid(page, "#desktop-practical .services-group", [2, 2, 2, 1]);
        for (const [name, selector] of [["central", ".wire-section"], ["mesas", ".mesa-band"], ["practica", ".practica-grid"], ["pie", "footer"]]) {
          await page.locator(selector).first().screenshot({ path: resolve(snapshots, `${label}-${name}.png`) });
        }
        const nav = page.getByRole("navigation", { name: "Principal", exact: true });
        await nav.getByRole("link", { name: "Agenda", exact: true }).click();
        await page.locator("#agenda").screenshot({ path: resolve(snapshots, `${label}-agenda.png`) });
        await nav.getByRole("link", { name: "Servicios", exact: true }).click();
        await assertServiceGrid(page, "#servicios .service-list", [4, 3]);
        await page.locator("#servicios").screenshot({ path: resolve(snapshots, `${label}-servicios.png`) });
        await page.keyboard.press("Control+k");
        const dialog = page.getByRole("dialog", { name: "Buscar en toda la edición" });
        const query = dialog.getByRole("searchbox");
        await query.fill("fUtBoL");
        await capture("busqueda");
        assert.ok(await dialog.getByRole("link", { name: /fútbol/i }).count(), diagnostic);
        assert.equal(await query.inputValue(), "fUtBoL", diagnostic);
        const searchButton = page.locator("#desktop-search");
        await page.keyboard.press("Escape");
        assert.ok(await dialog.isHidden(), `Escape must close the filled search in one press. ${diagnostic}`);
        assert.ok(await searchButton.evaluate(button => document.activeElement === button), diagnostic);
        await searchButton.click();
        await query.fill("fUtBoL");
        await dialog.getByRole("button", { name: "Cerrar búsqueda", exact: true }).click();
        assert.ok(await dialog.isHidden(), `The Esc button must close the search. ${diagnostic}`);
        assert.ok(await searchButton.evaluate(button => document.activeElement === button), diagnostic);
        await searchButton.click();
        await query.fill("fUtBoL");
        await query.press("Enter");
        await capture("resultados");
        assert.ok(await dialog.isHidden(), diagnostic);
        assert.equal(await page.locator("#search").inputValue(), "fUtBoL", diagnostic);
        assert.ok(await page.locator(".results-grid .story").count(), diagnostic);
        assert.ok(await page.locator("#hero-frame").isHidden(), diagnostic);
        await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
        await capture("texto-200");
        const magnified = viewportDiagnostic(`${label} at 200% text size`, await firstScreen(page));
        assert.ok(await page.locator(".results-grid .story").first().isVisible(), magnified);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, magnified);
      } catch (error) {
        row.failure = error.stack;
        failures.push(`${label}: ${error.message}`);
        await capture("fallo").catch(screenError => { row.screenshotError = screenError.message; });
      } finally {
        await writeFile(report, JSON.stringify(rows, null, 2));
        await page.close();
      }
    }
  }
  assert.deepEqual(failures, [], `Desktop matrix failed. Evidence: ${report}`);

  for (const count of [0, 1, 2, 4, 5, edition.articles.length]) {
    const page = await browser.newPage({ viewport: { width: 1366, height: 768 } });
    const articles = edition.articles.slice(0, count);
    await page.route("**/news.json", route => route.fulfill({ json: { ...edition, articles } }));
    await page.goto(url);
    if (count) await page.locator(featured).waitFor();
    else await page.locator("#empty:not([hidden])").waitFor();
    const label = `desktop-coverage-${count}`;
    const evidence = await firstScreen(page);
    await page.screenshot({ path: resolve(snapshots, `${label}.png`) });
    const diagnostic = viewportDiagnostic(label, evidence);
    assert.equal(await page.locator(".wire-card").count(), Math.min(4, Math.max(0, count - 1)), diagnostic);
    assert.equal(await page.locator(".mesa-band .story").count(), Math.max(0, count - 5), diagnostic);
    for (const mesa of await page.locator(".mesa-band").all()) {
      assert.ok(await mesa.locator(".mesa-grid > .story").count() <= 4, diagnostic);
      const total = await mesa.locator(".story").count();
      assert.equal(await mesa.locator(".mesa-count").textContent(), `${total} ${total === 1 ? "nota" : "notas"}`, diagnostic);
    }
    const items = await editionCoverage(page);
    const byId = (a, b) => a.id.localeCompare(b.id);
    assert.deepEqual(items.sort(byId), articles.map(({ id, url }) => ({ id, href: url })).sort(byId), diagnostic);
    if (count === edition.articles.length) {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.locator("#noticias > #cover:visible").waitFor();
      const resized = await firstScreen(page);
      assert.equal(resized.viewport.scrollWidth, 390, viewportDiagnostic("Desktop resized to mobile", resized));
      await page.setViewportSize({ width: 1366, height: 768 });
      await page.locator("#hero-frame > #cover:visible").waitFor();
      assert.equal(await page.locator(".wire-card").count(), 4, diagnostic);
    }
    await page.close();
  }
}

async function verifyBrowser() {
  const desktop = await browser.newPage({ viewport: { width: 1365, height: 1000 }, colorScheme: "light" });
  const errors = [];
  desktop.on("pageerror", error => errors.push(error));
  let blockEdition = true;
  let nextEdition;
  let releaseResponse;
  const holdResponse = new Promise(resolveResponse => { releaseResponse = resolveResponse; });
  await desktop.route("**/news.json", async route => {
    await holdResponse;
    if (blockEdition === "network") return route.abort();
    if (blockEdition) return route.fulfill({ status: 503 });
    if (nextEdition) return route.fulfill({ json: nextEdition });
    return route.continue();
  });
  await desktop.goto(url, { waitUntil: "domcontentloaded" });
  await desktop.getByText("Cargando la edición…", { exact: true }).waitFor();
  await desktop.keyboard.press("Tab");
  assert.equal(await desktop.evaluate(() => document.activeElement.textContent), "Ir a las noticias");
  releaseResponse();
  const retry = desktop.getByRole("button", { name: "Reintentar", exact: true });
  await retry.waitFor();
  blockEdition = false;
  await retry.click();
  await desktop.locator(stories).first().waitFor();
  assert.equal(await desktop.locator(".wire-card").count(), 4);
  const homeLead = leadFor(edition.articles);
  assert.equal(await desktop.locator("#lead h2 a").getAttribute("href"), homeLead.url);
  const leadSource = edition.sources.find(source => source.id === homeLead.source);
  assert.equal(await desktop.locator("#lead .source-tag").textContent(), leadSource.name);
  assert.equal(await desktop.locator("#lead .source-tag").evaluate(el => el.tagName), "SPAN");
  assert.equal(await desktop.locator("#source-list a").filter({ hasText: leadSource.name }).getAttribute("href"), leadSource.url);
  assert.equal(await desktop.locator(".wire-grid").evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length), 4);
  assert.equal(await desktop.locator("header.container").evaluate(header => getComputedStyle(header).position), "sticky");
  assert.ok(await desktop.locator("#hero-frame > #cover").isVisible());
  assert.equal(await desktop.locator("#clear-filters").isVisible(), false);
  assert.equal(await desktop.locator("#result-count").textContent(), "");
  assert.ok(await desktop.locator("#source-list li time").count() > 0);

  const search = desktop.getByRole("searchbox", { name: "Buscar titulares", exact: true });
  const more = desktop.getByRole("button", { name: "Mostrar más noticias", exact: true });
  const sort = desktop.locator("#sort");
  assert.ok(await more.isHidden());
  const byId = (a, b) => a.id.localeCompare(b.id);
  assert.deepEqual((await editionCoverage(desktop)).sort(byId), edition.articles.map(({ id, url }) => ({ id, href: url })).sort(byId));
  await sort.selectOption("oldest");
  await more.press("Enter");
  assert.equal(await desktop.locator(stories).count(), 12);
  assert.equal(await desktop.evaluate(() => document.activeElement.closest("article")?.className), "story");
  await search.fill("futbol agropecuario");
  await desktop.locator("#category-rail").getByRole("button", { name: "Deportes", exact: true }).click();
  assert.equal(await desktop.locator("#category").inputValue(), "Deportes");
  await desktop.locator("#source").selectOption("casares-hoy");
  assert.equal(await desktop.locator(stories).count(), 1);
  assert.equal(await desktop.locator("#result-count").textContent(), "1 noticia");
  await search.fill("resultado que no existe");
  await desktop.getByRole("button", { name: "Limpiar filtros", exact: true }).click();
  assert.equal(await desktop.evaluate(() => document.activeElement.id), "search");
  await sort.selectOption("oldest");
  assert.equal(await desktop.locator(`${stories} time`).first().getAttribute("datetime"), edition.articles.at(-1).published);
  const exports = desktop.locator("#avanzado");
  assert.equal(await exports.getByRole("button", { name: "Descargar", exact: true }).isVisible(), false);
  await exports.locator("summary").click();
  for (const [format, extension] of Object.entries({ jsonld: "jsonld", rdf: "rdf", ttl: "ttl", nt: "nt", n3: "n3" })) {
    await exports.getByLabel("Formato", { exact: true }).selectOption(format);
    const [download] = await Promise.all([
      desktop.waitForEvent("download"),
      exports.getByRole("button", { name: "Descargar", exact: true }).click(),
    ]);
    assert.equal(download.suggestedFilename(), `casares-news.${extension}`);
    await download.saveAs(resolve(downloads, download.suggestedFilename()));
    const body = await readFile(await download.path(), "utf8");
    assert.ok(body.includes("NewsArticle"));
    if (format === "rdf") {
      assert.equal(await desktop.evaluate(xml => {
        const parsed = new DOMParser().parseFromString(xml, "application/xml");
        return parsed.getElementsByTagName("parsererror").length;
      }, body), 0);
    }
  }
  blockEdition = true;
  await desktop.evaluate(() => window.dispatchEvent(new Event("online")));
  await desktop.getByText("Edición no disponible en el sitio · Mostrando la edición disponible", { exact: true }).waitFor();
  assert.equal(await desktop.locator(stories).count(), 6);

  const sourcesPanel = desktop.locator("#fuentes");
  if (!await sourcesPanel.evaluate(details => details.open)) await sourcesPanel.locator("summary").click();
  const sourceLink = sourcesPanel.locator("li a").first();
  await sourceLink.focus();
  blockEdition = false;
  await desktop.evaluate(() => window.dispatchEvent(new Event("online")));
  await desktop.getByText("Edición de respaldo", { exact: true }).waitFor();
  assert.equal(await sourceLink.evaluate(link => document.activeElement === link), true);

  // A concurrent publication must not shift the current page or move focus.
  await sort.selectOption("newest");
  const storyLinks = desktop.locator(`${stories} h3 a`);
  await storyLinks.first().focus();
  const links = () => storyLinks.evaluateAll(anchors => anchors.map(anchor => anchor.href));
  const before = await links();
  const focused = await desktop.evaluate(() => document.activeElement.href);
  const newest = structuredClone(edition.articles[0]);
  newest.id = "f".repeat(64);
  newest.title = "Titular de prueba para simular una inserción";
  newest.url = new URL("/browser-test-only/", newest.url).href;
  newest.published = "2026-12-03";
  nextEdition = { ...edition, articles: [newest, ...edition.articles] };
  blockEdition = false;
  await desktop.evaluate(() => window.dispatchEvent(new Event("online")));
  const viewEdition = desktop.getByRole("button", { name: "Ver nueva edición", exact: true });
  await viewEdition.waitFor();
  assert.deepEqual(await links(), before);
  assert.equal(await desktop.evaluate(() => document.activeElement.href), focused);
  blockEdition = "network";
  await desktop.evaluate(() => window.dispatchEvent(new Event("online")));
  await desktop.getByText("No se pudo conectar con el sitio · Mostrando la edición disponible", { exact: true }).waitFor();
  blockEdition = false;
  nextEdition = { ...edition, version: 2 };
  await desktop.evaluate(() => window.dispatchEvent(new Event("online")));
  await desktop.getByText("La edición recibida no es válida · Mostrando la edición disponible", { exact: true }).waitFor();
  nextEdition = undefined;
  await desktop.evaluate(() => window.dispatchEvent(new Event("online")));
  await desktop.getByText("Edición de respaldo", { exact: true }).waitFor();
  assert.deepEqual(await links(), before);
  assert.ok(await viewEdition.isVisible(), "a stale copy hid the pending edition");
  await viewEdition.click();
  assert.equal(await desktop.locator("#lead h2 a").getAttribute("href"), leadFor([newest, ...edition.articles]).url);
  assert.ok((await editionCoverage(desktop)).some(item => item.href === newest.url));
  assert.equal(await storyLinks.count(), edition.articles.length);
  assert.deepEqual(errors, []);

  const primary = desktop.getByRole("navigation", { name: "Principal", exact: true });
  await primary.getByRole("link", { name: "Ciudad", exact: true }).click();
  assert.equal(await desktop.locator("#news-heading").textContent(), "Ciudad");
  assert.equal(await desktop.title(), "Ciudad · Casares News");
  await primary.getByRole("link", { name: "Cultura", exact: true }).click();
  assert.ok((await desktop.locator(`${stories} .label`).allTextContents()).every(label => label === "Cultura"));
  await primary.getByRole("link", { name: "Deportes", exact: true }).click();
  assert.ok(await storyLinks.count() > 2);
  await primary.getByRole("link", { name: "Agenda", exact: true }).click();
  assert.equal(await desktop.title(), "Agenda · Casares News");
  const period = desktop.locator("#agenda-period");
  await period.selectOption("past");
  await period.selectOption("upcoming");
  assert.equal(await desktop.locator("#agenda").isVisible(), true);
  await primary.getByRole("link", { name: "Servicios", exact: true }).click();
  assert.doesNotMatch(await desktop.locator("#servicios .section-intro").textContent(), /alertas/i);
  assert.equal(await desktop.locator("footer p").first().textContent(),
    "Creado por Andrés Milla y Lautaro Grondona.");
  assert.deepEqual(await desktop.locator(".credit a").evaluateAll(links => links.map(link => link.href)),
    ["https://github.com/Pastorsin", "https://github.com/LGblissed"]);
  if (!await desktop.locator("#fuentes").evaluate(details => details.open)) await desktop.locator("#fuentes summary").click();
  assert.equal(await desktop.locator("#source-list li a").count(), edition.sources.length);
  assert.equal(await desktop.locator("#source-list li a").first().evaluate(el => getComputedStyle(el).borderRadius), "8px");

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true,
    hasTouch: true, colorScheme: "light" });
  await mobile.goto(url);
  await mobile.locator(stories).first().waitFor();
  assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth === innerWidth), true);
  assert.equal(await mobile.locator("#list").evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length), 1);
  const darkMode = mobile.getByRole("button", { name: "Modo oscuro", exact: true });
  await assertTheme(mobile, false);
  await darkMode.tap();
  await assertTheme(mobile, true);
  await mobile.emulateMedia({ colorScheme: "dark" });
  await darkMode.tap();
  await assertTheme(mobile, false);
  await mobile.reload();
  await mobile.locator(stories).first().waitFor();
  await assertTheme(mobile, false);
  await darkMode.tap();
  await mobile.emulateMedia({ colorScheme: "light" });
  await mobile.reload();
  await mobile.locator(stories).first().waitFor();
  await assertTheme(mobile, true);
  await mobile.screenshot({ path: resolve(snapshots, "revival-mobile-dark.png"), fullPage: true });
  await mobile.addInitScript({ path: axePath });
  await mobile.setViewportSize({ width: 320, height: 640 });
  await mobile.reload();
  await mobile.locator(stories).first().waitFor();
  assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  const darkViolations = await auditPage(mobile, "mobile-dark-320");
  await verifyThemeWithoutNews();
  await verifyDesktopBootstrap();
  await verifyMobileReading();
  await verifyEditorialPresentation();
  await verifyMobileFeatureEdges();

  const empty = await browser.newPage();
  await empty.route("**/news.json", route => route.fulfill({ json: { ...edition, articles: [] } }));
  await empty.goto(url);
  await empty.getByText("Aún no hay noticias disponibles en esta edición.", { exact: true }).waitFor();
  assert.equal(await empty.locator("#download").isDisabled(), true);
  assert.ok(await empty.locator("#cover").isHidden());

  await desktop.goto(url + "legacy");
  await desktop.screenshot({ path: resolve(snapshots, "original-2021-reconstruction.png"), fullPage: true });
  const desktopViolations = await measurePage("revival-desktop",
    { viewport: { width: 1365, height: 1000 }, colorScheme: "light" });
  const mobileViolations = await measurePage("revival-mobile",
    { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, colorScheme: "light" });
  await verifyResponsiveMatrix();
  await verifyDesktopMesas();
  await verifyCoverageAndCapture();
  await measureSlowConnection();
  if (liveRoot) await verifyPublicEdition();
  assert.deepEqual({ desktopViolations, mobileViolations, darkViolations },
    { desktopViolations: [], mobileViolations: [], darkViolations: [] });
  console.log("Browser checks passed. Screenshots saved to", snapshots);
}

async function readPublicEdition() {
  const live = JSON.parse(await readFile(resolve(liveRoot, "news.json"), "utf8"));
  verifyEdition(live);
  const acquired = live.articles.find(article => article.via !== article.url);
  const expected = acquired ?? live.articles[0];
  assert.ok(expected, "the packaged edition contains no headlines");
  if (!smokeOnly) assert.ok(acquired, "the acquisition fixture contains only fallback articles");

  let sealedFiles;
  if (expectedManifest) {
    const bytes = await readFile(resolve(liveRoot, "release-manifest.json"));
    assert.equal(createHash("sha256").update(bytes).digest("hex"), expectedManifest, "Unexpected manifest bytes");
    const manifest = JSON.parse(bytes);
    assert.equal(manifest.commit, live.deployment?.commit ?? null);
    assert.equal(manifest.editionDigest, live.deployment?.digest ?? null);
    sealedFiles = new Map(Object.entries(manifest.files));
  }
  const mobileCover = "assets/cover-casares-mobile.webp";
  const hasMobileCover = sealedFiles ? sealedFiles.has(mobileCover) : await stat(resolve(liveRoot, mobileCover)).then(
    entry => entry.isFile(), error => { if (error.code === "ENOENT") return false; throw error; },
  );
  const desktopCover = "assets/cover-casares.webp";
  const mobileFiles = ["index.html", "news.json", "assets/app.mjs", "assets/model.mjs",
    "assets/style.css", "assets/theme.js", hasMobileCover ? mobileCover : desktopCover, "assets/favicon.ico"];
  const bytes = (await Promise.all(mobileFiles.map(async name => (await stat(resolve(liveRoot, name))).size)))
    .reduce((total, size) => total + size, 0);
  assert.ok(bytes <= 300 * 1024, `Packaged edition exceeds the 300 KiB mobile baseline: ${bytes} bytes`);
  console.log(`Packaged input accepted: ${live.articles.length} headlines, ${bytes} mobile bytes.`);
  return { live, expected, sealedFiles, desktopCover, mobileCover: hasMobileCover ? mobileCover : desktopCover };
}

async function verifyPublicEdition() {
  const { live, expected, sealedFiles, desktopCover, mobileCover } = packaged;
  const resourceName = resource => new URL(resource).pathname.slice(new URL(publicSite).pathname.length) || "index.html";
  for (const options of [
    { viewport: { width: 1365, height: 768 } },
    { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
  ]) {
    const page = await browser.newPage({ ...options, serviceWorkers: "block" });
    const problems = [];
    const requested = new Set();
    const checked = new Set();
    const checks = [];
    page.on("pageerror", error => problems.push(error.message));
    page.on("requestfailed", request => problems.push(request.url()));
    page.on("response", response => {
      if (!response.ok()) {
        problems.push(`${response.status()} ${response.url()}`);
      } else if (sealedFiles) {
        const name = resourceName(response.url());
        checks.push(response.body().then(body => {
          if (createHash("sha256").update(body).digest("hex") !== sealedFiles.get(name)) {
            problems.push(`Browser received different bytes from the sealed package for ${name}`);
          } else {
            checked.add(name);
          }
        }, error => problems.push(`${name}: ${error.message}`)));
      }
    });
    await page.route("**/*", route => {
      const resource = route.request().url();
      const name = resourceName(resource);
      if (route.request().method() !== "GET" || !resource.startsWith(publicSite) ||
          (sealedFiles && !sealedFiles.has(name))) return route.abort();
      requested.add(name);
      return route.continue();
    });
    try {
      await page.goto(publicSite);
      await page.locator(`${featured}, ${stories} h3 a`).first().waitFor();
      const fallback = !(live.deployment?.hasLive ?? live.sources.some(source => source.lastSuccess));
      assert.equal((await page.locator("#edition-status").textContent()).includes("respaldo"), fallback);
      if (await page.locator("#cover").isVisible()) {
        const cover = page.locator("#cover img");
        await cover.evaluate(img => img.decode());
        const coverName = options.isMobile ? mobileCover : desktopCover;
        assert.equal(resourceName(await cover.evaluate(img => img.currentSrc)), coverName);
        assert.ok(requested.has(coverName));
        if (mobileCover !== desktopCover) assert.ok(!requested.has(options.isMobile ? desktopCover : mobileCover));
      }
      const search = page.getByRole("searchbox", { name: "Buscar titulares", exact: true });
      await search.fill(expected.title.trim().slice(0, 120));
      const link = page.locator(`${stories} h3 a[href=${JSON.stringify(expected.url)}]`);
      await link.waitFor();
      assert.equal(await link.textContent(), expected.title);
      assert.ok(await page.locator("#cover").isHidden());
      for (const name of ["news.json", "assets/app.mjs", "assets/model.mjs", "assets/style.css", "assets/theme.js"]) {
        assert.ok(requested.has(name), `Packaged page did not load ${name}`);
      }
      for (const name of ["assets/desktop.mjs", "assets/desktop.css"]) {
        assert.equal(requested.has(name), !options.isMobile, name);
      }
      await search.press("Enter");
      await page.locator('.sections [data-section="agenda"]').click();
      await page.locator("#agenda").waitFor({ state: "visible" });
      assert.ok(await page.locator("#noticias").isHidden());
      await Promise.all(checks);
      if (sealedFiles) {
        for (const name of ["index.html", "news.json", "assets/app.mjs", "assets/model.mjs", "assets/style.css", "assets/theme.js"]) {
          assert.ok(checked.has(name), `Browser did not verify the sealed bytes of ${name}`);
        }
        console.log(`${options.isMobile ? "mobile" : "desktop"}: ${checked.size} resources matched the sealed manifest in Chromium.`);
      }
      assert.deepEqual(problems, []);
    } finally {
      await page.close();
    }
  }
  console.log(`Packaged edition presented ${live.articles.length} headlines under /casares-news-revival/.`);
  if (publishedUrl) console.log(`Verified the published edition by direct HTTP(S): ${publishedUrl}`);
}

try {
  const channel = process.env.CASARES_BROWSER_CHANNEL;
  browser = channel === "webkit" ? await webkit.launch() : await chromium.launch(channel ? { channel } : {});
  console.log(`${browser.browserType().name()} started:`, browser.version());
  if (smokeOnly) {
    await verifyPublicEdition();
  } else if (process.env.CASARES_RESPONSIVE_ONLY === "1") {
    if (baselineRoot) await verifyResponsiveMatrix("baseline");
    await verifyResponsiveMatrix();
  } else {
    await verifyBrowser();
  }
} finally {
  await browser?.close();
  await new Promise(resolveClosed => server.close(resolveClosed));
}
