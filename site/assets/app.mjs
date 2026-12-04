import { agendaEvents, filterArticles, pageArticles, PAGE_SIZE, readingKey, searchable, sectionArticles, verifyEdition } from "./model.mjs";
import { formats, serialize } from "./semantic.mjs";

const byId = id => document.getElementById(id);
const elements = Object.fromEntries([
  "cover", "lead", "edition-date", "edition-status", "result-count", "filters", "search", "category",
  "source", "sort", "list", "empty", "empty-message", "recover", "more", "source-list", "format", "clear-filters",
  "download", "export-status", "avanzado", "new-edition", "update-status", "filter-toggle", "filter-label",
  "category-rail", "edition-overview", "edition-articles", "edition-sources", "edition-events", "agenda-shortcut",
  "hero-frame", "desktop-practical", "practica-grid", "desktop-search", "inline-lupa", "desktop-location",
  "search-dialog", "dialog-query", "dialog-results", "dialog-search-form", "close-search", "fuentes",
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
const header = document.querySelector("header.container");
const footer = document.querySelector("footer.container");
const editionBar = header.querySelector(".edition-bar");
const masthead = header.querySelector(".masthead");
const coverImage = elements.cover.querySelector("img");
const filterFields = ["search", "category", "source", "sort", "agenda-date", "agenda-category", "agenda-period"];
let edition;
let sources = new Map();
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
let headerObserver;
let phoneSourcesOpen = false;
let deskSourcesOpen = true;
let desktopServices;
let practicalEvents;
const expandedDesks = new Set();

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value) element.textContent = value;
  return element;
}

function anchor(value, href, className) {
  const element = node("a", value, className);
  element.href = href;
  return element;
}

function timestamp(value) {
  return new Date(value.length === 10 ? value + "T12:00:00-03:00" : value);
}

function publicationLabel(value, today, yesterday) {
  const date = timestamp(value);
  const localDay = dayFormat.format(date);
  const relative = localDay === today ? "Hoy" : localDay === yesterday ? "Ayer" : "";
  return relative ? `${relative}, ${shortDate.format(date)}` : shortDate.format(date);
}

function publicationDate(value, localDates) {
  const desktopLabel = desktopLayout ? desktop.desktopDate(value) : null;
  const element = node("time", desktopLabel?.label ?? publicationLabel(value, ...localDates));
  element.dateTime = value;
  element.title = desktopLabel?.full ?? fullDate.format(timestamp(value));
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
    time.textContent = desktopLayout ? desktop.desktopDate(time.dateTime).label : publicationLabel(time.dateTime, ...dates);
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
  const source = phone.matches ? node("span", publisher.name, "source-tag")
    : anchor(publisher.name, publisher.url, "source-tag");
  meta.append(source, publicationDate(article.published, localDates));
  return [section, heading, meta];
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
  const stylesheet = node("link");
  stylesheet.rel = "stylesheet";
  stylesheet.href = new URL("./desktop.css", import.meta.url);
  stylesheet.media = "(width > 960px), (width > 760px) and (height > 480px), (width > 760px) and (orientation: portrait)";
  const css = new Promise((resolve, reject) => {
    stylesheet.addEventListener("load", resolve, { once: true });
    stylesheet.addEventListener("error", reject, { once: true });
  });
  document.head.append(stylesheet);
  desktopLoad = Promise.all([import("./desktop.mjs"), css]).then(([module]) => module).catch(() => {
    stylesheet.remove();
    desktopLoad = undefined;
    return null;
  });
  return desktopLoad;
}

