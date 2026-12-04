import { publicationTime, validDay } from "./model.mjs";

const weatherUrl = "https://raw.githubusercontent.com/LGblissed/casares-news-revival/casares-state/weather.json";
const zone = "America/Argentina/Buenos_Aires";
const dayName = new Intl.DateTimeFormat("es-AR", { weekday: "short", day: "numeric", timeZone: zone });
const localDay = new Intl.DateTimeFormat("sv-SE", { dateStyle: "short", timeZone: zone });
const number = new Intl.NumberFormat("es-AR", { maximumFractionDigits: 1 });
const halfHour = 30 * 60_000;

export function condition(code, daytime = true) {
  if (code === 0) return [daytime ? "☀" : "☾", "Despejado"];
  if (code === 1 || code === 2) return [daytime ? "⛅︎" : "☾", "Algo nublado"];
  if (code === 3) return ["☁", "Nublado"];
  if ([45, 48].includes(code)) return ["≋", "Niebla"];
  if ([51, 53, 55, 56, 57].includes(code)) return ["☂", "Llovizna"];
  if ([61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return ["☂", "Lluvia"];
  if ([71, 73, 75, 77, 85, 86].includes(code)) return ["❄︎", "Nieve"];
  if ([95, 96, 99].includes(code)) return ["ϟ", "Tormenta"];
  return null;
}

function inRange(value, min, max, optional = false) {
  return (optional && value === null) || (Number.isFinite(value) && value >= min && value <= max);
}

export function classifyWeather(payload, now = Date.now()) {
  const current = payload?.current;
  const observed = publicationTime(payload?.observedAt);
  const age = now - observed;
  if (payload?.version !== 1 || !Number.isFinite(age) || age < -halfHour ||
      typeof current?.isDay !== "boolean" || !condition(current.code, current.isDay) ||
      !inRange(current.temperature, -60, 65) || !Array.isArray(payload.days) || payload.days.length !== 5 ||
      payload.days.some((day, index) =>
        !validDay(day?.date) || (index > 0 && Date.parse(day.date) - Date.parse(payload.days[index - 1].date) !== 86_400_000) ||
        !condition(day.code) || !inRange(day.min, -60, 65, true) || !inRange(day.max, -60, 65, true) ||
        (day.min !== null && day.max !== null && day.min > day.max) ||
        !inRange(day.rain, 0, 100, true) || !inRange(day.wind, 0, 350, true) ||
        !inRange(day.gusts, 0, 450, true) || !inRange(day.uv, 0, 30, true))) return "unavailable";
  if (age > 24 * halfHour) return "unavailable";
  return age > 3 * halfHour ? "stale" : "fresh";
}

export function startWeather() {
  const widget = document.getElementById("weather");
  const summary = document.getElementById("weather-summary");
  const notice = document.getElementById("weather-notice");
  const days = document.getElementById("weather-days");
  const credit = document.getElementById("weather-credit");
  const provider = document.getElementById("weather-provider");
  let weather;
  let attempted = 0;
  let pending = false;

  function render() {
    const state = classifyWeather(weather);
    summary.textContent = "Clima";
    if (state === "fresh") {
      const [icon, label] = condition(weather.current.code, weather.current.isDay);
      const glyph = document.createElement("span");
      glyph.setAttribute("aria-hidden", "true");
      glyph.textContent = icon;
      summary.replaceChildren(glyph, ` ${number.format(weather.current.temperature)} °C · ${label}`);
    }
    notice.textContent = state === "fresh" ? "" : state === "stale"
      ? "Condiciones actuales desactualizadas." : "Clima no disponible.";
    credit.hidden = state === "unavailable";
    provider.hidden = state !== "fresh";
    const today = localDay.format(new Date());
    const entries = state === "unavailable" ? [] : weather.days.filter(day => day.date >= today);
    days.replaceChildren(...entries.map(day => {
      const item = document.createElement("li");
      const title = document.createElement("strong");
      const detail = document.createElement("span");
      const [icon, label] = condition(day.code);
      const show = (value, prefix, unit = "") => value === null ? "" : `${prefix} ${number.format(value)}${unit}`;
      title.textContent = `${dayName.format(new Date(day.date + "T12:00:00-03:00"))} · ${icon} ${label}`;
      detail.textContent = [show(day.max, "Máx.", " °C"), show(day.min, "Mín.", " °C"), show(day.rain, "Lluvia", " %"),
        show(day.wind, "Viento", " km/h"), show(day.gusts, "Ráfagas", " km/h"), show(day.uv, "UV")]
        .filter(Boolean).join(" · ");
      item.append(title, detail);
      return item;
    }));
  }

  widget.addEventListener("keydown", event => {
    if (event.key === "Escape" && widget.open) {
      widget.open = false;
      summary.focus();
    }
  });
  if (location.origin !== "https://lgblissed.github.io" || !location.pathname.startsWith("/casares-news-revival/")) return;

  async function update() {
    render();
    if (document.hidden || pending || Date.now() - attempted < halfHour) return;
    pending = true;
    attempted = Date.now();
    try {
      const response = await fetch(weatherUrl, { credentials: "omit", cache: "no-cache", signal: AbortSignal.timeout(5000) });
      if (response.ok) {
        const next = await response.json();
        if (classifyWeather(next) !== "unavailable") weather = next;
      }
    } catch { /* Keep the last valid forecast through an outage. */ }
    finally { pending = false; }
    render();
  }

  void update();
  setInterval(update, halfHour);
  document.addEventListener("visibilitychange", update);
}
