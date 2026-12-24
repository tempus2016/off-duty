/* Off Duty panel: overview, rule editor, log and settings. Plain web component, no build step. */

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/*
 * Texts are written here in English. i18n/<language>.json has the translation of each one, under the
 * English text; a text that is not in it stays English.
 */
const LANGUAGES = ["de", "es", "fr", "it", "nl", "pl", "pt-BR", "ru", "tr", "zh-Hans"];
let texts = Object.create(null);
let plurals = new Intl.PluralRules("en");

/** A number the way the user writes them: "1,284" or "1.284". Set together with the language. */
let formatNumber = String;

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
const translationFor = (language) => {
  if (/^zh-(hant|tw|hk|mo)/i.test(language)) return undefined;
  const base = (code) => code.split("-")[0];
  return LANGUAGES.find((code) => code === language) || LANGUAGES.find((code) => base(code) === base(language));
};

/** What went wrong with a call. A lost connection comes without a message. */
const problem = (err) => err?.message || N("Lost the connection to Home Assistant. Try again when it is back.");

/** The number formats of a user's profile, each as a language that writes numbers like that. */
const NUMBER_FORMATS = { comma_decimal: "en-US", decimal_comma: "de", space_comma: "fr", quote_decimal: "de-CH", system: undefined };

/** A mistake in a form, and the field to put right. */
const mistake = (message, field) => Object.assign(new Error(message), { field });

const byName = (a, b) => a.name.localeCompare(b.name);

// Suggestions shown before "Show all".
const FEW = 5;

const TABS = { overview: N("Overview"), log: N("Log"), settings: N("Settings") };

// What a rule can look at. The second condition offers the same.
const isSwitch = (s) => /^(switch|light|input_boolean)\./.test(s.entity_id);
const CONDITIONS = {
  plug_off: N("Its plug is off"),
  plug_power: N("Its plug draws less than"),
  times: N("Between two times of day"),
  dates: N("Between two dates, every year"),
  sun_down: N("While the sun is down"),
  entity: N("When another entity is in a certain state"),
  follows: N("When another device is off duty"),
  away: N("While somebody is away"),
  calendar: N("During events of a calendar"),
  no_answer: N("It does not answer on the network"),
  template: N("While a template is true"),
};

/** The devices a rule follows, by device id. As in rules.py. */
const followed = (rule) => [rule, rule?.second].filter((condition) => condition?.rule === "follows" && condition.device).map((condition) => condition.device);

// Why a rule that follows another device cannot work. The server says which.
const BROKEN = {
  follow_gone: N("Its rule does not work: the device it follows is not watched any more"),
  follow_must_stay_on: N("Its rule does not work: the device it follows must stay on"),
  follow_loop: N("Its rule does not work: it follows a device that follows it"),
};
BROKEN.follow_self = BROKEN.follow_loop;
// Why a rule that waits for somebody to be away cannot work.
Object.assign(BROKEN, {
  away_gone: N("Its rule does not work: the person it waits for is not in Home Assistant any more"),
  away_untracked: N("Its rule does not work: the person it waits for has no device tracker"),
  away_nobody: N("Its rule does not work: no person in Home Assistant has a device tracker"),
  away_own_tracker: N("Its rule does not work: its own integration says where the person is"),
});

// Why a calendar rule cannot work.
BROKEN.calendar_gone = N("Its rule does not work: its calendar is not in Home Assistant any more");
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

const ACTIONS = {
  off_duty: N("Off duty"),
  on_duty: N("Back on duty"),
  unloaded: N("Unloaded"),
  unload_failed: N("Unload failed"),
  set_up: N("Set up again"),
  set_up_failed: N("Set-up failed"),
  missing: N("Missing"),
  found: N("Back online"),
  not_back: N("Did not come back"),
  switched_off: N("Switched off"),
  turned_on: N("Turned on"),
  turn_on_failed: N("Turning on failed"),
  alert_ended: N("Alert ended"),
  notify_failed: N("Alert not sent"),
  override_ended: N("Set by hand ended"),
  seen_again: N("Seen again"),
  data_updated: N("Stored data updated"),
};

// What the log shows in red.
const PROBLEMS = new Set(["unload_failed", "set_up_failed", "missing", "not_back", "switched_off", "turn_on_failed", "notify_failed"]);

// The reasons and notes Off Duty writes, which stay English in the log. Two can be joined with "and".
const REASONS = [
  N("Its plug is off ({entity})"),
  N("Its plug draws under {watts} W for {minutes} min ({entity})"),
  N("Between {start} and {end}"),
  N("Outside {start} to {end}"),
  N("The sun is down"),
  N("The sun is below {degrees}°"),
  N("Its Off Duty switch is on"),
  N("{entity} is {state}"),
  N("{device} is off duty"),
  N("During an event of {calendar}"),
  N("{person} is away"),
  N("Nobody is home"),
  N("{host} does not answer"),
  N("Its template is true"),
  N("Set by hand"),
  N("Set by hand until {date}"),
  N("Set by hand until it is seen again"),
  N("Set by hand until seen again"),
  N("On holiday"),
  N("On holiday until {date}"),
  N("Woken by hand"),
  N("Rule no longer applies"),
  N("Its rule no longer works"),
  N("Back online"),
  N("Back on duty"),
  N("Off duty again"),
  N("No longer watched"),
  N("Off Duty was turned off"),
  N("All its devices are off duty"),
  N("Unavailable for {minutes} min"),
  N("Off for {minutes} min ({entity})"),
  N("Still unavailable {minutes} min after it should be back"),
  N("It was off after it had been unavailable"),
  N("It was switched off"),
  N("Integration unloaded"),
  N("Setting up again at {time}"),
  N("Device not found"),
  N("Integration not found"),
  N("Off Duty's own device: marked only"),
  N("{domain} is never unloaded: marked only"),
  N("Shares its integration with other devices: marked only"),
  N("Kept loaded so it can be seen again: marked only"),
  N("From version {old} to {new} · {count} rules kept, a copy of the old file is saved"),
  N("Rules and settings from version {old} to {new} · {count} rules kept, a copy of the old ones is saved"),
];
const VALUES = {
  entity: "[a-z_]+\\.[a-z0-9_]+",
  state: ".+",
  device: ".+",
  person: ".+",
  calendar: ".+",
  host: "[a-z0-9.:-]+",
  start: "\\d\\d[-:]\\d\\d",
  end: "\\d\\d[-:]\\d\\d",
  date: "\\d{4}-\\d\\d-\\d\\d",
  time: "[\\d:]+",
  watts: "[\\d.e+-]+",
  degrees: "[\\d.e+-]+",
  minutes: "[\\d.e+-]+",
  domain: "\\w+",
  old: "[\\d.]+",
  new: "[\\d.]+",
  count: "\\d+",
};
const REASON_PATTERNS = REASONS.map((text) => {
  const pattern = text.replace(/[\\^$.*+?()[\]|]/g, "\\$&").replace(/\{(\w+)\}/g, (_, key) => `(?<${key}>${VALUES[key]})`);
  return [text, new RegExp(`^${pattern}$`, "i")];
});

