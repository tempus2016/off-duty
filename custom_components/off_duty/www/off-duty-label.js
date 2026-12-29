/*
 * A label to print for a device: its name, its rule in words, where it is kept, and a QR code with the address
 * of its page. The panel loads this file when somebody asks for a label.
 *
 * Everything is made in the browser and nothing is sent anywhere. The QR encoder below was written for Off Duty
 * after the standard (ISO/IEC 18004) and has the licence of the rest: byte mode, error correction M, versions 1 to 20.
 *
 * A label is drawn once, as a picture. The dialog shows that picture, the printer gets it, and it is what is saved:
 * so what somebody sees is what comes out, and a dark theme or a browser that leaves out backgrounds changes nothing.
 */

/* ---------------------------------------------------------------- the QR code */

/** For each version at level M: the error correction codewords of a block, and the number of blocks. */
const CORRECTION = [10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26];
const BLOCKS = [1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16];
/** The light edge a reader needs around the code, in modules. */
const QUIET = 4;

/** The middles of the small squares, along each side. */
const alignments = (version) => {
  if (version === 1) return [];
  const count = Math.floor(version / 7) + 2;
  const step = Math.ceil((version * 4 + 4) / (count * 2 - 2)) * 2;
  return [6, ...Array.from({ length: count - 1 }, (_, i) => version * 4 + 10 - step * (count - 2 - i))];
};

/** How many codewords fit, those of the error correction included. */
const capacity = (version) => {
  const count = alignments(version).length;
  const squares = count ? 25 * count * count - 10 * count - 55 : 0;
  return Math.floor(((16 * version + 128) * version + 64 - squares - (version > 6 ? 36 : 0)) / 8);
};

/** Multiply in the field of 256 numbers the error correction works in. */
const times = (a, b) => {
  let product = 0;
  for (let bit = 7; bit >= 0; bit--) product = (product << 1) ^ ((product >>> 7) * 0x11d) ^ (((b >>> bit) & 1) * a);
  return product;
};

/** The error correction codewords of a block. */
const correction = (data, degree) => {
  const divisor = new Uint8Array(degree);
  divisor[degree - 1] = 1;
  for (let i = 0, root = 1; i < degree; i++, root = times(root, 2)) {
    for (let at = 0; at < degree; at++) divisor[at] = times(divisor[at], root) ^ (divisor[at + 1] ?? 0);
  }
  const rest = new Uint8Array(degree);
  for (const byte of data) {
    const factor = byte ^ rest[0];
    rest.copyWithin(0, 1);
    rest[degree - 1] = 0;
    for (let at = 0; at < degree; at++) rest[at] ^= times(divisor[at], factor);
  }
  return rest;
};

/** The text as codewords: cut into blocks, each with its error correction, and those woven together. */
const codewords = (text) => {
  const bytes = new TextEncoder().encode(text);
  let version = 1;
  const room = (v) => capacity(v) - CORRECTION[v - 1] * BLOCKS[v - 1];
  while (version <= CORRECTION.length && 4 + (version < 10 ? 8 : 16) + bytes.length * 8 > room(version) * 8) version++;
  if (version > CORRECTION.length) throw new Error("Too long for a QR code");
  const bits = [];
  const add = (value, length) => {
    for (let bit = length - 1; bit >= 0; bit--) bits.push((value >>> bit) & 1);
  };
  add(4, 4);
  add(bytes.length, version < 10 ? 8 : 16);
  for (const byte of bytes) add(byte, 8);
  const size = room(version);
  add(0, Math.min(4, size * 8 - bits.length));
  add(0, -bits.length & 7);
  for (let filler = 0xec; bits.length < size * 8; filler ^= 0xec ^ 0x11) add(filler, 8);
  const data = Array.from({ length: size }, (_, i) => bits.slice(i * 8, i * 8 + 8).reduce((byte, bit) => byte * 2 + bit, 0));

  // The blocks at the end have one codeword more when they cannot all be as long.
  const count = BLOCKS[version - 1];
  const short = Math.floor(size / count);
  const blocks = [];
  for (let i = 0, at = 0; i < count; i++) {
    const length = short + (i >= count - (size % count) ? 1 : 0);
    blocks.push(data.slice(at, (at += length)));
  }
  const checks = blocks.map((block) => correction(block, CORRECTION[version - 1]));
  const woven = [];
  for (const parts of [blocks, checks]) {
    for (let i = 0; i < Math.max(...parts.map((part) => part.length)); i++) for (const part of parts) if (i < part.length) woven.push(part[i]);
  }
  return { version, woven };
};

