/*
 * The invented house of the page "Try it". It answers the panel in place of Home Assistant and Off Duty, and all of it is in
 * the memory of this page: nothing is saved and nothing is sent.
 *
 * It is not a second Off Duty. Whether a condition holds is asked of the panel itself (`_holds`, which the editor uses for
 * "right now"), and the rest is tables. What would need more than that is in CANNOT, and says that this is a demo.
 *
 * tests/test_try_it.py holds every answer against the ones of the real Off Duty.
 */

const MINUTE = 6e4, HOUR = 36e5, DAY = 864e5;
const DAYS_KNOWN = 140;
const LOG_SIZE = 500;
const WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const ON = 1, OFF = 2, BAD = 3;

/** Commands that need a real house. What the panel shows in their place. */
export const CANNOT = {
  "off_duty/test": "it has no history to test a rule on.",
  "off_duty/what_if": "it cannot work out another moment.",
  "off_duty/check": "it does not check rules against each other.",
  "off_duty/dependencies": "it does not work out what the rules need.",
  "off_duty/yaml": "it does not write automations.",
  "off_duty/rule/versions": "it keeps no earlier rules.",
  "off_duty/rule/back": "it keeps no earlier rules.",
  "off_duty/export": "there is no file to export.",
  "off_duty/import/check": "it cannot import a file.",
  "off_duty/import/apply": "it cannot import a file.",
  "off_duty/sentence": "it has no AI.",
  "off_duty/sentence/names": "it has no AI.",
  "off_duty/notify/test": "it has no phone to send anything to.",
  "off_duty/summary/send": "it has no phone to send anything to.",
  "off_duty/watchdog/set": "it does not call any address.",
  "off_duty/watchdog/test": "it does not call any address.",
  "off_duty/house/save": "it cannot connect to another house.",
  "off_duty/house/remove": "it cannot connect to another house.",
  "off_duty/house/try": "it cannot connect to another house.",
  "off_duty/house/link": "it cannot connect to another house.",
  "off_duty/replace/look": "it has no new device.",
  "off_duty/replace": "it has no new device.",
  "off_duty/tags": "it has no NFC tags.",
  "off_duty/tag/link": "it has no NFC tags.",
  "off_duty/tag/unlink": "it has no NFC tags.",
  "off_duty/ask": "there is nobody to ask.",
  "off_duty/ask/answer": "there is nobody to ask.",
  "off_duty/tidy/accept": "it gives no advice about rooms.",
  "off_duty/tidy/ignore": "it gives no advice about rooms.",
  "network/url": "it has no address for the label, so the code leads to this website.",
};
const inDemo = (why) => `This is a demo: ${why}`;

