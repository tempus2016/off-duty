# Entities

All of them belong to one service device named *Off Duty*.

| Entity | For | State |
| --- | --- | --- |
| `binary_sensor.off_duty_<device>` | Each device with an off-duty rule | `on` while it is off on purpose |
| `binary_sensor.off_duty_<device>_missing` | Each must-stay-on device | `on` while it is missing or switched off |
| `binary_sensor.off_duty_<device>` | Each must-stay-on device | `on` while [somebody is working on it](must-stay-on.md#working-on-it). See below |
| `button.off_duty_<device>_wake` | Each device with an off-duty rule | Press it to [wake the device](#wake-button-and-switch) |
| `switch.off_duty_<device>_manual` | Each device with an off-duty rule | `on` while the device is [set off duty by hand](#wake-button-and-switch). Turn it on to set it off duty, off to give it back to its rule |
| `switch.off_duty_<device>` | Each device with the rule *With a switch for automations* | `on` means off duty |
| `switch.off_duty_paused` | Off Duty | `on` while Off Duty is [paused](pause.md). Turning it on pauses until you turn it off |
| `switch.off_duty_holiday` | Off Duty | `on` while [holiday mode](holiday-mode.md) is on. See [the holiday switch](#the-holiday-switch) |
| `switch.off_duty_mode_<name>` | Off Duty | One for each [mode](modes.md#from-a-dashboard-or-an-automation) you made: `on` while it is on |
| `sensor.off_duty_<device>_uptime` | Each must-stay-on device | The percentage of the last 30 days it was [there](must-stay-on.md#uptime). See below |
| `sensor.off_duty_devices_off_duty` | Off Duty | How many devices are off duty |
| `sensor.off_duty_devices_missing` | Off Duty | How many must-stay-on devices are missing or switched off |
| `calendar.off_duty` | Off Duty | The [off duty hours and dates that are planned](#the-calendar), of all devices |

The two counts have a `devices` attribute with the names. The first one also says [what is off on purpose](#off-on-purpose), for other automations and tools.

`switch.off_duty_paused` has `until`, the moment a pause ends by itself (empty for one that lasts until you resume), and `devices`, how many devices would be off duty now.

Home Assistant names new entities in its own language, so an entity id can end differently on yours. Existing ids do not change. The Wake button and the by-hand switch end in `_wake` and `_manual` in every language, and the holiday switch is `switch.off_duty_holiday` in every language.

When you rename a device in Home Assistant, the names of its Off Duty entities follow within a few seconds. Their entity ids stay the same, and a name you gave an entity yourself is kept.

To show the devices that are off duty on a dashboard, with a Wake button for each, use the [dashboard card](dashboard-card.md).

## The calendar of planned off duty times { #the-calendar }

`calendar.off_duty` shows when your rules will have devices off duty: one event for each device and each stretch. Open **Calendar** in Home Assistant's sidebar and tick *Off Duty*, or put it on a dashboard with the calendar card. Nothing can be added or changed in it: it only shows what the rules say, and what you [planned once](rules.md#off-duty-once).

| Rule | In the calendar |
|---|---|
| *Between two times of day*, also with weekdays, [every other week](rules.md#every-other-week), with [public holidays](rules.md#public-holidays), over midnight, and as the hours the device is in use | An event for each stretch, named after the device |
| *Between two dates, every year* | One all-day event for the season, every year |
| *While the sun is down*, with or without minutes before or after | An event from each sunset to the next sunrise, for where Home Assistant is |
| *During events of a calendar* | An event for each event of that calendar that counts, named `<device> · <calendar>`. The name of the event itself is never copied |
| Hours, dates, sun or calendar **and** something nobody knows ahead, such as a plug | The hours, named `<device> · if its plug is off`, or `· if the rest of its rule holds`. Not a promise |
| Any of these with [exceptions](rules.md#exceptions) | Without the hours of an exception that is known ahead. With one that is not, the event is named `<device> · if no exception holds` |
| Hours, dates, sun or calendar **or** something nobody knows ahead | The hours that are certain. The description names the rest |
| Whatever the rule is, a time that is [planned once](rules.md#off-duty-once) | An event of its own, named after the device, also at hours its rule has an event for |
| Only what nobody knows ahead: a plug, its power, another entity, a number, an entity nobody uses, a person who is away, a host that does not answer, a template, another device, how low the sun stands, a switch, by hand | Nothing |

For a rule with [public holidays](rules.md#public-holidays), a day nobody can tell anything about is an ordinary day, and the description says that. With a Workday sensor that is every day to come.

The description of an event is its rule in a sentence, for example *Off duty between 23:00 and 07:00 on Mon, Tue, Wed, Thu, Fri.* A [wait before unloading](rules.md#wait-before-unloading) is counted: the event starts when the wait is over. With [another wait at other hours](rules.md#another-wait-at-other-hours) that is the wait of the hour the rule begins to hold.

Not in it:

- Devices that must stay on, and rules [on trial](rules.md#try-a-rule-first): those unload nothing. What you planned once for a device with a rule on trial is in it.
- What somebody does by hand: [holiday mode](holiday-mode.md), a [pause](pause.md), a wake, off duty by hand without a planned time. The calendar shows the plan of the rules, also while one of these overrules it.
- A calendar that a rule reads and that cannot be read at that moment, or that has more than 500 events in the weeks asked for. Its rule then counts as something nobody knows ahead.

A device with a rule from a [label or a room](rules.md#a-rule-for-a-label-or-a-room) has its own events, as any other device.

The state of `calendar.off_duty` is `on` during a planned stretch. Its attributes `message`, `start_time`, `end_time`, `all_day` and `description` are those of the current stretch, or else of the next one. That is worked out when a rule changes, when somebody plans a time or takes it back, when a stretch ends, and once an hour. With several stretches at once, it is the one that began first.

**Limits.** One question to the calendar covers 100 days at most, and gets 10,000 events at most, the earliest ones. Home Assistant's own calendar asks for a month at a time, which stays far below both. A rule cannot read `calendar.off_duty` itself: Off Duty refuses to save a rule that reads one of its own entities.

For an automation that runs before a device goes off duty, see [Tell me before the printer goes off duty](automation-examples.md#tell-me-before-the-printer-goes-off-duty).

## The Wake button and the by-hand switch { #wake-button-and-switch }

Every device with an off-duty rule has both, so that you can put them on a dashboard or use them in an automation without knowing the device id. A must-stay-on device has neither: it is never off duty. They belong to Off Duty, not to the device's integration, so they keep working while that integration is unloaded.

**`button.off_duty_<device>_wake`** does what *Wake* in the panel and the action [`off_duty.wake`](actions-and-events.md#off_dutywake) do: the device is back on duty at once, without the boot delay, until its rule next changes. It also ends what was set by hand, and takes the device out of a holiday. A press while the device is on duty does nothing and is no error, so an automation can press it without asking first. A user who [has to ask for a wake](the-panel.md#ask-for-a-wake) cannot press it. For a wake that ends by itself, use the action with `minutes` or `until_time`. If the rule names a switch under [Waking turns this on first](rules.md#wake-turns-a-plug-on), a press turns that on as well. The same goes for [Wake it over the network](rules.md#wake-it-over-the-network).

**`switch.off_duty_<device>_manual`** is the panel's *Set off duty*:

| You do | The same as | What happens |
| --- | --- | --- |
| Turn it on | [`off_duty.set`](actions-and-events.md#off_dutyset) without an end | The device is off duty at once, whatever its rule says, until you turn the switch off or wake the device |
| Turn it off | [`off_duty.clear`](actions-and-events.md#off_dutyclear) | The rule decides again. If it says on duty, the integration is set up after the boot delay |

The switch only tells what was set by hand, and a time you [planned once](rules.md#off-duty-once) while it is going on: turning the switch off ends it. While the device is off duty by its rule, or for a [holiday](holiday-mode.md), the switch is `off`: `binary_sensor.off_duty_<device>` tells whether the device is off duty, and its `reason` tells why. So turning the switch off never wakes a device whose rule says off duty, and never ends a holiday. Turned on during a holiday, the device stays off duty after the holiday ends.

It stays `on` while a [wake for a while](rules.md#wake-for-a-while) pauses what was set by hand: at the end of that wake the device is off duty again.

| Attribute | Entity | Meaning |
| --- | --- | --- |
| `device_id` | Both | The watched device |
| `until` | Switch | The last day, when it was set by hand with an end in the panel or with `off_duty.set`. Empty otherwise. Turning the switch on again keeps it |
| `until_seen` | Switch | `true` when it was set by hand until the device is seen again |
| `planned_until` | Switch | The moment a time that is [planned once](rules.md#off-duty-once) ends, while it is going on. Empty otherwise |

A button for a dashboard, shown only while the printer is off duty:

```yaml
type: button
entity: button.off_duty_workshop_3d_printer_wake
name: Wake the printer
icon: mdi:printer-3d
tap_action:
  action: perform-action
  perform_action: button.press
  target:
    entity_id: button.off_duty_workshop_3d_printer_wake
visibility:
  - condition: state
    entity: binary_sensor.off_duty_workshop_3d_printer
    state: "on"
```

And a tile with a toggle, to set the guest room TV off duty while nobody stays over:

```yaml
type: tile
entity: switch.off_duty_guest_room_tv_manual
name: Guest room TV off duty
features:
  - type: toggle
```

Both are enabled for every device with a rule. If that is more than you want, disable the ones you do not use in Home Assistant's entity settings: the panel and the actions do not need them.

A rule cannot use these entities as its plug or in a template, as it cannot use any entity of Off Duty.

## The holiday switch { #the-holiday-switch }

**`switch.off_duty_holiday`** is `on` while a [holiday](holiday-mode.md) runs, whoever or whatever started it.

- **Turning it on** starts a holiday for the devices you last chose under *Holiday mode* in the panel, until somebody ends it. It is the action [`off_duty.start_holiday`](actions-and-events.md) without devices, and it counts as started by hand: [holiday mode by itself](holiday-mode.md#start-by-itself) does not end it. While a holiday runs, turning it on changes nothing.
- Before devices were ever chosen, turning it on is refused with a message. A switch on a dashboard must not unload a house nobody chose devices for.
- **Turning it off** ends the holiday. One that started by itself does not start again for the same absence or the same calendar event.
- A must-stay-on device is never part of it.

| Attribute | Meaning |
| --- | --- |
| `devices` | The device ids of the devices that are off duty for the holiday |
| `until` | The last day of the holiday. Empty for one that lasts until somebody ends it |
| `by` | `away` or `calendar` for a holiday that started by itself. Empty for one started by hand |
| `chosen` | How many devices turning the switch on would put off duty: the last choice. `0` before the first one |
| `admins_only` | `true` when only administrators may turn it on or off: see [Who may control it](the-panel.md#who-may-control-it) |

Everybody who can control this switch can start and end a holiday, unless you leave that to administrators. See [who can use the card](dashboard-card.md#who-can-use-it).

## Attributes of `binary_sensor.off_duty_<device>`

| Attribute | Meaning |
| --- | --- |
| `device_id` | The watched device |
| `rule` | `plug_off`, `plug_power`, `times`, `dates`, `sun_down`, `entity`, `number`, `idle`, `room`, `follows`, `gone`, `away`, `calendar`, `no_answer`, `template`, `switch` or `manual`. With [more than one condition](rules.md#more-than-one-condition): the kind of the first one |
| `reason` | Why it is off duty, for example `Its plug is off (switch.printer_plug)`. Empty while it is on duty |
| `since` | When it last went off or back on duty |
| `unloaded` | `true` while its integration is unloaded. `false` while the sensor is on means that the device is [marked only](how-it-works.md#marked-only), or that its integration [started early](rules.md#start-early) and its rule has not ended yet |
| `note` | What Off Duty is doing, such as `Integration unloaded`, or why the device is marked only, such as `Marked only, integration stays loaded` for a rule with [Only mark it](rules.md#only-mark-it). After an [early start](rules.md#start-early) it says when the rule ends: `Running early: its rule ends at 07:00` |
| `not_back` | `true` while the *did not come back* alert is active |
| `setup_at` | While the device is on duty again and waits for its boot delay: when its integration is set up. With [Ready when it answers](how-it-works.md#ready-when-it-answers) it can be sooner, and while it waits for other devices it is the latest moment. Empty otherwise |
| `waits_for` | The device ids of the devices that [have to be back first](how-it-works.md#one-device-after-another) and are not yet |
| `woken` | `true` while the device is on duty only because it was woken: without that it would be off duty |
| `woken_until` | When a [wake for a while](rules.md#wake-for-a-while) ends. Empty otherwise |
| `included_devices` | The device ids of the devices that follow this one's rule (*Include all devices of this integration*). They have no sensor of their own |
| `trial` | `true` while the rule is [on trial](rules.md#try-a-rule-first). The sensor then stays `off` whatever the rule says, and only turns `on` for something set by hand or a holiday |
| `paused` | `true` while Off Duty is [paused](pause.md) and this device would be off duty without that. The sensor is then `off` |
| `automations_off` | The entity ids of the [automations Off Duty switched off](rules.md#switch-automations-off-too) for this device, and will switch on again |
| `from` | Where the rule is from when it is not the device's own: `label:<label id>` or `area:<area id>`. See [a rule for a label or a room](rules.md#a-rule-for-a-label-or-a-room). Empty otherwise |

Reasons and notes are always in English, so automations can rely on them.

## What is off on purpose, for other alerts { #off-on-purpose }

`sensor.off_duty_devices_off_duty` has two lists of everything that is off on purpose at this moment. Your own automations and templates, and other tools that can read a state, can leave those out. There are [examples to copy](automation-examples.md#silence-other-alerts).

| Attribute | Meaning |
| --- | --- |
| `entities` | The entity ids of all entities of those devices, hidden ones too. Not those that are disabled, and not Off Duty's own |
| `device_ids` | The device ids of those devices |

In the lists:

- Devices that are off duty, also when they are [marked only](how-it-works.md#marked-only), and the devices that follow their rule (*Include all devices of this integration*).
- Devices that are on duty again while Off Duty has not started their integration yet: during the boot delay, and while they wait for another device. From the first try to start it they are out of the lists, whether it works or not.

Never in the lists, because that could hide a fault:

- Devices that [must stay on](must-stay-on.md), also while somebody is working on them.
- Devices that should be back and are not (`not_back`).
- Devices whose rule is [on trial](rules.md#try-a-rule-first), and devices that are only on duty because Off Duty is [paused](pause.md).

An entity that gets another id is in the list under its new one at once. The lists are not kept in the history. Everybody who may see this sensor can read them: they hold ids and no reasons.

## Attributes of `binary_sensor.off_duty_<device>_missing`

| Attribute | Meaning |
| --- | --- |
| `device_id` | The watched device |
| `rule` | `must_stay_on` |
| `unavailable_since` | When it became unavailable |
| `switched_off` | `true` when the alert is about its switch |
| `off_since` | Since when its switch is off. Empty while it is on |
| `cause` | While the device shares [one alert with others](alerts-and-notifications.md#one-alert-for-one-cause): `kind` (`hub`, `integration`, `everything` or `internet`) and `name` of the cause, which is empty for the last two. Empty for a device with its own alert |
| `maintenance` | `true` while [somebody is working on it](must-stay-on.md#working-on-it). The sensor is then `off`, whatever the device does |
| `maintenance_until` | When that work ends by itself. Empty for work without an end |
| `battery_low` | `true` while the [low battery warning](must-stay-on.md#low-battery-and-gone-quiet) is on. The sensor itself stays `off` for it |
| `battery` | The battery in percent, the lowest when the device has several, as last read. Empty when the rule does not watch the battery, or when the device only has a sensor that says *low* |
| `quiet` | `true` while the device [has gone quiet](must-stay-on.md#gone-quiet). The sensor itself stays `off` for it |
| `last_heard` | When the device last sent something. Only filled while `quiet` is `true`: otherwise it would change with every message |
| `value_wrong` | `true` while a [value is past its limit](must-stay-on.md#a-value-that-is-wrong). The sensor itself stays `off` for it |
| `value` | The number, as last read. Only filled while `value_wrong` is `true` |
| `value_since` | Since when it is past the limit. Only filled while `value_wrong` is `true` |
| `stuck` | `true` while an entity [has said the same for too long](must-stay-on.md#a-value-that-is-stuck). The sensor itself stays `off` for it |
| `stuck_since` | Since when it says the same. Only filled while `stuck` is `true` |
| `signal_weak` | `true` while there is a warning that its [signal got weaker](must-stay-on.md#a-signal-that-gets-weaker). The sensor itself stays `off` for it |
| `signal` | `now`, `usual`, `limit` (where the device dropped out before, empty when that is not known) and `unit`. Only filled while `signal_weak` is `true` |

This sensor is for a device that is gone, so the three warnings and a value that is wrong or stuck do not turn it on. To act on them, use the attributes in a state trigger, or the [events](actions-and-events.md#events) `off_duty_battery_low`, `off_duty_quiet`, `off_duty_signal`, `off_duty_value` and `off_duty_stuck`.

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
| `today` | The day the last entry of `days` is about, as a date |
| `days` | The last 30 days, the oldest first: the seconds down on each. `work` for a day on which somebody was working on it all the time that is known, empty for a day nothing is known about |
| `outage_days` | The dates of those days that had an outage, the oldest first. The last one is the day of the last outage |

The last three are for [the dashboard card](dashboard-card.md#must-stay-on). They are not kept in the history.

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
