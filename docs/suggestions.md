# Suggestions

Once a day, Off Duty looks through your history for devices that seem to need a rule.

![Three suggestions: a monitor that is offline every night, a printer that was unavailable all week, and speakers that go offline with their plug](images/suggestions.png)

**Review** opens the editor with the rule filled in. **Nothing changes until you save it.** **Ignore**, in the editor, stops suggesting that device.

## What it looks for

| Suggestion | When |
| --- | --- |
| **A plug that powers the device** | The device goes offline within 2 minutes of the same plug turning off, at least 3 times and at least 3 out of 4 times |
| **A plug that is always on, but draws next to nothing** | The device is offline each time the plug's power is low, at least 3 times. The suggested rule has a fitting number of watts |
| **Off at about the same time every day** | It goes offline and comes back at about the same times (within 20 minutes) on at least 3 out of 4 days, and at least 4 times. Weekdays and weekends are told apart |
| **Mostly offline** | Unavailable for at least half of the last 7 days, or of the days on record if there are only 3 to 6 |
| **The Off Duty label** | You gave the device a label named *Off Duty* |

Power suggestions leave out sensors that measure more than 20 W while the device is off, such as a meter for the whole house.

Integrations that are [never unloaded](how-it-works.md#never-unloaded) are only suggested by label.

Devices that follow another device's rule are not suggested.

## A longer boot delay

A device that has a rule can be suggested too. Off Duty [times how long each device takes to answer](how-it-works.md#how-long-a-device-needs) after its rule ends. When the first try to start its integration failed 3 times in a row, because the device needed longer than its boot delay, it shows up here:

*Office printer · Needs longer to start: about 95 s, its boot delay is 60 s*

**Review** opens the editor at **More options**, where **Use 120 s** fills in the boot delay. Nothing changes until you save. **Ignore**, next to it, takes the suggestion out of the Overview until the device needs even longer. It stays in the editor.

This needs no history: Off Duty measures it itself. Devices that have their rule from a [label or a room](rules.md#a-rule-for-a-label-or-a-room) are not listed here, because that rule has one boot delay for all its devices. Their editor shows the measurement when you give them a rule of their own.

## Many devices at once

Create a label named **Off Duty** and give it to devices from the device list. They all show up as suggestions, so you can give each one a rule.

## Settings

Under **Settings → Suggestions**:

- **Suggest devices** turns suggestions on or off. Off, the Overview does not suggest a longer boot delay either; the editor still shows it.
- **Look now** looks through the history straight away.
- **Suggest again** brings back the devices you ignored, and the boot delays you ignored.

## How far back

Off Duty looks back 14 days, or as far as your recorder keeps history. That is 10 days unless you changed it. It needs the recorder, and entities you excluded from it cannot be matched. Nothing leaves Home Assistant.
