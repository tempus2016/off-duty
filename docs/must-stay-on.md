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

### If turning it on fails

Turning a plug on can fail in two ways, and they need different answers:

- **The plug does not answer.** Off Duty asks it to turn on, and it never reports *on*: not once in 3 tries. The integration of the plug often hangs then, and a reload brings it back.
- **The plug goes on and switches itself off again.** It answers, so nothing hangs. It may switch off because of an overload. A reload would not help, and turning it on again and again is not safe. Off Duty never reloads anything for this, and the 3 tries an hour stay 3.

For the first case, choose under **If turning it on fails**:

| Choice | What happens |
| --- | --- |
| **Reload its integration, then alert** | After the third try that got no answer, Off Duty reloads the integration of the switch, once. When the switch answers again, it tries one more time. The log says *Reloaded its integration* and, when it worked, *Turned on · After the reload*. You get the alert only if the switch is still off |
| **Alert at once** | Nothing is reloaded. You get the alert |

The choice shows when you chose to turn the switch on. A new rule starts with *Reload its integration, then alert*. A rule you made before this setting existed reloads nothing until you choose it.

What Off Duty reloads is the integration that the **switch** belongs to, which is not always the integration of the device behind it. The limits:

- One reload for each time the switch is off, and at most one an hour for an integration, also when several of your devices have a plug of that integration.
- It waits up to 1 minute for the reload and for the switch to answer. The alert does not come in that minute. It comes after it at the latest, and it says that a reload was tried.
- **Never a hub.** The integration of a Zigbee, Z-Wave, Matter, Hue or MQTT plug is the whole network. Off Duty does not reload that for one plug, and the editor says so in place of the choice. The same for a switch from YAML, which has no integration to reload.
- Not while you are [working on it](#working-on-it).
- Everything else of that integration is unavailable for the few seconds of the reload. That is far too short for an alert about another must-stay-on device of the same integration.

A must-stay-on device without a switch, which is only unavailable, is never reloaded: this is about turning a switch on.

!!! note "Check the plug's own setting too"

    Many plugs can be told what to do after a power cut. Set that to *on*: it works without Home Assistant. A power cut so short that Home Assistant never saw the plug go unavailable looks the same as somebody switching it off.

## Turn it on yourself

When the switch is off, the Overview shows the device under **Needs attention**, with a **Turn on** button.

## Working on it

When you defrost the freezer or move the router, you switch it off yourself. Say so first, and Off Duty leaves the device alone while you work:

1. On the Overview, find the device under **Must stay on**, or under **Needs attention** if it is off already.
2. Choose **Working on it**.
3. Choose **For 30 minutes**, **For 2 hours** or **Until I say it is done**, then **Start**.

While you work:

- There is no alert, no Repairs issue, no notification and no [event](actions-and-events.md#events) about the device. An alert that is open is cleared.
- **Off Duty does not turn its switch on again**, whatever you chose under *If it is off*. Your hands may be in it.
- The device stays under **Must stay on**, as *Being worked on · watching starts again at 15:40*. The row also says whether it is off or unavailable.
- Its [sensor](entities.md) `binary_sensor.off_duty_<device>` is `on`, with the reason `Being worked on`.

Watching starts again at the end of the time, or when you choose **Done**. It starts fresh from that moment:

- A device that is still off or unavailable gets the usual 5 minutes before the alert.
- If its switch is off and you chose *Always turn it on*, Off Duty turns it on after 10 seconds. That try counts toward the 3 an hour.
- With *Turn it on after an outage*, a switch you switched off during the work stays off, and you get the alert after the 5 minutes.

The longest time is 24 hours. Work goes on through a restart of Home Assistant, and an end that passed while Home Assistant was down takes effect when it starts.

!!! warning "Until I say it is done has no end"

    A freezer that is forgotten in this state is not watched at all. So Off Duty reminds you after 24 hours, and every 24 hours after that: a Repairs issue, and a notification to [where your alerts go](alerts-and-notifications.md#who-gets-them). The row in the Overview turns red. Choose a time when you can.

[Pause](pause.md) is for something else: it stops unloading, and must-stay-on devices are watched as always. *Working on it* is the way to silence one of them.

Automations can use [`off_duty.start_maintenance`](actions-and-events.md#off_dutystart_maintenance) and `off_duty.end_maintenance`.

## Uptime

For each must-stay-on device Off Duty keeps how much of the time it was there. On the Overview, under **Must stay on**, each row shows:

- the figure, such as **99.98%**, with the days it is over. That is *30 days*, or fewer while Off Duty has not counted that long.
- a bar for each of the last 30 days. Green is a day without an outage, red a day with one, grey a day there are no numbers for. Hold the pointer over a bar for the date and how long the device was down.

The same figure is the sensor [`sensor.off_duty_<device>_uptime`](entities.md#uptime-sensor), with the figure for the last 7 days and the number of outages as attributes.

What counts as **down** is what raises the alert, but from the first second and not after the 5 minutes:

- every entity of the device is `unavailable`, or
- its switch is `off`, if the rule has one.

What does not count:

- **Time you are [working on it](#working-on-it).** That is planned. It is counted apart, as `maintenance_30`, and is left out of the percentage.
- **Time nobody watched.** While Home Assistant is off, restarting or starting, or Off Duty is turned off, nobody knows how the device was. That time is neither up nor down: the percentage is over the time that is known. A device that was down before a restart and is still down after it has one outage, not two.
- An `unknown` entity, as for the alert.
- A switch that is itself `unavailable`. That says nothing about what is behind it.

An **outage** is counted once the device has been down for a minute. A shorter one adds its seconds to the downtime, but a device that misses one poll does not show as 12 outages. An outage that goes on over midnight is one outage, on the day it began, and each day gets its own share of the time.

A day is a day of the clock at home. The 30 days are today and the 29 before it, and the 7 days are today and the 6 before it.

The sensor is `unknown` until one hour is known, because the first minute down would otherwise read as a disaster. It never shows 100% when there was any downtime: 99.999% is shown as 99.99%.

Off Duty counts this itself, from the day you install the version that has it or make the rule. It does not read the history: Home Assistant keeps 10 days of it unless you changed that, and after a restart the history looks as if every device had been away. So the first figures are over a few days only, and the row says how many. The numbers survive a restart. They are deleted with the rule.

!!! note "Only for must-stay-on devices"

    A device with an off-duty rule has no uptime. It is off on purpose for hours each day, and that time is not downtime. A percentage that mixed the two would say nothing.

## Holiday mode

Must-stay-on devices cannot be chosen for [holiday mode](holiday-mode.md), and keep their alerts while you are away.
