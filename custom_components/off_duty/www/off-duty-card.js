/*
 * Off Duty dashboard cards. off-duty-card: the devices that are off duty, a button to wake each one, and the holiday
 * switch. off-duty-must-stay-on-card: the devices that must stay on, with their uptime, battery and outages.
 * off-duty-timeline-card: the bars of the panel's timeline. off-duty-wrap: holds any other card, and dims or hides it
 * while its device is off duty. And off-duty-wake, which is no card: a row of buttons on a tile card of Home Assistant.
 * Plain web component, no build step. Home Assistant loads it on every page while Off Duty is set up.
 *
 * All but the timeline read entity states only and call ordinary actions (button.press, switch.turn_on, switch.turn_off,
 * and off_duty.wake and off_duty.clear from a tile), so they work for everybody who can see the dashboard, not only for
 * administrators. Where waking is for administrators only, the first card asks for a wake instead: with a command that
 * every user has. The timeline is not in any state: that card asks for it as the panel does, with a command for
 * administrators and the users who may look, and says so to everybody else. What draws it (off-duty-bars.js) is only
 * loaded when there is such a card.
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

/** What the card picker says about these cards. In English until a card has been shown. */
const PICKED = [
  {
    type: "off-duty-card",
    name: "Off Duty",
    description: N("The devices that are off duty, a button to wake each one, and the holiday switch."),
    preview: true,
    documentationURL: "https://tempus2016.github.io/off-duty/dashboard-card/",
  },
  {
    type: "off-duty-must-stay-on-card",
    name: "Off Duty (must stay on)",
    description: N("Devices that must stay on, with their uptime, battery and outages."),
    preview: true,
    documentationURL: "https://tempus2016.github.io/off-duty/dashboard-card/#must-stay-on",
  },
  {
    type: "off-duty-timeline-card",
    name: "Off Duty (Timeline)",
    description: N("When each device was off duty, as bars: 7 days, 30 days or a year."),
    preview: true,
    documentationURL: "https://tempus2016.github.io/off-duty/dashboard-card/#timeline",
  },
  {
    type: "off-duty-wrap",
    name: "Off Duty (Dim or hide a card)",
    description: N("Holds another card, and dims or hides it while its device is off duty."),
    preview: true,
    documentationURL: "https://tempus2016.github.io/off-duty/dashboard-card/#wrap",
  },
];
const DESCRIPTIONS = PICKED.map((card) => card.description);

/** What the editor of a tile card offers under Features. Its name is put in the user's language as those of the cards. */
const FEATURE = {
  type: "off-duty-wake",
  name: "Off Duty (Wake)",
  isSupported: (hass, context) => {
    // The first moment somebody asks for the name.
    useLanguage(hass.locale?.language || "en");
    const sensor = sensorFor(hass, askedFor(hass, context?.entity_id));
    return Boolean(sensor) && isOffDutySensor(hass, sensor);
  },
  configurable: true,
};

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
  PICKED.forEach((card, index) => (card.description = t(DESCRIPTIONS[index])));
  PICKED[1].name = t("{name} (must stay on)", { name: "Off Duty" });
  PICKED[2].name = `Off Duty (${t("Timeline")})`;
  PICKED[3].name = `Off Duty (${t("Dim or hide a card")})`;
  FEATURE.name = `Off Duty (${t("Wake")})`;
  for (const card of cards) card._draw(true);
};

/*
 * The reasons Off Duty gives for a device that is off duty, which are English in its sensor. As in the
 * panel, which has all of them: a reason that is not here is shown as it is written.
 */
const REASONS = [
  // A condition that is turned round, with one of the others in it. First: the others would take its start for a name.
  N("Not: {reason}"),
  // A mode can have any name, so before the others.
  N("The mode {name} is on"),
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
  name: ".+",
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
  show_uptime: N("Uptime"),
  show_outages: N("Outages, with a bar for each day"),
  show_battery: N("Battery level"),
  span: N("How far back"),
  show_legend: N("What the colours mean"),
  device: N("Device"),
  when_off: N("While it is off duty"),
  lengths: N("How long to wake it, in minutes"),
};
const SWITCHES = ["show_off_duty", "show_problems", "show_waking", "show_wake", "show_holiday"];
// The same of the card for devices that must stay on.
const FIGURES = ["show_uptime", "show_outages", "show_battery"];
const GONE = new Set(["unavailable", "unknown"]);
/** Whether a state is of the sensor that says a device is off duty. A device that must stay on has other ones. */
const isOffDutySensor = (hass, { entity_id: id, attributes }) =>
  id.startsWith("binary_sensor.") && hass.entities?.[id]?.platform === "off_duty" && Boolean(attributes.device_id) && !["must_stay_on", "maintenance"].includes(attributes.rule);

/** The entities of Off Duty, hidden ones too: for what somebody chose one device for. The same list until the registry changes. */
let mineFrom;
let mine = [];
const everyOne = (hass) => {
  if (mineFrom !== hass.entities) {
    mineFrom = hass.entities;
    mine = Object.values(mineFrom || {}).filter((entry) => entry.platform === "off_duty").map((entry) => entry.entity_id);
  }
  return mine;
};

/** The state of the sensor about one of `wanted` (its own id or a device id). Null when there is none, undefined when nobody can tell now. */
const sensorFor = (hass, wanted) => {
  let follows = null;
  let any = false;
  let gone = false;
  for (const id of everyOne(hass)) {
    if (!id.startsWith("binary_sensor.")) continue;
    const state = hass.states[id];
    const { device_id: about, included_devices: with_it } = state?.attributes || {};
    if (state && GONE.has(state.state)) gone = true;
    if (!about || GONE.has(state.state)) continue;
    any = true;
    if (wanted.has(id) || wanted.has(about)) return state;
    if (with_it?.some((other) => wanted.has(other))) follows = state;
  }
  // While Off Duty reloads they go and come one by one: the one that is looked for can be among those.
  return follows || (any && !gone ? null : undefined);
};

