/*
 * The bars of the timeline: 7 days, 30 days or a year for each device. The panel and the dashboard card
 * off-duty-timeline-card both draw them with this file, and load it when they first need it.
 *
 * It knows nothing of either: `say` brings what differs. The texts and formats of the user (t, tn, esc, lower,
 * language, zone, duration, dayAt), what a device is called and whether it must stay on (name, must), the
 * attributes of the button with its name (press), and its rule in words (rule). Without `rule` the bars are drawn
 * without the hours of the rules, as on the card.
 *
 * The colours are variables of whoever shows it: --line, --accent, --chip, --bad and --muted.
 */

/* The first three lines are in the panel too, which draws other bars with them. */
export const STYLE = `
.lanes { display: grid; gap: 2px; } .lanes > span { overflow-wrap: anywhere; } .lanes .ax { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 11px; }
.lane { position: relative; height: 14px; margin-bottom: 6px; border-radius: 4px; overflow: hidden; background: var(--chip); }
.lane i, .lane u { position: absolute; inset-block: 0; } .lane u { border-inline-start: 1px solid color-mix(in srgb, var(--muted) 30%, transparent); }
/* The timeline: a bar per device over the last 7 days. An empty bar is time nobody knows about. */
.tl { container-type: inline-size; padding: 0 16px 8px; font-size: 13px; } .tl .lanes { grid-template-columns: minmax(0, 220px) minmax(0, 1fr); column-gap: 12px; align-items: start; }
.tl .ax { gap: 0; justify-content: flex-start; } .tl .ax span { min-width: 0; overflow: hidden; white-space: nowrap; }
.tl .who { min-width: 0; } .tl .who button { max-width: 100%; padding: 0; border: 0; background: none; font-size: 14px; text-align: start; overflow-wrap: anywhere; cursor: pointer; }
.tl .who small, .tl .its { display: block; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; } .tl .its { margin-bottom: 6px; }
.lane.week { background: none; box-shadow: inset 0 0 0 1px var(--line); } .lane.week i { min-width: 0; }
.lane.week i.k1, .tlkey i.k1 { background: color-mix(in srgb, var(--accent) 55%, transparent); } .lane.week i.k2, .tlkey i.k2 { background: var(--chip); }
.lane.week i.k3, .tlkey i.k3 { min-width: 2px; background: var(--bad); z-index: 1; } .lane.week u { z-index: 2; }
/* 30 days or a year: a column for each day or week. */
.lane.week.long { height: 40px; } .long svg { position: absolute; inset: 0; width: 100%; height: 100%; } .long svg:dir(rtl) { transform: scaleX(-1); }
.long .k1 { fill: color-mix(in srgb, var(--accent) 55%, transparent); } .long .k2 { fill: var(--chip); } .long .k3 { fill: var(--bad); }
.lane.hrs i, .tlkey i.hrs { background: repeating-linear-gradient(135deg, var(--muted) 0 2px, transparent 2px 6px); }
.lane.hrs i.once, .tlkey i.once { background: var(--accent); }
.tlkey { display: flex; flex-wrap: wrap; gap: 6px 16px; padding: 4px 16px 12px; color: var(--muted); font-size: 12px; } .tlkey span { display: inline-flex; gap: 6px; align-items: center; }
.tlkey i { flex: none; width: 14px; height: 10px; border-radius: 3px; } .tlkey i.k0 { box-shadow: inset 0 0 0 1px var(--line); }
.tlnote { margin: 0; padding: 0 16px 12px; color: var(--muted); overflow-wrap: anywhere; }
@container (max-width: 640px) { .tl .lanes { grid-template-columns: minmax(0, 1fr); } .tl .lanes > span:empty { display: none; } .tl .who { margin-top: 12px; } .tl .who ~ .ax { display: none; } }
`;

const byDevice = (tl) => new Map((Array.isArray(tl.devices) ? tl.devices : []).map((bar) => [bar.id, bar]));

