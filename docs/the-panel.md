# The panel

**Off Duty** in the sidebar, for administrators. *Configure* on the integration's page opens the same panel.

## Overview

![The Overview tab](images/overview.png)

From top to bottom: what needs attention, what is off duty and why, what is waking up, what is [on trial](rules.md#try-a-rule-first), suggestions, and what is on duty or must stay on.

The mark in front of a heading shows the state: a ring is off duty, half filled is waking up or on trial, and filled is on duty. Green means that every must-stay-on device in the list is fine, orange that an alert is on its way, and red that something is wrong.

| Button | What it does |
| --- | --- |
| **+** | Adds a device, or a [rule for a label or a room](rules.md#a-rule-for-a-label-or-a-room) |
| **Set off** | Puts a device off duty by hand, on top of its rule |
| **Wake** | Puts it back on duty and sets its integration up straight away: until its rule next changes, for some minutes, or until a time. See [Wake for a while](rules.md#wake-for-a-while) |
| **Longer** | On a device that was woken for a while: changes when it goes off duty again |
| **Now** | Sets up a device that is waking up without waiting for the rest of the boot delay. On a device that is [waiting before unloading](rules.md#wait-before-unloading): puts it off duty without waiting for the rest. On a device whose integration [did not start](how-it-works.md#if-the-integration-does-not-start): makes the next try at once |
| **Make it real** | On a device whose rule is [on trial](rules.md#try-a-rule-first): ends the trial, after asking. From then on the rule unloads |
| **Change rule** | On a device on trial whose rule does not fit: opens the editor |
| **Decide** | On a device whose trial is over: make the rule real, change it, or stop watching |
| **Turn on** | Switches the plug of a must-stay-on device back on |
| **Working on it** | On a must-stay-on device: [no alerts and no turning on again](must-stay-on.md#working-on-it) for 30 minutes, 2 hours, or until you say it is done |
| **Done** | On a device that is being worked on: watching starts again from now |
| **Review** | Opens a [suggestion](suggestions.md) in the editor |
| **Watch it** | Gives a [suggested device](suggestions.md#a-device-that-must-stay-on) the rule Must stay on |
| **Holiday mode** | Starts [holiday mode](holiday-mode.md) |
| **Pause** | [Pauses](pause.md) Off Duty while you are fault finding: nothing is unloaded, for an hour, until a time, or until you resume |
| **Resume** | On the line that says Off Duty is paused: ends the pause |

Tap a device to open its editor.

A must-stay-on device with a [low battery, or one that has sent nothing for hours](must-stay-on.md#low-battery-and-gone-quiet), is listed under **Needs attention** in orange: it is still there. Red is for a device that is gone.

A device whose [rule cannot work](troubleshooting.md#a-rule-that-cannot-work) is listed there too, in orange, with the reason and the button **Fix rule**: *Office printer · Its rule uses switch.office_plug, which does not exist any more*, or *Garden fountain · Its rule uses Garden plug, unavailable for 9 days · the rule keeps its last answer*. **Fix rule** opens the editor with the reason at the top. The row is red when the device is off duty by that very part of its rule, so on an answer that cannot change. The device also stays in its own list, where its buttons are. For the rule of a label or a room the reason is on the card **Rules for labels and rooms**, once, and not on each of its devices.

A must-stay-on device shows its [uptime](must-stay-on.md#uptime) on its row: the percentage of the last 30 days it was there, and a bar for each of those days. Red is a day with an outage.

Once a label or a room has a rule, the card **Rules for labels and rooms** lists them, each with its rule and the number of devices that have it. **Edit** opens the rule, and **Rule for a label or room** makes another one. A device that has its rule from a label or a room says so, for example *from label Seasonal*. Tapping it asks whether to change that rule for all its devices, or to give this device a rule of its own.

## The editor

![The rule editor](images/editor.png)

The sentence at the top says what the rule does, and what it would do right now. It changes while you edit.

- **Off on purpose** or **Must stay on** decides what kind of device it is. See [Rules](rules.md) and [Must stay on](must-stay-on.md).
- For a must-stay-on device, **Alert when its battery is low** and **Alert when it goes quiet** are [two warnings](must-stay-on.md#low-battery-and-gone-quiet) about a device that still shows as available. Each shows what the device says now.
- **Include all devices of this integration** makes the other devices of the same integration follow this rule. See [Rules](rules.md#include-all-devices-of-an-integration).
- **Try it first** puts the rule [on trial](rules.md#try-a-rule-first) for a number of days: Off Duty notes what the rule would do and unloads nothing. For a rule on trial it shows what was seen so far.
- **More options** has the device's own boot delay, with [how long the device needed](how-it-works.md#how-long-a-device-needs) on its last starts and a longer delay to use when it was too short. It also has [Wait before unloading](rules.md#wait-before-unloading): how long the rule has to hold first. *If it does not start* is how many times Off Duty [tries to start its integration](how-it-works.md#if-the-integration-does-not-start). [Only mark it](rules.md#only-mark-it) keeps the integration loaded: the boot delay and the tries then go, because nothing is set up again. [While it is off duty, also switch off](rules.md#switch-automations-off-too) is a list of automations that are switched off with the device and on again when it is back. It also says whether Off Duty can unload its integration or only mark the device.
- **Use this rule for other devices too** saves the rule for more devices at once. See [Rules](rules.md#one-rule-for-several-devices).
- **Stop watching** deletes the rule. The device and its entities stay in Home Assistant, and an unloaded integration is set up again. A device with a label or in a room that has a rule gets that rule instead, and stays watched.

The editor of a [rule for a label or a room](rules.md#a-rule-for-a-label-or-a-room) is the same, without *Must stay on* and the choices that are for one device. On top it lists the devices that get the rule and the ones that are left out. **Delete rule** stops watching all of them.

## Log

![The Log tab](images/log.png)

The last 200 things Off Duty did, each with the reason. **Problems** shows only what went wrong.

## Settings

![The Settings tab](images/settings.png)

| Setting | Default | Range |
| --- | --- | --- |
| Boot delay | 60 s | 0 to 900 s |
| Alert if it is still unavailable after | 10 min | 0 (off) to 1440 min |
| Must-stay-on devices: alert after | 5 min | 1 to 1440 min |
| Must-stay-on devices: one alert for one cause | On | On or off |
| Where alerts go | Repairs only | Any notifier |
| Repeat every | 0 (once) | 0 to 168 h |
| Weekly summary | Off | On or off, a day of the week and a time |
| Suggest devices | On | On or off |
| Show the reason in the integration's name | Off | On or off |

*Save* appears as soon as something changed.

**One alert for one cause** sends one alert that names the hub or the integration when its must-stay-on devices go missing together, not one for each device. [When alerts are grouped, and when not](alerts-and-notifications.md#one-alert-for-one-cause).

**Weekly summary** sends one notification a week, to the places the alerts go to, with what Off Duty did and what needs a look: new suggestions, rules that cannot work or were not used, and devices that did not come back. [What is in it](alerts-and-notifications.md#a-summary-once-a-week).

**Show the reason in the integration's name** helps when you look at *Settings → Devices & services*. Home Assistant only says *Not loaded* there, so Off Duty puts the reason behind the name, for example *Living room TV (off duty: its plug is off)*. The integration gets its own name back before it is loaded again, when Home Assistant stops, and when you turn the setting off or remove Off Duty. A name you change in the meantime is kept. The overview card of the integration still only counts the entries that are not loaded.

## Languages

The panel is in English, Brazilian Portuguese, Dutch, French, German, Italian, Polish, Russian, Simplified Chinese, Spanish and Turkish. It uses the language of your profile. Repairs issues and settings are translated too, and notifications use the language of Home Assistant.

Native speakers have not checked the translations yet. [Corrections are welcome](https://github.com/tempus2016/off-duty/issues/new/choose).
