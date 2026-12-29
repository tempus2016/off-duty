/*
 * The editor of the wrapper, custom:off-duty-wrap in off-duty-card.js, which loads this file when somebody opens it.
 *
 * Two fields of its own, and for the card in it the editor and the card picker of Home Assistant, as its own cards
 * that hold a card use them (hui-conditional-card-editor). Those two are not made for others, so when they are not
 * there createEditor() gives nothing, and Home Assistant draws the form of the wrapper: there the card is YAML.
 */

const PARTS = ["ha-form", "hui-card-element-editor", "hui-card-picker"];
const WAIT_MS = 5000;

/** Have Home Assistant load its editors: they come with the one of a card that holds cards. */
const loadParts = async () => {
  if (PARTS.every((name) => customElements.get(name))) return;
  const { createCardElement } = await window.loadCardHelpers();
  createCardElement({ type: "vertical-stack", cards: [] });
  await customElements.whenDefined("hui-vertical-stack-card");
  await customElements.get("hui-vertical-stack-card").getConfigElement();
  await Promise.all(PARTS.map((name) => customElements.whenDefined(name)));
};

const STYLE = `
off-duty-wrap-editor { display: block; }
off-duty-wrap-editor .card { margin-top: 24px; padding: 12px; border: 1px solid var(--divider-color); border-radius: 12px; }
off-duty-wrap-editor .top { display: flex; flex-wrap: wrap; gap: 0 8px; align-items: center; margin-bottom: 8px; }
off-duty-wrap-editor h3 { flex: 1; margin: 0; font-size: 16px; font-weight: 500; }
off-duty-wrap-editor .top button { min-height: 44px; padding: 0 12px; border: 0; border-radius: 22px; background: none; color: var(--primary-color); font: inherit; font-weight: 500; cursor: pointer; }
off-duty-wrap-editor .top button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
off-duty-wrap-editor .top button[disabled] { color: var(--disabled-text-color); cursor: default; }
`;

class WrapEditor extends HTMLElement {
  setConfig(config) {
    if (config.card !== undefined && (typeof config.card !== "object" || !config.card)) throw new Error("No card configured");
    this._config = config;
    this._draw();
  }

  set hass(hass) {
    this._hass = hass;
    this._draw();
  }

  /** The dashboard, which the editors of some cards need. */
  set lovelace(lovelace) {
    this._lovelace = lovelace;
    this._draw();
  }

  get lovelace() {
    return this._lovelace;
  }

  focusYamlEditor() {
    this._editor?.focusYamlEditor?.();
  }

  _changed(change) {
    const config = { ...this._config, ...change };
    for (const name of Object.keys(config)) if (config[name] === undefined || config[name] === "") delete config[name];
    // The editor of a card says what it has when it is opened too.
    if (JSON.stringify(config) === JSON.stringify(this._config)) return;
    this._config = config;
    this._draw();
    this.dispatchEvent(new CustomEvent("config-changed", { bubbles: true, composed: true, detail: { config } }));
  }

  _word(key, english) {
    return this._hass.localize(`ui.panel.lovelace.editor.${key}`) || english;
  }

  _build() {
    const { form } = this._say;
    this.innerHTML = `<style>${STYLE}</style><div class="own"></div><div class="card"><div class="top"><h3></h3><button type="button" class="mode"></button><button type="button" class="other"></button></div><div class="in"></div></div>`;
    this._form = document.createElement("ha-form");
    Object.assign(this._form, { computeLabel: form.computeLabel, computeHelper: form.computeHelper });
    this._form.addEventListener("value-changed", (ev) => {
      ev.stopPropagation();
      const { device, when_off } = ev.detail.value;
      this._changed({ device, when_off });
    });
    this.querySelector(".own").append(this._form);
    this.querySelector("h3").textContent = this._word("card.conditional.card", "Card");
    this.querySelector(".other").textContent = this._word("card.conditional.change_type", "Change type");
    this.querySelector(".other").addEventListener("click", () => this._changed({ card: {} }));
    this.querySelector(".mode").addEventListener("click", () => this._editor.toggleMode());
  }

  /** The sensors of devices that must stay on are left out of the list: nothing is done for those. */
  _schema() {
    const hass = this._hass;
    const not = Object.values(hass.states).filter((state) => state.entity_id.startsWith("binary_sensor.") && hass.entities?.[state.entity_id]?.platform === "off_duty" && !this._say.isOffDutySensor(hass, state)).map((state) => state.entity_id).sort();
    if (this._not === not.join()) return;
    this._not = not.join();
    const [device, when] = this._say.form.schema;
    this._form.schema = [{ ...device, selector: { entity: { ...device.selector.entity, exclude_entities: not } } }, when];
  }

  _draw() {
    if (!this._hass || !this._config) return;
    if (!this._form) this._build();
    this._schema();
    this._form.hass = this._hass;
    this._form.data = { when_off: "dim", ...this._config };
    const { card = {} } = this._config;
    const picked = card.type !== undefined;
    if (!this._part || picked !== Boolean(this._editor)) this._swap(picked);
    this._part.hass = this._hass;
    this._part.lovelace = this._lovelace;
    if (picked) this._part.value = card;
  }

  /** The editor of the card, or the picker while there is none. */
  _swap(picked) {
    const part = document.createElement(picked ? "hui-card-element-editor" : "hui-card-picker");
    this._part = part;
    this._editor = picked ? part : null;
    part.addEventListener("config-changed", (ev) => {
      ev.stopPropagation();
      if (part === this._part) this._changed({ card: ev.detail.config });
    });
    const mode = this.querySelector(".mode");
    const say = (visual, can = true) => {
      mode.textContent = visual ? this._word("edit_card.show_code_editor", "Show code editor") : this._word("edit_card.show_visual_editor", "Show visual editor");
      mode.disabled = !can;
    };
    part.addEventListener("GUImode-changed", (ev) => {
      ev.stopPropagation();
      say(ev.detail.guiMode, ev.detail.guiModeAvailable);
    });
    say(true);
    for (const button of this.querySelectorAll(".top button")) button.hidden = !picked;
    this.querySelector(".in").replaceChildren(part);
  }
}

/** The editor, or nothing when Home Assistant does not have the parts of it. `say` is what off-duty-card.js knows. */
export const createEditor = async (say) => {
  const there = await Promise.race([
    loadParts().then(() => true, () => false),
    new Promise((resolve) => setTimeout(resolve, WAIT_MS, false)),
  ]);
  if (!there) return undefined;
  if (!customElements.get("off-duty-wrap-editor")) customElements.define("off-duty-wrap-editor", WrapEditor);
  const editor = document.createElement("off-duty-wrap-editor");
  editor._say = say;
  return editor;
};
