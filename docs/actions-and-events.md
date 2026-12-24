# Actions and events

The devices must be watched by Off Duty. An action gives an error for any other device.

A device id is in the `device_id` attribute of its [binary sensor](entities.md). In a template, use `device_id()` with one of the device's own entities:

```yaml
device_id: "{{ device_id('media_player.guest_room_tv') }}"
```

## Actions

### `off_duty.set`

Puts devices off duty by hand, on top of their rule.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | One or more devices |
| `until` | No | Off duty up to and including this day |
| `until_seen` | No | `true`: off duty until the device reports again. Its integration keeps running |

Use `until` or `until_seen`, not both. With neither, it lasts until you clear or wake it. It has no effect on a must-stay-on device.

```yaml
action: off_duty.set
data:
  device_id: "{{ device_id('media_player.guest_room_tv') }}"
  until: "2027-01-05"
```

### `off_duty.clear`

Removes what was set by hand, and any wake, so the rule decides again. Takes `device_id`. The boot delay applies.

### `off_duty.wake`

Puts devices back on duty now, without the boot delay.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | One or more devices |
| `minutes` | No | Awake for this many minutes, 1 to 1440 |
| `until_time` | No | Awake until the clock next shows this time, such as `"18:00"`. A time that has passed today means tomorrow |

Use `minutes` or `until_time`, not both. With neither, the wake lasts until the device's rule next changes.

With one of them, the wake ends by itself. The rule then decides again: if it still says off duty, the device goes off duty at once, and [Wait before unloading](rules.md#wait-before-unloading) does not start again. If the rule changes before that, the wake ends then, as any wake does. A device that was set off by hand or is on [holiday](holiday-mode.md) is off duty again at the end: a wake for a while only pauses that. A wake without an end clears it.

Calling the action again for a device that is awake moves the end.

Wake the printer for two hours when a print is sent:

```yaml
triggers:
  - trigger: state
    entity_id: input_button.send_print
actions:
  - action: off_duty.wake
    data:
      device_id: "{{ device_id('sensor.workshop_3d_printer_status') }}"
      minutes: 120
```

### `off_duty.start_holiday`

Starts [holiday mode](holiday-mode.md).

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | No | The devices. Without it, the ones chosen last time |
| `until` | No | The last day away, that day included |

Must-stay-on devices are left out. If no devices are left, you get an error.

### `off_duty.end_holiday`

Ends holiday mode. It has no fields.

### `off_duty.pause`

[Pauses](pause.md) Off Duty: nothing is unloaded, and what is unloaded now is set up again at once.

| Field | Needed | Meaning |
| --- | --- | --- |
| `minutes` | No | Paused for this many minutes, 1 to 1440 |
| `until_time` | No | Paused until the clock next shows this time, such as `"16:30"`. A time that has passed today means tomorrow |

Use `minutes` or `until_time`, not both. With neither, the pause lasts until `off_duty.resume`, or until `switch.off_duty_paused` is turned off.

Calling the action again while Off Duty is paused moves the end.

Pause for two hours when you start working on the network:

```yaml
triggers:
  - trigger: state
    entity_id: input_boolean.network_maintenance
    to: "on"
actions:
  - action: off_duty.pause
    data:
      minutes: 120
```

### `off_duty.resume`

Ends a pause. The rules, a holiday and what was set by hand decide again at once. It has no fields, and does nothing when Off Duty is not paused.

### `off_duty.start_maintenance`

Says that somebody is [working on](must-stay-on.md#working-on-it) devices that must stay on: no alerts, and Off Duty does not turn them on again.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | One or more must-stay-on devices. Any other device gives an error |
| `minutes` | No | Not watched for this many minutes, 1 to 1440 |
| `until_time` | No | Not watched until the clock next shows this time, such as `"16:30"`. A time that has passed today means tomorrow |

Use `minutes` or `until_time`, not both. With neither, it lasts until `off_duty.end_maintenance`, and Off Duty reminds you every 24 hours.

Calling the action again for a device that is being worked on moves the end.

Stop the freezer alerts for an hour when the defrost button is pressed:

```yaml
triggers:
  - trigger: state
    entity_id: input_button.defrost_freezer
actions:
  - action: off_duty.start_maintenance
    data:
      device_id: "{{ device_id('sensor.freezer_temperature') }}"
      minutes: 60
```

### `off_duty.end_maintenance`

The work is done: the devices are watched again from now, with the usual time before an alert. Takes `device_id`. It does nothing for a device that is not being worked on.

## Events

Every event has `device_id` and `name`. While somebody is [working on](must-stay-on.md#working-on-it) a must-stay-on device, no event is fired for it, except the `false` that ends an alert that was open when the work started. A pause that starts or ends fires `off_duty_changed` for each device it puts back on duty or off duty again.

| Event | Extra data | Fired when |
| --- | --- | --- |
| `off_duty_changed` | `off_duty`, `reason` | A device goes off duty, or back on duty |
| `off_duty_missing` | `missing`, `cause` | A must-stay-on device goes missing (`true`) or is back (`false`). It fires for each device, also when they [share one alert](alerts-and-notifications.md#one-alert-for-one-cause). `cause` is only there with `true`: empty for a device with its own alert, otherwise `kind` (`hub`, `integration` or `everything`) and `name` (of the hub or the integration; empty for `everything`) |
| `off_duty_switched_off` | `switched_off` | The alert about a must-stay-on device's switch starts (`true`) or ends (`false`) |
| `off_duty_not_back` | `not_back` | A device did not come back (`true`), or that ended (`false`) |
| `off_duty_battery_low` | `battery_low`, `battery` | The [battery of a must-stay-on device](must-stay-on.md#low-battery-and-gone-quiet) is low (`true`), or fine again (`false`). `battery` is the percentage, or empty when its sensor only says *low* |
| `off_duty_quiet` | `quiet`, `last_heard` | A must-stay-on device [has gone quiet](must-stay-on.md#gone-quiet) (`true`), or is heard again (`false`). `last_heard` is when it last sent something |
