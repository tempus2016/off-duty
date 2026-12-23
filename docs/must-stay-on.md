# Must stay on

For devices that should never be off: a freezer plug, a leak sensor, a router. A must-stay-on device is never off duty and its integration is never unloaded.

Open the device in the panel and choose **Must stay on**.

You get an [alert](alerts-and-notifications.md) when, for 5 minutes:

- every entity of the device is `unavailable`, or
- its switch is `off`, if you chose one under **Its switch**.

You can change the 5 minutes in **Settings → Must-stay-on devices**. An `unknown` entity does not count as missing.

## Its switch

Choose the switch that powers the device. It can be a `switch`, a `light` or an `input_boolean`. The device's own switch is fine here.

## Turning it on again

A smart plug can come back from a power cut switched off, with the freezer behind it. Under **If it is off**, choose what to do:

| Choice | What happens |
| --- | --- |
| **Only tell me** | You get the alert. This is the default |
| **Turn it on after an outage** | Turned on if it was on before the plug was unavailable, or before Home Assistant restarted. A plug that somebody switches off stays off, and you get the alert |
| **Always turn it on** | Turned on even when somebody switched it off |

Off Duty waits 10 seconds, turns the switch on, checks that it is on, and tells your phone.

It tries **at most 3 times an hour**. A plug that keeps switching itself off may be doing so for safety. After the third try you get the alert instead.

!!! note "Check the plug's own setting too"

    Many plugs can be told what to do after a power cut. Set that to *on*: it works without Home Assistant. A power cut so short that Home Assistant never saw the plug go unavailable looks the same as somebody switching it off.

## Turn it on yourself

When the switch is off, the Overview shows the device under **Needs attention**, with a **Turn on** button.

## Holiday mode

Must-stay-on devices cannot be chosen for [holiday mode](holiday-mode.md), and keep their alerts while you are away.
