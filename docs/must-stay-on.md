# Must stay on

For devices that should never be off: a freezer plug, a leak sensor, a router. A must-stay-on device is never off duty and its integration is never unloaded.

Open the device in the panel and choose **Must stay on**. Smoke, gas and leak sensors, and fridges and freezers, that were never offline are [suggested](suggestions.md#a-device-that-must-stay-on) in the Overview: **Watch it** gives them this rule.

You get an [alert](alerts-and-notifications.md) when, for 5 minutes:

- every entity that [comes from the device](#which-entities-decide) is `unavailable`, or
- its switch is `off`, if you chose one under **Its switch**.

You can change the 5 minutes in **Settings → Must-stay-on devices**. An `unknown` entity does not count as missing.

The alert comes at night too, also during [Do not disturb](alerts-and-notifications.md#do-not-disturb). For a device that is not that urgent, turn on [**Its alerts can wait**](alerts-and-notifications.md#let-the-alerts-of-one-device-wait) in its rule.

When several must-stay-on devices go missing with their hub or their integration, or all of them at once, they share [one alert that names the cause](alerts-and-notifications.md#one-alert-for-one-cause).

A device can also answer and still not do its work, like a freezer at −9 °C. For that, set [a limit for one of its values](#a-value-that-is-wrong). Or it can hang, like a thermometer that has shown 21.3 °C since Tuesday: for that there is an alert when [a value is stuck](#a-value-that-is-stuck).

A device on a battery can also warn you before it is gone: when its [battery is low, or when it has sent nothing for hours](#low-battery-and-gone-quiet).

## Which entities decide

Not every entity on a device page comes from the device. A helper can be linked to a device, another integration can add its own entities to it, and over MQTT a second tool can add entities to a device of Zigbee2MQTT. Such entities stay available when the device itself is dead. If they counted, the device would never be missing.

So Off Duty judges a device by the entities that come from it. Left out are:

- **Entities you disabled**, and Off Duty's own.
- **Entities of another integration** than the one the device belongs to: a helper with the device chosen in its settings, a template, a battery or power add-on, a ping.
- **With MQTT, entities of a tool that only names the device.** All MQTT entities belong to the one MQTT integration, so Off Duty reads how each was announced. The tool the device comes from describes it: manufacturer, model, the hub it is connected through. A tool that adds entities to it gives only its identifiers and perhaps its name. When one source describes the device and another only names it, the second one does not count. Zigbee2MQTT describes its devices, so the entities of Zigbee2MQTT decide, and not those an add-on puts on the same device.

The tracker a router integration has for a device never becomes unavailable: it says *Away* when the device is gone. So a tracker of that kind that says *Away* does not keep a device from being missing when everything else of the device is unavailable. That is how an extender of a mesh network looks when it has no power. A device that has nothing but its tracker, such as a phone your router sees, is never missing for being away.

When a step would leave nothing, it is skipped: a device that only has a helper's entity is judged by that. And when two MQTT sources both describe the device, or none does, all their entities count, as all entities did up to version 0.3.0.

The editor shows the result. Under **Must stay on** it says *Missing when all of these are unavailable* with the entities, and *Not counted, because something else added them to this device* with the ones that are left out. Each list shows up to 6.

The same entities decide everything else that asks whether a device is there: its [uptime](#uptime), *seen again* and *did not come back* for a device that is off duty, how long it needs to start, and the [suggestions](suggestions.md).

!!! note "If you write a tool that adds MQTT entities to somebody else's device"
    Give only `identifiers` (or `connections`) and, if you like, `name` in the `device` part of your discovery messages, and set `origin`. Then your entities do not vouch for a device that is not yours. Any of `manufacturer`, `model`, `model_id`, `sw_version`, `hw_version`, `serial_number`, `via_device`, `configuration_url` or `suggested_area` says that you describe the device.

With Zigbee2MQTT, an entity only goes `unavailable` for a dead device when **Availability** is turned on in the settings of Zigbee2MQTT. Without it, only a stopped Zigbee2MQTT makes its devices missing; use [gone quiet](#gone-quiet) for a single device.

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

## A spare that takes over

If a second device can do the work, such as a second pump, a backup heater or the old router, Off Duty can turn it on for you. In the rule, choose its switch, light or toggle helper under **When it is gone, turn this on**.

It is turned on when the [alert](alerts-and-notifications.md) comes: the device has been unavailable, or its switch has been off, for 5 minutes. If Off Duty may [turn that switch on again](#turning-it-on-again), it tries that first, in those 5 minutes. A warning, such as a low battery or a wrong value, does not turn the spare on.

The alert says what came of it:

| The alert says | What happened |
| --- | --- |
| *Spare pump was turned on in place of Pump.* | It worked |
| *Spare pump, the spare for Pump, is on already.* | Nothing was done |
| *Spare pump, the spare for Pump, could not be turned on.* | The spare is unavailable, does not exist any more, or did not say within 10 seconds that it is on. The Log has the reason. Look after it yourself |

!!! warning "Choose something that can run beside the device"

    Off Duty only sees that the device cannot be reached. It may be working all the same: when the internet, the hub or the Wi-Fi is down, everything behind it is unavailable. Do not choose anything that does harm when both are on.

What it does, and what it does not do:

- **Once for each outage.** Off Duty tries it once. If you switch the spare off, it stays off, also after a restart of Home Assistant. When the device was back and goes missing again, that is a new outage. If you say that you are [working on it](#working-on-it) and the device is still gone afterwards, it is still the same one.
- **Never off again.** Only you know when the spare can go. When the device is back, a message tells you if the spare that Off Duty turned on is still on.
- **Not in the first 5 minutes after Home Assistant starts.** Many devices are not there yet then. If the device is still missing after that, the spare is turned on, and a message of its own with the title *Spare device* says so.
- **During [Do not disturb](alerts-and-notifications.md#do-not-disturb) too.** Only the message can wait, not the spare.
- **Also when several devices share [one alert](alerts-and-notifications.md#one-alert-for-one-cause)**, and [after a power cut](alerts-and-notifications.md#after-a-power-cut). Then one message *Spare device* tells about all the spares.
- **Not while you are [working on](#working-on-it) the device.**

The Log has a line for it: *Spare turned on*, *Spare was on already* or *Spare not turned on*.

You cannot choose the switch of the device itself, a switch of the same device or its integration, or one whose integration Off Duty may unload. A switch that another rule uses is fine. Do you later give the device behind the spare a rule of its own? Then choose one that does not unload it. A spare that is deleted, disabled, or unavailable for more than a day puts the device under **Needs attention**, so you know before you need it.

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

There is a fourth way, which only a [button on a phone alert](alerts-and-notifications.md#buttons-on-a-phone) starts: **It is off on purpose**. The device is then not watched *until it is back*, which is when its switch is on again and it is available. The row says *Being worked on since 13:38 · not watched until it is back*, and **Done** ends it sooner. Like work without an end, it reminds you after 24 hours.

The longest time is 24 hours. Work goes on through a restart of Home Assistant, and an end that passed while Home Assistant was down takes effect when it starts.

!!! warning "Until I say it is done has no end"

    A freezer that is forgotten in this state is not watched at all. So Off Duty reminds you after 24 hours, and every 24 hours after that: a Repairs issue, and a notification to [where your alerts go](alerts-and-notifications.md#who-gets-them). The row in the Overview turns red. Choose a time when you can.

[Pause](pause.md) is for something else: it stops unloading, and must-stay-on devices are watched as always. *Working on it* is the way to silence one of them.

Only want to stop the repeats of an alert, and tell the others that you take care of it? That is [I am on it](alerts-and-notifications.md#i-am-on-it): the device stays watched.

Automations can use [`off_duty.start_maintenance`](actions-and-events.md#off_dutystart_maintenance) and `off_duty.end_maintenance`.

## Low battery and gone quiet

A leak sensor with an empty battery often still shows as available: nothing tells Home Assistant that it stopped. So the alert above never comes. Two more settings in the editor of a must-stay-on device catch it earlier:

| Setting | You get a warning when |
| --- | --- |
| **Alert when its battery is low**, under 15 % | The battery of the device is under the number you chose |
| **Alert when it goes quiet**, 6 h | Nothing was received from the device for that many hours, although it shows as available |

Both are off until you turn them on, and a rule you made before they existed does neither. Beside each one the editor shows what the device says now, such as *Now 82%* and *Last heard 3 min ago*, so you can choose numbers that fit.

These are warnings, not alerts that the device is gone:

- The device is listed under **Needs attention** in orange, as *Must stay on · Battery 9% · last heard 14 h ago*.
- There is one Repairs issue for each, and it clears itself.
- You get one notification when it starts and one when it is over, at the places [where your alerts go](alerts-and-notifications.md#who-gets-them). With **Repeat every** set, it is repeated once a day at most, however short the repeat time is.
- `binary_sensor.off_duty_<device>_missing` stays `off`, and the count of missing devices does not change. Automations that react to a device that is gone are not triggered. The sensor has the [attributes](entities.md#attributes-of-binary_sensoroff_duty_device_missing) `battery_low`, `battery`, `quiet` and `last_heard`, and there is an [event](actions-and-events.md#events) for each.
- They do not count as downtime in the [uptime](#uptime).
- While you are [working on the device](#working-on-it) there is neither. Afterwards a battery that is still low is told again, and the hours without a message count from the end of the work.

### The battery

Off Duty reads the battery from the entities of the device with the device class *battery*:

- a sensor in percent, or
- a binary sensor that is `on` while the battery is low. That one counts as low whatever number you chose.

With several, such as a lock with two cells, the lowest counts. A device without any gets no such setting: the editor says *This device has no battery sensor*.

The warning starts when the battery is **under** your number. It ends when the battery is **5 % above** it or more, so 20 % for a limit of 15 %. A battery that moves between 14 % and 16 % is told once, not every hour. The editor shows where it ends.

A battery sensor that is `unavailable` or `unknown` says nothing. Whatever was the case before stays so.

### How long the battery lasts

Under the battery setting the editor can say when that will be: **Under 15% in about 3 weeks**. Without a limit, or when the battery is under it already, it says when the battery is **empty**. Change the limit and the forecast follows.

It is an estimate from how the battery went down so far. Open **How this is counted** under it for the curve, the day it begins and the levels it went between. Off Duty reads one level for each of the last 90 days from the [long-term statistics](https://www.home-assistant.io/docs/backend/database/) of Home Assistant and lays a straight line through them.

There is no forecast, and nothing is shown, when the line would say too little:

- There are less than **14 days** of this battery. A rise of more than 10 % is a new or charged battery, and the days start again.
- The battery went down by less than **5 %** in those days.
- The line does not fit: the battery goes up and down, stays where it is, or stopped going down.
- The sensor goes in big steps, such as 100, 90, 80, and made **fewer than two** of them.
- It would be more than **half a year** from now.
- The sensor has no long-term statistics. It needs a *state class*, which most battery sensors have. Developer tools → Statistics lists the ones that do.

The estimate is in whole weeks, never a date. Cold weather, or a device that is used more, makes it sooner, and some batteries hold their level for months and then drop within days. Keep the warning on: it goes by what the battery says, not by an estimate.

To be told ahead, turn on [**Tell me when a battery runs out soon**](alerts-and-notifications.md#a-battery-that-runs-out-soon) in the settings.

### Gone quiet

"Last heard" is the moment Home Assistant last got something from the device. Off Duty finds it in one of two ways:

1. **The device has a *Last seen* sensor**: a sensor with a date and time in it and `last_seen` in its entity id. That is what the hub itself says, and it is used alone.
2. **Otherwise**: the last time one of its entities reported, whether the value changed or not. Only the entities its own integration made count. A helper you attached to the device does not, and neither does an entity that is `unavailable`.

!!! warning "Zigbee2MQTT and other MQTT devices need the Last seen sensor"

    Home Assistant writes the state of an MQTT sensor only when the value changes. A leak sensor that reports *dry, 80 %* every hour is not heard at all until one of the two changes, which can take weeks. The second way would call such a device quiet while it works. So for a device of MQTT, and every Zigbee2MQTT device is one, Off Duty only uses the *Last seen* sensor, and does not offer the setting without it.

    To get it with Zigbee2MQTT: in Zigbee2MQTT, open **Settings → Advanced** and set **Last seen** to `ISO_8601`. Then, in Home Assistant, open the device and enable its entity *Last seen*, which is disabled at first.

    If that sensor is removed or disabled later, the row of the device says *Cannot tell when it was last heard*, and there is no warning until it is back.

Other things to know:

- **After a restart of Home Assistant the count starts again**, unless the device has a *Last seen* sensor. Home Assistant does not remember when an entity last reported: when it starts, every entity is written again, and that looks like a message from the device. So a device that went quiet at noon, with Home Assistant restarted at 5 pm and a limit of 6 hours, is told at 11 pm and not at 6 pm. The warning can come late after a restart. It never comes early.
- A device that was already called quiet before a restart stays so: what Home Assistant writes in its first 5 minutes does not end the warning.
- Look at *Last heard* in the editor on a day the device works. A device that only sends when something changes, such as a door contact that nobody opens while you are away, is quiet for a long time and is fine. Choose more hours than its longest normal silence, or leave the setting off for it. The most is 168 hours, a week.
- A device that is `unavailable` or whose switch is off is not called quiet. The alert about that says it, and one alert for one device is enough. If the device was quiet first, that warning ends when the alert starts.

## A signal that gets weaker

A sensor in the shed worked for a year. Then somebody put a metal cupboard in front of it, and since then it drops out now and then. Its signal said so on the first day. Under **More options** in the editor of a must-stay-on device, turn on **Warn when its signal gets weaker**, and Off Duty looks at the signal once a day.

> **Shed sensor has a weaker signal**
> Its signal is -84 dBm now, 14 dB weaker than before. It dropped out at -86 dBm before. Bring it closer, or put a repeater in between.

It is a warning, like the ones about [a battery and a quiet device](#low-battery-and-gone-quiet): an orange row under **Needs attention**, one Repairs issue and one notification, repeated once a day at most, and one more message when the signal is better again. `binary_sensor.off_duty_<device>_missing` stays `off` and has the [attributes](entities.md#attributes-of-binary_sensoroff_duty_device_missing) `signal_weak` and `signal`. There is an [event](actions-and-events.md#events) too, `off_duty_signal`. The setting is off until you turn it on.

**Which sensor.** The device needs one of its own for its signal, in dBm or dB, or the *link quality* of Zigbee. With more than one, such as an RSSI and a link quality, you choose. It also has to be enabled, and Home Assistant has to keep [long-term statistics](https://www.home-assistant.io/docs/backend/database/) of it. The editor says which of these is missing. Many integrations create the sensor but leave it disabled: open the device in Home Assistant and enable it there. Off Duty does not do that for you.

**What is compared.** Home Assistant keeps one mean for each hour. Off Duty takes the middle one of the hours of a day, for the last 14 whole days, and holds the last 3 days against the ones before them. **The last two weeks** under the setting shows the days as a curve. A warning needs all of this:

- At least **9 days** on record, each with at least 12 hours. After you enable a sensor, that takes 9 days.
- **Even the best** of the last 3 days is much weaker than usual. One bad day, a wet weekend or a restart is not enough.
- The fall is **much larger than what this signal does anyway** from one day to the next.
- The fall is **large**: 12 dB or more, to under -60 dBm, or half of the link quality. When Off Duty knows at which signal this device dropped out before, half of that is enough (6 dB, or a quarter of the link quality), but only when the signal comes near that level.

Off Duty finds that level by itself. It takes the [outages](#outages-with-your-notes) of the last year and looks up the signal in the hour before each one. An outage with a signal as good as always had another cause, and does not count.

**When it is over.** When the signal has won back half of what was needed for the warning. When you [work on the device](#working-on-it), the warning goes at once and the days start again, because the device may stand somewhere else now. So after you move it, the next warning can come after 9 days at the earliest.

What it does not see:

- **A very slow fall**, of less than about 1 dB a day. Within two weeks that looks the same as the weather. When the level where the device dropped out is known, some of these are found, but not all.
- **A device that suddenly drops out.** For that there is the alert that it is missing. This one looks once a day, at days that are over.
- **Why it is weaker.** A door, a cupboard, an old battery or a router that was moved all look the same.

## A value that is wrong

A freezer that answers is not always a freezer that works: at −9 °C every entity is available and its plug is on, so nothing above raises an alert. Turn on **Alert when a value is wrong** in the editor of a must-stay-on device, and choose:

| Field | What to fill in |
| --- | --- |
| The value | A `sensor`, `number` or `input_number` that gives a number. Those of the device itself are at the top of the list, but it can be any other, such as a thermometer you put in the freezer |
| **over**, **under** | One limit or both, in the unit of the value. The editor shows what the value is now |
| **for … min** | How long it has to be past the limit first: 30 minutes, or 1 to 1440 |

For a freezer that is *over −15 °C for 30 min*. For a fridge, *over 8 °C* and *under 1 °C*. Choose more minutes than a defrost or an open door takes.

**Is the freezer behind this plug still running?** A plug answers, and is on, while the freezer behind it is dead. Its power tells, but a freezer rests between two runs and draws next to nothing then. Choose *under 5 W* and more minutes than its longest rest. Off Duty can [work those minutes out for you](suggestions.md#what-a-plug-feeds-has-stopped).

This is an alert, as urgent as a device that is gone:

- The device is listed under **Needs attention** in red, as *Must stay on · Freezer temperature: −9 °C (limit −15 °C) · since 13:38*.
- There is a Repairs issue, which clears itself, and a notification at the places [where your alerts go](alerts-and-notifications.md#who-gets-them). With **Repeat every** set, it is repeated as often as the other alerts. You get one more message when the value is back.
- `binary_sensor.off_duty_<device>_missing` stays `off`, because the device is there, and it does not count as downtime in the [uptime](#uptime). For automations there are the [attributes](entities.md#attributes-of-binary_sensoroff_duty_device_missing) `value_wrong`, `value` and `value_since`, and the [event](actions-and-events.md#events) `off_duty_value`.

How it decides:

- **On the limit is fine.** With *over −15*, −15 °C is fine and −14.9 °C is not.
- **The minutes count without a break.** One reading within the limit starts them again, and ends an alert that is open.
- **No number, no change.** While the value is `unavailable` or `unknown`, no alert starts and none ends, and the minutes go on. When the value comes back and is still past the limit, the alert comes at once if the time is up. So a sensor that drops out does not clear an alert.
- **A restart** of Home Assistant changes nothing either: the minutes go on, and an open alert stays open and is not sent again.
- **A device that goes missing** while its value is wrong gets that alert as well. The one about the value stays until the value is within the limit again.
- **While you are [working on the device](#working-on-it)** there is no alert. Afterwards the value gets its minutes again. [Holiday mode](holiday-mode.md) and a [pause](pause.md) do not silence it.
- **A value that is deleted, disabled or unavailable for 24 hours** cannot be watched. The device is then listed with [what is wrong with its rule](troubleshooting.md#a-rule-that-cannot-work).

If the value comes from another device that Off Duty takes off duty, the integration of that device stays loaded: unloaded, it could not say that the value is wrong.

!!! note "The limits are numbers without a unit"

    When you change the unit of the sensor in Home Assistant, from °C to °F for example, the limits stay the same numbers. Change them too.

## A value that is stuck

A thermometer can hang: it still answers, and 21.3 °C is a good temperature, but it has said 21.3 °C day and night since Tuesday. Turn on **Alert when a value is stuck** in the editor of a must-stay-on device, and choose:

| Field | What to fill in |
| --- | --- |
| **… h** | How long it has to say exactly the same first: 48 hours, or 1 to 720 (30 days) |
| The entity | Any entity, not only one with a number. Those of the device itself are at the top of the list. When you watch a [value that is wrong](#a-value-that-is-wrong) too, that one is filled in. The entities Off Duty makes itself cannot be chosen |

!!! warning "Many things may rightly say the same for days"

    A door that nobody opens, a leak sensor that stays dry, a tank that is full, a thermostat that is set once: they are fine, and would still raise this alert. Choose something that always moves a little while the device works.

| Suits this | Does not suit this |
| --- | --- |
| A temperature or humidity with a decimal | A door, window, leak or smoke sensor |
| The power, voltage or signal strength of a device that is on | A tank level, a battery level |
| A meter that counts, an uptime sensor or a *Last seen* sensor | A mode, a setpoint, a firmware version |
| A motion sensor in a room that is used every day | Anything that only changes when you do something, while you are away |

Look at the history of the entity in Home Assistant first, and choose more hours than its longest quiet stretch there. A cellar can stay at 12 °C for a week when its sensor has no decimals.

The alert is as urgent as the one about a wrong value: a red row under **Needs attention** (*Must stay on · Loft temperature (21.3 °C): the same since 22 Dec, 14:05*), a Repairs issue, a notification that is repeated with **Repeat every**, and one more message when the value changes again. `binary_sensor.off_duty_<device>_missing` stays `off`. For automations there are its [attributes](entities.md#attributes-of-binary_sensoroff_duty_device_missing) `stuck` and `stuck_since`, and the [event](actions-and-events.md#events) `off_duty_stuck`.

How it counts:

- **The same is exactly the same.** From 21.3 to 21.4 is a change, and so is a change that goes back at once. Only a number that is written in another way, such as 21 and 21.0, is still the same. A change of only an attribute does not count.
- **From when.** When you turn the alert on, the count starts at the last change Home Assistant knows of. That can be days ago, so the alert can come at once. After a restart of Home Assistant that is the moment of the restart, at the earliest.
- **From then on Off Duty remembers it**, also through a restart. An entity that was `unavailable` or `unknown` and then says the same again has said the same all along. While it is unavailable, no alert starts and none ends.
- **Time that nobody saw is not counted.** When Home Assistant or Off Duty was off for more than 2 hours, that time is left out.
- **While you are [working on the device](#working-on-it)** there is no alert, and afterwards all the hours start again. [Holiday mode](holiday-mode.md) and a [pause](pause.md) do not silence it.
- **More hours in the rule do not end an alert** that is open. Another value does, or turning the alert off.
- **An entity that is deleted, disabled or unavailable for 24 hours** cannot be watched. The device is then listed with [what is wrong with its rule](troubleshooting.md#a-rule-that-cannot-work). An integration it comes from stays loaded, as for a wrong value.

What an entity says can be long or private. The notification and the panel show the first 50 characters. The log, the attributes, the event, the Repairs issue, a spoken answer, the [diagnostics](troubleshooting.md) and people who may only [look at the panel](the-panel.md) do not get it, and Off Duty stores only a fingerprint of it to compare with.

[Gone quiet](#gone-quiet) is another thing: there the device sends nothing at all. A stuck one sends, but always the same.

## Uptime

For each must-stay-on device Off Duty keeps how much of the time it was there. On the Overview, under **Must stay on**, each row shows:

- the figure, such as **99.98%**, with the days it is over. That is *30 days*, or fewer while Off Duty has not counted that long.
- a bar for each of the last 30 days. Green is a day without an outage, red a day with one, grey a day there are no numbers for. Hold the pointer over a bar for the date and how long the device was down.

The same figure is the sensor [`sensor.off_duty_<device>_uptime`](entities.md#uptime-sensor), with the figure for the last 7 days and the number of outages as attributes. For a dashboard there is [a card](dashboard-card.md#must-stay-on) with the figure, the bars and the battery.

What counts as **down** is what raises the alert, but from the first second and not after the 5 minutes:

- every entity that [comes from the device](#which-entities-decide) is `unavailable`, or
- its switch is `off`, if the rule has one.

What does not count:

- **Time you are [working on it](#working-on-it).** That is planned. It is counted apart, as `maintenance_30`, and is left out of the percentage.
- **Time nobody watched.** While Home Assistant is off, restarting or starting, or Off Duty is turned off, nobody knows how the device was. That time is neither up nor down: the percentage is over the time that is known. A device that was down before a restart and is still down after it has one outage, not two.
- An `unknown` entity, as for the alert.
- A switch that is itself `unavailable`. That says nothing about what is behind it.

An **outage** is counted once the device has been down for a minute. A shorter one adds its seconds to the downtime, but a device that misses one poll does not show as 12 outages. An outage that goes on over midnight is one outage, on the day it began, and each day gets its own share of the time.

A day is a day of the clock at home. The 30 days are today and the 29 before it, and the 7 days are today and the 6 before it.

The sensor is `unknown` until one hour is known, because the first minute down would otherwise read as a disaster. It never shows 100% when there was any downtime: 99.999% is shown as 99.99%.

Off Duty counts this itself, from the day you install the version that has it or make the rule. It does not read the history: Home Assistant keeps 10 days of it unless you changed that, and after a restart the history looks as if every device had been away. So the first figures are over a few days only, and the row says how many. The numbers survive a restart. They are deleted with the rule, and **Undo** brings them back. When you change the rule so that the device may go off duty, they stay, and the count goes on once it must stay on again.

When you replace the device or pair it anew, its figures can [go to the new one](the-panel.md#replace-a-device).

### Month by month

How was the router over the year? On [the page of a must-stay-on device](the-panel.md#the-page-of-a-device), **Uptime by month** opens the figure for each month, the newest first:

- how long the device was down and how many outages there were;
- how long you worked on it;
- how much of the month was **not watched**, because Home Assistant or Off Duty was off, or because the device had a rule that lets it go off duty.

Above the months stand the figures for the last 12 months together, and for the 12 months before once there are that many. They count by the seconds: a month of which only one day was watched weighs as one day.

It is the same count as the 30 days, with the same percentage and the same outages, so the two always agree. The [Timeline](the-panel.md#timeline) of 30 days or a year is another count: there red is an open alert, which begins some minutes after the device went.

**Copy as text** shows the list as plain text, with a button to copy it. Use it for a message to your internet provider, for example. It has the name of the device in it.

Off Duty keeps 24 months. It says since when it counted, and does not make anything up for the time before. If you used a version without the months, the first ones hold the days Off Duty still had, 30 at most.

!!! note "Only for must-stay-on devices"

    A device with an off-duty rule has no uptime. It is off on purpose for hours each day, and that time is not downtime. A percentage that mixed the two would say nothing.

## Outages, with your notes

The freezer was gone last month too. What was it then? Write it down when you know, and Off Duty shows it when the same device is missing again.

**Note** opens the outages of a device. The button is:

- on its row under **Needs attention**, while the alert is open;
- in the **Log**, beside the newest line about an outage;
- on [the page of the device](the-panel.md#the-page-of-a-device) and in its editor, under **Outages**.

Each outage says from when to when the device was gone and for how long. **Note** beside one opens a field of 300 characters at most, for example *the fuse in the garage, kettle and heater together*. **Change** changes a note, and an empty field takes it away. On the page and in the editor a note is saved with **Save note**, apart from the rule.

While the device is missing, its row in the Overview has what you wrote *This time*, and what you wrote *Last time*, with the day.

What is in the list:

- **Every outage you got an alert for**, missing or switched off, from the moment the device went. One that was over before the alert is not in it. The [uptime](#uptime) counts those too, so its number can be higher.
- **One outage until the device is back.** When its plug goes on first and the device follows later, that is one outage. It also goes on while you are [working on it](#working-on-it).
- **The last 50 of each device.** When there are more, the oldest one without a note goes first, so a device that drops out every hour does not push out your notes. Once all 50 have a note, the oldest goes.
- Outages since the version of Off Duty that has this. When the device came back while Home Assistant was off, the outage ends when Home Assistant sees it again.

### What the outages have in common

From the fifth outage on, a few lines above the list say what stands out in them:

- **The hours.** *02:00 to 03:00, began then: 7 of 9*, with a bar for each hour of the day. Perhaps the router restarts then, or a backup runs.
- **The day.** One weekday, or the weekend.
- **What went with it.** Another must-stay-on device that went within 2 minutes in most of the outages. Perhaps both hang on one fuse, one socket or one network device. Two devices that Home Assistant already knows to go together are left out: the same plug in their rules, the same hub, the same integration, or both through the internet.

Under the number of outages stands how long they took: half of them were over within this time, and the longest took that.

**No pattern** means that nothing stands out. With 5 to 10 outages some hour or some day always looks special, so Off Duty first works out how likely that is when outages come at any moment. It names a pattern only when chance would give one in fewer than 1 of 500 devices, over everything it looks at together. So 3 of 5 at the same hour is no pattern, and 5 of 5 is. More than half of the outages must fit.

| What | How it is counted |
| --- | --- |
| Several outages in a row | Those that begin within 6 hours of the one before are one trouble when a pattern is looked for. A device that dropped out ten times on one evening has no evening pattern. The numbers you see count every outage |
| Hours Home Assistant was off | Nobody saw an outage then, so it takes more to call the other hours special |
| Which outages | Those in the list, of the last 12 months at most |
| Which clock | The one of Home Assistant |

A few things it cannot know:

- Devices that dropped out while Home Assistant was off all seem to have gone when it started, so they can seem to go together.
- It only compares devices that must stay on: the others have no list of outages.
- A pattern says *when*, not *why*. The causes it names are guesses.

It is only shown here, to administrators. There is no alert for it.

What happens to the notes:

| When you | The notes |
| --- | --- |
| Change the rule | Stay, also when the device gets a rule for being off on purpose. An outage that was going on then says *Nobody saw when it ended* |
| Delete the rule | Are deleted with it. **Undo** brings them back, for as long as [its bar](the-panel.md#undo-after-deleting-a-rule) is there |
| Export your rules | Are not in the file: they are about this house |
| Go back to an older version | Are lost: that one does not know them |

**Only administrators see the notes, and only in the panel.** They are not in an alert, on a phone, in Repairs, in an entity or an event, or in the CSV file of the log. Users who [can only look](the-panel.md#who-sees-the-panel) do not get them, and the diagnostics only have how many there are.

## Holiday mode

Must-stay-on devices cannot be chosen for [holiday mode](holiday-mode.md), and keep their alerts while you are away.
