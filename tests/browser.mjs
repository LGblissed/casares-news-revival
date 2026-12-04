import assert from "node:assert/strict";
import { createServer } from "node:http";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { chromium, webkit } from "playwright";

const edition = JSON.parse(await readFile(new URL("../dist/news.json", import.meta.url), "utf8"));
const snapshots = resolve(process.env.CASARES_SCREENSHOTS || ".preview/screenshots");
const stories = "#list .story";
await mkdir(snapshots, { recursive: true });
const downloads = resolve(snapshots, "downloads");
await mkdir(downloads, { recursive: true });
const axePath = createRequire(import.meta.url).resolve("axe-core/axe.min.js");
const liveRoot = process.env.CASARES_LIVE_DIST;

const extensions = { html: "text/html", mjs: "text/javascript", js: "text/javascript", css: "text/css",
  json: "application/json", webp: "image/webp", ico: "image/x-icon" };
const files = new Map([
  ["", "dist/index.html"], ["index.html", "dist/index.html"], ["news.json", "dist/news.json"],
  ["assets/style.css", "dist/assets/style.css"], ["assets/theme.js", "dist/assets/theme.js"],
  ["assets/app.mjs", "dist/assets/app.mjs"], ["assets/model.mjs", "dist/assets/model.mjs"],
  ["assets/semantic.mjs", "dist/assets/semantic.mjs"], ["assets/cover-casares.webp", "dist/assets/cover-casares.webp"],
  ["assets/favicon.ico", "dist/assets/favicon.ico"], ["legacy", "tests/fixtures/historical.html"],
]);
const server = createServer(async (request, response) => {
  const live = request.url.startsWith("/live/");
  const relative = request.url.replace(/^\/(demo|live)\//, "");
  const asset = files.get(relative);
  const path = live ? (liveRoot && asset?.startsWith("dist/") && resolve(liveRoot, asset.slice(5))) : asset;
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
let browser;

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
    new PerformanceObserver(list => {
      for (const entry of list.getEntries()) window.readinessMetrics.lcpMs = entry.startTime;
    }).observe({ type: "largest-contentful-paint", buffered: true });
    new PerformanceObserver(list => {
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
  const artwork = await page.locator(".cover img").evaluate(async image => {
    await image.decode();
    return { width: image.width, height: image.height, alt: image.alt, url: image.currentSrc };
  });
  assert.ok(Math.abs(artwork.width / artwork.height - 16 / 9) < 0.03);
  assert.match(artwork.alt, /Carlos Casares/);
  assert.equal(artwork.url, new URL("assets/cover-casares.webp", url).href);
  assert.equal(await page.locator(".cover figcaption").textContent(), "Ilustración editorial · Carlos Casares al atardecer.");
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
  metrics.chromium = browser.version();
  await writeFile(resolve(snapshots, `${label}-performance.json`), JSON.stringify(metrics, null, 2));
  await page.screenshot({ path: resolve(snapshots, `${label}.png`), fullPage: true });
  const violations = await auditPage(page, label);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await page.close();
  assert.deepEqual(problems, []);
  assert.ok(requests.every(request => request.startsWith(url)), "unexpected third-party request");
  assert.deepEqual(requests.filter(value => /\.(?:jpg|webp)$/.test(value)), [artwork.url]);
  assert.ok(metrics.encodedBodyBytes > 0 && metrics.encodedBodyBytes <= 300 * 1024, "edition payload exceeds 300 KiB");
  return violations;
}

async function assertTheme(page, dark, withCards = true) {
  const button = page.getByRole("button", { name: "Modo oscuro", exact: true });
  const palette = dark
    ? { background: "rgb(17, 28, 25)", text: "rgb(238, 244, 238)", border: "rgb(58, 77, 68)" }
    : { background: "rgb(255, 255, 255)", text: "rgb(21, 28, 25)", border: "rgb(223, 227, 223)" };
  const colors = await page.evaluate(selector => {
    const body = getComputedStyle(document.body);
    const card = document.querySelector(selector);
    const styles = card ? getComputedStyle(card) : null;
    return {
      background: body.backgroundColor,
      text: body.color,
      card: styles && { background: styles.backgroundColor, text: styles.color, border: styles.borderRightColor },
    };
  }, stories);
  assert.equal(await button.getAttribute("aria-pressed"), String(dark));
  assert.equal(colors.background, palette.background);
  assert.equal(colors.text, palette.text);
  if (withCards) {
    assert.deepEqual(colors.card, { background: "rgba(0, 0, 0, 0)", text: palette.text, border: palette.border });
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

async function verifyMobileReading() {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true,
    hasTouch: true, colorScheme: "light" });
  let incoming = edition;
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
  assert.ok(await page.evaluate(() =>
    document.querySelector("#filters").getBoundingClientRect().bottom <=
    document.querySelector("#cover").getBoundingClientRect().top));
  assert.equal(await search.evaluate(input => getComputedStyle(input).fontSize), "16px");
  await search.tap();
  assert.equal(await dock.isVisible(), false);
  await search.fill("futbol agropecuario");
  await search.press("Enter");
  assert.equal(await dock.isVisible(), true);
  await page.locator("#category").selectOption("Deportes");
  await page.locator("#source").selectOption("casares-hoy");
  assert.equal(await page.locator(stories).count(), 1);
  await page.getByRole("button", { name: "Limpiar búsqueda y filtros", exact: true }).tap();
  assert.equal(await search.inputValue(), "");
  assert.equal(await page.locator("#source").inputValue(), "");
  assert.equal(await page.locator(stories).count(), 6);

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
  assert.equal(await page.locator("#lead h2 a").getAttribute("href"), inserted.url);
  await page.close();
}

try {
  const channel = process.env.CASARES_BROWSER_CHANNEL;
  browser = channel === "webkit" ? await webkit.launch() : await chromium.launch(channel ? { channel } : {});
  console.log(`${browser.browserType().name()} started:`, browser.version());
  const desktop = await browser.newPage({ viewport: { width: 1365, height: 1000 }, colorScheme: "light" });
  const errors = [];
  desktop.on("pageerror", error => errors.push(error));
  let blockEdition = true;
  let nextEdition;
  let releaseResponse;
  const holdResponse = new Promise(resolveResponse => { releaseResponse = resolveResponse; });
  await desktop.route("**/news.json", async route => {
    await holdResponse;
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
  assert.equal(await desktop.locator(stories).count(), 6);
  assert.equal(await desktop.locator("#lead h2 a").getAttribute("href"), edition.articles[0].url);
  const leadSource = edition.sources.find(source => source.id === edition.articles[0].source);
  assert.equal(await desktop.locator("#lead .source-tag").textContent(), leadSource.name);
  assert.equal(await desktop.locator("#lead .source-tag").getAttribute("href"), leadSource.url);
  assert.equal(await desktop.locator("#list").evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length), 3);
  assert.equal(await desktop.locator(".sections").evaluate(nav => getComputedStyle(nav).position), "static");
  assert.ok(await desktop.locator("#cover").evaluate(cover => cover.nextElementSibling.id === "noticias"));
  assert.equal(await desktop.locator("#clear-filters").isVisible(), false);
  assert.equal(await desktop.locator("#result-count").textContent(), "");
  assert.equal(await desktop.locator("#source-list li span").count(), 0);

  const search = desktop.getByRole("searchbox", { name: "Buscar titulares", exact: true });
  const more = desktop.getByRole("button", { name: "Mostrar más noticias", exact: true });
  const sort = desktop.locator("#sort");
  await more.press("Enter");
  assert.equal(await desktop.locator(stories).count(), 12);
  assert.equal(await desktop.evaluate(() => document.activeElement.closest("article")?.className), "story");
  await search.fill("futbol agropecuario");
  await desktop.locator("#category").selectOption("Deportes");
  await desktop.locator("#source").selectOption("casares-hoy");
  assert.equal(await desktop.locator(stories).count(), 1);
  assert.equal(await desktop.locator("#result-count").textContent(), "1 noticia");
  await search.fill("resultado que no existe");
  await desktop.getByRole("button", { name: "Limpiar filtros", exact: true }).click();
  assert.equal(await desktop.evaluate(() => document.activeElement.id), "search");
  await sort.selectOption("oldest");
  assert.equal(await desktop.locator(`${stories} time`).first().getAttribute("datetime"), edition.articles.at(-1).published);
  const footer = desktop.getByRole("navigation", { name: "Información del proyecto", exact: true });
  await footer.getByRole("link", { name: "Datos", exact: true }).click();
  const exports = desktop.locator("#avanzado");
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
  await desktop.getByText("Sin conexión · Mostrando la edición disponible", { exact: true }).waitFor();
  assert.equal(await desktop.locator(stories).count(), 6);

  // A concurrent publication must not shift the current page or move focus.
  await sort.selectOption("newest");
  await more.press("Enter");
  const storyLinks = desktop.locator(`${stories} h3 a`);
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
  await viewEdition.click();
  assert.equal(await desktop.locator("#lead h2 a").getAttribute("href"), newest.url);
  assert.equal(await storyLinks.count(), 6);
  assert.deepEqual(errors, []);

  const primary = desktop.getByRole("navigation", { name: "Principal", exact: true });
  await primary.getByRole("link", { name: "Ciudad", exact: true }).click();
  assert.equal(await desktop.locator("#news-heading").textContent(), "Ciudad");
  await primary.getByRole("link", { name: "Cultura", exact: true }).click();
  assert.ok((await desktop.locator(`${stories} .label`).allTextContents()).every(label => label === "Cultura"));
  await primary.getByRole("link", { name: "Deportes", exact: true }).click();
  assert.ok(await storyLinks.count() > 2);
  await primary.getByRole("link", { name: "Agenda", exact: true }).click();
  const period = desktop.locator("#agenda-period");
  await period.selectOption("past");
  await period.selectOption("upcoming");
  assert.equal(await desktop.locator("#agenda").isVisible(), true);
  await primary.getByRole("link", { name: "Servicios", exact: true }).click();
  assert.equal(await desktop.locator("#servicios").getByRole("link", { name: "Farmacias de turno", exact: true }).getAttribute("href"),
    "https://casares.gob.ar/farmacias-de-turno/");
  assert.equal(await desktop.locator("#servicios").getByRole("link", { name: "Alertas y advertencias", exact: true }).getAttribute("href"),
    "https://ws2.smn.gob.ar/advertencias");
  assert.equal(await desktop.locator("footer p").first().textContent(),
    "Creado por Andrés Milla y Lautaro Grondona.");
  assert.deepEqual(await desktop.locator(".credit a").evaluateAll(links => links.map(link => link.href)),
    ["https://github.com/Pastorsin", "https://github.com/LGblissed"]);
  await desktop.locator("#fuentes summary").click();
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
  await verifyMobileReading();

  const empty = await browser.newPage();
  await empty.route("**/news.json", route => route.fulfill({ json: { ...edition, articles: [] } }));
  await empty.goto(url);
  await empty.getByText("Aún no hay noticias disponibles en esta edición.", { exact: true }).waitFor();
  assert.equal(await empty.locator("#download").isDisabled(), true);

  await desktop.goto(url + "legacy");
  await desktop.screenshot({ path: resolve(snapshots, "original-2021-reconstruction.png"), fullPage: true });
  const desktopViolations = await measurePage("revival-desktop",
    { viewport: { width: 1365, height: 1000 }, colorScheme: "light" });
  const mobileViolations = await measurePage("revival-mobile",
    { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, colorScheme: "light" });
  if (liveRoot) {
    const live = JSON.parse(await readFile(resolve(liveRoot, "news.json"), "utf8"));
    const healthy = new Set(live.sources.filter(source => ["ok", "unchanged"].includes(source.status)).map(source => source.id));
    const acquired = live.articles.find(article => healthy.has(article.source) && article.via !== article.url);
    assert.ok(acquired, "live edition contains only fallback articles");
    const page = await browser.newPage();
    await page.goto(new URL("../live/", url).href);
    await page.locator("#source").selectOption(acquired.source);
    await page.getByRole("searchbox", { name: "Buscar titulares", exact: true }).fill(acquired.title.slice(0, 120));
    const link = page.locator(`${stories} h3 a[href=${JSON.stringify(acquired.url)}]`);
    await link.waitFor();
    assert.equal(await link.getAttribute("href"), acquired.url);
    assert.equal(await link.textContent(), acquired.title);
    console.log("Live acquisition presented in Chromium:", acquired.source);
  }
  assert.deepEqual({ desktopViolations, mobileViolations, darkViolations },
    { desktopViolations: [], mobileViolations: [], darkViolations: [] });
  console.log("Browser checks passed. Screenshots saved to", snapshots);
} finally {
  await browser?.close();
  await new Promise(resolveClosed => server.close(resolveClosed));
}
