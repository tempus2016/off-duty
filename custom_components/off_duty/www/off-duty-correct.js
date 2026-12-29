/*
 * Correct a text: somebody points at a text that reads wrong and writes a better one, and GitHub's page for a new
 * issue opens with both filled in. The panel loads this file when somebody starts it in Settings, and it is over when
 * they press Done or leave the panel.
 *
 * Nothing is sent from here. All there is, is a link, and the person sends the issue there or does not.
 *
 * WHAT LEAVES THE PANEL IS OUR OWN: the English text and the translation as they are in i18n/<language>.json, with
 * {name} in them and not the name that is filled in, and the code of the language. That holds by the way it is made:
 * `note` keeps the key of a text, `address` gets what the file has under that key, and what is read from the page is
 * only used to find the key. So no name, place, note or address of the house can get into the link. The other thing in
 * it is what the person writes.
 *
 * WHICH TEXT IS IT? While this is on, the panel tells `note` of every text it writes: the key, and how it read with
 * everything filled in. What somebody points at is looked up there. A text that only happens to be inside another word
 * or inside a name does not count, and when nothing fits, the dialog says so and offers nothing.
 */

const ISSUE = "https://github.com/tempus2016/off-duty/issues/new";
/** GitHub asks for a login first, with the address in the address of that page, so every % becomes %25. Longer than this and it is lost there. */
const LONGEST = 6000;
/** The texts as they read last. A clock that counts down writes a new one every second. */
const MOST = 20000;

/* ---------------------------------------------------------------- which text it is */

/** What was written: how it read, and of each the texts that read like that. `texts` is the file of the language. */
export const notes = (texts) => {
  const all = new Map();
  return {
    all,
    note(said, text, form, values) {
      // An error of somebody else goes through t() as well, and is no text of ours.
      if (!Object.hasOwn(texts, text) || !said.trim()) return;
      const same = all.get(said) || new Map();
      same.set(`${form} ${text}`, { text, form, values: Object.values(values).map(String) });
      // At the end again: the oldest go first.
      all.delete(said);
      all.set(said, same);
      if (all.size > MOST) all.delete(all.keys().next().value);
    },
  };
};

const small = (text) => text.toLowerCase();
/** The same but for the first letter, which is small in the middle of a sentence. */
const alike = (a, b) => a.slice(1) === b.slice(1) && small(a[0]) === small(b[0]);

/** Where `said` is in a text. */
function* places(text, said) {
  const rest = said.slice(1);
  for (let at = text.indexOf(rest, 1); rest && at > 0; at = text.indexOf(rest, at + 1)) {
    if (small(text[at - 1]) === small(said[0])) yield at - 1;
  }
  if (!rest) for (let at = text.indexOf(said); at >= 0; at = text.indexOf(said, at + 1)) yield at;
}

/** What can stand between two texts. */
const BETWEEN = "[\\s·,.:;!?…()\\[\\]/|“”„«»\"–—、。：（）「」・]";
const ENDS = new RegExp(`${BETWEEN.replace("\\s", "")}\\s*$`);
const BEGINS = new RegExp(`^\\s*${BETWEEN.replace("\\s", "")}`);

/**
 * The texts of ours in the text of the page. `pieces` are its text nodes, one after the other. `written`: from
 * `written()` below. `names`: what things are called in this house.
 *
 * Each has where it is, and what it is: `{from, to, text, form}`.
 */