function arrangeDesktop(enabled) {
  if (desktopLayout === enabled) return;
  desktopLayout = enabled;
  document.documentElement.classList.toggle("desktop-layout", enabled);
  for (const id of ["desktop-search", "inline-lupa", "desktop-location"]) elements[id].hidden = !enabled;
  if (enabled) {
    phoneSourcesOpen = elements.fuentes.open;
    footer.append(elements.fuentes, elements.avanzado);
    elements.fuentes.open = deskSourcesOpen;
    elements.filters.prepend(elements["category-rail"]);
    masthead.append(elements["edition-date"]);
    for (const card of elements.servicios.querySelectorAll(".service-list .story")) {
      card.prepend(desktop.serviceIcon(card.querySelector(".label").textContent));
    }
    if (typeof ResizeObserver === "function") {
      headerObserver ??= new ResizeObserver(() => {
        document.documentElement.style.setProperty("--desk-header-offset", `${Math.ceil(header.getBoundingClientRect().height) + 8}px`);
      });
      headerObserver.observe(header);
    }
  } else {
    deskSourcesOpen = elements.fuentes.open;
    elements.servicios.parentElement.append(elements.fuentes, elements.avanzado);
    elements.fuentes.open = phoneSourcesOpen;
    elements.filters.after(elements["category-rail"]);
    editionBar.prepend(elements["edition-date"]);
    for (const icon of elements.servicios.querySelectorAll(".service-list .service-ico")) icon.remove();
    if (labels[currentSection]) elements["news-heading"].textContent = labels[currentSection];
    elements["search-dialog"].close();
    headerObserver?.disconnect();
  }
}

async function arrangeMobile() {
  if (!phone.matches && !desktop) desktop = await loadDesktop();
  arrangeDesktop(!phone.matches && !!desktop);
  if (phone.matches) elements["edition-overview"].after(elements.cover);
  else if (desktopLayout) elements["hero-frame"].append(elements.cover);
  else elements.noticias.before(elements.cover);
  coverImage.loading = phone.matches ? "eager" : "lazy";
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
  return elements.cover.hidden ? exportArticles : exportArticles.slice(1);
}

function upcomingEvents() {
  const now = Date.now();
  return agendaEvents(edition?.events ?? [], dayFormat.format(now), { now });
}

