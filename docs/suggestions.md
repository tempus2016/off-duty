# Suggestions

Once a day, Off Duty looks through your history for devices that seem to need a rule. A device whose integration cannot connect right now is suggested the same day, without any history.

![Three suggestions: a monitor that is offline every night, a printer that was unavailable all week, and speakers that go offline with their plug](images/suggestions.png)

**Review** opens the editor with the rule filled in. **Nothing changes until you save it.** **Ignore**, in the editor, stops suggesting that device.

## What it looks for

| Suggestion | When |
| --- | --- |
| **A plug that powers the device** | The device goes offline within 2 minutes of the same plug turning off, at least 3 times and at least 3 out of 4 times |
| **A plug that is always on, but draws next to nothing** | The device is offline each time the plug's power is low, at least 3 times. The suggested rule has a fitting number of watts |
| **Off at about the same time every day** | It goes offline and comes back at about the same times (within 20 minutes) on at least 3 out of 4 days, and at least 4 times. Weekdays and weekends are told apart |
| **Mostly offline** | Unavailable for at least half of the last 7 days, or of the days on record if there are only 3 to 6 |
| **Its integration cannot connect** | Home Assistant has kept retrying the integration for 10 minutes. [No history needed](#an-integration-that-cannot-connect) |
| **The Off Duty label** | You gave the device a label named *Off Duty* |

Power suggestions leave out sensors that measure more than 20 W while the device is off, such as a meter for the whole house.

Integrations that are [never unloaded](how-it-works.md#never-unloaded) are only suggested by label.

Devices that follow another device's rule are not suggested.

## An integration that cannot connect

When a device is switched off, Home Assistant keeps retrying its integration: the integration page says *Failed to set up, will retry*. That is what Off Duty is there to prevent, and Home Assistant says it at once. So Off Duty does not wait for history here. After 10 minutes of retrying, each device of that integration that has no rule is suggested:

*AV receiver · Its integration cannot connect since 23:31 · found today, no history needed*

Off Duty keeps its own short record of these periods, for 14 days. When the same thing happens at about the same time (within 30 minutes) on the following days, the suggestion says so:

*AV receiver · Its integration cannot connect, 3 nights in a row from about 23:30 · no history needed*

**Review** opens the editor, which lists the last 5 periods. An integration that cannot start has no entities, so there is no plug to match: choose the rule yourself. Only when the periods began and ended at about the same times on at least 3 days, with a weekend among the days seen, does the editor fill in **Between two times of day**. Nothing changes until you save.

The suggestion goes away when the integration connects again, and comes back the next time it has retried for 10 minutes.

What is left out:

- A period shorter than 10 minutes, such as a device that was slow once or a restart of Home Assistant. It is not recorded either.
- An integration that *failed to set up* for good, for example after a wrong configuration. Home Assistant does not retry those, and a rule would hide a real fault.
- An integration that asks you to sign in again.
- Integrations that are [never unloaded](how-it-works.md#never-unloaded), integrations you disabled, and devices that have a rule or follow one.

When the daily look through the history finds the same device, you get one suggestion. A plug, a plug's power or a time of day from the history goes first, because it comes with a rule that fits. An integration that cannot connect goes before *Mostly offline* and before the label.

## A longer boot delay

A device that has a rule can be suggested too. Off Duty [times how long each device takes to answer](how-it-works.md#how-long-a-device-needs) after its rule ends. When the first try to start its integration failed 3 times in a row, because the device needed longer than its boot delay, it shows up here:

*Office printer · Needs longer to start: about 95 s, its boot delay is 60 s*

**Review** opens the editor at **More options**, where **Use 120 s** fills in the boot delay. Nothing changes until you save. **Ignore**, next to it, takes the suggestion out of the Overview until the device needs even longer. It stays in the editor.

This needs no history: Off Duty measures it itself. Devices that have their rule from a [label or a room](rules.md#a-rule-for-a-label-or-a-room) are not listed here, because that rule has one boot delay for all its devices. Their editor shows the measurement when you give them a rule of their own.

## Many devices at once

Create a label named **Off Duty** and give it to devices from the device list. They all show up as suggestions, so you can give each one a rule.

## Settings

Under **Settings → Suggestions**:

- **Suggest devices** turns suggestions on or off. Off, the Overview does not suggest a longer boot delay either; the editor still shows it. Off Duty also stops recording which integrations cannot connect.
- **Look now** looks through the history straight away.
- **Suggest again** brings back the devices you ignored, and the boot delays you ignored.

## How far back

The daily look goes back 14 days, or as far as your recorder keeps history. That is 10 days unless you changed it. It needs the recorder, and entities you excluded from it cannot be matched.

An [integration that cannot connect](#an-integration-that-cannot-connect) and a [longer boot delay](#a-longer-boot-delay) need no recorder: Off Duty notes those itself, from the day you install it or turn suggestions on. It keeps 14 days of the first and the last 8 starts of the second.

Nothing leaves Home Assistant.
