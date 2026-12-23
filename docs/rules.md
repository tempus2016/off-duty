# Rules

Each watched device has one rule. Tap a device in the panel to change it.

| Rule | Example |
| --- | --- |
| [Its plug is off](#its-plug-is-off) | A printer behind a smart plug |
| [Its plug draws less than](#its-plug-draws-less-than) | A TV in standby on a metering plug |
| [Between two times of day](#between-two-times-of-day) | A desk that is switched off at night |
| [Between two dates, every year](#between-two-dates-every-year) | A garden fountain in winter |
| [While the sun is down](#while-the-sun-is-down) | A solar inverter |
| [When another entity is in a certain state](#when-another-entity-is-in-a-certain-state) | Everything in the guest room without a guest |
| [I decide, by hand or with an automation](#i-decide-by-hand-or-with-an-automation) | Speakers you pack away |
| [Must stay on](must-stay-on.md) | A freezer. This one is never off duty |

## Its plug is off

Off duty while the plug or switch you choose is `off`. This is the best rule for any device with a smart plug.

## Its plug draws less than

For a plug that stays on while the device is in standby. Choose the plug's **power sensor**, a number of watts and a number of minutes. The defaults are 3 W for 2 minutes. A sensor in kW is converted.

The device goes off duty once the power has stayed under that number for the whole time. One reading at or above it brings the device back on duty.

To find a good number, look at the sensor's history while the device is in standby, and choose a little more.

## Between two times of day

Off duty from the first time up to the second, in Home Assistant's time zone, on the days you choose.

- A period can run past midnight: 23:00 to 07:00.
- The days are the ones on which the period **starts**. 23:00 to 07:00 on Friday ends on Saturday morning.
- The device is off duty at these times **whether it is on or not**. Switched on early, it stays unavailable until the period ends or you choose *Wake*.

## Between two dates, every year

Both days are included. A range can run over the new year: 1 November to 31 March.

## While the sun is down

Off duty while `sun.sun` is `below_horizon`. An inverter often starts some time after sunrise. If you get *did not come back* alerts in the morning, give the device a longer boot delay, or use the power or time rule.

## When another entity is in a certain state

Off duty while any entity has the state you enter. Capitals do not matter. Examples:

- `input_boolean.guest_mode` is `off`
- `calendar.away` is `on`
- `person.sam` is `not_home`

You cannot use `unavailable` or `unknown`: while an entity has no usable state, the last answer stands.

## I decide, by hand or with an automation

Two ways:

- **By hand, in this panel.** The device is only off duty when you choose *Set off*, or when an automation uses [`off_duty.set`](actions-and-events.md#off_dutyset).
- **With a switch for automations.** Off Duty creates `switch.off_duty_<device>`. On means off duty.

## Two conditions

Choose **Add a second condition** to combine two conditions:

- **Or**: off duty when either is true. *Its plug is off* or *it is between 1 November and 31 March*.
- **And**: off duty only when both are true. *Its plug is off* and *nobody is home*.

The second condition can be any of the first six rules. A device set only by hand, or one that must stay on, has no second condition.

## Include all devices of an integration

Some integrations make several devices for one thing. A Bambu Lab printer, for example, has a device for the printer, one for each AMS and one for the external spool. Off Duty unloads an integration only while all its devices are off duty.

Tick **Include all devices of this integration** in the printer's rule, and the devices without a rule of their own follow it. The box is only there when the integration has more devices. It counts for one entry of the integration: a second printer with its own entry is not included.

A device with a rule of its own keeps that rule. One that must stay on keeps the integration loaded.

## One rule for several devices

Devices from different integrations often follow the same rule, such as everything in a holiday home that is off from October to May. Enter it once:

1. Open one of the devices, or add it with **+**, and set its rule.
2. Open **Use this rule for other devices too** at the bottom of the editor.
3. Tick the other devices, from any integration, and choose **Save**.

Each device gets its own copy. If you change the rule of one device later, the others keep theirs until you save it for them again in the same way.

- The copies use the same plug or entity. That fits devices that share a plug, or a rule that looks at `person.sam`. For devices with a plug of their own, give each its own rule.
- The **boot delay** and **Include all devices of this integration** are not copied. A device that is watched already keeps its own.
- A device that has a rule already shows it in the list. Ticking the device replaces that rule.
- Devices that must stay on are not in the list. Change their rule in their own editor first.

If one of the devices cannot use the rule, for example because the entity belongs to its own integration, nothing is saved and the message names the device.

## Set off and Wake

You can overrule any rule, from the panel or with an [action](actions-and-events.md):

- **Set off** puts a device off duty on top of its rule: until you wake it, until a date (that day included), or until it is seen again.
- **Wake** puts it back on duty now, without the boot delay. It lasts until the device's rule next changes. After that, the rule decides again.

*Until it is seen again* keeps the integration loaded, because that is how Off Duty sees the device return. It may therefore show as failed in the meantime.

## Entities you cannot choose

- **An entity of the integration that would be unloaded.** Once unloaded, it could never say that the device is back. Choose the plug that powers the device instead.
- **Off Duty's own entities.** The rule could end up waiting for itself.
