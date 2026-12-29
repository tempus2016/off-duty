# Actions and events

The devices must be watched by Off Duty. An action gives an error for any other device.

A device id is in the `device_id` attribute of its [binary sensor](entities.md). In a template, use `device_id()` with one of the device's own entities:

```yaml
device_id: "{{ device_id('media_player.guest_room_tv') }}"
```

## Actions

Every user who is logged in can use these, unless an administrator chose *Administrators only* under [Who may control it](the-panel.md#who-may-control-it). Then other users can only use `off_duty.wake`, and not even that when they [have to ask for a wake](the-panel.md#ask-for-a-wake).

### `off_duty.set`

Puts devices off duty by hand, on top of their rule.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | One or more devices |
| `until` | No | Off duty up to and including this day |
| `until_seen` | No | `true`: off duty until the device reports again. Its integration keeps running |

Use `until` or `until_seen`, not both. With neither, it lasts until you clear or wake it. A device that is [lent out](rules.md#lent-out) stays as it is. It has no effect on a must-stay-on device.

```yaml
action: off_duty.set
data:
  device_id: "{{ device_id('media_player.guest_room_tv') }}"
  until: "2027-01-05"
```

### `off_duty.plan`

Plans devices off duty [once, from one moment to another](rules.md#off-duty-once), whatever their rule says. Then the planned time deletes itself.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | One or more devices. If one of them cannot have it, none gets it |
| `start` | Yes | When they go off duty, such as `"2027-01-05 18:00"` |
| `until` | Yes | When their rule decides again |

Both are by the clock of Home Assistant, unless you add a time zone. You get an error for a device that must stay on, a start that has passed, an end before the start or more than 2 years ahead, a time that overlaps another one of the same device, and a sixth planned time.

```yaml
action: off_duty.plan
data:
  device_id: "{{ device_id('light.garden_party') }}"
  start: "2027-06-12 18:00"
  until: "2027-06-13 01:00"
```

### `off_duty.cancel_plan`

Takes back what is planned. One that is going on ends at once.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | One or more devices |
| `start` | No | Only the planned time that starts at this moment. You get an error when there is none. Without it, everything that is planned for these devices |

### `off_duty.clear`

Removes what was set by hand, and any wake, so the rule decides again. It also takes the device out of a running holiday, and ends a [planned time](rules.md#off-duty-once) that is going on. Takes `device_id`. The boot delay applies.

### `off_duty.wake`

Puts devices back on duty now, without the boot delay. It does nothing for a device that must stay on.

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | Yes | One or more devices |
| `minutes` | No | Awake for this many minutes, 1 to 1440 |
| `until_time` | No | Awake until the clock next shows this time, such as `"18:00"`. A time that has passed today means tomorrow |

Use `minutes` or `until_time`, not both. With neither, the wake lasts until the device's rule next changes.

With one of them, the wake ends by itself. The rule then decides again: if it still says off duty, the device goes off duty at once, and [Wait before unloading](rules.md#wait-before-unloading) does not start again. If the rule changes before that, the wake ends then, as any wake does. A device that was set off by hand or is on [holiday](holiday-mode.md) is off duty again at the end: a wake for a while only pauses that. A wake without an end clears it.

Calling the action again for a device that is awake moves the end.

If the device's rule names a switch under [Waking turns this on first](rules.md#wake-turns-a-plug-on) and that switch is off, the action turns it on. The integration is then set up after the boot delay. The action cannot name a switch itself.

If the rule has [Wake it over the network](rules.md#wake-it-over-the-network) turned on, the action sends the signal, and the integration is set up after the boot delay as well.

If the rule names a script under [When it is back, run](rules.md#scripts-before-and-after), that script runs once the device is back, whoever called the action.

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

A holiday started or changed with this action counts as started by hand: holiday mode [by itself](holiday-mode.md#start-by-itself) never ends it.

### `off_duty.end_holiday`

Ends holiday mode. It has no fields. A holiday that started by itself and is ended with this does not start again for the same absence or the same calendar event.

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

The work is done: the devices are watched again from now, with the usual time before an alert. Takes `device_id`. It does nothing for a device that is not being worked on. A device without the rule *Must stay on* gives an error.

### `off_duty.seen`

Somebody is on it: the alerts of these devices that are open now are not repeated for 24 hours, and every place your alerts go to gets one message that somebody is on it. See [I am on it](alerts-and-notifications.md#i-am-on-it). Takes `device_id`.

- The devices stay watched, and an alert that starts later is sent as always.
- For a device that shares [one alert with others](alerts-and-notifications.md#one-alert-for-one-cause), it is said about that shared alert.
- It does nothing for a device without an open alert, or when it was said already.

```yaml
action: off_duty.seen
data:
  device_id: "{{ device_id('sensor.freezer_temperature') }}"
```

## Triggers and conditions

Off Duty adds its own triggers and conditions to the automation editor, so you do not have to type an event name. Choose *Add trigger*, then either search for *duty*, or choose *By target* and pick **Off Duty** under *Services*:

![The Off Duty triggers in the Add trigger dialog](images/triggers.png)

| Trigger | In YAML | Fires when |
| --- | --- | --- |
| Went off duty | `off_duty.went_off_duty` | A device goes off duty |
| Came back on duty | `off_duty.came_back` | A device is back on duty. Its integration is set up after the boot delay |
| Did not come back | `off_duty.did_not_come_back` | A device is on duty again, but is still unavailable after the [time you set](alerts-and-notifications.md) |
| Went missing (must stay on) | `off_duty.went_missing` | A [must-stay-on](must-stay-on.md) device has been unavailable for longer than allowed |
| Was switched off (must stay on) | `off_duty.was_switched_off` | The switch of a must-stay-on device has been off for longer than allowed |

Each one fires at the moment the [event](#events) of the same name fires, and for the same reasons. Nothing fires for a device that simply still is off duty when Home Assistant starts or Off Duty is reloaded. A [pause](pause.md) or [holiday mode](holiday-mode.md) fires once for each device it changes.

### Which devices

The target says which devices the trigger is for:

- **One device:** its Off Duty sensor, `binary_sensor.off_duty_<device>`. For the two must-stay-on triggers that is `binary_sensor.off_duty_<device>_missing`.
- **Every watched device:** the device named **Off Duty**, which all those sensors belong to. Devices you add later are included.

The editor only offers these. Home Assistant lists a trigger for a device when the trigger fits one of the device's own entities, and Off Duty's entities sit on the *Off Duty* device, not on your TV or printer. So when you pick the TV itself in the editor, the Off Duty triggers are not in its list: pick its Off Duty sensor.

In YAML the target may also be the watched device itself, one of its own entities, its area or a label:

```yaml
triggers:
  - trigger: off_duty.went_off_duty
    target:
      entity_id: binary_sensor.off_duty_workshop_3d_printer
  - trigger: off_duty.came_back
    target:
      area_id: workshop
```

### What the automation is told

| Variable | Meaning |
| --- | --- |
| `trigger.device_id` | The watched device |
| `trigger.name` | Its name |
| `trigger.reason` | Why it is off duty, in English, such as `Its plug is off (switch.printer_plug)`. Empty for the other triggers |
| `trigger.rule` | Its rule, such as `plug_off` or `must_stay_on`. Of a rule with several conditions, the first |
| `trigger.since` | Since when: off duty or on duty for the first three triggers, unavailable for *Went missing*, the switch off for *Was switched off* |
| `trigger.entity_id` | The device's Off Duty sensor |

```yaml
actions:
  - action: notify.mobile_app_your_phone
    data:
      message: "{{ trigger.name }} went off duty: {{ trigger.reason }}"
```

### Conditions

| Condition | In YAML | True when |
| --- | --- | --- |
| Is off duty | `off_duty.is_off_duty` | The device is off duty |
| Is on duty | `off_duty.is_on_duty` | The device is on duty. A must-stay-on device always is |

The target is the same as for the triggers. With more than one device, *Condition passes if* says whether one of them is enough (`any`, the default) or all are needed (`all`). A target without a watched device is neither off duty nor on duty: both conditions are false.

```yaml
conditions:
  - condition: off_duty.is_off_duty
    target:
      entity_id:
        - binary_sensor.off_duty_living_room_tv
        - binary_sensor.off_duty_soundbar
    options:
      behavior: all
```

## Events

The [triggers](#triggers-and-conditions) above are the easy way to use the first four in an automation. The events stay as they are, for automations you already have, for the three warnings, for a value that is wrong or stuck, and for the end of an alert (`false`), which has no trigger.

Every event has `device_id` and `name`. While somebody is [working on](must-stay-on.md#working-on-it) a must-stay-on device, no event is fired for it, except the `false` that ends an alert that was open when the work started. A pause that starts or ends fires `off_duty_changed` for each device it puts back on duty or off duty again.

| Event | Extra data | Fired when |
| --- | --- | --- |
| `off_duty_changed` | `off_duty`, `reason` | A device goes off duty, or back on duty |
| `off_duty_missing` | `missing`, `cause` | A must-stay-on device goes missing (`true`) or is back (`false`). It fires for each device, also when they [share one alert](alerts-and-notifications.md#one-alert-for-one-cause). `cause` is only there with `true`: empty for a device with its own alert, otherwise `kind` (`hub`, `integration`, `everything` or `internet`) and `name` (of the hub or the integration, otherwise empty) |
| `off_duty_switched_off` | `switched_off` | The alert about a must-stay-on device's switch starts (`true`) or ends (`false`) |
| `off_duty_script` | `entity_id`, `when` | Off Duty starts a [script of a rule](rules.md#scripts-before-and-after): `when` is `before` (it goes off duty) or `after` (it is back) |
| `off_duty_not_back` | `not_back` | A device did not come back (`true`), or that ended (`false`) |
| `off_duty_battery_low` | `battery_low`, `battery` | The [battery of a must-stay-on device](must-stay-on.md#low-battery-and-gone-quiet) is low (`true`), or fine again (`false`). `battery` is the percentage, or empty when its sensor only says *low* |
| `off_duty_quiet` | `quiet`, `last_heard` | A must-stay-on device [has gone quiet](must-stay-on.md#gone-quiet) (`true`), or is heard again (`false`). `last_heard` is when it last sent something |
| `off_duty_value` | `value_wrong`, `entity_id`, `value` | A [value of a must-stay-on device](must-stay-on.md#a-value-that-is-wrong) has been past its limit for too long (`true`), or the alert is over (`false`): the value is fine again, or somebody started to work on the device. `entity_id` is what gives the value, and `value` the last number it gave |
| `off_duty_stuck` | `stuck`, `entity_id`, `since` | An [entity of a must-stay-on device](must-stay-on.md#a-value-that-is-stuck) has said exactly the same for too long (`true`), or the alert is over (`false`): it says something else, or somebody started to work on the device. `since` is when it began to say what it says now. What it says is left out |
| `off_duty_signal` | `signal_weak`, `signal` | The [signal of a must-stay-on device](must-stay-on.md#a-signal-that-gets-weaker) has been much weaker for days (`true`), or the warning is over (`false`): the signal is better, or somebody started to work on the device. `signal` has `now`, `usual`, `limit` (where the device dropped out before, empty when that is not known) and `unit`, and is empty with `false` |
