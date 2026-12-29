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
- **It stays on** through a restart of Home Assistant and a change of the settings, until somebody turns it off.
- **Take a device out of a mode, or delete the mode, while it is on:** the rule of that device decides again at once. After deleting a mode there is an **Undo** button, which brings it back as it was, also when it was on.
- **When you stop watching a device**, it keeps its place in the mode for as long as you can undo that, and until you save the mode again.
- **Nobody knows when a mode ends.** So while one is on, [Coming up](the-panel.md#coming-up) only has the changes that are certain with and without it, and [What if it were another time](the-panel.md#what-if-it-were-another-time) says *It depends* for its devices, unless their rule says the same as the mode.
- **The log** has *Mode turned on* and *Mode turned off* with the name of the mode.
- The name of a mode is not private: it is the name of a switch, so everybody who can open a dashboard can read it. Somebody who may only [look at the panel](the-panel.md#who-sees-the-panel) sees the modes without their switches.

## From a dashboard or an automation

Each mode has a switch in Home Assistant, on the device *Off Duty*: `switch.off_duty_mode_<name>`. Its entity id stays the same when you give the mode another name. The panel shows the id at the bottom of the dialog of the mode.

A mode has no hours or conditions of its own. When it should follow something, let an automation turn its switch:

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