export const find = (pieces, written, names = []) => {
  const text = pieces.join("");
  if (!text.trim()) return [];
  const edges = [0];
  for (const piece of pieces) edges.push(edges.at(-1) + piece.length);
  const alone = (from, to) => {
    const before = text.slice(edges.findLast((edge) => edge <= from), from);
    const after = text.slice(to, edges.find((edge) => edge >= to));
    // A whole sentence can have the next one right behind it.
    return (!before.trim() || ENDS.test(before)) && (!after.trim() || BEGINS.test(after) || ENDS.test(text.slice(from, to)));
  };
  const called = [];
  for (const name of new Set(names)) {
    if (name) for (let at = text.indexOf(name); at >= 0; at = text.indexOf(name, at + 1)) called.push([at, at + name.length]);
  }
  const all = [];
  for (const one of written) {
    for (const from of places(text, one.said)) all.push({ ...one, from, to: from + one.said.length });
  }
  // The longest first: a part of it is only a text of its own when it was filled in there.
  all.sort((a, b) => b.to - b.from - (a.to - a.from) || a.from - b.from);
  const found = [];
  for (const one of all) {
    const size = one.to - one.from;
    const around = found.filter((other) => other.from <= one.from && other.to >= one.to && other.to - other.from > size);
    const inside = around.every((other) => other.values.some((value) => small(value).includes(small(one.said))));
    if (around.length ? !inside : !alone(one.from, one.to)) continue;
    if (called.some(([from, to]) => from <= one.from && to >= one.to && to - from > size)) continue;
    found.push(one);
  }
  return found;
};

/** What was noted, as it reads on the page: a value can have marks of HTML around it. `plain` takes those off. */
export const written = (all, plain) => {
  const found = [];
  for (const [said, same] of all) {
    const ways = new Set([said.trim()]);
    if (/[<&]/.test(said)) ways.add(plain(said).trim());
    for (const { text, form, values } of same.values()) {
      const inside = values.map((value) => (/[<&]/.test(value) ? plain(value) : value));
      for (const way of ways) if (way) found.push({ said: way, text, form, values: inside });
    }
  }
  return found;
};

/** The texts without anything to fill in that read exactly like this: for what was on the page before somebody started. */
export const same = (texts, pieces) => {
  const read = pieces.map((piece) => piece.trim()).filter(Boolean);
  return Object.entries(texts).flatMap(([text, now]) => (typeof now === "string" && !now.includes("{") && read.some((piece) => alike(piece, now)) ? [{ text, form: "", from: 0, to: now.length }] : []));
};

/* ---------------------------------------------------------------- the issue */

const holders = (text) => [...new Set(text.match(/\{\w+\}/g) || [])];

/** What is in the way of a better text, as a word, or nothing. */
export const wrong = (now, better, form = "") => {
  if (!better.trim() || better.trim() === now) return "none";
  const [had, has] = [holders(now), holders(better)];
  // "One device" says the number itself.
  const free = (one) => form === "one" && one === "{n}";
  return had.some((one) => !has.includes(one) && !free(one)) || has.some((one) => !had.includes(one) && !free(one)) ? "holders" : "";
};

