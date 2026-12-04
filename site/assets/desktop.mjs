import { searchable } from "./model.mjs";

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
  Meteorología: "M12 4 3 19h18L12 4Zm0 6v4m0 3h.01",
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
  serviceGrid.setAttribute("aria-label", "Servicios");
  for (const service of services) {
    const link = externalLink("", service.href, "service-card");
    const text = element("div");
    text.append(element("h3", "", service.title), element("p", "", service.category));
    link.append(serviceIcon(service.category), text);
    serviceGrid.append(link);
  }
  const agendaGrid = element("div", "agenda-group");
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