const refuse = (message, code = "demo") => {
  throw Object.assign(new Error(message), { code });
};
const iso = (at) => (at ? new Date(at).toISOString() : null);
const two = (number) => String(number).padStart(2, "0");
const dayText = (at) => ((d) => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`)(new Date(at));
const clockText = (at) => ((d) => `${two(d.getHours())}:${two(d.getMinutes())}`)(new Date(at));
/** The midnight `days` away from this moment, by the clock of this browser: a day can have 23 or 25 hours. */
const midnight = (at, days = 0) => ((d) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + days).getTime())(new Date(at));
const atClock = (day, clock) => ((d, [hour, minute]) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), hour, minute).getTime())(new Date(day), clock.split(":").map(Number));
const daysBetween = (from, to) => Math.round((midnight(to) - midnight(from)) / DAY);
/** The same number from 0 to 1 for the same day and device each time, so that the past looks lived in and stays as it is. */
const dice = (seed) => ((n) => n - Math.floor(n))(Math.sin(seed * 12.9898) * 43758.5453);

/* ---------------------------------------------------------------- rules */

/** The conditions of a rule, with those that are kept in another shape opened: { join, items: [{ join, conditions }], unless }. */
const opened = (c) => {
  if (c.rule === "saved") return c.condition ? opened(c.condition) : c;
  if (c.rule === "not") return ((inner) => ({ ...inner, negate: !inner.negate }))(opened(c.condition));
  if (c.rule === "attribute") return { ...c, rule: c.above !== undefined || c.below !== undefined ? "number" : "entity" };
  return c.rule === "weeks" ? { ...c, rule: "times" } : c;
};
export const partsOf = (whole) => {
  const rule = whole.rule === "unless" ? whole.condition : whole;
  const list = rule.rule === "combined" ? rule.conditions : [rule, ...(rule.second ? [rule.second] : [])];
  const items = list.map((item) => (item.conditions ? { join: item.join || "and", conditions: item.conditions.map(opened) } : { join: "and", conditions: [opened(item)] }));
  return { join: rule.join || "or", items, unless: whole.rule === "unless" ? whole.unless.map(opened) : [] };
};
const everything = (rule) => ((parts) => [...parts.items.flatMap((item) => item.conditions), ...parts.unless])(partsOf(rule));

/** When a rule of nothing but plain times or dates holds, as [start, end] between two moments. Null for every other rule: nobody knows. */
export const spansOf = (rule, from, to) => {
  const { items, unless } = partsOf(rule);
  const [only, ...others] = items.flatMap((item) => item.conditions);
  if (others.length || unless.length || rule.wait || rule.waits || only.negate || only.weeks || only.cycle || only.public_holidays) return null;
  const spans = [];
  if (only.rule === "dates") {
    const [begins, ends] = [only.start, only.end].map((text) => text.split("-").map(Number));
    for (let year = new Date(from).getFullYear() - 1; year <= new Date(to).getFullYear(); year++) {
      const over = only.start > only.end ? 1 : 0;
      spans.push([new Date(year, begins[0] - 1, begins[1]).getTime(), new Date(year + over, ends[0] - 1, ends[1] + 1).getTime()]);
    }
  } else if (only.rule === "times") {
    for (let day = midnight(from, -2); day <= to; day = midnight(day, 1)) {
      if (only.days && !only.days.includes(WEEKDAYS[new Date(day).getDay()])) continue;
      spans.push([atClock(day, only.start), atClock(only.start < only.end ? day : midnight(day, 1), only.end)]);
    }
    if (only.on_duty) {
      // The hours it is in use: off duty at every other moment.
      const edges = [midnight(from, -2), ...spans.flat(), midnight(to, 2)];
      spans.length = 0;
      for (let at = 0; at < edges.length; at += 2) if (edges[at] < edges[at + 1]) spans.push([edges[at], edges[at + 1]]);
    }
  } else return null;
  return spans.filter(([start, end]) => end > from && start < to);
};

/* ---------------------------------------------------------------- the house */

const AREAS = { living: "Living room", bedroom: "Bedroom", office: "Office", workshop: "Workshop", kitchen: "Kitchen", basement: "Basement", garden: "Garden" };

/** The devices: name, room, integration, and the entity it shows in Home Assistant with what that says while the device is there. */
const THINGS = {
  tv: ["Living room TV", "living", "Google Cast", "media_player.living_room_tv", "idle"],
  soundbar: ["Soundbar", "living", "DLNA", "media_player.soundbar", "idle"],
  printer3d: ["Workshop 3D printer", "workshop", "OctoPrint", "sensor.workshop_3d_printer_status", "ready"],
  printer: ["Office printer", "office", "IPP", "sensor.office_printer_status", "idle"],
  fountain: ["Garden fountain", "garden", "Shelly", "switch.garden_fountain", "on"],
  bedtv: ["Bedroom TV", "bedroom", "Google Cast", "media_player.bedroom_tv", "idle"],
  console: ["Games console", "living", "PlayStation", "media_player.games_console", "standby"],
  guests: ["Guest speaker", "bedroom", "Sonos", "media_player.guest_speaker", "paused"],
  freezer: ["Freezer", "kitchen", "Shelly", "sensor.freezer_temperature", "-18.4"],
  leak: ["Basement leak sensor", "basement", "Zigbee", "binary_sensor.basement_leak", "off"],
  router: ["Router", "office", "FRITZ!Box", "sensor.router_clients", "31"],
  monitor: ["Desk monitor", "office", "WebOS", "media_player.desk_monitor", "on"],
  radio: ["Kitchen radio", "kitchen", "DLNA", "media_player.kitchen_radio", "playing"],
  camera: ["Hall camera", "living", "ONVIF", "camera.hall", "idle"],
  lamp: ["Desk lamp", "office", "WLED", "light.desk_lamp", "on"],
};
const RULES = {
  tv: { rule: "plug_off", entity: "switch.tv_plug" },
  soundbar: { rule: "follows", device: "tv" },
  printer3d: { rule: "plug_off", entity: "switch.printer_plug", join: "or", second: { rule: "times", start: "23:00", end: "07:00" } },
  printer: { rule: "times", start: "08:00", end: "17:00", on_duty: true, days: ["mon", "tue", "wed", "thu", "fri"] },
  fountain: { rule: "dates", start: "11-01", end: "03-31" },
  bedtv: { rule: "plug_off", entity: "switch.bedroom_plug" },
  console: { rule: "away", minutes: 1 },
  guests: { rule: "manual" },
  freezer: { rule: "must_stay_on", entity: "switch.freezer_plug" },
  leak: { rule: "must_stay_on", battery_below: 20 },
  router: { rule: "must_stay_on" },
};
/** What the bar above the panel can switch. */
export const SWITCHES = [["switch.tv_plug", "TV plug"], ["switch.printer_plug", "Printer plug"], ["switch.freezer_plug", "Freezer plug"], ["person.alex", "Alex is home"]];

const SETTINGS = {
  boot_delay: 20, stagger: 0, missing_minutes: 5, not_back_minutes: 10, notify: ["notify.demo_phone"], notify_repeat: 0, show_reason: false, group_alerts: true,
  alert_buttons: true, power_report: true, holiday_report: true, battery_forecast: false, season_check: 7, escalate_to: [], escalate_minutes: 15,
  do_not_disturb: true, do_not_disturb_from: "22:30", do_not_disturb_to: "07:00", summary: false, summary_day: "sun", summary_time: "18:00",
  readers: ["sam"], admins_control: false, ask_to_wake: false,
};
/** The settings the panel sends under another name than the one it reads them by: where they are, and as what. */
const ELSEWHERE = {
  suggestions: ["suggestions", "enabled"], public_holidays_from: ["public_holidays", "from"], internet_entity: ["internet", "entity"], energy_price: ["energy", "price"],
  holiday_away: ["holiday_auto", "away"], holiday_hours: ["holiday_auto", "hours"], holiday_persons: ["holiday_auto", "persons"], holiday_calendar: ["holiday_auto", "calendar"],
  holiday_word: ["holiday_auto", "word"], holiday_end_home: ["holiday_auto", "end_home"], holiday_near: ["holiday_auto", "near"],
};

const USERS = [{ id: "alex", name: "Alex", admin: true }, { id: "sam", name: "Sam", admin: false }];
/** What the energy that was not used is counted from: the watts of a device in standby. */
const STANDBY = { tv: 9, printer3d: 11, bedtv: 6 };

const PLAIN = {
  integration: "", off_duty: false, by_hand: false, mode: null, planned: [], woken: false, woken_until: null, reason: "", since: null, held_since: null, waiting_until: null,
  waiting_reason: "", unloaded: false, setup_at: null, waits_answer: false, waits_for: [], app: null, wake_lan: false, tries: 0, tries_of: null, try_at: null, note: "", problem: "",
  health: [], from: null, missing: false, unavailable_since: null, switched_off: false, off_since: null, reloading: false, not_back: false, expected_since: null, maintenance: null,
  boot: null, boot_auto: null, charge: null, exercise: null, trial: null, paused_off: false, paused_reason: "", automations_off: [], battery_low: false, battery: null, quiet: false,
  last_heard: null, seen: {}, value_wrong: false, value: null, value_since: null, stuck: false, stuck_since: null, signal_weak: false, signal: null, uptime: null, diary: null,
  unused: null, better: null, season: null, power_check: null, forgotten: null, season_start: null, sign_in: false, updates: [], updates_at: null, updates_now: [], asked: null, lent: null, tags: [], earlier: 0,
};

/** The past of a device: { start, end, kind, reason }, the oldest first. The last one has no end while it goes on. */
const pastOf = (id, now) => {
  const start = midnight(now, -DAYS_KNOWN);
  const seed = Object.keys(THINGS).indexOf(id) * 1000;
  const made = [];
  const each = (begins, ends, reason, on = () => true) => {
    for (let back = DAYS_KNOWN; back >= 0; back--) {
      const day = midnight(now, -back);
      if (!on(new Date(day).getDay())) continue;
      const wobble = (part) => dice(seed + back + part) * 50 * MINUTE;
      made.push([atClock(day, begins) + wobble(0), atClock(begins < ends ? day : midnight(day, 1), ends) + wobble(0.5), reason]);
    }
  };
  if (id === "tv" || id === "soundbar") {
    each("23:10", "16:40", id === "tv" ? "Its plug is off (switch.tv_plug)" : "Living room TV is off duty");
    // The same evenings for both.
    if (id === "soundbar") return pastOf("tv", now).map((one) => ({ ...one, reason: "Living room TV is off duty" }));
    if (made.at(-1)[0] > now) made.pop();
    if (made.at(-1)[1] > now) made.at(-1)[1] = null;
    else made.push([Math.max(now - 3 * HOUR, made.at(-1)[1] + 2 * MINUTE), null, made[0][2]]);
  } else if (id === "bedtv") each("08:05", "20:30", "Its plug is off (switch.bedroom_plug)");
  else if (id === "console") each("08:20", "16:10", "Nobody is home", (day) => day > 0 && day < 6);
  else if (id === "guests") made.push([midnight(now, -44), midnight(now, -17) + 9 * HOUR, "Set by hand"]);
  else if (["printer", "fountain", "printer3d"].includes(id)) {
    const rule = id === "printer3d" ? RULES.printer3d.second : RULES[id];
    const reason = rule.on_duty ? `Outside ${rule.start} to ${rule.end}` : `Between ${rule.start} and ${rule.end}`;
    for (const [from, to] of spansOf(rule, start, now)) made.push([from, to > now ? null : to, reason]);
  }
  const past = made.map(([from, to, reason]) => ({ start: Math.max(from, start), end: to === null ? null : Math.min(to, now - 40 * MINUTE), kind: OFF, reason })).filter((one) => one.end === null || one.end > one.start);
  const bad = (back, hours, kind, note = "") => past.push({ start: now - back * DAY, end: now - back * DAY + hours * HOUR, kind: BAD, what: kind, note });
  if (id === "freezer") {
    bad(63.2, 2.2, "missing", "Power cut in the whole street");
    bad(11.4, 0.4, "switched_off", "Somebody needed the socket for the vacuum cleaner");
    past.push({ start: now - 12 * MINUTE, end: null, kind: BAD, what: "switched_off", note: "" });
  } else if (id === "leak") bad(20.3, 3.1, "missing", "New battery");
  else if (id === "router") for (const [back, hours] of [[88.1, 0.2], [51.6, 0.1], [23.7, 0.3], [6.2, 0.2]]) bad(back, hours, "missing");
  return past;
};

/**
 * `judge` is the panel's own class: its prototype says whether a condition holds. `changed` is called after every change, with
 * whether the states changed too, and `say` with a line to show to the person.
 */
export const createHouse = ({ panel, changed = () => {}, say = () => {}, now = Date.now, language = "en" }) => {
  const begun = now();
  const states = {}, entities = {}, devices = {};
  const areas = Object.fromEntries(Object.entries(AREAS).map(([id, name]) => [id, { area_id: id, name }]));
  const entity = (id, state, name, attributes = {}, device = null, since = begun - 5 * HOUR) => {
    states[id] = { entity_id: id, state, attributes: { friendly_name: name, ...attributes }, last_changed: iso(since), last_updated: iso(since), context: {} };
    entities[id] = { entity_id: id, device_id: device, platform: "demo" };
  };
  for (const [id, [name, area, , shows, state]] of Object.entries(THINGS)) {
    devices[id] = { id, name, name_by_user: null, area_id: area, config_entries: [id], manufacturer: "Invented", model: "Demo", via_device_id: null, labels: [] };
    entity(shows, state, name, id === "freezer" ? { unit_of_measurement: "°C", device_class: "temperature" } : id === "leak" ? { device_class: "moisture" } : {}, id);
  }
  entity("switch.tv_plug", "off", "TV plug", { device_class: "outlet" });
  entity("switch.printer_plug", "on", "Printer plug", { device_class: "outlet" });
  entity("switch.bedroom_plug", "on", "Bedroom plug", { device_class: "outlet" }, null, begun - 40 * MINUTE);
  entity("switch.freezer_plug", "off", "Freezer plug", { device_class: "outlet" }, null, begun - 12 * MINUTE);
  entity("switch.radio_plug", "on", "Radio plug", { device_class: "outlet" });
  entity("sensor.tv_plug_power", "0.3", "TV plug power", { unit_of_measurement: "W", device_class: "power" });
  entity("sensor.outside_temperature", "11.5", "Outside temperature", { unit_of_measurement: "°C", device_class: "temperature" });
  entity("input_boolean.guest_mode", "off", "Guest mode");
  entity("input_select.house_mode", "Home", "House mode", { options: ["Home", "Away", "Night"] });
  entity("calendar.family", "off", "Family calendar");
  entity("sun.sun", "above_horizon", "Sun", { elevation: 20 });
  entity("person.alex", "home", "Alex", { device_trackers: ["device_tracker.alex"] });
  entity("person.sam", "not_home", "Sam", { device_trackers: ["device_tracker.sam"] });
  entity("sensor.basement_leak_battery", "14", "Basement leak sensor battery", { unit_of_measurement: "%", device_class: "battery" }, "leak");

  // The sun of an ordinary day in spring, every day: the house is nowhere.
  const sun = (from, days) => {
    const list = (clock) => Array.from({ length: days }, (_, day) => atClock(midnight(from, day), clock));
    return { sunsets: list("19:45"), sunrises: list("06:20") };
  };

  // What an undo brings back.
  let kept = {
    rules: structuredClone(RULES), groups: [], saved: [],
    modes: [{ id: "flat", name: "Holiday flat", icon: "mdi:home-export-outline", does: "off_duty", devices: ["bedtv", "guests"] }],
  };
  const undos = new Map();
  const more = {
    ...structuredClone(SETTINGS),
    holiday_auto: { away: false, hours: 24, persons: [], calendar: "", word: "", end_home: true, near: 0, by: null, since: null },
    public_holidays: { from: "", ahead: false, today: null, yesterday: null, next: null, waiting: false },
    internet: { entity: "", up: null }, suggestions: { enabled: true }, energy: { price: null },
  };
  const chart = (hours) => {
    const start = midnight(begun, -10);
    const down = hours(start).filter(([from]) => from < begun).map(([from, to]) => [from, Math.min(to, begun)].map((at) => Math.round(at / 1000)));
    return { start: start / 1000, end: Math.round(begun / 1000), down, against: down };
  };
  const nights = (start) => Array.from({ length: 10 }, (_, day) => [atClock(midnight(start, day), "23:00"), atClock(midnight(start, day + 1), "07:00")]);
  const evenings = (start) => Array.from({ length: 7 }, (_, day) => [atClock(midnight(start, day + 1), "19:30"), atClock(midnight(start, day + 1), "22:00")]);
  const offered = [
    { id: "radio", kind: "plug", entity: "switch.radio_plug", matched: 7, total: 7, days: 10, seconds: 40, chart: chart(evenings), rule: { rule: "plug_off", entity: "switch.radio_plug" } },
    { id: "monitor", kind: "times", start: "23:00", end: "07:00", matched: 9, total: 10, others: 0, days: 10, chart: chart(nights), rule: { rule: "times", start: "23:00", end: "07:00" } },
  ];
  const ignored = new Set();
  let looked = begun - 7 * HOUR;
  let guide = false;
  let layout = null;
  let pause = null; // { until }
  let chosen = null; // the devices of the last holiday
  const modesOn = new Map();
  const overrides = new Map(); // device: { until, until_seen, holiday, lent }
  const known = new Map(); // device: what goes on with it
  const log = [];
  const line = (id, action, reason = "", at = now()) => log.push({ at: iso(at), device_id: id, name: id ? THINGS[id][0] : "Off Duty", action, reason });

  const about = (id) => {
    if (!known.has(id)) known.set(id, { past: [], off: false, reason: "", since: null, unloaded: false, setup: null, wake: null, held: null, planned: [], seen: {}, work: null, trial: null, bad: "", from: id in RULES ? midnight(begun, -DAYS_KNOWN) : now() });
    return known.get(id);
  };
  const isMust = (rule) => rule.rule === "must_stay_on";
  /** Every device that is watched, with its rule and the room it has that from. */
  const watched = () => {
    const found = new Map(Object.entries(kept.rules).map(([id, rule]) => [id, { rule, from: null }]));
    for (const { kind, id: area, rule } of kept.groups) {
      for (const id of Object.keys(THINGS)) if (devices[id].area_id === area && !found.has(id)) found.set(id, { rule, from: { kind, id: area, name: AREAS[area] } });
    }
    return found;
  };
  const delayOf = (rule) => (rule.boot_delay ?? more.boot_delay) * 1000;

  /* What the panel says of a condition. It gets what it reads from this house, and nothing is drawn. */
  const judge = Object.create(panel.prototype);
  const hassNow = () => ({
    states: Object.fromEntries(Object.entries(states).map(([id, state]) => [id, known.get(entities[id].device_id)?.unloaded || (known.get(entities[id].device_id)?.bad === "missing") ? { ...state, state: "unavailable" } : state])),
    entities, devices, areas,
    config: { time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone, latitude: 52, unit_system: { length: "km" } },
    locale: { language, number_format: "language", time_format: "language", time_zone: "local", first_weekday: "language" },
    user: { id: "alex", name: "Alex", is_admin: true },
    themes: { darkMode: false },
    formatEntityState: (state, value = state.state) => ({ on: "On", off: "Off", home: "Home", not_home: "Away", unavailable: "Unavailable", unknown: "Unknown", idle: "Idle", standby: "Standby", playing: "Playing", paused: "Paused" })[value] ?? `${value}${state.attributes.unit_of_measurement ? ` ${state.attributes.unit_of_measurement}` : ""}`,
    callWS, callService, connection: { subscribeMessage },
  });

  const reasonOf = (c) => {
    const said = {
      plug_off: () => `Its plug is off (${c.entity})`,
      plug_power: () => `Its plug draws under ${c.watts} W for ${c.minutes} min (${c.entity})`,
      times: () => (c.on_duty ? `Outside ${c.start} to ${c.end}` : `Between ${c.start} and ${c.end}`),
      dates: () => `Between ${c.start} and ${c.end}`,
      sun_down: () => (c.below === undefined ? "The sun is down" : `The sun is below ${c.below}°`),
      entity: () => `${c.entity} is ${(c.states || [c.state]).join(" / ")}`,
      number: () => `${c.entity} is ${c.below === undefined ? "over" : "under"} ${c.below ?? c.above} for ${c.minutes ?? 5} min`,
      idle: () => `${c.entity} was not used for ${c.hours} h`,
      follows: () => `${THINGS[c.device]?.[0]} is off duty`,
      away: () => (c.person ? `${states[c.person]?.attributes.friendly_name} is away` : "Nobody is home"),
      calendar: () => `During an event of ${states[c.entity]?.attributes.friendly_name}`,
    }[c.rule]?.() ?? "";
    return c.negate && said ? `Not: ${said}` : said;
  };

  /** What a whole rule says now: whether it holds, and why. `each` has the answer of every condition, for "Why?". */
  const saysOf = (id, rule) => {
    const { join, items, unless } = partsOf(rule);
    const ask = (c) => {
      // These two read the open editor, or an entity this house does not have.
      if (c.rule === "manual" || c.rule === "switch") return { c, off: false };
      const { off, wait } = judge._holds(c, id);
      return { c, off: off === true && !wait };
    };
    const joined = (how, answers) => {
      const off = how === "and" ? answers.every((one) => one.off) : answers.some((one) => one.off);
      const those = answers.filter((one) => one.off);
      return { off, reasons: off ? (how === "and" ? those : those.slice(0, 1)).flatMap((one) => one.reasons || [reasonOf(one.c)]) : [] };
    };
    const each = items.map((item) => ({ join: item.join, answers: item.conditions.map(ask) }));
    const never = unless.map(ask);
    const { off, reasons } = joined(join, each.map((item) => joined(item.join, item.answers)));
    return { off: off && !never.some((one) => one.off), reason: reasons.filter(Boolean).join(" and "), join, each, never };
  };

  /** A device went off duty or came back: the log, its past, and its integration. */
  const turn = (id, rule, off, reason) => {
    const state = about(id), at = now();
    if (off === state.off) {
      if (off) state.reason = reason;
      return;
    }
    Object.assign(state, { off, reason: off ? reason : "", since: at });
    if (off) state.past.push({ start: at, end: null, kind: OFF, reason });
    else if (state.past.length) state.past.at(-1).end = at;
    if (rule.mark_only) line(id, off ? "off_duty" : "on_duty", off ? reason : "Rule no longer applies");
    else if (off) {
      Object.assign(state, { unloaded: true, setup: null });
      line(id, "unloaded", reason);
    } else {
      line(id, "on_duty", state.wake ? "Woken by hand" : "Rule no longer applies");
      if (state.unloaded) state.setup = at + delayOf(rule);
    }
  };

  const judgeRule = (id, rule) => {
    const state = about(id), at = now();
    const says = saysOf(id, rule);
    const override = overrides.get(id);
    if (override?.until && dayText(at) > override.until) overrides.delete(id);
    state.planned = state.planned.filter((one) => one.until > at);
    const planned = state.planned.find((one) => one.start <= at);
    const mode = kept.modes.find((one) => modesOn.has(one.id) && one.devices.includes(id));
    // Its minutes, before the rule counts. What had it off duty already does not wait again.
    let { off, reason } = says;
    const minutes = rule.wait_else ?? rule.wait ?? 0;
    state.held = off ? state.held || at : null;
    state.waiting = off && minutes && !state.off && !state.skip && at < state.held + minutes * MINUTE ? { until: state.held + minutes * MINUTE, reason } : null;
    if (!off) state.skip = false;
    if (state.waiting) off = false;
    if (mode) [off, reason] = [mode.does === "off_duty", mode.does === "off_duty" ? `The mode ${mode.name} is on` : ""];
    if (planned) [off, reason] = [true, `Planned until ${dayText(planned.until)}, ${clockText(planned.until)}`];
    const hand = overrides.get(id);
    if (hand) [off, reason] = [true, hand.holiday ? `On holiday${hand.until ? ` until ${hand.until}` : ""}` : hand.until_seen ? "Set by hand until it is seen again" : `Set by hand${hand.until ? ` until ${hand.until}` : ""}`];
    // A wake goes before all of that, until its time is up or its rule says something else.
    if (state.wake && (state.wake.until ? at >= state.wake.until : says.off !== state.wake.base)) state.wake = null;
    if (state.wake) off = false;
    state.mode = mode && !hand ? mode.id : null;
    state.hand = Boolean(hand || planned);
    state.paused = Boolean(pause && off && !rule.mark_only);
    state.pausedReason = state.paused ? reason : "";
    if (pause) off = false;
    if (rule.trial_until) {
      state.trial ||= { count: 0, seconds: 0, since: at, off: false };
      if (off && !state.trial.off) line(id, "trial_off", reason);
      if (!off && state.trial.off) line(id, "trial_on");
      if (off && !state.trial.off) state.trial.count++;
      state.trial.off = off;
      off = false;
    } else state.trial = null;
    turn(id, rule, off, reason);
    if (state.setup && at >= state.setup) {
      Object.assign(state, { unloaded: false, setup: null });
      line(id, "set_up", "Back on duty");
    }
  };

  /** A device that must stay on. An alert comes at once here, and not after the minutes of the settings. */
  const watch = (id, rule) => {
    const state = about(id), at = now();
    if (state.off) turn(id, rule, false, "");
    if (state.work?.until && at >= state.work.until) endWork(id, "The time is up");
    const gone = state.work ? "" : rule.entity && states[rule.entity]?.state === "off" ? "switched_off" : "";
    if (gone === state.bad) return;
    if (gone) {
      state.past.push({ start: at, end: null, kind: BAD, what: gone, note: "" });
      line(id, gone, "It was switched off");
      if (ready) say(`This is a demo, so the alert is there at once. In your own house it comes after ${more.missing_minutes} minutes, and on your phone.`);
    } else {
      const last = state.past.at(-1);
      if (last && last.end === null) last.end = at;
      line(id, state.work ? "alert_ended" : "found", state.work ? "Working on it" : "Back online");
    }
    Object.assign(state, { bad: gone, since: at, seen: {} });
  };
  const endWork = (id, reason) => {
    const state = about(id);
    if (!state.work) return;
    state.work = null;
    if (state.past.at(-1)?.end === null) state.past.at(-1).end = now();
    line(id, "maintenance_ended", reason);
  };

  let shown = "", ready = false, statesWere = "";
  /** Look at every device again, and tell the panel when something is another now. A device that follows another one takes a second look. */
  const pass = () => {
    const at = now(), dark = at < atClock(at, "06:20") || at >= atClock(at, "19:45");
    if ((states["sun.sun"].state === "below_horizon") !== dark) setState("sun.sun", dark ? "below_horizon" : "above_horizon", { elevation: dark ? -15 : 20 });
    for (let look = 0; look < 4; look++) {
      const before = JSON.stringify([...known.values()].map((state) => state.off));
      judge._hass = hassNow();
      const list = watched();
      judge._data = { public_holidays: more.public_holidays, devices: [...list].map(([id, { rule }]) => ({ id, name: THINGS[id][0], rule, off_duty: about(id).off, reason: about(id).reason, by_hand: false })) };
      for (const [id, { rule }] of list) (isMust(rule) ? watch : judgeRule)(id, rule);
      if (before === JSON.stringify([...known.values()].map((state) => state.off))) break;
    }
    if (log.length > LOG_SIZE) log.splice(0, log.length - LOG_SIZE);
    const seen = JSON.stringify(hassNow().states);
    const text = JSON.stringify(snapshot());
    if (text === shown && seen === statesWere) return;
    const moved = seen !== statesWere;
    [shown, statesWere] = [text, seen];
    changed(moved);
    for (const tell of listeners) tell();
  };
  const setState = (id, state, attributes = {}) => {
    const at = iso(now());
    states[id] = { ...states[id], state, attributes: { ...states[id].attributes, ...attributes }, last_changed: at, last_updated: at };
  };

  /* ---------------------------------------------------------------- what the panel shows */

  /** Seconds known, off duty and in alert between two moments. */
  const share = (id, from, to) => {
    // By the minute: with every second the panel would get another answer each time.
    const end = Math.min(to, now() - (now() % MINUTE)), start = Math.max(from, about(id).from);
    const found = [Math.max(0, (end - start) / 1000), 0, 0];
    if (end <= start) return null;
    for (const one of about(id).past) {
      const part = (Math.min(one.end ?? end, end) - Math.max(one.start, start)) / 1000;
      if (part > 0) found[one.kind - 1] += part;
    }
    return found.map(Math.round);
  };
  const percent = ([time, , down]) => (time < 3600 ? null : down ? Math.min(99.99, Math.round((10000 * (time - down)) / time) / 100) : 100);
  const outages = (id, from, to = Infinity) => about(id).past.filter((one) => one.kind === BAD && one.start >= from && one.start < to);
  const uptime = (id) => {
    const at = now(), of = (days) => share(id, midnight(at, 1 - days), at) || [0, 0, 0];
    return {
      percent: percent(of(30)), days_7: percent(of(7)), outages_30: outages(id, midnight(at, -29)).length, outages_7: outages(id, midnight(at, -6)).length, downtime_30: of(30)[2], maintenance_30: of(30)[1],
      since: dayText(about(id).from), today: dayText(at),
      days: Array.from({ length: 30 }, (_, n) => ((day) => ((s) => s && [s[2], s[0] - s[1], outages(id, day, midnight(day, 1)).length, s[1]])(share(id, day, midnight(day, 1))))(midnight(at, n - 29))),
    };
  };
  const months = (id) => {
    const rows = [], at = now(), first = about(id).from;
    for (let day = new Date(new Date(at).getFullYear(), new Date(at).getMonth(), 1); ; day = new Date(day.getFullYear(), day.getMonth() - 1, 1)) {
      const next = new Date(day.getFullYear(), day.getMonth() + 1, 1).getTime(), found = share(id, day.getTime(), next) || [0, 0, 0];
      if (next <= first) break;
      rows.push({ month: dayText(day).slice(0, 7), percent: percent(found), down: found[2], outages: outages(id, day.getTime(), next).length, work: found[1], unwatched: 0 });
    }
    const all = share(id, first, at) || [0, 0, 0];
    return { since: iso(first), months: rows, totals: [{ percent: percent(all), down: all[2], outages: outages(id, 0).length, work: all[1], unwatched: 0 }] };
  };
  const outageShown = (one) => ({ start: iso(one.start), kind: one.what, end: iso(one.end), lost: false, note: one.note });
  const diary = (id) => {
    const all = outages(id, 0), last = all.at(-1), current = last?.end === null ? last : null;
    const noted = current && all.findLast((one) => one.note && one !== current);
    const brief = (one) => (one ? { start: iso(one.start), note: one.note } : null);
    return { count: all.length, now: brief(current), last: brief(noted) };
  };

  const deviceShown = (id, { rule, from }) => {
    const state = about(id), must = isMust(rule), bad = state.bad;
    return {
      ...PLAIN, id, name: THINGS[id][0], rule, from, integration: THINGS[id][2],
      off_duty: state.off, by_hand: Boolean(state.hand), mode: state.mode ?? null, reason: state.reason, since: iso(state.since),
      planned: state.planned.map((one) => ({ start: iso(one.start), until: iso(one.until) })),
      woken: Boolean(state.wake), woken_until: iso(state.wake?.until),
      held_since: state.waiting ? iso(state.held) : null, waiting_until: iso(state.waiting?.until), waiting_reason: state.waiting?.reason || "",
      unloaded: state.unloaded, setup_at: iso(state.setup), note: state.off && rule.mark_only ? "Marked only, integration stays loaded" : "",
      paused_off: Boolean(state.paused), paused_reason: state.pausedReason || "",
      missing: bad === "missing", unavailable_since: bad === "missing" ? iso(state.since) : null, switched_off: bad === "switched_off", off_since: bad === "switched_off" ? iso(state.since) : null,
      battery_low: id === "leak" && must && !state.work && rule.battery_below > 14, battery: id === "leak" && must ? 14 : null, seen: state.seen,
      maintenance: state.work ? { since: iso(state.work.since), until: iso(state.work.until), reminded: false, until_back: false } : null,
      trial: state.trial ? { until: iso(Date.parse(rule.trial_until)), over: now() >= Date.parse(rule.trial_until), count: state.trial.count, seconds: 0, real: 0, unfit: 0, periods: [], since: iso(state.trial.since) } : null,
      uptime: must ? uptime(id) : null, diary: must ? diary(id) : null, lent: overrides.get(id)?.lent || null,
    };
  };

  /** How often Home Assistant would have tried: 5 seconds, 10, 20 and so on, up to every 10 minutes. As in figures.py. */
  const tries = (seconds) => {
    let count = 0;
    for (let wait = 5; wait < 600; wait *= 2, count++) {
      if (seconds < wait) return count;
      seconds -= wait;
    }
    return count + Math.floor(seconds / 600);
  };
  const energy = () => {
    const at = now(), first = new Date(new Date(at).getFullYear(), new Date(at).getMonth(), 1).getTime(), list = watched();
    const found = Object.entries(STANDBY).filter(([id]) => list.has(id) && !isMust(list.get(id).rule)).map(([id, watts]) => ((hours) => ({ id, kwh: Math.round(hours * watts) / 1000, hours: Math.round(hours * 10) / 10, watts, low: watts, off: 0, counted: true }))(share(id, first, at)[1] / 3600));
    return { month: dayText(at).slice(0, 7), since: null, at: iso(begun), kwh: Math.round(found.reduce((sum, one) => sum + one.kwh, 0) * 1000) / 1000, price: more.energy.price || null, currency: "EUR", devices: found.filter((one) => one.kwh), none: [...list.keys()].filter((id) => !(id in STANDBY) && !isMust(list.get(id).rule)).map((id) => ({ id, why: "no_meter" })) };
  };

  const items = () => (more.suggestions.enabled ? offered.filter((one) => !ignored.has(one.id) && !watched().has(one.id)).map(({ rule, ...one }) => ({ ...one, name: THINGS[one.id][0], integration: THINGS[one.id][2], retrying: false })) : []);

  const snapshot = () => {
    const at = now(), list = watched();
    const lines = log.filter((one) => Date.parse(one.at) >= at - 7 * DAY).map((one) => one.action);
    const count = (action) => lines.filter((one) => one === action).length;
    const settings = Object.fromEntries(Object.keys(SETTINGS).map((key) => [key, more[key]]));
    const onHoliday = [...overrides].filter(([, one]) => one.holiday);
    const today = midnight(at);
    const unloadedToday = [...list.keys()].flatMap((id) => about(id).past).filter((one) => one.kind === OFF && (one.end ?? at) > today);
    return {
      ...settings, role: "admin", devices: [...list].map(([id, one]) => deviceShown(id, one)),
      notify_targets: [{ id: "notify.demo_phone", name: "Alex's phone (invented)" }, { id: "notify.demo_tablet", name: "Kitchen tablet (invented)" }], tests: {}, summary_next: null, causes: [],
      never_unload: ["mqtt", "zha", "zwave_js"], week: { unloaded: count("unloaded"), set_up: count("set_up"), failed: 0, cut_at: null },
      figures: { tries: unloadedToday.reduce((sum, one) => sum + tries(((one.end ?? at - (at % MINUTE)) - one.start) / 1000) - (one.start < today ? tries((today - one.start) / 1000) : 0), 0), unloaded: count("unloaded"), set_up: count("set_up"), since: null },
      energy: energy(), log_size: LOG_SIZE, guide,
      suggestions: { enabled: more.suggestions.enabled, at: iso(looked), ignored: ignored.size, items: items(), causes: [], new: [], noisy: [], tidy: [], tidy_ignored: 0 },
      groups: kept.groups.map(({ kind, id, rule }) => ({ kind, id, name: AREAS[id], rule, health: [], devices: [...list].filter(([, one]) => one.from?.id === id).map(([member]) => member), earlier: 0 })),
      saved_conditions: kept.saved,
      pause: { on: Boolean(pause), until: iso(pause?.until), count: pause ? [...list.keys()].filter((id) => about(id).paused).length : 0, entity: "switch.off_duty_paused" },
      holiday: { devices: onHoliday.map(([id]) => id), until: onHoliday[0]?.[1].until ?? null, chosen },
      modes: kept.modes.map(({ id, name, icon, does, devices: members }) => ({ id, name, icon, does, entity: `switch.off_duty_mode_${id}`, on: modesOn.has(id), since: iso(modesOn.get(id)), devices: members.filter((one) => list.has(one) && !isMust(list.get(one).rule)) })),
      holiday_auto: more.holiday_auto, public_holidays: more.public_holidays, internet: more.internet, watchdog: { host: "" }, houses: [],
    };
  };

  /* ---------------------------------------------------------------- the answers */

  const need = (id) => watched().get(id) || refuse("That device has no rule", "not_found");
  const all = (ids) => [ids].flat().map((id) => (need(id), id));
  const save = (change, { undo = false } = {}) => {
    let key = null;
    if (undo) undos.set((key = `undo${undos.size + 1}`), { kept, overrides: new Map(overrides), pasts: new Map([...known].map(([id, state]) => [id, state.past])) });
    kept = { ...structuredClone(kept), ...change };
    // What is not watched any more stops: a new rule begins anew.
    const list = watched();
    for (const id of [...known.keys()]) if (!list.has(id)) (known.delete(id), overrides.delete(id));
    pass();
    return key;
  };
  const setRules = (rules, options) => {
    for (const [id, rule] of Object.entries(rules)) {
      const old = watched().get(id)?.rule;
      line(id, old ? "rule_changed" : "rule_added");
      // Another kind of rule: what was set by hand ends.
      if (old && old.rule !== rule.rule) (overrides.delete(id), (about(id).wake = null));
      if (about(id).trial && !rule.trial_until) about(id).trial = null;
    }
    return save({ rules: { ...kept.rules, ...rules } }, options);
  };
  const without = (object, keys) => Object.fromEntries(Object.entries(object).filter(([key]) => !keys.includes(key)));
  /** When a time of a wake, a pause or work is over: after some minutes, or at the next time the clock says that. */
  const endOf = ({ minutes, until_time: clock }) => {
    if (minutes) return now() + minutes * MINUTE;
    if (!clock) return null;
    const today = atClock(now(), clock);
    return today > now() ? today : atClock(midnight(now(), 1), clock);
  };
  const checkRule = (rule) => {
    if (everything(rule).some((c) => ["template", "no_answer", "room", "gone"].includes(c.rule))) refuse(inDemo("this kind of rule needs a real house. Choose a plug, a time, dates, an entity or a person."));
  };
  const usesSaved = (rule, id) => JSON.stringify(rule).includes(`"saved":${JSON.stringify(id)}`);
  const fill = (rule, id, condition) => JSON.parse(JSON.stringify(rule), (_, value) => (value?.rule === "saved" && value.saved === id ? { ...value, condition } : value));
  const withSaved = (rule) => kept.saved.reduce((made, one) => fill(made, one.id, one.condition), rule);

  const preview = (rule) => {
    const at = now(), dated = rule.rule === "dates", days = dated ? 372 : 9, today = midnight(at);
    const spans = spansOf(rule, today, midnight(at, days));
    if (!spans) return null;
    const next = spans.find(([, end]) => end > at);
    const [from, to] = next || [];
    const ends = to && to < midnight(at, days) ? to : null;
    const tomorrow = midnight(at, 1);
    const quiet = rule.days && !rule.on_duty ? ["mon", "tue", "wed", "thu", "fri", "sat", "sun"].filter((day) => !rule.days.includes(day)) : [];
    return {
      now: iso(at), days, unknown: [], off_now: Boolean(next && from <= at), off_at: next ? iso(Math.max(from, at)) : null, off_days: next ? daysBetween(at, Math.max(from, at)) : null, off_how: "exact",
      on_at: iso(ends), on_days: ends ? daysBetween(at, ends) : null, on_how: "exact", wait: 0, quiet,
      day: { start: iso(today), end: iso(tomorrow), sure: spans.filter(([start]) => start < tomorrow).map(([start, end]) => [iso(Math.max(start, today)), iso(Math.min(end, tomorrow))]), could: [] },
    };
  };

  /** What is going to change in the next 7 days. Only what the tables above know for sure. */
  const coming = () => {
    const at = now(), end = at + 7 * DAY, found = new Map();
    const add = (id, kind, when, until = null) => {
      if (!when || when <= at || when >= end) return;
      const key = `${kind}${when}${until}`;
      if (!found.has(key)) found.set(key, { at: iso(when), days: daysBetween(at, when), kind, ...(until ? { until: iso(until) } : {}), devices: [] });
      found.get(key).devices.push(id);
    };
    for (const [id, { rule }] of watched()) {
      const state = about(id), hand = overrides.get(id);
      if (state.work) add(id, "watched", state.work.until);
      for (const one of state.planned) add(id, "planned", one.start, one.until);
      if (hand?.holiday && hand.until) add(id, "holiday", midnight(Date.parse(`${hand.until}T12:00`), 1));
      if (isMust(rule) || state.hand || state.wake || state.mode || state.planned.length || pause || rule.trial_until) continue;
      const spans = spansOf(rule, at, end) || [];
      const [now_, next] = spans[0]?.[0] <= at ? spans : [null, spans[0]];
      if (now_) add(id, "on", now_[1]);
      if (next) add(id, "off", next[0]);
      if (next && !now_) add(id, "on", next[1]);
    }
    const lines = [...found.values()].sort((a, b) => a.at.localeCompare(b.at)).slice(0, 8);
    return { lines, again: Math.max(30, Math.min(3600, lines[0] ? Math.round((Date.parse(lines[0].at) - at) / 1000) + 2 : 3600)) };
  };

  const timeline = () => {
    const at = now(), start = midnight(at, -6), end = midnight(at, 1), from = (moment) => Math.floor((moment - start) / 1000);
    const bars = [...watched()].map(([id, { rule }]) => {
      const segs = about(id).from > start ? [[0, 0], [from(about(id).from), ON]] : [[0, ON]];
      const add = (moment, kind) => (segs.at(-1)[0] >= from(moment) ? (segs[segs.length - 1] = [Math.max(0, from(moment)), kind]) : segs.push([from(moment), kind]));
      const those = about(id).past.filter((one) => (one.end ?? at) > start);
      for (const one of those) {
        add(Math.max(one.start, start), one.kind);
        if (one.end !== null) add(one.end, ON);
      }
      const [known, off, bad] = share(id, start, at) || [0, 0, 0];
      const spans = !isMust(rule) && spansOf(rule, start, end);
      const planned = about(id).planned.filter((one) => one.start < end);
      return {
        id, segs, known, off, bad, periods: those.filter((one) => one.kind === OFF).length, faults: those.filter((one) => one.kind === BAD).length,
        ...(planned.length ? { planned: planned.map((one) => [one.start, one.until].map((moment) => from(Math.min(moment, end)))) } : {}),
        ...(spans ? { hours: spans.map((span) => span.map((moment) => Math.max(0, from(Math.min(moment, end))))) } : {}),
      };
    });
    return { start: start / 1000, now: from(at), days: Array.from({ length: 8 }, (_, day) => from(midnight(start, day))), most: 96, devices: bars, recorder: true, keep_days: 10 };
  };
  const longBars = (span) => {
    const at = now(), [count, step] = span === "year" ? [53, 7] : [30, 1];
    const first = span === "year" ? midnight(at, -((new Date(at).getDay() + 6) % 7) - 52 * 7) : midnight(at, -29);
    const edges = Array.from({ length: count + 1 }, (_, n) => midnight(first, n * step)), since = dayText(midnight(begun, -DAYS_KNOWN));
    return {
      span, today: dayText(at), since, columns: edges.slice(0, -1).map((day, n) => [dayText(day), Math.round((edges[n + 1] - day) / 1000)]),
      devices: [...watched().keys()].map((id) => ((whole) => ({ id, from: dayText(about(id).from), known: whole[0], off: whole[1], bad: whole[2], bars: edges.slice(0, -1).map((day, n) => share(id, day, edges[n + 1])) }))(share(id, first, at) || [0, 0, 0])),
    };
  };

  const deviceInfo = (id, m) => {
    const list = watched(), [, , integration, shows] = THINGS[id] || ["", "", "", ""];
    const own = Object.values(entities).filter((e) => e.device_id === id).map((e) => e.entity_id);
    const night = sun(midnight(now(), -2), 5);
    return {
      judged: own, not_judged: [], integration, title: THINGS[id]?.[0] || "", devices: id ? 1 : 0, others: [], never_unloaded: id === "leak", twins: [], known: {}, can_be_first: [...list.keys()].filter((other) => other !== id && !isMust(list.get(other).rule)),
      host: null, wake_lan: false, visits: { cloud: false, updates: false, not_yet: [], read: false }, rooms: [], reached: [], tracker: null, battery: id === "leak" ? { level: 14, low: null } : null,
      last_heard: shows ? iso(now() - 2 * MINUTE) : null, quiet_problem: null, signal: { sensors: [], problem: "no_signal" }, automations: [], sun: { sunsets: night.sunsets.map(iso), sunrises: night.sunrises.map(iso) },
      calendars: Object.fromEntries((m.calendars || []).map((calendar) => [calendar, []])), pings: Object.fromEntries((m.hosts || []).map((host) => [host, { answers: null, problem: "ping_failed", since: null }])),
      templates: Object.fromEntries((m.templates || []).map((text) => [text, { true: null, result: null, plain: true, error: inDemo("it does not work out templates."), refused: "", about: "", count: 0, entities: [], domains: [], time: false, unseen: [] }])),
      others_now: {}, plugs: Object.fromEntries((m.plugs || []).map((plug) => [plug, ""])), ai: null,
    };
  };

  const why = (id) => {
    const one = watched().get(id);
    if (!one || isMust(one.rule)) return null;
    const state = about(id), says = saysOf(id, one.rule), hand = overrides.get(id);
    const said = ({ c, off }) => ({
      rule: ((rule) => without(rule, ["join", "second", "boot_delay", "wait", "note"]))(c), off, how: "answered", since: null, counts_until: null, problem: null, next: null,
      now: c.entity ? { entity: c.entity, state: judge._hass.states[c.entity]?.state ?? null } : c.rule === "follows" ? { device: c.device, off_duty: about(c.device).off, reason: about(c.device).reason } : null,
    });
    const besides = [
      state.wake && { key: "woken", until: iso(state.wake.until) },
      hand && { key: hand.holiday ? "holiday" : "hand", reason: state.reason || "Set by hand" },
      state.mode && { key: "mode", name: kept.modes.find((mode) => mode.id === state.mode)?.name },
      state.waiting && { key: "wait", reason: state.waiting.reason, since: iso(state.held), until: iso(state.waiting.until) },
      state.setup && { key: "starts", tries: 0, at: iso(state.setup) },
    ].filter(Boolean);
    return { off_duty: state.off, since: iso(state.since), holds: says.off, join: says.join, items: says.each.map((item) => ({ join: item.join, conditions: item.answers.map(said) })), unless: says.never.map(said), needs: null, besides };
  };

  const groupChoices = () => {
    const list = watched();
    return Object.entries(AREAS).map(([area, name]) => {
      const those = Object.keys(THINGS).filter((id) => devices[id].area_id === area);
      const own = those.filter((id) => id in kept.rules);
      return { kind: "area", id: area, name, devices: those.filter((id) => !own.includes(id)).map((id) => ({ id, name: THINGS[id][0] })), left_out: own.filter((id) => list.has(id)).map((id) => ({ id, name: THINGS[id][0], why: "own_rule" })) };
    });
  };

  const leaving = () => {
    const found = [], list = watched();
    if (pause && !pause.until) found.push({ key: "paused" });
    if (!more.notify.length) found.push({ key: "nowhere" });
    for (const [id, { rule }] of list) {
      const { bad, work } = about(id);
      if (isMust(rule)) {
        if (work && !work.until) found.push({ key: "work", id });
        else if (bad) found.push({ key: bad, id });
        if (id === "leak" && !work) found.push({ key: "battery_low", id, level: 14 });
      } else if (rule.rule === "plug_off" && states[rule.entity]?.state === "on") found.push({ key: "plug_on", id, entity: rule.entity, needed: [id] });
    }
    return found;
  };

  const actions = {
    set: ({ device_id: ids, until = null, until_seen = false }) => {
      for (const id of all(ids)) (overrides.set(id, { until, until_seen }), (about(id).wake = null));
    },
    clear: ({ device_id: ids }) => {
      for (const id of all(ids)) (overrides.delete(id), Object.assign(about(id), { wake: null, planned: about(id).planned.filter((one) => one.start > now()) }));
    },
    wake: (m) => {
      for (const id of all(m.device_id)) {
        const state = about(id);
        // Waking up already: at once.
        if (!state.off && state.setup) state.setup = now();
        else state.wake = { until: endOf(m), base: saysOf(id, need(id).rule).off };
      }
    },
    start_holiday: ({ device_id: ids = [...watched().keys()], until = null }) => {
      for (const [id, one] of [...overrides]) if (one.holiday) overrides.delete(id);
      chosen = [ids].flat().filter((id) => watched().has(id) && !isMust(watched().get(id).rule));
      for (const id of chosen) (overrides.set(id, { until, holiday: true }), (about(id).wake = null));
    },
    end_holiday: () => {
      for (const [id, one] of [...overrides]) if (one.holiday) overrides.delete(id);
    },
  };

  const ANSWERS = {
    ...Object.fromEntries(Object.entries(CANNOT).map(([type, reason]) => [type, () => refuse(inDemo(reason))])),
    "off_duty/log": () => log.toReversed().map((one) => {
      // A line about an outage has its note, as in the diary.
      const outage = ["missing", "switched_off", "found"].includes(one.action) && outages(one.device_id, 0).findLast(({ start }) => start <= Date.parse(one.at));
      return outage ? { ...one, outage: iso(outage.start), outage_note: outage.note } : one;
    }),
    "off_duty/coming": coming,
    "off_duty/timeline": timeline,
    "off_duty/timeline/long": (m) => longBars(m.span),
    "off_duty/uptime/months": (m) => months(m.device_id),
    "off_duty/diary": (m) => outages(m.device_id, 0).map(outageShown).toReversed(),
    "off_duty/diary/pattern": () => null,
    "off_duty/diary/note": (m) => {
      const one = outages(m.device_id, 0).find((outage) => iso(outage.start) === m.outage) || refuse("This outage is not kept any more.", "not_found");
      one.note = m.note.trim();
      return null;
    },
    "off_duty/device": (m) => deviceInfo(m.device_id, m),
    "off_duty/preview": (m) => preview(withSaved(m.rule)),
    "off_duty/groups": groupChoices,
    "off_duty/users": () => USERS,
    "off_duty/leaving": leaving,
    "off_duty/apps": () => ({ apps: null }),
    // Nobody can say: there are no readings of a battery or a signal here.
    "off_duty/battery": () => null,
    "off_duty/signal": () => null,
    "off_duty/rule/set": (m) => {
      const rule = withSaved(m.rule);
      checkRule(rule);
      const copy = without(rule, ["boot_delay", "whole_integration"]);
      setRules({ [m.device_id]: rule, ...Object.fromEntries((m.also || []).map((id) => [id, copy])) });
      if (m.set) actions.set({ device_id: [m.device_id, ...(m.also || [])], ...m.set });
      return null;
    },
    "off_duty/rule/remove": (m) => {
      line(m.device_id, "rule_removed");
      return { undo: save({ rules: without(kept.rules, [m.device_id]) }, { undo: true }) };
    },
    "off_duty/rules/remove": (m) => ({ undo: save({ rules: without(kept.rules, all(m.device_id)) }, { undo: true }), removed: m.device_id.length }),
    "off_duty/rules/boot_delay": (m) => {
      const changes = Object.fromEntries(all(m.device_id).map((id) => [id, { ...without(kept.rules[id], ["boot_delay"]), ...("boot_delay" in m ? { boot_delay: m.boot_delay } : {}) }]));
      save({ rules: { ...kept.rules, ...changes } });
      return { changed: m.device_id.length };
    },
    "off_duty/undo": (m) => {
      const before = undos.get(m.undo) || refuse("It is too late to undo this.", "not_found");
      undos.delete(m.undo);
      overrides.clear();
      for (const [id, one] of before.overrides) overrides.set(id, one);
      kept = before.kept;
      for (const [id] of watched()) if (!known.has(id)) about(id).past = (before.pasts.get(id) || []).map((one) => ({ ...one, end: one.end ?? now() }));
      return null;
    },
    "off_duty/group/set": (m) => {
      const area = m.area || refuse(inDemo("it has no labels, only rooms."));
      const rule = withSaved(m.rule);
      checkRule(rule);
      save({ groups: [...kept.groups.filter((one) => one.id !== area), { kind: "area", id: area, rule }] });
      return null;
    },
    "off_duty/group/remove": (m) => ({ undo: save({ groups: kept.groups.filter((one) => one.id !== m.area) }, { undo: true }) }),
    "off_duty/saved/save": (m) => {
      checkRule(m.condition);
      const id = m.saved || `saved${now()}`;
      const swap = (rule) => fill(rule, id, m.condition);
      save({
        saved: [...kept.saved.filter((one) => one.id !== id), { id, name: m.name, condition: m.condition }],
        rules: Object.fromEntries(Object.entries(kept.rules).map(([device, rule]) => [device, swap(rule)])),
        groups: kept.groups.map((group) => ({ ...group, rule: swap(group.rule) })),
      });
      return { saved: id };
    },
    "off_duty/saved/remove": (m) => {
      const used = Object.keys(kept.rules).filter((id) => usesSaved(kept.rules[id], m.saved)).map((id) => THINGS[id][0]);
      if (used.length || kept.groups.some((group) => usesSaved(group.rule, m.saved))) refuse(`This condition is still used by: ${[...used, ...kept.groups.filter((group) => usesSaved(group.rule, m.saved)).map((group) => AREAS[group.id])].join(", ")}.`);
      return { undo: save({ saved: kept.saved.filter((one) => one.id !== m.saved) }, { undo: true }) };
    },
    "off_duty/mode/save": (m) => {
      if (m.auto) refuse(inDemo("a mode cannot start by itself here."));
      const id = m.mode || `mode${now()}`, made = { id, name: m.name, icon: m.icon, does: m.does, devices: m.devices };
      save({ modes: kept.modes.some((one) => one.id === id) ? kept.modes.map((one) => (one.id === id ? made : one)) : [...kept.modes, made] });
      return { mode: id };
    },
    "off_duty/mode/remove": (m) => {
      modesOn.delete(m.mode);
      return { undo: save({ modes: kept.modes.filter((one) => one.id !== m.mode) }, { undo: true }) };
    },
    "off_duty/mode/turn": (m) => {
      const mode = kept.modes.find((one) => one.id === m.mode) || refuse("There is no such mode any more.", "not_found");
      if (m.on) modesOn.set(m.mode, now());
      else modesOn.delete(m.mode);
      line(null, m.on ? "mode_on" : "mode_off", mode.name);
      return null;
    },
    "off_duty/settings": ({ type, id, holiday_devices: those, ...settings }) => {
      for (const [key, value] of Object.entries(settings)) {
        const [part, name] = ELSEWHERE[key] || [];
        if (part) more[part] = { ...more[part], [name]: value };
        else more[key] = value;
      }
      if (those) chosen = those;
      return null;
    },
    "off_duty/pause": (m) => {
      pause = { until: endOf(m) };
      line(null, "paused", pause.until ? `Until ${clockText(pause.until)}` : "Until you resume");
      return null;
    },
    "off_duty/resume": () => {
      pause = null;
      line(null, "resumed", "By hand");
      return null;
    },
    "off_duty/maintenance/start": (m) => {
      const state = about(m.device_id);
      if (state.past.at(-1)?.end === null) state.past.at(-1).end = now();
      Object.assign(state, { work: { since: now(), until: endOf(m) }, bad: "", seen: {} });
      state.past.push({ start: now(), end: null, kind: OFF, reason: "" });
      line(m.device_id, "maintenance_started", state.work.until ? `Until ${clockText(state.work.until)}` : "Until you say it is done");
      return null;
    },
    "off_duty/maintenance/end": (m) => (endWork(m.device_id, "By hand"), null),
    "off_duty/lend": (m) => {
      for (const id of all(m.device_id)) overrides.set(id, { until: null, lent: { to: m.to || "", back: m.back, since: overrides.get(id)?.lent?.since || iso(now()), due: m.back <= dayText(now()) } });
      return null;
    },
    "off_duty/plan": (m) => {
      const [start, until] = [m.start, m.until].map((text) => Date.parse(text));
      if (!(until > now())) refuse("That time is over already.");
      if (!(until > start)) refuse("It has to end after it starts.");
      for (const id of all(m.device_id)) about(id).planned = [...about(id).planned, { start, until }].sort((a, b) => a.start - b.start);
      return null;
    },
    "off_duty/plan/cancel": (m) => {
      about(m.device_id).planned = about(m.device_id).planned.filter((one) => one.start !== Date.parse(m.start));
      return null;
    },
    "off_duty/wait/skip": (m) => ((about(m.device_id).skip = true), null),
    "off_duty/try/now": () => null,
    "off_duty/season_done": () => null,
    "off_duty/charged": () => null,
    "off_duty/seen": (m) => {
      if (m.device_id) for (const kind of m.alerts) about(m.device_id).seen = { ...about(m.device_id).seen, [kind]: iso(now()) };
      if (m.device_id) line(m.device_id, "seen", "By hand");
      return null;
    },
    "off_duty/trial/end": (m) => {
      const { rule } = need(m.device_id);
      line(m.device_id, "trial_real", "From now on its integration is unloaded");
      about(m.device_id).trial = null;
      if (m.device_id in kept.rules) save({ rules: { ...kept.rules, [m.device_id]: without(rule, ["trial_until"]) } });
      else save({ groups: kept.groups.map((one) => (one.id === devices[m.device_id].area_id ? { ...one, rule: without(one.rule, ["trial_until"]) } : one)) });
      return null;
    },
    "off_duty/suggestions/scan": () => ((looked = now()), { found: items().length }),
    "off_duty/suggestions/reset": () => (ignored.clear(), (looked = now()), { found: items().length }),
    "off_duty/suggestions/ignore": (m) => (ignored.add(m.device_id), null),
    "off_duty/suggestions/none": () => null,
    "off_duty/suggestions/keep": () => null,
    "off_duty/suggestions/forgotten": () => null,
    "off_duty/suggestions/watch": (m) => (setRules(Object.fromEntries(m.device_id.map((id) => [id, { rule: "must_stay_on" }]))), { watched: m.device_id.length }),
    "off_duty/suggestions/accept": (m) => (setRules(Object.fromEntries(m.device_id.map((id) => [id, offered.find((one) => one.id === id).rule]))), { accepted: m.device_id.length }),
    "off_duty/guide/seen": () => ((guide = false), null),
    "frontend/set_user_data": (m) => {
      layout = m.value;
      for (const tell of layouts) tell();
      return null;
    },
  };

  const listeners = new Set(), layouts = new Set();
  const FOLLOWED = {
    "off_duty/subscribe": (cb) => [listeners, () => cb(structuredClone(snapshot()))],
    "off_duty/why": (cb, m) => [listeners, () => cb(structuredClone(why(m.device_id)))],
    "off_duty/ask/subscribe": (cb) => [listeners, () => cb({ ask: false, devices: {} })],
    "frontend/subscribe_user_data": (cb) => [layouts, () => cb({ value: layout })],
  };

  async function callWS(m) {
    if (!(m.type in ANSWERS)) refuse(inDemo("it does not know this."), "unknown_command");
    if (m.type in CANNOT && m.type === "network/url") say(inDemo(CANNOT[m.type]));
    const answer = ANSWERS[m.type](structuredClone(m));
    pass();
    return structuredClone(answer ?? null);
  }
  async function callService(domain, service, data = {}) {
    if (domain === "homeassistant" && service === "turn_on") setState(data.entity_id, "on");
    else (actions[service] || (() => refuse(inDemo("it does not know this."))))(data);
    pass();
  }
  async function subscribeMessage(cb, m) {
    if (!(m.type in FOLLOWED)) refuse(inDemo("it does not know this."), "unknown_command");
    const [set, tell] = FOLLOWED[m.type](cb, m);
    set.add(tell);
    tell();
    return () => set.delete(tell);
  }

  // The past, and the log of the last days that comes with it.
  for (const id of Object.keys(RULES)) {
    const state = about(id);
    state.past = pastOf(id, begun);
    const last = state.past.at(-1);
    if (last?.end === null) Object.assign(state, last.kind === OFF ? { off: true, unloaded: true, reason: last.reason, since: last.start } : { bad: last.what, since: last.start });
    for (const one of state.past.filter((period) => (period.end ?? begun) > begun - 8 * DAY)) {
      if (one.start > begun - 8 * DAY) line(id, one.kind === OFF ? "unloaded" : one.what, one.kind === OFF ? one.reason : one.what === "missing" ? "Unavailable for 5 min" : "It was switched off", one.start);
      if (one.end === null) continue;
      line(id, one.kind === OFF ? "on_duty" : "found", one.kind === OFF ? "Rule no longer applies" : "Back online", one.end);
      if (one.kind === OFF) line(id, "set_up", "Back on duty", one.end + SETTINGS.boot_delay * 1000);
    }
  }
  states["switch.tv_plug"].last_changed = states["switch.tv_plug"].last_updated = iso(about("tv").since);
  log.sort((a, b) => a.at.localeCompare(b.at));
  pass();
  ready = true;

  return {
    get hass() {
      return hassNow();
    },
    set language(value) {
      language = value;
    },
    /** Every command it knows, for the test. */
    commands: [...Object.keys(ANSWERS), ...Object.keys(FOLLOWED)],
    actions: Object.keys(actions),
    snapshot,
    isOn: (id) => ["on", "home"].includes(states[id].state),
    flip: (id) => {
      const on = ["on", "home"].includes(states[id].state);
      setState(id, id.startsWith("person.") ? (on ? "not_home" : "home") : on ? "off" : "on");
      if (id === "person.alex" && on) say("Nobody is home now. The games console goes off duty after a minute.");
      pass();
    },
    tick: () => {
      if (pause?.until && now() >= pause.until) {
        pause = null;
        line(null, "resumed", "The time is up");
      }
      pass();
    },
  };
};
