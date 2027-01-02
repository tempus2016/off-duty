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
| **Something else is off whenever it is** | A router, a second integration of the same device, a remote or receiver, a schedule, or a device you already watch is off at the same times. [What counts](#something-else-is-off-at-the-same-times) |
| **Offline while the sun is down** | It goes offline around sunset and comes back around sunrise on at least 3 out of 4 nights, and at least 4 times. [Sun or clock](#sun-or-clock) |
| **Offline now and then** | It was offline for 10 minutes or more on at least 3 different days, no plug or time of day explains it, and a ping can tell whether it is there. [What counts](#a-device-that-is-offline-now-and-then) |
| **Away for a season every year** | Last year it gave no values for 10 days or more, and this year that began again within three weeks of the same day. [What counts](#away-for-a-season-every-year) |
| **Its integration cannot connect** | Home Assistant has kept retrying the integration for 10 minutes. [No history needed](#an-integration-that-cannot-connect) |
| **The Off Duty label** | You gave the device a label named *Off Duty* |
| **The same device twice** | A device with a rule is in Home Assistant through a second integration too, and that one has no rule. [What counts](#the-same-device-twice) |
| **A device that must stay on** | A smoke, carbon monoxide, gas or leak sensor, a thermometer named fridge or freezer, or a router, extender or access point, that was never offline in at least 7 days on record. [What counts](#a-device-that-must-stay-on) |

One more is for a device that has a rule already: [an alert for when what a plug feeds has stopped](#what-a-plug-feeds-has-stopped).

A plug is anything that can cut the power:

- a switch, or a toggle helper
- a light that can only be on or off: a relay behind a wall switch (Shelly and others) often shows up as one. Lamps that dim and groups of lights are left out
- the power of a network port (PoE), for a camera or an access point. In UniFi and Omada these switches are among the settings of the network switch, and are often disabled: enable the one for your device first

Power suggestions leave out sensors that measure more than 20 W while the device is off, such as a meter for the whole house.

Integrations that are [never unloaded](how-it-works.md#never-unloaded) are only suggested by label, and as [devices that must stay on](#a-device-that-must-stay-on).

Devices that follow another device's rule are not suggested.

## Show why

A suggestion that comes from the history has an arrow. It opens a small chart of what Off Duty saw. The editor shows the same chart.

- The lower bar is the device: each mark is a time it was offline.
- The upper bar is what it was compared with: the times the plug was off, the times the plug's power was under the suggested number of watts, the suggested hours, the time the sun was down, or the times the other thing was off. When the marks sit above each other, the suggestion fits.
- The thin lines are midnights. The chart covers the days that were looked at: at most 14, fewer when your recorder keeps less or the device is newer than that.

The chart of [a season](#away-for-a-season-every-year) covers more than a year. Its thin lines are the first days of the months.

*Mostly offline*, *offline now and then* and a season have one bar, because there is nothing to compare with. So has an integration that cannot connect, once it has done so more than once. A label, and a device that must stay on, have no chart.

Below the chart is how sure the suggestion is, with the numbers it comes from:

*Very sure · Every outage starts 12 to 20 s after the plug, and none without it*

| It says | When |
| --- | --- |
| **Very sure** | Not a single miss, in at least 5 times |
| **Sure** | At least 9 out of 10 fit, or not a single miss in 3 or 4 times |
| **Fairly sure** | Less than that. A suggestion is only made from 3 out of 4 |

What is counted depends on the suggestion, and the lower of the two shares decides:

- **A plug**: the share of the times the plug turned off that the device went offline within 2 minutes, and the share of the device's outages that began with the plug. Outages shorter than 2 minutes without the plug are not counted: a reload looks like that.
- **A plug's power**: the share of the outages of 10 minutes or more in which the power was under the suggested number.
- **Something else that is off**: the share of the times it was off that the device was offline too, and the share of the device's outages that fit.
- **A time of day, or the sun**: the share of the days (or nights) on which the device was offline at those hours, and the share of its outages of 2 hours or more that were at those hours.

It is a count, not a prediction: *6 of 6 times* over 6 days says less than the same over 14.

The chart shows at most the last 40 periods of each bar. With more than that, it begins later.

## A device that is offline now and then

A ceiling light with a wall switch, or a TV that you switch off at the TV itself: there is no plug to look at, and no fixed time. What is left is to ask the device whether it is there.

*Kitchen ceiling light · Went offline 6 times, for 10 minutes or more*

**Review** opens the editor with the rule [It does not answer on the network](rules.md#it-does-not-answer-on-the-network) and [the device's address](rules.md#the-address-is-filled-in) filled in. **Check the address** before you save.

!!! warning "A fault looks the same"

    A ping cannot tell a device that you switched off from one that crashed or lost its Wi-Fi. If the device often drops out by itself, press **Ignore**: a rule would hide the fault.

Before it suggests a device, Off Duty sends it one ping. The device is only suggested when the answer fits: it answers while it is on, or it does not answer while it is off. Many devices never answer a ping, and some TVs still answer in standby.

What is left out:

- A device whose address Home Assistant does not know, and one without an address, such as a Bluetooth sensor.
- A device that looks like [one that must stay on](#a-device-that-must-stay-on).
- A device that was not offline in the last 7 days.
- An installation where Home Assistant may not send pings.

*Mostly offline* gets the same rule filled in when the address is known. That suggestion is made without a ping.

## Something else is off at the same times

Without a plug, something else in the house may still know that the device is off:

*Living room TV · Offline whenever Living room receiver is standby*

| What is looked at | Suggested rule |
| --- | --- |
| A **router's device tracker** with the same MAC address, while it says `not_home` | [When another entity is in a certain state](rules.md#when-another-entity-is-in-a-certain-state) |
| A **media player** of another integration, such as a receiver, or the same TV through Cast: `off` or `standby` | The same |
| A **remote**, such as a Harmony Hub: `off` | The same |
| A **binary sensor** for connectivity, power, a plug or running, such as one of the *Ping* integration: `off` | The same |
| A **schedule** helper: `off` | The same |
| A **device you already watch**, while it is off duty: a monitor that goes with the PC | [When another device is off duty](rules.md#when-another-device-is-off-duty) |

Both have to go off **and come back** together. Off Duty counts only the times the other thing was off for 10 minutes or more (20 for a router), and allows 2 minutes between the two, 5 for a watched device and 10 for a router, which takes a while to notice.

In a house with hundreds of entities, some go off together by chance. So how much has to agree depends on what it is:

- **The same device** (a tracker with its MAC address, or an entity of a device with the same name, MAC address or network address): 3 out of 4 times, at least 3 times.
- **Anything else**: 9 out of 10 times, at least 5 times, on at least 3 different days.

What is left out:

- Entities that are worked out from others, such as templates and groups. One that reads the device itself would say *off* for ever once its integration is unloaded.
- The activity of a remote and the input of a receiver. Only on and off are compared.

Things that you switch off together at bedtime match as well. **Ask yourself whether the one can be on without the other** before you save.

## The same device twice

Many devices are in Home Assistant through more than one integration: an Echo in Alexa Devices and in Alexa Media Player, a TV in the integration of its maker and in Music Assistant. To Home Assistant these are two devices. A rule for the first does nothing for the second, whose integration goes on retrying.

*Kitchen speaker · Alexa Media Player has this device too. Its rule is only for the one from Alexa Devices*

**Cover it too** gives the second one a rule that [follows](rules.md#when-another-device-is-off-duty) the first: it goes off duty with it and comes back with it. When you change the rule of the first, both do as it says. Tap the row to see that rule before you save it, or to ignore the suggestion.

When you make a rule for a device that is there twice, the editor has the switch **Cover it in … too**, which does the same as you save. It is on for a device that is new to Off Duty.

Two devices are the same one when both integrations give the same network address (MAC) or the same serial number. A name is not enough. Not suggested are:

- the second one of a device that must stay on
- what a router says about a device, because it is right to show it as away
- a device of an integration that is [never unloaded](how-it-works.md#never-unloaded)
- one whose entity the rule of the first uses: unloaded, it could not tell that the device is on again.

## Sun or clock

A solar inverter switches itself off when the light goes. Fixed times would fit it for a week or two and then drift out, so Off Duty suggests [While the sun is down](rules.md#while-the-sun-is-down) for a device that follows the sun:

*Roof inverter · Usually offline while the sun is down*

- The outages begin and end within 90 minutes of sunset and sunrise, and differ by no more than 30 minutes from one night to the next.
- The rule gets the minutes before or after sunset and sunrise that fit, on the late side: unloading a device that is still in use is worse than doing it late.
- It has to be seen on a workday and in a weekend.

Around midsummer and midwinter the sun hardly moves in two weeks, and a clock can look the same. Times that are the same to a few minutes every day are taken for a clock, and you get **Between two times of day**. Check which of the two it is before you save.

## Away for a season every year

A pool pump that is in the shed all winter, a garden fountain, a string of lights: they need a rule [between two dates](rules.md#between-two-dates-every-year). When Off Duty sees that a device was away last year, and that it went again **within three weeks of the same day**, the Overview offers that rule:

*Pool pump · No values from about 28 Nov 2025 to 28 Mar, and none again since about 2 Dec · a rule with dates?*

**Review** opens the editor with the dates filled in. The rule is never made by itself, and nothing is saved until you press **Save**. **One year alone is never enough**, so the first suggestion can only come in the second year.

There are two places where Off Duty can see a year back:

| Your device | What Off Duty looks at | What it cannot see |
| --- | --- | --- |
| **Has no rule**, and is unavailable now | The long-term statistics of Home Assistant. They are kept for ever, and a sensor that is unavailable adds nothing to them. A day without a value from any sensor of the device is a day away | A device without a sensor that has such statistics (temperature, power, signal strength and the like), or whose integration goes on giving the last number while the device is off |
| **Has a rule, and somebody [sets it off duty by hand](rules.md#set-off-and-wake)** every year | How long it was off duty each day, which Off Duty [counts itself](the-panel.md#30-days-and-a-year) | The time before it began to count, and days on which Off Duty did not run |

**A device with a fault gives no values either.** Off Duty cannot tell that from a device in the shed, so check the dates before you save them. The editor says this too.

**Which dates are offered.** The later of the two beginnings, and the end of last year's season. When both ends are known, it is the earlier one. So the device is rather on duty a few days too long than off duty while you use it. The dates are days that were seen, never an estimate. Move them if you know better.

**What counts as a season:**

- 10 days or longer. A device that is off at night or at the weekend has none.
- A day or two in between on which somebody tried the device do not end it.
- Between the two seasons the device was there nearly all the time. One that is away every few weeks has no season.
- A day on which Home Assistant did not run, or on which nothing in the house gave a value, is *not known*. It is never counted as a day away. When too much is not known, nothing is suggested.

**When your device has a rule already**, the editor says at the top what the rule is now. A rule [by hand](rules.md#i-decide-by-hand-or-with-an-automation) is replaced by the dates. Any other rule stays, and the dates are added with *or*. For a device set by hand that has been back on duty for more than 10 days, the days on which the seasons ended have to agree. The last season has to be longer than 5 weeks then, because nobody can tell a shorter one from your holiday.

**When nothing is suggested.** Not for a rule that has dates already, that sees the season by itself (such as *Its plug is off*), or that has two conditions or an exception. Not for a device that must stay on, is [on trial](rules.md#try-a-rule-first) or is [lent out](rules.md#lent-out), and not for time off duty from a [holiday](holiday-mode.md), a [mode](modes.md) or a time you planned once. A plug, a time of day or something else that explains the outages goes first. Integrations that are [never unloaded](how-it-works.md#never-unloaded) are left out.

**Ignore**, in the editor, stops the suggestion for this device. When a house or a part of it is empty is private: only administrators see the suggestion. The dates are not in the log, a notification or an export, and the diagnostics only have how many there are.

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

When the daily look through the history finds the same device, you get one suggestion. A plug, a plug's power, something else that is off at the same times, a time of day or the sun from the history goes first, because it comes with a rule that fits. An integration that cannot connect goes before *Mostly offline*, *offline now and then* and the label.

## An integration that fills the log

Some integrations do not fail when their device is switched off. They stay loaded and write an error at every try, hundreds in a night. When that happens again and again, the Overview says so:

*Office printer · About 1,180 of the 1,204 warnings and errors its integration wrote in 7 days came while it was unavailable · is it ever off on purpose?*

**Review** opens the editor, with that line, since when it was counted, and **Ignore**. Off Duty cannot tell when the device is off, so you choose the rule. When the device has an address, *It does not answer on the network* is filled in.

A device that has a rule can be in this list too, with *change its rule?*. Then the errors came while it was off duty or unavailable, and its integration was still loaded. Maybe the rule only [marks it](rules.md#only-mark-it), or its hours do not cover all the time the device is off.

**When it is suggested.** In the last 7 days, all of this:

- at least 100 warnings and errors while the device was away: unavailable, or off duty by its rule;
- at least 9 out of 10 of all the lines of its integration came then;
- on at least 3 different days, in at least 3 outages it came back from, and not more than 4 outages a day.

Errors at all hours, a device that comes and goes all day and one that never comes back are more likely a real fault, so they are not in this list. Nor is an integration that asks you to sign in again. **A device that should be on and is not can look the same as one that is switched off.** If you did not switch it off, look at the log of Home Assistant before you make a rule.

**Never suggested:** an integration that Off Duty never unloads, such as MQTT or ZHA, one with a device that [must stay on](must-stay-on.md) or looks as if it must, one with a device you ignored, a rule [on trial](rules.md#try-a-rule-first) or one that [cannot work](troubleshooting.md#a-rule-that-cannot-work). An integration that [cannot connect](#an-integration-that-cannot-connect) at all has a suggestion of its own, and a device is never suggested twice.

**The count is about, not exact.** Off Duty holds the lines against its devices once a minute. The log does not say which device a line is about:

- With several devices under one integration entry, all of them have to be away.
- With several entries of one integration, such as two TVs, lines only count when exactly one of them was away. Two that are always off together are therefore not found.
- Lines of a library count when only one of your integrations uses it.

**What is kept** is a number for each day and each integration entry, for 7 days: how many lines, how many of them while the device was away, and how many outages. Off Duty never keeps, shows or exports the text of a line. It counts from the day of the update to the version that has this, so the first suggestion comes after 3 days. When you change the rule of a device, the counting starts again. Only administrators see it, it sends no notification, and it is not counted in the [weekly summary](alerts-and-notifications.md).

## A device that must stay on

The other suggestions are for devices that are off on purpose. This one is for the opposite: a device you would want to know about when it goes missing, and that has no rule yet.

*Smoke alarm hall · Never offline in the 10 days on record · smoke sensor*

**Watch it** gives the device the rule [Must stay on](must-stay-on.md) straight away. With two or more in the list, **Watch both** or **Watch all 4** at the foot does the same for the ones you can see, in one go. Tap the row itself to open the editor first: there you can choose a switch to turn on again, a battery warning, or **Ignore**.

The rule that is saved is the plain one: an alert when the device goes missing. Off Duty does not choose a switch, and turns on no battery or quiet warning for you.

A device is suggested when Home Assistant itself says what it is:

| The row says | What Off Duty looks at |
| --- | --- |
| *smoke sensor* | A binary sensor with the device class `smoke` |
| *carbon monoxide sensor* | Device class `carbon_monoxide` |
| *gas sensor* | Device class `gas` |
| *leak sensor* | Device class `moisture` |
| *its name says freezer*, *its name says fridge* | The device has a temperature sensor, and the name of the device or of that sensor has the word freezer or fridge in it, in one of the languages Off Duty is translated to |
| *other devices connect through it* | A router, an extender or an access point: the device has a network card, and a sensor that counts its clients. The integrations of UniFi, devolo, Huawei LTE and TP-Link have such a sensor, for example |

Home Assistant has no device class for a freezer, so there the name is all there is to go on. The row says so.

And only when it was **never offline**: at least one of its entities was never unavailable for 10 minutes or more, in at least 7 days that this entity is on record. Off Duty looks at up to 3 entities that [come from the device](must-stay-on.md#which-entities-decide), and a must-stay-on device counts as missing only when all of those are gone. For a router or an extender its own tracker does not count here, because that never becomes unavailable. The row says how many days that is. It is never more than your recorder keeps, which is 10 days unless you changed it, and never more than 14. A device that is offline now and then gets one of the other suggestions, or none.

What is left out:

- Sensors with the device classes `safety`, `problem` and `tamper`. Integrations use those for many things, and most door sensors have a tamper switch.
- Diagnostic sensors: a dishwasher that can report a leak is not a leak sensor.
- Sirens, alarm panels, locks and valves. You can give those the rule yourself.
- A recorder that keeps less than 7 days.

Zigbee, Z-Wave and Matter devices are suggested here like any other. Their integrations are never unloaded, but watching a device unloads nothing.

At most 5 suggestions are shown until you press **Show all**. Devices that must stay on come after the ones that are off on purpose, with smoke sensors first, then the ones known only by their name, and routers and extenders last.

## What a plug feeds has stopped

You watch the plug of a freezer. It answers and it is on, so all looks well while the freezer itself is broken. When the plug measures power, that can tell. But a freezer does not draw power all the time: it rests for a quarter of an hour, and now and then for two or three hours. An alert after a fixed time would be a false one.

*Freezer plug · Never drew less than 5 W for longer than 3 h 5 min in the last 10 days · an alert when it stops?*

So Off Duty looks how long the longest rest of this very device was, and suggests [an alert](must-stay-on.md#a-value-that-is-wrong) after twice that time, rounded up to half an hour: *under 5 W for 390 min* here. **Review** opens the rule with that filled in. Change the minutes if you like, and save.

It is suggested for a device that must stay on, when:

- it has a power sensor of its own that keeps [statistics](https://www.home-assistant.io/integrations/recorder/), and exactly one that says something. For a double socket where both sides are used, choose the sensor yourself
- at least 7 days are known. Time without a value, such as while Home Assistant was off, is not counted as a rest
- its longest rest was 12 hours or less. A washing machine or a pump rests for days, so nobody can tell from its power that it broke
- it does not rest right now for longer than it ever did: it may have stopped just then
- its power is clearly under or over 5 W. A small load that draws about that much is left out
- its rule does not look at a value already.

A freezer can rest longer in a cold shed in winter than it did in autumn. Twice the longest rest leaves room for that, and after a false alert you can give it more minutes. The price of that room is that the alert comes some hours after the freezer stopped. A thermometer inside tells sooner: use one if you can.

**Ignore**, in the editor, stops suggesting it for this device.

## A device that is new

A new TV or a new smoke alarm has no history yet, so nothing above can say anything about it. The Overview asks instead, once, at the end of the suggestions:

*Kitchen TV · New in Home Assistant · is it ever off on purpose?*

*Hall smoke alarm · New in Home Assistant · smoke sensor · must it always be on?*

The second question is only for the kinds in the [table above](#a-device-that-must-stay-on).

- **Yes** opens the editor. For the first question it starts with *It does not answer on the network* when Home Assistant knows the address of the device, and with *Its plug is off* when it does not. For the second with *Must stay on*. Nothing changes until you save.
- **No** is remembered. It is the same as **Ignore**: Off Duty does not suggest the device again, also not from its history. *Suggest again* in the settings brings the question back while the device is new.

The question goes away after your answer, once the device has a rule, or 30 days after the device was added. It does not come back when you delete that rule. When Off Duty has a suggestion from the history for the device, you only see that one.

**Many at once.** An integration that adds 5 or more devices gets one line, such as *12 new devices of UniFi*. So do 20 or more devices of other integrations together. **Review** opens a list of them:

- Tick the ones that are off for the same reason and press **Choose a rule**: the editor opens with a rule for all of them.
- Tick the ones that should always be on and press **Must stay on**.
- When all of them are of one kind that should always be on, such as the units of a mesh network, the line asks *must they always be on?* They are then ticked already, and **Must stay on** is the first choice.
- **None of them** takes the line away. What the history shows about one of these devices later can still be suggested, except for a smoke, gas or leak sensor, a fridge, a freezer, a router or an extender: the history would ask the same thing again.

You are not asked about:

- devices that were there before Off Duty, or before the update that brought this;
- a device that you removed and added again within 30 days: Home Assistant still knows it;
- service devices, disabled devices, and devices of helpers and online services;
- a device behind another one of the same integration, such as the filament unit of a printer, unless it is one that should always be on;
- a device Home Assistant only tracks, such as a phone your router sees;
- devices of integrations that are [never unloaded](how-it-works.md#never-unloaded), such as Zigbee and MQTT, unless it is one that should always be on.

New devices take only the places the other suggestions leave, and at most 3, until you press **Show all**. They send no notification and are not counted in the [weekly summary](alerts-and-notifications.md). Only administrators see them.

## A longer boot delay

A device that has a rule can be suggested too. Off Duty [times how long each device takes to answer](how-it-works.md#how-long-a-device-needs) after its rule ends. When the first try to start its integration failed 3 times in a row, because the device needed longer than its boot delay, it shows up here:

*Office printer · Needs longer to start: about 95 s, its boot delay is 60 s*

**Review** opens the editor at **More options**, where **Use 120 s** fills in the boot delay. Nothing changes until you save. **Ignore**, next to it, takes the suggestion out of the Overview until the device needs even longer. It stays in the editor.

A rule with [Make it longer by itself](how-it-works.md#a-boot-delay-that-gets-longer-by-itself) turned on is never listed here: its boot delay changes without you.

This needs no history: Off Duty measures it itself. Devices that have their rule from a [label or a room](rules.md#a-rule-for-a-label-or-a-room) are not listed here, because that rule has one boot delay for all its devices. Their editor shows the measurement when you give them a rule of their own.

## A rule that is not used

Rules pile up: the projector moved to another plug, the heater is gone. Off Duty keeps, for each device, when its rule last had it off duty. A rule that was not used for 60 days is pointed out, at the end of the list:

*Projector · Its rule was last used 74 days ago (Projector plug is never off)*

For a rule that was never used it says *Its rule has not been used in the 74 days it has had it*. The reason in brackets is only there when Off Duty is sure of it: the rule is *Its plug is off* and nothing else, the plug is on, and the rule never saw it off in that time.

**Review** opens the editor, with that line at the top and two ways out:

- **Stop watching**, at the bottom as always, removes the rule.
- **Keep it** takes the suggestion away. It comes back after another 60 days without use.

Off Duty never removes a rule by itself. What counts and what does not:

- A [rule that cannot work](troubleshooting.md#a-rule-that-cannot-work), because its plug was deleted for example, is pointed out as that, and not here as well.

- Only the rule counts. Off duty because you set it by hand, because you [planned it once](rules.md#off-duty-once), or for a [holiday](holiday-mode.md), is not a use.
- The time Off Duty was [paused](pause.md) does not count: the rule could not be used then.
- A rule with [dates](rules.md#between-two-dates-every-year) in it is for a season, so it gets a full year instead of 60 days.
- Changing the conditions of a rule starts the count again. So does making a rule on trial real.
- Never pointed out: a device that must stay on, a rule you work by hand or with an automation ([*I decide*](rules.md#i-decide-by-hand-or-with-an-automation)), a rule [on trial](rules.md#try-a-rule-first), and a device that has its rule from a [label or a room](rules.md#a-rule-for-a-label-or-a-room).
- A device that is off duty right now, or whose rule holds right now, is not listed.

This needs no history either. Off Duty keeps these times since version 1.0.0. For rules you already had, it reads the last use from its own log where that still has it, and otherwise counts from the day of the update: nothing is pointed out before 60 days after it. Such a rule reads *Its rule has not been used in the last 74 days*.

## A rule you correct by hand

The TV is off duty every evening from 19:00, and every Friday somebody wakes it at 20:00. Then the rule is wrong on Fridays. When a device was woken by hand on **at least 3 of the last 4 same weekdays, within an hour of each other**, and its rule had it off duty then, the Overview says so:

*Living room TV · Fri: woken by hand around 20:00, 4 of the last 4 times · change its rule?*

**Review** opens the editor with a changed rule filled in. At the top it says what that is based on, since when it was counted, and what the rule is now. Nothing is saved until you press **Save**, and you can change the times first. **Ignore**, there as well, stops the suggestion for this rule.

**What is offered** is the smallest change that would have had the device on duty each of those times:

| Your rule | Woken | What the editor has filled in |
|---|---|---|
| Between 19:00 and 07:00 | Friday around 19:30, within an hour of the start | The same hours without Friday |
| Between 19:00 and 07:00 | Every day around 06:00 | Ending earlier |
| Between 17:00 and 07:00 | Friday around 20:00 | The same rule [except when](rules.md#exceptions) it is Friday, from a little before 20:00 to 07:00 |

An exception starts early enough for the boot delay. When every one of those wakes was [for a while](rules.md#wake-for-a-while), it ends when they ended.

**What counts as a wake by hand** is a person who woke the device while its own rule had it off duty: in the panel, with the [Wake button](entities.md#wake-button-and-switch), on the [dashboard card](dashboard-card.md), with the action as a user, by [voice](voice.md), or by [asking an administrator](the-panel.md#ask-for-a-wake) who said yes. Several times on one day count once.

These do not count: an automation (also one behind a button on the wall), an [event in a calendar](rules.md#wake-it-for-an-event), a restart, the end of a wake for a while, and a wake from a holiday, from a [mode](modes.md), from something set by hand or from a time you planned once. Those say nothing about the rule. A tool that is signed in to Home Assistant with the account of a user cannot be told apart from that user.

**When nothing is suggested.** Only a rule whose hours are known ahead can be changed this way: the clock, dates, the sun, and public holidays. For *Its plug is off* or *Nobody is home* nobody can say what the rule should be instead. It also does not suggest a rule for a device that must stay on, a rule [on trial](rules.md#try-a-rule-first) or one that [cannot work](troubleshooting.md#a-rule-that-cannot-work), and not when there would be nothing left of the rule or it has three exceptions already.

**A rule of a label or a room** stays as it is, because its other devices need it. **Review** then makes a rule of its own for this device.

**Counting starts** on the day of the update to the version that has this, because the log is too short to look back 4 weeks. So the first suggestion comes after 3 weeks. It starts again when you change the conditions, the exceptions or the wait of the rule. Off Duty keeps at most 60 wakes per device and drops them after 29 days.

When somebody wakes a device says something about that person. So only administrators see the suggestion, and only as one time of day. Off Duty does not keep who it was. The times are not in an export or a notification, and the diagnostics only have how many there were. The suggestion is not counted in the weekly summary.

## A device that never comes back

Most devices that are off come back. The old tablet in a drawer does not, and its rule stays for ever. When a device has been **off duty for 180 days without a break**, the Overview asks: *Off duty for 190 days without a break · do you still have it?* **Decide** gives three answers:

- **Yes, ask again in 6 months.** The question comes back after 180 more days.
- **Yes, do not ask again.** *Suggest again* in the settings brings it back.
- **No, stop watching it** deletes the rule, with [Undo](the-panel.md#undo-after-deleting-a-rule) for 10 seconds. The device stays in Home Assistant: delete it there if it is gone.

The days are the ones Off Duty saw itself, counted from when it put the device off duty. It does not guess how long the device was off before that. A [pause](pause.md) or a restart is no break. A wake is one, also a short one.

Off Duty does not ask about:

- a device with a rule that has [dates](rules.md#between-two-dates-every-year) in it: that is a season, and it comes back by itself;
- a device that is [lent out](rules.md#lent-out), off duty for a time you [planned once](rules.md#off-duty-once), or off duty for a [holiday](holiday-mode.md);
- a device with the rule of a label or a room, because it has no rule of its own to delete;
- a device whose [rule cannot work](troubleshooting.md#a-rule-that-cannot-work): that is pointed out already.

You are not asked about one device twice in a week. The question keeps a week away from the reminders to [charge its battery](rules.md#remind-me-to-charge-its-battery) and to [run it](rules.md#remind-me-to-run-it), and pressing *Done* there counts as an answer. With a reminder every 14 days or more often there is no room for it. A [rule that is not used](#a-rule-that-is-not-used) is pointed out a week after this question at the earliest.

## A whole integration that is gone

When most devices of one integration become unavailable at the same moment, something is wrong with the integration or with the device it connects through. The Overview then has one line for all of them, at the top of the list:

*TP-Link Router: 150 devices are unavailable · Since 24 Dec, 14:20, all at once · is the integration still working?*

**Review** has a link to the integration in Home Assistant. If the device is off on purpose, **Choose a rule** there opens the editor for it. **Ignore until it is back** takes the line away until a daily look finds that the integration works again.

You see this line when at least 5 devices of the integration went away within 5 minutes of each other, and they are at least 3 out of 4 of its devices. It comes with the daily look, once they have been [mostly offline](#what-it-looks-for), or after 10 minutes when the integration [cannot connect](#an-integration-that-cannot-connect). The [weekly summary](alerts-and-notifications.md) does not count it.

**Devices that only have a tracker**, such as each phone your router ever saw, are never suggested one by one from the history: a rule would do nothing for them. They count in the line only while the router itself is gone too.

## One rule instead of many

You gave the lamp in the studio a rule, then the speakers, then four more devices, and all of them say the same. When at least **4 devices in one room, or with one label, have exactly the same rule**, the Overview says so at the end of the list:

*6 devices in Studio have the same rule · Off duty when Studio plug is off · one rule for the room does the same*

**Review** shows the rule, the devices it is about and what stays as it is. **Make it one rule** gives the room or the label that rule and takes away the ones of those devices, in one step. From then on there is one rule to change. For 10 seconds you can [undo it](the-panel.md#undo-after-deleting-a-rule).

It is only suggested when no device gets another rule by it. So you do not see it when:

- a device in that room, or with that label, has no rule at all, because it would get this one;
- the room or label already has a different rule, or the devices have a label whose rule [goes first](rules.md#which-rule-a-device-gets);
- the rule is one that [a room or label cannot have](rules.md#what-such-a-rule-can-be), such as *I decide*, or one with a script or a switch to wake it;
- the rule is [on trial](rules.md#try-a-rule-first).

"The same" means every setting: the conditions, the boot delay, the note and all the others. A device there with another rule, or with one setting that differs, keeps its own rule, and *Review* names it and says what is different. Devices that [must stay on](must-stay-on.md) are never changed.

**What changes for the devices.** Nothing goes on or off duty because of it. What is off duty stays off duty, a wait goes on, and so does what you set by hand or lent out. Four things are different afterwards:

- A device that gets the label or is moved to the room later gets the rule too.
- The [earlier rules](the-panel.md#earlier-rules) of those devices are deleted. The rule of the room or label starts its own list.
- A device that leaves the room or loses the label later loses the rule too. Without another rule it is not watched any more.
- Off Duty no longer points out a [longer boot delay](#a-longer-boot-delay) or a [rule that is not used](#a-rule-that-is-not-used) for them: it does that for rules of single devices only.

**Ignore**, in the same question, stops it for that room or label for good, also after you rename it. *Suggest again* in the settings brings it back.

This needs no history: it follows your rules, rooms and labels as they are right now.

## Many devices at once

Create a label named **Off Duty** and give it to devices from the device list. They all show up as suggestions, so you can give each one a rule.

## Settings

Under **Settings → Suggestions**:

- **Suggest devices** turns suggestions on or off. Off, the Overview does not suggest a longer boot delay either; the editor still shows it. It does not point out unused rules, rules you correct by hand, seasons or devices that could have one rule together, and does not ask about devices that never come back or that are new. Off Duty also stops recording which integrations cannot connect or fill the log.
- **Look now** looks through the history straight away.
- **Suggest again** brings back the devices you ignored, new ones you said no to, the boot delays you ignored, the unused rules you kept, the better rules you ignored, the seasons you ignored, the integrations that fill the log or are gone as a whole, the devices you still have, and the rooms and labels you do not want one rule for.

## How far back

The daily look goes back 14 days, or as far as your recorder keeps history. That is 10 days unless you changed it. After an update of Off Duty it looks again within a few minutes, so that you do not see what the version before found for another day. It needs the recorder, and entities you excluded from it cannot be matched.

An [integration that cannot connect](#an-integration-that-cannot-connect), an [integration that fills the log](#an-integration-that-fills-the-log), a [longer boot delay](#a-longer-boot-delay), a [rule that is not used](#a-rule-that-is-not-used) and a [rule you correct by hand](#a-rule-you-correct-by-hand) need no recorder: Off Duty notes those itself, from the day you install it or turn suggestions on. It keeps 14 days of the first, 7 days of the second and the last 8 starts of the third.

A [season](#away-for-a-season-every-year) is the exception: for that Off Duty reads the long-term statistics from up to 13 months before the device went away, and only for devices that have been away for 10 days or more. For a device with a rule it reads its own count.

Nothing is sent to the internet. The only thing that leaves Home Assistant is a ping to a device on your own network, before the [network rule](#a-device-that-is-offline-now-and-then) is suggested for it.