const MASKS = [
  (x, y) => (x + y) % 2,
  (x, y) => y % 2,
  (x) => x % 3,
  (x, y) => (x + y) % 3,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2,
  (x, y) => ((x * y) % 2) + ((x * y) % 3),
  (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2,
  (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2,
];

/** How hard a code is to read, by the four rules of the standard. */
const penalty = (rows) => {
  const size = rows.length;
  let found = 0;
  let dark = 0;
  const lines = [...rows, ...rows.map((_, x) => rows.map((row) => row[x]))];
  for (const line of lines) {
    const said = line.join("");
    for (const run of said.match(/0+|1+/g)) if (run.length > 4) found += run.length - 2;
    // What looks like the large squares, with the light edge beside it.
    for (const like of ["10111010000", "00001011101"]) for (let at = said.indexOf(like); at >= 0; at = said.indexOf(like, at + 1)) found += 40;
  }
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      dark += rows[y][x];
      if (x && y && rows[y][x] === rows[y - 1][x] && rows[y][x] === rows[y][x - 1] && rows[y][x] === rows[y - 1][x - 1]) found += 3;
    }
  }
  return found + Math.floor(Math.abs((dark * 100) / (size * size) - 50) / 5) * 10;
};

/** The QR code of a text: its rows, with 1 for a dark module. Without the light edge. */
export const encode = (text) => {
  const { version, woven } = codewords(text);
  const size = version * 4 + 17;
  const rows = Array.from({ length: size }, () => new Array(size).fill(0));
  const fixed = Array.from({ length: size }, () => new Array(size).fill(false));
  const set = (x, y, dark) => {
    if (x < 0 || y < 0 || x >= size || y >= size) return;
    rows[y][x] = Number(dark);
    fixed[y][x] = true;
  };
  for (let i = 0; i < size; i++) {
    set(6, i, i % 2 === 0);
    set(i, 6, i % 2 === 0);
  }
  for (const [left, top] of [[3, 3], [size - 4, 3], [3, size - 4]]) {
    for (let y = -4; y <= 4; y++) {
      for (let x = -4; x <= 4; x++) {
        const ring = Math.max(Math.abs(x), Math.abs(y));
        set(left + x, top + y, ring !== 2 && ring !== 4);
      }
    }
  }
  const middles = alignments(version);
  const last = middles.at(-1);
  for (const cy of middles) {
    for (const cx of middles) {
      // Not where a large square is.
      if ((cx === 6 && cy === 6) || (cx === 6 && cy === last) || (cx === last && cy === 6)) continue;
      for (let y = -2; y <= 2; y++) for (let x = -2; x <= 2; x++) set(cx + x, cy + y, Math.max(Math.abs(x), Math.abs(y)) !== 1);
    }
  }
  if (version > 6) {
    let rest = version;
    for (let i = 0; i < 12; i++) rest = (rest << 1) ^ ((rest >>> 11) * 0x1f25);
    const bits = (version << 12) | rest;
    for (let i = 0; i < 18; i++) {
      const [far, near] = [size - 11 + (i % 3), Math.floor(i / 3)];
      set(far, near, (bits >>> i) & 1);
      set(near, far, (bits >>> i) & 1);
    }
  }
  // Which mask was used, twice. Level M is 00, so only the mask counts.
  const format = (mask) => {
    let rest = mask;
    for (let i = 0; i < 10; i++) rest = (rest << 1) ^ ((rest >>> 9) * 0x537);
    const bits = ((mask << 10) | rest) ^ 0x5412;
    const bit = (i) => (bits >>> i) & 1;
    for (let i = 0; i < 6; i++) set(8, i, bit(i));
    set(8, 7, bit(6));
    set(8, 8, bit(7));
    set(7, 8, bit(8));
    for (let i = 9; i < 15; i++) set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(i));
    set(8, size - 8, 1);
  };
  format(0);
  // The data, in columns of two from the right, up and down in turn.
  let at = 0;
  for (let right = size - 1; right > 0; right -= 2) {
    if (right === 6) right = 5;
    const up = ((right + 1) & 2) === 0;
    for (let step = 0; step < size; step++) {
      const y = up ? size - 1 - step : step;
      for (const x of [right, right - 1]) {
        if (fixed[y][x]) continue;
        rows[y][x] = ((woven[at >>> 3] ?? 0) >>> (7 - (at & 7))) & 1;
        at++;
      }
    }
  }
  const flip = (mask) => {
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fixed[y][x] && !MASKS[mask](x, y)) rows[y][x] ^= 1;
  };
  let best = 0;
  let least = Infinity;
  for (let mask = 0; mask < 8; mask++) {
    flip(mask);
    format(mask);
    const found = penalty(rows);
    if (found < least) [best, least] = [mask, found];
    flip(mask);
  }
  flip(best);
  format(best);
  return rows;
};

