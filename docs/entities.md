# Entities

All of them belong to one service device named *Off Duty*.

| Entity | For | State |
| --- | --- | --- |
| `binary_sensor.off_duty_<device>` | Each device with an off-duty rule | `on` while it is off on purpose |
| `binary_sensor.off_duty_<device>_missing` | Each must-stay-on device | `on` while it is missing or switched off |
| `binary_sensor.off_duty_<device>` | Each must-stay-on device | `on` while [somebody is working on it](must-stay-on.md#working-on-it). See below |
| `switch.off_duty_<device>` | Each device with the rule *With a switch for automations* | `on` means off duty |
| `switch.off_duty_paused` | Off Duty | `on` while Off Duty is [paused](pause.md). Turning it on pauses until you turn it off |
| `sensor.off_duty_<device>_uptime` | Each must-stay-on device | The percentage of the last 30 days it was [there](must-stay-on.md#uptime). See below |
| `sensor.off_duty_devices_off_duty` | Off Duty | How many devices are off duty |
| `sensor.off_duty_devices_missing` | Off Duty | How many must-stay-on devices are missing or switched off |

The two counts have a `devices` attribute with the names.

`switch.off_duty_paused` has `until`, the moment a pause ends by itself (empty for one that lasts until you resume), and `devices`, how many devices would be off duty now.

Home Assistant names new entities in its own language, so an entity id can end differently on yours. Existing ids do not change.

## Attributes of `binary_sensor.off_duty_<device>`

| Attribute | Meaning |
| --- | --- |
| `device_id` | The watched device |
| `rule` | `plug_off`, `plug_power`, `times`, `dates`, `sun_down`, `entity`, `follows`, `away`, `calendar`, `no_answer`, `template`, `switch` or `manual`. With [more than one condition](rules.md#more-than-one-condition): the kind of the first one |
| `reason` | Why it is off duty, for example `Its plug is off (switch.printer_plug)`. Empty while it is on duty |
| `since` | When it last went off or back on duty |
| `unloaded` | `true` while its integration is unloaded. `false` while the sensor is on means that the device is [marked only](how-it-works.md#marked-only) |
| `note` | What Off Duty is doing, such as `Integration unloaded`, or why the device is marked only, such as `Marked only, integration stays loaded` for a rule with [Only mark it](rules.md#only-mark-it) |
| `not_back` | `true` while the *did not come back* alert is active |
| `woken_until` | When a [wake for a while](rules.md#wake-for-a-while) ends. Empty otherwise |
| `included_devices` | The device ids of the devices that follow this one's rule (*Include all devices of this integration*). They have no sensor of their own |
| `trial` | `true` while the rule is [on trial](rules.md#try-a-rule-first). The sensor then stays `off` whatever the rule says, and only turns `on` for something set by hand or a holiday |
| `paused` | `true` while Off Duty is [paused](pause.md) and this device would be off duty without that. The sensor is then `off` |
| `automations_off` | The entity ids of the [automations Off Duty switched off](rules.md#switch-automations-off-too) for this device, and will switch on again |
| `from` | Where the rule is from when it is not the device's own: `label:<label id>` or `area:<area id>`. See [a rule for a label or a room](rules.md#a-rule-for-a-label-or-a-room). Empty otherwise |

Reasons and notes are always in English, so automations can rely on them.

## Attributes of `binary_sensor.off_duty_<device>_missing`

| Attribute | Meaning |
| --- | --- |
| `device_id` | The watched device |
| `rule` | `must_stay_on` |
| `unavailable_since` | When it became unavailable |
| `switched_off` | `true` when the alert is about its switch |
| `cause` | While the device shares [one alert with others](alerts-and-notifications.md#one-alert-for-one-cause): `kind` (`hub`, `integration` or `everything`) and `name` of the cause. Empty for a device with its own alert |
| `maintenance` | `true` while [somebody is working on it](must-stay-on.md#working-on-it). The sensor is then `off`, whatever the device does |
| `maintenance_until` | When that work ends by itself. Empty for work without an end |
| `battery_low` | `true` while the [low battery warning](must-stay-on.md#low-battery-and-gone-quiet) is on. The sensor itself stays `off` for it |
| `battery` | The battery in percent, the lowest when the device has several, as last read. Empty when the rule does not watch the battery, or when the device only has a sensor that says *low* |
| `quiet` | `true` while the device [has gone quiet](must-stay-on.md#gone-quiet). The sensor itself stays `off` for it |
| `last_heard` | When the device last sent something. Only filled while `quiet` is `true`: otherwise it would change with every message |

This sensor is for a device that is gone, so the two warnings do not turn it on. To act on them, use the attributes in a state trigger, or the [events](actions-and-events.md#events) `off_duty_battery_low` and `off_duty_quiet`.

## Attributes of `sensor.off_duty_<device>_uptime` { #uptime-sensor }

The state is a percentage with 2 decimals, over the last 30 days or the days there are numbers for. It is `unknown` until one hour is known. [What counts](must-stay-on.md#uptime) is on the must-stay-on page.

| Attribute | Meaning |
| --- | --- |
| `device_id` | The watched device |
| `days_7` | The same percentage over the last 7 days |
| `outages_30` | How many outages of a minute or longer in the last 30 days |
| `outages_7` | The same for the last 7 days |
| `downtime_30` | Seconds down in the last 30 days, short outages included |
| `maintenance_30` | Seconds somebody was [working on it](must-stay-on.md#working-on-it) in the last 30 days. Not in the percentage |
| `since` | The first day there are numbers for, as a date |

While the device is down the sensor changes about once a minute, not on every look.

## `binary_sensor.off_duty_<device>` of a must-stay-on device

A must-stay-on device is never off duty, so this sensor is `off`. It turns `on` while somebody is [working on the device](must-stay-on.md#working-on-it): for that time the device is off on purpose. Whatever reads the off-duty sensors, such as a dashboard that hides devices that are off on purpose, then treats it like any other. Nothing is unloaded for it.

| Attribute | Meaning |
| --- | --- |
| `device_id` | The watched device |
| `rule` | `maintenance` |
| `reason` | `Being worked on` while it is on. Empty otherwise |
| `since` | When the work started. Empty otherwise |
| `maintenance_until` | When the work ends by itself. Empty for work without an end |
| `unloaded` | Always `false` |
| `included_devices` | Always empty |

When you give the device an off-duty rule later, this sensor stays and becomes the one described above.
