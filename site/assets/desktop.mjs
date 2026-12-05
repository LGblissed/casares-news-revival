import { filterArticles, searchable } from "./model.mjs";

const zone = "America/Argentina/Buenos_Aires";
const dayMonth = new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "short", timeZone: zone });
const year = new Intl.DateTimeFormat("es-AR", { year: "numeric", timeZone: zone });
const fullDay = new Intl.DateTimeFormat("es-AR", { dateStyle: "full", timeZone: zone });
const clock = new Intl.DateTimeFormat("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: zone });

const topics = [
  { id: "education", title: "Educación & Comunidad", names: ["educacion", "comunidad"] },
  { id: "city", title: "Municipio, Salud & Campo", names: ["municipio", "salud", "campo"] },
  { id: "culture", title: "Deportes & Cultura", names: ["deportes", "cultura"] },
];
const byTopic = new Map(topics.flatMap(({ id, names }) => names.map(name => [name, id])));

export function partitionEdition(articles) {
  const desks = topics.map(({ id, title }) => ({ id, title, articles: [] }));
  const groups = new Map(desks.map(desk => [desk.id, desk.articles]));
  for (const article of articles.slice(5)) {
    const id = byTopic.get(searchable(article.category)) ?? "city";
    groups.get(id).push(article);
  }
  return { lead: articles[0], central: articles.slice(1, 5), desks: desks.filter(desk => desk.articles.length) };
}

export function desktopDate(value, now = Date.now()) {
  const dateOnly = value.length === 10;
  const instant = new Date(dateOnly ? `${value}T12:00:00Z` : value);
  const date = dayMonth.formatToParts(instant);
  const localYear = year.format(instant);
  const day = date.find(part => part.type === "day").value;
  const month = date.find(part => part.type === "month").value.replace(/\.$/u, "");
  const time = dateOnly ? "" : clock.format(instant);
  return {
    label: `${day} ${month}${localYear === year.format(now) ? "" : ` ${localYear}`}${time ? ` · ${time}` : ""}`,
    full: fullDay.format(instant) + (time ? ` · ${time} h` : ""),
    day,
    month,
  };
}

function element(tag, classes, value) {
  const node = document.createElement(tag);
  if (classes) node.className = classes;
  if (value) node.textContent = value;
  return node;
}

function externalLink(title, href, classes) {
  const link = element("a", classes, title);
  link.href = href;
  link.setAttribute("aria-describedby", "external-link-note");
  return link;
}

export function renderMesas(articles, cardFor, expanded, restoreArticle) {
  const { central, desks } = partitionEdition(articles);
  const output = [];
  if (central.length) {
    const section = element("section", "wire-section");
    const header = element("div", "wire-label");
    header.append(element("h2", "", "Últimas noticias · Mesa central"),
      element("p", "", `${articles.length} titulares en la edición`));
    const row = element("div", "wire-grid");
    central.forEach((article, index) => {
      const card = cardFor(article);
      card.classList.add("wire-card");
      const number = element("span", "wire-num", String(index + 2).padStart(2, "0"));
      number.setAttribute("aria-hidden", "true");
      card.firstElementChild.prepend(number);
      row.append(card);
    });
    section.append(header, row);
    output.push(section);
  }
  for (const { id, title, articles: items } of desks) {
    const section = element("section", "mesa-band");
    section.dataset.desk = id;
    const header = element("div", "mesa-head");
    header.append(element("h2", "", title), element("p", "mesa-count", `${items.length} ${items.length === 1 ? "nota" : "notas"}`));
    const row = element("div", "mesa-grid");
    items.slice(0, 4).forEach((article, index) => {
      const card = cardFor(article);
      card.classList.add(index === 0 ? "mesa-lead" : "mesa-sub");
      row.append(card);
    });
    section.append(header, row);
    const extra = items.slice(4);
    if (extra.length) {
      const details = element("details", "mesa-expansion");
      details.open = expanded.has(id) || extra.some(article => article.url === restoreArticle);
      const summary = element("summary", "desk-button");
      const update = () => {
        summary.textContent = details.open ? "Mostrar menos" : `Ver ${extra.length} más`;
        summary.setAttribute("aria-label", `${summary.textContent} · ${title}`);
        if (details.open) expanded.add(id);
        else expanded.delete(id);
      };
      update();
      details.addEventListener("toggle", () => { if (details.isConnected) update(); });
      const grid = element("div", "mesa-extra");
      for (const article of extra) {
        const card = cardFor(article);
        card.classList.add("mesa-extra-item");
        grid.append(card);
      }
      details.append(summary, grid);
      section.append(details);
    }
    output.push(section);
  }
  return output;
}

const icons = {
  Salud: "M12 5v14M5 12h14",
  Contacto: "M6.5 4h3l1.5 4-2 1.5a11 11 0 0 0 5.5 5.5l1.5-2 4 1.5v3a2 2 0 0 1-2.2 2A16 16 0 0 1 4.5 6.2 2 2 0 0 1 6.5 4Z",
  "Servicios públicos": "M7 19H4.8a1.5 1.5 0 0 1-1.3-2.2L6 12m11 7h2.2a1.5 1.5 0 0 0 1.3-2.2L18 12M9.5 5.5 11 3a1.5 1.5 0 0 1 2.6 0L16 7.5",
  default: "M7 3h7l5 5v13H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM14 3v5h5M9 13h6m-6 4h4",
};

export function serviceIcon(category) {
  const ns = "http://www.w3.org/2000/svg";
  const badge = element("span", "service-ico");
  badge.setAttribute("aria-hidden", "true");
  const icon = document.createElementNS(ns, "svg");
  icon.setAttribute("viewBox", "0 0 24 24");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", Object.hasOwn(icons, category) ? icons[category] : icons.default);
  icon.append(path);
  badge.append(icon);
  return badge;
}

export function serviceEntries(container) {
  return [...container.querySelectorAll("article")].map(card => {
    const link = card.querySelector("h3 a");
    return {
      title: link.textContent,
      href: link.href,
      category: card.querySelector(".label").textContent,
      source: card.querySelector(".byline").textContent,
    };
  });
}

export function renderPractical(container, services, events) {
  const serviceGrid = element("div", "services-group");
  serviceGrid.setAttribute("role", "group");
  serviceGrid.setAttribute("aria-label", "Servicios");
  for (const service of services) {
    const link = externalLink("", service.href, "service-card");
    const text = element("div");
    text.append(element("h3", "", service.title), element("p", "", service.category));
    link.append(serviceIcon(service.category), text);
    serviceGrid.append(link);
  }
  const agendaGrid = element("div", "agenda-group");
  agendaGrid.setAttribute("role", "group");
  agendaGrid.setAttribute("aria-label", "Próximas actividades");
  for (const event of events) {
    const link = externalLink("", event.url, "agenda-mini-card");
    const date = desktopDate(event.day);
    const badge = element("time", "date-badge");
    badge.dateTime = event.start;
    badge.title = desktopDate(event.start).full;
    badge.append(element("span", "", date.month), element("strong", "", date.day));
    const text = element("div");
    text.append(element("h3", "", event.title), element("p", "", event.place || event.organizer || event.source));
    link.append(badge, text);
    agendaGrid.append(link);
  }
  if (!events.length) agendaGrid.append(element("p", "agenda-empty-desktop", "No hay actividades próximas confirmadas."));
  container.replaceChildren(serviceGrid, agendaGrid);
}

export function createDesktopView(elements, navigate, getEdition, applySearch) {
  const header = document.querySelector("header.container");
  const footer = document.querySelector("footer.container");
  const editionBar = header.querySelector(".edition-bar");
  const masthead = header.querySelector(".masthead");
  header.querySelector("#theme").insertAdjacentHTML("beforebegin", desktopSearchMarkup);
  elements.search.insertAdjacentHTML("beforebegin", searchIconMarkup);
  elements.list.insertAdjacentHTML("beforebegin", heroFrameMarkup);
  elements.more.parentElement.insertAdjacentHTML("afterend", practicalMarkup);
  footer.querySelector(".credits-note").insertAdjacentHTML("afterend", locationMarkup);
  document.body.insertAdjacentHTML("beforeend", searchDialogMarkup);

  const get = id => document.getElementById(id);
  const hero = get("hero-frame");
  const practical = get("desktop-practical");
  const grid = get("practica-grid");
  const button = get("desktop-search");
  const dialog = get("search-dialog");
  const queryInput = get("dialog-query");
  const results = get("dialog-results");
  const extras = [button, get("inline-lupa"), get("desktop-location")];
  const serviceList = elements.servicios.querySelector(".service-list");
  const services = serviceEntries(serviceList);
  const sourcesPanel = get("fuentes");
  let phoneSourcesOpen;
  let deskSourcesOpen = true;
  let practicalEvents;
  let enabled = false;
  const headerObserver = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
    document.documentElement.style.setProperty("--desk-header-offset", `${Math.ceil(header.getBoundingClientRect().height) + 8}px`);
  }) : null;

  function arrange(active) {
    enabled = active;
    document.documentElement.classList.toggle("desktop-layout", active);
    extras.forEach(control => { control.hidden = !active; });
    if (active) {
      phoneSourcesOpen = sourcesPanel.open;
      footer.insertBefore(sourcesPanel, elements.avanzado);
      sourcesPanel.open = deskSourcesOpen;
      elements.filters.prepend(elements["category-rail"]);
      masthead.append(elements["edition-date"]);
      hero.append(elements.cover);
      for (const card of serviceList.querySelectorAll(".story")) {
        card.prepend(serviceIcon(card.querySelector(".label").textContent));
      }
      headerObserver?.observe(header);
    } else {
      deskSourcesOpen = sourcesPanel.open;
      elements.servicios.parentElement.append(sourcesPanel);
      sourcesPanel.open = phoneSourcesOpen;
      elements.filters.after(elements["category-rail"]);
      editionBar.prepend(elements["edition-date"]);
      for (const icon of serviceList.querySelectorAll(".service-ico")) icon.remove();
      headerObserver?.disconnect();
      dialog.close();
      showHome(false, false);
    }
  }

  function showHome(desks, unfilteredHome) {
    hero.hidden = !desks;
    practical.hidden = !enabled || !unfilteredHome;
    elements.noticias.classList.toggle("desk-home", desks);
    elements.list.classList.toggle("mesas-home", desks);
    elements.list.classList.toggle("results-grid", enabled && !desks);
  }

  function updatePractical(events) {
    if (practical.hidden) return;
    const key = JSON.stringify(events);
    if (practicalEvents === key) return;
    renderPractical(grid, services, events);
    practicalEvents = key;
  }

  function globalHeadlines(query, { edition, sources }) {
    return filterArticles(edition?.articles ?? [], sources, { query, section: "noticias", order: "newest" });
  }

  function renderSearch() {
    const query = queryInput.value.trim();
    if (!query) {
      results.replaceChildren(element("p", "", "Escribí para buscar en toda la edición."));
      return;
    }
    const data = getEdition();
    const words = searchable(query).split(/\s+/u);
    const matches = value => {
      const normalized = searchable(value);
      return words.every(word => normalized.includes(word));
    };
    const groups = [
      ["Titulares", globalHeadlines(query, data).map(article => [article.title, article.url, data.sources.get(article.source).name])],
      ["Agenda", (data.edition?.events ?? []).filter(event => matches([event.title, event.category, event.place].filter(Boolean).join(" ")))
        .map(event => [event.title, event.url, desktopDate(event.start).label])],
      ["Servicios", services.filter(service => matches(`${service.title} ${service.category}`))
        .map(service => [service.title, service.href, service.category])],
    ];
    const sections = groups.filter(([, items]) => items.length).map(([title, items]) => {
      const section = element("section", "cmd-group");
      const heading = element("h3", "", `${title} · ${items.length}`);
      const links = items.map(([text, href, context]) => {
        const link = externalLink("", href, "cmd-item");
        link.append(element("span", "", text), element("small", "", context));
        return link;
      });
      section.append(heading, ...links);
      return section;
    });
    results.replaceChildren(...(sections.length ? sections : [element("p", "", "No encontramos coincidencias.")]));
  }

  function openSearch() {
    if (!dialog.open) {
      queryInput.value = elements.search.value;
      renderSearch();
      dialog.showModal();
    }
    queryInput.focus();
  }

  function closeSearch() {
    dialog.close();
    button.focus({ preventScroll: true });
  }

  practical.querySelectorAll("[data-desk-route]").forEach(link => link.addEventListener("click", navigate));
  button.addEventListener("click", openSearch);
  get("close-search").addEventListener("click", closeSearch);
  dialog.addEventListener("keydown", event => {
    if (!dialog.open || event.key !== "Escape" || event.isComposing) return;
    event.preventDefault();
    closeSearch();
  });
  queryInput.addEventListener("input", renderSearch);
  get("dialog-search-form").addEventListener("submit", event => {
    event.preventDefault();
    const query = queryInput.value.trim();
    const data = getEdition();
    if (!query || !data.edition) return;
    if (!globalHeadlines(query, data).length) {
      results.querySelector("a")?.focus();
      return;
    }
    dialog.close();
    applySearch(query);
  });
  document.addEventListener("keydown", event => {
    if (!enabled || event.altKey || event.shiftKey || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k") return;
    event.preventDefault();
    openSearch();
  });

  return { arrange, showHome, desktopDate, renderMesas, updatePractical,
    refreshSearch() { if (dialog.open) renderSearch(); },
  };
}

