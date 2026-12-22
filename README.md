# Off Duty

**Home Assistant treats a device you switched off on purpose as a broken one.** The TV in standby, the
printer behind a smart plug, the fountain that is off all winter, the solar inverter at night: each
one shows up as a failed integration, retries its connection over and over and fills the log.

Off Duty knows which devices are off on purpose. While a device is off duty, Off Duty unloads its
integration, so nothing retries, nothing logs errors and nothing shows as failed. The device's
entities stay where they are and read `unavailable`. When the device should be back, Off Duty sets
the integration up again after a short boot delay.

It also does the reverse: mark a device **must stay on** (a freezer plug, a leak sensor) and Off Duty
raises a Repairs issue when it goes missing.

> **Status:** early development. Not in the Marketplace yet.

## When a device is off duty

Each watched device has one rule:

| Rule | Example |
| --- | --- |
| Its plug is off | A printer behind `switch.printer_plug` |
| Its plug draws less than a number of watts for a number of minutes | A TV on a metering plug, under 3 W for 2 min |
| Between two dates, every year | A garden fountain, 1 Nov to 31 Mar |
| While the sun is down | A solar inverter |
| A switch Off Duty creates for you | `switch.off_duty_guest_room_tv`, flipped by your automations |
| By hand | The `off_duty.set` action, until a date, until cleared, or until the device is seen again |
| Must stay on | Never off duty. Raises a Repairs issue when it goes missing |

## How it keeps things quiet

Off Duty unloads the device's integration entry, the same as Home Assistant does when you reload an
integration, but without setting it up again. The entry shows as *Not loaded*, its retries stop and
its entities are written back as `unavailable`. Nothing is disabled, removed or renamed.

It only unloads an entry that belongs to the watched device alone (a TV, a printer, an ESPHome node,
WLED, most Wi-Fi devices). A hub that runs many devices from one entry, such as Zigbee2MQTT, ZHA or
Hue, is never unloaded: its devices are marked off duty, and nothing else changes. Off Duty never
unloads `mqtt`, `zha`, `hue`, `zwave_js`, `matter`, `hassio`, `backup`, `cloud`, `recorder` or itself.

Removing or disabling Off Duty sets up every entry it unloaded.

## What you get

- `binary_sensor.off_duty_<device>`: on while the device is off on purpose. Attributes: `reason`,
  `since`, `rule`, `unloaded`. Use it in a card's visibility condition to hide tiles while the
  device is off.
- `binary_sensor.off_duty_<device>_missing` for each must-stay-on device.
- `sensor.off_duty_devices_off_duty` and `sensor.off_duty_devices_missing`.
- Events `off_duty_changed` and `off_duty_missing`.
- Actions `off_duty.set`, `off_duty.clear` and `off_duty.wake`.

## Setup

Add **Off Duty** from *Settings → Devices & services*, then choose **Configure** to add devices and
their rules.

## Licence

MIT