/** The devices the answer of Home Assistant has a bar for. */
export const withBars = (tl, devices) => {
  const bars = byDevice(tl);
  return devices.filter((d) => bars.has(d.id));
};

/**
 * A column for each of 30 days, or for each week of a year: how much of it the device was off duty. All of it
 * comes from Home Assistant (daily.py): the days, how long each is, and the seconds. What is empty is not known,
 * and so is the part of today that is still to come. `narrow`: with little room for the names of the months.
 */
export function longBars(tl, shown, say, year, narrow) {
  const { t, esc, lower, name: called, must: isMust } = say;
  const bars = byDevice(tl);
  const columns = (Array.isArray(tl.columns) ? tl.columns : []).filter((one) => Array.isArray(one) && /^\d{4}-\d\d-\d\d$/.test(one[0]) && one[1] > 0);
  const n = columns.length;
  if (!n || n !== tl.columns.length) return null;
  const day = (iso, options) => new Intl.DateTimeFormat(say.language, { ...options, timeZone: "UTC" }).format(new Date(`${iso}T00:00Z`));
  const full = (iso) => day(iso, { day: "numeric", month: "short", ...(year ? { year: "numeric" } : {}) });
  // The columns under one label: a month, or seven days.
  const parts = [];
  columns.forEach(([iso], i) => {
    const key = year ? iso.slice(0, 7) : Math.floor(i / 7);
    if (parts.at(-1)?.key === key) parts.at(-1).n += 1;
    else parts.push({ key, iso, at: i, n: 1 });
  });
  // On a phone four weeks are too narrow for the name of a month in some languages: there every second month has one.
  const labels = [];
  for (const part of parts) {
    if (year && narrow && part.n >= 3 && labels.at(-1)?.months === 1) Object.assign(labels.at(-1), { n: labels.at(-1).n + part.n, months: 2 });
    else labels.push({ ...part, months: part.n < 3 ? 0 : 1 });
  }
  const axis = labels.map((part) => `<span style="flex:${part.n} 1 0">${part.n < 3 ? "" : esc(day(part.iso, year ? { month: "short" } : { day: "numeric", month: "short" }))}</span>`).join("");
  const lines = parts.slice(1).map((part) => `<u style="inset-inline-start:${Math.round((part.at / n) * 10000) / 100}%"></u>`).join("");
  const hours = (seconds) => say.duration(seconds < 48 * 3600 ? Math.max(1, Math.round(seconds / 60)) : Math.round(seconds / 3600) * 60);
  const row = (d) => {
    const bar = bars.get(d.id);
    const must = isMust(d);
    const name = called(d);
    const paths = ["", "", "", ""];
    (Array.isArray(bar.bars) ? bar.bars : []).slice(0, n).forEach((one, i) => {
      if (!Array.isArray(one) || !one.every(Number.isFinite)) return;
      const share = (seconds) => Math.min(100, Math.max(0, (seconds / columns[i][1]) * 100));
      const known = share(one[0]);
      // An alert of a few minutes is seen as well.
      const bad = one[2] > 0 ? Math.max(6, share(one[2])) : 0;
      const off = Math.min(share(one[1]), Math.max(0, known - bad));
      let from = 100;
      for (const [kind, high] of [[3, bad], [2, off], [1, known - bad - off]]) {
        if (high <= 0) continue;
        paths[kind] += `M${i + 0.08} ${Math.round(from * 100) / 100}h.84v${-Math.round(high * 100) / 100}h-.84z`;
        from -= high;
      }
    });
    const share = bar.known ? bar.off / bar.known : 0;
    const digits = share >= 0.1 && share < 0.99 ? 0 : 2;
    const percent = new Intl.NumberFormat(say.language, { style: "percent", maximumFractionDigits: share === 1 ? 0 : digits }).format(share);
    const told = must ? (bar.bad ? t("{time} with an alert", { time: hours(bar.bad) }) : "") : bar.off ? t("{time} off duty, {percent} of the time", { time: hours(bar.off), percent }) : "";
    const said = !bar.known ? t("{name}: no history", { name }) : told ? `${name}: ${told}` : must ? t("{name}: no alerts", { name }) : t("{name}: never off duty", { name });
    // From when this one is known, when the others are known from before that.
    const notes = [told, !bar.known ? t("No history") : bar.from > columns[0][0] && bar.from > tl.since ? t("Known from {date}", { date: full(bar.from) }) : ""].filter(Boolean);
    return `<span class="who"><button type="button" ${say.press(d)}>${esc(must ? t("{name} (must stay on)", { name }) : name)}</button>${notes.map((note) => `<small>${esc(note)}</small>`).join("")}</span>
      <div class="lane week long" role="img" aria-label="${esc(said)}" title="${esc(said)}"><svg viewBox="0 0 ${n} 100" preserveAspectRatio="none" aria-hidden="true">${paths.map((path, kind) => (path ? `<path class="k${kind}" d="${path}"/>` : "")).join("")}</svg>${lines}</div>`;
  };
  const key = (kind, label) => `<span><i class="${kind}"></i>${esc(label)}</span>`;
  const notes = [
    year ? t("Each bar is a week, from Monday to Sunday.") : t("Each bar is a day."),
    tl.since > columns[0][0] ? t("Off Duty has counted this itself since {date}. What was before that is not known.", { date: full(tl.since) }) : "",
  ].filter(Boolean);
  const lanes = `<div class="tl"><div class="lanes"><span></span><span class="ax" aria-hidden="true">${axis}</span>${shown.map(row).join("")}</div></div>
    <div class="tlkey">${key("k1", lower(t("On duty")))}${key("k2", lower(t("Off duty")))}${key("k3", t("fault"))}${key("k0", t("not known"))}</div>${notes.map((note) => `<p class="tlnote">${esc(note)}</p>`).join("")}`;
  return { lanes, sub: t("{start} to {end}", { start: full(columns[0][0]), end: full(tl.today) }) };
}