const desktopSearchMarkup = `<button type="button" id="desktop-search" class="desk-button" aria-haspopup="dialog" aria-keyshortcuts="Control+K Meta+K" hidden>
        <svg class="lupa-ornamental" viewBox="0 0 40 40" aria-hidden="true"><use href="#desk-lupa"/></svg>Buscar
      </button>`;

const searchIconMarkup = `<svg id="inline-lupa" class="lupa-ornamental" viewBox="0 0 40 40" aria-hidden="true" hidden><use href="#desk-lupa"/></svg>`;

const heroFrameMarkup = `<div id="hero-frame" class="hero-frame" hidden></div>`;

const practicalMarkup = `<section id="desktop-practical" class="practical" aria-labelledby="practical-heading" hidden>
        <div class="mesa-head"><h2 id="practical-heading">Servicios &amp; Agenda</h2>
          <div class="desk-actions"><a class="desk-button" href="#agenda" data-section="agenda" data-desk-route>Agenda completa</a>
            <a class="desk-button" href="#servicios" data-section="servicios" data-desk-route>Todos los servicios</a></div>
        </div>
        <div id="practica-grid" class="practica-grid"></div>
      </section>`;

const searchDialogMarkup = `<dialog id="search-dialog" class="modal-box" aria-label="Buscar en toda la edición">
    <form id="dialog-search-form" class="cmd-top" role="search" aria-label="Buscar en toda la edición">
      <svg class="lupa-ornamental" viewBox="0 0 40 40" aria-hidden="true"><use href="#desk-lupa"/></svg>
      <label class="sr-only" for="dialog-query">Buscar titulares, actividades o servicios</label>
      <input id="dialog-query" type="search" placeholder="Buscar titulares, actividades o servicios…" maxlength="160" autocomplete="off" autofocus>
      <button type="button" id="close-search" class="desk-button" aria-label="Cerrar búsqueda">Esc</button>
    </form>
    <div id="dialog-results" class="cmd-results"></div>
  </dialog>
  <svg width="0" height="0" aria-hidden="true" focusable="false" class="desk-symbols">
    <symbol id="desk-lupa" viewBox="0 0 40 40">
      <defs><linearGradient id="desk-lupa-gradient" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="var(--accent)"/><stop offset="100%" stop-color="var(--gold)"/></linearGradient>
        <clipPath id="desk-lupa-clip"><circle cx="17.5" cy="17.5" r="10.4"/></clipPath></defs>
      <circle cx="17.5" cy="17.5" r="14.2" fill="none" stroke="var(--gold)" stroke-width=".65" opacity=".45"/>
      <path d="M17.5 3.3v.01m0 28.39v.01M3.3 17.5h.01m28.39 0h.01" fill="none" stroke="var(--gold)" stroke-width="2.2" stroke-linecap="round"/>
      <path d="m25.6 25.6 2.5 2.5" stroke="var(--gold)" stroke-width="3.2" stroke-linecap="round"/>
      <path d="m28 28 7.6 7.6" stroke="var(--accent)" stroke-width="4.4" stroke-linecap="round"/>
      <path d="m28.6 27.4 6.4 6.4" stroke="var(--paper)" stroke-width=".85" stroke-linecap="round" opacity=".35"/>
      <circle cx="17.5" cy="17.5" r="10.6" fill="var(--lupa-core)"/>
      <g clip-path="url(#desk-lupa-clip)" fill="none" stroke="url(#desk-lupa-gradient)" stroke-width=".62">
        <circle cx="21.05" cy="17.50" r="6.75"/><circle cx="20.70" cy="19.04" r="6.75"/>
        <circle cx="19.71" cy="20.28" r="6.75"/><circle cx="18.29" cy="20.96" r="6.75"/>
        <circle cx="16.71" cy="20.96" r="6.75"/><circle cx="15.29" cy="20.28" r="6.75"/>
        <circle cx="14.30" cy="19.04" r="6.75"/><circle cx="13.95" cy="17.50" r="6.75"/>
        <circle cx="14.30" cy="15.96" r="6.75"/><circle cx="15.29" cy="14.72" r="6.75"/>
        <circle cx="16.71" cy="14.04" r="6.75"/><circle cx="18.29" cy="14.04" r="6.75"/>
        <circle cx="19.71" cy="14.72" r="6.75"/><circle cx="20.70" cy="15.96" r="6.75"/>
      </g>
      <circle cx="17.5" cy="17.5" r="3.1" fill="var(--lupa-core)" stroke="var(--gold)" stroke-width=".9"/>
      <circle cx="17.5" cy="17.5" r="10.6" fill="none" stroke="url(#desk-lupa-gradient)" stroke-width="1.65"/>
    </symbol>
  </svg>`;

const locationMarkup = `<p id="desktop-location" hidden>Carlos Casares, Buenos Aires</p>`;
