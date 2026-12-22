# Security

## What Off Duty can do

Off Duty runs inside Home Assistant Core, with the same access as any other integration. It
uses that access for one thing beyond its own entities: it **unloads and sets up other
integrations' config entries**, the same as Reload does in the UI.

- It only unloads an entry when every device on that entry is one you told it to watch, and
  all of them are off duty. Hubs and core parts of Home Assistant (`mqtt`, `zha`, `hue`,
  `zwave_js`, `matter`, `hassio`, `backup`, `cloud`, `recorder` and others) are never unloaded.
- It never disables, removes or changes another integration's entry, device or entities.
- Disabling or removing Off Duty sets up every entry it unloaded.

Its log, overrides and switch states are kept in Home Assistant's `.storage` folder, which is
included in backups. It makes no network requests and sends nothing anywhere.

## Who can use it

The panel, its WebSocket commands and the options flow are for administrators only. The `off_duty.set`,
`off_duty.clear` and `off_duty.wake` actions can be called by automations and scripts, and by
any user who can call actions. The worst they can do is unload or set up the integration of a
device you already told Off Duty to watch.

## Reporting something

Please report privately through [GitHub's advisory form][advisory] rather than opening an
issue, and give it a few days before saying anything publicly.

Useful things to include: what an attacker would gain, how to reproduce it, and the Off Duty
and Home Assistant versions. A proof of concept is welcome but not required.

[advisory]: https://github.com/tempus2016/off-duty/security/advisories/new
