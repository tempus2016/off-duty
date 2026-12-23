// The plugs on the front page: what Home Assistant shows, without and with Off Duty.
const STATES = {
  printer: {
    on: [["", "Working"], ["", "On duty"]],
    off: [["bad", "Failed setup, will retry"], ["rest", "Off duty: its plug is off"]],
  },
  freezer: {
    on: [["", "Working"], ["good", "Must stay on, and it is"]],
    off: [["bad", "Unavailable, no alert"], ["alert", "Alert: Freezer is switched off"]],
  },
};
STATES.tv = STATES.printer;

// One listener on the document: the theme swaps the page without loading it again.
document.addEventListener("click", (event) => {
  const plug = event.target.closest("#demo .plug");
  if (!plug) return;
  const on = plug.getAttribute("aria-checked") !== "true";
  plug.setAttribute("aria-checked", String(on));
  const device = plug.closest(".dev");
  device.querySelectorAll("dl > div").forEach((cell, i) => {
    const [kind, text] = STATES[device.dataset.device][on ? "on" : "off"][i];
    cell.className = kind;
    cell.querySelector("dd").textContent = text;
  });
});
