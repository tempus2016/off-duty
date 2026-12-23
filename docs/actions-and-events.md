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

Puts devices back on duty now, without the boot delay. It lasts until the device's rule next changes. Takes `device_id`.

### `off_duty.start_holiday`

Starts [holiday mode](holiday-mode.md).

| Field | Needed | Meaning |
| --- | --- | --- |
| `device_id` | No | The devices. Without it, the ones chosen last time |
| `until` | No | The last day away, that day included |

Must-stay-on devices are left out. If no devices are left, you get an error.

### `off_duty.end_holiday`

Ends holiday mode. It has no fields.

## Events

Every event has `device_id` and `name`.

| Event | Extra data | Fired when |
| --- | --- | --- |
| `off_duty_changed` | `off_duty`, `reason` | A device goes off duty, or back on duty |
| `off_duty_missing` | `missing` | A must-stay-on device goes missing (`true`) or is back (`false`) |
| `off_duty_switched_off` | `switched_off` | The alert about a must-stay-on device's switch starts (`true`) or ends (`false`) |
| `off_duty_not_back` | `not_back` | A device did not come back (`true`), or that ended (`false`) |