function updateUpcomingCount() {
  if (!edition) return;
  if (!elements["edition-overview"].hidden) elements["edition-events"].textContent = upcomingEvents().length;
  if (elements["desktop-practical"].hidden) return;
  const events = upcomingEvents();
  const key = JSON.stringify(events);
  if (practicalEvents !== key) {
    desktopServices ??= desktop.serviceEntries(elements.servicios.querySelector(".service-list"));
    desktop.renderPractical(elements["practica-grid"], desktopServices, events);
    practicalEvents = key;
  }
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
  const [featured] = exportArticles;
  const showCover = !!featured && !filtered && currentSection === "noticias";
  const desks = desktopLayout && showCover;
  elements.cover.hidden = !showCover;
  elements["hero-frame"].hidden = !desks;
  elements["desktop-practical"].hidden = !(desktopLayout && currentSection === "noticias" && !filtered);
  elements.noticias.classList.toggle("desk-home", desks);
  elements.list.classList.toggle("mesas-home", desks);
  elements.list.classList.toggle("results-grid", desktopLayout && !desks);
  elements["edition-overview"].hidden = !showCover || !phone.matches;
  if (showCover) {
    if (!coverImage.hasAttribute("src")) coverImage.src = coverImage.dataset.src;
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
  elements.list.replaceChildren(...(desks ? desktop.renderMesas(exportArticles, cardFor, expandedDesks, anchorUrl) : page.articles.map(cardFor)));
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
  const filters = { date: elements["agenda-date"].value, category: elements["agenda-category"].value,
    past: elements["agenda-period"].value === "past", changes: elements["agenda-period"].value === "changes",
    now: Date.now() };
  const events = agendaEvents(edition?.events ?? [], dayFormat.format(new Date()), filters);
  const filtered = filters.date || filters.category || filters.changes || filters.past;
  elements["agenda-count"].textContent = filtered ? `${events.length} ${events.length === 1 ? "actividad" : "actividades"}` : "";
  elements["agenda-empty"].hidden = !!events.length;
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
  elements.noticias.hidden = !news;
  elements.agenda.hidden = section !== "agenda";
  elements.servicios.hidden = section !== "servicios";
  navigation.forEach(link => {
    if (link.dataset.section === section) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  if (news) elements["news-heading"].textContent = labels[section];
  updateNewsOptions();
  if (saved) {
    if (edition) restoreFilters(saved);
    else initialReading = saved;
  }
  if (edition) renderArticles();
  if (section === "agenda") renderAgenda();
  elements.avanzado.hidden = !news;
}

function captureReading() {
  return { section: currentSection, scroll: window.scrollY, count: visibleCount, filterOpen,
    ...(desktopLayout && { desks: [...expandedDesks] }),
    values: Object.fromEntries(filterFields.map(id => [id, elements[id].value])) };
}

function restoreFilters(saved) {
  for (const id of filterFields) {
    const control = elements[id];
    const value = saved.values[id];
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

for (const link of [...navigation, elements["agenda-shortcut"], ...document.querySelectorAll("[data-desk-route]")]) {
  link.addEventListener("click", event => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const next = link.dataset.section;
    if (location.hash !== link.hash) {
      history.replaceState({ reading: captureReading() }, "");
      history.pushState(null, "", link.hash);
    }
    if (currentSection !== next) {
      resetNewsFilters();
      if (link === elements["agenda-shortcut"]) elements["agenda-filters"].reset();
      selectSection(next);
    }
    sectionHeading().focus({ preventScroll: true });
    if (phone.matches) window.scrollTo(0, 0);
    else (Object.hasOwn(labels, currentSection) ? elements.noticias : byId(currentSection)).scrollIntoView();
  });
}
await arrangeMobile();
if (typeof phone.addEventListener === "function") phone.addEventListener("change", arrangeMobile);
else phone.addListener?.(arrangeMobile);
selectSection("noticias");
useHash(history.state?.reading);
history.scrollRestoration = "manual";
window.addEventListener("popstate", event => {
  useHash(event.state?.reading);
  if (event.state?.reading || navigation.some(link => link.hash === location.hash) || !location.hash) {
    sectionHeading().focus({ preventScroll: true });
  }
});
window.addEventListener("pagehide", () => history.replaceState({ reading: captureReading() }, ""));
elements["agenda-filters"].addEventListener("submit", event => event.preventDefault());
elements["agenda-filters"].addEventListener("input", renderAgenda);

function setOptions(select, options) {
  const value = select.value;
  select.replaceChildren(select.options[0], ...options.map(([id, title]) => new Option(title, id)));
  if (options.some(([id]) => id === value)) select.value = value;
}

function updateMetadata(updateSources = true) {
  const acquired = edition.deployment?.hasLive ?? edition.sources.some(source => source.lastSuccess);
  const date = acquired ? edition.deployment?.publishedAt : edition.seedDate;
  elements["edition-date"].hidden = !date;
  if (date) {
    const format = desktopLayout ? desktop.desktopDate(date) : null;
    elements["edition-date"].textContent = format ? `Edición · ${format.label.split(" · ")[0]}` : `Edición del ${fullDate.format(timestamp(date))}`;
    elements["edition-date"].title = format?.full ?? "";
    elements["edition-date"].dateTime = date;
  }
  if (!acquired) {
    elements["edition-status"].textContent = edition.lastAttempt
      ? "Edición de respaldo · Fuentes sin conexión" : "Edición de respaldo";
  } else {
    const newest = edition.articles[0]?.published;
    elements["edition-status"].textContent = newest && Date.now() - timestamp(newest) > 7 * day
      ? "Las últimas noticias de esta edición pueden estar desactualizadas." : "";
  }
  if (updateSources) {
    elements["source-list"].replaceChildren(...edition.sources.map(source => {
      const row = node("li");
      row.append(anchor(source.name, source.url));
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
  activeReadingKey = candidate.key;
  pendingEdition = undefined;
  elements["new-edition"].hidden = true;
  elements["update-status"].textContent = "";
  updateMetadata();
  if (!changed) return;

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
  if (elements["search-dialog"].open) renderDialogSearch();
  if (saved) window.scrollTo(0, saved.scroll);
}

async function loadEdition() {
  refreshPublicationLabels();
  updateUpcomingCount();
  if (loading) return;
  loading = true;
  if (!edition) {
    elements["edition-status"].textContent = "Cargando la edición…";
    elements.empty.hidden = true;
    elements.list.setAttribute("aria-busy", "true");
  }
  let timeout;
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
      cache: "no-cache", signal,
    });
    if (!response.ok) throw new Error("Edition request failed");
    const payload = await response.text();
    if (payload === lastPayload) {
      lastSuccessfulLoad = Date.now();
      pendingEdition = undefined;
      elements["new-edition"].hidden = true;
      elements["update-status"].textContent = "";
      updateMetadata(!phone.matches);
      return;
    }
    const data = JSON.parse(payload);
    const candidate = { data, sources: verifyEdition(data), payload, key: readingKey(data) };
    lastSuccessfulLoad = Date.now();
    if (edition && (edition.articles.length || edition.events?.length) && candidate.key !== activeReadingKey) {
      pendingEdition = candidate;
      elements["new-edition"].hidden = false;
      const status = elements["update-status"];
      if (status.textContent !== "Nueva edición disponible") status.textContent = "Nueva edición disponible";
      return;
    }
    applyEdition(candidate);
  } catch {
    elements.list.setAttribute("aria-busy", "false");
    elements["edition-status"].textContent = edition
      ? "Sin conexión · Mostrando la edición disponible" : "Edición no disponible";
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

function globalHeadlines(query) {
  return filterArticles(edition?.articles ?? [], sources, { query, section: "noticias", order: "newest" });
}

function renderDialogSearch() {
  const query = elements["dialog-query"].value.trim();
  const result = elements["dialog-results"];
  if (!query) {
    result.replaceChildren(node("p", "Escribí para buscar en toda la edición."));
    return;
  }
  const words = searchable(query).split(/\s+/u);
  const matches = value => {
    const normalized = searchable(value);
    return words.every(word => normalized.includes(word));
  };
  desktopServices ??= desktop.serviceEntries(elements.servicios.querySelector(".service-list"));
  const groups = [
    ["Titulares", globalHeadlines(query).map(article => [article.title, article.url, sources.get(article.source).name])],
    ["Agenda", (edition?.events ?? []).filter(event => matches([event.title, event.category, event.place].filter(Boolean).join(" ")))
      .map(event => [event.title, event.url, desktop.desktopDate(event.start).label])],
    ["Servicios", desktopServices.filter(service => matches(`${service.title} ${service.category}`))
      .map(service => [service.title, service.href, service.category])],
  ];
  const sections = groups.filter(([, items]) => items.length).map(([title, items]) => {
    const section = node("section", null, "cmd-group");
    const heading = node("h3", `${title} · ${items.length}`);
    const links = items.map(([text, href, context]) => {
      const link = anchor("", href, "cmd-item");
      link.append(node("span", text), node("small", context));
      return link;
    });
    section.append(heading, ...links);
    return section;
  });
  result.replaceChildren(...(sections.length ? sections : [node("p", "No encontramos coincidencias.")]));
}

function openDialogSearch() {
  if (!desktopLayout) return;
  const dialog = elements["search-dialog"];
  if (!dialog.open) {
    elements["dialog-query"].value = elements.search.value;
    renderDialogSearch();
    dialog.showModal();
  }
  elements["dialog-query"].focus();
}

elements["desktop-search"].addEventListener("click", openDialogSearch);
elements["close-search"].addEventListener("click", () => elements["search-dialog"].close());
elements["dialog-query"].addEventListener("input", renderDialogSearch);
elements["dialog-search-form"].addEventListener("submit", event => {
  event.preventDefault();
  const query = elements["dialog-query"].value.trim();
  if (!query || !edition) return;
  if (!globalHeadlines(query).length) {
    elements["dialog-results"].querySelector("a")?.focus();
    return;
  }
  elements["search-dialog"].close();
  if (currentSection !== "noticias") navigation[0].click();
  resetNewsFilters();
  elements.search.value = query;
  renderArticles();
  elements.search.focus();
});
document.addEventListener("keydown", event => {
  if (!desktopLayout || event.altKey || event.shiftKey || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k") return;
  event.preventDefault();
  openDialogSearch();
});

elements.download.addEventListener("click", () => {
  const format = elements.format.value;
  const { mime, extension } = formats[format];
  const data = new Blob([serialize(format, exportArticles, sources)], { type: mime + ";charset=utf-8" });
  const objectUrl = URL.createObjectURL(data);
  const save = anchor("", objectUrl);
  save.download = `casares-news.${extension}`;
  document.body.append(save);
  save.click();
  save.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  elements["export-status"].textContent = `Descarga preparada · ${exportArticles.length} noticias`;
});

window.addEventListener("online", loadEdition);
function loadVisibleEdition() {
  if (!document.hidden && (!phone.matches || Date.now() - lastSuccessfulLoad >= 30_000)) void loadEdition();
}
document.addEventListener("visibilitychange", loadVisibleEdition);
setInterval(loadVisibleEdition, 5 * 60 * 1000);
void loadEdition();
