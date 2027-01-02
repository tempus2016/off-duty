/* Off Duty panel: overview, rule editor, log and settings. Plain web component, no build step. */

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/*
 * Texts are written here in English. i18n/<language>.json has the translation of each one, under the
 * English text; a text that is not in it stays English.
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

/** A number the way the user writes them: "1,284" or "1.284". Set together with the language. */
let formatNumber = String;

const fill = (text, values) =>
  String(text ?? "").replace(/\{(\w+)\}/g, (all, key) => (typeof values[key] === "number" ? formatNumber(values[key]) : (values[key] ?? all)));

/** While somebody corrects a text (off-duty-correct.js): is told which text gave what. Nothing the rest of the time. */
let given = null;

/** A text in the user's language, with its {placeholders} filled in. */
const t = (text, values = {}) => {
  const said = fill(texts[text] ?? text, values);
  if (given) given(said, text, "", values);
  return said;
};

/** The same for a text with a number in it. The translation is under the English text for many. */
const tn = (n, one, many, values = {}) => {
  const forms = texts[many];
  const said = fill(forms ? (forms[plurals.select(n)] ?? forms.other) : n === 1 ? one : many, { n, ...values });
  if (given && forms) given(said, many, forms[plurals.select(n)] ? plurals.select(n) : "other", { n, ...values });
  return said;
};

/** Marks a text that t() translates later on. */
const N = (text) => text;

/** For the second half of a sentence. */
const upper = (text) => text.charAt(0).toLocaleUpperCase(plurals.resolvedOptions().locale) + text.slice(1);
const lower = (text) => text.charAt(0).toLocaleLowerCase(plurals.resolvedOptions().locale) + text.slice(1);

/** The translation to use for a language: the same one, or another variant of it. */
const translationFor = (language) => {
  if (/^zh-(hant|tw|hk|mo)/i.test(language)) return undefined;
  const base = (code) => code.split("-")[0];
  const wanted = SAME_AS[base(language)] || language;
  return LANGUAGES.find((code) => code === wanted) || LANGUAGES.find((code) => base(code) === base(wanted));
};

/** What went wrong with a call. A lost connection comes without a message. */
const problem = (err) => err?.message || N("Lost the connection to Home Assistant. Try again when it is back.");

/** The same error with its text in the language of the user, for a text that names something. */
const placed = (err) => (err?.message ? new Error(t(err.message, err.translation_placeholders || {})) : err);

/** The number formats of a user's profile, each as a language that writes numbers like that. */
const NUMBER_FORMATS = { comma_decimal: "en-US", decimal_comma: "de", space_comma: "fr", quote_decimal: "de-CH", system: undefined };

/**
 * Characters that are not seen but change how a text reads: the ones that turn the direction of writing
 * around, the ones without a width, and control characters. A tab and the end of a line are seen.
 */
const HIDDEN = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb\u{e0000}-\u{e007f}]/gu;

/**
 * A text of a file that is imported, with those characters written out as what they are ("\u202e"). So that
 * a template cannot read differently from what Home Assistant would run.
 */
const visible = (text) =>
  String(text ?? "").replace(HIDDEN, (c) => {
    const code = c.codePointAt(0).toString(16);
    return code.length > 4 ? `\\u{${code}}` : `\\u${code.padStart(4, "0")}`;
  });

/** The settings a file of rules can change, as the Settings tab names them, and what their numbers count. */
const SETTING_NAMES = {
  boot_delay: [N("Boot delay")],
  stagger: [N("Time between two starts")],
  not_back_minutes: [N("Alert if it is still unavailable after")],
  show_reason: [N("Show the reason in the integration's name")],
  missing_minutes: [N("Must-stay-on devices"), N("Alert after")],
  group_alerts: [N("One alert for one cause")],
  alert_buttons: [N("Buttons on phone alerts")],
  power_report: [N("Report after a power cut")],
  holiday_report: [N("Report after a holiday")],
  battery_forecast: [N("Tell me when a battery runs out soon")],
  season_check: [N("Look ahead before a device comes back")],
  notify_repeat: [N("Where alerts go"), N("Repeat every")],
  escalate_minutes: [N("When nobody reacts"), N("Send it on after")],
  do_not_disturb: [N("Do not disturb")],
  do_not_disturb_from: [N("Do not disturb"), N("From")],
  do_not_disturb_to: [N("Do not disturb"), N("To")],
  summary: [N("Weekly summary")],
  summary_day: [N("Weekly summary"), N("Day of the week")],
  summary_time: [N("Weekly summary"), N("Time of day")],
  suggestions: [N("Suggest devices")],
  holiday_away: [N("Holiday mode"), N("Start by itself"), N("When everybody has been away for")],
  holiday_hours: [N("Holiday mode"), N("When everybody has been away for")],
  holiday_end_home: [N("Holiday mode"), N("End when the first person is home")],
};
const SETTING_UNITS = { boot_delay: N("s"), stagger: N("s"), not_back_minutes: N("min"), missing_minutes: N("min"), notify_repeat: N("h"), escalate_minutes: N("min"), holiday_hours: N("h"), season_check: N("days") };

/**
 * A rule of a file that is imported, as text to read before it is saved: every key it has, one on a line.
 * A template is shown as it was written, line by line.
 */
const ruleText = (item, what) => {
  const lines = (value, indent) =>
    // What kind of rule it is comes first, whatever order the keys came in.
    Object.entries(value).sort(([a], [b]) => (b === "rule") - (a === "rule")).flatMap(([key, v]) => {
      if (typeof v === "string" && v.includes("\n")) return [`${indent}${key}: |`, ...v.split("\n").map((line) => `${indent}  ${line}`)];
      if (Array.isArray(v) && v.some((x) => x && typeof x === "object")) return [`${indent}${key}:`, ...v.flatMap((x) => lines(x, `${indent}    `).map((line, i) => (i ? line : `${indent}  - ${line.trimStart()}`)))];
      if (Array.isArray(v)) return [`${indent}${key}: [${v.join(", ")}]`];
      if (v && typeof v === "object") return [`${indent}${key}:`, ...lines(v, `${indent}  `)];
      return [`${indent}${key}: ${v}`];
    });
  return visible([`- ${what}: ${item.name}`, ...lines(item.rule, "  ")].join("\n"));
};

/** A mistake in a form, and the field to put right. */
const mistake = (message, field) => Object.assign(new Error(message), { field });

const byName = (a, b) => a.name.localeCompare(b.name);
/** One field of a CSV file. A text that a spreadsheet would read as a formula gets a ' in front: device names are typed by people. */
const csvField = (value) => {
  const text = String(value ?? "");
  return `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replace(/"/g, '""')}"`;
};
/** A CSV file as Excel and LibreOffice open it without questions: a mark that says UTF-8, and CR LF after each line. */
const csvFile = (rows) => `\ufeff${rows.map((row) => row.map(csvField).join(",")).join("\r\n")}\r\n`;
/** A moment on the clock of a time zone (the browser's without one): "2026-06-01T14:10:03+01:00" for programs, "2026-06-01 14:10:03" for spreadsheets. */
const stamp = (iso, timeZone) => {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return { iso: String(iso ?? ""), local: "" };
  const clock = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
  const p = Object.fromEntries(clock.formatToParts(at).map((part) => [part.type, part.value]));
  const local = `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}:${p.second}`;
  const ahead = Math.round((Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(at.getTime() / 1000) * 1000) / 60000);
  const two = (n) => String(n).padStart(2, "0");
  return { iso: `${local.replace(" ", "T")}${ahead < 0 ? "-" : "+"}${two(Math.floor(Math.abs(ahead) / 60))}:${two(Math.abs(ahead) % 60)}`, local };
};
// Letters that are no letter with an accent to a computer, but are to somebody who types without them.
const UNMARKED = { ł: "l", ø: "o", đ: "d", ð: "d", þ: "th", ß: "ss", æ: "ae", œ: "oe", ı: "i" };
/** A text as the search compares it: no capitals, no accents, and wide or narrow letters as plain ones. Other scripts keep their marks. */
const plain = (text) => String(text).toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[łøđðþßæœı]/g, (letter) => UNMARKED[letter]);
// The lists of the overview, in the order of the page: what the search can show only one of.
const LISTS = { wrong: N("Needs attention"), off: N("Off duty"), waking: N("Waking up"), trial: N("On trial"), on: N("On duty"), must: N("Must stay on") };

// How long the bar that offers to undo a delete stays. The server keeps the deleted rule a little longer (undo.py).
const UNDO_MS = 10000;
// While the pointer or the keyboard focus is on the bar it stays, but not longer than the server keeps the rule.
const UNDO_HELD_MS = 25000;
// More deletes than this in those seconds: the oldest bar goes, so that the bars do not cover the page.
const UNDO_BARS = 3;
// Several devices at once: which of the chosen ones each change is for. One that has its rule from a label or a
// room has no rule of its own to change or delete, and one that must stay on has no boot delay and is never off duty.
const isMust = (device) => device.rule.rule === "must_stay_on";
const SEVERAL = { boot: (d) => !d.from && !isMust(d), set: (d) => !isMust(d) && !d.off_duty, remove: (d) => !d.from };

// Suggestions shown before "Show all".
const FEW = 5;
// Of those, the new devices it asks about: only in the places the other suggestions leave.
const FEW_NEW = 3;
// What is worth a look before a holiday, the most serious first. As ORDER in leaving.py.
const LEAVING = ["paused", "nowhere", "missing", "switched_off", "value_wrong", "stuck", "work", "battery_low", "quiet", "signal_weak", "battery_empty", "plug_on"];
// The lines of the log the page of a device begins with.
const PAGE_LINES = 10;
// NFC tags of one device. See tags.py.
const MAX_TAGS = 5;
const TAG_DOES = { switch: N("Switch between on duty and off duty"), wake: N("Wake it"), off: N("Set it off duty") };
// How sure a suggestion is, surest first. The panel works it out from the matcher's numbers (_sure).
const SURE = [N("Very sure"), N("Sure"), N("Fairly sure")];
// The first time guide: its steps, and how many suggestions it shows.
const GUIDE_STEPS = 3;
const GUIDE_FEW = 3;

// Why a device without a rule looks like one that must stay on, strongest first. The backend finds it (suggestions.py).
const WATCH = {
  smoke: N("smoke sensor"),
  carbon_monoxide: N("carbon monoxide sensor"),
  gas: N("gas sensor"),
  moisture: N("leak sensor"),
  freezer: N("its name says freezer"),
  fridge: N("its name says fridge"),
  network: N("other devices connect through it"),
};

// What draws the bars of the timeline (off-duty-bars.js), once it is loaded.
let drawing = null;
let drawingLoad = null;
let drawingTries = 0;
/** How often the file for labels did not load. */
let labelTries = 0;
let correctTries = 0;

/* How far back the bars of the timeline go. The first one comes from the recorder (timeline.py), the others from what Off Duty counts itself (daily.py). */
const REACHES = { week: N("The last 7 days"), month: N("The last 30 days"), year: N("The last 12 months") };
const TABS = { overview: N("Overview"), timeline: N("Timeline"), log: N("Log"), settings: N("Settings") };
// What somebody who may only look can press: nothing here changes anything ("ask" asks an administrator). Every other control is taken off
// the page for them, and the server refuses what it would have sent anyway.
const LOOKS = new Set(["menu", "tab", "retry", "timeline-retry", "reach", "find-state", "find-clear", "filter", "log-csv", "cause-show", "all-energy", "layout-mode", "layout-move", "layout-reset", "pin-menu", "pin", "unpin", "pin-move", "close", "device", "log-all", "log-retry", "what-if", "what-if-second", "months-text", "yaml-copy", "ask"]);

/**
 * The sections of the overview somebody can move, by the number of columns there is room for. Needs attention
 * is not one of them: it is always at the top. A new section goes in all three, and in SECTIONS.
 */
const PLACES = {
  3: [["pinned", "off", "modes", "waking", "trial", "coming"], ["must", "suggestions", "houses"], ["on", "groups", "energy"]],
  2: [["pinned", "off", "modes", "waking", "trial", "coming", "suggestions"], ["must", "on", "houses", "groups", "energy"]],
  1: [["pinned", "off", "modes", "must", "on", "waking", "trial", "coming", "suggestions", "houses", "groups", "energy"]],
};
const SECTIONS = { pinned: N("Pinned"), off: N("Off duty"), modes: N("Modes"), waking: N("Waking up"), trial: N("On trial"), coming: N("Coming up"), must: N("Must stay on"), suggestions: N("Suggestions"), on: N("On duty"), groups: N("Rules for labels and rooms"), energy: N("Saved this month"), houses: N("Other houses") };
/** What a line of Coming up says of its devices. The kinds are of coming.py. */
const COMING = { off: N("Off duty"), on: N("Back on duty"), planned: N("Planned off duty: {time}"), decides: N("The rule decides again"), trial: N("Trial ends"), watched: N("Watched again"), holiday: N("Holiday mode ends"), loan: N("Due back") };
/** Where Home Assistant keeps the layout: with the user, so it is the same in every browser. */
const LAYOUT_KEY = "off_duty_overview";
/** The most modes there can be, and how long a name can be: as in modes.py. */
const MAX_MODES = 8;
const MAX_MODE_NAME = 40;
/** The pictures a mode can have, with a word for who does not see them. One from a file or from Home Assistant can be another. */
const MODE_ICONS = {
  "mdi:tune-variant": N("Sliders"),
  "mdi:account-multiple": N("People"),
  "mdi:weather-night": N("Moon"),
  "mdi:white-balance-sunny": N("Sun"),
  "mdi:snowflake": N("Snowflake"),
  "mdi:hammer-wrench": N("Tools"),
  "mdi:broom": N("Broom"),
  "mdi:party-popper": N("Party"),
  "mdi:movie-open": N("Film"),
  "mdi:baby-carriage": N("Pram"),
  "mdi:briefcase": N("Briefcase"),
  "mdi:home-export-outline": N("Leaving home"),
};
/** The most other houses, and how long the name of one can be: as in houses.py. */
const MAX_HOUSES = 3;
const MAX_HOUSE_NAME = 40;
/** The most devices one user can pin. With more it is the whole list again. */
const MAX_PINS = 12;

/** What is kept there, whatever somebody else wrote. What a newer Off Duty keeps beside it is left in. */
function layoutOf(value) {
  const { columns, folds, wrong_seen: seen, pins, ...rest } = value && typeof value === "object" && !Array.isArray(value) ? JSON.parse(JSON.stringify(value)) : {};
  const entries = (part) => (part && typeof part === "object" ? Object.entries(part) : []);
  return {
    ...rest,
    columns: Object.fromEntries(entries(columns).filter(([n, list]) => PLACES[n] && Array.isArray(list))),
    folds: Object.fromEntries(entries(folds).filter(([, open]) => typeof open === "boolean")),
    wrong_seen: Array.isArray(seen) ? seen : [],
    pins: Array.isArray(pins) ? [...new Set(pins.filter((id) => typeof id === "string"))].slice(0, MAX_PINS) : [],
  };
}

/** Saved columns made whole: every section once. One it does not know is dropped, a new one goes to the end of its own column, or to the top when that is its place. */
function wholeColumns(saved, base) {
  if (!Array.isArray(saved) || saved.length !== base.length) return base.map((column) => [...column]);
  const seen = new Set();
  const columns = saved.map((column) => (Array.isArray(column) ? column : []).filter((id) => typeof id === "string" && Object.hasOwn(SECTIONS, id) && !seen.has(id) && seen.add(id)));
  base.forEach((column, i) => {
    if (!seen.has(column[0])) columns[i].unshift(column[0]);
    columns[i].push(...column.slice(1).filter((id) => !seen.has(id)));
  });
  return columns;
}

/** The columns for this width. Until they are moved there, a narrower page follows the wide one, row by row. */
function columnsFor(saved, n) {
  if (saved[n] || !saved[3] || n === 3) return wholeColumns(saved[n], PLACES[n]);
  const wide = wholeColumns(saved[3], PLACES[3]);
  const rows = Array.from({ length: Math.max(...wide.map((column) => column.length)) }, (_, i) => wide.map((column) => column[i])).flat().filter(Boolean);
  return Array.from({ length: n }, (_, at) => rows.filter((_, i) => i % n === at));
}

// What a rule can look at. Every condition of a rule offers the same.
const isSwitch = (s) => /^(switch|light|input_boolean)\./.test(s.entity_id);
/** Whether an entity gives a number. One that is unavailable still has its unit. */
const isNumber = (s) => /^(input_number|number)\./.test(s.entity_id) || (s.entity_id.startsWith("sensor.") && Boolean(s.attributes.unit_of_measurement || s.attributes.state_class || toNumber(s.state) !== null));
// "EUR/kWh", "p/kWh", "SEK/MWh": an amount of money for an amount of energy. A new currency or its hundredth is one too, so
// what is left out is what is measured for a kWh and is no money: CO₂, water, the distance a car drives.
const PRICE_UNIT = /^(?!.*co[2₂])(?!([kmµ]?g|t|lbs?|oz|[kmc]?m|mi|[mc]?l|gal|[kmc]?m[³3]|%|s|min|h|d|[kmgt]?wh?|[kmg]?j|btu)\s*\/)[^/]+\/\s*[km]?wh$/i;
/** Whether an entity gives the price of electricity. */
const isPrice = (s) => isNumber(s) && PRICE_UNIT.test(String(s.attributes.unit_of_measurement ?? "").trim());
/** A state as a number, or null. As to_float in rules.py. */
const toNumber = (state) => (String(state ?? "").trim() !== "" && Number.isFinite(Number(state)) ? Number(state) : null);
/** A number behind which its unit comes, as with_unit in rules.py. */
const withUnit = (text, unit) => (!unit ? text : unit === "%" || unit === "°" ? `${text}${unit}` : `${text} ${unit}`);
const CONDITIONS = {
  plug_off: N("Its plug is off"),
  plug_power: N("Its plug draws less than"),
  times: N("Between two times of day"),
  dates: N("Between two dates, every year"),
  sun_down: N("While the sun is down"),
  entity: N("When another entity is in a certain state"),
  number: N("When a number is above or below"),
  idle: N("When an entity was not used for a while"),
  room: N("While a room is empty"),
  follows: N("When another device is off duty"),
  gone: N("While its access point is down"),
  away: N("While somebody is away"),
  calendar: N("During events of a calendar"),
  no_answer: N("It does not answer on the network"),
  template: N("While a template is true"),
};

// A rule with more than two conditions, or with groups, is kept as { rule: "combined", join, conditions }. As in const.py.
const MAX_CONDITIONS = 6;
// Not a kind of its own: the way to a number condition that is over a limit, with only the prices to choose from.
const COSTLY = N("When electricity costs more than a limit");
// Nor is this one: a condition with a name of its own that several rules use. See saved_conditions.py.
const SAVED = N("A saved condition");
// That one entity condition can wait for. As in const.py.
const MAX_STATES = 10;
const MAX_GROUPS = 3;
const MAX_EXCEPTIONS = 3;
// How many times an integration that does not start is set up, the first try included. As in const.py.
const DEFAULT_TRIES = 4;
const MAX_TRIES = 6;
const MIN_CHARGE_DAYS = 7;
const MAX_CHARGE_DAYS = 365;
// What to do when it is time to run a device. As in const.py.
const MAX_EXERCISE_TEXT = 100;
const MAX_AUTOMATIONS = 20;
// A rule from a sentence: its characters, and how many entities are named to the AI at most. As in from_sentence.py.
const MAX_SENTENCE = 300;
const MAX_NAMED = 60;
// The lines for a to-do list: how many, how long, and the days a time off duty has to last. As in const.py and checklist.py.
const MAX_CHECKLIST = 10;
const MAX_CHECKLIST_LINE = 100;
const CHECKLIST_DAYS = 10;
const CHECKLISTS = ["checklist_off", "checklist_back"];
const MAX_WAITS = 3;
const NOT_OF_A_CONDITION = ["join", "second", "conditions", "boot_delay", "boot_answer", "boot_auto", "event_switch", "whole_integration", "mark_only", "wait", "waits", "wait_else", "tries", "trial_until", "trial_days", "automations", "wake_switch", "wake_lan", "run_before", "run_after", "stop_app", "start_early", "start_after", "charge_reminder", "exercise_reminder", "exercise_text", "keep_login", "update_check", "checklist", "checklist_off", "checklist_back", "note", "stored_at"];
// How long a rule is tried out when nobody says, and the longest. As in const.py.
const DEFAULT_TRIAL_DAYS = 7;
const MAX_TRIAL_DAYS = 30;
// The most minutes an integration starts before its rule ends. As in const.py.
const MAX_START_EARLY = 60;
// How many devices one can wait for, and for how many minutes at most. As in const.py.
const MAX_START_AFTER = 3;
const START_AFTER_MINUTES = 10;
// The longest file of rules that is imported, in characters. The server refuses a longer one as well.
const MAX_IMPORT = 1000000;

// The longest texts somebody can write about a device. As in const.py.
const MAX_NOTE = 500;
// And of a note on an outage. As in diary.py.
const MAX_OUTAGE_NOTE = 300;
const MAX_OUTAGES = 50;
const MAX_STORED_AT = 100;
// As MAX_VERSIONS in versions.py.
const MAX_VERSIONS = 10;
// To whom a device is lent, and for how many days at most. As in loans.py.
const MAX_LENT_NAME = 50;
const MAX_LENT_DAYS = 730;
// The days after which an integration runs for a minute at night, for its login. As in const.py.
const MIN_KEEP_LOGIN = 7;
const MAX_KEEP_LOGIN = 60;
/** The rule without them: they change nothing about when it holds, and nobody has to ask the server again. */
const withoutTexts = ({ note, stored_at: place, exercise_text: todo, checklist_off: off, checklist_back: back, ...rule }) => rule;

/** Whether it is known ahead when a condition ends. As known_ahead in rules.py. */
const knownAhead = (c) => ["times", "dates", "calendar"].includes(c.rule) || (c.rule === "sun_down" && c.below === undefined);

// The conditions that say that the device has no power, or is gone. As without_power in rules.py.
const NO_POWER = ["plug_off", "plug_power", "no_answer", "gone"];

// The kinds of condition that can be turned round. As TURNABLE in const.py.
const TURNABLE = ["dates", "sun_down", "entity", "number", "follows", "away", "calendar", "template"];

// The kinds an exception can be. As EXCEPTIONS in const.py.
const EXCEPTIONS = [...TURNABLE, "times"];

// The kinds that can be saved with a name, for several rules. As SAVABLE in const.py. And how many, and how long a name can be.
const SAVABLE = [...EXCEPTIONS, "room", "gone"];
const MAX_SAVED = 20;
const MAX_SAVED_NAME = 40;

// The most days on, and off, of a pattern. As MAX_CYCLE_DAYS in const.py.
const MAX_CYCLE = 180;

/** Midnight of a day "2026-12-23" in UTC, where every day has 24 hours, or null for what is no day. As parse_day in rules.py. */
const dayOf = (text) => {
  const at = /^20\d\d-\d\d-\d\d$/.test(text) ? Date.parse(`${text}T00:00:00Z`) : NaN;
  return !Number.isNaN(at) && new Date(at).toISOString().startsWith(text) ? at : null;
};

/** Whether times of the kind "weeks" say how their weeks differ: which of them count, or what a public holiday is. As day_counts in rules.py. */
const patterned = ({ weeks, cycle, public_holidays: way }) => {
  if (way !== undefined && way !== "sunday" && way !== "skip") return false;
  if (cycle === undefined) return weeks === "odd" || weeks === "even" || (weeks === undefined && way !== undefined);
  const fits = (days) => Number.isInteger(days) && days >= 1 && days <= MAX_CYCLE;
  return weeks === undefined && fits(cycle?.on) && fits(cycle.off) && dayOf(cycle.from) !== null;
};

/** The week of the year of a day in UTC: from Monday, and week 1 has the first Thursday. */
const weekOf = (at) => {
  const thursday = new Date(at + (3 - ((new Date(at).getUTCDay() + 6) % 7)) * 864e5);
  return Math.floor((thursday - Date.UTC(thursday.getUTCFullYear(), 0, 1)) / 6048e5) + 1;
};

/** Which day of a pattern a day is, from 0: the first days are the ones on. Before its first day it is counted back. */
const dayIn = ({ on, off, from }, at) => {
  const all = on + off;
  return ((Math.round((at - dayOf(from)) / 864e5) % all) + all) % all;
};

/**
 * A condition as everything here reads it: one that is turned round is kept inside one of the kind "not". As _opened in rules.py.
 *
 * A saved one is the condition that is saved, which the server puts in it. It also says which one it is (`saved`), what was put
 * in (`kept`) and whether the rule turns it round (`turned`), for `closed`. One that is not there any more has the kind "saved".
 */
const opened = (c) => {
  if (c.rule === "saved") {
    const inner = c.condition && opened(c.condition);
    return { ...(SAVABLE.includes(inner?.rule) ? inner : { rule: "saved" }), saved: c.saved ?? "", kept: c.condition };
  }
  if (c.rule === "not" && c.condition?.rule === "saved") {
    const inner = opened(c.condition);
    if (inner.rule === "times") return { ...inner, on_duty: !inner.on_duty, turned: true };
    return EXCEPTIONS.includes(inner.rule) ? { ...inner, negate: !inner.negate, turned: true } : { rule: "saved", saved: inner.saved, kept: inner.kept, turned: true };
  }
  // One that looks at an attribute is kept as a kind of its own: here it is an entity or a number condition.
  if (c.rule === "attribute") return c.attribute ? { ...c, rule: c.above !== undefined || c.below !== undefined ? "number" : "entity" } : { rule: "attribute" };
  // Times that are not the same every week as well: they are never read as times of every week.
  if (c.rule === "weeks") return patterned(c) ? { ...c, rule: "times" } : { rule: "weeks" };
  if (c.rule !== "not") return c;
  const inner = c.condition && opened(c.condition);
  return TURNABLE.includes(inner?.rule) ? { ...inner, negate: true } : { rule: "not" };
};

/** And as it is kept. As closed in rules.py. */
const closed = ({ negate, saved, kept, turned, ...c }) => {
  if (saved !== undefined) {
    const one = { rule: "saved", saved, ...(kept ? { condition: kept } : {}) };
    return turned ? { rule: "not", condition: one } : one;
  }
  const condition = c.attribute ? { ...c, rule: "attribute" } : c.rule === "times" && (c.weeks || c.cycle || c.public_holidays) ? { ...c, rule: "weeks" } : c;
  return negate ? { rule: "not", condition } : condition;
};

/** What a rule says apart from its exceptions: one that has them is kept inside one of the kind "unless". */
const withoutExceptions = (rule) => (rule?.rule === "unless" ? rule.condition || {} : rule);

/** The exceptions of a rule, each a condition: while one of them holds, the device is on duty. As exceptions in rules.py. */
const exceptionsOf = (rule) => (rule?.rule === "unless" ? (rule.unless || []).map(opened) : []);

/** The items of a rule, each a condition or a group { join, conditions }, and how they are joined. As parts in rules.py: without its exceptions. */
const shape = (whole) => {
  const rule = withoutExceptions(whole);
  const join = rule?.join === "and" ? "and" : "or";
  if (!rule) return { join, items: [] };
  if (rule.rule !== "combined") {
    const first = Object.fromEntries(Object.entries(rule).filter(([key]) => !NOT_OF_A_CONDITION.includes(key)));
    return { join, items: (rule.second ? [first, rule.second] : [first]).map(opened) };
  }
  const items = (rule.conditions || []).map((item) => (item.conditions ? { join: item.join === "or" ? "or" : "and", conditions: item.conditions.map(opened) } : opened(item)));
  return { join, items: items.filter((item) => !item.conditions || item.conditions.length) };
};

/** The minutes a rule waits at the hours without a wait of their own. As plain_wait in rules.py: `wait` is the longest one when there are others. */
const plainWait = (rule) => rule.wait_else ?? rule.wait ?? 0;
/** The hours with another wait. What cannot be read is left out. */
const waitsOf = (rule) => (Array.isArray(rule.waits) ? rule.waits.filter((one) => [one?.from, one?.to].every((clock) => /^\d\d:\d\d$/.test(clock)) && Number.isFinite(one.minutes)) : []);
/** Whether a time of day is in these hours, which can go over midnight. */
const inHours = (clock, { from, to }) => (from < to ? from <= clock && clock < to : clock >= from || clock < to);

/** The states an entity condition waits for: one, or a list. As states_of in rules.py. */
const statesOf = (rule) => rule.states || [rule.state];

/** What a condition looks at, as reasons write it: "sensor.x", or "media_player.x (source)" for an attribute. As reads_of in rules.py. */
const readsOf = (rule) => (rule.attribute && rule.entity ? `${rule.entity} (${rule.attribute})` : rule.entity);
const ENTITY_ATTRIBUTE = /^([a-z_]+\.[a-z0-9_]+) \((.+)\)$/;

/** A to-do list that new items can be put on: some are only to look at. As TodoListEntityFeature.CREATE_TODO_ITEM. */
const takesItems = (s) => s.entity_id.startsWith("todo.") && ((s.attributes?.supported_features ?? 0) & 1) === 1;

/** The value of an attribute as text, a list of texts, or null for one that says nothing. As attribute_says in rules.py. */
const attributeSays = (value) => {
  if (Array.isArray(value)) return value.map((item) => (Array.isArray(item) ? null : attributeSays(item))).filter((item) => item !== null);
  if (value === null || value === undefined || typeof value === "object") return null;
  const said = String(value).trim();
  return said && !["unavailable", "unknown"].includes(said) ? said : null;
};

/** What the entity of a condition says, as text, a list of texts or null: its state, or the attribute the condition looks at. As reading in devices.py. */
const reading = (state, attribute) => (!state || ["unavailable", "unknown"].includes(state.state) ? null : attribute ? attributeSays(state.attributes[attribute]) : state.state);

/** Attributes that say how Home Assistant shows an entity, or that hold a key. Nobody waits for one of those. */
const NOT_OFFERED = ["friendly_name", "icon", "entity_picture", "entity_picture_local", "access_token", "supported_features", "supported_color_modes", "unit_of_measurement", "device_class", "state_class", "attribution", "assumed_state", "restored", "editable", "options", "min", "max", "step", "initial"];
/** What has numbers in its attributes that say nothing about a device: how many runs an automation may have, where a zone is. */
const isListed = (s) => !/^(automation|script|scene|zone|person)\./.test(s.entity_id);

/** Its beginning says enough. As MAX_SAID_LENGTH in const.py. */
const cut = (text) => (text.length > 50 ? `${text.slice(0, 49)}…` : text);

/** One of several states in the form, with the button that takes it away. */
const stateChip = (state) => `<span class="chip state" data-state="${esc(state)}"><span>${esc(state)}</span><button type="button" data-do="drop-state" aria-label="${esc(t("Remove: {name}", { name: state }))}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button></span>`;

/** Each state once: capitals do not matter. */
const eachOnce = (states) => states.filter((state, i) => states.findIndex((other) => other.toLowerCase() === state.toLowerCase()) === i);

/** Every condition of a rule, in the order they are written in. Not its exceptions, which do the opposite: what it is about. */
const leaves = (rule) => shape(rule).items.flatMap((item) => item.conditions || [item]);

/** Its conditions and its exceptions: everything it reads. */
const everything = (rule) => [...leaves(rule), ...exceptionsOf(rule)];

/** The rule as it is saved: one or two conditions without a group as ever. As stored in rules.py. */
const toRule = (join, items) => {
  let list = items.filter((item) => !item.conditions || item.conditions.length).map((item) => (item.conditions?.length === 1 ? item.conditions[0] : item));
  if (list.length === 1 && list[0].conditions) [join, list] = [list[0].join, list[0].conditions];
  list = list.map((item) => (item.conditions ? { ...item, conditions: item.conditions.map(closed) } : closed(item)));
  if (list.length <= 2 && !list.some((item) => item.conditions)) return { ...list[0], ...(list[1] ? { join, second: list[1] } : {}) };
  return { rule: "combined", join, conditions: list };
};

/** The rule with these exceptions, as it is saved. */
const withExceptions = (rule, unless) => (unless.length ? { rule: "unless", condition: rule, unless: unless.map(closed) } : rule);

/** One answer from several, each true, false or not known (null). As _joined in rules.py, which has no "not known". */
const joined = (join, answers) => {
  if (join === "and") return answers.includes(false) ? false : answers.includes(null) ? null : answers.length > 0;
  return answers.includes(true) ? true : answers.includes(null) ? null : false;
};

/** The devices whose answer a rule needs: those it follows, and an access point it waits for. As leans_on in rules.py. */
const leansOn = (rule) => everything(rule).filter((condition) => ["follows", "gone"].includes(condition?.rule) && condition.device).map((condition) => condition.device);

/** The devices a rule follows, by device id. As in rules.py. */
const followed = (rule) => everything(rule).filter((condition) => condition?.rule === "follows" && condition.device).map((condition) => condition.device);

// Why a rule that follows another device cannot work. The server says which.
// What the preview says of a condition nobody can know ahead.
const NEXT_WHEN = {
  plug_off: N("when its plug is off"),
  plug_power: N("when its plug draws little power"),
  entity: N("when its entity has the chosen state"),
  number: N("when its number is past the limit"),
  idle: N("while it is not used"),
  room: N("while its room is empty"),
  away: N("when nobody it waits for is home"),
  calendar: N("during an event of its calendar"),
  no_answer: N("when its host does not answer"),
  follows: N("when the device it follows is off duty"),
  gone: N("while its access point is down"),
  template: N("when its template is true"),
  // Not a condition: the days to come that its times ask about.
  public_holidays: N("if the public holidays allow it"),
  sun_down: N("when the sun is low enough"),
  // One that is turned round, of any kind.
  not: N("when a condition that is turned round is met"),
  unless: N("if no exception holds"),
};
const NEXT_AGE = 60000;
// What the recorder, the clock, the sun or a calendar says something about: only a rule with one of these can be tested on the past.
const PAST_KINDS = ["plug_off", "plug_power", "times", "dates", "sun_down", "entity", "number", "idle", "room", "away", "calendar"];
const PAST_FAILED = {
  busy: N("Another test is still running. Try again in a moment."),
  too_slow: N("That took too long, so there is no answer."),
  no_recorder: N("There is no history to look at: the recorder is not running."),
  history_failed: N("The history could not be read. The Home Assistant log says why."),
};

const BROKEN = {
  follow_gone: N("Its rule does not work: the device it follows is not watched any more"),
  follow_must_stay_on: N("Its rule does not work: the device it follows must stay on"),
  follow_loop: N("Its rule does not work: it follows a device that follows it"),
};
BROKEN.follow_self = BROKEN.follow_loop;
// Of a device that must stay on: the warning when it goes quiet has nothing to go by any more.
BROKEN.no_last_seen = N("Cannot tell when it was last heard: its Last seen sensor is gone");
// Why a rule that waits for somebody to be away cannot work.
Object.assign(BROKEN, {
  away_gone: N("Its rule does not work: the person it waits for is not in Home Assistant any more"),
  away_untracked: N("Its rule does not work: the person it waits for has no device tracker"),
  away_nobody: N("Its rule does not work: no person in Home Assistant has a device tracker"),
  away_own_tracker: N("Its rule does not work: its own integration says where the person is"),
});

// Why a calendar rule cannot work.
BROKEN.calendar_gone = N("Its rule does not work: its calendar is not in Home Assistant any more");
BROKEN.saved_gone = N("Its rule does not work: its saved condition is not there any more");
// Why a rule that waits for an empty room cannot work.
Object.assign(BROKEN, {
  room_gone: N("Its rule does not work: its room is not in Home Assistant any more"),
  room_no_sensor: N("Its rule does not work: its room has no presence or motion sensor any more"),
  room_own_sensor: N("Its rule does not work: the only presence and motion sensors in its room go away with the device"),
});
// Why a rule about an access point cannot work.
Object.assign(BROKEN, {
  gone_self: N("Its rule does not work: it waits for itself to be gone"),
  gone_loop: N("Its rule does not work: its access point has a rule that waits for this device"),
  gone_device: N("Its rule does not work: its access point is not in Home Assistant any more"),
  gone_nothing: N("Its rule does not work: nothing says any more whether its access point is there"),
  gone_own: N("Its rule does not work: only its own integration says whether its access point is there"),
});
// Its times work, but nobody says which days are public holidays.
BROKEN.public_holidays_unknown = N("Its rule asks about public holidays, and nobody says which days those are: every day counts as an ordinary day");
// Why the rule of a label or a room cannot work for one of its devices.
BROKEN.own_entity = N("The rule of its label or room does not work for it: it reads an entity of this device's own integration");
BROKEN.off_duty_entity = N("The rule of its label or room does not work: it reads an entity of Off Duty itself");
// How far ahead the server reads the events of a calendar for the rule editor. As EDITOR_DAYS in calendars.py.
const CALENDAR_DAYS = 30;

// Why a rule that asks a host on the network cannot work: no ping could be sent yet.
Object.assign(BROKEN, {
  ping_no_name: N("Its rule does not work: no device with that name was found on the network"),
  ping_outside: N("Its rule does not work: that name leads to an address outside your own network"),
  ping_no_permission: N("Its rule does not work: Home Assistant is not allowed to send a ping here"),
  ping_failed: N("Its rule does not work: the ping could not be sent"),
});
const HOST_INVALID = N("Enter an address or a name of your own network, for example 192.168.1.40 or printer.local.");
const HOST_OUTSIDE = N("That address is not in your own network. Off Duty only asks devices at home.");
const HOST_NAME = /^(?=.*[a-z])[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$/;
/** Why a rule cannot ask this host, or nothing. As refused_host in pings.py: the server checks it again. */
const hostProblem = (host) => {
  const parts = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(host)?.slice(1).map(Number);
  if (parts?.every((part) => part <= 255)) {
    const [a, b] = parts;
    return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254) || (a === 100 && b >= 64 && b <= 127) ? "" : HOST_OUTSIDE;
  }
  if (/^[0-9a-f:.]*:[0-9a-f:.]*$/.test(host)) return /^(f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):[0-9a-f:]*$/.test(host) ? "" : HOST_OUTSIDE;
  if (host.length > 253 || !HOST_NAME.test(host)) return HOST_INVALID;
  return !host.includes(".") || [".local", ".lan", ".home", ".home.arpa", ".internal"].some((ending) => host.endsWith(ending)) ? "" : HOST_OUTSIDE;
};

// Why a template rule cannot work. Its template is worked out by the server: the panel cannot.
Object.assign(BROKEN, {
  template_error: N("Its rule does not work: its template has an error"),
  template_own_entity: N("Its rule does not work: its template reads an entity of its own integration"),
  template_off_duty_entity: N("Its rule does not work: its template reads an entity of Off Duty"),
  template_own_domain: N("Its rule does not work: its template reads every entity of a kind its own integration has"),
  template_all_states: N("Its rule does not work: its template reads every entity in Home Assistant"),
});
// Why the server refuses a template, as it says so itself when a rule is saved.
const TEMPLATE_REFUSED = {
  template_error: N("Your template does not work: {error}"),
  app_system: N("That app belongs to the system, or gives something to other things, so Off Duty never stops it."),
  app_needed: N("Something else needs that app too, so Off Duty cannot stop it."),
  app_unknown: N("Nobody can tell now what needs that app. Try again in a moment."),
  template_own_entity: N("Your template reads {entity}, which belongs to the integration Off Duty would unload, so it could never bring the device back."),
  template_off_duty_entity: N("Your template reads {entity}, which is Off Duty's own, so the rule could end up waiting for itself."),
  template_own_domain: N("Your template reads every {entity} entity, and the integration Off Duty would unload has one of those. Name the entities it needs instead."),
  template_all_states: N("Your template reads every entity in Home Assistant, so it would be worked out again on every change in the house. Name the entities it needs instead."),
  template_nothing: N("Your template reads no entity and no clock, so its answer would never change."),
  template_slow: N("Your template takes too long to work out."),
};
// As MAX_TEMPLATE_LENGTH in const.py, and how old an answer in the rule editor may get, in milliseconds.
const TEMPLATE_LENGTH = 5000;
const TEMPLATE_AGE = 10000;

const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

// The note of a device whose rule says "Only mark it", as manager.py writes it.
const MARKED_ONLY = "Marked only, integration stays loaded";

const ACTIONS = {
  off_duty: N("Off duty"),
  on_duty: N("Back on duty"),
  unloaded: N("Unloaded"),
  unload_failed: N("Unload failed"),
  set_up: N("Set up again"),
  set_up_failed: N("Set-up failed"),
  not_started: N("Did not start"),
  // It started although a device that has to be back first was not.
  not_waited: N("Not waited any longer"),
  // Wake-on-LAN. Nothing ever says that it arrived.
  signal_sent: N("Wake-up signal sent"),
  signal_failed: N("Wake-up signal not sent"),
  // Its rule lets the boot delay follow the starts, and they took longer.
  boot_changed: N("Boot delay changed"),
  missing: N("Missing"),
  found: N("Back online"),
  not_back: N("Did not come back"),
  switched_off: N("Switched off"),
  turned_on: N("Turned on"),
  turn_on_failed: N("Could not turn it on"),
  // The spare of a device that must stay on. See spare.py.
  spare_on: N("Spare turned on"),
  spare_was_on: N("Spare was on already"),
  spare_failed: N("Spare not turned on"),
  // The integration of its switch, after every try to turn it on failed.
  plug_reloaded: N("Reloaded its integration"),
  alert_ended: N("Alert ended"),
  notify_failed: N("Alert not sent"),
  override_ended: N("Set by hand ended"),
  seen_again: N("Seen again"),
  // Of an off duty time that is planned once.
  planned: N("Time planned"),
  plan_ended: N("Planned time over"),
  plan_removed: N("Planned time removed"),
  data_updated: N("Stored data updated"),
  rule_added: N("Rule added"),
  rule_changed: N("Rule changed"),
  rule_removed: N("Rule removed"),
  // An entity a rule uses got another id, and the rule went with it.
  rule_updated: N("Rule updated"),
  wake_changed: N("Wake changed"),
  wake_ended: N("Wake ended"),
  // Of a rule on trial: nothing was done.
  trial_off: N("Would have gone off duty"),
  trial_on: N("Would have come back"),
  trial_over: N("The trial is over"),
  trial_real: N("Rule made real"),
  // Of Off Duty itself: all unloading stopped, and started again.
  paused: N("Paused"),
  resumed: N("Resumed"),
  // Of holiday mode that started or ended by itself.
  holiday_started: N("Holiday mode started"),
  holiday_ended: N("Holiday mode ended"),
  // A mode was turned on or off. The reason is its name. See modes.py.
  mode_on: N("Mode turned on"),
  mode_off: N("Mode turned off"),
  mode_started: N("Mode started by itself"),
  mode_ended: N("Mode ended by itself"),
  // Of a holiday of a day or more, however it ended. See holiday_report.py.
  holiday_report: N("Holiday report"),
  // Of a device that must stay on: somebody works on it, so it is not watched for a while.
  // Of a hub, an integration or everything: one alert stands for all the devices that went missing with it.
  cause: N("One alert for one cause"),
  cause_over: N("Shared alert ended"),
  maintenance_started: N("Being worked on"),
  maintenance_ended: N("Watched again"),
  maintenance_reminder: N("Still being worked on"),
  // Somebody pressed a button under an alert on a phone. The reason says which one.
  button: N("Button on a notification"),
  // The reason is the name of the tag. What the scan did is a line of its own.
  tag: N("Its tag was scanned"),
  // Somebody said "I am on it": the alert is not repeated for a day. And the end of that, while it is still open.
  seen: N("Somebody is on it"),
  seen_over: N("Alerted again"),
  held_back: N("Message held back"),
  // Nobody reacted to an alert: it went to the second places too. See escalation.py.
  sent_on: N("Alert sent on"),
  // Of the house: Home Assistant went down without warning, and devices were gone after it. See power.py.
  power_cut: N("Probably a power cut"),
  // Of the battery of a device that has been off duty for a long time.
  charge_due: N("Charge reminder"),
  charge_over: N("Charge reminder over"),
  // Of a device that suffers from standing still.
  exercise_due: N("Reminder to run it"),
  exercise_over: N("Reminder to run it over"),
  // Of a device that comes back from a season within days, and something is in the way.
  season_check: N("Needs a look before it is back"),
  season_check_over: N("Looked at before it is back"),
  // Of the minute its integration runs at night while it is off duty. See visits.py.
  login_kept: N("Login kept alive"),
  login_expired: N("Login expired"),
  updates_read: N("Looked for updates"),
  visit_failed: N("Short start failed"),
  // A user asked an administrator to wake a device, and what was said. See asking.py.
  wake_asked: N("Asked to wake it"),
  wake_allowed: N("Wake allowed"),
  wake_refused: N("Wake refused"),
  wake_unanswered: N("Request ended"),
  // Of a device that is lent out, on the day it should be back.
  lent_due: N("Due back"),
  // Of a device that must stay on and is there: two warnings, and their ends.
  battery_low: N("Battery low"),
  battery_ok: N("Battery fine again"),
  quiet: N("Gone quiet"),
  heard_again: N("Heard again"),
  // And an alert: a number it gives is past its limit.
  value_wrong: N("Value wrong"),
  value_ok: N("Value fine again"),
  stuck: N("Value stuck"),
  stuck_ok: N("Value changes again"),
  // And a third warning. See signal_watch.py.
  signal_weak: N("Weaker signal"),
  signal_ok: N("Signal fine again"),
  automations_off: N("Automations switched off"),
  automations_on: N("Automations switched on again"),
  automation_failed: N("Automation not switched"),
  // The scripts of its rule: one before it goes off duty, one when it is back.
  script_started: N("Script started"),
  script_failed: N("Script failed"),
  // The app of its rule. See apps.py.
  app_stopped: N("App stopped"),
  app_started: N("App started"),
  app_kept: N("App not stopped"),
  app_failed: N("App did not respond"),
  // Its lines for a to-do list.
  checklist_added: N("Checklist added"),
  checklist_failed: N("Checklist failed"),
};

// What the log shows in red.
const PROBLEMS = new Set(["power_cut", "unload_failed", "set_up_failed", "login_expired", "missing", "not_back", "switched_off", "cause", "value_wrong", "stuck", "turn_on_failed", "signal_failed", "spare_failed", "notify_failed", "automation_failed", "script_failed", "app_failed", "checklist_failed", "maintenance_reminder"]);

// The reasons and notes Off Duty writes, which stay English in the log. Several can be joined with "and".
const REASONS = [
  // A condition that is turned round, with one of the others in it. First: the others would take its start for a name.
  N("Not: {reason}"),
  // Before "{entity} is {state}", which would take it for a state.
  N("{old} is now {new}"),
  N("It took the place of {name}"),
  // Of a mode, which can have any name.
  N("The mode {name} is on"),
  N("Its mode is off"),
  // Of an integration that starts before its rule ends. Before "{entity} is {state}": a device can have any name.
  N("Its rule ends at {time}"),
  N("Together with {device}"),
  N("Tried again when its rule ends"),
  // And of one that starts before its boot delay is over, because its device answered.
  N("It answered after {seconds} s, {sooner} s sooner"),
  N("Tried again when its boot delay is over"),
  N("{begin} s to {seconds} s: it needed about {needed} s"),
  N("Running early: its rule ends at {time}"),
  N("Not started yet: its rule ends at {time}"),
  N("Its plug is off ({entity})"),
  N("Its plug draws under {watts} W for {minutes} min ({entity})"),
  N("Between {start} and {end}"),
  // Of a power cut.
  N("Between {from} and {until}, devices not back: {count}"),
  N("Devices not back: {count}"),
  N("Outside {start} to {end}"),
  // Of hours on duty that are not there on such a day.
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
  N("{device} was not back after {minutes} min"),
  // Of a signal over the network that was sent, or not.
  N("Its rule ends soon"),
  N("For an event in the calendar"),
  N("Home Assistant does not know its network card"),
  N("The network did not take it"),
  N("{entity} is {state}"),
  N("{device} is off duty"),
  N("During an event of {calendar}"),
  N("{person} is away"),
  N("Nobody is home"),
  // For somebody who only looks, in place of the next one: see access.py.
  N("Its address does not answer"),
  // Of a spare, and of a wake that was to turn a plug on. Before "{host} does not answer", which would take them for an address.
  N("The spare {entity} does not answer"),
  N("Its plug does not answer"),
  N("{host} does not answer"),
  N("Its template is true"),
  // The last of the reasons of a rule with many conditions.
  N("{count} more"),
  N("Set by hand"),
  N("Set by hand until {date}"),
  N("Set by hand until it is seen again"),
  N("Set by hand until seen again"),
  // Of the look ahead before a season ends.
  N("Back on {date}"),
  // Of the minute its integration runs at night.
  N("Its integration ran for {seconds} s"),
  N("Its integration did not start"),
  N("No update is waiting"),
  N("Update waiting: {versions}"),
  N("The device did not say whether there is an update"),
  // Of an off duty time that is planned once: while it goes on, when it is planned, and when nobody was there to start it.
  N("Planned until {date}, {time}"),
  N("From {first}, {start} until {last}, {end}"),
  N("Home Assistant or Off Duty was off all that time"),
  N("On holiday"),
  N("On holiday until {date}"),
  N("Everybody away for {hours} h"),
  N("Everybody is still away"),
  N("An event of the calendar began"),
  N("Somebody is home"),
  N("Somebody is on the way home"),
  N("Nobody came home after all"),
  // Of the report about a holiday.
  N("From {first} until {last}, devices off duty: {count}, outages: {total}, not back: {left}"),
  N("From {first} until {last}, devices off duty: {count}, outages: {total}, not back: {left}, about {kwh} kWh not used"),
  N("The event of the calendar is over"),
  N("Woken by hand"),
  N("Woken by hand until {time}"),
  N("Rule no longer applies"),
  N("Its rule no longer works"),
  N("An exception of its rule holds"),
  N("Its rule is on trial"),
  N("It was unavailable {percent}% of that time"),
  N("Nothing is unloaded until you decide"),
  N("From now on its integration is unloaded"),
  N("Back online"),
  N("Back on duty"),
  N("Off duty again"),
  N("No longer watched"),
  N("Off Duty was turned off"),
  N("Off Duty is paused"),
  N("Until {time}"),
  N("Until you resume"),
  N("Until you say it is done"),
  N("Until it is back"),
  N("It is back"),
  N("Turn on again: not done, {count} tries in the last hour already"),
  N("Turn on again"),
  N("It is off on purpose"),
  N("Working on it"),
  N("Still marked as being worked on"),
  N("Not repeated for {hours} h"),
  N("Not solved after {hours} h"),
  N("Nobody reacted for {minutes} min"),
  N("Asked by {who}"),
  N("Answered by {who}"),
  N("Nobody answered"),
  N("Another device went missing with it"),
  N("Do not disturb until {time}"),
  N("Battery {level}% (under {below}%)"),
  N("Battery {level}%"),
  N("Its battery sensor says low"),
  N("Its battery is no longer low"),
  N("Nothing received for {hours} h"),
  N("It sent something again"),
  // Of the reminders to charge a battery and to run a device.
  N("Off duty for {days} days"),
  N("Somebody charged it"),
  N("Somebody ran it"),
  N("It was on duty for a day"),
  // Of the scripts of a rule.
  N("Before it goes off duty: {entity}"),
  N("Now that it is back: {entity}"),
  N("Could not start {entity}"),
  // Of the app of a rule.
  N("Could not start {name}"),
  N("Could not stop {name}"),
  N("Not stopped, it is needed: {name}"),
  N("Not stopped, it is not there: {name}"),
  N("{entity} stopped with an error"),
  // Of its lines for a to-do list.
  N("Put on {entity}: {count}"),
  N("Put on {entity}: {count}, still on it: {total}"),
  N("Could not put everything on {entity}"),
  N("{entity}: {value} (limit {limit})"),
  N("Back within the limit: {value}"),
  N("{entity} has said the same for {hours} h"),
  N("{entity} says something else again"),
  N("Signal {now} (it was {usual})"),
  N("Another alert says more"),
  N("Its Last seen sensor is gone"),
  N("By hand"),
  N("The time is up"),
  N("All its devices are off duty"),
  N("Unavailable for {minutes} min"),
  N("Devices that must stay on and are missing with it: {count}"),
  N("The internet is down. Devices that must stay on and are missing with it: {count}"),
  N("No device is missing with it any more"),
  N("Off for {minutes} min ({entity})"),
  N("Still unavailable {minutes} min after it should be back"),
  N("It was off after it had been unavailable"),
  N("It was switched off"),
  N("Try {count} of {total}"),
  N("Turning it on failed {count} times"),
  N("After the reload"),
  N("Still off after the reload"),
  N("No answer after the reload"),
  N("Try {count} in {minutes} min"),
  N("On try {count}"),
  N("Gave up after {count} tries"),
  N("It asks to sign in again"),
  N("Home Assistant tries again by itself"),
  N("Home Assistant tried again"),
  N("It started without another try"),
  N("Integration unloaded"),
  N("Setting up again at {time}"),
  // While other devices have to be back first.
  N("Waiting for {names}"),
  N("Device not found"),
  N("Integration not found"),
  N("Off Duty's own device: marked only"),
  N("{domain} is never unloaded: marked only"),
  N("Shares its integration with other devices: marked only"),
  N("Kept loaded so it can be seen again: marked only"),
  N("Kept loaded for another device: marked only"),
  N("Kept loaded because a rule reads it: marked only"),
  N(MARKED_ONLY),
  N("Kept loaded while an update is being installed"),
  N("{count} switched off: {automations}"),
  N("{count} switched on again: {automations}"),
  N("Could not switch off {entity}"),
  N("Could not switch on {entity} again"),
  N("It got the label {label}"),
  N("It lost the label {label}"),
  N("It is in the room {room}"),
  N("It left the room {room}"),
  N("It was removed from Home Assistant"),
  N("It was disabled in Home Assistant"),
  N("From version {old} to {new} · {count} rules kept, a copy of the old file is saved"),
  N("Rules and settings from version {old} to {new} · {count} rules kept, a copy of the old ones is saved"),
];
const VALUES = {
  // With the attribute a rule looks at: "media_player.x (source)".
  entity: "[a-z_]+\\.[a-z0-9_]+(?: \\([^()]+\\))?",
  state: ".+",
  device: ".+",
  name: ".+",
  person: ".+",
  calendar: ".+",
  label: ".+",
  room: ".+",
  host: "[a-z0-9.:-]+",
  start: "\\d\\d[-:]\\d\\d",
  end: "\\d\\d[-:]\\d\\d",
  date: "\\d{4}-\\d\\d-\\d\\d",
  // With the day when it was another one.
  from: "(?:\\d{4}-\\d\\d-\\d\\d )?\\d\\d:\\d\\d",
  until: "(?:\\d{4}-\\d\\d-\\d\\d )?\\d\\d:\\d\\d",
  time: "[\\d:]+",
  // The days a planned time begins and ends on.
  first: "\\d{4}-\\d\\d-\\d\\d",
  last: "\\d{4}-\\d\\d-\\d\\d",
  watts: "[\\d.e+-]+",
  limit: "-?[\\d.]+(?:e[+-]?\\d+)?.*",
  degrees: "[\\d.e+-]+",
  minutes: "[\\d.e+-]+",
  seconds: "\\d+",
  sooner: "\\d+",
  begin: "\\d+",
  needed: "\\d+",
  domain: "\\w+",
  old: "[\\d.]+",
  new: "[\\d.]+",
  count: "\\d+",
  total: "\\d+",
  left: "\\d+",
  kwh: "[\\d.]+",
  automations: "[a-z0-9_., ]+",
  reason: ".+",
  percent: "\\d+",
  level: "[\\d.e+-]+",
  below: "[\\d.e+-]+",
  hours: "[\\d.e+-]+",
  days: "\\d+",
  old: "[a-z_]+\\.[a-z0-9_]+",
  new: "[a-z_]+\\.[a-z0-9_]+",
  versions: ".+",
  who: ".+",
};
const REASON_PATTERNS = REASONS.map((text) => {
  const pattern = text.replace(/[\\^$.*+?()[\]|]/g, "\\$&").replace(/\{(\w+)\}/g, (_, key) => `(?<${key}>${VALUES[key]})`);
  return [text, new RegExp(`^${pattern}$`, "i")];
});

// Other texts from the server that the panel shows.
[
  N("Off Duty is not loaded"),
  N("Choose where to send alerts first."),
  N("Wait 10 seconds between two tests."),
  N("You do not need to ask."),
  N("Off Duty does not watch this device."),
  N("This device is not off duty."),
  N("Somebody asked already."),
  N("That was asked too often. Try again in an hour."),
  N("That request is over."),
  N("Home Assistant's own notifications"),
  N("That entity belongs to the integration Off Duty would unload, so it could never bring the device back."),
  N("That AI is not there any more. Close the editor and open it again."),
  N("The AI is busy with another question. Try again in a minute."),
  N("The AI took too long. Nothing was changed."),
  N("The AI gave an error. Nothing was changed. Look at its integration in Home Assistant."),
  N("The AI could not make a rule of this. Nothing was changed. Try other words, or choose the rule yourself."),
  N("The AI named an entity that was not in the list. Nothing was changed. Use the name the entity has in Home Assistant."),
  N("The answer of the AI is not a rule Off Duty can use. Nothing was changed. Try other words."),
  N("That entity is Off Duty's own, so the rule could end up waiting for itself."),
  N("{name} has no rule, so nothing was changed."),
  N("{name} has the rule of a label or a room and none of its own, so nothing was changed."),
  N("{name} must stay on, so it has no boot delay. Nothing was changed."),
  N("{name} is not suggested with a rule any more, so nothing was saved."),
  // Of an off duty time that is planned once.
  N("{name} must stay on, so it is never off duty. Nothing was planned."),
  N("The end has to be after the start."),
  N("That time has passed. Choose a later one."),
  N("Choose an end within the next 2 years."),
  N("{name} is planned to be off duty then already."),
  N("{name} has 5 planned times already. Remove one first."),
  N("Nothing is planned for then."),
  // Of the spare of a device that must stay on.
  N("That is a switch of Off Duty itself, so it cannot be a spare."),
  N("That is the switch of the device itself. Choose another one as its spare."),
  N("That switch belongs to the device itself or to its integration, so it may be gone at the same time. Choose another one as its spare."),
  N("Off Duty may unload the integration of that switch, so it may not be there when it is needed. Choose another one as the spare."),
  // Of a mode.
  N("There is a mode with that name already. Choose another name."),
  N("Choose at least one device."),
  N("There can be 8 modes. Delete one first."),
  // Of a saved condition.
  N("The saved condition of this rule is not there any more. Choose another condition."),
  N("An empty room or an access point cannot be turned round or be an exception."),
  N("There is a saved condition with that name already. Choose another name."),
  N("There can be 20 saved conditions. Delete one first."),
  N("A device can have 5 tags. Remove one first."),
  N("This device must stay on, so a tag can do nothing for it."),
  N("That tag already does something for {name}. Remove it there first."),
  N("It is used, so it was not deleted. Take it out of these rules first: {names}"),
  N("Something changed in the meantime, so nothing was saved. Try again."),
  N("There is no such condition any more."),
  N("There is no such mode any more."),
  N("That can no longer be undone."),
  N("This outage is not kept any more."),
  N("A rule or a setting was changed since, so nothing was put back."),
  N("That file is too big to be a file of Off Duty rules."),
  N("That file could not be read: it is not a file of Off Duty rules."),
  N("That is not a file of Off Duty rules."),
  N("That file is from a newer Off Duty. Update Off Duty here first, then import it."),
  N("That file is not as Off Duty writes it, so nothing of it is used."),
  N("That file has more than 2,000 rules, so nothing of it is used."),
  N("The file does not fit what was shown any more. Nothing was imported: choose the file again."),
  N("Choose something to import."),
  N("There is another rule in its place now, so nothing was changed."),
  N("That device is not in Home Assistant any more, so nothing was changed."),
  N("This earlier rule is not kept any more."),
  N("The rule was changed in the meantime, so nothing was saved. Look at the earlier rules again."),
  N("This version of Off Duty does not know that rule, so it cannot be used again."),
  N("Something changed in the meantime, so nothing was saved. Look at the suggestion again."),
  N("That rule uses {entity}, which is not in Home Assistant any more. Nothing was changed."),
  N("A device cannot follow itself."),
  N("That device is not watched by Off Duty, so there is nothing to follow."),
  N("That device must stay on, so it is never off duty."),
  N("That device follows this one, so the two would wait for each other."),
  // Of the devices that have to be back first.
  N("That device is not watched by Off Duty, so nobody can say when it is back."),
  N("That device starts together with this one: they share an integration."),
  N("That device waits for this one, so the two would wait for each other."),
  N("That person is not in Home Assistant any more."),
  N("Home Assistant cannot tell where that person is: the person has no device tracker."),
  N("Home Assistant cannot tell where anybody is: no person has a device tracker."),
  N("The integration Off Duty would unload says where that person is, so nobody would be seen to come home."),
  N("That calendar is not in Home Assistant."),
  N("That zone is not in Home Assistant."),
  N("That room is not in Home Assistant."),
  N("That room has no presence or motion sensor, so nobody can say that it is empty."),
  N("The only presence and motion sensors in that room go away with this device, so nobody would be seen to come in."),
  N("A device cannot wait for itself to be gone."),
  N("The rule of that device waits for this one, so the two would wait for each other."),
  N("That device is not in Home Assistant."),
  N("Nothing in Home Assistant says whether that device is there."),
  N("Only the integration Off Duty would unload says whether that device is there, so nobody would see it come back."),
  N("That is Off Duty's own calendar: it shows what Off Duty does."),
  // Of the setting that says which days are public holidays.
  N("That entity is not in Home Assistant."),
  N("That calendar shows the days that are worked, not the public holidays. Choose the Workday sensor instead."),
  N("Choose a Workday sensor that is about today and does not count holidays as workdays."),
  // Of the address of the outside watchdog. See watchdog.py.
  N("Enter a whole address that begins with https:// or http://."),
  N("That address has a user name or a password in it. Off Duty does not send those."),
  N("An address can have 500 characters at most."),
  N("There is no address to call."),
  // Of another house. See houses.py.
  N("Enter the token of a user in the other house."),
  N("There can be 3 other houses at most."),
  N("That house is not in the settings any more."),
  // Of the setting that says whether the internet is there.
  N("Choose a sensor that is on while there is a connection."),
  N("That sensor needs the internet itself, so it could never say that it is down."),
  N("Off Duty may unload the integration of that sensor. Then nobody would say that it is down."),
  N("One of those persons is not in Home Assistant any more."),
  N("This device has no battery sensor, so Off Duty cannot watch its battery."),
  N("Home Assistant only hears from this device when a value changes, so Off Duty needs its Last seen sensor, and that is not there or not enabled."),
  N("{entity} is not in Home Assistant, so Off Duty cannot switch it off."),
  N("{entity} is disabled in Home Assistant, so there is nothing to switch off."),
  N("Label or room not found"),
  HOST_INVALID,
  HOST_OUTSIDE,
  N("There is no history to look at: the recorder is not running."),
  N("The history could not be read. The Home Assistant log says why."),
];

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

// Why another house is not reached, by the code of houses.py. A code of a newer version reads as `failed`.
const HOUSE_WHY = {
  rejected: N("The other house rejects this token."),
  admin: N("This token belongs to an administrator. Use one of a user who can only look at the panel there."),
  not_allowed: N("That user may not look at Off Duty in the other house."),
  no_off_duty: N("Off Duty is not there, or that Home Assistant is still starting."),
  silent: N("Off Duty does not run in the other house at the moment."),
  not_home_assistant: N("There is no Home Assistant at that address."),
  too_much: N("The other house sends something this version of Off Duty cannot read."),
  nonsense: N("The other house sends something this version of Off Duty cannot read."),
  closed: N("The other house cannot be reached."),
  timeout: N("The other house does not answer."),
  not_found: N("That server was not found."),
  no_connection: N("The other house cannot be reached."),
  certificate: N("The certificate of that server is not trusted."),
  elsewhere: N("That address sends on to another one. Enter the address it ends at."),
  status: N("That server refuses the connection. The answer had status {status}."),
  failed: N("The other house cannot be reached."),
};
/** What needs attention about a device in another house. The kinds are of houses.py. */
const HOUSE_KINDS = { missing: N("Unavailable"), switched_off: N("Switched off"), not_back: N("Did not come back"), value_wrong: N("Value wrong"), stuck: N("Value stuck"), battery_low: N("Battery low"), quiet: N("Gone quiet"), signal_weak: N("Weaker signal"), look: N("Needs a look there") };
const URGENT_THERE = ["missing", "switched_off", "not_back", "value_wrong", "stuck"];
const mark = (kind) => `<i class="mark ${kind}" aria-hidden="true"></i>`;
// What a check of the rules can say of a rule. The keys are those of conflicts.py.
const CONFLICTS = {
  never: N("Never holds in the next 12 months: its days and times never come together."),
  never_exception: N("Never holds in the next 12 months: whenever it could, one of its exceptions stands in the way."),
  at_once: N("Can never hold: {entity} would have to be two things at once."),
  always: N("Holds all the time in the next 12 months, so with this rule a device never comes back on duty."),
  wait: N("Never goes off duty in the next 12 months: the rule holds for {time} at most, and its wait is not over by then."),
  follower: N("Follows {name}, and has a part of the rule of {name} as well. That part adds nothing."),
  shared: N("Goes off duty when {entity} is off. That is the switch of {name}, which must stay on."),
  turns_on: N("The automation “{automation}” turns {entity} on at {time}, when this rule needs it off."),
  turns_off: N("The automation “{automation}” can switch {entity} off, and this device must stay on."),
  unloads_switch: N("While {name} is off duty, Off Duty can unload the integration of {entity}. That is the switch of this device, and then nobody sees whether it is on."),
  unloads_spare: N("While {name} is off duty, Off Duty can unload the integration of {entity}. That is the spare for this device, and then it cannot be turned on."),
};
const CHECK_FAILED = {
  busy: N("Another check is still running. Try again in a moment."),
  too_slow: PAST_FAILED.too_slow,
  check_failed: N("The rules could not be checked. The Home Assistant log says why."),
};
// What the what-if clock says of a device, by the word the server gives for it (what_if.py). Of the ones its rule decides about, the rule is shown.
const WHAT_IF = {
  hand: N("Set by hand"),
  seen: N("Set by hand until it is seen again"),
  holiday: N("Holiday mode"),
  planned: N("Off duty once"),
  mode: N("A mode is on"),
  woken: N("Woken by hand"),
  paused: N("Off Duty is paused"),
  trial: N("Its rule is on trial"),
  wait: N("Its wait is not over then"),
  problem: N("Its rule does not work"),
};
const WHAT_IF_FAILED = {
  busy: CHECK_FAILED.busy,
  too_slow: PAST_FAILED.too_slow,
  what_if_past: N("That is over. Choose a later time."),
  what_if_far: N("That is too far away. Choose a time within a year from now."),
  what_if_time: N("Choose a date and a time."),
  what_if_failed: N("That could not be worked out. The Home Assistant log says why."),
};
// So many findings are shown at first.
const FINDINGS_SHOWN = 10;
// How many plugs, hubs and so on of "What your rules need" are shown before somebody asks for all of them.
const NEEDS_SHOWN = 10;
// The pictures of what is no device in that list, by the kind or by the domain of the entity.
const NEED_ICONS = { entry: "mdi:puzzle-outline", label: "mdi:label-outline", area: "mdi:sofa-outline", person: "mdi:account", zone: "mdi:map-marker", calendar: "mdi:calendar", script: "mdi:script-text", automation: "mdi:robot", sun: "mdi:white-balance-sunny", ...Object.fromEntries(ICONS) };
const MARKS = { off: mark(""), waking: mark("wait"), on: mark("on"), must: mark("good"), warn: mark("warn"), bad: mark("bad") };

const STYLE = `
:host { display: block; height: 100%; color: var(--primary-text-color); background: var(--primary-background-color);
  font: 14px/1.45 var(--ha-font-family-body, Roboto, sans-serif);
  --line: var(--divider-color); --muted: var(--secondary-text-color); --chip: var(--secondary-background-color);
  --accent: var(--primary-color); --warn: var(--warning-color, #ffa600); --bad: var(--error-color, #db4437); --good: var(--success-color, #43a047);
  --edge: var(--ha-color-border-neutral-normal, color-mix(in srgb, var(--primary-text-color) 48%, transparent)); --ticked: var(--ha-color-fill-primary-loud-resting, var(--primary-color)); --badtext: color-mix(in srgb, var(--bad) 78%, var(--primary-text-color));
  --tint: color-mix(in srgb, var(--accent) 14%, var(--card-background-color));
  --field: var(--ha-color-form-background, var(--input-fill-color, var(--secondary-background-color)));
  -webkit-tap-highlight-color: transparent; }
* { box-sizing: border-box; }
button, input, select { font: inherit; color: inherit; }
/* Boxes to tick, round ones, and switches for what is on or off: as Home Assistant draws its own. */
input:is([type=checkbox], [type=radio]) { appearance: none; -webkit-appearance: none; position: relative; flex: none; width: 20px; height: 20px; margin: 0; border: 2px solid var(--edge); border-radius: 4px; background: none; cursor: pointer; }
input[type=radio] { border-radius: 50%; }
input:is([type=checkbox], [type=radio])::before { content: ""; position: absolute; inset: 0; opacity: 0; }
input[type=checkbox]:is(:checked, :indeterminate) { border-color: var(--ticked); background: var(--ticked); }
input[type=checkbox]:not([role=switch])::before { background: var(--text-primary-color, #fff); clip-path: polygon(14% 50%, 24% 40%, 41% 57%, 76% 22%, 86% 32%, 41% 77%); }
input[type=checkbox]:not([role=switch]):indeterminate::before { clip-path: polygon(18% 43%, 82% 43%, 82% 57%, 18% 57%); }
input:is(:checked, :indeterminate)::before { opacity: 1; }
input[type=radio]:checked { border-color: var(--accent); background: var(--tint); } input[type=radio]::before { inset: 3px; border-radius: 50%; background: var(--accent); }
input[role=switch] { width: 48px; height: 24px; border-width: 1px; border-radius: 12px; background: var(--field); }
input[role=switch]::before { inset: auto; top: 2px; inset-inline-start: 2px; width: 18px; height: 18px; border-radius: 50%; background: var(--muted); opacity: 1; }
input[role=switch]:checked { border-color: var(--accent); background: var(--tint); } input[role=switch]:checked::before { inset-inline-start: 26px; background: var(--accent); }
input:is([type=checkbox], [type=radio]):focus-visible { outline-offset: 2px; } input:is([type=checkbox], [type=radio]):disabled { opacity: .5; cursor: default; }
@media (prefers-reduced-motion: no-preference) { input[role=switch]::before { transition: inset-inline-start 140ms cubic-bezier(.22, 1, .36, 1); } }
@media (forced-colors: active) { input:is([type=checkbox], [type=radio]) { appearance: auto; -webkit-appearance: auto; } input:is([type=checkbox], [type=radio])::before { content: none; } }
/* Controls answer at once, and a long press does not select their text. */
button, select, summary, label, .picks [role=option] { touch-action: manipulation; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.app { height: 100vh; height: 100dvh; display: flex; flex-direction: column; padding: var(--safe-area-inset-top, 0) var(--safe-area-inset-right, 0) 0 var(--safe-area-inset-left, 0); }
header { background: var(--app-header-background-color, var(--card-background-color)); color: var(--app-header-text-color, var(--primary-text-color)); }
.bar { display: flex; align-items: center; gap: 8px; min-height: var(--header-height, 56px); padding: 4px 16px; }
.bar h1 { flex: 1; margin: 0; font-size: 20px; font-weight: 400; }
.bar .ro { flex: none; color: var(--muted); } .tl .who .still { font-size: 14px; overflow-wrap: anywhere; }
.menu { display: grid; place-items: center; width: 44px; height: 44px; margin-inline: -12px; border: 0; border-radius: 50%; background: none; cursor: pointer; }
.tabs { display: flex; border-bottom: 1px solid var(--line); background: var(--card-background-color); color: var(--primary-text-color); }
.tab { min-height: 44px; padding: 0 16px; border: 0; border-bottom: 2px solid transparent; background: none; font-weight: 500; cursor: pointer; }
.tab[aria-selected=true] { color: var(--accent); border-color: var(--accent); }
/* Four tabs in a long language on a small phone. With large text they take two lines. */
.tabs { flex-wrap: wrap; }
@media (max-width: 380px) { .tab { padding: 0 8px; } }
@media (max-width: 340px) { .tab { padding: 0 4px; } }
.scroll { flex: 1; overflow: auto; overscroll-behavior: contain; }
.page { max-width: 980px; margin: 0 auto; padding: 16px 16px calc(32px + var(--safe-area-inset-bottom, 0px)); display: grid; gap: 16px; }
/* Undo: after a rule is deleted. Over the page, at the bottom, in the colours of Home Assistant's own toast: the page's, swapped. */
.app { position: relative; }
.undos { position: absolute; z-index: 2; inset-inline: 0; bottom: calc(16px + var(--chosen, 0px) + var(--safe-area-inset-bottom, 0px)); display: grid; justify-items: center; gap: 8px; padding-inline: 16px; pointer-events: none; }
.undo { display: flex; align-items: center; gap: 16px; width: min(420px, 100%); min-height: 48px; padding-block: 6px; padding-inline: 16px 8px; border-radius: 8px; background: var(--primary-text-color); color: var(--card-background-color); box-shadow: 0 2px 12px rgba(0, 0, 0, .25); pointer-events: auto; }
.undo span { flex: 1; min-width: 0; padding-block: 4px; overflow-wrap: anywhere; } .undo .btn { flex: none; color: inherit; text-decoration: underline; text-underline-offset: 3px; } .undo .btn:focus-visible { outline-color: currentColor; }
/* Several devices at once: a box to tick in front of each device, one for all of a list, and under the page what to do
   with the chosen ones. That bar takes its own room, so it covers no device, and the undo bars stay above it (--chosen). */
.choose { display: grid; flex: none; place-items: center; align-self: stretch; width: 44px; min-height: 44px; margin-inline-end: -12px; cursor: pointer; }
.every { display: flex; align-items: center; gap: 20px; min-height: 44px; padding-inline: 12px 16px; border-top: 1px solid var(--line); color: var(--muted); cursor: pointer; overflow-wrap: anywhere; }
.chosen { flex: none; display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 4px 8px; width: min(948px, calc(100% - 32px)); margin: 8px auto calc(8px + var(--safe-area-inset-bottom, 0px)); padding-block: 8px; padding-inline: 16px 8px; border: 1px solid var(--line); border-radius: 12px; background: var(--card-background-color); box-shadow: 0 2px 12px rgba(0, 0, 0, .25); }
.body > .set:first-child { padding-top: 0; }
.chosen [role=status] { flex: 1 1 100px; min-width: 0; font-weight: 500; overflow-wrap: anywhere; }
.card { background: var(--card-background-color); border: 1px solid var(--line); border-radius: var(--ha-card-border-radius, 12px); overflow: hidden; scroll-margin-top: 16px; }
.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; padding: 16px 16px 12px; }
.head h2 { margin: 0; font-size: 20px; font-weight: 400; }
.sub, small { color: var(--muted); font-size: 12px; }
.lead { padding: 16px; }
.lead h2 { margin: 0 0 4px; font-size: 20px; font-weight: 400; text-wrap: balance; }
.lead p { margin: 0; max-width: 70ch; color: var(--muted); overflow-wrap: anywhere; }
/* The figures at the top: numbers side by side, under each other when there is no room. Each has a line at its end and
   under it, and the ones at the edge are cut off: so the lines are right however the numbers wrap. */
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); border-top: 1px solid var(--line); overflow: hidden; }
.card > .stats:first-child { border-top: 0; }
.stats > div { min-width: 0; margin: 0; margin-inline-end: -1px; margin-bottom: -1px; padding: 14px 16px; border-inline-end: 1px solid var(--line); border-bottom: 1px solid var(--line); }
@media (max-width: 480px) { .stats > div:last-child:nth-child(odd) { grid-column: 1 / -1; } }
.stats b { display: block; font-size: 26px; font-weight: 400; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; } .stats b.bad { color: var(--bad); }
.stats small { display: block; overflow-wrap: anywhere; }
.judged { overflow-wrap: anywhere; }
.whole { margin: 0; padding: 10px 16px; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
/* As More options in the editor, but quieter: it explains, it sets nothing. */
.nrg { display: grid; grid-template-columns: minmax(90px, 220px) minmax(0, 1fr) auto; gap: 10px 12px; align-items: center; padding: 4px 16px 16px; font-size: 13px; font-variant-numeric: tabular-nums; }
.nrg .who { min-width: 0; overflow-wrap: anywhere; } .nrg .who b { display: block; font-weight: 500; } .nrg .who small { display: block; } .nrg .lane { margin: 0; } .nrg .lane i { inset-inline-start: 0; } .nrg .kwh { white-space: nowrap; text-align: end; }
#energy .foot { justify-content: flex-start; flex-wrap: wrap; } #energy .foot .btn { order: 1; } .counted ul { margin: 0; padding: 0 16px 12px 36px; max-width: 70ch; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
@media (max-width: 480px) { .nrg { grid-template-columns: minmax(0, 1fr) auto; } .nrg .who { grid-column: 1 / -1; margin-bottom: -6px; } }
.counted { border-top: 1px solid var(--line); } .counted summary { display: flex; align-items: center; min-height: 44px; padding-inline: 16px; color: var(--muted); } .counted p { margin: 0; padding: 0 16px 12px; max-width: 70ch; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
/* The forecast of a battery in the editor, and the curve it comes from. */
.fore { margin: 0; } .fore b { color: var(--primary-text-color); font-weight: 500; }
.counted.fold { border: 0; margin-bottom: 8px; } .counted.fold summary { padding-inline: 0; } .counted.fold p { padding-inline: 0; }
.fell { display: block; width: 100%; height: 60px; margin: 4px 0 8px; fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; } .fell:dir(rtl) { transform: scaleX(-1); }
.fell * { vector-effect: non-scaling-stroke; } .fell line { stroke: var(--warn); stroke-width: 1; stroke-dasharray: 4 4; }
/* A device: tap it to change its rule, and one button for what it needs now. */
.row { display: flex; align-items: center; border-top: 1px solid var(--line); }
.open { display: flex; flex: 1; gap: 12px; align-items: center; min-width: 0; padding-block: 12px; padding-inline: 16px 4px; border: 0; background: none; text-align: start; cursor: pointer; }
.open > span:last-child { min-width: 0; }
.ico { display: grid; flex: none; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--chip); color: var(--muted); --mdc-icon-size: 20px; }
.row b { display: block; font-weight: 400; overflow-wrap: anywhere; }
.row small { display: block; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.row > .btn, .side > .btn { flex: none; min-height: 44px; margin-inline-end: 4px; }
/* Two buttons: on a narrow screen they go below the text, not beside it. */
.row.two { flex-wrap: wrap; justify-content: flex-end; } .row.two > .open, .row.two > .what { flex: 1 1 220px; } .row.two > .btn { margin-block: 6px; }
/* A cause that several devices share: not a device, so nothing to open. Its devices are below it, set in. */
.what { display: flex; flex: 1; gap: 12px; align-items: center; min-width: 0; padding-block: 12px; padding-inline: 16px 4px; } .what > span:last-child { min-width: 0; }
.behind { margin-inline-start: 16px; border-inline-start: 2px solid var(--bad); }
/* What another house says: set in, and with nothing to press but the way there. */
.there { margin-inline-start: 16px; border-inline-start: 2px solid var(--line); } .there > p { margin: 0; padding: 8px 16px; color: var(--muted); overflow-wrap: anywhere; } .there .what { padding-block: 8px; } .there a.btn { margin: 4px; min-height: 44px; text-decoration: none; }
/* Uptime of a must-stay-on device: the figure beside the row, and a bar for each of the last 30 days under its text.
   The figure and the button stay together: on a narrow screen both go below the text. */
.side { display: flex; flex: none; align-items: center; max-width: 100%; } .side > .btn { margin-block: 6px; }
.pct { flex: none; margin-inline: 4px 12px; text-align: end; font-variant-numeric: tabular-nums; } .row .pct small { color: var(--muted); white-space: nowrap; }
.days { display: flex; gap: 2px; max-width: 208px; margin-top: 4px; } .days i { flex: 1 1 5px; height: 14px; border-radius: 1px; background: var(--good); } .days i.b { background: var(--bad); } .days i.n { background: var(--line); }
.row > .btn.soft { max-width: 42%; margin-inline-end: 12px; padding-block: 6px; color: var(--accent); white-space: normal; }
.row.bad .ico { background: var(--bad); color: #fff; } .bad small, small.bad, .wakes small.bad { color: var(--badtext); }
/* The menu of a row, see _pinMenu: dots in place of the icon under the mouse, and a button in Pinned. */
.dots { display: none; } .pins > .menu { flex: none; margin: 0; color: var(--muted); }
/* With one button more, the buttons go below the text as soon as that gets narrow. */
.row:has(> .pins) { flex-wrap: wrap; justify-content: flex-end; } .row:has(> .pins) > .open { flex: 1 1 200px; } .side.pins { flex: 0 1 auto; flex-wrap: wrap; justify-content: flex-end; } .pins > .btn.soft { max-width: 100%; padding-block: 6px; color: var(--accent); white-space: normal; }
 .row.chosenrow { background: color-mix(in srgb, currentColor 8%, transparent); }
@media (hover: hover) and (pointer: fine) { .row:hover .ico:has(> .dots) > ha-icon { display: none; } .row:hover .dots { display: grid; place-items: center; width: 44px; height: 44px; margin: -4px; border-radius: 50%; } .dots:hover { background: color-mix(in srgb, currentColor 14%, transparent); } }
.acting { min-width: 200px; max-width: min(320px, calc(100vw - 16px)); z-index: 5; } .acting button { display: flex; gap: 16px; align-items: center; width: 100%; min-height: 48px; padding: 7px 14px; border: 0; border-radius: 4px; background: none; text-align: start; cursor: pointer; }
.acting ha-icon { flex: none; color: var(--muted); } .acting span { min-width: 0; overflow-wrap: anywhere; } .acting small { display: block; } .acting button:is(:hover, :focus-visible) { background: color-mix(in srgb, currentColor 10%, transparent); } .acting button:focus-visible { outline-offset: -2px; }
.count { color: var(--muted); font-weight: 400; }
.when { flex: none; max-width: 34%; margin-inline: 4px 16px; color: var(--muted); font-size: 13px; text-align: end; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
/* The state of a section: a ring is off, half is waking up, filled is on. */
.mark { display: inline-block; width: 10px; height: 10px; margin-inline-end: 8px; border: 2px solid var(--mark, var(--muted)); border-radius: 50%; }
.mark.on, .mark.good, .mark.warn, .mark.bad { background: var(--mark, var(--muted)); }
.mark.wait { background: linear-gradient(to top, var(--muted) 50%, transparent 50%); }
.mark.good { --mark: var(--good); } .mark.warn { --mark: var(--warn); } .mark.bad { --mark: var(--bad); }
summary { cursor: pointer; list-style: none; } summary::-webkit-details-marker { display: none; }
summary .head { align-items: center; } summary ha-icon { margin-inline-start: auto; color: var(--muted); } [open] > summary ha-icon { transform: rotate(180deg); }
.cols, .col { display: grid; gap: 16px; align-content: start; min-width: 0; }
.cols { grid-template-columns: repeat(var(--n, 1), minmax(0, 1fr)); }
.app[data-wide] :is(.page, .finder) { max-width: 1600px; }
summary .head > :first-child { min-width: 0; overflow-wrap: anywhere; } summary .head { flex-wrap: nowrap; } summary .head > ha-icon { flex: none; } summary .lead { padding: 16px; } details:not([open]) > summary .head { padding-bottom: 16px; }
/* Moving the sections: each is a tile, in the columns there are. */
.places { align-items: stretch; } .places .col { min-height: 72px; padding: 8px; gap: 8px; border: 1px dashed var(--edge); border-radius: var(--ha-card-border-radius, 12px); }
.tile { display: flex; align-items: center; gap: 4px; min-height: 56px; padding-inline-end: 4px; } .tile b { flex: 1; min-width: 0; font-weight: 400; overflow-wrap: anywhere; } .tile .moves { display: flex; flex: none; }
.tile .menu { width: 36px; margin: 0; } .tile .menu[aria-disabled] { opacity: .35; cursor: default; } .tile .menu:dir(rtl) ha-icon[icon*=left], .tile .menu:dir(rtl) ha-icon[icon*=right] { transform: scaleX(-1); }
.grip { display: grid; flex: none; place-items: center; width: 44px; height: 44px; color: var(--muted); cursor: grab; touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.tile.lifted { position: relative; z-index: 1; box-shadow: 0 4px 12px rgb(0 0 0 / .3); cursor: grabbing; } .tile.lifted .grip { cursor: grabbing; }
@media (hover: hover) and (pointer: fine) { .tile { cursor: grab; user-select: none; -webkit-user-select: none; } }
.heard { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.banner { display: flex; flex-wrap: wrap; gap: 0 8px; align-items: center; padding-block: 8px; padding-inline: 16px 4px; border-radius: var(--ha-card-border-radius, 12px); background: color-mix(in srgb, var(--accent) 14%, var(--card-background-color)); }
.body > .banner { margin-bottom: 8px; } .banner.care { padding-block: 12px; padding-inline-end: 16px; background: color-mix(in srgb, var(--warn) 16%, var(--card-background-color)); }
.banner > span:first-child { flex: 1 1 170px; min-width: 0; overflow-wrap: anywhere; } .banner b { display: block; font-weight: 500; } .banner a, .goes { color: var(--primary-color); } .banner .end { margin-inline-start: auto; }
.big { padding: 28px 20px; text-align: center; } .big h2 { margin: 0 0 8px; font-size: 20px; font-weight: 400; } .big p { max-width: 60ch; margin: 0 auto 12px; color: var(--muted); overflow-wrap: anywhere; }
.end { display: flex; gap: 4px; align-items: center; justify-content: flex-end; }
.finder { max-width: 980px; margin: 0 auto; padding: 16px 16px 0; }
.seek { display: flex; flex-wrap: wrap; gap: 8px; } .seek[hidden] { display: none; } .seek .btn { flex: none; margin-inline-start: auto; } .finder .field.search { flex: 1 1 180px; width: auto; min-width: 0; margin: 0; min-height: 40px; } .finder .filter { flex-wrap: wrap; align-items: center; margin-top: 8px; } .finder select.field { flex: 0 1 auto; min-width: 0; min-height: 36px; border: 1px solid var(--line); border-radius: 10px; background-color: var(--card-background-color); font-weight: 500; }
.finder .filter .btn { margin-inline-start: 0; border: 0; background: none; color: var(--accent); } .finder .filter .ends { display: flex; flex-wrap: wrap; margin-inline-start: auto; } .finder .filter > .btn { margin-inline-start: auto; } .finder .filter .btn[disabled] { cursor: default; }
@media (max-width: 720px) { .finder select.field { flex: 1 1 130px; } }
.shown { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; margin-top: 8px; padding-inline-start: 4px; color: var(--muted); } .shown span { overflow-wrap: anywhere; }
.filter { display: flex; gap: 8px; } .filter button { min-height: 36px; padding: 0 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--card-background-color); font-weight: 500; cursor: pointer; }
.filter [aria-pressed=true] { border-color: var(--accent); background: var(--tint); }
.btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; padding: 0 12px; border: 0; border-radius: 22px; background: none; color: var(--accent); font-weight: 500; cursor: pointer; white-space: nowrap; }
.btn.fill { padding: 0 20px; background: var(--accent); color: var(--text-primary-color, #fff); }
.learned { margin: 0 0 12px; } p.learned { margin-top: -4px; }
.seen { margin: -4px 0 12px; color: var(--muted); overflow-wrap: anywhere; }
/* Show why: the outages of a suggested device against its plug. Time runs the way the text does. */
.menu.fold { flex: none; margin: 0; color: var(--muted); } .menu.fold[aria-expanded=true] ha-icon { transform: rotate(180deg); }
.why { padding-block: 0 14px; padding-inline: 64px 16px; font-size: 13px; } .body .why { padding: 0; margin: -4px 0 14px; }
.lanes { display: grid; gap: 2px; } .lanes > span { overflow-wrap: anywhere; } .lanes .ax { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 11px; }
.lane { position: relative; height: 14px; margin-bottom: 6px; border-radius: 4px; overflow: hidden; background: var(--chip); }
.lane i, .lane u { position: absolute; inset-block: 0; } .lane u { border-inline-start: 1px solid color-mix(in srgb, var(--muted) 30%, transparent); }
.lane i { min-width: 2px; background: var(--muted); } .lane.to i { background: color-mix(in srgb, var(--accent) 60%, transparent); }
/* What happens next, in the editor. Its text has room for two lines, so nothing jumps while somebody types. */
.next { margin-bottom: 12px; font-size: 13px; } .next > b { display: block; margin-bottom: 6px; font-size: 14px; font-weight: 500; } .next .lane { margin-bottom: 2px; }
.next small { display: block; min-height: 2.9em; margin-top: 6px; overflow-wrap: anywhere; } .lane.to i.may { background: repeating-linear-gradient(135deg, color-mix(in srgb, var(--accent) 60%, transparent) 0 2px, transparent 2px 6px); }
/* Why is it on duty: a line for each condition of the saved rule, and what goes before the rule. */
.whynot { margin-bottom: 12px; border-block: 1px solid var(--line); } .whynot + [data-main] { margin-top: 0; } .whynot summary > span { min-width: 0; overflow-wrap: anywhere; }
.reads { display: grid; gap: 8px; padding-bottom: 12px; font-size: 13px; } .whynot .reads p { margin: 0; overflow-wrap: anywhere; } .reads b { color: var(--primary-text-color); font-weight: 500; }
.read, .reads .over { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 8px; align-items: start; --mdc-icon-size: 20px; } .read > span { overflow-wrap: anywhere; } .read small { display: block; }
.reads ha-icon { color: var(--muted); } .read.holds > ha-icon { color: var(--good); } .read.broken > ha-icon { color: var(--warn); } .reads .also { padding-inline-start: 28px; }
/* Test on the past: the rule above, what the device did below. Coloured is off, an empty stretch is time nobody knows about. */
.past { margin-bottom: 12px; font-size: 13px; } .past .lanes { margin-top: 8px; } .past p { margin: 6px 0 0; overflow-wrap: anywhere; } .past .btn { max-width: 100%; white-space: normal; }
.lane.was { background: none; box-shadow: inset 0 0 0 1px var(--line); } .lane.was i { min-width: 0; } .lane.was i.k1 { background: var(--chip); }
.lane.was i.k2 { min-width: 1px; background: color-mix(in srgb, var(--accent) 60%, transparent); } .lane.was.real i.k2 { background: var(--muted); }
.lane.was i.k3 { background: repeating-linear-gradient(135deg, color-mix(in srgb, var(--accent) 60%, transparent) 0 2px, transparent 2px 6px); } .lane.was u { z-index: 1; }
/* 30 days or a year: a column for each day or week. */
.head .filter { flex-wrap: wrap; margin-inline-start: auto; align-self: center; }
/* The what-if clock: a day and a time, and what each device does then. */
.asks { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 16px 16px; } .asks .field { flex: 1 1 130px; max-width: 200px; min-width: 0; } .asks .btn { min-height: 44px; }
.then p { margin: 0; padding: 0 16px 12px; max-width: 70ch; overflow-wrap: anywhere; } .then p.about { padding-top: 12px; border-top: 1px solid var(--line); color: var(--muted); font-size: 13px; } .then p > .btn { display: block; margin-inline-start: -12px; }
.then .counted summary { color: inherit; font-weight: 500; } .then .count { margin-inline-start: 6px; }
/* What the rules need: a fold for each plug, hub and so on, with who uses it. */
.needs summary { gap: 12px; padding-block: 8px; color: inherit; } .needs summary b { display: block; font-weight: 400; overflow-wrap: anywhere; } .needs summary small { display: block; color: var(--muted); overflow-wrap: anywhere; } .needs .need { flex: 1; min-width: 0; } .needs summary .ico ha-icon { margin: 0; transform: none; } .needs .count { flex: none; margin: 0; }
.needs .row .open { padding-inline: 32px 16px; }
.sure { margin: 8px 0 0; color: var(--muted); overflow-wrap: anywhere; } .sure .chip { display: inline-block; margin-inline-end: 6px; color: var(--primary-text-color); vertical-align: middle; }
.sure .chip.very { background: color-mix(in srgb, var(--good) 25%, transparent); }
.spark { position: relative; display: flex; align-items: flex-end; gap: 3px; width: max-content; height: 36px; margin-top: 8px; }
.spark i { width: 10px; min-height: 2px; border-radius: 2px 2px 0 0; background: color-mix(in srgb, var(--accent) 55%, transparent); } .spark i.in { background: color-mix(in srgb, var(--muted) 40%, transparent); }
.spark u { position: absolute; inset-inline: -4px; border-top: 1px dashed var(--muted); }
.btn.soft { padding: 0 20px; background: color-mix(in srgb, var(--accent) 14%, transparent); }
.btn.danger { color: var(--bad); }
.btn:is([disabled], [aria-disabled]) { opacity: .5; cursor: default; }
small, .lead p, .big p, .body p { text-wrap: pretty; }
.btn, .row, .entry, summary, .menu, .pick, .tab { transition: background-color 140ms cubic-bezier(.22, 1, .36, 1); }
@media (hover: hover) and (pointer: fine) { .tl .who button:hover { color: var(--accent); } .btn:not(.fill):hover, summary:hover, .menu:hover, .pick:hover, .sections nav button:not([aria-current]):hover, .cal button:not(:disabled, [aria-pressed=true]):hover { background: color-mix(in srgb, currentColor 8%, transparent); } select.field:not(:disabled):hover { background-color: var(--ha-color-form-background-hover, color-mix(in srgb, currentColor 8%, var(--field))); } .btn.fill:hover { filter: brightness(1.08); }
  /* A row lights up as one, from edge to edge, with its button and what is opened under it. The button shows itself on top of that. */
  .row:has(> .open:not(.still)):hover, .entry:hover { background: color-mix(in srgb, currentColor 5%, transparent); } .entry > .row:hover { background: none; } }
.btn:not(.fill, [disabled]):active, .row:has(> .open:not(.still):active), summary:active, .menu:active, .pick:active, .tab:active { background: color-mix(in srgb, currentColor 14%, transparent); }
.open.still { cursor: default; }
.btn.fill:not([disabled]):active { filter: brightness(.88); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.btn.fill:focus-visible { outline-offset: 2px; }
#title { outline: none; }
.empty { padding: 0 16px 16px; color: var(--muted); overflow-wrap: anywhere; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 12px 16px; border-top: 1px solid var(--line); text-align: start; vertical-align: top; overflow-wrap: anywhere; }
th { color: var(--muted); font-size: 13px; font-weight: 500; }
td:first-child { white-space: nowrap; font-variant-numeric: tabular-nums; }
td:nth-child(3) { overflow-wrap: normal; }
.day, .time { display: none; }
tr.bad td:nth-child(n+3) { color: var(--badtext); }
.set { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 12px 16px; }
.set b { font-weight: 400; }
.set small { display: block; max-width: 60ch; overflow-wrap: anywhere; }
/* As wide as the settings of Home Assistant itself. */
.settings { display: grid; gap: 24px; width: 100%; max-width: 720px; margin: 0 auto; }
.sections { container-type: inline-size; } .sections > div { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 24px; align-items: start; }
.sections nav { position: sticky; top: 16px; display: grid; gap: 2px; max-height: calc(100dvh - 160px); padding: 8px; overflow-y: auto; border: 1px solid var(--line); border-radius: var(--ha-card-border-radius, 12px); background: var(--card-background-color); }
.sections nav button { min-height: 40px; padding: 8px 12px; border: 0; border-radius: 8px; background: none; font-weight: 500; text-align: start; overflow-wrap: anywhere; cursor: pointer; }
.sections nav button[aria-current] { background: var(--tint); color: var(--accent); }
.sections section:focus { outline: none; } .sections section:focus-visible { outline: 2px solid var(--accent); }
/* No room beside the page: one row above it, that scrolls sideways and stays in view. */
@container (max-width: 819px) {
  .sections > div { grid-template-columns: minmax(0, 1fr); gap: 16px; } .sections .settings { max-width: 720px; }
  .sections nav { z-index: 2; top: 0; display: flex; gap: 8px; margin: -16px calc(-1 * var(--pad, 16px)) 0; padding: 10px var(--pad, 16px); overflow: auto hidden; scrollbar-width: none; border: 0; border-bottom: 1px solid var(--line); border-radius: 0; background: var(--primary-background-color); }
  .sections nav button { flex: none; min-height: 36px; padding: 0 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--card-background-color); white-space: nowrap; } .sections nav button[aria-current] { border-color: var(--accent); }
}
/* A place for alerts: its name with the last test, the button for one, and the cross. */
.set.place { grid-template-columns: minmax(0, 1fr) auto auto; } .set.place > .btn { margin-inline-end: -8px; }
.set.one { grid-template-columns: minmax(0, 1fr); } .set .menu { margin-block: -8px; margin-inline-end: -8px; color: var(--muted); }
.settings > * { min-width: 0; } .set b { overflow-wrap: anywhere; }
/* In reach wherever somebody is on the page, and only there when something changed. */
.unsaved { position: sticky; bottom: calc(8px + var(--safe-area-inset-bottom, 0px)); z-index: 1; display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 4px 8px; padding-block: 8px; padding-inline: 16px 8px; border: 1px solid var(--line); border-radius: 12px; background: var(--card-background-color); box-shadow: 0 2px 12px rgba(0, 0, 0, .25); }
.unsaved [role=status] { flex: 1 1 120px; min-width: 0; overflow-wrap: anywhere; }
.group { margin: 12px 0 4px; color: var(--muted); font-size: 13px; font-weight: 500; overflow-wrap: anywhere; }
.holiday label { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 12px; align-items: center; padding: 8px 0; overflow-wrap: anywhere; }
.others label, .autolist label { min-height: 44px; }
.autos { padding-block: 12px; border-top: 1px solid var(--line); } .autos > b { display: block; font-weight: 500; margin-bottom: 4px; overflow-wrap: anywhere; }
.wakes { padding-block: 12px; border-top: 1px solid var(--line); } .wakes b { font-weight: 500; overflow-wrap: anywhere; } .wakes.spare, .wakes.todo { border-top: 0; } .wakes.todo { padding-top: 0; } .wakes.spare b { font-weight: 400; } .wakes .field { display: block; width: 100%; margin: 8px 0; }
textarea.field.note { box-sizing: border-box; min-height: 60px; max-height: 40dvh; padding: 8px 12px; resize: vertical; font: inherit; font-size: 14px; overflow-wrap: anywhere; }
.row small.about { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
/* The outages of a device, with a field below the one that is being written about. */
.outage + .outage { border-top: 1px solid var(--line); } .body .outage > .writes { flex: 1 1 100%; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; } .writes .field { flex: 1 1 100%; }
.common { margin-bottom: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--line); } .common b { display: block; margin-top: 8px; font-weight: 500; overflow-wrap: anywhere; } .common b:first-child { margin-top: 0; } .common small { display: block; color: var(--muted); overflow-wrap: anywhere; }
/* When they began: a bar for each hour of the day, those of the pattern in the accent colour. */
.byhour { display: block; max-width: 340px; margin: 8px 0; } .byhour > span { display: flex; align-items: flex-end; gap: 2px; height: 36px; border-bottom: 1px solid var(--line); } .byhour i { flex: 1; border-radius: 2px 2px 0 0; background: color-mix(in srgb, var(--muted) 40%, transparent); } .byhour i.in { background: var(--accent); } .byhour > small { display: flex; justify-content: space-between; }
/* The uptime of each month: what it was, and at the end the figure. */
.month { display: flex; justify-content: space-between; gap: 12px; padding-block: 8px; } .month + .month { border-top: 1px solid var(--line); } .month > div { min-width: 0; } .month b { display: block; font-weight: 400; } .month.all b { font-weight: 500; } .month small { display: block; color: var(--muted); overflow-wrap: anywhere; } .month > span { flex: none; font-variant-numeric: tabular-nums; } .month.all > span { font-weight: 500; } .months-foot { margin: 0 0 8px; }
.set small.found { color: var(--primary-text-color); }
.set small.about, td small.about { display: block; overflow-wrap: anywhere; white-space: pre-line; } td .noted { display: flex; flex-direction: row-reverse; align-items: flex-start; justify-content: space-between; gap: 8px; } td .noted > .btn { margin-block: -8px; flex: none; } td .noted > span { min-width: 0; }
.tidy h3 { margin: 16px 0 0; font-size: 15px; font-weight: 500; }
/* The page of a device. On a wide screen always as high as there is room for, so it does not grow while the timeline and the log come. */
.device .body > section { padding-block: 4px 12px; border-bottom: 1px solid var(--line); } .device .body > section:is(:empty, :last-child) { padding: 0; border: 0; } .device .body > :is([data-part=state], [data-part=why], [data-part=outages], [data-part=months]) { padding-block: 0; } .device h3 { margin: 8px 0 4px; font-size: 15px; font-weight: 500; } .device h3:focus { outline: none; }
.device .row { padding: 0; } .device .row + .row, .device .row + [data-shared] { border-top: 1px solid var(--line); } .device .what { padding-inline: 0; } .device .row b { font-weight: 500; } .device [data-part=state] .btn { margin-inline-end: 0; }
.device .up { display: flex; flex-wrap: wrap; gap: 4px 16px; align-items: center; } .device .up .days { flex: 1 1 160px; margin: 0; } .device .up .pct { display: flex; gap: 6px; align-items: baseline; margin: 0; text-align: start; } .device .up .pct b { font-weight: 500; }
.device .rule small { display: block; } .device :is(.rule, .up, .row:not(.bad)) small { color: var(--muted); } .device .rule > * { font-weight: 500; overflow-wrap: anywhere; } .device .rule small { font-weight: 400; } .device section > :is(.options, .whynot) { margin: 0; border: 0; }
.tl.alone { padding: 0; } .tl.alone .lanes { grid-template-columns: minmax(0, 1fr); } .tl.alone .lane { margin-bottom: 4px; } .tl.alone .lanes .ax { display: flex; } .tl.alone small { color: var(--muted); font-size: 12px; } .device .tlkey { padding: 6px 0 0; } .device .tlnote { margin: 6px 0 0; padding: 0; font-size: 12px; }
/* The name of the device is the title: its lines do not say it again. */
.device th:nth-child(2):not([colspan]), .device td:nth-child(2) { display: none; } .device :is(th, td) { padding-inline: 0 12px; } .device .day { padding-inline: 0; }
/* What changes when an earlier rule is used again. */
h2 small.whose { display: block; overflow-wrap: anywhere; line-height: 1.4; } .change { padding-block: 8px; overflow-wrap: anywhere; } .change + .change { border-top: 1px solid var(--line); } .change b { display: block; font-weight: 500; } .change small { display: block; white-space: pre-line; } .change .filecode { margin: 4px 0; } .banner .act { display: block; margin-top: 4px; }
[data-part=rule] > .btn { margin-top: 12px; } .wakes small, .autos > small { display: block; color: var(--muted); overflow-wrap: anywhere; } .keep { padding: 12px 0; } .keep > .wakes { border-top: 0; padding: 0; } .keep .btn { max-width: 100%; height: auto; min-height: 40px; white-space: normal; text-align: start; } #savedsaid > .set b { overflow-wrap: anywhere; } .autos .field.search { margin: 8px 0 0; } .autolist { margin-bottom: 8px; } .autolist .btn { margin-top: 4px; }
.holiday b { display: block; font-weight: 400; }
/* The field goes below its label when large text leaves the label no room. */
.body .set { display: flex; flex-wrap: wrap; padding: 12px 0; } .body .set > div { flex: 1 1 10em; min-width: 0; }
/* The look of Home Assistant's own fields: filled, with a line under them. */
.field { min-height: 40px; padding: 4px 12px; border: 0; border-bottom: 1px solid var(--input-idle-line-color, var(--muted)); border-radius: 4px 4px 0 0; background-color: var(--field); color: var(--primary-text-color); font-size: 14px; max-width: 100%; }
select.field { appearance: none; -webkit-appearance: none; padding-inline-end: 36px; text-overflow: ellipsis; cursor: pointer;
  /* The arrow: two halves of a triangle, so that it follows the theme. */
  background-image: linear-gradient(45deg, transparent 50%, var(--muted) 50%), linear-gradient(-45deg, transparent 50%, var(--muted) 50%); background-size: 5px 5px; background-repeat: no-repeat; background-position: right 17px center, right 12px center; }
select.field:dir(rtl) { background-position: left 12px center, left 17px center; }
select.field.opened { background-color: var(--ha-color-form-background-hover, color-mix(in srgb, currentColor 8%, var(--field))); }
/* The list of a field (class Dropdown), as Home Assistant draws its own. */
.picks { position: fixed; inset: auto; margin: 0; padding: 4px; border: 1px solid var(--line); border-radius: var(--ha-border-radius-md, 8px); background: var(--card-background-color); color: var(--primary-text-color); overflow: hidden;
  box-shadow: var(--ha-box-shadow-m, 0 3px 6px -1px rgba(0, 0, 0, .1), 0 8px 16px -2px rgba(0, 0, 0, .15)); }
/* Never scrolled itself: _place reads here how much of the screen the notch and the home bar take. */
.picks { scroll-padding: var(--safe-area-inset-top, 0px) var(--safe-area-inset-right, 0px) var(--safe-area-inset-bottom, 0px) var(--safe-area-inset-left, 0px); }
.picks[data-open] { display: flex; flex-direction: column; }
.picks .field { flex: none; width: 100%; margin-bottom: 4px; }
.picks [role=listbox] { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; outline: none; }
.picks [role=option] { display: flex; flex-direction: column; justify-content: center; min-height: 40px; padding: 7px 14px; border-radius: 4px; line-height: 1.3; overflow-wrap: anywhere; cursor: pointer; }
.picks.long [role=option] { content-visibility: auto; contain-intrinsic-size: auto 48px; }
.picks [hidden] { display: none; }
.picks small { color: var(--muted); font-size: 12px; font-weight: 400; }
/* A little nearer to the text than the accent itself, which is hard to read on its own tint. */
.picks [aria-selected=true] { color: color-mix(in srgb, var(--accent) 75%, var(--primary-text-color)); font-weight: 500; background: color-mix(in srgb, var(--accent) 8%, transparent); }
.picks .at { background: color-mix(in srgb, currentColor 10%, transparent); } .picks [role=option]:not([aria-disabled]):active { background: color-mix(in srgb, currentColor 16%, transparent); } .picks.keys .at { outline: 2px solid var(--accent); outline-offset: -2px; }
.picks [aria-disabled=true] { opacity: .5; cursor: default; }
.picks .head { padding: 12px 14px 4px; color: var(--muted); font-size: 12px; font-weight: 500; overflow-wrap: anywhere; } .picks .none { color: var(--muted); } .picks .none:not(:empty) { padding: 12px 14px; }
@media (forced-colors: active) { .picks .at { outline: 2px solid; outline-offset: -2px; } }
input[type=number].field { width: 84px; } .field.host { width: 190px; }
textarea.field.code { flex: 1 1 100%; box-sizing: border-box; min-height: 76px; max-height: 50dvh; padding: 8px 12px; resize: vertical; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px; line-height: 1.5; color: inherit; overflow-wrap: anywhere; }
.unit { display: inline-flex; align-items: center; gap: 8px; max-width: 100%; color: var(--muted); }
.unit .field { min-width: 0; }
/* The number fields line up, whatever the length of the unit behind them. */
.settings .set > .unit { display: grid; grid-template-columns: 84px minmax(28px, auto); }
/* The weekly summary: on or off, the day and the time in one row. They go under the text when there is no room. */
.set.weekly { display: flex; flex-wrap: wrap; } .set.weekly > div { flex: 1 1 12em; min-width: 0; }
.set .day { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 8px; max-width: 100%; } .set .day select { max-width: 12em; }
.foot { display: flex; align-items: center; justify-content: flex-end; gap: 12px; padding: 12px 16px; border-top: 1px solid var(--line); }
.foot .sub { min-width: 0; overflow-wrap: anywhere; }
dialog { inset: var(--safe-area-inset-top, 0px) var(--safe-area-inset-right, 0px) var(--safe-area-inset-bottom, 0px) var(--safe-area-inset-left, 0px);
  width: min(600px, calc(100vw - 24px - var(--safe-area-inset-left, 0px) - var(--safe-area-inset-right, 0px))); max-height: calc(100dvh - 24px - var(--safe-area-inset-top, 0px) - var(--safe-area-inset-bottom, 0px)); padding: 0; border: 0; border-radius: var(--ha-dialog-border-radius, 24px); background: var(--card-background-color); color: var(--primary-text-color); }
dialog[open] { display: flex; } dialog.device { height: min(820px, 100dvh); }
dialog::backdrop { background: rgba(0, 0, 0, .5); }
dialog form { flex: 1; min-width: 0; display: flex; flex-direction: column; }
dialog h2 { margin: 0; padding: 20px 24px 8px; font-size: 20px; font-weight: 400; overflow-wrap: anywhere; }
.body { flex: 1; overflow: auto; overscroll-behavior: contain; padding: 0 24px 8px; }
.body p { margin: 0 0 12px; color: var(--muted); overflow-wrap: anywhere; }
.filecode { max-height: 40dvh; margin: 12px 0 8px; padding: 8px 12px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px; line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; }
.filecode.yaml { display: block; box-sizing: border-box; width: 100%; height: 40dvh; min-height: 120px; resize: vertical; background: none; color: var(--primary-text-color); } .body .seg + [data-yaml] { margin-top: 12px; }
/* The first time guide: which step this is, above its title. */
h2 .step { display: block; margin-bottom: 4px; color: var(--muted); font-size: 13px; font-weight: 400; }
.guide .holiday label { min-height: 44px; } .guide .holiday small { display: block; } .guide .holiday + p { margin-top: 12px; }
.holiday label.long { align-items: start; } .holiday label.long input { margin-top: 2px; }
.holiday label.long small { display: block; } .holiday label.long small + small { margin-top: 4px; }
.body .entity { margin-top: 12px; } .body code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px; color: var(--primary-text-color); }
.acts { display: flex; align-items: center; gap: 8px; padding: 12px 24px 16px; border-top: 1px solid var(--line); }
.acts .gap { flex: 1; }
fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
legend { padding: 4px 0; color: var(--muted); font-size: 13px; }
.opt { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 0 12px; }
.opt input[type=radio] { grid-area: 1 / 1; align-self: center; }
/* Holiday mode by itself: each way to start is a tick box, with its fields under it when it is ticked. */
.leaving { padding-bottom: 8px; } .leaving h3 { margin: 0 0 4px; font-size: 15px; font-weight: 500; } .leaving h3:focus { outline: none; } .leaving :is(.open, .what) { padding-inline: 0; } .leaving small { color: var(--muted); overflow-wrap: anywhere; } .leaving .bad small { color: var(--badtext); } .leaving + .holiday { border-top: 1px solid var(--line); }
.byitself { margin-top: 16px; } .byitself > p { margin: 12px 0 0; } .byitself h3 { margin: 0 0 4px; font-size: 15px; font-weight: 500; }
.byitself .opt > input[type=checkbox] { grid-area: 1 / 1; align-self: start; margin-top: 12px; }
.byitself .opt > label small { color: var(--muted); font-size: 13px; } .byitself .why:not(:empty) { margin-top: 4px; } .byitself .together { white-space: nowrap; } .byitself small { overflow-wrap: anywhere; }
.byitself .who { display: flex; flex-wrap: wrap; gap: 0 16px; flex-basis: 100%; } .byitself .who .tick { min-width: 0; } .byitself .tick input { flex: none; }
/* The label lies under the radio button too, so the whole line can be tapped. */
.opt > label { grid-area: 1 / 1 / 2 / -1; padding: 12px 0; padding-inline-start: 32px; }
.opt .more { padding: 0 0 12px; } .body .set > .hours { flex: 1 1 100%; } .hours > .unit { display: flex; flex-wrap: wrap; margin-bottom: 8px; } .hours .menu { margin-inline-end: 0; } .hours > .btn { max-width: 100%; height: auto; min-height: 40px; white-space: normal; text-align: start; } .moment { flex-wrap: wrap; flex-basis: 100%; } .moment > span { min-width: 3em; } @media (max-width: 480px) { .moment > span { flex-basis: 100%; } }
.plans { padding: 12px 0 0; border-top: 1px solid var(--line); } .opt small { display: block; font-weight: 400; } .opt .more small { flex-basis: 100%; }
/* Only the chosen rule shows its fields: all of them at once hide which one is chosen. */
.opt:not(:has(> input:checked)) > .more { display: none; } .limits { padding: 0 0 12px; } .more.limits > .wide { flex-basis: 100%; } .limits .field[type=number] { width: 92px; }
.more { grid-column: 2; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; min-width: 0; padding-top: 6px; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
[hidden] { display: none !important; }
.top { display: flex; gap: 8px; align-items: center; padding-block: 12px 8px; padding-inline: 12px 24px; }
.top h2 { flex: 1; min-width: 0; padding: 0; } .top small { display: block; line-height: 1.3; } .top .menu { flex: none; margin: 0; } .top.ask { padding-inline: 24px 12px; }
/* What the rule does, in a sentence that follows the fields. */
.say { max-height: 30dvh; overflow-y: auto; margin: 0 16px 12px; padding: 12px 16px; border-radius: 12px; background: color-mix(in srgb, var(--accent) 14%, var(--card-background-color)); overflow-wrap: anywhere; }
.say b { display: block; font-size: 15px; font-weight: 500; } .say span { color: var(--muted); }
.seg { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 4px; margin-bottom: 8px; padding: 4px; border-radius: 24px; background: var(--chip); }
.seg label { position: relative; } .seg input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; }
.seg span { display: grid; place-items: center; min-height: 36px; height: 100%; padding: 4px 8px; border-radius: 20px; font-weight: 500; text-align: center; }
.seg input:checked + span { background: color-mix(in srgb, var(--accent) 30%, var(--card-background-color)); } .seg input:focus-visible + span { outline: 2px solid var(--accent); }
/* The conditions of a rule with more than one: a line each, a box with a dashed edge for a group. */
.conds { display: grid; gap: 8px; margin: 8px 0; }
.cond { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; min-width: 0; padding-block: 4px; padding-inline: 12px 4px; border: 1px solid var(--line); border-radius: 12px; }
.cond .what { display: flex; flex: 1 1 12em; flex-wrap: wrap; align-items: center; gap: 4px 8px; min-width: 0; padding-block: 4px; }
.cond b { font-weight: 500; overflow-wrap: anywhere; }
.chip { max-width: 100%; padding: 2px 10px; border-radius: 12px; background: var(--chip); font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chip.state { display: inline-flex; align-items: center; min-width: 0; min-height: 36px; padding-block: 0; padding-inline: 12px 0; border-radius: 18px; color: var(--primary-text-color); font-size: 14px; }
.chip.state > span { overflow: hidden; text-overflow: ellipsis; } .chip.state button { display: grid; flex: none; place-items: center; width: 36px; height: 36px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--muted); cursor: pointer; --mdc-icon-size: 18px; }
.cond .end { margin-inline-start: auto; } .conds .menu { flex: none; margin: 0; color: var(--muted); --mdc-icon-size: 20px; }
.grp { display: grid; gap: 8px; min-width: 0; padding: 8px; border: 1px dashed var(--muted); border-radius: 12px; }
.grp > .end { flex-wrap: wrap; }
/* What goes before the rule is set apart from it by more than a line of its own. */
.conds.unless { grid-template-columns: minmax(0, 1fr); margin: 16px 0 12px; overflow-wrap: anywhere; } .conds.unless > b { font-size: 14px; font-weight: 500; } .conds.unless > .btn { justify-self: start; } .event { flex: 1 1 100%; min-width: 0; } .event .set { padding: 12px 0 0; } .event b { color: var(--primary-text-color); font-size: 14px; font-weight: 500; } .event > .field { width: 100%; margin-top: 8px; } .reads .never { margin-top: 4px; }
.conds .seg, .between .seg { justify-self: start; width: max-content; max-width: 100%; margin: 0; } .conds .seg span, .between .seg span { min-width: 64px; }
/* Above the one condition that is being changed: how it is joined to the others, and the way back to them. */
.between { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; } .between .end { margin-inline-start: auto; }
.sub .between { position: sticky; top: 0; z-index: 1; padding-bottom: 8px; background: var(--card-background-color); }
.also { padding-inline-start: 16px; color: var(--muted); font-size: 13px; font-weight: 500; }
.adds { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0 12px; } .adds small { flex: 1 1 100%; }
.btn ha-icon { flex: none; --mdc-icon-size: 18px; }
/* The one button with a long text next to another: it takes two lines on a narrow phone. */
.btn[data-do=group-new] { white-space: normal; padding-block: 6px; }
/* One condition is being changed: the rest of the editor waits. */
.sub [data-main] { display: none; }
.options, .ways, .starts, .sentence { border-top: 1px solid var(--line); } .starts .set { flex-wrap: nowrap; } .starts .set > div { flex: 1 1 0; } .starts > small { display: block; padding-bottom: 4px; color: var(--muted); } :is(.options, .ways, .starts, .sentence, .whynot) summary { display: flex; align-items: center; min-height: 44px; font-weight: 500; }
.sentence .field { width: 100%; } .sentence > small { display: block; margin-top: 4px; color: var(--muted); overflow-wrap: anywhere; } .sentence p { margin: 0 0 12px; overflow-wrap: anywhere; } .sentence p:empty { display: none; }
.sentence ul { max-height: 240px; margin: 0 0 12px; padding: 0; padding-inline-start: 20px; overflow-y: auto; font-size: 13px; overflow-wrap: anywhere; } .sentence li small { color: var(--muted); }
.week { display: grid; grid-template-columns: repeat(7, minmax(0, 52px)); gap: 4px; flex: 1 1 100%; }
.week label { position: relative; }
.week.icons { grid-template-columns: repeat(6, minmax(0, 1fr)); padding-block: 4px 12px; } .week.icons ha-icon { --mdc-icon-size: 22px; }
.flips { display: flex; align-items: center; justify-content: center; flex: none; min-width: 44px; min-height: 44px; margin-inline-end: 16px; cursor: pointer; }
.week input { position: absolute; inset: 0; opacity: 0; margin: 0; cursor: pointer; }
.week span { display: block; padding: 8px 0; text-align: center; overflow: hidden; border-radius: 8px; border: 1px solid var(--line); font-size: 13px; }
.week input:checked + span { background: var(--accent); border-color: var(--accent); color: var(--text-primary-color, #fff); }
.week input:focus-visible + span { outline: 2px solid var(--accent); outline-offset: 2px; }
.more .wide { flex: 1 1 260px; min-width: 0; }
.more label.wide { display: flex; flex-direction: column; gap: 4px; flex-basis: 160px; } .more.lent { padding: 0; } .more .line { flex: 1 1 100%; flex-wrap: wrap; } .field:disabled { opacity: .5; }
.tick { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; }
.more .seg { flex: 1 1 100%; margin: 0; } .more .seg input:checked + span { color: var(--primary-text-color); }
.acts:has(.error) { flex-wrap: wrap; }
.error { flex: 1 0 100%; max-height: 30dvh; overflow-y: auto; padding: 12px; border-radius: 8px; border: 1px solid var(--bad); overflow-wrap: anywhere; }
.pick { display: grid; grid-template-columns: 36px minmax(0, 1fr); gap: 12px; align-items: center; width: 100%; padding: 8px; border: 0; border-top: 1px solid var(--line); background: none; text-align: start; cursor: pointer; }
.pick b { display: block; font-weight: 400; } .pick span { overflow-wrap: anywhere; } .pick small { display: block; }
.field:is(.search, [name=choices]) { width: 100%; margin-bottom: 8px; padding-inline-start: 40px; border: 1px solid var(--line); border-radius: 10px; background: var(--card-background-color) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='%23808080'%3E%3Cpath d='M9.5 3a6.5 6.5 0 0 1 4.94 10.73l.27.27h.79l5 5-1.5 1.5-5-5v-.79l-.27-.27A6.5 6.5 0 1 1 9.5 3m0 2a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9'/%3E%3C/svg%3E") left 12px center / 20px no-repeat; }
.field:is(.search, [name=choices]):dir(rtl) { background-position: right 12px center; }
.field::placeholder { color: var(--muted); opacity: 1; }
/* The browser's own clock and calendar are not Home Assistant's: a time is typed, a date has the calendar of class Dropdown. */
@supports selector(:popover-open) {
  input[type=time]::-webkit-calendar-picker-indicator, input[type=date]::-webkit-calendar-picker-indicator { display: none; }
  input[type=date].field { min-width: 150px; padding-inline-end: 40px; background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='%23808080'%3E%3Cpath d='M19 19H5V8h14m-3-7v2H8V1H6v2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2h-1V1'/%3E%3C/svg%3E"); background-position: right 12px center; background-size: 20px; background-repeat: no-repeat; cursor: pointer; }
  input[type=date].field:dir(rtl) { background-position: left 12px center; }
}
.picks.cal { width: min(312px, calc(100vw - 16px)); padding: 8px; }
.cal .month { display: flex; align-items: center; } .cal .month b { flex: 1; font-weight: 500; text-align: center; } .cal .month button:dir(rtl) ha-icon { transform: scaleX(-1); }
.cal .grid { display: grid; grid-template-columns: repeat(7, 1fr); justify-items: center; overflow-y: auto; } .cal .grid span { padding: 8px 0; color: var(--muted); font-size: 12px; }
.cal button { display: grid; place-items: center; width: 40px; height: 40px; padding: 0; border: 0; border-radius: 50%; background: none; font-variant-numeric: tabular-nums; cursor: pointer; }
.cal button[aria-current] { color: var(--accent); font-weight: 500; } .cal button[aria-pressed=true] { background: var(--accent); color: var(--text-primary-color, #fff); } .cal button:disabled { opacity: .35; cursor: default; }
.cal .btn { width: auto; margin-inline-start: auto; padding: 0 12px; border-radius: 22px; }
@media (pointer: coarse) { .sections nav button { min-height: 44px; } .seg span { min-height: 44px; } .week span { padding: 12px 0; } .btn, .filter button, .finder select.field, .finder .field.search { min-height: 44px; } .field, textarea.field { min-height: 44px; font-size: 16px; } .tl .who button { padding-block: 12px; } .tick, .chip.state { min-height: 44px; } .chip.state button { width: 44px; height: 44px; } .picks [role=option] { min-height: 48px; font-size: 16px; } }
@media (max-width: 720px) {
  .page, .finder { --pad: 8px; padding-left: 8px; padding-right: 8px; }
  .chosen { width: calc(100% - 16px); }
  .why { padding-inline-start: 16px; }
  thead { display: none; }
  /* The log: name and time on the first line, what happened and why below it. */
  tr { display: flow-root; padding: 12px 16px; border-top: 1px solid var(--line); }
  td .noted, td .noted > span { display: inline; } td .noted > .btn { float: inline-end; margin: 0; margin-inline-start: 8px; }
  td { display: block; padding: 0; border: 0; } td:nth-child(2) { font-weight: 400; }
  td:first-child { float: inline-end; margin-inline-start: 12px; color: var(--muted); font-size: 13px; }
  tr:not(.bad) td:nth-child(n+3) { color: var(--muted); } td:nth-child(n+3) { display: inline; font-size: 13px; } td:nth-child(4):not(:empty)::before { content: " · "; }
  .full { display: none; } .time { display: inline; }
  .day { display: block; padding: 16px 16px 4px; } .day th { display: block; padding: 0; border: 0; } .day + tr { border-top: 0; }
  .acts { flex-wrap: wrap; }
  /* Popups come up from the bottom, near the thumb. */
  dialog { bottom: 0; width: auto; max-width: none; margin: auto 0 0; padding-bottom: var(--safe-area-inset-bottom, 0px); border-end-start-radius: 0; border-end-end-radius: 0; }
  /* As high as it gets, or it would jump with every letter in the search field. */
  dialog.tall { height: 100dvh; }
  /* The rule editor fills a phone's screen. */
  .top h2 { font-size: 18px; }
  dialog.full { height: auto; max-height: none; margin: 0; border-radius: 0; }
  .device :is(td, th) { padding: 0; } .device tbody tr { padding-inline: 0; }
}
/* A phone on its side, or a browser at 200%: the sentence scrolls away with the fields. */
@media (max-height: 600px) {
  form:has(> .say) { overflow: auto; overscroll-behavior: contain; scroll-padding: 72px 0; }
  form > .say { flex: none; max-height: none; } form:has(> .say) > .body { flex: 1 0 auto; overflow: visible; }
  form:has(> .say) > .acts { position: sticky; bottom: 0; z-index: 1; background: var(--card-background-color); }
  .top { position: sticky; top: 0; z-index: 1; background: var(--card-background-color); }
  .top h2, .top small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
}
/* Not every language is translated: English in a right-to-left page keeps its own order. */
:is(h1, h2, h3, b, small, p, th, td, .sub, .empty, .say span, .banner span, .shown span, .chosen span):dir(rtl) { unicode-bidi: plaintext; text-align: right; }
.big :is(h2, p):dir(rtl) { text-align: center; }
/* On a phone, what happened and why are one line of text. */
@media (max-width: 720px) { tr:dir(rtl) { direction: ltr; text-align: right; } td:first-child:dir(rtl) { float: left; margin: 0 12px 0 0; } }
@media (max-width: 360px) { .acts { justify-content: flex-end; } .acts .gap { display: none; } .acts [data-do=ask-remove], .acts [data-do=ignore] { margin-inline-end: auto; } }
`;

/** A browser from before 2024 has no popovers: it keeps drawing the lists itself. */
const DROPS = "showPopover" in HTMLElement.prototype;

/** From this many choices on, the list has a search field, as the entity lists of Home Assistant have. */
const LONG_LIST = 12;

/**
 * The lists of the fields, drawn as Home Assistant draws its own: the browser's look like the browser. A
 * `<select>` stays what it is, with its value, its name for a screen reader and its events; only its list is
 * replaced. An input with `data-list` (the id of a datalist) suggests what is in there while somebody types.
 */
class Dropdown {
  /** `locale`: gives the language and the first day of the week, as the user set them in Home Assistant. */
  constructor(root, locale) {
    this._root = root;
    this._locale = locale;
    this.field = null; // whose list is open
    this.was = null; // whose list was open when the finger or the mouse came down
    if (!DROPS) return;
    const select = (ev) => {
      const field = ev.target.closest?.("select");
      return field && !field.disabled && !field.multiple ? field : null;
    };
    const toggle = (ev, field, how) => {
      ev.preventDefault(); // the browser's own list
      if (this.was === field) return field.focus({ preventScroll: true });
      this.open(field, how);
    };
    root.addEventListener("mousedown", (ev) => {
      if (ev.button) return;
      const field = select(ev);
      if (field) toggle(ev, field);
      else if (ev.target.matches?.("[data-list]") && this.was !== ev.target) this.open(ev.target);
      else if (ev.target.matches?.("[type=date]:enabled") && this.was !== ev.target) this.openDays(ev.target);
    });
    // Firefox opens its calendar on a click anywhere in the field.
    root.addEventListener("click", (ev) => ev.target.matches?.("[type=date]") && ev.preventDefault());
    // On a touch screen the browser opens its list after the tap, so the tap ends here. Not when it was a scroll.
    let from = null;
    root.addEventListener("touchstart", (ev) => (from = ev.touches.length === 1 ? ev.touches[0] : null), { passive: true });
    root.addEventListener(
      "touchend",
      (ev) => {
        const [field, to] = [select(ev) || ev.target.closest?.("[type=date]:enabled"), ev.changedTouches[0]];
        if (!field || !from || !ev.cancelable || Math.hypot(to.clientX - from.clientX, to.clientY - from.clientY) >= 10) return;
        if (field.matches("select")) return toggle(ev, field, "touch");
        ev.preventDefault();
        if (this.was !== field) this.openDays(field, true);
      },
      { passive: false },
    );
    root.addEventListener("keydown", (ev) => {
      if (this.field || ev.ctrlKey || ev.metaKey || ev.isComposing) return;
      if (ev.target.matches?.("[type=date]") && (ev.key === "F4" || (ev.key === "ArrowDown" && ev.altKey))) {
        ev.preventDefault();
        return this.openDays(ev.target, true);
      }
      const field = select(ev);
      if (field ? ["Enter", " ", "ArrowDown", "ArrowUp", "F4"].includes(ev.key) : ev.target.matches?.("[data-list]") && ev.key === "ArrowDown") {
        ev.preventDefault();
        this.open(field || ev.target, "keys");
      }
    });
    root.addEventListener("input", (ev) => {
      if (this._setting || !ev.target.matches?.("[data-list]")) return;
      if (this.field !== ev.target) this.open(ev.target);
      this._filter(ev.target.value);
    });
  }

  /** Listens for as long as the panel is on the page: a press anywhere else closes the list. */
  connect() {
    this._down ??= (ev) => {
      this.was = this.field;
      if (this.field && !ev.composedPath().includes(this._box)) this.close(false);
    };
    window.addEventListener("pointerdown", this._down, true);
  }

  disconnect() {
    window.removeEventListener("pointerdown", this._down, true);
    this.close(false);
  }

  /** `how`: opened with a finger ("touch"), or with the keyboard ("keys"). */
  open(field, how = "") {
    this.close(false);
    const typed = field.matches("input");
    const options = [...(typed ? this._root.getElementById(field.dataset.list) : field).options].filter((option) => !option.hidden);
    if (!options.length) return;
    const long = !typed && options.length >= LONG_LIST;
    const label = esc(field.getAttribute("aria-label") || field.labels?.[0]?.textContent.trim() || "");
    let group = null;
    let html = "";
    this._items = options.map((option, i) => {
      const parent = option.parentElement.matches("optgroup") ? option.parentElement : null;
      if (parent !== group) html += `${group ? "</div>" : ""}${parent ? `<div role="group" aria-label="${esc(parent.label)}"><div class="head" aria-hidden="true">${esc(parent.label)}</div>` : ""}`;
      group = parent;
      // "TV plug (switch.tv_plug)": the entity id goes on a line of its own.
      const tail = ` (${option.value})`;
      const name = option.value && option.label.endsWith(tail) ? option.label.slice(0, -tail.length) : option.label;
      const id = typed ? (name === option.value ? "" : option.value) : name === option.label ? "" : option.value;
      const chosen = typed ? option.value === field.value.trim() : option.selected;
      html += `<div role="option" id="pick-${i}" data-at="${i}" aria-selected="${chosen}" ${option.disabled ? 'aria-disabled="true"' : ""}><span>${esc(name)}</span>${id ? `<small dir="ltr" translate="no">${esc(id)}</small>` : ""}</div>`;
      return { option, value: option.value, name, chosen, disabled: option.disabled, words: "" };
    });
    if (group) html += "</div>";
    const box = document.createElement("div");
    box.className = `picks${options.length >= LONG_LIST ? " long" : ""}${how === "keys" ? " keys" : ""}`;
    box.popover = "manual";
    box.innerHTML = `${long ? `<input class="field" type="search" name="choices" enterkeyhint="done" role="combobox" aria-expanded="true" aria-controls="picks" aria-autocomplete="list" placeholder="${t("Search…")}" aria-label="${t("Search…")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">` : ""}
      <div role="listbox" id="picks" tabindex="-1" aria-label="${label}">${html}</div><div class="none" role="status"></div>`;
    // Everything outside an open dialog is out of reach, so the list goes inside it.
    (field.closest("dialog") || this._root.querySelector(".app")).append(box);
    this._box = box;
    this._list = box.querySelector("[role=listbox]");
    this._nodes = [...box.querySelectorAll("[role=option]")];
    this.field = field;
    this._typed = "";
    this._hold = null;
    this._at = -1;
    box.dataset.open = "";
    box.showPopover();
    field.classList.add("opened");
    this._stop = new AbortController();
    const { signal } = this._stop;
    // What happens in the list is no change of a form, and no shortcut of the panel or of Home Assistant.
    for (const kind of ["input", "change", "keydown", "keyup", "keypress", "click"]) box.addEventListener(kind, (ev) => ev.stopPropagation());
    box.addEventListener("mousedown", (ev) => !ev.target.matches("input") && ev.preventDefault());
    box.addEventListener("click", (ev) => ev.target.closest("[role=option]") && this._pick(Number(ev.target.closest("[role=option]").dataset.at)));
    box.addEventListener("input", (ev) => this._filter(ev.target.value));
    // A tap in the search field of a list that was opened with a finger.
    box.addEventListener("focusin", (ev) => {
      if (ev.target === this._hold) return;
      this._hold.removeAttribute("aria-activedescendant");
      this._hold = ev.target;
      this._go(this._at, false);
    });
    box.addEventListener("pointermove", (ev) => {
      const node = ev.pointerType === "mouse" && ev.target.closest("[role=option]");
      if (!node) return;
      box.classList.remove("keys");
      this._go(Number(node.dataset.at), false);
    });
    (typed ? field : box).addEventListener("keydown", (ev) => this._key(ev), { signal, capture: true });
    if (typed) field.addEventListener("blur", () => this.close(false), { signal });
    this._follow(signal);
    box.style.width = `${Math.ceil(box.getBoundingClientRect().width)}px`; // it stays as wide while the search leaves less
    // With a finger, the search field waits for a tap: the keyboard would cover half of the list.
    this._hold = typed ? field : (how !== "touch" && box.querySelector("input")) || this._list;
    if (typed) {
      field.setAttribute("aria-expanded", "true");
      field.setAttribute("aria-controls", "picks");
    } else this._hold.focus({ preventScroll: true });
    const chosen = this._items.findIndex((item) => item.chosen);
    this._go(chosen >= 0 || typed ? chosen : this._next(-1, 1));
  }

  /** The calendar of a date field. `inside`: the focus goes to its days; else it stays in the field, to type a date. */
  openDays(field, inside = false) {
    this.close(false);
    const box = document.createElement("div");
    box.className = "picks cal";
    box.popover = "manual";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", field.getAttribute("aria-label") || field.labels?.[0]?.textContent.trim() || "");
    (field.closest("dialog") || this._root.querySelector(".app")).append(box);
    this._box = box;
    this._hold = null;
    this.field = field;
    this._stop = new AbortController();
    const { signal } = this._stop;
    const iso = (day) => day.toISOString().slice(0, 10);
    // Days are counted in UTC: there every day has 24 hours.
    const day = (text) => new Date(`${text}T00:00:00Z`);
    const now = new Date();
    const today = iso(new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())));
    const least = field.min || "0001-01-01";
    const { language, first } = this._locale();
    const say = (options) => new Intl.DateTimeFormat(language, { ...options, timeZone: "UTC" });
    const [title, narrow, full] = [say({ month: "long", year: "numeric" }), say({ weekday: "narrow" }), say({ dateStyle: "full" })];
    const number = new Intl.NumberFormat(language);
    let info;
    try {
      const of = new Intl.Locale(language);
      info = of.getWeekInfo?.() || of.weekInfo;
    } catch {
      // A language the browser does not know: Monday.
    }
    const start = { sunday: 0, monday: 1, tuesday: 2, wednesday: 3, thursday: 4, friday: 5, saturday: 6 }[first] ?? (info?.firstDay ?? 1) % 7;
    let at = field.value || (today < least ? least : today);
    const draw = (focus) => {
      const month = day(`${at.slice(0, 8)}01`);
      const lead = (month.getUTCDay() - start + 7) % 7;
      const last = new Date(Date.UTC(month.getUTCFullYear(), month.getUTCMonth() + 1, 0)).getUTCDate();
      const turn = (step, label, icon, off) => `<button type="button" data-turn="${step}" aria-label="${label}" ${off ? "disabled" : ""}><ha-icon aria-hidden="true" icon="mdi:chevron-${icon}"></ha-icon></button>`;
      let html = "";
      for (let i = 0; i < 7; i++) html += `<span aria-hidden="true">${esc(narrow.format(new Date(Date.UTC(2023, 0, 1 + start + i))))}</span>`;
      for (let i = 1; i <= last; i++) {
        const one = `${at.slice(0, 8)}${String(i).padStart(2, "0")}`;
        html += `<button type="button" data-day="${esc(one)}" ${i === 1 ? `style="grid-column-start:${lead + 1}"` : ""} tabindex="${one === at ? 0 : -1}" aria-label="${esc(full.format(day(one)))}" aria-pressed="${one === field.value}" ${one === today ? 'aria-current="date"' : ""} ${one < least ? "disabled" : ""}>${number.format(i)}</button>`;
      }
      box.innerHTML = `<div class="month">${turn(-1, t("Previous month"), "left", at.slice(0, 7) <= least.slice(0, 7))}<b aria-live="polite">${esc(title.format(month))}</b>${turn(1, t("Next month"), "right", false)}</div>
        <div class="grid">${html}</div>${"clear" in field.dataset && field.value ? `<button class="btn" type="button" data-day="">${t("Clear")}</button>` : ""}`;
      if (focus) (box.querySelector(typeof focus === "string" ? focus : `[data-day="${at}"]`) || box.querySelector("button:enabled")).focus({ preventScroll: true });
      if (this._box === box && box.dataset.open !== undefined) this._place(true); // a month has four to six weeks
    };
    const move = (days, months = 0) => {
      const to = day(at);
      if (months) {
        const want = to.getUTCDate();
        to.setUTCDate(1);
        to.setUTCMonth(to.getUTCMonth() + months);
        to.setUTCDate(Math.min(want, new Date(Date.UTC(to.getUTCFullYear(), to.getUTCMonth() + 1, 0)).getUTCDate()));
      } else to.setUTCDate(to.getUTCDate() + days);
      if (to.getUTCFullYear() > 9998) return;
      at = iso(to) < least ? least : iso(to);
    };
    for (const kind of ["input", "change", "keyup", "keypress", "click"]) box.addEventListener(kind, (ev) => ev.stopPropagation());
    box.addEventListener("mousedown", (ev) => ev.preventDefault());
    box.addEventListener("click", (ev) => {
      const button = ev.target.closest("button");
      if (!button) return;
      if (button.dataset.turn) {
        const held = box.contains(this._root.activeElement);
        move(0, Number(button.dataset.turn));
        return draw(held && `[data-turn="${button.dataset.turn}"]:enabled`);
      }
      this.close();
      if (field.value !== button.dataset.day) this._set(field, button.dataset.day);
    });
    const rtl = getComputedStyle(field).direction === "rtl" ? -1 : 1;
    const keys = { ArrowLeft: [-rtl], ArrowRight: [rtl], ArrowUp: [-7], ArrowDown: [7], PageUp: [0, -1], PageDown: [0, 1] };
    box.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Escape") this.close();
      else if (keys[ev.key] && ev.target.dataset.day) {
        move(...keys[ev.key]);
        draw(true);
      } else return;
      ev.preventDefault();
    });
    field.addEventListener(
      "keydown",
      (ev) => {
        if (ev.key === "Tab") return this.close(false);
        if (ev.key !== "Escape" && !(ev.key === "ArrowDown" && ev.altKey)) return;
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.key === "Escape") this.close();
        else draw(true);
      },
      { signal },
    );
    field.addEventListener("input", () => field.value && !this._setting && ((at = field.value), draw()), { signal });
    draw();
    box.dataset.open = "";
    box.showPopover();
    this._follow(signal);
    if (inside) draw(true);
  }

  /** The list stays at its field when something scrolls, turns or gets smaller. */
  _follow(signal) {
    const box = this._box;
    this._root.addEventListener("scroll", (ev) => !box.contains(ev.target) && this._place(), { signal, capture: true, passive: true });
    window.addEventListener("resize", () => this._place(true), { signal });
    window.visualViewport?.addEventListener("resize", () => this._place(true), { signal });
    window.visualViewport?.addEventListener("scroll", () => this._place(true), { signal });
    this._place(true);
  }

  /** Closed, and with `focus` back to the field it belongs to. */
  close(focus = true) {
    const { field, _box: box } = this;
    if (!field) return;
    this.field = this._box = null;
    this._stop.abort();
    field.classList.remove("opened");
    if (field.matches("input")) {
      field.setAttribute("aria-expanded", "false");
      field.removeAttribute("aria-activedescendant");
      field.removeAttribute("aria-controls");
    }
    if (focus) field.focus({ preventScroll: true });
    box.remove();
  }

  /** After something was drawn again: the list goes on for the new field, or goes with the old one. */
  check() {
    if (!this.field || (this.field.isConnected && this._box.isConnected)) return;
    const again = this._box.isConnected && this._root.querySelector(`.finder select[name="${this.field.name}"]`);
    if (!again) return this.close(false);
    this.field = again;
    again.classList.add("opened");
    this._place();
  }

  /** Under the field, or above it when there is more room. `decide`: which of the two may change. */
  _place(decide = false) {
    if (!this.field) return;
    const [box, at, view] = [this._box, this.field.getBoundingClientRect(), window.visualViewport];
    const [width, height] = [document.documentElement.clientWidth, document.documentElement.clientHeight];
    const style = getComputedStyle(box);
    const [north, east, south, west] = ["Top", "Right", "Bottom", "Left"].map((side) => 8 + (parseFloat(style[`scrollPadding${side}`]) || 0));
    // With the keyboard open only a part of the screen is left: the visual viewport.
    const top = Math.max(view?.offsetTop || 0, 0) + north;
    const bottom = Math.min(view ? view.offsetTop + view.height : height, height) - (view && height - view.height > 100 ? 8 : south);
    // Scrolled out of sight. Not while somebody types in the search field: then it was the keyboard.
    if (!decide && !this._hold?.matches("input") && (at.bottom < top || at.top > bottom)) return this.close();
    const room = width - east - west;
    box.style.minWidth = `${Math.min(at.width, room)}px`;
    box.style.maxWidth = `${Math.min(Math.max(at.width, 480), room)}px`;
    if (decide) {
      box.style.maxHeight = "420px";
      this._up = bottom - at.bottom < box.offsetHeight && at.top - top > bottom - at.bottom;
    }
    box.style.maxHeight = `${Math.min(420, Math.max(120, this._up ? at.top - top : bottom - at.bottom))}px`;
    box.style.top = this._up ? "auto" : `${Math.max(top, Math.min(at.bottom, bottom - 120))}px`;
    box.style.bottom = this._up ? `${height - Math.min(bottom, Math.max(at.top, top + 120))}px` : "auto";
    if (box.matches(".cal")) {
      // A month that is cut off hides the days somebody can choose: it goes over the field before it gets smaller.
      box.style.maxHeight = `${bottom - top}px`;
      const tall = box.offsetHeight;
      box.style.bottom = "auto";
      box.style.top = `${Math.max(top, Math.min(this._up ? at.top - tall : at.bottom, bottom - tall))}px`;
    }
    const wide = box.offsetWidth;
    const start = getComputedStyle(this.field).direction === "rtl" ? at.right - wide : at.left;
    box.style.left = `${Math.max(west, Math.min(start, width - east - wide))}px`;
  }

  _next(from, step) {
    for (let i = from + step; i >= 0 && i < this._items.length; i += step) if (!this._nodes[i].hidden && !this._items[i].disabled) return i;
    return -1;
  }

  _go(i, scroll = true) {
    this._nodes[this._at]?.classList.remove("at");
    this._at = i;
    const node = this._nodes[i];
    if (!node) return this._hold.removeAttribute("aria-activedescendant");
    node.classList.add("at");
    this._hold.setAttribute("aria-activedescendant", node.id);
    if (scroll) node.scrollIntoView({ block: "nearest" });
  }

  _filter(text) {
    if (!this.field) return;
    const words = plain(text).split(/\s+/).filter(Boolean);
    let left = 0;
    this._items.forEach((item, i) => {
      item.words ||= plain(`${item.name}\n${item.value}`);
      const found = words.every((word) => item.words.includes(word));
      this._nodes[i].hidden = !found;
      left += found;
    });
    for (const group of this._list.querySelectorAll("[role=group]")) group.hidden = !group.querySelector("[role=option]:not([hidden])");
    // A field that takes any text is not wrong when no suggestion fits.
    if (!left && this.field.matches("input")) return this.close(false);
    this._list.hidden = !left;
    this._box.querySelector(".none").textContent = left ? "" : t("Nothing matches."); // read out when it appears
    this._go(this.field.matches("input") ? -1 : this._next(-1, 1));
    this._place();
  }

  _key(ev) {
    if (ev.isComposing || !this.field) return;
    const list = this._hold === this._list && !ev.target.matches("input");
    const last = this._items.length;
    const page = (step) => {
      let to = this._at;
      for (let n = 0; n < 8; n++) to = this._next(to, step) < 0 ? to : this._next(to, step);
      return to;
    };
    const to = {
      ArrowDown: () => this._next(this._at, 1),
      ArrowUp: () => (this._at < 0 ? -1 : this._next(this._at, -1)),
      PageDown: () => page(1),
      PageUp: () => page(-1),
      ...(list ? { Home: () => this._next(-1, 1), End: () => this._next(last, -1) } : {}),
    }[ev.key];
    if (ev.key === "Tab") return this.close(!this.field.matches("input")); // and on from the field
    if (ev.key === "Escape" || (ev.key === "ArrowUp" && ev.altKey)) this.close();
    else if (to) {
      this._box.classList.add("keys");
      const next = to();
      if (next >= 0) this._go(next);
    } else if (ev.key === "Enter" || (list && ev.key === " " && !this._typed)) {
      // Nothing chosen from the suggestions: Enter is for the form.
      if (this._at < 0 && this.field.matches("input")) return this.close(false);
      if (this._at >= 0) this._pick(this._at);
    } else if (list && ev.key.length === 1 && !ev.ctrlKey && !ev.metaKey) this._jump(ev.key);
    else return;
    ev.preventDefault();
    ev.stopPropagation();
  }

  /** Letters go to the next choice that starts with them, as in the browser's own list. */
  _jump(letter) {
    clearTimeout(this._pause);
    this._pause = setTimeout(() => (this._typed = ""), 700);
    this._typed += plain(letter);
    const again = [...this._typed].every((one) => one === this._typed[0]);
    const word = again ? this._typed[0] : this._typed;
    const n = this._items.length;
    for (let k = again ? 1 : 0; k <= n; k++) {
      const i = (Math.max(this._at, 0) + k) % n;
      if (this._items[i].disabled || !plain(this._items[i].name).startsWith(word)) continue;
      this._box.classList.add("keys");
      return this._go(i);
    }
  }

  _pick(i) {
    const { field } = this;
    const { option, value, disabled } = this._items[i];
    if (disabled) return;
    this.close();
    if (field.matches("select")) {
      const now = option.isConnected ? option : [...field.options].find((one) => one.value === value);
      if (!now || now.selected) return;
      field.selectedIndex = now.index;
      this._set(field);
    } else this._set(field, value);
  }

  /** What the field would say itself, had somebody chosen this in it. */
  _set(field, value) {
    if (value !== undefined) field.value = value;
    this._setting = true;
    for (const kind of ["input", "change"]) field.dispatchEvent(new Event(kind, { bubbles: true, composed: kind === "input" }));
    this._setting = false;
  }
}

/**
 * Where the panel was when Home Assistant took it off the page: its tab and how far it was scrolled. When an
 * administrator saves who sees the panel, the sidebar entry changes and Home Assistant builds the panel
 * anew: the new one opens where the old one was, so nobody is thrown out of Settings by pressing Save.
 */
let left = null;

class OffDutyPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    const back = left && Date.now() - left.at < 2000 ? left : null;
    left = null;
    this._tab = back?.tab || "overview";
    this._scrollBack = back?.scroll || 0; // set once, after the first page is drawn
    this._data = null;
    this._log = null;
    this._error = "";
    this._folds = {}; // sections somebody opened or closed, kept with the user
    this._reach = "week"; // how far back the bars of the timeline go
    this._long = {}; // the answers for 30 days and for a year
    this._longError = "";
    this._placed = {}; // the columns somebody made, by how many there are; kept with the user
    this._wrongSeen = []; // the problems there were when Needs attention was closed: a new one opens it
    this._pins = []; // the devices this user pinned, in their order; kept with the user
    this._kept = null; // all that as Home Assistant has it now
    this._changes = []; // what was changed here and is not saved yet
    this._inPinned = false; // the rows that are made now are those of Pinned
    this._menu = null; // the open menu of a row
    this._laidOut = false; // Home Assistant said how this user left the overview, or that it cannot
    this._arranging = false; // the sections of the overview can be moved now
    this._whyShown = new Set(); // suggestions whose bars somebody opened
    this._shown = new Set(); // causes whose devices somebody asked to see, and other houses that are open
    this._houseLinks = new Map(); // the address of the panel of those houses
    this._problems = false; // the log shows only what went wrong
    this._logDevice = ""; // the log shows only the lines of this device (a `logKey`)
    this._undos = []; // deletes that can still be undone, each with its bar
    this._find = { text: "", state: "", room: "", rule: "" }; // what the overview is narrowed to; kept until the page is loaded again
    this._picking = false; // the overview has a box to tick in front of each device
    this._picked = new Set(); // the devices that are ticked: kept over every update, gone with the overview
    this._several = []; // the devices the open dialog is about
    this._guide = null; // the first time guide while it is open: its step, what it offers and what is ticked
    this._guideOver = false; // it was closed on this page: it does not open by itself again
    this._denied = false; // the server said this user may not see Off Duty
    this._coming = []; // the lines of Coming up, what they were asked for and when to ask again
    this._comingFor = "";
    this._comingDue = 0;
    this._map = null; // what the rules need, once somebody asked
    this._mapFind = ""; // what that list is narrowed to
    this._mapAll = new Set(); // its parts that are shown in full
    this._users = null; // the users of Home Assistant, for Settings: asked for when that tab opens
  }

  /**
   * Whether this user may only look. The server says so with every update (`role`); until the first one a
   * user who is no administrator is taken for one who may only look. This is for comfort: what somebody
   * may do is decided by the server.
   */
  _onlyLooks() {
    if (this._denied) return true;
    return this._data ? this._data.role === "reader" : this._hass?.user?.is_admin === false;
  }

  /**
   * For somebody who may only look: every control that changes something is taken off the page, whatever
   * drew it. A row is a button that opens the editor: it stays, as words.
   */
  _still() {
    for (const el of this.shadowRoot.querySelectorAll("[data-do]")) {
      if (LOOKS.has(el.dataset.do)) continue;
      if (el.matches(".open, .who > button")) {
        const words = document.createElement(el.matches(".open") ? "div" : "span");
        words.className = `${el.className} still`.trim();
        words.append(...el.childNodes);
        el.replaceWith(words);
      } else el.remove();
    }
    // Fields are for the search, the filters, the what-if clock and the uptime as text only. The one for a file to import is hidden and never opened.
    for (const el of this.shadowRoot.querySelectorAll("input, select, textarea")) if (!el.closest(".finder, .picks, .asks") && !el.matches(".upload, .monthly")) (el.closest("label") || el).remove();
  }

  /** The server said this user may not see Off Duty, at the start or while the panel was open: nothing is kept. */
  _noAccess() {
    this._correctOver();
    this._denied = true;
    this._data = this._log = this._tl = this._users = this._page = this._then = null;
    this._tlError = this._longError = this._error = "";
    this._long = {};
    this._unsub?.then((unsub) => unsub()).catch(() => {});
    this._unsub = null;
    clearInterval(this._timer);
    this._tab = "overview";
    this._under = null;
    if (this._dialog.open) this._dialog.close();
    this._dialog.innerHTML = "";
    this._renderHeader();
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.style.colorScheme = hass.themes?.darkMode ? "dark" : "light"; // for the browser's own fields
    const language = this._locale();
    const format = hass.locale?.number_format;
    if (language !== this._language || format !== this._numberFormat) {
      this._numberFormat = format;
      const numbers = new Intl.NumberFormat(format in NUMBER_FORMATS ? NUMBER_FORMATS[format] : language);
      formatNumber = format === "none" ? String : (value) => numbers.format(value);
    }
    if (language !== this._language) this._loadTexts(language);
    if (first && this.isConnected) this._start();
  }

  set narrow(narrow) {
    if (this._narrow === narrow) return;
    this._narrow = narrow;
    if (this._ready) this._renderHeader();
  }

  connectedCallback() {
    if (this._hass) this._start();
    this._whyFollow();
    // "/" goes to the search field, as on many pages. Home Assistant has no use for that key.
    this._slash ??= (ev) => {
      // A box to tick is no place to type: the key works from there too.
      const typing = ev.composedPath()[0]?.matches?.("input:not([type=checkbox]), textarea, select, [contenteditable]");
      if (ev.key !== "/" || ev.ctrlKey || ev.metaKey || ev.altKey || ev.defaultPrevented || typing) return;
      const field = this._finder?.querySelector(".search");
      if (!field || field.hidden || this._finder.hidden || this._dialog.open) return;
      ev.preventDefault();
      field.focus();
      field.select();
    };
    window.addEventListener("keydown", this._slash);
    // Back and Forward of the browser, and a link to a device somebody follows while the panel is open.
    // Only on this page: another one can have a `device` or an `edit` in its address too.
    this._path = window.location.pathname;
    this._went ??= () => window.location.pathname === this._path && this._followUrl();
    for (const event of ["popstate", "location-changed"]) window.addEventListener(event, this._went);
    this._drop?.connect();
  }

  disconnectedCallback() {
    if (this._ready && !this._denied) left = { tab: this._tab, scroll: this._scrolled || 0, at: Date.now() };
    this._correctOver();
    window.removeEventListener("keydown", this._slash);
    for (const event of ["popstate", "location-changed"]) window.removeEventListener(event, this._went);
    this._followed = false;
    if (this._page) {
      this._page = null;
      this._dialog.close();
    }
    this._drop?.disconnect();
    this._letGo?.(false);
    this._closeMenu(false);
    this._layoutUnsub?.then((unsub) => unsub()).catch(() => {});
    this._layoutUnsub = null;
    this._asksUnsub?.then((unsub) => unsub()).catch(() => {});
    this._asksUnsub = null;
    clearInterval(this._timer);
    this._whyFollow();
    this._unsub?.then((unsub) => unsub()).catch(() => {});
    this._unsub = null;
  }

  /** The user's language, which is also how dates and times are written. */
  _locale() {
    return this._hass.locale?.language || "en";
  }

  /** Nothing is drawn before this is done, so nobody sees English first. */
  async _loadTexts(language) {
    this._correctOver();
    this._language = language;
    const name = translationFor(language);
    let found = {};
    if (name) {
      try {
        // With the version of this script, so that an update brings new texts too.
        const answer = await fetch(new URL(`i18n/${name}.json${new URL(import.meta.url).search}`, import.meta.url));
        if (answer.ok) found = await answer.json();
      } catch {
        // English is better than nothing.
      }
      if (language !== this._language) return;
    }
    texts = Object.assign(Object.create(null), found);
    plurals = new Intl.PluralRules(PLURALS[name] || name || "en");
    this._translated = true;
    if (!this._ready) return;
    this._finder.querySelector("[data-do=add]")?.remove();
    this._renderHeader();
    this._render();
    this._guideIfNew();
    if (this._page) this._pageDraw(true);
    this._followFirst();
  }

  _start() {
    if (this._unsub) return;
    if (!this._ready) {
      this.shadowRoot.innerHTML = `<style>${STYLE}</style>
        <div class="app"><header></header><div class="undos" role="status"></div><main class="scroll"><div class="finder" role="search" hidden></div><div class="page" id="panel" role="tabpanel"></div></main><div class="chosen" role="group" hidden></div><div class="heard" role="status"></div></div><dialog aria-labelledby="title"></dialog><input class="upload" type="file" accept=".json,application/json" hidden>`;
      // Outside the page: the page is drawn again while somebody is still choosing a file.
      this._upload = this.shadowRoot.querySelector(".upload");
      this._upload.addEventListener("change", () => this._chosenFile());
      this._main = this.shadowRoot.querySelector("#panel");
      this._bar = this.shadowRoot.querySelector(".chosen");
      // The undo bars stay above the bar of the chosen devices, however many lines that takes.
      new ResizeObserver(() => this._bar.parentElement.style.setProperty("--chosen", `${this._bar.hidden ? 0 : this._bar.offsetHeight + 8}px`)).observe(this._bar);
      this._dialog = this.shadowRoot.querySelector("dialog");
      this._finder = this.shadowRoot.querySelector(".finder");
      this._finder.addEventListener("input", (ev) => ev.target.matches(".search") && this._typed(ev.target.value));
      this._finder.addEventListener("change", (ev) => ev.target.matches("select") && (ev.target.name === "device" ? this._logBy(ev.target.value) : this._findBy(ev.target.name, ev.target.value)));
      // Escape empties the search field. Not while a word is being put together, where it belongs to the keyboard.
      this._finder.addEventListener("keydown", (ev) => {
        if (ev.key !== "Escape" || ev.isComposing || !ev.target.matches(".search") || !this._find.text) return;
        ev.preventDefault();
        ev.target.value = "";
        this._findBy("text", "");
      });
      this._drop = new Dropdown(this.shadowRoot, () => ({ language: this._locale(), first: this._hass.locale?.first_weekday }));
      this._drop.connect();
      this.shadowRoot.addEventListener("click", (ev) => this._click(ev));
      this.shadowRoot.addEventListener("submit", (ev) => ev.preventDefault());
      this.shadowRoot.addEventListener("keydown", (ev) => {
        this._tabKey(ev);
        // Enter in a field saves, as in any form.
        if (ev.key === "Enter" && ev.target.name === "keep_name") this._dialog.querySelector("[data-do=keep-save]").click();
        else if (ev.key === "Enter" && ev.target.matches?.("input:not(.search)")) ev.target.closest("form")?.querySelector(".btn.fill")?.click();
        if (ev.key === "Enter" && ev.target.name === "ask_time") this._whatIf();
      });
      // A tap next to the dialog closes it, but does not throw away what somebody filled in. With a list open it closes that.
      this._dialog.addEventListener("click", (ev) => ev.target === this._dialog && !this._edited && !this._drop.was && !this._drop.field && this._dialog.close());
      this._dialog.addEventListener("input", (ev) => (this._edited ||= !ev.target.matches(".search")));
      this._dialog.addEventListener("close", () => this._opener && !this._opener.isConnected && this._focusAgain(this._opener.dataset));
      // However the first time guide is closed (Skip, Done, Escape, a tap next to it): it was seen.
      this._dialog.addEventListener("close", () => this._guide && this._guideClosed());
      this._dialog.addEventListener("close", () => this._whyFollow());
      this._dialog.addEventListener("close", () => this._pageClosed());
      this._dialog.addEventListener("toggle", (ev) => ev.target.matches?.("[data-page] [data-outages]") && ev.target.open && !ev.target.querySelector("[data-diary]").innerHTML && this._loadDiary(), true);
      this._dialog.addEventListener("toggle", (ev) => ev.target.matches?.("[data-months]") && ev.target.open && this._loadMonths(ev.target.dataset.months), true);
      // Of a fold: this event does not bubble.
      this._dialog.addEventListener("toggle", (ev) => ev.target.matches?.("[data-whynot]") && this._whyFollow(), true);
      this._main.addEventListener("click", (ev) => {
        const fold = ev.target.closest("summary")?.parentElement;
        if (fold) this._folded(fold.dataset.fold, !fold.open);
      });
      this._main.addEventListener("pointerdown", (ev) => this._lift(ev));
      this._holdRow();
      // One column, two or three: by the room there is beside the sidebar of Home Assistant.
      new ResizeObserver(() => {
        this._markSection(true);
        if (this._tab === "overview" && this._main.parentElement.offsetWidth && this._drawnFor && this._drawnFor !== this._room()) this._render();
      }).observe(this.shadowRoot.querySelector(".scroll"));
      this._main.addEventListener("input", () => this._tab === "settings" && this._countChanges());
      this._main.addEventListener("input", (ev) => {
        if (!ev.target.matches("#map-find")) return;
        this._mapFind = ev.target.value;
        this._mapAll.clear();
        this._drawMap();
      });
      this._main.addEventListener("input", (ev) => ["ask_date", "ask_time"].forEach((name, at) => ev.target.name === name && (this._askFor[at] = ev.target.value)));
      // Noted while it happens: a panel that is off the page cannot say how far it was scrolled.
      this.shadowRoot.querySelector(".scroll").addEventListener("scroll", (ev) => {
        this._scrolled = ev.target.scrollTop;
        this._markSection();
      }, { passive: true });
      this._main.addEventListener("change", (ev) => {
        if (ev.target.name === "add_place" && ev.target.value) this._choosePlaces([...this._notifyChosen(), ev.target.value]);
        if (ev.target.name === "add_second" && ev.target.value) this._chooseSecond([...this._secondChosen(), ev.target.value]);
      });
      new MutationObserver(() => {
        this._drop.check();
        if (this._onlyLooks()) this._still();
      }).observe(this.shadowRoot, { childList: true, subtree: true });
      this._ready = true;
      this._renderHeader();
    }
    this._render();
    // Followed, not read once: a tablet that is open for weeks must not write an old layout over a new one.
    if (!this._layoutUnsub) {
      this._layoutUnsub = this._hass.connection.subscribeMessage((data) => this._layoutCame(data?.value), { type: "frontend/subscribe_user_data", key: LAYOUT_KEY });
      this._layoutUnsub.catch(() => {
        this._layoutUnsub = null;
        this._layoutCame(null);
      });
    }
    // Whether this user asks for a wake, and their requests. An Off Duty from before it does not know the command.
    if (!this._asksUnsub && this._hass.user?.is_admin === false) {
      this._asksUnsub = this._hass.connection.subscribeMessage((data) => {
        this._asks = data;
        if (this._data && !this._denied) this._render();
        if (this._data && this._page) this._pageDraw();
      }, { type: "off_duty/ask/subscribe" });
      this._asksUnsub.catch(() => {
        this._asksUnsub = null;
      });
    }
    this._unsub = this._hass.connection.subscribeMessage((data) => this._received(data), { type: "off_duty/subscribe" });
    this._unsub.catch((err) => {
      this._unsub = null;
      if (err?.code === "unauthorized") return this._noAccess();
      this._error = err.message || N("Off Duty did not answer.");
      this._render();
    });
    this._timer = setInterval(() => this._tick(), 1000);
  }

  /** "/off-duty?edit=<device id>" opens the rule of that device, once: the link in a Repairs issue leads here. */
  _openAsked() {
    const asked = new URLSearchParams(window.location.search).get("edit");
    if (!asked || this._dialog.open) return;
    const url = new URL(window.location.href);
    url.searchParams.delete("edit");
    window.history.replaceState(window.history.state, "", url);
    if (this._onlyLooks()) return;
    if (this._data.devices.some((d) => d.id === asked)) this._edit(asked);
  }

  _received(data) {
    // An Off Duty from before the rules for labels and rooms, until Home Assistant has restarted, sends none.
    if (data.role === "none") return this._noAccess();
    const looked = !this._denied && this._onlyLooks();
    this._denied = false;
    this._data = { groups: [], ...data };
    this._error = "";
    if (this._onlyLooks()) {
      this._correctOver();
      // Somebody who was an administrator a moment ago: nothing that changes something stays open.
      if (this._tab === "settings") this._tab = "overview";
      if (this._dialog.open && !this._pageShown() && !this._dialog.querySelector(".monthly")) this._dialog.close();
      if (!looked) this._dialog.innerHTML = "";
      this._pickMode(false, false);
    }
    if (looked !== this._onlyLooks()) this._renderHeader();
    // Said while Off Duty was reloading: said again now that it is back.
    if (this._seenLater) this._guideSeen();
    this._guideIfNew();
    this._openAsked();
    this._followFirst();
    if (this._tab === "log" || this._page) this._loadLog();
    this._loadComing();
    if (this._page) {
      this._pageDraw();
      if (this._tab !== "timeline" || this._far()) this._pageLoadTimeline();
    }
    if (this._tab === "timeline") {
      if (this._timelineStill()) {
        this._drawThen();
        return this._drawFinder();
      }
      // Asked while Off Duty was reloading: this is the update that says it is back.
      if (this._far() ? !this._long[this._reach] && !this._longError : !this._tl && !this._tlError) this._loadBars();
    }
    // Settings holds fields somebody may be typing in: only draw them once.
    const history = this._tab === "settings" && this._main.querySelector("#history");
    if (history) {
      history.outerHTML = this._history();
      this._drawCheck();
      this._drawMap();
      this._mapAgain();
      this._showTests();
      this._main.querySelector("#weeknext").outerHTML = this._weeklyNext();
      const modes = this._main.querySelector("#modesaid");
      if (modes) this._drawModes(modes);
      const saved = this._main.querySelector("#savedsaid");
      if (saved) this._drawSaved(saved);
      this._drawWatchdog();
      this._drawHouses();
    } else this._render();
    // A panel that was built anew on Settings: its users are asked for as when the tab is opened.
    if (this._tab === "settings" && !this._users && !this._usersError) this._loadUsers();
    // On Settings the page gets its full length when the users are there: kept until then.
    if (this._scrollBack) this.shadowRoot.querySelector(".scroll").scrollTop = this._scrollBack;
    if (this._tab !== "settings" && this._laidOut) this._scrollBack = 0;
  }

  async _loadLog() {
    try {
      this._log = await this._hass.callWS({ type: "off_duty/log" });
    } catch (err) {
      if (err.code === "not_loaded") return; // reloading: the next update asks again
      if (this._tab === "log") this._error = problem(err);
      if (this._page) this._page.logError = problem(err);
      if (this._page) this._pageDraw();
      if (this._tab === "log") this._render();
      return;
    }
    if (this._page) this._page.logError = "";
    this._pageDraw();
    if (this._tab === "log") this._render();
  }

  /** What Coming up hangs on, as far as an update tells: anything else that changes is seen within the hour. */
  _comingOf() {
    const { devices, pause, holiday, public_holidays: from } = this._data;
    const of = (d) => [d.id, d.rule, d.off_duty, d.by_hand, d.mode, d.reason, d.woken, d.woken_until, d.waiting_until, d.planned, d.problem, d.trial?.until, d.maintenance?.until, d.maintenance?.until_back, d.lent?.back, d.lent?.due];
    return JSON.stringify([devices.map(of), pause?.on, pause?.until, holiday?.until, holiday?.devices, from]);
  }

  /** Asked for when the overview opens, when something it hangs on changed, and when its first line is over (`_tick`). */
  async _loadComing() {
    if (this._tab !== "overview" || !this._data || this._comingBusy) return;
    const of = this._comingOf();
    if (of === this._comingFor && Date.now() < this._comingDue) return;
    this._comingBusy = true;
    const before = JSON.stringify(this._coming);
    let wait = 60;
    this._comingFor = of;
    try {
      const { lines, again } = await this._hass.callWS({ type: "off_duty/coming" });
      this._coming = lines;
      wait = again;
    } catch (err) {
      // Reloading: the next update asks again. After any other error nothing is sure, so nothing is shown.
      if (err?.code === "not_loaded") this._comingFor = "";
      else this._coming = [];
    }
    this._comingDue = Date.now() + wait * 1000;
    this._comingBusy = false;
    if (before !== JSON.stringify(this._coming) && this._tab === "overview") this._render();
    // Something changed while it was asked.
    if (this._comingFor && this._data && this._comingFor !== this._comingOf()) this._loadComing();
  }

  /* ---------------------------------------------------------------- the timeline */

  /** What the bars are drawn for: the devices, their names and their rules. */
  _timelineOf() {
    return JSON.stringify((this._data?.devices || []).map((d) => [d.id, d.name, d.rule]));
  }

  /**
   * Whether the bars that are shown can stay as they are after an update. They are a week of history, so an
   * update only changes them when a device or a rule did, and then they are asked for again.
   */
  _timelineStill() {
    if (this._error || !(this._far() ? this._long[this._reach] : this._tl) || !this._main.querySelector(".tl")) return false;
    if ((this._far() ? this._long[this._reach].of : this._tlOf) === this._timelineOf()) return true;
    this._loadBars();
    return false;
  }

  /** Whether the bars are the ones of 30 days or a year. */
  _far() {
    return this._reach === "month" || this._reach === "year";
  }

  _loadBars() {
    return this._far() ? this._loadLong() : this._loadTimeline();
  }

  /** The bars of 30 days or a year. What is shown stays until the answer is there. */
  async _loadLong() {
    const span = this._reach;
    const [of, all] = [this._timelineOf(), this._long];
    if (this._longBusy === span) return;
    this._longBusy = span;
    let error = "";
    try {
      const [answer] = await Promise.all([this._hass.callWS({ type: "off_duty/timeline/long", span }), this._loadDrawing()]);
      all[span] = { ...answer, of, at: Date.now() };
    } catch (err) {
      error = err?.code === "not_loaded" ? null : problem(err);
    }
    if (this._longBusy === span) this._longBusy = "";
    // Reloading: the next update asks again. Or somebody chose the other one meanwhile, or is another user now.
    if (error === null || this._reach !== span || this._long !== all) return;
    this._longError = error;
    if (this._tab === "timeline") this._render();
  }

  /** What draws the bars (off-duty-bars.js), for the dashboard card too. Loaded with the first bars, and tried again after it failed. */
  async _loadDrawing() {
    const from = new URL(import.meta.url);
    // With the version of this script, so that an update brings a new one. A browser keeps a file that failed as failed.
    const again = drawingTries ? `${from.search ? "&" : "?"}again=${drawingTries}` : "";
    drawingLoad ??= import(new URL(`off-duty-bars.js${from.search}${again}`, from));
    try {
      drawing = await drawingLoad;
    } catch {
      drawingLoad = null;
      drawingTries++;
      // As a lost connection, which it is.
      throw new Error();
    }
    if (this.shadowRoot.querySelector("style.bars")) return;
    const style = document.createElement("style");
    style.className = "bars";
    style.textContent = drawing.STYLE;
    // Before the panel's own, which has the last word.
    this.shadowRoot.prepend(style);
  }

  /**
   * Correct a text: from now on a tap chooses a text, until Done (off-duty-correct.js). Only in a language that has a
   * file, and never kept: after a reload it is off.
   */
  async _correct(button) {
    if (this._correcting) return;
    const from = new URL(import.meta.url);
    const again = correctTries ? `${from.search ? "&" : "?"}again=${correctTries}` : "";
    let made;
    button.disabled = true;
    try {
      made = await import(new URL(`off-duty-correct.js${from.search}${again}`, from));
    } catch {
      correctTries++;
      this._toast(t(problem()));
    }
    button.disabled = false;
    // Gone to another page while that was loading, or pressed twice.
    if (!made || !this.isConnected || this._correcting || !this._correctable()) return;
    if (!this.shadowRoot.querySelector("style.correct")) {
      const style = document.createElement("style");
      style.className = "correct";
      style.textContent = made.STYLE;
      this.shadowRoot.querySelector("style:last-of-type").after(style);
    }
    this._correcting = made.start({
      host: this,
      root: this.shadowRoot,
      dialog: this._dialog,
      t, esc, texts,
      code: translationFor(this._language),
      language: this._locale(),
      names: () => this._everyName(),
      over: () => {
        this._correctOver();
        (this._main.querySelector("[data-do=correct]") || this.shadowRoot.querySelector(`#tab-${this._tab}`))?.focus();
      },
    });
    given = this._correcting.note;
    // What is on the page already is drawn again, so that it is noted. Settings only in thought: somebody may have filled in something.
    this._renderHeader();
    this._filters = null;
    this._finder.replaceChildren();
    if (this._tab === "settings") this._settings();
    else this._render();
    this._correcting.focus();
  }

  _correctOver() {
    given = null;
    this._correcting?.stop();
    this._correcting = null;
  }

  /** Whether there is a translation to correct. English is what the others are made from. */
  _correctable() {
    return !this._onlyLooks() && Boolean(translationFor(this._language)) && Object.keys(texts).length > 0;
  }

  /** What things are called in this house: a word in a name is no text of the panel. */
  _everyName() {
    const { devices = {}, areas = {}, floors = {}, labels = {}, states = {} } = this._hass;
    return [
      ...Object.values(devices).flatMap((d) => [d.name_by_user, d.name]),
      ...[areas, floors, labels].flatMap((all) => Object.values(all).map((one) => one.name)),
      ...Object.values(states).map((state) => state.attributes.friendly_name),
      ...(this._data?.devices || []).map((d) => d.name),
    ].filter((name) => typeof name === "string");
  }

  /** What makes labels (off-duty-label.js). Loaded when somebody asks for one, and tried again after it failed, as the bars. */
  async _loadLabels() {
    const from = new URL(import.meta.url);
    const again = labelTries ? `${from.search ? "&" : "?"}again=${labelTries}` : "";
    let made;
    try {
      made = await import(new URL(`off-duty-label.js${from.search}${again}`, from));
    } catch {
      labelTries++;
      throw new Error();
    }
    if (this.shadowRoot.querySelector("style.label")) return made;
    const style = document.createElement("style");
    style.className = "label";
    style.textContent = made.STYLE;
    this.shadowRoot.prepend(style);
    return made;
  }

  /**
   * Labels to print for devices. Only for an administrator: nobody else is sent where a device is kept.
   * The code has the address the panel is open with, or another one Home Assistant is reached at. Never more of it
   * than where it is: a login or a token has no place on a label. `page` is the device whose page asks, if one does.
   */
  async _askLabels(page, ids) {
    const [made, known] = await Promise.all([this._loadLabels(), this._hass.callWS({ type: "network/url" }).catch(() => null)]);
    const devices = this._data.devices.filter((d) => ids.includes(d.id)).sort(byName);
    // Closed, or another one opened, while that was loading.
    if (!devices.length || (page ? !this._pageShown() || this._page.id !== page : this._dialog.open)) return;
    const look = getComputedStyle(this);
    made.ask({
      t, esc,
      number: formatNumber,
      font: look.fontFamily,
      rtl: look.direction === "rtl",
      addresses: made.addresses(window.location.origin, [known?.internal, known?.external, known?.cloud]),
      open: (html) => {
        this._open(html);
        return this._dialog;
      },
      unchanged: () => (this._edited = false),
      fail: (err) => this._fail(err),
      save: (name, bytes, type) => this._saveFile(name, bytes, type),
    }, devices.map((d) => ({ id: d.id, name: this._name(d.id, d.name), rule: this._versionSaid(d.rule), place: d.rule.stored_at })));
  }

  /** How the panel says what is with the bars. */
  _forBars() {
    return {
      t, tn, esc, lower,
      language: this._locale(),
      zone: this._hass.config?.time_zone,
      duration: (minutes) => this._duration(minutes),
      dayAt: (at, time) => this._dayAt(at, time),
      name: (d) => this._name(d.id, d.name),
      must: isMust,
      press: (d) => `data-do="device" data-id="${esc(d.id)}"`,
      rule: (d) => this._rule(d.rule),
    };
  }

  /** Only asked for when the tab is opened: it reads a week of history. */
  async _loadTimeline() {
    if (this._tlBusy) return;
    this._tlBusy = true;
    const of = this._timelineOf();
    try {
      [this._tl] = await Promise.all([this._hass.callWS({ type: "off_duty/timeline" }), this._loadDrawing()]);
      this._tlOf = of;
      this._tlAt = Date.now();
      this._tlError = "";
    } catch (err) {
      this._tlBusy = false;
      // Reloading: the next update asks again.
      if (err?.code === "not_loaded") return;
      this._tlError = err?.code === "history_failed" ? N("The history could not be read. The Home Assistant log says why.") : problem(err);
    }
    this._tlBusy = false;
    this._pageDraw();
    if (this._tab === "timeline") this._render();
  }

  /**
   * A bar for each device over the last 7 days, and the hours of its rule under it. The periods come from
   * Home Assistant (timeline.py), which knows the days where it is and the hours of the rules: nothing about
   * time is worked out here but where on the bar a second is.
   */
  _timeline() {
    const bars = this._bars();
    return `${this._whatIfCard()}${bars}`;
  }

  _bars() {
    this._tlShown = null;
    const far = this._far();
    const tl = far ? this._long[this._reach] : this._tl;
    const error = far ? this._longError : this._tlError;
    const reach = this._reach || "week";
    const choice = { week: tn(7, "{n} day", "{n} days"), month: tn(30, "{n} day", "{n} days"), year: t("A year") };
    const head = (sub) => `<div class="head"><h2>${t(REACHES[reach])}</h2>${sub ? `<span class="sub">${esc(sub)}</span>` : ""}<div class="filter" role="group" aria-label="${t("How far back")}">${Object.entries(choice).map(([id, label]) => `<button type="button" data-do="reach" data-id="${id}" aria-pressed="${id === reach}">${label}</button>`).join("")}</div></div>`;
    const lead = (inner) => `<div class="card">${tl ? "" : head("")}<div class="lead">${inner}</div></div>`;
    const failed = error ? lead(`<p role="alert">${esc(t(error))}</p><button class="btn" data-do="timeline-retry">${t("Try again")}</button>`) : "";
    if (!tl) return failed || lead(`<p>${t("Loading…")}</p>`);
    const isMust = (d) => d.rule.rule === "must_stay_on";
    // The ones that must stay on come last: their bars say something else.
    const devices = drawing.withBars(tl, this._data.devices).sort((a, b) => isMust(a) - isMust(b) || byName(a, b));
    if (!devices.length) return `${failed}<div class="card big"><h2>${t("No devices yet")}</h2><button class="btn fill" data-do="add">${t("Add a device")}</button></div>`;
    const find = this._find;
    const rooms = new Map(devices.map((d) => [this._device(d.id)?.area_id || "-", this._area(d.id) || t("No room")]));
    const kinds = new Set(devices.flatMap((d) => this._kinds(d)));
    if (find.room && !rooms.has(find.room)) find.room = "";
    if (find.rule && !kinds.has(find.rule)) find.rule = "";
    const words = plain(find.text).split(/\s+/).filter(Boolean);
    const finding = Boolean(words.length || find.room || find.rule);
    const shown = finding ? devices.filter((d) => this._found(d, isMust(d) ? "must" : d.off_duty ? "off" : "on", words)) : devices;
    this._tlSeen = {
      total: devices.length,
      shown: shown.length,
      finding,
      rooms: [...rooms].sort((a, b) => (a[0] === "-") - (b[0] === "-") || a[1].localeCompare(b[1])),
      kinds: [...kinds].map((kind) => [kind, this._kindName(kind)]).sort((a, b) => a[1].localeCompare(b[1])),
    };
    this._tlShown = new Set(shown.map((d) => d.id));
    if (!shown.length) return `${failed}<div class="card big" id="nothing"><p>${t("No device matches.")}</p><button class="btn" data-do="find-clear">${t("Show all devices")}</button></div>`;
    const { lanes, sub } = (far ? drawing.longBars(tl, shown, this._forBars(), reach === "year", this._room() === 1) : drawing.weekBars(tl, shown, this._forBars())) || {};
    if (!lanes) return failed;
    return `${failed}<div class="card">${head(sub)}
      ${lanes}</div>`;
  }

  /* ---------------------------------------------------------------- the what-if clock */

  /** Which devices would be off duty at another time. Home Assistant works it out (what_if.py): nothing about rules is judged here. */
  _whatIfCard() {
    if (!this._data.devices.some((d) => d.rule.rule !== "must_stay_on")) return "";
    this._askFor ??= this._hourFrom(1);
    const [date, time] = this._askFor;
    const [first, last] = [this._today(), this._today() + 366 * 864e5].map((day) => new Date(day).toISOString().slice(0, 10));
    this._thenDrawn = this._thenHtml();
    return `<div class="card" id="what-if"><div class="head"><h2>${t("What if it were another time?")}</h2><span class="sub">${t("Which devices are off duty then, up to a year ahead.")}</span></div>
      <div class="asks" role="group" aria-label="${t("What if it were another time?")}"><input class="field" type="date" name="ask_date" min="${first}" max="${last}" value="${esc(date)}" aria-label="${t("Date")}"><input class="field" type="time" name="ask_time" value="${esc(time)}" aria-label="${t("Time")}">
        <button class="btn soft" type="button" data-do="what-if">${t("Show")}</button></div>
      <div class="then"><p role="status" ${this._thenSaid() ? "" : "hidden"}>${esc(this._thenSaid())}</p><div>${this._thenDrawn}</div></div></div>`;
  }

  /** What the answer hangs on, as far as an update tells. Not whether a device is off duty now: that changes all day. */
  _whatIfOf() {
    const { devices, pause, holiday, public_holidays: from } = this._data;
    return JSON.stringify([devices.map((d) => [d.id, d.rule, d.by_hand, d.mode, d.woken, d.woken_until, d.planned, d.problem]), pause?.on, pause?.until, holiday?.until, holiday?.devices, from]);
  }

  /** The devices of the answer that are still watched, and that the search asks for. */
  _thenRows() {
    const watched = new Map(this._data.devices.map((d) => [d.id, d]));
    return this._then.devices.filter((one) => watched.has(one.id) && (!this._tlShown || this._tlShown.has(one.id))).map((one) => ({ ...one, name: watched.get(one.id).name })).sort(byName);
  }

  _thenGroups() {
    const rows = this._thenRows();
    return [["off", t("Off duty"), true], ["maybe", t("It depends"), null], ["on", t("On duty"), false]].map(([id, title, off]) => ({ id, title, rows: rows.filter((one) => one.off === off) }));
  }

  _thenSaid() {
    if (this._asking) return t("Checking…");
    if (this._askFailed) return this._askFailed;
    if (!this._then) return "";
    return [upper(this._dayAt(this._then.at)), ...this._thenGroups().map(({ title, rows }) => `${title}: ${formatNumber(rows.length)}`)].join(" · ");
  }

  _thenHtml() {
    // While it is worked out the last answer stays: somebody may be on one of its buttons.
    if (!this._then || this._askFailed) return "";
    const { clocks, asked, rules } = this._then;
    const time = this._clock(asked[1]);
    const other = (label) => `<button class="btn" type="button" data-do="what-if-second">${label}</button>`;
    const change = {
      skipped: () => esc(t("The clocks go forward that day, so {time} does not exist. This is the moment they change.", { time })),
      first: () => `${esc(t("The clocks go back that day, so {time} comes twice. This is the first time.", { time }))} ${other(t("Show the second time"))}`,
      second: () => `${esc(t("The clocks go back that day, so {time} comes twice. This is the second time.", { time }))} ${other(t("Show the first time"))}`,
    }[clocks]?.();
    const stale = this._then.of !== this._whatIfOf() ? `<p><b>${t("Something changed since then. Show it again.")}</b></p>` : "";
    const row = ({ id, name, off, why, hangs_on: places }) => {
      const rule = rules.get(id);
      const says = why === "rule" ? (off === null ? t("Depends on: {what}", { what: this._hangsOn(rule, places) }) : upper(t("its rule: {rule}", { rule: lower(this._rule(rule)) }))) : t(WHAT_IF[why] || WHAT_IF.problem);
      return `<div class="row"><button class="open" type="button" data-do="device" data-id="${esc(id)}" data-within="then"><span class="ico"><ha-icon aria-hidden="true" icon="${this._icon(id)}"></ha-icon></span><span><b>${esc(this._name(id, name))}</b><small>${esc(says)}</small></span></button></div>`;
    };
    // A name that starts with "find-" is not kept with the user: see _folded.
    const open = (id) => this._folds[`find-then-${id}`] ?? id !== "on";
    const groups = this._thenGroups().filter(({ rows }) => rows.length);
    return `${change ? `<p>${change}</p>` : ""}${stale}${groups.map(({ id, title, rows }) => `<details class="counted" data-fold="find-then-${id}" ${open(id) ? "open" : ""}><summary>${title}<span class="count">${formatNumber(rows.length)}</span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>${rows.map(row).join("")}</details>`).join("")}
      <p class="about">${t("From what is known now. Not counted: what somebody does until then, rules and events that are changed, a holiday that starts by itself, an outage, and the boot delay. Devices that must stay on are left out.")}</p>`;
  }

  /** The conditions nobody knows ahead, by their places in the rule: "TV plug", or in words when it has no name. */
  _hangsOn(rule, places) {
    const all = everything(rule);
    const names = places.map((place) => all[place]).filter(Boolean).map((c) =>
      c.entity ? this._entityName(readsOf(c)) : c.person ? this._entityName(c.person) : c.rule === "follows" ? this._watchedName(c.device) : c.rule in CONDITIONS || c.rule === "switch" ? this._condition(c, false, true) : t("not known"));
    return [...new Set(names)].join(" · ") || t("not known");
  }

  /** Only what changed: it is read out, and somebody may be on one of its buttons or in one of the two fields. */
  _drawThen() {
    const [said, box] = this._main.querySelector(".then")?.children || [];
    if (!said) return;
    const text = this._thenSaid();
    if (said.textContent !== text) said.textContent = text;
    said.hidden = !text;
    const html = this._thenHtml();
    if (this._thenDrawn === html) return;
    this._thenDrawn = html;
    const focused = box.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement : null;
    const fold = focused?.matches("summary") ? focused.parentElement.dataset.fold : "";
    box.innerHTML = html;
    if (fold) box.querySelector(`[data-fold="${CSS.escape(fold)}"] > summary`)?.focus({ preventScroll: true });
    else if (focused) this._focusAgain(focused.dataset);
  }

  async _whatIf(second = false) {
    if (this._asking) return;
    const asked = second === null ? this._then.asked : ["ask_date", "ask_time"].map((name) => this._main.querySelector(`[name=${name}]`).value);
    const later = second === null ? this._then.clocks === "first" : false;
    this._askFailed = "";
    if (!asked[0] || !asked[1]) {
      this._askFailed = t(WHAT_IF_FAILED.what_if_time);
      return this._drawThen();
    }
    this._asking = true;
    this._drawThen();
    const of = this._whatIfOf();
    const rules = new Map(this._data.devices.map((d) => [d.id, d.rule]));
    try {
      const found = await this._hass.callWS({ type: "off_duty/what_if", at: asked.join("T").slice(0, 16), ...(later ? { second: true } : {}) });
      this._then = { ...found, asked, of, rules };
    } catch (err) {
      this._then = null;
      this._askFailed = t(WHAT_IF_FAILED[err?.code] || problem(err));
    }
    this._asking = false;
    if (this._data) this._drawThen();
  }

  /* ---------------------------------------------------------------- texts */

  _device(id) {
    return this._hass.devices?.[id];
  }

  _area(id) {
    return this._hass.areas?.[this._device(id)?.area_id]?.name || "";
  }

  /** The name of a room. Of one that is gone its id: that is all there is left of it. */
  _roomName(id) {
    return this._hass.areas?.[id]?.name || id || "";
  }

  /** The name of an entity. Of one of its attributes, written as "media_player.x (source)": "Receiver (Source)". */
  _entityName(id) {
    const state = this._hass.states[id];
    if (state) return state.attributes.friendly_name || id;
    const [, entity, attribute] = ENTITY_ATTRIBUTE.exec(id || "") || [];
    return entity ? `${this._entityName(entity)} (${this._attributeName(this._hass.states[entity], attribute)})` : id;
  }

  _attributeName(state, attribute) {
    return (state && this._hass.formatEntityAttributeName?.(state, attribute)) || attribute;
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
    // Not hour12: with it, some browsers write "00:15 pm" for a quarter past noon.
    const hourCycle = { 12: "h12", 24: "h23" }[locale.time_format];
    const timeZone = locale.time_zone === "server" ? this._hass.config.time_zone : undefined;
    const usesTime = options.hour ? { hourCycle } : {};
    return new Intl.DateTimeFormat(this._locale(), { ...options, ...usesTime, timeZone });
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
    if (at === day.format(new Date())) return t("Today");
    if (at === day.format(new Date(Date.now() - 864e5))) return t("Yesterday");
    const year = this._format({ year: "numeric" });
    const other = year.format(new Date(iso)) === year.format(new Date()) ? {} : { year: "numeric" };
    return this._format({ weekday: "short", day: "numeric", month: "short", ...other }).format(new Date(iso));
  }

  _monthDay(text) {
    const [month, day] = text.split("-").map(Number);
    const language = this._locale();
    return new Intl.DateTimeFormat(language, { day: "numeric", month: "short", timeZone: "UTC" }).format(Date.UTC(2024, month - 1, day));
  }

  /** A day as "2027-10-03" in words: "3 Oct 2027", without the year when it is this one. */
  _aboutDay(day) {
    const [year, month, date] = day.split("-").map(Number);
    const other = String(year) === new Intl.DateTimeFormat("en", { year: "numeric", timeZone: this._hass.config?.time_zone }).format(new Date()) ? {} : { year: "numeric" };
    return new Intl.DateTimeFormat(this._locale(), { day: "numeric", month: "short", ...other, timeZone: "UTC" }).format(Date.UTC(year, month - 1, date));
  }

  /** "23:00", or "11:00 pm" for who uses that. */
  _clock(text) {
    const [hour, minute] = text.split(":").map(Number);
    const hourCycle = { 12: "h12", 24: "h23" }[this._hass.locale?.time_format];
    return new Intl.DateTimeFormat(this._locale(), { hour: "2-digit", minute: "2-digit", hourCycle, timeZone: "UTC" }).format(Date.UTC(2024, 0, 1, hour, minute));
  }

  /** A moment as a time of day where Home Assistant is, which can be another time zone than this device's. */
  _clockAt(at) {
    const hourCycle = { 12: "h12", 24: "h23" }[this._hass.locale?.time_format];
    return new Intl.DateTimeFormat(this._locale(), { hour: "2-digit", minute: "2-digit", hourCycle, timeZone: this._hass.config?.time_zone }).format(at);
  }

  /** A moment as "Mon 28 Dec, 19:00" where Home Assistant is, or only the day. With the year when it is far away. */
  _dayAt(at, time = true) {
    const far = Math.abs(new Date(at) - Date.now()) > 300 * 864e5 ? { year: "numeric" } : {};
    const hourCycle = { 12: "h12", 24: "h23" }[this._hass.locale?.time_format];
    const clock = time ? { hour: "2-digit", minute: "2-digit", hourCycle } : {};
    return new Intl.DateTimeFormat(this._locale(), { weekday: "short", day: "numeric", month: "short", ...far, ...clock, timeZone: this._hass.config?.time_zone }).format(new Date(at));
  }

  /** From when to when an event of a calendar is. An all-day event ends at midnight: its last day is the one before. */
  _span(event) {
    // On one day: the day is said once.
    const sameDay = this._dayAt(event.start, false) === this._dayAt(event.end, false);
    if (!event.all_day) return t("{start} to {end}", { start: this._dayAt(event.start), end: sameDay ? this._clockAt(new Date(event.end)) : this._dayAt(event.end) });
    const [start, end] = [this._dayAt(event.start, false), this._dayAt(new Date(event.end) - 3600000, false)];
    return start === end ? t("{day}, all day", { day: start }) : t("{start} to {end}, all day", { start, end });
  }

  /** The events of the calendars that are chosen in the editor: the panel cannot read them itself. */
  async _readCalendars(id) {
    const dialog = this._dialog;
    const wanted = this._leavesNow().filter((condition) => condition.rule === "calendar").map((condition) => condition.entity).filter((entity) => entity && !(entity in this._calendars));
    if (!wanted.length) return;
    // Null while they are read, and when they cannot be read.
    for (const entity of wanted) this._calendars[entity] = null;
    try {
      Object.assign(this._calendars, (await this._hass.callWS({ type: "off_duty/device", device_id: id, calendars: [...new Set(wanted)] })).calendars);
    } catch (err) {
      for (const entity of wanted) delete this._calendars[entity];
    }
    if (this._dialog === dialog) this._say();
  }

  /** The nights between these sunsets and sunrises, moved by the offsets in minutes, as sun_windows in rules.py makes them. */
  _nights(sunsets, sunrises, startOffset, endOffset) {
    const [sets, rises] = [sunsets, sunrises].map((list) => list.map((iso) => new Date(iso).getTime()));
    const nights = [];
    if (rises.length && !(sets[0] <= rises[0])) nights.push([null, rises[0] + endOffset * 60000]);
    for (const set of sets) {
      const rise = rises.find((at) => at > set);
      nights.push([set + startOffset * 60000, rise === undefined ? null : rise + endOffset * 60000]);
    }
    return nights.filter(([start, end]) => start === null || end === null || start < end);
  }

  /** 1 January 2024 was a Monday. */
  _weekday(day) {
    return new Intl.DateTimeFormat(this._locale(), { weekday: "short", timeZone: "UTC" }).format(Date.UTC(2024, 0, 1 + WEEKDAYS.indexOf(day)));
  }

  /** "Mon to Fri", or nothing for every day. */
  _weekdays(days) {
    if (!days || days.length === 7) return "";
    const at = WEEKDAYS.filter((day) => days.includes(day));
    const row = at.length > 2 && WEEKDAYS.indexOf(at.at(-1)) - WEEKDAYS.indexOf(at[0]) === at.length - 1;
    return row ? t("{first} to {last}", { first: this._weekday(at[0]), last: this._weekday(at.at(-1)) }) : at.map((day) => this._weekday(day)).join(", ");
  }

  /** Which weeks these times count in: "odd weeks", "14 days on, 14 days off, from 23 Dec 2026", and "not on public holidays". Nothing for every week. */
  _repeats({ weeks, cycle, public_holidays: way }) {
    const holidays = way ? t(way === "skip" ? N("not on public holidays") : N("public holidays as Sundays")) : "";
    const days = (n) => tn(n, "{n} day", "{n} days");
    const which = cycle ? t("{on} on, {off} off, from {date}", { on: days(cycle.on), off: days(cycle.off), date: this._date(cycle.from) }) : weeks ? lower(t(weeks === "odd" ? N("Odd weeks") : N("Even weeks"))) : "";
    return [which, holidays].filter(Boolean).join(" · ");
  }

  /** The days times count on: "Mon to Fri · odd weeks", or nothing for all of them. */
  _daysSaid(rule) {
    return [this._weekdays(rule.days), this._repeats(rule)].filter(Boolean).join(" · ");
  }

  _date(iso) {
    const language = this._locale();
    return new Intl.DateTimeFormat(language, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${iso}T00:00Z`));
  }

  /** The rule as a sentence: "Off duty when TV plug is off and between 1 Nov and 31 Mar, every year". */
  _rule(rule, mine = false) {
    const said = this._ruleSaid(rule, mine);
    // Its on duty hours are said the other way round, and "after 3 min" would read as part of those.
    const waits = this._onDutyHours(rule) ? said : this._waitsSaid(said, rule);
    // Each with a word of its own: "never when A, never while B" cannot be read as a part of the rule.
    return exceptionsOf(rule).reduce((text, exception) => this._besides(text, exception, mine), waits);
  }

  /** A rule with its wait, and the waits at other hours: "…, after 10 min (23:00 to 07:00: at once)". */
  _waitsSaid(text, rule) {
    const plain = plainWait(rule);
    const said = plain ? t("{rule}, after {time}", { rule: text, time: this._duration(plain) }) : text;
    const others = waitsOf(rule).map(({ from, to, minutes }) => {
      const hours = t("{start} to {end}", { start: this._clock(from), end: this._clock(to) });
      return minutes ? t("{hours}: after {time}", { hours, time: this._duration(minutes) }) : t("{hours}: at once", { hours });
    });
    return others.length ? t("{text} ({repeats})", { text: said, repeats: others.join(", ") }) : said;
  }

  /** The minutes of a wait that begins now, going by the clock of Home Assistant. As wait_at in rules.py. */
  _waitNow(rule) {
    const clock = new Intl.DateTimeFormat("en-GB", { timeZone: this._hass.config?.time_zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date());
    return waitsOf(rule).find((one) => inHours(clock, one))?.minutes ?? plainWait(rule);
  }

  _ruleSaid(rule, mine) {
    if (this._onDutyHours(rule)) {
      const times = { start: this._clock(rule.start), end: this._clock(rule.end), days: this._weekdays(rule.days) };
      const said = times.days ? t("On duty {days} from {start} to {end}", times) : t("On duty every day from {start} to {end}", times);
      const repeats = this._repeats(rule);
      return repeats ? t("{text} ({repeats})", { text: said, repeats }) : said;
    }
    return t("Off duty {when}", { when: this._whenSaid(shape(rule), mine) });
  }

  /** A rule with one more of its exceptions: "…, never when House mode is Guest". "Never whenever" is not a sentence, and "never not while" is hard to read. */
  _besides(text, { negate, ...rule }, mine) {
    if (rule.rule === "follows") return t("{rule}, never {when}", { rule: text, when: t(negate ? N("while {device} is on duty") : N("while {device} is off duty"), { device: this._watchedName(rule.device) }) });
    // Those have a text of their own for the other way round. See _turned.
    if (negate && !["entity", "away", "dates"].includes(rule.rule)) return t("{rule}, only {when}", { rule: text, when: this._condition(rule, mine) });
    return t("{rule}, never {when}", { rule: text, when: this._condition({ ...rule, ...(negate ? { negate } : {}) }, mine) });
  }

  /** Conditions and groups as one clause: "when TV plug is off and while nobody is home". */
  _whenSaid({ join, items }, mine) {
    const several = items.length > 1 || items[0]?.conditions?.length > 1;
    const say = (condition) => this._condition(condition, mine, several);
    const chain = (said, text) => said.reduce((first, second) => t(text, { first, second }));
    const plain = { and: N("{first} and {second}"), or: N("{first} or {second}") };
    if (!items.some((item) => item.conditions)) {
      // "A or B", and with more: "A, B or C".
      const said = items.map(say);
      return said.length < 3 ? chain(said, plain[join]) : t(plain[join], { first: chain(said.slice(0, -1), N("{first}, {second}")), second: said.at(-1) });
    }
    // With groups: a comma where one item ends, so "A, or B and C" is A, or both B and C. A group of "or" in
    // a rule of "and" would still read two ways, so it starts with "either".
    const said = items.map((item) => {
      if (!item.conditions) return say(item);
      const inside = chain(item.conditions.map(say), plain[item.join]);
      return item.join === "or" && join === "and" && item.conditions.length > 1 ? t("either {conditions}", { conditions: inside }) : inside;
    });
    return chain(said, join === "and" ? N("{first}, and {second}") : N("{first}, or {second}"));
  }

  /** A rule that is only the hours the device is in use: said as "On duty …", not as "Off duty outside …". Not one with exceptions: "On duty …, never …" would be the opposite. */
  _onDutyHours(rule) {
    return (rule.rule === "times" || (rule.rule === "weeks" && patterned(rule))) && Boolean(rule.on_duty) && !rule.second;
  }

  /** How many of the 168 hours of a week the device is off duty with these on duty hours. Equal times are 24 hours. */
  _hoursOff(rule) {
    const [start, end] = [rule.start, rule.end].map((clock) => Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3, 5)));
    const minutes = ((end - start + 1439) % 1440) + 1;
    return Math.round((168 - (minutes * (rule.days?.length ?? 7)) / 60) * 10) / 10;
  }

  /** The states of an entity condition in words: "off, standby or idle". `among`: beside other conditions, so brackets say where the list begins and ends. */
  _states(rule, among) {
    // Somebody who only looks is not sent what an attribute has to say.
    const states = rule.attribute ? statesOf(rule).map((state) => (state ? cut(state) : "…")) : statesOf(rule);
    if (states.length < 2) return states[0];
    const said = t("{first} or {second}", { first: states.slice(0, -1).reduce((first, second) => t("{first}, {second}", { first, second })), second: states.at(-1) });
    return among ? `(${said})` : said;
  }

  /** `mine` is for the rule editor, which speaks to the one who writes the rule. `among`: it is one of several conditions. */
  _condition(rule, mine = false, among = false) {
    if (rule.negate) return this._turned(rule, mine, among);
    const entity = rule.entity && this._entityName(readsOf(rule));
    switch (rule.rule) {
      case "plug_off":
        return t("when {entity} is off", { entity });
      case "plug_power":
        return t("when {entity} draws less than {watts} W for {minutes} min", { ...rule, entity });
      case "times": {
        const times = { start: this._clock(rule.start), end: this._clock(rule.end), days: this._daysSaid(rule) };
        if (rule.on_duty) return times.days ? t("outside {start} to {end} ({days})", times) : t("outside {start} to {end}", times);
        return times.days ? t("between {start} and {end} ({days})", times) : t("between {start} and {end}", times);
      }
      case "dates":
        return t("between {start} and {end}, every year", { start: this._monthDay(rule.start), end: this._monthDay(rule.end) });
      case "sun_down": {
        if (rule.below !== undefined) return t("while the sun is below {degrees}°", { degrees: formatNumber(rule.below) });
        if (!rule.start_offset && !rule.end_offset) return t("while the sun is down");
        const at = (minutes, after, before, exact) => t(minutes > 0 ? after : minutes < 0 ? before : exact, { minutes: formatNumber(Math.abs(minutes || 0)) });
        return t("from {start} to {end}", {
          start: at(rule.start_offset, N("{minutes} min after sunset"), N("{minutes} min before sunset"), N("sunset")),
          end: at(rule.end_offset, N("{minutes} min after sunrise"), N("{minutes} min before sunrise"), N("sunrise")),
        });
      }
      case "entity":
        return t("when {entity} is {state}", { entity, state: this._states(rule, among) });
      case "number": {
        const values = { entity, limit: this._limit(rule), minutes: formatNumber(rule.minutes ?? 5) };
        if (rule.minutes === 0) return rule.below !== undefined ? t("when {entity} is under {limit}", values) : t("when {entity} is over {limit}", values);
        return rule.below !== undefined ? t("when {entity} is under {limit} for {minutes} min", values) : t("when {entity} is over {limit} for {minutes} min", values);
      }
      case "idle": {
        const values = { entity, hours: formatNumber(rule.hours) };
        return rule.states ? t("when {entity} was not {state} for {hours} h", { ...values, state: this._states(rule, true) }) : t("when {entity} was not used for {hours} h", values);
      }
      case "room":
        return t("when {room} has been empty for {minutes} min", { room: this._roomName(rule.room), minutes: formatNumber(rule.minutes) });
      case "follows":
        return t("whenever {device} is off duty", { device: this._watchedName(rule.device) });
      case "gone":
        return t("when {device} has been gone for {minutes} min", { device: this._watchedName(rule.device), minutes: formatNumber(rule.minutes) });
      case "away":
        return rule.person ? t("when {person} is away", { person: this._entityName(rule.person) }) : t("while nobody is home");
      case "calendar":
        return rule.word ? t("during events of {calendar} with “{word}”", { calendar: entity, word: rule.word }) : t("during events of {calendar}", { calendar: entity });
      case "no_answer":
        // Somebody who only looks is not sent the address.
        if (!rule.host) return t("when its address does not answer for {minutes} min", { minutes: formatNumber(rule.minutes ?? 2) });
        return t("when {host} does not answer for {minutes} min", { host: rule.host, minutes: formatNumber(rule.minutes ?? 2) });
      case "template":
        return mine ? t("while your template is true") : t("while its template is true");
      case "saved":
        return t("when its saved condition is met, which is not there any more");
      case "switch":
        return t("when its Off Duty switch is on");
      default:
        return t("only when set by hand");
    }
  }

  /**
   * A condition that is turned round: "except while the sun is down", and beside others "not while the sun is down".
   * Some have a text of their own: "not nobody" is hard to read, and "not every year" or "not whenever" is something else.
   */
  _turned({ negate, ...rule }, mine, among) {
    if (rule.rule === "entity") return t("when {entity} is not {state}", { entity: this._entityName(readsOf(rule)), state: this._states(rule, among) });
    if (rule.rule === "follows") return t("whenever {device} is on duty", { device: this._watchedName(rule.device) });
    if (rule.rule === "away") return rule.person ? t("when {person} is home", { person: this._entityName(rule.person) }) : t("while somebody is home");
    if (rule.rule === "dates") return t("outside {start} to {end}, every year", { start: this._monthDay(rule.start), end: this._monthDay(rule.end) });
    const condition = this._condition(rule, mine, among);
    return among ? t("not {condition}", { condition }) : t("except {condition}", { condition });
  }

  /** The limit of a number rule in the unit of its entity: "5 °C". That is the unit of its state: an attribute has none. */
  _limit(rule) {
    return withUnit(this._number(rule.below ?? rule.above, 10), rule.attribute ? "" : this._unitOf(rule.entity));
  }

  _unitOf(id) {
    return this._hass.states[id]?.attributes.unit_of_measurement || "";
  }

  /** A reason from the log in the user's language, with names for entity ids and dates as people write them. */
  _reason(text) {
    const found = this._reasons(text);
    if (!found) return text.replace(/\b[a-z_]+\.[a-z0-9_]+\b/g, (id) => this._entityName(id));
    return found.map(([written, shown], index) => (!index || this._startsWithName(written) ? shown : lower(shown))).reduce((first, second) => t("{first} and {second}", { first, second }));
  }

  /** The reasons in a text, one or several joined with "and", each as written and as shown. Nothing when it is not what Off Duty writes. */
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

  /** A reason that begins with the name of an entity, a device or a room, which keeps its capital in a sentence. */
  _startsWithName(text) {
    return !/^not: /i.test(text) && (/^[a-z_]+\.\w+(?: \([^()]+\))? (?:is|was) /.test(text) || / is (off duty|away)$/.test(text) || / has been (?:empty|gone) for [\d.e+-]+ min$/.test(text));
  }

  _knownReason(text) {
    for (const [reason, pattern] of REASON_PATTERNS) {
      const values = pattern.exec(text)?.groups;
      if (values === undefined && !pattern.test(text)) continue;
      const shown = { ...values };
      if (shown.reason) {
        const inner = this._knownReason(shown.reason);
        if (!inner) continue;
        shown.reason = this._startsWithName(shown.reason) ? inner : lower(inner);
      }
      if (shown.entity) shown.entity = this._entityName(shown.entity);
      if (shown.limit) shown.limit = shown.limit.replace(/^-?[\d.]+(?:e[+-]?\d+)?/, (number) => this._number(number, 10));
      if (shown.new) shown.new = this._entityName(shown.new);
      if (shown.automations) shown.automations = shown.automations.split(", ").map((id) => this._entityName(id)).join(", ");
      for (const key of ["date", "first", "last"]) if (shown[key]) shown[key] = this._date(shown[key]);
      if (/^\d\d:\d\d$/.test(shown.time || "")) shown.time = this._clock(shown.time);
      for (const key of ["watts", "minutes", "degrees", "hours", "kwh"]) if (shown[key]) shown[key] = Number(shown[key]);
      for (const key of ["start", "end"]) if (shown[key]) shown[key] = shown[key].includes(":") ? this._clock(shown[key]) : this._monthDay(shown[key]);
      return t(reason, shown);
    }
    return "";
  }

  /** The name of a device a rule follows. One that is gone from Home Assistant has none. */
  _watchedName(id) {
    const device = this._device(id);
    const name = this._data?.devices.find((d) => d.id === id)?.name || device?.name_by_user || device?.name;
    return name ? this._name(id, name) : t("another device");
  }

  /** Why the device cannot follow `target`, or nothing. As follow_problem in rules.py; `rules` is a Map of every watched device's rule. */
  _followProblem(rules, id, target) {
    if (target === id) return "follow_self";
    if (!rules.has(target) || (this._hass.devices && !this._hass.devices[target])) return "follow_gone";
    if (rules.get(target).rule === "must_stay_on") return "follow_must_stay_on";
    return this._leadsBack(rules, id, target) ? "follow_loop" : "";
  }

  /** Whether the rule of `target` needs the answer of this device, however long the chain. As _leads_back in rules.py. */
  _leadsBack(rules, id, target) {
    const seen = new Set([target]);
    const waiting = [target];
    while (waiting.length) {
      for (const next of leansOn(rules.get(waiting.pop()))) {
        if (next === id) return true;
        if (!seen.has(next)) {
          seen.add(next);
          waiting.push(next);
        }
      }
    }
    return false;
  }

  /** The persons of Home Assistant. One without a device tracker is never located. */
  _people() {
    return Object.values(this._hass.states)
      .filter((s) => s.entity_id.startsWith("person."))
      .map((s) => ({ id: s.entity_id, name: this._entityName(s.entity_id), tracked: Boolean(s.attributes.device_trackers?.length), state: s.state, changed: s.last_changed }))
      .sort(byName);
  }

  /** The persons an away rule waits for: the one it names, or everybody who can be located. As away_people in devices.py. */
  _awayPeople(rule) {
    return this._people().filter((p) => (rule.person ? p.id === rule.person : p.tracked));
  }

  /** Why an away rule cannot work, or nothing. The server also refuses a tracker of the device's own integration. */
  _awayProblem(rule) {
    const people = this._awayPeople(rule);
    if (!people.length) return rule.person ? "away_gone" : "away_nobody";
    return people.every((p) => p.tracked) ? "" : "away_untracked";
  }

  _rules() {
    return new Map(this._data.devices.map((d) => [d.id, d.rule]));
  }

  /** The name, with the room when another device has the same name: "Android TV (Kitchen)". */
  _name(id, name) {
    const room = this._sameName?.get(name)?.size > 1 && this._area(id);
    return room ? `${name} (${room})` : name;
  }

  _findSameNames() {
    this._sameName = new Map();
    const log = (this._log || []).map((l) => ({ id: l.device_id, name: l.name }));
    for (const { id, name } of [...(this._data?.devices || []), ...(this._data?.suggestions.items || []), ...log]) {
      if (!this._sameName.has(name)) this._sameName.set(name, new Set());
      this._sameName.get(name).add(id);
    }
  }

  /** "45 min", or "2 h 30 min" from two hours on. */
  _duration(minutes) {
    const rest = minutes % 60;
    if (minutes < 120) return `${formatNumber(minutes)} ${t("min")}`;
    return `${formatNumber((minutes - rest) / 60)} ${t("h")}${rest ? ` ${formatNumber(rest)} ${t("min")}` : ""}`;
  }

  _where(device) {
    return [this._area(device.id), device.integration].filter(Boolean).join(" · ");
  }

  _seconds(iso) {
    return Math.max(0, Math.round((new Date(iso) - Date.now()) / 1000));
  }

  _countdown(iso) {
    const left = this._seconds(iso);
    if (!left) return t("Setting up now");
    return left < 120 ? t("Setting up in {n} s", { n: left }) : t("Setting up in {n} min", { n: Math.round(left / 60) });
  }

  /** A device whose boot delay ends when it answers: "Waiting for an answer · 49 s at most". */
  _untilAnswer(iso) {
    const left = this._seconds(iso);
    if (!left) return t("Setting up now");
    return t("Waiting for an answer · {time} at most", { time: left < 120 ? `${formatNumber(left)} ${t("s")}` : this._duration(Math.round(left / 60)) });
  }

  /** A device whose integration starts after others: "Waiting for NAS · 9 min at most". */
  _untilBack(names, iso) {
    const left = this._seconds(iso);
    if (!left) return t("Setting up now");
    return t("Waiting for {names} · {time} at most", { names, time: left < 120 ? `${formatNumber(left)} ${t("s")}` : this._duration(Math.round(left / 60)) });
  }

  /** Several devices by name, in one line. */
  _namesOf(ids) {
    return new Intl.ListFormat(this._locale(), { type: "conjunction" }).format(ids.map((id) => this._watchedName(id)));
  }

  /** A device whose integration did not start: "Did not start · try 3 of 4 in 2 min". Without a next try, Home Assistant is trying. */
  _trying(done, total, iso) {
    const left = iso ? this._seconds(iso) : 0;
    const values = { next: Number(done) + 1, total: Number(total), n: left < 120 ? left : Math.round(left / 60) };
    const next = !iso ? t("Home Assistant is trying again") : !left ? t("try {next} of {total} now", values) : left < 120 ? t("try {next} of {total} in {n} s", values) : t("try {next} of {total} in {n} min", values);
    return `${t("Did not start")} · ${next}`;
  }

  /** What the editor says under "If it does not start": the waits between that many tries, 1 minute and then twice as long each time. */
  _triesText(tries) {
    const waits = Array.from({ length: Math.max(0, tries - 1) }, (_, i) => formatNumber(2 ** i));
    if (!waits.length) return t("Does not try again. Alerts as the settings say.");
    return t("Waits {minutes} min between tries. Alerts only after the last one.", { minutes: new Intl.ListFormat(this._locale(), { type: "conjunction" }).format(waits) });
  }

  /** A device whose rule holds, but not long enough yet: "Its plug is off for 1 min · off duty in 2 min". */
  _waiting(reason, since, until) {
    const held = since ? Math.floor(Math.max(0, Date.now() - new Date(since)) / 60000) : 0;
    const left = this._seconds(until);
    const next = !left ? t("Off duty now") : left < 120 ? t("off duty in {n} s", { n: left }) : t("off duty in {time}", { time: this._duration(Math.round(left / 60)) });
    return `${held ? t("{reason} for {time}", { reason, time: this._duration(held) }) : reason} · ${next}`;
  }

  /* ---------------------------------------------------------------- drawing */

  _renderHeader() {
    if (!this._translated) return;
    const header = this.shadowRoot.querySelector("header");
    const looks = this._onlyLooks();
    header.innerHTML = `
      <div class="bar">
        ${this._narrow ? `<button class="menu" data-do="menu" aria-label="${t("Open the sidebar")}"><ha-icon aria-hidden="true" icon="mdi:menu"></ha-icon></button>` : ""}
        <h1>Off Duty</h1>
        ${looks ? (this._denied ? "" : `<span class="chip ro">${t("Read only")}</span>`) : ""}
      </div>
      <div class="tabs" role="tablist" aria-label="Off Duty" ${this._denied ? "hidden" : ""}>
        ${Object.entries(TABS)
          .filter(([key]) => !this._denied && !(looks && key === "settings"))
          .map(([key, label]) => `<button class="tab" role="tab" id="tab-${key}" aria-controls="panel" data-do="tab" data-tab="${key}" aria-selected="${key === this._tab}" tabindex="${key === this._tab ? 0 : -1}">${t(label)}</button>`)
          .join("")}
      </div>`;
    this._main.setAttribute("aria-labelledby", `tab-${this._tab}`);
  }

  _showTab(tab) {
    this._tab = tab;
    this._scrollBack = 0;
    this._unsaved = 0;
    // What was ticked is for the list somebody was looking at.
    if (tab !== "overview") this._pickMode(false);
    this._arranging = false;
    for (const el of this.shadowRoot.querySelectorAll(".tab")) {
      el.setAttribute("aria-selected", String(el.dataset.tab === tab));
      el.tabIndex = el.dataset.tab === tab ? 0 : -1;
    }
    this._main.setAttribute("aria-labelledby", `tab-${tab}`);
    this._render();
    this.shadowRoot.querySelector(".scroll").scrollTop = 0;
    this._loadComing();
    if (tab === "log") this._loadLog();
    if (tab === "timeline") this._loadBars();
    if (tab === "settings") {
      this._loadUsers();
      this._mapAgain();
    }
  }

  _leave(tab) {
    this._showTab(tab);
    this.shadowRoot.querySelector(`#tab-${tab}`).focus();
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
    // Nothing is drawn again under a section that is being dragged: that happens when it is let go.
    if (!this._translated || this._letGo) return;
    this._findSameNames();
    if (this._menu && (this._tab !== "overview" || this._arranging || !this._data?.devices.some((d) => d.id === this._menu.id))) this._closeMenu(false);
    // Keep the keyboard focus where it was: an update redraws the buttons.
    const focused = this._main.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement : null;
    const active = focused?.dataset;
    const fold = focused?.matches("summary") ? focused.parentElement.dataset.fold : "";
    this._drawnFor = this._room();
    this._broad = false;
    this._tlSeen = null;
    // The two fields of the what-if clock stay the same ones: somebody may be typing in them.
    const asks = this._tab === "timeline" ? this._main.querySelector(".asks") : null;
    this._main.innerHTML = this._denied
      ? `<div class="card big"><h2>${t("You have no access to Off Duty")}</h2><p>${t("An administrator can let you look: in Off Duty, under Settings, at Who sees the panel.")}</p><button class="btn" data-do="retry">${t("Try again")}</button></div>`
      : this._error
      ? `<div class="card big"><h2>${t("Can't show Off Duty")}</h2><p>${esc(t(this._error))}</p>
         <p>${t("It may still be starting. If this stays, look at the integrations in Settings.")}</p><button class="btn fill" data-do="retry">${t("Try again")}</button></div>`
      : !this._data || (this._tab === "overview" && !this._laidOut)
        ? `<div class="card"><div class="lead"><p>${t("Loading…")}</p></div></div>`
        : { overview: () => (this._arranging ? this._arrange() : this._overview()), timeline: () => this._timeline(), log: () => this._logTable(), settings: () => this._settings() }[this._tab]();
    this._main.parentElement.parentElement.toggleAttribute("data-wide", this._broad);
    if (asks) this._main.querySelector(".asks")?.replaceWith(asks);
    if (focused?.closest(".asks")) focused.focus({ preventScroll: true });
    else this._focusAgain(active);
    if (fold) this._main.querySelector(`[data-fold="${CSS.escape(fold)}"] > summary`)?.focus({ preventScroll: true });
    // Nothing to choose from: no overview, or no device on it.
    if (this._picking && !(this._tab === "overview" && !this._error && this._data?.devices.length)) this._pickMode(false, false);
    this._drawFinder();
    this._drawPicked();
    this._markSection();
  }

  /* ---------------------------------------------------------------- search and filter */

  /** Whether the overview is narrowed to some of the devices. */
  _finding() {
    return Object.values(this._find).some((value) => value.trim());
  }

  _findBy(what, value) {
    clearTimeout(this._typing);
    this._find[what] = value;
    this._render();
  }

  /** A letter in the search field. A long list is drawn again when the typing stops for a moment, so no letter has to wait for it. */
  _typed(text) {
    clearTimeout(this._typing);
    if (this._data.devices.length <= 60) return this._findBy("text", text);
    this._typing = setTimeout(() => this._findBy("text", text), 150);
  }

  /** The words of the rule select: every kind of condition a rule can have. */
  _kindName(kind) {
    const other = { saved: SAVED, must_stay_on: N("Must stay on"), manual: N("By hand, in this panel"), switch: N("With a switch for automations") };
    return t(other[kind] || CONDITIONS[kind] || kind);
  }

  _kinds(device) {
    return leaves(device.rule).map((condition) => condition.rule);
  }

  /** Whether a device is one the search asks for. `list` is the list it is in: "must stay on" finds those too. */
  _found(device, list, words) {
    const { room, rule } = this._find;
    if (room && (this._device(device.id)?.area_id || "-") !== room) return false;
    if (rule && !this._kinds(device).includes(rule)) return false;
    if (!words.length) return true;
    // What somebody sees of it, in their language, and where it is.
    const said = device.rule.rule === "must_stay_on" ? "" : this._rule(device.rule);
    const reason = device.off_duty && device.reason ? this._reason(device.reason) : "";
    const text = plain([this._name(device.id, device.name), this._area(device.id), device.integration, said, reason, this._from(device), device.from ? "" : device.rule.note, device.exercise?.due ? device.rule.exercise_text : "", list === "off" ? device.rule.stored_at : "", list === "off" && device.lent ? this._lentSaid(device.lent) : "", t(LISTS[list])].filter(Boolean).join("\n"));
    return words.every((word) => text.includes(word));
  }

  _addButton() {
    return `<button class="btn fill" type="button" data-do="add"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Add a device")}</button>`;
  }

  /**
   * The search field and the filters above the overview. They are outside the page, which is drawn again with
   * every update: the field keeps its focus, its caret and a word that is half typed. The filters are only
   * drawn again when they changed, so an open list of rooms stays open.
   */
  _drawFinder() {
    const log = this._tab === "log" && !this._error && Boolean(this._data) && Boolean(this._log?.length) && this._logSeen;
    const seen = this._seen;
    const line = this._tab === "timeline" && !this._error && Boolean(this._data) && this._tlSeen;
    const shows = Boolean(log) || Boolean(line) || (this._tab === "overview" && !this._arranging && !this._error && this._laidOut && Boolean(this._data?.devices.length) && Boolean(seen));
    this._finder.hidden = !shows;
    if (!shows) return;
    if (!this._finder.firstChild) {
      this._finder.innerHTML = `<div class="seek"><input class="field search" type="search" name="find" autocomplete="off" autocorrect="off" spellcheck="false"></div>
        <div class="filter" role="group"></div><div class="shown" hidden><span role="status"></span><button class="btn" type="button" data-do="find-clear"></button></div>`;
      this._finder.querySelector(".search").value = this._find.text;
    }
    const [seek, filter, shown] = this._finder.children;
    const field = seek.firstChild;
    // The log has no search field: its lines are found by device and by what went wrong.
    seek.hidden = field.hidden = Boolean(log);
    // Beside the search on the overview, where the devices are.
    const add = seek.querySelector("[data-do=add]");
    if (this._tab !== "overview" || this._onlyLooks()) add?.remove();
    else if (!add) seek.insertAdjacentHTML("beforeend", this._addButton());
    const chip = (act, id, label, n, pressed) => `<button type="button" data-do="${act}" data-id="${id}" aria-pressed="${pressed}">${label} <span class="count">${formatNumber(n)}</span></button>`;
    const option = (value, label, chosen) => `<option value="${esc(value)}" ${value === chosen ? "selected" : ""}>${esc(label)}</option>`;
    const select = (name, label, every, options, chosen) => `<select class="field" name="${name}" aria-label="${label}">${option("", every, chosen)}${options.map(([value, text]) => option(value, text, chosen)).join("")}</select>`;
    let html, said;
    if (log) {
      filter.setAttribute("aria-label", t("Log"));
      html = [
        chip("filter", false, t("All"), log.of, !this._problems) + chip("filter", true, t("Problems"), log.problems, this._problems),
        log.devices.length > 1 ? select("device", t("Device"), t("Every device"), log.devices, this._logDevice) : "",
        `<button class="btn" type="button" data-do="log-csv" data-id="csv" title="${t("Download the lines shown as a CSV file")}" aria-label="${t("Download the lines shown as a CSV file")}" ${log.shown.length ? "" : "disabled"}><ha-icon aria-hidden="true" icon="mdi:download"></ha-icon> CSV</button>`,
      ].join("");
      said = this._logDevice || this._problems ? tn(log.total, "{shown} of {n} line", "{shown} of {n} lines", { shown: formatNumber(log.shown.length) }) : "";
    } else if (line) {
      // The same search as the overview, and what is typed there is still typed here.
      field.placeholder = tn(line.total, "Search {n} device", "Search {n} devices");
      field.setAttribute("aria-label", t("Search devices"));
      filter.setAttribute("aria-label", t("Timeline"));
      html = [line.rooms.length > 1 ? select("room", t("Room"), t("Every room"), line.rooms, this._find.room) : "", line.kinds.length > 1 ? select("rule", t("Rule"), t("Every rule"), line.kinds, this._find.rule) : ""].join("");
      said = line.finding ? tn(line.total, "{shown} of {n} device", "{shown} of {n} devices", { shown: formatNumber(line.shown) }) : "";
    } else {
      field.placeholder = tn(seen.total, "Search {n} device", "Search {n} devices");
      field.setAttribute("aria-label", t("Search devices"));
      filter.setAttribute("aria-label", t("State"));
      const state = (id, label, n) => chip("find-state", id, label, n, id === this._find.state);
      // Only what there is to choose from in this house.
      html = [
        seen.lists.length > 1 ? state("", t("All"), seen.all) + seen.lists.map(([id, n]) => state(id, t(LISTS[id]), n)).join("") : "",
        seen.rooms.length > 1 ? select("room", t("Room"), t("Every room"), seen.rooms, this._find.room) : "",
        seen.kinds.length > 1 ? select("rule", t("Rule"), t("Every rule"), seen.kinds, this._find.rule) : "",
        // Boxes to tick in front of the devices, to change several at once. "Done" takes them away again.
        `<span class="ends">${this._picking ? "" : `<button class="btn" type="button" data-do="layout-mode" data-id="layout"><ha-icon aria-hidden="true" icon="mdi:view-dashboard-edit-outline"></ha-icon> ${t("Edit layout")}</button>`}<button class="btn" type="button" data-do="pick-mode" data-id="pick">${this._picking ? t("Done") : `<ha-icon aria-hidden="true" icon="mdi:checkbox-multiple-marked-outline"></ha-icon> ${t("Select")}`}</button></span>`,
      ].join("");
      // "12 of 87 devices": the lists below count what is shown.
      said = this._finding() ? tn(seen.total, "{shown} of {n} device", "{shown} of {n} devices", { shown: formatNumber(seen.shown) }) : "";
    }
    if (html !== this._filters) {
      const active = filter.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement : null;
      this._filters = html;
      filter.innerHTML = html;
      filter.hidden = !html;
      if (active) filter.querySelector(active.name ? `[name="${active.name}"]` : `[data-id="${active.dataset.id}"]`)?.focus({ preventScroll: true });
    }
    shown.hidden = !said;
    if (shown.firstChild.textContent !== said) shown.firstChild.textContent = said;
    shown.lastChild.textContent = log ? t("Show all lines") : t("Show all devices");
  }

  /* ---------------------------------------------------------------- the log: by device, and as a file */

  _logBy(device) {
    this._logDevice = device;
    this._render();
  }

  /**
   * The lines of the log as they are shown: all of them, and what the filters leave. The list of devices comes
   * from the lines, so a device that is deleted can be chosen for as long as the log has a line about it.
   */
  _logLines(device = this._logDevice, only = this._problems) {
    // "Off duty" and "Unloaded" come together: one line says it all.
    const lines = this._log.filter((l, i, log) => {
      const next = log[i - 1];
      return !(l.action === "off_duty" && next?.action === "unloaded" && next.device_id === l.device_id && new Date(next.at) - new Date(l.at) < 5000);
    });
    // A line about no device (Off Duty itself, a label, the integration of a shared alert) goes by its name, and
    // with the device of that name when there is one.
    const owner = new Map();
    for (const l of lines) if (l.device_id) owner.set(l.name, owner.has(l.name) && owner.get(l.name) !== l.device_id ? "" : l.device_id);
    const logKey = (l) => l.device_id || owner.get(l.name) || `name:${l.name}`;
    // Newest first: a device that got another name is listed by the name it has now.
    const devices = new Map();
    // One that is deleted says so: a new device with the same name has lines of its own.
    const named = (l) => (l.device_id && this._hass.devices && !this._device(l.device_id) ? t("{name} (deleted)", { name: this._name(l.device_id, l.name) }) : this._name(l.device_id, l.name));
    for (const l of [...lines.filter((l) => l.device_id), ...lines]) if (!devices.has(logKey(l))) devices.set(logKey(l), named(l));
    // A device whose last line left the log is no filter any more.
    if (device === this._logDevice && device && !devices.has(device)) device = this._logDevice = "";
    const of = this._foldAgain(lines.filter((l) => !device || logKey(l) === device));
    const problems = of.filter((l) => PROBLEMS.has(l.action));
    return { total: this._foldAgain(lines).length, of: of.length, problems: problems.length, shown: only ? problems : of, devices: [...devices].sort((a, b) => a[1].localeCompare(b[1])) };
  }

  /**
   * After a restart Off Duty unloads again what was unloaded already (`again`, from the backend): nothing changed
   * for those devices. One line for all of them that follow each other, with the lines it stands for in `also`.
   * A device that comes up twice is another restart.
   */
  _foldAgain(lines) {
    const rows = [];
    for (const l of lines) {
      const row = rows.at(-1);
      const near = row?.also && new Date(row.also.at(-1).at) - new Date(l.at) < 6e5;
      if (l.again && near && !row.also.some((one) => one.device_id === l.device_id)) row.also.push(l);
      else rows.push(l.again ? { ...l, also: [l] } : l);
    }
    return rows;
  }

  _logAction(l) {
    return l.again ? t("Unloaded again") : t(ACTIONS[l.action] || l.action);
  }

  /**
   * The lines shown, as the text of a CSV file. The headings and `action` are the same in every language, for
   * programs; `what` and `why` are the words of the page.
   */
  _logCsv() {
    const zone = this._hass.locale?.time_zone === "server" ? this._hass.config?.time_zone : undefined;
    const rows = this._logSeen.shown.flatMap((l) => l.also || [l]).map((l) => {
      const at = stamp(l.at, zone);
      return [at.iso, at.local, this._name(l.device_id, l.name), l.device_id, l.action, this._logAction(l), this._reason(l.reason), PROBLEMS.has(l.action) ? "yes" : "no"];
    });
    return { name: `off-duty-log-${stamp(new Date(), zone).local.slice(0, 10)}.csv`, text: csvFile([["time", "local_time", "device", "device_id", "action", "what", "why", "problem"], ...rows]) };
  }

  /** Made here, in the browser: the file has what the page shows, and nothing is asked of Home Assistant. */
  _downloadLog() {
    if (!this._logSeen?.shown.length) return;
    const { name, text } = this._logCsv();
    this._saveFile(name, text, "text/csv;charset=utf-8");
  }

  _clearFind() {
    clearTimeout(this._typing);
    if (this._tab === "log") {
      this._logDevice = "";
      this._problems = false;
      this._render();
      // The button that was pressed is gone with what it cleared.
      (this._finder.querySelector("select") || this._finder.querySelector("[data-do=filter]"))?.focus({ preventScroll: true });
      return;
    }
    this._find = { text: "", state: "", room: "", rule: "" };
    const field = this._finder.querySelector(".search");
    if (field) field.value = "";
    this._render();
    // The button that was pressed is gone with what it cleared.
    field?.focus({ preventScroll: true });
  }

  /** Focus the button that took the place of one that was drawn again. */
  _focusAgain(data) {
    if (!data?.do) return;
    const id = data.id ? `[data-id="${CSS.escape(data.id)}"]` : "";
    // A device can have a row in Pinned and in Coming up as well as its own.
    const find = (within) => this._main.querySelector(`[data-do="${data.do}"]${id}${within}`);
    // A row that is gone from there, for example unpinned in another browser, leaves the one in its own section.
    ((data.within && find(`[data-within="${data.within}"]`)) || find(":not([data-within], .dots)"))?.focus({ preventScroll: true });
  }

  _overview() {
    const devices = [...this._data.devices].sort(byName);
    // A device that is not watched any more is not chosen any more.
    for (const id of [...this._picked]) if (!devices.some((d) => d.id === id)) this._picked.delete(id);
    // With the devices that need a longer boot delay: nobody opens the editor to look for that.
    const slow = devices.filter((d) => d.boot?.card).map((d) => ({ ...d.boot, id: d.id, name: d.name, kind: "boot" }));
    // And the rules nobody has needed for a long time. A device has one row: the boot delay goes first.
    const idle = devices.filter((d) => d.unused && !d.boot?.card && !d.better && !d.season).map((d) => ({ ...d.unused, id: d.id, name: d.name, kind: "unused" }));
    // And the devices that have been off duty for half a year. They have a rule that is used, so never one of the above.
    const gone = devices.filter((d) => d.forgotten && !d.boot?.card && !d.season).map((d) => ({ ...d.forgotten, id: d.id, name: d.name, kind: "forgotten" }));
    // And the ones people wake again and again at the same hour: another rule would do that.
    const wrong = devices.filter((d) => d.better && !d.boot?.card).map((d) => ({ ...d.better, id: d.id, name: d.name, kind: "better" }));
    // And the ones somebody sets off duty for the same season every year: a rule with dates would do that.
    const dated = devices.filter((d) => d.season && !d.boot?.card && !d.better).map((d) => ({ ...d.season, id: d.id, name: d.name, kind: "season", watched: true }));
    // And the ones that must stay on and measure power: an alert when what they feed stops.
    const resting = devices.filter((d) => d.power_check).map((d) => ({ ...d.power_check, id: d.id, name: d.name, kind: "check" }));
    // And the integrations that fill the log while their device is away. One row for each device, and this one says the least.
    const said = new Set([...slow, ...wrong, ...dated, ...resting, ...idle, ...gone].map((d) => d.id));
    const loud = this._loud().filter((d) => !said.has(d.id));
    // Suggestions are things to decide: not for somebody who may only look.
    const suggestions = this._onlyLooks() ? "" : this._suggestions([...this._data.suggestions.items, ...slow, ...wrong, ...dated, ...resting, ...loud, ...idle, ...gone, ...this._tidy(), ...this._newOnes(), ...this._wholes()]);
    if (!devices.length && !this._data.groups.length) {
      if (this._onlyLooks()) return `<div class="card big"><h2>${t("No devices yet")}</h2><p>${t("An administrator has not added a device yet.")}</p></div>`;
      return `${suggestions}<div class="card big"><h2>${t("No devices yet")}</h2>
        <p>${t("Add a device you switch off on purpose, such as a TV or a printer, and say when it is off. Off Duty then unloads its integration while it is off, so nothing retries, fills the log or shows as failed.")}</p>
        <button class="btn fill" data-do="add">${t("Add a device")}</button></div>${this._housesCard()}`;
    }
    const { all, held, soon } = this._listsOf(devices);
    return this._narrowed(devices, all, suggestions, held, soon);
  }

  /** The devices by the section of the overview they are in. */
  _listsOf(devices) {
    const isMust = (d) => d.rule.rule === "must_stay_on";
    // One that somebody is working on is not watched: whatever its state, it is no problem for now.
    // A low battery, or nothing heard for hours, is a warning: the device is there, so the section is orange for it.
    const isWrong = (d) => (isMust(d) ? !d.maintenance && (d.missing || d.off_since || d.unavailable_since || d.battery_low || d.quiet || d.value_wrong || d.stuck || d.signal_weak) : d.not_back);
    const wrong = devices.filter(isWrong);
    // A rule that cannot work, or reads something that says nothing: a warning of its own, whatever else the
    // device is doing. Red only when that holds the device off duty.
    const held = (d) => this._ills(d).some((p) => p.stuck);
    // So is a battery that is to be charged, a device that is to be run, and a loan that is over: a device can have all of them, each in a row of its own.
    const sick = devices.filter((d) => this._ills(d).length || d.charge?.due || d.exercise?.due || d.lent?.due || d.sign_in || d.season_start || d.asked).sort((a, b) => held(b) - held(a));
    // The ones that are worked on come first: they are not watched, which nobody should forget.
    const must = devices.filter((d) => isMust(d) && !isWrong(d)).sort((a, b) => !a.maintenance - !b.maintenance);
    const rest = devices.filter((d) => !isMust(d) && !isWrong(d));
    const off = rest.filter((d) => d.off_duty);
    // One whose integration did not start is still waking up: Off Duty, or Home Assistant, tries again.
    const waking = rest.filter((d) => !d.off_duty && (d.unloaded || d.tries));
    // The ones that are about to go off duty come first.
    // A rule on trial does nothing: its device is on duty, and has its own place with what the rule would have done.
    const trial = rest.filter((d) => d.trial && !d.off_duty && !d.unloaded && !d.tries);
    const soon = (d) => d.paused_off || d.waiting_until || d.woken_until;
    const onAll = rest.filter((d) => !d.trial && !d.off_duty && !d.unloaded && !d.tries).sort((a, b) => !soon(a) - !soon(b));
    return { all: { wrong, sick, must, off, waking, trial, on: onAll }, held, soon };
  }

  /**
   * The overview from its lists, narrowed to what the search asks for. From here on every number counts the
   * devices that are shown: the line under the search field says how many of all that is.
   */
  _narrowed(devices, all, suggestions, held, soon) {
    const find = this._find;
    const rooms = new Map(devices.map((d) => [this._device(d.id)?.area_id || "-", this._area(d.id) || t("No room")]));
    const kinds = new Set(devices.flatMap((d) => this._kinds(d)));
    // A room or a kind of rule that is gone from the house is no filter any more.
    if (find.room && !rooms.has(find.room)) find.room = "";
    if (find.rule && !kinds.has(find.rule)) find.rule = "";
    if (find.state && !(all[find.state]?.length || (find.state === "wrong" && all.sick.length))) find.state = "";
    const finding = this._finding();
    // From all of them, also while the search hides some: what was seen is about the house.
    this._wrongAgain(all);
    const words = plain(find.text).split(/\s+/).filter(Boolean);
    const fits = Object.fromEntries(Object.entries(all).map(([id, list]) => [id, finding ? list.filter((d) => this._found(d, id === "sick" ? "wrong" : id, words)) : list]));
    const some = (id) => (!find.state || find.state === id ? fits[id] : []);
    const [wrong, sick, must, off, waking, trial, on] = [some("wrong"), find.state && find.state !== "wrong" ? [] : fits.sick, some("must"), some("off"), some("waking"), some("trial"), some("on")];
    const count = (lists) => new Set(lists.flat().map((d) => d.id)).size;
    this._seen = {
      total: devices.length,
      shown: count([wrong, sick, must, off, waking, trial, on]),
      // The devices of the lists as they are now: a chosen one that the search hides stays chosen, and is counted as not shown.
      ids: new Set([wrong, sick, must, off, waking, trial, on].flat().map((d) => d.id)),
      all: count(Object.values(fits)),
      // A list the house has nothing in is no filter. The numbers are what the search leaves of each.
      lists: Object.keys(LISTS).filter((id) => all[id].length || (id === "wrong" && all.sick.length)).map((id) => [id, fits[id].length + (id === "wrong" ? fits.sick.length : 0)]),
      rooms: [...rooms].sort((a, b) => (a[0] === "-") - (b[0] === "-") || a[1].localeCompare(b[1])),
      kinds: [...kinds].map((kind) => [kind, this._kindName(kind)]).sort((a, b) => a[1].localeCompare(b[1])),
    };
    if (finding && !this._seen.shown) {
      return `${this._pauseLine()}${this._holidayLine()}<div class="card big" id="nothing"><p>${t("No device matches.")}</p><button class="btn" data-do="find-clear">${t("Show all devices")}</button></div>`;
    }
    // A cause says how many devices it has in all, also when the search shows only some of them.
    const whole = new Map(this._byCause(all.wrong).filter((item) => item.cause).map((item) => [item.cause.key, item.members.length]));
    const attention = [...this._byCause(wrong).map((item) => (item.cause ? { ...item, total: whole.get(item.cause.key) } : item)), ...sick.filter((d) => d.asked).map((d) => ({ asked: d })), ...sick.flatMap((d) => [this._ills(d).length && { sick: d }, d.lent?.due && { lent: d }, d.charge?.due && { charge: d }, d.exercise?.due && { exercise: d }, d.sign_in && { sign: d }, d.season_start && { season: d }].filter(Boolean))];
    const isMust = (d) => d.rule.rule === "must_stay_on";
    const holiday = this._data.holiday.devices.length > 0;
    const paused = this._data.pause?.on;
    const offRows = off.map((d) => this._offRow(d)).join("");
    const counts = [on.length && t("{n} on duty", { n: on.length }), waking.length && tn(waking.length, "{n} waking up", "{n} waking up"), trial.length && tn(trial.length, "{n} on trial", "{n} on trial"), ...this._modes().filter((mode) => mode.on).map((mode) => esc(`${t("The mode {name} is on", { name: mode.name })}, ${t("since {when}", { when: this._when(mode.since) })}`))].filter(Boolean).join(" · ");
    const buttons = [!holiday && `<button class="btn soft" data-do="holiday">${t("Holiday mode")}</button>`, !paused && `<button class="btn soft" data-do="pause">${t("Pause")}</button>`].filter(Boolean).join("");
    const start = devices.some((d) => !isMust(d)) && buttons ? `<div class="foot">${buttons}</div>` : "";
    // The figures are under the first line of the page. Where that line is not there, they have a card of their own.
    const figures = this._figures(all, finding);
    const alone = figures && `<section class="card">${figures}</section>`;
    const lead = `<div><h2>${off.length ? MARKS.off : ""}${off.length ? tn(off.length, "{n} device off on purpose", "{n} devices off on purpose") : t("Nothing is off duty")}</h2><p>${counts}</p></div>`;
    const roomy = this._room() > 1;
    // Each section by its name; one with nothing in it is empty. Coming up, suggestions, the rules of labels and
    // rooms and the energy are of the whole house: not while somebody looks for a device.
    const cards = {
      pinned: this._pinnedCard({ wrong, must, off, waking, trial, on, sick }),
      off: holiday
        ? alone + this._fold("off", t("Off duty"), off, offRows + start)
        : finding && !off.length
          ? alone
          : this._card("off", lead, figures + (off.length ? this._everyBox(t("Off duty")) : "") + offRows + start, true, "lead"),
      modes: finding ? "" : this._modesCard(),
      waking: this._section("waking", t("Waking up"), waking, (d) => this._wakingRow(d)),
      trial: this._section("trial", t("On trial"), trial, (d) => this._trialRow(d), "", trial.length, MARKS.waking),
      coming: finding ? "" : this._comingCard(),
      must: this._fold("must", t("Must stay on"), must, must.map((d) => this._mustRow(d)).join(""), roomy || must.some((d) => d.maintenance), must.some((d) => d.maintenance?.reminded) ? MARKS.bad : must.some((d) => d.maintenance) ? MARKS.warn : MARKS.must),
      suggestions: finding ? "" : suggestions,
      on: this._fold("on", t("On duty"), on, on.map((d) => this._onRow(d)).join(""), roomy || on.some(soon)),
      groups: finding ? "" : this._groupsCard(),
      energy: finding ? "" : this._energy(),
      houses: finding ? "" : this._housesCard(),
    };
    const columns = this._columns().map((ids) => ids.map((id) => cards[id]).join("")).filter(Boolean);
    // A column with nothing in it leaves its room to the others. Not while somebody types: the page would jump.
    if (!finding) this._spread = columns.length;
    const n = Math.max(columns.length, finding ? Math.min(this._room(), this._spread || 3) : 1);
    this._broad = n === 3;
    // With only rules for labels and rooms there is nothing to search, so no search field for the button to be beside.
    return `${this._pauseLine()}${this._holidayLine()}${devices.length || this._onlyLooks() ? "" : `<div class="end">${this._addButton()}</div>`}
      ${this._section("wrong", t("Needs attention"), attention, (item) => (item.cause ? this._causeRow(item) : item.asked ? this._askedRow(item.asked) : item.sick ? this._sickRow(item.sick) : item.charge ? this._chargeRow(item.charge) : item.exercise ? this._exerciseRow(item.exercise) : item.lent ? this._lentRow(item.lent) : item.sign ? this._signInRow(item.sign) : item.season ? this._seasonRow(item.season) : this._wrongRow(item)), "", wrong.length + sick.length, wrong.some((d) => d.not_back || d.missing || d.switched_off || d.value_wrong || d.stuck) || sick.some(held) ? MARKS.bad : MARKS.warn)}
      <div class="cols" style="--n:${n}">${columns.map((html) => `<div class="col">${html}</div>`).join("")}</div>`;
  }

  /* ---------------------------------------------------------------- other houses */

  /** Why a house is not reached, or "" while it is. See houses.py. */
  _houseWhy({ code, status }) {
    return !code || code === "connected" ? "" : t(HOUSE_WHY[code] || HOUSE_WHY.failed, { status: status ?? "" });
  }

  /** "3 devices off on purpose · 1 needs attention · Holiday mode is on", of what another house said. */
  _houseSays({ off_count: off, wrong_count: wrong, paused, holiday }) {
    return [off ? tn(off, "{n} device off on purpose", "{n} devices off on purpose") : t("Nothing is off duty"), wrong && tn(wrong, "{n} needs attention", "{n} need attention"), paused && t("Off Duty is paused"), holiday && t("Holiday mode is on")].filter(Boolean).join(" · ");
  }

  /** Other Home Assistants, to look at. For administrators only: a reader gets none, and nothing here counts for this house. */
  _housesCard() {
    const houses = this._data.houses || [];
    if (!houses.length || this._onlyLooks()) return "";
    return this._card("houses", `<h2>${t("Other houses")} <span class="count">${houses.length}</span></h2>`, houses.map((house) => this._houseRow(house)).join(""));
  }

  /** One house. Every text in it that came from there is a name, and goes through esc(). */
  _houseRow(house) {
    const { id, name, code, since, at, data } = house;
    const key = `house-${id}`;
    const open = this._shown.has(key);
    const why = this._houseWhy(house);
    const said = why ? [why, since && t("Not reached since {when}", { when: this._when(since) })].filter(Boolean).join(" ") : data ? this._houseSays(data) : t("Connecting…");
    const kinds = why || !data ? [] : data.wrong.flatMap((row) => row.kinds);
    const state = why ? MARKS.warn : !code ? MARKS.waking : kinds.some((kind) => URGENT_THERE.includes(kind)) ? MARKS.bad : kinds.length ? MARKS.warn : MARKS.must;
    const label = open ? t("Hide") : t("Show");
    const row = (one, text) => `<div class="row"><div class="what"><span><b><bdi>${esc(one.name || t("No name"))}</bdi></b><small>${esc(text)}</small></span></div></div>`;
    const more = (all, shown) => (all > shown ? `<p>${t("{count} more", { count: formatNumber(all - shown) })}</p>` : "");
    const when = (iso) => iso && t("since {when}", { when: this._when(iso) });
    const link = this._houseLinks.get(id);
    const inside = !open
      ? ""
      : `${data && why ? `<p>${t("As it was at {when}", { when: this._when(at) })}: ${esc(this._houseSays(data))}</p>` : ""}${
          data
            ? data.wrong.map((one) => row(one, [...one.kinds.map((kind) => t(HOUSE_KINDS[kind] || HOUSE_KINDS.look)), when(one.since)].filter(Boolean).join(" · "))).join("") + more(data.wrong_count, data.wrong.length) + data.off.map((one) => row(one, [t("Off duty"), when(one.since)].filter(Boolean).join(" · "))).join("") + more(data.off_count, data.off.length)
            : ""
        }${link ? `<a class="btn" href="${esc(link)}" target="_blank" rel="noopener noreferrer" aria-label="${t("Open its panel")}: ${esc(name)}">${t("Open its panel")}</a>` : ""}`;
    return `<div class="row"><div class="what"><span><b>${state}<bdi>${esc(name)}</bdi></b><small>${esc(said)}</small></span></div>
      <button class="btn" type="button" data-do="house-show" data-id="${esc(id)}" aria-expanded="${open}" aria-controls="${esc(key)}" aria-label="${label}: ${esc(name)}">${label}</button></div>
      <div class="there" id="${esc(key)}" role="group" aria-label="${esc(name)}" ${open ? "" : "hidden"}>${inside}</div>`;
  }

  /** Open or close a house. Only now is the address of its panel asked for: the snapshot has nothing but the host. */
  async _showHouse(id) {
    const key = `house-${id}`;
    const open = !this._shown.delete(key);
    this._houseLinks.delete(id);
    if (open) this._shown.add(key);
    this._render();
    if (!open) return;
    try {
      const { link } = await this._hass.callWS({ type: "off_duty/house/link", house: id });
      if (!/^https?:\/\//.test(link) || !this._shown.has(key)) return;
      this._houseLinks.set(id, link);
      if (this._tab === "overview") this._render();
    } catch (err) {
      this._toast(t(problem(err)));
    }
  }

  /** The houses in Settings. What was typed is never here: a house has a name, its host and how it goes. */
  _houseRows() {
    const houses = this._data.houses;
    const button = (what, { id, name }, label, more = "") => `<button class="btn ${more}" type="button" data-do="house-${what}" data-id="${esc(id)}" aria-label="${label}: ${esc(name)}">${label}</button>`;
    return `<div id="otherhouses"><div class="set"><div><b>${t("Look at Off Duty in another Home Assistant")}</b><small>${t("The overview then also shows administrators what is off duty there and what needs attention. Nothing can be changed there from here, and it counts for nothing in this house.")}</small></div>${houses.length < MAX_HOUSES ? `<button class="btn soft" type="button" data-do="house-ask" data-id="">${t("Add a house")}</button>` : ""}</div>
      ${houses.map((house) => `<div class="set one"><div><b><bdi>${esc(house.name)}</bdi></b><small dir="ltr">${esc(house.host)}</small><small>${esc(this._houseNow(house))}</small>${house.plain ? `<small class="bad">${t("With http:// anybody on the way can read the token. Use it only in your own network or over a VPN.")}</small>` : ""}</div>
        <div class="adds">${house.code && house.code !== "connected" ? button("try", house, t("Try again")) : ""}${button("ask", house, t("Change"))}${button("off", house, t("Remove"))}</div></div>`).join("")}</div>`;
  }

  _houseNow(house) {
    if (!house.code) return t("Connecting…");
    return [this._houseWhy(house) || t("Connected"), house.stopped && t("Off Duty does not try again by itself.")].filter(Boolean).join(" ");
  }

  /** An update while Settings is open. */
  _drawHouses() {
    const box = this._main.querySelector("#otherhouses");
    if (!box || !this._data.houses) return;
    const html = this._houseRows();
    if (html === this._housesDrawn) return;
    this._housesDrawn = html;
    const { do: what, id } = (box.contains(this.shadowRoot.activeElement) && this.shadowRoot.activeElement.dataset) || {};
    box.outerHTML = html;
    if (!what) return;
    const buttons = [...this._main.querySelectorAll("#otherhouses button")];
    (buttons.find((one) => one.dataset.do === what && one.dataset.id === id) || buttons.find((one) => one.dataset.id === id) || buttons[0])?.focus({ preventScroll: true });
  }

  _askHouse(id) {
    const house = this._data.houses.find((one) => one.id === id);
    if (id && !house) return;
    const field = (name, label, more, help = "") => `<div class="wakes todo"><label for="house-${name}"><b>${label}</b></label>
        <input class="field" id="house-${name}" name="house_${name}" autocomplete="off" ${more}>${help ? `<small>${help}</small>` : ""}</div>`;
    const typed = 'dir="ltr" autocapitalize="off" autocorrect="off" spellcheck="false"';
    this._open(`<h2 id="title" tabindex="-1">${house ? esc(house.name) : t("Add a house")}</h2>
      <div class="body"><p>${t("In the other house, make a user who is no administrator, and choose that user there under Who sees the panel. Log in as that user and make a long-lived access token in the profile, under Security.")}</p>
        ${field("name", t("Name"), `type="text" dir="auto" maxlength="${MAX_HOUSE_NAME}" value="${esc(house?.name || "")}"`)}
        ${field("address", t("Address of that Home Assistant"), `type="text" inputmode="url" ${typed} maxlength="500" placeholder="https://…"`, house ? t("Leave it empty to keep it. Another address needs the token again.") : "")}
        <small class="bad" id="house-plain" role="status"></small>
        ${field("token", t("Token"), `type="password" ${typed} maxlength="2000"`, `${house ? `${t("Leave it empty to keep it.")} ` : ""}${t("Keep it private: with it somebody can do there what that user can. It is not shown again.")}`)}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="house-save" data-id="${esc(id)}">${t("Save")}</button></div>`);
    const find = (name) => this._dialog.querySelector(`[name=house_${name}]`);
    const [address, token] = [find("address"), find("token")];
    address.addEventListener("input", () => {
      const text = /^\s*http:/i.test(address.value) ? t("With http:// anybody on the way can read the token. Use it only in your own network or over a VPN.") : "";
      const line = this._dialog.querySelector("#house-plain");
      if (line.textContent !== text) line.textContent = text;
    });
    // A closed dialog keeps its fields until the next one: not these.
    this._dialog.addEventListener("close", () => (address.value = token.value = ""), { once: true });
  }

  /** The server connects before it saves, so this can take a while. */
  async _saveHouse(button, id) {
    const [name, address, token] = ["name", "address", "token"].map((one) => this._dialog.querySelector(`[name=house_${one}]`));
    button.textContent = t("Connecting…");
    await this._run(button, async () => {
      if (!name.value.trim()) throw mistake(t("Enter a name."), name);
      if (!id && !address.value.trim()) throw mistake(t("Enter a whole address that begins with https:// or http://."), address);
      if (!token.value.trim() && (!id || address.value.trim())) throw mistake(t("Enter the token of a user in the other house."), token);
      try {
        await this._hass.callWS({ type: "off_duty/house/save", ...(id ? { house: id } : {}), name: name.value, address: address.value.trim(), token: token.value.trim() });
      } catch (err) {
        const { code, status } = err?.translation_placeholders || {};
        throw err?.code === "house_not_reached" ? new Error(this._houseWhy({ code, status })) : Object.assign(new Error(problem(err)), { field: { house_name: name, house_token: token, watchdog_address: address, watchdog_user: address, watchdog_long: address }[err?.code] });
      }
    });
    if (button.isConnected) button.textContent = t("Save");
  }

  _confirmHouseOff(id) {
    const house = this._data.houses.find((one) => one.id === id);
    if (!house) return;
    this._open(`<h2 id="title" tabindex="-1">${t("Remove: {name}", { name: esc(house.name) })}</h2>
      <div class="body"><p>${t("Off Duty here forgets its address and its token. Delete the token in the other house as well, in the profile of that user.")}</p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn danger" type="button" data-do="house-remove" data-id="${esc(id)}">${t("Remove")}</button></div>`);
  }

  /* ---------------------------------------------------------------- pinned devices */

  /** The devices this user pinned that Off Duty still watches. The id of another stays until a pin is changed: its rule may come back with Undo. */
  _pinsNow() {
    const watched = new Set(this._data.devices.map((d) => d.id));
    return this._pins.filter((id) => watched.has(id));
  }

  /**
   * The rows of the pinned devices, each as it is in its own section, where it stays as well. So nothing is counted
   * here: the numbers of the page are of those sections. `lists` has what the search left of them.
   */
  _pinnedCard(lists) {
    const rows = this._pinsNow().map((id) => this._pinnedRow(id, lists)).filter(Boolean);
    return rows.length ? this._card("pinned", `<h2>${t("Pinned")} <span class="count">${rows.length}</span></h2>`, rows.join("")) : "";
  }

  _pinnedRow(id, lists) {
    const list = Object.keys(lists).find((key) => lists[key].some((d) => d.id === id));
    if (!list) return "";
    this._inPinned = true;
    try {
      return this._rowIn(id, list, lists);
    } finally {
      this._inPinned = false;
    }
  }

  /** The row of a device as its section draws it. */
  _rowIn(id, list, lists) {
    const d = lists[list].find((one) => one.id === id);
    if (list === "wrong") {
      // The alert of its cause stands for it, as in the list under that cause.
      const shared = this._byCause(lists.wrong).some((item) => item.cause && item.members.some((one) => one.id === id));
      return shared ? `<div data-shared>${this._wrongRow(d, true)}</div>` : this._wrongRow(d);
    }
    if (list === "sick") return d.asked ? this._askedRow(d) : this._ills(d).length ? this._sickRow(d) : d.lent?.due ? this._lentRow(d) : d.charge?.due ? this._chargeRow(d) : d.exercise?.due ? this._exerciseRow(d) : d.sign_in ? this._signInRow(d) : this._seasonRow(d);
    return { must: () => this._mustRow(d), off: () => this._offRow(d), waking: () => this._wakingRow(d), trial: () => this._trialRow(d), on: () => this._onRow(d) }[list]();
  }

  /** Pin a device under the others, or take it out. `keep` is what must not move on the screen while the list above it grows. */
  _pin(id, on, keep) {
    const pins = this._pinsNow();
    if (on && !pins.includes(id) && pins.length >= MAX_PINS) return this._toast(this._pinsFull());
    const top = keep?.isConnected ? keep.getBoundingClientRect().top : null;
    this._changePins((list) => (on ? (list.includes(id) || list.length >= MAX_PINS ? list : [...list, id]) : list.filter((one) => one !== id)));
    const row = top !== null && [...this._main.querySelectorAll("[data-row]")].find((one) => one.dataset.row === id && !one.querySelector('[data-within="pinned"]'));
    if (row) this._main.parentElement.scrollTop += row.getBoundingClientRect().top - top;
    const device = this._data.devices.find((d) => d.id === id);
    // The list may be out of sight. A device that is taken out is seen to go, or was never in sight.
    if (on && device) this._toast(`${t("Pinned")}: ${this._name(id, device.name)}`);
  }

  _pinsFull() {
    return t("{n} devices are pinned, which is the most. Unpin one first.", { n: MAX_PINS });
  }

  /** One place up or down among the pins that are shown. */
  _movePin(id, step) {
    const pins = this._pinsNow();
    const at = pins.indexOf(id);
    const other = pins[at + step];
    if (at < 0 || !other) return;
    this._changePins((list) => {
      if (!list.includes(id) || !list.includes(other)) return list;
      const rest = list.filter((one) => one !== id);
      rest.splice(rest.indexOf(other) + (step > 0 ? 1 : 0), 0, id);
      return rest;
    });
    this.shadowRoot.querySelector(".heard").textContent = `${this._name(id, this._data.devices.find((d) => d.id === id).name)}: ${this._pinsNow().indexOf(id) + 1}`;
  }

  /** Every change of the pins also frees the places of the devices that are not watched any more. */
  _changePins(change) {
    const watched = new Set(this._data.devices.map((d) => d.id));
    this._layoutChange((layout) => (layout.pins = change(layout.pins.filter((id) => watched.has(id)))));
    this._render();
  }

  /** The pin in the head of the dialog of a device. */
  _pinButton(id) {
    const on = this._pins.includes(id);
    return `<button class="menu" type="button" data-do="${on ? "unpin" : "pin"}" data-id="${esc(id)}" aria-label="${on ? t("Unpin") : t("Pin")}" title="${on ? t("Unpin") : t("Pin")}"><ha-icon aria-hidden="true" icon="mdi:${on ? "pin" : "pin-outline"}"></ha-icon></button>`;
  }

  /**
   * The menu of a row. A row shows no button for it until somebody pinned the device, so the list is as calm as it
   * was: the mouse gets dots in place of the icon, a finger holds the row, and the keyboard has its menu key
   * (or Shift+F10). The dialog of the device has a pin as well. `from` is what gets the focus back.
   */
  _pinMenu(id, from) {
    this._closeMenu(false);
    const device = this._data?.devices.find((d) => d.id === id);
    if (!device || this._picking) return;
    const pins = this._pinsNow();
    const at = pins.indexOf(id);
    const full = at < 0 && pins.length >= MAX_PINS;
    const item = (what, step, icon, label, can = true, why = "") => `<button type="button" role="menuitem" tabindex="-1" data-do="${what}" data-id="${esc(id)}" ${step ? `data-step="${step}"` : ""} ${can ? "" : 'aria-disabled="true"'}><ha-icon aria-hidden="true" icon="mdi:${icon}"></ha-icon><span>${label}${why ? `<small>${esc(why)}</small>` : ""}</span></button>`;
    const box = document.createElement("div");
    box.className = "picks acting";
    box.popover = "manual"; // above everything, where the browser can
    box.setAttribute("role", "menu");
    box.setAttribute("aria-label", this._name(id, device.name));
    box.innerHTML = at < 0 ? item("pin", 0, "pin-outline", t("Pin"), !full, full ? this._pinsFull() : "") : item("unpin", 0, "pin-off-outline", t("Unpin")) + (pins.length > 1 ? item("pin-move", -1, "arrow-up", t("Move up"), at > 0) + item("pin-move", 1, "arrow-down", t("Move down"), at < pins.length - 1) : "");
    this.shadowRoot.querySelector(".app").append(box);
    box.dataset.open = "";
    box.showPopover?.();
    const stop = new AbortController();
    this._menu = { box, stop, id, from: { ...from.dataset } };
    from.closest(".row")?.classList.add("chosenrow");
    this._placeMenu(from);
    const items = [...box.children];
    items[0].focus({ preventScroll: true });
    box.addEventListener("keydown", (ev) => {
      const now = items.indexOf(this.shadowRoot.activeElement);
      const to = { ArrowDown: (now + 1) % items.length, ArrowUp: (now - 1 + items.length) % items.length, Home: 0, End: items.length - 1 }[ev.key];
      if (to !== undefined) items[to].focus();
      else if (ev.key === "Escape" || ev.key === "Tab") this._closeMenu();
      else return;
      ev.preventDefault();
      ev.stopPropagation();
    });
    const { signal } = stop;
    this._menuWas = null;
    const gone = (ev) => {
      if (ev.composedPath().includes(box)) return;
      // A press on what opened it closes it: the click that follows does not open it again.
      this._menuWas = ev.composedPath().some((el) => el.dataset?.do === "pin-menu" && el.dataset.id === id) ? id : null;
      this._closeMenu(false);
    };
    window.addEventListener("pointerdown", gone, { signal, capture: true });
    window.addEventListener("resize", () => this._closeMenu(), { signal });
    // The browser tells of a scroll a moment later: one from before the menu opened leaves it open.
    const scroll = this._main.parentElement;
    const before = scroll.scrollTop;
    scroll.addEventListener("scroll", () => Math.abs(scroll.scrollTop - before) > 4 && this._closeMenu(), { signal, passive: true });
  }

  /** Under the icon of the row, or above it when there is no room, and always whole on the screen. */
  _placeMenu(from) {
    const { box } = this._menu;
    const at = (from.matches(".open") ? from.querySelector(".ico") : from).getBoundingClientRect();
    const [width, height] = [document.documentElement.clientWidth, document.documentElement.clientHeight];
    const style = getComputedStyle(box);
    const [north, east, south, west] = ["Top", "Right", "Bottom", "Left"].map((side) => 8 + (parseFloat(style[`scrollPadding${side}`]) || 0));
    const wide = Math.ceil(box.getBoundingClientRect().width);
    const under = at.bottom + box.offsetHeight <= height - south;
    box.style.top = `${Math.max(north, under ? at.bottom : at.top - box.offsetHeight)}px`;
    const start = style.direction === "rtl" ? at.right - wide : at.left;
    box.style.left = `${Math.max(west, Math.min(start, width - east - wide))}px`;
  }

  _closeMenu(focus = true) {
    if (!this._menu) return;
    const { box, stop, from } = this._menu;
    this._menu = null;
    stop.abort();
    box.remove();
    for (const row of this._main.querySelectorAll(".chosenrow")) row.classList.remove("chosenrow");
    if (!focus) return;
    // One that is not pinned any more has the row in its own section left.
    const there = from.within && this._pins.includes(from.id);
    this._focusAgain(there ? from : { do: "device", id: from.id });
  }

  /**
   * A finger that stays on a row opens its menu. Android tells that itself (contextmenu, which is also the menu key of
   * a keyboard), an iPhone does not. A mouse keeps the menu of the browser under its right button.
   */
  _holdRow() {
    let timer = 0;
    let held = false;
    let start = null;
    const open = (target) => {
      const row = target.closest?.("[data-row]");
      if (!row || this._picking || (target.closest("button") && !target.closest(".open"))) return false;
      if (this._menu?.id !== row.dataset.row) this._pinMenu(row.dataset.row, row.querySelector(".open"));
      return true;
    };
    const stop = () => clearTimeout(timer);
    this._main.addEventListener("pointerdown", (ev) => {
      held = false;
      stop();
      if (ev.pointerType !== "touch" || !ev.isPrimary) return;
      start = ev;
      const { target } = ev; // later the event only knows the panel
      timer = setTimeout(() => (held = open(target)), 500);
    });
    this._main.addEventListener("pointermove", (ev) => start && Math.hypot(ev.clientX - start.clientX, ev.clientY - start.clientY) > 10 && stop());
    for (const end of ["pointerup", "pointercancel"]) this._main.addEventListener(end, stop);
    this._main.addEventListener("contextmenu", (ev) => {
      if (ev.pointerType === "mouse" || !open(ev.target)) return;
      stop();
      held = ev.pointerType === "touch";
      ev.preventDefault();
    });
    // Letting go is no tap.
    this._main.addEventListener("click", (ev) => {
      if (!held) return;
      held = false;
      ev.preventDefault();
      ev.stopPropagation();
    }, true);
  }

  /* ---------------------------------------------------------------- the layout of the overview */

  /** How many columns there is room for. */
  _room() {
    const width = this._main.parentElement.offsetWidth;
    return width >= 1080 ? 3 : width >= 721 ? 2 : 1;
  }

  _columns() {
    return columnsFor(this._placed, this._room());
  }

  /** How this user left the overview, now and whenever it is changed in another browser. */
  _layoutCame(value) {
    // While something is saved here: see _saveLayout.
    if (this._saving) return void this._came.push(value);
    this._kept = value;
    this._changes = [];
    const before = JSON.stringify(this._layoutNow());
    this._layoutTake(layoutOf(value));
    if (this._laidOut && before === JSON.stringify(this._layoutNow())) return;
    this._laidOut = true;
    if (this._tab !== "overview") return;
    this._render();
    if (this._data && this._scrollBack) {
      this._main.parentElement.scrollTop = this._scrollBack;
      this._scrollBack = 0;
    }
  }

  /** How it is here. What was opened or closed while searching is not in it. */
  _layoutNow() {
    return { columns: this._placed, folds: Object.fromEntries(Object.entries(this._folds).filter(([id]) => !id.startsWith("find-"))), wrong_seen: this._wrongSeen, pins: this._pins };
  }

  _layoutTake({ columns, folds, wrong_seen: seen, pins }) {
    this._placed = columns;
    this._folds = { ...folds, ...Object.fromEntries(Object.entries(this._folds).filter(([id]) => id.startsWith("find-"))) };
    this._wrongSeen = seen;
    this._pins = pins;
  }

  /** Change the layout or the pins, here at once and then with the user. `change` gets the layout, and may be done twice: the second time must change nothing. */
  _layoutChange(change) {
    const now = layoutOf(this._layoutNow());
    change(now);
    this._layoutTake(now);
    this._changes.push(change);
    this._saveLayout();
  }

  /**
   * Home Assistant keeps the layout as one value, so whoever writes last would undo what another browser changed a
   * moment before. So a change is made in the value that is there, not in the one on this page, and when another
   * browser turns out to have written meanwhile, it is made again in theirs. One write at a time.
   */
  async _saveLayout() {
    if (this._saving) return;
    this._saving = true;
    const done = (value) => {
      const layout = layoutOf(value);
      for (const change of this._changes) change(layout);
      return layout;
    };
    let last = this._kept;
    try {
      for (let again = 5, base = last; again > 0; ) {
        this._came = [];
        const n = this._changes.length;
        const value = done(base);
        await this._hass.callWS({ type: "frontend/set_user_data", key: LAYOUT_KEY, value });
        const mine = JSON.stringify(value);
        last = this._came.at(-1) ?? value;
        base = this._came.filter((one) => JSON.stringify(one) !== mine).at(-1) ?? value;
        if (this._changes.length > n) continue;
        again = JSON.stringify(done(base)) === JSON.stringify(last) ? 0 : again - 1;
      }
      this._saving = false;
      this._layoutCame(last);
    } catch (err) {
      this._saving = false;
      this._toast(t("Not saved: {error}", { error: t(problem(err)) }));
    }
  }

  /** Somebody opened or closed a section. */
  _folded(id, open) {
    if (id.startsWith("find-")) return void (this._folds[id] = open);
    const seen = open ? [] : this._wrongNow;
    this._layoutChange((layout) => {
      layout.folds[id] = open;
      if (id === "wrong") layout.wrong_seen = seen;
    });
  }

  /** Needs attention that was closed opens by itself for a problem that was not there then. */
  _wrongAgain(all) {
    const what = (d) => [d.id, ...["missing", "not_back", "switched_off", "battery_low", "quiet", "value_wrong", "stuck", "signal_weak"].filter((key) => d[key]), d.off_since || d.unavailable_since || d.expected_since || ""].join("|");
    this._wrongNow = [...all.wrong.map(what), ...all.sick.flatMap((d) => this._ills(d).map((p) => ["rule", d.id, p.key, p.entity || ""].join("|"))), ...all.sick.filter((d) => d.charge?.due).map((d) => `charge|${d.id}`), ...all.sick.filter((d) => d.exercise?.due).map((d) => `exercise|${d.id}`), ...all.sick.filter((d) => d.lent?.due).map((d) => `lent|${d.id}|${d.lent.back}`), ...all.sick.filter((d) => d.sign_in).map((d) => `sign|${d.id}`), ...all.sick.filter((d) => d.asked).map((d) => `asked|${d.id}|${d.asked.at}`), ...all.sick.flatMap((d) => (d.season_start?.look || []).map((one) => `season|${d.id}|${one.key}|${one.entity || ""}`))];
    if (this._folds.wrong !== false) return;
    const now = this._wrongNow;
    if (now.some((one) => !this._wrongSeen.includes(one))) {
      this._layoutChange((layout) => {
        delete layout.folds.wrong;
        layout.wrong_seen = [];
      });
    } else if (now.length < this._wrongSeen.length) this._layoutChange((layout) => (layout.wrong_seen = now)); // solved: should it come back, it is new
  }

  /** The sections somebody can move. One who may only look has no suggestions and no other houses. */
  _movable(columns = this._columns()) {
    return columns.map((ids) => ids.filter((id) => !["suggestions", "houses"].includes(id) || !this._onlyLooks()));
  }

  /** The overview while its sections are moved: a tile for each, also for one that has nothing in it now. */
  _arrange() {
    const columns = this._movable();
    this._broad = columns.length === 3;
    const move = (id, to, icon, label, can) => `<button class="menu" type="button" data-do="layout-move" data-id="${id}-${to}" ${can ? "" : 'aria-disabled="true"'} aria-label="${label}: ${t(SECTIONS[id])}" title="${label}"><ha-icon aria-hidden="true" icon="mdi:arrow-${icon}"></ha-icon></button>`;
    const tile = (id, c, i) => `<div class="card tile" data-tile="${id}"><span class="grip"><ha-icon aria-hidden="true" icon="mdi:drag"></ha-icon></span><b>${t(SECTIONS[id])}</b><span class="moves">
      ${columns.length > 1 ? move(id, "before", "left", t("Move to the previous column"), c > 0) : ""}${move(id, "up", "up", t("Move up"), i > 0)}${move(id, "down", "down", t("Move down"), i < columns[c].length - 1)}${columns.length > 1 ? move(id, "after", "right", t("Move to the next column"), c < columns.length - 1) : ""}</span></div>`;
    return `<div class="banner"><span><b>${t("Edit layout")}</b>${t("Drag a section, or use its arrows. Needs attention always stays at the top, and a section with nothing in it is hidden. What you move here is for screens of this width.")}</span>
      <span class="end"><button class="btn" data-do="layout-reset">${t("Reset layout")}</button><button class="btn fill" data-do="layout-mode">${t("Done")}</button></span></div>
      <div class="cols places" style="--n:${columns.length}">${columns.map((ids, c) => `<div class="col">${ids.map((id, i) => tile(id, c, i)).join("")}</div>`).join("")}</div>`;
  }

  _layoutMode(on) {
    this._arranging = on;
    if (on) {
      this._pickMode(false, false);
      clearTimeout(this._typing);
      this._find = { text: "", state: "", room: "", rule: "" };
      const field = this._finder.querySelector(".search");
      if (field) field.value = "";
    }
    this._render();
    this.shadowRoot.querySelector(".scroll").scrollTop = 0;
    (on ? this._main : this._finder).querySelector("[data-do=layout-mode]")?.focus({ preventScroll: true });
  }

  /** The columns as somebody made them, for this width: saved, drawn, and said to a screen reader. */
  _putTiles(columns, id) {
    const whole = wholeColumns(columns, PLACES[columns.length]);
    this._layoutChange((layout) => (layout.columns[columns.length] = [...whole]));
    this._render();
    const column = columns.findIndex((ids) => ids.includes(id));
    this.shadowRoot.querySelector(".heard").textContent = t("{name}: column {column}, place {place}", { name: t(SECTIONS[id]), column: column + 1, place: columns[column].indexOf(id) + 1 });
  }

  /** An arrow of a tile: one place up or down, or to the column beside it at the same height. */
  _moveTile(what) {
    const [id, to] = what.split("-");
    const columns = this._movable();
    const c = columns.findIndex((ids) => ids.includes(id));
    const i = columns[c].indexOf(id);
    const aside = { before: -1, after: 1 }[to] || 0;
    const target = columns[c + aside];
    const at = i + ({ up: -1, down: 1 }[to] || 0);
    if (!target || at < 0 || (!aside && at >= target.length)) return;
    columns[c].splice(i, 1);
    target.splice(at, 0, id);
    this._putTiles(columns, id);
  }

  /**
   * A tile is dragged: with a mouse anywhere on it, with a finger by its handle, or the page could not be
   * scrolled. The tile moves in the page itself, so the others make room, and is shown under the pointer.
   */
  _lift(ev) {
    const tile = ev.target.closest(".tile");
    if (!tile || this._letGo || ev.button || !ev.isPrimary || ev.target.closest("button") || (ev.pointerType !== "mouse" && !ev.target.closest(".grip"))) return;
    ev.preventDefault();
    const scroll = this._main.parentElement;
    const cols = [...this._main.querySelectorAll(".places .col")];
    const start = tile.getBoundingClientRect();
    const [x, y] = [ev.clientX - start.left, ev.clientY - start.top];
    let moved = false;
    const move = (to) => {
      if (to.pointerId !== ev.pointerId) return;
      if (!moved && Math.hypot(to.clientX - ev.clientX, to.clientY - ev.clientY) < 4) return;
      moved = true;
      tile.classList.add("lifted");
      const page = scroll.getBoundingClientRect();
      if (to.clientY > page.bottom - 40) scroll.scrollTop += 12;
      else if (to.clientY < page.top + 40) scroll.scrollTop -= 12;
      const away = (col) => {
        const box = col.getBoundingClientRect();
        return Math.max(box.left - to.clientX, to.clientX - box.right, 0);
      };
      const col = cols.reduce((best, one) => (away(one) < away(best) ? one : best));
      const next = [...col.children].find((other) => {
        const box = other.getBoundingClientRect();
        return other !== tile && to.clientY < box.top + box.height / 2;
      });
      if (tile.parentElement !== col || tile.nextElementSibling !== (next || null)) col.insertBefore(tile, next || null);
      tile.style.transform = "";
      const box = tile.getBoundingClientRect();
      tile.style.transform = `translate(${to.clientX - x - box.left}px, ${to.clientY - y - box.top}px)`;
    };
    const up = (to) => to.pointerId === ev.pointerId && this._letGo(to.type === "pointerup");
    const key = (to) => {
      if (to.key !== "Escape") return;
      to.preventDefault();
      this._letGo(false);
    };
    this._letGo = (keep) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      window.removeEventListener("keydown", key);
      this._letGo = null;
      if (keep && moved) this._putTiles(cols.map((col) => [...col.children].map((one) => one.dataset.tile)), tile.dataset.tile);
      else this._render(); // as it was, with the updates that came meanwhile
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    window.addEventListener("keydown", key);
  }

  /**
   * The figures at the top. They are of the whole house, also while the search shows a part of it: `all` has
   * every device. The first one is worked out by Off Duty and is no measurement, so it says "about" and how.
   * The last one counts the same devices as the lists under it: the ones that must stay on under Needs
   * attention, of those and the ones under Must stay on. An Off Duty from before the figures, until Home
   * Assistant has restarted, sends none.
   */
  _figures(all, finding) {
    const figures = this._data.figures;
    if (!figures) return "";
    const wrong = all.wrong.filter((d) => d.rule.rule === "must_stay_on");
    const [ill, must] = [wrong.length, wrong.length + all.must.length];
    // Red when the mark of Needs attention is red for one of them: gone, switched off or with a value that is wrong or stuck, not only on its way to an alert.
    const gone = wrong.some((d) => d.missing || d.switched_off || d.value_wrong || d.stuck);
    const again = { n: figures.set_up, when: figures.since ? this._when(figures.since) : "" };
    const tiles = [
      [figures.tries, t("pointless connection attempts avoided today (about)")],
      [figures.unloaded, figures.since ? t("unloaded since {when}, {n} set up again", again) : t("unloaded in the last 7 days, {n} set up again", again)],
      must ? [ill, tn(must, "with a problem, of {n} device that must stay on", "with a problem, of {n} devices that must stay on"), gone ? "bad" : ""] : null,
    ].filter(Boolean);
    const whole = finding ? `<p class="whole">${t("These are of the whole house, not only of the devices the search shows.")}</p>` : "";
    const said = [
      t("Connection attempts avoided: when a device is switched off, Home Assistant normally keeps trying to reach it, and every attempt fails. Off Duty stops that while the device is off. Attempts that never happened cannot be counted, so this is worked out from how long each integration was unloaded today, and from how Home Assistant tries again: after 5, 10, 20 seconds and so on, then every 10 minutes. An integration that stays loaded can try more often or less. It starts at 0 at midnight."),
      t("Unloaded: how often a device went off duty and its integration was unloaded, and how many of those were set up again. Counted, as in the weekly summary. The log has a line for every unloading, also after a restart, so its numbers can be higher."),
    ];
    return `<div class="stats" role="group" aria-label="${t("Figures")}">${tiles.map(([n, text, kind = ""]) => `<div><b class="${kind}">${esc(formatNumber(Number(n) || 0))}</b><small>${esc(text)}</small></div>`).join("")}</div>${whole}
      <details class="counted" data-fold="figures" ${this._folds.figures ? "open" : ""}><summary>${t("How these are counted")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>${said.map((text) => `<p>${esc(text)}</p>`).join("")}</details>`;
  }

  /** A number with at most this many decimals, the way the user writes them. */
  _number(value, digits) {
    const format = this._hass.locale?.number_format;
    if (format === "none") return String(Number(Number(value).toFixed(digits)));
    return new Intl.NumberFormat(format in NUMBER_FORMATS ? NUMBER_FORMATS[format] : this._locale(), { maximumFractionDigits: digits }).format(value);
  }

  /** An amount of money in the currency of Home Assistant. A currency the browser does not know is written behind it. */
  _money(amount, currency) {
    const format = this._hass.locale?.number_format;
    try {
      return new Intl.NumberFormat(format in NUMBER_FORMATS ? NUMBER_FORMATS[format] : this._locale(), { style: "currency", currency }).format(amount);
    } catch {
      return `${this._number(amount, 2)} ${currency || ""}`.trim();
    }
  }

  /**
   * About how much energy the devices did not use while they were off duty this month. Every number in it is
   * an estimate from the plug's own measurements (energy.py), so it says "about", shows the watts and the hours
   * it is made of, and says how it is counted. Off Duty switches nothing off: the card never says it saved this.
   * Only devices behind a plug that measures have a figure; the others with a plug say why not. Not there at
   * all when no device has a figure, or with an Off Duty from before it.
   */
  _energy() {
    const energy = this._data.energy;
    if (!energy?.devices?.length) return "";
    const names = new Map(this._data.devices.map((d) => [d.id, this._name(d.id, d.name)]));
    const kwh = (value) => this._number(value, value < 0.1 ? 3 : value < 10 ? 2 : 1);
    const devices = energy.devices.filter((d) => names.has(d.id)).sort((a, b) => b.kwh - a.kwh || names.get(a.id).localeCompare(names.get(b.id)));
    if (!devices.length) return "";
    const most = Math.max(...devices.map((d) => d.kwh)) || 1;
    // The overview is long already: the five that count most, and the others behind a button.
    const rows = (this._allEnergy ? devices : devices.slice(0, 5))
      .map((d) => `<span class="who"><b>${esc(names.get(d.id))}</b><small>${esc(t("about {watts} W less while off, for {hours} h", { watts: this._number(d.watts, 1), hours: this._number(d.hours, d.hours < 10 ? 1 : 0) }))}</small></span>
        <div class="lane to" aria-hidden="true"><i style="width:${Math.max(1, Math.round((d.kwh / most) * 100))}%"></i></div><span class="kwh">${esc(t("{kwh} kWh", { kwh: kwh(d.kwh) }))}</span>`)
      .join("");
    const total = devices.reduce((sum, d) => sum + (d.counted === false ? 0 : d.kwh), 0);
    const sum = energy.price
      ? t("About {kwh} kWh not used, about {money}", { kwh: kwh(total), money: this._money(total * energy.price, energy.currency) })
      : t("About {kwh} kWh not used", { kwh: kwh(total) });
    const since = energy.since ? t("Counted since {date}", { date: this._format({ day: "numeric", month: "long" }).format(new Date(`${energy.since}T12:00:00`)) }) : "";
    const WHY = {
      no_meter: N("its plug does not measure power"),
      many_meters: N("its plug has more than one power sensor"),
      little: N("not enough is measured yet, on duty and off duty"),
      shared: N("its meter measures more than this device"),
      no_less: N("it draws as much while it is off duty"),
    };
    const none = (energy.none || []).filter((d) => names.has(d.id) && WHY[d.why]).sort((a, b) => names.get(a.id).localeCompare(names.get(b.id)));
    const said = [
      t("Off Duty switches nothing off: a plug does, or you do. So Off Duty did not save this. It is what these devices did not use while they were off duty, and it is worked out, not measured."),
      t("For a device behind a plug that measures power: the power while the device was on duty in the last 14 days, less the power while it was off duty. That times the hours it was off duty this month. Of the power while on duty the low end is taken (only 1 in 5 of the measurements is lower): a printer would not have printed all those hours, it would have stood idle. A device that goes to sleep by itself would have used less than this."),
      energy.price
        ? t("The money is the kWh times the price of a kWh in Settings.")
        : t("Give the price of a kWh in Settings to see about how much money that is."),
      ...(devices.some((d) => d.counted === false) ? [t("Devices behind the same plug are counted once in the total.")] : []),
    ];
    const without = none.length
      ? `<p>${esc(tn(none.length, "{n} device with a plug has no figure:", "{n} devices with a plug have no figure:"))}</p><ul>${none.map((d) => `<li>${esc(t("{name}: {why}", { name: names.get(d.id), why: t(WHY[d.why]) }))}</li>`).join("")}</ul>`
      : "";
    return this._card("energy", `<h2>${t("Saved this month")}</h2>`, `<div class="nrg">${rows}</div>
      <div class="foot">${devices.length > 5 && !this._allEnergy ? `<button class="btn" data-do="all-energy">${t("Show all {n}", { n: devices.length })}</button>` : ""}<span class="sub">${esc([sum, t("the least each device draws while on × the hours it was off"), since].filter(Boolean).join(" · "))}</span></div>
      <details class="counted" data-fold="energy-how" ${this._folds["energy-how"] ? "open" : ""}><summary>${t("How this is counted")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>${said.map((text) => `<p>${esc(text)}</p>`).join("")}${without}</details>`);
  }

  /* A rule for a label or a room is called a group here, as in groups.py. Its key is "label:<id>" or "area:<id>". */

  _groupTitle({ kind, name }) {
    if (name === null) return kind === "label" ? t("Label was deleted") : t("Room was deleted");
    return kind === "label" ? t("Label: {name}", { name }) : t("Room: {name}", { name });
  }

  /** "from label Seasonal", for a device that has its rule from a label or a room. */
  _from(device) {
    if (!device.from) return "";
    return device.from.kind === "label" ? t("from label {name}", device.from) : t("from room {name}", device.from);
  }

  /** The label or the room whose rule a device gets when it has none of its own. As members in groups.py. */
  _groupOf(id) {
    const device = this._device(id);
    const groups = this._data.groups.filter((g) => g.name !== null);
    return groups.find((g) => g.kind === "label" && device?.labels?.includes(g.id)) || groups.find((g) => g.kind === "area" && device?.area_id === g.id);
  }

  /** The rules for labels and rooms. Only there once there is one: the first is made from the + on top. */
  _groupsCard() {
    const groups = this._data.groups;
    if (!groups.length) return "";
    const row = (g) => {
      const key = `${g.kind}:${g.id}`;
      const title = this._groupTitle(g);
      // What its rule reads is gone or says nothing: said here once, not on each of its devices.
      const sick = g.name !== null && g.health?.length;
      const text = [sick ? g.health.map((p) => this._ailment(p)).join(" · ") : this._rule(g.rule), g.name === null ? "" : tn(g.devices.length, "{n} device", "{n} devices"), g.rule.trial_until ? t("on trial") : ""].filter(Boolean).join(" · ");
      const edit = sick ? t("Fix rule") : t("Edit");
      const button = g.name === null
        ? `<button class="btn danger" data-do="group-remove" data-id="${esc(key)}" aria-label="${t("Remove")}: ${esc(title)}">${t("Remove")}</button>`
        : `<button class="btn" data-do="group-edit" data-id="${esc(key)}" aria-label="${edit}: ${esc(title)}">${edit}</button>`;
      return `<div class="row ${g.name === null ? "bad" : ""}"><${g.name === null ? "div" : `button data-do="group-edit" data-id="${esc(key)}"`} class="open">
        <span class="ico"><ha-icon aria-hidden="true" icon="${g.kind === "label" ? "mdi:label-outline" : "mdi:sofa-outline"}"></ha-icon></span>
        <span><b>${esc(title)}</b><small>${esc(text)}</small>${this._noteLine(g.rule)}</span></${g.name === null ? "div" : "button"}>${button}</div>`;
    };
    const mark = groups.some((g) => g.name !== null && g.health?.length) ? MARKS.warn : "";
    return this._card("groups", `<h2>${mark}${t("Rules for labels and rooms")} <span class="count">${groups.length}</span></h2>`, `${groups.map(row).join("")}
      <div class="foot"><button class="btn soft" data-do="group-new"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Rule for a label or room")}</button></div>`);
  }

  _holidayLine() {
    const { devices, until } = this._data.holiday;
    if (!devices.length) return "";
    // Started by itself: said so, with why. The name of a calendar event is nobody's business.
    const why = esc(this._startedBy(this._data.holiday_auto || {}));
    return `<div class="banner"><span><b>${until ? t("Holiday mode until {date}", { date: esc(this._date(until)) }) : t("Holiday mode is on")}</b>${why ? `${why} · ` : ""}${tn(devices.length, "{n} device off duty", "{n} devices off duty")}</span>
      <span class="end"><button class="btn" data-do="holiday">${t("Change")}</button><button class="btn" data-do="end-holiday">${t("End now")}</button></span></div>`;
  }

  /** What started a holiday or a mode by itself, or nothing when somebody did. */
  _startedBy({ by, since, calendar }) {
    if (by === "away" && since) return t("Started by itself: everybody away since {time}", { time: this._when(since) });
    return by === "calendar" ? t("Started by itself: an event of {calendar}", { calendar: this._entityName(calendar) }) : "";
  }

  /* ---------------------------------------------------------------- modes beside holiday mode */

  /** None with an Off Duty from before them, until Home Assistant has restarted. */
  _modes() {
    return this._data.modes || [];
  }

  /** What a mode does: "Sets 5 devices off duty". */
  _modeDoes({ does, devices }) {
    const n = Array.isArray(devices) ? devices.length : devices;
    return does === "on_duty" ? tn(n, "Keeps {n} device on duty", "Keeps {n} devices on duty") : tn(n, "Sets {n} device off duty", "Sets {n} devices off duty");
  }

  /** The modes with their switches. Only there once somebody made one: the way to the first is in Settings. */
  _modesCard() {
    const modes = this._modes();
    if (!modes.length) return "";
    const looks = this._onlyLooks();
    const row = (mode) => {
      const auto = mode.auto && (this._startedBy(mode.auto) || t("Starts by itself"));
      const said = [mode.on && t("On since {time}", { time: this._when(mode.since) }), this._modeDoes(mode), (!mode.on || mode.auto?.by) && auto].filter(Boolean).join(" · ");
      const wrong = this._autoGone(mode.auto) ? `<small class="bad">${t("Cannot start or end by itself: something it goes by is gone")}</small>` : "";
      const line = `<span class="ico"><ha-icon aria-hidden="true" icon="${esc(mode.icon)}"></ha-icon></span><span><b>${esc(mode.name)}</b><small>${esc(said)}</small>${wrong}</span>`;
      if (looks) return `<div class="row"><div class="open still">${line}</div></div>`;
      return `<div class="row"><button class="open" data-do="mode" data-id="${esc(mode.id)}">${line}</button>
        <label class="flips"><input type="checkbox" role="switch" data-do="mode-turn" data-id="${esc(mode.id)}" aria-label="${esc(mode.name)}" ${mode.on ? "checked" : ""}></label></div>`;
    };
    const more = looks || modes.length >= MAX_MODES ? "" : `<div class="foot">${this._newMode()}</div>`;
    return this._card("modes", `<h2>${t("Modes")} <span class="count">${modes.length}</span></h2>`, modes.map(row).join("") + more);
  }

  /** Whether the zone, the calendar or a person a mode goes by is not in Home Assistant any more. */
  _autoGone(auto) {
    if (!auto) return false;
    return [auto.calendar, ...(auto.away ? [auto.zone, ...auto.persons] : [])].some((id) => id && !this._hass.states[id]);
  }

  /** An update while Settings is open. */
  _drawModes(row) {
    const html = this._modeRows();
    if (this._modesDrawn === html) return;
    this._modesDrawn = html;
    const focused = row.contains(this.shadowRoot.activeElement);
    row.outerHTML = html;
    if (focused) this._main.querySelector("#modesaid button")?.focus({ preventScroll: true });
  }

  _newMode() {
    return `<button class="btn soft" type="button" data-do="mode-new"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Add a mode")}</button>`;
  }

  /** The part of Settings about modes: what they are, and the way to the first one. */
  _modeRows() {
    const modes = this._modes();
    return `<div class="set" id="modesaid"><div><b>${t("Your own modes")}</b><small>${t("For example Guests or Night. While a mode is on, it sets the devices you choose off duty or keeps them on duty, whatever their rule says. Each mode is a switch, also for automations.")}</small>
        ${modes.length ? `<small>${t("On the overview: {names}", { names: esc(modes.map((mode) => mode.name).join(", ")) })}</small>` : ""}</div>${modes.length < MAX_MODES ? this._newMode() : ""}</div>`;
  }

  /** The dialog of a mode, or of a new one. */
  _askMode(id) {
    const mode = this._modes().find((one) => one.id === id);
    if (id && !mode) return;
    const { name = "", icon = "mdi:tune-variant", does = "off_duty", devices = [], entity } = mode || {};
    const all = this._data.devices.filter((d) => d.rule.rule !== "must_stay_on").sort(byName);
    const picked = new Set(devices);
    const icons = MODE_ICONS[icon] ? Object.entries(MODE_ICONS) : [[icon, icon], ...Object.entries(MODE_ICONS)];
    const opt = (value, label) => `<div class="opt"><input type="radio" name="mode_does" id="m-${value}" value="${value}" ${value === does ? "checked" : ""}><label for="m-${value}">${label}</label></div>`;
    this._open(`<h2 id="title" tabindex="-1">${mode ? esc(name) : t("New mode")}</h2>
      <div class="say" role="status"><b></b><span>${t("When it is turned off, their rules decide again at once.")}</span></div>
      <div class="body"><div class="wakes todo"><label for="mode-name"><b>${t("Name")}</b></label>
          <input class="field" id="mode-name" name="mode_name" maxlength="${MAX_MODE_NAME}" dir="auto" autocomplete="off" value="${esc(name)}"></div>
        <div class="week icons" role="radiogroup" aria-label="${t("Picture")}">${icons.map(([value, label]) => `<label title="${esc(t(label))}"><input type="radio" name="mode_icon" value="${esc(value)}" aria-label="${esc(t(label))}" ${value === icon ? "checked" : ""}><span><ha-icon aria-hidden="true" icon="${esc(value)}"></ha-icon></span></label>`).join("")}</div>
        <fieldset aria-label="${t("While it is on")}">
          ${opt("off_duty", t("Set these devices off duty"))}
          ${opt("on_duty", t("Keep these devices on duty"))}</fieldset>
        ${all.length ? `<div class="holiday"><label><input type="checkbox" id="everything"><b>${t("All devices")}</b></label>
          ${all.map((d) => `<label><input type="checkbox" name="mode_device" value="${esc(d.id)}" ${picked.has(d.id) ? "checked" : ""}><span><b>${esc(this._name(d.id, d.name))}</b><small>${esc(this._where(d))}</small></span></label>`).join("")}</div>` : `<p>${t("Add a device first. One that must stay on cannot be in a mode.")}</p>`}
        <details class="options" ${mode?.auto ? "open" : ""}><summary><span>${t("Start by itself")}</span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>${this._modeByItself(mode?.auto || {})}</details>
        ${entity ? `<p class="entity">${t("Also as {entity}, for automations.", { entity: `<code>${esc(entity)}</code>` })}</p>` : ""}</div>
      <div class="acts">${mode ? `<button class="btn danger" type="button" data-do="mode-remove" data-id="${esc(id)}">${t("Delete mode")}</button>` : ""}<span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="mode-save" data-id="${esc(id)}" ${all.length ? "" : "disabled"}>${t("Save")}</button></div>`);
    const boxes = [...this._dialog.querySelectorAll("[name=mode_device]")];
    const everything = this._dialog.querySelector("#everything");
    const count = () => {
      const n = boxes.filter((box) => box.checked).length;
      if (everything) {
        everything.checked = n > 0 && n === boxes.length;
        everything.indeterminate = n > 0 && n < boxes.length;
      }
      this._dialog.querySelector(".say b").textContent = n ? this._modeDoes({ does: this._dialog.querySelector("[name=mode_does]:checked").value, devices: n }) : t("Choose at least one device.");
    };
    everything?.addEventListener("change", () => {
      for (const box of boxes) box.checked = everything.checked;
      count();
    });
    this._dialog.querySelector(".body").addEventListener("input", (ev) => ev.target !== everything && count());
    count();
    this._wordField();
    this._dialog.querySelector(".byitself").addEventListener("change", () => this._drawUnseen());
    this._drawUnseen();
  }

  /* ---------------------------------------------------------------- saved conditions */

  /** The conditions with a name of their own. None with an Off Duty from before them, until Home Assistant has restarted. */
  _savedOnes() {
    return this._data.saved_conditions || [];
  }

  _savedName(id) {
    return this._savedOnes().find((one) => one.id === id)?.name || t("not there any more");
  }

  /** The rules that use one, by the name of their device, label or room. A rule of a label or a room counts once. */
  _usesOf(id) {
    const uses = (rule) => everything(rule).some((c) => c.saved === id);
    return [...this._data.devices.filter((d) => !d.from && uses(d.rule)).map((d) => this._name(d.id, d.name)), ...(this._data.groups || []).filter((g) => uses(g.rule)).map((g) => this._groupTitle(g))];
  }

  /** What one looks at, as a sentence of its own: "Between 1 Jul and 31 Aug, every year". */
  _savedSays(one) {
    return upper(this._condition(opened(one.condition)));
  }

  /** The part of Settings about them: a line each, with how many rules use it. */
  _savedRows() {
    const all = this._savedOnes();
    const add = all.length < MAX_SAVED ? `<button class="btn soft" type="button" data-do="saved-new"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Save condition")}</button>` : "";
    const row = (one) => {
      const n = this._usesOf(one.id).length;
      return `<div class="set"><div><b dir="auto">${esc(one.name)}</b><small>${esc(this._savedSays(one))}</small><small>${n ? tn(n, "Used by {n} rule", "Used by {n} rules") : t("No rule uses it yet")}</small></div>
        <button class="btn" type="button" data-do="saved" data-id="${esc(one.id)}" aria-label="${esc(t("Change: {name}", { name: one.name }))}">${t("Change")}</button></div>`;
    };
    return `<div id="savedsaid"><div class="set"><div><b>${t("Conditions for several rules")}</b><small>${t("Give a condition a name, for example School holidays, and choose it in the editor of each rule. You then change it in one place.")}</small></div>${add}</div>${[...all].sort(byName).map(row).join("")}</div>`;
  }

  /** An update while Settings is open. */
  _drawSaved(box) {
    const html = this._savedRows();
    if (this._savedDrawn === html) return;
    this._savedDrawn = html;
    const focused = box.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement.dataset : null;
    box.outerHTML = html;
    if (focused) (this._main.querySelector(`#savedsaid [data-do=saved][data-id="${CSS.escape(focused.id || "")}"]`) || this._main.querySelector("#savedsaid button"))?.focus({ preventScroll: true });
  }

  /** Whether the open dialog is that of a saved condition: it has the form of the editor, and no rule. */
  _atSaved() {
    return Boolean(this._dialog.querySelector("[data-saved]"));
  }

  /** The dialog of a saved condition, or of a new one. Its fields are those of the editor. */
  async _askSaved(id) {
    const one = this._savedOnes().find((other) => other.id === id);
    if (id && !one) return;
    const first = one ? opened(one.condition) : { rule: "dates", start: "11-01", end: "03-31" };
    // As the rule of a label or a room: it is of no device.
    const nobody = "group:new";
    try {
      await this._askFacts(nobody, [first], { isNew: true });
    } catch (err) {
      this._toast(t(problem(err)));
      return;
    }
    const uses = id ? this._usesOf(id) : [];
    const names = (uses.length > 12 ? [...uses.slice(0, 12), t("{count} more", { count: uses.length - 12 })] : uses).join(", ");
    const said = uses.length
      ? `<p><b>${esc(tn(uses.length, "Used by {n} rule: {names}", "Used by {n} rules: {names}", { names }))}</b> ${t("A change counts for all of them, as if you changed each rule. To delete it, first choose another condition in these rules.")}</p>`
      : `<p>${t("To use it, choose “A saved condition” in the editor of a rule. As an exception it keeps a device on duty.")}</p>`;
    this._group = { isNew: true, key: "" };
    this._editing = nobody;
    this._items = [first];
    this._unless = [];
    this._join = "or";
    this._at = [0];
    this._eventSwitch = false;
    this._also = new Set();
    this._lists = new Map([["#all-entities", () => this._allEntities(nobody)]]);
    this._open(`<h2 id="title" tabindex="-1">${one ? esc(one.name) : t("Save condition")}</h2>
      <div class="say" role="status" data-id="${nobody}"><b></b><span></span></div>
      <div class="body" data-saved><input type="radio" name="mode" value="off" checked hidden>${said}
        <div class="wakes todo"><label for="saved-name"><b>${t("Name")}</b></label>
          <input class="field" id="saved-name" name="saved_name" maxlength="${MAX_SAVED_NAME}" dir="auto" autocomplete="off" value="${esc(one?.name || "")}"></div>
        <fieldset data-form></fieldset><datalist id="all-entities"></datalist></div>
      <div class="acts">${one && !uses.length ? `<button class="btn danger" type="button" data-do="saved-remove" data-id="${esc(id)}">${t("Delete")}</button>` : ""}<span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="saved-save" data-id="${esc(id)}">${t("Save")}</button></div>`);
    this._dialog.querySelector("[data-form]").innerHTML = this._formHtml(nobody);
    const form = this._dialog.querySelector("form");
    form.addEventListener("input", () => this._refresh());
    form.addEventListener("change", (ev) => {
      this._refresh();
      if (ev.target.name === "rule") this._showChosen();
    });
    this._bindEntity("");
    this._refresh();
  }

  /** The sentence on top of that dialog: what it looks at, and whether that is so now. */
  _saySaved() {
    let [text, now] = ["", ""];
    try {
      const condition = this._readCondition(this._formKind(), "");
      const { off, fact, facts, wait } = this._holds(condition, this._editing);
      text = upper(this._condition(condition, true));
      const so = off === null ? t("That can't be told right now.") : wait ? t("Right now this is not so yet.") : off ? t("Right now this is so.") : t("Right now this is not so.");
      now = [...(facts || [fact]).filter(Boolean).map((one) => `${one}.`), so].join(" ");
    } catch (err) {
      text = err.message;
    }
    const box = this._dialog.querySelector(".say");
    for (const [el, value] of [[box.firstElementChild, text], [box.lastElementChild, now]]) if (el.textContent !== value) el.textContent = value;
  }

  _readSaved(field = "saved_name") {
    const el = this._dialog.querySelector(`[name=${field}]`);
    const name = el.value.trim();
    if (!name) throw mistake(t("Enter a name."), el);
    return { name, condition: closed(this._readCondition(this._formKind(), "")) };
  }

  /** The way to save the condition in the form for other rules: a button, and a name once it is pressed. */
  _drawKeep(asked = false) {
    const box = this._dialog.querySelector("[data-keep]");
    if (!box) return;
    const kind = this._formKind();
    box.hidden = !this._data.saved_conditions || !this._at || this._savedOnes().length >= MAX_SAVED || !SAVABLE.includes(kind);
    if (asked) {
      box.innerHTML = `<div class="wakes"><label for="keep-name"><b>${t("Save this condition for other rules")}</b></label>
        <input class="field" id="keep-name" name="keep_name" maxlength="${MAX_SAVED_NAME}" dir="auto" autocomplete="off" placeholder="${t("Name")}" aria-describedby="keep-says">
        <small id="keep-says">${t("This rule then uses it too. You find it in Settings, to change it for all its rules at once.")}</small></div>
        <button class="btn soft" type="button" data-do="keep-save">${t("Save condition")}</button>`;
      box.querySelector("input").focus();
    } else if (!box.innerHTML) box.innerHTML = `<button class="btn soft" type="button" data-do="keep-ask"><ha-icon aria-hidden="true" icon="mdi:content-save-outline"></ha-icon> ${t("Save this condition for other rules")}</button>`;
  }

  /** Save the condition in the form with a name, and let the rule in the editor use it. The rule itself is not saved yet. */
  async _keepCondition(button) {
    this._dialog.querySelector(".error")?.remove();
    button.disabled = true;
    try {
      const { name, condition } = this._readSaved("keep_name");
      const place = this._at;
      const { saved } = await this._hass.callWS({ type: "off_duty/saved/save", name, condition });
      // Known here before the update that brings it.
      if (!this._savedOnes().some((one) => one.id === saved)) this._data.saved_conditions = [...this._savedOnes(), { id: saved, name, condition }];
      this._toast(t("Saved as “{name}”. Save the rule as well, to use it here.", { name }));
      if (!button.isConnected || this._at !== place) return;
      const [list, index] = this._place(place);
      list[index] = opened({ rule: "saved", saved, condition });
      this._edited = true;
      this._show("[name=rule]:checked");
    } catch (err) {
      if (button.isConnected) this._fail(this._refusal(err));
      else this._toast(t(problem(err)));
    }
    button.disabled = false;
  }

  /** How a mode starts and ends by itself (auto_modes.py): as holiday mode does, but away from a zone somebody chooses. */
  _modeByItself(auto) {
    const zones = Object.keys(this._hass.states).filter((id) => id.startsWith("zone.")).map((id) => ({ id, name: this._entityName(id) })).sort(byName);
    const chosen = auto.zone || "zone.home";
    if (!zones.some((zone) => zone.id === chosen)) zones.push({ id: chosen, name: t("{name} (not found)", { name: chosen }) });
    const where = `<span class="unit line"><label for="auto-zone">${t("Away from")}</label> <select class="field" id="auto-zone" name="auto_zone">${zones.map((zone) => `<option value="${esc(zone.id)}" ${zone.id === chosen ? "selected" : ""}>${esc(zone.name)}</option>`).join("")}</select></span>
      ${zones.length > 1 ? "" : `<small>${t("For a second home, first make a zone of it in Home Assistant.")}</small>`}
      <small role="status" data-unseen></small>`;
    return `<div class="byitself">${this._waysToStart(auto, where)}
      <div class="opt"><input type="checkbox" id="auto-home" name="auto_end_home" ${(auto.end_home ?? true) ? "checked" : ""}><label for="auto-home">${t("End when the first person is there")}<small>${t("Only when it started by itself. A mode you turn on yourself is never ended by this.")}</small></label></div>
      <div class="opt"><input type="checkbox" id="auto-tell" name="auto_tell" ${(auto.tell ?? true) ? "checked" : ""}><label for="auto-tell">${t("Send a message when it starts or ends by itself")}</label></div></div>`;
  }

  /** The persons who count, but whom nobody can see arrive in this zone: a router only knows home. As `_in_zone` in by_itself.py. */
  _drawUnseen() {
    const find = (name) => this._dialog.querySelector(`[name=${name}]`);
    const { states } = this._hass;
    const seen = (id) => (states[id]?.attributes.device_trackers || []).some((e) => states[e]?.attributes.source_type === "gps");
    const zone = find("auto_zone").value;
    const counted = zone === "zone.home" || !find("auto_away").checked ? [] : [...this._dialog.querySelectorAll("[name=auto_person]:checked")].map((box) => box.value);
    const unseen = counted.filter((id) => !seen(id)).map((id) => this._entityName(id));
    const why = unseen.length ? t("Nobody can see these persons arrive there, because they have no phone or tracker with a place on the map: {names}", { names: unseen.join(", ") }) : "";
    const said = this._dialog.querySelector("[data-unseen]");
    if (said.textContent !== why) said.textContent = why;
  }

  _readMode() {
    const field = this._dialog.querySelector("[name=mode_name]");
    const name = field.value.trim();
    if (!name) throw mistake(t("Enter a name."), field);
    const devices = [...this._dialog.querySelectorAll("[name=mode_device]:checked")].map((box) => box.value);
    if (!devices.length) throw mistake(t("Choose at least one device."), this._dialog.querySelector("[name=mode_device]"));
    const chosen = (what) => this._dialog.querySelector(`[name=mode_${what}]:checked`).value;
    const find = (what) => this._dialog.querySelector(`[name=auto_${what}]`);
    const auto = this._readWays();
    const by = auto.away || auto.calendar ? { ...auto, hours: auto.hours ?? 24, zone: find("zone").value, tell: find("tell").checked } : null;
    return { name, icon: chosen("icon"), does: chosen("does"), devices, auto: by };
  }

  /** The switch of a mode. It shows what Off Duty says: when that refuses, it goes back. */
  async _turnMode(id, on) {
    try {
      await this._hass.callWS({ type: "off_duty/mode/turn", mode: id, on });
    } catch (err) {
      this._toast(t(problem(err)));
    }
    if (this._tab === "overview") this._render();
  }

  /** While Off Duty is paused: until when, and how many devices would be off duty without it. */
  _pauseLine() {
    const { on, until, count } = this._data.pause || {};
    if (!on) return "";
    const would = count ? tn(count, "{n} device would be off duty now.", "{n} devices would be off duty now.") : t("No device would be off duty now.");
    return `<div class="banner"><span><b>${until ? t("Off Duty is paused until {time}", { time: esc(this._when(until)) }) : t("Off Duty is paused")}</b>${t("Everything loads as normal.")} ${would}</span>
      <span class="end"><button class="btn" data-do="resume">${t("Resume")}</button></span></div>`;
  }

  _askPause() {
    // The next full hour, as the clock at home shows it now.
    const hour = `${String((new Date().getHours() + 1) % 24).padStart(2, "0")}:00`;
    const entity = this._data.pause?.entity;
    const opt = (value, label, more = "") => `<div class="opt"><input type="radio" name="pause" id="p-${value}" value="${value}" ${value === "hour" ? "checked" : ""}>
      <label for="p-${value}">${label}</label>${more ? `<div class="more">${more}</div>` : ""}</div>`;
    this._open(`<h2 id="title" tabindex="-1">${t("Pause Off Duty?")}</h2>
      <div class="body"><p>${t("Nothing gets unloaded, and what is unloaded now is set up again. Must stay on keeps watching.")}</p>
        <fieldset aria-label="${t("Paused until")}">
        ${opt("hour", t("For an hour"))}
        ${opt("time", t("Until a time"), `<input class="field" type="time" name="pause_time" value="${hour}" aria-label="${t("Paused until")}">`)}
        ${opt("resume", t("Until I resume"))}</fieldset>
        ${entity ? `<p class="entity">${t("Also as {entity}, for automations.", { entity: `<code>${esc(entity)}</code>` })}</p>` : ""}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="pause-now">${t("Pause")}</button></div>`);
  }

  /** What the pause dialog says: 60 minutes, a time, or nothing for a pause until somebody resumes. */
  _readPause() {
    const choice = this._dialog.querySelector("[name=pause]:checked")?.value;
    if (choice === "hour") return { minutes: 60 };
    if (choice === "time") {
      const field = this._dialog.querySelector("[name=pause_time]");
      if (!field.value) throw mistake(t("Choose a time."), field);
      return { until_time: field.value };
    }
    return {};
  }

  _askHoliday() {
    const { devices, until, chosen } = this._data.holiday;
    const all = this._data.devices.filter((d) => d.rule.rule !== "must_stay_on").sort(byName);
    const picked = new Set(devices.length ? devices : chosen || all.map((d) => d.id));
    const tomorrow = this._tomorrow();
    this._open(`<h2 id="title" tabindex="-1">${t("Holiday mode")}</h2>
      <div class="say" role="status"><b></b><span>${t("These devices are off duty while you are away, whatever their rule says. Must-stay-on devices keep their alerts.")}</span></div>
      <div class="body"><div class="set"><div><label for="last"><b>${t("Last day away")}</b></label><small>${t("Leave empty to end it yourself.")}</small></div>
          <input class="field" id="last" name="last" type="date" data-clear min="${new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10)}" value="${esc(devices.length ? until || "" : tomorrow)}"></div>
        ${devices.length ? "" : `<div class="leaving" data-leaving hidden></div>`}
        <div class="holiday"><label><input type="checkbox" id="everything"><b>${t("All devices")}</b></label>
          ${all.map((d) => `<label><input type="checkbox" name="away" value="${esc(d.id)}" ${picked.has(d.id) ? "checked" : ""}><span><b>${esc(d.name)}</b><small>${esc(this._where(d))}</small></span></label>`).join("")}</div>
        ${this._byItself()}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        ${devices.length ? "" : `<button class="btn" type="button" data-do="save-holiday">${t("Save")}</button>`}
        <button class="btn fill" type="button" data-do="start-holiday">${devices.length ? t("Save") : t("Start")}</button></div>`);
    const boxes = [...this._dialog.querySelectorAll("[name=away]")];
    const everything = this._dialog.querySelector("#everything");
    const last = this._dialog.querySelector("#last");
    const count = () => {
      const n = boxes.filter((box) => box.checked).length;
      everything.checked = n === boxes.length;
      everything.indeterminate = n > 0 && n < boxes.length;
      this._dialog.querySelector(".say b").textContent = !n
        ? t("Choose at least one device.")
        : last.value
          ? tn(n, "{n} device off duty until {date}", "{n} devices off duty until {date}", { date: this._date(last.value) })
          : tn(n, "{n} device off duty", "{n} devices off duty");
      this._drawLeaving();
    };
    this._leaving = null;
    this._leavingAll = false;
    everything.addEventListener("change", () => {
      for (const box of boxes) box.checked = everything.checked;
      count();
    });
    this._dialog.querySelector(".body").addEventListener("input", (ev) => ev.target !== everything && count());
    count();
    this._dialog.querySelector(".byitself").addEventListener("change", () => this._drawNear());
    this._drawNear();
    this._wordField();
    this._loadLeaving();
  }

  /** The word an event has to have can only be typed when it counts. */
  _wordField() {
    const word = this._dialog.querySelector("[name=auto_word]");
    const only = this._dialog.querySelector("[name=auto_only]");
    const able = () => (word.disabled = !only.checked);
    only.addEventListener("change", () => {
      able();
      if (only.checked) word.focus();
    });
    able();
  }

  /* What is worth a look before a holiday (leaving.py): a list in the dialog that starts one. Starting never waits for it. */

  async _loadLeaving() {
    const box = this._dialog.querySelector("[data-leaving]");
    if (!box) return;
    try {
      const found = await this._hass.callWS({ type: "off_duty/leaving" });
      if (!box.isConnected) return;
      this._leaving = found;
      this._drawLeaving();
    } catch {
      // Without the list the dialog is what it was. So it is until Home Assistant has restarted after an update.
    }
  }

  /** What matters for the devices that are ticked and the last day in the dialog, the most serious first. As `fitting` in leaving.py. */
  _leavingFor(found) {
    const ticked = new Set([...this._dialog.querySelectorAll("[name=away]:checked")].map((box) => box.value));
    const last = this._dialog.querySelector("#last").value;
    const rank = ({ key }) => LEAVING.indexOf(key);
    return found
      .filter((item) => (item.key === "plug_on" ? item.needed.every((id) => ticked.has(id)) : item.key === "battery_empty" ? last && item.date <= last : true))
      .sort((a, b) => rank(a) - rank(b));
  }

  _leavingSaid({ key, entity, level }, d) {
    switch (key) {
      case "missing":
        return d.unavailable_since ? t("Unavailable since {when}", { when: this._when(d.unavailable_since) }) : t("Unavailable");
      case "switched_off":
        return d.off_since ? t("Off since {when}", { when: this._when(d.off_since) }) : t("Switched off");
      case "value_wrong":
        return this._pastLimit(d);
      case "stuck":
        return t("{entity}: the same since {when}", { entity: this._stuckAt(d.rule.stuck_entity), when: this._when(d.stuck_since) });
      case "work":
        return t("Being worked on");
      case "battery_low":
        return this._battery(level);
      case "quiet":
        return d.last_heard ? this._heard(d.last_heard) : t("Gone quiet");
      case "signal_weak":
        return this._signalSaid(d)[0] || t("Weaker signal");
      case "battery_empty":
        return t("The battery will probably be empty before you are back");
      default:
        return t("{entity} is still on", { entity: this._entityName(entity) });
    }
  }

  _drawLeaving() {
    const box = this._dialog.querySelector("[data-leaving]");
    if (!box || !this._leaving) return;
    const devices = new Map(this._data.devices.map((d) => [d.id, d]));
    const rows = new Map();
    for (const item of this._leavingFor(this._leaving)) {
      const d = devices.get(item.id);
      // A device whose rule was deleted since then.
      if (item.id && !d) continue;
      const at = item.id || item.key;
      if (!rows.has(at)) rows.set(at, { at, d, first: item.key, said: [] });
      if (d) {
        const said = this._leavingSaid(item, d);
        const after = rows.get(at).said.length && ["quiet", "battery_empty"].includes(item.key);
        rows.get(at).said.push(after ? lower(said) : said);
      }
    }
    const row = ({ at, d, first, said }) => {
      const [icon, name, text] = d
        ? [this._icon(d.id), this._name(d.id, d.name), said.join(" · ")]
        : at === "paused"
          ? ["mdi:pause", t("Off Duty is paused"), t("Everything loads as normal.")]
          : ["mdi:bell-off-outline", t("Nobody gets an alert"), `${t("Settings")}: ${t("Where alerts go")}`];
      const what = `<span class="ico"><ha-icon aria-hidden="true" icon="${icon}"></ha-icon></span><span><b>${esc(name)}</b><small>${esc(text)}</small></span>`;
      const bad = ["missing", "switched_off", "value_wrong", "stuck"].includes(first) ? "bad" : "";
      return `<div class="row ${bad}">${d ? `<button class="open" type="button" data-do="leaving-device" data-id="${esc(d.id)}">${what}</button>` : `<div class="what">${what}</div>`}</div>`;
    };
    const all = [...rows.values()];
    const shown = this._leavingAll ? all : all.slice(0, FEW);
    const more = all.length > shown.length ? `<button class="btn soft" type="button" data-do="leaving-all">${t("Show all {n}", { n: formatNumber(all.length) })}</button>` : "";
    const html = all.length ? `<h3 tabindex="-1">${t("Before you go")}</h3>${shown.map(row).join("")}${more}` : `<small>${t("Nothing needs a look before you go.")}</small>`;
    box.hidden = false;
    if (box.dataset.html === html) return;
    const held = box.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement.dataset.id : null;
    box.innerHTML = html;
    box.dataset.html = html;
    if (held !== null) this._focusLeaving(held);
  }

  _focusLeaving(id) {
    const box = this._dialog.querySelector("[data-leaving]");
    (box.querySelector(id ? `[data-id="${CSS.escape(id)}"]` : "h3") || this._dialog.querySelector("#title")).focus();
  }

  /** The page of a device from the list. What was chosen in the dialog is kept, and is there again when the page is closed. */
  _openFromLeaving(id) {
    const form = this._dialog.firstElementChild;
    const under = { form, id, opener: this._opener, edited: this._edited, top: form.querySelector(".body").scrollTop };
    this._openPage(id);
    this._under = under;
  }

  /** Back to the holiday dialog that a page was opened from. */
  _backUnder() {
    const under = this._under;
    this._under = null;
    if (!under || !this.isConnected || this._tab !== "overview") return;
    this._dialog.className = "";
    this._dialog.replaceChildren(under.form);
    this._opener = under.opener;
    this._edited = under.edited;
    this._dialog.showModal();
    under.form.querySelector(".body").scrollTop = under.top;
    this._focusLeaving(under.id);
    // Something may have been put right there.
    this._loadLeaving();
  }

  /**
   * Holiday mode by itself: the ways it can start, and how it ends. Saved with the devices above, which are
   * the ones such a holiday is for.
   */
  _byItself() {
    const auto = this._data.holiday_auto || {};
    return `<div class="byitself"><h3>${t("Start by itself")}</h3>
      ${this._waysToStart(auto)}
      <div class="opt"><input type="checkbox" id="auto-home" name="auto_end_home" ${(auto.end_home ?? true) ? "checked" : ""}><label for="auto-home">${t("End when the first person is home")}<small>${t("Only a holiday that started by itself. The devices start to wake as soon as somebody is seen at home.")}</small></label></div>
      ${this._nearField(auto)}
      <p>${t("You are told when it starts and when it ends, where the alerts go. A holiday you start yourself is never ended by this.")}</p></div>`;
  }

  /** The two ways holiday mode or a mode can start by itself. `where`: what stands under the hours, for a mode. */
  _waysToStart(auto, where = "") {
    const chosen = new Set(auto.persons || []);
    // Somebody without a device tracker is never located. One that was chosen before stays in the list, to take away.
    const people = this._people().filter((p) => p.tracked || chosen.has(p.id));
    for (const id of chosen) if (!people.some((p) => p.id === id)) people.push({ id, name: id });
    const who = people.length
      ? `<small>${t("Who has to be away")}</small><span class="who" role="group" aria-label="${t("Who has to be away")}">${people.map((p) => `<label class="tick"><input type="checkbox" name="auto_person" value="${esc(p.id)}" ${!chosen.size || chosen.has(p.id) ? "checked" : ""}> ${esc(p.name)}</label>`).join("")}</span>`
      : `<small>${t("Home Assistant cannot tell where anybody is: no person has a device tracker.")}</small>`;
    const calendars = Object.values(this._hass.states)
      .filter((s) => s.entity_id.startsWith("calendar.") && (s.entity_id === auto.calendar || this._hass.entities?.[s.entity_id]?.platform !== "off_duty"))
      .map((s) => ({ id: s.entity_id, name: this._entityName(s.entity_id) }))
      .sort(byName);
    if (auto.calendar && !calendars.some((c) => c.id === auto.calendar)) calendars.push({ id: auto.calendar, name: auto.calendar });
    const option = (c) => `<option value="${esc(c.id)}" ${c.id === auto.calendar ? "selected" : ""}>${esc(c.name)}</option>`;
    return `<div class="opt"><input type="checkbox" id="auto-away" name="auto_away" ${auto.away ? "checked" : ""}><label for="auto-away">${t("When everybody has been away for")}</label>
        <div class="more"><span class="unit"><input class="field" type="number" inputmode="decimal" name="auto_hours" min="1" max="720" step="any" required value="${esc(auto.hours ?? 24)}" aria-label="${t("Hours")}"> ${t("h")}</span>${where}${who}</div></div>
      <div class="opt"><input type="checkbox" id="auto-calendar" name="auto_calendar" ${auto.calendar ? "checked" : ""}><label for="auto-calendar">${t("During events of a calendar")}</label>
        <div class="more"><select class="field wide" name="auto_calendar_entity" aria-label="${t("Calendar")}"><option value="">${calendars.length ? t("Choose a calendar…") : t("Home Assistant has no calendar")}</option>${calendars.map(option).join("")}</select>
          <span class="unit line"><label class="tick"><input type="checkbox" name="auto_only" ${auto.word ? "checked" : ""}> ${t("Only events with the word")}</label>
            <input class="field" name="auto_word" maxlength="100" value="${esc(auto.word || "")}" aria-label="${t("Word in the name of the event")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></span>
          <small>${t("It ends when the event is over.")}</small></div></div>`;
  }

  /** End it already when somebody is on the way home (coming_home.py). The setting is in km, the field in the unit of the house. */
  _nearField(auto) {
    const { unit, most, of } = this._distance();
    // One that was turned on before stays, so that it can be turned off. Then the reason why it does nothing is under it.
    const off = !auto.near;
    return `<div class="opt" data-near><input type="checkbox" id="auto-near" name="auto_near" ${off ? "" : "checked"}><label for="auto-near">${t("Already when somebody is on the way home")}<small>${t("Then the devices are ready when you walk in. Only for a holiday that started because everybody was away. Off Duty never keeps or shows where somebody is.")}</small><small class="why" role="status"></small></label>
        <div class="more"><span class="unit line">${t("Distance from home")} <span class="together"><input class="field" type="number" inputmode="decimal" name="auto_near_distance" min="1" max="${most}" step="any" required value="${esc(Number((of * (auto.near || 5)).toFixed(1)))}" aria-label="${t("Distance from home")}"> ${esc(unit)}</span></span></div></div>`;
  }

  /** The unit of distance of this house: its name, the most that can be chosen, and how many of it are in a km. */
  _distance() {
    return this._hass.config?.unit_system?.length === "mi" ? { unit: "mi", most: 30, of: 0.621371 } : { unit: "km", most: 50, of: 1 };
  }

  /** Why nobody can be seen on the way home, or nothing. `counted` are the persons that are ticked. */
  _nearProblem(counted) {
    const { states } = this._hass;
    const home = states["zone.home"]?.attributes || {};
    if (!Number.isFinite(home.latitude) || !Number.isFinite(home.longitude) || !(home.latitude || home.longitude)) return t("Home Assistant does not know where home is.");
    // At home a router can speak for a phone, so the phone itself is asked too.
    const located = (id) => [id, ...(states[id]?.attributes.device_trackers || [])].some((e) => states[e]?.attributes.source_type === "gps" || (e !== id && Number.isFinite(states[e]?.attributes.latitude)));
    return counted.some(located) ? "" : t("Nobody who counts has a phone or another tracker that says where it is on the map.");
  }

  /** Offer the distance only when it can do something, with the reason when it cannot. */
  _drawNear() {
    const find = (name) => this._dialog.querySelector(`[name=${name}]`);
    const near = find("auto_near");
    if (!near) return;
    const why = this._nearProblem([...this._dialog.querySelectorAll("[name=auto_person]:checked")].map((box) => box.value));
    near.disabled = !find("auto_away").checked || !find("auto_end_home").checked || Boolean(why && !near.checked);
    find("auto_near_distance").disabled = near.disabled;
    const said = this._dialog.querySelector("[data-near] .why");
    if (said.textContent !== why) said.textContent = why;
  }

  /** What the dialog says about the ways to start by itself, for holiday mode and for a mode. */
  _readWays() {
    const find = (name) => this._dialog.querySelector(`[name=${name}]`);
    const away = find("auto_away").checked;
    const hours = find("auto_hours");
    if (away && !hours.checkValidity()) throw mistake(t("Enter 1 to 720 hours."), hours);
    const boxes = [...this._dialog.querySelectorAll("[name=auto_person]")];
    const ticked = boxes.filter((box) => box.checked).map((box) => box.value);
    if (away && boxes.length && !ticked.length) throw mistake(t("Choose at least one person."), boxes[0]);
    const calendar = find("auto_calendar").checked ? find("auto_calendar_entity").value : "";
    if (find("auto_calendar").checked && !calendar) throw mistake(t("Choose the calendar."), find("auto_calendar_entity"));
    const word = calendar && find("auto_only").checked ? find("auto_word").value.trim() : "";
    if (calendar && find("auto_only").checked && !word) throw mistake(t("Enter the word, or take the tick away."), find("auto_word"));
    return {
      away,
      // A number that cannot be read while this way is off is not saved: the one from before stays.
      ...(hours.checkValidity() ? { hours: Number(hours.value) } : {}),
      // Everybody ticked means everybody, also a person who is added later.
      persons: ticked.length === boxes.length ? [] : ticked,
      calendar,
      word,
      end_home: find("auto_end_home").checked,
    };
  }

  /** What the dialog says about holiday mode by itself, as the settings to save. */
  _readByItself() {
    const find = (name) => this._dialog.querySelector(`[name=${name}]`);
    const ways = Object.fromEntries(Object.entries(this._readWays()).map(([key, value]) => [`holiday_${key}`, value]));
    const near = find("auto_near");
    const distance = find("auto_near_distance");
    const { unit, most, of } = this._distance();
    if (near.checked && !near.disabled && !distance.checkValidity()) throw mistake(t("Enter a distance of 1 to {n} {unit}.", { n: most, unit }), distance);
    const was = this._data.holiday_auto?.near || 0;
    // The same number as was shown is the same distance: miles that were rounded change nothing.
    const same = was && Number(distance.value) === Number((of * was).toFixed(1));
    return {
      ...ways,
      holiday_near: !near.checked ? 0 : same || !distance.checkValidity() ? was : Number((Number(distance.value) / of).toFixed(3)),
    };
  }

  /**
   * Save what the holiday dialog says. `start`: start the holiday now, or change the one that runs. Without it
   * only the choice of devices and holiday mode by itself are saved, and nothing starts.
   */
  async _saveHoliday(start) {
    const holiday = this._readHoliday();
    const settings = this._readByItself();
    const { devices, until } = this._data.holiday;
    const auto = this._data.holiday_auto || {};
    const same = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
    // A holiday that runs is only started again when its devices or its last day changed: one that started
    // by itself would become a holiday by hand, which is not what saving a setting asks for.
    const running = devices.length > 0;
    const again = running && !(same(devices, holiday.device_id) && (until || "") === (holiday.until || ""));
    if (start ? !running || again : false) await this._hass.callService("off_duty", "start_holiday", holiday);
    const before = { holiday_away: Boolean(auto.away), holiday_hours: auto.hours ?? 24, holiday_calendar: auto.calendar || "", holiday_word: auto.word || "", holiday_end_home: auto.end_home ?? true, holiday_near: auto.near || 0 };
    const changed = Object.keys(before).some((key) => key in settings && settings[key] !== before[key]) || !same(auto.persons || [], settings.holiday_persons);
    if (!changed && (start || running)) return;
    // The devices are the ones a holiday is for when it starts by itself. Of a holiday that runs they are known.
    const chosen = start || running ? {} : { holiday_devices: holiday.device_id };
    await this._hass.callWS({ type: "off_duty/settings", boot_delay: this._data.boot_delay, missing_minutes: this._data.missing_minutes, ...settings, ...chosen });
  }

  _readHoliday() {
    const ids = [...this._dialog.querySelectorAll("[name=away]:checked")].map((box) => box.value);
    const last = this._dialog.querySelector("[name=last]");
    if (!ids.length) throw mistake(t("Choose at least one device."), this._dialog.querySelector("[name=away]"));
    if (!last.checkValidity()) throw mistake(t("Choose today or a later day."), last);
    return { device_id: ids, ...(last.value ? { until: last.value } : {}) };
  }

  _suggestions(items) {
    // Devices to watch are advice, so they come after what saves noise now, with the strongest reason first.
    const rank = (d) => Object.keys(WATCH).indexOf(d.signal);
    // A rule to tidy away is the least urgent of all: last.
    const later = ["watch", "unused", "forgotten", "tidy", "new"];
    // An integration that is gone as a whole is a fault, and stands for many devices: first.
    const sorted = [...items.filter((d) => d.kind === "cause").sort(byName), ...items.filter((d) => d.kind !== "cause" && !later.includes(d.kind)).sort(byName), ...items.filter((d) => d.kind === "watch").sort((a, b) => rank(a) - rank(b) || byName(a, b)), ...items.filter((d) => ["unused", "forgotten"].includes(d.kind)).sort(byName), ...items.filter((d) => d.kind === "tidy")];
    // And after all of them what is only a question, about a device that is new: the newest first, as the server has them.
    const few = [...sorted.slice(0, FEW), ...items.filter((d) => d.kind === "new").slice(0, FEW_NEW)].slice(0, FEW);
    sorted.push(...items.filter((d) => d.kind === "new"));
    const shown = this._allSuggestions ? sorted : few;
    // One button for the ones in view, never for ones nobody has seen.
    this._toWatch = shown.filter((d) => d.kind === "watch").map((d) => d.id);
    const n = this._toWatch.length;
    const buttons = [
      sorted.length > shown.length && `<button class="btn" data-do="all-suggestions">${t("Show all {n}", { n: sorted.length })}</button>`,
      n > 1 && `<button class="btn soft" data-do="watch-all">${n === 2 ? t("Watch both") : t("Watch all {n}", { n })}</button>`,
    ].filter(Boolean).join("");
    return this._section("suggestions", t("Suggestions"), shown, (d) => this._suggestionRow(d), buttons ? `<div class="foot">${buttons}</div>` : "", sorted.length);
  }

  /** Rooms and labels whose devices could have one rule together (tidy.py), as suggestions. */
  _tidy() {
    // An Off Duty from before this, until Home Assistant has restarted, does not have them.
    return (this._data.suggestions.tidy || []).map((advice) => ({ kind: "tidy", advice }));
  }

  /** The integrations most of whose devices went away together (scanner.py), one line each. */
  _wholes() {
    // An Off Duty from before this, until Home Assistant has restarted, does not have them.
    return (this._data.suggestions.causes || []).map((d) => ({ ...d, kind: "cause" }));
  }

  /** "TP-Link Router: 150 devices are unavailable". */
  _wholeTitle({ devices, integration }) {
    return tn(devices, "", "{name}: {n} devices are unavailable", { name: integration });
  }

  _wholeRow(d) {
    const act = `data-do="cause" data-id="${esc(d.id)}"`;
    return `<div class="row"><button class="open" ${act}>
      <span class="ico"><ha-icon aria-hidden="true" icon="mdi:lan-disconnect"></ha-icon></span>
      <span><b>${esc(this._wholeTitle(d))}</b><small>${esc(t("Since {when}, all at once · is the integration still working?", { when: this._when(d.since) }))}</small></span></button>
      <button class="btn" ${act} aria-label="${t("Review")}: ${esc(this._wholeTitle(d))}">${t("Review")}</button></div>`;
  }

  /** An integration that is gone as a whole: look at it, or say that it is off on purpose. */
  _askWhole(id) {
    const line = this._wholes().find((d) => d.id === id);
    if (!line) return;
    const link = `/config/integrations/integration/${encodeURIComponent(line.domain)}`;
    this._open(`<h2 id="title" tabindex="-1">${esc(this._wholeTitle(line))}<small class="whose">${esc(t("since {when}", { when: this._when(line.since) }))}</small></h2>
      <div class="body"><p>${t("They all went away at the same moment, so there is probably one cause: the integration, or the device it connects through.")}</p>
        ${line.domain ? `<p><a class="goes" href="${esc(link)}">${t("Open the integration in Home Assistant")}</a></p>` : ""}
        ${line.rule ? `<p>${esc(t("Is {name} off on purpose? Then choose a rule for it.", { name: this._name(line.id, line.name) }))}</p>` : ""}</div>
      <div class="acts"><button class="btn" type="button" data-do="cause-ignore" data-id="${esc(id)}">${t("Ignore until it is back")}</button><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Close")}</button>
        ${line.rule ? `<button class="btn fill" type="button" data-do="edit" data-id="${esc(id)}">${t("Choose a rule")}</button>` : ""}</div>`);
  }

  /** The devices that are new in Home Assistant (new_devices.py): one, or a line for several. */
  _newOnes() {
    return (this._data.suggestions.new || []).map((d) => ({ ...d, kind: "new" }));
  }

  /** The integrations that fill the log while their device is away (noisy.py). */
  _loud() {
    // An Off Duty from before this, until Home Assistant has restarted, does not have them.
    return (this._data.suggestions.noisy || []).map((d) => ({ ...d, kind: "noisy" }));
  }

  /** "12 new devices of UniFi". */
  _newTitle({ devices, integration }) {
    const n = devices.length;
    return integration ? tn(n, "", "{n} new devices of {name}", { name: integration }) : tn(n, "", "{n} new devices");
  }

  _newRow(d) {
    if (!d.devices) return this._row(d, this._evidence(d)[0], `<span class="side">${this._button("edit", d, t("Yes"))}${this._button("ignore", d, t("No"))}</span>`);
    // The first one stands for the line: it is there as long as the line is.
    const act = `data-do="new" data-id="${esc(d.devices[0])}"`;
    return `<div class="row"><button class="open" ${act}>
      <span class="ico"><ha-icon aria-hidden="true" icon="mdi:devices"></ha-icon></span>
      <span><b>${esc(this._newTitle(d))}</b><small>${d.signal ? t("must they always be on?") : t("Which are off on purpose, and which must stay on?")}</small></span></button>
      <button class="btn" ${act} aria-label="${t("Review")}: ${esc(this._newTitle(d))}">${t("Review")}</button></div>`;
  }

  /** Several new devices, to tick the ones that get a rule. */
  _askNew(id) {
    const line = this._newOnes().find((d) => d.devices?.includes(id));
    if (!line) return;
    this._newLine = line.devices;
    // All of a kind that should always be on: that is the first choice, and all of them are ticked.
    const must = Boolean(line.signal);
    this._newTicked = new Set(must ? line.devices : []);
    this._open(`<div class="top"><button class="menu" type="button" data-do="close" aria-label="${t("Close")}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button><h2 id="title" tabindex="-1">${esc(this._newTitle(line))}</h2></div>
      <div class="body"><p>${t("Tick the ones that can have the same rule. The others stay in this list.")}</p>
        ${line.devices.length > 12 ? `<input class="field search" type="search" placeholder="${t("Search by name, room or model…")}" aria-label="${t("Search devices")}" autocomplete="off" autocorrect="off" spellcheck="false">` : ""}
        <div class="holiday others"></div></div>
      <div class="acts"><button class="btn" type="button" data-do="new-none">${t("None of them")}</button><span class="gap"></span>${
        must
          ? `<button class="btn soft" type="button" data-do="new-rule">${t("Choose a rule")}</button>
        <button class="btn fill" type="button" data-do="new-watch">${t("Must stay on")}</button>`
          : `<button class="btn soft" type="button" data-do="new-watch">${t("Must stay on")}</button>
        <button class="btn fill" type="button" data-do="new-rule">${t("Choose a rule")}</button>`
      }</div>`);
    const search = this._dialog.querySelector(".search");
    search?.addEventListener("input", () => this._listNew(search.value));
    this._dialog.querySelector(".others").addEventListener("change", ({ target }) => this._newTicked[target.checked ? "add" : "delete"](target.value));
    this._listNew("");
  }

  _listNew(query) {
    const there = this._allDevices().filter((d) => this._newLine.includes(d.id));
    // The ticked ones stay in view while somebody searches.
    const { shown, more } = this._matching(there.filter((d) => !this._newTicked.has(d.id)), query);
    this._dialog.querySelector(".others").innerHTML =
      [...there.filter((d) => this._newTicked.has(d.id)), ...shown]
        .map((d) => `<label><input type="checkbox" name="new" value="${esc(d.id)}" ${this._newTicked.has(d.id) ? "checked" : ""}><span><b>${esc(d.name)}</b><small>${esc([d.room, d.sub].filter(Boolean).join(" · "))}</small></span></label>`)
        .join("") +
      more +
      (shown.length ? "" : `<p>${t("No device matches.")}</p>`);
  }

  _newChosen() {
    if (!this._newTicked.size) throw mistake(t("Choose at least one device."), this._dialog.querySelector("[name=new]"));
    return [...this._newTicked];
  }

  /** The place an advice is about has this rule already: its devices only have to give up theirs. */
  _hasGroup({ kind, id }) {
    return this._data.groups.some((g) => g.kind === kind && g.id === id);
  }

  /** "6 devices in Studio have the same rule": about a room or a label, so there is no device to open. */
  _tidyRow({ advice }) {
    const { kind, id, name, devices, rule } = advice;
    const n = devices.length;
    const title = kind === "label" ? tn(n, "", "{n} devices with the label {name} have the same rule", { name }) : tn(n, "", "{n} devices in {name} have the same rule", { name });
    const same = this._hasGroup(advice)
      ? kind === "label" ? t("the label already has that rule too") : t("the room already has that rule too")
      : kind === "label" ? t("one rule for the label does the same") : t("one rule for the room does the same");
    const act = `data-do="tidy" data-id="${esc(`${kind}:${id}`)}"`;
    return `<div class="row"><button class="open" ${act}>
      <span class="ico"><ha-icon aria-hidden="true" icon="${kind === "label" ? "mdi:label-outline" : "mdi:sofa-outline"}"></ha-icon></span>
      <span><b>${esc(title)}</b><small>${esc(`${this._rule(rule)} · ${same}`)}</small></span></button>
      <button class="btn" ${act} aria-label="${t("Review")}: ${esc(this._groupTitle(advice))}">${t("Review")}</button></div>`;
  }

  /** What one rule for a room or label would change, and all that it leaves as it is. */
  _askTidy(key) {
    const advice = this._tidy().map((d) => d.advice).find((a) => `${a.kind}:${a.id}` === key);
    if (!advice) return;
    // What was shown is what is sent: when it is something else by then, nothing is saved.
    this._advice = advice;
    const { kind, rule, devices, others, stay_on: stayOn } = advice;
    const label = kind === "label";
    const more = (list) => (list.length > 12 ? [t("{count} more", { count: list.length - 12 })] : []);
    const names = [...devices.slice(0, 12).map((one) => this._watchedName(one)), ...more(devices)].join(", ");
    const settings = this._settingsSaid(rule);
    const differs = (id) => {
      const changes = this._ruleChanges(rule, this._ruleNow("device", id));
      // Another sentence says enough. With the same one it is a setting that is different.
      const sentence = changes.find((change) => change.what === "rule");
      return sentence ? sentence.after : changes.map((c) => (c.what === "template" ? t("Another template") : [c.label, c.after].filter(Boolean).join(": "))).join(" · ");
    };
    const kept = [...others.slice(0, 12).map((one) => `<div class="change"><b>${esc(this._watchedName(one))}</b><small dir="auto">${esc(differs(one))}</small></div>`), ...more(others).map((text) => `<div class="change">${text}</div>`)].join("");
    const gets = label ? t("These devices lose their own rule and get it from the label: {names}", { names }) : t("These devices lose their own rule and get it from the room: {names}", { names });
    const joins = label ? t("A device that gets this label later joins on its own.") : t("A device that is moved to this room later joins on its own.");
    const leaves = label ? t("A device that loses this label later loses this rule too, and without another one it is not watched any more.") : t("A device that leaves this room later loses this rule too, and without another one it is not watched any more.");
    this._open(`<h2 id="title" tabindex="-1">${t("One rule for all of them?")}<small class="whose">${esc(this._groupTitle(advice))}</small></h2>
      <div class="body tidy"><div class="change"><b>${esc(this._rule(rule))}</b>${settings}</div>
        <p>${esc(gets)}</p>
        <p>${t("Nothing goes on or off duty because of this.")} ${joins} ${leaves}</p>
        ${kept ? `<h3>${t("These keep their own rule")}</h3>${kept}` : ""}
        ${stayOn ? `<p>${esc(tn(stayOn, "{n} device that must stay on keeps its rule.", "{n} devices that must stay on keep their rules."))}</p>` : ""}
        <p>${t("The earlier versions of their own rules are deleted as well.")} ${t("You can undo this for a few seconds.")}</p></div>
      <div class="acts"><button class="btn" type="button" data-do="tidy-ignore">${t("Ignore")}</button><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="tidy-accept">${t("Make it one rule")}</button></div>`);
  }

  async _acceptTidy() {
    const { kind, id, name, devices, rule } = this._advice;
    let done;
    try {
      done = await this._hass.callWS({ type: "off_duty/tidy/accept", [kind]: id, devices, rule });
    } catch (err) {
      throw this._refusal(err);
    }
    this._offerUndo(done.undo, kind === "label" ? t("The devices with the label {name} have one rule now", { name }) : t("The devices in {name} have one rule now", { name }));
  }

  _suggestionRow(d) {
    if (d.kind === "tidy") return this._tidyRow(d);
    if (d.kind === "cause") return this._wholeRow(d);
    if (d.kind === "new") return this._newRow(d);
    const [text, more] = this._evidence(d);
    if (d.kind === "watch") return this._row(d, text, this._button("watch", d, t("Watch it")));
    if (d.kind === "twin") return this._row(d, text, this._button("twin", d, t("Cover it too")));
    if (d.kind === "forgotten") return this._row(d, text, this._button("still", d, t("Decide")));
    if (d.kind === "noisy") return this._row(d, `${text} · ${d.watched ? t("change its rule?") : t("is it ever off on purpose?")}`, this._button("edit", d, t("Review")));
    if (d.kind === "check") return this._row(d, `${text} · ${t("an alert when it stops?")}`, this._button("check", d, t("Review")));
    if (d.kind === "better") return this._row(d, `${text} · ${t("change its rule?")}`, this._button("better", d, t("Review")));
    // What Off Duty saw itself says so in the row: nobody has to wait for the history.
    // The bars are behind an arrow: the list stays short enough to read.
    const why = this._why(d);
    const open = this._whyShown.has(d.id);
    const toggle = why ? `<button class="menu fold" type="button" data-do="why" data-id="${esc(d.id)}" aria-expanded="${open}" aria-controls="why-${esc(d.id)}" aria-label="${t("Timeline")}: ${esc(this._name(d.id, d.name))}" title="${t("Timeline")}"><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></button>` : "";
    const ask = { failing: lower(more), season: d.watched ? t("change its rule?") : t("a rule with dates?") }[d.kind];
    const row = this._row(d, ask ? `${text} · ${ask}` : text, toggle + this._button(d.kind === "season" && d.watched ? "season" : "edit", d, t("Review")));
    return why ? `<div class="entry">${row}<div id="why-${esc(d.id)}" ${open ? "" : "hidden"}>${open ? why : ""}</div></div>` : row;
  }

  /**
   * Show why: the outages of a suggested device as a bar over the days, with the plug's bar above it, and how sure
   * the match is. Nothing for a suggestion without periods (a label, a device to watch, one from before this chart).
   */
  _why(d) {
    // What Off Duty saw itself has only its own periods, as moments and not in seconds. One period says no more than the row does.
    const seconds = (moment) => (moment ? Date.parse(moment) / 1000 : null);
    const seen = d?.kind === "failing" && d.periods?.length > 1 ? d.periods.map(([from, to]) => [seconds(from), seconds(to)]) : null;
    const chart = d?.chart || (seen ? { start: seen[0][0], end: Date.now() / 1000, down: seen } : null);
    const { start, end, against } = chart || {};
    // Only periods that are periods: a bar is never drawn from something else.
    const real = (spans) => (Array.isArray(spans) ? spans.filter((span) => Array.isArray(span) && Number.isFinite(span[0]) && (span[1] === null || Number.isFinite(span[1]))) : []);
    const down = real(chart?.down);
    if (!down.length || !(end > start)) return "";
    const entity = d.entity ? this._entityName(d.entity) : "";
    const lanes = [];
    if (Array.isArray(against)) {
      const label = { plug: () => t("{entity} off", { entity }), power: () => t("{entity} under {watts} W", { entity, watts: d.watts }), times: () => t("{start} to {end}", { start: this._clock(d.start), end: this._clock(d.end) }), sun: () => t("The sun is down"),
        state: () => t("{entity} is {state}", { entity, state: d.state }), follows: () => `${this._watchedName(d.device)}: ${t("Off duty")}` }[d.kind];
      if (label) lanes.push([label(), real(against), "to"]);
    }
    lanes.push([d.kind === "failing" ? t("Could not connect") : d.kind === "season" ? (d.watched ? t("Off duty") : t("No values")) : t("{name} offline", { name: this._name(d.id, d.name) }), down, ""]);
    const at = (moment) => Math.round((Math.min(Math.max(moment ?? end, start), end) - start) / (end - start) * 10000) / 100;
    const days = (d.kind === "season" ? this._months(start, end) : this._midnights(start, end)).map((moment) => `<u style="inset-inline-start:${at(moment)}%"></u>`).join("");
    const bars = (spans) => spans.map(([from, to]) => `<i style="inset-inline-start:${at(from)}%;width:${Math.max(0, at(to) - at(from))}%"></i>`).join("");
    const [first, last] = [start, end].map((moment) => this._dayAt(moment * 1000, false));
    const said = [t("{start} to {end}", { start: first, end: last }), ...lanes.map(([label, spans]) => t("{date}: {what}", { date: label, what: tn(spans.length, "{n} period", "{n} periods") }))].join(". ");
    const [word, sentence] = this._sure(d);
    return `<div class="why"><div class="lanes" role="img" aria-label="${esc(said)}"><span class="ax"><span>${esc(first)}</span><span>${esc(last)}</span></span>
      ${lanes.map(([label, spans, kind]) => `<span>${esc(label)}</span><div class="lane ${kind}">${days}${bars(spans)}</div>`).join("")}</div>
      ${sentence ? `<p class="sure">${word ? `<span class="chip ${word === SURE[0] ? "very" : ""}">${t(word)}</span>` : ""}${esc(sentence)}</p>` : ""}</div>`;
  }

  /** The first of each month between two moments, in seconds: the lines of a chart of more than a year. */
  _months(start, end) {
    const first = new Date(start * 1000);
    const found = [];
    for (let at = 1; found.length < 31; at++) {
      const moment = Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + at, 1) / 1000;
      if (!(moment < end)) break;
      found.push(moment);
    }
    return found;
  }

  /** Each midnight where Home Assistant is between two moments, in seconds: the lines between the days of a chart. */
  _midnights(start, end) {
    const clock = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: this._hass.config?.time_zone });
    const into = (moment) => clock.format(moment * 1000).split(":").reduce((sum, part) => sum * 60 + Number(part), 0);
    const found = [];
    // Never more lines than a chart has days, whatever the numbers are.
    for (let moment = start + 86400 - into(start); moment < end && found.length < 31; moment += 86400) {
      // A day with a clock change is an hour longer or shorter.
      const off = into(moment);
      moment -= off > 43200 ? off - 86400 : off;
      found.push(moment);
    }
    return found;
  }

  /**
   * How sure a suggestion is, as a word and the numbers behind it. The numbers are the matcher's own (suggestions.py):
   * the share of the plug's switch-offs (or of the outages, or of the days) that fit, and the share of the device's
   * outages that the plug explains. The word goes by the lower of the two: very sure without a single miss in 5 or
   * more times, sure from 90%, and fairly sure for the rest, which the matcher only lets through from 75% and 50%.
   */
  _sure(d) {
    if (!["plug", "power", "times", "sun", "state", "follows"].includes(d.kind) || !(d.matched > 0) || !(d.total >= d.matched)) return ["", ""];
    const others = d.others || 0;
    const share = Math.min(d.matched / d.total, d.matched / (d.matched + others));
    const word = share === 1 && d.matched >= 5 ? SURE[0] : share >= 0.9 ? SURE[1] : SURE[2];
    const without = others ? tn(others, "{n} outage without it", "{n} outages without it") : t("no outage without it");
    if (d.kind === "power") {
      return [word, d.matched === d.total ? tn(d.total, "", "Under {watts} W in all {n} outages", { watts: d.watts }) : t("Under {watts} W in {matched} of {total} outages", d)];
    }
    if (d.kind === "times" || d.kind === "sun") {
      const which = d.kind === "sun" ? N("{matched} of {total} nights") : { mon: N("{matched} of {total} weekdays"), sat: N("{matched} of {total} weekend days") }[d.weekdays?.[0]] || N("{matched} of {total} days");
      return [word, [t(which, d), others ? tn(others, "{n} long outage at other hours", "{n} long outages at other hours") : t("no long outage at other hours")].join(" · ")];
    }
    if (d.kind === "state" || d.kind === "follows") return [word, [t("{matched} of {total} times", d), without].join(" · ")];
    if (!(d.low > 0) || !(d.seconds > 0)) return [word, ""];
    const delay = d.low < d.seconds ? { low: d.low, high: d.seconds } : null;
    if (share === 1) {
      return [word, delay ? t("Every outage starts {low} to {high} s after the plug, and none without it", delay) : t("Every outage starts {seconds} s after the plug, and none without it", d)];
    }
    const times = t("{matched} of {total} times", d);
    return [word, [delay ? t("{times}, {low} to {high} s after the plug", { times, ...delay }) : t("{times}, {seconds} s after the plug", { times, seconds: d.seconds }), without].join(" · ")];
  }

  /** What to say about a rule that was not used for a long time, with the reason in brackets when Off Duty knows it. */
  _unusedSaid(d) {
    const n = d.days;
    const text = d.used
      ? tn(n, "Its rule was last used {n} day ago", "Its rule was last used {n} days ago")
      : d.known
        ? tn(n, "Its rule has not been used in the {n} day it has had it", "Its rule has not been used in the {n} days it has had it")
        : tn(n, "Its rule has not been used in the last {n} day", "Its rule has not been used in the last {n} days");
    return d.plug ? t("{text} ({why})", { text, why: t("{entity} is never off", { entity: this._entityName(d.plug) }) }) : text;
  }

  /** Why a device is suggested, and what that is based on. */
  _evidence(d) {
    if (d.kind === "unused") return [this._unusedSaid(d), ""];
    if (d.kind === "better") {
      const days = this._weekdays(d.days);
      const what = tn(d.of, "", "Woken by hand around {time}, {hits} of the last {n} times", { time: this._clock(d.about), hits: d.hits });
      return [days ? t("{date}: {what}", { date: days, what: lower(what) }) : what, ""];
    }
    if (d.kind === "season") {
      const [[first, last], [start, end]] = [d.last, d.now].map((days) => days.map((day) => day && this._aboutDay(day)));
      if (end) return [t("Off duty until about {last}, and from about {start} to {end} a year later", { last, start, end }), ""];
      return d.watched
        ? [t("Off duty from about {start} to {end}, and again since about {since}", { start: first, end: last, since: start }), ""]
        : [t("No values from about {start} to {end}, and none again since about {since}", { start: first, end: last, since: start }), t("These are the days on which Home Assistant got no value from its sensors. A fault looks the same, so check the dates")];
    }
    if (d.kind === "noisy") {
      const said = { lines: this._number(d.lines, 0), gone: this._number(d.gone, 0) };
      return [d.watched
        ? tn(d.days, "", "About {gone} of the {lines} warnings and errors its integration wrote in {n} days came while it was off duty or unavailable", said)
        : tn(d.days, "", "About {gone} of the {lines} warnings and errors its integration wrote in {n} days came while it was unavailable", said), ""];
    }
    if (d.kind === "check") {
      return [d.rest
        ? tn(d.days, "", "Never drew less than {watts} W for longer than {time} in the last {n} days", { watts: d.watts, time: this._downFor(d.rest) })
        : tn(d.days, "", "Never drew less than {watts} W in the last {n} days", { watts: d.watts }), ""];
    }
    if (d.kind === "twin") {
      const first = this._data.devices.find((one) => one.id === d.device);
      const names = { integration: d.integration, other: first?.integration || "" };
      // The same name twice says nothing. Another one says which device is meant.
      const called = first && first.name !== d.name ? t("There it is called {name}", { name: this._name(first.id, first.name) }) : "";
      return [[t("{integration} has this device too. Its rule is only for the one from {other}", names), called].filter(Boolean).join(" · "), ""];
    }
    if (d.kind === "new") return [[t("New in Home Assistant"), ...(d.devices ? [] : [t(WATCH[d.signal] || ""), d.signal ? t("must it always be on?") : t("is it ever off on purpose?")])].filter(Boolean).join(" · "), ""];
    if (d.kind === "forgotten") return [`${tn(d.days, "", "Off duty for {n} days without a break")} · ${t("do you still have it?")}`, ""];
    if (d.kind === "boot") return [t("Needs longer to start: about {n} s, its boot delay is {seconds} s", { n: d.about, seconds: d.delay }), ""];
    if (d.kind === "failing") {
      // "Found today" for a day after the first time: by then it is no longer news.
      const found = Date.now() - new Date(d.found) < 864e5 ? t("Found today, no history needed") : t("No history needed");
      if (!d.about) return [t("Its integration cannot connect since {when}", { when: this._when(d.since) }), found];
      const hour = Number(d.about.split(":")[0]);
      const time = this._clock(d.about);
      return [
        hour >= 18 || hour < 6
          ? tn(d.nights, "", "Its integration cannot connect, {n} nights in a row from about {time}", { time })
          : tn(d.nights, "", "Its integration cannot connect, {n} days in a row from about {time}", { time }),
        found,
      ];
    }
    const n = d.days;
    // "30 days" would be a guess: the recorder keeps 10 unless somebody changed that.
    if (d.kind === "watch") return [[tn(n, "Never offline in the day on record", "Never offline in the {n} days on record"), t(WATCH[d.signal] || "")].filter(Boolean).join(" · "), ""];
    const retrying = d.retrying ? t("Its integration keeps retrying") : "";
    if (d.kind === "plug" || d.kind === "power") {
      const entity = this._entityName(d.entity);
      const times = d.matched === d.total ? tn(d.total, "All {n} times", "All {n} times") : t("{matched} of {total} times", d);
      return d.kind === "plug"
        ? [t("Goes offline when {entity} turns off", { entity }), tn(n, "{times} in the last day, within {seconds} s", "{times} in the last {n} days, within {seconds} s", { times, seconds: d.seconds })]
        : [t("Goes offline when {entity} is under {watts} W", { entity, watts: d.watts }), tn(n, "{times} in the last day", "{times} in the last {n} days", { times })];
    }
    if (d.kind === "times") {
      const which = { mon: N("{matched} of {total} weekdays"), sat: N("{matched} of {total} weekend days") }[d.weekdays?.[0]] || N("{matched} of {total} days");
      return [
        t("Usually offline between {start} and {end}", { start: this._clock(d.start), end: this._clock(d.end) }),
        tn(n, "{times}, going by the last day", "{times}, going by the last {n} days", { times: t(which, d) }),
      ];
    }
    if (d.kind === "state" || d.kind === "follows") {
      const times = d.matched === d.total ? tn(d.total, "All {n} times", "All {n} times") : t("{matched} of {total} times", d);
      return [
        d.kind === "state" ? t("Offline whenever {entity} is {state}", { entity: this._entityName(d.entity), state: d.state }) : t("Offline whenever {device} is off duty", { device: this._watchedName(d.device) }),
        tn(n, "{times} in the last day", "{times} in the last {n} days", { times }),
      ];
    }
    if (d.kind === "sun") return [t("Usually offline while the sun is down"), tn(n, "{times}, going by the last day", "{times}, going by the last {n} days", { times: t("{matched} of {total} nights", d) })];
    if (d.kind === "network") return [tn(d.times, "", "Went offline {n} times, for 10 minutes or more"), t("No plug or time of day explains it")];
    if (d.kind === "offline") {
      return [
        d.percent >= 100
          ? tn(n, "Unavailable for all of the last day", "Unavailable for all of the last {n} days")
          : tn(n, "Unavailable for {percent}% of the last day", "Unavailable for {percent}% of the last {n} days", { percent: d.percent }),
        retrying,
      ];
    }
    return [t("Has the Off Duty label"), retrying];
  }

  /** The last times the integration of a suggested device could not connect, newest first. */
  _failingSeen(d) {
    if (d?.kind !== "failing") return "";
    const lines = d.periods.slice(-5).reverse().map(([start, end]) => {
      if (!end) return t("{start} until now", { start: this._dayAt(start) });
      const sameDay = this._dayAt(start, false) === this._dayAt(end, false);
      return t("{start} to {end}", { start: this._dayAt(start), end: sameDay ? this._clockAt(new Date(end)) : this._dayAt(end) });
    });
    return `<p class="seen"><small>${t("Home Assistant kept retrying it:")}${lines.map((line) => `<br>${esc(line)}`).join("")}</small></p>`;
  }

  _section(id, title, devices, row, more = "", count = devices.length, mark = MARKS[id] || "") {
    if (!devices.length) return "";
    return this._card(id, `<h2>${mark}${title} <span class="count">${count}</span></h2>`, (id === "suggestions" ? "" : this._everyBox(title)) + devices.map(row).join("") + more);
  }

  /** A device that was woken for a while: "Woken by hand · off duty again in 24 min". */
  _woken(until, rest = "") {
    const left = this._seconds(until);
    const next = left < 120 ? t("off duty again in {n} s", { n: left }) : t("off duty again in {time}", { time: this._duration(Math.round(left / 60)) });
    return [t("Woken by hand"), next, rest].filter(Boolean).join(" · ");
  }

  _fold(id, title, devices, rows, open = true, mark = MARKS[id] || "") {
    if (!devices.length) return "";
    return this._card(id, `<h2>${mark}${title} <span class="count">${devices.length}</span></h2>`, this._everyBox(title) + rows, open);
  }

  /** A section of the overview. It opens and closes, and stays the way somebody left it. Its head is always there. */
  _card(id, head, body, open = true, kind = "") {
    // What was looked for is not hidden in a closed list. How somebody left the lists before stays as it was.
    const fold = this._finding() ? `find-${id}` : id;
    // The ids of the page are shared with the dialogs, where "on", "off" and "must" say too little.
    return `<details class="card" ${["off", "must", "on"].includes(id) ? "" : `id="${id}"`} data-fold="${fold}" ${this._folds[fold] ?? (open || fold !== id) ? "open" : ""}><summary><div class="head ${kind}">${head}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></div></summary>${body}</details>`;
  }

  /** What somebody wrote about a rule, on a line of its own: at most two lines of it, the editor has all of it. Readers do not get it, and a suggestion has no rule. */
  _noteLine(rule) {
    const note = rule?.note;
    return note ? `<small class="about">${t("Note: {note}", { note: `<bdi>${esc(note)}</bdi>` })}</small>` : "";
  }

  /** The off duty times that are planned once for a device: the ones to come, or with `all` also the one that goes on. */
  _plansOf(device, all = false) {
    return (device?.planned || []).filter((one) => new Date(one.until) > Date.now() && (all || new Date(one.start) > Date.now()));
  }

  /** "Planned off duty: Mon 28 Dec, 10:00 to 12:00 · 2 more", or nothing. */
  _planSaid(plans) {
    if (!plans.length) return "";
    const said = t("Planned off duty: {time}", { time: this._span({ start: plans[0].start, end: plans[0].until }) });
    return plans.length > 1 ? `${said} · ${t("{count} more", { count: plans.length - 1 })}` : said;
  }

  _planLine(device) {
    const said = this._planSaid(this._plansOf(device));
    return said ? `<small class="about">${esc(said)}</small>` : "";
  }

  /** "Update waiting: 8.1", as the entities of a device that is loaded say now. The versions are texts of its integration. */
  _updateLine(device) {
    const found = device.updates_now || [];
    return found.length ? `<small class="about">${esc(t("Update waiting: {versions}", { versions: `\u2068${found.map((one) => one.version).join(", ")}\u2069` }))}</small>` : "";
  }

  /** On the page of a device: each update that waits, with the way to Home Assistant's own dialog for it. */
  _updatesPart(d) {
    const rows = (d.updates_now || []).map(({ entity, version }) => {
      const name = this._entityName(entity);
      return `<div class="row"><div class="what"><span><b>${esc(name)}</b><small>${esc(t("Version {version}", { version: `\u2068${version}\u2069` }))}</small></span></div><button class="btn" type="button" data-do="more-info" data-id="${esc(entity)}" aria-label="${t("Open")}: ${esc(name)}">${t("Open")}</button></div>`;
    });
    return rows.length ? `<h3 tabindex="-1">${t("Updates")}</h3>${rows.join("")}` : "";
  }

  /** On the page of a device: the NFC tags that do something for it. Not for one that must stay on: a tag can do nothing there. */
  _tagsPart(d) {
    if (!d.tags || isMust(d)) return "";
    const rows = d.tags.map(({ tag, does, name, gone }) => {
      const said = gone ? t("This tag is not in Home Assistant any more.") : t(TAG_DOES[does]);
      const button = gone ? ["tag-unlink", t("Remove")] : ["tag", t("Change")];
      const called = name || t("Tag without a name");
      return `<div class="row ${gone ? "bad" : ""}"><div class="what"><span><b><bdi>${esc(called)}</bdi></b><small>${said}</small></span></div><button class="btn" type="button" data-do="${button[0]}" data-id="${esc(tag)}" aria-label="${button[1]}: ${esc(called)}">${button[1]}</button></div>`;
    });
    const add = d.tags.length < MAX_TAGS ? `<button class="btn soft" type="button" data-do="tag-new" data-id="${esc(d.id)}"><ha-icon aria-hidden="true" icon="mdi:nfc-variant"></ha-icon> ${t("Link a tag")}</button>` : "";
    const none = `<p>${t("Scan a tag at the device to wake it or to set it off duty.")}</p>`;
    return `<h3 tabindex="-1">${t("NFC tags")}</h3>${rows.join("") || none}${add}`;
  }

  /** The dialog of a tag: what a scan does, and for a new link which tag. The tags are Home Assistant's own, and so is the page that makes them. */
  async _askTag(device, link) {
    let tags = [];
    if (!link) {
      tags = (await this._hass.callWS({ type: "off_duty/tags" })).tags;
      // Closed, or another one opened, while that was loading.
      if (!this._pageShown() || this._page.id !== device.id) return;
    }
    const called = (tag) => tag.name || t("Tag without a name");
    const said = (tag) => {
      // Without a name, when it was scanned is the way to find it: scan it, and look for the newest.
      const user = tag.device && this._data.devices.find((d) => d.id === tag.device);
      const more = user ? t("used for {name}", { name: this._name(user.id, user.name) }) : tag.scanned ? t("scanned {when}", { when: this._when(tag.scanned) }) : t("never scanned");
      return `<option value="${esc(tag.tag)}" ${user ? "disabled" : ""}>${esc(`${called(tag)} · ${more}`)}</option>`;
    };
    const free = tags.filter((tag) => !tag.device);
    const newest = (a, b) => Boolean(a.device) - Boolean(b.device) || (b.scanned || "").localeCompare(a.scanned || "") || called(a).localeCompare(called(b));
    const own = `<a class="goes" href="/config/tags">${t("Open the tags of Home Assistant")}</a>`;
    const does = link?.does || "switch";
    const opt = (value, label) => `<div class="opt"><input type="radio" name="tag_does" id="t-${value}" value="${value}" ${value === does ? "checked" : ""}>
      <label for="t-${value}">${label}</label></div>`;
    const choose = link || free.length;
    const which = link
      ? ""
      : free.length
        ? `<div class="wakes todo"><label for="tag-which"><b>${t("Tag")}</b></label><select class="field" id="tag-which" name="tag_which">${tags.sort(newest).map(said).join("")}</select></div><p><small class="about">${t("A tag that is not in the list yet appears when it is scanned.")} ${own}</small></p>`
        : `<p>${tags.length ? t("Every tag of Home Assistant is used already.") : t("Home Assistant does not know any tag yet.")} ${t("Add a tag there, then come back.")}</p><p>${own}</p>`;
    this._open(`<h2 id="title" tabindex="-1">${link ? esc(called(link)) : t("Link a tag to {name}", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body">${which}${choose ? `<fieldset aria-label="${t("What a scan does")}">
        ${Object.entries(TAG_DOES).map(([value, label]) => opt(value, t(label))).join("")}</fieldset>` : ""}</div>
      <div class="acts">${link ? `<button class="btn danger" type="button" data-do="tag-unlink" data-id="${esc(link.tag)}">${t("Remove")}</button>` : ""}<span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        ${choose ? `<button class="btn fill" type="button" data-do="tag-save" data-id="${esc(device.id)}" data-tag="${esc(link?.tag || "")}">${t("Save")}</button>` : ""}</div>`);
  }

  /**
   * The dialog for a device that was replaced by a new one, or paired anew: which one takes its place. After that choice
   * Off Duty says which entities its rules use, each with those of the new device to choose from.
   */
  _askReplace(device) {
    const name = esc(this._name(device.id, device.name));
    const taken = new Set(this._data.devices.filter((d) => !d.from).map((d) => d.id));
    const every = this._allDevices();
    const model = every.find((d) => d.id === device.id)?.sub;
    const free = every.filter((d) => d.id !== device.id && !taken.has(d.id));
    // Those of the same model first. Only one with the very same name is chosen from the start: there is no undo.
    const likely = (d) => Boolean(model) && d.sub === model;
    free.sort((a, b) => likely(b) - likely(a));
    const same = free.filter((d) => d.name.trim().toLowerCase() === device.name.trim().toLowerCase());
    const option = (d) => `<option value="${esc(d.id)}" ${same.length === 1 && same[0] === d ? "selected" : ""}>${esc([this._name(d.id, d.name), d.room, d.sub].filter(Boolean).join(" · "))}</option>`;
    const moves = isMust(device) ? t("Its rule, uptime, outages, notes and log go to the new device.") : t("Its rule and log go to the new device.");
    this._open(`<h2 id="title" tabindex="-1">${t("Replace {name}", { name })}</h2>
      <div class="body"><p>${moves} ${t("The entities Off Duty made for it keep their ids, so dashboards and automations go on.")}</p>
        ${free.length ? `<div class="wakes todo"><label for="replace-by"><b>${t("New device")}</b></label><select class="field" id="replace-by" name="replace_by"><option value="">${t("Choose…")}</option>${free.map(option).join("")}</select></div>
        <div id="replace-with" aria-live="polite"></div>
        <p><small class="about">${t("This cannot be undone. Off Duty does not remove the old device from Home Assistant.")}</small></p>` : `<p>${t("Every device has a rule already. Add the new one to Home Assistant first.")}</p>`}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        ${free.length ? `<button class="btn fill" type="button" data-do="replace-now" data-id="${esc(device.id)}" disabled>${t("Replace")}</button>` : ""}</div>`);
    const by = this._dialog.querySelector("[name=replace_by]");
    by?.addEventListener("change", () => this._replaceBy(device.id, by.value));
    if (by?.value) this._replaceBy(device.id, by.value);
  }

  /** The entities of the old device that rules use, and what takes the place of each. */
  async _replaceBy(id, by) {
    const box = this._dialog.querySelector("#replace-with");
    const button = this._dialog.querySelector("[data-do=replace-now]");
    this._dialog.querySelector(".error")?.remove();
    button.disabled = true;
    box.innerHTML = "";
    if (!by) return;
    let lines;
    try {
      lines = (await this._hass.callWS({ type: "off_duty/replace/look", device_id: id, new: by })).entities;
    } catch (err) {
      if (box.isConnected) this._fail(placed(err));
      return;
    }
    // Closed, or another one chosen, while that was loading.
    if (!box.isConnected || this._dialog.querySelector("[name=replace_by]").value !== by) return;
    const field = ({ old, new: likely, choices }, index) => {
      const options = choices.map((one) => `<option value="${esc(one)}" ${one === likely ? "selected" : ""}>${esc(this._entityName(one))}</option>`).join("");
      const choose = choices.length
        ? `<select class="field" id="replace-${index}" data-old="${esc(old)}">${likely ? "" : `<option value="">${t("Choose…")}</option>`}${options}</select>`
        : `<small class="bad">${t("The new device has nothing like this. Change the rules that use it first.")}</small>`;
      return `<div class="wakes todo"><label for="replace-${index}"><b>${t("In place of {entity}", { entity: `<bdi>${esc(this._entityName(old))}</bdi>` })}</b></label>${choose}</div>`;
    };
    box.innerHTML = lines.length ? `<p>${t("Rules or settings use these entities of the old device. Check what takes their place.")}</p>${lines.map(field).join("")}` : "";
    const ready = () => {
      button.disabled = lines.some((line) => !line.choices.length) || [...box.querySelectorAll("select")].some((one) => !one.value);
    };
    box.onchange = ready;
    ready();
  }

  /** The row of a device, or of a suggestion. A device can be pinned from it: see _pinMenu. */
  _row(device, text, button = "", kind = "", under = "") {
    const watched = device.off_duty !== undefined;
    // For the mouse only, and only while it is on the row. In Pinned the menu has a button of its own.
    const dots = watched && !this._inPinned && !this._picking ? `<span class="dots" data-do="pin-menu" data-id="${esc(device.id)}" title="${t("Pin")}"><ha-icon aria-hidden="true" icon="mdi:dots-vertical"></ha-icon></span>` : "";
    const menu = this._inPinned && !this._picking ? `<button class="menu" type="button" data-do="pin-menu" data-id="${esc(device.id)}"${this._within()} aria-haspopup="menu" aria-label="${t("Pinned")}: ${esc(this._name(device.id, device.name))}"><ha-icon aria-hidden="true" icon="mdi:dots-vertical"></ha-icon></button>` : "";
    const said = `<small ${device.setup_at && !device.off_duty ? `${device.waits_for?.length ? `data-names="${esc(this._namesOf(device.waits_for))}" data-back` : device.waits_answer ? "data-answer" : "data-until"}="${esc(device.setup_at)}"` : ""} ${kind === "waits" ? `data-wait="${esc(device.waiting_until)}" data-held="${esc(device.held_since || "")}" data-reason="${esc(this._reason(device.waiting_reason))}"` : ""} ${kind === "tries" ? `data-try="${esc(device.try_at || "")}" data-done="${esc(device.tries)}" data-of="${esc(device.tries_of)}"` : ""} ${kind === "woken" ? `data-wake="${esc(device.woken_until)}" data-rest="${esc(this._from(device))}"` : ""}>${esc(text)}</small>`;
    // On the page of the device its name is the title, and its note is with its rule.
    if (this._onPage) return `<div class="row ${kind}"><div class="what"><span><b>${this._onPage}</b>${said}${this._planLine(device)}${under}</span></div>${button}</div>`;
    return `<div class="row ${kind}" ${watched ? `data-row="${esc(device.id)}"` : ""}>${this._pickBox(device)}<button class="open" data-do="${watched ? "device" : device.kind === "better" ? "better" : device.kind === "check" ? "check" : device.kind === "season" && device.watched ? "season" : "edit"}" data-id="${esc(device.id)}"${this._within()}>
      <span class="ico"><ha-icon aria-hidden="true" icon="${this._icon(device.id)}"></ha-icon>${dots}</span>
      <span><b>${esc(this._name(device.id, device.name))}</b>${said}${device.from ? "" : this._noteLine(device.rule)}${this._planLine(device)}${watched ? this._updateLine(device) : ""}${under}</span></button>${menu ? `<span class="side pins">${button}${menu}</span>` : button}</div>`;
  }

  /** What tells the controls of the row in Pinned from the same ones in the section of the device. */
  _within() {
    return this._inPinned ? ' data-within="pinned"' : "";
  }

  _button(what, device, label, full = label, kind = "") {
    return `<button class="btn ${kind}" data-do="${what}" data-id="${esc(device.id)}"${this._within()} aria-label="${full}: ${esc(this._name(device.id, device.name))}">${label}</button>`;
  }

  _offRow(d) {
    const since = d.since ? t("since {when}", { when: this._when(d.since) }) : "";
    // After the reason and the time, so without its capital.
    const note = d.unloaded ? "" : d.note === MARKED_ONLY ? lower(t("Marked only, integration stays loaded")) : this._reason(d.note);
    // The automations of its rule that Off Duty switched off, and will switch on again.
    const autos = d.automations_off?.length ? tn(d.automations_off.length, "{n} automation switched off", "{n} automations switched off") : "";
    const place = d.rule.stored_at;
    const kept = place ? `<small class="about">${t("Kept in: {place}", { place: `<bdi>${esc(place)}</bdi>` })}</small>` : "";
    if (d.lent) return this._row(d, [this._lentSaid(d.lent), note, autos, this._from(d)].filter(Boolean).join(" · "), this._button("lent-back", d, t("It is back")), "", kept);
    // What waited for it at the last look. The versions are texts of its integration.
    const versions = `\u2068${(d.updates || []).join(", ")}\u2069`;
    const update = !d.updates?.length ? "" : lower(d.updates_at ? t("Update waiting, as of {date}: {versions}", { date: this._dayAt(d.updates_at, false), versions }) : t("Update waiting: {versions}", { versions }));
    return this._row(d, [this._reason(d.reason), since, note, update, autos, this._from(d), this._askSaid(d)].filter(Boolean).join(" · "), this._onlyLooks() ? this._askButton(d) : this._button("wake", d, t("Wake"), t("Wake now")), "", kept);
  }

  _wakingRow(d) {
    if (d.tries && !d.unloaded) return this._row(d, this._trying(d.tries, d.tries_of, d.try_at), d.try_at ? this._button("try-now", d, t("Now"), t("Try now")) : "", "tries");
    const text = !d.setup_at ? t("Back on duty") : d.waits_for?.length ? this._untilBack(this._namesOf(d.waits_for), d.setup_at) : d.waits_answer ? this._untilAnswer(d.setup_at) : this._countdown(d.setup_at);
    return this._row(d, text, this._button("wake-now", d, t("Now"), t("Set up now")));
  }

  /** The next changes, soonest first. Only what Off Duty is certain of: coming.py works it out. */
  _comingCard() {
    const names = new Map(this._data.devices.map((d) => [d.id, this._name(d.id, d.name)]));
    const lines = this._coming.map((line) => ({ ...line, devices: line.devices.filter((id) => names.has(id)) })).filter((line) => line.devices.length && COMING[line.kind]);
    if (!lines.length) return "";
    return this._card("coming", `<h2>${t("Coming up")} <span class="count">${lines.length}</span></h2>`, lines.map((line) => this._comingRow(line, names)).join(""), this._room() > 1);
  }

  _comingRow({ at, days, kind, until, devices }, names) {
    const [id] = devices;
    const one = devices.length === 1;
    const all = devices.map((device) => names.get(device)).sort((a, b) => a.localeCompare(b));
    const some = all.length > 3 ? [...all.slice(0, 2), t("{count} more", { count: all.length - 2 })] : all;
    const holiday = kind === "holiday";
    const who = holiday ? t(COMING.holiday) : new Intl.ListFormat(this._locale(), { type: "conjunction" }).format(some);
    const what = holiday ? tn(devices.length, "{n} device", "{n} devices") : t(COMING[kind], { time: until ? this._span({ start: at, end: until }) : "" });
    const icon = holiday ? "mdi:beach" : one ? this._icon(id) : "mdi:clock-outline";
    // A line about several devices leads nowhere: each has a row of its own.
    const tag = one && !holiday ? "button" : "div";
    return `<div class="row"><${tag} class="open ${tag === "div" ? "still" : ""}" ${tag === "button" ? `data-do="device" data-id="${esc(id)}" data-within="coming"` : ""}>
      <span class="ico"><ha-icon aria-hidden="true" icon="${icon}"></ha-icon></span><span><b>${esc(who)}</b><small>${esc(what)}</small></span></${tag}><span class="when">${esc(this._comingAt(at, days, kind === "loan"))}</span></div>`;
  }

  /** "23:00" today, "Tomorrow at 07:00", "Friday at 07:00". Without the time for what is about a whole day. */
  _comingAt(at, days, whole) {
    if (!whole) return days ? upper(this._momentSaid(at, days)) : this._clockAt(new Date(at));
    const timeZone = this._hass.config?.time_zone;
    return upper(days < 2 ? new Intl.RelativeTimeFormat(this._locale(), { numeric: "auto" }).format(days, "day") : new Intl.DateTimeFormat(this._locale(), { ...(days < 7 ? { weekday: "long" } : { day: "numeric", month: "short" }), timeZone }).format(new Date(at)));
  }

  /** How long a trial still runs: "4 days left", or the hours on its last day. */
  _trialLeft(until) {
    const left = new Date(until) - Date.now();
    const days = Math.round(left / 864e5);
    const hours = Math.max(1, Math.ceil(left / 36e5));
    return days >= 2 ? tn(days, "{n} day left", "{n} days left") : tn(hours, "{n} hour left", "{n} hours left");
  }

  /**
   * What a rule on trial would have done so far, in pieces:
   * "Would have been off duty 6 times, 41 h in all", "every time it was really off", "4 days left".
   * One time the device was not off is enough to say that the rule does not fit.
   */
  _trialSaid({ count, seconds, real, unfit, over, until, since }) {
    // To the minute for a short while, in whole hours from 10 hours on: "41 h in all".
    const minutes = Math.max(1, Math.round(seconds / 60));
    const time = this._duration(minutes < 600 ? minutes : Math.round(minutes / 60) * 60);
    const done = count ? tn(count, "Would have been off duty once, {time} in all", "Would have been off duty {n} times, {time} in all", { time }) : since ? "" : t("Its rule has not held yet");
    const seen = unfit
      ? `${tn(unfit, "once it was not off", "{n} times it was not off")} · ${t("this rule does not fit")}`
      : real && real === count
        ? tn(count, "it was really off then", "every time it was really off")
        : real
          ? tn(real, "once it was really off", "{n} times it was really off")
          : "";
    const said = [done, seen, since ? t("Would be off duty now") : ""].filter(Boolean).map((text, i) => (i ? lower(text) : text));
    return over ? [t("The trial is over"), ...said.map(lower)] : [...said, this._trialLeft(until)];
  }

  _trialRow(d) {
    const text = [...this._trialSaid(d.trial), this._from(d)].filter(Boolean).join(" · ");
    if (d.trial.over) return this._row(d, text, this._button("trial-ask", d, t("Decide"), t("Decide"), "soft"));
    if (d.trial.unfit) return this._row(d, text, this._button("edit", d, t("Change rule")));
    return this._row(d, text, this._button("trial-ask", d, t("Make it real"), t("Make it real"), "soft"));
  }

  _onRow(d) {
    // Off Duty is paused, and this one would be off duty: "Paused · would be off duty now · Its plug is off (TV plug)".
    if (d.paused_off) return this._row(d, [t("Paused"), lower(t("Would be off duty now")), this._reason(d.paused_reason), this._from(d)].filter(Boolean).join(" · "));
    if (d.waiting_until) {
      return this._row(d, this._waiting(this._reason(d.waiting_reason), d.held_since, d.waiting_until), this._button("wait-now", d, t("Now"), t("Off duty now")), "waits");
    }
    if (d.woken && d.woken_until) return this._row(d, this._woken(d.woken_until, this._from(d)), this._button("longer", d, t("Longer"), t("Keep awake longer")), "woken");
    const mode = !d.woken && this._modes().find((one) => one.id === d.mode && one.does === "on_duty");
    const text = d.woken ? t("Woken by hand, until its rule next changes") : mode ? t("The mode {name} is on", { name: mode.name }) : this._rule(d.rule);
    return this._row(d, [text, mode ? "" : this._from(d)].filter(Boolean).join(" · "), this._button("set", d, t("Set off"), t("Set off duty")));
  }

  /** What is wrong with the rule of a device. Of a rule from a label or a room: only what is about this device, the rest shows on that rule. */
  _ills(d) {
    return (d.health || []).filter((p) => !(d.from && p.shared));
  }

  /** "Its rule uses Garden plug, unavailable for 9 days · the rule keeps its last answer". By its name while it has one, else by its id. */
  _ailment(p) {
    const entity = p.entity ? this._entityName(p.entity) : "";
    if (p.key === "entity_gone") return t("Its rule uses {entity}, which does not exist any more", { entity });
    if (p.key === "entity_disabled") return t("Its rule uses {entity}, which is disabled in Home Assistant", { entity });
    if (p.key !== "entity_unavailable") return t(BROKEN[p.key] || p.key);
    // To the hour under two days, then in days.
    const minutes = Math.max(60, Math.round((Date.now() - new Date(p.since)) / 60000));
    const time = minutes >= 2880 ? tn(Math.round(minutes / 1440), "{n} day", "{n} days") : this._duration(Math.round(minutes / 60) * 60);
    return [t("Its rule uses {entity}, unavailable for {time}", { entity, time }), lower(t("The rule keeps its last answer"))].join(" · ");
  }

  /** The two reminders in the editor, each with its own days, and what to do for the second. */
  _remindFields(rule, known) {
    const days = (key, title, help, count) => `<div class="set" data-mode="off"><div><label for="${key}"><b>${title}</b></label><small>${help}</small>
            ${rule[key] && count ? `<small>${t("Counted so far: {time}", { time: tn(count.days, "{n} day", "{n} days") })}</small>` : ""}</div>
            <span class="unit">${t("every {field} days", { field: `<input class="field" id="${key}" name="${key}" type="number" inputmode="numeric" min="${MIN_CHARGE_DAYS}" max="${MAX_CHARGE_DAYS}" step="1" value="${esc(rule[key] ?? "")}">` })}</span></div>`;
    return `${days("charge_reminder", t("Remind me to charge its battery"), t("Counts the days it is off duty, and starts again once it was on duty for a day in all. Off Duty does not know how full the battery is."), known?.charge)}
          ${days("exercise_reminder", t("Remind me to run it"), t("For a device that suffers from standing still, such as an inkjet printer or a pump. Counts its own days in the same way. Off Duty never turns it on for this."), known?.exercise)}
          <div class="wakes todo" data-mode="off" data-todo><label for="exercise-text"><b>${t("What to do")}</b></label>
            <input class="field" id="exercise-text" name="exercise_text" maxlength="${MAX_EXERCISE_TEXT}" dir="auto" autocomplete="off" aria-describedby="exercise-says" value="${esc(rule.exercise_text || "")}">
            <small id="exercise-says">${t("For example: print a page so the ink does not dry. Shown with the reminder in the overview, and only to administrators. It is not in the notification.")}</small></div>`;
  }

  /** The minute at night for its login and for its updates. Which of the two is there goes by the rule: see _refresh. */
  _visitFields(rule, info) {
    const about = info.visits;
    if (!about || info.never_unloaded) return "";
    this._visits = { cloud: about.cloud, login: !!rule.keep_login, updates: about.updates || !!rule.update_check };
    const why = [about.not_yet.length ? t("It waits for {names}: every device of the integration needs one of these two settings.", { names: new Intl.ListFormat(this._locale(), { type: "conjunction" }).format(about.not_yet) }) : "", about.read ? t("Another rule or a setting uses one of its entities, so its integration is left alone.") : ""].filter(Boolean).join(" ");
    return `<div class="set" data-mode="off" data-unloads data-visit="login"><div><label for="keep-login"><b>${t("Keep its login alive")}</b></label><small>${t("At night its integration runs for a minute, so that the login does not expire. The device stays off duty.")}</small></div>
            <span class="unit">${t("every {field} days", { field: `<input class="field" id="keep-login" name="keep_login" type="number" inputmode="numeric" min="${MIN_KEEP_LOGIN}" max="${MAX_KEEP_LOGIN}" step="1" value="${esc(rule.keep_login ?? "")}">` })}</span></div>
          <label class="set" data-mode="off" data-unloads data-visit="updates"><div><b>${t("Look for updates")}</b><small>${t("Once a month, at night, its integration runs for a minute. What it finds is shown on its row. Nothing is installed.")}</small></div>
            <input type="checkbox" name="update_check" role="switch" ${rule.update_check ? "checked" : ""}></label>
          ${why ? `<p data-mode="off" data-unloads data-visit="why">${esc(why)}</p>` : ""}`;
  }

  /** Which of the two can work with the rule as it is in the editor. One that is chosen already stays, except the updates of a device without power: that is not kept. */
  _visitsShown(now) {
    if (!this._visits || !this._dialog.querySelector("[data-visit]")) return { login: false, updates: false };
    const mine = now.slice(0, now.length - this._unless.length);
    const powered = !this._dialog.querySelector("[name=wake_switch]")?.value && !this._dialog.querySelector("[name=wake_lan]")?.checked && !mine.some((c) => NO_POWER.includes(c.rule) && !c.negate);
    return { login: powered || this._visits.cloud || this._visits.login, updates: powered && this._visits.updates };
  }

  /** A device whose rule cannot work: why, and a button that opens the rule. Red when it is off duty by that very part of its rule. */
  _sickRow(d) {
    const ills = this._ills(d);
    return this._row(d, ills.map((p) => this._ailment(p)).join(" · "), this._button("edit", d, t("Fix rule")), ills.some((p) => p.stuck) ? "bad" : "");
  }

  /** "Charge its battery · off duty for 92 days", and Done, which starts the count again. How full it is, nobody knows. */
  _chargeRow(d) {
    const time = tn(d.charge.days, "{n} day", "{n} days");
    return this._row(d, `${t("Charge its battery")} · ${t("off duty for {time}", { time })}`, this._onlyLooks() ? "" : this._button("charged", d, t("Done"), t("Its battery is charged")));
  }

  /** "Time to run it · off duty for 56 days · print a page so the ink does not dry", and Done. The last part is what somebody wrote: the server sends it to administrators only. */
  _exerciseRow(d) {
    const time = tn(d.exercise.days, "{n} day", "{n} days");
    // Kept apart from the rest, whichever way it is written.
    const todo = d.rule.exercise_text ? `\u2068${d.rule.exercise_text}\u2069` : "";
    return this._row(d, [t("Time to run it"), t("off duty for {time}", { time }), todo].filter(Boolean).join(" · "), this._onlyLooks() ? "" : this._button("exercised", d, t("Done"), t("It has run")));
  }

  /** For a user who may only look, and has to ask for a wake: the server says so, and refuses whom it did not offer it. */
  _askButton(d) {
    if (!this._asks?.ask || this._asks.devices[d.id]?.state === "waiting") return "";
    return this._button("ask", d, t("Ask"), t("Ask to wake it"));
  }

  /** What became of the request of this user. */
  _askSaid(d) {
    const mine = this._onlyLooks() && this._asks?.ask && this._asks.devices[d.id];
    if (!mine) return "";
    return mine.state === "waiting" ? t("asked at {when}, waiting for an answer", { when: this._when(mine.at) }) : mine.state === "no" ? t("asked, and the answer was no") : t("asked, and nobody answered");
  }

  /** Who asked for a wake, for an administrator. See asking.py. */
  _askedRow(d) {
    const who = `\u2068${d.asked.name || t("Somebody")}\u2069`;
    return this._row(d, [t("{who} asks to wake it", { who }), t("since {when}", { when: this._when(d.asked.at) })].join(" · "), this._button("ask-answer", d, t("Answer")));
  }

  /** The same three answers as the buttons on a phone. */
  _askAnswer(d) {
    const who = `<bdi>${esc(d.asked.name || t("Somebody"))}</bdi>`;
    const act = (answer, label, kind = "") => `<button class="btn ${kind}" type="button" data-do="ask-say" data-id="${esc(d.id)}" data-answer="${answer}">${label}</button>`;
    this._open(`<h2 id="title" tabindex="-1">${t("Wake {name}?", { name: esc(this._name(d.id, d.name)) })}</h2>
      <div class="body"><p>${t("{who} asks to wake it", { who })}.</p></div>
      <div class="acts says">${act("ask_no", t("No"))}<span class="gap"></span>${act("ask_rule", t("Until its rule changes"))}${act("ask_while", t("30 minutes"), "fill")}</div>`);
  }

  /** "It asks to sign in again: wake it to sign in". Its integration ran for a minute at night, and could not sign in: see visits.py. */
  _signInRow(d) {
    return this._row(d, `${t("It asks to sign in again")}: ${t("wake it to sign in")}`, this._button("wake", d, t("Wake"), t("Wake now")));
  }

  /** "Back on 1 Apr · it asks to sign in again: wake it to sign in · Garden plug is unavailable", and Done. What Off Duty knows days before a season ends: see season_start.py. */
  _seasonRow(d) {
    const said = ({ key, entity, level }) => {
      const named = { entity: entity ? this._entityName(entity) : "" };
      if (key === "login") return `${t("It asks to sign in again")}: ${t("wake it to sign in")}`;
      if (key === "disabled") return t("Its integration is disabled in Home Assistant");
      if (key === "battery") return t("Battery {level}%", { level: formatNumber(level) });
      if (key === "battery_low") return t("Battery low");
      if (key === "charge") return t("Charge its battery");
      if (key === "entity_gone") return t("Its rule uses {entity}, which does not exist any more", named);
      if (key === "entity_disabled") return t("Its rule uses {entity}, which is disabled in Home Assistant", named);
      return t("{entity} is unavailable", named);
    };
    const { back, look } = d.season_start;
    return this._row(d, [t("Back on {date}", { date: this._dayAt(back, false) }), ...look.map(said)].join(" · "), this._button("season-done", d, t("Done"), t("It was looked at")));
  }

  /** "Lent to Sam since 27 Dec · due back on 10 Jan". To whom is for administrators only: the server sends it to nobody else. */
  _lentSaid({ to, since, back }) {
    // The name is somebody's own words, in whatever direction they are written.
    const who = to ? t("Lent to {name}", { name: `\u2068${to}\u2069` }) : t("Lent out");
    return [who, since && t("since {when}", { when: this._dayAt(since, false) }), t("due back on {date}", { date: this._date(back) })].filter(Boolean).join(" · ");
  }

  _lentRow(d) {
    return this._row(d, this._lentSaid(d.lent), this._button("lent", d, t("Still lent")) + this._button("lent-back", d, t("It is back")), "two");
  }

  /**
   * The devices that need attention, with those that share a cause as one item, where the first of them was.
   * The section still counts devices: each of them is missing.
   */
  _byCause(wrong) {
    const causes = this._data.causes || [];
    const items = [];
    const made = new Map();
    for (const d of wrong) {
      const cause = !d.not_back && (d.missing || d.unavailable_since) && causes.find((c) => c.devices.includes(d.id));
      if (!cause) items.push(d);
      else if (made.has(cause.key)) made.get(cause.key).members.push(d);
      else {
        made.set(cause.key, { cause, members: [d] });
        items.push(made.get(cause.key));
      }
    }
    // A cause comes first: it says the most.
    return [...items.filter((item) => item.cause), ...items.filter((item) => !item.cause)];
  }

  /** "Hallway hub · Unavailable since 02:14 · 18 devices behind it are gone too", and a button that shows its devices. */
  _causeRow({ cause, members, total = members.length }) {
    const n = total;
    const open = this._shown.has(cause.key);
    const name = cause.kind === "everything" ? t("Everything went missing at once") : cause.kind === "internet" ? t("The internet is down") : cause.name;
    const since = cause.since ? t("Unavailable since {when}", { when: this._when(cause.since) }) : t("Unavailable");
    const text = cause.back
      ? [t("It is back"), tn(n, "{n} device has not followed yet", "{n} devices have not followed yet")]
      : cause.kind === "hub"
        ? [since, tn(cause.behind, "{n} device behind it is gone too", "{n} devices behind it are gone too"), tn(n, "{n} must stay on", "{n} of them must stay on")]
        : cause.kind === "integration"
          ? [since, tn(n, "{n} device that must stay on", "all {n} of its devices that must stay on")]
          : cause.kind === "internet"
            ? [since, tn(n, "{n} device that must stay on", "{n} devices that must stay on")]
            : [t("Check the network or the power"), lower(since), tn(n, "{n} device that must stay on", "{n} devices that must stay on")];
    const icon = { hub: "mdi:router-wireless", integration: "mdi:puzzle-outline", everything: "mdi:lan-disconnect", internet: "mdi:web-off" }[cause.kind];
    const label = open ? t("Hide") : tn(members.length, "Show {n}", "Show {n}");
    const list = `cause-${esc(cause.key)}`;
    if (cause.seen) text.push(this._seenSince(cause.seen));
    const seen = this._maySee(true) && !cause.seen ? `<button class="btn" data-do="cause-seen" data-id="${esc(cause.key)}" aria-label="${t("I am on it")}: ${esc(name)}">${t("I am on it")}</button>` : "";
    return `<div class="row bad two"><div class="what"><span class="ico"><ha-icon aria-hidden="true" icon="${icon}"></ha-icon></span>
      <span><b>${esc(name)}</b><small>${esc(text.join(" · "))}</small></span></div>
      <button class="btn" data-do="cause-show" data-id="${esc(cause.key)}" aria-expanded="${open}" aria-controls="${list}" aria-label="${label}: ${esc(name)}">${label}</button>${seen}</div>
      <div class="behind" id="${list}" role="group" aria-label="${esc(name)}" ${open ? "" : "hidden"}>${members.map((d) => this._wrongRow(d, true)).join("")}</div>`;
  }

  /** The alerts of a device that are open, as the server names them. `shared`: that it is missing is told by the alert of its cause. */
  _openAlerts(d, shared) {
    return ["missing", "not_back", "switched_off", "battery_low", "quiet", "value_wrong", "stuck", "signal_weak"].filter((kind) => d[kind] && !(shared && kind === "missing"));
  }

  /**
   * Whether "I am on it" does anything here: it stops the repeats, tells the other places alerts go to, and keeps an
   * alert that cannot wait from being sent on. `urgent`: there is such an alert.
   */
  _maySee(urgent) {
    const { notify = [], notify_repeat, escalate_to = [] } = this._data;
    return !this._onlyLooks() && notify.length > 0 && (notify_repeat > 0 || notify.length > 1 || (urgent && escalate_to.some((place) => !notify.includes(place))));
  }

  _seenSince(iso) {
    return t("Somebody is on it since {when}", { when: this._when(iso) });
  }

  /** "Somebody is on it since 13:44", once that is so for every open alert of the device, and a button until then. */
  _onIt(d, shared) {
    const open = this._openAlerts(d, shared);
    const unseen = open.filter((kind) => !d.seen?.[kind]);
    const urgent = unseen.some((kind) => ["missing", "switched_off", "value_wrong", "stuck"].includes(kind));
    if (unseen.length) return ["", this._maySee(urgent) ? this._button("seen", d, t("I am on it")) : ""];
    return [open.length ? this._seenSince(open.map((kind) => d.seen[kind]).sort().pop()) : "", ""];
  }

  /** A device that is not as it should be, or that will raise an alert if this goes on. `shared`: the alert of its cause stands for it. */
  _wrongRow(d, shared = false) {
    const [seen, onIt] = this._onIt(d, shared);
    if (d.not_back) {
      return this._row(d, [t("Did not come back"), d.expected_since && t("Expected since {when}", { when: this._when(d.expected_since) }), seen].filter(Boolean).join(" · "), onIt, onIt ? "bad two" : "bad");
    }
    const alerted = d.missing || d.switched_off;
    // "Must stay on · Battery 9% · last heard 14 h ago": it is there, but maybe not for long.
    const care = [d.battery_low && this._battery(d.battery), d.quiet && d.last_heard && lower(this._heard(d.last_heard)), ...this._signalSaid(d)].filter(Boolean);
    // "Must stay on · Freezer temperature: −9 °C (limit −15 °C) · since 13:38": that is as urgent as a device that is gone.
    if (d.stuck) care.unshift(t("{entity}: the same since {when}", { entity: this._stuckAt(d.rule.stuck_entity), when: this._when(d.stuck_since) }));
    if (d.value_wrong) care.unshift(this._pastLimit(d), t("since {when}", { when: this._when(d.value_since) }));
    if (care.length && !(d.missing || d.off_since || d.unavailable_since)) return this._row(d, [t("Must stay on"), ...care, seen].filter(Boolean).join(" · "), this._button("work", d, t("Working on it")) + onIt, `${d.value_wrong || d.stuck ? "bad" : ""} ${onIt ? "two" : ""}`);
    const what =
      d.off_since && !d.missing
        ? t("Off since {when}", { when: this._when(d.off_since) })
        : d.unavailable_since
          ? t("Unavailable since {when}", { when: this._when(d.unavailable_since) })
          : t("Unavailable");
    const failed = d.switched_off && d.rule.turn_on === "always" ? t("Off Duty could not keep it on") : "";
    const next = d.reloading ? t("Reloading its integration…") : alerted ? failed : shared ? "" : t("Alerts after {time}", { time: this._duration(this._data.missing_minutes) });
    const turnOn = d.off_since && !d.missing && d.rule.entity ? this._button("turn-on", d, t("Turn on")) : "";
    const write = d.diary?.now ? this._button("outage", d, t("Note")) : "";
    return this._row(d, [t("Must stay on"), what, next, ...care, seen].filter(Boolean).join(" · "), this._button("work", d, t("Working on it")) + turnOn + onIt + write, `${alerted || d.value_wrong || d.stuck ? "bad" : ""} ${turnOn || onIt || write ? "two" : ""}`, this._diaryLines(d));
  }

  /** What somebody wrote about the outage that goes on, and about the last one before it. Readers get neither. */
  _diaryLines({ diary }) {
    const line = (text, values) => `<small class="about">${t(text, { ...values, note: `<bdi>${esc(values.note)}</bdi>` })}</small>`;
    const { now, last } = diary || {};
    return `${now?.note ? line(N("This time: {note}"), { note: now.note }) : ""}${last ? line(N("Last time ({when}): {note}"), { when: esc(this._dayAt(last.start, false)), note: last.note }) : ""}`;
  }

  /** The outages of a device and the notes on them, for a dialog about that device. Written or changed right there. */
  _askDiary(device, outage) {
    this._open(`<h2 id="title" tabindex="-1">${t("Outages of {name}", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body"><div data-diary="${esc(device.id)}"></div></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Close")}</button></div>`);
    this._loadDiary(outage);
  }

  /** The fold with the outages of a device, in its editor and on its page. Asked for when it opens. */
  _outagesFold(device) {
    if (!device?.diary?.count) return "";
    return `<details class="options" data-main data-outages><summary><span>${t("Outages")} <span class="count">${device.diary.count}</span></span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
          <div data-diary="${esc(device.id)}"></div></details>`;
  }

  /** Ask for the outages of the device whose dialog is open. `outage`: the one somebody wants to write about, by when it began. */
  async _loadDiary(outage = "") {
    const box = this._dialog.querySelector("[data-diary]");
    box.innerHTML = `<p role="status">${t("Loading…")}</p>`;
    try {
      const ask = (type) => this._hass.callWS({ type, device_id: box.dataset.diary });
      // Without an answer about what they have in common, the list is still there.
      const [outages, common] = await Promise.all([ask("off_duty/diary"), ask("off_duty/diary/pattern").catch(() => null)]);
      if (!box.isConnected) return;
      this._outages = outages;
      this._common = common;
      this._drawDiary(outage);
    } catch (err) {
      if (!box.isConnected) return;
      box.innerHTML = "";
      this._fail(err);
    }
  }

  _drawDiary(outage = "", focus = outage) {
    const box = this._dialog.querySelector("[data-diary]");
    box.innerHTML = this._inCommon(this._common) + this._diary(box.dataset.diary, this._outages, outage);
    const field = box.querySelector("textarea");
    (field || [...box.querySelectorAll("[data-do=outage-edit]")].find((el) => el.dataset.outage === focus))?.focus();
  }

  /**
   * What the outages have in common (weak_spots.py), above the list. Nothing for fewer than five. Without a pattern
   * there is no chart either: people see a pattern in every chart.
   */
  _inCommon(found) {
    if (!found) return "";
    const { count: total, hours, weekday, length } = found;
    const part = (what, says, more = "") => `<b>${esc(what)}</b><small>${esc(says)}</small>${more}`;
    const began = (count) => t("Began then: {count} of {total}", { count, total });
    const parts = [];
    if (hours) {
      const clock = (hour) => this._clock(`${hour}:00`);
      const inside = (hour) => (hour - hours.from + 24) % 24 < (hours.to - hours.from + 24) % 24;
      const high = Math.max(...hours.bars);
      parts.push(part(t("{start} to {end}", { start: clock(hours.from), end: clock(hours.to) }), began(hours.count), `<span class="byhour" aria-hidden="true"><span>${hours.bars.map((n, hour) => `<i ${inside(hour) ? 'class="in"' : ""} style="height:${Math.round((100 * n) / high)}%"></i>`).join("")}</span><small><span>${esc(clock(0))}</span><span>${esc(clock(12))}</span><span>${esc(clock(0))}</span></small></span>${
        // Something that runs once a day does it at one time.
        (hours.to - hours.from + 24) % 24 > 2 ? "" : `<small>${t("Perhaps something runs at that hour, such as a router restart or a backup.")}</small>`
      }`));
    }
    if (weekday) {
      const day = weekday.day === "weekend" ? t("Weekend") : new Intl.DateTimeFormat(this._locale(), { weekday: "long", timeZone: "UTC" }).format(Date.UTC(2024, 0, 1 + weekday.day));
      parts.push(part(day, began(weekday.count)));
    }
    if (found.with.length) {
      const [some, more] = [found.with.slice(0, 3), found.with.length - 3];
      parts.push(...some.map(({ id, count }) => part(this._watchedName(id), t("Both went within 2 minutes: {count} of {total}", { count, total }))));
      parts.push(`${more > 0 ? `<small>${t("Others that went with it: {n}", { n: more })}</small>` : ""}<small>${t("Perhaps they share a fuse, a socket or a network device.")}</small>`);
    }
    return `<div class="common"><b>${parts.length ? t("What stands out") : t("No pattern")}</b><small>${esc(t("Outages since {day}: {n}", { day: this._dayAt(found.since, false), n: total }))}</small>${length ? `<small>${esc(t("Half of them were over within {time}, the longest took {longest}.", { time: this._downFor(length.half), longest: this._downFor(length.longest) }))}</small>` : ""}${
      parts.length ? parts.join("") : `<small>${t("Nothing in the hours, the days or the other devices is more than chance would give.")}</small>`
    }</div>`;
  }

  /** The diary itself: every outage that is kept, the newest first. `writing`: the one with a field for its note. */
  _diary(id, outages, writing = "") {
    const line = ({ start, end, kind, lost, note }) => {
      const off = kind === "switched_off";
      const when = end ? this._span({ start, end }) : t(off ? N("Off since {when}") : N("Unavailable since {when}"), { when: this._dayAt(start) });
      const what = end ? [off ? t("Switched off") : t("Unavailable"), t("Down for {time}", { time: this._downFor(Math.round((new Date(end) - new Date(start)) / 1000)) })].join(" · ") : lost ? t("Nobody saw when it ended") : "";
      const of = `data-id="${esc(id)}" data-outage="${esc(start)}"`;
      const head = `<div><b>${esc(when)}</b>${what ? `<small>${esc(what)}</small>` : ""}${note && start !== writing ? `<small class="about" dir="auto">${esc(note)}</small>` : ""}</div>`;
      return `<div class="set outage">${head}${
        start === writing
          ? `<div class="writes"><textarea class="field note" data-outage-note rows="2" maxlength="${MAX_OUTAGE_NOTE}" dir="auto" aria-label="${t("Note")}: ${esc(when)}" aria-describedby="diary-says">${esc(note)}</textarea>
            <button class="btn" type="button" data-do="outage-cancel" ${of}>${t("Cancel")}</button><button class="btn fill" type="button" data-do="outage-save" ${of}>${t("Save note")}</button></div>`
          : `<button class="btn" type="button" data-do="outage-edit" ${of} aria-label="${note ? t("Change") : t("Note")}: ${esc(when)}">${note ? t("Change") : t("Note")}</button>`
      }</div>`;
    };
    return `<p id="diary-says">${t("What was it, and what helped? Only administrators see the notes. The last {n} outages are kept, those with a note the longest.", { n: MAX_OUTAGES })}</p>${outages.map(line).join("")}`;
  }

  /* ---------------------------------------------------------------- copy as YAML */

  /** The rule as an automation (copy_yaml.py), in the place of the editor. Only for an administrator: it names entities. */
  async _askYaml(key) {
    this._yaml = { ...(await this._hass.callWS({ type: "off_duty/yaml", ...this._ruleOf(key) })), key };
    const way = (value, label) => `<label><input type="radio" name="yaml" value="${value}" ${value ? "" : "checked"}><span>${label}</span></label>`;
    const name = key.includes(":") ? this._groupTitle(this._data.groups.find((g) => `${g.kind}:${g.id}` === key)) : this._watchedName(key);
    this._open(`<h2 id="title" tabindex="-1">${t("Copy as YAML")}<small class="whose">${esc(name)}</small></h2>
      <div class="body"><div class="seg" role="radiogroup" aria-label="${t("Copy as YAML")}">${way("", t("On its own"))}${way("beside", t("With Off Duty"))}</div>
        <div data-yaml></div></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Close")}</button>
        <button class="btn fill" type="button" data-do="yaml-copy">${t("Copy")}</button></div>`);
    for (const radio of this._dialog.querySelectorAll("[name=yaml]")) {
      radio.addEventListener("change", () => {
        // Another choice of what to look at is nothing to save.
        this._edited = false;
        this._yamlDraw();
      });
    }
    this._yamlDraw();
  }

  _yamlDraw() {
    const beside = this._dialog.querySelector("[name=yaml]:checked").value === "beside";
    const none = !beside && this._yaml.refused;
    this._dialog.querySelector("[data-do=yaml-copy]").hidden = Boolean(none);
    this._dialog.querySelector("[data-yaml]").innerHTML = none
      ? `<div class="banner care"><span><b>${t("This rule cannot be copied as an automation that does the same.")}</b><span class="act">${esc(this._yamlWhy(none))}</span></span></div>`
      : `<p>${beside ? t("Off Duty starts it, so it works for every rule. It only shows a notification: put your own action in its place.") : t("It works without Off Duty, and keeps a helper on for as long as the rule holds. What happens then is up to you: no automation can unload an integration.")}</p>
        <textarea class="filecode yaml" readonly dir="ltr" spellcheck="false" aria-label="YAML">${esc(this._yamlText(beside))}</textarea>
        <p role="status"></p><p>${t("It names your devices and entities: read it before you post it anywhere.")}</p>`;
  }

  /** Why there is no automation, for each of REASONS in copy_yaml.py. */
  _yamlWhy(reason) {
    const said = {
      word: t("The state of a calendar shows one event only, so an automation cannot look for a word in all of them."),
      minutes: t("An automation can only count the minutes of a condition that is alone, and not turned round."),
      sun: t("At some time of the year the sunset or the sunrise is on another day with these minutes, or there is none. An automation would then go by the wrong one."),
      attribute: t("An automation would compare one of its states or attributes in another way."),
      text: t("An automation would compare one of its states or attributes in another way."),
    }[reason];
    const part = {
      by_hand: t("By hand"),
      stays_on: t("Must stay on"),
      follows: t(CONDITIONS.follows),
      idle: t(CONDITIONS.idle),
      no_answer: t(CONDITIONS.no_answer),
      room: t(CONDITIONS.room),
      gone: t(CONDITIONS.gone),
      template: t(CONDITIONS.template),
      nobody: t(CONDITIONS.away),
      weeks: t("Repeat"),
      public_holidays: t("Public holidays"),
    }[reason];
    return said || (part ? t("An automation cannot do this part the same way: {part}", { part }) : t("There is no automation for this kind of rule yet."));
  }

  /** The automation with what is not in it above it, as comments. */
  _yamlText(beside) {
    const { yaml, beside: other, helper, notes, wait } = this._yaml;
    const above = [t("A copy: it does not change when the rule is changed.")];
    if (!beside) {
      above.push(t("Make this helper first, of the type Toggle: {entity}", { entity: helper }), t("Not in it: waking, setting by hand, pause, holiday mode, alerts and the boot delay."));
      const said = {
        wait: () => t("The rule also waits {n} min before unloading. Where you use the helper, ask that it was on for that long.", { n: formatNumber(wait) }),
        waits: () => t("The rule also waits before unloading, and how long depends on the hour. That is not in it."),
        acts: () => t("Not in it: the automations, scripts and to-do list of the rule."),
        trial: () => t("The rule is only being tried out. This automation works at once."),
        several: () => t("While one of its entities is unavailable, the helper stays as it is. Off Duty still looks at the other conditions then."),
        capitals: () => t("Capitals in a state count here. In Off Duty they do not."),
        persons: () => t("It has the people of today. Add new ones yourself."),
      };
      above.push(...notes.map((note) => said[note]?.() ?? note));
    }
    // A translation with a line break would end the comment.
    return `${above.map((line) => `# ${line.replace(/\s+/g, " ")}\n`).join("")}${beside ? other : yaml}`;
  }

  /** Without https there is no clipboard: then the way browsers had before, and else the text is selected to copy by hand. */
  async _yamlCopy() {
    const field = this._dialog.querySelector(".yaml");
    let done = false;
    try {
      await navigator.clipboard.writeText(field.value);
      done = true;
    } catch {
      field.focus();
      field.select();
      done = document.execCommand("copy");
    }
    if (field.isConnected) this._dialog.querySelector("[data-yaml] [role=status]").textContent = done ? t("Copied") : t("Your browser did not let Off Duty copy. The text is selected: copy it yourself.");
  }

  /* ---------------------------------------------------------------- earlier rules */

  /** The fold in the editor with the earlier versions of this rule. `key` is a device, or "label:…" or "area:…". Asked for when it opens. */
  _versionsFold(key, count) {
    if (!count) return "";
    return `<details class="options" data-main data-earlier><summary><span>${t("Earlier rules")} <span class="count">${count}</span></span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
          <div data-versions="${esc(key)}"></div></details>`;
  }

  /** Whose rule it is, as the server wants it. */
  _ruleOf(key) {
    const at = key.indexOf(":");
    return at < 0 ? { device_id: key } : { [key.slice(0, at)]: key.slice(at + 1) };
  }

  async _loadVersions() {
    const box = this._dialog.querySelector("[data-versions]");
    const key = box.dataset.versions;
    box.innerHTML = `<p role="status">${t("Loading…")}</p>`;
    try {
      const list = await this._hass.callWS({ type: "off_duty/rule/versions", ...this._ruleOf(key) });
      if (!box.isConnected) return;
      this._versions = { key, list };
      box.innerHTML = this._versionsHtml();
    } catch (err) {
      if (!box.isConnected) return;
      box.innerHTML = "";
      this._fail(err);
    }
  }

  /** The rule of today and the ones before it, each with what is different from today. PRIVATE: only an administrator gets here. */
  _versionsHtml() {
    const { key, list } = this._versions;
    const today = list[0];
    const line = (one, at) => {
      const said = one.known ? this._versionSaid(one.rule) : t("A rule this version of Off Duty does not know");
      const when = one.at ? t("Saved {when}", { when: this._dayAt(one.at) }) : t("From before earlier rules were kept");
      const more = at && one.known && today.known && !one.same ? this._ruleChanges(today.rule, one.rule).filter((change) => change.what !== "rule") : [];
      const other = more.map(({ what, label, after }) => (what === "template" ? t("Another template") : [label, after].filter(Boolean).join(": ")));
      const gone = at && one.missing.length ? t("Not in Home Assistant any more: {entities}", { entities: one.missing.join(", ") }) : "";
      const button = at && one.known && !one.same && !gone ? `<button class="btn" type="button" data-do="version" data-version="${esc(one.id)}" aria-label="${t("Use again")}: ${esc(when)}">${t("Use again")}</button>` : "";
      return `<div class="set outage"><div><b>${esc(said)}</b><small>${esc([at ? "" : t("Now"), when, at && one.same ? t("The same as now") : ""].filter(Boolean).join(" · "))}</small>${[...other, gone].filter(Boolean).map((text) => `<small class="about" dir="auto">${esc(text)}</small>`).join("")}</div>${button}</div>`;
    };
    return `<p>${t("The last {n} are kept, including the current one. Only administrators see them.", { n: MAX_VERSIONS })}</p>${list.map(line).join("")}`;
  }

  _versionSaid(rule) {
    return rule.rule === "must_stay_on" ? t("Must stay on") : this._rule(rule);
  }

  /**
   * What a rule says besides its sentence, each as { what, label, text }: its settings, as the editor names them. With
   * the default of what it does not say, because that is what counts. Entities with their id: two can have one name.
   */
  _ruleSettings(rule, again) {
    const yes = (key) => (rule[key] ? t("on") : t("off"));
    const unit = (value, of) => `${formatNumber(value)} ${of}`;
    const names = (ids, none) => (ids?.length ? ids.map((id) => this._entityBoth(id)).join(", ") : none);
    const note = ["note", t("Note"), rule.note || "–"];
    let all;
    if (rule.rule === "must_stay_on") {
      const limits = [
        rule.value_above !== undefined ? t("over {field}", { field: formatNumber(rule.value_above) }) : "",
        rule.value_below !== undefined ? t("under {field}", { field: formatNumber(rule.value_below) }) : "",
        t("for {field} min", { field: formatNumber(rule.value_minutes ?? 30) }),
      ].filter(Boolean).join(", ");
      all = [
        ["entity", t("Its switch"), names(rule.entity && [rule.entity], t("No switch"))],
        ["turn_on", "", { after_outage: t("If it is off: turn it on after an outage"), always: t("If it is off: always turn it on") }[rule.turn_on] || t("If it is off: only tell me")],
        ["on_fail", t("If turning it on fails"), rule.on_fail === "reload" ? t("Reload its integration, then alert") : t("Alert at once")],
        ["spare", t("When it is gone, turn this on"), names(rule.spare && [rule.spare], t("No spare"))],
        ["battery_below", t("Alert when its battery is low"), rule.battery_below ? t("under {field} %", { field: formatNumber(rule.battery_below) }) : t("off")],
        ["quiet_hours", t("Alert when it goes quiet"), rule.quiet_hours ? unit(rule.quiet_hours, t("h")) : t("off")],
        ["value_entity", t("Alert when a value is wrong"), rule.value_entity ? `${this._entityBoth(rule.value_entity)}: ${limits}` : t("off")],
        ["stuck_entity", t("Alert when a value is stuck"), rule.stuck_entity ? `${this._entityBoth(rule.stuck_entity)}: ${unit(rule.stuck_hours ?? 48, t("h"))}` : t("off")],
        ["signal_entity", t("Warn when its signal gets weaker"), rule.signal_entity ? this._entityBoth(rule.signal_entity) : t("off")],
        ["can_wait", t("Its alerts can wait"), yes("can_wait")],
        note,
      ];
    } else {
      const until = rule.trial_until && new Date(rule.trial_until);
      // One that is over begins again when its rule is used again. As in go_back.py.
      const trial = !until ? t("off") : until > Date.now() ? t("Until {time}", { time: this._dayAt(until) }) : again ? t("A new trial of {n} days", { n: DEFAULT_TRIAL_DAYS }) : t("The trial is over");
      all = [
        ["trial_until", t("Try it first"), trial],
        ["whole_integration", t("Include all devices of this integration"), yes("whole_integration")],
        ["mark_only", t("Only mark it"), yes("mark_only")],
        ["automations", t("While it is off duty, also switch off"), names(rule.automations, "–")],
        ["wake_switch", t("Waking turns this on first"), names(rule.wake_switch && [rule.wake_switch], t("No switch"))],
        ["event_switch", t("Turned on for an event"), yes("event_switch")],
        ["wake_lan", t("Wake it over the network"), yes("wake_lan")],
        ["run_before", t("Before it goes off duty, run"), names(rule.run_before && [rule.run_before], t("No script"))],
        ["run_after", t("When it is back, run"), names(rule.run_after && [rule.run_after], t("No script"))],
        ["stop_app", t("Also stop an app"), this._appSaid(rule.stop_app)],
        ["checklist", t("Put on a to-do list"), names(rule.checklist && [rule.checklist], t("No to-do list"))],
        ["checklist_off", t("When it goes off duty"), rule.checklist_off?.join(" · ") || "–"],
        ["checklist_back", t("When it is back"), rule.checklist_back?.join(" · ") || "–"],
        ["boot_delay", t("Boot delay"), unit(rule.boot_delay ?? this._data.boot_delay, t("s"))],
        ["boot_auto", t("Make it longer by itself"), yes("boot_auto")],
        ["boot_answer", t("Ready when it answers"), yes("boot_answer")],
        ["start_early", t("Start early"), unit(rule.start_early ?? 0, t("min"))],
        ["start_after", t("Start after"), rule.start_after?.length ? this._namesOf(rule.start_after) : t("No device")],
        ["tries", t("If it does not start"), t("try {field} times", { field: formatNumber(rule.tries ?? DEFAULT_TRIES) })],
        ["charge_reminder", t("Remind me to charge its battery"), rule.charge_reminder ? t("every {field} days", { field: formatNumber(rule.charge_reminder) }) : t("off")],
        ["exercise_reminder", t("Remind me to run it"), rule.exercise_reminder ? t("every {field} days", { field: formatNumber(rule.exercise_reminder) }) : t("off")],
        ["exercise_text", t("What to do"), rule.exercise_text || "–"],
        ["keep_login", t("Keep its login alive"), rule.keep_login ? t("every {field} days", { field: formatNumber(rule.keep_login) }) : t("off")],
        ["update_check", t("Look for updates"), yes("update_check")],
        note,
        ["stored_at", t("Where it is kept"), rule.stored_at || "–"],
      ];
    }
    return all.map(([what, label, text]) => ({ what, label, text }));
  }

  /**
   * What is different when `then` takes the place of `now`: [{ what, label, before, after }]. The sentence first, then
   * the settings. A template is told by its text, because the sentence only says that there is one.
   */
  _ruleChanges(now, then) {
    const changes = [];
    const add = (what, label, before, after) => before !== after && changes.push({ what, label, before, after });
    add("rule", t("Rule"), this._versionSaid(now), this._versionSaid(then));
    const templates = (rule) => everything(rule).filter((c) => c.template).map((c) => c.template).join("\n\n");
    add("template", t("Template"), templates(now), templates(then));
    const saved = (rule) => everything(rule).filter((c) => c.saved !== undefined).map((c) => this._savedName(c.saved)).join(", ") || "–";
    add("saved", t("Saved conditions"), saved(now), saved(then));
    if (!changes.length) {
      // Said the same, and not the same: two entities or devices with one name.
      const reads = (rule) => everything(rule).flatMap((c) => [readsOf(c), c.person, c.device, c.host, ...(c.rule === "entity" ? statesOf(c) : [])]).filter(Boolean).join(", ");
      if (now.rule !== "must_stay_on") add("reads", t("Rule"), reads(now), reads(then));
    }
    const was = Object.fromEntries(this._ruleSettings(now, false).map(({ what, text }) => [what, text]));
    for (const { what, label, text } of this._ruleSettings(then, true)) {
      // A device that must stay on has other settings: then only what the old rule really says.
      if (was[what] === undefined ? then[what] !== undefined : true) add(what, label, was[what] ?? "", text);
    }
    return changes;
  }

  /** The settings of a rule under its sentence. Only what it says itself: a list of everything that is off would hide it. */
  _settingsSaid(rule, besides = []) {
    return this._ruleSettings(rule, false).filter(({ what }) => rule[what] !== undefined && rule[what] !== false && !besides.includes(what)).map(({ label, text }) => `<small dir="auto">${esc([label, text].filter(Boolean).join(": "))}</small>`).join("");
  }

  /** Before an earlier rule is used again: what it changes, and first of all what it does to something else. */
  _askVersion(id) {
    const { key, list } = this._versions;
    const one = list.find((other) => other.id === id);
    const name = key.includes(":") ? this._groupTitle(this._data.groups.find((g) => `${g.kind}:${g.id}` === key)) : this._watchedName(key);
    // What uses something that is gone has no button to get here.
    const acts = this._importNotes({ ...one, missing: [], template: false });
    const text = (value) => `<span dir="auto">${esc(value)}</span>`;
    const show = ({ what, label, before, after }) => {
      if (what === "template") return `<div class="change"><b>${label}</b>${before ? `<small>${t("Now")}</small><pre class="filecode" tabindex="0" aria-label="${t("Now")}">${esc(visible(before))}</pre>` : ""}${after ? `<small>${t("After")}</small><pre class="filecode" tabindex="0" aria-label="${t("After")}">${esc(visible(after))}</pre>` : ""}</div>`;
      return `<div class="change">${label ? `<b>${esc(label)}</b>` : ""}${before ? `<small>${t("Now: {value}", { value: text(before) })}</small>` : ""}<small>${t("After: {value}", { value: text(after) })}</small></div>`;
    };
    this._versions.name = name;
    this._open(`<h2 id="title" tabindex="-1">${t("Use this rule again?")}<small class="whose">${esc(name)}</small></h2>
      <div class="body">${acts.length ? `<div class="banner care"><span><b>${t("It does more than take the device off duty:")}</b>${acts.map((act) => `<span class="act">${esc(upper(act))}</span>`).join("")}</span></div>` : ""}
        ${(list[0].known ? this._ruleChanges(list[0].rule, one.rule) : [{ what: "rule", label: t("Rule"), before: "", after: this._versionSaid(one.rule) }]).map(show).join("")}
        <p>${t("You can undo this for a few seconds.")}</p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="version-use" data-version="${esc(id)}">${t("Use again")}</button></div>`);
  }

  /** Why a rule, or a condition for several rules, was refused. The device that cannot have it is named, and a template comes with what it is about. */
  _refusal(err) {
    const { name, entity, error } = err?.translation_placeholders || {};
    if (!name && !entity && !error) return err;
    const text = t(err.message, { error, entity: entity?.includes(".") ? this._entityName(entity) : entity });
    return new Error(name ? `${name}: ${text}` : text);
  }

  async _useVersion(id) {
    const { key, list, name: whose } = this._versions;
    let done;
    try {
      done = await this._hass.callWS({ type: "off_duty/rule/back", ...this._ruleOf(key), version: id, today: list[0].id });
    } catch (err) {
      throw this._refusal(err);
    }
    this._offerUndo(done.undo, t("{name} has an earlier rule again", { name: whose }));
  }

  /** Save the note somebody is writing, when it is another text than before. */
  async _saveOutage() {
    const field = this._dialog.querySelector("[data-outage-note]");
    if (!field) return;
    const { id, outage } = this._dialog.querySelector("[data-do=outage-save]").dataset;
    const one = this._outages.find((o) => o.start === outage);
    const note = field.value.trim();
    if (note === one.note) return;
    await this._hass.callWS({ type: "off_duty/diary/note", device_id: id, outage, note });
    one.note = note;
  }

  /** "−9 °C": a number of this entity, the way the user writes numbers. */
  _valueOf(entity, number) {
    return withUnit(this._number(number, 10), this._unitOf(entity));
  }

  /** "Freezer temperature: −9 °C (limit −15 °C)", with the limit the value is past. */
  _pastLimit({ rule, value }) {
    const { value_entity: entity, value_above: above, value_below: below } = rule;
    const limit = above !== undefined && (value > above || below === undefined) ? above : below;
    return t("{entity}: {value} (limit {limit})", { entity: this._entityName(entity), value: this._valueOf(entity, value), limit: this._valueOf(entity, limit) });
  }

  /** What an entity says now, the way the user reads it and never too long. Nothing while it says nothing. */
  _saysNow(entity) {
    const state = this._hass.states[entity];
    if (!state || ["unavailable", "unknown"].includes(state.state)) return "";
    const number = toNumber(state.state);
    const said = Array.from(number !== null ? this._valueOf(entity, number) : String(this._hass.formatEntityState?.(state) ?? state.state));
    return said.length > 50 ? `${said.slice(0, 49).join("")}…` : said.join("");
  }

  /** "Loft temperature (21.3 °C)". Without what it says for somebody who only looks: that can be any text. */
  _stuckAt(entity) {
    const said = this._onlyLooks() ? "" : this._saysNow(entity);
    return said ? `${this._entityName(entity)} (${said})` : this._entityName(entity);
  }

  /** "Battery 9%", or "Battery low" for a device whose sensor only says that. */
  _battery(level) {
    return level === null || level === undefined ? t("Battery low") : t("Battery {n}%", { n: formatNumber(Math.round(level)) });
  }

  /** "Signal −88 dBm, 17 dB weaker than before", and "it dropped out at −92 dBm before" when that is known. */
  _signalSaid({ signal_weak: weak, signal }) {
    if (!weak || !signal) return [];
    const said = (value, unit = signal.unit) => withUnit(this._number(value, 0), unit);
    // The difference between two levels in dBm is in dB.
    const fall = said(signal.usual - signal.now, signal.unit === "dBm" ? "dB" : signal.unit);
    return [t("Signal {now}, {fall} weaker than before", { now: said(signal.now), fall }), signal.limit !== null && lower(t("It dropped out at {limit} before", { limit: said(signal.limit) }))];
  }

  /** "Last heard 14 h ago": to the minute under two hours, then in whole hours, and in days from two days on. */
  _heard(iso) {
    const minutes = Math.max(1, Math.round((Date.now() - new Date(iso)) / 60000));
    const time = minutes >= 2880 ? tn(Math.round(minutes / 1440), "{n} day", "{n} days") : this._duration(minutes < 120 ? minutes : Math.round(minutes / 60) * 60);
    return t("Last heard {time} ago", { time });
  }

  /** "1 min 30 s" would be too much: seconds under a minute, then "12 min" or "2 h 5 min". */
  _downFor(seconds) {
    return seconds < 60 ? `${formatNumber(seconds)} ${t("s")}` : this._duration(Math.round(seconds / 60));
  }

  /**
   * The uptime of a must-stay-on device: the figure for beside its row ("99.98%" over "30 days") and a bar for
   * each of the last 30 days for under its text. Red is a day with an outage, grey a day nothing is known about.
   */
  _uptime(d) {
    const up = d.uptime;
    if (!up?.days) return ["", ""];
    const [year, month, day] = up.today.split("-").map(Number);
    const date = new Intl.DateTimeFormat(this._locale(), { day: "numeric", month: "short", timeZone: "UTC" });
    const bad = [];
    const bars = up.days.map((tally, index) => {
      const when = date.format(Date.UTC(year, month - 1, day - (up.days.length - 1 - index)));
      const [down, known, outages, work] = tally || [0, 0, 0, 0];
      // A minute down in all is an outage too, wherever it began.
      const kind = !known ? "n" : outages || down >= 60 ? "b" : "";
      const what = !known ? (work ? t("Being worked on") : t("No data")) : down ? t("Down for {time}", { time: this._downFor(down) }) : t("No outage");
      const title = t("{date}: {what}", { date: when, what });
      if (kind === "b") bad.push(title);
      return `<i class="${kind}" title="${esc(title)}"></i>`;
    });
    // "30 days", or fewer while Off Duty has not counted that long.
    const counted = up.since ? Math.min(up.days.length, Math.round((Date.UTC(year, month - 1, day) - Date.parse(`${up.since}T00:00Z`)) / 864e5) + 1) : 0;
    const span = tn(counted, "{n} day", "{n} days");
    const figure = this._percent(up.percent);
    const label = t("{date}: {what}", { date: span, what: bad.length ? bad.join(", ") : t("No outage") });
    return [
      `<span class="pct" title="${t("Uptime")}"><b>${esc(figure)}</b><small>${counted ? esc(span) : t("No data yet")}</small></span>`,
      `<span class="days" role="img" aria-label="${esc(label)}">${bars.join("")}</span>`,
    ];
  }

  /** 0.9998 as "99.98%", or a dash while too little is known. */
  _percent(percent) {
    if (percent === null || percent === undefined) return "–";
    return new Intl.NumberFormat(this._locale(), { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(percent / 100);
  }

  /** The fold on the page of a device with its uptime month by month (uptime.py). Asked for when it opens, and again when the 30 days say something else. */
  _monthsPart(d) {
    if (!d.uptime?.since) return { html: "" };
    const { days, ...figures } = d.uptime;
    const mine = this._months?.id === d.id ? this._monthsList(this._months.found) : `<p role="status">${t("Loading…")}</p>`;
    return {
      key: JSON.stringify(figures),
      html: `<details class="options" data-main data-months="${esc(d.id)}"><summary><span>${t("Uptime by month")}</span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary><div>${mine}</div></details>`,
    };
  }

  async _loadMonths(id) {
    const box = () => [...this._dialog.querySelectorAll("[data-months]")].find((fold) => fold.dataset.months === id)?.lastElementChild;
    try {
      const found = await this._hass.callWS({ type: "off_duty/uptime/months", device_id: id });
      this._months = { id, found };
      if (box()) box().innerHTML = this._monthsList(found);
    } catch (err) {
      if (box()) box().innerHTML = `<p role="alert">${esc(t(problem(err)))}</p>`;
    }
  }

  /** What is said about a month, or about 12 of them: "Down for 35 min · Outages: 2 · Not watched: 3 h". */
  _monthSaid({ percent, down, outages, work, unwatched }) {
    const time = (seconds) => this._downFor(seconds);
    return [
      down ? upper(t("Down for {time}", { time: time(down) })) : percent === null ? "" : upper(t("No outage")),
      outages && t("Outages: {n}", { n: formatNumber(outages) }),
      // A minute is what a start of Home Assistant takes.
      work >= 60 && t("Worked on: {time}", { time: time(work) }),
      unwatched >= 60 && t("Not watched: {time}", { time: time(unwatched) }),
    ].filter(Boolean).join(" · ");
  }

  /** The totals and the months with their names, the newest first. */
  _monthRows({ months, totals }) {
    const name = new Intl.DateTimeFormat(this._locale(), { month: "long", year: "numeric", timeZone: "UTC" });
    // With one month its total says the same again.
    const all = months.length > 1 ? totals.map((one, index) => ({ ...one, name: index ? t("The 12 months before") : t("The last 12 months"), all: true })) : [];
    return [...all, ...months.map((one) => ({ ...one, name: upper(name.format(new Date(`${one.month}-01T00:00Z`))) }))];
  }

  _monthsSince({ since }) {
    const date = new Intl.DateTimeFormat(this._locale(), { day: "numeric", month: "long", year: "numeric", timeZone: this._hass.config?.time_zone }).format(new Date(since));
    return t("Counted since {date}", { date });
  }

  _monthsList(found) {
    if (!found.since) return `<p>${t("No data yet")}</p>`;
    return `<p class="months-foot">${esc(this._monthsSince(found))}<br>${this._monthsNote()}</p>${this._monthRows(found)
      .map((one) => `<div class="month ${one.all ? "all" : ""}"><div><b>${esc(one.name)}</b><small>${esc(this._monthSaid(one))}</small></div><span>${esc(this._percent(one.percent))}</span></div>`)
      .join("")}<div class="foot"><button class="btn" type="button" data-do="months-text">${t("Copy as text")}</button></div>`;
  }

  _monthsNote() {
    return t("Time nobody watched, for example while Home Assistant was off, and work on the device are not in the percentage.");
  }

  /** The months as text, to read and to copy. In the way of Copy as YAML. */
  _askMonths() {
    const { id, found } = this._months;
    const name = this._watchedName(id);
    const text = [t("Uptime of {name}", { name }), this._monthsSince(found), "", ...this._monthRows(found).map((one) => `${one.name}: ${[this._percent(one.percent), this._monthSaid(one)].filter(Boolean).join(" · ")}`), "", this._monthsNote()].join("\n");
    this._open(`<h2 id="title" tabindex="-1">${t("Copy as text")}<small class="whose">${esc(name)}</small></h2>
      <div class="body" data-yaml><textarea class="filecode yaml monthly" readonly spellcheck="false" dir="auto" aria-label="${t("Uptime by month")}">${esc(text)}</textarea><p role="status"></p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Close")}</button>
        <button class="btn fill" type="button" data-do="yaml-copy">${t("Copy")}</button></div>`);
  }

  /** The uptime figure and the button of a row, as one piece. */
  _beside(figure, button) {
    return figure ? `<span class="side">${figure}${button}</span>` : button;
  }

  _mustRow(d) {
    // The page of the device has it in a part of its own.
    const [figure, days] = this._onPage ? ["", ""] : this._uptime(d);
    if (!d.maintenance) return this._row(d, this._alerts(d.rule), this._beside(figure, this._button("work", d, t("Working on it"))), figure ? "two" : "", days);
    // "Being worked on · watching starts again at 15:40 · off since 13:38". Without an end it says since when,
    // and turns red once Off Duty has reminded of it.
    const { since, until, reminded, until_back: untilBack } = d.maintenance;
    const how = d.off_since ? t("Off since {when}", { when: this._when(d.off_since) }) : d.unavailable_since ? t("Unavailable since {when}", { when: this._when(d.unavailable_since) }) : "";
    const text = until
      ? [t("Being worked on"), t("watching starts again at {time}", { time: this._when(until) })]
      : [t("Being worked on since {when}", { when: this._when(since) }), untilBack ? t("not watched until it is back") : t("not watched until you say it is done")];
    return this._row(d, [...text, how && lower(how)].filter(Boolean).join(" · "), this._beside(figure, this._button("work-done", d, t("Done"), t("Work is done"))), `${reminded ? "bad" : ""} ${figure ? "two" : ""}`, days);
  }

  /** "Working on Freezer?": for how long there are no alerts, and nothing is turned on. */
  _askWork(device) {
    const opt = (value, label) => `<div class="opt"><input type="radio" name="work" id="k-${value}" value="${value}" ${value === "120" ? "checked" : ""}>
      <label for="k-${value}">${label}</label></div>`;
    this._open(`<h2 id="title" tabindex="-1">${t("Working on {name}?", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body"><p>${t("No alerts and no turning on again while you work.")}</p>
        <fieldset aria-label="${t("Not watched")}">
        ${opt("30", t("For 30 minutes"))}
        ${opt("120", t("For 2 hours"))}
        ${opt("done", t("Until I say it is done"))}</fieldset></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="work-now" data-id="${esc(device.id)}">${t("Start")}</button></div>`);
  }

  /** What the dialog says: the minutes, or nothing for work that lasts until somebody says it is done. */
  _readWork() {
    const minutes = Number(this._dialog.querySelector("[name=work]:checked")?.value);
    return minutes ? { minutes } : {};
  }

  _alerts({ entity, turn_on, spare }) {
    const alerts = !entity
      ? N("Alerts when unavailable for {time}")
      : { always: N("Alerts when unavailable or off for {time}, and turns it on again"), after_outage: N("Alerts when unavailable or off for {time}, and turns it on after an outage") }[turn_on] ||
        N("Alerts when unavailable or off for {time}");
    const text = t(alerts, { time: this._duration(this._data.missing_minutes) });
    return spare ? `${text} · ${t("Spare: {entity}", { entity: this._entityName(spare) })}` : text;
  }

  _logTable() {
    this._logSeen = null;
    if (!this._log) return `<div class="card"><div class="lead"><p>${t("Loading…")}</p></div></div>`;
    const { week } = this._data;
    const counts = week.cut_at
      ? t("Since {when}: {unloaded} unloaded, {set_up} set up again, {failed} failed.", { ...week, when: esc(this._when(week.cut_at)) })
      : t("In the last 7 days: {unloaded} unloaded, {set_up} set up again, {failed} failed.", week);
    const head = `<div class="head"><h2>${t("What Off Duty did")}</h2><span class="sub">${counts}</span></div>`;
    if (!this._log.length) return `<div class="card">${head}<div class="empty">${t("Nothing yet. Each time a device goes off duty or comes back, it is listed here with the reason.")}</div></div>`;
    // The filters are above the page, where an update does not draw them again.
    const seen = (this._logSeen = this._logLines());
    if (!seen.shown.length) return `<div class="card">${head}<div class="empty">${this._logDevice ? t("No problems for this device.") : t("No problems.")}</div></div>`;
    return `<div class="card">${head}${this._logRows(seen.shown)}<div class="foot"><span class="sub">${t("The last {n} lines are kept", { n: formatNumber(this._data.log_size ?? 200) })}</span></div></div>`;
  }

  /** Lines of the log as a table. */
  _logRows(shown) {
    const time = this._format({ hour: "2-digit", minute: "2-digit" });
    let last = "";
    // Phones show a heading for each day and only the time in each line.
    const heading = (l) => {
      const day = this._day(l.at);
      if (day === last) return "";
      last = day;
      return `<tr class="day"><th colspan="4" scope="rowgroup">${esc(day)}</th></tr>`;
    };
    // The note on an outage is with the newest line about it. Readers get no notes, and nothing to write one with.
    const told = new Set();
    const noted = (l) => {
      const reason = esc(this._reason(l.reason));
      const outage = `${l.device_id} ${l.outage}`;
      if (!l.outage || told.has(outage)) return reason;
      told.add(outage);
      return `<div class="noted"><button class="btn" data-do="outage" data-id="${esc(l.device_id)}" data-outage="${esc(l.outage)}" aria-label="${t("Note")}: ${esc(this._name(l.device_id, l.name))}, ${esc(this._when(l.at))}">${l.outage_note ? t("Change") : t("Note")}</button><span>${reason}${l.outage_note ? `<small class="about">${t("Note: {note}", { note: `<bdi>${esc(l.outage_note)}</bdi>` })}</small>` : ""}</span></div>`;
    };
    // Three names, and how many more there are: each device has its own lines with the filter above the list.
    const who = (l) => {
      const names = (l.also || [l]).map((one) => this._name(one.device_id, one.name));
      return [...names.slice(0, 3), ...(names.length > 3 ? [t("{count} more", { count: formatNumber(names.length - 3) })] : [])].join(", ");
    };
    const why = (l) => (l.also?.length > 1 ? t("Home Assistant or the integration was started again") : noted(l));
    return `<table>
      <thead><tr><th>${t("When")}</th><th>${t("Device")}</th><th>${t("Action")}</th><th>${t("Why")}</th></tr></thead>
      <tbody>${shown
        .map((l) => `${heading(l)}<tr class="${PROBLEMS.has(l.action) ? "bad" : ""}"><td><span class="full">${esc(this._when(l.at))}</span><span class="time">${esc(time.format(new Date(l.at)))}</span></td><td>${esc(who(l))}</td><td>${esc(this._logAction(l))}</td><td>${why(l)}</td></tr>`)
        .join("")}</tbody></table>`;
  }

  _settings() {
    const { boot_delay, missing_minutes, not_back_minutes, notify, notify_repeat, never_unload, show_reason, suggestions } = this._data;
    const group_alerts = this._data.group_alerts ?? true;
    // Every section is in the list beside the page, in the same order.
    const parts = [];
    const part = (id, title, html) => {
      parts.push([id, title]);
      return html;
    };
    const card = (id, title, rows) => part(id, title, `<section class="card" id="${id}" tabindex="-1"><div class="head"><h2>${title}</h2></div>${rows}</section>`);
    const number = (id, name, label, help, value, unit, limits) => `<div class="set"><div><label for="${id}"><b>${label}</b></label><small>${help}</small></div>
        <span class="unit"><input class="field" id="${id}" name="${name}" type="number" ${limits} required value="${value}"> ${unit}</span></div>`;
    const decimal = 'inputmode="decimal" step="any"';
    // The overview has no kWh at all while no device has a figure: say why here, or the price looks broken.
    const counted = this._data.energy?.devices?.some((d) => this._data.devices.some((one) => one.id === d.id));
    const form = `<form class="settings">
      ${card("s-back", t("When a device comes back"), number("boot", "boot_delay", t("Boot delay"), t("How long to wait before setting up its integration. A device can have its own."), boot_delay, t("s"), 'inputmode="numeric" step="1" min="0" max="900"') +
        (this._data.stagger === undefined ? "" : number("stagger", "stagger", t("Time between two starts"), t("When several devices are back at the same time, their integrations start one after the other, with this much time between them. 0 starts them together."), this._data.stagger, t("s"), 'inputmode="numeric" step="1" min="0" max="30"')) +
        number("notback", "not_back_minutes", t("Alert if it is still unavailable after"), t("0 turns this alert off."), not_back_minutes, t("min"), `${decimal} min="0" max="1440"`))}
      ${card("s-off", t("While a device is off duty"), `<label class="set" for="reason"><span><b>${t("Show the reason in the integration's name")}</b><small>${t("While an integration is unloaded, the reason is behind its name in Home Assistant's settings. It gets its own name back before it is loaded again.")}</small></span>
        <input id="reason" name="show_reason" type="checkbox" role="switch" ${show_reason ? "checked" : ""}></label>`)}
      ${card("s-must", t("Must-stay-on devices"), number("missing", "missing_minutes", t("Alert after"), t("How long it may be missing, or switched off."), missing_minutes, t("min"), `${decimal} min="1" max="1440"`) +
        `<label class="set" for="group"><span><b>${t("One alert for one cause")}</b><small>${t("When a hub or an integration goes down, or everything at once, send one alert that names the cause, not one for each of its devices.")}</small></span>
        <input id="group" name="group_alerts" type="checkbox" role="switch" ${group_alerts ? "checked" : ""}></label>${this._data.internet ? this._internetRow() : ""}`)}
      ${card("s-alerts", t("Where alerts go"), `<div class="set"><div><b>${t("Repairs")}</b><small>${t("Always")}</small></div></div>
        <div id="places">${this._places(notify)}</div>
        ${this._data.alert_buttons === undefined ? "" : `<label class="set" for="buttons"><span><b>${t("Buttons on phone alerts")}</b><small>${t("Turn the device on again, or say that it is off on purpose, straight from the notification. On Android before 12 these also work on a locked phone.")}</small></span>
        <input id="buttons" name="alert_buttons" type="checkbox" role="switch" ${this._data.alert_buttons ? "checked" : ""}></label>`}
        <div class="set one"><small>${this._data.tests ? `${t("A test looks like a real alert, but its buttons do nothing. Press one on the phone, and you see here that it arrived.")} ` : ""}${t("You also get a message when the device is back.")}</small></div>
        ${number("repeat", "notify_repeat", t("Repeat every"), t("Until it is solved or ignored. 0 sends it once."), notify_repeat, t("h"), `${decimal} min="0" max="168"`)}
        ${this._data.escalate_to === undefined ? "" : `<div id="second">${this._second(this._data.escalate_to, notify, this._data.escalate_minutes)}</div>`}
        ${this._data.power_report === undefined ? "" : `<label class="set" for="power"><span><b>${t("Report after a power cut")}</b><small>${t("One message when Home Assistant went down without warning and several devices were gone after that. It says when that was, and which devices are not back.")}</small></span>
        <input id="power" name="power_report" type="checkbox" role="switch" ${this._data.power_report ? "checked" : ""}></label>`}
        ${this._data.holiday_report === undefined ? "" : `<label class="set" for="holidayreport"><span><b>${t("Report after a holiday")}</b><small>${t("One message when a holiday of a day or more is over: how many devices were off duty, the outages of what must stay on, about how much energy was not used, and what is not back.")}</small></span>
        <input id="holidayreport" name="holiday_report" type="checkbox" role="switch" ${this._data.holiday_report ? "checked" : ""}></label>`}
        ${this._data.battery_forecast === undefined ? "" : `<label class="set" for="forecast"><span><b>${t("Tell me when a battery runs out soon")}</b><small>${t("One message when the battery of a must-stay-on device will probably be under its limit, or empty, within 2 weeks. An estimate from how it went down so far.")}</small></span>
        <input id="forecast" name="battery_forecast" type="checkbox" role="switch" ${this._data.battery_forecast ? "checked" : ""}></label>`}
        ${this._data.season_check === undefined ? "" : number("season", "season_check", t("Look ahead before a device comes back"), t("This many days before a device comes back from 10 days or more off duty, Off Duty looks at what it knows: a login, a battery, an entity its rule uses. You get a message only when something needs a look. 0 turns this off."), this._data.season_check, t("days"), 'inputmode="numeric" step="1" min="0" max="30"')}
        ${this._disturb()}`)}
      ${this._data.modes ? card("s-modes", t("Modes"), this._modeRows()) : ""}
      ${this._data.saved_conditions ? card("s-saved", t("Saved conditions"), this._savedRows()) : ""}
      ${this._data.public_holidays ? card("s-public", t("Public holidays"), this._publicRows()) : ""}
      ${part("s-week", t("Weekly summary"), `<section class="card" id="s-week" tabindex="-1" aria-label="${t("Weekly summary")}">${this._weekly()}</section>`)}
      ${this._data.watchdog ? card("s-watchdog", t("Outside watchdog"), this._watchdogRows()) : ""}
      ${this._data.houses ? card("s-houses", t("Other houses"), (this._housesDrawn = this._houseRows())) : ""}
      ${this._data.energy ? card("s-energy", t("Energy that was not used"), number("price", "energy_price", t("Price of a kWh"), `${t("For the money next to the kWh in the overview. 0 shows no money.")}${counted ? "" : `<br>${t("No device has a figure this month yet. It takes a rule with a plug that measures power, and some hours measured on duty and off duty.")}`}`, this._data.energy_price ?? this._data.energy.price ?? 0, esc(this._data.energy.currency || ""), `${decimal} min="0" max="1000"`)) : ""}
      ${card("s-suggest", t("Suggestions"), `<label class="set" for="suggest"><span><b>${t("Suggest devices")}</b><small>${t("Once a day, look through the history for devices that seem to need a rule.")}</small></span>
        <input id="suggest" name="suggestions" type="checkbox" role="switch" ${suggestions.enabled ? "checked" : ""}></label>${this._history()}`)}
      ${this._data.role ? card("s-who", t("Who sees the panel"), this._who()) : ""}
      ${this._data.admins_control === undefined ? "" : card("s-control", t("Who may control it"), `<div class="set"><div><b>${t("Actions and switches")}</b><small>${t("Pause, holiday mode, maintenance and setting a device off duty, with the actions and switches of Off Duty.")} <span id="who-wakes">${this._whoWakes(this._data.admins_control && this._data.ask_to_wake)}</span> ${t("Waking also turns on the switch a rule names for it.")}</small></div>
        <select class="field" name="admins_control" aria-label="${t("Who may control it")}"><option value="" ${this._data.admins_control ? "" : "selected"}>${t("Everybody")}</option><option value="admins" ${this._data.admins_control ? "selected" : ""}>${t("Administrators only")}</option></select></div>${this._data.ask_to_wake === undefined ? "" : `<label class="set" for="ask-to-wake" data-asks ${this._data.admins_control ? "" : "hidden"}><span><b>${t("Others ask before a device is woken")}</b><small>${t("Everybody else gets “Ask” instead of “Wake”. The administrators among the phones alerts go to get a message with buttons, and all administrators see it here.")}</small></span>
        <input id="ask-to-wake" name="ask_to_wake" type="checkbox" role="switch" ${this._data.ask_to_wake ? "checked" : ""}></label>`}`)}
      ${card("s-check", t("Check the rules"), this._checkRows())}
      ${card("s-map", t("What your rules need"), this._mapRows())}
      ${card("s-file", t("Rules as a file"), this._fileRows())}
      ${card("s-guide", t("First time guide"), `<div class="set"><div><b>${t("Show it again")}</b><small>${t("A short walk through, with the devices Off Duty found in your history.")}</small></div>
        <button class="btn" type="button" data-do="guide">${t("Open")}</button></div>`)}
      ${this._correctable() ? card("s-correct", t("Translation"), `<div class="set"><div><b>${t("Correct a text")}</b><small>${t("Does something read wrong? Tap it and write a better text. GitHub then opens with it filled in, and nothing is sent until you send it there.")}</small></div>
        <button class="btn" type="button" data-do="correct">${t("Start")}</button></div>`) : ""}
      ${never_unload.length ? part("never", t("Never unloaded"), "") : ""}${this._fold("never", t("Never unloaded"), never_unload, `<div class="empty">${t("Off Duty leaves these alone, because other devices depend on them.")}<br>${never_unload.map(esc).join(", ")}</div>`, false)}
      <div class="unsaved" hidden><span role="status"></span><button class="btn" type="button" data-do="discard">${t("Discard")}</button><button class="btn fill" type="button" data-do="save-settings">${t("Save")}</button></div>
    </form>`;
    return `<div class="sections"><div><nav aria-label="${t("Settings")}">${parts.map(([id, title]) => `<button type="button" data-do="jump" data-id="${id}">${title}</button>`).join("")}</nav>${form}</div></div>`;
  }

  /** The address a service outside the house gave, by its host: that is all the server tells of it. See watchdog.py. */
  _watchdogRows() {
    const { host } = this._data.watchdog;
    const button = (what, label, more = "") => `<button class="btn ${more}" type="button" data-do="watchdog-${what}">${label}</button>`;
    return `<div id="watchdog"><div class="set"><div><b>${t("Hear about it when Home Assistant itself is down")}</b><small>${t("Off Duty calls an address every 5 minutes while all is well. When the calls stop, the service behind that address warns you, for example Healthchecks or Uptime Kuma. The warning comes from that service, not from Off Duty.")}</small></div>${host ? "" : button("ask", t("Set up"), "soft")}</div>
      ${host ? `<div class="set one"><div><b dir="ltr">${esc(host)}</b><small id="watchdogsaid" role="status">${esc(this._watchdogSaid())}</small></div><div class="adds">${button("test", t("Test"))}${button("ask", t("Change"))}${button("off", t("Remove"))}</div></div>` : ""}</div>`;
  }

  /** What came of the last call: "The last call arrived. Today 12:03", or why not and when one last did. */
  _watchdogSaid() {
    const { code, status, called, arrived } = this._data.watchdog;
    if (!called) return t("Not called yet.");
    if (code === "arrived") return t("The last call arrived: {when}", { when: this._when(arrived) });
    const why =
      {
        timeout: N("The last call did not arrive: no answer within 10 seconds."),
        not_found: N("The last call did not arrive: that server was not found."),
        no_connection: N("The last call did not arrive: that server cannot be reached."),
        certificate: N("The last call did not arrive: the certificate of that server is not trusted."),
        elsewhere: N("The last call did not arrive: the address sends on to another server."),
        status: N("The last call did not arrive: the answer had status {status}."),
        offline: N("The last call did not arrive: the internet is down."),
      }[code] || N("The last call did not arrive.");
    return [t(why, { status }), arrived && t("One last arrived: {when}", { when: this._when(arrived) })].filter(Boolean).join(" ");
  }

  /** An update while Settings is open. The buttons only change when there is an address or no longer one. */
  _drawWatchdog() {
    const box = this._main.querySelector("#watchdog");
    if (!box || !this._data.watchdog) return;
    const said = box.querySelector("#watchdogsaid");
    if (said && said.previousElementSibling.textContent === this._data.watchdog.host) {
      const text = this._watchdogSaid();
      if (said.textContent !== text) said.textContent = text;
      return;
    }
    const focused = box.contains(this.shadowRoot.activeElement);
    box.outerHTML = this._watchdogRows();
    if (focused) this._main.querySelector("#watchdog button").focus({ preventScroll: true });
  }

  _askWatchdog() {
    this._open(`<h2 id="title" tabindex="-1">${t("Outside watchdog")}</h2>
      <div class="body"><div class="wakes todo"><label for="watchdog-address"><b>${t("Address to call")}</b></label>
        <input class="field" id="watchdog-address" name="watchdog_address" type="text" inputmode="url" dir="ltr" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" maxlength="500" placeholder="https://…" aria-describedby="watchdog-private">
        <small id="watchdog-private">${t("The service gives you this address. Keep it private: whoever has it can say that all is well. After you save it, only the name of its server is shown.")}</small></div>
        <p>${t("Set the check at the service to a call every 5 minutes, with 10 minutes of grace. Then a restart gives no warning.")}</p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="watchdog-save">${t("Save")}</button></div>`);
    // A closed dialog keeps its fields until the next one: not this one.
    const field = this._dialog.querySelector("[name=watchdog_address]");
    this._dialog.addEventListener("close", () => (field.value = ""), { once: true });
  }

  async _saveWatchdog(button) {
    const field = this._dialog.querySelector("[name=watchdog_address]");
    await this._run(button, async () => {
      if (!field.value.trim()) throw mistake(t("Enter a whole address that begins with https:// or http://."), field);
      try {
        await this._hass.callWS({ type: "off_duty/watchdog/set", address: field.value });
      } catch (err) {
        throw Object.assign(new Error(problem(err)), { field });
      }
    });
  }

  /** Call now, and say what came of it. */
  async _testWatchdog(button) {
    const said = this._main.querySelector("#watchdogsaid");
    button.disabled = true;
    said.textContent = t("Calling…");
    let failed = "";
    try {
      this._data.watchdog = await this._hass.callWS({ type: "off_duty/watchdog/test" });
    } catch (err) {
      failed = t(problem(err));
    }
    button.disabled = false;
    if (!said.isConnected) return;
    said.textContent = failed || this._watchdogSaid();
    if (!this._dialog.open) button.focus({ preventScroll: true });
  }

  /** The sensor that says whether the internet is there, and what it says now. */
  _internetRow() {
    const { entity, up } = this._data.internet;
    const kind = (id) => this._hass.states[id].attributes?.device_class;
    // A helper made with a template often has no class: those come last.
    const fits = (id) => id.startsWith("binary_sensor.") && [undefined, null, "connectivity"].includes(kind(id)) && this._hass.entities?.[id]?.platform !== "off_duty";
    const all = Object.keys(this._hass.states).filter((id) => id === entity || fits(id)).map((id) => ({ id, name: this._entityName(id), last: !kind(id) })).sort((a, b) => a.last - b.last || byName(a, b));
    if (entity && !all.some((one) => one.id === entity)) all.push({ id: entity, name: t("{name} (not found)", { name: entity }) });
    const options = all.map((one) => `<option value="${esc(one.id)}" ${one.id === entity ? "selected" : ""}>${esc(one.name)}</option>`).join("");
    const said = up === null ? t("It says nothing right now, so nobody can tell whether the internet is there.") : up ? t("The internet is there.") : `${t("The internet is down")}.`;
    return `<div class="set one"><div><b>${t("Sensor for the internet")}</b><small>${t("A sensor that is on while there is a connection, for example from Ping or your router. While it is off, devices that need the internet share one alert when they go missing.")}</small></div>
        <select class="field" name="internet_entity" aria-label="${t("Sensor for the internet")}"><option value="">${t("Not set")}</option>${options}</select></div>
      ${entity ? `<div class="set one"><small id="online">${esc(said)}</small></div>` : ""}`;
  }

  /** The entity that says which days are public holidays, or nothing. Not about holiday mode. */
  _publicFrom() {
    return this._data.public_holidays?.from || "";
  }

  /** Where public holidays come from, and what that says today. */
  _publicRows() {
    const from = this._publicFrom();
    const by = (id) => this._hass.entities?.[id]?.platform;
    // Workday has a calendar as well, of the days that are worked: the other way round.
    const fits = (id) => (id.startsWith("calendar.") ? !["off_duty", "workday"].includes(by(id)) : id.startsWith("binary_sensor.") && by(id) === "workday");
    const all = Object.keys(this._hass.states).filter((id) => id === from || fits(id)).map((id) => ({ id, name: this._entityName(id) })).sort(byName);
    if (from && !all.some((one) => one.id === from)) all.push({ id: from, name: t("{name} (not found)", { name: from }) });
    const options = all.map((one) => `<option value="${esc(one.id)}" ${one.id === from ? "selected" : ""}>${esc(one.name)}</option>`).join("");
    return `<div class="set one"><div><b>${t("Where they come from")}</b><small>${t("For rules with times of day that are different on a public holiday. Choose a calendar in which every event is a public holiday, or a Workday sensor. This has nothing to do with holiday mode.")}</small></div>
        <select class="field" name="public_holidays_from" aria-label="${t("Public holidays")}: ${t("Where they come from")}"><option value="">${t("Not set")}</option>${options}</select></div>
      ${from ? `<div class="set one"><small id="publicly">${esc(this._publicSaid())}</small></div>` : all.length ? "" : `<div class="set one"><small>${t("Home Assistant has neither. Its Holiday integration adds a calendar with the public holidays of your country.")}</small></div>`}`;
  }

  /** What the saved source says: "Today is not a public holiday. The next one is 1 Jan 2027." */
  _publicSaid() {
    const { today, next, ahead, waiting } = this._data.public_holidays;
    if (waiting) return t("Waiting for its answer.");
    const said = typeof today === "boolean" ? this._todaySaid(today) : t("It does not say whether today is a public holiday, so every day counts as an ordinary day.");
    const later = !ahead ? t("A Workday sensor only knows today: days to come are not known.") : typeof today !== "boolean" ? "" : next ? t("The next one is {date}.", { date: this._date(next) }) : t("It has no other one in the next 12 months.");
    return [typeof today === "boolean" ? `${said}.` : said, later].filter(Boolean).join(" ");
  }

  _todaySaid(today) {
    return today ? t("Today is a public holiday") : t("Today is not a public holiday");
  }

  /**
   * Where alerts go: only the places that are chosen, and one field to add another. A house can have dozens of
   * them, one for every phone and speaker.
   */
  _places(chosen, field = "notify", add_field = "add_place", remove = "place-remove", first = []) {
    const all = this._data.notify_targets;
    const named = new Map(all.map((place) => [place.id, t(place.name)]));
    const rows = chosen.map((id) => {
      const name = esc(named.get(id) ?? t("{name} (not found)", { name: id }));
      const already = first.includes(id) ? `<small>${t("Gets every alert at once already.")}</small>` : "";
      return `<div class="set place"><div><b>${name}</b>${already}<small role="status" data-test="${esc(id)}">${esc(this._tested(id))}</small></div><input type="hidden" name="${field}" value="${esc(id)}">
        <button class="btn" type="button" data-do="test-notify" data-id="${esc(id)}" aria-label="${t("Send a test")}: ${name}">${t("Send a test")}</button><button class="menu" type="button" data-do="${remove}" data-id="${esc(id)}" aria-label="${t("Remove")}: ${name}" title="${t("Remove")}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button></div>`;
    });
    const left = all.filter((place) => !chosen.includes(place.id) && !first.includes(place.id));
    const add = left.length ? `<div class="set one"><select class="field" name="${add_field}" aria-label="${t("Add a place…")}"><option value="" hidden>${t("Add a place…")}</option>${left.map((place) => `<option value="${esc(place.id)}">${esc(t(place.name))}</option>`).join("")}</select></div>` : "";
    return rows.join("") + add;
  }

  /**
   * The second places: they get an alert that cannot wait as well, when nobody reacts to it. The minutes are only
   * there once a place is chosen, and nothing can be sent on while nobody gets the alert first.
   */
  _second(chosen, first, minutes) {
    const about = first.length || !chosen.length ? t("An alert about a device that must stay on goes to these places too when nobody reacts to it. Once for each outage, and never for a warning such as a low battery.") : t("Nobody gets the alert first, so nothing is sent on. Choose a place above.");
    const after = chosen.length ? `<div class="set"><div><label for="second-minutes"><b>${t("Send it on after")}</b></label><small>${t("A reaction is “{seen}”, “{working}”, “{off}”, or Ignore in Repairs.", { seen: t("I am on it"), working: t("Working on it"), off: t("It is off on purpose") })}</small></div>
        <span class="unit"><input class="field" id="second-minutes" name="escalate_minutes" type="number" inputmode="numeric" step="1" min="5" max="240" required value="${esc(minutes)}"> ${t("min")}</span></div>` : "";
    return `<div class="set one"><div><b>${t("When nobody reacts")}</b><small>${about}</small></div></div>${after}${this._places(chosen, "escalate_to", "add_second", "second-remove", first)}`;
  }

  _secondChosen() {
    return [...this._main.querySelectorAll("[name=escalate_to]")].map((place) => place.value);
  }

  /** Draw the second places again, with the minutes as they are filled in. */
  _chooseSecond(chosen, focus = true) {
    const second = this._main.querySelector("#second");
    if (!second) return;
    second.innerHTML = this._second(chosen, this._notifyChosen(), second.querySelector("[name=escalate_minutes]")?.value ?? this._data.escalate_minutes);
    this._countChanges();
    if (focus) (second.querySelector("select") || [...second.querySelectorAll("button")].at(-1))?.focus({ preventScroll: true });
  }

  /** A place is added or removed. Not saved yet, as every setting on the page. */
  _choosePlaces(chosen) {
    const places = this._main.querySelector("#places");
    places.innerHTML = this._places(chosen);
    // Which of them get every alert already is told there.
    this._chooseSecond(this._secondChosen(), false);
    this._countChanges();
    // What was pressed is gone or has moved: the field to add one, or else the last place.
    (places.querySelector("select") || [...places.querySelectorAll("button")].at(-1))?.focus({ preventScroll: true });
  }

  /** To a section of Settings. The keyboard goes there too. */
  _jump(id) {
    const section = this._main.querySelector(`#${CSS.escape(id)}`);
    if (!section) return;
    // Below the list when that is a row above the page.
    const [page, nav] = [this._main.parentElement, this._main.querySelector(".sections nav").getBoundingClientRect()];
    const above = nav.right > section.getBoundingClientRect().left ? nav.height : 0;
    page.scrollTop += section.getBoundingClientRect().top - page.getBoundingClientRect().top - above - 16;
    (section.querySelector(":scope > summary") || section).focus({ preventScroll: true });
    // The last ones cannot come to the top: the one that was chosen is marked for as long as the page stays there.
    this._jumped = { id, top: page.scrollTop };
    this._markSection();
  }

  /** Marks the section that is at the top of the page, in the list beside it. */
  _markSection(resized = false) {
    const nav = this._tab === "settings" && this._main.querySelector(".sections nav");
    if (!nav) return;
    const page = this._main.parentElement;
    if (this._jumped && Math.abs(page.scrollTop - this._jumped.top) > 2) this._jumped = null;
    const buttons = [...nav.children];
    const from = page.getBoundingClientRect().top + 90;
    const reached = buttons.filter((button) => this._main.querySelector(`#${button.dataset.id}`)?.getBoundingClientRect().top <= from).at(-1) || buttons[0];
    const end = page.scrollTop > 0 && page.scrollTop + page.clientHeight >= page.scrollHeight - 2;
    const at = buttons.find((button) => button.dataset.id === this._jumped?.id) || (end ? buttons.at(-1) : reached);
    if (at.hasAttribute("aria-current") && !resized) return;
    for (const button of buttons) button.toggleAttribute("aria-current", button === at);
    at.setAttribute("aria-current", "true");
    // On a narrow page the list is a row that scrolls by itself: the marked one is brought into view.
    const [row, box] = [nav.getBoundingClientRect(), at.getBoundingClientRect()];
    if (box.left < row.left || box.right > row.right) nav.scrollLeft += box.left - row.left - (row.width - box.width) / 2;
    if (box.top < row.top || box.bottom > row.bottom) nav.scrollTop += box.top - row.top - (row.height - box.height) / 2;
  }

  /**
   * Who sees the panel: every user of Home Assistant. An administrator sees everything; a user sees nothing,
   * or may look. Not there with an Off Duty from before it, until Home Assistant has restarted.
   */
  _who() {
    const users = this._users;
    if (!users) return `<div id="who"><div class="empty" role="status">${this._usersError ? esc(t(this._usersError)) : t("Loading…")}</div></div>`;
    const chosen = new Set(this._data.readers || []);
    const row = (user) => {
      const name = user.name || t("No name");
      const what = user.admin
        ? `<span class="sub">${t("Everything")}</span>`
        : `<select class="field" name="reader" data-user="${esc(user.id)}" aria-label="${esc(t("What {name} sees", { name }))}"><option value="" ${chosen.has(user.id) ? "" : "selected"}>${t("Not shown")}</option><option value="look" ${chosen.has(user.id) ? "selected" : ""}>${t("Can look")}</option></select>`;
      return `<div class="set"><div><b>${esc(name)}</b><small>${user.admin ? t("Administrator") : t("User")}</small></div>${what}</div>`;
    };
    const none = users.some((user) => !user.admin) ? "" : `<div class="set"><small>${t("There is nobody else. Add a user in Home Assistant's settings, under People.")}</small></div>`;
    return `<div id="who" data-loaded>${users.map(row).join("")}${none}
      <div class="set"><small>${t("Somebody who can look sees the overview, the timeline and the log, and can change nothing.")} ${t("While anybody can look, Off Duty is in the sidebar of every user. Only the ones chosen here see what is in it: everybody else reads that they have no access.")}</small></div></div>`;
  }

  /** Asked for each time Settings opens: users come and go. What somebody is choosing is not drawn over. */
  async _loadUsers() {
    if (!this._data?.role || this._onlyLooks()) return;
    let users;
    try {
      users = await this._hass.callWS({ type: "off_duty/users" });
      this._usersError = "";
    } catch (err) {
      if (this._users) return;
      this._usersError = problem(err);
    }
    const same = users && JSON.stringify(users) === JSON.stringify(this._users);
    if (users) this._users = users;
    const who = this._tab === "settings" && this._main.querySelector("#who");
    if (!who || (same && who.hasAttribute("data-loaded"))) return;
    who.outerHTML = this._who();
    this._countChanges();
    if (this._scrollBack) this.shadowRoot.querySelector(".scroll").scrollTop = this._scrollBack;
    this._scrollBack = 0;
  }

  /** The saved users who may look, of the ones the list shows: one that was deleted is no change to save. */
  _readersSaved() {
    return (this._data.readers || []).filter((id) => this._users?.some((user) => user.id === id && !user.admin));
  }

  /** Export and import: every rule and the settings as one file. */
  _fileRows() {
    const rules = this._data.devices.filter((d) => !d.from).length + (this._data.groups?.length || 0);
    const icon = (name) => `<ha-icon aria-hidden="true" icon="mdi:${name}"></ha-icon>`;
    return `<div class="set"><div><b>${t("Export")}</b><small>${tn(rules, "Your {n} rule and the settings, as a JSON file.", "All {n} rules and the settings, as a JSON file.")} ${t("Devices are named, so the file reads well.")}</small>
        <small>${t("The file names the entities, addresses and templates of your rules: read it before you post it anywhere. Where alerts are sent is left out.")}</small></div>
        <button class="btn soft" type="button" data-do="export">${icon("download")} ${t("Export")}</button></div>
      <div class="set"><div><b>${t("Import")}</b><small>${t("You see what will change before anything is saved.")}</small></div>
        <button class="btn soft" type="button" data-do="import">${icon("upload")} ${t("Import")}</button></div>`;
  }

  /* What conflicts.py finds, when somebody asks. Kept while the panel is open, so that the rules can be gone through one by one. */

  _checkRows() {
    return `<div class="set"><div><b>${t("Rules that do nothing")}</b><small>${t("Looks 12 months ahead for rules that never hold or always do, waits that are never over, a rule that repeats the one it follows, and automations that switch a plug against a rule.")}</small>
        <small>${t("It only says what is certain. A rule it says nothing about can still be different from what you meant.")}</small></div>
        <button class="btn" type="button" data-do="check-rules">${t("Check now")}</button></div>
      <div class="set one" ${this._checkSaid() ? "" : "hidden"}><small id="check-said" role="status">${esc(this._checkSaid())}</small></div>
      <div id="findings">${this._findings()}</div>`;
  }

  /** The rule something was found about, or nothing when it is gone. */
  _ruleNow(kind, id) {
    const one = kind === "device" ? this._data.devices.find((d) => d.id === id) : this._data.groups.find((g) => g.kind === kind && g.id === id);
    return one?.rule;
  }

  /** What was found and still is about the rules of now: a rule that was changed since may be right, so nothing is said about it. */
  _foundNow() {
    const { findings, asked } = this._checked;
    const same = (kind, id) => {
      const rule = this._ruleNow(kind, id);
      return !!rule && JSON.stringify(rule) === asked.get(`${kind}:${id}`);
    };
    return findings.filter((f) => CONFLICTS[f.key] && same(f.for, f.id) && (!f.device || same("device", f.device)));
  }

  _checkSaid() {
    if (this._checkingRules) return t("Checking…");
    if (this._checkFailed) return this._checkFailed;
    if (!this._checked) return "";
    const { at, rules, skipped, findings } = this._checked;
    const now = this._foundNow().length;
    return [
      t("Checked {when}.", { when: this._when(at) }),
      findings.length ? (now ? t("Found: {n}.", { n: formatNumber(now) }) : "") : t("Nothing found."),
      now < findings.length ? t("A rule was changed since then: check again to see whether it is right now.") : "",
      t("Rules looked at: {n}.", { n: formatNumber(rules) }),
      skipped ? t("Left out, because they are on trial, have no devices or have a problem the overview shows: {n}.", { n: formatNumber(skipped) }) : "",
    ].filter(Boolean).join(" ");
  }

  _findings() {
    if (!this._checked || this._checkingRules || this._checkFailed) return "";
    const all = this._foundNow();
    const shown = this._allFindings ? all : all.slice(0, FINDINGS_SHOWN);
    const row = (f) => {
      const device = f.for === "device";
      const key = device ? f.id : `${f.for}:${f.id}`;
      const title = device ? this._watchedName(f.id) : this._groupTitle(this._data.groups.find((g) => g.kind === f.for && g.id === f.id));
      const said = t(CONFLICTS[f.key], {
        entity: f.entity ? this._entityName(f.entity) : "",
        name: f.device ? this._watchedName(f.device) : "",
        automation: f.automation || "",
        time: f.minutes === undefined ? (f.time ? this._clock(f.time) : "") : this._duration(f.minutes),
      });
      const button = f.hint ? t("Edit") : t("Fix rule");
      return `<div class="set outage"><div><b>${esc(title)}</b><small class="found">${esc(said)}</small><small>${esc(this._versionSaid(this._ruleNow(f.for, f.id)))}</small></div>
        <button class="btn" type="button" data-do="${device ? "edit" : "group-edit"}" data-id="${esc(key)}" aria-label="${button}: ${esc(title)}">${button}</button></div>`;
    };
    const wrong = shown.filter((f) => !f.hint);
    const hints = shown.filter((f) => f.hint);
    const part = (title, more, list) => (list.length ? `<div class="set one"><div><b>${title}</b><small>${more}</small></div></div>${list.map(row).join("")}` : "");
    return `${part(t("Not right"), t("These rules cannot do what they are for."), wrong)}${part(t("Worth a look"), t("These can be just as you want them."), hints)}${
      all.length > shown.length ? `<div class="set one"><div><button class="btn" type="button" data-do="all-findings">${t("Show all {n}", { n: formatNumber(all.length) })}</button></div></div>` : ""}`;
  }

  /** Only what changed: this is a place that is read out, and somebody may be on one of its buttons. */
  _drawCheck() {
    const said = this._main.querySelector("#check-said");
    if (!said) return;
    const text = this._checkSaid();
    if (said.textContent !== text) said.textContent = text;
    said.parentElement.hidden = !text;
    const box = this._main.querySelector("#findings");
    const html = this._findings();
    if (this._findingsDrawn === html && box.children.length) return;
    this._findingsDrawn = html;
    box.innerHTML = html;
  }

  async _checkRules() {
    if (this._checkingRules) return;
    this._checkingRules = true;
    this._checkFailed = "";
    this._allFindings = false;
    this._drawCheck();
    const asked = new Map([...this._data.devices.map((d) => [`device:${d.id}`, d.rule]), ...this._data.groups.map((g) => [`${g.kind}:${g.id}`, g.rule])].map(([key, rule]) => [key, JSON.stringify(rule)]));
    try {
      this._checked = { ...(await this._hass.callWS({ type: "off_duty/check" })), asked };
    } catch (err) {
      this._checked = null;
      this._checkFailed = t(CHECK_FAILED[err?.code] || problem(err));
    }
    this._checkingRules = false;
    this._drawCheck();
  }

  /* What hangs on what (dependencies.py), when somebody asks. Kept while the panel is open, and asked for again when a rule changed. */

  _mapRows() {
    return `<div class="set"><div><b>${t("Before you remove something")}</b><small>${t("Every plug, hub, person, calendar and device your rules use, and which rules those are. The most used first.")}</small></div>
        <button class="btn" type="button" data-do="map">${t("Show")}</button></div>
      <div class="set one" ${this._mapSaid() ? "" : "hidden"}><small id="map-said" role="status">${esc(this._mapSaid())}</small></div>
      <div class="set one" ${this._mapLong() ? "" : "hidden"}><input class="field search" id="map-find" type="search" placeholder="${t("Search…")}" aria-label="${t("What your rules need")}: ${t("Search…")}" value="${esc(this._mapFind)}" autocomplete="off" autocorrect="off" spellcheck="false"></div>
      <div id="map" class="needs">${this._mapHtml()}</div>`;
  }

  /** The rules and the settings the map is about: with others than these it is asked for again. */
  _mapOf() {
    const { devices, groups, public_holidays, internet, holiday_auto: { away, calendar, persons } = {} } = this._data;
    const modes = this._modes().map(({ id, name, auto }) => [id, name, auto?.away, auto?.persons, auto?.zone, auto?.calendar]);
    return JSON.stringify([devices.map((d) => [d.id, d.rule, d.from]), groups.map((g) => [g.kind, g.id, g.name, g.rule]), public_holidays?.from, internet?.entity, away, calendar, persons, modes]);
  }

  /** Whether there is a search field. It stays while there is a word in it: the list would be narrowed and nobody could see why. */
  _mapLong() {
    return Boolean(this._map && (this._map.things.length > NEEDS_SHOWN || this._mapFind));
  }

  _mapSaid() {
    if (this._mapAsking && !this._map) return t("Loading…");
    if (this._mapFailed) return this._mapFailed;
    if (!this._map) return "";
    const found = this._mapFound().length;
    return [
      !this._map.things.length ? t("Your rules use nothing else in Home Assistant.") : this._mapFind.trim() ? (found ? t("Found: {n}.", { n: formatNumber(found) }) : t("Nothing matches.")) : "",
      this._map.templates ? t("Rules with a template: {n}. What a template reads is not in this list.", { n: formatNumber(this._map.templates) }) : "",
    ].filter(Boolean).join(" ");
  }

  /** What it is called, and under that the room of a device or the id of an entity: two plugs can have one name. */
  _needName({ kind, id, name, gone }) {
    if (kind === "entry") return [name, t("Integration")];
    if (kind === "label" || kind === "area") return [this._groupTitle({ kind, name }), ""];
    if (kind === "entity") return gone ? [t("{name} (not found)", { name: id }), ""] : [this._entityName(id), this._entityName(id) === id ? "" : id];
    return gone ? [t("Device not found"), id] : [this._watchedName(id), this._area(id)];
  }

  /** What one of its users has it for. */
  _needSaid(use, user) {
    const named = (label) => (use.entity ? `${label}: ${this._entityName(use.entity)}` : label);
    const through = use.through && (use.through.includes(".") ? this._entityName(use.through) : this._watchedName(use.through));
    switch (use.use) {
      case "via":
        return through ? t("{name} is connected through it", { name: through }) : t("Connected through it");
      case "integration":
        return through ? t("{name} belongs to it", { name: through }) : t("Belongs to it");
      case "source":
        return t("Has its rule from here");
      case "condition":
      case "public_holidays": {
        // Changed a moment ago: the new answer is on its way.
        const condition = user && everything(user)[use.index];
        if (!condition) return "";
        // An exception by itself reads as the opposite: "during events of Films" is when the device stays on duty.
        return use.index < leaves(user).length ? upper(this._condition(condition)) : this._rule(user);
      }
    }
    const label = user && this._ruleSettings(user, false).find(({ what }) => what === use.use)?.label;
    if (!label) return "";
    return [named(label), use.use === "wake_switch" && user.event_switch ? t("Turned on for an event") : ""].filter(Boolean).join(" · ");
  }

  /** Who uses it, each once with everything it uses it for: { title, said, icon, what, id }. */
  _needUsers(thing) {
    const users = new Map();
    for (const use of thing.uses) {
      const key = `${use.for}:${use.id}`;
      if (!users.has(key)) users.set(key, this._needUser(use));
      const user = users.get(key);
      const said = use.for === "setting" || use.for === "mode" ? "" : this._needSaid(use, this._ruleNow(use.for, use.id));
      if (said) user.said.add(said);
    }
    return [...users.values()].map((user) => ({ ...user, said: [...user.said].join(" · ") }));
  }

  _needUser({ for: kind, id }) {
    if (kind === "device") return { title: this._watchedName(id), said: new Set(), icon: this._icon(id), what: "device", id };
    if (kind === "setting") {
      const [title, what, to] = { public_holidays_from: [t("Public holidays"), "jump", "s-public"], internet_entity: [t("Sensor for the internet"), "jump", "s-must"] }[id] || [t("Holiday mode"), "holiday", ""];
      return { title, said: new Set([id.startsWith("holiday") ? t("Start by itself") : t("Settings")]), icon: "mdi:cog", what, id: to };
    }
    if (kind === "mode") {
      const mode = this._modes().find((one) => one.id === id);
      return { title: mode?.name || "", said: new Set([t("Start by itself")]), icon: mode?.icon || "mdi:tune-variant", what: "mode", id };
    }
    const group = this._data.groups.find((g) => g.kind === kind && g.id === id);
    return { title: group ? this._groupTitle(group) : t("Label or room not found"), said: new Set(), icon: NEED_ICONS[kind], what: "group-edit", id: `${kind}:${id}` };
  }

  /** The things with their names and their users, as far as they have the words somebody looks for. */
  _mapFound() {
    const words = plain(this._mapFind).split(/\s+/).filter(Boolean);
    return this._map.things.map((thing) => {
      const [title, about] = this._needName(thing);
      return { ...thing, title, about, users: this._needUsers(thing) };
    }).filter((thing) => {
      const text = plain([thing.title, thing.about, thing.id, ...thing.uses.map((use) => use.entity || ""), ...thing.users.map((user) => user.title)].join(" "));
      return words.every((word) => text.includes(word));
    });
  }

  _mapHtml() {
    if (!this._map || this._mapFailed) return "";
    const found = this._mapFound();
    // Something a rule names comes first, also when it is a hub for others.
    const behind = (thing) => thing.uses.every((use) => use.use === "via" || use.use === "integration");
    const row = (user) => `<div class="row"><button class="open" type="button" data-do="${user.what}" data-id="${esc(user.id)}"><span class="ico"><ha-icon aria-hidden="true" icon="${user.icon}"></ha-icon></span><span><b>${esc(user.title)}</b><small>${esc(user.said)}</small></span></button></div>`;
    const one = (thing) => {
      const fold = `find-map-${thing.kind}:${thing.id}`;
      const icon = thing.kind === "device" ? this._icon(thing.id) : NEED_ICONS[thing.kind === "entity" ? thing.id.split(".")[0] : thing.kind] || "mdi:shape-outline";
      return `<details class="counted" data-fold="${esc(fold)}" ${this._folds[fold] ? "open" : ""}><summary><span class="ico"><ha-icon aria-hidden="true" icon="${icon}"></ha-icon></span><span class="need"><b>${esc(thing.title)}</b>${thing.about ? `<small>${esc(thing.about)}</small>` : ""}</span><span class="count">${formatNumber(thing.users.length)}</span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>${thing.users.map(row).join("")}</details>`;
    };
    const part = (id, title, more, list) => {
      if (!list.length) return "";
      const shown = this._mapAll.has(id) ? list : list.slice(0, NEEDS_SHOWN);
      return `<div data-needs="${id}"><div class="set one"><div><b>${title}</b><small>${more}</small></div></div>${shown.map(one).join("")}${
        list.length > shown.length ? `<div class="set one"><div><button class="btn" type="button" data-do="map-all" data-id="${id}">${t("Show all {n}", { n: formatNumber(list.length) })}</button></div></div>` : ""}</div>`;
    };
    return `${part("named", t("Used by a rule"), t("Without one of these, the rules under it no longer do what you meant."), found.filter((thing) => !behind(thing)))}${
      part("behind", t("Hubs and integrations"), t("No rule names these, but the devices need them. An integration is only here when two or more need it."), found.filter(behind))}`;
  }

  /** Only what changed: somebody may be typing in the field, or be on one of the buttons. */
  _drawMap() {
    const said = this._main.querySelector("#map-said");
    if (!said) return;
    const text = this._mapSaid();
    if (said.textContent !== text) said.textContent = text;
    said.parentElement.hidden = !text;
    this._main.querySelector("#map-find").parentElement.hidden = !this._mapLong();
    const box = this._main.querySelector("#map");
    const html = this._mapHtml();
    // Which of them somebody opened is on the page already.
    const drawn = html.replaceAll(" open>", " >");
    if (this._mapDrawn === drawn && box.children.length) return;
    this._mapDrawn = drawn;
    const focused = box.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement : null;
    const fold = focused?.closest("[data-fold]")?.dataset.fold;
    const { do: what, id } = focused?.dataset || {};
    box.innerHTML = html;
    if (!focused) return;
    const now = fold && box.querySelector(`[data-fold="${CSS.escape(fold)}"]`);
    ((what && (now || box).querySelector(`[data-do="${what}"][data-id="${CSS.escape(id)}"]`)) || now?.querySelector("summary") || this._main.querySelector("[data-do=map]")).focus({ preventScroll: true });
  }

  /** A rule or a setting was changed since: the same question again, without a word. */
  _mapAgain() {
    if (this._map && !this._mapAsking && this._map.of !== this._mapOf()) this._askMap(true);
  }

  async _askMap(quiet = false) {
    // Pressed while it is asked for again without a word: then somebody waits for the answer, or for what went wrong.
    if (!quiet) this._mapWaits = true;
    if (this._mapAsking) return;
    this._mapAsking = true;
    if (!quiet) this._mapFailed = "";
    this._drawMap();
    const of = this._mapOf();
    try {
      this._map = { ...(await this._hass.callWS({ type: "off_duty/dependencies" })), of };
      this._mapFailed = "";
    } catch (err) {
      // Off Duty reloads after a change of a rule: the update that says it is back asks again.
      if (this._mapWaits) {
        this._map = null;
        this._mapFailed = t(problem(err));
      }
    }
    this._mapAsking = this._mapWaits = false;
    this._drawMap();
  }

  /** Give somebody a file that is made here, in the browser. */
  _saveFile(name, text, type) {
    const url = URL.createObjectURL(new Blob([text], { type }));
    const link = Object.assign(document.createElement("a"), { href: url, download: name, hidden: true });
    this.shadowRoot.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  async _export() {
    const file = await this._hass.callWS({ type: "off_duty/export" });
    const zone = this._hass.locale?.time_zone === "server" ? this._hass.config?.time_zone : undefined;
    this._saveFile(`off-duty-rules-${stamp(new Date(), zone).local.slice(0, 10)}.json`, `${JSON.stringify(file, null, 2)}\n`, "application/json");
  }

  /**
   * A file was chosen. It is read here and sent as the text it is: the server decides what it is worth, and
   * says what importing it would do. Nothing is saved before somebody has seen that.
   */
  async _chosenFile() {
    const file = this._upload.files[0];
    // So that the same file can be chosen again.
    this._upload.value = "";
    if (!file) return;
    try {
      // A character is at most three bytes: a file larger than this is too long whatever is in it.
      const text = file.size > MAX_IMPORT * 3 ? null : await file.text();
      if (text === null || text.length > MAX_IMPORT) throw new Error("That file is too big to be a file of Off Duty rules.");
      const found = await this._hass.callWS({ type: "off_duty/import/check", text });
      this._import = { name: file.name, text, ...found };
    } catch (err) {
      this._open(`<h2 id="title" tabindex="-1">${t("This file cannot be imported")}</h2>
        <div class="body"><p><b>${esc(file.name)}</b></p><p role="alert">${esc(t(problem(err)))}</p></div>
        <div class="acts"><span class="gap"></span><button class="btn fill" type="button" data-do="close">${t("Close")}</button></div>`);
      return;
    }
    this._askImport();
  }

  /**
   * Which tick of the import dialog a rule of the file is under. One that would switch something, or change
   * what guards a device that must stay on, comes before every other kind: it is never ticked by itself.
   */
  _importPart(item) {
    // Those are not rules: one line for all of them.
    if (item.kind === "mode") return item.status === "new" || item.status === "replace" ? "modes" : "nomodes";
    if (item.status === "same") return "same";
    if (item.status === "refused") return "refused";
    if (item.status !== "new" && item.status !== "replace") return "notfound";
    if (item.acts?.length || item.stay_on) return "acts";
    if (item.template) return "template";
    if (item.missing?.length) return "missing";
    return item.kind === "device" ? "found" : "groups";
  }

  /** An entity by its name here and its id: the name alone could be the name of something else. */
  _entityBoth(id) {
    const name = this._entityName(id);
    return name === id ? id : `${name} (${id})`;
  }

  /** Everything somebody has to know about a rule of the file before ticking it: each as a part of a sentence. */
  _importNotes(item) {
    const notes = [];
    for (const act of item.acts || []) {
      if (act.what === "turn_on") notes.push(t(act.when === "always" ? N("would switch {entity} on again whenever it is off") : N("would switch {entity} on again after an outage"), { entity: this._entityBoth(act.entity) }));
      else if (act.what === "wake_switch") notes.push(t("would turn {entity} on when somebody wakes the device", { entity: this._entityBoth(act.entity) }));
      else if (act.what === "event_switch") notes.push(t("would turn {entity} on by itself for an event in the calendar", { entity: this._entityBoth(act.entity) }));
      else if (act.what === "wake_lan") notes.push(t("would start the device over the network"));
      else if (act.what === "spare") notes.push(t("would turn {entity} on when the device is gone", { entity: this._entityBoth(act.entity) }));
      else if (act.what === "run_before") notes.push(t("would start {entity} when the device goes off duty", { entity: this._entityBoth(act.entity) }));
      else if (act.what === "run_after") notes.push(t("would start {entity} when the device is back", { entity: this._entityBoth(act.entity) }));
      else if (act.what === "stop_app") notes.push(t("would stop the app {name} while the device is off duty", { name: act.app }));
      else if (act.what === "checklist") notes.push(t("would put items on {entity}", { entity: this._entityBoth(act.entity) }));
      else if (act.what === "automations") notes.push(tn(act.entities.length, "would switch off the automation {names} while it is off duty", "would switch off the automations {names} while it is off duty", { names: act.entities.map((id) => this._entityBoth(id)).join(", ") }));
      else if (act.what === "whole_integration") notes.push(tn(act.count, "would unload the whole integration with {n} more device", "would unload the whole integration with {n} more devices"));
      else if (act.what === "unloads") notes.push(t("would unload its integration: today it is only marked"));
      else if (act.what === "trial") notes.push(t("would end its trial: today it unloads nothing"));
      else if (act.what === "stay_on" && !item.stay_on) notes.push(t("changes a rule of a device that must stay on"));
    }
    if (item.stay_on) notes.push(t("would let Off Duty take it off duty: today it must stay on"));
    if (item.template) notes.push(t("contains a template"));
    // The file never says where those come from: that is a setting of the house it was made in.
    if (JSON.stringify(item.rule || {}).includes('"public_holidays":') && !this._publicFrom()) notes.push(t("asks about public holidays: choose in Settings where those come from"));
    if (item.missing?.length) notes.push(t("reads {entities}, which is not here", { entities: item.missing.join(", ") }));
    return notes;
  }

  /** Why a rule of the file cannot be imported, as the server said it. */
  _importWhy(item) {
    if (item.problem === "invalid") return t("it is not a rule Off Duty knows");
    const { entity, error } = item.about || {};
    return t(item.message, { error: visible(error), name: visible(item.about?.name || item.name), entity: entity?.includes(".") ? this._entityName(entity) : entity });
  }

  /** A setting of the file as a line to read: its name, what it is today and what the file would make it. */
  _importSetting({ key, old, new: wanted }) {
    const value = (v) => {
      if (typeof v === "boolean") return v ? t("on") : t("off");
      if (typeof v === "number") return SETTING_UNITS[key] ? `${formatNumber(v)} ${t(SETTING_UNITS[key])}` : formatNumber(v);
      if (key === "summary_day" && WEEKDAYS.includes(v)) return new Intl.DateTimeFormat(this._locale(), { weekday: "long", timeZone: "UTC" }).format(Date.UTC(2024, 0, 1 + WEEKDAYS.indexOf(v)));
      return visible(v ?? "");
    };
    return `${(SETTING_NAMES[key] || [key]).map((part) => t(part)).join(": ")}: ${value(old)} → ${value(wanted)}`;
  }

  _askImport() {
    const { name, exported, items, settings } = this._import;
    const parts = {};
    for (const item of items) (parts[this._importPart(item)] ||= []).push(item);
    const of = (part) => parts[part] || [];
    // A long list of names would push the buttons off the page.
    const some = (texts, most = 6) => (texts.length > most ? t("{names} and {n} more", { names: texts.slice(0, most - 1).join(", "), n: texts.length - most + 1 }) : texts.join(", "));
    // A name may be one of the file.
    const called = (item) => visible(item.name);
    const names = (part) => some(of(part).map(called));
    // With everything else there is to know about each: a rule with a template may read something that is not here as well.
    const noted = (part, most) => some(of(part).map((item) => { const notes = this._importNotes(item).slice(1); return notes.length ? `${called(item)} (${notes.join("; ")})` : called(item); }), most);
    const row = (part, ticked, title, help, off = false) =>
      of(part).length ? `<label class="${Array.isArray(help) ? "long" : ""}"><input type="checkbox" name="part" value="${part}" ${ticked ? "checked" : ""} ${off ? "disabled" : ""}><span><b>${esc(title)}</b>${[help].flat().map((line) => `<small>${esc(line)}</small>`).join("")}</span></label>` : "";
    const news = (part) => t("{new} new, {replace} replace a rule of today", { new: of(part).filter((i) => i.status === "new").length, replace: of(part).filter((i) => i.status === "replace").length });
    const when = Number.isNaN(Date.parse(exported)) ? "" : this._date(new Date(exported).toISOString().slice(0, 10));
    const rules = items.filter((item) => item.kind !== "mode").length;
    const wanted = items.filter((item) => item.kind !== "mode" && (item.status === "new" || item.status === "replace"));
    // Each mode with what it would do, also the ones that stay out, with why.
    const modes = [...of("modes"), ...of("nomodes")].map((item) => {
      const { does, devices, without, by_hand } = item.mode || {};
      const why = item.status === "same" ? t("the same here already") : item.problem === "mode_no_devices" ? t("none of its devices can be in a mode here") : item.status === "refused" ? lower(this._importWhy(item)) : item.mode ? "" : t("left out");
      return `${called(item)}: ${item.mode ? [lower(this._modeDoes({ does, devices })), item.status === "replace" && t("replaces the one here"), without && tn(without, "{n} device of the file left out", "{n} devices of the file left out"), by_hand && t("when it starts by itself is not in the file")].filter(Boolean).join("; ") : why}`;
    });
    // What the rules of the file use that is not here yet, with the name it gets when another one has that name.
    const brings = [...new Map(wanted.flatMap((item) => item.brings || []).map((one) => [one.name, one.as ? t("{name} (here: {new})", { name: visible(one.name), new: visible(one.as) }) : visible(one.name)])).values()];
    const n = (part) => of(part).length;
    // Each rule that does more, with all of what it would do. Not more lines than somebody reads.
    const most = 12;
    const acts = of("acts").slice(0, n("acts") > most ? most - 1 : most).map((item) => `${called(item)}: ${this._importNotes(item).join("; ")}`);
    if (n("acts") > acts.length) acts.push(tn(n("acts") - acts.length, "and {n} more like these", "and {n} more like these"));
    acts.push(t("Not ticked for you. Tick it only when you want Off Duty to do this."));
    this._open(`<h2 id="title" tabindex="-1">${rules || !modes.length ? tn(rules, "Import {n} rule?", "Import {n} rules?") : tn(modes.length, "Import {n} mode?", "Import {n} modes?")}</h2>
      <div class="body"><p>${esc(when ? t("From {file}, exported {date}.", { file: name, date: when }) : t("From {file}.", { file: name }))} ${t("Rules that are not in the file stay as they are.")}</p>
        ${brings.length ? `<p>${esc(tn(brings.length, "Comes with {n} saved condition: {names}", "Comes with {n} saved conditions: {names}", { names: some(brings) }))}</p>` : ""}
        <div class="holiday">
          ${row("found", true, tn(n("found"), "{n} rule for a device found here", "{n} rules for devices found here"), news("found"))}
          ${row("groups", true, tn(n("groups"), "{n} rule for a label or a room", "{n} rules for labels and rooms"), `${names("groups")}: ${news("groups")}`)}
          ${row("acts", false, tn(n("acts"), "{n} rule that does more than take its device off duty", "{n} rules that do more than take their device off duty"), acts)}
          ${row("missing", false, tn(n("missing"), "{n} rule that reads something that is not here", "{n} rules that read something that is not here"), `${some(of("missing").map((item) => `${called(item)} (${item.missing.join(", ")})`), 3)}. ${t("Off Duty would point them out as rules that cannot work.")}`)}
          ${row("template", false, tn(n("template"), "{n} rule that contains a template: read it", "{n} rules that contain a template: read them"), `${noted("template")}. ${t("Home Assistant runs a template. Import one only when you know what it does.")}`)}
          ${row("notfound", false, tn(n("notfound"), "{n} rule for a device not found", "{n} rules for devices not found"), t("{names}: left out", { names: names("notfound") }), true)}
          ${row("refused", false, tn(n("refused"), "{n} rule that cannot work here", "{n} rules that cannot work here"), t("{names}: left out", { names: some(of("refused").map((item) => `${called(item)} (${this._importWhy(item)})`), 3) }), true)}
          ${row("same", false, tn(n("same"), "{n} rule is the same here already", "{n} rules are the same here already"), names("same"), true)}
          ${modes.length ? `<label class="long"><input type="checkbox" name="part" value="modes" ${of("modes").length ? "checked" : "disabled"}><span><b>${tn(modes.length, "{n} mode", "{n} modes")}</b>${modes.map((line) => `<small>${esc(line)}</small>`).join("")}</span></label>` : ""}
          ${settings.length ? `<label class="long"><input type="checkbox" name="settings"><span><b>${t("The settings too")}</b>${settings.map((change) => `<small>${esc(this._importSetting(change))}</small>`).join("")}<small>${t("Where alerts are sent stays as it is.")}</small></span></label>` : ""}
        </div>
        ${wanted.length ? `<pre class="filecode" tabindex="0" aria-label="${t("The rules of the file")}">${esc(wanted.map((item) => ruleText(item, item.kind === "device" ? t("device") : item.kind === "label" ? t("label") : t("room"))).join("\n"))}</pre>` : ""}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="import-now"></button></div>`);
    const count = () => {
      const chosen = this._readImport();
      const button = this._dialog.querySelector("[data-do=import-now]");
      const rules = chosen.rules.length + chosen.groups.length + (chosen.modes?.length || 0);
      button.textContent = rules || !chosen.settings ? t("Import {n}", { n: rules }) : t("Import the settings");
      button.disabled = !rules && !chosen.settings;
    };
    this._dialog.querySelector(".body").addEventListener("change", count);
    count();
  }

  /** What is ticked in the import dialog: the rules by their place in the file, and whether the settings too. */
  _readImport() {
    const ticked = new Set([...this._dialog.querySelectorAll("[name=part]:checked:not([disabled])")].map((box) => box.value));
    const chosen = this._import.items.filter((item) => ticked.has(this._importPart(item)));
    return {
      rules: chosen.filter((item) => item.kind === "device").map((item) => item.index),
      groups: chosen.filter((item) => !["device", "mode"].includes(item.kind)).map((item) => item.index),
      // Not with an Off Duty from before them, until Home Assistant has restarted: it does not know the word.
      ...(ticked.has("modes") ? { modes: chosen.filter((item) => item.kind === "mode").map((item) => item.index) } : {}),
      settings: Boolean(this._dialog.querySelector("[name=settings]")?.checked),
    };
  }

  /** Do not disturb: on or off, and its two times. Not with an Off Duty from before it. */
  _disturb() {
    const { do_not_disturb, do_not_disturb_from, do_not_disturb_to } = this._data;
    if (do_not_disturb === undefined) return "";
    const time = (name, value, label) => `<input class="field" type="time" name="${name}" required value="${esc(value)}" aria-label="${t("Do not disturb")}: ${label}">`;
    return `<div class="set weekly"><div><label for="disturb"><b>${t("Do not disturb")}</b></label><small>${t("Warnings and other messages wait until the end, then come as one. When a must-stay-on device is gone, or a value of it is wrong or stuck, you are still told at once.")}</small></div>
        <span class="day"><input id="disturb" name="do_not_disturb" type="checkbox" role="switch" ${do_not_disturb ? "checked" : ""}>
          ${time("do_not_disturb_from", do_not_disturb_from, t("From"))} ${t("to")} ${time("do_not_disturb_to", do_not_disturb_to, t("To"))}</span></div>`;
  }

  /** The weekly summary: on or off, its day and time. */
  _weekly() {
    const { summary_day = "sun", summary_time = "18:00" } = this._data;
    const long = new Intl.DateTimeFormat(this._locale(), { weekday: "long", timeZone: "UTC" });
    const days = WEEKDAYS.map((day, i) => `<option value="${day}" ${day === summary_day ? "selected" : ""}>${esc(long.format(Date.UTC(2024, 0, 1 + i)))}</option>`).join("");
    return `<div class="set weekly"><div><label for="summary"><b>${t("Weekly summary")}</b></label><small>${t("To the same phones as the alerts.")}</small></div>
        <span class="day"><input id="summary" name="summary" type="checkbox" role="switch" ${this._data.summary ? "checked" : ""}>
          <select class="field" name="summary_day" aria-label="${t("Day of the week")}">${days}</select>
          <input class="field" type="time" name="summary_time" required value="${esc(summary_time)}" aria-label="${t("Time of day")}"></span></div>
      ${this._weeklyNext()}`;
  }

  /** The part about the weekly summary that is not a setting: when the saved one comes next, and sending it now. */
  _weeklyNext() {
    const { summary, summary_next, notify } = this._data;
    if (!summary) return `<div id="weeknext" hidden></div>`;
    // Sent by hand it goes to the saved places, so the row is about what is saved.
    const next = !notify.length ? t("Nobody gets it yet. Choose a place under Where alerts go.") : summary_next ? t("The next one comes {when}. A week with nothing to tell sends none.", { when: this._when(summary_next) }) : "";
    return `<div class="set" id="weeknext"><small role="status" id="summarised">${esc(next)}</small><button class="btn" type="button" data-do="send-summary">${t("Send now")}</button></div>`;
  }

  /** The settings as they are filled in now. */
  _readSettings() {
    const form = this._main.querySelector("form");
    const number = (name) => form[name].valueAsNumber;
    return {
      boot_delay: number("boot_delay"),
      // Not with an Off Duty from before it, until Home Assistant has restarted.
      ...(form.stagger ? { stagger: number("stagger") } : {}),
      missing_minutes: number("missing_minutes"),
      not_back_minutes: number("not_back_minutes"),
      notify: this._notifyChosen(),
      notify_repeat: number("notify_repeat"),
      ...(this._main.querySelector("#second") ? { escalate_to: this._secondChosen() } : {}),
      ...(form.escalate_minutes ? { escalate_minutes: number("escalate_minutes") } : {}),
      suggestions: form.suggestions.checked,
      show_reason: form.show_reason.checked,
      group_alerts: form.group_alerts.checked,
      // Not with an Off Duty from before it, until Home Assistant has restarted.
      ...(form.alert_buttons ? { alert_buttons: form.alert_buttons.checked } : {}),
      ...(form.power_report ? { power_report: form.power_report.checked } : {}),
      ...(form.holiday_report ? { holiday_report: form.holiday_report.checked } : {}),
      ...(form.battery_forecast ? { battery_forecast: form.battery_forecast.checked } : {}),
      ...(form.season_check ? { season_check: number("season_check") } : {}),
      ...(form.do_not_disturb ? { do_not_disturb: form.do_not_disturb.checked, do_not_disturb_from: form.do_not_disturb_from.value, do_not_disturb_to: form.do_not_disturb_to.value } : {}),
      ...(form.internet_entity ? { internet_entity: form.internet_entity.value } : {}),
      ...(form.public_holidays_from ? { public_holidays_from: form.public_holidays_from.value } : {}),
      ...(form.admins_control ? { admins_control: form.admins_control.value === "admins" } : {}),
      ...(form.ask_to_wake ? { ask_to_wake: form.ask_to_wake.checked } : {}),
      summary: form.summary.checked,
      summary_day: form.summary_day.value,
      summary_time: form.summary_time.value,
      // Not with an Off Duty from before it, until Home Assistant has restarted.
      ...(form.energy_price ? { energy_price: number("energy_price") } : {}),
      // Only when the users are listed: until then nobody chose anything.
      ...(form.querySelector("#who[data-loaded]") ? { readers: [...form.querySelectorAll("[name=reader]")].filter((field) => field.value).map((field) => field.dataset.user) } : {}),
    };
  }

  /** Beside "Who may control it". `asks`: only administrators wake a device, and the others ask. */
  _whoWakes(asks) {
    return asks ? t("Automations keep working.") : t("Everybody can wake a device, and automations keep working.");
  }

  /** Show the save bar while a setting differs from what is saved. */
  _countChanges() {
    const saved = { group_alerts: true, summary: false, summary_day: "sun", summary_time: "18:00", energy_price: this._data.energy?.price ?? 0, public_holidays_from: this._publicFrom(), internet_entity: this._data.internet?.entity || "", ...this._data, suggestions: this._data.suggestions.enabled, readers: this._readersSaved() };
    const same = (a, b) => (Array.isArray(a) ? [...a].sort().join() === [...b].sort().join() : a === b);
    const asks = this._main.querySelector("[data-asks]");
    if (asks) {
      asks.hidden = this._main.querySelector("form").admins_control.value !== "admins";
      this._main.querySelector("#who-wakes").textContent = this._whoWakes(!asks.hidden && asks.querySelector("input").checked);
    }
    const { do_not_disturb: disturb, do_not_disturb_from: from, do_not_disturb_to: to } = this._main.querySelector("form");
    to?.setCustomValidity(disturb.checked && from.value === to.value ? t("Choose two different times.") : "");
    this._unsaved = Object.entries(this._readSettings()).filter(([key, value]) => !same(value, saved[key])).length;
    const bar = this._main.querySelector(".unsaved");
    bar.hidden = !this._unsaved;
    bar.querySelector("[role=status]").textContent = this._unsaved ? t("Not saved yet") : "";
  }

  /** The part of Settings about suggestions that is not a setting. */
  _history() {
    const { enabled, at, ignored, tidy_ignored: places } = this._data.suggestions;
    const items = [...this._data.suggestions.items, ...this._wholes()];
    if (!enabled) return `<div id="history" hidden></div>`;
    const result = this._looking ? t("Looking…") : t(this._lookFailed) || (at ? tn(items.length, "Last looked {when}: {n} suggestion", "Last looked {when}: {n} suggestions", { when: this._when(at) }) : t("Looks for the first time 2 minutes after a start"));
    const busy = this._looking ? "disabled" : "";
    return `<div id="history">
      <div class="set"><div><b>${t("History")}</b><small role="status">${esc(result)}</small></div>
        <button class="btn" type="button" data-do="look" ${busy}>${t("Look now")}</button></div>
      ${ignored || places ? `<div class="set"><div><b>${t("Ignored")}</b><small>${[ignored && tn(ignored, "{n} device left out", "{n} devices left out"), places && tn(places, "{n} room or label left out", "{n} rooms or labels left out")].filter(Boolean).join(" · ")}</small></div><button class="btn" type="button" data-do="unignore" ${busy}>${t("Suggest again")}</button></div>` : ""}</div>`;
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
      this._lookFailed = problem(err);
    }
    this._looking = false;
    draw();
  }

  _tick() {
    this._oldUndos();
    this._say();
    this._freshTemplates();
    this._freshOthers();
    if (this._data && Date.now() >= this._comingDue) this._loadComing();
    // A page that stays open gets its bars again every 5 minutes.
    if (this._tlAt && Date.now() - this._tlAt > 300000 && (this._pageShown() || (this._tab === "timeline" && !this._far() && !this._dialog.open))) this._loadTimeline();
    if (this._tab === "timeline" && this._far() && !this._dialog.open && Date.now() - (this._long[this._reach]?.at || Date.now()) > 300000) this._loadLong();
    const roots = this._pageShown() ? [this._main, this._dialog] : [this._main];
    const all = (which) => roots.flatMap((root) => [...root.querySelectorAll(which)]);
    for (const el of all("[data-until]")) el.textContent = this._countdown(el.dataset.until);
    for (const el of all("[data-back]")) el.textContent = this._untilBack(el.dataset.names, el.dataset.back);
    for (const el of all("[data-answer]")) el.textContent = this._untilAnswer(el.dataset.answer);
    for (const el of all("[data-wait]")) el.textContent = this._waiting(el.dataset.reason, el.dataset.held, el.dataset.wait);
    for (const el of all("[data-try]")) el.textContent = this._trying(el.dataset.done, el.dataset.of, el.dataset.try);
    for (const el of all("[data-wake]")) el.textContent = this._woken(el.dataset.wake, el.dataset.rest);
  }

  /* ---------------------------------------------------------------- several devices at once */

  /**
   * Tick devices in the overview, then change the boot delay of all of them, set them off duty or delete their
   * rules in one go. The boxes are only there while somebody is choosing ("Select" next to the filters, then
   * "Done"), so the list is as calm as ever the rest of the time.
   *
   * What is ticked is kept by device, not by row: an update draws the rows again, and a device may have two
   * (its rule cannot work, and it is on duty). A device that the search hides stays ticked, and the bar says
   * how many are not shown; one that is not watched any more is dropped. Leaving the overview ends it.
   */
  _pickMode(on, draw = true) {
    if (on === this._picking) return;
    const inBar = this._bar.contains(this.shadowRoot.activeElement);
    this._picking = on;
    this._picked.clear();
    this._lastPick = null;
    if (!on) {
      this._bar.hidden = true;
      this._bar.innerHTML = "";
    }
    if (!draw) return;
    this._render();
    // "Done" in the bar is gone with the bar: the focus goes to the button that brings it back.
    if (inBar) this._finder.querySelector("[data-do=pick-mode]")?.focus({ preventScroll: true });
  }

  /** The box of a watched device. A suggestion has a row too, but no rule yet: nothing to tick. */
  _pickBox(device) {
    if (!this._picking || this._inPinned || device.off_duty === undefined) return "";
    return `<label class="choose"><input type="checkbox" data-do="pick" data-id="${esc(device.id)}" aria-label="${t("Select")}: ${esc(this._name(device.id, device.name))}" ${this._picked.has(device.id) ? "checked" : ""}></label>`;
  }

  /** One box for all devices of a list. Of the devices that are shown: the search may have left only some. */
  _everyBox(title) {
    if (!this._picking) return "";
    return `<label class="every"><input type="checkbox" data-do="pick-all" data-id="${esc(title)}" aria-label="${t("Select all")}: ${esc(title)}">${t("Select all")}</label>`;
  }

  /** The boxes somebody can see: not those of a list that is closed, or of a cause whose devices are not shown. */
  _boxes(root) {
    return [...root.querySelectorAll("input[data-do=pick]")].filter((box) => box.getClientRects().length);
  }

  /** A box was ticked or cleared. With Shift: every box from the last one to this one gets the same. */
  _pick(el, range) {
    const boxes = this._boxes(this._main);
    const [from, to] = [boxes.findIndex((box) => box.dataset.id === this._lastPick), boxes.indexOf(el)];
    const ids = range && from >= 0 && to >= 0 ? boxes.slice(Math.min(from, to), Math.max(from, to) + 1).map((box) => box.dataset.id) : [el.dataset.id];
    for (const id of ids) el.checked ? this._picked.add(id) : this._picked.delete(id);
    this._lastPick = el.dataset.id;
    this._drawPicked();
  }

  _pickEvery(el) {
    for (const box of this._boxes(el.closest(".card"))) el.checked ? this._picked.add(box.dataset.id) : this._picked.delete(box.dataset.id);
    this._lastPick = null;
    this._drawPicked();
  }

  /**
   * The boxes and the bar as they are now. The rows are not drawn again for a tick, so the focus stays where
   * it is. The bar is made once and its count is a live region: a screen reader says "3 chosen" as it changes.
   */
  _drawPicked() {
    if (!this._picking) return;
    const picked = this._picked;
    for (const box of this._main.querySelectorAll("input[data-do=pick]")) box.checked = picked.has(box.dataset.id);
    for (const every of this._main.querySelectorAll("input[data-do=pick-all]")) {
      const boxes = this._boxes(every.closest(".card"));
      const n = boxes.filter((box) => box.checked).length;
      every.checked = n > 0 && n === boxes.length;
      every.indeterminate = n > 0 && n < boxes.length;
    }
    const bar = this._bar;
    if (!bar.firstChild) {
      const button = (what, label, kind = "") => `<button class="btn ${kind}" type="button" data-do="several-${what}" data-several>${label}</button>`;
      bar.setAttribute("aria-label", t("Chosen devices"));
      bar.innerHTML = `<span role="status"></span>${button("boot", t("Boot delay…"))}${button("set", t("Set off duty"))}${button("label", t("QR labels"))}${button("remove", t("Stop watching"), "danger")}<button class="btn" type="button" data-do="pick-mode">${t("Done")}</button>`;
    }
    const hidden = [...picked].filter((id) => !this._seen?.ids.has(id)).length;
    const said = picked.size ? [tn(picked.size, "{n} chosen", "{n} chosen"), hidden ? tn(hidden, "{n} not shown", "{n} not shown") : ""].filter(Boolean).join(" · ") : t("Nothing chosen");
    if (bar.firstChild.textContent !== said) bar.firstChild.textContent = said;
    for (const button of bar.querySelectorAll("[data-several]")) button.disabled = !picked.size;
    bar.hidden = false;
  }

  /**
   * The question before something is done with the chosen devices. It names them, the ones the search hides
   * too, and says which are left as they are and why: `SEVERAL` has which devices each change is for.
   */
  _askSeveral(kind) {
    const chosen = this._data.devices.filter((d) => this._picked.has(d.id)).sort(byName);
    const fits = chosen.filter(SEVERAL[kind]);
    const name = (d) => this._name(d.id, d.name);
    const why = (d) => (kind !== "set" && d.from ? this._from(d) : lower(t(isMust(d) ? "Must stay on" : "Off duty")));
    const left = chosen.filter((d) => !SEVERAL[kind](d)).map((d) => `${name(d)} (${why(d)})`);
    const out = left.length ? `<p>${esc(t("Not changed: {names}", { names: left.join(", ") }))}</p>` : "";
    const names = `<p>${esc(fits.map(name).join(", "))}</p>`;
    const n = fits.length;
    const acts = (button) => `<div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>${button}</div>`;
    this._several = fits.map((d) => d.id);
    if (!n) {
      this._open(`<h2 id="title" tabindex="-1">${t("Nothing to change")}</h2><div class="body">${out}</div>
        <div class="acts"><span class="gap"></span><button class="btn fill" type="button" data-do="close">${t("Close")}</button></div>`);
    } else if (kind === "set") this._askSet(fits[0], names + out);
    else if (kind === "boot") {
      // The delay they all have, or an empty field when they differ.
      const delays = new Set(fits.map((d) => d.rule.boot_delay ?? ""));
      this._open(`<h2 id="title" tabindex="-1">${tn(n, "Boot delay of {n} device", "Boot delay of {n} devices")}</h2>
        <div class="body"><div class="set"><div><label for="boots"><b>${t("Boot delay")}</b></label><small>${t("Leave empty for the default, {seconds} s", { seconds: this._data.boot_delay })}</small></div>
          <span class="unit"><input class="field" id="boots" name="boot_delay" type="number" inputmode="numeric" min="0" max="900" step="1" value="${delays.size === 1 ? esc([...delays][0]) : ""}" placeholder="${esc(this._data.boot_delay)}"> ${t("s")}</span></div>${names}${out}</div>
        ${acts(`<button class="btn fill" type="button" data-do="several-boot-save">${t("Save")}</button>`)}`);
    } else {
      // As for one device: what else changes with it.
      const off = fits.filter((d) => d.unloaded).length;
      const followers = this._data.devices.filter((d) => !this._several.includes(d.id) && followed(d.rule).some((id) => this._several.includes(id)));
      const back = fits.filter((d) => this._groupOf(d.id)).length;
      const more = [
        off && tn(off, "{n} of them is off duty now: its integration is set up again.", "{n} of them are off duty now: their integrations are set up again."),
        followers.length && tn(followers.length, "{names} follows one of them. Its rule stops working, and it stays on duty until you change it.", "{n} devices follow one of them: {names}. Their rules stop working, and they stay on duty until you change them.", { names: followers.map(name).join(", ") }),
        back && tn(back, "{n} of them gets the rule of its label or room and stays watched.", "{n} of them get the rule of their label or room and stay watched."),
      ].filter(Boolean);
      this._open(`<h2 id="title" tabindex="-1">${tn(n, "Stop watching {n} device?", "Stop watching {n} devices?")}</h2>
        <div class="body">${names}<p>${tn(n, "Its rule is deleted. The device and its entities stay in Home Assistant.", "Their rules are deleted. The devices and their entities stay in Home Assistant.")}</p>${more.map((text) => `<p>${esc(text)}</p>`).join("")}${out}</div>
        ${acts(`<button class="btn danger" type="button" data-do="several-remove-now">${tn(n, "Stop watching", "Stop watching {n}")}</button>`)}`);
    }
  }

  /* ---------------------------------------------------------------- undo */

  /**
   * After a rule is deleted: a bar that offers to undo it. `key` is what the server gave for it: it keeps the
   * rule, and what it knew about its devices, a little longer than the bar stays.
   *
   * The bar is outside the page, so the update that follows the delete does not draw over it. It sits in a
   * live region (a screen reader says it without the focus moving there), and right after the tabs for the
   * keyboard. A second delete gets a bar of its own under the first: each can be undone by itself.
   */
  _offerUndo(key, text) {
    // An Off Duty from before the undo, until Home Assistant has restarted, gives no key.
    if (!key) return;
    const el = document.createElement("div");
    el.className = "undo";
    el.innerHTML = `<span>${esc(text)}</span><button class="btn" type="button" data-do="undo" data-id="${esc(key)}">${t("Undo")}</button>`;
    this.shadowRoot.querySelector(".undos").append(el);
    this._undos.push({ key, el, at: Date.now(), until: Date.now() + UNDO_MS });
    for (const old of this._undos.slice(0, -UNDO_BARS)) this._dropUndo(old);
  }

  _dropUndo(undo) {
    // The focus does not fall off the page with the bar.
    if (undo.el.contains(this.shadowRoot.activeElement)) this.shadowRoot.querySelector(`#tab-${this._tab}`)?.focus();
    undo.el.remove();
    this._undos = this._undos.filter((other) => other !== undo);
  }

  /** Every second: the bars whose time is up go. One that somebody points at, or has the focus on, waits. */
  _oldUndos() {
    const now = Date.now();
    for (const undo of [...this._undos]) {
      const held = undo.key && now < undo.at + UNDO_HELD_MS && ((matchMedia("(hover: hover)").matches && undo.el.matches(":hover")) || undo.el.contains(this.shadowRoot.activeElement));
      if (now >= undo.until && !held) this._dropUndo(undo);
    }
  }

  async _undo(key) {
    const undo = this._undos.find((other) => other.key === key);
    if (!undo) return;
    const button = undo.el.querySelector("button");
    const focused = this.shadowRoot.activeElement === button;
    button.disabled = true;
    const say = (text, ms) => {
      undo.el.querySelector("span").textContent = text;
      undo.until = Date.now() + ms;
    };
    try {
      await this._hass.callWS({ type: "off_duty/undo", undo: key });
      say(t("Put back as it was"), 3000);
    } catch (err) {
      // Said in the bar, where somebody is looking. Refused: that is final. No connection: the button stays, for another try.
      say(t(problem(err)), 6000);
      if (!err?.code) {
        undo.until = Math.max(undo.until, undo.at + UNDO_MS);
        button.disabled = false;
        return;
      }
    }
    undo.key = null;
    if (focused) this.shadowRoot.querySelector(`#tab-${this._tab}`)?.focus();
    button.remove();
  }

  /* ---------------------------------------------------------------- first time guide */

  /**
   * The first time somebody opens Off Duty: a short walk through, in the dialog. The server says whether this
   * is the first time (`guide`), for the whole installation and not for this browser. An Off Duty from before
   * the guide, until Home Assistant has restarted, says nothing: no guide then.
   */
  _guideIfNew() {
    if (this._onlyLooks() || this._data?.guide !== true || this._guide || this._guideOver || !this._translated || this._dialog.open) return;
    this._openGuide();
  }

  _openGuide() {
    this._guide = { step: 0, items: [], picked: new Set(), looking: false, accepted: 0, days: 0, more: 0 };
    this._guideStep(1);
  }

  _guideClosed() {
    this._guide = null;
    this._guideOver = true;
    // It opened by itself, so there is no button to go back to: the focus goes to the tab of the page behind it.
    if (!this._opener) this.shadowRoot.querySelector(`#tab-${this._tab}`)?.focus();
    this._guideSeen();
  }

  async _guideSeen() {
    this._seenLater = false;
    if (this._onlyLooks()) return;
    try {
      await this._hass.callWS({ type: "off_duty/guide/seen" });
    } catch (err) {
      // Off Duty is reloading, or the connection is gone: the next update says it again. Anything else is final.
      this._seenLater = !err?.code || err.code === "not_loaded";
    }
  }

  /** What the guide offers to tick: the suggestions that go off with a plug, surest first. Those come with a rule. */
  _guideFound() {
    const guide = this._guide;
    const all = this._data?.suggestions.items || [];
    const rank = (d) => SURE.indexOf(this._sure(d)[0]);
    const ready = all.filter((d) => (d.kind === "plug" || (d.kind === "power" && d.watts !== undefined)) && d.entity && rank(d) >= 0);
    guide.items = ready.sort((a, b) => rank(a) - rank(b) || b.matched - a.matched || byName(a, b)).slice(0, GUIDE_FEW);
    // Ticked: the ones without a miss, or nearly. One that fits less often is for somebody to tick.
    guide.picked = new Set(guide.items.filter((d) => rank(d) < 2).map((d) => d.id));
    guide.days = Math.max(0, ...guide.items.map((d) => d.days || 0));
    guide.more = all.length - guide.items.length;
  }

  async _guideStep(step) {
    const guide = this._guide;
    guide.step = step;
    if (step !== 2) return this._guideDraw();
    const { enabled, at } = this._data.suggestions;
    // Off Duty first looks 2 minutes after a start. Somebody who is here sooner does not have to wait for that.
    if (enabled && !at) {
      guide.looking = true;
      this._guideDraw();
      try {
        await this._hass.callWS({ type: "off_duty/suggestions/scan" });
      } catch {
        // No recorder, or no answer: there is nothing to tick, and the guide says so.
      }
      if (this._guide !== guide || guide.step !== 2) return;
      guide.looking = false;
    }
    this._guideFound();
    this._guideDraw();
  }

  _guideDraw() {
    const guide = this._guide;
    const head = (title) => `<h2 id="title" tabindex="-1"><small class="step">${t("Step {n} of {total}", { n: guide.step, total: GUIDE_STEPS })}</small>${title}</h2>`;
    const skip = `<button class="btn" type="button" data-do="close">${t("Skip")}</button>`;
    const next = `<button class="btn fill" type="button" data-do="guide-next">${t("Next")}</button>`;
    const acts = (buttons) => `<div class="acts"><span class="gap"></span>${buttons}</div>`;
    if (guide.step === 1) {
      this._open(`${head(t("Devices you switch off on purpose stop showing as failed"))}
        <div class="body"><p>${t("A TV on a smart plug, a printer you only turn on to print: while they are off, Home Assistant shows their integration as failed and keeps trying to connect.")}</p>
          <p>${t("Off Duty unloads the integration while the device is off on purpose, and sets it up again when the device is back. Nothing is unloaded before a device has a rule.")}</p></div>
        ${acts(skip + next)}`, "guide");
    } else if (guide.step === 2 && guide.looking) {
      this._open(`${head(t("Looking through your history…"))}<div class="body"><p>${t("Off Duty looks for devices that go offline when a plug turns off.")}</p></div>${acts(skip)}`, "guide");
    } else if (guide.step === 2) {
      const n = guide.items.length;
      const more = guide.more > 0 ? `<p>${tn(guide.more, "{n} more suggestion is in the overview, under Suggestions.", "{n} more suggestions are in the overview, under Suggestions.")}</p>` : "";
      if (!n) {
        const why = this._data.suggestions.enabled
          ? t("Off Duty looks through your history once a day. What it finds shows under Suggestions in the overview. You can add a device yourself at any time.")
          : t("Suggestions are turned off in Settings. You can add a device yourself at any time.");
        this._open(`${head(t("No device that goes off with a plug yet"))}<div class="body"><p>${why}</p>${more}</div>${acts(skip + next)}`, "guide");
        return;
      }
      const row = (d) => `<label><input type="checkbox" name="use" value="${esc(d.id)}" ${guide.picked.has(d.id) ? "checked" : ""}><span><b>${esc(this._name(d.id, d.name))}</b><small>${esc(`${this._evidence(d)[0]} · ${t("{matched} of {total} times", d)}`)}</small></span></label>`;
      this._open(`${head(tn(n, "This one goes off with a plug", "These {n} go off with a plug"))}
        <div class="body"><p>${tn(guide.days, "Found in your history of the last day. Tick the ones that are off on purpose, and they stop showing as failed.", "Found in your history of the last {n} days. Tick the ones that are off on purpose, and they stop showing as failed.")}</p>
          <div class="holiday">${guide.items.map(row).join("")}</div>${more}</div>
        ${acts(`${skip}<button class="btn fill" type="button" data-do="guide-use"></button>`)}`, "guide");
      const button = this._dialog.querySelector("[data-do=guide-use]");
      const count = () => {
        guide.picked = new Set([...this._dialog.querySelectorAll("[name=use]:checked")].map((box) => box.value));
        // Nothing ticked: nothing is saved, and the guide goes on.
        button.textContent = guide.picked.size ? tn(guide.picked.size, "Use this one", "Use these {n}") : t("Next");
      };
      this._dialog.querySelector(".body").addEventListener("change", count);
      count();
    } else {
      const n = guide.accepted;
      this._open(`${head(n ? tn(n, "{n} device has a rule now", "{n} devices have a rule now") : t("That is all"))}
        <div class="body">${n ? `<p>${tn(n, "When its plug is off, it is off duty, not failed. Off Duty sets its integration up again when the plug is back on.", "When their plug is off, they are off duty, not failed. Off Duty sets their integration up again when the plug is back on.")}</p>` : ""}
          <p>${t("The overview shows what is off duty and what needs attention. With Add a device, any other device gets a rule.")}</p>
          <p>${t("A rule you delete can be put back for a few seconds. This guide is in Settings if you want it again.")}</p></div>
        ${acts(`<button class="btn fill" type="button" data-do="close">${t("Done")}</button>`)}`, "guide");
    }
  }

  /**
   * Save the rules of the ticked devices: all in one go, so Off Duty reloads once. The server makes each rule
   * from its own suggestion and checks it as it checks a rule of the editor. The guide stays open over the reload.
   */
  async _guideUse(button) {
    const guide = this._guide;
    if (!guide.picked.size) return this._guideStep(3);
    button.disabled = true;
    try {
      const { accepted } = await this._hass.callWS({ type: "off_duty/suggestions/accept", device_id: [...guide.picked] });
      if (this._guide !== guide) return;
      guide.accepted = accepted;
      this._guideStep(3);
    } catch (err) {
      button.disabled = false;
      if (this._guide !== guide) return;
      // The error is about one device: say which, when its text does not.
      const name = err?.translation_placeholders?.name;
      const text = err?.message ? t(err.message, err.translation_placeholders || {}) : "";
      this._fail(name && !err.message.includes("{name}") ? new Error(`${name}: ${text}`) : text ? new Error(text) : err);
    }
  }

  /* ---------------------------------------------------------------- dialogs */

  _open(html, kind = "") {
    this._overPage(kind);
    if (!this._dialog.open) this._opener = this.shadowRoot.activeElement;
    this._edited = false;
    this._dialog.className = kind;
    this._dialog.innerHTML = `<form>${html}</form>`;
    if (!this._dialog.open) this._dialog.showModal();
    // Not the first field: that would put the focus on a rule that is not the chosen one.
    this._dialog.querySelector("#title").focus();
    this._whyFollow();
  }

  _fail(err) {
    this._dialog.querySelector(".error")?.remove();
    this._dialog.querySelector(".acts").insertAdjacentHTML("afterbegin", `<div class="error" role="alert">${esc(t(problem(err)))}</div>`);
    err.field?.closest("details")?.setAttribute("open", "");
    err.field?.focus();
  }

  /** Wake a device, or with `longer` change when the wake of one that is awake ends. */
  _confirmWake(device, longer = false) {
    const { rule, entity, second, wake_switch: power } = device.rule;
    const name = esc(this._name(device.id, device.name));
    // The switch a wake turns on, when it is off: said before it happens, also by a wake that only gets another end.
    const first = power && this._hass.states[power]?.state === "off" ? t("{entity} is off, so Off Duty turns it on first.", { entity: this._entityName(power) }) : device.wake_lan ? t("Off Duty sends it a wake-up signal over the network first.") : "";
    const powered = first && device.unloaded ? `${first} ${t("Then it waits the boot delay and sets up the integration.")}` : first;
    const off = rule === "plug_off" && !second && this._hass.states[entity]?.state === "off";
    const warning = off ? t("{entity} is still off, so it may show as failed until that changes.", { entity: this._entityName(entity) }) : t("If it is still off, it may show as failed until its rule next changes.");
    // The next full hour, as the clock at home shows it now.
    const hour = `${String((new Date().getHours() + 1) % 24).padStart(2, "0")}:00`;
    const then = device.by_hand ? t("Then it is off duty again, as it is now.") : t("Then it goes off duty again by itself, if its rule still says so.");
    const chosen = longer ? "for" : "rule";
    const opt = (value, label, more = "") => `<div class="opt"><input type="radio" name="wake" id="w-${value}" value="${value}" ${value === chosen ? "checked" : ""}>
      <label for="w-${value}">${label}</label>${more ? `<div class="more">${more}</div>` : ""}</div>`;
    this._open(`<h2 id="title" tabindex="-1">${longer ? t("Keep {name} awake", { name }) : t("Wake {name}?", { name })}</h2>
      <div class="body">${powered || !longer ? `<p>${esc(powered || warning)}</p>` : ""}<fieldset aria-label="${t("Awake until")}">
        ${opt("rule", t("Until its rule next changes"))}
        ${opt("for", t("For a while"), `<span class="unit"><input class="field" type="number" inputmode="numeric" name="wake_minutes" min="1" max="1440" step="1" value="30" aria-label="${t("Minutes")}"> ${t("min")}</span><small>${then}</small>`)}
        ${opt("time", t("Until a time"), `<input class="field" type="time" name="wake_time" value="${hour}" aria-label="${t("Awake until")}"><small>${then}</small>`)}</fieldset></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="wake-now" data-id="${esc(device.id)}">${longer ? t("Save") : t("Wake")}</button></div>`);
  }

  /** What the wake dialog says: nothing for a wake until the rule next changes, else minutes or a time. */
  _readWake() {
    const choice = this._dialog.querySelector("[name=wake]:checked")?.value;
    if (choice === "for") return { minutes: this._readNumber("wake_minutes", t("Minutes")) };
    if (choice === "time") {
      const field = this._dialog.querySelector("[name=wake_time]");
      if (!field.value) throw mistake(t("Choose a time."), field);
      return { until_time: field.value };
    }
    return {};
  }

  /** What else happens when the rule of a device is deleted: to the devices that follow it, and with a label or a room. */
  _removeSays(id) {
    // Their rules are left as they are: the overview shows that they do not work any more.
    const followers = this._data.devices.filter((d) => followed(d.rule).includes(id));
    const names = followers.map((d) => this._name(d.id, d.name)).join(", ");
    const warning = followers.length
      ? tn(followers.length, "{names} follows this device. Its rule stops working, and it stays on duty until you change it.", "{n} devices follow this one: {names}. Their rules stop working, and they stay on duty until you change them.", { names })
      : "";
    const group = this._groupOf(id);
    const back = !group ? "" : group.kind === "label" ? t("It has the label {name}, so it gets the rule of that label and stays watched.", group) : t("It is in the room {name}, so it gets the rule of that room and stays watched.", group);
    return [warning, back].filter(Boolean);
  }

  _confirmRemove(id, name) {
    this._open(`<h2 id="title" tabindex="-1">${t("Stop watching {name}?", { name: esc(name) })}</h2>
      <div class="body"><p>${t("Its rule is deleted. The device and its entities stay in Home Assistant.")}</p>${this._removeSays(id).map((text) => `<p>${esc(text)}</p>`).join("")}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn danger" type="button" data-do="remove" data-id="${esc(id)}">${t("Stop watching")}</button></div>`);
  }

  /** Make a rule on trial real, or after the trial: decide what happens with it. */
  _confirmReal(device) {
    const { trial, from } = device;
    const name = esc(this._name(device.id, device.name));
    const group = from && this._data.groups.find((g) => g.kind === from.kind && g.id === from.id);
    const n = group?.devices.length || 1;
    const all = !from
      ? ""
      : from.kind === "label"
        ? tn(n, "This is the rule of the label {name}: it becomes real for its {n} device.", "This is the rule of the label {name}: it becomes real for all its {n} devices.", { name: from.name })
        : tn(n, "This is the rule of the room {name}: it becomes real for its {n} device.", "This is the rule of the room {name}: it becomes real for all its {n} devices.", { name: from.name });
    const warning = trial.unfit ? t("The device was still on while the rule said off duty. Made real, the rule would unload an integration that is in use.") : "";
    const real = (kind) => `<button class="btn ${kind}" type="button" data-do="trial-real" data-id="${esc(device.id)}">${t("Make it real")}</button>`;
    const change = (kind) => `<button class="btn ${kind}" type="button" data-do="edit" data-id="${esc(device.id)}">${t("Change rule")}</button>`;
    const stop = from ? "" : `<button class="btn danger" type="button" data-do="ask-remove" data-id="${esc(device.id)}" data-name="${name}">${t("Stop watching")}</button>`;
    this._open(`<h2 id="title" tabindex="-1">${trial.over ? t("The trial of {name} is over", { name }) : t("Make the rule of {name} real?", { name })}</h2>
      <div class="body"><p>${esc(this._trialSaid(trial).join(" · "))}.</p>
        <p>${trial.over ? t("Nothing is unloaded until you decide. Once the rule is real, Off Duty unloads the integration whenever the rule holds.") : t("From now on Off Duty unloads the integration whenever the rule holds. On trial it only wrote in the log what it would do.")}</p>
        ${warning ? `<p><b>${warning}</b></p>` : ""}${all ? `<p>${esc(all)}</p>` : ""}</div>
      <div class="acts">${trial.over ? `${stop}<span class="gap"></span>${trial.unfit ? real("") + change("fill") : change("") + real("fill")}` : `<span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>${real("fill")}`}</div>`);
  }

  _confirmLeave(tab) {
    this._open(`<h2 id="title" tabindex="-1">${t("Save your changes?")}</h2>
      <div class="body"><p>${tn(this._unsaved, "{n} setting changed", "{n} settings changed")}</p></div>
      <div class="acts"><button class="btn danger" type="button" data-do="leave" data-tab="${tab}">${t("Discard")}</button><span class="gap"></span>
        <button class="btn" type="button" data-do="close">${t("Keep editing")}</button><button class="btn fill" type="button" data-do="save-leave" data-tab="${tab}">${t("Save")}</button></div>`);
  }

  _tomorrow() {
    return new Date(Date.now() + 864e5 - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
  }

  _lastDay() {
    const tomorrow = this._tomorrow();
    return `<input class="field" type="date" name="date" min="${tomorrow}" value="${tomorrow}" aria-label="${t("Last day off duty")}">`;
  }

  _untilFields(first) {
    return `<select class="field" name="until" aria-label="${t("Off duty until")}">${first}
        <option value="clear">${t("until I wake it")}</option><option value="seen">${t("until it is seen again")}</option><option value="date">${t("until a date")}</option></select>
      ${this._lastDay()}`;
  }

  _readUntil() {
    const choice = this._dialog.querySelector("select[name=until], [name=until]:checked").value;
    if (choice === "seen") return { until_seen: true };
    if (choice === "date") {
      const until = this._dialog.querySelector("[name=date]").value;
      if (!until) throw mistake(t("Choose the last day it is off duty."), this._dialog.querySelector("[name=date]"));
      return { until };
    }
    return {};
  }

  _bindUntil() {
    const select = this._dialog.querySelector("[name=until]");
    const show = () => (this._dialog.querySelector("[name=date]").hidden = select.value !== "date");
    select.addEventListener("change", show);
    show();
  }

  /** A day and a time from now, on the full hour, by the clock where Home Assistant is: the values of two fields. */
  _hourFrom(hours) {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: this._hass.config?.time_zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23" }).formatToParts(new Date(Date.now() + hours * 36e5));
    const at = Object.fromEntries(parts.map((part) => [part.type, part.value]));
    return [`${at.year}-${at.month}-${at.day}`, `${at.hour}:00`];
  }

  /** From when to when somebody plans a device off duty. By the clock where Home Assistant is: the server reads it that way. */
  _planFields() {
    const [first, last] = [this._today(), this._today() + 731 * 864e5].map((day) => new Date(day).toISOString().slice(0, 10));
    const fields = (name, label, [date, time]) => `<div class="unit moment" role="group" aria-label="${label}"><span>${label}</span> <input class="field" type="date" name="${name}_date" min="${first}" max="${last}" value="${date}" aria-label="${label}: ${t("Date")}"> <input class="field" type="time" name="${name}_time" value="${time}" aria-label="${label}: ${t("Time")}"></div>`;
    return `${fields("plan_start", t("From"), this._hourFrom(1))}${fields("plan_until", t("To"), this._hourFrom(25))}`;
  }

  /** The two moments of the dialog, without a zone. */
  _readPlan() {
    const moment = (name) => {
      const [date, time] = ["date", "time"].map((part) => this._dialog.querySelector(`[name=${name}_${part}]`));
      for (const field of [date, time]) if (!field.value) throw mistake(t("Choose a date and a time."), field);
      return `${date.value}T${time.value}`;
    };
    return { start: moment("plan_start"), until: moment("plan_until") };
  }

  /** What is planned for this device already, each with a button to take it back. */
  _planList(device) {
    const plans = this._plansOf(device, true);
    if (!plans.length) return "";
    const line = (one) => {
      const said = this._span({ start: one.start, end: one.until });
      return `<div class="set" data-plan><div>${esc(said)}</div><button class="btn danger" type="button" data-do="unplan" data-id="${esc(device.id)}" data-start="${esc(one.start)}" aria-label="${t("Remove")}: ${esc(said)}">${t("Remove")}</button></div>`;
    };
    return `<div class="plans" role="group" aria-labelledby="plans-title"><b id="plans-title">${t("Planned already")}</b>${plans.map(line).join("")}</div>`;
  }

  /**
   * Set a device off duty by hand, now or once from one moment to another. With `several`: the devices of
   * `_several`, and `several` says which they are. `chosen` is what is picked when it opens.
   */
  _askSet(device, several = "", chosen = "clear") {
    const n = several ? this._several.length : 1;
    const opt = (value, label, help, more = "") => `<div class="opt"><input type="radio" name="until" id="u-${value}" value="${value}" ${value === chosen ? "checked" : ""}>
      <label for="u-${value}">${label}<small>${help}</small></label>${more ? `<div class="more">${more}</div>` : ""}</div>`;
    this._open(`<h2 id="title" tabindex="-1">${several ? tn(n, "Set {n} device off duty", "Set {n} devices off duty") : t("Set {name} off duty", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body">${several}<fieldset aria-label="${t("Off duty until")}">
        ${opt("clear", n > 1 ? t("Until I wake them") : t("Until I wake it"), n > 1 ? t("Their rules wait until then") : t("Its rule waits until then"))}
        ${opt("date", t("Until a date"), t("Including that day. Then the rule decides again"), this._lastDay())}
        ${opt("seen", n > 1 ? t("Until they are seen again") : t("Until it is seen again"), n > 1 ? t("Their integrations stay loaded, because that is how Off Duty sees them") : t("Its integration stays loaded, because that is how Off Duty sees it"))}
        ${opt("lent", t("Lent out"), t("Until you say so. Off Duty reminds you on the day"), this._lentFields())}
        ${opt("later", t("Later, once"), n > 1 ? t("From one moment to another, whatever their rules say") : t("From one moment to another, whatever its rule says"), this._planFields())}</fieldset>${several ? "" : this._planList(device)}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" ${several ? 'data-do="several-set-now"' : `data-do="set-now" data-id="${esc(device.id)}"`}></button></div>`);
    const button = this._dialog.querySelector(".acts .fill");
    const name = () => (button.textContent = this._plans() ? t("Plan it") : t("Set off duty"));
    this._dialog.querySelector("fieldset").addEventListener("change", name);
    name();
  }

  /** Whether the dialog is about later, not about now. */
  _plans() {
    return this._dialog.querySelector("#u-later")?.checked;
  }

  /** To whom a device is lent, and when it should be back. */
  _lentFields(lent) {
    const day = (days) => new Date(Date.now() + days * 864e5 - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
    return `<label class="wide" for="lent-to">${t("To whom (optional)")}<input class="field" id="lent-to" name="lent_to" type="text" maxlength="${MAX_LENT_NAME}" dir="auto" autocomplete="off" aria-describedby="lent-says" value="${esc(lent?.to || "")}"></label>
      <label class="wide" for="lent-until">${t("Back on")}<input class="field" id="lent-until" name="lent_back" type="date" min="${day(1)}" max="${day(MAX_LENT_DAYS)}" value=""></label>
      <small id="lent-says">${t("Only administrators see the name, and only here.")}</small>`;
  }

  _readLent() {
    const back = this._dialog.querySelector("[name=lent_back]");
    if (!back.value || !back.checkValidity()) throw mistake(t("Choose the day it should be back."), back);
    return { to: this._dialog.querySelector("[name=lent_to]").value.trim(), back: back.value };
  }

  /** The day has come, and the device is not back yet: another day. */
  _askLent(device) {
    this._open(`<h2 id="title" tabindex="-1">${t("{name} is still lent out", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body"><div class="more lent">${this._lentFields(device.lent)}</div></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="lent-now" data-id="${esc(device.id)}">${t("Save")}</button></div>`);
  }

  /** Off duty for half a year: does anybody still have it? */
  _askStill(device) {
    const opt = (value, label, help) => `<div class="opt"><input type="radio" name="still" id="s-${value}" value="${value}" ${value === "later" ? "checked" : ""}>
      <label for="s-${value}">${label}<small>${help}</small></label></div>`;
    this._open(`<h2 id="title" tabindex="-1">${t("Do you still have {name}?", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body"><p>${tn(device.forgotten?.days || 0, "", "Off duty for {n} days without a break")}.</p><fieldset aria-label="${t("do you still have it?")}">
        ${opt("later", t("Yes, ask again in 6 months"), t("Its rule stays as it is."))}
        ${opt("keep", t("Yes, do not ask again"), t("Its rule stays as it is."))}
        ${opt("stop", t("No, stop watching it"), [t("Its rule is deleted. The device and its entities stay in Home Assistant."), ...this._removeSays(device.id)].map(esc).join(" "))}</fieldset></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="still-now" data-id="${esc(device.id)}">${t("OK")}</button></div>`);
  }

  /** Every device a rule can be for: by room, the ones without a room last. */
  _allDevices() {
    return Object.values(this._hass.devices || {})
      .filter((d) => d.entry_type !== "service" && !d.disabled_by)
      .map((d) => ({ id: d.id, name: d.name_by_user || d.name || t("Unnamed device"), room: this._area(d.id), sub: [d.manufacturer, d.model].filter(Boolean).join(" · ") }))
      .sort((a, b) => !a.room - !b.room || a.room.localeCompare(b.room) || byName(a, b));
  }

  /** The devices that match what somebody typed, and how many more there are than fit in a list. */
  _matching(devices, query) {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const found = devices.filter((d) => words.every((w) => `${d.name} ${d.room} ${d.sub}`.toLowerCase().includes(w)));
    const shown = found.slice(0, 60);
    return { shown, more: found.length > shown.length ? `<p>${t("{n} more. Type to narrow the list.", { n: found.length - shown.length })}</p>` : "" };
  }

  _pickDevice() {
    const watched = new Set(this._data.devices.map((d) => d.id));
    this._choices = this._allDevices().filter((d) => !watched.has(d.id));
    // The ones that look like they need a rule come first, with the reason.
    const suggested = new Map(this._data.suggestions.items.map((d) => [d.id, this._evidence(d)[0]]));
    this._choices = [
      ...this._choices.filter((d) => suggested.has(d.id)).map((d) => ({ ...d, group: t("Suggested"), sub: suggested.get(d.id) })),
      ...this._choices.filter((d) => !suggested.has(d.id)).map((d) => ({ ...d, group: d.room || t("No room") })),
    ];
    this._open(`<h2 id="title" tabindex="-1">${t("Add a device")}</h2>
      <div class="body"><input class="field search" type="search" name="search" placeholder="${t("Search by name, room or model…")}" aria-label="${t("Search devices")}" autocomplete="off" autocorrect="off" spellcheck="false"><div class="list"></div></div>
      <div class="acts"><button class="btn soft" type="button" data-do="group-new"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Rule for a label or room")}</button><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button></div>`, "tall");
    const search = this._dialog.querySelector(".search");
    search.addEventListener("input", () => this._listDevices(search.value));
    this._listDevices("");
    search.focus();
  }

  _listDevices(query) {
    const { shown, more } = this._matching(this._choices, query);
    this._dialog.querySelector(".list").innerHTML =
      shown
        .map((d, i) => `${d.group === shown[i - 1]?.group ? "" : `<h3 class="group">${esc(d.group)}</h3>`}<button class="pick" type="button" data-do="edit" data-id="${esc(d.id)}"><span class="ico"><ha-icon aria-hidden="true" icon="${this._icon(d.id)}"></ha-icon></span><span><b>${esc(d.name)}</b><small>${esc(d.sub)}</small></span></button>`)
        .join("") +
      more +
      (shown.length ? "" : `<p>${query ? t("No device matches.") : t("Every device is watched already.")}</p>`);
  }

  /** The other devices this rule can be saved for. The chosen ones stay on top while somebody searches. */
  _listOthers(id, query) {
    const rules = new Map(this._data.devices.map((d) => [d.id, d.rule]));
    // One that must stay on has to be changed on purpose, not with a tick in a list.
    // Nor one that would end up following itself, or a device that follows it.
    let targets = [];
    try {
      targets = followed(this._readRule().rule);
    } catch {
      // The rule is not filled in yet.
    }
    // Nor the access point the rule waits for.
    const waited = this._othersChosen();
    const loops = (other) => targets.some((target) => ["follow_self", "follow_loop"].includes(this._followProblem(rules, other, target))) || waited.some((target) => target === other || this._leadsBack(rules, other, target));
    for (const other of [...this._also]) if (loops(other)) this._also.delete(other);
    const others = this._allDevices().filter((d) => d.id !== id && rules.get(d.id)?.rule !== "must_stay_on" && !loops(d.id));
    this._countOthers();
    const chosen = others.filter((d) => this._also.has(d.id)).map((d) => ({ ...d, group: t("Chosen") }));
    const { shown, more } = this._matching(others.filter((d) => !this._also.has(d.id)), query);
    const list = [...chosen, ...shown.map((d) => ({ ...d, group: d.room || t("No room") }))];
    this._dialog.querySelector(".others").innerHTML =
      list
        .map((d, i) => `${d.group === list[i - 1]?.group ? "" : `<h3 class="group">${esc(d.group)}</h3>`}<label><input type="checkbox" name="also" value="${esc(d.id)}" ${this._also.has(d.id) ? "checked" : ""}><span><b>${esc(d.name)}</b><small>${esc(rules.has(d.id) ? t("Replaces its rule: {rule}", { rule: this._rule(rules.get(d.id)) }) : d.sub)}</small></span></label>`)
        .join("") +
      more +
      (shown.length ? "" : `<p>${t("No device matches.")}</p>`);
  }

  /** How many others are ticked: at the list, and at the top when somebody came here with several devices. */
  _countOthers() {
    const n = this._also.size;
    this._dialog.querySelector("[data-others] .count").textContent = n || "";
    const said = this._dialog.querySelector("[data-also-said]");
    said.textContent = this._cameWith && n ? tn(n, "This rule is also for {n} other device.", "This rule is also for {n} other devices.") : "";
    said.hidden = !said.textContent;
  }

  _bindOthers(id, also = []) {
    this._also = new Set(also);
    this._cameWith = also.length > 0;
    this._countOthers();
    const fold = this._dialog.querySelector("[data-others]");
    const search = fold.querySelector(".search");
    fold.addEventListener("toggle", () => {
      if (!fold.open) return;
      this._listOthers(id, search.value);
      // It is the last thing in the editor, so the list would open below the edge.
      fold.scrollIntoView({ block: "start" });
    });
    search.addEventListener("input", () => this._listOthers(id, search.value));
    fold.querySelector(".others").addEventListener("change", ({ target }) => {
      this._also[target.checked ? "add" : "delete"](target.value);
      this._countOthers();
    });
  }

  /**
   * The automations a rule can switch off. The ticked ones first, then the ones that use this device; the
   * rest of a long list only when somebody asks for it, and then with a search field.
   */
  _listAutos(query = "") {
    const box = this._dialog.querySelector(".autolist");
    if (!box) return;
    const known = new Map(this._autoChoices.map((a) => [a.id, a]));
    const held = new Set(this._data.devices.find((d) => d.id === this._editing)?.automations_off || []);
    // One that was deleted, or got another entity id, stays in the rule until somebody takes it out.
    const chosen = [...this._autos].map((id) => known.get(id) || { id, name: id, gone: true });
    const rest = this._autoChoices.filter((a) => !this._autos.has(a.id)).map((a) => ({ ...a, room: "", sub: a.id }));
    const related = rest.filter((a) => a.related);
    const all = this._autosAll || !(chosen.length + related.length);
    const { shown, more } = all ? this._matching(rest, query) : { shown: related, more: "" };
    const hidden = rest.length - related.length;
    const sub = (a) => (a.gone ? t("Not in Home Assistant any more") : held.has(a.id) ? t("{entity} · switched off by Off Duty", { entity: a.id }) : a.id);
    box.innerHTML =
      [...chosen, ...shown]
        .map((a) => `<label><input type="checkbox" name="automation" value="${esc(a.id)}" ${this._autos.has(a.id) ? "checked" : ""}><span><b>${esc(a.name)}</b><small>${esc(sub(a))}</small></span></label>`)
        .join("") +
      more +
      (all && !shown.length && query ? `<p>${t("No automation matches.")}</p>` : "") +
      (!all && hidden ? `<button class="btn soft" type="button" data-do="autos-all">${t("Show all automations")}</button>` : "");
    this._dialog.querySelector(".autos .search").hidden = !all || this._autoChoices.length < 8;
  }

  _bindAutos() {
    const fold = this._dialog.querySelector(".autos");
    if (!fold) return;
    const search = fold.querySelector(".search");
    search.addEventListener("input", () => this._listAutos(search.value));
    fold.querySelector(".autolist").addEventListener("change", ({ target }) => {
      if (target.name === "automation") this._autos[target.checked ? "add" : "delete"](target.value);
    });
    this._listAutos();
  }

  /** Entities for a rule, the likely ones first, then the ones in the device's own room. */
  _entityOptions(deviceId, current, accept, own = false, none = t("Choose…"), likely = []) {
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
    if (current && !this._hass.states[current]) all.unshift({ id: current, name: t("{name} (not found)", { name: current }) });
    const option = (e) => `<option value="${esc(e.id)}" ${e.id === current ? "selected" : ""}>${esc(e.name)}${e.name.startsWith(e.id) ? "" : ` (${esc(e.id)})`}</option>`;
    const top = all.filter((e) => likely.includes(e.id));
    const near = room ? all.filter((e) => areaOf(e.id) === room && !top.includes(e)) : [];
    const far = all.filter((e) => !near.includes(e) && !top.includes(e));
    return `<option value="">${none}</option>${top.map(option).join("")}${near.length ? `<optgroup label="${esc(this._area(deviceId))}">${near.map(option).join("")}</optgroup><optgroup label="${t("Other rooms")}">${far.map(option).join("")}</optgroup>` : far.map(option).join("")}`;
  }

  /** Only the chosen entity for now. A big home has thousands: _fillLists adds them once the field is shown. */
  _laterOptions(selector, deviceId, current, accept, own, none) {
    this._lists.set(selector, () => this._entityOptions(deviceId, current, accept, own, none));
    return this._entityOptions(deviceId, current, () => false, own, none);
  }

  _fillLists() {
    const kind = this._kind();
    const shown = [`[name=${kind === "number" && this._atPrice() ? "price" : kind}_entity]`];
    if (kind === "must_stay_on") shown.push("[name=stay_entity]", "[name=spare]", "[name=value_entity]", "[name=stuck_entity]");
    if (kind === "entity") shown.push("#all-entities");
    for (const selector of shown) {
      const options = this._lists.get(selector);
      if (!options) continue;
      this._lists.delete(selector);
      this._dialog.querySelector(selector).innerHTML = options();
    }
  }

  /** The switch a wake turns on: the plugs the rule reads come first in its list, also one that was just chosen. */
  _fillWake() {
    const field = this._dialog.querySelector("[name=wake_switch]");
    if (!field?.closest("details").open || this._kind() === "must_stay_on") return;
    const plugs = this._leavesNow().filter((condition) => condition.rule === "plug_off").map((condition) => condition.entity).filter(Boolean);
    const filled = plugs.join();
    if (this._wakeFilled === filled) return;
    this._wakeFilled = filled;
    field.innerHTML = this._entityOptions(this._editing, field.value, isSwitch, false, t("No switch"), plugs);
  }

  /** The two scripts of a rule. Without any script in this house there is nothing to choose, so nothing is shown. */
  _scriptFields(id, rule) {
    if (!rule.run_before && !rule.run_after && !Object.keys(this._hass.states).some((entity) => entity.startsWith("script."))) return "";
    const field = (key, label, help) => `<div class="wakes" data-mode="off"><label for="${key}"><b>${label}</b></label>
            <select class="field" id="${key}" name="${key}" aria-describedby="${key}-says">${this._entityOptions(id, rule[key] || "", () => false, false, t("No script"))}</select>
            <small id="${key}-says">${help}</small></div>`;
    return field("run_before", t("Before it goes off duty, run"), t("Its integration stays loaded until the script is done, for at most 10 seconds. When the plug of the device is what goes off, the device is already gone by then."))
      + field("run_after", t("When it is back, run"), t("Once its integration runs and the device answers. Without an answer it runs a minute later. Everybody who can wake the device, or set it off duty, can start these scripts that way."));
  }

  /** The name of an app a rule stops, and that it is stopped now. An app is only known by name while a rule of today has it. */
  _appSaid(slug) {
    if (!slug) return t("No app");
    const app = this._data.devices.find((device) => device.app?.slug === slug)?.app;
    return app?.stopped ? t("{name}, stopped now", { name: app.name }) : app?.name || slug;
  }

  /** The app that is stopped with the device. Without a Supervisor, or without an app that can be, nothing is shown: `_fillApps`. */
  _appField(rule) {
    const slug = rule.stop_app || "";
    return `<div data-mode="off"><div class="wakes" data-apps ${slug ? "" : "hidden"}><label for="stop_app"><b>${t("Also stop an app")}</b></label>
            <select class="field" id="stop_app" name="stop_app" aria-describedby="stop_app-says"><option value="">${t("No app")}</option>${slug ? `<option value="${esc(slug)}" selected>${esc(this._appNamed(slug))}</option>` : ""}</select>
            <small class="bad" data-app-refused hidden>${t("The app of this rule is not stopped now: something else may need it, or it is not there.")}</small>
            <small id="stop_app-says">${t("Stopped when the device is off duty and its integration is unloaded, and started again before that integration. Everybody who can wake the device, or set it off duty, can stop and start the app that way.")}</small>
            <small>${t("Only apps that nothing else needs are in this list, as far as Home Assistant can tell. It does not know who opens an app in a browser.")}</small></div></div>`;
  }

  _appNamed(slug) {
    return this._data.devices.find((device) => device.app?.slug === slug)?.app.name || slug;
  }

  /** Which apps can be stopped, asked once when More options is open. */
  async _fillApps() {
    const block = this._dialog.querySelector("[data-apps]");
    if (!block || block.dataset.filled || !block.closest("details").open || this._kind() === "must_stay_on") return;
    block.dataset.filled = "1";
    let apps = null;
    try {
      apps = (await this._hass.callWS({ type: "off_duty/apps", device_id: this._editing })).apps;
    } catch {
      // Then there is nothing to choose from, and what the rule has stays.
    }
    if (!block.isConnected || !apps) return;
    const field = block.querySelector("select");
    const now = field.value;
    const known = apps.some((app) => app.slug === now);
    const every = now && !known ? [{ slug: now, name: this._appNamed(now) }, ...apps] : apps;
    if (!every.length) return;
    field.innerHTML = `<option value="">${t("No app")}</option>${every.map((app) => `<option value="${esc(app.slug)}" ${app.slug === now ? "selected" : ""}>${esc(app.name)}</option>`).join("")}`;
    block.querySelector("[data-app-refused]").hidden = !now || known;
    block.hidden = false;
  }

  /** Their lists, and the to-do lists, once More options is open. */
  _fillScripts() {
    this._fillApps();
    const list = this._dialog.querySelector("[name=checklist]");
    if (list && !list.dataset.filled && list.closest("details").open && this._kind() !== "must_stay_on") {
      list.dataset.filled = "1";
      list.innerHTML = this._entityOptions(this._editing, list.value, takesItems, false, t("No to-do list"));
    }
    for (const key of ["run_before", "run_after"]) {
      const field = this._dialog.querySelector(`[name=${key}]`);
      if (!field || field.dataset.filled || !field.closest("details").open || this._kind() === "must_stay_on") continue;
      field.dataset.filled = "1";
      field.innerHTML = this._entityOptions(this._editing, field.value, (state) => state.entity_id.startsWith("script."), true, t("No script"));
    }
  }

  /** What goes on a to-do list when the device is off duty for long and when it is back. Not shown without such a list, as the scripts. */
  _checklistFields(id, rule) {
    if (!rule.checklist && !Object.values(this._hass.states).some(takesItems)) return "";
    const lines = (key, label, help) => `<div class="wakes todo" data-mode="off" data-checklist><label for="${key}"><b>${label}</b></label>
            <textarea class="field note" id="${key}" name="${key}" rows="2" dir="auto" aria-describedby="${key}-says">${esc((rule[key] || []).join("\n"))}</textarea>
            <small id="${key}-says">${help}</small></div>`;
    return `<div class="wakes" data-mode="off"><label for="checklist"><b>${t("Put on a to-do list")}</b></label>
            <select class="field" id="checklist" name="checklist" aria-describedby="checklist-says">${this._entityOptions(id, rule.checklist || "", () => false, false, t("No to-do list"))}</select>
            <small id="checklist-says">${t("What to do when it goes off duty for {days} days or more, such as in winter, and when it is back. Everybody who can open that list can read it, and so can the service that keeps it.", { days: CHECKLIST_DAYS })}</small></div>
          ${lines("checklist_off", t("When it goes off duty"), t("One item on each line, at most {n}. They come at once when the rule or a date says that it stays off duty that long, and otherwise after {days} days.", { n: MAX_CHECKLIST, days: CHECKLIST_DAYS }))}
          ${lines("checklist_back", t("When it is back"), t("Each item gets the name of the device in front. One that is still open on the list is not added again."))}`;
  }

  /** The lines of one of its two fields: none empty and none twice. As each_once in rules.py. */
  _readChecklist(key) {
    const field = this._dialog.querySelector(`[name=${key}]`);
    const every = field.value.split("\n").map((line) => line.trim().replace(/\s+/g, " ")).filter(Boolean);
    const lines = every.filter((line, i) => every.findIndex((other) => other.toLowerCase() === line.toLowerCase()) === i);
    if (lines.length > MAX_CHECKLIST || lines.some((line) => line.length > MAX_CHECKLIST_LINE)) {
      throw mistake(t("Write at most {n} lines, of at most {length} characters each.", { n: MAX_CHECKLIST, length: MAX_CHECKLIST_LINE }), field);
    }
    return lines;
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
  _stayOnFields(id, rule, info) {
    // The one switch of the device itself is the likely choice; a child lock or an LED is not.
    const own = Object.values(this._hass.entities || {}).filter((e) => e.device_id === id && !e.entity_category && /^(switch|light)\./.test(e.entity_id));
    const entity = rule.rule === "must_stay_on" ? rule.entity : own.length === 1 ? own[0].entity_id : "";
    const options = this._laterOptions("[name=stay_entity]", id, entity || "", isSwitch, true, t("No switch"));
    // A rule from before that turns the switch on has never reloaded anything: that stays so until somebody chooses it.
    const onFail = rule.rule === "must_stay_on" ? rule.on_fail || (rule.turn_on ? "alert" : "reload") : "reload";
    const turnOn = [["", t("If it is off: only tell me")], ["after_outage", t("If it is off: turn it on after an outage")], ["always", t("If it is off: always turn it on")]];
    return `<p>${t("Never off duty. Raises a Repairs issue when it goes missing, or when the switch you choose here is off.")}</p>
      ${this._judgedText(info)}
      <div class="more"><select class="field wide" name="stay_entity" aria-label="${t("Its switch")}">${options}</select>
      <select class="field wide" name="turn_on" aria-label="${t("If it is off")}" data-turn-on>
        ${turnOn.map(([value, label]) => `<option value="${value}" ${(rule.turn_on || "") === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
      <div class="set" data-on-fail hidden><div><label for="on_fail"><b>${t("If turning it on fails")}</b></label><small data-on-fail-help></small></div>
        <select class="field" id="on_fail" name="on_fail">
          ${[["reload", t("Reload its integration, then alert")], ["alert", t("Alert at once")]].map(([value, label]) => `<option value="${value}" ${onFail === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
      ${this._spareField(id, rule)}${this._careFields(rule, info)}${this._valueFields(id, rule)}${this._stuckFields(id, rule)}${this._waitField(rule)}`;
  }

  /**
   * Which entities decide that the device is missing, and which do not count: a second tool or a helper can add
   * entities to a device, and those stay available when the device itself is dead.
   */
  _judgedText(info) {
    if (!info.judged?.length) return "";
    const names = (ids) => ids.slice(0, 6).map((id) => this._entityName(id)).join(", ") + (ids.length > 6 ? ", …" : "");
    const left = info.not_judged?.length ? `<p class="judged">${esc(t("Not counted, because something else added them to this device: {list}", { list: names(info.not_judged) }))}</p>` : "";
    return `<p class="judged">${esc(t("Missing when all of these are unavailable: {list}", { list: names(info.judged) }))}</p>${left}`;
  }

  /**
   * Two warnings about a device that is there: its battery is low, and it sent nothing for hours. Beside each is
   * what the device says now, to choose the numbers by.
   */
  _careFields(rule, info) {
    const must = rule.rule === "must_stay_on";
    const now = info.battery;
    const level = now && now.level !== null ? t("Now {n}%.", { n: formatNumber(Math.round(now.level)) }) : now?.low ? `${t("Battery low")}.` : "";
    const heard = info.last_heard ? `${this._heard(info.last_heard)}.` : "";
    const number = (name, value, max, label) => `<input class="field" name="${name}" type="number" inputmode="numeric" min="1" max="${max}" step="1" value="${esc(value)}" aria-label="${label}">`;
    const battery = now
      ? `<div class="set"><div><label for="battery"><b>${t("Alert when its battery is low")}</b></label><small>${t("Uses the battery sensor of the device.")} ${esc(level)} <span data-battery-ends></span></small></div>
          <span class="unit"><input type="checkbox" id="battery" role="switch" name="battery" ${must && rule.battery_below ? "checked" : ""}> ${t("under {field} %", { field: number("battery_below", (must && rule.battery_below) || 15, 99, t("The battery limit")) })}</span></div>${now.level === null ? "" : `<div data-forecast role="status"></div><div data-forecast-how></div>`}`
      : `<div class="set"><div><b>${t("Alert when its battery is low")}</b><small>${t("This device has no battery sensor.")}</small></div></div>`;
    // A device of MQTT is only heard when a value changes: without its "Last seen" sensor nothing can be told.
    if (info.quiet_problem) {
      return `${battery}<div class="set"><div><b>${t("Alert when it goes quiet")}</b><small>${t("Home Assistant only hears from this device when a value changes, so Off Duty needs its Last seen sensor. With Zigbee2MQTT: turn on Last seen in its settings, then enable that sensor of this device in Home Assistant.")}</small></div></div>`;
    }
    return `${battery}
      <div class="set"><div><label for="quiet"><b>${t("Alert when it goes quiet")}</b></label><small>${t("Nothing received for this long, although it shows as available.")} ${esc(heard)}</small></div>
        <span class="unit"><input type="checkbox" id="quiet" role="switch" name="quiet" ${must && rule.quiet_hours ? "checked" : ""}> ${number("quiet_hours", (must && rule.quiet_hours) || 6, 168, t("The number of hours"))} ${t("h")}</span></div>`;
  }

  /**
   * About when the battery is under the limit that is filled in, or empty when there is no limit. Worked out by Off
   * Duty from how it went down so far (forecast.py). Nothing is shown when it cannot tell.
   */
  async _askForecast() {
    const box = this._dialog.querySelector("[data-forecast]");
    if (!box || this._kind() !== "must_stay_on") return;
    const field = this._dialog.querySelector("[name=battery_below]");
    const below = !this._dialog.querySelector("[name=battery]").checked ? 0 : field.value !== "" && field.checkValidity() ? Number(field.value) : null;
    if (below === null || box.dataset.for === String(below)) return;
    const first = box.dataset.for === undefined;
    box.dataset.for = below;
    const stale = () => !box.isConnected || box.dataset.for !== String(below);
    // Somebody types a number.
    if (!first) await new Promise((done) => setTimeout(done, 400));
    if (stale()) return;
    let found = null;
    try {
      found = await this._hass.callWS({ type: "off_duty/battery", device_id: this._editing, below });
    } catch {
      // Only an estimate: without it the editor works as well.
    }
    if (stale()) return;
    const how = box.nextElementSibling;
    const open = how.querySelector("details")?.open;
    box.innerHTML = found ? `<p class="fore"><b>${found.below ? tn(found.weeks, "Under {limit}% in about {n} week", "Under {limit}% in about {n} weeks", { limit: formatNumber(found.below) }) : tn(found.weeks, "Empty in about {n} week", "Empty in about {n} weeks")}</b></p>` : "";
    how.innerHTML = found ? this._forecastHow(found, open) : "";
  }

  /** The level of each day, [day, level] with the first day 0, as a curve over a dashed line at `limit`, if there is one. */
  _curve(points, limit = null) {
    const levels = points.map(([, level]) => level);
    const top = Math.max(...levels, limit ?? -Infinity);
    const low = Math.min(...levels, limit ?? Infinity);
    // One that never moved, or one day alone, is a flat line.
    const at = (level) => Math.round((4 + ((top - level) / (top - low || 1)) * 52) * 10) / 10;
    const last = points.at(-1)[0] || 1;
    const line = (points.length > 1 ? points : [points[0], [1, points[0][1]]]).map(([day, level]) => `${Math.round((day / last) * 3000) / 10},${at(level)}`).join(" ");
    return `<svg class="fell" viewBox="0 0 300 60" preserveAspectRatio="none" aria-hidden="true">${limit === null ? "" : `<line x1="0" x2="300" y1="${at(limit)}" y2="${at(limit)}"/>`}<polyline points="${line}"/></svg>`;
  }

  /** Where the forecast comes from: the level of each day as a curve, with the limit, and in words. */
  _forecastHow({ since, from, to, below, points }, open) {
    const day = this._dayAt(`${since}T12:00:00Z`, false);
    return `<details class="counted fold" ${open ? "open" : ""}><summary>${t("How this is counted")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
      ${this._curve(points, below)}
      <p>${esc(t("An estimate from the readings since {date}: the battery went from {from}% to {to}%. Cold weather or more use makes it sooner.", { date: day, from: formatNumber(from), to: formatNumber(to) }))}</p></details>`;
  }

  /**
   * An alert about a number the device gives: the temperature in a freezer. Its fields are there once it is
   * switched on. The numbers of the device itself come first: one of those is what somebody looks for.
   */
  _valueFields(id, rule) {
    const kept = rule.rule === "must_stay_on" && rule.value_entity ? rule : {};
    const own = this._ownStates(id, isNumber);
    const first = kept.value_entity || (own.length === 1 ? own[0].entity_id : "");
    this._ownFirst("[name=value_entity]", id, first, isNumber);
    const limit = (name) => `<input class="field" name="${name}" type="number" step="any" value="${esc(kept[name] ?? "")}">`;
    const minutes = `<input class="field" name="value_minutes" type="number" inputmode="numeric" step="1" min="1" max="1440" value="${esc(kept.value_minutes ?? 30)}">`;
    return `<div class="set"><div><label for="value" id="value-label"><b>${t("Alert when a value is wrong")}</b></label><small>${t("It answers, but a number it gives is not right, such as the temperature in a freezer.")} <span data-value-now></span></small></div>
        <span class="unit"><input type="checkbox" id="value" role="switch" name="value" ${kept.value_entity ? "checked" : ""}></span></div>
      <div class="more limits" data-value hidden><select class="field wide" name="value_entity" aria-labelledby="value-label">${this._entityOptions(id, first, () => false)}</select>
        <label class="unit">${t("over {field}", { field: limit("value_above") })} <span data-unit="value_entity"></span></label>
        <label class="unit">${t("under {field}", { field: limit("value_below") })} <span data-unit="value_entity"></span></label>
        <label class="unit">${t("for {field} min", { field: minutes })}</label></div>`;
  }

  /** The states of the device itself that will do, without those Off Duty made for it. */
  _ownStates(id, accept) {
    return Object.values(this._hass.states).filter((s) => accept(s) && this._hass.entities?.[s.entity_id]?.device_id === id && this._hass.entities[s.entity_id].platform !== "off_duty");
  }

  /** Fill this list once it is shown: the entities of the device itself, and then all the others. */
  _ownFirst(selector, id, first, accept) {
    this._lists.set(selector, () => {
      const own = this._ownStates(id, accept);
      const option = (s) => `<option value="${esc(s.entity_id)}" ${s.entity_id === first ? "selected" : ""}>${esc(this._entityName(s.entity_id))} (${esc(s.entity_id)})</option>`;
      const mine = own.sort((a, b) => this._entityName(a.entity_id).localeCompare(this._entityName(b.entity_id))).map(option).join("");
      const others = this._entityOptions(id, own.some((s) => s.entity_id === first) ? "" : first, accept);
      return mine ? others.replace("</option>", () => `</option><optgroup label="${esc(this._name(id))}">${mine}</optgroup>`) : others;
    });
  }

  /** An alert about an entity, of any kind, that says the same all the time: a thermometer that hangs. */
  _stuckFields(id, rule) {
    const kept = rule.rule === "must_stay_on" && rule.stuck_entity ? rule : {};
    const any = () => true;
    this._ownFirst("[name=stuck_entity]", id, kept.stuck_entity || "", any);
    return `<div class="set"><div><label for="stuck" id="stuck-label"><b>${t("Alert when a value is stuck")}</b></label><small>${t("It answers, but has said exactly the same for this long. Not for a door or a full tank: they may rightly stay the same.")} <span data-stuck-now></span></small></div>
        <span class="unit"><input type="checkbox" id="stuck" role="switch" name="stuck" ${kept.stuck_entity ? "checked" : ""}> <input class="field" name="stuck_hours" type="number" inputmode="numeric" step="1" min="1" max="720" value="${esc(kept.stuck_hours ?? 48)}" aria-label="${t("The number of hours")}"> ${t("h")}</span></div>
      <div class="more limits" data-stuck hidden><select class="field wide" name="stuck_entity" aria-labelledby="stuck-label">${this._entityOptions(id, kept.stuck_entity || "", () => false)}</select></div>`;
  }

  /** The switch that is turned on when the device is gone. */
  _spareField(id, rule) {
    const options = this._laterOptions("[name=spare]", id, (rule.rule === "must_stay_on" && rule.spare) || "", isSwitch, false, t("No spare"));
    return `<div class="wakes spare"><label for="spare"><b>${t("When it is gone, turn this on")}</b></label>
        <select class="field" id="spare" name="spare" aria-describedby="spare-says">${options}</select>
        <small id="spare-says">${t("Its spare, such as a second pump, once for each outage. The device may only be out of reach, so choose something that can run beside it. Off Duty never switches it off again.")}</small></div>`;
  }

  /** Whether its alerts wait during Do not disturb: only asked for where that is on, or was. */
  _waitField(rule) {
    const waits = rule.rule === "must_stay_on" && rule.can_wait;
    if (!this._data.do_not_disturb && !waits) return "";
    return `<div class="set"><div><label for="can_wait"><b>${t("Its alerts can wait")}</b></label><small>${t("During Do not disturb they come at the end, also when the device is gone.")}</small></div>
        <span class="unit"><input type="checkbox" id="can_wait" role="switch" name="can_wait" ${waits ? "checked" : ""}></span></div>`;
  }

  /**
   * The warning when its signal gets weaker (signal_watch.py). Not there for a device without such a sensor. With one
   * that cannot be used it says why, because a signal sensor is often disabled until somebody enables it.
   */
  _signalField(rule, info) {
    const { sensors = [], problem = "no_signal" } = info.signal || {};
    if (problem === "no_signal") return "";
    const title = t("Warn when its signal gets weaker");
    if (problem) return `<div class="set" data-mode="on"><div><b>${title}</b><small>${problem === "signal_disabled" ? t("Its signal sensor is disabled. Enable it in Home Assistant first.") : t("Home Assistant keeps no statistics of its signal sensor.")}</small></div></div>`;
    const kept = rule.rule === "must_stay_on" && sensors.includes(rule.signal_entity) ? rule.signal_entity : "";
    const options = sensors.map((entity) => `<option value="${esc(entity)}" ${entity === kept ? "selected" : ""}>${esc(this._entityName(entity))} (${esc(entity)})</option>`).join("");
    return `<div data-mode="on"><div class="set"><div><label for="signal" id="signal-label"><b>${title}</b></label><small>${t("For a fall that lasts for days, before the device drops out.")} <span data-signal-now></span></small></div>
        <span class="unit"><input type="checkbox" id="signal" role="switch" name="signal" ${kept ? "checked" : ""}></span></div>
      <div class="more limits" data-signal hidden><select class="field wide" name="signal_entity" aria-labelledby="signal-label">${options}</select></div><div data-signal-days></div></div>`;
  }

  /** The list is only there when there is something to choose, and the last days once it is switched on. */
  _showSignal() {
    const find = (selector) => this._dialog.querySelector(selector);
    const field = find("[name=signal_entity]");
    if (!field) return;
    const on = this._kind() === "must_stay_on" && find("[name=signal]").checked;
    find("[data-signal]").hidden = !on || field.options.length < 2;
    const said = on ? this._saysNow(field.value) : "";
    find("[data-signal-now]").textContent = said ? t("Now {value}.", { value: said }) : "";
    this._askSignal(on ? field.value : "");
  }

  async _askSignal(entity) {
    const box = this._dialog.querySelector("[data-signal-days]");
    if ((box.dataset.for || "") === entity) return;
    box.dataset.for = entity;
    box.innerHTML = "";
    if (!entity) return;
    let found;
    try {
      found = await this._hass.callWS({ type: "off_duty/signal", device_id: this._editing, entity_id: entity });
    } catch {
      // Only a picture: without it the editor works as well.
      return;
    }
    if (box.isConnected && box.dataset.for === entity) box.innerHTML = this._signalDays(entity, found);
  }

  /** The signal of the last two weeks as a curve, with the level where the device dropped out before. */
  _signalDays(entity, found) {
    const { points = [], limit = null, needs = 9 } = found || {};
    const few = points.length < needs ? `<p class="fore">${t("Days on record: {n} of {needs}.", { n: formatNumber(points.length), needs: formatNumber(needs) })}</p>` : "";
    if (!points.length) return few;
    const line = limit === null ? "" : `<p>${esc(t("It dropped out at {limit} before", { limit: this._valueOf(entity, limit) }))}.</p>`;
    return `${few}<details class="counted fold"><summary>${t("The last two weeks")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>${this._curve(points, limit)}${line}</details>`;
  }

  /** Its fields follow its switch too. The entity chosen for a wrong value is the likely one here. */
  _showStuck() {
    const find = (selector) => this._dialog.querySelector(selector);
    const on = find("[name=stuck]").checked;
    const [row, field] = [find("[data-stuck]"), find("[name=stuck_entity]")];
    if (on && row.hidden && !field.value) field.value = find("[name=value_entity]").value;
    row.hidden = !on;
    find("[name=stuck_hours]").disabled = !on;
    const said = on ? this._saysNow(field.value) : "";
    find("[data-stuck-now]").textContent = said ? t("Now {value}.", { value: said }) : "";
  }

  _readStuck() {
    const field = this._dialog.querySelector("[name=stuck_entity]");
    if (!field.value) throw mistake(t("Choose the value to watch."), field);
    return { stuck_entity: field.value, stuck_hours: this._readNumber("stuck_hours", t("The number of hours")) };
  }

  /** The fields of the value follow its switch, and say what the chosen entity gives now. */
  _showValue() {
    const find = (selector) => this._dialog.querySelector(selector);
    const on = find("[name=value]").checked;
    find("[data-value]").hidden = !on;
    const state = this._hass.states[find("[name=value_entity]").value];
    const now = toNumber(state?.state);
    find("[data-value-now]").textContent = on && now !== null ? t("Now {value}.", { value: this._valueOf(state.entity_id, now) }) : "";
  }

  /** The limits as the rule has them. Throws when something is missing, or when no number could be fine. */
  _readValue() {
    const field = (name) => this._dialog.querySelector(`[name=${name}]`);
    const found = { value_entity: field("value_entity").value };
    if (!found.value_entity) throw mistake(t("Choose the value to watch."), field("value_entity"));
    for (const name of ["value_above", "value_below"]) {
      if (!field(name).checkValidity()) throw mistake(t("Enter a limit. With two, the one for under must be lower than the one for over."), field(name));
      if (field(name).value !== "") found[name] = Number(field(name).value);
    }
    const { value_above: above, value_below: below } = found;
    if ((above === undefined && below === undefined) || below >= above) throw mistake(t("Enter a limit. With two, the one for under must be lower than the one for over."), field(above === undefined ? "value_above" : "value_below"));
    found.value_minutes = this._readNumber("value_minutes", t("Minutes"));
    return found;
  }

  /** "If turning it on fails": only for a switch that Off Duty turns on, and no choice when it never reloads its integration. */
  _showOnFail() {
    const find = (selector) => this._dialog.querySelector(selector);
    const row = find("[data-on-fail]");
    const entity = find("[name=stay_entity]").value;
    row.hidden = !entity || !find("[name=turn_on]").value;
    if (row.hidden) return;
    // Undefined until the server was asked, null while it is.
    const why = this._plugs[entity];
    const never = { hub: N("Its integration is a hub: Off Duty does not reload it."), no_entry: N("This switch has no integration that Off Duty could reload.") }[why];
    find("[name=on_fail]").hidden = !!never;
    find("[data-on-fail-help]").textContent = t(never || N("A plug that hangs often answers again after a reload."));
    if (why === undefined) this._readPlug(find(".say").dataset.id, entity);
  }

  /** Ask the server whether Off Duty could reload the integration of this switch. */
  async _readPlug(id, entity) {
    const dialog = this._dialog;
    this._plugs[entity] = null;
    try {
      Object.assign(this._plugs, (await this._hass.callWS({ type: "off_duty/device", device_id: id, plugs: [entity] })).plugs);
    } catch (err) {
      // Not asked again for this switch: the choice stays, and the server never reloads what it must not.
      return;
    }
    if (this._dialog === dialog) this._showOnFail();
  }

  /** Ask the server whether the hosts in the editor answer, once somebody has stopped typing. */
  _readPings(id) {
    const dialog = this._dialog;
    const wanted = this._leavesNow().filter((condition) => condition.rule === "no_answer").map((condition) => condition.host).filter((host) => host && !hostProblem(host) && !(host in this._pings));
    clearTimeout(this._pingTimer);
    if (!wanted.length) return;
    this._pingTimer = setTimeout(async () => {
      if (this._dialog !== dialog) return;
      // Null while they are asked.
      for (const host of wanted) this._pings[host] = null;
      try {
        Object.assign(this._pings, (await this._hass.callWS({ type: "off_duty/device", device_id: id, hosts: [...new Set(wanted)] })).pings);
      } catch (err) {
        for (const host of wanted) delete this._pings[host];
      }
      if (this._dialog === dialog) this._say();
    }, 700);
  }

  /** The templates of the conditions that are chosen in the editor, as the server keeps them. */
  _templateTexts() {
    const dialog = this._dialog;
    if (!dialog.querySelector(".say[data-id]") || !this._templates) return [];
    if (this._kind() === "must_stay_on") return [];
    return this._leavesNow().filter((condition) => condition.rule === "template").map((condition) => condition.template).filter((text) => text && text.length <= TEMPLATE_LENGTH);
  }

  /** Ask the server what the templates in the editor give, once somebody has stopped typing. */
  _readTemplates(id) {
    const wanted = this._templateTexts().filter((text) => !(text in this._templates));
    clearTimeout(this._templateTimer);
    if (wanted.length) this._templateTimer = setTimeout(() => this._askTemplates(id, wanted), 700);
  }

  /** And again every few seconds while the editor is open: what a template reads changes, and only the server can work it out. */
  _freshTemplates() {
    const id = this._dialog?.querySelector(".say[data-id]")?.dataset.id;
    const old = id ? this._templateTexts().filter((text) => this._templates[text] && Date.now() - this._templates[text].at > TEMPLATE_AGE) : [];
    for (const text of old) this._templates[text].at = Date.now();
    if (old.length) this._askTemplates(id, old);
  }

  async _askTemplates(id, wanted) {
    const open = () => this._dialog.querySelector(".say[data-id]")?.dataset.id === id;
    if (!open()) return;
    const asked = this._templates;
    // Null while one is asked for the first time.
    for (const text of wanted) asked[text] ??= null;
    try {
      const found = (await this._hass.callWS({ type: "off_duty/device", device_id: id, templates: [...new Set(wanted)] })).templates;
      for (const text of wanted) asked[text] = { ...found[text], at: Date.now() };
    } catch (err) {
      for (const text of wanted) if (asked[text] === null) delete asked[text];
    }
    if (open()) this._say();
  }

  /** The access points of the conditions that are chosen in the editor. */
  _othersChosen() {
    if (!this._dialog.querySelector(".say[data-id]") || !this._others || this._kind() === "must_stay_on") return [];
    return [...new Set(this._leavesNow().filter((condition) => condition.rule === "gone" && condition.device).map((condition) => condition.device))];
  }

  /** Ask the server whether an access point is there. Again every few seconds while the editor is open: only it can tell. */
  _readOthers(id) {
    const wanted = this._othersChosen().filter((device) => !(device in this._others));
    if (wanted.length) this._askOthers(id, wanted);
  }

  _freshOthers() {
    const id = this._dialog?.querySelector(".say[data-id]")?.dataset.id;
    const old = id ? this._othersChosen().filter((device) => this._others[device] && Date.now() - this._others[device].at > TEMPLATE_AGE) : [];
    for (const device of old) this._others[device].at = Date.now();
    if (old.length) this._askOthers(id, old);
  }

  async _askOthers(id, wanted) {
    const open = () => this._dialog.querySelector(".say[data-id]")?.dataset.id === id;
    const asked = this._others;
    // Null while one is asked for the first time.
    for (const device of wanted) asked[device] ??= null;
    try {
      const found = (await this._hass.callWS({ type: "off_duty/device", device_id: id, others: wanted })).others_now;
      for (const device of wanted) asked[device] = { ...found[device], at: Date.now() };
    } catch (err) {
      for (const device of wanted) if (asked[device] === null) delete asked[device];
    }
    if (open()) this._say();
  }

  /** Why the server refuses a template, with the entity or the error it names. */
  _templateRefused(said) {
    const entity = said.refused === "template_own_domain" ? said.about : this._entityName(said.about);
    return t(TEMPLATE_REFUSED[said.refused] || said.refused, { entity, error: said.about });
  }

  /** What a rule with only a template would do right now, and what makes Home Assistant work the template out again. */
  _templateNow(text) {
    const said = this._templates?.[text];
    if (!said) return said === null ? t("Checking your template…") : "";
    if (said.refused) return this._templateRefused(said);
    const listens = [
      said.count ? tn(said.count, "It listens to {n} entity.", "It listens to {n} entities.") : "",
      said.domains.length ? t("It listens to every entity of: {kinds}.", { kinds: said.domains.join(", ") }) : "",
      said.time ? t("It is worked out again every minute.") : "",
    ];
    const now = said.unseen.length
      ? t("{entity} has no state to go by now, so the last answer stands.", { entity: this._entityName(said.unseen[0]) })
      : said.true
        ? t("Right now it is true, so off duty.")
        : said.plain
          ? t("Right now it is false, so on duty.")
          : t("Right now it gives “{result}”, which counts as false, so on duty.", { result: said.result });
    return [now, ...listens].filter(Boolean).join(" ");
  }

  /** The fields each kind of condition needs, with the choice to turn it round for the kinds that can be. */
  _conditionFields(id, rule, prefix) {
    const fields = this._plainFields(id, rule, prefix);
    const besides = this._atException();
    // An entity "is" or "is not": it asks that in its own line.
    for (const kind of TURNABLE.filter((one) => one !== "entity")) {
      const minutes = kind === "number" || kind === "away";
      fields[kind] += `<span class="unit line"><label class="tick"><input type="checkbox" name="${prefix}${kind}_not" ${rule.rule === kind && rule.negate ? "checked" : ""}> ${besides ? t("The other way round: on duty when this is not so") : t("The other way round: off duty when this is not so")}</label></span>
        ${minutes ? `<small data-turned="${prefix}${kind}_not">${besides ? t("The minutes still count for what is above. When they are over, the exception ends.") : t("The minutes still count for what is above. When they are over, the device is on duty.")}</small>` : ""}`;
    }
    return fields;
  }

  /** Which weeks the times count in: every week, the odd or the even ones, or so many days on and so many off. */
  _repeatFields({ weeks, cycle, public_holidays: way }, prefix) {
    const chosen = cycle ? "cycle" : weeks || "";
    const ways = [["", t("Every week")], ["odd", t("Odd weeks")], ["even", t("Even weeks")], ["cycle", t("Days on and off")]];
    const { on, off, from } = cycle || { on: 14, off: 14, from: new Date(this._today()).toISOString().slice(0, 10) };
    const days = (name, value, label) => `<label class="unit">${label} <input class="field" type="number" inputmode="numeric" name="${prefix}cycle_${name}" min="1" max="${MAX_CYCLE}" step="1" value="${value}"></label>`;
    return `<label class="unit line">${t("Repeat")} <select class="field" name="${prefix}repeat">${ways.map(([value, text]) => `<option value="${value}" ${value === chosen ? "selected" : ""}>${text}</option>`).join("")}</select></label>
        <span class="unit line" data-repeat="${prefix}repeat" data-is="cycle">${days("on", on, t("Days on"))} ${days("off", off, t("Days off"))}</span>
        <label class="unit line" data-repeat="${prefix}repeat" data-is="cycle">${t("First day on")} <input class="field" type="date" name="${prefix}cycle_from" min="2000-01-01" max="2099-12-31" value="${esc(from)}"></label>
        <small data-repeat="${prefix}repeat" data-is="weeks">${t("The week is that of the day it starts on. After a year with 53 weeks, two odd weeks follow each other.")}</small>
        <small data-repeat="${prefix}repeat" data-is="cycle">${t("The times count on the days on. The pattern goes on without an end, and also back before the first day.")}</small>${this._publicFields(way, prefix)}`;
  }

  /** What the times do on a public holiday. Only when a setting says which days those are, or the rule asks already. */
  _publicFields(way, prefix) {
    const { from, ahead } = this._data.public_holidays || {};
    if (!from && !way) return "";
    const ways = [["", t("Like any other day")], ["sunday", t("As a Sunday")], ["skip", t("These times do not count")]];
    const note = !from ? t("Settings do not say where public holidays come from, so every day counts as an ordinary day.") : ahead ? "" : t("A Workday sensor only knows today: days to come are not known.");
    return `<label class="unit line">${t("Public holidays")} <select class="field" name="${prefix}public">${ways.map(([value, text]) => `<option value="${value}" ${value === (way || "") ? "selected" : ""}>${text}</option>`).join("")}</select></label>
        ${note ? `<small data-public="${prefix}public">${note}</small>` : ""}`;
  }

  /** Midnight in UTC of the day it is where Home Assistant is. */
  _today() {
    const parts = new Intl.DateTimeFormat("en-GB", { timeZone: this._hass.config?.time_zone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
    const at = Object.fromEntries(parts.map((part) => [part.type, part.value]));
    return Date.UTC(at.year, at.month - 1, at.day);
  }

  _plainFields(id, rule, prefix) {
    const is = (name) => rule.rule === name;
    // An exception does the opposite of a condition, so what the fields mean is said the other way round.
    const besides = this._atException();
    const power = (s) => s.entity_id.startsWith("sensor.") && s.attributes.device_class === "power";
    // As with the states of an entity: the last one is in the field, the others are in the list before it.
    const used = (is("idle") && rule.states) || [];
    const costly = this._costly(rule);
    const pick = (name, accept, label, chosen = is(name)) => `<select class="field wide" name="${prefix}${name}_entity" aria-label="${label}">${this._laterOptions(`[name=${prefix}${name}_entity]`, id, chosen ? rule.entity : "", accept)}</select>`;
    return {
      plug_off: pick("plug_off", isSwitch, t("Plug")),
      plug_power: `<span class="unit"><input class="field" type="number" inputmode="decimal" name="${prefix}watts" min="0" max="1000" step="any" value="${rule.watts ?? 3}" aria-label="${t("Watts")}"> ${t("W for")}</span>
        <span class="unit"><input class="field" type="number" inputmode="decimal" name="${prefix}minutes" min="0" max="240" step="any" value="${rule.minutes ?? 2}" aria-label="${t("Minutes")}"> ${t("min")}</span>${pick("plug_power", power, t("Power sensor"))}`,
      times: `<span class="seg" role="radiogroup" aria-label="${t("What the times mean")}">${(besides ? [["", t("Between")], ["1", t("Outside")]] : [["", t("Off duty between")], ["1", t("On duty between")]]).map(([value, text]) => `<label><input type="radio" name="${prefix}on_duty" value="${value}" ${(is("times") && rule.on_duty ? "1" : "") === value ? "checked" : ""}><span>${text}</span></label>`).join("")}</span>
        <span class="unit">${t("from")} <input class="field" type="time" name="${prefix}start_time" required value="${is("times") ? esc(rule.start) : "23:00"}" aria-label="${t("From")}"></span>
        <span class="unit">${t("to")} <input class="field" type="time" name="${prefix}end_time" required value="${is("times") ? esc(rule.end) : "07:00"}" aria-label="${t("To")}"></span>
        <span class="week" role="group" aria-label="${t("Days it starts on")}">${WEEKDAYS.map((day) => `<label><input type="checkbox" name="${prefix}days" value="${day}" ${!is("times") || !rule.days || rule.days.includes(day) ? "checked" : ""}><span>${esc(this._weekday(day))}</span></label>`).join("")}</span>
        ${this._repeatFields(is("times") ? rule : {}, prefix)}
        ${besides ? `<small>${t("The days are the ones it starts on.")}</small>` : `<small data-duty="${prefix}on_duty" data-is="">${t("The days are the ones it starts on. If the device is on at these times, it is unloaded all the same.")}</small>
        <small data-duty="${prefix}on_duty" data-is="1">${t("The days are the ones it starts on. At every other time the device is unloaded, even if it is on.")}</small>`}`,
      dates: `<span class="unit">${t("from")} ${this._monthDayFields("start", is("dates") ? rule.start : "11-01", prefix)}</span><span class="unit">${t("to")} ${this._monthDayFields("end", is("dates") ? rule.end : "03-31", prefix)}</span>`,
      sun_down: this._sunFields(is("sun_down") ? rule : {}, prefix),
      follows: this._followFields(id, is("follows") ? rule : {}, prefix),
      away: this._awayFields(is("away") ? rule : null, prefix),
      calendar: `${pick("calendar", (s) => s.entity_id.startsWith("calendar."), t("Calendar"))}
        <span class="unit line"><label class="tick"><input type="checkbox" name="${prefix}calendar_only" ${is("calendar") && rule.word ? "checked" : ""}> ${t("Only events with the word")}</label>
          <input class="field" name="${prefix}calendar_word" maxlength="100" value="${esc(is("calendar") ? rule.word || "" : "")}" aria-label="${t("Word in the name of the event")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></span>
        <small>${besides ? t("On duty from the start to the end of each event. Capitals in the word do not matter.") : t("Off duty from the start to the end of each event. Capitals in the word do not matter.")}</small>${besides ? this._eventFields() : ""}`,
      no_answer: `<span class="unit">${t("address")} <input class="field host" name="${prefix}host" maxlength="253" value="${esc((is("no_answer") && rule.host) || this._host)}" placeholder="printer.local" aria-label="${t("Address or name on your network")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></span>
        <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}host_minutes" min="1" max="1440" step="any" value="${(is("no_answer") && rule.minutes) || 2}" aria-label="${t("Minutes without an answer")}"> ${t("min")}</span>
        ${this._host && !(is("no_answer") && rule.host && rule.host !== this._host) ? `<small>${t("Home Assistant knows this device at {host}. Check that it is right.", { host: esc(this._host) })}</small>` : ""}
        <small>${t("Asked once a minute with a ping. An address of your own network only.")}</small>
        <small>${t("A device that crashed does not answer either. Add “Its plug is off” as a second condition with And, so a real fault is not hidden.")}</small>`,
      template: `<textarea class="field wide code" name="${prefix}template" rows="3" maxlength="${TEMPLATE_LENGTH}" placeholder="{{ is_state('input_boolean.guests', 'off') }}" aria-label="${t("Template")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">${esc(is("template") ? rule.template : "")}</textarea>
        <small>${t("An entity of the device itself is refused, as in every rule.")}</small>
        ${besides ? "" : `<small>${t("A template that is true while the device is really broken hides the fault.")}</small>`}
        <small data-listens="${prefix}template"></small>`,
      entity: `<input class="field wide" name="${prefix}entity_entity" role="combobox" aria-expanded="false" aria-autocomplete="list" ${DROPS ? "data-list" : "list"}="all-entities" value="${esc(is("entity") ? rule.entity : "")}" placeholder="${t("Search for an entity…")}" aria-label="${t("Entity")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">
        ${this._attributeField("entity", is("entity") ? rule : {}, prefix)}
        <span class="unit line" data-states="${prefix}state"><select class="field" name="${prefix}entity_not" aria-label="${t("Is or is not")}">${[["", t("is")], ["1", t("is not")]].map(([value, text]) => `<option value="${value}" ${(is("entity") && rule.negate ? "1" : "") === value ? "selected" : ""}>${text}</option>`).join("")}</select> ${(is("entity") && rule.states ? rule.states : []).map(stateChip).join("")}<input class="field" name="${prefix}state" role="combobox" aria-expanded="false" aria-autocomplete="list" ${DROPS ? "data-list" : "list"}="${prefix}its-states" value="${esc(!is("entity") ? (besides ? "on" : "off") : rule.states ? "" : rule.state)}" aria-label="${t("State")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">
          <button class="btn soft" type="button" data-do="add-state"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Add a state")}</button></span><datalist id="${prefix}its-states"></datalist>`,
      number: `${pick("number", (s) => isNumber(s) || (isListed(s) && this._attributesOf(s, true).length > 0), t("Sensor or number"))}${this._attributeField("number", is("number") ? rule : {}, prefix)}
        <span class="unit"><select class="field" name="${prefix}number_side" aria-label="${t("Under or over")}">${[["below", t("under")], ["above", t("over")]].map(([value, text]) => `<option value="${value}" ${(is("number") && rule.above !== undefined ? "above" : "below") === value ? "selected" : ""}>${text}</option>`).join("")}</select>
          <input class="field" type="number" name="${prefix}number_limit" step="any" value="${(is("number") ? (rule.below ?? rule.above) : undefined) ?? ""}" aria-label="${t("Limit")}"> <span data-unit="${prefix}number_entity"></span></span>
        <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}number_minutes" min="0" max="1440" step="any" value="${(is("number") ? rule.minutes : undefined) ?? (besides ? 0 : 5)}" aria-label="${t("Minutes")}"> ${t("min")}</span>
        <small>${t("While the number is unavailable, the last answer stands.")}</small>`,
      price: `${pick("price", isPrice, t("Price of a kWh"), costly)}
        <span class="unit">${t("over")} <input class="field" type="number" name="${prefix}price_limit" step="any" value="${costly ? rule.above : ""}" aria-label="${t("Limit")}"> <span data-unit="${prefix}price_entity"></span></span>
        <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}price_minutes" min="0" max="1440" step="any" value="${(costly ? rule.minutes : undefined) ?? 5}" aria-label="${t("Minutes")}"> ${t("min")}</span>
        <small>${t("Off Duty does not switch the device off: your plug or an automation does.")}</small>
        <small>${t("While the number is unavailable, the last answer stands.")}</small>`,
      idle: `${pick("idle", () => true, t("Entity"))}
        <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}idle_hours" min="0.5" max="720" step="any" value="${is("idle") ? rule.hours : 3}" aria-label="${t("Hours")}"> ${t("h")}</span>
        <span class="unit line" data-states="${prefix}idle_state">${t("In use while it is")} ${used.slice(0, -1).map(stateChip).join("")}<input class="field" name="${prefix}idle_state" role="combobox" aria-expanded="false" aria-autocomplete="list" ${DROPS ? "data-list" : "list"}="${prefix}idle-its-states" value="${esc(used.at(-1) ?? "")}" placeholder="${t("Any change")}" aria-label="${t("In use while it is")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">
          <button class="btn soft" type="button" data-do="add-state"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Add a state")}</button></span><datalist id="${prefix}idle-its-states"></datalist>
        <small>${t("Without a state, every change of the entity counts as use. An entity of the device itself cannot be chosen: it goes away with the integration.")}</small>`,
      room: this._roomFields(id, is("room") ? rule : {}, prefix),
      gone: this._goneFields(is("gone") ? rule : {}, prefix),
    };
  }

  /** The rooms with a sensor that says whether somebody is there, its own room first. The server says which: not its own sensors. */
  _roomFields(id, rule, prefix) {
    const rooms = (this._rooms || []).map((room) => ({ ...room, name: this._roomName(room.id) })).sort(byName);
    const own = rooms.find((room) => room.id === this._device(id)?.area_id);
    const chosen = rule.room || own?.id || "";
    if (chosen && !rooms.some((room) => room.id === chosen)) rooms.unshift({ id: chosen, name: this._hass.areas?.[chosen] ? this._roomName(chosen) : t("{name} (not found)", { name: chosen }) });
    if (own) rooms.sort((a, b) => (b.id === own.id) - (a.id === own.id));
    const none = rooms.length ? t("Choose…") : t("No room has such a sensor");
    return `<select class="field wide" name="${prefix}room" aria-label="${t("Room")}">${chosen ? "" : `<option value="">${none}</option>`}${rooms.map((room) => `<option value="${esc(room.id)}" ${room.id === chosen ? "selected" : ""}>${esc(room.id === own?.id ? t("{room} (its own room)", { room: room.name }) : room.name)}</option>`).join("")}</select>
        <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}room_minutes" min="1" max="240" step="any" value="${rule.minutes ?? 30}" aria-label="${t("Minutes")}"> ${t("min")}</span>
        <small data-room="${prefix}room"></small>`;
  }

  /** Which sensors that are. Without any room to choose: what is needed for one. */
  _roomSaid(id) {
    const room = this._rooms?.find((one) => one.id === id);
    if (room) return `${tn(room.sensors.length, "Uses the {n} presence or motion sensor in {room}.", "Uses the {n} presence and motion sensors in {room}.", { room: this._roomName(id) })} ${t("One you add later counts too.")}`;
    if (id) return `${t(this._hass.areas?.[id] ? BROKEN.room_no_sensor : BROKEN.room_gone)}.`;
    return this._rooms?.length ? "" : t("Put a presence or motion sensor in a room of Home Assistant first. A sensor of the device itself does not count.");
  }

  /**
   * The devices something says about whether they are there, the one this device is reached through first and chosen.
   * The server says which, and nothing is guessed from names. For the rule of a label or a room there is no such one.
   */
  _goneFields(rule, prefix) {
    const all = (this._reached || []).map((one) => ({ ...one, name: this._watchedName(one.id) })).sort(byName);
    const own = all.filter((one) => one.via !== null).sort((a, b) => a.via - b.via);
    const chosen = rule.device || own[0]?.id || "";
    const option = (one) => `<option value="${esc(one.id)}" ${one.id === chosen ? "selected" : ""}>${esc(one.name)}</option>`;
    const group = (label, some) => (some.length ? `<optgroup label="${label}">${some.map(option).join("")}</optgroup>` : "");
    const lost = chosen && !all.some((one) => one.id === chosen) ? option({ id: chosen, name: t("{name} (not found)", { name: this._watchedName(chosen) }) }) : "";
    const none = all.length ? t("Choose…") : t("No other device says whether it is there");
    const rest = all.filter((one) => one.via === null);
    return `<select class="field wide" name="${prefix}gone_device" aria-label="${t("Access point")}">${chosen ? "" : `<option value="">${none}</option>`}${lost}${group(t("It is reached through"), own)}${group(t("Other devices are reached through"), rest.filter((one) => one.hub))}${group(t("Other devices"), rest.filter((one) => !one.hub))}</select>
        <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}gone_minutes" min="1" max="240" step="any" value="${rule.minutes ?? 10}" aria-label="${t("Minutes")}"> ${t("min")}</span>
        <small data-behind="${prefix}gone_device"></small>
        <small>${t("An access point, a switch or a repeater. Home Assistant needs to have a device for it, with something that says whether it is there. It needs no rule of its own.")}</small>`;
  }

  /** How many watched devices are gone with it. */
  _behindSaid(id) {
    const { behind = 0 } = this._reached?.find((one) => one.id === id) || {};
    return behind ? tn(behind, "{n} watched device is reached through it.", "{n} watched devices are reached through it.") : "";
  }

  /** The attributes an entity has now that a condition can go by, each with what it says. `numbers`: only those that are a number. */
  _attributesOf(state, numbers) {
    return Object.keys(state?.attributes || {})
      .filter((name) => !NOT_OFFERED.includes(name))
      .map((name) => ({ name, says: attributeSays(state.attributes[name]) }))
      .filter(({ says }) => says !== null && (!numbers || toNumber(says) !== null));
  }

  /** Look at the state of the entity, or at one of its attributes. Filled in by _showAttributes, once there is an entity. */
  _attributeField(kind, rule, prefix) {
    return `<select class="field wide" name="${prefix}${kind}_attribute" data-attributes="${prefix}${kind}_entity" aria-label="${t("What to look at")}" hidden><option value="${esc(rule.attribute || "")}" selected></option></select>`;
  }

  /** The choices of that field: the state, and the attributes the entity has now with what they say. Hidden when there is only the state. */
  _showAttributes() {
    for (const field of this._dialog.querySelectorAll("[data-attributes]")) {
      const entity = this._dialog.querySelector(`[name=${field.dataset.attributes}]`).value.trim();
      const state = this._hass.states[entity];
      const numbers = field.dataset.attributes.endsWith("number_entity");
      const key = `${entity} ${Boolean(state)}`;
      if (field.dataset.filled === key) continue;
      // The one of the rule stays, also when it is not there now. Another entity has other attributes.
      const found = this._attributesOf(state, numbers);
      const first = field.dataset.filled === undefined;
      const chosen = first || found.some(({ name }) => name === field.value) ? field.value : "";
      field.dataset.filled = key;
      if (chosen && !found.some(({ name }) => name === chosen)) found.unshift({ name: chosen });
      const options = found
        .map(({ name, says }) => ({ name, text: says === undefined ? t("{name} (not found)", { name: this._attributeName(state, name) }) : `${this._attributeName(state, name)}: ${cut([says].flat().join(", "))}` }))
        .sort((a, b) => a.name.localeCompare(b.name));
      // Of an entity whose state is no number there is only an attribute to look at.
      const stateToo = !numbers || !state || isNumber(state);
      field.innerHTML = `${stateToo ? `<option value="">${t("Its state")}</option>` : ""}${options.map(({ name, text }) => `<option value="${esc(name)}">${esc(text)}</option>`).join("")}`;
      field.value = chosen || (stateToo ? "" : options[0]?.name ?? "");
      field.hidden = !options.length;
      if (!numbers) this._offerStates?.();
    }
  }

  /** The watched devices this one can follow: not one that must stay on, and not one that follows this one. */
  _followFields(id, rule, prefix) {
    const rules = this._rules();
    const choices = this._data.devices.filter((d) => !this._followProblem(rules, id, d.id)).map((d) => ({ id: d.id, name: this._name(d.id, d.name) })).sort(byName);
    const broken = rule.device ? this._followProblem(rules, id, rule.device) : "";
    const none = choices.length ? t("Choose…") : t("No other watched device can be followed");
    return `<select class="field wide" name="${prefix}follows_device" aria-label="${t("Device to follow")}"><option value="">${none}</option>${choices.map((d) => `<option value="${esc(d.id)}" ${d.id === rule.device ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select>
      ${broken ? `<small class="bad">${t(BROKEN[broken])}</small>` : ""}${this._atException() ? "" : `<small>${t("Wakes with it too, after this device's own boot delay.")}</small>`}`;
  }

  /** The devices that have to be back before this one starts. The server says which can: not one that waits for this one. */
  _afterFields(rule, info) {
    const chosen = rule.start_after || [];
    const can = info.can_be_first || [];
    if (!chosen.length && (!can.length || info.never_unloaded)) return "";
    // One that is gone, or not watched any more, is there as long as somebody leaves it.
    const choices = [...new Set([...can, ...chosen])].map((id) => ({ id, name: this._data.devices.some((d) => d.id === id) ? this._watchedName(id) : t("{name} (not watched any more)", { name: this._watchedName(id) }) })).sort(byName);
    const field = (_, i) => `<select class="field" ${i ? `aria-label="${t("Start after")} (${formatNumber(i + 1)})"` : 'id="after"'} name="start_after" aria-describedby="after-says"><option value="">${i ? t("No other device") : t("No device")}</option>${choices.map((d) => `<option value="${esc(d.id)}" ${d.id === chosen[i] ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select>`;
    return `<div class="wakes" data-mode="off" data-unloads><label for="after"><b>${t("Start after")}</b></label>
            ${Array.from({ length: MAX_START_AFTER }, field).join("")}
            <small id="after-says">${t("Waits until these devices are back, such as a network switch, for {minutes} min at most. Then it starts anyway. When somebody wakes this device, it waits for nobody.", { minutes: START_AFTER_MINUTES })}</small></div>`;
  }

  /** Who has to be away, and for how long first. A new rule starts with the first person; without one it is everybody. */
  _awayFields(rule, prefix) {
    const people = this._people();
    const chosen = rule ? rule.person || "" : (people.find((p) => p.tracked)?.id ?? "");
    if (chosen && !people.some((p) => p.id === chosen)) people.unshift({ id: chosen, name: t("{name} (not found)", { name: chosen }), tracked: true });
    const option = (p) => `<option value="${esc(p.id)}" ${p.id === chosen ? "selected" : ""} ${p.tracked || p.id === chosen ? "" : "disabled"}>${esc(p.tracked ? p.name : t("{name} (no device tracker)", { name: p.name }))}</option>`;
    return `<select class="field wide" name="${prefix}away_person" aria-label="${t("Who is away")}">${people.map(option).join("")}<option value="" ${chosen ? "" : "selected"}>${t("Everybody (nobody is home)")}</option></select>
      <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}away_minutes" min="1" max="1440" step="any" value="${rule?.minutes ?? 5}" aria-label="${t("Minutes away")}"> ${t("min")}</span>
      <small data-away="${prefix}away_minutes"></small>`;
  }

  /** Minutes before or after sunset and sunrise, or the height of the sun instead. */
  _sunFields(rule, prefix) {
    const line = (end, word, minutes, sides, label, sideLabel) => `<span class="unit line">${word} <input class="field" type="number" inputmode="numeric" name="${prefix}sun_${end}" min="0" max="240" step="1" value="${Math.abs(minutes || 0)}" aria-label="${label}"> ${t("min")}
      <select class="field" name="${prefix}sun_${end}_side" aria-label="${sideLabel}">${sides.map(([value, text], i) => `<option value="${value}" ${(minutes ? (minutes < 0 ? "before" : "after") === value : !i) ? "selected" : ""}>${text}</option>`).join("")}</select></span>`;
    return `${line("start", t("starts"), rule.start_offset, [["after", t("after sunset")], ["before", t("before sunset")]], t("Minutes from sunset"), t("Before or after sunset"))}
      ${line("end", t("ends"), rule.end_offset, [["before", t("before sunrise")], ["after", t("after sunrise")]], t("Minutes from sunrise"), t("Before or after sunrise"))}
      <span class="unit line"><label class="tick"><input type="checkbox" name="${prefix}sun_height" ${rule.below === undefined ? "" : "checked"}> ${t("or use the height of the sun: below")}</label>
        <span class="unit"><input class="field" type="number" inputmode="decimal" name="${prefix}sun_below" min="-30" max="60" step="any" value="${rule.below ?? -6}" aria-label="${t("Height of the sun in degrees")}"> °</span></span>`;
  }

  /** The condition that is chosen in the form, or nothing while the editor shows the list of conditions. */
  _formKind() {
    const rule = this._dialog.querySelector("[name=rule]:checked")?.value;
    // Saved, tested and explained as the number condition it is.
    if (rule === "price") return "number";
    return rule === "hand" ? this._dialog.querySelector("[name=how]").value : rule || "";
  }

  /** Whether the way to a price is chosen in the form, which is a number condition with fields of its own. */
  _atPrice() {
    return this._dialog.querySelector("[name=rule]:checked")?.value === "price";
  }

  /** The rule that is chosen in the editor. */
  _kind() {
    return this._dialog.querySelector("[name=mode]:checked").value === "on" ? "must_stay_on" : this._formKind();
  }

  /* The conditions of the rule in the editor are in `_items`, each a condition or a group { join, conditions }, and
   * `_join` is how they are joined. The form shows one of them at a time: the one at `_at`, which is [item] or
   * [group, condition], or nothing while the list is shown. A rule of one condition is only that form.
   * The exceptions of the rule are apart from all that, in `_unless`: the place of one is ["x", exception]. */

  /** Whether an exception is one for the events of a calendar: the device comes back when one begins. */
  _hasEvent(unless = this._unless) {
    return unless.some((c) => c.rule === "calendar" && !c.negate);
  }

  /** What else happens for an event. These are settings of the rule: More options has the same ones, and `_passEvent` passes on what is chosen here. */
  _eventFields() {
    const main = (name) => this._dialog.querySelector(`.options [name=${name}]`);
    const [early, power, lan] = [main("start_early"), main("wake_switch"), main("wake_lan")];
    const on = this._eventSwitch && !!power?.value;
    return `<div class="event" data-event>
      ${early ? `<div class="set" data-unloads><div><label for="event-early"><b>${t("Start early")}</b></label><small>${t("Its integration starts this long before the event. The device stays off duty until then.")}</small></div>
        <span class="unit"><input class="field" id="event-early" name="event_early" type="number" inputmode="numeric" min="0" max="${MAX_START_EARLY}" step="1" value="${esc(early.value)}" placeholder="0"> ${t("min")}</span></div>` : ""}
      ${power ? `<label class="set"><div><b>${t("Turn on its plug for the event")}</b><small>${t("By itself, without anybody asking for it: at the early start, or when the event begins. Only when the device is off duty and its plug is off, and once for each event. Off Duty never switches it off again.")}</small></div>
        <input type="checkbox" name="event_switch" role="switch" ${on ? "checked" : ""}></label>
        <select class="field wide" name="event_plug" aria-label="${t("The plug to turn on")}" ${on ? "" : "hidden"}>${this._entityOptions(this._editing, power.value, () => false, false, t("No switch"))}</select>` : ""}
      ${lan ? `<label class="set"><div><b>${t("Wake it over the network")}</b><small>${t("The signal is sent at the same moment, or just after its plug is on.")}</small></div>
        <input type="checkbox" name="event_lan" role="switch" ${lan.checked ? "checked" : ""}></label>` : ""}</div>`;
  }

  /** What is chosen for an event goes to the same settings under More options, where it is read when the rule is saved. */
  _passEvent() {
    const find = (selector) => this._dialog.querySelector(selector);
    const block = find("[data-event]");
    const says = find("[data-event-says]");
    if (block) {
      block.hidden = this._formKind() !== "calendar" || find("[name=calendar_not]").checked;
      const [early, power, plug, lan] = ["event_early", "event_switch", "event_plug", "event_lan"].map((name) => find(`[name=${name}]`));
      if (!block.hidden && early) find(".options [name=start_early]").value = early.value;
      if (!block.hidden && lan) find(".options [name=wake_lan]").checked = lan.checked;
      if (!block.hidden && power) {
        plug.hidden = !power.checked;
        const field = find(".options [name=wake_switch]");
        if (power.checked) {
          if (!plug.dataset.filled) {
            // Not before it is shown: a big home has thousands. The plugs the rule reads come first.
            plug.dataset.filled = "1";
            const plugs = this._items.flatMap((item) => item.conditions || [item]).filter((c) => c.rule === "plug_off").map((c) => c.entity).filter(Boolean);
            plug.innerHTML = this._entityOptions(this._editing, plug.value || plugs[0] || "", isSwitch, false, t("No switch"), plugs);
          }
          if (plug.value !== field.value) {
            field.innerHTML = this._entityOptions(this._editing, plug.value, () => false, false, t("No switch"));
            this._wakeFilled = null;
          }
        }
        this._eventSwitch = power.checked;
      }
    }
    if (says) {
      const on = this._eventSwitch && this._hasEvent(this._at && this._atException() ? [...this._unless.filter((_, i) => i !== this._at[1]), ...(block && !block.hidden ? [{ rule: "calendar" }] : [])] : this._unless);
      says.hidden = !on;
      find("[data-wake-says]").hidden = on;
    }
  }

  /** Whether the form shows an exception, and not a condition of the rule. */
  _atException() {
    return this._at?.[0] === "x";
  }

  _total() {
    return this._items.reduce((count, item) => count + (item.conditions?.length ?? 1), 0);
  }

  _single() {
    return this._items.length === 1 && !this._items[0].conditions;
  }

  /** The list a place is in, and where in it. */
  _place([item, member]) {
    if (item === "x") return [this._unless, member];
    return member === undefined ? [this._items, item] : [this._items[item].conditions, member];
  }

  /** The items with what the form says now for the one it shows. Throws when that one is not filled in. */
  _itemsNow() {
    const items = this._items.map((item) => (item.conditions ? { ...item, conditions: [...item.conditions] } : item));
    if (this._at && !this._atException()) {
      const [list, index] = this._at.length === 1 ? [items, this._at[0]] : [items[this._at[0]].conditions, this._at[1]];
      list[index] = this._readCondition(this._formKind(), "");
    }
    return items;
  }

  /** The exceptions with what the form says now for the one it shows. Throws when that one is not filled in. */
  _unlessNow() {
    const unless = [...this._unless];
    if (this._atException()) unless[this._at[1]] = this._readCondition(this._formKind(), "");
    return unless;
  }

  /** The conditions and the exceptions in the editor as they are now. While the form is not filled in, as they were. */
  _leavesNow() {
    let [items, unless] = [this._items, this._unless];
    try {
      [items, unless] = [this._itemsNow(), this._unlessNow()];
    } catch {
      // A field is empty or wrong: the sentence on top says which.
    }
    return [...items.flatMap((item) => item.conditions || [item]), ...unless];
  }

  /** The same, but while the form is not filled in, the kind that is chosen in it. */
  _leavesChosen() {
    let [items, unless] = [this._items, this._unless];
    try {
      [items, unless] = [this._itemsNow(), this._unlessNow()];
    } catch {
      items = this._items.map((item) => (item.conditions ? { ...item, conditions: [...item.conditions] } : item));
      unless = [...this._unless];
      const [list, index] = this._atException() ? [unless, this._at[1]] : this._at.length === 1 ? [items, this._at[0]] : [items[this._at[0]].conditions, this._at[1]];
      list[index] = { rule: this._formKind() };
    }
    return [...items.flatMap((item) => item.conditions || [item]), ...unless];
  }

  /** Whether the form shows this condition as "electricity costs more than": what that choice makes, also when it was made as a number. */
  _costly(c) {
    const state = this._hass.states[c.entity];
    return c.rule === "number" && c.above !== undefined && !c.attribute && !c.negate && !!state && isPrice(state);
  }

  /** A condition as a line in the list: what it looks at, and its own choice in a few words. */
  _line(c, besides = false) {
    const name = (id) => (id ? this._entityName(id) : "");
    // By its own name, with what is in it beside that.
    if (c.saved !== undefined) return c.rule === "saved" ? [t(SAVED), t("not there any more")] : [this._savedName(c.saved), this._condition(c, true, true)];
    if (besides && c.on_duty) return [t(CONDITIONS.times), this._condition(c)];
    // The title says what it looks at, not that it is so.
    if (c.negate) return [t(CONDITIONS[c.rule]), this._condition(c, true, true)];
    switch (c.rule) {
      case "plug_power":
        return [t(CONDITIONS.plug_power), [`${formatNumber(c.watts)} ${t("W for")} ${formatNumber(c.minutes)} ${t("min")}`, name(c.entity)].filter(Boolean).join(" · ")];
      case "times":
        return [c.on_duty ? t("On duty between") : t(CONDITIONS.times), [t("{start} to {end}", { start: this._clock(c.start), end: this._clock(c.end) }), this._daysSaid(c)].filter(Boolean).join(" · ")];
      case "dates":
        return [t(CONDITIONS.dates), t("{start} to {end}", { start: this._monthDay(c.start), end: this._monthDay(c.end) })];
      case "sun_down":
        return [t(CONDITIONS.sun_down), c.below !== undefined || c.start_offset || c.end_offset ? this._condition(c) : ""];
      case "entity":
        return [t(CONDITIONS.entity), `${name(readsOf(c))}: ${statesOf(c).join(", ")}`];
      case "number":
        return [t(!besides && this._costly(c) ? COSTLY : CONDITIONS.number), `${name(readsOf(c))} ${c.below !== undefined ? "<" : ">"} ${this._limit(c)} · ${formatNumber(c.minutes ?? 5)} ${t("min")}`];
      case "idle":
        return [t(CONDITIONS.idle), [name(c.entity), c.states?.join(", "), `${formatNumber(c.hours)} ${t("h")}`].filter(Boolean).join(" · ")];
      case "room":
        return [t(CONDITIONS.room), `${this._roomName(c.room)} · ${formatNumber(c.minutes)} ${t("min")}`];
      case "follows":
        return [t(CONDITIONS.follows), this._watchedName(c.device)];
      case "gone":
        return [t(CONDITIONS.gone), `${this._watchedName(c.device)} · ${formatNumber(c.minutes)} ${t("min")}`];
      case "away":
        return [t(CONDITIONS.away), c.person ? name(c.person) : t("Everybody")];
      case "calendar":
        return [t(CONDITIONS.calendar), c.word ? `${name(c.entity)} · “${c.word}”` : name(c.entity)];
      case "no_answer":
        return [t(CONDITIONS.no_answer), c.host];
      case "template":
        return [t(CONDITIONS.template), c.template.trim().split("\n")[0]];
      case "switch":
        return [t("With a switch for automations"), ""];
      case "manual":
        return [t("By hand, in this panel"), ""];
      default:
        return [t(CONDITIONS[c.rule] || c.rule), name(c.entity)];
    }
  }

  /**
   * How can Home Assistant tell that it is off? The ways that fit this device and this home, each with the rule it
   * leads to. Not for the rule of a label or a room: what fits differs from device to device.
   */
  _ways() {
    if (this._group) return [];
    const states = Object.values(this._hass.states);
    const through = this._reached?.find((one) => one.via === 0);
    return [
      states.some(isSwitch) && [t("You switch it off with a smart plug"), t("The surest way: the plug says so itself."), { rule: "plug_off" }],
      states.some((s) => s.entity_id.startsWith("sensor.") && s.attributes.device_class === "power") && [t("It is on a plug that measures power"), t("In standby it draws next to nothing. Also for a TV that still answers on the network in standby."), { rule: "plug_power" }],
      !this._behindHub && [t("You switch it off at the wall, or on the device itself"), t("Off Duty asks the device on your network whether it is there. It cannot tell a fault from off."), { rule: "no_answer", host: this._host }],
      this._tracker && [t("Your router sees when it leaves the network"), t("Goes by {entity}. A router can take some minutes to notice.", { entity: this._entityName(this._tracker) }), { rule: "entity", entity: this._tracker, state: "not_home" }],
      !this._behindHub && through && [t("Its access point is switched off with it"), t("Goes by {device}, which it is reached through.", { device: this._watchedName(through.id) }), { rule: "gone", device: through.id, minutes: 10 }],
      [t("Another integration knows whether it is on"), t("Choose an entity that keeps working while this device is off, not one of its own."), { rule: "entity", entity: "", state: "off" }],
    ].filter(Boolean);
  }

  _waysHtml() {
    const ways = this._ways();
    if (!ways.length) return "";
    return `<details class="ways"><summary>${t("How can Home Assistant tell it is off?")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
      ${ways.map(([title, text], i) => `<div class="set"><div><b>${title}</b><small>${esc(text)}</small></div><button class="btn soft" type="button" data-do="way" data-at="${i}" aria-label="${esc(t("Use: {name}", { name: title }))}">${t("Use")}</button></div>`).join("")}</details>`;
  }

  /**
   * Ready starts for a new rule: only the ones this device and this home can use. Each is a rule as it is stored,
   * so its line says what it fills in. `whole` also includes the other devices of the integration, and `choose`
   * is what is left for somebody to choose. A rule for a label or a room gets none with a plug: devices rarely share one.
   */
  _starts() {
    const some = (accept) =>
      !this._group &&
      Object.values(this._hass.states).some((s) => {
        const entity = this._hass.entities?.[s.entity_id];
        return accept(s) && entity?.platform !== "off_duty" && entity?.device_id !== this._editing;
      });
    const plug = some(isSwitch) && t("Still to choose: the plug");
    const power = some((s) => s.entity_id.startsWith("sensor.") && s.attributes.device_class === "power") && t("Still to choose: the power sensor");
    const latitude = this._hass.config?.latitude ?? 50;
    // South of the equator the winter is in the middle of the year, and between the tropics there is none.
    const winter = latitude < 0 ? { start: "05-01", end: "09-30" } : { start: "11-01", end: "03-31" };
    return [
      plug && { name: t("TV behind a plug"), icon: "television", rule: { rule: "plug_off", entity: "" }, choose: plug },
      power && { name: t("TV or console in standby"), icon: "television-off", rule: { rule: "plug_power", entity: "", watts: 3, minutes: 2 }, choose: power },
      plug && this._dialog.querySelector("[name=whole]") && { name: t("3D printer with all its devices"), icon: "printer-3d", rule: { rule: "plug_off", entity: "" }, whole: true, choose: plug },
      { name: t("Office printer in the week"), icon: "printer", rule: { rule: "times", start: "08:00", end: "17:00", on_duty: true, days: ["mon", "tue", "wed", "thu", "fri"] } },
      { name: t("Christmas lights"), icon: "string-lights", rule: { rule: "dates", start: "01-07", end: "11-30" } },
      Math.abs(latitude) > 23.4 && { name: t("Garden fountain, off in winter"), icon: "fountain", rule: { rule: "dates", ...winter } },
      { name: t("Solar inverter"), icon: "solar-power", rule: { rule: "sun_down" } },
      this._people().some((p) => p.tracked) && { name: t("Games console while nobody is home"), icon: "gamepad-variant", rule: { rule: "away", minutes: 5 } },
    ].filter(Boolean);
  }

  _startsHtml() {
    const row = ({ name, icon, rule, whole, choose }, i) => {
      const says = [...this._line(rule), whole && t("Include all devices of this integration"), choose].filter(Boolean).join(" · ");
      return `<div class="set"><span class="ico"><ha-icon aria-hidden="true" icon="mdi:${icon}"></ha-icon></span><div><b>${name}</b><small>${esc(says)}</small></div><button class="btn soft" type="button" data-do="start" data-at="${i}" aria-label="${esc(t("Use: {name}", { name }))}">${t("Use")}</button></div>`;
    };
    return `<summary>${t("Start from an example")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
      <small>${t("Fills in the rule below, for you to check. Nothing is saved until you press Save.")}</small>${this._starts().map(row).join("")}`;
  }

  /** Fill in the editor with a ready start, in place of the one condition it shows. */
  _useStart({ rule, whole, choose }) {
    // A plug that is chosen already, by somebody or by a suggestion, stays.
    const entity = choose && this._formKind() === rule.rule ? this._dialog.querySelector(`[name=${rule.rule}_entity]`).value : "";
    this._items = [choose ? { ...rule, entity } : { ...rule }];
    this._at = [0];
    // Taken away again by another start, unless somebody turned it on.
    const all = this._dialog.querySelector("[name=whole]");
    if (whole) {
      this._wholeGiven ||= !all.checked;
      all.checked = true;
    } else if (this._wholeGiven) {
      this._wholeGiven = all.checked = false;
    }
    this._edited = true;
    this._dialog.querySelector("[data-starts]").open = false;
    this._show("[name=rule]:checked");
    // What is left to choose is where the keyboard goes on.
    if (choose && !entity) this._dialog.querySelector(`[name=${rule.rule}_entity]`).focus();
  }

  /**
   * The rule from a sentence (from_sentence.py), only with an AI in Home Assistant. It says what goes to which one, and
   * nothing goes there before the button is pressed. Not for a label or a room: there is no one device to tell about.
   */
  _sentenceFold(ai) {
    if (!ai) return "";
    return `<details class="sentence" data-main data-sentence data-ai="${esc(ai.entity)}"><summary>${t("Describe it in a sentence")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
      <textarea class="field note" name="sentence" rows="2" maxlength="${MAX_SENTENCE}" dir="auto" aria-label="${t("When is it off duty?")}" aria-describedby="sentence-goes" placeholder="${t("For example: off when its plug is off after 22:00")}"></textarea>
      <small id="sentence-goes">${t("When you press “Fill in”, {name} gets this sentence, the name of the device, and the names and ids of {n} entities at most that may fit. No states, addresses, people or notes.", { name: `<b><bdi>${esc(ai.name)}</bdi></b>`, n: formatNumber(MAX_NAMED) })}</small>
      <div class="adds"><button class="btn soft" type="button" data-do="sentence">${t("Fill in")}</button><button class="btn" type="button" data-do="sentence-names">${t("Show what is sent")}</button><button class="btn" type="button" data-do="sentence-undo" hidden>${t("Undo")}</button></div>
      <p role="status"></p><ul tabindex="0" aria-label="${t("What is sent")}" hidden></ul></details>`;
  }

  /** What goes to the AI for the sentence as it is now, or with `ask` the question itself. An answer that comes too late changes nothing. */
  async _askSentence(ask) {
    const form = this._dialog.querySelector("form");
    const fold = form.querySelector("[data-sentence]");
    const status = fold.querySelector("[role=status]");
    const list = fold.querySelector("ul");
    const field = fold.querySelector("textarea");
    const text = field.value.trim();
    // Pressed twice: the answer is on its way.
    if (fold.dataset.waits) return;
    if (!text) {
      status.textContent = t("Write first when the device is off duty.");
      field.focus();
      return;
    }
    const button = fold.querySelector("[data-do=sentence]");
    // Closed, or something else is in the dialog. Or it must stay on now, and the rule is not shown.
    const late = () => !this._dialog.open || !this._dialog.contains(form) || this._kind() === "must_stay_on";
    const message = { device_id: this._editing, text };
    fold.dataset.waits = "1";
    // Not disabled: the keyboard would lose its place.
    button.setAttribute("aria-disabled", "true");
    status.textContent = ask ? t("Waiting for {name}…", { name: fold.querySelector("small bdi").textContent }) : t("Loading…");
    let said = "";
    try {
      if (ask) {
        const { rule } = await this._hass.callWS({ type: "off_duty/sentence", ai: fold.dataset.ai, ...message });
        if (!late()) {
          this._fillSentence(rule);
          said = t("Filled in below. Read it before you save: an AI can be wrong.");
        }
      } else {
        const names = await this._hass.callWS({ type: "off_duty/sentence/names", ...message });
        const device = this._device(message.device_id);
        // Somebody may have typed on: then it is another list.
        if (field.value.trim() === text) {
          list.innerHTML = `<li><bdi>${esc(text)}</bdi></li><li><bdi>${esc(device?.name_by_user || device?.name || message.device_id)}</bdi></li>${names.map(({ entity, name }) => `<li><bdi>${esc(name)}</bdi> <small dir="ltr" translate="no">${esc(entity)}</small></li>`).join("")}`;
          list.hidden = false;
        }
      }
    } catch (err) {
      said = t(problem(this._refusal(err)));
    }
    delete fold.dataset.waits;
    button.removeAttribute("aria-disabled");
    status.textContent = said;
  }

  /** Put the rule of an answer in the editor, in place of its conditions and exceptions. The rest of the rule stays, and so does what was there, for Undo. */
  _fillSentence(rule) {
    const find = (selector) => this._dialog.querySelector(selector);
    const [wait, early] = [find("[name=wait]"), find(".options [name=start_early]")];
    const nodes = document.createDocumentFragment();
    // The fields themselves, with what was typed in them, right or wrong.
    if (this._at) nodes.append(...find("[data-form]").childNodes);
    const kept = ["_items", "_unless", "_join", "_at", "_fresh", "_earlyGiven", "_eventSwitch"];
    this._beforeSentence = { state: structuredClone(Object.fromEntries(kept.map((key) => [key, this[key]]))), lists: new Map(this._lists), nodes, wait: wait.value, early: early?.value };
    this._items = shape(rule).items;
    this._unless = exceptionsOf(rule);
    this._join = withoutExceptions(rule).join === "or" ? "or" : "and";
    this._at = this._single() ? [0] : null;
    this._fresh = false;
    if (rule.wait) wait.value = rule.wait;
    // It came with an event that is not in the rule any more.
    if (this._earlyGiven && early.value === "10") early.value = "";
    this._earlyGiven = false;
    this._edited = true;
    find("[data-do=sentence-undo]").hidden = false;
    this._show();
  }

  _undoSentence() {
    const find = (selector) => this._dialog.querySelector(selector);
    const { state, lists, nodes, wait, early } = this._beforeSentence;
    this._beforeSentence = null;
    Object.assign(this, state);
    find("[name=wait]").value = wait;
    if (early !== undefined) find(".options [name=start_early]").value = early;
    this._show();
    if (this._at) {
      find("[data-form]").replaceChildren(nodes);
      this._lists = lists;
      this._refresh();
    }
    find("[data-do=sentence-undo]").hidden = true;
    find("[data-sentence] [role=status]").textContent = "";
    find("[data-do=sentence]").focus();
  }

  /** The choice of conditions with their fields, for the one condition the form shows. */
  _formHtml(id) {
    const [list, index] = this._place(this._at);
    const rule = list[index];
    const known = this._data.devices.find((d) => d.id === id);
    const total = this._total();
    const chosen = rule.saved !== undefined ? "saved" : rule.rule === "manual" || rule.rule === "switch" ? "hand" : !this._atException() && this._costly(rule) ? "price" : rule.rule;
    const opt = (value, label, more = "") => `<div class="opt"><input type="radio" name="rule" id="r-${value}" value="${value}" ${chosen === value ? "checked" : ""}>
      <label for="r-${value}">${label}</label>${more ? `<div class="more">${more}</div>` : ""}</div>`;
    const option = (value, label, more = "") => `<option value="${value}" ${value === rule.rule ? "selected" : ""} ${more}>${label}</option>`;
    const fields = this._conditionFields(id, rule, "");
    const kinds = Object.entries(CONDITIONS);
    if (this._atSaved()) return `<legend>${t("Off duty when")}</legend>${kinds.filter(([value]) => SAVABLE.includes(value)).map(([value, label]) => opt(value, t(label), fields[value])).join("")}`;
    const saved = this._savedFields(rule);
    // By hand is a rule of its own. With a switch it can have one more condition, as ever, and it is never in a group.
    const byHand = !this._group && this._at.length === 1 && !this._at[0] && total <= 2 && !this._items.some((item) => item.conditions);
    if (this._atException()) {
      // Which of them it is matters to nobody: one of them is enough.
      return `<legend>${t("Never off duty")}</legend>${kinds.filter(([value]) => EXCEPTIONS.includes(value)).map(([value, label]) => opt(value, t(label), fields[value])).join("")}${saved && opt("saved", t(SAVED), saved)}`;
    }
    // Most homes have no price in Home Assistant: they do not see the choice.
    const prices = Object.values(this._hass.states).some(isPrice);
    const place = { n: this._items.slice(0, this._at[0]).reduce((count, item) => count + (item.conditions?.length ?? 1), 0) + (this._at[1] ?? 0) + 1, count: total };
    return `<legend>${total > 1 ? t("Condition {n} of {count}", place) : t("Off duty when")}</legend>
      ${this._waysHtml()}
      ${kinds.map(([value, label]) => opt(value, t(label), fields[value]) + (value === "number" && prices ? opt("price", t(COSTLY), fields.price) : "")).join("")}${saved && opt("saved", t(SAVED), saved)}
      ${byHand ? opt("hand", t("I decide, by hand or with an automation"), `<select class="field wide" name="how" aria-label="${t("How")}">${option("manual", t("By hand, in this panel"), total > 1 ? "disabled" : "")}${option("switch", t("With a switch for automations"))}</select>
        <span class="more" data-how="manual">${this._untilFields(`<option value="">${known?.by_hand ? t("as it is now") : t("not now")}</option>`)}</span>
        <span data-how="switch">${t("Off Duty creates a switch for your automations to turn on and off.")}</span>`) : ""}`;
  }

  /** Whether a saved condition can be turned round and be an exception: not an empty room or an access point. */
  _canTurn(one) {
    return EXCEPTIONS.includes(opened(one.condition).rule);
  }

  /** The choice between the saved conditions. Nothing at all as long as there is none: then nobody has to read about them here. */
  _savedFields(rule) {
    const all = this._savedOnes().filter((one) => !this._atException() || this._canTurn(one)).sort(byName);
    const lost = rule.saved !== undefined && !all.some((one) => one.id === rule.saved);
    if (!all.length && !lost) return "";
    const first = lost ? `<option value="">${t("{name} (not found)", { name: t(SAVED) })}</option>` : rule.saved === undefined ? `<option value="">${t("Choose…")}</option>` : "";
    return `<select class="field wide" name="saved_id" aria-label="${t(SAVED)}">${first}${all.map((one) => `<option value="${esc(one.id)}" ${one.id === rule.saved ? "selected" : ""}>${esc(one.name)}</option>`).join("")}</select>
        <small data-saved-says></small>
        <span class="unit line" data-saved-turn><label class="tick"><input type="checkbox" name="saved_not" ${rule.turned ? "checked" : ""}> ${this._atException() ? t("The other way round: on duty when this is not so") : t("The other way round: off duty when this is not so")}</label></span>
        <small>${t("Change it in Settings, for all its rules at once.")}</small>`;
  }

  /** The conditions as a list, with how they are joined between them. A group is a box of its own. */
  _listHtml() {
    const total = this._total();
    const hand = ["manual", "switch"].includes(this._items[0].rule);
    const room = !hand && total < MAX_CONDITIONS;
    const seg = (name, value, label) => `<div class="seg" role="radiogroup" aria-label="${label}">${[["and", t("And")], ["or", t("Or")]].map(([key, text]) => `<label><input type="radio" name="${name}" value="${key}" ${key === value ? "checked" : ""}><span>${text}</span></label>`).join("")}</div>`;
    // One choice for the whole list: it is made between the first two, and repeated in words after that.
    const between = (index, name, value, label) => (!index ? "" : index === 1 ? seg(name, value, label) : `<div class="also">${value === "and" ? t("And") : t("Or")}</div>`);
    const icon = (what, at, label, shape) => `<button class="menu" type="button" data-do="${what}" data-at="${at}" aria-label="${esc(label)}" title="${esc(label)}"><ha-icon aria-hidden="true" icon="mdi:${shape}"></ha-icon></button>`;
    const row = (c, at, first) => {
      const [title, value] = this._line(c);
      const name = value ? `${title} (${value})` : title;
      return `<div class="cond"><span class="what"><b>${esc(title)}</b>${value ? `<span class="chip">${esc(value)}</span>` : ""}</span>
        <span class="end">${first || hand ? "" : icon("up-condition", at, t("Move up: {name}", { name }), "arrow-up")}${total > 1 ? icon("drop-condition", at, t("Remove: {name}", { name }), "close") : ""}<button class="btn" type="button" data-do="change-condition" data-at="${at}" aria-label="${esc(t("Change: {name}", { name }))}">${t("Change")}</button></span></div>`;
    };
    const group = (g, i) => `<div class="grp" role="group" aria-label="${t("Group")}">
        ${g.conditions.map((c, j) => between(j, `gjoin${i}`, g.join, t("How the conditions of the group are joined")) + row(c, `${i}.${j}`, !j)).join("")}
        <div class="end">${i ? icon("up-condition", i, t("Move the group up"), "arrow-up") : ""}${room ? `<button class="btn" type="button" data-do="add-condition" data-at="${i}"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Add a condition")}</button>` : ""}
          ${g.conditions.length === 1 ? `<button class="btn" type="button" data-do="ungroup" data-at="${i}">${t("Ungroup")}</button>` : ""}<button class="btn danger" type="button" data-do="drop-group" data-at="${i}">${t("Remove group")}</button></div></div>`;
    return this._items.map((item, i) => between(i, "join", this._join, t("How the conditions are joined")) + (item.conditions ? group(item, i) : row(item, String(i), !i))).join("");
  }

  /** The exceptions of the rule, below its conditions: a line each, and the button for one more. */
  _unlessHtml() {
    const icon = (at, label) => `<button class="menu" type="button" data-do="drop-condition" data-at="${at}" aria-label="${esc(label)}" title="${esc(label)}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button>`;
    const row = (c, i) => {
      const [title, value] = this._line(c, true);
      const name = value ? `${title} (${value})` : title;
      return `${i ? `<div class="also">${t("Or")}</div>` : ""}<div class="cond"><span class="what"><b>${esc(title)}</b>${value ? `<span class="chip">${esc(value)}</span>` : ""}</span>
        <span class="end">${icon(`x.${i}`, t("Remove: {name}", { name }))}<button class="btn" type="button" data-do="change-condition" data-at="x.${i}" aria-label="${esc(t("Change: {name}", { name }))}">${t("Change")}</button></span></div>`;
    };
    const power = this._eventSwitch && this._hasEvent() && this._dialog.querySelector(".options [name=wake_switch]")?.value;
    const event = !this._hasEvent() && this._unless.length < MAX_EXCEPTIONS ? `<button class="btn soft" type="button" data-do="add-event"><ha-icon aria-hidden="true" icon="mdi:calendar-clock"></ha-icon> ${t("Wake it for an event")}</button>` : "";
    return `${this._unless.length ? `<b id="unless-title">${t("Never off duty")}</b>${this._unless.map(row).join("")}<small>${t("While one of these is so, the device is on duty, whatever the rule says.")}</small>` : ""}${power ? `<small>${esc(t("{entity} is turned on by itself for an event, if it is off.", { entity: this._entityName(power) }))}</small>` : ""}
      ${this._unless.length < MAX_EXCEPTIONS ? `<button class="btn soft" type="button" data-do="add-exception"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Add an exception")}</button>${event}` : `<small>${t("A rule can have {n} exceptions at most.", { n: MAX_EXCEPTIONS })}</small>`}`;
  }

  /** Show the form for one condition, or the list of all of them. `focus` says where the keyboard goes on. */
  _show(focus) {
    const find = (selector) => this._dialog.querySelector(selector);
    const besides = this._atException();
    const sub = Boolean(this._at) && (besides || !this._single());
    find("form").classList.toggle("sub", sub);
    find("[data-view=form]").hidden = !this._at;
    find("[data-view=list]").hidden = Boolean(this._at);
    // Only one of the two is there: both have a choice between And and Or with the same name.
    find("[data-form]").innerHTML = this._at ? this._formHtml(this._editing) : "";
    find("[data-keep]").innerHTML = "";
    find("[data-view=list]").innerHTML = this._at ? "" : this._listHtml();
    const unless = find("[data-unless]");
    unless.innerHTML = this._unlessHtml();
    for (const [name, value] of [["role", "group"], ["aria-labelledby", "unless-title"]]) this._unless.length ? unless.setAttribute(name, value) : unless.removeAttribute(name);
    let between = "";
    if (sub && !besides) {
      const [list] = this._place(this._at);
      const [name, value, label] = this._at.length === 1 ? ["join", this._join, t("How the conditions are joined")] : [`gjoin${this._at[0]}`, this._items[this._at[0]].join, t("How the conditions of the group are joined")];
      if (list.length > 1) between = `<div class="seg" role="radiogroup" aria-label="${label}">${[["and", t("And")], ["or", t("Or")]].map(([key, text]) => `<label><input type="radio" name="${name}" value="${key}" ${key === value ? "checked" : ""}><span>${text}</span></label>`).join("")}</div>`;
    }
    find("[data-between]").innerHTML = between;
    find("[data-sub]").hidden = !sub;
    if (this._at) {
      if (find("[name=until]")) this._bindUntil();
      this._bindEntity("");
    }
    this._refresh();
    if (sub) find(".body").scrollTop = 0;
    if (focus === "[name=rule]:checked") this._showChosen();
    if (focus) (find(focus) || find("[data-do=add-condition]") || find("#title")).focus();
  }

  /** Keep the chosen condition and its fields in view. */
  _showChosen() {
    this._dialog.querySelector("[name=rule]:checked")?.closest(".opt").scrollIntoView({ block: "nearest" });
  }

  /** The fields of the condition in the form: which of them count, and what is said beside them. */
  _refreshFields() {
    const id = this._editing;
    const find = (selector) => this._dialog.querySelector(selector);
    for (const el of this._dialog.querySelectorAll("[data-duty]")) el.hidden = el.dataset.is !== find(`[name=${el.dataset.duty}]:checked`).value;
    if (this._at) {
      const height = find("[name=sun_height]").checked;
      for (const name of ["start", "start_side", "end", "end_side"]) find(`[name=sun_${name}]`).disabled = height;
      find("[name=sun_below]").disabled = !height;
      // The field holds one more than the list does.
      for (const box of this._dialog.querySelectorAll("[data-states]")) box.querySelector("[data-do=add-state]").hidden = this._chosenStates(box).length >= MAX_STATES - 1;
      // Any change counts only as long as there is no state at all. An exception does not have this rule.
      const used = find("[data-states=idle_state]");
      if (used) used.querySelector("input").placeholder = this._chosenStates(used).length ? "" : t("Any change");
      find("[name=calendar_word]").disabled = !find("[name=calendar_only]").checked;
    }
    for (const el of this._dialog.querySelectorAll("[data-turned]")) el.hidden = !find(`[name=${el.dataset.turned}]`).checked;
    for (const el of this._dialog.querySelectorAll("[data-repeat]")) {
      const chosen = find(`[name=${el.dataset.repeat}]`).value;
      el.hidden = el.dataset.is !== (chosen === "cycle" ? "cycle" : chosen && "weeks");
    }
    for (const el of this._dialog.querySelectorAll("[data-public]")) el.hidden = !find(`[name=${el.dataset.public}]`).value;
    this._showAttributes();
    // The unit of an entity is that of its state, not of an attribute.
    for (const el of this._dialog.querySelectorAll("[data-unit]")) el.textContent = this._dialog.querySelector(`[data-attributes=${el.dataset.unit}]`)?.value ? "" : this._unitOf(find(`[name=${el.dataset.unit}]`).value);
    this._readCalendars(id);
    this._readPings(id);
    this._readTemplates(id);
    this._readOthers(id);
    // As high as its text. One that is not shown has no height to measure.
    for (const el of this._dialog.querySelectorAll("textarea.code, textarea.note")) {
      if (!el.offsetParent) continue;
      el.style.height = "auto";
      el.style.height = `${el.scrollHeight + 2}px`;
    }
    for (const el of this._dialog.querySelectorAll("[data-away]")) {
      const minutes = Number(find(`[name=${el.dataset.away}]`).value) || 0;
      el.textContent = tn(minutes, "Uses the people and zones of Home Assistant. Away for less than {n} minute does not count.", "Uses the people and zones of Home Assistant. Away for less than {n} minutes does not count.");
    }
    for (const el of this._dialog.querySelectorAll("[data-room]")) el.textContent = this._roomSaid(find(`[name=${el.dataset.room}]`).value);
    for (const el of this._dialog.querySelectorAll("[data-behind]")) el.textContent = this._behindSaid(find(`[name=${el.dataset.behind}]`).value);
    const says = find("[data-saved-says]");
    if (says) {
      const one = this._savedOnes().find((other) => other.id === find("[name=saved_id]").value);
      const text = one ? this._savedSays(one) : "";
      if (says.textContent !== text) says.textContent = text;
      find("[data-saved-turn]").hidden = !one || !this._canTurn(one);
    }
    this._drawKeep();
  }

  /** What the editor shows follows what is chosen in it. Runs on every change. */
  _refresh() {
    if (this._atSaved()) {
      this._refreshFields();
      this._fillLists();
      this._saySaved();
      return;
    }
    const id = this._editing;
    const find = (selector) => this._dialog.querySelector(selector);
    const kind = this._kind();
    this._passEvent();
    for (const el of this._dialog.querySelectorAll("[data-mode]")) el.hidden = el.dataset.mode !== (kind === "must_stay_on" ? "on" : "off");
    for (const el of this._dialog.querySelectorAll("[data-how]")) el.hidden = el.dataset.how !== kind;
    // Only marked: nothing is set up again, so there is no boot delay and no next try.
    const marked = kind !== "must_stay_on" && !!find("[name=mark_only]")?.checked;
    for (const el of this._dialog.querySelectorAll("[data-unloads]")) el.hidden = marked || (el.dataset.mode !== undefined && el.hidden);
    // What to do is asked once there are days to do it after.
    const run = find("[name=exercise_reminder]");
    for (const el of this._dialog.querySelectorAll("[data-checklist]")) el.hidden ||= !find("[name=checklist]").value;
    find("[data-todo]").hidden ||= run.value === "" && run.checkValidity();
    const tries = Number(find("[name=tries]").value || DEFAULT_TRIES);
    find("[data-tries]").textContent = this._triesText(Number.isInteger(tries) && tries >= 1 && tries <= MAX_TRIES ? tries : DEFAULT_TRIES);
    // A boot delay that covers the longest start needs no suggestion: the box goes as soon as the field says so.
    const box = find("[data-learned=box]");
    if (box && kind !== "must_stay_on") {
      const typed = find("[name=boot_delay]").value;
      // One that gets longer by itself has nothing to press.
      const covered = !!find("[name=boot_auto]")?.checked || (typed === "" ? this._data.boot_delay : Number(typed)) >= Number(box.dataset.high);
      box.hidden = covered;
      find("[data-learned=quiet]").hidden = !covered;
    }
    // A hint goes when the editor says it already, and one about the rule as soon as something is chosen.
    const said = {
      boot: (value) => !!find("[name=boot_auto]")?.checked || (find("[name=boot_delay]").value === "" ? this._data.boot_delay : Number(find("[name=boot_delay]").value)) >= value,
      whole: () => find("[name=whole]").checked,
      silent: () => !this._single() || kind !== "plug_off" || !!find("[name=plug_off_entity]")?.value,
    };
    for (const el of this._dialog.querySelectorAll("[data-known]")) el.hidden ||= (marked && el.dataset.known !== "silent") || said[el.dataset.known](Number(el.dataset.says));
    this._refreshFields();
    // By hand has no other condition; with a switch there can be one more, as ever. Otherwise up to the limits.
    const first = this._at?.length === 1 && !this._at[0] ? this._formKind() : this._items[0].rule;
    const hand = first === "manual" || first === "switch";
    // What somebody does on purpose counts at once.
    find("[data-waits]").hidden = hand || kind === "must_stay_on";
    find("[data-unless]").hidden = hand;
    // Nor is there anything to try out about it.
    find("[data-trial]").hidden = hand || kind === "must_stay_on";
    find("[name=trial_days]").disabled = !find("[name=trial]").checked;
    // The next field for a device to wait for comes when the one before has one.
    this._dialog.querySelectorAll("[name=start_after]").forEach((el, i, all) => (el.hidden = i > 0 && !all[i - 1].value && !el.value));
    if (kind !== "must_stay_on") {
      const shown = this._visitsShown(this._leavesChosen());
      const chosen = !!find("[name=keep_login]")?.value || !!find("[name=update_check]")?.checked;
      for (const el of this._dialog.querySelectorAll("[data-visit]")) el.hidden ||= !(el.dataset.visit === "why" ? chosen && (shown.login || shown.updates) : shown[el.dataset.visit]);
    }
    // To start early, somebody has to know when the rule ends.
    const early = find("[name=start_early]");
    if (early && kind !== "must_stay_on") {
      const now = this._leavesChosen();
      const known = now.some(knownAhead);
      early.closest(".unit").hidden = !known;
      find("[data-early]").textContent = !known
        ? t("Not with this rule: nobody knows ahead when it ends. It works with times, dates, a calendar and the sun.")
        : [t("Its integration starts this long before the rule ends. The device stays off duty until then."), now.every(knownAhead) ? "" : t("What nobody knows ahead, such as a plug or a person, counts as it is now.")].filter(Boolean).join(" ");
    }
    // The two warnings of a device that must stay on: a number only counts with its tick.
    const below = find("[name=battery_below]");
    if (below) {
      below.disabled = !find("[name=battery]").checked;
      const limit = Number(below.value);
      // Some percent above the limit, so a battery that hovers around it is told once.
      find("[data-battery-ends]").textContent = below.value !== "" && below.checkValidity() ? t("The alert ends at {n}% or more.", { n: Math.min(limit + 5, 100) }) : "";
    }
    this._askForecast();
    const hours = find("[name=quiet_hours]");
    if (hours) hours.disabled = !find("[name=quiet]").checked;
    this._showValue();
    this._showStuck();
    this._showSignal();
    // A start is for the whole rule: with a second condition it would throw away what somebody made.
    const starts = find("[data-starts]");
    if (starts) starts.hidden = !this._single();
    const total = this._total();
    const more = total < (first === "manual" ? 1 : hand ? 2 : MAX_CONDITIONS);
    const groups = this._items.filter((item) => item.conditions).length;
    find("[data-adds] [data-do=add-condition]").hidden = !more;
    find("[data-adds] [data-do=add-group]").hidden = hand || !more || groups >= MAX_GROUPS;
    find("[data-limit]").hidden = hand || (more && groups < MAX_GROUPS);
    this._fillLists();
    this._fillWake();
    this._fillScripts();
    find("[data-turn-on]").hidden = !find("[name=stay_entity]").value;
    this._showOnFail();
    this._say();
  }

  /** Put what the form says into the list. Throws when it is not filled in. */
  _keep() {
    if (this._atException()) this._unless = this._unlessNow();
    else this._items = this._itemsNow();
  }

  /** Add an exception, and show the form for it. */
  _addException() {
    this._keep();
    this._unless.push({ rule: "entity", entity: "", state: "on" });
    this._at = ["x", this._unless.length - 1];
    this._edited = true;
    this._show("[name=rule]:checked");
  }

  /** Add an exception for the events of a calendar: the device comes back for them. Ten minutes before, to begin with. */
  _addEvent() {
    this._keep();
    const early = this._dialog.querySelector(".options [name=start_early]");
    // Taken away again with the event, unless somebody chose something else.
    this._earlyGiven = early?.value === "";
    if (this._earlyGiven) early.value = "10";
    this._unless.push({ rule: "calendar", entity: "" });
    this._at = ["x", this._unless.length - 1];
    this._edited = true;
    this._show();
    // Hardly anybody means every event of a calendar.
    this._dialog.querySelector("[name=calendar_only]").checked = true;
    this._refresh();
    this._showChosen();
    this._dialog.querySelector("[name=rule]:checked").focus();
  }

  /** Add a condition, to the rule or to a group, and show the form for it. */
  _addCondition(group) {
    this._keep();
    // Not one the rule has already: the other one of the two that need nothing chosen to be valid.
    const fresh = this._leavesNow().some((c) => c.rule === "dates") ? { rule: "plug_off" } : { rule: "dates", start: "11-01", end: "03-31" };
    if (group === "new") {
      // A group joined like the rule around it would change nothing.
      if (this._single()) this._join = "or";
      this._items.push({ join: this._join === "and" ? "or" : "and", conditions: [fresh] });
      this._at = [this._items.length - 1, 0];
    } else if (group === undefined) {
      this._items.push(fresh);
      this._at = [this._items.length - 1];
    } else {
      this._items[group].conditions.push(fresh);
      this._at = [group, this._items[group].conditions.length - 1];
    }
    this._fresh = true;
    this._edited = true;
    this._show("[name=rule]:checked");
  }

  /** Take a condition away: the one of a line in the list, or the one the form shows. */
  _dropCondition(at) {
    const [list, index] = this._place(at);
    list.splice(index, 1);
    const early = this._dialog.querySelector(".options [name=start_early]");
    if (this._earlyGiven && !this._hasEvent()) {
      if (early.value === "10") early.value = "";
      this._earlyGiven = false;
    }
    this._items = this._items.filter((item) => !item.conditions || item.conditions.length);
    this._edited = true;
    if (at[0] !== "x") this._toList();
    else this._toList(null, "[data-do=add-exception]");
  }

  /** Back to the list, or to the form when one condition is all there is. */
  _toList(focus = "[data-do=change-condition]", besides = null) {
    this._fresh = false;
    this._at = this._single() ? [0] : null;
    // With one condition left, the keyboard is where it was before the other one was added.
    this._show(besides || (this._at ? "[data-adds] [data-do=add-condition]" : focus));
  }

  /** What a button in the list of conditions does. `at` is the place its line is at. */
  _conditionClick(what, at) {
    const change = (place) => `[data-do=change-condition][data-at="${place.join(".")}"]`;
    switch (what) {
      case "add-condition":
        this._addCondition(at?.[0]);
        return;
      case "way": {
        // The rule it leads to, in place of the one in the form. Its fields are for somebody to fill in or check.
        const [list, index] = this._place(this._at);
        list[index] = this._ways()[at[0]][2];
        this._edited = true;
        this._show("[name=rule]:checked");
        return;
      }
      case "start":
        this._useStart(this._starts()[at[0]]);
        return;
      case "add-group":
        this._addCondition("new");
        return;
      case "add-exception":
        this._addException();
        return;
      case "add-event":
        this._addEvent();
        return;
      case "change-condition":
        // From the form of the one condition to that of an exception: what was typed stays.
        if (this._at) this._keep();
        this._at = at;
        this._show("[name=rule]:checked");
        return;
      case "done-condition": {
        const shown = this._at;
        this._keep();
        this._toList(change(shown), shown[0] === "x" ? change(shown) : null);
        return;
      }
      case "drop-condition":
        // The form of the one condition stays, so what was typed in it does too.
        if (at && this._at) this._keep();
        this._dropCondition(at || this._at);
        return;
      case "up-condition": {
        const [list, index] = this._place(at);
        list.splice(index - 1, 0, ...list.splice(index, 1));
        this._edited = true;
        const now = [...at.slice(0, -1), index - 1];
        this._show(index > 1 ? `[data-do=up-condition][data-at="${now.join(".")}"]` : at.length === 1 && list[0].conditions ? `[data-do=add-condition][data-at="0"], [data-do=drop-group][data-at="0"]` : change(now));
        return;
      }
      case "ungroup":
        this._items.splice(at[0], 1, ...this._items[at[0]].conditions);
        this._edited = true;
        this._toList(change(at));
        return;
      case "drop-group":
        this._items.splice(at[0], 1);
        this._edited = true;
        this._toList();
        return;
    }
  }

  /** The sentence on top of the editor: what the rule does, and what it would do right now. */
  _say() {
    if (this._atSaved()) return this._saySaved();
    this._whyDraw();
    const box = this._dialog.querySelector(".say[data-id]");
    if (!box) return;
    let text;
    let now = "";
    try {
      const { rule } = this._readRule();
      if (rule.rule === "must_stay_on") {
        text = t("Must stay on");
        now = this._alerts(rule);
      } else {
        text = this._rule(rule, true);
        // Said first: with this rule nothing is unloaded.
        if (rule.mark_only) text = t("{rule}, marked only", { rule: text });
        if (rule.trial_until || rule.trial_days) text = t("On trial: {rule}", { rule: lower(text) });
        now = this._rightNow(rule, box.dataset.id);
      }
    } catch (err) {
      text = err.message;
    }
    // Only when it changes: a screen reader reads it out.
    for (const [el, value] of [[box.firstElementChild, text], [box.lastElementChild, now]]) if (el.textContent !== value) el.textContent = value;
    for (const el of this._dialog.querySelectorAll("[data-listens]")) {
      const said = this._templates?.[this._dialog.querySelector(`[name=${el.dataset.listens}]`).value.trim()];
      const names = said?.entities.map((entity) => this._entityName(entity)) || [];
      const value = names.length ? t("Listens to: {names}", { names: names.join(", ") + (said.count > names.length ? ", …" : "") }) : "";
      if (el.textContent !== value) el.textContent = value;
    }
    this._next();
    this._pastBox();
  }

  /* ---------------------------------------------------------------- the page of a device */

  /**
   * Everything about one device in one place, at an address of its own: /off-duty?device=<device id>. It is a dialog,
   * and every part of it is drawn by what draws it elsewhere: its row of the overview, its bar of the timeline, its
   * lines of the log. `_page` is the page that is open, or lies under another dialog that was opened from it (`over`).
   *
   * The browser knows it: opening it is a step in its history (`offDutyPage`), and so is what is opened over it
   * (`offDutyOver`). So Back closes one of them at a time, and closing one of them is a step back.
   */
  _openPage(id) {
    const url = new URL(window.location.href);
    url.searchParams.set("device", id);
    window.history.pushState({ ...window.history.state, offDutyPage: true }, "", url);
    this._showPage(id);
  }

  _showPage(id, back) {
    this._page = { id, opener: this._page?.opener };
    this._loadLog();
    this._pageDraw(true);
    this._page.opener ??= this._opener;
    this._opener = this._page.opener;
    this._pageLoadTimeline();
    if (!back) return;
    // Back from another dialog: to where somebody was.
    this._dialog.querySelector(".body").scrollTop = back.top;
    this._pageFocus(back.data);
  }

  /** Whether the page itself is what is seen, and not something over it. */
  _pageShown() {
    return Boolean(this._page && !this._page.over && this._dialog.open);
  }

  /** The device of the address, once the data and the texts are there. */
  _followFirst() {
    if (this._followed || !this._data || !this._translated) return;
    this._followed = true;
    this._followUrl();
  }

  /** Show what the address says: after Back or Forward, at the start, or for a link somebody followed here. */
  _followUrl() {
    if (!this._followed || !this.isConnected || this._denied) return;
    const id = new URLSearchParams(window.location.search).get("device");
    const over = window.history.state?.offDutyOver;
    const page = this._page;
    if (this._left) {
      // A page that was closed for good, from a dialog that was over it.
      this._left = false;
      if (id) this._clearUrl();
      return;
    }
    if (over && !page?.over) {
      // Forward to a dialog that was over the page, or a page that was loaded again with one: it cannot be opened again.
      window.history.back();
      return;
    }
    if (id && id === page?.id) {
      if (page.over && !over) this._showPage(id, page.over);
      return;
    }
    if (id) {
      if (this._guide) return this._clearUrl();
      this._showPage(id);
      return;
    }
    if (page) {
      this._page = null;
      this._dialog.close();
    }
    if (this._data) this._openAsked();
  }

  _clearUrl() {
    const url = new URL(window.location.href);
    url.searchParams.delete("device");
    const { offDutyPage, offDutyOver, ...state } = window.history.state || {};
    window.history.replaceState(Object.keys(state).length ? state : null, "", url);
  }

  /** Another dialog is about to be opened: over the page when that is open. */
  _overPage(kind) {
    if (!this._page || this._page.over || kind.includes("device")) return;
    this._page.over = { data: { ...this.shadowRoot.activeElement?.dataset }, top: this._dialog.querySelector(".body")?.scrollTop || 0 };
    window.history.pushState({ ...window.history.state, offDutyOver: true }, "", window.location.href);
  }

  /** The dialog was closed, however that was done. What was over the page leaves the page, and closing the page leaves its address. */
  _pageClosed() {
    const page = this._page;
    if (this._dialog.open) return;
    // Closed with Back in the browser.
    if (!page) return this._backUnder();
    if (page.over) {
      if (window.history.state?.offDutyOver) window.history.back();
      this._showPage(page.id, page.over);
      return;
    }
    this._page = null;
    if (window.history.state?.offDutyPage) window.history.back();
    else this._clearUrl();
    this._backUnder();
  }

  /** Off Duty does not watch the device any more, by what somebody chose over its page: both are closed. */
  _leavePage() {
    if (!this._page) return;
    this._under = null;
    const { offDutyPage, offDutyOver } = window.history.state || {};
    this._page = null;
    const steps = Boolean(offDutyPage) + Boolean(offDutyOver);
    if (!steps) return this._clearUrl();
    this._left = true;
    window.history.go(-steps);
  }

  _pageLoadTimeline() {
    if (this._tl ? this._tlOf !== this._timelineOf() || Date.now() - this._tlAt > 300000 : !this._tlError) this._loadTimeline();
  }

  /** Draw the page, or only the parts of it that are not as they were. `anew`: all of it. */
  _pageDraw(anew = false) {
    const page = this._page;
    if (!page || page.over || !this._data || !this._translated || !(anew || this._dialog.open)) return;
    const d = this._data.devices.find((one) => one.id === page.id);
    this._findSameNames();
    const known = this._device(page.id);
    const kind = d ? "watched" : known ? "known" : "gone";
    if (!d) {
      if (!anew && page.kind === kind) return;
      page.kind = kind;
      const name = known && (known.name_by_user || known.name || t("Unnamed device"));
      const text = known ? t("Off Duty does not watch this device.") : t("This device is not in Home Assistant any more.");
      const add = known && !this._onlyLooks() ? `<button class="btn fill" type="button" data-do="edit" data-id="${esc(page.id)}">${t("Add a rule")}</button>` : "";
      this._open(`<h2 id="title" tabindex="-1">${known ? esc(this._name(page.id, name)) : t("Can't open this device")}</h2><div class="body" data-page><p>${text}</p></div>
        <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Close")}</button>${add}</div>`, "nodevice");
      return;
    }
    if (anew || page.kind !== kind) {
      page.kind = kind;
      page.drawn = {};
      const where = [this._area(d.id), d.integration].filter(Boolean).join(" · ");
      this._open(`<div class="top"><button class="menu" type="button" data-do="close" aria-label="${t("Close")}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button>
          <h2 id="title" tabindex="-1">${esc(this._name(d.id, d.name))}<small>${esc(where)}</small></h2>${this._pinButton(d.id)}</div>
        <div class="body" data-page>${["state", "updates", "why", "uptime", "rule", "tags", "outages", "months", "week", "log"].map((part) => `<section data-part="${part}"></section>`).join("")}</div>
        <div class="acts"><button class="btn" type="button" data-do="close">${t("Close")}</button><span class="gap"></span>${this._onlyLooks() ? "" : `<button class="btn" type="button" data-do="label" data-id="${esc(d.id)}">${t("QR label")}</button><button class="btn fill" type="button" data-do="edit" data-id="${esc(d.id)}">${t("Change rule")}</button>`}</div>`, "full device");
    }
    const parts = this._pageParts(d);
    const focused = this.shadowRoot.activeElement;
    for (const [part, { html, key = html }] of Object.entries(parts)) {
      if (page.drawn[part] === key) continue;
      const box = this._dialog.querySelector(`[data-part=${part}]`);
      // Somebody is writing a note about an outage: that stays.
      if (box.querySelector("textarea")) continue;
      page.drawn[part] = key;
      const open = box.querySelector("details")?.open;
      const had = box.contains(focused) ? { ...focused.dataset } : null;
      box.innerHTML = html;
      if (open && box.querySelector("details")) box.querySelector("details").open = true;
      if (had) this._pageFocus(had);
    }
    this._whyFollow();
  }

  /** The control that took the place of one that was drawn again, or the title when it is gone. */
  _pageFocus({ do: what, id, outage }) {
    const same = [...this._dialog.querySelectorAll("[data-do]")].find((el) => el.dataset.do === what && el.dataset.id === id && el.dataset.outage === outage);
    (same || this._dialog.querySelector("#title")).focus({ preventScroll: true });
  }

  /** What each part of the page says now. `key` is for a part that keeps itself up to date: it is drawn again only when that changes. */
  _pageParts(d) {
    const looks = this._onlyLooks();
    const head = (text) => `<h3 tabindex="-1">${text}</h3>`;
    const { all } = this._listsOf(this._data.devices);
    const rows = Object.keys(all).filter((list) => list !== "sick" && all[list].some((one) => one.id === d.id)).map((list) => [t(LISTS[list]), () => this._rowIn(d.id, list, all)]);
    // What there is besides: each is a row of its own in the overview too.
    if (d.asked) rows.push([t(LISTS.wrong), () => this._askedRow(d)]);
    if (this._ills(d).length) rows.push([t(LISTS.wrong), () => this._sickRow(d)]);
    if (d.lent?.due) rows.push([t(LISTS.wrong), () => this._lentRow(d)]);
    if (d.charge?.due) rows.push([t(LISTS.wrong), () => this._chargeRow(d)]);
    if (d.exercise?.due) rows.push([t(LISTS.wrong), () => this._exerciseRow(d)]);
    if (d.sign_in) rows.push([t(LISTS.wrong), () => this._signInRow(d)]);
    if (d.season_start) rows.push([t(LISTS.wrong), () => this._seasonRow(d)]);
    const state = rows.map(([title, row]) => {
      this._onPage = title;
      try {
        return row();
      } finally {
        this._onPage = "";
      }
    }).join("");
    const [figure, days] = this._uptime(d);
    const note = d.rule.note ? `<small class="about">${t("Note: {note}", { note: `<bdi>${esc(d.rule.note)}</bdi>` })}</small>` : "";
    const why = looks ? "" : this._whyFold(d, false);
    const rule = `${head(t("Rule"))}<div class="rule"><b>${esc(this._versionSaid(d.rule))}</b><small>${esc(isMust(d) ? this._alerts(d.rule) : this._from(d))}</small>${looks ? "" : this._settingsSaid(d.rule, ["note"])}${note}</div>${looks || d.from ? "" : `<button class="btn soft" type="button" data-do="replace" data-id="${esc(d.id)}"><ha-icon aria-hidden="true" icon="mdi:swap-horizontal"></ha-icon> ${t("Replace this device…")}</button>`}`;
    const outages = looks ? "" : this._outagesFold(d);
    return {
      state: { html: state },
      updates: { html: this._updatesPart(d) },
      why: { html: why, key: String(Boolean(why)) },
      uptime: { html: figure ? `${head(t("Uptime"))}<div class="up">${figure}${days}</div>` : "" },
      rule: { html: rule },
      tags: { html: looks ? "" : this._tagsPart(d) },
      outages: { html: outages, key: outages && JSON.stringify(d.diary) },
      months: this._monthsPart(d),
      week: { html: `${head(t("The last 7 days"))}${this._pageWeek(d)}` },
      // Under the bars, whose height nobody knows before they are there: until then it would only move.
      log: { html: this._tl || this._tlError ? `${head(t("Log"))}${this._pageLog(d)}` : "" },
    };
  }

  _pageWeek(d) {
    const failed = this._tlError ? `<p role="alert">${esc(t(this._tlError))}</p><button class="btn soft" type="button" data-do="timeline-retry">${t("Try again")}</button>` : "";
    if (!this._tl) return failed || `<p>${t("Loading…")}</p>`;
    // Watched since a moment ago: the bars are asked for again.
    if (!drawing.withBars(this._tl, [d]).length) return failed || `<p>${this._tlBusy ? t("Loading…") : t("No history")}</p>`;
    return failed + (drawing.weekBars(this._tl, [d], this._forBars(), true)?.lanes || "");
  }

  /** The newest lines about this device, as in the log. */
  _pageLog(d) {
    if (this._page.logError) return `<p role="alert">${esc(t(this._page.logError))}</p><button class="btn soft" type="button" data-do="log-retry">${t("Try again")}</button>`;
    if (!this._log) return `<p>${t("Loading…")}</p>`;
    const { shown } = this._logLines(d.id, false);
    if (!shown.length) return `<p>${t("Nothing yet. Each time a device goes off duty or comes back, it is listed here with the reason.")}</p>`;
    const some = this._page.all ? shown : shown.slice(0, PAGE_LINES);
    return `${this._logRows(some)}${shown.length > some.length ? `<div class="foot"><button class="btn" type="button" data-do="log-all">${t("Show all {n}", { n: formatNumber(shown.length) })}</button></div>` : ""}`;
  }

  /** Write about an outage, right on the page. */
  _pageOutage(outage) {
    const fold = this._dialog.querySelector("[data-outages]");
    // Loading starts here, with the field, and not by opening the fold.
    fold.querySelector("[data-diary]").innerHTML = `<p role="status">${t("Loading…")}</p>`;
    fold.open = true;
    fold.scrollIntoView({ block: "nearest" });
    this._loadDiary(outage);
  }

  /* ---- why not */

  /**
   * "Why is it on duty?": every condition of the rule that is saved with its answer, and what goes before the rule.
   * The answers are those Off Duty itself went by on its last look (why_not.py). Nothing is judged here.
   */
  _whyFold(device, open = device && everything(device.rule).length > 1) {
    if (this._whyGone || !device || isMust(device)) return "";
    return `<details class="whynot" data-main data-mode="off" data-whynot="${esc(device.id)}" ${open ? "open" : ""}><summary><span>${this._whyTitle(device.off_duty)}</span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary><div class="reads"></div></details>`;
  }

  _whyTitle(off) {
    return off ? t("Why is it off duty?") : t("Why is it on duty?");
  }

  /** Listen for the answer while the fold is open, and only then. The server sends it again when it changes. */
  _whyFollow() {
    const fold = this.isConnected && this._dialog?.open ? this._dialog.querySelector("[data-whynot]") : null;
    const open = fold?.open ? fold : null;
    if ((this._whyNot?.fold || null) === open) return;
    this._whyNot?.unsub?.then((unsub) => unsub()).catch(() => {});
    this._whyNot = null;
    if (!open) return;
    const mine = (this._whyNot = { fold });
    const gone = () => {
      if (fold.contains(this.shadowRoot.activeElement)) this._dialog.querySelector("#title")?.focus();
      fold.remove();
      this._whyFollow();
    };
    const heard = (answer) => {
      if (this._whyNot !== mine) return;
      // No rule any more, or one that has no conditions.
      if (!answer?.items) return gone();
      mine.answer = answer;
      this._whyDraw();
    };
    mine.unsub = this._hass.connection.subscribeMessage(heard, { type: "off_duty/why", device_id: fold.dataset.whynot });
    if (this._whyNot !== mine) mine.unsub.then((unsub) => unsub()).catch(() => {});
    mine.unsub.catch((err) => {
      if (this._whyNot !== mine) return;
      if (err?.code === "unknown_command") {
        // A server from before this answer.
        this._whyGone = true;
        gone();
        return;
      }
      mine.failed = t(problem(err));
      this._whyDraw();
    });
    this._whyDraw();
  }

  /** The rule in the editor, to see whether somebody changed it. Nothing while a field is not filled in. */
  _ruleKey() {
    try {
      return JSON.stringify(withoutTexts(this._readRule().rule));
    } catch {
      return null;
    }
  }

  /** Each second, because some of it counts down. Only what changed is drawn. */
  _whyDraw() {
    const fold = this._dialog?.open && this._dialog.querySelector("[data-whynot]");
    if (!fold) return;
    const mine = this._whyNot;
    const off = mine?.answer?.off_duty ?? this._data?.devices.find((d) => d.id === fold.dataset.whynot)?.off_duty;
    const title = fold.querySelector("summary > span");
    if (title.textContent !== this._whyTitle(off)) title.textContent = this._whyTitle(off);
    if (!mine) return;
    // Not in the dialog that only asks which rule to change.
    const changed = Boolean(this._dialog.querySelector(".say[data-id]")) && this._ruleKey() !== this._whyBase;
    const html = mine.failed ? `<p>${esc(mine.failed)}</p>` : mine.answer ? this._whyHtml(mine.answer, changed) : `<p>${t("Loading…")}</p>`;
    if (mine.html === html) return;
    mine.html = html;
    fold.lastElementChild.innerHTML = html;
  }

  _whyHtml(answer, changed) {
    const chain = (join, parts) => parts.join(`<div class="also">${join === "and" ? t("And") : t("Or")}</div>`);
    const group = ({ join, conditions }) => {
      const lines = conditions.map((condition) => this._whyLine(condition));
      return lines.length > 1 ? `<div class="grp">${chain(join, lines)}</div>` : lines[0];
    };
    const all = answer.items.flatMap((item) => item.conditions.map((condition) => condition.rule));
    const rules = ({ join, items }) => ({ join, items: items.map((item) => (typeof item === "number" ? all[item] : { join: item.join, conditions: rules(item).items })) });
    const needs = !answer.holds && all.length > 1 && answer.needs ? t("Still missing: {what}", { what: this._whenSaid(rules(answer.needs), true) }) : "";
    // One group and nothing beside it needs no box around it.
    const lines = answer.items.length > 1 ? chain(answer.join, answer.items.map(group)) : chain(answer.items[0].join, answer.items[0].conditions.map((condition) => this._whyLine(condition)));
    const besides = answer.besides.map((found) => this._whyBeside(found)).filter(Boolean);
    const unless = answer.unless || [];
    const never = unless.length ? `<b class="never">${t("Never off duty")}</b>${chain("or", unless.map((one) => this._whyLine(one)))}` : "";
    if (unless.some((one) => one.off)) besides.unshift(`${t("An exception of its rule holds")}. ${t("This goes before its rule.")}`);
    return `${changed ? `<p>${t("This is about the saved rule, without your changes.")}</p>` : ""}${lines}${needs ? `<p><b>${esc(needs)}</b></p>` : ""}${never}${besides.map((text) => `<p class="over"><ha-icon aria-hidden="true" icon="mdi:information-outline"></ha-icon><span>${esc(text)}</span></p>`).join("")}`;
  }

  /** One condition: whether it holds, what it reads now, since when, and when that changes. */
  _whyLine({ rule, off, how, since, counts_until: until, problem: ill, now, next }) {
    const said = this._condition(rule, true);
    // A name keeps its own first letter.
    const title = [rule.entity, rule.person].some((id) => id && said.startsWith(this._entityName(id))) ? said : upper(said);
    const seconds = until ? Math.max(1, this._seconds(until)) : 0;
    const time = seconds < 120 ? `${seconds} ${t("s")}` : this._duration(Math.round(seconds / 60));
    const change = next && this._momentSaid(next.at, next.days);
    const facts = [
      ill ? this._ailment(ill) : this._whyReads(rule, now),
      how === "stands" && !ill ? t("The rule keeps its last answer") : "",
      until ? t("Holds in {time} if this lasts", { time }) : "",
    ].filter(Boolean);
    const long = since ? t("since {when}", { when: this._when(since) }) : "";
    const pieces = [...facts, facts.length ? long : upper(long), change ? t("Next change: {when}", { when: change }) : ""].filter(Boolean);
    const sub = pieces.length ? `<small>${esc(pieces.join(" · "))}</small>` : "";
    return `<div class="read ${how === "broken" ? "broken" : off ? "holds" : ""}"><ha-icon role="img" aria-label="${off ? t("Holds") : t("Does not hold")}" icon="mdi:${off ? "check" : "close"}"></ha-icon><span><b>${esc(title)}</b>${sub}</span></div>`;
  }

  /** What a condition reads at this moment, as the server saw it: "TV plug is on now". */
  _whyReads(rule, now) {
    if (!now) return "";
    if ("occupied" in now) {
      const room = this._roomName(now.room);
      if (now.occupied === null) return now.entity ? t("{entity} has no state to go by now", { entity: this._entityName(now.entity) }) : "";
      if (now.occupied) return `${t("Somebody is in {room} now", { room })} (${this._entityName(now.entity)})`;
      return now.empty_since ? t("{room} has been empty since {time}", { room, time: this._when(now.empty_since) }) : "";
    }
    if ("reached" in now) return this._goneSaid(now.reached, now);
    if ("degrees" in now) return t("The sun is at {degrees}° now", { degrees: formatNumber(now.degrees) });
    if ("away" in now) {
      const person = now.person && this._entityName(now.person);
      if (now.away === null) return person ? t("Home Assistant does not know where {person} is now", { person }) : "";
      if (!now.away) return person ? t("{person} is home now", { person }) : "";
      return rule.person ? t("{person} is away now", { person }) : t("Nobody is home now");
    }
    if (now.device) {
      const device = this._watchedName(now.device);
      if (!now.off_duty) return t("{device} is on duty now", { device });
      if (!now.reason) return t("{device} is off duty now", { device });
      const reason = this._reason(now.reason);
      return t("{device} is off duty now: {reason}", { device, reason: this._startsWithName(now.reason) ? reason : lower(reason) });
    }
    if ("public_holiday" in now) return now.public_holiday === null ? t("Nobody says whether today is a public holiday") : this._todaySaid(now.public_holiday);
    if ("answers" in now) return now.answers === null ? "" : now.answers ? t("{host} answers now", { host: rule.host }) : t("{host} does not answer now", { host: rule.host });
    if ("true" in now) {
      if (now.unseen) return t("{entity} has no state to go by now", { entity: this._entityName(now.unseen) });
      return now.true ? t("Your template is true now") : t("Your template is false now");
    }
    const entity = this._entityName(now.entity);
    if (now.state === null) return t("{entity} has no state to go by now", { entity });
    const state = this._hass.states[now.entity];
    const says = t("{entity} is {state} now", { entity, state: (state && this._hass.formatEntityState?.(state, now.state)) ?? now.state });
    return now.unused ? `${says} · ${t("No use seen since {time}", { time: this._when(now.unused) })}` : says;
  }

  /** Whether an access point is there: `gone` is null when nobody can tell. */
  _goneSaid(id, { gone, since }) {
    const device = this._watchedName(id);
    if (gone === null) return t("Nobody can tell now whether {device} is there", { device });
    if (!gone) return t("{device} is there now", { device });
    return since ? t("{device} has been gone since {time}", { device, time: this._when(since) }) : t("{device} is gone now", { device });
  }

  /** What decides besides the conditions. */
  _whyBeside(found) {
    const reason = found.reason ? this._reason(found.reason) : "";
    const first = (text) => `${text}. ${t("This goes before its rule.")}`;
    switch (found.key) {
      case "starting":
        return t("Home Assistant is still starting. Nothing is unloaded until it is done.");
      case "woken":
        return first(found.until ? this._woken(found.until) : t("Woken by hand, until its rule next changes"));
      case "hand":
      case "holiday":
        return first(reason);
      case "mode":
        return first(t("The mode {name} is on", { name: found.name }));
      case "planned":
        return this._planSaid([found]);
      case "wait":
        return `${t("Wait before unloading")}: ${this._startsWithName(found.reason) ? this._waiting(reason, found.since, found.until) : lower(this._waiting(reason, found.since, found.until))}`;
      case "trial":
        return found.over ? `${t("The trial is over")}. ${t("Nothing is unloaded until you decide")}.` : `${t("On trial")}: ${lower(t("Only write in the log what the rule would do. Nothing is unloaded."))}`;
      case "paused":
        return [t("Off Duty is paused"), lower(found.until ? t("Until {time}", { time: this._when(found.until) }) : t("Until you resume")), reason && lower(t("Would be off duty now"))].filter(Boolean).join(" · ");
      case "starts":
        return found.tries ? this._trying(found.tries, found.of, found.try_at) : found.waits_for ? this._untilBack(new Intl.ListFormat(this._locale(), { type: "conjunction" }).format(found.waits_for), found.at) : found.waits_answer ? this._untilAnswer(found.at) : this._countdown(found.at);
      case "early": {
        const time = this._clockAt(new Date(found.until));
        const said = found.runs ? t("Running early: its rule ends at {time}", { time }) : t("Not started yet: its rule ends at {time}", { time });
        return found.name ? `${t("Together with {device}", { device: found.name })} · ${lower(said)}` : said;
      }
      case "not_early":
        return t("Not started early this time: its rule no longer seemed to end at {time}", { time: this._clockAt(new Date(found.until)) });
      case "loaded": {
        const names = (found.names || []).join(", ") + (found.more ? `, ${t("{count} more", { count: found.more })}` : "");
        const note = found.note ? this._reason(found.note) : "";
        return [
          note && names && !found.in_use ? `${note} (${names})` : note,
          found.in_use && names ? t("Not off duty on the same integration: {names}", { names }) : "",
          found.disabled ? t("Its integration is disabled in Home Assistant") : "",
          found.failed ? t("Unload failed") : "",
        ].filter(Boolean).join(" · ");
      }
      default:
        return "";
    }
  }

  /** The test on the past is offered for a rule the past says something about. An answer goes when the rule changes. */
  _pastBox() {
    const box = this._dialog.querySelector("[data-past]");
    if (!box) return;
    let key = "";
    let kinds;
    try {
      const rule = withoutTexts(this._readRule().rule);
      key = JSON.stringify(rule);
      kinds = leaves(rule).map((c) => c.rule);
    } catch {
      // Not filled in yet: the button stays, and says what is missing.
      kinds = [...this._items.flatMap((item) => item.conditions || [item]).map((c) => c.rule), ...(this._at && !this._atException() ? [this._formKind()] : [])];
    }
    box.hidden = Boolean(this._group || this._pastGone || this._kind() === "must_stay_on" || !kinds.some((kind) => PAST_KINDS.includes(kind)));
    if (box.dataset.key === undefined || box.dataset.key === key) return;
    delete box.dataset.key;
    box.lastElementChild.innerHTML = "";
  }

  /** Ask what the rule in the editor would have done. Nothing is saved: the server only reads. */
  async _testPast() {
    const box = this._dialog.querySelector("[data-past]");
    const says = box.lastElementChild;
    // Text, and never more than that: it can come from an integration.
    const say = (text) => (says.innerHTML = `<p>${esc(text)}</p>`);
    let rule;
    try {
      rule = withoutTexts(this._readRule().rule);
    } catch (err) {
      say(err.message);
      box.dataset.key = "";
      return;
    }
    const key = JSON.stringify(rule);
    // Pressed twice: the answer is on its way.
    if (box.dataset.key === key && says.querySelector("[data-wait]")) return;
    box.dataset.key = key;
    says.innerHTML = `<p data-wait>${t("Loading…")}</p>`;
    const current = () => box.isConnected && box.dataset.key === key;
    let found;
    try {
      found = await this._hass.callWS({ type: "off_duty/test", device_id: this._editing, rule });
    } catch (err) {
      if (!current()) return;
      // A server from before this test.
      if (err?.code === "unknown_command") {
        this._pastGone = true;
        box.hidden = true;
      } else say(t(PAST_FAILED[err?.code] || problem(err)));
      return;
    }
    if (current()) says.innerHTML = this._pastHtml(rule, found);
  }

  /** The two bars, and what they come to in words. */
  _pastHtml(rule, found) {
    const { start, now } = found || {};
    if (!(now > 0)) return `<p>${t("Nothing is on record about this device in these days.")}</p>`;
    const at = (second) => Math.round((Math.min(Math.max(second, 0), now) / now) * 10000) / 100;
    const lines = (found.midnights || []).map((second) => `<u style="inset-inline-start:${at(second)}%"></u>`).join("");
    const lane = (segs, kind) => `<div class="lane was ${kind}">${segs.map(([from, said], i) => ([1, 2, 3].includes(said) ? `<i class="k${said}" style="inset-inline-start:${at(from)}%;width:${Math.max(0, Math.round((at(segs[i + 1]?.[0] ?? now) - at(from)) * 100) / 100)}%"></i>` : "")).join("")}${lines}</div>`;
    const time = (seconds) => this._duration(Math.round(seconds / 60));
    const hour = 3600;
    const missing = now - Math.min(found.known + found.unloaded, found.rule_known);
    const what = () => new Intl.ListFormat(this._locale(), { type: "unit" }).format(found.not_told.map((kind) => lower(this._kindName(kind))));
    const judged = found.right + found.wrong;
    const right = (one, n) => tn(n, "Right {right} of {n} time.", "Right {right} of {n} times.", { right: one });
    const said = found.known
      ? [
          judged ? right(found.right, judged) : "",
          found.wrong ? tn(found.wrong, "{n} time it was still on.", "{n} times it was still on.") : "",
          found.missed ? tn(found.missed, "{n} time it was off while the rule had it on duty.", "{n} times it was off while the rule had it on duty.") : "",
          found.untold ? tn(found.untold, "{n} time cannot be told.", "{n} times cannot be told.") : "",
          !found.total && found.rule_known && !found.not_told.length ? t("With this rule it would not have been off duty.") : "",
        ]
      : [t("Nothing is on record about this device in these days.")];
    const notes = [
      found.not_told.length ? t("The past does not tell: {what}. Striped hours depend on it.", { what: what() }) : "",
      found.unloaded >= hour ? t("Off Duty had its integration unloaded for {time}. Those hours are left empty.", { time: time(found.unloaded) }) : "",
      found.known && missing >= hour ? t("Not on record: {time}.", { time: time(missing) }) : "",
      found.days < 10 ? tn(found.days, "Home Assistant keeps {n} day of history, so the bars begin later.", "Home Assistant keeps {n} days of history, so the bars begin later.") : "",
    ];
    const { better } = found;
    const times = better && [t("{start} to {end}", { start: this._clock(better.start), end: this._clock(better.end) }), this._weekdays(better.weekdays)].filter(Boolean).join(" · ");
    const offer = better
      ? `<p>${esc(t("{date}: {what}", { date: times, what: right(better.right, better.total) }))}</p><button class="btn soft" type="button" data-do="use-times" data-start="${esc(better.start)}" data-end="${esc(better.end)}" data-days="${esc((better.weekdays || WEEKDAYS).join(" "))}">${t("Use these times")}</button>`
      : "";
    return `<div class="lanes" aria-hidden="true"><span class="ax"><span>${esc(this._dayAt(start * 1000, false))}</span><span>${esc(this._dayAt((start + now) * 1000, false))}</span></span>
        <span>${t("Off duty with this rule")}</span>${lane(found.rule, "")}<span>${t("It was really off")}</span>${lane(found.real, "real")}</div>
      ${said.some(Boolean) ? `<p><b>${esc(said.filter(Boolean).join(" "))}</b></p>` : ""}${notes.filter(Boolean).map((note) => `<p>${esc(note)}</p>`).join("")}${offer}`;
  }

  /**
   * What happens next: when a rule with times, dates or the sun has its device off duty, and back.
   * The server works it out: it has Home Assistant's time zone, the sunsets and the checks the manager makes.
   * Asked once somebody has stopped typing, and again every minute. Until the fields are right, the old answer stays for a moment.
   */
  _next() {
    const box = this._dialog.querySelector("[data-next]");
    if (!box) return;
    let rule = null;
    try {
      rule = withoutTexts(this._readRule().rule);
    } catch {
      // The sentence above says what is wrong.
    }
    // Of an entity nobody uses, and of an empty room, it is known when that is long enough at the earliest.
    const known = (c) => c.rule === "times" || c.rule === "dates" || c.rule === "idle" || c.rule === "room" || (c.rule === "sun_down" && c.below === undefined);
    const now = rule ? everything(rule) : this._leavesChosen();
    if (this._nextGone || this._kind() === "must_stay_on" || !now.some(known)) {
      this._onlyPlanned(box);
      box.dataset.key = "";
      clearTimeout(this._nextTimer);
      return;
    }
    // At once, with room for its text: nothing jumps when the answer comes.
    box.hidden = false;
    box.querySelector(".lanes").hidden = false;
    const key = rule ? JSON.stringify(rule) : "-";
    const old = key === box.dataset.key && rule && Date.now() - this._nextAt > NEXT_AGE;
    if (key === box.dataset.key && !old) return;
    box.dataset.key = key;
    this._nextAt = Date.now();
    clearTimeout(this._nextTimer);
    this._nextTimer = setTimeout(() => this._askNext(box, key, rule), old ? 0 : 400);
  }

  /** What is planned once for the device in the editor. */
  _plannedHere() {
    return this._group || this._kind() === "must_stay_on" ? [] : this._plansOf(this._data.devices.find((d) => d.id === this._editing), true);
  }

  /** Nothing of the rule is known ahead. What is planned once is, if anything is. */
  _onlyPlanned(box) {
    const text = this._planSaid(this._plannedHere());
    box.hidden = !text;
    box.querySelector(".lanes").hidden = true;
    const said = box.querySelector("small");
    if (said.textContent !== text) said.textContent = text;
  }

  async _askNext(box, key, rule) {
    const current = () => box.isConnected && box.dataset.key === key;
    if (!current()) return;
    let found;
    if (rule) {
      try {
        found = await this._hass.callWS({ type: "off_duty/preview", rule, ...(this._group ? {} : { device_id: this._editing }) });
      } catch (err) {
        // A server from before the preview: do not ask again.
        if (err?.code === "unknown_command") this._nextGone = true;
      }
      if (!current()) return;
    }
    if (found?.idle) {
      // Since when nobody used an entity Off Duty can know better than this page: right now goes by that.
      this._unused = { at: Date.now(), counts: found.idle, rooms: found.rooms || [] };
      this._say();
    }
    // Nothing is known ahead after all (no sunset near the poles), or the server cannot say.
    if (rule && !found) {
      this._onlyPlanned(box);
      return;
    }
    const lane = box.querySelector(".lane");
    const said = box.querySelector("small");
    const [from, to] = rule ? [new Date(found.day?.start).getTime(), new Date(found.day?.end).getTime()] : [];
    const at = (moment) => Math.round((Math.min(Math.max(new Date(moment).getTime(), from), to) - from) / (to - from) * 10000) / 100;
    const bar = (kind) => ([start, end]) => (Number.isFinite(at(start)) && Number.isFinite(at(end)) ? `<i class="${kind}" style="inset-inline-start:${at(start)}%;width:${Math.max(0, at(end) - at(start))}%"></i>` : "");
    const plans = this._plannedHere();
    const today = plans.filter((one) => new Date(one.start) < to && new Date(one.until) > from).map((one) => [one.start, one.until]);
    const bars = to > from ? [...(found.day.could || []).map(bar("may")), ...[...(found.day.sure || []), ...today].map(bar(""))].join("") : "";
    const text = rule ? [this._nextSaid(rule, found), this._planSaid(plans)].filter(Boolean).join(" · ") : t("Fill in the rule to see what happens next.");
    box.hidden = false;
    box.querySelector(".lanes").hidden = false;
    if (lane.dataset.bars !== bars) {
      lane.dataset.bars = bars;
      lane.innerHTML = bars;
    }
    // Only when it changes: a screen reader reads it out.
    if (said.textContent !== text) said.textContent = text;
  }

  /** A moment that is `days` midnights away where Home Assistant is: "today at 23:00", "Saturday at 07:00", "1 Nov at 00:00". */
  _momentSaid(moment, days) {
    const zone = this._hass.config?.time_zone;
    const at = new Date(moment);
    if (Number.isNaN(at.getTime()) || !Number.isInteger(days)) return "";
    const time = this._clockAt(at);
    if (days === 0) return t("today at {time}", { time });
    if (days === 1) return t("tomorrow at {time}", { time });
    const day = new Intl.DateTimeFormat(this._locale(), days < 7 ? { weekday: "long", timeZone: zone } : { day: "numeric", month: "short", ...(days > 300 ? { year: "numeric" } : {}), timeZone: zone }).format(at);
    return t("{day} at {time}", { day, time });
  }

  /** "Off duty today at 23:00 · back on duty tomorrow at 07:00 (+ 60 s boot delay) · nothing on Sat, Sun" */
  _nextSaid(rule, found) {
    const when = (moment, days) => this._momentSaid(moment, days);
    const what = new Intl.ListFormat(this._locale(), { type: "unit" }).format([...new Set((found.unknown || []).map((kind) => t(NEXT_WHEN[kind] || NEXT_WHEN.entity)))]);
    const off = when(found.off_at, found.off_days);
    if (!off) return found.days > 31 ? t("With this rule it does not go off duty in the next 12 months.") : t("With this rule it does not go off duty in the next 7 days.");
    let first;
    if (found.off_now) first = found.off_how === "earliest" ? t("Off duty {what}", { what }) : t("Off duty from now");
    else if (found.off_how === "sooner") first = t("Off duty {when}, or sooner {what}", { when: off, what });
    else if (found.off_how === "earliest") first = t("Off duty {when} at the earliest, and only {what}", { when: off, what });
    else first = t("Off duty {when}", { when: off });
    if (!found.off_now && found.wait > 0) first = t("{text} (after waiting {minutes} min)", { text: first, minutes: formatNumber(found.wait) });
    const latest = found.off_latest && t("{when} at the latest, if a wait began earlier", { when: when(found.off_latest, found.off_latest_days) });
    const on = when(found.on_at, found.on_days);
    let then = "";
    if (on) {
      then = found.on_how === "earliest" ? t("back on duty {when} at the earliest", { when: on }) : found.on_how === "latest" ? t("back on duty {when} at the latest", { when: on }) : t("back on duty {when}", { when: on });
      // Its integration is set up again that much later. Only marked: nothing is set up.
      const begin = rule.boot_delay ?? this._data.boot_delay;
      // One that follows the starts, as long as it begins with the same boot delay.
      const auto = rule.boot_auto && this._data.devices.find((d) => d.id === this._editing)?.boot_auto;
      const seconds = auto && auto.start === begin ? auto.seconds : begin;
      // Off duty for less time than it starts early: there is nothing to unload it for.
      if (found.early_short) then = t("{text} (too short to unload)", { text: then });
      else if (found.early_at) then = t("{text} (set up at {time})", { text: then, time: this._clockAt(new Date(found.early_at)) });
      else if (!rule.mark_only && seconds > 0) then = t("{text} (+ {seconds} s boot delay)", { text: then, seconds: formatNumber(seconds) });
    } else if (found.off_how === "exact") then = t("it stays off duty");
    const quiet = this._weekdays(found.quiet || []);
    const open = (found.unknown || []).includes("public_holidays") && t("the public holidays to come are not known");
    return [first, latest, then, open, quiet && t("nothing on {days}", { days: quiet })].filter(Boolean).join(" · ");
  }

  _rightNow(rule, id) {
    const { join, items } = shape(rule);
    const unless = exceptionsOf(rule);
    if (!unless.length && items.length === 1 && items[0].rule === "template" && !items[0].negate) return this._templateNow(items[0].template);
    const facts = [];
    const holds = (condition) => {
      const answer = this._holds(condition, id);
      // Each by itself: two conditions can both say that today is a public holiday.
      if (answer.fact) facts.push(...(answer.facts || [answer.fact]).map((fact) => `${fact}.`));
      return answer;
    };
    // As combine in rules.py: a group is the "and" or the "or" of its conditions, and the rule that of its items.
    // A wait only counts when nothing else makes it true at once.
    const together = (how, answers) => {
      const off = joined(how, answers.map((answer) => answer.off));
      const waits = off && (how === "and" ? answers.some((answer) => answer.wait) : answers.every((answer) => !answer.off || answer.wait));
      return { off, wait: waits && answers.find((answer) => answer.wait).wait };
    };
    const { off, wait } = together(join, items.map((item) => (item.conditions ? together(item.join, item.conditions.map(holds)) : holds(item))));
    // An exception goes before the rule. One whose minutes are not over does not count yet.
    // One that is not there any more always holds, so the device stays on duty.
    const besides = unless.map((one) => ({ ...holds(one), ...(one.rule === "saved" ? { off: true } : {}) }));
    const holding = besides.some((one) => one.off && !one.wait);
    const later = besides.find((one) => one.off && one.wait);
    // Not for times that do not count every week: then no two weeks have to be the same.
    const hours = this._onDutyHours(rule) && rule.rule === "times" && t("Off duty the rest: {hours} of the 168 hours in a week.", { hours: formatNumber(this._hoursOff(rule)) });
    // The rule's own wait, unless the device is off duty already: then nothing waits.
    const own = this._waitNow(rule);
    const first = off && !wait && own && !this._data.devices.find((d) => d.id === id)?.off_duty;
    let result = wait || first ? t("It would be off duty once this has lasted {minutes} min.", { minutes: wait || own }) : off === null ? t("That can't be told right now.") : off ? t("Right now it would be off duty.") : t("Right now it would be on duty.");
    if (holding) result = t("An exception holds, so right now it would be on duty.");
    else if (off !== false && besides.some((one) => one.off === null)) result = t("That can't be told right now.");
    else if (off && later) result = t("It would be on duty once this has lasted {minutes} min.", { minutes: later.wait });
    return [hours, ...new Set(facts), result].filter(Boolean).join(" ");
  }

  /**
   * Whether a condition is true now, as rules.py works it out, or null when that is not known.
   *
   * Turned round, one that cannot work is still not true, and what is not known stays that. While its minutes count
   * it is not true either: how long this has lasted already is not known here. As not_told in rules.py.
   */
  _holds(rule, id) {
    const { off, fact, facts, wait, broken } = this._plainHolds(rule, id);
    if (!rule.negate) return { off, fact, facts, wait };
    return { off: off === null ? null : !off && !broken, fact, facts };
  }

  _plainHolds(rule, id) {
    if (rule.rule === "saved") return { off: false, broken: true, fact: t(BROKEN.saved_gone) };
    if (rule.rule === "calendar") {
      const state = this._hass.states[rule.entity];
      if (!state) return { off: false, broken: true, fact: t(BROKEN.calendar_gone) };
      if (["unavailable", "unknown"].includes(state.state)) return { off: null, fact: t("{entity} is {state} now", { entity: this._entityName(rule.entity), state: this._hass.formatEntityState?.(state) ?? state.state }) };
      // As has_word and event_now in rules.py. Without a word the state of the calendar says enough.
      const word = (rule.word || "").toLowerCase();
      const events = this._calendars?.[rule.entity]?.filter((event) => event.summary.toLowerCase().includes(word));
      const now = Date.now();
      const going = events?.filter((event) => new Date(event.start) <= now && now < new Date(event.end)).sort((a, b) => new Date(b.end) - new Date(a.end))[0];
      const next = events?.find((event) => new Date(event.start) > now);
      const off = word ? (events ? Boolean(going) : null) : state.state === "on";
      if (going) return { off, fact: t("Now: {event}, until {end}", { event: going.summary || this._entityName(rule.entity), end: this._dayAt(going.end) }) };
      if (next) return { off, fact: t("Next: {when}", { when: this._span(next) }) };
      if (!events) return { off, fact: "" };
      return { off, fact: word ? t("No event with “{word}” in the next {days} days", { word: rule.word, days: CALENDAR_DAYS }) : t("No event in the next {days} days", { days: CALENDAR_DAYS }) };
    }
    if (rule.entity) {
      const state = this._hass.states[rule.entity];
      let fact = state ? t("{entity} is {state} now", { entity: this._entityName(rule.entity), state: this._hass.formatEntityState?.(state) ?? state.state }) : "";
      const said = reading(state, rule.attribute);
      if (rule.attribute) {
        const name = this._entityName(readsOf(rule));
        fact = said === null ? t("{entity} has no state to go by now", { entity: name }) : t("{entity} is {state} now", { entity: name, state: cut([said].flat().join(", ")) || "[]" });
      }
      if (said === null) return { off: null, fact };
      if (rule.rule === "plug_power") {
        const watts = Number(state.state);
        if (Number.isNaN(watts)) return { off: null, fact };
        // Low since the last reading at least: how long before that is not known here.
        const wait = Date.now() - new Date(state.last_changed) < rule.minutes * 60000 && rule.minutes;
        return { off: watts < rule.watts, fact, wait: watts < rule.watts && wait };
      }
      if (rule.rule === "number") {
        const number = Array.isArray(said) ? null : toNumber(said);
        if (number === null) return { off: null, fact };
        const off = rule.below !== undefined ? number < rule.below : number > rule.above;
        // Past the limit since the last reading at least: how long before that is not known here.
        const minutes = rule.minutes ?? 5;
        return { off, fact, wait: off && Date.now() - new Date((rule.attribute && state.last_updated) || state.last_changed) < minutes * 60000 && minutes };
      }
      if (rule.rule === "idle") {
        if (rule.states?.some((one) => one.toLowerCase() === said.toLowerCase())) return { off: false, fact };
        const same = (count) => count.entity === rule.entity && String(count.states) === String(rule.states || []);
        const changed = new Date(state.last_changed).getTime();
        // What was asked holds until the entity changes again.
        const count = this._unused?.at >= changed ? this._unused.counts.find(same) : null;
        const since = count?.since ? new Date(count.since).getTime() : changed;
        return { off: Date.now() - since >= rule.hours * 3600000, fact: Number.isNaN(since) ? fact : `${fact}. ${t("No use seen since {time}", { time: this._when(since) })}` };
      }
      return { off: (rule.rule === "plug_off" ? ["off"] : statesOf(rule)).some((wanted) => [said].flat().some((one) => wanted.toLowerCase() === one.toLowerCase())), fact };
    }
    if (rule.rule === "room") {
      const room = this._rooms?.find((one) => one.id === rule.room);
      if (!room) return { off: false, broken: true, fact: this._roomSaid(rule.room).replace(/\.$/, "") };
      const states = room.sensors.map((sensor) => this._hass.states[sensor] || { entity_id: sensor });
      const name = this._roomName(rule.room);
      if (states.some((s) => s.state === "on")) return { off: false, fact: t("Somebody is in {room} now", { room: name }) };
      const lost = states.find((s) => !s.state || ["unavailable", "unknown"].includes(s.state));
      if (lost) return { off: null, fact: t("{entity} has no state to go by now", { entity: this._entityName(lost.entity_id) }) };
      const changed = Math.max(...states.map((s) => new Date(s.last_changed).getTime()));
      // What was asked holds until one of the sensors changes again.
      const count = this._unused?.at >= changed ? this._unused.rooms.find((one) => one.room === rule.room) : null;
      const since = count?.empty_since ? new Date(count.empty_since).getTime() : changed;
      return { off: true, fact: t("{room} has been empty since {time}", { room: name, time: this._when(since) }), wait: Date.now() - since < rule.minutes * 60000 && rule.minutes };
    }
    if (rule.rule === "times" || rule.rule === "dates") {
      // In the time zone of Home Assistant, which can be another one than this device's.
      const parts = new Intl.DateTimeFormat("en-GB", { timeZone: this._hass.config?.time_zone, weekday: "short", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
      const at = Object.fromEntries(parts.map((part) => [part.type, part.value]));
      const { start, end } = rule;
      if (rule.rule === "dates") {
        const day = `${at.month}-${at.day}`;
        return { off: start <= end ? start <= day && day <= end : day >= start || day <= end };
      }
      const clock = `${at.hour}:${at.minute}`;
      const today = WEEKDAYS.indexOf(at.weekday.toLowerCase());
      const { weeks, cycle, public_holidays: way } = rule;
      const date = this._today();
      // Which days are public holidays only the server knows. One nobody can tell anything about is an ordinary day.
      const { today: isToday = null, yesterday = null, waiting } = this._data.public_holidays || {};
      const free = (day) => Boolean(way) && (day ? yesterday : isToday) === true;
      // As day_counts in rules.py: of the day the times begin on. 0 is today, -1 yesterday.
      const counts = (day) => (cycle ? dayIn(cycle, date + day * 864e5) < cycle.on : !weeks || weekOf(date + day * 864e5) % 2 === (weeks === "odd" ? 1 : 0));
      // As day_begins in rules.py: a public holiday is a Sunday of that same week, or no day at all.
      const wanted = (day) => !(free(day) && way === "skip") && (!rule.days || rule.days.includes(free(day) ? "sun" : WEEKDAYS[(today + day + 7) % 7])) && counts(day);
      const inside = start < end ? start <= clock && clock < end && wanted(0) : (clock >= start && wanted(0)) || (clock < end && wanted(-1));
      let fact = "";
      if (cycle) {
        const day = dayIn(cycle, date);
        fact = day < cycle.on ? t("Today is day {day} of {days} with these times", { day: day + 1, days: cycle.on }) : t("Today is day {day} of {days} without these times", { day: day + 1 - cycle.on, days: cycle.off });
      } else if (weeks) {
        const week = weekOf(date);
        fact = week % 2 ? t("It is week {week} now, an odd week", { week }) : t("It is week {week} now, an even week", { week });
      }
      if (way) {
        const asked = isToday === null ? t("Nobody says whether today is a public holiday") : this._todaySaid(isToday);
        // The night that began yesterday goes by what yesterday was.
        const said = start >= end && clock < end && yesterday ? t("Yesterday was a public holiday") : asked;
        const facts = [fact, said].filter(Boolean);
        // The first minutes after a start: the server keeps its last answer.
        return { off: waiting ? null : rule.on_duty ? !inside : inside, fact: facts.join(". "), facts };
      }
      // On duty hours: off duty at every other moment.
      return { off: rule.on_duty ? !inside : inside, fact };
    }
    if (rule.rule === "sun_down") {
      const sun = this._hass.states["sun.sun"];
      if (!sun || ["unavailable", "unknown"].includes(sun.state)) return { off: null };
      if (rule.below !== undefined) {
        const height = Number(sun.attributes?.elevation ?? NaN);
        if (Number.isNaN(height)) return { off: null };
        return { off: height < rule.below, fact: t("The sun is at {degrees}° now", { degrees: formatNumber(height) }) };
      }
      const { sunsets = [], sunrises = [] } = this._sun || {};
      if ((rule.start_offset || rule.end_offset) && sunsets.length + sunrises.length) {
        const now = Date.now();
        const nights = this._nights(sunsets, sunrises, rule.start_offset || 0, rule.end_offset || 0);
        const inside = nights.find(([start, end]) => (start === null || start <= now) && (end === null || now < end));
        // The night it is now, or else the next one.
        const shown = [inside, nights.find(([start, end]) => start > now && end !== null)].find((night) => night && night[0] !== null && night[1] !== null);
        const fact = shown ? t("Today that is {start} to {end}", { start: this._clockAt(shown[0]), end: this._clockAt(shown[1]) }) : inside ? "" : t("With these minutes no night is left");
        return { off: Boolean(inside), fact };
      }
      // Without offsets, and on days without a sunset or sunrise.
      return { off: sun.state === "below_horizon" };
    }
    if (rule.rule === "follows") {
      const other = this._data.devices.find((d) => d.id === rule.device);
      const problem = this._followProblem(this._rules(), id, rule.device);
      if (problem || !other) return { off: false, broken: true, fact: t(BROKEN[problem || "follow_gone"]) };
      const device = this._name(other.id, other.name);
      // Waking up counts as on duty: this device starts its own boot delay at the same moment.
      if (!other.off_duty) return { off: false, fact: t("{device} is on duty now", { device }) };
      const reason = this._reason(other.reason);
      if (!reason) return { off: true, fact: t("{device} is off duty now", { device }) };
      return { off: true, fact: t("{device} is off duty now: {reason}", { device, reason: this._startsWithName(other.reason) ? reason : lower(reason) }) };
    }
    if (rule.rule === "gone") {
      const said = this._others?.[rule.device];
      // Being asked, or the server could not be reached.
      if (!said) return { off: null, fact: "" };
      if (said.problem) return { off: false, broken: true, fact: t(BROKEN[said.problem]) };
      const wait = said.gone && Date.now() - new Date(said.since) < rule.minutes * 60000 && rule.minutes;
      return { off: said.gone, fact: this._goneSaid(rule.device, said), wait };
    }
    if (rule.rule === "away") {
      const problem = this._awayProblem(rule);
      if (problem) return { off: false, broken: true, fact: t(BROKEN[problem]) };
      const people = this._awayPeople(rule);
      const home = people.find((p) => p.state === "home");
      if (home) return { off: false, fact: t("{person} is home now", { person: home.name }) };
      // Somebody who cannot be located could be at home: the last answer stands.
      const lost = people.find((p) => ["unavailable", "unknown"].includes(p.state));
      if (lost) return { off: null, fact: t("Home Assistant does not know where {person} is now", { person: lost.name }) };
      const minutes = rule.minutes ?? 5;
      // Away since the last change at least: how long before that is not known here.
      const wait = Date.now() - Math.max(...people.map((p) => new Date(p.changed))) < minutes * 60000 && minutes;
      return { off: true, fact: rule.person ? t("{person} is away now", { person: people[0].name }) : t("Nobody is home now"), wait };
    }
    if (rule.rule === "no_answer") {
      const ping = this._pings?.[rule.host];
      // Being asked, or the server could not be reached.
      if (!ping) return { off: null, fact: "" };
      // No ping could be sent: the device stays on duty.
      if (ping.answers === null) return { off: false, fact: t(BROKEN[ping.problem] || BROKEN.ping_failed) };
      if (ping.answers) return { off: false, fact: t("{host} answers now", { host: rule.host }) };
      const minutes = rule.minutes ?? 2;
      const wait = Date.now() - new Date(ping.since) < minutes * 60000 && minutes;
      return { off: true, fact: t("{host} does not answer now", { host: rule.host }), wait };
    }
    if (rule.rule === "template") {
      // What the server answered when it was last asked: a template cannot be worked out here.
      const said = this._templates?.[rule.template];
      if (!said) return { off: null, fact: "" };
      if (said.refused) return { off: false, broken: true, fact: this._templateRefused(said).replace(/\.$/, "") };
      if (said.unseen.length) return { off: null, fact: t("{entity} has no state to go by now", { entity: this._entityName(said.unseen[0]) }) };
      return { off: said.true, fact: said.true ? t("Your template is true now") : t("Your template is false now") };
    }
    if (rule.rule === "switch") {
      const own = this._entitiesOf(id).find((e) => e.platform === "off_duty" && e.entity_id.startsWith("switch."));
      const state = own && this._hass.states[own.entity_id]?.state;
      return { off: state === "on" };
    }
    return { off: Boolean(this._dialog.querySelector("[name=until]").value || this._data.devices.find((d) => d.id === id)?.by_hand) };
  }

  /** Offer the states an entity can have. */
  _bindEntity(prefix) {
    const entity = this._dialog.querySelector(`[name=${prefix}entity_entity]`);
    const show = () => {
      const state = this._hass.states[entity.value.trim()];
      const domain = entity.value.split(".")[0];
      const known = { person: ["home", "not_home"], device_tracker: ["home", "not_home"] }[domain] || ["on", "off"];
      const attribute = this._dialog.querySelector(`[name=${prefix}entity_attribute]`).value;
      // Of an attribute what it says now, and of some Home Assistant keeps the list beside it: source and source_list, preset_mode and preset_modes.
      const list = attribute && [state?.attributes[`${attribute}_list`], state?.attributes[`${attribute}s`]].find(Array.isArray);
      const says = attribute && [reading(state, attribute) ?? []].flat();
      const states = attribute ? [...new Set([...(attributeSays(list || []) || []), ...says])] : state ? [...new Set([...(state.attributes.options || known), state.state])] : known;
      const chosen = this._chosenStates(this._dialog.querySelector(`[data-states=${prefix}state]`)).map((s) => s.toLowerCase());
      this._dialog.querySelector(`#${prefix}its-states`).innerHTML = states.filter((s) => !chosen.includes(s.toLowerCase())).map((s) => `<option value="${esc(s)}"></option>`).join("");
    };
    entity.addEventListener("input", show);
    show();
    const used = this._dialog.querySelector(`[name=${prefix}idle_entity]`);
    const box = this._dialog.querySelector(`[data-states=${prefix}idle_state]`);
    const offer = () => {
      if (!used) return; // not in the form of an exception
      const state = this._hass.states[used.value];
      const states = state ? [...new Set([...(state.attributes.options || (toNumber(state.state) === null ? ["on"] : [])), state.state])] : [];
      const chosen = this._chosenStates(box).map((s) => s.toLowerCase());
      this._dialog.querySelector(`#${prefix}idle-its-states`).innerHTML = states.filter((s) => !chosen.includes(s.toLowerCase())).map((s) => `<option value="${esc(s)}"></option>`).join("");
    };
    used?.addEventListener("change", offer);
    offer();
    this._offerStates = () => {
      show();
      offer();
    };
    // What is typed below was for something else.
    this._dialog.querySelector(`[name=${prefix}entity_attribute]`).addEventListener("change", (ev) => {
      for (const chip of this._dialog.querySelectorAll(`[data-states=${prefix}state] [data-state]`)) chip.remove();
      this._dialog.querySelector(`[name=${prefix}state]`).value = ev.target.value ? "" : "off";
      show();
    });
    // With a list there, Enter adds to it. With one state it saves, as in every other field.
    for (const list of this._dialog.querySelectorAll("[data-states]")) {
      list.querySelector("input").addEventListener("keydown", (ev) => {
        if (ev.key !== "Enter" || ev.defaultPrevented || ev.isComposing || !ev.target.value.trim() || !this._chosenStates().length) return;
        ev.preventDefault();
        ev.stopPropagation();
        this._addState();
      });
    }
  }

  /** The list of states of the condition that is chosen: what an entity is in, or what counts as use of one. */
  _stateBox() {
    return this._dialog.querySelector(`[data-states=${this._formKind() === "idle" ? "idle_state" : "state"}]`);
  }

  /** The states in that list, without the one in the field. */
  _chosenStates(box = this._stateBox()) {
    return [...box.querySelectorAll("[data-state]")].map((chip) => chip.dataset.state);
  }

  /** Put the state in the field in the list, so there is room for another one. */
  _addState() {
    const field = this._stateBox().querySelector("input");
    const state = field.value.trim();
    if (state && eachOnce([...this._chosenStates(), state]).length > this._chosenStates().length) field.insertAdjacentHTML("beforebegin", stateChip(state));
    field.value = "";
    this._statesChanged();
    field.focus();
  }

  _dropState(chip) {
    const next = chip.nextElementSibling;
    chip.remove();
    this._statesChanged();
    (next.querySelector("button") || next).focus();
  }

  _statesChanged() {
    this._edited = true;
    this._offerStates();
    this._refresh();
  }

  _monthDayFields(name, value, prefix = "") {
    const [month, day] = value.split("-").map(Number);
    const language = this._locale();
    const months = Array.from({ length: 12 }, (_, i) => new Intl.DateTimeFormat(language, { month: "short", timeZone: "UTC" }).format(Date.UTC(2024, i, 1)));
    return `<input class="field" type="number" inputmode="numeric" name="${prefix}${name}_day" min="1" max="31" value="${day}" aria-label="${name === "start" ? t("From day") : t("To day")}">
      <select class="field" name="${prefix}${name}_month" aria-label="${name === "start" ? t("From month") : t("To month")}">${months.map((m, i) => `<option value="${i + 1}" ${i + 1 === month ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>`;
  }

  /** A device that has its rule from a label or a room: change that rule, or give the device one of its own. */
  _askMember(device) {
    const key = `${device.from.kind}:${device.from.id}`;
    const whose = device.from.kind === "label" ? t("This device has the rule of the label {name}.", device.from) : t("This device has the rule of the room {name}.", device.from);
    this._open(`<div class="top ask"><h2 id="title" tabindex="-1">${esc(this._name(device.id, device.name))}</h2>${this._pinButton(device.id)}</div>
      <div class="body"><p><b>${esc(whose)}</b> ${esc(this._rule(device.rule))}.</p>
        <p>${t("Change that rule for all its devices, or give this device a rule of its own. With its own rule it is an exception: it no longer follows the label or the room.")}</p>${this._whyFold(device)}</div>
      <div class="acts"><button class="btn" type="button" data-do="own-rule" data-id="${esc(device.id)}">${t("Give it its own rule")}</button><span class="gap"></span>
        <button class="btn fill" type="button" data-do="group-edit" data-id="${esc(key)}">${device.from.kind === "label" ? t("Edit the rule of the label") : t("Edit the rule of the room")}</button></div>`);
  }

  /** Who gets the rule in the editor, and who is left out. Drawn again when another label or room is chosen. */
  _showMembers() {
    const box = this._dialog.querySelector("[data-members]");
    if (!box) return;
    const key = this._group.isNew ? this._dialog.querySelector("[name=group_target]").value : this._group.key;
    const choice = this._groupChoices.find((c) => `${c.kind}:${c.id}` === key);
    if (!choice) {
      box.innerHTML = "";
      return;
    }
    const few = (names) => (names.length > 12 ? [...names.slice(0, 12), t("{count} more", { count: names.length - 12 })] : names).join(", ");
    const why = (d) =>
      t({ must_stay_on: N("{name} (must stay on)"), own_rule: N("{name} (has its own rule)"), other_group: N("{name} (has the rule of the label {group})") }[d.why], { name: this._name(d.id, d.name), group: d.group });
    const names = few(choice.devices.map((d) => this._name(d.id, d.name)));
    const joins = choice.kind === "label" ? t("A device that gets this label later joins on its own.") : t("A device that is moved to this room later joins on its own.");
    box.innerHTML = `<p><b>${choice.devices.length ? esc(tn(choice.devices.length, "{n} device gets this rule: {names}", "{n} devices get this rule: {names}", { names })) : t("No device gets this rule yet.")}</b> ${joins}</p>
      ${choice.left_out.length ? `<p>${esc(t("Left out: {names}", { names: few(choice.left_out.map(why)) }))}</p>` : ""}`;
  }

  _confirmGroupRemove(key) {
    const group = this._data.groups.find((g) => `${g.kind}:${g.id}` === key);
    if (!group) return;
    const title = group.kind === "label" ? t("Delete the rule of the label {name}?", { name: esc(group.name) }) : t("Delete the rule of the room {name}?", { name: esc(group.name) });
    const count = group.devices.length ? tn(group.devices.length, "{n} device has this rule now.", "{n} devices have this rule now.") : t("No device has this rule now.");
    this._open(`<h2 id="title" tabindex="-1">${title}</h2>
      <div class="body"><p>${count} ${t("They are not watched any more: an integration that is unloaded is set up again, and their Off Duty entities are removed. The devices keep their label and their room.")}</p>
        <p>${t("A device with a rule of its own keeps it.")}</p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn danger" type="button" data-do="group-remove" data-id="${esc(key)}">${t("Delete rule")}</button></div>`);
  }

  /** The editor for the rule of a label or a room: the one with this key, or a new one without a key. */
  async _editGroup(key) {
    const found = this._data.groups.find((g) => `${g.kind}:${g.id}` === key);
    if (key && !found) return;
    await this._edit(key || "group:new", false, found ? { ...found, key } : { isNew: true, key: "" });
  }

  /**
   * What the last starts of a device say about its boot delay: a box with a longer one to use, or one quiet line.
   * Both are made, and `_refresh` shows the one that fits the delay in the field. Nothing before the first start.
   */
  _learned(device) {
    const boot = device?.boot;
    if (!boot) return "";
    const n = boot.starts.length;
    const quiet = `<p class="learned" data-mode="off" data-learned="quiet"><small>${tn(n, "The last start was ready within {seconds} s", "The last {n} starts were ready within {seconds} s", { seconds: boot.within })}</small></p>`;
    if (!boot.suggest) return quiet;
    const measured = boot.starts.filter((start) => start.measured).length;
    const range = boot.low === boot.high ? `${boot.high} ${t("s")}` : t("{low} to {high} s", boot);
    const scale = 36 / Math.max(boot.within, boot.delay, 1);
    const bars = boot.starts.map((start) => `<i ${start.measured ? "" : 'class="in"'} style="height:${Math.round(start.seconds * scale)}px" title="${start.measured ? "" : "≤ "}${start.seconds} ${t("s")}"></i>`).join("");
    return `<div class="banner learned" data-mode="off" data-learned="box" data-high="${boot.high}"><span><b>${t("It needs about {n} s", { n: boot.about })}</b>${
      measured === n ? tn(n, "Measured on the last start: {range}.", "Measured on the last {n} starts: {range}.", { range }) : tn(n, "Measured on {measured} of the last start: {range}.", "Measured on {measured} of the last {n} starts: {range}.", { measured, range })
    } ${t("With {seconds} s the first try often fails.", { seconds: boot.delay })}<span class="spark" aria-hidden="true">${bars}<u style="bottom:${Math.round(boot.delay * scale)}px"></u></span></span>
      <span class="end">${boot.card ? `<button class="btn" type="button" data-do="ignore" data-id="${esc(device.id)}">${t("Ignore")}</button>` : ""}<button class="btn soft" type="button" data-do="use-boot" data-seconds="${boot.suggest}">${t("Use {seconds} s", { seconds: boot.suggest })}</button></span></div>${quiet}`;
  }

  /**
   * What is known about this kind of device (known_devices.py), each with its source and a button that fills in the
   * field. What was measured here goes first, and `_refresh` hides what the editor says already.
   */
  _knownHints(info, known, also, others) {
    const { boot_delay: boot, one_thing: one, leaves_network: leaves } = info.known || {};
    const hint = (what, { source, value }, title, text, button) => `<div class="banner" data-main data-mode="off" data-known="${what}" data-says="${esc(value)}"><span><b>${title}</b>${text} <a href="${esc(source)}" target="_blank" rel="noopener noreferrer">${esc(t("Source: {site}", { site: new URL(source).hostname }))}</a></span><span class="end">${button}</span></div>`;
    const use = (what, name) => `<button class="btn soft" type="button" data-do="use-known" data-what="${what}" aria-label="${esc(t("Use: {name}", { name }))}">${t("Use")}</button>`;
    return [
      leaves && !known && this._host && !also.length && hint("silent", leaves, t("It can leave the network when it is switched off"), t("Off Duty can then go by “It does not answer on the network”."), use("silent", t(CONDITIONS.no_answer))),
      one && others && hint("whole", one, t("Its devices are parts of one thing and go off together"), esc(t("With “Include all devices of this integration”, its integration is unloaded for these too: {names}.", { names: others })), use("whole", t("Include all devices of this integration"))),
      boot && !known?.boot && hint("boot", boot, t("Its documentation says that it can take {seconds} s to start", { seconds: boot.value }), "", `<button class="btn soft" type="button" data-do="use-boot" data-seconds="${esc(boot.value)}">${t("Use {seconds} s", { seconds: boot.value })}</button>`),
    ].filter(Boolean).join("");
  }

  /** The boot delay that follows the starts: the one it uses now, and where that comes from. */
  _autoSaid(auto) {
    const { seconds, start, at } = auto;
    return at
      ? t("Uses {seconds} s now, because its starts took longer than the {start} s it began with. Last changed on {date}.", { seconds, start, date: this._format({ day: "numeric", month: "short", year: "numeric" }).format(new Date(at)) })
      : t("Uses {seconds} s now, as set: its starts did not ask for longer.", { seconds });
  }

  /** The editor with a better rule filled in (better_rule.py). A device with the rule of a label or a room gets one of its own. */
  async _editBetter(id) {
    const device = this._data.devices.find((d) => d.id === id);
    if (device?.better) await this._edit(id, Boolean(device.from), null, [], device.better);
  }

  /** The editor with the dates of its season filled in (seasonal.py), for a device that has a rule. */
  async _editSeason(id) {
    const device = this._data.devices.find((d) => d.id === id);
    if (device?.season) await this._edit(id, Boolean(device.from), null, [], { ...device.season, kind: "season", watched: true });
  }

  /** The editor with an alert about its power filled in (power_check.py), for a device that must stay on. */
  async _editCheck(id) {
    const device = this._data.devices.find((d) => d.id === id);
    if (device?.power_check) await this._edit(id, false, null, [], { ...device.power_check, kind: "check" });
  }

  /** What the fields of the editor need to know from the server, about a device and about these conditions. */
  async _askFacts(id, conditions, group, plug) {
    const of = (kind, key) => conditions.filter((condition) => condition.rule === kind).map((condition) => condition[key]);
    const [calendars, hosts, templates] = [of("calendar", "entity"), of("no_answer", "host"), of("template", "template")];
    // Without the key when there is none: a server from before the calendar rule refuses it.
    const info = await this._hass.callWS({ type: "off_duty/device", device_id: id, ...(plug ? { plugs: [plug] } : {}), ...(calendars.length ? { calendars: [...new Set(calendars)] } : {}), ...(hosts.length ? { hosts: [...new Set(hosts)] } : {}), ...(templates.length ? { templates: [...new Set(templates)] } : {}) });
    this._sun = info.sun;
    // A rule for a label or a room is for many devices: no address fits them all.
    this._host = (!group && info.host) || "";
    this._tracker = info.tracker;
    this._rooms = info.rooms || [];
    this._reached = info.reached || [];
    this._others = {};
    // A device behind a hub, such as a Zigbee lamp, has no address of its own.
    this._behindHub = info.never_unloaded;
    this._calendars = { ...info.calendars };
    this._pings = { ...info.pings };
    this._plugs = { ...info.plugs };
    this._templates = Object.fromEntries(Object.entries(info.templates || {}).map(([text, said]) => [text, { ...said, at: Date.now() }]));
    return info;
  }

  /** `own` opens the editor for a device that has its rule from a label or a room. `group` is for the rule of one. `better` is another rule to begin with. */
  async _edit(id, own = false, group = null, also = [], better = null) {
    const member = group ? null : this._data.devices.find((d) => d.id === id);
    if (member?.from && !own) {
      this._askMember(member);
      return;
    }
    let info;
    try {
      const saved = group ? group.rule : member?.rule;
      if (group) this._groupChoices = await this._hass.callWS({ type: "off_duty/groups" });
      info = await this._askFacts(id, everything(saved), group, saved?.rule === "must_stay_on" && saved.entity);
    } catch (err) {
      this._open(`<h2 id="title" tabindex="-1">${t("Can't open this device")}</h2><div class="body"><p>${esc(t(problem(err)))}</p></div>
        <div class="acts"><span class="gap"></span><button class="btn fill" type="button" data-do="close">${t("Close")}</button></div>`);
      return;
    }
    const known = this._data.devices.find((d) => d.id === id);
    const device = this._device(id);
    const name = known?.name || device?.name_by_user || device?.name || id;
    const suggestion = known ? null : this._data.suggestions.items.find((d) => d.id === id) || this._loud().find((d) => d.id === id) || this._newOnes().find((d) => d.id === id || d.devices?.includes(id));
    const suggested = { power: { rule: "plug_power", entity: suggestion?.entity, watts: suggestion?.watts, minutes: 2 }, plug: { rule: "plug_off", entity: suggestion?.entity },
      times: { rule: "times", start: suggestion?.start, end: suggestion?.end, ...(suggestion?.weekdays ? { days: suggestion.weekdays } : {}) } };
    // An integration that cannot connect has no plug to point at. Its periods may say the times of day.
    if (suggestion?.kind === "failing" && suggestion.start) suggested.failing = suggested.times;
    suggested.watch = { rule: "must_stay_on" };
    suggested.season = { rule: "dates", start: suggestion?.start, end: suggestion?.end };
    suggested.sun = { rule: "sun_down", ...(suggestion?.start_offset ? { start_offset: suggestion.start_offset } : {}), ...(suggestion?.end_offset ? { end_offset: suggestion.end_offset } : {}) };
    suggested.state = { rule: "entity", entity: suggestion?.entity, state: suggestion?.state };
    suggested.twin = suggested.follows = { rule: "follows", device: suggestion?.device };
    // No plug and no time of day explains it. What is left is to ask the device itself.
    suggested.network = { rule: "no_answer", host: this._host, minutes: 2 };
    if (this._host) suggested.offline = suggested.noisy = suggested.network;
    // Nothing is known of a new device yet. The address is of this one only: no rule for several.
    suggested.new = suggestion?.signal ? suggested.watch : this._host && !also.length ? suggested.network : undefined;
    const rule = better?.rule || group?.rule || known?.rule || suggested[suggestion?.kind] || { rule: "plug_off" };
    const evidence = suggestion && suggestion.kind !== "noisy" ? this._evidence(suggestion).filter(Boolean).join(". ") : "";
    // Its rule was suggested for a look: why, and the two ways out. "Stop watching" is at the bottom as always.
    const said = better ? this._evidence({ kind: "better", ...better })[0] : "";
    const dated = better?.kind === "season";
    const wrong = better?.kind === "check"
      ? `<div class="banner" data-main><span><b>${esc(said)}</b>${t("A plug can work while what is behind it has stopped. With the rule below you get an alert when it draws less than {watts} W for {time}. Nothing is saved until you press Save.", { watts: better.watts, time: this._duration(better.minutes) })}</span>
          <span class="end"><button class="btn" type="button" data-do="check-ignore" data-id="${esc(id)}">${t("Ignore")}</button></span></div>`
      : dated
      ? `<div class="banner" data-main><span><b>${esc(said)}</b>${t("The rule below is changed: with it, the device goes off duty on those dates by itself. Nothing is saved until you press Save.")}
          <br>${t("Now: {value}", { value: `<bdi>${esc(this._rule(known.rule))}</bdi>` })}</span>
          <span class="end"><button class="btn" type="button" data-do="season-ignore" data-id="${esc(id)}">${t("Ignore")}</button></span></div>${this._why({ ...better, id })}`
      : better
      ? `<div class="banner" data-main><span><b>${esc(said)}</b>${t("The rule below is changed: with it, the device would have been on duty then. Nothing is saved until you press Save.")}
          <br>${t("Now: {value}", { value: `<bdi>${esc(this._rule(known.rule))}</bdi>` })}<br>${t("Counted since {date}", { date: esc(this._dayAt(better.since, false)) })}</span>
          <span class="end"><button class="btn" type="button" data-do="better-ignore" data-id="${esc(id)}">${t("Ignore")}</button></span></div>`
      : "";
    const idle = known?.unused && !group && !own && !better
      ? `<div class="banner" data-main><span><b>${esc(this._unusedSaid(known.unused))}</b>${tn(known.unused.need, "", "If the rule is no longer needed, stop watching the device. Keep it, and Off Duty asks again after {n} more days without use.")}</span>
          <span class="end"><button class="btn soft" type="button" data-do="keep" data-id="${esc(id)}">${t("Keep it")}</button></span></div>`
      : "";
    // The same for one with a rule and for one without: only somebody who looks at the log knows whether it is a fault.
    const noise = group || better ? null : this._loud().find((d) => d.id === id);
    const loud = noise
      ? `<div class="banner" data-main><span><b>${esc(this._evidence(noise)[0])}</b>${t("Is it off then, on purpose? A rule for those times ends the errors. If it should be on, look at the log of Home Assistant first: it can be a real fault.")}
          <br>${t("Counted since {date}", { date: esc(this._dayAt(noise.since, false)) })}</span>
          <span class="end"><button class="btn" type="button" data-do="noisy-ignore" data-id="${esc(id)}">${t("Ignore")}</button></span></div>`
      : "";
    // Its rule cannot work: why, at the top, for whoever came here to fix it.
    const ills = group ? group.health || [] : known && !own ? this._ills(known) : [];
    const sick = ills.length
      ? `<div class="banner care" data-main role="alert"><span><b>${esc(ills.map((p) => this._ailment(p)).join(" · "))}</b>${t("Change the rule below and save it. This warning goes away when the rule works again.")}</span></div>`
      : "";
    const about = group
      ? t("One boot delay for all its devices. An integration is unloaded only while all its devices are off duty, and hubs never are.")
      : info.never_unloaded
      ? t("{integration} is never unloaded, because other things depend on it. Off Duty marks this device off duty and leaves the integration alone.", { integration: info.integration || t("Its integration") })
      : info.devices > 1
        ? tn(info.devices, "", "{integration} has {n} devices under “{title}”. Off Duty unloads it only while all of them are off duty; until then it marks this device only.", info)
        : t("{integration} has only this device, so Off Duty can unload it while the device is off: no retries, no errors, and its entities read unavailable.", info);
    const others = info.others.slice(0, 6).join(", ") + (info.others.length > 6 ? ", …" : "");
    // An Off Duty from before it does not say.
    const twins = info.twins || [];
    const must = rule.rule === "must_stay_on";
    const seg = (name, label, items, value) => `<div class="seg" role="radiogroup" aria-label="${label}">${items.map(([key, text]) => `<label><input type="radio" name="${name}" value="${key}" ${key === value ? "checked" : ""}><span>${text}</span></label>`).join("")}</div>`;
    this._lists = new Map([["#all-entities", () => this._allEntities(id)]]);
    this._editing = id;
    this._unused = null;
    this._group = group;
    // A trial that is going on keeps its end when its rule is saved again. One that is over starts again.
    this._trialUntil = rule.trial_until && new Date(rule.trial_until) > Date.now() ? rule.trial_until : null;
    const trialDays = this._trialUntil ? Math.min(MAX_TRIAL_DAYS, Math.max(1, Math.ceil((new Date(this._trialUntil) - Date.now()) / 864e5))) : DEFAULT_TRIAL_DAYS;
    const trialSeen = known?.trial && !own ? `${this._trialSaid(known.trial).join(" · ")}.` : rule.trial_until && !this._trialUntil ? `${t("The trial is over")}.` : "";
    const trialNote = rule.trial_until && !this._trialUntil ? t("Saving starts a new trial. With the switch off the rule is real.") : "";
    this._autoChoices = info.automations || [];
    this._autos = new Set(rule.automations || []);
    this._otherWaits = waitsOf(rule);
    this._autosAll = false;
    this._items = must ? [{ rule: "plug_off" }] : shape(rule).items;
    this._unless = exceptionsOf(rule);
    this._eventSwitch = !!rule.event_switch;
    this._earlyGiven = false;
    this._wholeGiven = false;
    // A condition that is added is joined with And until somebody chooses.
    this._join = withoutExceptions(rule).join === "or" ? "or" : "and";
    this._at = this._single() ? [0] : null;
    this._fresh = false;
    const plus = `<ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon>`;
    const where = [this._area(id), info.integration].filter(Boolean).join(" · ");
    // A new rule is for a label or a room that has none yet.
    const free = group?.isNew ? this._groupChoices.filter((c) => !this._data.groups.some((g) => g.kind === c.kind && g.id === c.id)) : [];
    const pick = (kind, label) => {
      const options = free.filter((c) => c.kind === kind).sort(byName);
      return options.length ? `<optgroup label="${label}">${options.map((c) => `<option value="${esc(`${c.kind}:${c.id}`)}">${esc(c.name)}</option>`).join("")}</optgroup>` : "";
    };
    const heading = !group ? `${esc(name)}<small>${esc(where)}</small>` : group.isNew ? t("Rule for a label or room") : esc(this._groupTitle(group));
    const whose = !group
      ? ""
      : `${group.isNew ? `<select class="field wide" name="group_target" aria-label="${t("Label or room")}"><option value="">${free.length ? t("Choose a label or a room…") : t("Every label and room has a rule already")}</option>${pick("label", t("Labels"))}${pick("area", t("Rooms"))}</select>
          <p>${t("Every device with the label, or in the room, gets this rule. Labels and rooms are made in Home Assistant's settings.")}</p>` : ""}<div data-members></div>`;
    const exception = own && known?.from ? `<p><b>${known.from.kind === "label" ? t("Saving gives this device a rule of its own. It then no longer follows the label {name}.", { name: esc(known.from.name) }) : t("Saving gives this device a rule of its own. It then no longer follows the room {name}.", { name: esc(known.from.name) })}</b></p>` : "";

    this._open(`<div class="top"><button class="menu" type="button" data-do="close" aria-label="${t("Close")}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button>
        <h2 id="title" tabindex="-1">${heading}</h2>${known && !group ? this._pinButton(id) : ""}</div>
      <div class="say" role="status" data-id="${esc(id)}"><b></b><span></span></div>
      <div class="body">${sick}${wrong}${loud}${idle}${evidence ? `<p><b>${esc(evidence)}${suggestion.kind === "new" && !suggestion.devices ? "" : "."}</b></p>` : ""}${group ? "" : `<div data-mode="off"><p data-also-said hidden></p></div>`}${this._why(suggestion)}${this._failingSeen(suggestion)}${exception}${whose ? `<div data-main>${whose}</div>` : ""}${group ? "" : this._whyFold(known)}
        <div data-main ${group ? "hidden" : ""}>${seg("mode", t("What this device should do"), [["off", t("Off on purpose")], ["on", t("Must stay on")]], must ? "on" : "off")}</div>
        <div data-mode="off">
          <div class="next" data-next hidden><b>${t("What happens next")}</b>
            <div class="lanes" aria-hidden="true"><div class="lane to"></div><span class="ax">${["00:00", "06:00", "12:00", "18:00", "00:00"].map((time) => `<span>${esc(this._clock(time))}</span>`).join("")}</span></div>
            <small aria-live="polite"></small></div>
          <div class="past" data-main data-past hidden><button class="btn soft" type="button" data-do="test-past"><ha-icon aria-hidden="true" icon="mdi:history"></ha-icon> ${t("Test on the last 10 days")}</button><div role="status"></div></div>
          ${known || (group && !group.isNew) ? "" : `<details class="starts" data-main data-starts></details>`}
          ${group ? "" : this._sentenceFold(info.ai)}
          <div data-view="form"><div class="between"><div data-between></div><span class="end" data-sub><button class="btn danger" type="button" data-do="drop-condition">${t("Remove")}</button><button class="btn soft" type="button" data-do="done-condition">${t("Done")}</button></span></div>
            <fieldset data-form></fieldset><div class="keep" data-keep hidden></div></div>
          <datalist id="all-entities"></datalist>
          <div class="conds" data-view="list"></div>
          <div class="adds" data-main data-adds><button class="btn soft" type="button" data-do="add-condition">${plus} ${t("Add a condition")}</button><button class="btn soft" type="button" data-do="add-group">${plus} ${t("Add a group")}</button>
            <small data-limit>${t("A rule can have {conditions} conditions and {groups} groups at most.", { conditions: MAX_CONDITIONS, groups: MAX_GROUPS })}</small></div>
          <div class="conds unless" data-main data-unless></div>
        </div>
        ${group ? "" : this._knownHints(info, known, also, others)}
        ${!group && twins.length ? `<label class="set" data-main data-mode="off"><div><b>${t("Cover it in {integration} too", { integration: esc([...new Set(twins.map((twin) => twin.integration))].join(", ")) })}</b><small>${t("Home Assistant has this device more than once. The other one then goes off duty with this one.")}</small></div>
          <input type="checkbox" name="twins" role="switch" value="${esc(twins.map((twin) => twin.id).join(" "))}" ${known || twins.some((twin) => twin.ignored) ? "" : "checked"}></label>` : ""}
        ${info.others.length || rule.whole_integration ? `<label class="set" data-main data-mode="off"><div><b>${t("Include all devices of this integration")}</b>${others ? `<small>${esc(t("Devices without a rule of their own follow this one: {names}", { names: others }))}</small>` : ""}</div>
          <input type="checkbox" name="whole" role="switch" ${rule.whole_integration ? "checked" : ""}></label>` : ""}
        <div class="set" data-main data-mode="off" data-trial><div><label for="try-first"><b>${t("Try it first")}</b></label><small>${t("Only write in the log what the rule would do. Nothing is unloaded.")}</small>${trialSeen ? `<small><b>${esc(trialSeen)}</b> ${trialNote}</small>` : ""}</div>
          <span class="unit"><input type="checkbox" id="try-first" role="switch" name="trial" ${rule.trial_until ? "checked" : ""}> ${t("for {field} days", { field: `<input class="field" name="trial_days" type="number" inputmode="numeric" min="1" max="${MAX_TRIAL_DAYS}" step="1" value="${trialDays}" aria-label="${t("The days of the trial")}">` })}</span></div>
        <div data-mode="on">${this._stayOnFields(id, rule, info)}</div>
        <details class="options" data-main ${rule.boot_delay === undefined && rule.tries === undefined && !rule.wait && !rule.waits && !rule.mark_only && !rule.automations?.length && !rule.wake_switch && !rule.wake_lan && !rule.run_before && !rule.run_after && !rule.stop_app && !rule.checklist && !rule.start_early && !rule.start_after && !rule.boot_answer && !rule.boot_auto && !rule.charge_reminder && !rule.exercise_reminder && !rule.keep_login && !rule.update_check && !rule.note && !rule.stored_at && !rule.signal_entity && !(known?.boot?.suggest && !group) ? "" : "open"}><summary>${t("More options")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
          ${group ? "" : this._signalField(rule, info)}
          <div class="set" data-mode="off" data-waits><div><label for="wait"><b>${t("Wait before unloading")}</b></label><small>${t("The rule has to hold this long first. A plug that drops out for a moment changes nothing.")}</small></div>
            <span class="unit"><input class="field" id="wait" name="wait" type="number" inputmode="numeric" min="0" max="120" step="1" value="${plainWait(rule) || ""}" placeholder="0"> ${t("min")}</span><div class="hours"></div></div>
          ${info.never_unloaded && !rule.mark_only ? "" : `<label class="set" data-mode="off"><div><b>${t("Only mark it")}</b><small>${t("Keep the integration loaded. Off Duty only says that it is off on purpose, for Shepherd and your automations.")}</small></div>
            <input type="checkbox" name="mark_only" role="switch" ${rule.mark_only ? "checked" : ""}></label>`}
          ${this._autoChoices.length || this._autos.size ? `<div class="autos" data-mode="off" role="group" aria-labelledby="autos-title"><b id="autos-title">${t("While it is off duty, also switch off")}</b>
            <input class="field search" type="search" hidden placeholder="${t("Search automations…")}" aria-label="${t("Search automations")}" autocomplete="off" autocorrect="off" spellcheck="false">
            <div class="holiday autolist"></div><small>${t("Only the ones Off Duty switched off are switched on again.")}</small></div>` : ""}
          ${group ? "" : `<div class="wakes" data-mode="off"><label for="wake-switch"><b>${t("Waking turns this on first")}</b></label>
            <select class="field" id="wake-switch" name="wake_switch">${this._entityOptions(id, rule.wake_switch || "", () => false, false, t("No switch"))}</select>
            <small data-wake-says>${t("Only when somebody wakes the device and this is off. The device then gets its boot delay to start. Off Duty never switches it off again. Everybody who can wake the device can turn it on this way.")}</small>
            <small data-event-says hidden>${t("When somebody wakes the device, or by itself for an event, and this is off. The device then gets its boot delay to start. Off Duty never switches it off again. Everybody who can wake the device can turn it on this way.")}</small></div>${this._scriptFields(id, rule)}${this._appField(rule)}${this._checklistFields(id, rule)}`}
          ${group || info.wake_lan || rule.wake_lan ? `<label class="set" data-mode="off"><div><b>${t("Wake it over the network")}</b><small>${t("Sends a Wake-on-LAN signal when somebody wakes it. Also when it comes back and nothing says that it is on, for example after a time or a holiday. The device then gets its boot delay to start. Nobody can tell whether the signal arrived.")}</small>
            ${group ? `<small>${t("Devices whose network card Home Assistant does not know get no signal.")}</small>` : info.wake_lan ? "" : `<small>${t("Home Assistant does not know its network card now, so nothing is sent.")}</small>`}</div>
            <input type="checkbox" name="wake_lan" role="switch" ${rule.wake_lan ? "checked" : ""}></label>` : ""}
          <div class="set" data-mode="off" data-unloads><div><label for="own"><b>${t("Boot delay")}</b></label><small>${t("Leave empty for the default, {seconds} s", { seconds: this._data.boot_delay })}</small></div>
            <span class="unit"><input class="field" id="own" name="boot_delay" type="number" inputmode="numeric" min="0" max="900" step="1" value="${rule.boot_delay ?? ""}" placeholder="${this._data.boot_delay}"> ${t("s")}</span></div>
          ${group ? "" : `<div data-unloads>${this._learned(known)}</div>`}
          ${group || (info.never_unloaded && !rule.boot_auto) ? "" : `<label class="set" data-mode="off" data-unloads><div><b>${t("Make it longer by itself")}</b><small>${t("When 3 of the last starts took longer than the boot delay, it gets longer: once a day at most, never over {seconds} s, and never shorter. Not together with “Ready when it answers”.", { seconds: 900 })}</small>
            ${rule.boot_auto && known?.boot_auto ? `<small data-auto-now>${this._autoSaid(known.boot_auto)}</small>` : ""}</div>
            <input type="checkbox" name="boot_auto" role="switch" ${rule.boot_auto ? "checked" : ""}></label>`}
          ${group || !(this._host && !info.never_unloaded || rule.boot_answer) ? "" : `<label class="set" data-mode="off" data-unloads><div><b>${t("Ready when it answers")}</b><small>${t("Ends the boot delay as soon as the device answers on the network. One that does not answer, or answered all the time, waits the whole delay.")}</small>
            <small>${this._host ? `<bdi>${esc(this._host)}</bdi>` : t("Home Assistant does not know its address now, so it waits the whole boot delay.")}</small></div>
            <input type="checkbox" name="boot_answer" role="switch" ${rule.boot_answer ? "checked" : ""}></label>`}
          ${group || (info.never_unloaded && !rule.start_early) ? "" : `<div class="set" data-mode="off" data-unloads><div><label for="early"><b>${t("Start early")}</b></label><small data-early></small></div>
            <span class="unit"><input class="field" id="early" name="start_early" type="number" inputmode="numeric" min="0" max="${MAX_START_EARLY}" step="1" value="${esc(rule.start_early ?? "")}" placeholder="0"> ${t("min")}</span></div>`}
          ${group ? "" : this._afterFields(rule, info)}
          <div class="set" data-mode="off" data-unloads><div><label for="tries"><b>${t("If it does not start")}</b></label><small data-tries></small></div>
            <span class="unit">${t("try {field} times", { field: `<input class="field" id="tries" name="tries" type="number" inputmode="numeric" min="1" max="${MAX_TRIES}" step="1" value="${esc(rule.tries ?? "")}" placeholder="${DEFAULT_TRIES}">` })}</span></div>
          ${this._remindFields(rule, known)}
          ${group ? "" : this._visitFields(rule, info)}
          ${known && !group ? `<div class="set" data-mode="off"><div><b>${t("Off duty once")}</b><small>${esc(this._planSaid(this._plansOf(known, true)) || t("From one moment to another, whatever its rule says"))}</small></div>
            <button class="btn soft" type="button" data-do="plan" data-id="${esc(id)}">${t("Plan…")}</button></div>` : ""}
          <div class="wakes"><label for="note"><b>${t("Note")}</b></label>
            <textarea class="field note" id="note" name="note" rows="2" maxlength="${MAX_NOTE}" dir="auto" aria-describedby="note-says">${esc(rule.note || "")}</textarea>
            <small id="note-says">${t("Why the rule is there, for example. Shown on its row in the overview, and only to administrators.")}</small></div>
          ${group ? "" : `<div class="wakes" data-mode="off"><label for="stored-at"><b>${t("Where it is kept")}</b></label>
            <input class="field" id="stored-at" name="stored_at" maxlength="${MAX_STORED_AT}" dir="auto" autocomplete="off" aria-describedby="stored-says" value="${esc(rule.stored_at || "")}">
            <small id="stored-says">${t("For a device that is packed away, for example: loft, blue box. Shown on its row while it is off duty, and only to administrators.")}</small></div>`}
          ${(group ? !group.isNew : known && !own) ? `<div class="set"><div><b>${t("Copy as YAML")}</b><small>${t("The rule as an automation, to read and to take further.")}</small></div>
            <button class="btn soft" type="button" data-do="yaml" data-id="${esc(group ? group.key : id)}">${t("Show")}</button></div>` : ""}
          <p data-unloads>${esc(about)}</p></details>
        ${group ? "" : this._outagesFold(known)}
        ${group ? this._versionsFold(group.key, group.earlier) : own ? "" : this._versionsFold(id, known?.earlier)}
        ${group ? "" : `<details class="options" data-main data-mode="off" data-others><summary><span>${t("Use this rule for other devices too")} <span class="count"></span></span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
          <p>${t("They get the same condition, with the same plug or entity. The boot delay and “Include all devices of this integration” are not copied.")}</p>
          <input class="field search" type="search" placeholder="${t("Search by name, room or model…")}" aria-label="${t("Search devices")}" autocomplete="off" autocorrect="off" spellcheck="false">
          <div class="holiday others"></div></details>`}
      </div>
      <div class="acts">${group ? (group.isNew ? "" : `<button class="btn danger" type="button" data-do="group-ask-remove" data-id="${esc(group.key)}">${t("Delete rule")}</button>`) : known && !known.from ? `<button class="btn danger" type="button" data-do="ask-remove" data-id="${esc(id)}" data-name="${esc(this._name(id, name))}">${t("Stop watching")}</button>` : suggestion && !noise ? `<button class="btn" type="button" data-do="ignore" data-id="${esc(id)}">${t("Ignore")}</button>` : ""}
        <span class="gap"></span><button class="btn fill" type="button" data-do="${group ? "group-save" : "save"}" data-id="${esc(group ? group.key : id)}">${t("Save")}</button></div>`, "full");
    if (group) this._also = new Set();
    else this._bindOthers(id, also);
    this._bindAutos();
    this._wakeFilled = null;
    this._dialog.querySelector("[name=wake_switch]")?.closest("details").addEventListener("toggle", () => (this._fillWake(), this._fillScripts()));
    this._dialog.querySelector("[data-outages]")?.addEventListener("toggle", (ev) => ev.target.open && !ev.target.querySelector("[data-diary]").innerHTML && this._loadDiary());
    this._dialog.querySelector("[data-earlier]")?.addEventListener("toggle", (ev) => ev.target.open && !ev.target.querySelector("[data-versions]").innerHTML && this._loadVersions());
    this._showMembers();
    const form = this._dialog.querySelector("form");
    form.addEventListener("input", () => this._refresh());
    form.querySelector("[name=group_target]")?.addEventListener("change", () => this._showMembers());
    form.addEventListener("change", (ev) => {
      const between = /^(join|gjoin(\d+))$/.exec(ev.target.name || "");
      if (between) {
        if (between[2]) this._items[between[2]].join = ev.target.value;
        else this._join = ev.target.value;
        // The other places in the list that say it.
        if (!this._at) this._show(`[name=${between[1]}]:checked`);
      }
      // A boot delay that ends when the device answers says nothing to learn from: one of the two.
      const other = { boot_answer: "boot_auto", boot_auto: "boot_answer" }[ev.target.name];
      if (other && ev.target.checked && form.querySelector(`[name=${other}]`)) form.querySelector(`[name=${other}]`).checked = false;
      this._refresh();
      if (ev.target.name === "rule") this._showChosen();
    });
    this._beforeSentence = null;
    // The list is about the sentence it was asked for.
    form.querySelector("[name=sentence]")?.addEventListener("input", (ev) => (ev.target.closest("details").querySelector("ul").hidden = true));
    this._drawHours();
    const starts = this._dialog.querySelector("[data-starts]");
    if (starts) starts.innerHTML = this._startsHtml();
    this._show();
    this._dialog.querySelector(".body").scrollTop = 0;
    // What a better rule is based on, or what is in the log, is at the top: that comes first.
    if (!must && !better && !noise) this._showChosen();
    // What is filled in is not what is saved.
    this._whyBase = better ? "" : this._ruleKey();
    if (better) this._edited = true;
    this._whyDraw();
  }

  _readNumber(name, label) {
    const el = this._dialog.querySelector(`[name=${name}]`);
    if (el.value === "" || !el.checkValidity()) throw mistake(t("{name} must be between {min} and {max}.", { name: label, min: el.min, max: el.max }), el);
    return Number(el.value);
  }

  _readCondition(kind, prefix) {
    const field = (name) => this._dialog.querySelector(`[name=${prefix}${name}]`);
    const value = (name) => field(name).value.trim();
    const number = (name, label) => this._readNumber(`${prefix}${name}`, label);
    if (kind === "saved") {
      const one = this._savedOnes().find((other) => other.id === value("saved_id"));
      if (!one) throw mistake(t("Choose a saved condition."), field("saved_id"));
      const condition = { rule: "saved", saved: one.id, condition: one.condition };
      return opened(field("saved_not").checked && this._canTurn(one) ? { rule: "not", condition } : condition);
    }
    const rule = { rule: kind };
    if (kind === "plug_off" || kind === "plug_power") {
      rule.entity = value(`${kind}_entity`);
      if (!rule.entity) throw mistake(kind === "plug_off" ? (this._group ? t("Choose the plug that powers these devices.") : t("Choose the plug that powers this device.")) : t("Choose the sensor that measures its power."), field(`${kind}_entity`));
    }
    if (kind === "entity") {
      rule.entity = value("entity_entity");
      const states = eachOnce([...this._chosenStates(), value("state")].filter(Boolean));
      if (!this._hass.states[rule.entity]) throw mistake(t("Choose an entity from the list."), field("entity_entity"));
      if (value("entity_attribute")) rule.attribute = value("entity_attribute");
      if (!states.length) throw mistake(this._atException() ? t("Enter the state.") : t("Enter the state that means off duty."), field("state"));
      // One state is kept as ever.
      if (states.length > 1) rule.states = states;
      else [rule.state] = states;
    }
    if (kind === "number") {
      const from = this._atPrice() ? "price" : "number";
      rule.entity = value(`${from}_entity`);
      if (!rule.entity) throw mistake(from === "price" ? t("Choose the sensor with the price.") : t("Choose the sensor or number."), field(`${from}_entity`));
      if (from === "number" && value("number_attribute")) rule.attribute = value("number_attribute");
      const limit = toNumber(value(`${from}_limit`));
      if (limit === null) throw mistake(t("Enter the limit."), field(`${from}_limit`));
      rule[from === "price" ? "above" : value("number_side")] = limit;
      rule.minutes = number(`${from}_minutes`, t("Minutes"));
    }
    if (kind === "idle") {
      rule.entity = value("idle_entity");
      if (!rule.entity) throw mistake(t("Choose an entity from the list."), field("idle_entity"));
      rule.hours = number("idle_hours", t("Hours"));
      const states = eachOnce([...this._chosenStates(), value("idle_state")].filter(Boolean));
      if (states.length) rule.states = states;
    }
    if (kind === "room") {
      rule.room = value("room");
      if (!rule.room) throw mistake(t("Choose a room."), field("room"));
      rule.minutes = number("room_minutes", t("Minutes"));
    }
    if (kind === "follows") {
      rule.device = value("follows_device");
      if (!rule.device) throw mistake(t("Choose the device to follow."), field("follows_device"));
    }
    if (kind === "gone") {
      rule.device = value("gone_device");
      if (!rule.device) throw mistake(t("Choose the access point."), field("gone_device"));
      rule.minutes = number("gone_minutes", t("Minutes"));
    }
    if (kind === "away") {
      if (value("away_person")) rule.person = value("away_person");
      rule.minutes = number("away_minutes", t("Minutes"));
    }
    if (kind === "no_answer") {
      rule.host = value("host").toLowerCase();
      const refused = hostProblem(rule.host);
      if (refused) throw mistake(t(refused), field("host"));
      rule.minutes = number("host_minutes", t("Minutes"));
    }
    if (kind === "template") {
      rule.template = value("template");
      if (!rule.template) throw mistake(t("Enter a template."), field("template"));
    }
    if (kind === "calendar") {
      rule.entity = value("calendar_entity");
      if (!rule.entity) throw mistake(t("Choose the calendar."), field("calendar_entity"));
      if (field("calendar_only").checked) {
        rule.word = value("calendar_word");
        if (!rule.word) throw mistake(t("Enter the word, or take the tick away."), field("calendar_word"));
      }
      const event = this._dialog.querySelector("[data-event]");
      if (event && !event.hidden) {
        if (field("event_switch")?.checked && !value("event_plug")) throw mistake(t("Choose the plug to turn on."), field("event_plug"));
        const early = field("event_early");
        if (early && !early.closest(".set").hidden && (early.value !== "" || !early.checkValidity())) this._readNumber("event_early", t("The minutes to start early"));
      }
    }
    if (kind === "plug_power") {
      rule.watts = number("watts", t("Watts"));
      rule.minutes = number("minutes", t("Minutes"));
    }
    if (kind === "times") {
      rule.start = value("start_time");
      rule.end = value("end_time");
      if (!rule.start || !rule.end) throw mistake(t("Enter both times."), field(rule.start ? "end_time" : "start_time"));
      const days = [...this._dialog.querySelectorAll(`[name=${prefix}days]:checked`)].map((el) => el.value);
      if (!days.length) throw mistake(t("Choose at least one day."), field("days"));
      if (days.length < 7) rule.days = days;
      if (this._dialog.querySelector(`[name=${prefix}on_duty]:checked`).value) rule.on_duty = true;
      const repeat = value("repeat");
      if (repeat === "cycle") {
        rule.cycle = { on: number("cycle_on", t("Days on")), off: number("cycle_off", t("Days off")), from: value("cycle_from") };
        if (dayOf(rule.cycle.from) === null) throw mistake(t("Choose the first day on."), field("cycle_from"));
      } else if (repeat) rule.weeks = repeat;
      const way = field("public")?.value;
      if (way) rule.public_holidays = way;
    }
    if (kind === "sun_down") {
      if (field("sun_height").checked) rule.below = number("sun_below", t("The height of the sun"));
      else {
        for (const end of ["start", "end"]) {
          const minutes = number(`sun_${end}`, t("Minutes"));
          if (minutes) rule[`${end}_offset`] = value(`sun_${end}_side`) === "before" ? -minutes : minutes;
        }
      }
    }
    if (kind === "dates") {
      for (const end of ["start", "end"]) {
        const day = number(`${end}_day`, t("The day"));
        const month = Number(value(`${end}_month`));
        if (new Date(Date.UTC(2024, month - 1, day)).getUTCMonth() !== month - 1) throw mistake(t("That month does not have so many days."), field(`${end}_day`));
        rule[end] = `${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
      }
    }
    if (kind === "entity" ? value("entity_not") : TURNABLE.includes(kind) && !this._atPrice() && field(`${kind}_not`).checked) rule.negate = true;
    return rule;
  }

  /** The hours with another wait, each with its fields, and the button for one more. */
  _drawHours() {
    const row = ({ from, to, minutes }, i) => `<div class="unit" role="group" aria-label="${t("Other hours")} ${formatNumber(i + 1)}">
        <span class="unit">${t("from")} <input class="field" type="time" name="wait_from_${i}" required value="${esc(from)}" aria-label="${t("From")}"></span>
        <span class="unit">${t("to")} <input class="field" type="time" name="wait_to_${i}" required value="${esc(to)}" aria-label="${t("To")}"></span>
        <span class="unit"><input class="field" name="wait_minutes_${i}" type="number" inputmode="numeric" min="0" max="120" step="1" required value="${esc(minutes)}" aria-label="${t("Minutes")}"> ${t("min")}
          <button class="menu" type="button" data-do="drop-hours" data-at="${i}" aria-label="${t("Remove")}" title="${t("Remove")}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button></span></div>`;
    this._dialog.querySelector(".hours").innerHTML = `${this._otherWaits.map(row).join("")}${this._otherWaits.length ? `<small>${t("The hour at which the rule begins to hold decides. A wait that has begun keeps its minutes.")}</small>` : ""}
      ${this._otherWaits.length < MAX_WAITS ? `<button class="btn" type="button" data-do="add-hours"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon> ${t("Another wait at other hours")}</button>` : ""}`;
  }

  /** What the fields of these hours hold now, right or wrong. */
  _hoursNow() {
    const value = (name, i) => this._dialog.querySelector(`[name=wait_${name}_${i}]`).value;
    return this._otherWaits.map((_, i) => ({ from: value("from", i), to: value("to", i), minutes: value("minutes", i) }));
  }

  /** One more, or one less (`at`). */
  _changeHours(at) {
    this._otherWaits = this._hoursNow();
    const last = this._otherWaits.at(-1);
    // The first one is the night at once. The next one begins where the last one ends.
    if (at === undefined) this._otherWaits.push(last ? { from: last.to, to: "", minutes: "" } : { from: "23:00", to: "07:00", minutes: 0 });
    else this._otherWaits.splice(at, 1);
    this._edited = true;
    this._drawHours();
    const focus = at === undefined ? `[name=wait_from_${this._otherWaits.length - 1}]` : this._otherWaits.length ? `[data-do=drop-hours][data-at="${Math.min(at, this._otherWaits.length - 1)}"]` : "[data-do=add-hours]";
    this._dialog.querySelector(focus).focus();
    this._refresh();
  }

  /** As parse_waits in rules.py: two may touch, and may not overlap. */
  _readHours() {
    const field = (name, i) => this._dialog.querySelector(`[name=wait_${name}_${i}]`);
    const found = this._hoursNow().map(({ from, to }, i) => {
      if (!from || !to) throw mistake(t("Enter both times."), field(from ? "to" : "from", i));
      if (from === to) throw mistake(t("Choose two different times."), field("to", i));
      return { from, to, minutes: this._readNumber(`wait_minutes_${i}`, t("The wait")) };
    });
    found.forEach((one, i) => {
      if (found.slice(0, i).some((other) => inHours(one.from, other) || inHours(other.from, one))) throw mistake(t("These hours overlap."), field("from", i));
    });
    return found;
  }

  _canWait(rule) {
    return !["must_stay_on", "switch", "manual"].includes(rule.rule);
  }

  /** The rule with its exceptions. What somebody does on purpose has none: those are not shown then either. */
  _withUnless(rule) {
    return ["switch", "manual"].includes(rule.rule) ? rule : withExceptions(rule, this._unlessNow());
  }

  _readRule() {
    const field = (name) => this._dialog.querySelector(`[name=${name}]`);
    const kind = this._kind();
    // One or two conditions without a group go as ever: the first one is the rule, the other its "second".
    const rule = kind === "must_stay_on" ? { rule: kind } : this._withUnless(toRule(this._join, this._itemsNow()));
    if (kind === "must_stay_on" && field("stay_entity").value) {
      rule.entity = field("stay_entity").value;
      if (field("turn_on").value) {
        rule.turn_on = field("turn_on").value;
        // Not for a switch whose integration is never reloaded: there is nothing to choose.
        if (!field("on_fail").hidden) rule.on_fail = field("on_fail").value;
      }
    }
    if (kind === "must_stay_on" && field("spare").value) rule.spare = field("spare").value;
    if (kind === "must_stay_on" && field("battery")?.checked) rule.battery_below = this._readNumber("battery_below", t("The battery limit"));
    if (kind === "must_stay_on" && field("quiet")?.checked) rule.quiet_hours = this._readNumber("quiet_hours", t("The number of hours"));
    if (kind === "must_stay_on" && field("value").checked) Object.assign(rule, this._readValue());
    if (kind === "must_stay_on" && field("stuck").checked) Object.assign(rule, this._readStuck());
    if (kind === "must_stay_on" && field("signal")?.checked) rule.signal_entity = field("signal_entity").value;
    if (kind === "must_stay_on" && field("can_wait")?.checked) rule.can_wait = true;
    const marked = kind !== "must_stay_on" && !!field("mark_only")?.checked;
    if (marked) rule.mark_only = true;
    if (kind !== "must_stay_on" && this._autos.size) {
      if (this._autos.size > MAX_AUTOMATIONS) throw mistake(t("Choose {n} automations at most.", { n: MAX_AUTOMATIONS }), this._dialog.querySelector("[name=automation]"));
      rule.automations = [...this._autos];
    }
    if (kind !== "must_stay_on" && field("wake_switch")?.value) rule.wake_switch = field("wake_switch").value;
    if (rule.wake_switch && this._eventSwitch && this._hasEvent(exceptionsOf(rule))) rule.event_switch = true;
    for (const key of ["run_before", "run_after"]) if (kind !== "must_stay_on" && field(key)?.value) rule[key] = field(key).value;
    if (kind !== "must_stay_on" && field("stop_app")?.value) rule.stop_app = field("stop_app").value;
    if (kind !== "must_stay_on" && field("checklist")?.value) {
      const lists = CHECKLISTS.map((key) => [key, this._readChecklist(key)]).filter(([, lines]) => lines.length);
      if (lists.length) Object.assign(rule, { checklist: field("checklist").value }, Object.fromEntries(lists));
    }
    // Only marked: the boot delay and the tries are not shown. What they hold is kept for when the tick goes, unless it is wrong.
    const typed = (name) => (marked ? field(name).value !== "" && field(name).checkValidity() : field(name).value !== "" || !field(name).checkValidity());
    if (kind !== "must_stay_on" && typed("boot_delay")) rule.boot_delay = this._readNumber("boot_delay", t("The boot delay"));
    if (kind !== "must_stay_on" && field("wake_lan")?.checked) rule.wake_lan = true;
    if (kind !== "must_stay_on" && field("boot_answer")?.checked) rule.boot_answer = true;
    if (kind !== "must_stay_on" && field("boot_auto")?.checked) rule.boot_auto = true;
    if (kind !== "must_stay_on" && typed("tries")) rule.tries = this._readNumber("tries", t("The number of tries"));
    if (kind !== "must_stay_on" && field("start_early") && everything(rule).some(knownAhead) && typed("start_early")) {
      const early = this._readNumber("start_early", t("The minutes to start early"));
      if (early) rule.start_early = early;
    }
    const first = new Set([...this._dialog.querySelectorAll("[name=start_after]")].map((el) => el.value).filter(Boolean));
    if (kind !== "must_stay_on" && first.size) rule.start_after = [...first];
    for (const key of ["charge_reminder", "exercise_reminder"]) if (kind !== "must_stay_on" && (field(key).value !== "" || !field(key).checkValidity())) rule[key] = this._readNumber(key, t("The days until a reminder"));
    if (kind !== "must_stay_on" && field("keep_login")) {
      const shown = this._visitsShown([...leaves(rule), ...exceptionsOf(rule)]);
      if (shown.login && typed("keep_login")) rule.keep_login = this._readNumber("keep_login", t("The days for its login"));
      if (shown.updates && field("update_check").checked) rule.update_check = true;
    }
    if (rule.exercise_reminder && field("exercise_text").value.trim()) rule.exercise_text = field("exercise_text").value.trim();
    if (kind !== "must_stay_on" && field("whole")?.checked) rule.whole_integration = true;
    // What somebody does on purpose counts at once: a rule with a switch or by hand has no wait.
    if (this._canWait(rule) && (field("wait").value !== "" || !field("wait").checkValidity())) {
      const wait = this._readNumber("wait", t("The wait"));
      if (wait) rule.wait = wait;
    }
    if (this._canWait(rule) && this._otherWaits.length) rule.waits = this._readHours();
    if (this._canWait(rule) && field("trial").checked) {
      const days = field("trial_days");
      if (this._trialUntil && days.value === days.defaultValue) rule.trial_until = this._trialUntil;
      else rule.trial_days = this._readNumber("trial_days", t("The days of the trial"));
    }
    if (field("note").value.trim()) rule.note = field("note").value.trim();
    if (kind !== "must_stay_on" && field("stored_at")?.value.trim()) rule.stored_at = field("stored_at").value.trim();
    const message = { rule };
    if (kind !== "must_stay_on" && this._also.size) message.also = [...this._also];
    if (kind !== "must_stay_on" && field("twins")?.checked) message.twins = field("twins").value.split(" ");
    if (rule.rule === "manual" && field("until").value) message.set = this._readUntil();
    return message;
  }

  /* ---------------------------------------------------------------- clicks */

  async _click(ev) {
    const el = ev.target.closest?.("[data-do]");
    if (!el || el.disabled) return;
    if (this._onlyLooks() && !LOOKS.has(el.dataset.do)) return;
    const id = el.dataset.id;
    const device = this._data?.devices.find((d) => d.id === id);
    const service = (name, data = {}) => this._hass.callService("off_duty", name, { device_id: [id], ...data });
    const send = (type, data) => this._hass.callWS({ type: `off_duty/${type}`, ...data });
    // For the devices of the open dialog. All of them or none: the error names the device that cannot have it.
    const several = async (type, data = {}) => {
      try {
        return await send(type, { device_id: this._several, ...data });
      } catch (err) {
        const names = err?.translation_placeholders;
        if (!names?.name) throw err;
        throw new Error(t(err.message, names));
      }
    };

    switch (el.dataset.do) {
      case "menu":
        this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
        return;
      case "tab":
        if (this._unsaved && el.dataset.tab !== this._tab) this._confirmLeave(el.dataset.tab);
        else this._showTab(el.dataset.tab);
        return;
      case "correct":
        await this._correct(el);
        return;
      case "leave":
        this._dialog.close();
        this._leave(el.dataset.tab);
        return;
      case "retry":
        this._error = "";
        if (this._unsub) {
          // Only the log failed: the updates still come.
          this._render();
          if (this._tab === "log") this._loadLog();
          if (this._tab === "timeline") this._loadBars();
          return;
        }
        clearInterval(this._timer);
        this._start();
        return;
      case "timeline-retry":
        if (this._pageShown() || !this._far()) {
          this._tlError = "";
          this._loadTimeline();
        } else {
          this._longError = "";
          this._loadLong();
        }
        this._render();
        this._pageDraw();
        return;
      case "reach":
        this._reach = id;
        this._longError = "";
        this._render();
        this._loadBars();
        return;
      case "find-state":
        this._findBy("state", id || "");
        return;
      case "find-clear":
        this._clearFind();
        return;
      case "filter":
        this._problems = id === "true";
        this._render();
        return;
      case "log-csv":
        this._downloadLog();
        return;
      case "turn-on":
        await this._run(el, () => this._hass.callService("homeassistant", "turn_on", { entity_id: device.rule.entity }));
        return;
      case "work":
        this._askWork(device);
        return;
      case "why":
        if (!this._whyShown.delete(id)) this._whyShown.add(id);
        this._render();
        return;
      case "seen": {
        // Only the alerts this row shows: one that starts meanwhile is told.
        const shared = !!el.closest(".behind, [data-shared]");
        const alerts = this._openAlerts(device, shared).filter((kind) => !device.seen?.[kind]);
        if (alerts.length) await this._run(el, () => send("seen", { device_id: id, alerts }));
        return;
      }
      case "charged":
        await this._run(el, () => send("charged", { device_id: id }));
        return;
      case "exercised":
        await this._run(el, () => send("charged", { device_id: id, reminder: "exercise" }));
        return;
      case "season-done":
        await this._run(el, () => send("season_done", { device_id: id }));
        return;
      case "cause-seen":
        await this._run(el, () => send("seen", { cause: id }));
        return;
      case "cause-show":
        if (!this._shown.delete(id)) this._shown.add(id);
        this._render();
        return;
      case "work-now":
        await this._run(el, () => send("maintenance/start", { device_id: id, ...this._readWork() }));
        return;
      case "work-done":
        await this._run(el, () => send("maintenance/end", { device_id: id }));
        return;
      case "close":
        this._dialog.close();
        return;
      case "add":
        if (this._data) this._pickDevice();
        return;
      case "device":
        this._openPage(id);
        return;
      case "log-all":
        this._page.all = true;
        this._pageDraw();
        // The button is gone.
        this._dialog.querySelector("[data-part=log] h3").focus();
        return;
      case "log-retry":
        this._page.logError = "";
        this._pageDraw();
        this._loadLog();
        return;
      case "edit":
        await this._edit(id);
        return;
      case "better":
        await this._editBetter(id);
        return;
      case "season":
        await this._editSeason(id);
        return;
      case "check":
        await this._editCheck(id);
        return;
      case "check-ignore":
        await this._run(el, async () => {
          await send("suggestions/ignore", { device_id: id, about: "power" });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "season-ignore":
        await this._run(el, async () => {
          await send("suggestions/ignore", { device_id: id, about: "season" });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "better-ignore":
        await this._run(el, async () => {
          await send("suggestions/ignore", { device_id: id, about: "rule" });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "more-info":
        // Home Assistant's own dialog, as every card opens it. Whatever is installed is installed there.
        this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: id } }));
        return;
      case "noisy-ignore":
        await this._run(el, async () => {
          await send("suggestions/ignore", { device_id: id, about: "log" });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "own-rule":
        await this._edit(id, true);
        return;
      case "group-new":
        await this._editGroup("");
        return;
      case "group-edit":
        await this._editGroup(id);
        return;
      case "group-ask-remove":
        this._confirmGroupRemove(id);
        return;
      case "group-remove": {
        const group = this._data.groups.find((g) => `${g.kind}:${g.id}` === id);
        const text = !group || group.name === null ? t("The rule is deleted") : group.kind === "label" ? t("The rule of the label {name} is deleted", group) : t("The rule of the room {name} is deleted", group);
        await this._run(el, async () => this._offerUndo((await send("group/remove", { [id.split(":")[0]]: id.slice(id.indexOf(":") + 1) }))?.undo, text));
        return;
      }
      case "undo":
        await this._undo(id);
        return;
      case "export":
        await this._run(el, () => this._export());
        // The button was off for a moment, and lost the focus with that.
        el.focus();
        return;
      case "import":
        this._upload.click();
        return;
      case "import-now":
        await this._run(el, async () => {
          const chosen = this._readImport();
          const rules = chosen.rules.length + chosen.groups.length;
          let done;
          try {
            done = await send("import/apply", { text: this._import.text, ...chosen });
          } catch (err) {
            // Nothing was imported: say which rule stopped it. A refused template comes with what it is about.
            throw this._refusal(err);
          }
          this._import = null;
          this._offerUndo(done.undo, rules ? tn(rules, "{n} rule imported", "{n} rules imported") : chosen.modes ? tn(chosen.modes.length, "{n} mode imported", "{n} modes imported") : t("Settings imported"));
        });
        return;
      case "layout-mode":
        this._layoutMode(!this._arranging);
        return;
      case "layout-move":
        this._moveTile(id);
        return;
      case "layout-reset":
        this._layoutChange((layout) => (layout.columns = {}));
        this._render();
        return;
      case "pin-menu":
        if (this._menuWas !== id) this._pinMenu(id, el.matches(".dots") ? el.closest(".open") : el);
        this._menuWas = null;
        return;
      case "pin":
      case "unpin": {
        const on = el.dataset.do === "pin";
        if (this._dialog.contains(el)) {
          this._dialog.querySelector(".error")?.remove();
          if (on && this._pinsNow().length >= MAX_PINS) return this._fail(new Error(this._pinsFull()));
          this._pin(id, on);
          el.outerHTML = this._pinButton(id);
          this._dialog.querySelector(`[data-do$="pin"][data-id="${CSS.escape(id)}"]`).focus();
          return;
        }
        if (el.ariaDisabled === "true") return this._toast(this._pinsFull());
        const { from } = this._menu;
        const row = !from.within && [...this._main.querySelectorAll(".chosenrow")][0];
        this._pin(id, on, row);
        this._closeMenu();
        return;
      }
      case "pin-move":
        if (el.ariaDisabled === "true") return;
        this._movePin(id, Number(el.dataset.step));
        this._closeMenu();
        return;
      case "pick-mode":
        this._pickMode(!this._picking);
        return;
      case "pick":
        this._pick(el, ev.shiftKey);
        return;
      case "pick-all":
        this._pickEvery(el);
        return;
      case "tag":
      case "tag-new": {
        const of = el.dataset.do === "tag" ? this._data.devices.find((d) => d.tags?.some((one) => one.tag === id)) : device;
        if (!of) return;
        try {
          await this._askTag(of, of.tags.find((one) => one.tag === id));
        } catch (err) {
          this._toast(t(problem(err)));
        }
        return;
      }
      case "replace":
        if (device) this._askReplace(device);
        return;
      case "replace-now":
        await this._run(el, async () => {
          const by = this._dialog.querySelector("[name=replace_by]").value;
          const entities = Object.fromEntries([...this._dialog.querySelectorAll("#replace-with select")].map((one) => [one.dataset.old, one.value]));
          const name = this._name(by, this._device(by)?.name_by_user || this._device(by)?.name || "");
          try {
            await send("replace", { device_id: id, new: by, entities });
          } catch (err) {
            // What there is to choose may be another list by now.
            if (err?.code === "saved_changed") await this._replaceBy(id, by);
            throw placed(err);
          }
          this._toast(t("{name} took its place", { name }));
          // The page is of a device without a rule now.
          this._leavePage();
        });
        return;
      case "tag-save":
        await this._run(el, async () => {
          const tag = el.dataset.tag || this._dialog.querySelector("[name=tag_which]").value;
          try {
            await send("tag/link", { device_id: id, tag, does: this._dialog.querySelector("[name=tag_does]:checked").value });
          } catch (err) {
            // Somebody used it for another device meanwhile: the text says which.
            throw placed(err);
          }
        });
        return;
      case "tag-unlink":
        await this._run(el, () => send("tag/unlink", { tag: id }));
        return;
      case "label":
      case "several-label":
        try {
          await this._askLabels(id, id ? [id] : [...this._picked]);
        } catch (err) {
          if (this._dialog.open) this._fail(err);
          else this._toast(t(problem(err)));
        }
        return;
      case "several-boot":
      case "several-set":
      case "several-remove":
        if (this._picked.size) this._askSeveral(el.dataset.do.slice(8));
        return;
      case "several-boot-save":
        await this._run(el, async () => {
          const n = this._several.length;
          // An empty field: the default of the settings again.
          const typed = this._dialog.querySelector("[name=boot_delay]").value !== "";
          await several("rules/boot_delay", typed ? { boot_delay: this._readNumber("boot_delay", t("The boot delay")) } : {});
          this._toast(tn(n, "The boot delay of {n} device is saved", "The boot delay of {n} devices is saved"));
        });
        return;
      case "several-set-now":
        await this._run(el, () => (this._plans() ? several("plan", this._readPlan()) : this._dialog.querySelector("[name=until]:checked").value === "lent" ? send("lend", { device_id: this._several, ...this._readLent() }) : this._hass.callService("off_duty", "set", { device_id: this._several, ...this._readUntil() })));
        return;
      case "several-remove-now":
        await this._run(el, async () => {
          const n = this._several.length;
          // One bar for all of them: its undo puts every rule back.
          this._offerUndo((await several("rules/remove"))?.undo, tn(n, "{n} device is not watched any more", "{n} devices are not watched any more"));
        });
        return;
      case "group-save":
        await this._run(el, async () => {
          const select = this._dialog.querySelector("[name=group_target]");
          const key = select ? select.value : id;
          if (!key) throw mistake(t("Choose a label or a room."), select);
          const { rule } = this._readRule();
          try {
            await send("group/set", { [key.split(":")[0]]: key.slice(key.indexOf(":") + 1), rule });
          } catch (err) {
            // One of its devices refused the rule: say which. A refused template comes with what it is about.
            throw this._refusal(err);
          }
        });
        return;
      case "ask":
        await this._run(el, () => send("ask", { device_id: id }));
        return;
      case "ask-answer":
        if (device?.asked) this._askAnswer(device);
        return;
      case "ask-say":
        await this._run(el, () => send("ask/answer", { device_id: id, answer: el.dataset.answer }));
        return;
      case "wake":
        this._confirmWake(device);
        return;
      case "longer":
        this._confirmWake(device, true);
        return;
      case "set":
        this._askSet(device);
        return;
      case "holiday":
        this._askHoliday();
        return;
      case "mode":
        this._askMode(id);
        return;
      case "mode-new":
        this._askMode("");
        return;
      case "mode-save":
        await this._run(el, () => send("mode/save", { ...(id ? { mode: id } : {}), ...this._readMode() }));
        return;
      case "mode-remove": {
        const text = t("The mode {name} is deleted", { name: this._modes().find((one) => one.id === id)?.name || "" });
        await this._run(el, async () => this._offerUndo((await send("mode/remove", { mode: id }))?.undo, text));
        return;
      }
      case "mode-turn":
        await this._turnMode(id, el.checked);
        return;
      case "watchdog-ask":
        this._askWatchdog();
        return;
      case "watchdog-save":
        await this._saveWatchdog(el);
        return;
      case "watchdog-test":
        await this._testWatchdog(el);
        return;
      case "watchdog-off":
        await this._run(el, () => send("watchdog/set", { address: "" }));
        return;
      case "house-show":
        await this._showHouse(id);
        return;
      case "house-ask":
        this._askHouse(id);
        return;
      case "house-save":
        await this._saveHouse(el, id);
        return;
      case "house-try":
        await this._run(el, () => send("house/try", { house: id }));
        return;
      case "house-off":
        this._confirmHouseOff(id);
        return;
      case "house-remove":
        await this._run(el, () => send("house/remove", { house: id }));
        return;
      case "saved":
      case "saved-new":
        await this._askSaved(id || "");
        return;
      case "saved-save":
        await this._run(el, async () => {
          try {
            await send("saved/save", { ...(id ? { saved: id } : {}), ...this._readSaved() });
          } catch (err) {
            throw this._refusal(err);
          }
        });
        return;
      case "saved-remove": {
        const text = t("The saved condition {name} is deleted", { name: this._savedName(id) });
        await this._run(el, async () => {
          try {
            this._offerUndo((await send("saved/remove", { saved: id }))?.undo, text);
          } catch (err) {
            // A rule that got it meanwhile.
            const names = err?.translation_placeholders?.names;
            throw names ? new Error(t(err.message, { names })) : err;
          }
        });
        return;
      }
      case "keep-ask":
        this._drawKeep(true);
        return;
      case "keep-save":
        await this._keepCondition(el);
        return;
      case "leaving-device":
        this._openFromLeaving(id);
        return;
      case "leaving-all":
        this._leavingAll = true;
        this._drawLeaving();
        return;
      case "start-holiday":
        await this._run(el, () => this._saveHoliday(true));
        return;
      case "save-holiday":
        await this._run(el, () => this._saveHoliday(false));
        return;
      case "pause":
        this._askPause();
        return;
      case "pause-now":
        await this._run(el, async () => send("pause", this._readPause()));
        return;
      case "resume":
        await this._run(el, () => send("resume"));
        return;
      case "end-holiday":
        await this._run(el, () => this._hass.callService("off_duty", "end_holiday", {}));
        return;
      case "test-notify":
        await this._testNotify(el, id);
        return;
      case "all-energy":
        this._allEnergy = true;
        this._render();
        return;
      case "all-suggestions":
        this._allSuggestions = true;
        this._render();
        return;
      case "ignore":
        await this._run(el, async () => {
          await send("suggestions/ignore", { device_id: id });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "keep":
        await this._run(el, async () => {
          await send("suggestions/keep", { device_id: id });
          this._toast(t("Kept. Settings can suggest it again."));
        });
        return;
      case "twin":
        await this._run(el, async () => {
          try {
            await send("suggestions/accept", { device_id: [id] });
          } catch (err) {
            throw placed(err);
          }
          this._toast(t("It goes off duty with the other one now."));
        });
        return;
      case "watch":
      case "watch-all":
        await this._run(el, async () => {
          const { watched } = await send("suggestions/watch", { device_id: id ? [id] : this._toWatch });
          this._toast(tn(watched, "Watching it. You get an alert when it goes missing.", "Watching {n} devices. You get an alert when one goes missing."));
        });
        return;
      case "send-summary":
        await this._sendSummary(el);
        return;
      case "guide":
        this._openGuide();
        return;
      case "guide-next":
        this._guideStep(this._guide.step + 1);
        return;
      case "guide-use":
        await this._guideUse(el);
        return;
      case "what-if":
        await this._whatIf();
        return;
      case "what-if-second":
        await this._whatIf(null);
        return;
      case "check-rules":
        await this._checkRules();
        return;
      case "map":
        await this._askMap();
        return;
      case "map-all": {
        this._mapAll.add(id);
        this._drawMap();
        this._main.querySelectorAll(`[data-needs="${id}"] summary`)[NEEDS_SHOWN]?.focus();
        return;
      }
      case "all-findings": {
        this._allFindings = true;
        this._drawCheck();
        this._main.querySelectorAll("#findings .outage button")[FINDINGS_SHOWN]?.focus();
        return;
      }
      case "look":
        await this._look("scan");
        return;
      case "cause":
        this._askWhole(id);
        return;
      case "cause-ignore":
        await this._run(el, async () => {
          await send("suggestions/ignore", { device_id: id, about: "cause" });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "new":
        this._askNew(id);
        return;
      case "new-none":
        await this._run(el, async () => {
          await send("suggestions/none", { device_id: this._newLine });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "new-watch":
        await this._run(el, async () => {
          const { watched } = await send("suggestions/watch", { device_id: this._newChosen() });
          this._toast(tn(watched, "Watching it. You get an alert when it goes missing.", "Watching {n} devices. You get an alert when one goes missing."));
        });
        return;
      case "new-rule":
        try {
          const [first, ...rest] = this._newChosen();
          await this._edit(first, false, null, rest);
        } catch (err) {
          this._fail(err);
        }
        return;
      case "tidy":
        this._askTidy(id);
        return;
      case "tidy-accept":
        await this._run(el, () => this._acceptTidy());
        return;
      case "tidy-ignore":
        await this._run(el, async () => {
          await send("tidy/ignore", { [this._advice.kind]: this._advice.id });
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "unignore":
        await this._look("reset");
        return;
      case "save-settings":
        if (await this._saveSettings()) this.shadowRoot.querySelector("#tab-settings").focus();
        return;
      case "save-leave":
        this._dialog.close();
        if (await this._saveSettings()) this._leave(el.dataset.tab);
        return;
      case "jump":
        this._jump(id);
        return;
      case "place-remove":
        this._choosePlaces(this._notifyChosen().filter((one) => one !== id));
        return;
      case "second-remove":
        this._chooseSecond(this._secondChosen().filter((one) => one !== id));
        return;
      case "discard":
        this._unsaved = 0;
        this._render();
        this.shadowRoot.querySelector("#tab-settings").focus();
        return;
      case "wake-now":
        // From the dialog with what was chosen there; "Now" on a device that is waking up has no dialog.
        await this._run(el, async () => service("wake", this._dialog.open ? this._readWake() : {}));
        return;
      case "try-now":
        await this._run(el, () => send("try/now", { device_id: id }));
        return;
      case "trial-ask":
        this._confirmReal(device);
        return;
      case "trial-real":
        await this._run(el, () => send("trial/end", { device_id: id }));
        return;
      case "wait-now":
        await this._run(el, () => send("wait/skip", { device_id: id }));
        return;
      case "set-now":
        // To whom something is lent never goes in an action: every action is an event others can read.
        await this._run(el, async () => {
          if (this._dialog.querySelector("[name=until]:checked").value === "lent") return send("lend", { device_id: [id], ...this._readLent() });
          if (!this._plans()) return service("set", this._readUntil());
          this._several = [id];
          return several("plan", this._readPlan());
        });
        return;
      case "plan":
        // The question takes the place of the editor.
        if (this._edited) this._fail(new Error(t("Save your changes first.")));
        else this._askSet(device, "", "later");
        return;
      case "unplan":
        el.disabled = true;
        this._dialog.querySelector(".error")?.remove();
        try {
          await send("plan/cancel", { device_id: id, start: el.dataset.start });
          const list = el.closest(".plans");
          el.closest("[data-plan]").remove();
          if (!list.querySelector("[data-plan]")) list.remove();
          this._dialog.querySelector("#title")?.focus();
          this._toast(t("Planned time removed"));
        } catch (err) {
          el.disabled = false;
          this._fail(err);
        }
        return;
      case "lent":
        this._askLent(device);
        return;
      case "lent-now":
        await this._run(el, () => send("lend", { device_id: [id], ...this._readLent() }));
        return;
      case "lent-back":
        // Its rule decides again, as when anything that was set by hand ends.
        await this._run(el, () => service("clear"));
        return;
      case "outage":
        if (this._pageShown() && this._dialog.querySelector("[data-outages]")) this._pageOutage(el.dataset.outage || device.diary?.now?.start);
        else this._askDiary(device, el.dataset.outage || device.diary?.now?.start);
        return;
      case "outage-edit":
        // One at a time: what was written about another one is saved first.
        el.disabled = true;
        try {
          await this._saveOutage();
          this._drawDiary(el.dataset.outage);
        } catch (err) {
          el.disabled = false;
          this._fail(err);
        }
        return;
      case "outage-cancel":
        this._dialog.querySelector(".error")?.remove();
        this._drawDiary("", el.dataset.outage);
        return;
      case "outage-save":
        el.disabled = true;
        try {
          await this._saveOutage();
          this._dialog.querySelector(".error")?.remove();
          this._drawDiary("", el.dataset.outage);
          this._toast(t("Note saved"));
        } catch (err) {
          el.disabled = false;
          this._fail(err);
        }
        return;
      case "yaml":
        // What is copied is the rule as it was saved. It takes the place of the editor.
        if (this._edited) return this._fail(new Error(t("Save your changes first.")));
        el.disabled = true;
        try {
          await this._askYaml(el.dataset.id);
        } catch (err) {
          el.disabled = false;
          this._fail(err);
        }
        return;
      case "months-text":
        this._askMonths();
        return;
      case "yaml-copy":
        await this._yamlCopy();
        return;
      case "version":
        // The question takes the place of the editor.
        if (this._edited) this._fail(new Error(t("Save your changes first.")));
        else this._askVersion(el.dataset.version);
        return;
      case "version-use":
        await this._run(el, () => this._useVersion(el.dataset.version));
        return;
      case "still":
        this._askStill(device);
        return;
      case "still-now": {
        const answer = this._dialog.querySelector("[name=still]:checked").value;
        if (answer === "stop") {
          await this._remove(el, id, device);
          return;
        }
        await this._run(el, async () => {
          await send("suggestions/forgotten", { device_id: id, answer });
          if (answer === "keep") this._toast(t("Kept. Settings can suggest it again."));
        });
        return;
      }
      case "autos-all": {
        // The rest of the list, with a field to search it. The button is gone, so the focus goes there.
        this._autosAll = true;
        this._listAutos();
        const search = this._dialog.querySelector(".autos .search");
        (search.hidden ? this._dialog.querySelector(".autolist input") : search)?.focus();
        return;
      }
      case "add-hours":
      case "drop-hours":
        this._changeHours(el.dataset.at === undefined ? undefined : Number(el.dataset.at));
        return;
      case "add-state":
        this._addState();
        return;
      case "drop-state":
        this._dropState(el.closest("[data-state]"));
        return;
      case "test-past":
        await this._testPast();
        return;
      case "use-times": {
        // Only fills the fields, and tests again: nothing changes until somebody saves.
        const { start, end, days } = el.dataset;
        const field = (name) => this._dialog.querySelector(`[name=${name}]`);
        field("start_time").value = start;
        field("end_time").value = end;
        field("repeat").value = "";
        if (field("public")) field("public").value = "";
        for (const box of this._dialog.querySelectorAll("[name=days]")) box.checked = days.split(" ").includes(box.value);
        this._dialog.querySelector("[data-do=test-past]").focus();
        field("start_time").dispatchEvent(new Event("input", { bubbles: true }));
        await this._testPast();
        return;
      }
      case "use-known": {
        // Only fills in the editor, as below.
        if (el.dataset.what === "silent") {
          this._useStart({ rule: { rule: "no_answer", host: this._host, minutes: 2 } });
          return;
        }
        const all = this._dialog.querySelector("[name=whole]");
        all.checked = true;
        all.dispatchEvent(new Event("input", { bubbles: true }));
        all.focus();
        return;
      }
      case "use-boot": {
        // Only fills the field: nothing changes until somebody saves.
        const field = this._dialog.querySelector("[name=boot_delay]");
        field.value = el.dataset.seconds;
        field.closest("details").open = true;
        field.dispatchEvent(new Event("input", { bubbles: true }));
        field.focus();
        return;
      }
      case "save":
        await this._run(el, async () => {
          // A rule that is saved reloads Off Duty, so the note somebody is still writing goes first.
          await this._saveOutage();
          try {
            await send("rule/set", { device_id: id, ...this._readRule() });
          } catch (err) {
            // One of the other devices refused the rule: say which. A refused template comes with what it is about.
            throw this._refusal(err);
          }
        });
        return;
      case "sentence":
      case "sentence-names":
        await this._askSentence(el.dataset.do === "sentence");
        return;
      case "sentence-undo":
        this._undoSentence();
        return;
      case "add-condition":
      case "way":
      case "start":
      case "add-group":
      case "add-exception":
      case "add-event":
      case "change-condition":
      case "done-condition":
      case "drop-condition":
      case "up-condition":
      case "ungroup":
      case "drop-group":
        try {
          this._dialog.querySelector(".error")?.remove();
          this._conditionClick(el.dataset.do, el.dataset.at?.split(".").map((at) => (at === "x" ? at : Number(at))));
        } catch (err) {
          // The condition in the form is not filled in: it has to be, before another one is shown.
          this._fail(err);
        }
        return;
      case "ask-remove":
        this._confirmRemove(id, el.dataset.name);
        return;
      case "remove":
        await this._remove(el, id, device);
        return;
    }
  }

  /** Delete the rule of a device, with the bar to undo that. */
  async _remove(button, id, device) {
    const name = this._name(id, device?.name ?? "");
    // With a label or a room that has a rule, it stays watched: by that rule.
    const stays = this._groupOf(id);
    const text = stays ? t("The rule of {name} is deleted", { name }) : t("{name} is not watched any more", { name });
    await this._run(button, async () => {
      this._offerUndo((await this._hass.callWS({ type: "off_duty/rule/remove", device_id: id }))?.undo, text);
      // Nothing is left to show on its page.
      if (!stays) this._leavePage();
    });
  }

  /** Run something from a dialog's button: close on success, say why on failure. */
  async _run(button, action) {
    button.disabled = true;
    try {
      await action();
      // Something that was done on the page of a device: the page stays, and says what it is now.
      if (this._pageShown()) this._dialog.querySelector(".error")?.remove();
      else if (this._dialog.open) this._dialog.close();
    } catch (err) {
      if (this._dialog.open) this._fail(err);
      else this._toast(t(problem(err)));
    }
    button.disabled = false;
    // It lost the focus while it was off.
    if (this._pageShown() && button.isConnected && !this._dialog.contains(this.shadowRoot.activeElement)) button.focus();
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { bubbles: true, composed: true, detail: { message } }));
  }

  _notifyChosen() {
    return [...this._main.querySelectorAll("[name=notify]")].map((place) => place.value);
  }

  /**
   * What is known of the last test to a place. It never says that a test arrived because it was sent: only a press
   * on a button under it tells that.
   */
  _tested(place) {
    const test = this._data.tests?.[place];
    if (!test) return "";
    const time = this._when(test.at);
    if (test.seen_after !== null) return t("Sent at {time} · it arrived: a button was pressed after {duration}", { time, duration: this._downFor(Math.max(1, Math.round(test.seen_after))) });
    return test.buttons ? t("Sent at {time} · no button pressed yet", { time }) : t("Sent at {time}", { time });
  }

  /** An update while Settings is open: a test was sent, or a button under it was pressed. */
  _showTests() {
    for (const line of this._main.querySelectorAll("[data-test]")) {
      const text = this._tested(line.dataset.test);
      // The same text again would be read out again. Without one, a line that says why a test failed stays.
      if (text && line.textContent !== text) line.textContent = text;
    }
  }

  async _testNotify(button, place) {
    const status = button.closest(".place").querySelector("[data-test]");
    button.disabled = true;
    try {
      await this._hass.callWS({ type: "off_duty/notify/test", notify: [place] });
      // An Off Duty from before it does not tell when.
      status.textContent = this._tested(place) || t("Sent.");
    } catch (err) {
      status.textContent = t("Not sent: {error}", { error: t(problem(err)) });
    }
    button.disabled = false;
  }

  async _sendSummary(button) {
    const status = this._main.querySelector("#summarised");
    button.disabled = true;
    try {
      await this._hass.callWS({ type: "off_duty/summary/send" });
      status.textContent = t("Sent.");
    } catch (err) {
      status.textContent = t("Not sent: {error}", { error: t(problem(err)) });
    }
    button.disabled = false;
  }

  /** True when the settings are saved. */
  async _saveSettings() {
    const form = this._main.querySelector("form");
    if (!this._unsaved || !form.reportValidity()) return false;
    const button = form.querySelector("[data-do=save-settings]");
    const settings = this._readSettings();
    button.disabled = true;
    try {
      await this._hass.callWS({ type: "off_duty/settings", ...settings });
      // The update with the new values comes a moment later, after a reload.
      this._data = { ...this._data, ...settings, suggestions: { ...this._data.suggestions, enabled: settings.suggestions } };
      this._countChanges();
      this._toast(t("Saved"));
    } catch (err) {
      form.querySelector(".unsaved [role=status]").textContent = t("Not saved: {error}", { error: t(problem(err)) });
    }
    button.disabled = false;
    return !this._unsaved;
  }
}

if (!customElements.get("off-duty-panel")) customElements.define("off-duty-panel", OffDutyPanel);
