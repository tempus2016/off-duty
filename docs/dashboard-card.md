# Dashboard card

A card for any dashboard: the devices that are off duty, a button to wake each one, and the holiday switch.

![The Off Duty card: two devices off on purpose, each with a Wake button, a freezer that must stay on and is off, a fan that is waking up, and the holiday switch](images/card.png)

The card comes with Off Duty. There is nothing to install and no resource to add: Home Assistant loads it on every page while Off Duty is set up.

## Add it

1. Open a dashboard and choose **Edit dashboard**, then **Add card**.
2. Search for **Off Duty** and choose it.
3. Change what you like in the form, and save.

Or in YAML:

```yaml
type: custom:off-duty-card
```

## What it shows

- **Off duty**: each device that is off on purpose, with why and since when, and a **Wake** button.
- **Problems**, in red: a [must-stay-on](must-stay-on.md) device that is missing or switched off, and a device that did not come back when its rule ended.
- **Waking up**: a device that is on duty again and waits for its boot delay, with the time its integration is set up, or the device it [waits for](how-it-works.md#one-device-after-another).
- **Holiday mode**: a switch that starts and ends [holiday mode](holiday-mode.md).

Devices that are on duty and fine are not listed. Press a device to open what Home Assistant knows about its Off Duty sensor.

**Wake** does what *Wake* in the panel does: the device is back on duty now, without the boot delay, until its rule next changes.

The card is in your language, as the panel is.

## Options

Every option can be left out.

| Option | Default | Meaning |
| --- | --- | --- |
| `title` | `Off Duty` | The heading. `""` leaves only the counts |
| `devices` | all | Show only these devices. A list of their `binary_sensor.off_duty_…` entities, or of device ids |
| `areas` | all | Show only devices in these rooms. A list of area ids |
| `show_off_duty` | `true` | The devices that are off duty |
| `show_problems` | `true` | The must-stay-on devices with a problem (missing, switched off or a value that is [wrong](must-stay-on.md#a-value-that-is-wrong) or [stuck](must-stay-on.md#a-value-that-is-stuck)), and devices that did not come back |
| `show_waking` | `true` | The devices that are waking up |
| `show_wake` | `true` | The **Wake** button on each device that is off duty |
| `show_holiday` | `true` | The holiday switch |
| `empty` | *Nothing is off duty* | The text when there is nothing to list |
| `hide_empty` | `false` | Hide the whole card while there is nothing to list. It stays visible while you edit the dashboard |

```yaml
type: custom:off-duty-card
title: Sleeping downstairs
areas:
  - living_room
  - kitchen
show_holiday: false
hide_empty: true
```

A card for a wall tablet that only tells, and changes nothing:

```yaml
type: custom:off-duty-card
show_wake: false
show_holiday: false
```

In the form, a switch that was never set shows as off, although the card shows that part. A card you add from the card picker has them all set, so this is only seen on a card written in YAML.

## Who can use it { #who-can-use-it }

The Off Duty panel is for administrators, and for the users an administrator lets [look at it](the-panel.md#who-sees-the-panel), who can change nothing there. The card is not: it works for **everybody who can open the dashboard**, also on a wall tablet that is logged in as an ordinary user. It only reads the states of Off Duty's entities, and presses the same [Wake button](entities.md#wake-button-and-switch) and [holiday switch](entities.md#the-holiday-switch) anybody could put on a dashboard.

So on a shared dashboard, everybody who sees the card can:

- **wake a device**, which sets its integration up again, and turns its plug on if an administrator [chose that for the device](rules.md#wake-turns-a-plug-on), and starts [the script for when it is back](rules.md#scripts-before-and-after) if there is one,
- **start and end holiday mode**, for the devices that were last chosen for a holiday in the panel.

Nobody can change a rule from the card, choose other devices for a holiday, or switch anything off. If that is still too much for a dashboard, set `show_wake: false` and `show_holiday: false` on its card. That only hides them there. To leave the holiday switch and the other controls to administrators everywhere, use [Who may control it](the-panel.md#who-may-control-it): the card then shows the switch to other users, but they cannot press it.

Home Assistant's own rules apply too: a user who may not control an entity cannot press its button from the card, and an entity you hide or disable is left out. Hide a device's Wake button under **Settings → Devices & services → Entities** and its row has no button, for every card.

## The holiday switch on the card

Turning it on starts a holiday for the devices you last chose under **Holiday mode** in the panel, until somebody ends it. It counts as started by hand: [holiday mode by itself](holiday-mode.md#start-by-itself) does not end it. Turning it off ends the holiday, whoever or whatever started it.

Before devices were ever chosen for a holiday, the switch cannot be turned on, and the card says *Choose its devices in the Off Duty panel first*. A must-stay-on device is never part of a holiday.

To start a holiday with a last day, or for other devices, use the panel or the action [`off_duty.start_holiday`](actions-and-events.md).

## Small, as a badge or a tile

For only a number, no custom card is needed: Off Duty's two [count sensors](entities.md) work in every card of Home Assistant.

```yaml
badges:
  - type: entity
    entity: sensor.off_duty_devices_off_duty
  - type: entity
    entity: sensor.off_duty_devices_missing
    color: red
    visibility:
      - condition: numeric_state
        entity: sensor.off_duty_devices_missing
        above: 0
```

## After an update

The address of the card's file changes with every version of Off Duty, so browsers and the Home Assistant app fetch the new one by themselves. A page that was open during the update shows the new card after you load it again.

Do not add `off-duty-card.js` under **Dashboards → Resources** as well. It does no harm, but it is not needed.

If a dashboard says *Custom element doesn't exist: off-duty-card*, Off Duty is not set up, or it is disabled. The card needs the integration: it cannot be used without it.
