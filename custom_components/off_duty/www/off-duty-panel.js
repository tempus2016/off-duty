/* Off Duty panel: overview, rule editor, log and settings. Plain web component, no build step. */

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** A mistake in a form, and the field to put right. */
const mistake = (message, field) => Object.assign(new Error(message), { field });

const byName = (a, b) => a.name.localeCompare(b.name);

// Suggestions shown before "Show all".
const FEW = 5;

const TABS = { overview: "Overview", log: "Log", settings: "Settings" };

// What a rule can look at. The second condition offers the same.
const isSwitch = (s) => /^(switch|light|input_boolean)\./.test(s.entity_id);
const CONDITIONS = {
  plug_off: "Its plug is off",
  plug_power: "Its plug draws less than",
  times: "Between two times of day",
  dates: "Between two dates, every year",
  sun_down: "While the sun is down",
  entity: "When another entity is in a certain state",
};

const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

const ACTIONS = {
  off_duty: "Off duty",
  on_duty: "Back on duty",
  unloaded: "Unloaded",
  unload_failed: "Unload failed",
  set_up: "Set up again",
  set_up_failed: "Set-up failed",
  missing: "Missing",
  found: "Back online",
  not_back: "Did not come back",
  switched_off: "Switched off",
  turned_on: "Turned on",
  turn_on_failed: "Turning on failed",
  alert_ended: "Alert ended",
  notify_failed: "Alert not sent",
  override_ended: "Set by hand ended",
  seen_again: "Seen again",
};

// The first of these a device has an entity for gives it its icon.
const ICONS = [
  ["media_player", "mdi:television"],
  ["climate", "mdi:thermostat"],
  ["vacuum", "mdi:robot-vacuum"],
  ["camera", "mdi:cctv"],
  ["cover", "mdi:window-shutter"],
  ["fan", "mdi:fan"],
  ["light", "mdi:lightbulb"],
  ["switch", "mdi:power-socket"],
];

const STYLE = `
:host { display: block; height: 100%; color: var(--primary-text-color); background: var(--primary-background-color);
  font: 14px/1.45 var(--ha-font-family-body, Roboto, sans-serif);
  --line: var(--divider-color); --muted: var(--secondary-text-color); --chip: var(--secondary-background-color);
  --accent: var(--primary-color); --warn: var(--warning-color, #ffa600); --bad: var(--error-color, #db4437); --good: var(--success-color, #43a047);
  -webkit-tap-highlight-color: transparent; }
* { box-sizing: border-box; }
button, input, select { font: inherit; color: inherit; }
/* Controls answer at once, and a long press does not select their text. */
button, .week label { touch-action: manipulation; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.app { height: 100vh; height: 100dvh; display: flex; flex-direction: column; padding: var(--safe-area-inset-top, 0) var(--safe-area-inset-right, 0) 0 var(--safe-area-inset-left, 0); }
header { background: var(--app-header-background-color, var(--card-background-color)); color: var(--app-header-text-color, var(--primary-text-color)); }
.bar { display: flex; align-items: center; gap: 8px; min-height: var(--header-height, 56px); padding: 4px 16px; }
.bar h1 { flex: 1; margin: 0; font-size: 20px; font-weight: 400; }
.menu { display: grid; place-items: center; width: 44px; height: 44px; margin-inline-start: -12px; border: 0; border-radius: 50%; background: none; cursor: pointer; }
.tabs { display: flex; padding: 0 8px; border-bottom: 1px solid var(--line); background: var(--card-background-color); color: var(--primary-text-color); }
.tab { min-height: 44px; padding: 0 16px; border: 0; border-bottom: 2px solid transparent; background: none; color: var(--muted); font-weight: 500; cursor: pointer; }
.tab[aria-selected=true] { color: var(--primary-text-color); border-color: var(--accent); }
.scroll { flex: 1; overflow: auto; overscroll-behavior: contain; }
.page { max-width: 980px; margin: 0 auto; padding: 16px 16px calc(32px + var(--safe-area-inset-bottom, 0px)); display: grid; gap: 16px; }
.card { background: var(--card-background-color); border: 1px solid var(--line); border-radius: var(--ha-card-border-radius, 12px); overflow: hidden; scroll-margin-top: 16px; }
.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 12px; padding: 14px 16px 12px; }
.head h2 { margin: 0; font-size: 16px; font-weight: 500; }
.sub, small { color: var(--muted); font-size: 13px; }
.lead { padding: 16px; }
.lead h2 { margin: 0 0 4px; font-size: 22px; font-weight: 400; text-wrap: balance; }
.lead p { margin: 0; max-width: 70ch; color: var(--muted); overflow-wrap: anywhere; }
.stats { display: grid; grid-template-columns: repeat(4, 1fr); border-top: 1px solid var(--line); }
.stats.five { grid-template-columns: repeat(5, 1fr); }
.stat { padding: 12px 16px; border: 0; border-inline-start: 1px solid var(--line); background: none; text-align: start; cursor: pointer; }
.stat:first-child { border-inline-start: 0; }
.stat[disabled] { cursor: default; }
.stat b { display: block; font-size: 26px; font-weight: 400; line-height: 1.25; font-variant-numeric: tabular-nums; }
.stat span { color: var(--muted); font-size: 13px; }
.row { display: grid; grid-template-columns: 36px minmax(0, 1.1fr) minmax(0, 1.5fr) 256px; gap: 4px 12px; align-items: center; padding: 10px 16px; border-top: 1px solid var(--line); }
.ico { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--chip); color: var(--muted); --mdc-icon-size: 20px; }
.row b { display: block; font-weight: 500; overflow-wrap: anywhere; }
.row small { display: block; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.end { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; justify-content: flex-end; }
.chip { padding: 3px 10px; border-radius: 12px; background: var(--chip); font-size: 12px; white-space: nowrap; }
.chip::before { content: ""; display: inline-block; width: 8px; height: 8px; margin-inline-end: 6px; border-radius: 50%; background: var(--dot, var(--muted)); }
.chip.good { --dot: var(--good); } .chip.warn { --dot: var(--warn); } .chip.bad { --dot: var(--bad); }
.btn { min-height: 36px; padding: 0 12px; border: 0; border-radius: 18px; background: none; color: var(--accent); font-weight: 500; cursor: pointer; white-space: nowrap; }
.btn.fill { padding: 0 18px; background: var(--accent); color: var(--text-primary-color, #fff); }
.btn.danger { color: var(--bad); }
.btn[disabled] { opacity: .5; cursor: default; }
@media (hover: hover) and (pointer: fine) { .btn:not(.fill):hover, .stat:not([disabled]):hover, .menu:hover, .pick:hover { background: color-mix(in srgb, currentColor 8%, transparent); } .btn.fill:hover { filter: brightness(1.08); } }
.btn:not(.fill, [disabled]):active, .stat:not([disabled]):active, .menu:active, .pick:active, .tab:active { background: color-mix(in srgb, currentColor 14%, transparent); }
.btn.fill:not([disabled]):active { filter: brightness(.88); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.btn.fill:focus-visible { outline-offset: 2px; }
#title { outline: none; }
.empty { padding: 0 16px 16px; color: var(--muted); }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 10px 16px; border-top: 1px solid var(--line); text-align: start; vertical-align: top; overflow-wrap: anywhere; }
th { color: var(--muted); font-size: 13px; font-weight: 500; }
td:first-child { white-space: nowrap; font-variant-numeric: tabular-nums; }
td:nth-child(3) { overflow-wrap: normal; }
.day, .time { display: none; }
.set { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 12px 16px; border-top: 1px solid var(--line); }
.set b { font-weight: 500; }
.set small { display: block; max-width: 60ch; }
.set input[type=checkbox] { width: 20px; height: 20px; margin: 0; accent-color: var(--accent); }
.set.wide { grid-template-columns: minmax(0, 1fr); }
.holiday label { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 12px; align-items: center; padding: 8px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.holiday b { display: block; font-weight: 500; }
.holiday input { width: 20px; height: 20px; margin: 0; accent-color: var(--accent); }
.body .set { padding: 12px 0; }
.places { display: flex; flex-wrap: wrap; gap: 4px 20px; align-items: center; }
.places label { display: inline-flex; align-items: center; gap: 8px; min-width: 0; min-height: 36px; overflow-wrap: anywhere; }
.places input { flex: none; }
.set .end { flex-wrap: nowrap; }
.field { min-height: 36px; padding: 6px 10px; border: 1px solid var(--line); border-radius: 8px; background: var(--card-background-color); max-width: 100%; }
select.field { text-overflow: ellipsis; }
input[type=number].field { width: 84px; }
.unit { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; color: var(--muted); }
.unit .field { min-width: 0; }
.foot { display: flex; align-items: center; justify-content: flex-end; gap: 12px; padding: 12px 16px; border-top: 1px solid var(--line); }
.foot .sub { min-width: 0; overflow-wrap: anywhere; }
dialog { inset: var(--safe-area-inset-top, 0px) var(--safe-area-inset-right, 0px) var(--safe-area-inset-bottom, 0px) var(--safe-area-inset-left, 0px);
  width: min(600px, calc(100vw - 24px - var(--safe-area-inset-left, 0px) - var(--safe-area-inset-right, 0px))); max-height: calc(100dvh - 24px - var(--safe-area-inset-top, 0px) - var(--safe-area-inset-bottom, 0px)); padding: 0; border: 0; border-radius: var(--ha-dialog-border-radius, 24px); background: var(--card-background-color); color: var(--primary-text-color); }
dialog[open] { display: flex; }
dialog::backdrop { background: rgba(0, 0, 0, .5); }
dialog form { flex: 1; min-width: 0; display: flex; flex-direction: column; }
dialog h2 { margin: 0; padding: 20px 24px 8px; font-size: 20px; font-weight: 400; overflow-wrap: anywhere; }
.body { flex: 1; overflow: auto; overscroll-behavior: contain; padding: 0 24px 8px; }
.body p { margin: 0 0 12px; color: var(--muted); overflow-wrap: anywhere; }
.acts { display: flex; align-items: center; gap: 8px; padding: 12px 24px 16px; border-top: 1px solid var(--line); }
.acts .gap { flex: 1; }
fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
legend { padding: 4px 0; color: var(--muted); font-size: 13px; }
.opt { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 0 12px; border-top: 1px solid var(--line); }
.opt input[type=radio] { grid-area: 1 / 1; align-self: center; width: 18px; height: 18px; margin: 0; accent-color: var(--accent); }
/* The label lies under the radio button too, so the whole line can be tapped. */
.opt > label { grid-area: 1 / 1 / 2 / -1; padding: 10px 0; padding-inline-start: 32px; font-weight: 500; }
.opt .more { padding: 0 0 10px; }
/* Only the chosen rule shows its fields: all of them at once hide which one is chosen. */
.opt:not(:has(> input:checked)) > .more { display: none; }
.more { grid-column: 2; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; min-width: 0; padding-top: 6px; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
[hidden] { display: none !important; }
.second { padding: 4px 0 14px; }
.week { display: grid; grid-template-columns: repeat(7, minmax(0, 52px)); gap: 4px; flex: 1 1 100%; }
.week label { position: relative; }
.week input { position: absolute; inset: 0; opacity: 0; margin: 0; cursor: pointer; }
.week span { display: block; padding: 8px 0; text-align: center; overflow: hidden; border-radius: 8px; border: 1px solid var(--line); font-size: 12.5px; }
.week input:checked + span { background: var(--accent); border-color: var(--accent); color: var(--text-primary-color, #fff); }
.week input:focus-visible + span { outline: 2px solid var(--accent); outline-offset: 2px; }
.more .wide { flex: 1 1 260px; min-width: 0; }
.error { margin: 0 24px 12px; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--bad); overflow-wrap: anywhere; }
.pick { display: grid; grid-template-columns: 36px minmax(0, 1fr); gap: 12px; align-items: center; width: 100%; padding: 8px; border: 0; border-top: 1px solid var(--line); background: none; text-align: start; cursor: pointer; }
.pick b { display: block; font-weight: 500; } .pick span { overflow-wrap: anywhere; } .pick small { display: block; }
.search { width: 100%; margin-bottom: 8px; min-height: 44px; }
@media (pointer: coarse) { .opt > label { padding-block: 12px; } .places label { min-height: 44px; } .week span { padding: 12px 0; } .btn { min-height: 44px; } .field { min-height: 44px; font-size: 16px; } }
@media (max-width: 720px) {
  .page { padding-left: 8px; padding-right: 8px; }
  /* One row, without the zeros, so the devices start on the first screen. */
  .stats { display: flex; } .stat { display: flex; flex: 1 1 auto; flex-direction: column; align-items: flex-start; padding: 8px; border-inline-start: 0; } .stat[disabled] { display: none; }
  .stat:not([disabled]) ~ .stat { border-inline-start: 1px solid var(--line); }
  .stat:first-child, .stat[disabled]:first-child + .stat { padding-inline-start: 16px; } .stat b { font-size: 20px; white-space: nowrap; } .stat span { display: block; line-height: 1.25; }
  .row { grid-template-columns: 36px minmax(0, 1fr); }
  .why, .end { grid-column: 2; } .end { justify-content: flex-start; margin-inline-start: -4px; }
  thead { display: none; }
  /* The log: name and time on the first line, what happened and why below it. */
  tr { display: block; padding: 10px 16px; border-top: 1px solid var(--line); }
  td { display: block; padding: 0; border: 0; } td:nth-child(2) { font-weight: 500; }
  td:first-child { float: inline-end; margin-inline-start: 12px; color: var(--muted); font-size: 13px; }
  td:nth-child(n+3) { display: inline; color: var(--muted); font-size: 13px; } td:nth-child(4):not(:empty)::before { content: " · "; }
  .full { display: none; } .time { display: inline; }
  .day { display: block; padding: 16px 16px 6px; } .day th { display: block; padding: 0; border: 0; } .day + tr { border-top: 0; }
  .acts { flex-wrap: wrap; }
}
@media (max-width: 360px) { .acts { justify-content: flex-end; } .acts .gap { display: none; } .acts [data-do=ask-remove] { flex: 0 0 100%; } }
`;

class OffDutyPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "overview";
    this._data = null;
    this._log = null;
    this._error = "";
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.style.colorScheme = hass.themes?.darkMode ? "dark" : "light"; // for the browser's own fields
    if (first && this.isConnected) this._start();
  }

  set narrow(narrow) {
    if (this._narrow === narrow) return;
    this._narrow = narrow;
    if (this._ready) this._renderHeader();
  }

  connectedCallback() {
    if (this._hass) this._start();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    this._unsub?.then((unsub) => unsub()).catch(() => {});
    this._unsub = null;
  }

  _start() {
    if (this._unsub) return;
    if (!this._ready) {
      this.shadowRoot.innerHTML = `<style>${STYLE}</style>
        <div class="app"><header></header><main class="scroll"><div class="page" id="panel" role="tabpanel"></div></main></div><dialog aria-labelledby="title"></dialog>`;
      this._main = this.shadowRoot.querySelector("#panel");
      this._dialog = this.shadowRoot.querySelector("dialog");
      this.shadowRoot.addEventListener("click", (ev) => this._click(ev));
      this.shadowRoot.addEventListener("submit", (ev) => ev.preventDefault());
      this.shadowRoot.addEventListener("keydown", (ev) => {
        this._tabKey(ev);
        // Enter in a field saves, as in any form.
        if (ev.key === "Enter" && ev.target.matches?.("input")) ev.target.closest("form")?.querySelector(".btn.fill")?.click();
      });
      // A tap next to the dialog closes it, but does not throw away what somebody filled in.
      this._dialog.addEventListener("click", (ev) => ev.target === this._dialog && !this._edited && this._dialog.close());
      this._dialog.addEventListener("input", (ev) => (this._edited ||= !ev.target.matches(".search")));
      this._dialog.addEventListener("close", () => this._opener && !this._opener.isConnected && this._focusAgain(this._opener.dataset));
      this._main.addEventListener("input", () => (this._unsaved = this._tab === "settings"));
      this._ready = true;
      this._renderHeader();
    }
    this._render();
    this._unsub = this._hass.connection.subscribeMessage((data) => this._received(data), { type: "off_duty/subscribe" });
    this._unsub.catch((err) => {
      this._unsub = null;
      this._error = err.message || "Off Duty did not answer.";
      this._render();
    });
    this._timer = setInterval(() => this._tick(), 1000);
  }

  _received(data) {
    this._data = data;
    this._error = "";
    if (this._tab === "log") this._loadLog();
    // Settings holds fields somebody may be typing in: only draw them once.
    const history = this._tab === "settings" && this._main.querySelector("#history");
    if (history) history.outerHTML = this._history();
    else this._render();
  }

  async _loadLog() {
    try {
      this._log = await this._hass.callWS({ type: "off_duty/log" });
    } catch (err) {
      if (err.code === "not_loaded") return; // reloading: the next update asks again
      this._error = err.message;
    }
    if (this._tab === "log") this._render();
  }

  /* ---------------------------------------------------------------- texts */

  _device(id) {
    return this._hass.devices?.[id];
  }

  _area(id) {
    return this._hass.areas?.[this._device(id)?.area_id]?.name || "";
  }

  _entityName(id) {
    return this._hass.states[id]?.attributes.friendly_name || id;
  }

  _entitiesOf(deviceId) {
    return Object.values(this._hass.entities || {}).filter((e) => e.device_id === deviceId);
  }

  _icon(deviceId) {
    this._domains ??= new Map();
    if (this._domainsFrom !== this._hass.entities) {
      this._domainsFrom = this._hass.entities;
      this._domains.clear();
      for (const e of Object.values(this._hass.entities || {})) {
        if (!e.device_id) continue;
        if (!this._domains.has(e.device_id)) this._domains.set(e.device_id, new Set());
        this._domains.get(e.device_id).add(e.entity_id.split(".")[0]);
      }
    }
    const domains = this._domains.get(deviceId);
    return ICONS.find(([domain]) => domains?.has(domain))?.[1] || "mdi:devices";
  }

  _format(options) {
    const locale = this._hass.locale || {};
    const hour12 = { 12: true, 24: false }[locale.time_format];
    const timeZone = locale.time_zone === "server" ? this._hass.config.time_zone : undefined;
    const usesTime = options.hour ? { hour12 } : {};
    return new Intl.DateTimeFormat(locale.language || "en", { ...options, ...usesTime, timeZone });
  }

  /** "08:12" today, "21 Dec, 08:12" before that, with the year when it is another one. */
  _when(iso) {
    const at = new Date(iso);
    const day = this._format({ year: "numeric", month: "numeric", day: "numeric" });
    const time = { hour: "2-digit", minute: "2-digit" };
    const today = day.format(at) === day.format(new Date());
    const year = this._format({ year: "numeric" });
    const other = year.format(at) === year.format(new Date()) ? {} : { year: "numeric" };
    return this._format(today ? time : { day: "numeric", month: "short", ...other, ...time }).format(at);
  }

  /** The heading above a day in the log: "Today", "Yesterday" or "21 Dec". */
  _day(iso) {
    const day = this._format({ year: "numeric", month: "numeric", day: "numeric" });
    const at = day.format(new Date(iso));
    if (at === day.format(new Date())) return "Today";
    if (at === day.format(new Date(Date.now() - 864e5))) return "Yesterday";
    const year = this._format({ year: "numeric" });
    const other = year.format(new Date(iso)) === year.format(new Date()) ? {} : { year: "numeric" };
    return this._format({ weekday: "short", day: "numeric", month: "short", ...other }).format(new Date(iso));
  }

  _monthDay(text) {
    const [month, day] = text.split("-").map(Number);
    const language = this._hass.locale?.language || "en";
    return new Intl.DateTimeFormat(language, { day: "numeric", month: "short", timeZone: "UTC" }).format(Date.UTC(2024, month - 1, day));
  }

  /** "23:00", or "11:00 pm" for who uses that. */
  _clock(text) {
    const [hour, minute] = text.split(":").map(Number);
    const hour12 = { 12: true, 24: false }[this._hass.locale?.time_format];
    return new Intl.DateTimeFormat(this._hass.locale?.language || "en", { hour: "2-digit", minute: "2-digit", hour12, timeZone: "UTC" }).format(Date.UTC(2024, 0, 1, hour, minute));
  }

  /** 1 January 2024 was a Monday. */
  _weekday(day) {
    return new Intl.DateTimeFormat(this._hass.locale?.language || "en", { weekday: "short", timeZone: "UTC" }).format(Date.UTC(2024, 0, 1 + WEEKDAYS.indexOf(day)));
  }

  _weekdays(days) {
    if (!days || days.length === 7) return "Every day";
    const at = WEEKDAYS.filter((day) => days.includes(day));
    const row = at.length > 2 && WEEKDAYS.indexOf(at.at(-1)) - WEEKDAYS.indexOf(at[0]) === at.length - 1;
    return row ? `${this._weekday(at[0])} to ${this._weekday(at.at(-1))}` : at.map((day) => this._weekday(day)).join(", ");
  }

  _date(iso) {
    const language = this._hass.locale?.language || "en";
    return new Intl.DateTimeFormat(language, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${iso}T00:00Z`));
  }

  /** The rule in a few words, and what it looks at. */
  _rule(rule) {
    const [why, detail] = this._condition(rule);
    if (!rule.second) return [why, detail];
    const [also, more] = this._condition(rule.second);
    const text = rule.second.rule === "entity" ? also : also[0].toLowerCase() + also.slice(1);
    return [`${why} ${rule.join} ${text}`, [detail, more].filter(Boolean).join(" · ")];
  }

  _condition(rule) {
    switch (rule.rule) {
      case "plug_off":
        return ["Its plug is off", this._entityName(rule.entity)];
      case "plug_power":
        return [`Plug under ${rule.watts} W for ${rule.minutes} min`, this._entityName(rule.entity)];
      case "times":
        return [`Between ${this._clock(rule.start)} and ${this._clock(rule.end)}`, this._weekdays(rule.days)];
      case "dates":
        return [`Between ${this._monthDay(rule.start)} and ${this._monthDay(rule.end)}`, "Every year"];
      case "sun_down":
        return ["While the sun is down", ""];
      case "entity":
        return [`${this._entityName(rule.entity)} is ${rule.state}`, ""];
      case "switch":
        return ["When its Off Duty switch is on", ""];
      case "manual":
        return ["Only when set by hand", ""];
      default:
        return ["Must stay on", ""];
    }
  }

  /** A reason from the log, with names for entity ids and dates as people write them. */
  _reason(text) {
    return text
      .replace(/\b[a-z_]+\.[a-z0-9_]+\b/g, (id) => this._entityName(id))
      .replace(/\b(between) (\d\d-\d\d) and (\d\d-\d\d)/gi, (_, word, a, b) => `${word} ${this._monthDay(a)} and ${this._monthDay(b)}`)
      .replace(/\b(between) (\d\d:\d\d) and (\d\d:\d\d)/gi, (_, word, a, b) => `${word} ${this._clock(a)} and ${this._clock(b)}`)
      .replace(/\d{4}-\d\d-\d\d/, (day) => this._date(day));
  }

  _where(device) {
    return [this._area(device.id), device.integration].filter(Boolean).join(" · ");
  }

  _seconds(iso) {
    return Math.max(0, Math.round((new Date(iso) - Date.now()) / 1000));
  }

  _countdown(iso) {
    const left = this._seconds(iso);
    return left ? `Setting up in ${left < 120 ? `${left} s` : `${Math.round(left / 60)} min`}` : "Setting up now";
  }

  /* ---------------------------------------------------------------- drawing */

  _renderHeader() {
    const header = this.shadowRoot.querySelector("header");
    header.innerHTML = `
      <div class="bar">
        ${this._narrow ? `<button class="menu" data-do="menu" aria-label="Open the sidebar"><ha-icon aria-hidden="true" icon="mdi:menu"></ha-icon></button>` : ""}
        <h1>Off Duty</h1>
      </div>
      <div class="tabs" role="tablist" aria-label="Off Duty">
        ${Object.entries(TABS)
          .map(([key, label]) => `<button class="tab" role="tab" id="tab-${key}" aria-controls="panel" data-do="tab" data-tab="${key}" aria-selected="${key === this._tab}" tabindex="${key === this._tab ? 0 : -1}">${label}</button>`)
          .join("")}
      </div>`;
    this._main.setAttribute("aria-labelledby", `tab-${this._tab}`);
  }

  _showTab(tab) {
    this._tab = tab;
    this._unsaved = false;
    for (const el of this.shadowRoot.querySelectorAll(".tab")) {
      el.setAttribute("aria-selected", String(el.dataset.tab === tab));
      el.tabIndex = el.dataset.tab === tab ? 0 : -1;
    }
    this._main.setAttribute("aria-labelledby", `tab-${tab}`);
    this._render();
    this.shadowRoot.querySelector(".scroll").scrollTop = 0;
    if (tab === "log") this._loadLog();
  }

  /** Arrow keys, Home and End move the focus along the tabs; Enter or Space opens one. */
  _tabKey(ev) {
    const tabs = [...this.shadowRoot.querySelectorAll(".tab")];
    const at = tabs.indexOf(ev.target);
    const step = getComputedStyle(this).direction === "rtl" ? -1 : 1;
    const to = { ArrowRight: at + step, ArrowLeft: at - step, Home: 0, End: tabs.length - 1 }[ev.key];
    if (at < 0 || to === undefined) return;
    ev.preventDefault();
    tabs[(to + tabs.length) % tabs.length].focus();
  }

  _render() {
    // Keep the keyboard focus where it was: an update redraws the buttons.
    const active = this._main.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement.dataset : null;
    this._main.innerHTML = this._error
      ? `<div class="card"><div class="lead"><h2>Can't show Off Duty</h2><p>${esc(this._error)}</p></div>
         <div class="foot"><button class="btn fill" data-do="retry">Try again</button></div></div>`
      : !this._data
        ? `<div class="card"><div class="lead"><p>Loading…</p></div></div>`
        : { overview: () => this._overview(), log: () => this._logTable(), settings: () => this._settings() }[this._tab]();
    this._focusAgain(active);
  }

  /** Focus the button that took the place of one that was drawn again. */
  _focusAgain(data) {
    if (!data?.do) return;
    const id = data.id ? `[data-id="${CSS.escape(data.id)}"]` : "";
    this._main.querySelector(`[data-do="${data.do}"]${id}`)?.focus({ preventScroll: true });
  }

  _overview() {
    const devices = [...this._data.devices].sort(byName);
    const { items } = this._data.suggestions;
    const suggestions = this._suggestions(items);
    if (!devices.length) {
      return `<div class="card"><div class="lead"><h2>No devices yet</h2>
        <p>Add a device you switch off on purpose, such as a TV or a printer, and say when it is off. Off Duty then unloads its integration while it is off, so nothing retries, fills the log or shows as failed.</p></div>
        <div class="foot"><button class="btn fill" data-do="add">Add a device</button></div></div>${suggestions}`;
    }
    const must = devices.filter((d) => d.rule.rule === "must_stay_on");
    const rest = devices.filter((d) => d.rule.rule !== "must_stay_on");
    const off = rest.filter((d) => d.off_duty);
    const waking = rest.filter((d) => !d.off_duty && d.unloaded && !d.not_back);
    const lost = rest.filter((d) => d.not_back);
    const on = rest.filter((d) => !d.off_duty && !d.unloaded && !d.not_back);
    const missing = must.filter((d) => d.missing || d.switched_off).length;
    const { week } = this._data;
    const stat = (n, label, target) =>
      `<button class="stat" data-do="jump" data-id="${target}" ${this._data && n !== 0 ? "" : "disabled"}><b>${n}</b><span>${label}</span></button>`;

    return `
      <div class="card">
        <div class="lead">
          <h2>${off.length ? `${plural(off.length, "device")} off on purpose` : "Every device is on duty"}</h2>
          <p>${week.cut_at ? `Since ${esc(this._when(week.cut_at))}` : "In the last 7 days"}: ${week.unloaded} unloaded, ${week.set_up} set up again, ${week.failed} failed.</p>
        </div>
        <div class="stats ${items.length ? "five" : ""}">
          ${stat(off.length, "off duty now", "off")}
          ${stat(waking.length, "waking up", "waking")}
          ${stat(on.length, "on duty", "on")}
          ${must.length ? stat(missing ? `${missing} of ${must.length}` : must.length, missing ? "must stay on: check" : "must stay on", "must") : stat(0, "must stay on", "must")}
          ${items.length ? stat(items.length, items.length === 1 ? "suggestion" : "suggestions", "suggestions") : ""}
        </div>
        ${this._holidayLine()}
        <div class="foot">${rest.length && !this._data.holiday.devices.length ? `<button class="btn" data-do="holiday">Holiday mode</button>` : ""}<button class="btn fill" data-do="add">Add a device</button></div>
      </div>
      ${this._section("lost", "Did not come back", "On duty again, but still unavailable", lost, (d) => this._lostRow(d))}
      ${this._section("must", "Must stay on", "Alerts when one of these goes missing or is switched off", must, (d) => this._mustRow(d))}
      ${this._section("off", "Off duty now", "Shown as unavailable, not as failed", off, (d) => this._offRow(d))}
      ${this._section("waking", "Waking up", "Set up again after the boot delay", waking, (d) => this._wakingRow(d))}
      ${suggestions}
      ${this._section("on", "On duty", "Loaded as normal until the rule applies", on, (d) => this._onRow(d))}`;
  }

  _holidayLine() {
    const { devices, until } = this._data.holiday;
    if (!devices.length) return "";
    return `<div class="set"><div><b>Holiday mode is on</b><small>${plural(devices.length, "device")} off duty ${until ? `until ${esc(this._date(until))}` : "until you end it"}</small></div>
      <span class="end"><button class="btn" data-do="holiday">Change</button><button class="btn" data-do="end-holiday">End now</button></span></div>`;
  }

  _askHoliday() {
    const { devices, until, chosen } = this._data.holiday;
    const all = this._data.devices.filter((d) => d.rule.rule !== "must_stay_on").sort(byName);
    const picked = new Set(devices.length ? devices : chosen || all.map((d) => d.id));
    const tomorrow = this._tomorrow();
    this._open(`<h2 id="title" tabindex="-1">Holiday mode</h2>
      <div class="body"><p>These devices are off duty while you are away, whatever their rule says. Must-stay-on devices keep their alerts.</p>
        <div class="holiday">${all.map((d) => `<label><input type="checkbox" name="away" value="${esc(d.id)}" ${picked.has(d.id) ? "checked" : ""}><span><b>${esc(d.name)}</b><small>${esc(this._where(d))}</small></span></label>`).join("")}</div>
        <div class="set"><div><label for="last"><b>Last day away</b></label><small>Leave empty to end it yourself.</small></div>
          <input class="field" id="last" name="last" type="date" min="${new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10)}" value="${esc(devices.length ? until || "" : tomorrow)}"></div></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">Cancel</button>
        <button class="btn fill" type="button" data-do="start-holiday">${devices.length ? "Save" : "Start"}</button></div>`);
  }

  _readHoliday() {
    const ids = [...this._dialog.querySelectorAll("[name=away]:checked")].map((box) => box.value);
    const last = this._dialog.querySelector("[name=last]");
    if (!ids.length) throw mistake("Choose at least one device.", this._dialog.querySelector("[name=away]"));
    if (!last.checkValidity()) throw mistake("Choose today or a later day.", last);
    return { device_id: ids, ...(last.value ? { until: last.value } : {}) };
  }

  _suggestions(items) {
    const sorted = [...items].sort(byName);
    const shown = this._allSuggestions ? sorted : sorted.slice(0, FEW);
    const more = sorted.length > shown.length ? `<div class="foot"><button class="btn" data-do="all-suggestions">Show all ${sorted.length}</button></div>` : "";
    return this._section("suggestions", "Suggestions", "These devices look like they need a rule", shown, (d) => this._suggestionRow(d), more);
  }

  _suggestionRow(d) {
    const [why, detail] = this._evidence(d);
    const use = d.entity || d.kind === "times" ? "Use this rule" : "Choose a rule";
    return this._row(d, why, detail, this._button("ignore", d, "Ignore") + this._button("edit", d, use), false);
  }

  /** Why a device is suggested, and what that is based on. */
  _evidence(d) {
    const days = d.days === 1 ? "day" : `${d.days} days`;
    if (d.kind === "plug") {
      const times = d.matched === d.total ? `All ${d.total} times` : `${d.matched} of ${d.total} times`;
      return [`Goes offline when ${this._entityName(d.entity)} turns off`, `${times} in the last ${days}, within ${d.seconds} s`];
    }
    if (d.kind === "power") {
      const times = d.matched === d.total ? `All ${d.total} times` : `${d.matched} of ${d.total} times`;
      return [`Goes offline when ${this._entityName(d.entity)} is under ${d.watts} W`, `${times} in the last ${days}`];
    }
    if (d.kind === "times") {
      const which = { mon: "weekdays", sat: "weekend days" }[d.weekdays?.[0]] || "days";
      return [`Usually offline between ${this._clock(d.start)} and ${this._clock(d.end)}`, `${d.matched} of ${d.total} ${which}, going by the last ${days}`];
    }
    if (d.kind === "offline") {
      const share = d.percent >= 100 ? `for all of the last ${days}` : `for ${d.percent}% of the last ${days}`;
      return [`Unavailable ${share}`, d.retrying ? "Its integration keeps retrying" : ""];
    }
    return ["Has the Off Duty label", d.retrying ? "Its integration keeps retrying" : ""];
  }

  _section(id, title, sub, devices, row, more = "") {
    if (!devices.length) return "";
    return `<section class="card" id="${id}"><div class="head"><h2>${title}</h2><span class="sub">${sub}</span></div>${devices.map(row).join("")}${more}</section>`;
  }

  _row(device, why, detail, end, edit = true) {
    return `<div class="row">
      <div class="ico"><ha-icon aria-hidden="true" icon="${this._icon(device.id)}"></ha-icon></div>
      <div><b>${esc(device.name)}</b><small>${esc(this._where(device))}</small></div>
      <div class="why"><b>${esc(why)}</b><small ${device.setup_at && !device.off_duty ? `data-until="${esc(device.setup_at)}"` : ""}>${esc(detail)}</small></div>
      <div class="end">${end}${edit ? `<button class="btn" data-do="edit" data-id="${esc(device.id)}" aria-label="Edit ${esc(device.name)}">Edit</button>` : ""}</div>
    </div>`;
  }

  _button(what, device, label) {
    return `<button class="btn" data-do="${what}" data-id="${esc(device.id)}" aria-label="${label}: ${esc(device.name)}">${label}</button>`;
  }

  _offRow(d) {
    const [why, detail] = d.by_hand ? [this._reason(d.reason), ""] : this._rule(d.rule);
    const since = d.since ? `${detail ? "since" : "Since"} ${this._when(d.since)}` : "";
    const chip = d.unloaded
      ? `<span class="chip">Not loaded</span>`
      : `<span class="chip warn" title="${esc(d.note)}">${/marked only/.test(d.note) ? "Marked only" : "Still loaded"}</span>`;
    const note = d.unloaded ? "" : d.note;
    const text = [detail, since, note].filter(Boolean).join(" · ");
    return this._row(d, why, text, chip + this._button("wake", d, "Wake now"));
  }


  _wakingRow(d) {
    return this._row(d, "Back on duty", d.setup_at ? this._countdown(d.setup_at) : "", this._button("wake-now", d, "Set up now"));
  }

  _onRow(d) {
    const [why, detail] = this._rule(d.rule);
    const text = d.woken ? "Woken by hand, until its rule next changes" : detail;
    return this._row(d, why, text, this._button("set", d, "Set off duty"));
  }

  _lostRow(d) {
    const since = d.expected_since ? `Expected since ${this._when(d.expected_since)}` : "Expected back";
    return this._row(d, since, "Check its power and connection", `<span class="chip bad">Unavailable</span>`);
  }

  _mustRow(d) {
    const minutes = this._data.missing_minutes;
    if (d.missing) {
      const since = d.unavailable_since ? `Unavailable since ${this._when(d.unavailable_since)}` : "Unavailable";
      return this._row(d, since, "Raised under Settings → Repairs", `<span class="chip bad">Missing</span>`);
    }
    if (d.off_since) {
      const failed = d.switched_off && d.rule.turn_on === "always" ? "Off Duty could not keep it on" : "";
      const text = d.switched_off ? failed || "Raised under Settings → Repairs" : `Alerts after ${minutes} min`;
      return this._row(d, `Off since ${this._when(d.off_since)}`, text, `<span class="chip ${d.switched_off ? "bad" : "warn"}">Switched off</span>`);
    }
    if (d.unavailable_since) {
      return this._row(d, `Unavailable since ${this._when(d.unavailable_since)}`, `Alerts after ${minutes} min`, `<span class="chip warn">Watching</span>`);
    }
    const { entity, turn_on } = d.rule;
    const again = { always: ", and turns it on again", after_outage: ", and turns it on after an outage" }[turn_on] || "";
    return this._row(d, entity ? "Online and on" : "Online", `Alerts when unavailable ${entity ? "or off " : ""}for ${minutes} min${again}`, `<span class="chip good">Fine</span>`);
  }

  _logTable() {
    if (!this._log) return `<div class="card"><div class="lead"><p>Loading…</p></div></div>`;
    const head = `<div class="head"><h2>What Off Duty did</h2><span class="sub">The last 200 lines are kept</span></div>`;
    if (!this._log.length) return `<div class="card">${head}<div class="empty">Nothing yet. Each time a device goes off duty or comes back, it is listed here with the reason.</div></div>`;
    const time = this._format({ hour: "2-digit", minute: "2-digit" });
    let last = "";
    // Phones show a heading for each day and only the time in each line.
    const heading = (l) => {
      const day = this._day(l.at);
      if (day === last) return "";
      last = day;
      return `<tr class="day"><th colspan="4" scope="rowgroup">${esc(day)}</th></tr>`;
    };
    return `<div class="card">${head}<table>
      <thead><tr><th>When</th><th>Device</th><th>Action</th><th>Why</th></tr></thead>
      <tbody>${this._log
        .filter((l, i, log) => {
          // "Off duty" and "Unloaded" come together: one line says it all.
          const next = log[i - 1];
          return !(l.action === "off_duty" && next?.action === "unloaded" && next.device_id === l.device_id && new Date(next.at) - new Date(l.at) < 5000);
        })
        .map((l) => `${heading(l)}<tr><td><span class="full">${esc(this._when(l.at))}</span><span class="time">${esc(time.format(new Date(l.at)))}</span></td><td>${esc(l.name)}</td><td>${esc(ACTIONS[l.action] || l.action)}</td><td>${esc(this._reason(l.reason))}</td></tr>`)
        .join("")}</tbody></table></div>`;
  }

  _settings() {
    const { boot_delay, missing_minutes, not_back_minutes, notify, notify_repeat, notify_targets, never_unload, suggestions } = this._data;
    const known = new Set(notify_targets.map((t) => t.id));
    const places = [...notify_targets, ...notify.filter((id) => !known.has(id)).map((id) => ({ id, name: `${id} (not found)` }))];
    return `<form class="card" data-form="settings">
      <div class="head"><h2>Defaults</h2></div>
      <div class="set"><div><label for="boot"><b>Boot delay</b></label><small>How long to wait after a device should be back before setting up its integration. A device can have its own.</small></div>
        <span class="unit"><input class="field" id="boot" name="boot_delay" type="number" inputmode="numeric" min="0" max="900" step="1" required value="${boot_delay}"> s</span></div>
      <div class="set"><div><label for="missing"><b>Must stay on: alert after</b></label><small>How long a device may be unavailable before Off Duty raises a Repairs issue.</small></div>
        <span class="unit"><input class="field" id="missing" name="missing_minutes" type="number" inputmode="decimal" min="1" max="1440" step="any" required value="${missing_minutes}"> min</span></div>
      <div class="set"><div><label for="notback"><b>Did not come back: alert after</b></label><small>How long a device may stay unavailable after its integration is set up again. 0 turns this alert off.</small></div>
        <span class="unit"><input class="field" id="notback" name="not_back_minutes" type="number" inputmode="decimal" min="0" max="1440" step="any" required value="${not_back_minutes}"> min</span></div>
      <div class="set wide"><div><b>Send alerts to</b><small>On top of the Repairs issue. You also get a message when the device is back.</small></div>
        <div class="places">${places.map((t) => `<label><input type="checkbox" name="notify" value="${esc(t.id)}" ${notify.includes(t.id) ? "checked" : ""}> ${esc(t.name)}</label>`).join("")}
          <button class="btn" type="button" data-do="test-notify">Send a test</button></div></div>
      <div class="set"><div><label for="repeat"><b>Repeat an alert every</b></label><small>Until the device is back, or you ignore the issue in Repairs. 0 sends it once.</small></div>
        <span class="unit"><input class="field" id="repeat" name="notify_repeat" type="number" inputmode="decimal" min="0" max="168" step="any" required value="${notify_repeat}"> h</span></div>
      <label class="set" for="suggest"><span><b>Suggest devices</b><small>Once a day, look through the history for devices that seem to need a rule. Nothing leaves Home Assistant.</small></span>
        <input id="suggest" name="suggestions" type="checkbox" ${suggestions.enabled ? "checked" : ""}></label>
      <div class="foot"><span class="sub" role="status"></span><button class="btn fill" data-do="save-settings" type="button">Save</button></div>
    </form>
    ${this._history()}
    <div class="card"><div class="head"><h2>Never unloaded</h2><span class="sub">Whatever the rule says</span></div>
      <div class="empty">${never_unload.map(esc).join(", ")}</div></div>`;
  }

  /** The part of Settings about suggestions that is not a setting. */
  _history() {
    const { enabled, at, ignored, items } = this._data.suggestions;
    if (!enabled) return `<div id="history" hidden></div>`;
    const result = this._looking ? "Looking…" : this._lookFailed || (at ? `Last looked ${this._when(at)}: ${plural(items.length, "suggestion")}` : "Looks for the first time 2 minutes after a start");
    const busy = this._looking ? "disabled" : "";
    return `<div class="card" id="history"><div class="head"><h2>Suggestions</h2></div>
      <div class="set"><div><b>History</b><small role="status">${esc(result)}</small></div>
        <button class="btn" data-do="look" ${busy}>Look now</button></div>
      ${ignored ? `<div class="set"><div><b>Ignored</b><small>${plural(ignored, "device")} left out</small></div><button class="btn" data-do="unignore" ${busy}>Suggest again</button></div>` : ""}</div>`;
  }

  async _look(command) {
    const draw = () => {
      const card = this._main.querySelector("#history");
      if (card) card.outerHTML = this._history();
    };
    this._looking = true;
    this._lookFailed = "";
    draw();
    try {
      await this._hass.callWS({ type: `off_duty/suggestions/${command}` });
    } catch (err) {
      this._lookFailed = err.message;
    }
    this._looking = false;
    draw();
  }

  _tick() {
    for (const el of this._main.querySelectorAll("[data-until]")) el.textContent = this._countdown(el.dataset.until);
  }

  /* ---------------------------------------------------------------- dialogs */

  _open(html) {
    if (!this._dialog.open) this._opener = this.shadowRoot.activeElement;
    this._edited = false;
    this._dialog.innerHTML = `<form>${html}</form>`;
    if (!this._dialog.open) this._dialog.showModal();
    // Not the first field: that would put the focus on a rule that is not the chosen one.
    this._dialog.querySelector("#title").focus();
  }

  _fail(err) {
    this._dialog.querySelector(".error")?.remove();
    this._dialog.querySelector(".acts").insertAdjacentHTML("beforebegin", `<div class="error" role="alert">${esc(err.message || err)}</div>`);
    err.field?.focus();
  }

  _confirmWake(device) {
    this._open(`<h2 id="title" tabindex="-1">Wake ${esc(device.name)} now?</h2>
      <div class="body"><p>${device.unloaded ? "Its integration is set up straight away." : "It is no longer marked off duty."} If the device is still off, it may show as failed until its rule next changes.</p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">Cancel</button>
        <button class="btn fill" type="button" data-do="wake-now" data-id="${esc(device.id)}">Wake now</button></div>`);
  }

  _confirmRemove(id, name) {
    this._open(`<h2 id="title" tabindex="-1">Stop watching ${esc(name)}?</h2>
      <div class="body"><p>Its rule is deleted. Off Duty no longer unloads its integration or alerts you about it.</p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">Cancel</button>
        <button class="btn danger" type="button" data-do="remove" data-id="${esc(id)}">Stop watching</button></div>`);
  }

  _confirmLeave(tab) {
    this._open(`<h2 id="title" tabindex="-1">Leave without saving?</h2>
      <div class="body"><p>Your changes in Settings are not saved yet.</p></div>
      <div class="acts"><span class="gap"></span><button class="btn danger" type="button" data-do="leave" data-tab="${tab}">Discard changes</button>
        <button class="btn fill" type="button" data-do="close">Keep editing</button></div>`);
  }

  _tomorrow() {
    return new Date(Date.now() + 864e5 - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
  }

  _untilFields(first) {
    const tomorrow = this._tomorrow();
    return `<select class="field" name="until" aria-label="Off duty until">${first}
        <option value="clear">until I wake it</option><option value="seen">until it is seen again</option><option value="date">until a date</option></select>
      <input class="field" type="date" name="date" min="${tomorrow}" value="${tomorrow}" aria-label="Last day off duty" hidden>`;
  }

  _readUntil() {
    const choice = this._dialog.querySelector("[name=until]").value;
    if (choice === "seen") return { until_seen: true };
    if (choice === "date") {
      const until = this._dialog.querySelector("[name=date]").value;
      if (!until) throw mistake("Choose the last day it is off duty.", this._dialog.querySelector("[name=date]"));
      return { until };
    }
    return {};
  }

  _bindUntil() {
    const select = this._dialog.querySelector("[name=until]");
    select.addEventListener("change", () => {
      this._dialog.querySelector("[name=date]").hidden = select.value !== "date";
    });
  }

  _askSet(device) {
    this._open(`<h2 id="title" tabindex="-1">Set ${esc(device.name)} off duty</h2>
      <div class="body"><p>This goes on top of its rule. Choose “until it is seen again” when you don't know when it comes back: its integration then stays loaded, because that is how Off Duty sees it.</p>
        <div class="more">${this._untilFields("")}</div></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">Cancel</button>
        <button class="btn fill" type="button" data-do="set-now" data-id="${esc(device.id)}">Set off duty</button></div>`);
    this._bindUntil();
  }

  _pickDevice() {
    const watched = new Set(this._data.devices.map((d) => d.id));
    this._choices = Object.values(this._hass.devices || {})
      .filter((d) => !watched.has(d.id) && d.entry_type !== "service" && !d.disabled_by)
      .map((d) => ({ id: d.id, name: d.name_by_user || d.name || "Unnamed device", sub: [this._area(d.id), d.manufacturer, d.model].filter(Boolean).join(" · ") }))
      .sort(byName);
    this._open(`<h2 id="title" tabindex="-1">Add a device</h2>
      <div class="body"><input class="field search" type="search" name="search" placeholder="Search by name, room or model…" aria-label="Search devices" autocomplete="off" autocorrect="off" spellcheck="false"><div class="list"></div></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">Cancel</button></div>`);
    const search = this._dialog.querySelector(".search");
    search.addEventListener("input", () => this._listDevices(search.value));
    this._listDevices("");
    search.focus();
  }

  _listDevices(query) {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const found = this._choices.filter((d) => words.every((w) => `${d.name} ${d.sub}`.toLowerCase().includes(w)));
    const shown = found.slice(0, 60);
    this._dialog.querySelector(".list").innerHTML =
      shown
        .map((d) => `<button class="pick" type="button" data-do="edit" data-id="${esc(d.id)}"><span class="ico"><ha-icon aria-hidden="true" icon="${this._icon(d.id)}"></ha-icon></span><span><b>${esc(d.name)}</b><small>${esc(d.sub)}</small></span></button>`)
        .join("") +
      (found.length > shown.length ? `<p>${found.length - shown.length} more. Type to narrow the list.</p>` : "") +
      (found.length ? "" : `<p>${query ? "No device matches." : "Every device is watched already."}</p>`);
  }

  /** Entities for a rule, the ones in the device's own room first. */
  _entityOptions(deviceId, current, accept, own = false) {
    const room = this._device(deviceId)?.area_id;
    const areaOf = (id) => {
      const entity = this._hass.entities?.[id];
      return entity?.area_id || this._device(entity?.device_id)?.area_id;
    };
    const all = Object.values(this._hass.states)
      .filter((s) => {
        const entity = this._hass.entities?.[s.entity_id];
        return s.entity_id === current || (accept(s) && entity?.platform !== "off_duty" && (own || entity?.device_id !== deviceId));
      })
      .map((s) => ({ id: s.entity_id, name: this._entityName(s.entity_id) }))
      .sort(byName);
    if (current && !this._hass.states[current]) all.unshift({ id: current, name: `${current} (not found)` });
    const option = (e) => `<option value="${esc(e.id)}" ${e.id === current ? "selected" : ""}>${esc(e.name)}${e.name.startsWith(e.id) ? "" : ` (${esc(e.id)})`}</option>`;
    const near = room ? all.filter((e) => areaOf(e.id) === room) : [];
    const far = all.filter((e) => !near.includes(e));
    return `<option value="">Choose…</option>${near.length ? `<optgroup label="${esc(this._area(deviceId))}">${near.map(option).join("")}</optgroup><optgroup label="Other rooms">${far.map(option).join("")}</optgroup>` : far.map(option).join("")}`;
  }

  _allEntities(deviceId) {
    return Object.keys(this._hass.states)
      .filter((id) => this._hass.entities?.[id]?.platform !== "off_duty" && this._hass.entities?.[id]?.device_id !== deviceId)
      .map((id) => ({ id, name: this._entityName(id) }))
      .sort(byName)
      .map((e) => `<option value="${esc(e.id)}">${esc(e.name)}</option>`)
      .join("");
  }

  /** Which switch must stay on as well, and what to do when it is off. */
  _stayOnFields(id, rule) {
    // The one switch of the device itself is the likely choice; a child lock or an LED is not.
    const own = Object.values(this._hass.entities || {}).filter((e) => e.device_id === id && !e.entity_category && /^(switch|light)\./.test(e.entity_id));
    const entity = rule.rule === "must_stay_on" ? rule.entity : own.length === 1 ? own[0].entity_id : "";
    const options = this._entityOptions(id, entity || "", isSwitch, true).replace("Choose…", "No switch");
    const turnOn = [["", "only tell me"], ["after_outage", "turn it on after an outage"], ["always", "always turn it on"]];
    return `Never off duty. Raises a Repairs issue when it goes missing, or when the switch you choose here is off.
      <select class="field wide" name="stay_entity" aria-label="Its switch">${options}</select>
      <select class="field wide" name="turn_on" aria-label="If it is off" data-turn-on>
        ${turnOn.map(([value, label]) => `<option value="${value}" ${(rule.turn_on || "") === value ? "selected" : ""}>If it is off: ${label}</option>`).join("")}</select>`;
  }

  /** The fields each kind of condition needs. The second condition has its own set, with a prefix. */
  _conditionFields(id, rule, prefix) {
    const is = (name) => rule.rule === name;
    const power = (s) => s.entity_id.startsWith("sensor.") && s.attributes.device_class === "power";
    const pick = (name, accept, label) => `<select class="field wide" name="${prefix}${name}_entity" aria-label="${label}">${this._entityOptions(id, is(name) ? rule.entity : "", accept)}</select>`;
    return {
      plug_off: pick("plug_off", isSwitch, "Plug"),
      plug_power: `<span class="unit"><input class="field" type="number" inputmode="decimal" name="${prefix}watts" min="0" max="1000" step="any" value="${rule.watts ?? 3}" aria-label="Watts"> W for</span>
        <span class="unit"><input class="field" type="number" inputmode="decimal" name="${prefix}minutes" min="0" max="240" step="any" value="${rule.minutes ?? 2}" aria-label="Minutes"> min</span>${pick("plug_power", power, "Power sensor")}`,
      times: `<span class="unit">from <input class="field" type="time" name="${prefix}start_time" required value="${is("times") ? esc(rule.start) : "23:00"}" aria-label="From"></span>
        <span class="unit">to <input class="field" type="time" name="${prefix}end_time" required value="${is("times") ? esc(rule.end) : "07:00"}" aria-label="To"></span>
        <span class="week" role="group" aria-label="Days it starts on">${WEEKDAYS.map((day) => `<label><input type="checkbox" name="${prefix}days" value="${day}" ${!is("times") || !rule.days || rule.days.includes(day) ? "checked" : ""}><span>${esc(this._weekday(day))}</span></label>`).join("")}</span>
        <small>The days are the ones it starts on. If the device is on at these times, it is unloaded all the same.</small>`,
      dates: `<span class="unit">from ${this._monthDayFields("start", is("dates") ? rule.start : "11-01", prefix)}</span><span class="unit">to ${this._monthDayFields("end", is("dates") ? rule.end : "03-31", prefix)}</span>`,
      sun_down: "",
      entity: `<input class="field wide" name="${prefix}entity_entity" list="all-entities" value="${esc(is("entity") ? rule.entity : "")}" placeholder="Search for an entity…" aria-label="Entity" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">
        <span class="unit">is <input class="field" name="${prefix}state" list="${prefix}its-states" value="${esc(is("entity") ? rule.state : "off")}" aria-label="State" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></span><datalist id="${prefix}its-states"></datalist><span id="${prefix}now"></span>`,
    };
  }

  /** Show only the fields of the second condition that was chosen. */
  _bindSecond() {
    const join = this._dialog.querySelector("[name=join]");
    const kind = this._dialog.querySelector("[name=second_rule]");
    const show = () => {
      kind.hidden = !join.value;
      for (const fields of this._dialog.querySelectorAll("[data-second]")) fields.hidden = !join.value || fields.dataset.second !== kind.value;
    };
    join.addEventListener("change", show);
    kind.addEventListener("change", show);
    show();
  }

  /** Offer the states an entity can have, and show the one it has now. */
  _bindEntity(prefix) {
    const entity = this._dialog.querySelector(`[name=${prefix}entity_entity]`);
    const show = () => {
      const state = this._hass.states[entity.value.trim()];
      const domain = entity.value.split(".")[0];
      const known = { person: ["home", "not_home"], device_tracker: ["home", "not_home"] }[domain] || ["on", "off"];
      const states = state ? [...new Set([...(state.attributes.options || known), state.state])] : known;
      this._dialog.querySelector(`#${prefix}its-states`).innerHTML = states.map((s) => `<option value="${esc(s)}"></option>`).join("");
      this._dialog.querySelector(`#${prefix}now`).textContent = state ? `${this._entityName(state.entity_id)} is ${state.state} now` : "";
    };
    entity.addEventListener("input", show);
    show();
  }

  _monthDayFields(name, value, prefix = "") {
    const [month, day] = value.split("-").map(Number);
    const language = this._hass.locale?.language || "en";
    const months = Array.from({ length: 12 }, (_, i) => new Intl.DateTimeFormat(language, { month: "short", timeZone: "UTC" }).format(Date.UTC(2024, i, 1)));
    return `<input class="field" type="number" inputmode="numeric" name="${prefix}${name}_day" min="1" max="31" value="${day}" aria-label="${name === "start" ? "From" : "To"} day">
      <select class="field" name="${prefix}${name}_month" aria-label="${name === "start" ? "From" : "To"} month">${months.map((m, i) => `<option value="${i + 1}" ${i + 1 === month ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>`;
  }

  async _edit(id) {
    let info;
    try {
      info = await this._hass.callWS({ type: "off_duty/device", device_id: id });
    } catch (err) {
      this._open(`<h2 id="title" tabindex="-1">Can't open this device</h2><div class="body"><p>${esc(err.message)}</p></div>
        <div class="acts"><span class="gap"></span><button class="btn fill" type="button" data-do="close">Close</button></div>`);
      return;
    }
    const known = this._data.devices.find((d) => d.id === id);
    const device = this._device(id);
    const name = known?.name || device?.name_by_user || device?.name || id;
    const suggestion = known ? null : this._data.suggestions.items.find((d) => d.id === id);
    const suggested = { power: { rule: "plug_power", entity: suggestion?.entity, watts: suggestion?.watts, minutes: 2 }, plug: { rule: "plug_off", entity: suggestion?.entity },
      times: { rule: "times", start: suggestion?.start, end: suggestion?.end, ...(suggestion?.weekdays ? { days: suggestion.weekdays } : {}) } };
    const rule = known?.rule || suggested[suggestion?.kind] || { rule: "plug_off" };
    const evidence = suggestion ? this._evidence(suggestion).filter(Boolean).join(". ") : "";
    const about = info.never_unloaded
      ? `${info.integration || "Its integration"} is never unloaded, because other things depend on it. Off Duty marks this device off duty and leaves the integration alone.`
      : info.devices > 1
        ? `${info.integration} has ${info.devices} devices under “${info.title}”. Off Duty unloads it only while all of them are off duty; until then it marks this device only.`
        : `${info.integration} has only this device, so Off Duty can unload it while the device is off: no retries, no errors, and its entities read unavailable.`;
    const opt = (value, label, more = "") => `<div class="opt"><input type="radio" name="rule" id="r-${value}" value="${value}" ${rule.rule === value ? "checked" : ""}>
      <label for="r-${value}">${label}</label>${more ? `<div class="more">${more}</div>` : ""}</div>`;
    const fields = this._conditionFields(id, rule, "");
    const second = rule.second || { rule: "dates", start: "11-01", end: "03-31" };
    const secondFields = this._conditionFields(id, second, "second_");

    this._open(`<h2 id="title" tabindex="-1">${esc(name)}</h2>
      <div class="body">${evidence ? `<p><b>${esc(evidence)}.</b></p>` : ""}<p>${esc(about)}</p>
        <fieldset><legend>Off duty when</legend>
          ${Object.entries(CONDITIONS).map(([value, label]) => opt(value, label, fields[value])).join("")}
          <datalist id="all-entities">${this._allEntities(id)}</datalist>
          ${opt("switch", "When a switch says so", "Off Duty creates a switch for your automations to turn on and off.")}
          ${opt("manual", "Only when set by hand", this._untilFields(`<option value="">${known?.by_hand ? "as it is now" : "not now"}</option>`))}
        </fieldset>
        <fieldset class="second"><legend>Second condition</legend>
          <div class="more"><select class="field" name="join" aria-label="Second condition">
              ${[["", "None"], ["or", "Or also"], ["and", "And only"]].map(([value, label]) => `<option value="${value}" ${(rule.join || "") === value ? "selected" : ""}>${label}</option>`).join("")}</select>
            <select class="field" name="second_rule" aria-label="What the second condition looks at">
              ${Object.entries(CONDITIONS).map(([value, label]) => `<option value="${value}" ${second.rule === value ? "selected" : ""}>${label.toLowerCase()}</option>`).join("")}</select></div>
          ${Object.keys(CONDITIONS).map((name) => (secondFields[name] ? `<div class="more" data-second="${name}">${secondFields[name]}</div>` : "")).join("")}
        </fieldset>
        <fieldset><legend>Or the other way round</legend>
          ${opt("must_stay_on", "Must stay on", this._stayOnFields(id, rule))}
        </fieldset>
        <div class="set" style="padding:12px 0" data-boot><div><label for="own"><b>Boot delay</b></label><small>Leave empty for the default, ${this._data.boot_delay} s</small></div>
          <span class="unit"><input class="field" id="own" name="boot_delay" type="number" inputmode="numeric" min="0" max="900" step="1" value="${rule.boot_delay ?? ""}" placeholder="${this._data.boot_delay}"> s</span></div>
      </div>
      <div class="acts">${known ? `<button class="btn danger" type="button" data-do="ask-remove" data-id="${esc(id)}" data-name="${esc(name)}">Stop watching</button>` : ""}
        <span class="gap"></span><button class="btn" type="button" data-do="close">Cancel</button>
        <button class="btn fill" type="button" data-do="save" data-id="${esc(id)}">Save</button></div>`);
    this._bindUntil();
    this._bindEntity("");
    this._bindEntity("second_");
    this._bindSecond();
    const stay = this._dialog.querySelector("[name=stay_entity]");
    const showTurnOn = () => (this._dialog.querySelector("[data-turn-on]").hidden = !stay.value);
    stay.addEventListener("change", showTurnOn);
    showTurnOn();
    const boot = this._dialog.querySelector("[data-boot]");
    const update = () => {
      const chosen = this._dialog.querySelector("[name=rule]:checked").value;
      this._dialog.querySelector(".second").hidden = chosen === "manual" || chosen === "must_stay_on";
      boot.hidden = chosen === "must_stay_on";
      boot.style.display = boot.hidden ? "none" : "";
    };
    // Keep the chosen rule and its fields in view.
    const showChosen = () => this._dialog.querySelector("[name=rule]:checked").closest(".opt").scrollIntoView({ block: "nearest" });
    this._dialog.querySelectorAll("[name=rule]").forEach((radio) =>
      radio.addEventListener("change", () => {
        update();
        showChosen();
      }),
    );
    update();
    this._dialog.querySelector(".body").scrollTop = 0;
    showChosen();
  }

  _readNumber(name, label) {
    const el = this._dialog.querySelector(`[name=${name}]`);
    if (el.value === "" || !el.checkValidity()) throw mistake(`${label} must be between ${el.min} and ${el.max}.`, el);
    return Number(el.value);
  }

  _readCondition(kind, prefix) {
    const field = (name) => this._dialog.querySelector(`[name=${prefix}${name}]`);
    const value = (name) => field(name).value.trim();
    const number = (name, label) => this._readNumber(`${prefix}${name}`, label);
    const rule = { rule: kind };
    if (kind === "plug_off" || kind === "plug_power") {
      rule.entity = value(`${kind}_entity`);
      if (!rule.entity) throw mistake(kind === "plug_off" ? "Choose the plug that powers this device." : "Choose the sensor that measures its power.", field(`${kind}_entity`));
    }
    if (kind === "entity") {
      rule.entity = value("entity_entity");
      rule.state = value("state");
      if (!this._hass.states[rule.entity]) throw mistake("Choose an entity from the list.", field("entity_entity"));
      if (!rule.state) throw mistake("Enter the state that means off duty.", field("state"));
    }
    if (kind === "plug_power") {
      rule.watts = number("watts", "Watts");
      rule.minutes = number("minutes", "Minutes");
    }
    if (kind === "times") {
      rule.start = value("start_time");
      rule.end = value("end_time");
      if (!rule.start || !rule.end) throw mistake("Enter both times.", field(rule.start ? "end_time" : "start_time"));
      const days = [...this._dialog.querySelectorAll(`[name=${prefix}days]:checked`)].map((el) => el.value);
      if (!days.length) throw mistake("Choose at least one day.", field("days"));
      if (days.length < 7) rule.days = days;
    }
    if (kind === "dates") {
      for (const end of ["start", "end"]) {
        const day = number(`${end}_day`, "The day");
        const month = Number(value(`${end}_month`));
        if (new Date(Date.UTC(2024, month - 1, day)).getUTCMonth() !== month - 1) throw mistake("That month does not have so many days.", field(`${end}_day`));
        rule[end] = `${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
      }
    }
    return rule;
  }

  _readRule() {
    const field = (name) => this._dialog.querySelector(`[name=${name}]`);
    const kind = this._dialog.querySelector("[name=rule]:checked").value;
    const rule = this._readCondition(kind, "");
    if (kind === "must_stay_on" && field("stay_entity").value) {
      rule.entity = field("stay_entity").value;
      if (field("turn_on").value) rule.turn_on = field("turn_on").value;
    }
    if (kind !== "manual" && kind !== "must_stay_on" && field("join").value) {
      rule.join = field("join").value;
      rule.second = this._readCondition(field("second_rule").value, "second_");
    }
    if (kind !== "must_stay_on" && (field("boot_delay").value !== "" || !field("boot_delay").checkValidity())) rule.boot_delay = this._readNumber("boot_delay", "The boot delay");
    const message = { rule };
    if (kind === "manual" && field("until").value) message.set = this._readUntil();
    return message;
  }

  /* ---------------------------------------------------------------- clicks */

  async _click(ev) {
    const el = ev.target.closest?.("[data-do]");
    if (!el || el.disabled) return;
    const id = el.dataset.id;
    const device = this._data?.devices.find((d) => d.id === id);
    const service = (name, data = {}) => this._hass.callService("off_duty", name, { device_id: [id], ...data });
    const send = (type, data) => this._hass.callWS({ type: `off_duty/${type}`, ...data });

    switch (el.dataset.do) {
      case "menu":
        this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
        return;
      case "tab":
        if (this._unsaved && el.dataset.tab !== this._tab) this._confirmLeave(el.dataset.tab);
        else this._showTab(el.dataset.tab);
        return;
      case "leave":
        this._opener = null;
        this._dialog.close();
        this._showTab(el.dataset.tab);
        this.shadowRoot.querySelector(`#tab-${el.dataset.tab}`).focus();
        return;
      case "retry":
        this._error = "";
        clearInterval(this._timer);
        this._start();
        return;
      case "jump":
        this.shadowRoot.getElementById(id)?.scrollIntoView({
          behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        });
        return;
      case "close":
        this._dialog.close();
        return;
      case "add":
        this._pickDevice();
        return;
      case "edit":
        await this._edit(id);
        return;
      case "wake":
        this._confirmWake(device);
        return;
      case "set":
        this._askSet(device);
        return;
      case "holiday":
        this._askHoliday();
        return;
      case "start-holiday":
        await this._run(el, () => this._hass.callService("off_duty", "start_holiday", this._readHoliday()));
        return;
      case "end-holiday":
        await this._run(el, () => this._hass.callService("off_duty", "end_holiday", {}));
        return;
      case "test-notify":
        await this._testNotify(el);
        return;
      case "all-suggestions":
        this._allSuggestions = true;
        this._render();
        return;
      case "ignore":
        await this._run(el, async () => {
          await send("suggestions/ignore", { device_id: id });
          this._toast("Ignored. Settings can suggest it again.");
        });
        return;
      case "look":
        await this._look("scan");
        return;
      case "unignore":
        await this._look("reset");
        return;
      case "save-settings":
        await this._saveSettings(el);
        return;
      case "wake-now":
        await this._run(el, () => service("wake"));
        return;
      case "set-now":
        await this._run(el, () => service("set", this._readUntil()));
        return;
      case "save":
        await this._run(el, () => send("rule/set", { device_id: id, ...this._readRule() }));
        return;
      case "ask-remove":
        this._confirmRemove(id, el.dataset.name);
        return;
      case "remove":
        await this._run(el, () => send("rule/remove", { device_id: id }));
        return;
    }
  }

  /** Run something from a dialog's button: close on success, say why on failure. */
  async _run(button, action) {
    button.disabled = true;
    try {
      await action();
      if (this._dialog.open) this._dialog.close();
    } catch (err) {
      if (this._dialog.open) this._fail(err);
      else this._toast(err.message);
    }
    button.disabled = false;
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { bubbles: true, composed: true, detail: { message } }));
  }

  _notifyChosen() {
    return [...this._main.querySelectorAll("[name=notify]:checked")].map((box) => box.value);
  }

  async _testNotify(button) {
    const status = this._main.querySelector("form [role=status]");
    const notify = this._notifyChosen();
    if (!notify.length) {
      status.textContent = "Choose where to send alerts first.";
      return;
    }
    button.disabled = true;
    try {
      await this._hass.callWS({ type: "off_duty/notify/test", notify });
      status.textContent = "Test sent. Save to keep your choice.";
    } catch (err) {
      status.textContent = `Not sent: ${err.message}`;
    }
    button.disabled = false;
  }

  async _saveSettings(button) {
    const form = this._main.querySelector("form");
    const status = form.querySelector("[role=status]");
    if (!form.reportValidity()) return;
    button.disabled = true;
    try {
      await this._hass.callWS({
        type: "off_duty/settings",
        boot_delay: Number(form.boot_delay.value),
        missing_minutes: Number(form.missing_minutes.value),
        not_back_minutes: Number(form.not_back_minutes.value),
        notify: this._notifyChosen(),
        notify_repeat: Number(form.notify_repeat.value),
        suggestions: form.suggestions.checked,
      });
      status.textContent = "Saved";
      this._unsaved = false;
    } catch (err) {
      status.textContent = `Not saved: ${err.message}`;
    }
    button.disabled = false;
  }
}

if (!customElements.get("off-duty-panel")) customElements.define("off-duty-panel", OffDutyPanel);
