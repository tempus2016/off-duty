/*
 * Off Duty dashboard card: the devices that are off duty, a button to wake each one, and the holiday switch.
 * Plain web component, no build step. Home Assistant loads it on every page while Off Duty is set up.
 *
 * It reads entity states only and calls ordinary actions (button.press, switch.turn_on, switch.turn_off), so
 * it works for everybody who can see the dashboard, not only for administrators. The panel's commands are
 * never used here.
 */

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/*
 * Texts are written here in English. i18n/<language>.json has the translation of each one, under the
 * English text: the same files as the panel's, so a text they share is translated once.
 */
const LANGUAGES = [
  "cs", "da", "de", "es", "fi", "fr", "hu", "it", "ja", "ko",
  "nb", "nl", "pl", "pt", "pt-BR", "ru", "sv", "tr", "uk", "zh-Hans",
];
/** Nynorsk and plain Norwegian read the Bokmål texts. */
const SAME_AS = { nn: "nb", no: "nb" };
/** In Portugal 0 takes the plural, in Brazil the singular: without a country the browser counts as Brazil does. */
const PLURALS = { pt: "pt-PT" };
let texts = Object.create(null);
let plurals = new Intl.PluralRules("en");
let formatNumber = String;
let language; // the one `texts` is for; undefined before the first card has a user
let loading = ""; // the one that is being fetched
const cards = new Set();

const fill = (text, values) =>
  String(text ?? "").replace(/\{(\w+)\}/g, (all, key) => (typeof values[key] === "number" ? formatNumber(values[key]) : (values[key] ?? all)));

/** A text in the user's language, with its {placeholders} filled in. */
const t = (text, values = {}) => fill(texts[text] ?? text, values);

/** The same for a text with a number in it. The translation is under the English text for many. */
const tn = (n, one, many, values = {}) => {
  const forms = texts[many];
  return fill(forms ? (forms[plurals.select(n)] ?? forms.other) : n === 1 ? one : many, { n, ...values });
};

/** Marks a text that t() translates later on. */
const N = (text) => text;

/** For the second half of a sentence. */
const lower = (text) => text.charAt(0).toLocaleLowerCase(plurals.resolvedOptions().locale) + text.slice(1);

/** The translation to use for a language: the same one, or another variant of it. */
const translationFor = (code) => {
  if (/^zh-(hant|tw|hk|mo)/i.test(code)) return undefined;
  const base = (other) => other.split("-")[0];
  const wanted = SAME_AS[base(code)] || code;
  return LANGUAGES.find((other) => other === wanted) || LANGUAGES.find((other) => base(other) === base(wanted));
};

/** What the card picker says about this card. In English until a card has been shown. */
const PICKED = {
  type: "off-duty-card",
  name: "Off Duty",
  description: N("The devices that are off duty, a button to wake each one, and the holiday switch."),
  preview: true,
  documentationURL: "https://tempus2016.github.io/off-duty/dashboard-card/",
};
const DESCRIPTION = PICKED.description;

/** Fetch the texts of a language, once for all cards, and draw them again when they are there. */
const useLanguage = async (code) => {
  if (code === language || code === loading) return;
  loading = code;
  const name = translationFor(code);
  let found = {};
  if (name) {
    try {
      // With the version of this script, so that an update brings new texts too.
      const answer = await fetch(new URL(`i18n/${name}.json${new URL(import.meta.url).search}`, import.meta.url));
      if (answer.ok) found = await answer.json();
    } catch {
      // English is better than nothing.
    }
    if (code !== loading) return;
  }
  texts = Object.assign(Object.create(null), found);
  plurals = new Intl.PluralRules(PLURALS[name] || name || "en");
  const numbers = new Intl.NumberFormat(code);
  formatNumber = (value) => numbers.format(value);
  language = code;
  loading = "";
  PICKED.description = t(DESCRIPTION);
  for (const card of cards) card._draw(true);
};

/*
 * The reasons Off Duty gives for a device that is off duty, which are English in its sensor. As in the
 * panel, which has all of them: a reason that is not here is shown as it is written.
 */
