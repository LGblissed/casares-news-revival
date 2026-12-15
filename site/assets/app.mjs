import { agendaEvents, filterArticles, pageArticles, PAGE_SIZE, readingKey, relatedArticles, sectionArticles, selectLead, validDay, verifyEdition } from "./model.mjs";

const byId = id => document.getElementById(id);
const elements = Object.fromEntries([
  "cover", "lead", "edition-date", "edition-status", "result-count", "filters", "search", "category",
  "source", "sort", "list", "empty", "empty-message", "recover", "more", "source-list", "format", "clear-filters",
  "download", "export-status", "avanzado", "new-edition", "update-status", "filter-toggle", "filter-label",
  "category-rail", "edition-overview", "edition-articles", "edition-sources", "edition-events", "agenda-shortcut",
  "noticias", "news-heading", "agenda", "servicios", "events", "agenda-count", "agenda-empty",
  "agenda-date", "agenda-category", "agenda-period", "agenda-filters",
].map(id => [id, byId(id)]));
const zone = "America/Argentina/Buenos_Aires";
const shortDate = new Intl.DateTimeFormat("es-AR", { dateStyle: "medium", timeZone: zone });
const fullDate = new Intl.DateTimeFormat("es-AR", { dateStyle: "full", timeZone: zone });
const day = 24 * 60 * 60 * 1000;
const dayFormat = new Intl.DateTimeFormat("sv-SE", { timeZone: zone, dateStyle: "short" });
const timeFormat = new Intl.DateTimeFormat("es-AR", { timeStyle: "short", timeZone: zone });
const labels = { noticias: "Últimas noticias", ciudad: "Ciudad", cultura: "Cultura", deportes: "Deportes" };
const navigation = [...document.querySelectorAll(".sections [data-section]")];
const phone = matchMedia("(max-width: 760px), (max-width: 960px) and (max-height: 480px) and (orientation: landscape)");
const compactPortrait = matchMedia("(max-width: 440px) and (max-height: 680px) and (orientation: portrait)");
const header = document.querySelector("header.container");
const coverImage = elements.cover.querySelector("img");
const coverSource = elements.cover.querySelector("source");
const filterFields = ["search", "category", "source", "sort", "agenda-date", "agenda-category", "agenda-period"];
let edition;
let sources = new Map();
let relations = new Map();
let matchingIds = new Set();
let visibleCount = PAGE_SIZE;
let exportArticles = [];
let loading = false;
let lastPayload;
let activeReadingKey;
let pendingEdition;
let currentSection = "noticias";
let lastSuccessfulLoad = 0;
let filterOpen = false;
let initialReading;
let displayedDay;
let desktop;
let desktopLoad;
let desktopLayout = false;
const expandedDesks = new Set();
let readingEntry;
const entryReadings = new Map();

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value) element.textContent = value;
  return element;
}