/* ---------------------------------------------------------------- the label */

/** Pixels for each millimetre: 508 dpi, and a whole number of them for each module. */
const DOTS = 20;
/** The smallest module: what a phone reads from a hand's width away, and what a label printer of 203 dpi still prints. */
const MODULE = 0.4;
/** The sizes, in millimetres. A small one is for 62 × 29 and 57 × 32 mm, a large one for 100 × 62 mm. */
const SIZES = {
  small: { width: 56, height: 25, code: 24, name: 3.7, text: 2.6, lines: 2 },
  large: { width: 90, height: 48, code: 46, name: 5.8, text: 3.6, lines: 3 },
};
/** Writing without spaces between the words. */
const NO_SPACES = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}\p{Script=Lao}\p{Script=Khmer}\p{Script=Myanmar}]/u;

/** The parts of a text a line may end after. A word is only cut when it is longer than a line. */
const pieces = (text, tooLong) =>
  text.split(/(?<=\s)/u).flatMap((word) => {
    if (!NO_SPACES.test(word) && !tooLong(word)) return [word];
    const words = globalThis.Intl?.Segmenter ? [...new Intl.Segmenter(undefined, { granularity: "word" }).segment(word)].map((one) => one.segment) : [...word];
    const kept = [];
    // A line does not begin with a comma or a bracket that closes, and does not end with one that opens.
    for (const one of words) {
      if (kept.length && (/^[^\p{L}\p{N}\p{Ps}\p{Pi}]+$/u.test(one) || /[\p{Ps}\p{Pi}]$/u.test(kept.at(-1)))) kept[kept.length - 1] += one;
      else kept.push(one);
    }
    return kept.flatMap((one) => (tooLong(one) ? [...one] : [one]));
  });

/** A text in at most `most` lines, with … where it was cut. */
const wrap = (pen, text, width, most) => {
  const fits = (said) => pen.measureText(said.trimEnd()).width <= width;
  const lines = [""];
  for (const piece of pieces(text, (word) => !fits(word))) {
    if (!lines.at(-1) || fits(lines.at(-1) + piece)) lines[lines.length - 1] += piece;
    else lines.push(piece);
  }
  if (lines.length <= most) return lines.map((line) => line.trimEnd());
  const kept = lines.slice(0, most);
  let end = [...kept[most - 1].trimEnd()];
  while (end.length && !fits(`${end.join("")}…`)) end = end.slice(0, -1);
  kept[most - 1] = `${end.join("").trimEnd()}…`;
  return kept.map((line) => line.trimEnd());
};

/** One line, whatever somebody typed. */
const oneLine = (text) => String(text ?? "").replace(/[\s\p{Cc}]+/gu, " ").trim();