const REASONS = [
  // A condition that is turned round, with one of the others in it. First: the others would take its start for a name.
  N("Not: {reason}"),
  N("Its plug is off ({entity})"),
  N("Its plug draws under {watts} W for {minutes} min ({entity})"),
  N("Between {start} and {end}"),
  N("Outside {start} to {end}"),
  N("Public holiday"),
  N("The sun is down"),
  N("The sun is below {degrees}°"),
  N("Its Off Duty switch is on"),
  // Before "{entity} is {state}", which would take the rest for a state.
  N("{entity} is under {limit} for {minutes} min"),
  N("{entity} is over {limit} for {minutes} min"),
  N("{entity} was not used for {hours} h"),
  N("{room} has been empty for {minutes} min"),
  N("{device} has been gone for {minutes} min"),
  N("{entity} is {state}"),
  N("{device} is off duty"),
  N("During an event of {calendar}"),
  N("{person} is away"),
  N("Nobody is home"),
  N("{host} does not answer"),
  N("Its template is true"),
  N("{count} more"),
  N("Set by hand"),
  N("Set by hand until {date}"),
  N("Set by hand until it is seen again"),
  N("Set by hand until seen again"),
  N("Planned until {date}, {time}"),
  N("On holiday"),
  N("On holiday until {date}"),
];
const VALUES = {
  // With the attribute a rule looks at: "media_player.x (source)".
  entity: "[a-z_]+\\.[a-z0-9_]+(?: \\([^()]+\\))?",
  state: ".+",
  device: ".+",
  person: ".+",
  calendar: ".+",
  room: ".+",
  host: "[a-z0-9.:-]+",
  start: "\\d\\d[-:]\\d\\d",
  end: "\\d\\d[-:]\\d\\d",
  date: "\\d{4}-\\d\\d-\\d\\d",
  time: "\\d\\d:\\d\\d",
  watts: "[\\d.e+-]+",
  limit: "-?[\\d.]+(?:e[+-]?\\d+)?.*",
  degrees: "[\\d.e+-]+",
  minutes: "[\\d.e+-]+",
  hours: "[\\d.e+-]+",
  count: "\\d+",
  reason: ".+",
};
const REASON_PATTERNS = REASONS.map((text) => {
  const pattern = text.replace(/[\\^$.*+?()[\]|]/g, "\\$&").replace(/\{(\w+)\}/g, (_, key) => `(?<${key}>${VALUES[key]})`);
  return [text, new RegExp(`^${pattern}$`, "i")];
});

/** A reason that begins with the name of an entity, a device or a room keeps its capital in a sentence. As in the panel. */
const startsWithName = (reason) => !/^not: /i.test(reason) && /^[a-z_]+\.\w+(?: \([^()]+\))? (?:is|was) | is (off duty|away)$| has been (?:empty|gone) for [\d.e+-]+ min$/.test(reason);

// What a device is, from the kinds of entities it has. As in the panel.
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

// The settings, with what the editor calls each one. All lists and both controls are shown unless set to false.
const LABELS = {
  title: N("Title"),
  devices: N("Only these devices"),
  areas: N("Only these rooms"),
  show_off_duty: N("Devices that are off duty"),
  show_problems: N("Devices that must stay on and have a problem"),
  show_waking: N("Devices that are waking up"),
  show_wake: N("Wake button"),
  show_holiday: N("Holiday switch"),
  empty: N("Text when nothing is off duty"),
  hide_empty: N("Hide the card when it has nothing to show"),
};
const SWITCHES = ["show_off_duty", "show_problems", "show_waking", "show_wake", "show_holiday"];
const GONE = new Set(["unavailable", "unknown"]);
// Off Duty reloads after every change of a rule, and its entities are unavailable for a moment then.
const RELOAD_MS = 5000;