// Other texts from the server that the panel shows.
[
  N("Off Duty is not loaded"),
  N("Home Assistant's own notifications"),
  N("That entity belongs to the integration Off Duty would unload, so it could never bring the device back."),
  N("That entity is Off Duty's own, so the rule could end up waiting for itself."),
  N("A device cannot follow itself."),
  N("That device is not watched by Off Duty, so there is nothing to follow."),
  N("That device must stay on, so it is never off duty."),
  N("That device follows this one, so the two would wait for each other."),
  N("That person is not in Home Assistant any more."),
  N("Home Assistant cannot tell where that person is: the person has no device tracker."),
  N("Home Assistant cannot tell where anybody is: no person has a device tracker."),
  N("The integration Off Duty would unload says where that person is, so nobody would be seen to come home."),
  N("That calendar is not in Home Assistant."),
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

const mark = (kind) => `<i class="mark ${kind}" aria-hidden="true"></i>`;
const MARKS = { off: mark(""), waking: mark("wait"), on: mark("on"), must: mark("good"), warn: mark("warn"), bad: mark("bad") };

const STYLE = `
:host { display: block; height: 100%; color: var(--primary-text-color); background: var(--primary-background-color);
  font: 14px/1.45 var(--ha-font-family-body, Roboto, sans-serif);
  --line: var(--divider-color); --muted: var(--secondary-text-color); --chip: var(--secondary-background-color);
  --accent: var(--primary-color); --warn: var(--warning-color, #ffa600); --bad: var(--error-color, #db4437); --good: var(--success-color, #43a047);
  -webkit-tap-highlight-color: transparent; }
* { box-sizing: border-box; }
button, input, select { font: inherit; color: inherit; }
/* Controls answer at once, and a long press does not select their text. */
button, .week label, .seg label { touch-action: manipulation; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
.app { height: 100vh; height: 100dvh; display: flex; flex-direction: column; padding: var(--safe-area-inset-top, 0) var(--safe-area-inset-right, 0) 0 var(--safe-area-inset-left, 0); }
header { background: var(--app-header-background-color, var(--card-background-color)); color: var(--app-header-text-color, var(--primary-text-color)); }
.bar { display: flex; align-items: center; gap: 8px; min-height: var(--header-height, 56px); padding: 4px 16px; }
.bar h1 { flex: 1; margin: 0; font-size: 20px; font-weight: 400; }
.menu { display: grid; place-items: center; width: 44px; height: 44px; margin-inline: -12px; border: 0; border-radius: 50%; background: none; cursor: pointer; }
.tabs { display: flex; border-bottom: 1px solid var(--line); background: var(--card-background-color); color: var(--primary-text-color); }
.tab { min-height: 44px; padding: 0 16px; border: 0; border-bottom: 2px solid transparent; background: none; color: var(--muted); font-weight: 500; cursor: pointer; }
.tab[aria-selected=true] { color: var(--primary-text-color); border-color: var(--accent); }
.scroll { flex: 1; overflow: auto; overscroll-behavior: contain; }
.page { max-width: 980px; margin: 0 auto; padding: 16px 16px calc(32px + var(--safe-area-inset-bottom, 0px)); display: grid; gap: 16px; }
.card { background: var(--card-background-color); border: 1px solid var(--line); border-radius: var(--ha-card-border-radius, 12px); overflow: hidden; scroll-margin-top: 16px; }
.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; padding: 16px 16px 12px; }
.head h2 { margin: 0; font-size: 16px; font-weight: 500; }
.sub, small { color: var(--muted); font-size: 13px; }
.lead { padding: 16px; }
.lead h2 { margin: 0 0 4px; font-size: 20px; font-weight: 400; text-wrap: balance; }
.lead p { margin: 0; max-width: 70ch; color: var(--muted); overflow-wrap: anywhere; }
/* A device: tap it to change its rule, and one button for what it needs now. */
.row { display: flex; align-items: center; border-top: 1px solid var(--line); }
.open { display: flex; flex: 1; gap: 12px; align-items: center; min-width: 0; padding-block: 12px; padding-inline: 16px 4px; border: 0; background: none; text-align: start; cursor: pointer; }
.open > span:last-child { min-width: 0; }
.ico { display: grid; flex: none; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--chip); color: var(--muted); --mdc-icon-size: 20px; }
.row b { display: block; font-weight: 500; overflow-wrap: anywhere; }
.row small { display: block; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.row > .btn { flex: none; min-height: 44px; margin-inline-end: 4px; color: var(--primary-text-color); }
.row.bad .ico { background: var(--bad); color: #fff; } .bad small, small.bad { color: var(--bad); }
.count { color: var(--muted); font-weight: 400; }
/* The state of a section: a ring is off, half is waking up, filled is on. */
.mark { display: inline-block; width: 10px; height: 10px; margin-inline-end: 8px; border: 2px solid var(--mark, var(--muted)); border-radius: 50%; }
.mark.on, .mark.good, .mark.warn, .mark.bad { background: var(--mark, var(--muted)); }
.mark.wait { background: linear-gradient(to top, var(--muted) 50%, transparent 50%); }
.mark.good { --mark: var(--good); } .mark.warn { --mark: var(--warn); } .mark.bad { --mark: var(--bad); }
summary { cursor: pointer; list-style: none; } summary::-webkit-details-marker { display: none; }
summary .head { align-items: center; } summary ha-icon { margin-inline-start: auto; color: var(--muted); } [open] > summary ha-icon { transform: rotate(180deg); }
.cols, .col { display: grid; gap: 16px; align-content: start; min-width: 0; }
@media (min-width: 721px) { .cols.two { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); } }
.banner { display: flex; flex-wrap: wrap; gap: 0 8px; align-items: center; padding-block: 8px; padding-inline: 16px 4px; border-radius: var(--ha-card-border-radius, 12px); background: color-mix(in srgb, var(--accent) 14%, var(--card-background-color)); }
.banner > span:first-child { flex: 1 1 170px; min-width: 0; overflow-wrap: anywhere; } .banner b { display: block; font-weight: 500; } .banner .end { margin-inline-start: auto; }
.big { padding: 28px 20px; text-align: center; } .big h2 { margin: 0 0 8px; font-size: 20px; font-weight: 400; } .big p { max-width: 60ch; margin: 0 auto 12px; color: var(--muted); overflow-wrap: anywhere; }
.end { display: flex; gap: 4px; align-items: center; justify-content: flex-end; }
.filter { display: flex; gap: 8px; } .filter button { min-height: 44px; padding: 0 16px; border: 1px solid var(--line); border-radius: 22px; background: var(--card-background-color); font-weight: 500; cursor: pointer; }
.filter [aria-pressed=true] { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 14%, var(--card-background-color)); color: var(--accent); }
.btn { min-height: 36px; padding: 0 12px; border: 0; border-radius: 22px; background: none; color: var(--accent); font-weight: 500; cursor: pointer; white-space: nowrap; }
.btn.fill { padding: 0 20px; background: var(--accent); color: var(--text-primary-color, #fff); }
.btn.soft { padding: 0 20px; background: color-mix(in srgb, var(--accent) 14%, transparent); }
.btn.danger { color: var(--bad); }
.btn[disabled] { opacity: .5; cursor: default; }
small, .lead p, .big p, .body p { text-wrap: pretty; }
.btn, .open, summary, .menu, .pick, .tab { transition: background-color 140ms cubic-bezier(.22, 1, .36, 1); }
@media (hover: hover) and (pointer: fine) { .btn:not(.fill):hover, .open:hover, summary:hover, .menu:hover, .pick:hover { background: color-mix(in srgb, currentColor 8%, transparent); } .btn.fill:hover { filter: brightness(1.08); } }
.btn:not(.fill, [disabled]):active, .open:active, summary:active, .menu:active, .pick:active, .tab:active { background: color-mix(in srgb, currentColor 14%, transparent); }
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
tr.bad td:nth-child(n+3) { color: var(--bad); }
.set { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 12px 16px; border-top: 1px solid var(--line); }
.set b { font-weight: 500; }
.set small { display: block; max-width: 60ch; overflow-wrap: anywhere; }
.set input[type=checkbox] { width: 20px; height: 20px; margin: 0; accent-color: var(--accent); }
.settings { display: grid; gap: 16px; }
.settings > * { min-width: 0; } .set b { overflow-wrap: anywhere; }
/* In reach wherever somebody is on the page, and only there when something changed. */
.unsaved { position: sticky; bottom: 8px; z-index: 1; display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 4px 8px; padding-block: 8px; padding-inline: 16px 8px; border: 1px solid var(--line); border-radius: 12px; background: var(--card-background-color); box-shadow: 0 2px 12px rgba(0, 0, 0, .25); }
.unsaved [role=status] { flex: 1 1 120px; min-width: 0; overflow-wrap: anywhere; }
.group { margin: 12px 0 4px; color: var(--muted); font-size: 13px; font-weight: 500; overflow-wrap: anywhere; }
.holiday label { display: grid; grid-template-columns: 20px minmax(0, 1fr); gap: 12px; align-items: center; padding: 8px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.others label { min-height: 44px; }
.holiday b { display: block; font-weight: 500; }
.holiday input { width: 20px; height: 20px; margin: 0; accent-color: var(--accent); }
/* The field goes below its label when large text leaves the label no room. */
.body .set { display: flex; flex-wrap: wrap; padding: 12px 0; } .body .set > div { flex: 1 1 10em; min-width: 0; }
.field { min-height: 36px; padding: 4px 12px; border: 1px solid var(--line); border-radius: 8px; background: var(--card-background-color); max-width: 100%; }
select.field { text-overflow: ellipsis; }
input[type=number].field { width: 84px; } .field.host { width: 190px; }
textarea.field.code { flex: 1 1 100%; box-sizing: border-box; min-height: 76px; max-height: 50dvh; padding: 8px 12px; resize: vertical; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px; line-height: 1.5; color: inherit; overflow-wrap: anywhere; }
.unit { display: inline-flex; align-items: center; gap: 8px; max-width: 100%; color: var(--muted); }
.unit .field { min-width: 0; }
/* The number fields line up, whatever the length of the unit behind them. */
.settings .set > .unit { display: grid; grid-template-columns: 84px minmax(28px, auto); }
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
.opt > label { grid-area: 1 / 1 / 2 / -1; padding: 12px 0; padding-inline-start: 32px; font-weight: 500; }
.opt .more { padding: 0 0 12px; } .opt small { display: block; font-weight: 400; }
/* Only the chosen rule shows its fields: all of them at once hide which one is chosen. */
.opt:not(:has(> input:checked)) > .more { display: none; }
.more { grid-column: 2; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; min-width: 0; padding-top: 6px; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
[hidden] { display: none !important; }
.top { display: flex; gap: 8px; align-items: center; padding-block: 12px 8px; padding-inline: 12px 24px; }
.top h2 { flex: 1; min-width: 0; padding: 0; } .top small { display: block; line-height: 1.3; } .top .menu { flex: none; margin: 0; }
/* What the rule does, in a sentence that follows the fields. */
.say { max-height: 30dvh; overflow-y: auto; margin: 0 16px 12px; padding: 12px 16px; border-radius: 12px; background: color-mix(in srgb, var(--accent) 14%, var(--card-background-color)); overflow-wrap: anywhere; }
.say b { display: block; font-size: 15px; font-weight: 500; } .say span { color: var(--muted); }
.seg { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 4px; margin-bottom: 8px; padding: 4px; border-radius: 24px; background: var(--chip); }
.seg label { position: relative; } .seg input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; }
.seg span { display: grid; place-items: center; min-height: 36px; height: 100%; padding: 4px 8px; border-radius: 20px; font-weight: 500; text-align: center; }
.seg input:checked + span { background: color-mix(in srgb, var(--accent) 30%, var(--card-background-color)); } .seg input:focus-visible + span { outline: 2px solid var(--accent); }
.second { margin: 8px 0; } .second > .btn { width: 100%; } .second fieldset { padding: 8px 0 4px; } .second .more { padding-bottom: 8px; }
.options { border-top: 1px solid var(--line); } .options summary { display: flex; align-items: center; min-height: 44px; font-weight: 500; }
.week { display: grid; grid-template-columns: repeat(7, minmax(0, 52px)); gap: 4px; flex: 1 1 100%; }
.week label { position: relative; }
.week input { position: absolute; inset: 0; opacity: 0; margin: 0; cursor: pointer; }
.week span { display: block; padding: 8px 0; text-align: center; overflow: hidden; border-radius: 8px; border: 1px solid var(--line); font-size: 13px; }
.week input:checked + span { background: var(--accent); border-color: var(--accent); color: var(--text-primary-color, #fff); }
.week input:focus-visible + span { outline: 2px solid var(--accent); outline-offset: 2px; }
.more .wide { flex: 1 1 260px; min-width: 0; }
.more .line { flex: 1 1 100%; flex-wrap: wrap; } .field:disabled { opacity: .5; }
.tick { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; } .tick input { width: 18px; height: 18px; margin: 0; accent-color: var(--accent); }
.more .seg { flex: 1 1 100%; margin: 0; } .more .seg input:checked + span { color: var(--primary-text-color); }
.acts:has(.error) { flex-wrap: wrap; }
.error { flex: 1 0 100%; max-height: 30dvh; overflow-y: auto; padding: 12px; border-radius: 8px; border: 1px solid var(--bad); overflow-wrap: anywhere; }
.pick { display: grid; grid-template-columns: 36px minmax(0, 1fr); gap: 12px; align-items: center; width: 100%; padding: 8px; border: 0; border-top: 1px solid var(--line); background: none; text-align: start; cursor: pointer; }
.pick b { display: block; font-weight: 500; } .pick span { overflow-wrap: anywhere; } .pick small { display: block; }
.search { width: 100%; margin-bottom: 8px; min-height: 44px; }
@media (pointer: coarse) { .seg span { min-height: 44px; } .week span { padding: 12px 0; } .btn { min-height: 44px; } .field { min-height: 44px; font-size: 16px; } }
@media (max-width: 720px) {
  .page { padding-left: 8px; padding-right: 8px; }
  thead { display: none; }
  /* The log: name and time on the first line, what happened and why below it. */
  tr { display: block; padding: 12px 16px; border-top: 1px solid var(--line); }
  td { display: block; padding: 0; border: 0; } td:nth-child(2) { font-weight: 500; }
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
:is(h1, h2, h3, b, small, p, th, td, .sub, .empty, .say span, .banner span):dir(rtl) { unicode-bidi: plaintext; text-align: right; }
.big :is(h2, p):dir(rtl) { text-align: center; }
/* On a phone, what happened and why are one line of text. */
@media (max-width: 720px) { tr:dir(rtl) { direction: ltr; text-align: right; } td:first-child:dir(rtl) { float: left; margin: 0 12px 0 0; } }
@media (max-width: 360px) { .acts { justify-content: flex-end; } .acts .gap { display: none; } .acts [data-do=ask-remove], .acts [data-do=ignore] { margin-inline-end: auto; } }
`;

class OffDutyPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "overview";
    this._data = null;
    this._log = null;
    this._error = "";
    this._folds = {}; // sections somebody opened or closed
    this._problems = false; // the log shows only what went wrong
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
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    this._unsub?.then((unsub) => unsub()).catch(() => {});
    this._unsub = null;
  }

  /** The user's language, which is also how dates and times are written. */
  _locale() {
    return this._hass.locale?.language || "en";
  }

  /** Nothing is drawn before this is done, so nobody sees English first. */
  async _loadTexts(language) {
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
    plurals = new Intl.PluralRules(name || "en");
    this._translated = true;
    if (!this._ready) return;
    this._renderHeader();
    this._render();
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
        if (ev.key === "Enter" && ev.target.matches?.("input:not(.search)")) ev.target.closest("form")?.querySelector(".btn.fill")?.click();
      });
      // A tap next to the dialog closes it, but does not throw away what somebody filled in.
      this._dialog.addEventListener("click", (ev) => ev.target === this._dialog && !this._edited && this._dialog.close());
      this._dialog.addEventListener("input", (ev) => (this._edited ||= !ev.target.matches(".search")));
      this._dialog.addEventListener("close", () => this._opener && !this._opener.isConnected && this._focusAgain(this._opener.dataset));
      this._main.addEventListener("click", (ev) => {
        const fold = ev.target.closest("summary")?.parentElement;
        if (fold) this._folds[fold.dataset.fold] = !fold.open;
      });
      this._main.addEventListener("input", () => this._tab === "settings" && this._countChanges());
      this._ready = true;
      this._renderHeader();
    }
    this._render();
    this._unsub = this._hass.connection.subscribeMessage((data) => this._received(data), { type: "off_duty/subscribe" });
    this._unsub.catch((err) => {
      this._unsub = null;
      this._error = err.message || N("Off Duty did not answer.");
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
      this._error = problem(err);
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

  /** A moment as "Mon 28 Dec, 19:00" where Home Assistant is, or only the day. */
  _dayAt(at, time = true) {
    const hourCycle = { 12: "h12", 24: "h23" }[this._hass.locale?.time_format];
    const clock = time ? { hour: "2-digit", minute: "2-digit", hourCycle } : {};
    return new Intl.DateTimeFormat(this._locale(), { weekday: "short", day: "numeric", month: "short", ...clock, timeZone: this._hass.config?.time_zone }).format(new Date(at));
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
    const wanted = ["", "second_"].map((prefix) => dialog.querySelector(`[name=${prefix}calendar_entity]`)?.value).filter((entity) => entity && !(entity in this._calendars));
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

  _date(iso) {
    const language = this._locale();
    return new Intl.DateTimeFormat(language, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${iso}T00:00Z`));
  }

  /** The rule as a sentence: "Off duty when TV plug is off and between 1 Nov and 31 Mar, every year". */
  _rule(rule, mine = false) {
    if (this._onDutyHours(rule)) {
      const times = { start: this._clock(rule.start), end: this._clock(rule.end), days: this._weekdays(rule.days) };
      return times.days ? t("On duty {days} from {start} to {end}", times) : t("On duty every day from {start} to {end}", times);
    }
    const first = this._condition(rule, mine);
    const second = rule.second && this._condition(rule.second, mine);
    const when = !second ? first : rule.join === "or" ? t("{first} or {second}", { first, second }) : t("{first} and {second}", { first, second });
    return t("Off duty {when}", { when });
  }

  /** A rule that is only the hours the device is in use: said as "On duty …", not as "Off duty outside …". */
  _onDutyHours(rule) {
    return rule.rule === "times" && Boolean(rule.on_duty) && !rule.second;
  }

  /** How many of the 168 hours of a week the device is off duty with these on duty hours. Equal times are 24 hours. */
  _hoursOff(rule) {
    const [start, end] = [rule.start, rule.end].map((clock) => Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3, 5)));
    const minutes = ((end - start + 1439) % 1440) + 1;
    return Math.round((168 - (minutes * (rule.days?.length ?? 7)) / 60) * 10) / 10;
  }

  /** `mine` is for the rule editor, which speaks to the one who writes the rule. */
  _condition(rule, mine = false) {
    const entity = rule.entity && this._entityName(rule.entity);
    switch (rule.rule) {
      case "plug_off":
        return t("when {entity} is off", { entity });
      case "plug_power":
        return t("when {entity} draws less than {watts} W for {minutes} min", { ...rule, entity });
      case "times": {
        const times = { start: this._clock(rule.start), end: this._clock(rule.end), days: this._weekdays(rule.days) };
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
        return t("when {entity} is {state}", { entity, state: rule.state });
      case "follows":
        return t("whenever {device} is off duty", { device: this._watchedName(rule.device) });
      case "away":
        return rule.person ? t("when {person} is away", { person: this._entityName(rule.person) }) : t("while nobody is home");
      case "calendar":
        return rule.word ? t("during events of {calendar} with “{word}”", { calendar: entity, word: rule.word }) : t("during events of {calendar}", { calendar: entity });
      case "no_answer":
        return t("when {host} does not answer for {minutes} min", { host: rule.host, minutes: formatNumber(rule.minutes ?? 2) });
      case "template":
        return mine ? t("while your template is true") : t("while its template is true");
      case "switch":
        return t("when its Off Duty switch is on");
      default:
        return t("only when set by hand");
    }
  }

  /** A reason from the log in the user's language, with names for entity ids and dates as people write them. */
  _reason(text) {
    // Two reasons first: a state can be any text, so "is {state}" would take the second one with it.
    for (let at = text.indexOf(" and "); at > 0; at = text.indexOf(" and ", at + 1)) {
      const [first, second] = [this._knownReason(text.slice(0, at)), this._knownReason(text.slice(at + 5))];
      if (first && second) return t("{first} and {second}", { first, second: this._startsWithName(text.slice(at + 5)) ? second : lower(second) });
    }
    return this._knownReason(text) || text.replace(/\b[a-z_]+\.[a-z0-9_]+\b/g, (id) => this._entityName(id));
  }

  /** A reason that begins with the name of an entity or a device, which keeps its capital in a sentence. */
  _startsWithName(text) {
    return /^[a-z_]+\.\w+ is /.test(text) || / is (off duty|away)$/.test(text);
  }

  _knownReason(text) {
    for (const [reason, pattern] of REASON_PATTERNS) {
      const values = pattern.exec(text)?.groups;
      if (values === undefined && !pattern.test(text)) continue;
      const shown = { ...values };
      if (shown.entity) shown.entity = this._entityName(shown.entity);
      if (shown.date) shown.date = this._date(shown.date);
      for (const key of ["watts", "minutes", "degrees"]) if (shown[key]) shown[key] = Number(shown[key]);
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
    const seen = new Set([target]);
    const waiting = [target];
    while (waiting.length) {
      for (const next of followed(rules.get(waiting.pop()))) {
        if (next === id) return "follow_loop";
        if (!seen.has(next)) {
          seen.add(next);
          waiting.push(next);
        }
      }
    }
    return "";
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

  /* ---------------------------------------------------------------- drawing */

  _renderHeader() {
    if (!this._translated) return;
    const header = this.shadowRoot.querySelector("header");
    header.innerHTML = `
      <div class="bar">
        ${this._narrow ? `<button class="menu" data-do="menu" aria-label="${t("Open the sidebar")}"><ha-icon aria-hidden="true" icon="mdi:menu"></ha-icon></button>` : ""}
        <h1>Off Duty</h1>
        <button class="menu" data-do="add" aria-label="${t("Add a device")}"><ha-icon aria-hidden="true" icon="mdi:plus"></ha-icon></button>
      </div>
      <div class="tabs" role="tablist" aria-label="Off Duty">
        ${Object.entries(TABS)
          .map(([key, label]) => `<button class="tab" role="tab" id="tab-${key}" aria-controls="panel" data-do="tab" data-tab="${key}" aria-selected="${key === this._tab}" tabindex="${key === this._tab ? 0 : -1}">${t(label)}</button>`)
          .join("")}
      </div>`;
    this._main.setAttribute("aria-labelledby", `tab-${this._tab}`);
  }

  _showTab(tab) {
    this._tab = tab;
    this._unsaved = 0;
    for (const el of this.shadowRoot.querySelectorAll(".tab")) {
      el.setAttribute("aria-selected", String(el.dataset.tab === tab));
      el.tabIndex = el.dataset.tab === tab ? 0 : -1;
    }
    this._main.setAttribute("aria-labelledby", `tab-${tab}`);
    this._render();
    this.shadowRoot.querySelector(".scroll").scrollTop = 0;
    if (tab === "log") this._loadLog();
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
    if (!this._translated) return;
    this._findSameNames();
    // Keep the keyboard focus where it was: an update redraws the buttons.
    const active = this._main.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement.dataset : null;
    this._main.innerHTML = this._error
      ? `<div class="card big"><h2>${t("Can't show Off Duty")}</h2><p>${esc(t(this._error))}</p>
         <p>${t("It may still be starting. If this stays, look at the integrations in Settings.")}</p><button class="btn fill" data-do="retry">${t("Try again")}</button></div>`
      : !this._data
        ? `<div class="card"><div class="lead"><p>${t("Loading…")}</p></div></div>`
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
    const suggestions = this._suggestions(this._data.suggestions.items);
    if (!devices.length) {
      return `${suggestions}<div class="card big"><h2>${t("No devices yet")}</h2>
        <p>${t("Add a device you switch off on purpose, such as a TV or a printer, and say when it is off. Off Duty then unloads its integration while it is off, so nothing retries, fills the log or shows as failed.")}</p>
        <button class="btn fill" data-do="add">${t("Add a device")}</button></div>`;
    }
    const isMust = (d) => d.rule.rule === "must_stay_on";
    const isWrong = (d) => (isMust(d) ? d.missing || d.off_since || d.unavailable_since : d.not_back);
    const wrong = devices.filter(isWrong);
    const must = devices.filter((d) => isMust(d) && !isWrong(d));
    const rest = devices.filter((d) => !isMust(d) && !isWrong(d));
    const off = rest.filter((d) => d.off_duty);
    const waking = rest.filter((d) => !d.off_duty && d.unloaded);
    const on = rest.filter((d) => !d.off_duty && !d.unloaded);
    const holiday = this._data.holiday.devices.length > 0;
    const offRows = off.map((d) => this._offRow(d)).join("");
    const counts = [on.length && t("{n} on duty", { n: on.length }), waking.length && tn(waking.length, "{n} waking up", "{n} waking up")].filter(Boolean).join(" · ");
    const start = devices.some((d) => !isMust(d)) && !holiday ? `<div class="foot"><button class="btn soft" data-do="holiday">${t("Holiday mode")}</button></div>` : "";
    const left =
      (holiday
        ? this._fold("off", t("Off duty"), off, offRows, true)
        : `<section class="card"><div class="lead"><h2>${off.length ? MARKS.off : ""}${off.length ? tn(off.length, "{n} device off on purpose", "{n} devices off on purpose") : t("Nothing is off duty")}</h2><p>${counts}</p></div>${offRows}${start}</section>`) +
      this._section("waking", t("Waking up"), waking, (d) => this._wakingRow(d));
    const wide = matchMedia("(min-width: 721px)").matches;
    const right =
      suggestions +
      this._fold("must", t("Must stay on"), must, must.map((d) => this._mustRow(d)).join(""), wide) +
      this._fold("on", t("On duty"), on, on.map((d) => this._onRow(d)).join(""), wide);
    return `${this._holidayLine()}
      ${this._section("wrong", t("Needs attention"), wrong, (d) => this._wrongRow(d), "", wrong.length, wrong.some((d) => d.not_back || d.missing || d.switched_off) ? MARKS.bad : MARKS.warn)}
      <div class="cols ${left && right ? "two" : ""}">${[left, right].map((html) => (html ? `<div class="col">${html}</div>` : "")).join("")}</div>`;
  }

  _holidayLine() {
    const { devices, until } = this._data.holiday;
    if (!devices.length) return "";
    return `<div class="banner"><span><b>${until ? t("Holiday mode until {date}", { date: esc(this._date(until)) }) : t("Holiday mode is on")}</b>${tn(devices.length, "{n} device off duty", "{n} devices off duty")}</span>
      <span class="end"><button class="btn" data-do="holiday">${t("Change")}</button><button class="btn" data-do="end-holiday">${t("End now")}</button></span></div>`;
  }

  _askHoliday() {
    const { devices, until, chosen } = this._data.holiday;
    const all = this._data.devices.filter((d) => d.rule.rule !== "must_stay_on").sort(byName);
    const picked = new Set(devices.length ? devices : chosen || all.map((d) => d.id));
    const tomorrow = this._tomorrow();
    this._open(`<h2 id="title" tabindex="-1">${t("Holiday mode")}</h2>
      <div class="say" role="status"><b></b><span>${t("These devices are off duty while you are away, whatever their rule says. Must-stay-on devices keep their alerts.")}</span></div>
      <div class="body"><div class="set"><div><label for="last"><b>${t("Last day away")}</b></label><small>${t("Leave empty to end it yourself.")}</small></div>
          <input class="field" id="last" name="last" type="date" min="${new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10)}" value="${esc(devices.length ? until || "" : tomorrow)}"></div>
        <div class="holiday"><label><input type="checkbox" id="everything"><b>${t("All devices")}</b></label>
          ${all.map((d) => `<label><input type="checkbox" name="away" value="${esc(d.id)}" ${picked.has(d.id) ? "checked" : ""}><span><b>${esc(d.name)}</b><small>${esc(this._where(d))}</small></span></label>`).join("")}</div></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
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
    };
    everything.addEventListener("change", () => {
      for (const box of boxes) box.checked = everything.checked;
      count();
    });
    this._dialog.querySelector(".body").addEventListener("input", (ev) => ev.target !== everything && count());
    count();
  }

  _readHoliday() {
    const ids = [...this._dialog.querySelectorAll("[name=away]:checked")].map((box) => box.value);
    const last = this._dialog.querySelector("[name=last]");
    if (!ids.length) throw mistake(t("Choose at least one device."), this._dialog.querySelector("[name=away]"));
    if (!last.checkValidity()) throw mistake(t("Choose today or a later day."), last);
    return { device_id: ids, ...(last.value ? { until: last.value } : {}) };
  }

  _suggestions(items) {
    const sorted = [...items].sort(byName);
    const shown = this._allSuggestions ? sorted : sorted.slice(0, FEW);
    const more = sorted.length > shown.length ? `<div class="foot"><button class="btn" data-do="all-suggestions">${t("Show all {n}", { n: sorted.length })}</button></div>` : "";
    return this._section("suggestions", t("Suggestions"), shown, (d) => this._suggestionRow(d), more, sorted.length);
  }

  _suggestionRow(d) {
    return this._row(d, this._evidence(d)[0], this._button("edit", d, t("Review")));
  }

  /** Why a device is suggested, and what that is based on. */
  _evidence(d) {
    const n = d.days;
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

  _section(id, title, devices, row, more = "", count = devices.length, mark = MARKS[id] || "") {
    if (!devices.length) return "";
    return `<section class="card" id="${id}"><div class="head"><h2>${mark}${title} <span class="count">${count}</span></h2></div>${devices.map(row).join("")}${more}</section>`;
  }

  /** A section that opens and closes. It stays the way somebody left it. */
  _fold(id, title, devices, rows, open) {
    if (!devices.length) return "";
    return `<details class="card" data-fold="${id}" ${this._folds[id] ?? open ? "open" : ""}><summary><div class="head"><h2>${MARKS[id] || ""}${title} <span class="count">${devices.length}</span></h2><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></div></summary>${rows}</details>`;
  }

  _row(device, text, button = "", kind = "") {
    return `<div class="row ${kind}"><button class="open" data-do="edit" data-id="${esc(device.id)}">
      <span class="ico"><ha-icon aria-hidden="true" icon="${this._icon(device.id)}"></ha-icon></span>
      <span><b>${esc(this._name(device.id, device.name))}</b><small ${device.setup_at && !device.off_duty ? `data-until="${esc(device.setup_at)}"` : ""}>${esc(text)}</small></span></button>${button}</div>`;
  }

  _button(what, device, label, full = label) {
    return `<button class="btn" data-do="${what}" data-id="${esc(device.id)}" aria-label="${full}: ${esc(this._name(device.id, device.name))}">${label}</button>`;
  }

  _offRow(d) {
    const since = d.since ? t("since {when}", { when: this._when(d.since) }) : "";
    const note = d.unloaded ? "" : this._reason(d.note);
    // Off duty on the last answer of a rule that cannot be worked out now.
    const broken = d.problem && !d.by_hand ? t(BROKEN[d.problem] || d.problem) : "";
    return this._row(d, [this._reason(d.reason), since, note, broken].filter(Boolean).join(" · "), this._button("wake", d, t("Wake"), t("Wake now")));
  }

  _wakingRow(d) {
    return this._row(d, d.setup_at ? this._countdown(d.setup_at) : t("Back on duty"), this._button("wake-now", d, t("Now"), t("Set up now")));
  }

  _onRow(d) {
    const text = d.woken ? t("Woken by hand, until its rule next changes") : d.problem ? t(BROKEN[d.problem] || d.problem) : this._rule(d.rule);
    return this._row(d, text, this._button("set", d, t("Set off"), t("Set off duty")), d.problem && !d.woken ? "bad" : "");
  }

  /** A device that is not as it should be, or that will raise an alert if this goes on. */
  _wrongRow(d) {
    if (d.not_back) {
      return this._row(d, [t("Did not come back"), d.expected_since && t("Expected since {when}", { when: this._when(d.expected_since) })].filter(Boolean).join(" · "), "", "bad");
    }
    const alerted = d.missing || d.switched_off;
    const what =
      d.off_since && !d.missing
        ? t("Off since {when}", { when: this._when(d.off_since) })
        : d.unavailable_since
          ? t("Unavailable since {when}", { when: this._when(d.unavailable_since) })
          : t("Unavailable");
    const failed = d.switched_off && d.rule.turn_on === "always" ? t("Off Duty could not keep it on") : "";
    const next = alerted ? failed : t("Alerts after {time}", { time: this._duration(this._data.missing_minutes) });
    const turnOn = d.off_since && !d.missing && d.rule.entity ? this._button("turn-on", d, t("Turn on")) : "";
    return this._row(d, [t("Must stay on"), what, next].filter(Boolean).join(" · "), turnOn, alerted ? "bad" : "");
  }

  _mustRow(d) {
    return this._row(d, this._alerts(d.rule));
  }

  _alerts({ entity, turn_on }) {
    const alerts = !entity
      ? N("Alerts when unavailable for {time}")
      : { always: N("Alerts when unavailable or off for {time}, and turns it on again"), after_outage: N("Alerts when unavailable or off for {time}, and turns it on after an outage") }[turn_on] ||
        N("Alerts when unavailable or off for {time}");
    return t(alerts, { time: this._duration(this._data.missing_minutes) });
  }

  _logTable() {
    if (!this._log) return `<div class="card"><div class="lead"><p>${t("Loading…")}</p></div></div>`;
    const { week } = this._data;
    const counts = week.cut_at
      ? t("Since {when}: {unloaded} unloaded, {set_up} set up again, {failed} failed.", { ...week, when: esc(this._when(week.cut_at)) })
      : t("In the last 7 days: {unloaded} unloaded, {set_up} set up again, {failed} failed.", week);
    const head = `<div class="head"><h2>${t("What Off Duty did")}</h2><span class="sub">${counts}</span></div>`;
    if (!this._log.length) return `<div class="card">${head}<div class="empty">${t("Nothing yet. Each time a device goes off duty or comes back, it is listed here with the reason.")}</div></div>`;
    const time = this._format({ hour: "2-digit", minute: "2-digit" });
    let last = "";
    // Phones show a heading for each day and only the time in each line.
    const heading = (l) => {
      const day = this._day(l.at);
      if (day === last) return "";
      last = day;
      return `<tr class="day"><th colspan="4" scope="rowgroup">${esc(day)}</th></tr>`;
    };
    const filter = `<div class="filter" role="group" aria-label="${t("Log")}">${[[false, t("All")], [true, t("Problems")]]
      .map(([only, label]) => `<button data-do="filter" data-id="${only}" aria-pressed="${only === this._problems}">${label}</button>`)
      .join("")}</div>`;
    if (this._problems && !this._log.some((l) => PROBLEMS.has(l.action))) return `${filter}<div class="card">${head}<div class="empty">${t("No problems.")}</div></div>`;
    return `${filter}<div class="card">${head}<table>
      <thead><tr><th>${t("When")}</th><th>${t("Device")}</th><th>${t("Action")}</th><th>${t("Why")}</th></tr></thead>
      <tbody>${this._log
        .filter((l, i, log) => {
          // "Off duty" and "Unloaded" come together: one line says it all.
          const next = log[i - 1];
          return !(l.action === "off_duty" && next?.action === "unloaded" && next.device_id === l.device_id && new Date(next.at) - new Date(l.at) < 5000);
        })
        .filter((l) => !this._problems || PROBLEMS.has(l.action))
        .map((l) => `${heading(l)}<tr class="${PROBLEMS.has(l.action) ? "bad" : ""}"><td><span class="full">${esc(this._when(l.at))}</span><span class="time">${esc(time.format(new Date(l.at)))}</span></td><td>${esc(this._name(l.device_id, l.name))}</td><td>${esc(t(ACTIONS[l.action] || l.action))}</td><td>${esc(this._reason(l.reason))}</td></tr>`)
        .join("")}</tbody></table><div class="foot"><span class="sub">${t("The last 200 lines are kept")}</span></div></div>`;
  }

  _settings() {
    const { boot_delay, missing_minutes, not_back_minutes, notify, notify_repeat, notify_targets, never_unload, show_reason, suggestions } = this._data;
    const known = new Set(notify_targets.map((place) => place.id));
    const places = [...notify_targets, ...notify.filter((id) => !known.has(id)).map((id) => ({ id, name: t("{name} (not found)", { name: id }) }))];
    const card = (title, rows) => `<section class="card"><div class="head"><h2>${title}</h2></div>${rows}</section>`;
    const number = (id, name, label, help, value, unit, limits) => `<div class="set"><div><label for="${id}"><b>${label}</b></label><small>${help}</small></div>
        <span class="unit"><input class="field" id="${id}" name="${name}" type="number" ${limits} required value="${value}"> ${unit}</span></div>`;
    const decimal = 'inputmode="decimal" step="any"';
    return `<form class="settings">
      ${card(t("When a device comes back"), number("boot", "boot_delay", t("Boot delay"), t("How long to wait before setting up its integration. A device can have its own."), boot_delay, t("s"), 'inputmode="numeric" step="1" min="0" max="900"') +
        number("notback", "not_back_minutes", t("Alert if it is still unavailable after"), t("0 turns this alert off."), not_back_minutes, t("min"), `${decimal} min="0" max="1440"`))}
      ${card(t("While a device is off duty"), `<label class="set" for="reason"><span><b>${t("Show the reason in the integration's name")}</b><small>${t("While an integration is unloaded, the reason is behind its name in Home Assistant's settings. It gets its own name back before it is loaded again.")}</small></span>
        <input id="reason" name="show_reason" type="checkbox" ${show_reason ? "checked" : ""}></label>`)}
      ${card(t("Must-stay-on devices"), number("missing", "missing_minutes", t("Alert after"), t("How long it may be missing, or switched off."), missing_minutes, t("min"), `${decimal} min="1" max="1440"`))}
      ${card(t("Where alerts go"), `<div class="set"><div><b>${t("Repairs")}</b><small>${t("Always")}</small></div></div>
        ${places.map((place) => `<label class="set"><b>${esc(t(place.name))}</b><input type="checkbox" name="notify" value="${esc(place.id)}" ${notify.includes(place.id) ? "checked" : ""}></label>`).join("")}
        <div class="set"><small role="status" id="tested">${t("You also get a message when the device is back.")}</small><button class="btn" type="button" data-do="test-notify">${t("Send a test")}</button></div>
        ${number("repeat", "notify_repeat", t("Repeat every"), t("Until it is solved or ignored. 0 sends it once."), notify_repeat, t("h"), `${decimal} min="0" max="168"`)}`)}
      ${card(t("Suggestions"), `<label class="set" for="suggest"><span><b>${t("Suggest devices")}</b><small>${t("Once a day, look through the history for devices that seem to need a rule. Nothing leaves Home Assistant.")}</small></span>
        <input id="suggest" name="suggestions" type="checkbox" ${suggestions.enabled ? "checked" : ""}></label>${this._history()}`)}
      ${this._fold("never", t("Never unloaded"), never_unload, `<div class="empty">${t("Off Duty leaves these alone, because other devices depend on them.")}<br>${never_unload.map(esc).join(", ")}</div>`, false)}
      <div class="unsaved" hidden><span role="status"></span><button class="btn" type="button" data-do="discard">${t("Discard")}</button><button class="btn fill" type="button" data-do="save-settings">${t("Save")}</button></div>
    </form>`;
  }

  /** The settings as they are filled in now. */
  _readSettings() {
    const form = this._main.querySelector("form");
    const number = (name) => form[name].valueAsNumber;
    return {
      boot_delay: number("boot_delay"),
      missing_minutes: number("missing_minutes"),
      not_back_minutes: number("not_back_minutes"),
      notify: this._notifyChosen(),
      notify_repeat: number("notify_repeat"),
      suggestions: form.suggestions.checked,
      show_reason: form.show_reason.checked,
    };
  }

  /** Show the save bar while a setting differs from what is saved. */
  _countChanges() {
    const saved = { ...this._data, suggestions: this._data.suggestions.enabled };
    const same = (a, b) => (Array.isArray(a) ? [...a].sort().join() === [...b].sort().join() : a === b);
    this._unsaved = Object.entries(this._readSettings()).filter(([key, value]) => !same(value, saved[key])).length;
    const bar = this._main.querySelector(".unsaved");
    bar.hidden = !this._unsaved;
    bar.querySelector("[role=status]").textContent = this._unsaved ? t("Not saved yet") : "";
  }

  /** The part of Settings about suggestions that is not a setting. */
  _history() {
    const { enabled, at, ignored, items } = this._data.suggestions;
    if (!enabled) return `<div id="history" hidden></div>`;
    const result = this._looking ? t("Looking…") : t(this._lookFailed) || (at ? tn(items.length, "Last looked {when}: {n} suggestion", "Last looked {when}: {n} suggestions", { when: this._when(at) }) : t("Looks for the first time 2 minutes after a start"));
    const busy = this._looking ? "disabled" : "";
    return `<div id="history">
      <div class="set"><div><b>${t("History")}</b><small role="status">${esc(result)}</small></div>
        <button class="btn" type="button" data-do="look" ${busy}>${t("Look now")}</button></div>
      ${ignored ? `<div class="set"><div><b>${t("Ignored")}</b><small>${tn(ignored, "{n} device left out", "{n} devices left out")}</small></div><button class="btn" type="button" data-do="unignore" ${busy}>${t("Suggest again")}</button></div>` : ""}</div>`;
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
    this._say();
    this._freshTemplates();
    for (const el of this._main.querySelectorAll("[data-until]")) el.textContent = this._countdown(el.dataset.until);
  }

  /* ---------------------------------------------------------------- dialogs */

  _open(html, kind = "") {
    if (!this._dialog.open) this._opener = this.shadowRoot.activeElement;
    this._edited = false;
    this._dialog.className = kind;
    this._dialog.innerHTML = `<form>${html}</form>`;
    if (!this._dialog.open) this._dialog.showModal();
    // Not the first field: that would put the focus on a rule that is not the chosen one.
    this._dialog.querySelector("#title").focus();
  }

  _fail(err) {
    this._dialog.querySelector(".error")?.remove();
    this._dialog.querySelector(".acts").insertAdjacentHTML("afterbegin", `<div class="error" role="alert">${esc(t(problem(err)))}</div>`);
    err.field?.closest("details")?.setAttribute("open", "");
    err.field?.focus();
  }

  _confirmWake(device) {
    const { rule, entity, second } = device.rule;
    const off = rule === "plug_off" && !second && this._hass.states[entity]?.state === "off";
    const warning = off ? t("{entity} is still off, so it may show as failed until that changes.", { entity: this._entityName(entity) }) : t("If it is still off, it may show as failed until its rule next changes.");
    this._open(`<h2 id="title" tabindex="-1">${t("Wake {name} now?", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body"><p>${esc(warning)}</p></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="wake-now" data-id="${esc(device.id)}">${t("Wake now")}</button></div>`);
  }

  _confirmRemove(id, name) {
    // Their rules are left as they are: the overview shows that they do not work any more.
    const followers = this._data.devices.filter((d) => followed(d.rule).includes(id));
    const names = followers.map((d) => this._name(d.id, d.name)).join(", ");
    const warning = followers.length
      ? tn(followers.length, "{names} follows this device. Its rule stops working, and it stays on duty until you change it.", "{n} devices follow this one: {names}. Their rules stop working, and they stay on duty until you change them.", { names })
      : "";
    this._open(`<h2 id="title" tabindex="-1">${t("Stop watching {name}?", { name: esc(name) })}</h2>
      <div class="body"><p>${t("Its rule is deleted. The device and its entities stay in Home Assistant.")}</p>${warning ? `<p>${esc(warning)}</p>` : ""}</div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn danger" type="button" data-do="remove" data-id="${esc(id)}">${t("Stop watching")}</button></div>`);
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

  _askSet(device) {
    const opt = (value, label, help, more = "") => `<div class="opt"><input type="radio" name="until" id="u-${value}" value="${value}" ${value === "clear" ? "checked" : ""}>
      <label for="u-${value}">${label}<small>${help}</small></label>${more ? `<div class="more">${more}</div>` : ""}</div>`;
    this._open(`<h2 id="title" tabindex="-1">${t("Set {name} off duty", { name: esc(this._name(device.id, device.name)) })}</h2>
      <div class="body"><fieldset aria-label="${t("Off duty until")}">
        ${opt("clear", t("Until I wake it"), t("Its rule waits until then"))}
        ${opt("date", t("Until a date"), t("Including that day"), this._lastDay())}
        ${opt("seen", t("Until it is seen again"), t("Its integration stays loaded, because that is how Off Duty sees it"))}</fieldset></div>
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button>
        <button class="btn fill" type="button" data-do="set-now" data-id="${esc(device.id)}">${t("Set off duty")}</button></div>`);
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
      <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Cancel")}</button></div>`, "tall");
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
    const loops = (other) => targets.some((target) => ["follow_self", "follow_loop"].includes(this._followProblem(rules, other, target)));
    for (const other of [...this._also]) if (loops(other)) this._also.delete(other);
    const others = this._allDevices().filter((d) => d.id !== id && rules.get(d.id)?.rule !== "must_stay_on" && !loops(d.id));
    this._dialog.querySelector("[data-others] .count").textContent = this._also.size || "";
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

  _bindOthers(id) {
    this._also = new Set();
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
      fold.querySelector(".count").textContent = this._also.size || "";
    });
  }

  /** Entities for a rule, the ones in the device's own room first. */
  _entityOptions(deviceId, current, accept, own = false, none = t("Choose…")) {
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
    const near = room ? all.filter((e) => areaOf(e.id) === room) : [];
    const far = all.filter((e) => !near.includes(e));
    return `<option value="">${none}</option>${near.length ? `<optgroup label="${esc(this._area(deviceId))}">${near.map(option).join("")}</optgroup><optgroup label="${t("Other rooms")}">${far.map(option).join("")}</optgroup>` : far.map(option).join("")}`;
  }

  /** Only the chosen entity for now. A big home has thousands: _fillLists adds them once the field is shown. */
  _laterOptions(selector, deviceId, current, accept, own, none) {
    this._lists.set(selector, () => this._entityOptions(deviceId, current, accept, own, none));
    return this._entityOptions(deviceId, current, () => false, own, none);
  }

  _fillLists() {
    const second = !this._dialog.querySelector("[data-box]").hidden && this._dialog.querySelector("[name=second_rule]").value;
    const kind = this._kind();
    const shown = [`[name=${kind}_entity]`, `[name=second_${second}_entity]`];
    if (kind === "must_stay_on") shown.push("[name=stay_entity]");
    if (kind === "entity" || second === "entity") shown.push("#all-entities");
    for (const selector of shown) {
      const options = this._lists.get(selector);
      if (!options) continue;
      this._lists.delete(selector);
      this._dialog.querySelector(selector).innerHTML = options();
    }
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
    const options = this._laterOptions("[name=stay_entity]", id, entity || "", isSwitch, true, t("No switch"));
    const turnOn = [["", t("If it is off: only tell me")], ["after_outage", t("If it is off: turn it on after an outage")], ["always", t("If it is off: always turn it on")]];
    return `<p>${t("Never off duty. Raises a Repairs issue when it goes missing, or when the switch you choose here is off.")}</p>
      <div class="more"><select class="field wide" name="stay_entity" aria-label="${t("Its switch")}">${options}</select>
      <select class="field wide" name="turn_on" aria-label="${t("If it is off")}" data-turn-on>
        ${turnOn.map(([value, label]) => `<option value="${value}" ${(rule.turn_on || "") === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>`;
  }

  /** Ask the server whether the hosts in the editor answer, once somebody has stopped typing. */
  _readPings(id) {
    const dialog = this._dialog;
    const wanted = ["", "second_"].map((prefix) => dialog.querySelector(`[name=${prefix}host]`)?.value.trim().toLowerCase()).filter((host) => host && !hostProblem(host) && !(host in this._pings));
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
    const kind = this._kind();
    const second = !["manual", "must_stay_on"].includes(kind) && !dialog.querySelector("[data-box]").hidden && dialog.querySelector("[name=second_rule]").value === "template";
    return [kind === "template" && "template", second && "second_template"].filter(Boolean).map((name) => dialog.querySelector(`[name=${name}]`).value.trim()).filter((text) => text && text.length <= TEMPLATE_LENGTH);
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

  /** The fields each kind of condition needs. The second condition has its own set, with a prefix. */
  _conditionFields(id, rule, prefix) {
    const is = (name) => rule.rule === name;
    const power = (s) => s.entity_id.startsWith("sensor.") && s.attributes.device_class === "power";
    const pick = (name, accept, label) => `<select class="field wide" name="${prefix}${name}_entity" aria-label="${label}">${this._laterOptions(`[name=${prefix}${name}_entity]`, id, is(name) ? rule.entity : "", accept)}</select>`;
    return {
      plug_off: pick("plug_off", isSwitch, t("Plug")),
      plug_power: `<span class="unit"><input class="field" type="number" inputmode="decimal" name="${prefix}watts" min="0" max="1000" step="any" value="${rule.watts ?? 3}" aria-label="${t("Watts")}"> ${t("W for")}</span>
        <span class="unit"><input class="field" type="number" inputmode="decimal" name="${prefix}minutes" min="0" max="240" step="any" value="${rule.minutes ?? 2}" aria-label="${t("Minutes")}"> ${t("min")}</span>${pick("plug_power", power, t("Power sensor"))}`,
      times: `<span class="seg" role="radiogroup" aria-label="${t("What the times mean")}">${[["", t("Off duty between")], ["1", t("On duty between")]].map(([value, text]) => `<label><input type="radio" name="${prefix}on_duty" value="${value}" ${(is("times") && rule.on_duty ? "1" : "") === value ? "checked" : ""}><span>${text}</span></label>`).join("")}</span>
        <span class="unit">${t("from")} <input class="field" type="time" name="${prefix}start_time" required value="${is("times") ? esc(rule.start) : "23:00"}" aria-label="${t("From")}"></span>
        <span class="unit">${t("to")} <input class="field" type="time" name="${prefix}end_time" required value="${is("times") ? esc(rule.end) : "07:00"}" aria-label="${t("To")}"></span>
        <span class="week" role="group" aria-label="${t("Days it starts on")}">${WEEKDAYS.map((day) => `<label><input type="checkbox" name="${prefix}days" value="${day}" ${!is("times") || !rule.days || rule.days.includes(day) ? "checked" : ""}><span>${esc(this._weekday(day))}</span></label>`).join("")}</span>
        <small data-duty="${prefix}on_duty" data-is="">${t("The days are the ones it starts on. If the device is on at these times, it is unloaded all the same.")}</small>
        <small data-duty="${prefix}on_duty" data-is="1">${t("The days are the ones it starts on. At every other time the device is unloaded, even if it is on.")}</small>`,
      dates: `<span class="unit">${t("from")} ${this._monthDayFields("start", is("dates") ? rule.start : "11-01", prefix)}</span><span class="unit">${t("to")} ${this._monthDayFields("end", is("dates") ? rule.end : "03-31", prefix)}</span>`,
      sun_down: this._sunFields(is("sun_down") ? rule : {}, prefix),
      follows: this._followFields(id, is("follows") ? rule : {}, prefix),
      away: this._awayFields(is("away") ? rule : null, prefix),
      calendar: `${pick("calendar", (s) => s.entity_id.startsWith("calendar."), t("Calendar"))}
        <span class="unit line"><label class="tick"><input type="checkbox" name="${prefix}calendar_only" ${is("calendar") && rule.word ? "checked" : ""}> ${t("Only events with the word")}</label>
          <input class="field" name="${prefix}calendar_word" maxlength="100" value="${esc(is("calendar") ? rule.word || "" : "")}" aria-label="${t("Word in the name of the event")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></span>
        <small>${t("Off duty from the start to the end of each event. Capitals in the word do not matter.")}</small>`,
      no_answer: `<span class="unit">${t("address")} <input class="field host" name="${prefix}host" maxlength="253" value="${esc(is("no_answer") ? rule.host : "")}" placeholder="printer.local" aria-label="${t("Address or name on your network")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></span>
        <span class="unit">${t("for")} <input class="field" type="number" inputmode="decimal" name="${prefix}host_minutes" min="1" max="1440" step="any" value="${(is("no_answer") && rule.minutes) || 2}" aria-label="${t("Minutes without an answer")}"> ${t("min")}</span>
        <small>${t("Asked once a minute with a ping. An address of your own network only.")}</small>
        <small>${t("A device that crashed does not answer either. Add “Its plug is off” as a second condition with And, so a real fault is not hidden.")}</small>`,
      template: `<textarea class="field wide code" name="${prefix}template" rows="3" maxlength="${TEMPLATE_LENGTH}" placeholder="{{ is_state('input_boolean.guests', 'off') }}" aria-label="${t("Template")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">${esc(is("template") ? rule.template : "")}</textarea>
        <small>${t("An entity of the device itself is refused, as in every rule.")}</small>
        <small>${t("A template that is true while the device is really broken hides the fault.")}</small>
        <small data-listens="${prefix}template"></small>`,
      entity: `<input class="field wide" name="${prefix}entity_entity" list="all-entities" value="${esc(is("entity") ? rule.entity : "")}" placeholder="${t("Search for an entity…")}" aria-label="${t("Entity")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">
        <span class="unit">${t("is")} <input class="field" name="${prefix}state" list="${prefix}its-states" value="${esc(is("entity") ? rule.state : "off")}" aria-label="${t("State")}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"></span><datalist id="${prefix}its-states"></datalist>`,
    };
  }

  /** The watched devices this one can follow: not one that must stay on, and not one that follows this one. */
  _followFields(id, rule, prefix) {
    const rules = this._rules();
    const choices = this._data.devices.filter((d) => !this._followProblem(rules, id, d.id)).map((d) => ({ id: d.id, name: this._name(d.id, d.name) })).sort(byName);
    const broken = rule.device ? this._followProblem(rules, id, rule.device) : "";
    const none = choices.length ? t("Choose…") : t("No other watched device can be followed");
    return `<select class="field wide" name="${prefix}follows_device" aria-label="${t("Device to follow")}"><option value="">${none}</option>${choices.map((d) => `<option value="${esc(d.id)}" ${d.id === rule.device ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select>
      ${broken ? `<small class="bad">${t(BROKEN[broken])}</small>` : ""}<small>${t("Wakes with it too, after this device's own boot delay.")}</small>`;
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

  /** Show only the fields of the second condition that was chosen. */
  _bindSecond() {
    const kind = this._dialog.querySelector("[name=second_rule]");
    const show = () => {
      for (const fields of this._dialog.querySelectorAll("[data-second]")) fields.hidden = fields.dataset.second !== kind.value;
    };
    kind.addEventListener("change", show);
    show();
  }

  _showSecond(on) {
    this._edited = true;
    this._dialog.querySelector("[data-box]").hidden = !on;
    const add = this._dialog.querySelector("[data-do=add-second]");
    add.hidden = on;
    const kind = this._dialog.querySelector("[name=second_rule]");
    if (on && kind.value === this._kind()) {
      kind.value = kind.value === "dates" ? "plug_off" : "dates";
      kind.dispatchEvent(new Event("change", { bubbles: true }));
    }
    this._fillLists();
    (on ? kind : add).focus();
    this._say();
  }

  /** The rule that is chosen in the editor. */
  _kind() {
    const chosen = (name) => this._dialog.querySelector(`[name=${name}]:checked`).value;
    if (chosen("mode") === "on") return "must_stay_on";
    const rule = chosen("rule");
    return rule === "hand" ? this._dialog.querySelector("[name=how]").value : rule;
  }

  /** The sentence on top of the editor: what the rule does, and what it would do right now. */
  _say() {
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
  }

  _rightNow(rule, id) {
    if (rule.rule === "template" && !rule.second) return this._templateNow(rule.template);
    const answers = [rule, rule.second].filter(Boolean).map((condition) => this._holds(condition, id));
    const all = answers.map((answer) => answer.off);
    const off = rule.join === "and" ? (all.includes(false) ? false : all.includes(null) ? null : true) : all.includes(true) ? true : all.includes(null) ? null : false;
    const { wait } = answers.find((answer) => answer.wait) || {};
    const waiting = off && (rule.join === "and" ? wait : answers.every((answer) => !answer.off || answer.wait));
    const hours = this._onDutyHours(rule) && t("Off duty the rest: {hours} of the 168 hours in a week.", { hours: formatNumber(this._hoursOff(rule)) });
    const result = waiting ? t("It would be off duty once this has lasted {minutes} min.", { minutes: wait }) : off === null ? t("That can't be told right now.") : off ? t("Right now it would be off duty.") : t("Right now it would be on duty.");
    return [hours, ...answers.map((answer) => answer.fact && `${answer.fact}.`), result].filter(Boolean).join(" ");
  }

  /** Whether a condition is true now, as rules.py works it out, or null when that is not known. */
  _holds(rule, id) {
    if (rule.rule === "calendar") {
      const state = this._hass.states[rule.entity];
      if (!state) return { off: false, fact: t(BROKEN.calendar_gone) };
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
      const fact = state ? t("{entity} is {state} now", { entity: this._entityName(rule.entity), state: this._hass.formatEntityState?.(state) ?? state.state }) : "";
      if (!state || ["unavailable", "unknown"].includes(state.state)) return { off: null, fact };
      if (rule.rule === "plug_power") {
        const watts = Number(state.state);
        if (Number.isNaN(watts)) return { off: null, fact };
        // Low since the last reading at least: how long before that is not known here.
        const wait = Date.now() - new Date(state.last_changed) < rule.minutes * 60000 && rule.minutes;
        return { off: watts < rule.watts, fact, wait: watts < rule.watts && wait };
      }
      return { off: state.state.toLowerCase() === (rule.rule === "plug_off" ? "off" : rule.state.toLowerCase()), fact };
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
      const wanted = (day) => !rule.days || rule.days.includes(WEEKDAYS[(day + 7) % 7]);
      const inside = start < end ? wanted(today) && start <= clock && clock < end : (wanted(today) && clock >= start) || (wanted(today - 1) && clock < end);
      // On duty hours: off duty at every other moment.
      return { off: rule.on_duty ? !inside : inside };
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
      if (problem || !other) return { off: false, fact: t(BROKEN[problem || "follow_gone"]) };
      const device = this._name(other.id, other.name);
      // Waking up counts as on duty: this device starts its own boot delay at the same moment.
      if (!other.off_duty) return { off: false, fact: t("{device} is on duty now", { device }) };
      const reason = this._reason(other.reason);
      if (!reason) return { off: true, fact: t("{device} is off duty now", { device }) };
      return { off: true, fact: t("{device} is off duty now: {reason}", { device, reason: this._startsWithName(other.reason) ? reason : lower(reason) }) };
    }
    if (rule.rule === "away") {
      const problem = this._awayProblem(rule);
      if (problem) return { off: false, fact: t(BROKEN[problem]) };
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
      if (said.refused) return { off: false, fact: this._templateRefused(said).replace(/\.$/, "") };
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
      const states = state ? [...new Set([...(state.attributes.options || known), state.state])] : known;
      this._dialog.querySelector(`#${prefix}its-states`).innerHTML = states.map((s) => `<option value="${esc(s)}"></option>`).join("");
    };
    entity.addEventListener("input", show);
    show();
  }

  _monthDayFields(name, value, prefix = "") {
    const [month, day] = value.split("-").map(Number);
    const language = this._locale();
    const months = Array.from({ length: 12 }, (_, i) => new Intl.DateTimeFormat(language, { month: "short", timeZone: "UTC" }).format(Date.UTC(2024, i, 1)));
    return `<input class="field" type="number" inputmode="numeric" name="${prefix}${name}_day" min="1" max="31" value="${day}" aria-label="${name === "start" ? t("From day") : t("To day")}">
      <select class="field" name="${prefix}${name}_month" aria-label="${name === "start" ? t("From month") : t("To month")}">${months.map((m, i) => `<option value="${i + 1}" ${i + 1 === month ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>`;
  }

  async _edit(id) {
    let info;
    try {
      const saved = this._data.devices.find((d) => d.id === id)?.rule;
      const calendars = [saved, saved?.second].filter((condition) => condition?.rule === "calendar").map((condition) => condition.entity);
      const hosts = [saved, saved?.second].filter((condition) => condition?.rule === "no_answer").map((condition) => condition.host);
      const templates = [saved, saved?.second].filter((condition) => condition?.rule === "template").map((condition) => condition.template);
      // Without the key when there is none: a server from before the calendar rule refuses it.
      info = await this._hass.callWS({ type: "off_duty/device", device_id: id, ...(calendars.length ? { calendars: [...new Set(calendars)] } : {}), ...(hosts.length ? { hosts: [...new Set(hosts)] } : {}), ...(templates.length ? { templates: [...new Set(templates)] } : {}) });
    } catch (err) {
      this._open(`<h2 id="title" tabindex="-1">${t("Can't open this device")}</h2><div class="body"><p>${esc(t(problem(err)))}</p></div>
        <div class="acts"><span class="gap"></span><button class="btn fill" type="button" data-do="close">${t("Close")}</button></div>`);
      return;
    }
    this._sun = info.sun;
    this._calendars = { ...info.calendars };
    this._pings = { ...info.pings };
    this._templates = Object.fromEntries(Object.entries(info.templates || {}).map(([text, said]) => [text, { ...said, at: Date.now() }]));
    const known = this._data.devices.find((d) => d.id === id);
    const device = this._device(id);
    const name = known?.name || device?.name_by_user || device?.name || id;
    const suggestion = known ? null : this._data.suggestions.items.find((d) => d.id === id);
    const suggested = { power: { rule: "plug_power", entity: suggestion?.entity, watts: suggestion?.watts, minutes: 2 }, plug: { rule: "plug_off", entity: suggestion?.entity },
      times: { rule: "times", start: suggestion?.start, end: suggestion?.end, ...(suggestion?.weekdays ? { days: suggestion.weekdays } : {}) } };
    const rule = known?.rule || suggested[suggestion?.kind] || { rule: "plug_off" };
    const evidence = suggestion ? this._evidence(suggestion).filter(Boolean).join(". ") : "";
    const about = info.never_unloaded
      ? t("{integration} is never unloaded, because other things depend on it. Off Duty marks this device off duty and leaves the integration alone.", { integration: info.integration || t("Its integration") })
      : info.devices > 1
        ? tn(info.devices, "", "{integration} has {n} devices under “{title}”. Off Duty unloads it only while all of them are off duty; until then it marks this device only.", info)
        : t("{integration} has only this device, so Off Duty can unload it while the device is off: no retries, no errors, and its entities read unavailable.", info);
    const others = info.others.slice(0, 6).join(", ") + (info.others.length > 6 ? ", …" : "");
    const must = rule.rule === "must_stay_on";
    const hand = rule.rule === "manual" || rule.rule === "switch";
    const chosen = must ? "plug_off" : hand ? "hand" : rule.rule;
    const opt = (value, label, more = "") => `<div class="opt"><input type="radio" name="rule" id="r-${value}" value="${value}" ${chosen === value ? "checked" : ""}>
      <label for="r-${value}">${label}</label>${more ? `<div class="more">${more}</div>` : ""}</div>`;
    const seg = (name, label, items, value) => `<div class="seg" role="radiogroup" aria-label="${label}">${items.map(([key, text]) => `<label><input type="radio" name="${name}" value="${key}" ${key === value ? "checked" : ""}><span>${text}</span></label>`).join("")}</div>`;
    const option = (value, label, now) => `<option value="${value}" ${value === now ? "selected" : ""}>${label}</option>`;
    this._lists = new Map([["#all-entities", () => this._allEntities(id)]]);
    const fields = this._conditionFields(id, rule, "");
    const second = rule.second || { rule: "dates", start: "11-01", end: "03-31" };
    const secondFields = this._conditionFields(id, second, "second_");
    const where = [this._area(id), info.integration].filter(Boolean).join(" · ");

    this._open(`<div class="top"><button class="menu" type="button" data-do="close" aria-label="${t("Close")}"><ha-icon aria-hidden="true" icon="mdi:close"></ha-icon></button>
        <h2 id="title" tabindex="-1">${esc(name)}<small>${esc(where)}</small></h2></div>
      <div class="say" role="status" data-id="${esc(id)}"><b></b><span></span></div>
      <div class="body">${evidence ? `<p><b>${esc(evidence)}.</b></p>` : ""}
        ${seg("mode", t("What this device should do"), [["off", t("Off on purpose")], ["on", t("Must stay on")]], must ? "on" : "off")}
        <div data-mode="off">
          <fieldset><legend>${t("Off duty when")}</legend>
            ${Object.entries(CONDITIONS).map(([value, label]) => opt(value, t(label), fields[value])).join("")}
            <datalist id="all-entities"></datalist>
            ${opt("hand", t("I decide, by hand or with an automation"), `<select class="field wide" name="how" aria-label="${t("How")}">${option("manual", t("By hand, in this panel"), rule.rule)}${option("switch", t("With a switch for automations"), rule.rule)}</select>
              <span class="more" data-how="manual">${this._untilFields(`<option value="">${known?.by_hand ? t("as it is now") : t("not now")}</option>`)}</span>
              <span data-how="switch">${t("Off Duty creates a switch for your automations to turn on and off.")}</span>`)}
          </fieldset>
          <div class="second"><button class="btn soft" type="button" data-do="add-second" ${rule.second ? "hidden" : ""}>${t("Add a second condition")}</button>
            <fieldset data-box ${rule.second ? "" : "hidden"}><legend>${t("Second condition")}</legend>
              ${seg("join", t("Second condition"), [["and", t("And")], ["or", t("Or")]], rule.join || "and")}
              <div class="more"><select class="field wide" name="second_rule" aria-label="${t("What the second condition looks at")}">${Object.entries(CONDITIONS).map(([value, label]) => option(value, t(label), second.rule)).join("")}</select></div>
              ${Object.keys(CONDITIONS).map((name) => (secondFields[name] ? `<div class="more" data-second="${name}">${secondFields[name]}</div>` : "")).join("")}
              <button class="btn danger" type="button" data-do="drop-second">${t("Remove")}</button></fieldset></div>
        </div>
        ${info.others.length || rule.whole_integration ? `<label class="set" data-mode="off"><div><b>${t("Include all devices of this integration")}</b>${others ? `<small>${esc(t("Devices without a rule of their own follow this one: {names}", { names: others }))}</small>` : ""}</div>
          <input type="checkbox" name="whole" ${rule.whole_integration ? "checked" : ""}></label>` : ""}
        <div data-mode="on">${this._stayOnFields(id, rule)}</div>
        <details class="options" ${rule.boot_delay === undefined ? "" : "open"}><summary>${t("More options")}<ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
          <div class="set" data-mode="off"><div><label for="own"><b>${t("Boot delay")}</b></label><small>${t("Leave empty for the default, {seconds} s", { seconds: this._data.boot_delay })}</small></div>
            <span class="unit"><input class="field" id="own" name="boot_delay" type="number" inputmode="numeric" min="0" max="900" step="1" value="${rule.boot_delay ?? ""}" placeholder="${this._data.boot_delay}"> ${t("s")}</span></div>
          <p>${esc(about)}</p></details>
        <details class="options" data-mode="off" data-others><summary><span>${t("Use this rule for other devices too")} <span class="count"></span></span><ha-icon aria-hidden="true" icon="mdi:chevron-down"></ha-icon></summary>
          <p>${t("They get the same condition, with the same plug or entity. The boot delay and “Include all devices of this integration” are not copied.")}</p>
          <input class="field search" type="search" placeholder="${t("Search by name, room or model…")}" aria-label="${t("Search devices")}" autocomplete="off" autocorrect="off" spellcheck="false">
          <div class="holiday others"></div></details>
      </div>
      <div class="acts">${known ? `<button class="btn danger" type="button" data-do="ask-remove" data-id="${esc(id)}" data-name="${esc(this._name(id, name))}">${t("Stop watching")}</button>` : suggestion ? `<button class="btn" type="button" data-do="ignore" data-id="${esc(id)}">${t("Ignore")}</button>` : ""}
        <span class="gap"></span><button class="btn fill" type="button" data-do="save" data-id="${esc(id)}">${t("Save")}</button></div>`, "full");
    this._bindUntil();
    this._bindEntity("");
    this._bindEntity("second_");
    this._bindSecond();
    this._bindOthers(id);
    const find = (selector) => this._dialog.querySelector(selector);
    const update = () => {
      const kind = this._kind();
      for (const el of this._dialog.querySelectorAll("[data-mode]")) el.hidden = el.dataset.mode !== (kind === "must_stay_on" ? "on" : "off");
      for (const el of this._dialog.querySelectorAll("[data-how]")) el.hidden = el.dataset.how !== kind;
      for (const el of this._dialog.querySelectorAll("[data-duty]")) el.hidden = el.dataset.is !== find(`[name=${el.dataset.duty}]:checked`).value;
      for (const prefix of ["", "second_"]) {
        const height = find(`[name=${prefix}sun_height]`).checked;
        for (const name of ["start", "start_side", "end", "end_side"]) find(`[name=${prefix}sun_${name}]`).disabled = height;
        find(`[name=${prefix}sun_below]`).disabled = !height;
        find(`[name=${prefix}calendar_word]`).disabled = !find(`[name=${prefix}calendar_only]`).checked;
      }
      this._readCalendars(id);
      this._readPings(id);
      this._readTemplates(id);
      // As high as its text. One that is not shown has no height to measure.
      for (const el of this._dialog.querySelectorAll("textarea.code")) {
        if (!el.offsetParent) continue;
        el.style.height = "auto";
        el.style.height = `${el.scrollHeight + 2}px`;
      }
      for (const el of this._dialog.querySelectorAll("[data-away]")) {
        const minutes = Number(find(`[name=${el.dataset.away}]`).value) || 0;
        el.textContent = tn(minutes, "Uses the people and zones of Home Assistant. Away for less than {n} minute does not count.", "Uses the people and zones of Home Assistant. Away for less than {n} minutes does not count.");
      }
      find(".second").hidden = kind === "manual";
      this._fillLists();
      find("[data-turn-on]").hidden = !find("[name=stay_entity]").value;
      this._say();
    };
    // Keep the chosen rule and its fields in view.
    const showChosen = () => find("[name=rule]:checked").closest(".opt").scrollIntoView({ block: "nearest" });
    const form = find("form");
    form.addEventListener("input", update);
    form.addEventListener("change", (ev) => {
      update();
      if (ev.target.name === "rule") showChosen();
    });
    update();
    find(".body").scrollTop = 0;
    if (!must) showChosen();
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
    const rule = { rule: kind };
    if (kind === "plug_off" || kind === "plug_power") {
      rule.entity = value(`${kind}_entity`);
      if (!rule.entity) throw mistake(kind === "plug_off" ? t("Choose the plug that powers this device.") : t("Choose the sensor that measures its power."), field(`${kind}_entity`));
    }
    if (kind === "entity") {
      rule.entity = value("entity_entity");
      rule.state = value("state");
      if (!this._hass.states[rule.entity]) throw mistake(t("Choose an entity from the list."), field("entity_entity"));
      if (!rule.state) throw mistake(t("Enter the state that means off duty."), field("state"));
    }
    if (kind === "follows") {
      rule.device = value("follows_device");
      if (!rule.device) throw mistake(t("Choose the device to follow."), field("follows_device"));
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
    return rule;
  }

  _readRule() {
    const field = (name) => this._dialog.querySelector(`[name=${name}]`);
    const kind = this._kind();
    const rule = this._readCondition(kind, "");
    if (kind === "must_stay_on" && field("stay_entity").value) {
      rule.entity = field("stay_entity").value;
      if (field("turn_on").value) rule.turn_on = field("turn_on").value;
    }
    if (kind !== "manual" && kind !== "must_stay_on" && !this._dialog.querySelector("[data-box]").hidden) {
      rule.join = this._dialog.querySelector("[name=join]:checked").value;
      rule.second = this._readCondition(field("second_rule").value, "second_");
    }
    if (kind !== "must_stay_on" && (field("boot_delay").value !== "" || !field("boot_delay").checkValidity())) rule.boot_delay = this._readNumber("boot_delay", t("The boot delay"));
    if (kind !== "must_stay_on" && field("whole")?.checked) rule.whole_integration = true;
    const message = { rule };
    if (kind !== "must_stay_on" && this._also.size) message.also = [...this._also];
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
        this._dialog.close();
        this._leave(el.dataset.tab);
        return;
      case "retry":
        this._error = "";
        if (this._unsub) {
          // Only the log failed: the updates still come.
          this._render();
          if (this._tab === "log") this._loadLog();
          return;
        }
        clearInterval(this._timer);
        this._start();
        return;
      case "filter":
        this._problems = id === "true";
        this._render();
        return;
      case "turn-on":
        await this._run(el, () => this._hass.callService("homeassistant", "turn_on", { entity_id: device.rule.entity }));
        return;
      case "close":
        this._dialog.close();
        return;
      case "add":
        if (this._data) this._pickDevice();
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
          this._toast(t("Ignored. Settings can suggest it again."));
        });
        return;
      case "look":
        await this._look("scan");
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
      case "discard":
        this._unsaved = 0;
        this._render();
        this.shadowRoot.querySelector("#tab-settings").focus();
        return;
      case "wake-now":
        await this._run(el, () => service("wake"));
        return;
      case "set-now":
        await this._run(el, () => service("set", this._readUntil()));
        return;
      case "save":
        await this._run(el, async () => {
          try {
            await send("rule/set", { device_id: id, ...this._readRule() });
          } catch (err) {
            // One of the other devices refused the rule: say which. A refused template comes with what it is about.
            const { name, entity, error } = err?.translation_placeholders || {};
            if (!name && !entity && !error) throw err;
            const text = t(err.message, { error, entity: entity?.includes(".") ? this._entityName(entity) : entity });
            throw new Error(name ? `${name}: ${text}` : text);
          }
        });
        return;
      case "add-second":
      case "drop-second":
        this._showSecond(el.dataset.do === "add-second");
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
      else this._toast(t(problem(err)));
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
    const status = this._main.querySelector("#tested");
    const notify = this._notifyChosen();
    if (!notify.length) {
      status.textContent = t("Choose where to send alerts first.");
      return;
    }
    button.disabled = true;
    try {
      await this._hass.callWS({ type: "off_duty/notify/test", notify });
      status.textContent = t("Test sent. Save to keep your choice.");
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
