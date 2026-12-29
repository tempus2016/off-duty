# Modes

A mode is a switch of your own beside [holiday mode](holiday-mode.md), such as *Guests*, *Night* or *Workshop closed*. While it is on, it decides for the devices you chose, whatever their rule says. When it is turned off, their rules decide again at once.

A mode does one of two things:

| It… | For example |
| --- | --- |
| **sets its devices off duty** | *Workshop closed*: the printer, the saw and the compressor are all off, so nothing about them has to be told |
| **keeps its devices on duty** | *Guests*: the TV in the guest room and its lamp stay loaded, also at the hours at which their rules have them off duty |

There are no modes until you make one, and there can be 8.

## Make a mode

1. In **Settings**, at **Modes**, choose **Add a mode**.
2. Give it a **name** and a **picture**.
3. Choose **Set these devices off duty** or **Keep these devices on duty**.
4. Tick the devices, and choose **Save**.

From then on the Overview has a card **Modes**, with a switch for each one. Choose a mode there to change it or to delete it, and **Add a mode** to make another. The first line of the page says which modes are on, and since when.

A new mode is off. When you change one that is on, it stays on, with its new devices.

## Start by itself

A mode can turn itself on and off, as [holiday mode](holiday-mode.md#start-by-itself) can. That is for a place with devices of its own: a second home that rests while nobody is there, or a workshop that is closed on some days. It is off until you use it: open **Start by itself** in the dialog of the mode, and tick one of these or both.

- **When everybody has been away for** some hours, 24 unless you change it (1 to 720).
    - **Away from** is the place: *Home*, or another [zone](https://www.home-assistant.io/integrations/zone/) of Home Assistant.
    - Under it you choose who has to be away: everybody Home Assistant can locate, or only the persons you tick.
- **During events of a calendar**: from the beginning of an event to its end. With **Only events with the word**, only events with that word in their name count, for example *closed*.

Then there are two switches, both on:

- **End when the first person is there**: a mode that started by itself ends as soon as one of those persons is at the place, also when the event is still going on.
- **Send a message when it starts or ends by itself**, to [where alerts go](alerts-and-notifications.md). It has the name of the mode and the number of its devices. During [Do not disturb](alerts-and-notifications.md#do-not-disturb) it waits, and a mode that started and ended in the same night is not told at all.

### A second home

This is for a second home whose devices are in this Home Assistant. If it has a Home Assistant of its own, see [Other houses](other-houses.md).

1. In Home Assistant, make a zone of the second home: **Settings → Areas, labels & zones → Zones**.
2. Make a mode such as *Cottage is empty* with **Set these devices off duty**, and tick the devices that are there.
3. Under **Start by itself**, tick **When everybody has been away for**, and choose the zone at **Away from**.

The devices there rest while nobody is at the cottage, whether you are at home or on the road. When the first of you arrives, they are set up again.

Home Assistant sees somebody in such a zone only when they have a phone or tracker with a place on the map. A router knows who is in its own house and nothing more, so a person who has only that is never seen to arrive. The dialog names the persons it is about.

### What it never does

- **A mode you turn on is yours.** Only you end it, whoever arrives and whatever the calendar says. That is also so for one that started by itself and that you turned off and on again.
- **Turned off is turned off.** It does not start again while the same people are still away, or during the same event. It can start again after somebody was there, or with the next event.
- **Unknown is not away.** A person who cannot be located could be there. So could somebody whose router says *not home*, when the place is another one than Home. That starts nothing and ends nothing.
- **Nothing is guessed.** When the zone, a person or the calendar is gone from Home Assistant or cannot be read, the mode stays as it is, on or off. Its line on the Overview says *Cannot start or end by itself: something it goes by is gone*. When you give one of them another entity id, the mode follows.
- **What says who is there stays loaded.** Off Duty does not unload an integration that the persons, their trackers or the calendar of a mode come from, because nobody would be seen to arrive.
- While Off Duty is [paused](pause.md), no mode starts by itself. The hours are kept through a restart, and nothing starts before Home Assistant has started.

**Who is where stays private.** Only administrators see the persons, the zone, the calendar and the word, and only in the panel. Everybody can see that the mode is on: the switch, the log and the message say that it started or ended by itself, and not why. When the zone is a place where somebody lives, choose a name for the mode that does not say more than you want.

A mode that [keeps its devices on duty](#modes) can start by itself too, for example during the events *visit* of a calendar.

## What goes first

The first of these that has something to say about a device wins:

1. [Wake](rules.md#set-off-and-wake): on duty.
2. *Set off* by hand, or [holiday mode](holiday-mode.md): off duty.
3. A time you [planned once](rules.md#off-duty-once) that is going on: off duty.
4. **A mode that is on**: off duty or on duty.
5. The [rule](rules.md) of the device, with its exceptions and its wait.

- **Two modes can disagree about a device.** Then it is on duty.
- **A [must-stay-on](must-stay-on.md) device cannot be in a mode.** When a device gets that rule later, the mode leaves it alone.
- **A mode does not wait.** *Wait before unloading* is for rules.
- **While Off Duty is [paused](pause.md)**, nothing is unloaded. A mode stays on, and does its work after the pause.
- **Wake** on one device goes before a mode, and the mode stays on for its other devices. Until its rule next changes: also until the mode is turned off, or on again. [For a while](rules.md#wake-for-a-while): at the end the mode decides again.
- When you turn on a mode that sets devices off duty, it ends an earlier wake that had no end. A wake for a while goes on.

## Good to know

- **A mode switches nothing off or on.** It tells Off Duty that devices are off on purpose, or that they should be there. When a mode keeps a device on duty whose plug is off, that device is expected back, and you can get the alert that it [did not come back](alerts-and-notifications.md). Choose the devices that are really on.
- **It stays on** through a restart of Home Assistant and a change of the settings, until somebody turns it off, or until it ends by itself when it [started by itself](#start-by-itself).
- **Take a device out of a mode, or delete the mode, while it is on:** the rule of that device decides again at once. After deleting a mode there is an **Undo** button, which brings it back as it was, also when it was on.
- **When you stop watching a device**, it keeps its place in the mode for as long as you can undo that, and until you save the mode again.
- **Nobody knows when a mode ends.** So while one is on, [Coming up](the-panel.md#coming-up) only has the changes that are certain with and without it, and [What if it were another time](the-panel.md#what-if-it-were-another-time) says *It depends* for its devices, unless their rule says the same as the mode.
- **The log** has *Mode turned on* and *Mode turned off* with the name of the mode, or *Mode started by itself* and *Mode ended by itself*.
- The name of a mode is not private: it is the name of a switch, so everybody who can open a dashboard can read it. Somebody who may only [look at the panel](the-panel.md#who-sees-the-panel) sees the modes without their switches.

## From a dashboard or an automation

Each mode has a switch in Home Assistant, on the device *Off Duty*: `switch.off_duty_mode_<name>`. Its entity id stays the same when you give the mode another name. The panel shows the id at the bottom of the dialog of the mode.

A mode can follow persons or a calendar [by itself](#start-by-itself). When it should follow something else, let an automation turn its switch:

```yaml
alias: Workshop closed follows the alarm
triggers:
  - trigger: state
    entity_id: alarm_control_panel.workshop
    to:
      - armed_away
      - disarmed
actions:
  - action: "switch.turn_{{ 'on' if trigger.to_state.state == 'armed_away' else 'off' }}"
    target:
      entity_id: switch.off_duty_mode_workshop_closed
```

| Attribute | Meaning |
| --- | --- |
| `does` | `off_duty` or `on_duty` |
| `devices` | The device ids it can do something with |
| `since` | When it was turned on. Empty while it is off |
| `admins_only` | `true` when only administrators may turn it on or off: see [Who may control it](the-panel.md#who-may-control-it) |

The switch is a setting of the device *Off Duty*, so Home Assistant does not show it to [voice assistants](voice.md) or put it on an automatic dashboard by itself.