/** The last 7 days of these devices, with the days above them and what the colours mean below. `alone`: on the page of the device, which says its name and its rule already. */
export function weekBars(tl, shown, say, alone = false) {
  const { t, tn, esc, lower, name: called, must: isMust } = say;
  const bars = byDevice(tl);
  const days = Array.isArray(tl.days) ? tl.days.filter(Number.isFinite) : [];
  const [span, now] = [days.at(-1), Math.min(tl.now, days.at(-1))];
  if (!(span > 0) || !(now >= 0)) return null;
  const at = (second) => Math.round((Math.min(Math.max(second, 0), span) / span) * 10000) / 100;
  const piece = (from, to, kind) => `<i class="${kind}" style="inset-inline-start:${at(from)}%;width:${Math.max(0, Math.round((at(to) - at(from)) * 100) / 100)}%"></i>`;
  const lines = days.slice(1, -1).map((day) => `<u style="inset-inline-start:${at(day)}%"></u>`).join("");
  const weekday = new Intl.DateTimeFormat(say.language, { weekday: "short", timeZone: say.zone });
  const axis = days.slice(0, -1).map((day, i) => `<span style="flex:${days[i + 1] - day} 1 0">${esc(weekday.format((tl.start + (day + days[i + 1]) / 2) * 1000))}</span>`).join("");
  const time = (seconds) => say.duration(Math.max(1, Math.round(seconds / 60)));
  // Whether the hours of a rule hang on a day nobody can say anything about.
  let guess = false;
  let planned = false;
  const row = (d) => {
    const bar = bars.get(d.id);
    // Only stretches that are stretches: a bar is never drawn from something else.
    const segs = (Array.isArray(bar.segs) ? bar.segs : []).filter((seg) => Array.isArray(seg) && Number.isFinite(seg[0]) && [0, 1, 2, 3].includes(seg[1]));
    const drawn = segs.map(([from, kind], i) => (kind ? piece(from, segs[i + 1]?.[0] ?? now, `k${kind}`) : "")).join("");
    const must = isMust(d);
    const name = called(d);
    const periods = (n) => tn(n, "{n} period", "{n} periods");
    let said = !bar.known
      ? t("{name}: no history", { name })
      : must
        ? bar.faults ? t("{name}: alert for {time}, {periods}", { name, time: time(bar.bad), periods: periods(bar.faults) }) : t("{name}: no alerts", { name })
        : bar.periods ? t("{name}: off duty for {time}, {periods}", { name, time: time(bar.off), periods: periods(bar.periods) }) : t("{name}: never off duty", { name });
    const unknown = now - (bar.known || 0);
    if (bar.known && unknown >= 3600) said = t("{said}. Not known: {time}.", { said, time: time(unknown) });
    // From when the bar says something, when that is not from the start.
    const first = segs.find(([, kind]) => kind)?.[0];
    const notes = [!bar.known ? t("No history") : first >= 3600 ? t("Known from {date}", { date: say.dayAt((tl.start + first) * 1000) }) : "", bar.folded ? t("Shortest periods drawn together") : ""].filter(Boolean);
    if (bar.guess && !must && say.rule) guess = true;
    const hours = Array.isArray(bar.hours) ? bar.hours.filter((one) => Array.isArray(one) && Number.isFinite(one[0]) && Number.isFinite(one[1])) : null;
    // What is planned once and began already, or begins later today: over the hours of its rule.
    const once = Array.isArray(bar.planned) ? bar.planned.filter((one) => Array.isArray(one) && Number.isFinite(one[0]) && Number.isFinite(one[1])) : [];
    if (once.length && !must && say.rule) planned = true;
    const rule = must || !say.rule ? "" : `${alone ? "" : `<span class="its">${esc(t("its rule: {rule}", { rule: lower(say.rule(d)) }))}</span>`}${hours || once.length ? `<div class="lane hrs" aria-hidden="true">${(hours || []).map(([from, to]) => piece(from, to, "")).join("")}${once.map(([from, to]) => piece(from, to, "once")).join("")}${lines}</div>` : alone ? "" : "<span></span>"}`;
    const week = `<div class="lane week" role="img" aria-label="${esc(said)}" title="${esc(said)}">${drawn}${lines}</div>${rule}`;
    if (alone) return `${week}${notes.map((note) => `<small>${esc(note)}</small>`).join("")}`;
    return `<span class="who"><button type="button" ${say.press(d)}>${esc(must ? t("{name} (must stay on)", { name }) : name)}</button>${notes.map((note) => `<small>${esc(note)}</small>`).join("")}</span>
      ${week}`;
  };
  const key = (kind, label) => `<span><i class="${kind}"></i>${esc(label)}</span>`;
  const rows = shown.map(row).join("");
  const legend = `<div class="tlkey">${key("k1", lower(t("On duty")))}${key("k2", lower(t("Off duty")))}${key("k3", t("fault"))}${say.rule ? key("hrs", t("hours of the rule")) : ""}${planned ? key("once", t("planned once")) : ""}${key("k0", t("not known"))}</div>`;
  const notes = [
    guess ? t("For some of these days nobody can tell whether they were public holidays. Those count as ordinary days in the hours of a rule.") : "",
    tl.recorder === false ? t("The recorder is not running, so each bar begins at the last change of its device.") : "",
    tl.keep_days < 7 ? tn(tl.keep_days, "Home Assistant keeps {n} day of history, so the bars begin later.", "Home Assistant keeps {n} days of history, so the bars begin later.") : "",
  ].filter(Boolean);
  const sub = t("{start} to {end}", { start: say.dayAt(tl.start * 1000, false), end: say.dayAt((tl.start + now) * 1000) });
  const lanes = `<div class="tl ${alone ? "alone" : ""}"><div class="lanes">${alone ? "" : "<span></span>"}<span class="ax" aria-hidden="true">${axis}</span>${rows}</div></div>
    ${legend}${notes.map((note) => `<p class="tlnote">${esc(note)}</p>`).join("")}`;
  return { lanes, sub };
}