const STYLE = `
:host { display: block; }
:host([hidden]) { display: none; }
ha-card { display: block; overflow: hidden; color: var(--primary-text-color); font-size: 14px; line-height: 1.4; }
h2 { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin: 0; padding: 14px 16px; font-size: 20px; font-weight: 400; overflow-wrap: anywhere; --mdc-icon-size: 20px; }
h2 ha-icon { flex: none; color: var(--secondary-text-color); }
h2 .name { min-width: 0; }
.count { color: var(--secondary-text-color); font-size: 14px; font-weight: 400; }
.count.bad, .bad small { color: var(--error-color); }
.row, .set { display: flex; align-items: center; border-top: 1px solid var(--divider-color); }
.open { display: flex; flex: 1; gap: 12px; align-items: center; min-width: 0; min-height: 44px; padding-block: 12px; padding-inline: 16px 4px; border: 0; background: none; color: inherit; font: inherit; text-align: start; cursor: pointer; }
.open > span:last-child { min-width: 0; }
.ico { display: grid; flex: none; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); color: var(--secondary-text-color); --mdc-icon-size: 20px; }
.bad .ico { background: var(--error-color); color: var(--text-primary-color); }
b { display: block; font-weight: 400; overflow-wrap: anywhere; }
small { display: block; color: var(--secondary-text-color); font-size: 12px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.btn { flex: none; max-width: 45%; min-height: 44px; margin-inline-end: 4px; padding: 0 12px; border: 0; border-radius: 22px; background: none; color: var(--primary-color); font: inherit; font-weight: 500; cursor: pointer; overflow-wrap: anywhere; }
.btn[disabled] { color: var(--disabled-text-color); cursor: default; }
.set { gap: 12px; padding-block: 12px; padding-inline: 16px; }
.set > div { flex: 1; min-width: 0; }
.toggle { position: relative; flex: none; box-sizing: content-box; width: 48px; height: 24px; margin-inline-end: -12px; padding: 0; border: 12px solid transparent; border-radius: 24px; background: var(--ha-color-form-background, var(--secondary-background-color)); background-clip: padding-box; box-shadow: none; cursor: pointer; }
/* The switch of Home Assistant: an edge, a tint when it is on, and the thumb in the colour. */
.toggle::before { content: ""; position: absolute; inset: 0; border: 1px solid var(--ha-color-border-neutral-normal, var(--secondary-text-color)); border-radius: 12px; }
.toggle::after { content: ""; position: absolute; inset-block-start: 3px; inset-inline-start: 3px; width: 18px; height: 18px; border-radius: 50%; background: var(--secondary-text-color); transition: inset-inline-start .12s; }
.toggle[aria-checked=true] { background-color: color-mix(in srgb, var(--primary-color) 14%, var(--card-background-color)); } .toggle[aria-checked=true]::before { border-color: var(--primary-color); }
.toggle[aria-checked=true]::after { inset-inline-start: 27px; background: var(--primary-color); }
.toggle[disabled] { opacity: .5; cursor: default; }
.none, .error { margin: 0; padding: 12px 16px; border-top: 1px solid var(--divider-color); color: var(--secondary-text-color); overflow-wrap: anywhere; }
.error { color: var(--error-color); }
h2 + .none { padding-top: 0; border-top: 0; }
button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
.toggle:focus-visible { outline-offset: -10px; }
@media (prefers-reduced-motion: reduce) { .toggle::after { transition: none; } }
`;

class OffDutyCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._seen = []; // the states the card was last drawn from
    this._busy = new Set(); // the entities an action is running for
    this._rows = 0;
    this.shadowRoot.addEventListener("click", (ev) => this._clicked(ev));
  }

  /* ------------------------------------------------------------------ what Home Assistant asks of a card */

  static getStubConfig() {
    // Written out, so that the editor shows each switch as it is.
    return Object.fromEntries(SWITCHES.map((name) => [name, true]));
  }

  /** The editor: a form Home Assistant draws from this. */
  static getConfigForm() {
    const boolean = (name) => ({ name, selector: { boolean: {} } });
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "devices", selector: { entity: { multiple: true, filter: { integration: "off_duty", domain: "binary_sensor" } } } },
        { name: "areas", selector: { area: { multiple: true } } },
        ...SWITCHES.map(boolean),
        { name: "empty", selector: { text: {} } },
        boolean("hide_empty"),
      ],
      computeLabel: (schema) => t(LABELS[schema.name] ?? schema.name),
    };
  }

  setConfig(config) {
    for (const name of ["devices", "areas"]) {
      const list = config?.[name];
      if (list !== undefined && !(Array.isArray(list) && list.every((item) => typeof item === "string"))) throw new Error(`"${name}" must be a list`);
    }
    for (const name of ["title", "empty"]) {
      if (config?.[name] !== undefined && typeof config[name] !== "string") throw new Error(`"${name}" must be a text`);
    }
    this._config = { ...config };
    if (this._hass) this._draw(true);
  }

  set hass(hass) {
    this._hass = hass;
    useLanguage(hass.locale?.language || "en");
    this._draw();
  }

  /** Home Assistant says when the dashboard is being edited. */
  set editMode(editing) {
    if (this._editing === Boolean(editing)) return;
    this._editing = Boolean(editing);
    if (this._hass) this._draw(true);
  }

  get editMode() {
    return Boolean(this._editing);
  }

  connectedCallback() {
    cards.add(this);
    if (this._hass) this._draw(true);
  }

  disconnectedCallback() {
    cards.delete(this);
    clearTimeout(this._later);
  }

  /** In rows of 50 px, for a view that puts cards in columns. */
  getCardSize() {
    return 1 + this._rows;
  }

  /** In a sections view: the whole width of a section, and as high as it needs. */
  getGridOptions() {
    return { columns: 12, min_columns: 6, min_rows: 1 };
  }

  /* ------------------------------------------------------------------ reading the entities */

  /** Off Duty's entities, from the registry and not from their ids: somebody may have renamed them. */
  _mine() {
    const hass = this._hass;
    if (this._mineFrom !== hass.entities) {
      this._mineFrom = hass.entities;
      this._ids = [];
      this._domains = new Map();
      for (const entry of Object.values(hass.entities || {})) {
        // One that is hidden is not for dashboards. One that is disabled has no state.
        if (entry.platform === "off_duty" && !entry.hidden) this._ids.push(entry.entity_id);
        if (!entry.device_id) continue;
        if (!this._domains.has(entry.device_id)) this._domains.set(entry.device_id, new Set());
        this._domains.get(entry.device_id).add(entry.entity_id.split(".")[0]);
      }
    }
    return this._ids;
  }

  /** The devices to show, the holiday switch and the wake buttons, from the states of now. */
  _read(ids) {
    const hass = this._hass;
    const found = { off: [], problems: [], waking: [], wake: new Map(), holiday: null, any: false, gone: false };
    for (const id of ids) {
      const state = hass.states[id];
      if (!state) continue;
      found.any = true;
      const [domain] = id.split(".");
      const about = state.attributes || {};
      if (domain === "switch" && "chosen" in about) found.holiday = state;
      if (!about.device_id) continue;
      if (domain === "button") {
        if (state.state !== "unavailable") found.wake.set(about.device_id, id);
        continue;
      }
      if (domain !== "binary_sensor" || about.rule === "maintenance") continue;
      if (GONE.has(state.state)) {
        found.gone = true;
        continue;
      }
      if (!this._wanted(id, about.device_id)) continue;
      const device = { id: about.device_id, entity: id, about, on: state.state === "on" };
      if (about.rule === "must_stay_on") {
        // Its sensor is about a device that is gone. One with a value that is wrong or stuck is there, and needs somebody as much.
        if (device.on || about.value_wrong || about.stuck) found.problems.push(device);
      } else if (device.on) found.off.push(device);
      else if (about.not_back) found.problems.push(device);
      else if (about.unloaded) found.waking.push(device);
    }
    return found;
  }

  /** Whether the settings ask for this device: by its sensor or its device id, and by its room. */
  _wanted(entity, deviceId) {
    const { devices, areas } = this._config;
    if (devices?.length && !devices.includes(entity) && !devices.includes(deviceId)) return false;
    return !areas?.length || areas.includes(this._hass.devices?.[deviceId]?.area_id);
  }

  _deviceName(device) {
    const known = this._hass.devices?.[device.id];
    return known?.name_by_user || known?.name || this._hass.states[device.entity]?.attributes.friendly_name || device.entity;
  }

  _room(device) {
    return this._hass.areas?.[this._hass.devices?.[device.id]?.area_id]?.name || "";
  }

  _icon(deviceId) {
    const domains = this._domains.get(deviceId);
    return ICONS.find(([domain]) => domains?.has(domain))?.[1] || "mdi:devices";
  }

  /* ------------------------------------------------------------------ times and reasons */

  _format(options) {
    const locale = this._hass.locale || {};
    // Not hour12: with it, some browsers write "00:15 pm" for a quarter past noon.
    const hourCycle = { 12: "h12", 24: "h23" }[locale.time_format];
    const timeZone = locale.time_zone === "server" ? this._hass.config?.time_zone : undefined;
    return new Intl.DateTimeFormat(language, { ...options, ...(options.hour ? { hourCycle } : {}), timeZone });
  }

  /** "08:12" today, "21 Dec, 08:12" before that, with the year when it is another one. */
  _when(iso) {
    const at = new Date(iso);
    if (Number.isNaN(at.getTime())) return "";
    const day = this._format({ year: "numeric", month: "numeric", day: "numeric" });
    const time = { hour: "2-digit", minute: "2-digit" };
    const today = day.format(at) === day.format(new Date());
    const year = this._format({ year: "numeric" });
    const other = year.format(at) === year.format(new Date()) ? {} : { year: "numeric" };
    return this._format(today ? time : { day: "numeric", month: "short", ...other, ...time }).format(at);
  }

  /** A day as people write it: "24 Dec 2026". */
  _date(iso) {
    const at = new Date(`${iso}T00:00Z`);
    if (Number.isNaN(at.getTime())) return String(iso);
    return new Intl.DateTimeFormat(language, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(at);
  }

  _monthDay(text) {
    const [month, day] = text.split("-").map(Number);
    return new Intl.DateTimeFormat(language, { day: "numeric", month: "short", timeZone: "UTC" }).format(Date.UTC(2024, month - 1, day));
  }

  /** "23:00", or "11:00 pm" for who uses that. */
  _clock(text) {
    const [hour, minute] = text.split(":").map(Number);
    const hourCycle = { 12: "h12", 24: "h23" }[this._hass.locale?.time_format];
    return new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit", hourCycle, timeZone: "UTC" }).format(Date.UTC(2024, 0, 1, hour, minute));
  }

  /** The name of an entity. Of one of its attributes, written as "media_player.x (source)": "Receiver (Source)". As in the panel. */
  _entityName(id) {
    const state = this._hass.states[id];
    if (state) return state.attributes.friendly_name || id;
    const [, entity, attribute] = /^([a-z_]+\.[a-z0-9_]+) \((.+)\)$/.exec(id || "") || [];
    if (!entity) return id;
    const of = this._hass.states[entity];
    return `${this._entityName(entity)} (${(of && this._hass.formatEntityAttributeName?.(of, attribute)) || attribute})`;
  }

  /** A reason of Off Duty in the user's language, with names for entity ids and dates as people write them. */
  _reason(text) {
    if (!text) return "";
    const found = this._reasons(String(text));
    if (!found) return String(text).replace(/\b[a-z_]+\.[a-z0-9_]+\b/g, (id) => this._entityName(id));
    return found.map(([written, shown], index) => (!index || startsWithName(written) ? shown : lower(shown))).reduce((first, second) => t("{first} and {second}", { first, second }));
  }

  /** The reasons in a text, one or several joined with "and", each as written and as shown. */
  _reasons(text) {
    // Several reasons first: a state can be any text, so "is {state}" would take the next one with it.
    for (let at = text.indexOf(" and "); at > 0; at = text.indexOf(" and ", at + 1)) {
      const first = this._knownReason(text.slice(0, at));
      const rest = first && this._reasons(text.slice(at + 5));
      if (rest) return [[text.slice(0, at), first], ...rest];
    }
    const known = this._knownReason(text);
    return known ? [[text, known]] : null;
  }

  _knownReason(text) {
    for (const [reason, pattern] of REASON_PATTERNS) {
      const match = pattern.exec(text);
      if (!match) continue;
      const shown = { ...match.groups };
      if (shown.reason) {
        const inner = this._knownReason(shown.reason);
        if (!inner) continue;
        shown.reason = startsWithName(shown.reason) ? inner : lower(inner);
      }
      if (shown.entity) shown.entity = this._entityName(shown.entity);
      if (shown.limit) shown.limit = shown.limit.replace(/^-?[\d.]+(?:e[+-]?\d+)?/, (number) => new Intl.NumberFormat(language, { maximumFractionDigits: 10 }).format(Number(number)));
      if (shown.date) shown.date = this._date(shown.date);
      if (shown.time) shown.time = this._clock(shown.time);
      for (const key of ["watts", "minutes", "degrees", "hours"]) if (shown[key]) shown[key] = Number(shown[key]);
      for (const key of ["start", "end"]) if (shown[key]) shown[key] = shown[key].includes(":") ? this._clock(shown[key]) : this._monthDay(shown[key]);
      return t(reason, shown);
    }
    return "";
  }

  /* ------------------------------------------------------------------ drawing */

  /** Draw the card when something it shows has changed. `always`: other texts or other settings. */
  _draw(always = false) {
    if (!this._hass || language === undefined) return;
    const ids = this._mine();
    const seen = ids.map((id) => this._hass.states[id]);
    if (!always && seen.length === this._seen.length && seen.every((state, index) => state === this._seen[index])) return;
    const found = this._read(ids);
    // Off Duty is reloading: what the card shows stays for a moment, so that it does not flicker.
    if (!always && found.gone && this._drawn) {
      this._later ??= setTimeout(() => {
        this._later = undefined;
        this._draw(true);
      }, RELOAD_MS);
      return;
    }
    clearTimeout(this._later);
    this._later = undefined;
    this._seen = seen;
    this._drawn = true;
    this._render(found);
  }

  _render(found) {
    const config = this._config;
    const shown = (name) => config[name] !== false;
    const sameName = new Map();
    const lists = [shown("show_off_duty") ? found.off : [], shown("show_problems") ? found.problems : [], shown("show_waking") ? found.waking : []];
    for (const device of lists.flat()) {
      device.name = this._deviceName(device);
      sameName.set(device.name, (sameName.get(device.name) || 0) + 1);
    }
    for (const device of lists.flat()) {
      // Two devices with one name: the room tells them apart.
      const room = sameName.get(device.name) > 1 && this._room(device);
      device.shown = room ? `${device.name} (${room})` : device.name;
    }
    for (const list of lists) list.sort((a, b) => a.shown.localeCompare(b.shown, language, { numeric: true }));
    const [off, problems, waking] = lists;
    const rows = [...off.map((d) => this._offRow(d, found.wake)), ...problems.map((d) => this._problemRow(d)), ...waking.map((d) => this._wakingRow(d))];
    const holiday = shown("show_holiday") && found.holiday && !GONE.has(found.holiday.state) ? this._holidayRow(found.holiday) : "";
    this._rows = rows.length + (holiday ? 1 : 0) || 1;

    // Not while the dashboard is edited: a card nobody sees cannot be changed.
    const hide = Boolean(config.hide_empty) && !rows.length && !this._editing;
    if (hide !== this.hidden) {
      this.hidden = hide;
      // For the view, which gives a hidden card no room.
      this.dispatchEvent(new Event("card-visibility-changed", { bubbles: true, composed: true }));
    }
    const counts = [
      off.length ? `<span class="count">${esc(tn(off.length, "{n} off on purpose", "{n} off on purpose"))}</span>` : "",
      problems.length ? `<span class="count bad">${esc(tn(problems.length, "{n} needs attention", "{n} need attention"))}</span>` : "",
    ].join("");
    const title = config.title ?? "Off Duty";
    const head = title || counts ? `<h2><ha-icon aria-hidden="true" icon="mdi:moon-waning-crescent"></ha-icon><span class="name">${esc(title)}</span>${counts}</h2>` : "";
    const nothing = !found.any || (found.gone && !rows.length) ? t("Off Duty is not loaded") : config.empty || t("Nothing is off duty");
    const error = this._error ? `<p class="error" role="alert">${esc(this._error)}</p>` : "";

    const focused = this.shadowRoot.activeElement?.dataset.key;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card>${head}${rows.join("") || `<p class="none">${esc(nothing)}</p>`}${holiday}${error}</ha-card>`;
    if (focused) [...this.shadowRoot.querySelectorAll("[data-key]")].find((el) => el.dataset.key === focused)?.focus();
  }

  /** A device: press it for all that Home Assistant knows about its sensor, and one button for what it needs. */
  _row(device, text, button = "", kind = "") {
    return `<div class="row ${kind}"><button class="open" type="button" data-key="open ${esc(device.entity)}" data-info="${esc(device.entity)}"><span class="ico"><ha-icon aria-hidden="true" icon="${esc(this._icon(device.id))}"></ha-icon></span><span><b>${esc(device.shown)}</b><small>${esc(text)}</small></span></button>${button}</div>`;
  }

  _offRow(device, wake) {
    const when = device.about.since && this._when(device.about.since);
    const since = when ? t("since {when}", { when }) : "";
    const entity = this._config.show_wake !== false && wake.get(device.id);
    const button = entity
      ? `<button class="btn" type="button" data-key="wake ${esc(entity)}" data-wake="${esc(entity)}" aria-label="${esc(`${t("Wake now")}: ${device.shown}`)}" ${this._busy.has(entity) ? "disabled" : ""}>${esc(t("Wake"))}</button>`
      : "";
    return this._row(device, [this._reason(device.about.reason), since].filter(Boolean).join(" · "), button);
  }

  /** A device that must stay on and is gone or off, or one that did not come back when its rule ended. */
  _problemRow(device) {
    const about = device.about;
    if (about.rule !== "must_stay_on") return this._row(device, t("Did not come back"), "", "bad");
    if (!device.on) {
      const from = about.value_wrong ? about.value_since : about.stuck_since;
      const since = from && t("since {when}", { when: this._when(from) });
      return this._row(device, [t("Must stay on"), about.value_wrong ? t("Value wrong") : t("Value stuck"), since].filter(Boolean).join(" · "), "", "bad");
    }
    const what =
      about.switched_off && about.off_since
        ? t("Off since {when}", { when: this._when(about.off_since) })
        : about.unavailable_since
          ? t("Unavailable since {when}", { when: this._when(about.unavailable_since) })
          : about.switched_off
            ? t("It was switched off")
            : t("Unavailable");
    return this._row(device, [t("Must stay on"), what].join(" · "), "", "bad");
  }

  _wakingRow(device) {
    const { setup_at: at, waits_for: first } = device.about;
    if (first?.length && new Date(at) > Date.now()) {
      const names = first.map((id) => this._hass.devices?.[id]).map((d) => d?.name_by_user || d?.name || t("another device"));
      return this._row(device, t("Waiting for {names}", { names: names.join(", ") }));
    }
    const text = at && new Date(at) > Date.now() ? t("Setting up again at {time}", { time: this._when(at) }) : t("Waking up");
    return this._row(device, text);
  }

  _holidayRow(state) {
    const on = state.state === "on";
    const { devices = [], until, chosen = 0, admins_only: admins } = state.attributes;
    // Home Assistant would refuse it: said here before somebody tries.
    const refused = admins && !this._hass.user?.is_admin;
    const text = on
      ? [tn(devices.length, "{n} device off duty", "{n} devices off duty"), until ? lower(t("Until {time}", { time: this._date(until) })) : ""].filter(Boolean).join(" · ")
      : refused
        ? t("Administrators only")
        : chosen
          ? t("Off until you end it")
          : t("Choose its devices in the Off Duty panel first");
    const stuck = refused || (!on && !chosen) || this._busy.has(state.entity_id);
    return `<div class="set"><div><b>${esc(t("Holiday mode"))}</b><small>${esc(text)}</small></div><button class="toggle" type="button" role="switch" aria-checked="${on}" aria-label="${esc(t("Holiday mode"))}" data-key="holiday" data-holiday="${esc(state.entity_id)}" ${stuck ? "disabled" : ""}></button></div>`;
  }

  /* ------------------------------------------------------------------ doing */

  _clicked(ev) {
    const el = ev.target.closest("button");
    if (!el || el.disabled) return;
    if (el.dataset.info) {
      // The dialog every card opens for an entity.
      this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: el.dataset.info } }));
    } else if (el.dataset.wake) {
      this._call(el.dataset.wake, "press");
    } else if (el.dataset.holiday) {
      this._call(el.dataset.holiday, el.getAttribute("aria-checked") === "true" ? "turn_off" : "turn_on");
    }
  }

  /** An ordinary action on one entity. Home Assistant says in the user's language why it failed. */
  async _call(entity, service) {
    if (this._busy.has(entity)) return;
    this._busy.add(entity);
    this._error = "";
    this._draw(true);
    try {
      if (service === "press") await this._hass.callService("button", "press", { entity_id: entity });
      else if (service === "turn_on") await this._hass.callService("switch", "turn_on", { entity_id: entity });
      else await this._hass.callService("switch", "turn_off", { entity_id: entity });
    } catch (err) {
      // A lost connection comes without a message.
      this._error = err?.message || t("Lost the connection to Home Assistant. Try again when it is back.");
    }
    this._busy.delete(entity);
    this._draw(true);
  }
}

// Home Assistant loads this file once. Somebody who also added it as a dashboard resource loads it twice.
if (!customElements.get("off-duty-card")) {
  customElements.define("off-duty-card", OffDutyCard);
  window.customCards = window.customCards || [];
  window.customCards.push(PICKED);
}
