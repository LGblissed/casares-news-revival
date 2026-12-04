import { agendaEvents, filterArticles, pageArticles, PAGE_SIZE, readingKey, verifyEdition } from "./model.mjs";
import { formats, serialize } from "./semantic.mjs";

const byId = id => document.getElementById(id);
const elements = Object.fromEntries([
  "cover", "lead", "edition-date", "edition-status", "result-count", "filters", "search", "category",
  "source", "sort", "list", "empty", "empty-message", "recover", "more", "source-list", "format", "clear-filters",
  "download", "export-status", "advanced-link", "avanzado", "new-edition",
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
const navigation = [...document.querySelectorAll("[data-section]")];
const phone = matchMedia("(max-width: 600px) and (pointer: coarse)");
const allCategories = elements.category.options[0].textContent;
const allSources = elements.source.options[0].textContent;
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

function story(article, featured = false) {
  const section = node("p", article.kind === "notice" ? "Comunicado oficial" : article.category, "label");
  const heading = node(featured ? "h2" : "h3");
  heading.append(anchor(article.title, article.url));
  const publisher = sources.get(article.source);
  const meta = node("p", null, "byline story-meta");
  const date = node("time", shortDate.format(timestamp(article.published)));
  date.dateTime = article.published;
  meta.append(anchor(publisher.name, publisher.url, "source-tag"), date);
  return [section, heading, meta];
}

function storyCard(article) {
  const card = node("article", null, article.kind === "notice" ? "story notice" : "story");
  card.append(...story(article));
  return card;
}

function showEmpty(message, button) {
  elements.empty.hidden = false;
  elements["empty-message"].textContent = message;
  elements.recover.textContent = button || "";
  elements.recover.hidden = !button;
}

function updateMobileFilters() {
  const active = phone.matches && Boolean(elements.search.value.trim() || elements.category.value ||
    elements.source.value || elements.sort.value === "oldest");
  elements["clear-filters"].hidden = !active;
  elements.filters.classList.toggle("has-clear", active);
}

function arrangeMobile() {
  if (phone.matches) {
    elements.filters.after(elements.cover);
    elements.category.options[0].textContent = "Categoría";
    elements.source.options[0].textContent = "Medio";
  } else if (elements.cover.parentElement === elements.noticias) {
    elements.noticias.before(elements.cover);
    elements.category.options[0].textContent = allCategories;
    elements.source.options[0].textContent = allSources;
  }
  updateMobileFilters();
}

function titleLink(card) {
  return card.querySelector("h3 a");
}

function readingPosition() {
  if (!phone.matches || elements.list.getBoundingClientRect().top >= 0 || elements.noticias.hidden) return null;
  const story = [...elements.list.children].find(card => card.getBoundingClientRect().bottom > 0);
  if (!story) return null;
  return { href: titleLink(story).href, top: story.getBoundingClientRect().top };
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
  elements.cover.hidden = !showCover;
  elements.lead.replaceChildren(...(showCover ? story(featured, true) : []));
  const collection = showCover ? exportArticles.slice(1) : exportArticles;
  if (anchorUrl) {
    visibleCount = Math.max(visibleCount, collection.findIndex(article => article.url === anchorUrl) + 1);
  }
  const page = pageArticles(collection, visibleCount);
  elements.list.replaceChildren(...page.articles.map(storyCard));
  elements.list.setAttribute("aria-busy", "false");
  elements.more.hidden = !page.hasMore;
  elements.download.disabled = !exportArticles.length;
  elements["export-status"].textContent = "";
  const count = exportArticles.length;
  elements["result-count"].textContent = searching ? (count === 1 ? "1 noticia" : `${count} noticias`) : "";
  updateMobileFilters();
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

function selectSection(section) {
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
  if (edition) renderArticles();
  if (section === "agenda") renderAgenda();
  elements.avanzado.hidden = !news;
}

function useHash() {
  const section = location.hash.slice(1);
  if (navigation.some(link => link.dataset.section === section)) {
    if (!phone.matches || currentSection !== section) selectSection(section);
  }
  else if (phone.matches && !section && currentSection !== "noticias") selectSection("noticias");
  else if (section === "avanzado") {
    if (!Object.hasOwn(labels, currentSection)) selectSection("noticias");
    elements.avanzado.open = true;
  } else if (section === "fuentes") {
    byId("fuentes").open = true;
  }
}

for (const link of navigation) {
  link.addEventListener("click", event => {
    const mobileNavigation = phone.matches;
    if (mobileNavigation && (event.defaultPrevented || event.button !== 0 || event.metaKey ||
        event.ctrlKey || event.shiftKey || event.altKey)) return;
    if (currentSection !== link.dataset.section) {
      elements.filters.reset();
      visibleCount = PAGE_SIZE;
    }
    if (!mobileNavigation || currentSection !== link.dataset.section) selectSection(link.dataset.section);
    if (mobileNavigation) {
      event.preventDefault();
      if (location.hash !== link.hash) history.pushState(null, "", link.hash);
      const target = Object.hasOwn(labels, currentSection) ? elements.noticias : byId(currentSection);
      target.focus({ preventScroll: true });
      target.scrollIntoView();
    }
  });
}
arrangeMobile();
if (typeof phone.addEventListener === "function") phone.addEventListener("change", arrangeMobile);
else phone.addListener?.(arrangeMobile);
selectSection("noticias");
useHash();
window.addEventListener("hashchange", useHash);
elements["agenda-filters"].addEventListener("submit", event => event.preventDefault());
elements["agenda-filters"].addEventListener("input", renderAgenda);

function setOptions(select, options) {
  const value = select.value;
  select.replaceChildren(select.options[0], ...options.map(([id, title]) => new Option(title, id)));
  if (options.some(([id]) => id === value)) select.value = value;
}

function updateMetadata(updateSources = true) {
  const acquired = edition.deployment?.hasLive ?? edition.sources.some(source => source.lastSuccess);
  const date = acquired ? edition.deployment?.publishedAt || edition.lastAttempt || edition.seedDate : edition.seedDate;
  elements["edition-date"].textContent = `Edición del ${fullDate.format(timestamp(date))}`;
  elements["edition-date"].dateTime = date;
  elements["edition-date"].hidden = false;
  if (!acquired) {
    elements["edition-status"].textContent = edition.lastAttempt
      ? "Edición de respaldo · Fuentes sin conexión" : "Edición de respaldo";
  } else {
    const newest = edition.articles[0]?.published || date;
    elements["edition-status"].textContent = Date.now() - timestamp(newest) > 7 * day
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
  updateMetadata();
  if (!changed) return;

  const categories = [...new Set(edition.articles.map(article => article.category))].sort((a, b) =>
    a.localeCompare(b, "es-AR"));
  setOptions(elements.category, categories.map(name => [name, name]));
  const articleSources = new Set(edition.articles.map(article => article.source));
  setOptions(elements.source, edition.sources.filter(source => articleSources.has(source.id)).map(source => [source.id, source.name]));
  elements.filters.hidden = !edition.articles.length;
  const eventCategories = [...new Set((edition.events ?? []).map(event => event.category))].sort((a, b) => a.localeCompare(b, "es-AR"));
  setOptions(elements["agenda-category"], eventCategories.map(category => [category, category]));
  elements["agenda-filters"].hidden = !eventCategories.length;
  renderArticles(anchorUrl);
  renderAgenda();
}

async function loadEdition() {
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
      updateMetadata(!phone.matches);
      return;
    }
    const data = JSON.parse(payload);
    const candidate = { data, sources: verifyEdition(data), payload, key: readingKey(data) };
    lastSuccessfulLoad = Date.now();
    if (edition && (edition.articles.length || edition.events?.length) && candidate.key !== activeReadingKey) {
      pendingEdition = candidate;
      elements["new-edition"].hidden = false;
      const status = elements["edition-status"];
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
    const card = [...elements.list.children].find(story => titleLink(story).href === position.href);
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
elements["clear-filters"].addEventListener("click", () => {
  elements.filters.reset();
  visibleCount = PAGE_SIZE;
  renderArticles();
  elements.noticias.focus({ preventScroll: true });
});
elements.recover.addEventListener("click", () => {
  if (!edition || !edition.articles.length) {
    void loadEdition();
  } else {
    elements.filters.reset();
    visibleCount = PAGE_SIZE;
    renderArticles();
    elements.search.focus();
  }
});
elements.more.addEventListener("click", () => {
  const offset = visibleCount;
  visibleCount += PAGE_SIZE;
  // Keep existing nodes so keyboard focus and reading position survive pagination.
  const list = elements.cover.hidden ? exportArticles : exportArticles.slice(1);
  const newArticles = list.slice(offset, visibleCount);
  for (const article of newArticles) {
    elements.list.append(storyCard(article));
  }
  elements.more.hidden = list.length <= visibleCount;
  elements.list.children[offset]?.querySelector("a").focus();
});
elements["advanced-link"].addEventListener("click", () => {
  if (!Object.hasOwn(labels, currentSection)) selectSection("noticias");
  elements.avanzado.open = true;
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
