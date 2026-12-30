# Dashboard cards

Four cards for any dashboard:

- **Off Duty**: the devices that are off duty, a button to wake each one, and the holiday switch. Most of this page is about this one.
- **[Off Duty (must stay on)](#must-stay-on)**: the devices that must stay on, with their uptime, battery and outages.
- **[Off Duty (Timeline)](#timeline)**: when each device was off duty, as the bars of the panel's Timeline.
- **[Off Duty (Dim or hide a card)](#wrap)**: holds any other card, and dims or hides it while its device is off duty.

And [buttons to wake a device](#tile), for a tile card of Home Assistant.

![The Off Duty card: two devices off on purpose, each with a Wake button, a freezer that must stay on and is off, a fan that is waking up, and the holiday switch](images/card.png)

The cards come with Off Duty. There is nothing to install and no resource to add: Home Assistant loads them on every page while Off Duty is set up.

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

**Wake** does what *Wake* in the panel does: the device is back on duty now, without the boot delay, until its rule next changes. Where administrators chose that others [ask for a wake](the-panel.md#ask-for-a-wake), those users have **Ask** there, and the row says what became of it.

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
| `show_wake` | `true` | The **Wake** button on each device that is off duty, or **Ask** |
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

## The card for devices that must stay on { #must-stay-on }

The Off Duty card says nothing about a [must-stay-on](must-stay-on.md) device while all is well. This one does: a row for each of them, also when nothing is wrong. Search for **Off Duty (must stay on)** in the card picker, or in YAML:

```yaml
type: custom:off-duty-must-stay-on-card
```

![The card Must stay on: a router that is unavailable in red, a leak sensor with a low battery in orange, and a fridge and a smoke alarm that are fine, each with its uptime and a bar for each of the last 30 days](images/must-stay-on-card.png)

Each row has:

- **How it is.** *Off since 00:05*, *Unavailable since 00:05*, a value that is wrong or stuck, or *Being worked on*. When all is well: *No outage*, or the day of the last outage of the last 30 days.
- **Its battery**, for a device that has a battery sensor. The lowest one, when it has several. The rule does not have to watch the battery for this.
- **A bar for each of the last 30 days.** Green is a day without an outage, red a day with one, grey a day there are no numbers for. Hold the pointer over a bar for the date and how long the device was down.
- **Its [uptime](must-stay-on.md#uptime)**, with the days it is over: 30, or fewer while Off Duty has not counted that long.

Devices with a problem are at the top, in red, then the ones with a low battery, a [weaker signal](must-stay-on.md#a-signal-that-gets-weaker), or that [went quiet](must-stay-on.md#gone-quiet). Press a device to open what Home Assistant knows about its sensor.

| Option | Default | Meaning |
| --- | --- | --- |
| `title` | `Must stay on` | The heading. `""` leaves only the count of devices that need attention |
| `devices` | all | Show only these devices. A list of their `binary_sensor.off_duty_…_missing` entities, or of device ids |
| `areas` | all | Show only devices in these rooms. A list of area ids |
| `show_uptime` | `true` | The percentage and the days it is over |
| `show_outages` | `true` | *No outage* or the last one, and the bars |
| `show_battery` | `true` | The battery |

```yaml
type: custom:off-duty-must-stay-on-card
title: Cellar
devices:
  - binary_sensor.off_duty_freezer_missing
  - binary_sensor.off_duty_garage_plug_missing
show_battery: false
```

In the form, a switch that was never set shows as off here too, although the card shows that part.

The percentage and the bars are the ones of the panel. They count from the first second a device is gone, and an alert begins some minutes later. So for those minutes today can be red already while the row does not say yet that the device is gone. The [Timeline](the-panel.md#timeline) shows alerts, so an outage that was over before its alert is a red bar here and is not on the Timeline.

The figures come from the [uptime sensor](entities.md#uptime-sensor) of the device. Hide or disable that sensor and its row has no percentage, no outages and no bars.

This card changes nothing, so everybody who can open the dashboard can have it.

## The card with the timeline { #timeline }

The bars of the [Timeline](the-panel.md#timeline) in the panel, for all your devices or for the ones you choose. Search for **Off Duty (Timeline)** in the card picker, or in YAML:

```yaml
type: custom:off-duty-timeline-card
```

![The timeline card: a week of bars for a TV, a 3D printer that is off duty every night, and a fridge that must stay on with one fault](images/timeline-card.png)

Blue is on duty, grey is off duty, and red is an alert of a device that must stay on. An empty part is not known. The panel's page has [what each colour means](the-panel.md#timeline) and where the bars come from. Devices that must stay on are at the bottom, as in the panel. Press the name of a device to open what Home Assistant knows about its Off Duty sensor.

| Option | Default | Meaning |
| --- | --- | --- |
| `title` | `The last 7 days` | The heading, by default the one of the span. `""` leaves only the dates |
| `devices` | all | Show only these devices. A list of their `binary_sensor.off_duty_…` entities, or of device ids |
| `areas` | all | Show only devices in these rooms. A list of area ids |
| `span` | `week` | `week` for 7 days, `month` for a column for each of [30 days](the-panel.md#30-days-and-a-year), `year` for a column for each week of a year |
| `show_legend` | `true` | What the colours mean, and the notes under the bars |

```yaml
type: custom:off-duty-timeline-card
title: Downstairs
span: month
areas:
  - living_room
  - kitchen
show_legend: false
```

In the form, *What the colours mean* shows as off here too when it was never set, although the card shows it. When you give the card a number of rows in a sections view that is too few for its devices, it scrolls.

**The hours of the rules** are not on the card: they are in the panel, under each bar.

**Who sees it.** The bars are not in the state of any entity, so the card has to ask for them, as the panel does. Home Assistant answers administrators, and users who [can look at the panel](the-panel.md#who-sees-the-panel). Anybody else reads *You cannot see the timeline* on the card, and what an administrator can do about it. Think about this for a wall tablet with a user of its own: letting that user look shows them the whole panel, not only this card. When you take that away again, bars that are on a screen stay there until the card asks again, at most half an hour later, or until the page is loaded again.

**How fresh it is.** A dashboard can stay open all day, so the card asks for new bars every half hour, which is a pixel or two of a week. When a device goes off duty or comes back, it asks sooner, at most once a minute. It does not ask while nobody can see it: on another tab, or further down the page. Several of these cards on one page share one answer.

## Dim or hide any other card { #wrap }

While a device is off duty, its own cards say *Unavailable*. This card holds one of them, and dims or hides it for that time. Search for **Off Duty (Dim or hide a card)** in the card picker and choose the card that goes in it, or put it around a card you have in YAML:

```yaml
type: custom:off-duty-wrap
when_off: dim
card:
  type: media-control
  entity: media_player.living_room_tv
```

![A media card of a TV, faint, with a line under it: Its plug is off (TV plug), since 00:01](images/wrap-card.png)

| Option | Default | Meaning |
| --- | --- | --- |
| `card` | needed | The card in it. Any card, also a custom one or a stack |
| `when_off` | `dim` | `dim` makes the card faint, `hide` leaves nothing of it, and `show` leaves it as it is. With `dim` and `show` a line says why the device is off duty and since when |
| `device` | the one of the card | The `binary_sensor.off_duty_…` entity of the device, or a device id. Leave it out when the card has an `entity` of the device |

Without `device` it goes by the `entity` of the card in it. A card for several entities, such as an entities card or a stack, has none, so say which device it is:

```yaml
type: custom:off-duty-wrap
device: binary_sensor.off_duty_living_room_tv
when_off: hide
card:
  type: entities
  entities:
    - media_player.living_room_tv
    - sensor.living_room_tv_source
```

A dimmed card can still be used. A hidden one leaves no gap, also in a stack or in a sections view. A device that [follows the rule of another one](rules.md#include-all-devices-of-an-integration) goes by that one.

**The card is shown as it is** whenever it is not certain that the device is off duty:

- Off Duty is not running, or it does not watch the device. While Off Duty starts again, which it does for a moment after every change of a rule, a hidden card can be seen for that moment.
- The device did not come back when its rule ended. That is a problem, and it should be seen.
- The device [must stay on](must-stay-on.md). It is never off duty, so its card is never dimmed or hidden, also not while somebody works on it.

While you edit the dashboard nothing is hidden: a card that would be is dimmed. A line under the card says so when Off Duty does not watch its device.

In a sections view, give this card its size under **Layout**, as any other. Until you do, it has the size of the card in it, and grows a little for the line. With a number of rows you chose, the line is over the bottom of the card, and is cut off where it is too long. Conditions under **Visibility** belong on this card as well: Home Assistant does not look at those of a card in another card.

It reads states only, so it works for everybody who can open the dashboard.

## Wake from a tile { #tile }

A tile card of Home Assistant can have a **Wake** button, for one device you already have on a dashboard. While the device is off duty its tile says *Unavailable*, and these buttons are under it.

![A tile of a TV that is unavailable, with the buttons Wake, 30 min and 2 h](images/wake-tile.png)

1. Edit the tile card of any entity of the device, and open **Features**.
2. Choose **Add feature**, then **Off Duty (Wake)**.
3. Press the pencil beside it to choose how long to wake the device.

```yaml
type: tile
entity: media_player.living_room_tv
features:
  - type: custom:off-duty-wake
    lengths:
      - rule
      - 30
      - 120
```

`lengths` has a button for each entry, 4 at most, in this order. `rule` is the button *Wake*, which lasts until the rule of the device next changes. A number is a wake of so many minutes, from 1 to 1440. Without `lengths` there are two buttons: `rule` and 30 minutes.

The row is always there and always as high, so nothing on the dashboard moves:

| The device is | In the row |
| --- | --- |
| Off duty | The buttons |
| Waking up | When its integration is set up, or what it [waits for](how-it-works.md#one-device-after-another) |
| Awake because somebody woke it | *Woken by hand*, with the time it ends if it has one, and a button to end it (*Off duty*, only its icon on a narrow tile) |
| On duty | *On duty* |
| Not back after its rule ended | *Did not come back* |

**The button to end a wake** does what [`off_duty.clear`](actions-and-events.md#off_dutyclear) does: the rule decides again, and the device goes off duty. It is not there for a wake of some minutes during a [holiday](holiday-mode.md), or of a device that was set off duty by hand or for a planned time: the action would end that too. Such a wake ends by itself. It is also not there for a user who is no administrator when [only those may control Off Duty](the-panel.md#who-may-control-it).

**Which tiles.** The feature is offered for every entity of a device with an off-duty rule, for the entities of Off Duty about that device, and for a device that [follows the rule of another one](rules.md#include-all-devices-of-an-integration): there it wakes that other one, and so both. It is not offered for a device that [must stay on](must-stay-on.md), which is never off duty. An entity that you disabled or deleted has no tile to put a button on. Other cards with features, such as the thermostat card, can have it too.

A wake from a tile is the same as one [from the panel](rules.md#wake-for-a-while), so it also turns on [the plug](rules.md#wake-turns-a-plug-on) and starts [the script](rules.md#scripts-before-and-after) an administrator chose for the device. Everybody who can open the dashboard can press it, unless administrators chose that others [ask for a wake](the-panel.md#ask-for-a-wake). Home Assistant then refuses the press and says why at the bottom of the page. **Ask** is on the [Off Duty card](#what-it-shows) and not on a tile.

## Who can use it { #who-can-use-it }

This is about the first two cards. [The card with the timeline](#timeline) is for administrators and for users who can look at the panel, and [the one around another card](#wrap) is for everybody and changes nothing. [The buttons on a tile](#tile) are for everybody as well.

The Off Duty panel is for administrators, and for the users an administrator lets [look at it](the-panel.md#who-sees-the-panel), who can change nothing there. The card is not: it works for **everybody who can open the dashboard**, also on a wall tablet that is logged in as an ordinary user. It only reads the states of Off Duty's entities, and presses the same [Wake button](entities.md#wake-button-and-switch) and [holiday switch](entities.md#the-holiday-switch) anybody could put on a dashboard.

So on a shared dashboard, everybody who sees the card can, until you change [who may control it](the-panel.md#who-may-control-it):

- **wake a device**, which sets its integration up again, and turns its plug on if an administrator [chose that for the device](rules.md#wake-turns-a-plug-on), and starts [the script for when it is back](rules.md#scripts-before-and-after) if there is one,
- **start and end holiday mode**, for the devices that were last chosen for a holiday in the panel.

Nobody can change a rule from the card, choose other devices for a holiday, or switch anything off. If that is still too much for a dashboard, set `show_wake: false` and `show_holiday: false` on its card. That only hides them there. To leave the holiday switch and the other controls to administrators everywhere, use [Who may control it](the-panel.md#who-may-control-it): the card then shows the switch to other users, but they cannot press it. With [Others ask before a device is woken](the-panel.md#ask-for-a-wake) they do not wake a device either: they ask an administrator.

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