/**
 * A label as a picture: { src, width, height, module }, the last three in millimetres. `label` has the `name`, the
 * `url`, and if they are wanted the `place` and the `rule`. The label grows when the code needs more room for a long address.
 */
export const draw = (label, size, { font, rtl }) => {
  const wanted = SIZES[size];
  const rows = encode(label.url);
  const across = rows.length + 2 * QUIET;
  const module = Math.max(Math.floor((wanted.code * DOTS) / across), Math.ceil(MODULE * DOTS));
  const box = Math.max(wanted.code * DOTS, module * across);
  const edge = DOTS / 2;
  const canvas = document.createElement("canvas");
  canvas.width = wanted.width * DOTS + box - wanted.code * DOTS;
  canvas.height = Math.max(wanted.height * DOTS, box + 2 * edge);
  const pen = canvas.getContext("2d");
  pen.fillStyle = "#fff";
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.fillStyle = "#000";

  const inside = (box - module * rows.length) / 2;
  const left = Math.floor((rtl ? canvas.width - edge - box : edge) + inside);
  const top = Math.floor((canvas.height - module * rows.length) / 2);
  rows.forEach((row, y) => row.forEach((dark, x) => dark && pen.fillRect(left + x * module, top + y * module, module, module)));

  // The light edge of the code is the space between it and the text.
  const width = canvas.width - box - 3 * edge;
  const start = rtl ? canvas.width - 2 * edge - box : 2 * edge + box - edge / 2;
  const room = canvas.height - 3 * edge;
  const lines = [];
  let high = 0;
  const write = (said, weight, mm, most) => {
    const text = oneLine(said);
    const line = mm * DOTS * 1.22;
    const fit = Math.min(most, Math.floor((room - high - (lines.length ? line / 3 : 0)) / line));
    if (!text || fit < 1) return;
    if (lines.length) high += line / 3;
    const face = `${weight} ${mm * DOTS}px ${font}`;
    pen.font = face;
    // Each text goes the way of its own first letter, as in the panel.
    const strong = /[\p{L}]/u.exec(text)?.[0] ?? "";
    const direction = (strong ? /[\p{Script=Hebrew}\p{Script=Arabic}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}]/u.test(strong) : rtl) ? "rtl" : "ltr";
    for (const one of wrap(pen, text, width, fit)) {
      lines.push({ one, face, direction, y: high + line * 0.8 });
      high += line;
    }
  };
  write(label.name, 700, wanted.name, wanted.lines);
  write(label.place, 400, wanted.text, 2);
  write(label.rule, 400, wanted.text, 20);
  const above = (canvas.height - high) / 2;
  pen.textAlign = rtl ? "right" : "left";
  for (const { one, face, direction, y } of lines) {
    pen.font = face;
    pen.direction = direction;
    pen.fillText(one, start, above + y);
  }
  return { src: canvas.toDataURL("image/png"), width: canvas.width / DOTS, height: canvas.height / DOTS, module: module / DOTS };
};

/* ---------------------------------------------------------------- printing */

const PRINTED = "off-duty-labels";
/*
 * The labels are put beside everything Home Assistant has on the page, and only they are printed. Not from a frame
 * or a window of their own: some browsers print the page around a frame, and an app opens no windows.
 * On paper they are side by side, with a line to cut along. On a roll or a sheet of a label printer each is a page.
 */
const PRINT_STYLE = `
@media screen { #${PRINTED} { display: none !important; } }
@media print {
  @page { margin: 0; }
  html, body { display: block !important; width: auto !important; height: auto !important; min-height: 0 !important; margin: 0 !important; padding: 0 !important; overflow: visible !important; background: #fff !important; color-scheme: light !important; }
  body > * { display: none !important; }
  body > #${PRINTED} { display: block !important; position: static; margin: 0; padding: 0; font-size: 0; line-height: 0; text-align: start; }
  #${PRINTED} span { display: inline-block; padding: 5mm; }
  #${PRINTED} img { display: block; outline: .2mm dashed #999; }
}
@media print and (min-width: 140mm) { body > #${PRINTED} { padding: 0 5mm; } }
@media print and (max-width: 139.9mm) {
  #${PRINTED} span { display: block; padding: 0; break-after: page; } #${PRINTED} span:last-child { break-after: auto; }
  #${PRINTED} img { max-width: 100%; height: auto !important; margin: 0 auto; outline: 0; }
}`;

