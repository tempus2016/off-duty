// The page of the demo: the real panel of Off Duty, the invented house it shows, and the bar above it.
// off-duty-*.js and i18n/ beside this file are links to custom_components/off_duty/www, so this is always the panel of this version.
import { ICONS } from "./icons.js";
import { createHouse, SWITCHES } from "./house.js";

const LANGUAGES = ["en", "cs", "da", "de", "es", "fi", "fr", "hu", "it", "ja", "ko", "nb", "nl", "pl", "pt", "pt-BR", "ru", "sv", "tr", "uk", "zh-Hans"];
const find = (id) => document.getElementById(id);

// Home Assistant brings this element. Here it draws the icons the panel uses, from icons.js.
customElements.define("ha-icon", class extends HTMLElement {
  static observedAttributes = ["icon"];
  connectedCallback() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this.attributeChangedCallback();
  }
  attributeChangedCallback() {
    if (!this.shadowRoot) return;
    const path = ICONS[this.getAttribute("icon")?.replace("mdi:", "")] || "";
    this.shadowRoot.innerHTML = `<style>:host { display: inline-flex; width: var(--mdc-icon-size, 24px); height: var(--mdc-icon-size, 24px); } svg { fill: currentColor; }</style><svg viewBox="0 0 24 24" width="100%" height="100%" aria-hidden="true"><path d="${path}"/></svg>`;
  }
});

let saidTimer;
const say = (text) => {
  const box = find("said");
  clearTimeout(saidTimer);
  box.textContent = text;
  if (box.showPopover) {
    // Again, to come above a dialog that was opened since.
    if (box.matches(":popover-open")) box.hidePopover();
    box.showPopover();
  }
  saidTimer = setTimeout(() => {
    box.hidePopover?.();
    box.textContent = "";
  }, 6000);
};
if (HTMLElement.prototype.showPopover) find("said").popover = "manual";

/* Light or dark: as the page around it, or as that page was set last. */
const outside = window.parent === window ? null : window.parent.document.body;
const isDark = () => {
  let scheme = outside?.dataset.mdColorScheme;
  if (!outside) {
    try {
      scheme = JSON.parse(localStorage.getItem(`${new URL("../..", location.href).pathname}.__palette`))?.color?.scheme;
    } catch {
      // Nothing was chosen, or the browser does not say.
    }
  }
  return scheme ? scheme === "slate" : matchMedia("(prefers-color-scheme: dark)").matches;
};

const languageNow = () => {
  const [asked] = [new URLSearchParams(location.search).get("lang"), ...navigator.languages].filter(Boolean);
  return asked || "en";
};
/** Which of the list that is: "de-AT" is "de", and "no" is "nb". */
const listed = (tag) => LANGUAGES.find((one) => one.toLowerCase() === tag.toLowerCase()) || LANGUAGES.find((one) => one.split("-")[0] === tag.split("-")[0].replace(/^(no|nn)$/, "nb")) || "en";

const begin = async () => {
  // On a phone the page hides this frame. Then the panel is not loaded, unless the window gets wider.
  while (outside && !window.frameElement.getClientRects().length) await new Promise((go) => window.parent.addEventListener("resize", go, { once: true }));
  await import("./off-duty-panel.js");
  const Panel = customElements.get("off-duty-panel");
  const element = document.createElement("off-duty-panel");
  const drawSwitches = () => {
    for (const button of find("house").children) button.setAttribute("aria-checked", String(house.isOn(button.dataset.id)));
  };
  const show = () => (element.hass = { ...house.hass, themes: { darkMode: isDark() } });
  const house = createHouse({
    panel: Panel, say, language: languageNow(),
    changed: (states) => {
      if (!states || !element.isConnected) return;
      show();
      drawSwitches();
    },
  });
  for (const [id, name] of SWITCHES) {
    const button = Object.assign(document.createElement("button"), { type: "button" });
    button.dataset.id = id;
    button.setAttribute("role", "switch");
    button.append(name, document.createElement("i"));
    button.addEventListener("click", () => house.flip(id));
    find("house").append(button);
  }
  drawSwitches();

  const dress = () => {
    document.documentElement.classList.toggle("dark", isDark());
    show();
  };
  if (outside) new MutationObserver(dress).observe(outside, { attributes: true, attributeFilter: ["data-md-color-scheme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", dress);

  const names = (tag) => new Intl.DisplayNames([tag], { type: "language" }).of(tag);
  find("language").append(...LANGUAGES.map((tag) => new Option(names(tag), tag)));
  find("language").value = listed(languageNow());
  find("language").addEventListener("change", (ev) => {
    house.language = ev.target.value;
    show();
  });
  find("again").addEventListener("click", () => location.replace(location.pathname + location.search.replace(/[?&](device|edit)=[^&]*/g, "")));

  // What Home Assistant does around the panel.
  element.addEventListener("hass-notification", (ev) => say(ev.detail.message));
  element.addEventListener("hass-more-info", () => say("This is a demo: Home Assistant shows more about this entity here."));
  element.addEventListener("click", (ev) => {
    const link = ev.composedPath().find((el) => el.localName === "a");
    if (!link?.getAttribute("href")?.startsWith("/")) return;
    ev.preventDefault();
    say("This is a demo: this link opens another page of Home Assistant.");
  });

  dress();
  document.querySelector("main").replaceChildren(element);
  // In Home Assistant the panel has the whole window. Here the bar is above it.
  const fit = new CSSStyleSheet();
  fit.replaceSync(":host { display: block; height: 100%; } .app { height: 100%; }");
  element.shadowRoot.adoptedStyleSheets.push(fit);
  setInterval(() => document.hidden || house.tick(), 1000);
};

document.documentElement.classList.toggle("dark", isDark());
find("back").hidden = Boolean(outside);
begin().catch((err) => {
  console.error(err);
  find("loading").textContent = "The demo could not be loaded. Load the page again, or try another browser.";
});