/** As it is, whatever is in it: no mark of Markdown counts, and no @name is told. */
const block = (text) => {
  const fence = "`".repeat(Math.max(3, ...(text.match(/`+/g) || []).map((run) => run.length + 1)));
  return `${fence}text\n${text}\n${fence}`;
};

/**
 * The address that opens a new issue with everything filled in, or nothing when it would be too long. Blank issues are
 * off there, so it is the form for a request: the other one asks for versions and a rule. `problem` and `solution` are
 * the names of its fields.
 */
export const address = ({ code, text, form, now, better }) => {
  const language = new Intl.DisplayNames("en", { type: "language" }).of(code);
  const make = (whole) =>
    `${ISSUE}?${new URLSearchParams({
      template: "feature_request.yml",
      title: `Translation (${code}): ${text.length > 60 ? `${text.slice(0, 59)}…` : text}`,
      problem: [
        `A text of the panel reads wrong in ${language} (${code}).`,
        `The English text${form ? `, plural form "${form}"` : ""}:\n${block(text)}`,
        whole ? `The translation now:\n${block(now)}` : "The translation of now was left out, because the address got too long.",
      ].join("\n\n"),
      solution: `A better translation:\n${block(better.replace(/\s+/g, " ").trim())}`,
    })}`;
  return [make(true), make(false)].find((url) => encodeURIComponent(url).length <= LONGEST) || "";
};

/* ---------------------------------------------------------------- on the page */

export const STYLE = `
:host([data-correcting]) .app { box-sizing: border-box; padding-top: var(--correcting, 0px); }
:host([data-correcting]) dialog:not(.correct) { top: calc(var(--safe-area-inset-top, 0px) + var(--correcting, 0px)); max-height: calc(100dvh - 24px - var(--correcting, 0px) - var(--safe-area-inset-bottom, 0px)); }
:host([data-correcting=choose]) :is(.app, dialog:not(.correct)) :not(.correcting, .correcting *) { cursor: crosshair; }
:host([data-correcting=choose]) :disabled { pointer-events: none; }
.correcting { position: fixed; inset: auto; top: 0; box-sizing: border-box; margin: 0; padding-block: calc(8px + var(--safe-area-inset-top, 0px)) 8px; padding-inline: 16px 8px; border: 0; border-bottom: 1px solid var(--line); background: var(--card-background-color); color: var(--primary-text-color); box-shadow: 0 2px 12px rgba(0, 0, 0, .25); }
.correcting > div { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 4px 8px; }
.correcting [role=status] { flex: 1 1 200px; min-width: 0; font-weight: 500; overflow-wrap: anywhere; }
.correcting .btn { height: auto; white-space: normal; } .correcting .btn[aria-pressed=true] { background: color-mix(in srgb, var(--accent) 30%, var(--card-background-color)); }
.correct .which { max-height: 34dvh; margin-bottom: 12px; overflow: auto; } .correct .which:focus-visible { outline-offset: -2px; }
.correct .opt b, .correct .opt small { display: block; overflow-wrap: anywhere; } .correct .opt b { font-weight: 400; } .correct small { color: var(--muted); }
.correct dl { margin: 0 0 12px; } .correct dt { color: var(--muted); font-size: 12px; } .correct dd { margin: 0 0 8px; overflow-wrap: anywhere; }
.correct textarea { display: block; box-sizing: border-box; width: 100%; min-height: 72px; margin: 4px 0 8px; resize: vertical; }
.correct a.btn { text-decoration: none; }
.correct .acts { flex-wrap: wrap; justify-content: flex-end; }
`;

const CONTROL = "button, a, input, select, textarea, summary, label";
/** What is said without being seen: the name of a button with only a picture, or what is in an empty field. */
const SAID = ["aria-label", "placeholder", "title"];

/**
 * Begins. `house` is what the panel gives: its shadow root, element and dialog, `t` and `esc`, the file of the
 * language and its code, `names()`, and `over()` for when it is done. Returns `note` for t(), and `stop`.
 */
export const start = (house) => {
  const { host, root, t, esc, texts, code } = house;
  const app = root.querySelector(".app");
  const book = notes(texts);
  const until = new AbortController();
  const { signal } = until;
  let choosing = true;
  const plain = (html) => {
    const box = document.createElement("template");
    box.innerHTML = html;
    return box.content.textContent;
  };
  /** The translation as the file has it. */
  const now = ({ text, form }) => (form ? (texts[text][form] ?? texts[text].other) : texts[text]);

  const bar = document.createElement("div");
  bar.className = "correcting";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", t("Correct a text"));
  bar.innerHTML = `<div><span role="status"></span><button class="btn" type="button" data-correct="choose">${t("Choose a text")}</button><button class="btn" type="button" data-correct="all">${t("All texts here")}</button><button class="btn" type="button" data-correct="done">${t("Done")}</button></div>`;
  const popover = "showPopover" in bar;
  if (popover) bar.popover = "manual";
  const ask = document.createElement("dialog");
  ask.className = "correct";
  ask.setAttribute("aria-labelledby", "correct-title");
  root.append(ask);

  const choose = (on) => {
    choosing = on;
    host.dataset.correcting = on ? "choose" : "on";
    bar.querySelector("[data-correct=choose]").setAttribute("aria-pressed", String(on));
    bar.querySelector("[role=status]").textContent = on ? t("Tap the text that reads wrong. Buttons do nothing now.") : t("Go to the text that reads wrong, then press “{choose}”.", { choose: t("Choose a text") });
  };
  const measure = () => {
    const { left, width } = host.getBoundingClientRect();
    bar.style.left = `${left}px`;
    bar.style.width = `${width}px`;
    host.style.setProperty("--correcting", `${bar.offsetHeight}px`);
  };
  /** Everything beside an open dialog is out of reach, so the bar goes along with it. */
  const place = () => {
    const where = house.dialog.open ? house.dialog : app;
    if (bar.parentNode === where && bar.isConnected) return;
    const active = bar.contains(root.activeElement) ? root.activeElement : null;
    where.append(bar);
    if (popover) bar.showPopover();
    active?.focus();
    measure();
  };

  /* what is under the finger */
  const nodesIn = (scope, seen = false) => {
    const walk = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, (node) => {
      const el = node.parentElement;
      return !node.data || el.closest("style, script, textarea, .correcting, .correct") || (seen && !el.checkVisibility?.({ visibilityProperty: true })) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    });
    const nodes = [];
    while (walk.nextNode()) nodes.push(walk.currentNode);
    return nodes;
  };
  const spot = (nodes, at, end) => {
    for (const node of nodes) {
      if (end ? at <= node.length : at < node.length) return [node, at];
      at -= node.length;
    }
    return [nodes.at(-1), nodes.at(-1).length];
  };
  const under = (nodes, one, { x, y }) => {
    const range = document.createRange();
    range.setStart(...spot(nodes, one.from, false));
    range.setEnd(...spot(nodes, one.to, true));
    return [...range.getClientRects()].some((box) => x >= box.left - 4 && x <= box.right + 4 && y >= box.top - 4 && y <= box.bottom + 4);
  };
  /** Each text once, `list` in the order it comes. */
  const once = (list) => [...new Map(list.map((one) => [`${one.form} ${one.text}`, { text: one.text, form: one.form }])).values()];
  const look = (pieces, known, names) => {
    const found = find(pieces, known, names);
    return found.length ? found : same(texts, pieces);
  };
  /** What the attributes of these elements say. */
  const unseen = (elements, known, names) => elements.flatMap((el) => SAID.flatMap((name) => (el.getAttribute(name) ? look([el.getAttribute(name)], known, names) : [])));

  /** The texts at an element. With `point` the ones that were pointed at, the shortest first. */
  const at = (el, point) => {
    const known = written(book.all, plain);
    const names = house.names();
    const control = el.closest(CONTROL);
    let found = [];
    let right = false;
    if (point) {
      for (let scope = el, up = 0; !found.length && up < 6 && scope && !scope.matches(".app, main, .page, dialog, form"); scope = scope.parentElement, up++) {
        // Only what is seen: the text of a fold that is closed has a place on the page too.
        const nodes = nodesIn(scope, true);
        const all = find(nodes.map((node) => node.data), known, names).filter((one) => under(nodes, one, point));
        const hit = all.length ? [] : nodes.filter((node) => under([node], { from: 0, to: node.length }, point));
        found = (all.length ? all : same(texts, hit.map((node) => node.data))).sort((a, b) => a.to - a.from - (b.to - b.from));
        right ||= hit.length > 0;
      }
    }
    // Right on a name, or on another text that is not ours: the title of what it is in is not what was meant.
    if (right && !found.length) return [];
    // A picture without words, such as a chart, can have a name as well.
    if (!control) return once(found.length ? found : unseen([el.closest("[aria-label], [title]")].filter(Boolean), known, names));
    // A switch has its words beside it.
    if (!found.length) found = look(nodesIn(control.labels?.[0] || control).map((node) => node.data), known, names).sort((a, b) => a.from - b.from);
    return once([...found, ...unseen([control], known, names)]);
  };
  /** Every text on the page or in the open dialog: for the keyboard, for a screen reader, and for what no finger can point at. */
  const everything = () => {
    const known = written(book.all, plain);
    const names = house.names();
    const scope = house.dialog.open ? house.dialog : app;
    const nodes = nodesIn(scope, true);
    const seen = nodes.length ? look(nodes.map((node) => node.data), known, names).sort((a, b) => a.from - b.from) : [];
    const said = [...scope.querySelectorAll(SAID.map((name) => `[${name}]`).join())].filter((el) => !el.closest(".correcting") && el.checkVisibility?.() !== false);
    return once([...seen, ...same(texts, nodes.map((node) => node.data)), ...unseen(said, known, names)]);
  };

  /* the dialog */
  const show = (found, all = false) => {
    if (ask.open) return;
    const title = `<h2 id="correct-title" tabindex="-1">${t("Correct a text")}</h2>`;
    const language = new Intl.DisplayNames(house.language, { type: "language" }).of(code);
    if (!found.length) {
      ask.innerHTML = `<form>${title}<div class="body"><p>${t("Off Duty cannot tell which of its texts this is. Names, numbers, dates and texts of Home Assistant are not its own.")}</p></div>
        <div class="acts"><button class="btn" type="button" data-correct="instead">${t("All texts here")}</button><button class="btn fill" type="button" data-correct="close">${t("Close")}</button></div></form>`;
    } else {
      const which = found.map((one, index) => `<div class="opt"><input type="radio" name="which" id="which-${index}" value="${index}" ${index ? "" : "checked"}><label for="which-${index}"><b>${esc(now(one))}</b><small lang="en" dir="ltr">${esc(one.text)}</small></label></div>`).join("");
      ask.innerHTML = `<form>${title}<div class="body">
        ${all ? `<input class="field search" type="search" name="find_text" autocomplete="off" aria-label="${t("Find a text")}" placeholder="${t("Find a text")}">` : ""}
        ${found.length > 1 ? `<fieldset class="which" aria-label="${t("Which text?")}">${all ? "" : `<legend>${t("Which text?")}</legend>`}${which}</fieldset>` : ""}
        <dl><dt>${t("In English")}</dt><dd lang="en" dir="ltr" data-english></dd><dt>${esc(language)}</dt><dd data-now></dd></dl>
        <label for="better">${t("Better text")}</label><textarea class="field note" id="better" name="better" rows="3" maxlength="1000" aria-describedby="better-keep"></textarea>
        <p id="better-keep"></p><p>${t("GitHub opens in a new tab with this filled in. Read it there and send it yourself. You need an account there, and everybody can read what you send.")}</p></div>
        <div class="acts"><button class="btn" type="button" data-correct="close">${t("Cancel")}</button><a class="btn fill" target="_blank" rel="noopener noreferrer" href="${ISSUE}/choose" data-correct="issue">${t("Open the issue")}</a></div></form>`;
      const better = ask.querySelector("[name=better]");
      const draw = () => {
        const one = found[ask.querySelector("[name=which]:checked")?.value ?? 0];
        ask.querySelector("[data-english]").textContent = one.text;
        ask.querySelector("[data-now]").textContent = now(one);
        // What somebody wrote stays with the text it is for.
        better.value = one.better ?? now(one);
        const keep = holders(now(one));
        ask.querySelector("#better-keep").textContent = keep.length ? t("Keep {what} as it is: Off Duty fills something in there.", { what: keep.join(", ") }) : "";
        ask.querySelector(".error")?.remove();
      };
      ask.querySelector(".which")?.addEventListener("change", draw);
      better.addEventListener("input", () => {
        found[ask.querySelector("[name=which]:checked")?.value ?? 0].better = better.value;
        ask.querySelector(".error")?.remove();
      });
      ask.querySelector("[name=find_text]")?.addEventListener("input", (ev) => {
        const words = small(ev.target.value).split(/\s+/).filter(Boolean);
        for (const row of ask.querySelectorAll(".which .opt")) row.hidden = !words.every((word) => small(row.textContent).includes(word));
      });
      draw();
    }
    ask.showModal();
    ask.querySelector("h2").focus();
  };
  /** Checked at the press, and only then the link gets its address. False: it stays here, and says why. */
  const send = (link) => {
    const chosen = ask.querySelector("[name=which]:checked")?.value ?? 0;
    const row = ask.querySelectorAll(".which .opt")[chosen];
    const one = asked[chosen];
    const better = ask.querySelector("[name=better]");
    const bad = row?.hidden ? "hidden" : wrong(now(one), better.value, one.form);
    const url = bad ? "" : address({ code, text: one.text, form: one.form, now: now(one), better: better.value });
    if (url) {
      link.href = url;
      return true;
    }
    const why = { hidden: t("Which text?"), none: t("Write a better text first."), holders: t("Keep {what} as it is: Off Duty fills something in there.", { what: holders(now(one)).join(", ") || "{ }" }) }[bad] || t("That is too long for the address GitHub gets. Make it shorter.");
    ask.querySelector(".error")?.remove();
    ask.querySelector(".acts").insertAdjacentHTML("afterbegin", `<div class="error" role="alert">${esc(why)}</div>`);
    better.focus();
    return false;
  };
  let asked = [];
  const open = (found, all) => {
    if (!ask.open) asked = found;
    show(asked, all);
  };

  ask.addEventListener("click", (ev) => {
    const el = ev.target.closest("[data-correct]");
    if (el?.dataset.correct === "issue" && !send(el)) ev.preventDefault();
    if (el?.dataset.correct === "close") ask.close();
    if (el?.dataset.correct === "instead") {
      ask.close();
      open(everything(), true);
    }
  });
  ask.addEventListener("submit", (ev) => ev.preventDefault());
  bar.addEventListener("click", (ev) => {
    const what = ev.target.closest("[data-correct]")?.dataset.correct;
    if (what === "choose") choose(!choosing);
    if (what === "all") open(everything(), true);
    if (what === "done") house.over();
  });

  /* while a text is being chosen, nothing under the finger is pressed */
  const ours = (ev) => ev.composedPath().some((el) => el === bar || el === ask);
  const hold = (ev) => {
    if (!choosing || ours(ev)) return false;
    // Not of a touch: the page still has to scroll.
    if (ev.type !== "touchstart") ev.preventDefault();
    ev.stopPropagation();
    return true;
  };
  for (const kind of ["pointerdown", "mousedown", "touchstart", "dblclick", "contextmenu", "dragstart"]) host.addEventListener(kind, hold, { signal, capture: true, passive: false });
  host.addEventListener("click", (ev) => {
    if (!hold(ev)) return;
    // From a screen reader or the keyboard there is no point on the page.
    const point = ev.detail && (ev.clientX || ev.clientY) ? { x: ev.clientX, y: ev.clientY } : null;
    const el = (point && root.elementFromPoint(point.x, point.y)) || ev.composedPath()[0];
    if (el.closest) open(at(el.closest(".correcting, .correct") ? ev.composedPath()[0] : el, point));
  }, { signal, capture: true });
  host.addEventListener("keydown", (ev) => {
    const el = ev.composedPath()[0];
    if (!choosing || ev.key === "Tab" || ev.isComposing || (ev.key === "Escape" ? ask.contains(el) : ours(ev))) return;
    if (ev.key === "Escape") choose(false);
    else if (ev.key === "Enter" || ev.key === " ") open(at(el, null));
    // The arrow keys would change a field or go to another tab. Elsewhere they scroll.
    else if (ev.ctrlKey || ev.metaKey || ev.altKey || !el.matches("input, select, textarea, [role=tab], [role=option]")) return;
    ev.preventDefault();
    ev.stopPropagation();
  }, { signal, capture: true });

  // The Back button of a phone closes a dialog too.
  house.dialog.addEventListener("cancel", (ev) => {
    if (!choosing) return;
    ev.preventDefault();
    choose(false);
  }, { signal });

  const watch = new MutationObserver(place);
  watch.observe(root, { childList: true, subtree: true });
  watch.observe(house.dialog, { attributeFilter: ["open"] });
  const size = new ResizeObserver(measure);
  size.observe(host);
  size.observe(bar);
  choose(true);
  place();

  return {
    note: book.note,
    /** What it draws first is noted, and then the bar can get the focus. */
    focus: () => bar.querySelector("[data-correct=choose]").focus(),
    stop() {
      until.abort();
      watch.disconnect();
      size.disconnect();
      if (ask.open) ask.close();
      ask.remove();
      bar.remove();
      book.all.clear();
      delete host.dataset.correcting;
      host.style.removeProperty("--correcting");
    },
  };
};