function anchor(value, href, className) {
  const element = node("a", value, className);
  element.href = href;
  if (/^https?:\/\//u.test(href)) element.setAttribute("aria-describedby", "external-link-note");
  return element;
}

function timestamp(value) {
  return new Date(value.length === 10 ? value + "T12:00:00-03:00" : value);
}

function publicationLabel(value, today, yesterday) {
  const date = timestamp(value);
  const localDay = dayFormat.format(date);
  const relative = localDay === today ? "Hoy" : localDay === yesterday ? "Ayer" : "";
  const time = value.length === 10 ? "" : ` · ${timeFormat.format(date)}`;
  return (relative || shortDate.format(date)) + time;
}

function publicationDate(value, localDates) {
  const element = node("time", publicationLabel(value, ...localDates));
  element.dateTime = value;
  const date = timestamp(value);
  element.title = fullDate.format(date) + (value.length === 10 ? "" : ` · ${timeFormat.format(date)} h`);
  return element;
}

function localDays() {
  const now = Date.now();
  return [dayFormat.format(now), dayFormat.format(now - day)];
}

function refreshPublicationLabels() {
  const dates = localDays();
  if (dates[0] === displayedDay) return;
  for (const time of document.querySelectorAll(".story-meta time")) {
    time.textContent = publicationLabel(time.dateTime, ...dates);
  }
  displayedDay = dates[0];
}

function story(article, localDates, featured = false) {
  const section = node("p", article.kind === "notice" ? "Comunicado oficial" : article.category, "label");
  section.dataset.topic = section.textContent;
  const heading = node(featured && !phone.matches ? "h2" : "h3");
  if (featured && desktopLayout) heading.tabIndex = -1;
  heading.append(anchor(article.title, article.url));
  const publisher = sources.get(article.source);
  const meta = node("p", null, "byline story-meta");
  meta.append(node("span", publisher.name, "source-tag"), publicationDate(article.published, localDates));
  const related = (relations.get(article.id) ?? []).filter(item => matchingIds.has(item.id));
  if (!related.length) return [section, heading, meta];
  const coverage = node("details", null, "related-coverage");
  const list = node("ul");
  for (const item of related) {
    const row = node("li");
    row.append(anchor(item.title, item.url), node("span", sources.get(item.source).name, "related-source"));
    list.append(row);
  }
  coverage.append(node("summary", `Coberturas relacionadas (${related.length})`), list);
  return [section, heading, meta, coverage];
}

function storyCard(article, localDates) {
  const card = node("article", null, article.kind === "notice" ? "story notice" : "story");
  card.dataset.articleId = article.id;
  card.append(...story(article, localDates));
  return card;
}

function showEmpty(message, button) {
  elements.empty.hidden = false;
  elements["empty-message"].textContent = message;
  elements.recover.textContent = button || "";
  elements.recover.hidden = !button;
}

function updateFilterControls() {
  const count = [elements.category.value, elements.source.value, elements.sort.value === "oldest"].filter(Boolean).length;
  elements["filter-label"].textContent = count ? `Filtros (${count})` : "Filtros";
  elements["filter-toggle"].setAttribute("aria-expanded", String(filterOpen));
  elements["clear-filters"].hidden = (!phone.matches && !desktopLayout) || !(count || elements.search.value.trim());
  const rail = elements["category-rail"];
  for (const chip of rail.children) {
    const active = chip.value === elements.category.value;
    const changed = chip.getAttribute("aria-pressed") !== String(active);
    chip.setAttribute("aria-pressed", String(active));
    if (active && changed && rail.clientWidth &&
        (chip.offsetLeft < rail.scrollLeft || chip.offsetLeft + chip.offsetWidth > rail.scrollLeft + rail.clientWidth)) {
      rail.scrollLeft = chip.offsetLeft;
    }
  }
}

function loadDesktop() {
  if (desktopLoad) return desktopLoad;
  const initialStyle = byId("desktop-style");
  const stylesheet = initialStyle || node("link");
  if (!initialStyle) {
    stylesheet.rel = "stylesheet";
    stylesheet.href = new URL("./desktop.css", import.meta.url);
    stylesheet.media = "(width > 960px), (width > 760px) and (height > 480px), (width > 760px) and (orientation: portrait)";
  }
  const css = stylesheet.sheet ? Promise.resolve() : new Promise((resolve, reject) => {
    stylesheet.addEventListener("load", resolve, { once: true });
    stylesheet.addEventListener("error", reject, { once: true });
  });
  if (!initialStyle) document.head.append(stylesheet);
  desktopLoad = Promise.all([import("./desktop.mjs"), css]).then(([module]) =>
    module.createDesktopView(elements, navigate, () => ({ edition, sources }), applySearch)).catch(() => {
    stylesheet.remove();
    document.documentElement.classList.remove("desktop-layout");
    desktopLoad = undefined;
    return null;
  });
  return desktopLoad;
}

function positionPhoneCover() {
  if (!phone.matches) return;
  const { cover } = elements;
  const overview = elements["edition-overview"];
  const { matches: compact } = compactPortrait;
  if ((compact ? overview.previousElementSibling : overview.nextElementSibling) === cover) return;
  // DOM order keeps the headline and the agenda shortcut in their visual tab order.
  const focus = cover.contains(document.activeElement) ? document.activeElement : null;
  if (compact) overview.before(cover);
  else overview.after(cover);
  focus?.focus({ preventScroll: true });
}

async function arrangeMobile() {
  if (!phone.matches && !desktop) desktop = await loadDesktop();
  const enabled = !phone.matches && !!desktop;
  if (desktopLayout !== enabled) {
    desktopLayout = enabled;
    desktop.arrange(enabled);
    if (!enabled && labels[currentSection]) elements["news-heading"].textContent = labels[currentSection];
  } else if (!enabled) document.documentElement.classList.remove("desktop-layout");
  if (phone.matches) positionPhoneCover();
  else if (!desktopLayout) elements.noticias.before(elements.cover);
  if (edition) {
    updateMetadata(false);
    renderArticles();
    renderAgenda();
  }
  else updateFilterControls();
}

function titleLink(card) {
  return card.querySelector("h2 a, h3 a");
}

function readingPosition() {
  if ((!phone.matches && !desktopLayout) || elements.noticias.hidden || elements.list.getBoundingClientRect().top >= 0) return null;
  const limit = desktopLayout ? header.getBoundingClientRect().bottom : 0;
  const story = [...elements.list.querySelectorAll(".story")].find(card => card.getBoundingClientRect().bottom > limit);
  if (!story) return null;
  return { href: titleLink(story).href, top: story.getBoundingClientRect().top };
}

function storyList() {
  const featuredId = elements.lead.dataset.articleId;
  return featuredId ? exportArticles.filter(article => article.id !== featuredId) : exportArticles;
}

function upcomingEvents() {
  const now = Date.now();
  return agendaEvents(edition?.events ?? [], dayFormat.format(now), { now });
}

function updateUpcomingCount() {
  if (!edition) return;
  if (!elements["edition-overview"].hidden) elements["edition-events"].textContent = upcomingEvents().length;
  if (desktopLayout) desktop.updatePractical(upcomingEvents());
}

function renderArticles(anchorUrl) {
  const filters = {
    query: elements.search.value,
    category: elements.category.value,
    source: elements.source.value,
    order: elements.sort.value,
    section: currentSection,
  };
  const searching = !!(filters.query.trim() || filters.category || filters.source);
  const filtered = searching || filters.order === "oldest";
  exportArticles = filterArticles(edition.articles, sources, filters);
  matchingIds = new Set(exportArticles.map(({ id }) => id));
  const featured = !filtered && currentSection === "noticias" ? selectLead(exportArticles, relations) : undefined;
  const showCover = !!featured;
  const desks = desktopLayout && showCover;
  elements.cover.hidden = !showCover;
  if (desktopLayout) desktop.showHome(desks, currentSection === "noticias" && !filtered);
  elements["edition-overview"].hidden = !showCover || !phone.matches;
  if (showCover) {
    if (!coverImage.hasAttribute("src")) {
      coverSource.srcset = coverSource.dataset.srcset;
      coverImage.src = coverImage.dataset.src;
    }
    elements.lead.dataset.articleId = featured.id;
  } else {
    delete elements.lead.dataset.articleId;
  }
  if (!elements["edition-overview"].hidden) {
    elements["edition-articles"].textContent = exportArticles.length;
    elements["edition-sources"].textContent = new Set(exportArticles.map(article => article.source)).size;
    updateUpcomingCount();
  }
  const dates = localDays();
  displayedDay = dates[0];
  elements.lead.replaceChildren(...(showCover ? story(featured, dates, true) : []));
  updateUpcomingCount();
  const collection = storyList();
  if (anchorUrl) {
    visibleCount = Math.max(visibleCount, collection.findIndex(article => article.url === anchorUrl) + 1);
  }
  const page = pageArticles(collection, visibleCount);
  const cardFor = article => storyCard(article, dates);
  elements.list.replaceChildren(...(desks
    ? desktop.renderMesas([featured, ...collection], cardFor, expandedDesks, anchorUrl) : page.articles.map(cardFor)));
  elements.list.setAttribute("aria-busy", "false");
  elements.more.hidden = desks || !page.hasMore;
  elements.download.disabled = !exportArticles.length;
  elements["export-status"].textContent = "";
  const count = exportArticles.length;
  const showCount = searching || (phone.matches && !showCover) || (desktopLayout && !desks);
  elements["result-count"].textContent = showCount ? (count === 1 ? "1 noticia" : `${count} noticias`) : "";
  if (desktopLayout) elements["news-heading"].textContent = filtered && currentSection === "noticias" ? "Resultados" : labels[currentSection] ?? "Últimas noticias";
  updateFilterControls();
  elements.empty.hidden = !!count;
  if (!count) {
    if (filtered) showEmpty("No hay noticias que coincidan con estos filtros.", "Limpiar filtros");
    else if (currentSection !== "noticias") showEmpty("No hay noticias en esta sección en la edición disponible.");
    else showEmpty("Aún no hay noticias disponibles en esta edición.", "Volver a cargar");
  }
}

function renderAgenda() {
  const dateField = elements["agenda-date"];
  const value = dateField.value.trim();
  const match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/u.exec(value);
  const date = match ? `${match[3]}-${match[2].padStart(2, "0")}-${match[1].padStart(2, "0")}` : "";
  const invalid = !!value && !validDay(date);
  dateField.setAttribute("aria-invalid", String(invalid));
  if (invalid) dateField.setAttribute("aria-describedby", "agenda-count");
  else dateField.removeAttribute("aria-describedby");
  const filters = { date, category: elements["agenda-category"].value,
    past: elements["agenda-period"].value === "past", changes: elements["agenda-period"].value === "changes",
    now: Date.now() };
  const events = invalid ? [] : agendaEvents(edition?.events ?? [], dayFormat.format(new Date()), filters);
  const filtered = filters.date || filters.category || filters.changes || filters.past;
  elements["agenda-count"].textContent = invalid ? "Ingresá una fecha válida en formato día/mes/año."
    : filtered ? `${events.length} ${events.length === 1 ? "actividad" : "actividades"}` : "";
  elements["agenda-empty"].hidden = invalid || !!events.length;
  elements["agenda-empty"].textContent = edition
    ? "No hay actividades verificadas para esta selección." : "Todavía no se pudo cargar la agenda.";
  const statuses = { cancelled: "Cancelada", rescheduled: "Reprogramada", postponed: "Postergada" };
  elements.events.replaceChildren(...events.map(event => {
    const card = node("article", null, "story event-card");
    if (desktopLayout) {
      const date = desktop.desktopDate(event.day);
      const badge = node("time", "", "date-badge");
      badge.dateTime = event.start;
      badge.title = desktop.desktopDate(event.start).full;
      badge.append(node("span", date.month), node("strong", date.day));
      card.append(badge);
    }
    const heading = node("h3");
    heading.append(anchor(event.title, event.url));
    const date = node("time", shortDate.format(timestamp(event.start)));
    date.dateTime = event.start;
    const when = node("p", null, "byline");
    when.append(date);
    if (event.start.length !== 10) when.append(" · " + timeFormat.format(timestamp(event.start)));
    if (event.end) {
      const differentDay = event.until !== event.day;
      const end = event.end.length === 10 || differentDay ? shortDate.format(timestamp(event.end))
        : timeFormat.format(timestamp(event.end));
      when.append(" – ", end);
    }
    if (event.start.length === 10) when.append(" · Horario sin confirmar");
    card.append(node("p", statuses[event.status] ? `${event.category} · ${statuses[event.status]}` : event.category, "label"),
      heading, when, node("p", event.place || "Lugar sin confirmar", "byline"));
    const access = [event.price, event.access].filter(Boolean).join(" · ");
    if (access) card.append(node("p", access, "byline"));
    const credits = [...new Set([event.organizer, event.source].filter(Boolean))];
    card.append(node("p", credits.join(" · "), "byline"));
    if (event.officialUrl && event.officialUrl !== event.url) card.append(anchor("Sitio de la actividad", event.officialUrl, "read-link"));
    return card;
  }));
}

function sectionHeading() {
  if (currentSection === "agenda") return byId("agenda-heading");
  if (currentSection === "servicios") return byId("services-heading");
  if (desktopLayout && currentSection === "noticias" && !elements.cover.hidden) return elements.lead.querySelector("h2");
  return elements["news-heading"];
}

function updateNewsOptions() {
  if (!edition) return;
  const articles = sectionArticles(edition.articles, currentSection);
  const categories = [...new Set(articles.map(article => article.category))].sort((a, b) => a.localeCompare(b, "es-AR"));
  const publishers = new Set(articles.map(article => article.source));
  setOptions(elements.category, categories.map(name => [name, name]));
  setOptions(elements.source, edition.sources.filter(source => publishers.has(source.id)).map(source => [source.id, source.name]));
  elements.category.closest("label").hidden = currentSection === "deportes" || currentSection === "cultura";
  const rail = elements["category-rail"];
  rail.hidden = elements.category.closest("label").hidden || categories.length === 0;
  rail.replaceChildren(...[...elements.category.options].map(option => {
    const chip = node("button", option.value || "Todas");
    chip.type = "button";
    chip.value = option.value;
    return chip;
  }));
}

function selectSection(section, saved) {
  currentSection = section;
  const news = Object.hasOwn(labels, section);
  const heading = labels[section] ?? byId(section === "agenda" ? "agenda-heading" : "services-heading").textContent;
  document.title = `${heading} · Casares News`;
  elements.noticias.hidden = !news;
  elements.agenda.hidden = section !== "agenda";
  elements.servicios.hidden = section !== "servicios";
  navigation.forEach(link => {
    if (link.dataset.section === section) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  if (news) elements["news-heading"].textContent = labels[section];
  updateNewsOptions();
  if (!edition) initialReading = saved;
  else if (saved) restoreFilters(saved);
  if (edition) renderArticles();
  if (section === "agenda") renderAgenda();
  elements.avanzado.hidden = !news;
}

function captureReading() {
  return { section: currentSection, scroll: window.scrollY, count: visibleCount, filterOpen,
    ...(desktopLayout && { desks: [...expandedDesks] }),
    values: Object.fromEntries(filterFields.map(id => [id, elements[id].value])) };
}

function enterHistory(state) {
  readingEntry = state?.readingEntry ?? crypto.getRandomValues(new Uint32Array(2)).join("-");
  if (!state?.readingEntry) history.replaceState({ ...state, readingEntry }, "");
  return entryReadings.get(readingEntry) ?? state?.reading;
}

function restoreFilters(saved) {
  for (const id of filterFields) {
    const control = elements[id];
    let value = saved.values[id];
    if (id === "agenda-date" && typeof value === "string" && validDay(value)) value = value.split("-").reverse().join("/");
    if (typeof value === "string" &&
        (control.tagName !== "SELECT" || [...control.options].some(option => option.value === value))) control.value = value;
  }
  visibleCount = saved.count;
  filterOpen = saved.filterOpen;
  if (desktopLayout && Array.isArray(saved.desks)) {
    expandedDesks.clear();
    saved.desks.forEach(id => expandedDesks.add(id));
  }
}

function resetNewsFilters() {
  elements.filters.reset();
  visibleCount = PAGE_SIZE;
  filterOpen = false;
}

function useHash(saved) {
  const section = location.hash.slice(1);
  const route = saved?.section || navigation.find(link => link.dataset.section === section)?.dataset.section;
  if (route || !section) {
    const next = route || "noticias";
    if (currentSection !== next) resetNewsFilters();
    if (saved || currentSection !== next) selectSection(next, saved);
    if (saved && edition) window.scrollTo(0, saved.scroll);
  }
  if (section === "avanzado") {
    if (!Object.hasOwn(labels, currentSection)) selectSection("noticias");
    elements.avanzado.open = true;
  } else if (section === "fuentes") {
    byId("fuentes").open = true;
  }
}

function navigate(event) {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  const link = event.currentTarget;
  const next = link.dataset.section;
  if (location.hash !== link.hash) {
    const reading = captureReading();
    entryReadings.set(readingEntry, reading);
    history.replaceState({ readingEntry, reading }, "");
    history.pushState(null, "", link.hash);
    enterHistory(null);
  }
  if (currentSection !== next) {
    resetNewsFilters();
    if (link === elements["agenda-shortcut"]) elements["agenda-filters"].reset();
    selectSection(next);
  }
  sectionHeading().focus({ preventScroll: true });
  if (phone.matches) window.scrollTo(0, 0);
  else (Object.hasOwn(labels, currentSection) ? elements.noticias : byId(currentSection)).scrollIntoView();
}

function applySearch(query) {
  if (currentSection !== "noticias") navigation[0].click();
  resetNewsFilters();
  elements.search.value = query;
  renderArticles();
  elements.search.focus();
}

for (const link of [...navigation, elements["agenda-shortcut"]]) {
  link.addEventListener("click", navigate);
}
selectSection("noticias");
await arrangeMobile();
if (typeof phone.addEventListener === "function") phone.addEventListener("change", arrangeMobile);
else phone.addListener?.(arrangeMobile);
if (typeof compactPortrait.addEventListener === "function") compactPortrait.addEventListener("change", positionPhoneCover);
else compactPortrait.addListener?.(positionPhoneCover);
useHash(enterHistory(history.state));
history.scrollRestoration = "manual";
window.addEventListener("popstate", event => {
  if (edition) entryReadings.set(readingEntry, captureReading());
  useHash(enterHistory(event.state));
  if (event.state?.reading || navigation.some(link => link.hash === location.hash) || !location.hash) {
    sectionHeading().focus({ preventScroll: true });
  }
});
window.addEventListener("pagehide", () => {
  if (edition) history.replaceState({ readingEntry, reading: captureReading() }, "");
});
elements["agenda-filters"].addEventListener("submit", event => {
  event.preventDefault();
  renderAgenda();
});
elements["agenda-filters"].addEventListener("change", renderAgenda);

function setOptions(select, options) {
  const value = select.value;
  select.replaceChildren(select.options[0], ...options.map(([id, title]) => new Option(title, id)));
  if (options.some(([id]) => id === value)) select.value = value;
}

function editionStatus(message) {
  const status = elements["edition-status"];
  if (status.textContent !== message) status.textContent = message;
}

function updateMetadata(updateSources = true) {
  const acquired = edition.deployment?.hasLive ?? edition.sources.some(source => source.lastSuccess);
  const date = acquired ? edition.deployment?.publishedAt ?? edition.lastAttempt : edition.seedDate;
  elements["edition-date"].hidden = !date;
  if (date) {
    const format = desktopLayout ? desktop.desktopDate(date) : null;
    elements["edition-date"].textContent = format ? `Edición · ${format.label.split(" · ")[0]}` : `Edición del ${fullDate.format(timestamp(date))}`;
    elements["edition-date"].title = format?.full ?? "";
    elements["edition-date"].dateTime = date;
  }
  if (!acquired) {
    editionStatus(edition.lastAttempt
      ? "Edición de respaldo · Fuentes sin actualización" : "Edición de respaldo");
  } else {
    const newest = edition.articles[0]?.published;
    editionStatus(newest && Date.now() - timestamp(newest) > 7 * day
      ? "Las últimas noticias de esta edición pueden estar desactualizadas." : "");
  }
  if (updateSources) {
    const latest = new Map();
    for (const article of edition.articles) {
      const prior = latest.get(article.source);
      if (!prior || timestamp(article.published) > timestamp(prior)) latest.set(article.source, article.published);
    }
    elements["source-list"].replaceChildren(...edition.sources.map(source => {
      const row = node("li");
      row.append(anchor(source.name, source.url));
      const date = latest.get(source.id);
      const note = node("p", date ? "Última en esta edición: " : "Sin titulares en esta edición.", "source-date");
      if (date) {
        const time = node("time", shortDate.format(timestamp(date)));
        time.dateTime = date;
        note.append(time);
      }
      row.append(note);
      return row;
    }));
  }
  const report = byId("report-link");
  report.hidden = !edition.reportUrl;
  if (edition.reportUrl) report.href = edition.reportUrl;
}

function applyEdition(candidate, anchorUrl) {
  const changed = candidate.key !== activeReadingKey;
  edition = candidate.data;
  sources = candidate.sources;
  lastPayload = candidate.payload;
  updateMetadata(changed);
  if (!changed) return;
  relations = relatedArticles(edition.articles);
  activeReadingKey = candidate.key;
  pendingEdition = undefined;
  elements["new-edition"].hidden = true;
  elements["update-status"].textContent = "";

  updateNewsOptions();
  elements.filters.hidden = !edition.articles.length;
  const eventCategories = [...new Set((edition.events ?? []).map(event => event.category))].sort((a, b) => a.localeCompare(b, "es-AR"));
  setOptions(elements["agenda-category"], eventCategories.map(category => [category, category]));
  elements["agenda-filters"].hidden = !eventCategories.length;
  const saved = initialReading;
  initialReading = undefined;
  if (saved) restoreFilters(saved);
  renderArticles(anchorUrl);
  renderAgenda();
  if (desktopLayout) desktop.refreshSearch();
  if (saved) window.scrollTo(0, saved.scroll);
}

async function loadEdition() {
  refreshPublicationLabels();
  updateUpcomingCount();
  if (loading) return;
  loading = true;
  if (!edition) {
    editionStatus("Cargando la edición…");
    elements.empty.hidden = true;
    elements.list.setAttribute("aria-busy", "true");
  }
  let timeout;
  let problem = "No se pudo conectar con el sitio";
  try {
    let signal;
    if (typeof AbortSignal.timeout === "function") {
      signal = AbortSignal.timeout(8000);
    } else {
      const controller = new AbortController();
      signal = controller.signal;
      timeout = setTimeout(() => controller.abort(), 8000);
    }
    const response = await fetch(new URL("../news.json", import.meta.url), {
      cache: "no-store", signal,
    });
    if (!response.ok) {
      problem = "Edición no disponible en el sitio";
      throw new Error("Edition request failed");
    }
    const payload = await response.text();
    if (payload === lastPayload) {
      lastSuccessfulLoad = Date.now();
      updateMetadata(false);
      return;
    }
    problem = "La edición recibida no es válida";
    const data = JSON.parse(payload);
    const candidate = { data, sources: verifyEdition(data), payload, key: readingKey(data) };
    lastSuccessfulLoad = Date.now();
    // A lagging cache must not replace a newer edition or its pending notice.
    const latest = pendingEdition?.data.deployment ?? edition?.deployment;
    if (latest && data.deployment && Date.parse(data.deployment.publishedAt) < Date.parse(latest.publishedAt)) {
      updateMetadata(false);
      return;
    }
    if (edition && (edition.articles.length || edition.events?.length) && candidate.key !== activeReadingKey) {
      updateMetadata(false);
      pendingEdition = candidate;
      elements["new-edition"].hidden = false;
      const status = elements["update-status"];
      if (status.textContent !== "Nueva edición disponible") status.textContent = "Nueva edición disponible";
      return;
    }
    applyEdition(candidate);
  } catch {
    elements.list.setAttribute("aria-busy", "false");
    editionStatus(edition ? `${problem} · Mostrando la edición disponible` : problem);
    if (!edition) showEmpty("No se pudo cargar la edición. Volvé a intentar.", "Reintentar");
  } finally {
    if (timeout !== undefined) clearTimeout(timeout);
    loading = false;
  }
}

elements["new-edition"].addEventListener("click", () => {
  if (!pendingEdition) return;
  const position = readingPosition();
  if (!position) visibleCount = PAGE_SIZE;
  applyEdition(pendingEdition, position?.href);
  if (position) {
    const card = [elements.lead, ...elements.list.querySelectorAll(".story")].find(story => titleLink(story)?.href === position.href);
    if (card) {
      window.scrollBy(0, card.getBoundingClientRect().top - position.top);
      titleLink(card).focus({ preventScroll: true });
      return;
    }
  }
  (Object.hasOwn(labels, currentSection) ? elements.noticias : byId(currentSection)).focus({ preventScroll: true });
});

elements.filters.addEventListener("submit", event => {
  event.preventDefault();
  if (phone.matches && document.activeElement === elements.search) elements.search.blur();
});
elements.search.addEventListener("focus", () => document.body.classList.add("search-active"));
elements.search.addEventListener("blur", () => document.body.classList.remove("search-active"));
elements.filters.addEventListener("input", () => {
  visibleCount = PAGE_SIZE;
  renderArticles();
});
elements["category-rail"].addEventListener("click", event => {
  const chip = event.target.closest("button");
  if (!chip || chip.value === elements.category.value) return;
  elements.category.value = chip.value;
  elements.category.dispatchEvent(new Event("input", { bubbles: true }));
});
elements["filter-toggle"].addEventListener("click", () => {
  filterOpen = !filterOpen;
  updateFilterControls();
});
elements["clear-filters"].addEventListener("click", () => {
  resetNewsFilters();
  renderArticles();
  (desktopLayout ? elements.search : elements["filter-toggle"]).focus({ preventScroll: true });
});
elements.recover.addEventListener("click", () => {
  if (!edition || !edition.articles.length) {
    void loadEdition();
  } else {
    resetNewsFilters();
    renderArticles();
    elements.search.focus();
  }
});
elements.more.addEventListener("click", () => {
  const offset = visibleCount;
  visibleCount += PAGE_SIZE;
  // Keep existing nodes so keyboard focus and reading position survive pagination.
  const list = storyList();
  const newArticles = list.slice(offset, visibleCount);
  const dates = localDays();
  for (const article of newArticles) {
    elements.list.append(storyCard(article, dates));
  }
  elements.more.hidden = list.length <= visibleCount;
  elements.list.children[offset]?.querySelector("a").focus();
});

elements.download.addEventListener("click", async () => {
  const format = elements.format.value;
  const articles = exportArticles;
  const publishers = sources;
  try {
    const { formats, serialize } = await import("./semantic.mjs");
    const { mime, extension } = formats[format];
    const data = new Blob([serialize(format, articles, publishers)], { type: mime + ";charset=utf-8" });
    const objectUrl = URL.createObjectURL(data);
    const save = anchor("", objectUrl);
    save.download = `casares-news.${extension}`;
    document.body.append(save);
    save.click();
    save.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    elements["export-status"].textContent = `Descarga preparada · ${articles.length} noticias`;
  } catch {
    elements["export-status"].textContent = "No se pudo preparar la descarga. Podés reintentar.";
  }
});

window.addEventListener("online", loadEdition);
function loadVisibleEdition() {
  if (!document.hidden && (!phone.matches || Date.now() - lastSuccessfulLoad >= 30_000)) void loadEdition();
}
document.addEventListener("visibilitychange", loadVisibleEdition);
window.addEventListener("pageshow", event => { if (event.persisted) void loadEdition(); });
setInterval(loadVisibleEdition, 5 * 60 * 1000);
void loadEdition();
