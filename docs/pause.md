# Pause

A pause stops all unloading while you are fault finding. Everything loads as normal until the pause ends.

1. On the Overview, choose **Pause**.
2. Choose how long: **For an hour**, **Until a time**, or **Until I resume**.
3. Choose **Pause**.

While Off Duty is paused:

- Nothing gets unloaded, whatever the reason: a rule, a rule for a label or a room, something set by hand or [planned once](rules.md#off-duty-once), or [holiday mode](holiday-mode.md).
- What is unloaded now is set up again at once, without the boot delay.
- The Overview says until when, and how many devices would be off duty now. Those devices are in **On duty**, with the reason they would be off duty.
- The [binary sensor](entities.md) of such a device is `off`, as for any device on duty, so you see its errors. Its `paused` attribute is `true`.
- [Must-stay-on](must-stay-on.md) devices are watched as always, with their alerts. To work on one of them, use [Working on it](must-stay-on.md#working-on-it).

A device that is really off cannot start, so its integration shows as failed or retrying during the pause. That is what a pause is for. Off Duty raises no *did not come back* alert for it, makes no tries of its own, and learns nothing about its boot delay from that start.

When you switch such a device on during the pause, its rule ends and Off Duty expects it back as usual. If its integration had stopped trying, Off Duty [tries again](how-it-works.md#if-the-integration-does-not-start) from that moment.

## When it ends

**Resume** ends it. A pause for an hour or until a time ends by itself.

The rules, what was set by hand and a holiday then decide again at once. A pause cancels none of them. A device whose rule held during the pause goes off duty straight away: the time counts for [Wait before unloading](rules.md#wait-before-unloading).

A pause survives a restart of Home Assistant. An end that passed while Home Assistant was down takes effect when it starts.

## What a pause does not change

- A device that is [marked only](how-it-works.md#marked-only), because its integration is never unloaded, stays marked off duty. Nothing of it was unloaded, so there is nothing to pause. A device that is only marked because it shares its integration with other devices is on duty during the pause, like the rest, and so is a device whose rule has [Only mark it](rules.md#only-mark-it) turned on.
- A rule [on trial](rules.md#try-a-rule-first) goes on as before. It unloads nothing anyway.
- A device you woke stays awake. If a [wake for a while](rules.md#wake-for-a-while) ends during the pause, nothing is unloaded until the pause ends.

## From an automation

`switch.off_duty_paused` is on while Off Duty is paused. Turning it on pauses until you turn it off. For a pause that ends by itself, use [`off_duty.pause`](actions-and-events.md#off_dutypause). `off_duty.resume` ends any pause.