const clear = () => {
  for (const old of document.querySelectorAll(`#${PRINTED}, style[data-for=${PRINTED}]`)) old.remove();
};

/** Print pictures of `draw`. They stay on the page until `clear`: a phone reads the page after print() is over. */
const print = async (pictures) => {
  clear();
  const style = document.createElement("style");
  style.dataset.for = PRINTED;
  style.textContent = PRINT_STYLE;
  document.head.append(style);
  const box = document.createElement("div");
  box.id = PRINTED;
  for (const { src, width, height } of pictures) {
    const cell = document.createElement("span");
    const image = new Image();
    image.src = src;
    image.alt = "";
    image.style.cssText = `width: ${width}mm; height: ${height}mm;`;
    cell.append(image);
    box.append(cell);
  }
  document.body.append(box);
  await Promise.all([...box.querySelectorAll("img")].map((image) => image.decode()));
  let began = false;
  const note = () => (began = true);
  window.addEventListener("beforeprint", note, { once: true });
  window.print();
  // Where there is no printing (the apps of Home Assistant), print() does nothing and says nothing.
  await new Promise((done) => setTimeout(done, 1500));
  window.removeEventListener("beforeprint", note);
  return began;
};

/* ---------------------------------------------------------------- the dialog */

export const STYLE = `
.labels { display: grid; gap: 16px; margin: 12px 0; } .labels figure { margin: 0; } .labels img { display: block; max-width: 100%; height: auto; border: 1px solid var(--line); border-radius: 4px; background: #fff; -webkit-touch-callout: default; }
.labels figcaption { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0 12px; color: var(--muted); font-size: 12px; }
.labelset { margin: 4px 0 12px; } .labelset legend { font-weight: 500; } .labelset .tick { display: flex; } .labelset .tick span { min-width: 0; overflow-wrap: anywhere; } .labelset small { display: block; }
`;

/** The addresses Home Assistant has, each once, the one that is open first. Only where it is: no path, name or password. */
export const addresses = (open, others) => {
  const found = [open];
  for (const other of others) {
    try {
      const { protocol, origin } = new URL(other);
      if (/^https?:$/.test(protocol) && !found.includes(origin)) found.push(origin);
    } catch {
      // None, or not an address.
    }
  }
  return found;
};

/**
 * The dialog for the labels of `devices` ({ id, name, rule, place }). `say` brings what the panel has: t, esc, `open`
 * for a dialog, `save` for a file, the `font`, `rtl`, and the `addresses` Home Assistant can be reached at.
 */