/** What sensorFor looks for with an entity: that one and its device. One of Off Duty itself says which device it is about. */
const askedFor = (hass, entity) => {
  const entry = hass.entities?.[entity];
  const device = entry?.platform === "off_duty" ? hass.states[entity]?.attributes.device_id : entry?.device_id;
  return new Set([entity, device].filter(Boolean));
};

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
.count.bad, .bad .open > span:nth-child(2) small { color: var(--error-color); }
.row, .set { display: flex; align-items: center; border-top: 1px solid var(--divider-color); }
.open { display: flex; flex: 1; gap: 12px; align-items: center; min-width: 0; min-height: 44px; padding-block: 12px; padding-inline: 16px 4px; border: 0; background: none; color: inherit; font: inherit; text-align: start; cursor: pointer; }
.open > span:nth-child(2) { min-width: 0; }
.ico { display: grid; flex: none; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); color: var(--secondary-text-color); --mdc-icon-size: 20px; }
.bad .ico { background: var(--error-color); color: var(--text-primary-color); }
b { display: block; font-weight: 400; overflow-wrap: anywhere; }
small { display: block; color: var(--secondary-text-color); font-size: 12px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.care .ico { background: var(--warning-color); color: var(--text-primary-color); }
.care .figures small { color: var(--primary-text-color); }
.figures { flex: 1; }
.figures + .pct { flex: none; margin-inline-start: auto; padding-inline-end: 12px; text-align: end; font-variant-numeric: tabular-nums; }
.pct b, .pct small { overflow-wrap: normal; white-space: nowrap; }
/* The bars of the panel, one for each day. */
.days { display: flex; gap: 2px; max-width: 208px; margin-top: 4px; }
.days i { flex: 1 1 5px; min-width: 0; height: 14px; border-radius: 1px; background: var(--success-color); }
.days i.b { background: var(--error-color); }
.days i.n { background: var(--divider-color); }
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
/* What the bars of the timeline are coloured with: see off-duty-bars.js. */
.bars { --line: var(--divider-color); --accent: var(--primary-color); --chip: var(--secondary-background-color); --bad: var(--error-color); --muted: var(--secondary-text-color); }
/* In a sections view with a number of rows somebody chose, the rest is a scroll away. Without one it is as high as it needs. */
:host(off-duty-timeline-card) { height: 100%; } :host(off-duty-timeline-card) ha-card { box-sizing: border-box; height: 100%; overflow: auto; }
.bars button { color: inherit; font: inherit; }
.bars.plain .tlkey, .bars.plain .tlnote { display: none; }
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
    this._asks = null; // whether this user asks for a wake, and their requests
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
    this._followAsks();
    this._draw();
  }

  /** Follow whether this user has to ask for a wake: the server says so. Not for an administrator, who never has to. */
  _followAsks() {
    if (this._asksUnsub || !this._showsWake() || !this.isConnected || !this._hass.connection || this._hass.user?.is_admin !== false) return;
    this._asksUnsub = this._hass.connection.subscribeMessage((asks) => {
      this._asks = asks;
      this._draw(true);
    }, { type: "off_duty/ask/subscribe" });
    // An Off Duty from before it. Not asked again: nothing changes that but another Off Duty, and a new page.
    this._asksUnsub.catch(() => {});
  }

  /** Only this card has the button, and none of the cards made from it. */
  _showsWake() {
    return this.constructor === OffDutyCard && this._config.show_wake !== false;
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
    if (this._hass) {
      this._followAsks();
      this._draw(true);
    }
  }

  disconnectedCallback() {
    cards.delete(this);
    clearTimeout(this._later);
    this._asksUnsub?.then((unsub) => unsub()).catch(() => {});
    this._asksUnsub = null;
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
      this._sensors = new Map();
      for (const entry of Object.values(hass.entities || {})) {
        // One that is hidden is not for dashboards. One that is disabled has no state.
        if (entry.platform === "off_duty" && !entry.hidden) this._ids.push(entry.entity_id);
        if (!entry.device_id) continue;
        if (!this._domains.has(entry.device_id)) this._domains.set(entry.device_id, new Set());
        const [domain] = entry.entity_id.split(".");
        this._domains.get(entry.device_id).add(domain);
        if (entry.platform === "off_duty" || !["sensor", "binary_sensor"].includes(domain)) continue;
        if (!this._sensors.has(entry.device_id)) this._sensors.set(entry.device_id, []);
        this._sensors.get(entry.device_id).push(entry.entity_id);
      }
    }
    return this._ids;
  }

  /** The entities the card is drawn from: it is drawn again when one of them changes. */
  _shownFrom(ids) {
    return ids;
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

  /** "35 s", "12 min" or "2 h 5 min". As in the panel. */
  _downFor(seconds) {
    if (seconds < 60) return `${formatNumber(seconds)} ${t("s")}`;
    const minutes = Math.round(seconds / 60);
    const rest = minutes % 60;
    if (minutes < 120) return `${formatNumber(minutes)} ${t("min")}`;
    return `${formatNumber((minutes - rest) / 60)} ${t("h")}${rest ? ` ${formatNumber(rest)} ${t("min")}` : ""}`;
  }

  /* ------------------------------------------------------------------ drawing */

  /** Draw the card when something it shows has changed. `always`: other texts or other settings. */
  _draw(always = false) {
    if (!this._hass || language === undefined) return;
    const ids = this._mine();
    const seen = this._shownFrom(ids).map((id) => this._hass.states[id]);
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

  /** Give each device the name it is shown with. */
  _nameAll(devices) {
    const sameName = new Map();
    for (const device of devices) {
      device.name = this._deviceName(device);
      sameName.set(device.name, (sameName.get(device.name) || 0) + 1);
    }
    for (const device of devices) {
      // Two devices with one name: the room tells them apart.
      const room = sameName.get(device.name) > 1 && this._room(device);
      device.shown = room ? `${device.name} (${room})` : device.name;
    }
  }

  _sort(list) {
    return list.sort((a, b) => a.shown.localeCompare(b.shown, language, { numeric: true }));
  }

  _render(found) {
    const config = this._config;
    const shown = (name) => config[name] !== false;
    const lists = [shown("show_off_duty") ? found.off : [], shown("show_problems") ? found.problems : [], shown("show_waking") ? found.waking : []];
    this._nameAll(lists.flat());
    for (const list of lists) this._sort(list);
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
      this._attention(problems.length),
    ].join("");
    const head = this._head("mdi:moon-waning-crescent", config.title ?? "Off Duty", counts);
    const nothing = !found.any || (found.gone && !rows.length) ? t("Off Duty is not loaded") : config.empty || t("Nothing is off duty");
    const error = this._error ? `<p class="error" role="alert">${esc(this._error)}</p>` : "";

    this._paint(`${head}${rows.join("") || `<p class="none">${esc(nothing)}</p>`}${holiday}${error}`);
  }

  _attention(n) {
    return n ? `<span class="count bad">${esc(tn(n, "{n} needs attention", "{n} need attention"))}</span>` : "";
  }

  _head(icon, title, counts) {
    return title || counts ? `<h2><ha-icon aria-hidden="true" icon="${icon}"></ha-icon><span class="name">${esc(title)}</span>${counts}</h2>` : "";
  }

  /** Put it on the page, and the focus back where it was. */
  _paint(html) {
    const focused = this.shadowRoot.activeElement?.dataset.key;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card>${html}</ha-card>`;
    if (focused) [...this.shadowRoot.querySelectorAll("[data-key]")].find((el) => el.dataset.key === focused)?.focus();
  }

  /** A device: press it for all that Home Assistant knows about its sensor, and one button for what it needs. */
  _row(device, text, button = "", kind = "") {
    return `<div class="row ${kind}"><button class="open" type="button" data-key="open ${esc(device.entity)}" data-info="${esc(device.entity)}"><span class="ico"><ha-icon aria-hidden="true" icon="${esc(this._icon(device.id))}"></ha-icon></span><span><b>${esc(device.shown)}</b><small>${esc(text)}</small></span></button>${button}</div>`;
  }

  _offRow(device, wake) {
    const when = device.about.since && this._when(device.about.since);
    const since = when ? t("since {when}", { when }) : "";
    const entity = this._showsWake() && wake.get(device.id);
    if (this._showsWake() && this._asks?.ask) return this._askRow(device, since);
    const button = entity
      ? `<button class="btn" type="button" data-key="wake ${esc(entity)}" data-wake="${esc(entity)}" aria-label="${esc(`${t("Wake now")}: ${device.shown}`)}" ${this._busy.has(entity) ? "disabled" : ""}>${esc(t("Wake"))}</button>`
      : "";
    return this._row(device, [this._reason(device.about.reason), since].filter(Boolean).join(" · "), button);
  }

  /** For a user who has to ask for a wake: "Ask", or what became of it. */
  _askRow(device, since) {
    const mine = this._asks.devices[device.id];
    const said = !mine ? "" : mine.state === "waiting" ? t("asked at {when}, waiting for an answer", { when: this._when(mine.at) }) : mine.state === "no" ? t("asked, and the answer was no") : t("asked, and nobody answered");
    const button =
      mine?.state === "waiting"
        ? ""
        : `<button class="btn" type="button" data-key="ask ${esc(device.id)}" data-ask="${esc(device.id)}" aria-label="${esc(`${t("Ask to wake it")}: ${device.shown}`)}" ${this._busy.has(device.id) ? "disabled" : ""}>${esc(t("Ask"))}</button>`;
    return this._row(device, [this._reason(device.about.reason), since, said].filter(Boolean).join(" · "), button);
  }

  /** A device that must stay on and is gone or off, or one that did not come back when its rule ended. */
  _problemRow(device) {
    if (device.about.rule !== "must_stay_on") return this._row(device, t("Did not come back"), "", "bad");
    return this._row(device, [t("Must stay on"), ...this._trouble(device)].join(" · "), "", "bad");
  }

  /** What is wrong with a device that must stay on: nothing, or one or two texts. */
  _trouble({ about, on }) {
    if (!on) {
      if (!about.value_wrong && !about.stuck) return [];
      const from = about.value_wrong ? about.value_since : about.stuck_since;
      return [about.value_wrong ? t("Value wrong") : t("Value stuck"), from && t("since {when}", { when: this._when(from) })].filter(Boolean);
    }
    if (about.switched_off && about.off_since) return [t("Off since {when}", { when: this._when(about.off_since) })];
    if (about.unavailable_since) return [t("Unavailable since {when}", { when: this._when(about.unavailable_since) })];
    return [about.switched_off ? t("It was switched off") : t("Unavailable")];
  }

  _wakingRow(device) {
    return this._row(device, this._wakingText(device.about));
  }

  _wakingText({ setup_at: at, waits_for: first }) {
    if (first?.length && new Date(at) > Date.now()) {
      const names = first.map((id) => this._hass.devices?.[id]).map((d) => d?.name_by_user || d?.name || t("another device"));
      return t("Waiting for {names}", { names: names.join(", ") });
    }
    return at && new Date(at) > Date.now() ? t("Setting up again at {time}", { time: this._when(at) }) : t("Waking up");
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
    } else if (el.dataset.ask) {
      this._call(el.dataset.ask, "ask");
    } else if (el.dataset.holiday) {
      this._call(el.dataset.holiday, el.getAttribute("aria-checked") === "true" ? "turn_off" : "turn_on");
    }
  }

  /** An ordinary action on one entity, or `ask` for one device. Home Assistant says in the user's language why it failed. */
  async _call(entity, service) {
    if (this._busy.has(entity)) return;
    this._busy.add(entity);
    this._error = "";
    this._draw(true);
    try {
      if (service === "ask") await this._hass.callWS({ type: "off_duty/ask", device_id: entity });
      else if (service === "press") await this._hass.callService("button", "press", { entity_id: entity });
      else if (service === "turn_on") await this._hass.callService("switch", "turn_on", { entity_id: entity });
      else await this._hass.callService("switch", "turn_off", { entity_id: entity });
    } catch (err) {
      // A lost connection comes without a message.
      this._error = (service === "ask" ? err?.message && t(err.message) : err?.message) || t("Lost the connection to Home Assistant. Try again when it is back.");
    }
    this._busy.delete(entity);
    this._draw(true);
  }
}

/**
 * The devices that must stay on: the uptime of the last 30 days, the outages and the battery of each one.
 *
 * The figures and the bars are the ones of the panel, from the uptime sensor. The battery is read from the device's own
 * entities, as Off Duty does it (health.py), so it is there for a rule that does not watch it too.
 */
class MustStayOnCard extends OffDutyCard {
  static getStubConfig() {
    return Object.fromEntries(FIGURES.map((name) => [name, true]));
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        // The sensor that says a device is missing is the only one of Off Duty with this class.
        { name: "devices", selector: { entity: { multiple: true, filter: { integration: "off_duty", domain: "binary_sensor", device_class: "problem" } } } },
        { name: "areas", selector: { area: { multiple: true } } },
        ...FIGURES.map((name) => ({ name, selector: { boolean: {} } })),
      ],
      computeLabel: (schema) => t(LABELS[schema.name] ?? schema.name),
    };
  }

  /** Text, bars and a figure beside each other: half a section is too narrow for that on a phone. */
  getGridOptions() {
    return { columns: 12, min_columns: 9, min_rows: 1 };
  }

  _shownFrom(ids) {
    const batteries = [];
    if (this._config.show_battery !== false) {
      const devices = new Set(ids.map((id) => this._hass.states[id]?.attributes).filter((about) => about?.rule === "must_stay_on").map((about) => about.device_id));
      for (const device of devices) batteries.push(...this._batteries(device));
    }
    return [...ids, ...batteries];
  }

  _batteries(deviceId) {
    return (this._sensors.get(deviceId) || []).filter((id) => this._hass.states[id]?.attributes.device_class === "battery");
  }

  _read(ids) {
    const found = { must: [], uptime: new Map(), any: false, gone: false };
    const sensors = [];
    for (const id of ids) {
      const state = this._hass.states[id];
      if (!state) continue;
      found.any = true;
      const about = state.attributes || {};
      if (id.startsWith("sensor.") && about.device_id && "outages_30" in about) found.uptime.set(about.device_id, state);
      else if (id.startsWith("binary_sensor.")) sensors.push([id, state, about]);
    }
    for (const [id, state, about] of sensors) {
      // Without attributes nobody knows whose sensor it is: Off Duty is reloading, or it is not running.
      if (GONE.has(state.state)) found.gone = true;
      else if (about.rule === "must_stay_on" && about.device_id && (this._wanted(id, about.device_id) || this._wanted(found.uptime.get(about.device_id)?.entity_id, about.device_id))) {
        found.must.push({ id: about.device_id, entity: id, about, on: state.state === "on" });
      }
    }
    return found;
  }

  _render(found) {
    this._nameAll(found.must);
    const lists = [[], [], []];
    for (const device of found.must) {
      const { about } = device;
      device.trouble = about.maintenance ? [] : this._trouble(device);
      const care = !about.maintenance && (about.battery_low || about.quiet || about.signal_weak);
      lists[device.trouble.length ? 0 : care ? 1 : 2].push(device);
    }
    const kinds = ["bad", "care", ""];
    const rows = lists.flatMap((list, index) => this._sort(list).map((device) => this._mustRow(device, found.uptime.get(device.id), kinds[index])));
    // A row with bars is higher than the 50 px of one step.
    this._rows = Math.ceil(rows.length * (this._config.show_outages === false ? 1.2 : 1.6)) || 1;
    const head = this._head("mdi:shield-check", this._config.title ?? t("Must stay on"), this._attention(lists[0].length + lists[1].length));
    const nothing = !found.any || found.gone ? t("Off Duty is not loaded") : t("No device here must stay on");
    this._paint(head + (rows.join("") || `<p class="none">${esc(nothing)}</p>`));
  }

  _mustRow(device, sensor, kind) {
    const { about } = device;
    const shown = (name) => this._config[name] !== false;
    // Without a percentage yet the sensor is unknown and has its attributes. Unavailable, or hidden: no figures.
    const up = sensor?.attributes.days?.length ? sensor.attributes : null;
    const known = up?.days.some((day) => typeof day === "number");
    const last = up?.outage_days.at(-1);
    const work = about.maintenance && [t("Being worked on"), about.maintenance_until && lower(t("Until {time}", { time: this._when(about.maintenance_until) }))];
    const text = [
      ...(work || device.trouble),
      !work && !device.trouble.length && about.quiet && t("Gone quiet"),
      !work && !device.trouble.length && about.signal_weak && t("Weaker signal"),
      // While it is gone, the outage that goes on is the last one.
      !device.on && !work && shown("show_outages") && known && (last ? t("Last outage {date}", { date: this._shortDay(last) }) : t("No outage")),
      shown("show_battery") && this._batteryText(device),
    ].filter(Boolean).join(" · ").replace(/^./u, (first) => first.toLocaleUpperCase(plurals.resolvedOptions().locale));
    const bars = shown("show_outages") && up ? this._bars(up) : "";
    const figure = shown("show_uptime") && up ? this._figure(sensor, up) : "";
    return `<div class="row ${kind}"><button class="open" type="button" data-key="open ${esc(device.entity)}" data-info="${esc(device.entity)}"><span class="ico"><ha-icon aria-hidden="true" icon="${esc(this._icon(device.id))}"></ha-icon></span><span class="figures"><b>${esc(device.shown)}</b>${text ? `<small>${esc(text)}</small>` : ""}${bars}</span>${figure}</button></div>`;
  }

  /** "Battery 71%": the lowest when there are several, and the last one read while the device is gone. */
  _batteryText({ id, about }) {
    let level = null;
    let low = false;
    for (const entity of this._batteries(id)) {
      const { state, attributes } = this._hass.states[entity];
      if (GONE.has(state)) continue;
      if (entity.startsWith("binary_sensor.")) low ||= state === "on";
      else if (attributes.unit_of_measurement === "%" && state.trim() && Number.isFinite(Number(state))) level = Math.min(level ?? Infinity, Number(state));
    }
    level ??= typeof about.battery === "number" ? about.battery : null;
    if (level !== null) return t("Battery {n}%", { n: Math.round(level) });
    return low || about.battery_low ? t("Battery low") : "";
  }

  /** "99.98%" over "30 days", or fewer while Off Duty has not counted that long. As in the panel. */
  _figure(sensor, up) {
    const percent = Number(sensor.state);
    const said = GONE.has(sensor.state) || !Number.isFinite(percent) ? "–" : new Intl.NumberFormat(language, { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(percent / 100);
    const counted = up.since && up.today ? Math.min(up.days.length, Math.round((Date.parse(up.today) - Date.parse(up.since)) / 864e5) + 1) : 0;
    return `<span class="pct" title="${esc(t("Uptime"))}"><b>${esc(said)}</b><small>${esc(counted ? tn(counted, "{n} day", "{n} days") : t("No data yet"))}</small></span>`;
  }

  /** A bar for each day: red for one with an outage, grey for one nothing is known about. */
  _bars({ days, today, outage_days: outages }) {
    const end = Date.parse(today);
    const bad = [];
    const bars = days.map((down, index) => {
      const day = new Date(end - (days.length - 1 - index) * 864e5).toISOString().slice(0, 10);
      const known = typeof down === "number";
      const what = !known ? (down ? t("Being worked on") : t("No data")) : down ? t("Down for {time}", { time: this._downFor(down) }) : t("No outage");
      const title = t("{date}: {what}", { date: this._shortDay(day), what });
      const red = known && outages.includes(day);
      if (red) bad.push(title);
      return `<i class="${known ? (red ? "b" : "") : "n"}" title="${esc(title)}"></i>`;
    });
    return `<span class="days" role="img" aria-label="${esc(bad.join(", ") || (days.some((down) => typeof down === "number") ? t("No outage") : t("No data")))}">${bars.join("")}</span>`;
  }

  /** "26 Dec", for a date without a time. */
  _shortDay(iso) {
    return this._monthDay(iso.slice(5));
  }
}

/* The lengths a tile offers. "rule": until the rule of the device next changes. The others are minutes, as off_duty.wake takes them. */
const LENGTHS = ["rule", "30"];
const LENGTHS_OFFERED = ["rule", "15", "30", "60", "120", "240", "480"];
const MOST_LENGTHS = 4;
// The longest time between the two presses of a double one.
const TWICE_MS = 700;

// As a row of buttons of Home Assistant (ha-control-button), with the sizes the tile gives its features.
const WAKE_STYLE = `
:host { display: block; height: var(--feature-height, 42px); container-type: inline-size; }
:host([hidden]) { display: none; }
div { display: flex; align-items: center; gap: var(--feature-button-spacing, 12px); height: 100%; color: var(--primary-text-color); font-size: 14px; line-height: 16px; --mdc-icon-size: 20px; }
button { position: relative; flex: 1 1 0; min-width: 0; height: 100%; margin: 0; padding: 0 4px; overflow: hidden; border: 0; border-radius: var(--feature-border-radius, 12px); background: none; color: inherit; font: inherit; font-weight: 500; overflow-wrap: anywhere; cursor: pointer; -webkit-tap-highlight-color: transparent; }
button::before { content: ""; position: absolute; inset: 0; background: var(--disabled-color); opacity: .2; pointer-events: none; }
@media (hover: hover) { button:hover::before { opacity: .3; } }
button:active::before { opacity: .4; }
button:focus-visible { outline: none; box-shadow: inset 0 0 0 2px var(--feature-color, var(--primary-color)); }
button[aria-disabled=true] { color: var(--disabled-text-color); cursor: default; }
p { display: -webkit-box; flex: 1; min-width: 0; margin: 0; overflow: hidden; color: var(--secondary-text-color); font-size: 12px; overflow-wrap: anywhere; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
p:focus { outline: none; }
.back { display: flex; flex: none; gap: 8px; align-items: center; justify-content: center; min-width: 42px; max-width: 50%; padding: 0 12px; }
@container (max-width: 239px) { div { gap: 8px; font-size: 12px; line-height: 14px; } p { line-height: 13px; -webkit-line-clamp: 3; } .back { padding: 0; } .back span { display: none; } }
`;

/**
 * A feature of a tile card, and of every other card with features: buttons to wake the device of its entity.
 *
 * The integration of a device that is off duty is unloaded, so the entity of the tile is unavailable then. The tile draws
 * its features all the same, and this one goes by the sensor of Off Duty. It is as high in every state, so nothing on
 * the dashboard moves: buttons while the device is off duty, and one line about it at any other time.
 */
class WakeFeature extends OffDutyCard {
  constructor() {
    super();
    this.shadowRoot.innerHTML = `<style>${WAKE_STYLE}</style><div role="group"></div>`;
    this._box = this.shadowRoot.querySelector("div");
  }

  static getStubConfig() {
    return { type: "custom:off-duty-wake", lengths: LENGTHS };
  }

  static getConfigForm() {
    const options = LENGTHS_OFFERED.map((value) => ({ value, label: lengthName(value) || t("Until its rule next changes") }));
    return {
      schema: [{ name: "lengths", selector: { select: { multiple: true, custom_value: true, reorder: true, mode: "dropdown", options } } }],
      computeLabel: (schema) => (LABELS[schema.name] ? t(LABELS[schema.name]) : undefined),
    };
  }

  setConfig(config) {
    const { lengths = [] } = config || {};
    // Numbers in YAML, texts from the form.
    const wanted = Array.isArray(lengths) ? [...new Set(lengths.map(String))] : [""];
    if (wanted.some((one) => one !== "rule" && !(/^\d{1,4}$/.test(one) && one >= 1 && one <= 1440))) throw new Error('"lengths" must be a list of minutes (1 to 1440) and "rule"');
    if (wanted.length > MOST_LENGTHS) throw new Error(`"lengths" can have ${MOST_LENGTHS} at most`);
    this._config = { ...config, lengths: wanted.length ? wanted : LENGTHS };
    this._draw(true);
  }

  /** Home Assistant sets this after `hass`. */
  set context(context) {
    if (this._entity === context?.entity_id) return;
    this._entity = context?.entity_id;
    this._draw(true);
  }

  /** What it is drawn from: the sensor, and whatever else says if there is a way back. */
  _read() {
    const hass = this._hass;
    const sensor = sensorFor(hass, askedFor(hass, this._entity));
    const found = { sensor: sensor && isOffDutySensor(hass, sensor) ? sensor : sensor && null };
    if (!found.sensor?.attributes.woken) return found;
    for (const id of everyOne(hass)) {
      const state = id.startsWith("switch.") && hass.states[id];
      if (!state) continue;
      if ("chosen" in state.attributes) found.holiday = state;
      else if ("until_seen" in state.attributes && state.attributes.device_id === found.sensor.attributes.device_id) found.byHand = state;
    }
    return found;
  }

  _draw(always = false) {
    if (!this._hass || !this._entity || language === undefined) return;
    const found = this._read();
    const seen = [found.sensor, found.holiday, found.byHand];
    if (!always && seen.every((state, index) => state === this._seen[index])) return;
    // Off Duty is reloading: what is there stays for a moment.
    if (found.sensor === undefined && !this._over) {
      this._later ??= setTimeout(() => {
        this._later = undefined;
        this._over = true;
        this._draw(true);
      }, RELOAD_MS);
      return;
    }
    clearTimeout(this._later);
    this._later = undefined;
    this._over = found.sensor === undefined;
    this._seen = seen;
    // Nobody watches it, or it must stay on: there is nothing to wake.
    this.hidden = found.sensor === null;
    this._show(this.hidden ? "" : this._over ? this._line(t("Off Duty is not loaded")) : this._parts(found));
  }

  _parts({ sensor, holiday, byHand }) {
    const about = sensor.attributes;
    const name = this._deviceName({ id: about.device_id, entity: sensor.entity_id });
    this._box.setAttribute("aria-label", name);
    if (sensor.state === "on") {
      const { lengths } = this._config;
      return lengths.map((length, index) => {
        const long = lengthName(length);
        // One of the buttons has to say what they do.
        const text = !long ? t("Wake") : index || lengths.includes("rule") ? long : `${t("Wake")} · ${long}`;
        return this._button(`wake ${length}`, text, `${t("Wake")}: ${name}. ${long || t("Until its rule next changes")}`);
      }).join("");
    }
    if (about.not_back) return this._line(t("Did not come back"));
    const line = this._line(about.unloaded ? this._wakingText(about) : !about.woken ? t("On duty") : about.woken_until ? t("Woken by hand until {time}", { time: this._when(about.woken_until) }) : t("Woken by hand"));
    return about.woken && this._mayEnd(about, holiday, byHand) ? line + this._button("back", t("Off duty"), `${t("Off duty")}: ${name}. ${t("The rule decides again")}`) : line;
  }

  /**
   * Whether the wake can be ended from here, with off_duty.clear. Not by somebody Home Assistant would refuse. And not a
   * wake for a while that only pauses a holiday or what was set by hand: the action would end that as well.
   */
  _mayEnd(about, holiday, byHand) {
    if (holiday?.attributes.admins_only && !this._hass.user?.is_admin) return false;
    if (!about.woken_until) return true;
    return byHand?.state === "off" && Boolean(holiday) && !GONE.has(holiday.state) && !holiday.attributes.devices?.includes(about.device_id);
  }

  _line(text) {
    return `<p tabindex="-1" title="${esc(text)}">${esc(text)}</p>`;
  }

  /** Not `disabled` while its action runs: the focus would be gone. */
  _button(key, text, label) {
    const back = key === "back";
    return `<button type="button" data-key="${esc(key)}" aria-label="${esc(label)}" title="${esc(label)}"${back ? ' class="back"' : ""}${this._running ? ' aria-disabled="true"' : ""}>${back ? `<ha-icon aria-hidden="true" icon="mdi:sleep"></ha-icon><span>${esc(text)}</span>` : esc(text)}</button>`;
  }

  /** Put it on the page, and the focus back where it was, or on what came in its place. */
  _show(html) {
    if (html === this._shown) return;
    const focused = this.shadowRoot.activeElement?.dataset.key;
    this._shown = html;
    this._box.innerHTML = html;
    if (focused === undefined) return;
    const parts = [...this._box.children];
    (parts.find((el) => el.dataset.key === focused) || parts[0])?.focus();
  }

  _clicked(ev) {
    const key = ev.target.closest("button")?.dataset.key;
    const about = this._seen[0]?.attributes;
    if (!key || !about) return;
    const device = { device_id: [about.device_id] };
    const [, length] = key.split(" ");
    if (key === "back") this._run(() => this._hass.callService("off_duty", "clear", device));
    else this._run(() => this._hass.callService("off_duty", "wake", length === "rule" ? device : { ...device, minutes: Number(length) }));
  }

  /** One action at a time. What it did is shown when the sensor says so, never before. */
  async _run(action) {
    if (this._running) return;
    this._running = true;
    this._draw(true);
    this.dispatchEvent(new CustomEvent("haptic", { bubbles: true, composed: true, detail: "light" }));
    try {
      await action();
    } catch {
      // Home Assistant has told why at the bottom of the page, in the user's language, as for its own features.
    }
    // The button to end a wake comes where one of the others was: the second half of a double press must not land on it.
    await new Promise((done) => setTimeout(done, TWICE_MS));
    this._running = false;
    this._draw(true);
  }
}

/** "30 min" or "2 h", and nothing for the one that goes by the rule. As in the panel, 90 min is still in minutes. */
const lengthName = (length) => (length === "rule" ? "" : length >= 120 && length % 60 === 0 ? `${formatNumber(length / 60)} ${t("h")}` : `${formatNumber(Number(length))} ${t("min")}`);

/* How far back the bars of a timeline go. */
const SPANS = { week: N("The last 7 days"), month: N("The last 30 days"), year: N("The last 12 months") };
// Half an hour is a pixel or two of a week. So a dashboard that stays open asks seldom,
// and sooner when a device went off duty, came back or got another rule: then after a minute at the earliest.
const OLD_MS = 30 * 60000;
const CHANGED_MS = 60000;
const LOOK_MS = 20000;
// Below this width a year has room for the name of every second month. As in the panel.
const NARROW = 640;

// What draws the bars, once it is loaded: the same file as the panel's.
let drawing = null;
let drawingLoad = null;
let drawingTries = 0;

/** Load what draws the bars, once for all cards. With the version of this script, so that an update brings a new one. */
const loadDrawing = () => {
  const from = new URL(import.meta.url);
  // A browser keeps a file that failed as failed.
  const again = drawingTries ? `${from.search ? "&" : "?"}again=${drawingTries}` : "";
  drawingLoad ??= import(new URL(`off-duty-bars.js${from.search}${again}`, from)).then(
    (found) => (drawing = found),
    () => {
      drawingLoad = null;
      drawingTries++;
      // As a lost connection, which it is.
      throw new Error();
    },
  );
  return drawingLoad;
};

/*
 * The answers of Home Assistant, one for each span and for all cards on the page together: two cards with other
 * devices ask once. `at` is when it was asked, `of` what the sensors said then, `wait` how long the answer is good
 * for when nothing changes.
 */
const asked = Object.fromEntries(Object.keys(SPANS).map((span) => [span, { at: 0, of: "", wait: 0, answer: null, error: "", refused: false, busy: false }]));
// The timeline cards somebody can see now. Only they ask.
const inView = new Set();
let looking;

const askFor = async (span, hass, of) => {
  const one = asked[span];
  // Without the sign: the clock of a tablet may be set back.
  const passed = Math.abs(Date.now() - one.at);
  const changed = one.answer && one.of !== of;
  if (one.busy || passed < (changed ? Math.min(CHANGED_MS, one.wait) : one.wait)) return;
  one.busy = true;
  one.at = Date.now();
  const was = [one.answer, one.error, one.refused];
  try {
    const command = span === "week" ? { type: "off_duty/timeline" } : { type: "off_duty/timeline/long", span };
    [one.answer] = await Promise.all([hass.callWS(command), loadDrawing()]);
    one.error = "";
    one.refused = false;
    one.of = of;
    one.wait = OLD_MS;
  } catch (err) {
    one.wait = CHANGED_MS;
    if (err?.code === "unauthorized") {
      // Asked again now and then: an administrator can let this user look at any time.
      Object.assign(one, { refused: true, answer: null, error: "", wait: OLD_MS });
    } else if (err?.code === "not_loaded") {
      // Off Duty is reloading. What is shown stays.
      one.wait = RELOAD_MS;
    } else one.error = err?.code === "history_failed" ? N("The history could not be read. The Home Assistant log says why.") : err?.message || N("Lost the connection to Home Assistant. Try again when it is back.");
  }
  one.busy = false;
  if (was[0] === one.answer && was[1] === one.error && was[2] === one.refused) return;
  for (const card of cards) if (card instanceof TimelineCard && card._span === span) card._again();
};

const lookAgain = () => {
  for (const card of inView) card._ask();
};

/** The bars of the panel's timeline for all watched devices, or for some of them. */
class TimelineCard extends OffDutyCard {
  static getStubConfig() {
    return { span: "week", show_legend: true };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "devices", selector: { entity: { multiple: true, filter: { integration: "off_duty", domain: "binary_sensor" } } } },
        { name: "areas", selector: { area: { multiple: true } } },
        { name: "span", selector: { select: { mode: "dropdown", options: Object.entries(SPANS).map(([value, label]) => ({ value, label: t(label) })) } } },
        { name: "show_legend", selector: { boolean: {} } },
      ],
      computeLabel: (schema) => t(LABELS[schema.name] ?? schema.name),
    };
  }

  setConfig(config) {
    if (config?.span !== undefined && !Object.hasOwn(SPANS, config.span)) throw new Error('"span" must be week, month or year');
    super.setConfig(config);
  }

  get _span() {
    return this._config.span || "week";
  }

  connectedCallback() {
    super.connectedCallback();
    // A little before it is scrolled into view. A card in a tab or behind a condition is not in view.
    this._watcher ??= new IntersectionObserver((seen) => this._isInView(seen.at(-1).isIntersecting), { rootMargin: "200px" });
    this._watcher.observe(this);
    this._sizer ??= new ResizeObserver(() => {
      if (this._span === "year" && this._found && this._narrow !== this._isNarrow()) this._again();
    });
    this._sizer.observe(this);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._watcher.disconnect();
    this._sizer.disconnect();
    this._isInView(false);
  }

  _isInView(yes) {
    if (yes) inView.add(this);
    else inView.delete(this);
    // One clock for all cards, and none when nobody sees one.
    if (inView.size && !looking) {
      looking = setInterval(lookAgain, LOOK_MS);
      document.addEventListener("visibilitychange", lookAgain);
    } else if (!inView.size && looking) {
      looking = clearInterval(looking);
      document.removeEventListener("visibilitychange", lookAgain);
    }
    if (yes) this._ask();
  }

  /** Ask for the bars when they are not there or are old. */
  _ask() {
    if (!inView.has(this) || document.visibilityState === "hidden" || !this._found?.devices.length) return;
    askFor(this._span, this._hass, this._found.of);
  }

  /** Draw it with what was found last: the bars came, or there is another width. */
  _again() {
    if (this._found) this._render(this._found);
  }

  /** A bar with some text, twice for a span whose bars are higher. */
  getCardSize() {
    return 1 + Math.ceil(this._rows * (this._span === "week" ? 0.8 : 1.3));
  }

  getGridOptions() {
    return { columns: 12, min_columns: 9, min_rows: 1 };
  }

  _shownFrom(ids) {
    return ids.filter((id) => id.startsWith("binary_sensor."));
  }

  _read(ids) {
    const found = { devices: [], of: "", any: false, gone: false };
    const devices = new Map();
    const of = [];
    for (const id of this._shownFrom(ids)) {
      const state = this._hass.states[id];
      if (!state) continue;
      found.any = true;
      const about = state.attributes || {};
      // Without attributes nobody knows whose sensor it is: Off Duty is reloading, or it is not running.
      if (GONE.has(state.state)) found.gone = true;
      if (!about.device_id) continue;
      of.push(`${id} ${state.last_changed}`);
      const device = devices.get(about.device_id) || { id: about.device_id, entity: id, must: false, wanted: false };
      // A device that must stay on has two: one for its alert, and one for when somebody works on it. Either can be chosen.
      if (about.rule === "must_stay_on") Object.assign(device, { entity: id, must: true });
      device.wanted ||= this._wanted(id, about.device_id);
      devices.set(device.id, device);
    }
    found.devices = [...devices.values()].filter((device) => device.wanted);
    // The same for every card, whatever devices it is for: they share the answer.
    found.of = of.sort().join();
    return found;
  }

  _isNarrow() {
    return this.clientWidth < NARROW;
  }

  _render(found) {
    this._found = found;
    this._narrow = this._isNarrow();
    const { answer, error, refused } = asked[this._span];
    this._nameAll(found.devices);
    // The ones that must stay on come last: their bars say something else. As in the panel.
    const devices = [false, true].flatMap((must) => this._sort(found.devices.filter((device) => device.must === must)));
    const line = (text) => `<p class="none">${esc(text)}</p>`;
    let html = "";
    let sub = "";
    let shown = [];
    if (!found.any || (found.gone && !devices.length)) html = line(t("Off Duty is not loaded"));
    else if (refused) html = line(`${t("You cannot see the timeline.")} ${t("An administrator can let you look: in Off Duty, under Settings, at Who sees the panel.")}`);
    else if (!devices.length) html = line(this._config.devices?.length || this._config.areas?.length ? t("No device matches.") : t("No devices yet"));
    else {
      shown = answer && drawing ? drawing.withBars(answer, devices) : [];
      const drawn = shown.length && (this._span === "week" ? drawing.weekBars(answer, shown, this._say()) : drawing.longBars(answer, shown, this._say(), this._span === "year", this._narrow));
      if (error) html = `<p class="error" role="alert">${esc(t(error))} <button class="btn" type="button" data-key="again" data-again>${esc(t("Try again"))}</button></p>`;
      if (drawn) {
        html += `<div class="bars${this._config.show_legend === false ? " plain" : ""}">${drawn.lanes}</div>`;
        sub = `<span class="count">${esc(drawn.sub)}</span>`;
      } else if (!error) html = line(answer ? t("No history") : t("Loading…"));
    }
    this._rows = shown.length || 1;
    this._paint(this._head("mdi:chart-gantt", this._config.title ?? t(SPANS[this._span]), sub) + html);
    this._ask();
  }

  /** With the style of the bars, which comes with what draws them, before the card's own. */
  _paint(html) {
    super._paint(html);
    if (!drawing) return;
    const style = document.createElement("style");
    style.textContent = drawing.STYLE;
    this.shadowRoot.prepend(style);
  }

  /** How the card says what is with the bars. Without a rule in words: no state has it. */
  _say() {
    return {
      t, tn, esc, lower, language,
      zone: this._hass.config?.time_zone,
      duration: (minutes) => this._downFor(minutes * 60),
      dayAt: (at, time) => this._dayAt(at, time),
      name: (device) => device.shown,
      must: (device) => device.must,
      press: (device) => `data-key="open ${esc(device.entity)}" data-info="${esc(device.entity)}"`,
    };
  }

  /** A moment as "Mon 28 Dec, 19:00" where Home Assistant is, or only the day. As in the panel. */
  _dayAt(at, time = true) {
    const hourCycle = { 12: "h12", 24: "h23" }[this._hass.locale?.time_format];
    const clock = time ? { hour: "2-digit", minute: "2-digit", hourCycle } : {};
    return new Intl.DateTimeFormat(language, { weekday: "short", day: "numeric", month: "short", ...clock, timeZone: this._hass.config?.time_zone }).format(new Date(at));
  }

  _clicked(ev) {
    if (!ev.target.closest("[data-again]")) return super._clicked(ev);
    asked[this._span].wait = 0;
    this._ask();
  }
}

/* What the wrapper does with its card while the device is off duty. */
const WHEN_OFF = { dim: N("Dim the card and say why"), hide: N("Hide the card"), show: N("Only say why") };

// What Home Assistant's own cards are made with, once a wrapper has asked for it.
let helpers = null;
let helpersLoad = null;

// The card itself is in the slot. The text has the background of a card: a dashboard can have a picture behind it.
const WRAP_STYLE = `
:host { display: flex; position: relative; flex-direction: column; height: 100%; }
:host([hidden]) { display: none; }
::slotted(*) { flex: 1 1 auto; min-width: 0; min-height: 0; }
:host([dimmed]) ::slotted(*) { opacity: .5; }
/* In a sections view with the rows of the card: as high as it was, with the text under it. */
:host([grown]) ::slotted(*) { flex: none; height: var(--off-duty-height); }
p { flex: none; margin: 4px 0 0; padding: 4px 12px; border-radius: var(--ha-card-border-radius, 12px); background-color: var(--primary-background-color); background-image: linear-gradient(var(--ha-card-background, var(--card-background-color)), var(--ha-card-background, var(--card-background-color))); color: var(--primary-text-color); font-size: 12px; line-height: 16px; overflow-wrap: anywhere; }
p[hidden] { display: none; }
/* With a number of rows somebody chose there is no room under it. */
:host([over]) p { position: absolute; inset-inline: 0; inset-block-end: 0; margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; pointer-events: none; }
`;

/**
 * Holds any other card, and dims or hides it while its device is off duty.
 *
 * It does for that card what Home Assistant's own hui-card does for this one: it makes it, gives it all it is given
 * itself, makes it again when the card asks for that, and is hidden when the card hides itself. Whenever it is not
 * known that the device is off duty, the card is shown as it is.
 */
class WrapCard extends OffDutyCard {
  constructor() {
    super();
    this._given = {}; // what Home Assistant set on this card, for the one in it
    this.shadowRoot.innerHTML = `<style>${WRAP_STYLE}</style><slot></slot><p hidden></p>`;
  }

  /** A tile for a device that is watched, or else for any entity. */
  static getStubConfig(hass, unused = [], used = []) {
    const watched = Object.values(hass?.states || {}).filter((state) => isOffDutySensor(hass, state)).map((state) => state.attributes.device_id);
    const own = Object.values(hass?.entities || {}).find((entry) => watched.includes(entry.device_id) && !entry.hidden && !entry.entity_category);
    const entity = own?.entity_id || unused[0] || used[0];
    return { when_off: "dim", card: entity ? { type: "tile", entity } : {} };
  }

  /** The editor of its own, with Home Assistant's editor for the card in it. Without that one: the form below. */
  static async getConfigElement() {
    const from = new URL(import.meta.url);
    const { createEditor } = await import(new URL(`off-duty-wrap-editor.js${from.search}`, from));
    return createEditor({ t, form: WrapCard.getConfigForm(), isOffDutySensor });
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "device", selector: { entity: { filter: { integration: "off_duty", domain: "binary_sensor" } } } },
        { name: "when_off", selector: { select: { mode: "dropdown", options: Object.entries(WHEN_OFF).map(([value, label]) => ({ value, label: t(label) })) } } },
        { name: "card", required: true, selector: { object: {} } },
      ],
      // Nothing for the card: Home Assistant has a word for that.
      computeLabel: (schema) => (LABELS[schema.name] ? t(LABELS[schema.name]) : undefined),
      computeHelper: (schema) => (schema.name === "device" ? t("Leave it empty for the device of the card's entity.") : undefined),
    };
  }

  setConfig(config) {
    const { card, device, when_off: when } = config || {};
    if (!card || typeof card !== "object" || Array.isArray(card)) throw new Error("No card configured");
    if (device !== undefined && typeof device !== "string") throw new Error('"device" must be a text');
    if (when !== undefined && !Object.hasOwn(WHEN_OFF, when)) throw new Error('"when_off" must be dim, hide or show');
    const same = this._config.card && JSON.stringify(this._config.card) === JSON.stringify(card);
    this._config = { ...config };
    if (!same) this._make();
    this._draw(true);
  }

  set hass(hass) {
    super.hass = hass;
    this._pass();
  }

  get hass() {
    return this._hass;
  }

  /** A card that has to stay on the page while it is hidden says so to who holds it. */
  get connectedWhileHidden() {
    return this._inner?.connectedWhileHidden === true;
  }

  /* ------------------------------------------------------------------ the card in it */

  _make() {
    const { card } = this._config;
    if (helpers) return this._put(helpers.createCardElement(card));
    helpersLoad ??= window.loadCardHelpers();
    this._making = helpersLoad.then((found) => {
      helpers = found;
      if (card !== this._config.card) return;
      this._put(helpers.createCardElement(card));
      // Its size is known only now.
      this._tell("card-updated");
    });
  }

  _put(inner) {
    this._inner?.remove();
    this._inner = inner;
    const on = (name, done, options) =>
      inner.addEventListener(name, (ev) => {
        ev.stopPropagation();
        if (this._inner === inner) done();
      }, options);
    on("card-visibility-changed", () => this._draw(true));
    on("ll-upgrade", () => {
      this._pass();
      this._tell("card-updated");
    }, { once: true });
    on("ll-rebuild", () => {
      this._make();
      this._tell("card-updated");
    }, { once: true });
    this._pass();
    // It may have failed at what it was given, and then there is another one.
    if (this._inner !== inner) return;
    this.append(inner);
    this._draw(true);
  }

  /** Give the card what this one was given. One that fails at it is replaced with Home Assistant's error card. */
  _pass(names = ["hass", ...Object.keys(this._given)]) {
    const inner = this._inner;
    if (!inner) return;
    try {
      for (const name of names) {
        const value = name === "hass" ? this._hass : this._given[name];
        if (value !== undefined) inner[name] = value;
      }
    } catch (err) {
      console.error(this._config.card.type, err);
      if (inner.localName !== "hui-error-card") this._put(helpers.createCardElement({ type: "error", message: err?.message }));
    }
  }

  _tell(name) {
    this.dispatchEvent(new Event(name, { bubbles: true, composed: true }));
  }

  async getCardSize() {
    await this._making;
    if (this._inner && !this._inner.getCardSize) await customElements.whenDefined(this._inner.localName);
    return (await this._inner?.getCardSize?.()) ?? 1;
  }

  /** The size of the card in it, and what its own settings say about that. */
  _grid() {
    const inner = this._inner;
    let options = inner?.getGridOptions?.();
    if (!options && inner?.getLayoutOptions) {
      // The older way, with 4 columns where there are 12 now.
      options = {};
      for (const [name, value] of Object.entries(inner.getLayoutOptions() || {})) {
        if (value !== undefined) options[name.replace("grid_", "")] = name.endsWith("columns") && typeof value === "number" ? value * 3 : value;
      }
    }
    return { ...options, ...this._config.card?.grid_options };
  }

  getGridOptions() {
    return this._grown ? { ...this._grid(), rows: "auto" } : this._grid();
  }

  /* ------------------------------------------------------------------ whether its device is off duty */

  /** The state of the device's Off Duty sensor. Null when no sensor is about it, undefined when nobody can tell now. */
  _sensor() {
    const { device, card } = this._config;
    // The entity of the card, or of the card in that one. A card for several has no `entity`, and no device by itself.
    let held = card;
    while (!device && held && typeof held.entity !== "string") held = held.card;
    const asked = device || held?.entity;
    const wanted = new Set([asked, !device && this._hass.entities?.[asked]?.device_id].filter(Boolean));
    const state = sensorFor(this._hass, wanted);
    // One that must stay on is never off duty: when it is gone, that has to be seen.
    return state && !isOffDutySensor(this._hass, state) ? undefined : state;
  }

  _draw(always = false) {
    if (!this._hass) return;
    const state = this._sensor();
    if (!always && state === this._was) return;
    this._was = state;
    const { when_off: when = "dim", grid_options: grid, layout_options: older } = this._config;
    const editing = Boolean(this._given.preview || this._given.editMode);
    const off = state?.state === "on" && !state.attributes.not_back;
    // Not while the dashboard is edited: a card nobody sees cannot be changed.
    const hide = Boolean(this._inner?.hidden) || (off && when === "hide" && !editing);
    let text = "";
    if (off && !hide) {
      const { reason, since } = state.attributes;
      const from = since && this._when(since);
      text = [this._reason(reason) || t("Off duty"), from && t("since {when}", { when: from })].filter(Boolean).join(" · ");
    } else if (state === null && editing) text = t("Off Duty does not watch this device.");

    // Room for the text, in a sections view: a card with a number of rows gives them up for the height they have.
    const { rows, min_rows: least = 0 } = this._grid();
    const chosen = grid ? grid.rows : older?.grid_rows;
    const fixed = this._given.layout === "grid" && typeof (chosen ?? rows) === "number";
    const grown = Boolean(text) && fixed && chosen === undefined && !editing;
    if (grown) this.style.setProperty("--off-duty-height", `calc(${Math.max(rows, least)} * (var(--ha-section-grid-row-height, 56px) + var(--ha-section-grid-row-gap, 8px)) - var(--ha-section-grid-row-gap, 8px))`);
    this.toggleAttribute("dimmed", off && !hide && when !== "show");
    this.toggleAttribute("grown", grown);
    this.toggleAttribute("over", Boolean(text) && fixed && !grown);
    const line = this.shadowRoot.querySelector("p");
    line.textContent = text;
    line.hidden = !text;

    const other = grown !== Boolean(this._grown);
    this._grown = grown;
    if (hide !== this.hidden) {
      this.hidden = hide;
      // For the view, which gives a hidden card no room.
      this._tell("card-visibility-changed");
    }
    if (other) this._tell("card-updated");
  }
}

// What Home Assistant sets on a card besides `hass`: the card in the wrapper gets it too.
for (const name of ["preview", "editMode", "layout", "isPanel"]) {
  Object.defineProperty(WrapCard.prototype, name, {
    configurable: true,
    get() {
      return this._given[name];
    },
    set(value) {
      if (this._given[name] === value) return;
      this._given[name] = value;
      this._pass([name]);
      this._draw(true);
    },
  });
}

// Home Assistant loads this file once. Somebody who also added it as a dashboard resource loads it twice.
if (!customElements.get("off-duty-card")) {
  customElements.define("off-duty-card", OffDutyCard);
  customElements.define("off-duty-must-stay-on-card", MustStayOnCard);
  customElements.define("off-duty-timeline-card", TimelineCard);
  customElements.define("off-duty-wrap", WrapCard);
  customElements.define("off-duty-wake", WakeFeature);
  window.customCards = window.customCards || [];
  window.customCards.push(...PICKED);
  window.customCardFeatures = window.customCardFeatures || [];
  window.customCardFeatures.push(FEATURE);
}
