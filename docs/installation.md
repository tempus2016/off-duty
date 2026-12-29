# Installation

Off Duty needs **Home Assistant 2026.10** or newer. You can [try the panel in the browser](try-it.md) first, with an invented house.

## From the Marketplace

Off Duty is not in the default catalogue yet, so add it as a custom repository:

1. Go to **Settings → Marketplace**. Before Home Assistant 2026.11 this is **HACS** in the sidebar.
2. Choose **⋮ → Custom repositories**.
3. Add `https://github.com/tempus2016/off-duty` with the type **Integration**.
4. Search for **Off Duty** and choose **Download**.
5. Restart Home Assistant.

[![Open Off Duty in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tempus2016&repository=off-duty&category=integration)

## By hand

1. Download [`off_duty.zip`](https://github.com/tempus2016/off-duty/releases/latest/download/off_duty.zip) from the latest release.
2. Unpack it into a new folder `<config>/custom_components/off_duty`. The zip has no folder of its own: `manifest.json` must end up directly in `off_duty`.
3. Restart Home Assistant.

## Add the integration

Go to **Settings → Devices & services → Add integration** and choose **Off Duty**. There is nothing to fill in. **Off Duty** then appears in the sidebar for administrators. Other users can be allowed to look later: [Who sees the panel](the-panel.md#who-sees-the-panel).

[![Add Off Duty](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=off_duty)

Next: [Quick start](quick-start.md).

## Updating

The Marketplace offers new versions by itself. Installed by hand, replace the files in the folder with the ones from the new zip. Restart Home Assistant either way. Your rules, settings and log stay.

## Removing it

Delete Off Duty from **Settings → Devices & services**. It starts every [app it had stopped](rules.md#stop-an-app-too) and sets up every integration it had unloaded, then deletes its rules and its log. Disabling it also sets everything up again, but keeps your rules.

Remove or disable it there *before* you delete its files. Without its files nobody starts an app again that it had stopped.