export const ask = (say, devices) => {
  const { t, esc } = say;
  const one = devices.length === 1;
  const size = (value, label) => `<label><input type="radio" name="label_size" value="${value}" ${value === "small" ? "checked" : ""}><span>${label}</span></label>`;
  const tick = (name, label, on) => `<label class="tick"><input type="checkbox" name="${name}" ${on ? "checked" : ""}><span>${label}</span></label>`;
  const places = say.addresses.length > 1
    ? say.addresses.map((address, at) => `<label class="tick"><input type="radio" name="label_address" value="${at}" ${at ? "" : "checked"}><span><bdi dir="ltr">${esc(address)}</bdi>${at ? "" : `<small>${t("The one you use now")}</small>`}</span></label>`).join("")
    : `<div><bdi dir="ltr">${esc(say.addresses[0])}</bdi></div>`;
  const dialog = say.open(`<h2 id="title" tabindex="-1">${one ? `${t("QR label")}<small class="whose">${esc(devices[0].name)}</small>` : t("QR labels")}</h2>
    <div class="body"><div class="seg" role="radiogroup" aria-label="${t("Size")}">${size("small", t("Small"))}${size("large", t("Large"))}</div>
      <fieldset class="labelset"><legend>${t("On the label")}</legend>${tick("label_rule", t("Rule"), true)}${devices.some((d) => d.place) ? tick("label_place", t("Where it is kept"), false) : ""}
        <small>${t("Anybody who walks past can read it.")}</small></fieldset>
      <fieldset class="labelset"><legend>${t("Address in the code")}</legend>${places}
        <small>${t("The label only works where this address works, and for somebody who can sign in there.")}</small></fieldset>
      <div class="labels"><p>${t("Loading…")}</p></div></div>
    <div class="acts"><span class="gap"></span><button class="btn" type="button" data-do="close">${t("Close")}</button>
      <button class="btn fill" type="button" data-label="print">${t("Print")}</button></div>`);
  const form = dialog.querySelector("form");
  const box = form.querySelector(".labels");
  let pictures = [];
  let drawn; // done when all of them are there
  let turn = 0;
  const show = async () => {
    const mine = ++turn;
    const chosen = (name) => form.querySelector(`[name=${name}]:checked`);
    const [size, rule, place] = [chosen("label_size").value, chosen("label_rule"), chosen("label_place")];
    const origin = say.addresses[Number(chosen("label_address")?.value ?? 0)];
    const made = (pictures = []);
    let since = performance.now();
    const figures = [];
    for (const [at, d] of devices.entries()) {
      const about = { name: d.name, rule: rule ? d.rule : "", place: place ? d.place : "", url: `${origin}/off-duty?device=${encodeURIComponent(d.id)}` };
      const { src, width, height } = (made[at] = draw(about, size, say));
      figures.push(`<figure><img src="${src}" style="width: ${width}mm" alt="${esc([about.name, about.place, about.rule, about.url].filter(Boolean).join(". "))}">
        <figcaption><bdi dir="ltr">${say.number(width)} × ${say.number(height)} mm</bdi><button class="btn" type="button" data-label="save" data-at="${at}" aria-label="${t("Save picture")}: ${esc(d.name)}">${t("Save picture")}</button></figcaption></figure>`);
      // A hundred of them take a second or two: the page goes on meanwhile, and another choice begins anew.
      if (performance.now() - since < 50) continue;
      await new Promise((go) => setTimeout(go));
      if (mine !== turn) return;
      since = performance.now();
    }
    box.innerHTML = figures.join("");
  };
  drawn = show();
  form.addEventListener("change", () => {
    // Another choice of what to print is nothing to save.
    say.unchanged();
    drawn = show();
  });
  form.addEventListener("click", async (ev) => {
    const button = ev.target.closest("[data-label]");
    if (!button) return;
    if (button.dataset.label === "save") {
      const at = Number(button.dataset.at);
      const name = oneLine(devices[at].name).replace(/[^\p{L}\p{M}\p{N}]+/gu, "-").replace(/^-|-$/g, "").slice(0, 60);
      return save(say, `off-duty-label${name ? `-${name}` : ""}.png`, pictures[at].src);
    }
    form.querySelector(".error")?.remove();
    button.disabled = true;
    await drawn;
    const printed = await print(pictures).catch(() => false);
    button.disabled = false;
    if (form.isConnected && !printed) say.fail(new Error(t("No print window? Then this app cannot print. Save the picture and print that.")));
  });
  dialog.addEventListener("close", clear, { once: true });
};

/** Save a picture. On a phone or tablet by the menu for sharing where there is one, which also leads to the apps of label printers. */
const save = async (say, name, src) => {
  const bytes = Uint8Array.from(atob(src.split(",")[1]), (c) => c.charCodeAt(0));
  const files = [new File([bytes], name, { type: "image/png" })];
  if (window.matchMedia("(pointer: coarse)").matches && navigator.canShare?.({ files })) {
    try {
      return await navigator.share({ files });
    } catch (err) {
      // Closed without choosing anything.
      if (err?.name === "AbortError") return undefined;
    }
  }
  return say.save(name, bytes, "image/png");
};
