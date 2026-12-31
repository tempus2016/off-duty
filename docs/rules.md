# Rules

Each watched device has one rule. To change it, tap the device in the panel and choose **Change rule**.

| Rule | Example |
| --- | --- |
| [Its plug is off](#its-plug-is-off) | A printer behind a smart plug |
| [Its plug draws less than](#its-plug-draws-less-than) | A TV in standby on a metering plug |
| [Between two times of day](#between-two-times-of-day) | A desk that is switched off at night, every week or [every other week](#every-other-week), also with [public holidays](#public-holidays) |
| [Between two dates, every year](#between-two-dates-every-year) | A garden fountain in winter |
| [While the sun is down](#while-the-sun-is-down) | A solar inverter |
| [When another entity is in a certain state](#when-another-entity-is-in-a-certain-state) | Everything in the guest room without a guest |
| [When a number is above or below](#when-a-number-is-above-or-below) | A garden fountain while it freezes outside |
| [When electricity costs more than a limit](#when-electricity-costs-more-than-a-limit) | A dehumidifier that only runs in the cheap hours |
| [When an entity was not used for a while](#when-an-entity-was-not-used-for-a-while) | The TV in a study where nobody has moved for 3 hours |
| [While a room is empty](#while-a-room-is-empty) | A TV that is switched off when nobody has been in the living room for 30 minutes |
| [When another device is off duty](#when-another-device-is-off-duty) | A monitor that is off whenever the PC is |
| [While its access point is down](#while-its-access-point-is-down) | The plugs and the camera in a shed, when the access point there has no power |
| [While somebody is away](#while-somebody-is-away) | A games console, or an office printer while nobody is home |
| [During events of a calendar](#during-events-of-a-calendar) | A work laptop during the night shifts of a rota |
| [It does not answer on the network](#it-does-not-answer-on-the-network) | A printer with a fixed address, together with its plug |
| [While a template is true](#while-a-template-is-true) | A garden fountain while the house is in away mode and it freezes outside |
| [I decide, by hand or with an automation](#i-decide-by-hand-or-with-an-automation) | Speakers you pack away |
| [Must stay on](must-stay-on.md) | A freezer. This one is never off duty |

## Which rule fits?

A rule needs something that keeps working while the device is off. Open **How can Home Assistant tell it is off?** at the top of the editor. It lists only the ways that fit the device and your home, and **Use** chooses the rule for you:

| How you switch it off | Rule |
| --- | --- |
| With a smart plug | [Its plug is off](#its-plug-is-off). The surest way |
| On the device, and its plug measures power | [Its plug draws less than](#its-plug-draws-less-than). Also for a TV that still answers on the network in standby |
| At the wall, or on the device itself | [It does not answer on the network](#it-does-not-answer-on-the-network). Not for Zigbee and other devices behind a hub: they have no address |
| Your router sees it, through a device tracker with the same MAC address | [When another entity is in a certain state](#when-another-entity-is-in-a-certain-state), with that tracker and `not_home` |
| Another integration knows whether it is on | [When another entity is in a certain state](#when-another-entity-is-in-a-certain-state) |

Nothing is saved until you press **Save**. The list is not there in the [rule of a label or a room](#a-rule-for-a-label-or-a-room), where each device can need another way.

### Start from an example

The editor of a **new** rule has **Start from an example**, above the choice of rules. Open it and choose **Use**: the rule is filled in for you.

| Example | What it fills in |
| --- | --- |
| TV behind a plug | [Its plug is off](#its-plug-is-off). You choose the plug |
| TV or console in standby | [Its plug draws less than](#its-plug-draws-less-than) 3 W for 2 minutes. You choose the power sensor |
| 3D printer with all its devices | Its plug is off, with [Include all devices of this integration](#include-all-devices-of-an-integration) turned on. You choose the plug |
| Office printer in the week | [On duty between](#on-duty-hours) 08:00 and 17:00, Monday to Friday |
| Christmas lights | [Between two dates, every year](#between-two-dates-every-year): off duty from 7 January to 30 November |
| Garden fountain, off in winter | Off duty from 1 November to 31 March, or from 1 May to 30 September south of the equator |
| Solar inverter | [While the sun is down](#while-the-sun-is-down) |
| Games console while nobody is home | [While somebody is away](#while-somebody-is-away): everybody, for 5 minutes |

- An example is only a start. Change the times, dates and numbers to what fits you. **Nothing is saved until you press Save.**
- What is still to be chosen is in the line of the example. After **Use** the sentence at the top asks for it, and the rule cannot be saved without it.
- Only examples you can use are listed. The ones with a plug need a switch or a power sensor in your home, the 3D printer needs a device whose integration has more devices, the games console needs a person with a device tracker, and the fountain is left out between the tropics.
- **Use** replaces the condition that is in the editor. A plug you chose already stays when the example needs one too. With a second condition the examples are gone, so nothing you built is thrown away.
- A new [rule for a label or a room](#a-rule-for-a-label-or-a-room) has the examples without a plug. *Christmas lights* on a label is one rule for all of them.
- The [rule gallery](rule-gallery.md) has more of them, some with a file to import.

### Describe it in a sentence

When Home Assistant has an AI that can generate data, the editor also has **Describe it in a sentence**. Write when the device is off duty, for example *off when its plug is off, or at night, but never on Friday evening*, and press **Fill in**. The answer of the AI fills in the editor.

- **Nothing is saved until you press Save.** Read the sentence at the top of the editor first: it says what the rule does, in the words of Off Duty and not of the AI. An AI can misunderstand you.
- **Undo** puts back what was in the editor before.
- The AI fills in the rule, with its exceptions and the wait. Everything else in the editor, such as *More options*, stays as it is.
- When the AI cannot make a rule of it, or its answer is not a rule Off Duty can use, the editor says so and nothing changes.

You need an integration with an *AI task* entity, for example one of the AI services or a model that runs at home. Off Duty asks the one you chose for generating data in the settings of Home Assistant, or else the first there is. Without such an entity there is no trace of this in the editor. A conversation agent is not used for it, because it may have tools that switch things in your home.

#### What is sent

Nothing is sent before you press the button. The editor names the AI beside it, and **Show what is sent** lists it for the sentence as it is now, without sending anything. What goes to that AI is:

- your sentence,
- the name of the device,
- the names and entity ids of **at most 60 entities** that may fit: those whose name is in your sentence or is like the name of the device, those of the device or in its room, and your plugs and power sensors.

Never sent are states, attributes and history, addresses, notes and where a device is kept, whom it is lent to, people and trackers, calendars, and the rules you have. Names can say something too: when an entity is named after somebody, that name can be in the list. If the AI runs in the cloud, its maker gets what is on the list, under the terms you have with them.

Off Duty keeps neither the sentence nor the answer, and writes neither in a log. The integration of the AI can do so: many of them write what they send in the log of Home Assistant when you turn on debug logging for them.

#### What it can make

The AI can use a plug, a power sensor, times, dates, the sun, the state of an entity, a number, an entity that is not used, and *nobody is home*, joined with *and* and *or*. It cannot choose one person, a calendar, a room, a template or an address: choose those yourself. It can never fill in something that acts, such as a script, a switch to turn on or an automation.

Only administrators have it. It is not in the [rule of a label or a room](#a-rule-for-a-label-or-a-room), and one question is answered at a time. An answer can take up to 90 seconds; closing the editor drops it.

## Its plug is off

Off duty while the plug or switch you choose is `off`. This is the best rule for any device with a smart plug.

## Its plug draws less than

For a plug that stays on while the device is in standby. Choose the plug's **power sensor**, a number of watts and a number of minutes. The defaults are 3 W for 2 minutes. A sensor in kW is converted.

The device goes off duty once the power has stayed under that number for the whole time. One reading at or above it brings the device back on duty.

To find a good number, look at the sensor's history while the device is in standby, and choose a little more.

## Between two times of day

Off duty from the first time up to the second, in Home Assistant's time zone, on the days you choose. Or the other way round, with [on duty hours](#on-duty-hours).

- A period can run past midnight: 23:00 to 07:00.
- The days are the ones on which the period **starts**. 23:00 to 07:00 on Friday ends on Saturday morning.
- The device is off duty at these times **whether it is on or not**. Switched on early, it stays unavailable until the period ends or you choose *Wake*.

### On duty hours

Often it is easier to say when the device is in use. Choose **On duty between** above the two times, and Off Duty works out the rest: with 08:00 to 17:00 from Monday to Friday the device is off duty for the other 123 of the 168 hours in a week. The editor shows that number as you change the times.

- The device is on duty on the days you choose, from the first time up to the second. It is off duty at **every other moment**: before and after those hours, and for the whole of the days you did not choose.
- Hours that run past midnight belong to the day they **start** on. 22:00 to 06:00 on Friday is on duty from Friday 22:00 to Saturday 06:00, also when Saturday is not chosen.
- Two equal times are 24 hours: on duty for the whole of each chosen day.
- With every day chosen and two equal times the device is never off duty.
- Outside its hours the device is off duty **whether it is on or not**, just as with off duty times. Switched on at the weekend, it stays unavailable until you choose *Wake*.
- The times are in Home Assistant's time zone, and follow the clock when it changes: 08:00 is 08:00 in summer and in winter.
- As a second condition it reads as *outside* the hours: "when Office plug is off **and** outside 08:00 to 17:00".

While the device is off duty for this reason, the log and the sensor say *Outside 08:00 to 17:00*.

[Learned times](suggestions.md) are always suggested as off duty times. You can change them to on duty hours in the editor.

### Every other week

For a shift that changes, or a home office in some weeks only. **Repeat**, below the days, says in which weeks the times count:

| Repeat | The times count |
| --- | --- |
| **Every week** | Always. This is what you start with |
| **Odd weeks** | In week 1, 3, 5 and so on of the year |
| **Even weeks** | In week 2, 4, 6 and so on |
| **Days on and off** | For so many days, then not for so many days, and so on. You choose both numbers, 1 to 180, and the first day on |

The editor says where you are now, for example *It is week 53 now, an odd week* or *Today is day 6 of 14 with these times*. **What happens next** gives the date of the next time off duty, also when it is weeks away.

- The weeks are those of the calendar (ISO): they begin on Monday, and week 1 is the one with the first Thursday of the year.
- **After a year with 53 weeks, two odd weeks follow each other**: week 53 and week 1. 2026 has 53 weeks, and so do 2032 and 2037. If you need a strict turn, choose **Days on and off** with 7 and 7: that never skips or repeats a week.
- A period past midnight belongs to the day it **starts** on, for the weeks and the pattern as well. 22:00 to 06:00 on Sunday in an odd week runs into Monday of the even week.
- The days of the week you choose still count. With Monday to Friday and 14 days on, the times count on the weekdays of those 14 days.
- A pattern has no end. It is also counted back from the first day: with a first day in the future, the device already follows the pattern that leads up to it.
- With [on duty hours](#on-duty-hours) it is about the hours in use: in the other weeks the device is off duty **all the time**.
- [Learned times](suggestions.md) and the better times of *Test on the past* are always for every week. For a rule that skips weeks, no better times are offered.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know times that skip weeks. There they never hold: such a device stays on duty until you update again. Other conditions of the rule that are joined with *or* still count.

### Public holidays

An office printer that is on duty from Monday to Friday has nothing to do on New Year's Day. This part is about the public holidays of your country, not about you being away: for that, see [Holiday mode](holiday-mode.md).

**First say where they come from**, once, under [Settings > Public holidays](the-panel.md#where-public-holidays-come-from): a calendar with public holidays or a Workday sensor. After that every rule with times has the field **Public holidays**:

| Public holidays | On a public holiday |
| --- | --- |
| **Like any other day** | Nothing special. This is what you start with |
| **As a Sunday** | The day counts as the Sunday of its week. A Thursday that is a public holiday does what the rule says for Sunday, and nothing of what it says for Thursday |
| **These times do not count** | No period begins on that day, not even when it is a Sunday |

For the printer: **On duty between** 08:00 and 17:00, Monday to Friday, and *As a Sunday* or *These times do not count*. Both keep it off duty all day, since Sunday is not one of its days. The log and the sensor then say *Public holiday* during the hours it would have been on duty.

The editor says what today is, for example *Today is a public holiday*.

- A period past midnight belongs to the day it **starts** on, here too. 22:00 to 06:00 that starts on Christmas Eve runs on into Christmas Day, and it is Christmas Eve that decides.
- With [odd or even weeks or a pattern](#every-other-week) the day must count there as well: a public holiday in an even week does nothing for a rule of odd weeks.
- You can use it in an [exception](#exceptions) and next to other conditions, as any rule with times.
- No [better times](the-panel.md#test-on-the-past) are offered for such a rule.

#### When it is not known

A calendar tells the days ahead, a Workday sensor only tells today. Days that nobody can tell anything about count as **ordinary days**:

- **After a start and just after midnight** Off Duty waits up to 5 minutes for the answer. Until then the device stays as it was.
- **When the calendar or the sensor is gone or does not answer**, every day counts as an ordinary day. The overview shows the rule under **Needs attention**, and there is a Repairs issue. A calendar that was read before is trusted for 25 hours, and a sensor that becomes unavailable during the day has already said what today is.
- **When you take the setting away**, rules that ask about public holidays are pointed out in the same way.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know times with public holidays. There they never hold: such a device stays on duty until you update again. Other conditions of the rule that are joined with *or* still count.

## Between two dates, every year

Both days are included. A range can run over the new year: 1 November to 31 March.

When a device was away for the same season last year, Off Duty can [suggest the dates](suggestions.md#away-for-a-season-every-year).

## While the sun is down

Off duty while `sun.sun` is `below_horizon`: from sunset to sunrise. An inverter often goes to sleep some time after sunset and starts some time after sunrise, so you can move both ends, or use the height of the sun instead.

If you get *did not come back* alerts in the morning, end the rule later, give the device a longer boot delay, or use the power or time rule. If the device has power all night, [Start early](#start-early) has it ready when the rule ends.

### Minutes before or after sunset and sunrise

Enter a number of minutes for the start, for the end, or for both, and choose *before* or *after*: "starts 30 min after sunset, ends 15 min before sunrise". Under the sentence the editor shows what that is today: *Today that is 16:12 to 08:34.*

- Each end can move up to 240 minutes. With 0 the rule is at sunset or sunrise itself.
- The times follow the sun through the year. Off Duty works them out for where your Home Assistant is (*Settings > System > General*), the same way Home Assistant's own sun automations do.
- While the device is off duty for this reason, the log and the sensor give the times of that night: *Between 16:12 and 08:34*.
- In summer the offsets can leave nothing of a short night: with "starts 120 min after sunset" and a night of 90 minutes the device stays on duty. The editor says so when that is the case today.
- On a day without a sunset or a sunrise (north of the polar circle) there is nothing to count from. The rule then follows the sun itself: off duty while it is down.

### The height of the sun

Tick **or use the height of the sun** and enter a number of degrees. The device is off duty while the sun is lower than that, morning and evening alike. The minutes are not used then.

- 0° is the horizon. -6° is the end of dusk, when it gets dark. A panel behind a hill or a roof may stop at 5° or 10°.
- Any number from -30° to 60°.
- The height is the `elevation` attribute of `sun.sun`, which Home Assistant updates every few minutes. The editor shows what it is now.
- The log and the sensor say *The sun is below -6°*.

A sun rule from an earlier version has no minutes and no height, and works as it always did.

## When another entity is in a certain state

Off duty while any entity has the state you enter. Capitals do not matter. Examples:

- `input_boolean.guest_mode` is `off`
- `calendar.away` is `on`
- `person.sam` is `not_home`

For **several states**, such as a receiver that is `off`, `standby` or `idle`, enter the first one and press **Add a state**. Any one of them has the device off duty, up to 10. The log and the sensor name the one it is in: *Receiver is standby*. Going from one of them to another changes nothing: the device stays off duty.

Choose **is not** in front of the state for the opposite: off duty while the house mode is *not* `Guest`. See [The other way round](#the-other-way-round).

You cannot use `unavailable` or `unknown`: while an entity has no usable state, the last answer stands.

The state is not all an entity can say. For the source of a receiver or the preset of a thermostat, choose [an attribute](#an-attribute-of-the-entity).

### An attribute of the entity

Some things are not in the state of an entity but in one of its attributes. A receiver is `on`, and its `source` says to what it listens. When you have chosen an entity that has attributes, a second field shows them with what they say now, for example *Source: TV*. **Its state** is the choice you had before. Examples:

- the `source` of `media_player.receiver` **is not** `Projector`: the projector
- the `preset_mode` of `climate.workshop` is `away`: the heaters in the workshop
- the `hvac_action` of a thermostat is `idle` or `off`

[When a number is above or below](#when-a-number-is-above-or-below) can look at an attribute too, such as the `current_temperature` of a thermostat.

How it works:

- Values are compared as text, and capitals do not matter. For yes and no, enter `true` or `false`.
- Of an attribute that is a **list**, such as the members of a group, one item that is equal is enough. An empty list has none, so *is not* holds.
- **While the attribute is not there, the last answer stands**, as with an entity that is unavailable. A receiver that is off often has no source at all. To have the device off duty then as well, add a second condition with **or**: *Receiver* is `off`.
- An attribute that says something about how Home Assistant shows the entity, such as its icon, is not in the list. An attribute the entity does not have at this moment is not in it either: choose it while the device is on.
- The log and the sensor say *Receiver (Source) is “TV”*. A value of more than 50 characters is not written out.
- A number from an attribute has no unit.
- When the attribute has been missing for a week while its entity was there, Off Duty says that [the rule cannot work](troubleshooting.md#a-rule-that-cannot-work): it may have another name since an update.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know a condition with an attribute. There it never holds: such a device stays on duty until you update again. Other conditions of the rule that are joined with *or* still count.

## When a number is above or below

Off duty while a number is under or over a limit. Choose a sensor, an `input_number`, a `number` or [an attribute that is a number](#an-attribute-of-the-entity), then **under** or **over**, the limit and a number of minutes. Examples:

- the outside temperature is under 5 °C for 10 min: a garden fountain
- the solar power is under 50 W for 30 min: a device that only runs on spare power
- the battery of the caravan is under 20% for 5 min: its router

How it works:

- The limit is in the **unit of the entity**, which is shown behind the field. Off Duty does not convert it: if you change the unit of a sensor in Home Assistant, change the limit too.
- The number has to stay past the limit for **all of the minutes**. The default is 5, and 0 counts at once. One value on the other side starts the count again.
- The limit itself is neither under nor over: with *under 5* a value of exactly 5 is on duty.
- When the number crosses back, the device is back on duty **at once**, and its integration is set up after the boot delay. For a number that keeps moving around the limit, choose more minutes.
- While the number is `unavailable`, `unknown` or a text, the last answer stands, and the device never goes off duty.
- For a range, such as *between 5 and 10*, use two of these with **and**.
- The log and the sensor say *Outside temperature is under 5 °C for 10 min*.

Use [Its plug draws less than](#its-plug-draws-less-than) for the power of the device's own plug: that converts kW, and Off Duty can work out [the energy you saved](the-panel.md#saved-this-month) with it.

!!! warning "A number can hide a real fault"

    While the number is past the limit, Off Duty unloads the integration whether the device is off or broken. Choose a number that says why the device is **off on purpose**, not one that also changes when it fails.

## When electricity costs more than a limit

Off duty while the price of electricity is over your limit. Choose the sensor with the price, the limit and a number of minutes: *over 0.24 GBP/kWh for 5 min*. This is for a device that something else switches off in the expensive hours, such as a dehumidifier or a towel rail.

**Off Duty does not switch the device off.** Your plug or an automation does that, and Off Duty only unloads the integration in those hours. While the price is over the limit, the integration is unloaded whether the device is off or not. If your automation sometimes leaves the device on, add *Its plug is off* as a second condition with **and**: then both have to be so.

- **The choice is only there when Home Assistant has a price**: a sensor or helper with money per kWh or MWh as its unit, such as `EUR/kWh`, `p/kWh` or `SEK/MWh`. A sensor without such a unit can be used under [When a number is above or below](#when-a-number-is-above-or-below). A price of gas in the same unit is in the list too, so check which one you choose.
- **The limit is in the unit of the sensor**, which is shown behind the field. With `GBP/kWh`, 24p is 0.24. A limit can be 0 or lower.
- **It is a number condition with another way to choose it.** It is saved as one, and all that is said [there](#when-a-number-is-above-or-below) holds here as well. A rule that is over a limit on a price opens with this choice. For *under* a limit, or for an [exception](#exceptions), use *When a number is above or below*.
- **Off Duty does not know the prices to come.** It goes by the price of this moment, so *What happens next* has no hours for it and [Start early](#start-early) does nothing. When the price drops, the device is back on duty at once, and its integration starts after the boot delay.

A price can go up and down around your limit, with a price that changes every 15 minutes for example. Two settings are for that:

- **The minutes**: the price has to stay over the limit for all of them before the device goes off duty. With 20 minutes one expensive quarter of an hour changes nothing. With prices that change once an hour, 0 is fine.
- **[Wait before unloading](#wait-before-unloading)** does the same for the whole rule, also when it has more conditions.

## When an entity was not used for a while

Off duty once nobody has used an entity for some hours, and back on duty as soon as somebody does. Choose the entity and the number of **hours**, from half an hour to 720 (30 days). The editor begins with 3. Examples:

- the motion sensor in the study saw nobody for 3 h: the TV there
- the light of the hobby room was not switched for 12 h: the devices in that room
- a speaker was not *playing* for 2 h: its amplifier, on a plug that is switched off with it

What counts as use:

- **Without a state, every change of the entity.** A motion sensor that goes on, and off again, was used twice. The count begins at the last change.
- **With a state under *In use while it is*, only that state.** For something that is used for a long time without a change, such as a player that is *playing* or a light that is `on`. The device stays on duty for as long as the entity has that state, and the count begins when it leaves it. You can add up to 10 states.
- Only the state counts, never an attribute.

How it works:

- **The count is never longer than what is known.** While the entity is `unavailable` or `unknown`, and while Home Assistant is off, the count stands still, and the last answer stands. When the entity comes back with the same state, the count goes on where it was. When it comes back with another state, somebody used it at a moment nobody saw, and the count begins when it came back.
- A reload of Off Duty, another number of hours and [a new entity ID](#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable) leave the count as it is.
- A new rule starts with what Home Assistant knows, which is at most the time since its last start.
- To spare your disk, Off Duty writes the count down once an hour, and when Home Assistant stops. After a power cut up to an hour of it can be missing, so the device goes off duty later, never sooner.
- An entity that never had a state, such as a button that was never pressed, was not used as far as anybody knows. Nothing is counted, and the device stays on duty.
- When somebody uses the entity, the device is back on duty **at once**, and its integration is set up after the boot delay.
- The log and the sensor say *Study motion was not used for 3 h*.

The entity cannot be one [of the device itself](#entities-you-cannot-choose): it goes away with the integration, so nobody would see that it is used again. Choose a sensor in the same room, its plug, or a light.

It has no [other way round](#the-other-way-round), and it is no [exception](#exceptions). A count that begins again keeps a device on duty here. Turned round, it would take one off duty that nobody used. For *off duty at night, but never within an hour of use*, use two conditions with **and**: *Between two times of day*, and this one with 1 hour.

!!! warning "Not used is not the same as off"

    The rule says that nobody needs the device, not that it is off. If it breaks in those hours, you do not hear about it. When the device has a plug, add [Its plug is off](#its-plug-is-off) as a second condition.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know this rule. There it never holds: such a device stays on duty until you update again.

## While a room is empty

Off duty once nobody has been in a room for some minutes, and back on duty as soon as somebody comes in. Choose the room and the number of **minutes**, from 1 to 240. The editor begins with 30, and with the room of the device itself when that can be used. Example: the TV and its amplifier, on a plug that an automation switches off when the living room is empty.

You do not choose any sensors. Off Duty uses **every presence, occupancy and motion sensor in that room** of Home Assistant, and the editor says how many there are:

- Somebody is there while **one** of them is on. The room is empty while **all** of them are off, and the minutes begin when the last one goes off.
- A sensor you add to the room later counts by itself, and one you move to another room counts there. A sensor is where Home Assistant shows it: in its own room, or in the room of its device.
- A hidden sensor counts, a disabled one does not.
- Only rooms with such a sensor are in the list. A sensor of the device itself does not count, and neither does one of the integration Off Duty would unload: it goes away with the device, so nobody would be seen to come in.
- A sensor from `configuration.yaml` without a `unique_id` has no room in Home Assistant, so it cannot count.

How it works:

- **The time is never longer than what is known.** While a sensor is `unavailable` or `unknown`, and no other one is on, nobody can tell. The time stands still then, and the last answer stands. While Home Assistant is off, the time stands still too.
- A new rule starts with what Home Assistant knows, which is at most the time since its last start.
- When somebody comes in, the device is back on duty **at once**, and its integration is set up after the boot delay.
- **When the room is deleted**, the device goes back on duty at once. **When its last sensor is gone**, that takes 5 minutes, or the boot delay when that is longer. The overview then lists the device under [Needs attention](troubleshooting.md#a-rule-that-cannot-work). A room with a new name is still the same room.
- The log and the sensor say *Living room has been empty for 30 min*.

In a [rule for a label or a room](#a-rule-for-a-label-or-a-room), every device goes by the room you choose here, and its own sensors are left out for each device apart.

It has no [other way round](#the-other-way-round), and it is no [exception](#exceptions), for the same reason as [an entity that was not used](#when-an-entity-was-not-used-for-a-while). Join it to other conditions with **and** instead.

!!! warning "An empty room does not switch anything off"

    Off Duty only unloads the integration. The rule is for devices that something else switches off when nobody is there. If the device breaks while the room is empty, you do not hear about it. When it has a plug, add [Its plug is off](#its-plug-is-off) as a second condition.

    A motion sensor does not see somebody who sits still. Choose enough minutes, or put a presence sensor in the room.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know this rule. There it never holds: such a device stays on duty until you update again.

## When another device is off duty

Off duty whenever another device that Off Duty watches is off duty. The monitor follows the PC, the soundbar follows the TV. They do not need to share a plug, and the other device can have any rule.

- It follows the other device **whatever the reason**: its rule, *Set off* by hand, or [holiday mode](holiday-mode.md).
- It wakes with the other device too, **after its own boot delay**. Both delays start at the same moment: the moment the other device is back on duty, not the moment its integration is set up again. A monitor with a boot delay of 10 s is back 10 s after the PC's plug goes on, even if the PC itself takes 60 s.
- *Wake* on the other device wakes this one as well, after its boot delay. *Wake* on this device alone holds until the other device next changes.
- A chain works: the lamp follows the monitor, which follows the PC. All three change together.
- The log and the sensor say *Office PC is off duty*.
- Both devices can be on the same integration. As always, the integration is unloaded only while all its devices are off duty.

The list has the devices that can be followed. Left out are:

- the device itself,
- devices that [must stay on](must-stay-on.md), because they are never off duty,
- devices that follow this one, directly or through other devices: the two would wait for each other.

Add the other device to Off Duty first if it is not in the list.

### When the other device is gone

If you stop watching the other device, remove it from Home Assistant or change it to *Must stay on*, the rule has nothing to follow. The device then goes **back on duty** and stays there, and its integration is set up again. The overview lists the device under **Needs attention** with *Its rule does not work* and the reason, and the log says *Its rule no longer works*. Open the device and choose another device to follow, or another rule.

*Stop watching* warns you when other devices follow the one you are about to remove. With a second condition joined by **or**, that condition still works on its own.

## While its access point is down

Off duty while the access point, switch or repeater it is reached through is gone, and back on duty when that is back. Example: the plugs and the camera in a shed, whose access point is switched off for the winter, or loses its power now and then. Without a rule they all show as failed, and none of them is.

Choose the device, and for how many **minutes** it has to be gone, from 1 to 240. The editor begins with 10, because an access point that starts again after an update is back sooner. When Home Assistant knows what the device is reached through (*Connected via* on its device page), that one is chosen already and stands first in the list. Nothing is guessed from names.

**Home Assistant has to have a device for the access point**, with something that says whether it is there. The integration of your network usually gives you one: UniFi Network and TP-Link Omada do, for example. The access point needs no rule of its own. It may have one, and it may be a device that [must stay on](must-stay-on.md): then you hear once that the access point is gone, and the devices behind it are quiet.

Off Duty goes by the first of these it finds:

1. A **device tracker** on that device. Gone is *Away* (`not_home`).
2. **Its other entities.** Gone is all of them unavailable. A connectivity sensor that is off counts as unavailable here. While another entity of the access point still has a value, it is there. Entities that only name the device do not count, as for [must stay on](must-stay-on.md).
3. The device tracker of a **router** that sees its network card.

An entity of the integration Off Duty would unload does not count: nobody would see the access point come back. Such an access point can still be chosen when something else sees it.

How it works:

- When the access point is back, the device is back on duty **at once**, and its integration is set up after the boot delay. The devices behind an access point need a moment to connect again, so give them one that is long enough.
- **When nobody can tell, the last answer stands.** That is so while the integration of the access point is not running, for a moment after a restart, until the access point has reported, and when everything else of that integration is gone as well: then the integration or its bridge is more likely to be down than the access point. The minutes begin again after that.
- While Home Assistant starts nothing counts as gone.
- When the access point has a rule that has it off duty, and Off Duty unloaded its integration for that, it counts as gone.
- **When the access point is deleted**, or nothing says any more whether it is there, the last answer stands for 5 minutes, or for the boot delay when that is longer. Then the device goes back on duty and the overview lists it under [Needs attention](troubleshooting.md#a-rule-that-cannot-work).
- An access point cannot wait for a device that waits for it, directly or through others.
- The log and the sensor say *Shed access point has been gone for 10 min*.

It has no [other way round](#the-other-way-round), and it is no [exception](#exceptions): that the access point is there says nothing about the device.

**Is it another rule you want?** [When another device is off duty](#when-another-device-is-off-duty) follows a device that Off Duty watches, and does what its rule does. Take that one when the access point has a rule, a plug for example, and the devices behind it should change with it at once. For a device that must stay on there is no rule like this: [one alert for one cause](alerts-and-notifications.md#one-alert-for-one-cause) does the same there.

!!! warning "You do not hear about a device that breaks in the meantime"

    While the access point is gone nobody can see whether the devices behind it work. If you want to know that the access point itself is down, add it to Off Duty as a device that must stay on.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know this rule. There it never holds: such a device stays on duty until you update again.

## While somebody is away

Off duty while one person is away, or while nobody is home. Choose a person by name, or **Everybody (nobody is home)**. A games console can be off duty when Alex is away, an office printer while the house is empty.

The rule uses the people and zones of Home Assistant (*Settings > People*). A person is home while Home Assistant shows them as *Home*. Any other place counts as away, also a zone such as *Work*.

- **Away for less than 5 minutes does not count.** You can change the number, from 1 minute to 24 hours. It keeps a phone that drops off the Wi-Fi for a moment from unloading anything. The wait carries on through a restart of Home Assistant.
- **Coming home ends it at once.** The integration is set up again after the device's boot delay.
- With **Everybody**, one person at home is enough to keep the device on duty.
- The log and the sensor say *Alex is away* or *Nobody is home*.

### People that Home Assistant cannot locate

A person needs a **device tracker**, such as the Home Assistant app on a phone. Without one, Home Assistant never knows where that person is.

- A person without a device tracker cannot be chosen, and **Everybody** leaves that person out.
- While Home Assistant does not know where a person is (*Unknown* or *Unavailable*, for example just after a restart, or while a phone has not reported yet), **the last answer stands**. Nobody is counted as away because of it, and a device that was off duty stays off duty. With **Everybody**, the rule waits until it knows about each person, unless somebody is home: that always puts the device on duty.
- A device tracker that comes from the integration Off Duty would unload cannot be used: once unloaded, it could never say that somebody came home. Off Duty refuses to save such a rule.

### When the person is gone

If you delete the person, or remove their last device tracker, the rule cannot work. The device then goes **back on duty** and stays there. The overview lists the device under **Needs attention** with *Its rule does not work* and the reason, and the log says *Its rule no longer works*. Open the device and choose another person, or another rule. With a second condition joined by **or**, that condition still works on its own.

## During events of a calendar

Off duty from the start to the end of each event of a calendar you choose. Good for a shift rota, or for a holiday let with a calendar of the days nobody stays there. Any calendar of Home Assistant works: *Local Calendar*, Google Calendar, CalDAV and others.

- **All-day events** count from midnight to midnight, in the time zone of Home Assistant.
- An event that runs past midnight, such as a night shift from 19:00 to 07:00, is one period.
- When the last event ends, the integration is set up again after the device's boot delay.
- The log and the sensor say *During an event of Shift rota*.
- The editor shows the next event under the sentence at the top, or until when the event of this moment lasts. It looks 30 days ahead.

### Only events with a word

Tick **Only events with the word** and enter a word, for example `nights`. Only events that have it in their name count, and capitals do not matter: *Nights*, *Late nights* and *NIGHTS ward 3* all do. Other events in the same calendar are ignored, also when they overlap one that counts.

For this, Off Duty reads the events of the next day from the calendar: every 5 minutes, and at once when the calendar changes what it shows. So an event you add or move is known within 5 minutes. The start and end of an event that is known are followed to within 15 seconds.

Some calendars fetch their events from the internet only now and then, Google Calendar every 15 minutes for example. A change you make there reaches Home Assistant first, and Off Duty after that.

### When the calendar cannot be read

- While the calendar is *Unavailable* or *Unknown*, **the last answer stands**. A device that was off duty stays off duty.
- With a word: if the events cannot be read, the ones Off Duty read before still count, for up to a day. After that the last answer stands until the calendar answers again.
- A calendar that comes from the integration Off Duty would unload cannot be used: once unloaded, it could never say that the event is over. Off Duty refuses to save such a rule.

### When the calendar is gone

If you delete or disable the calendar, the rule cannot work. The device then goes **back on duty** and stays there. The overview lists the device under **Needs attention** with *Its rule does not work* and the reason, and the log says *Its rule no longer works*. Open the device and choose another calendar, or another rule. With a second condition joined by **or**, that condition still works on its own.

## It does not answer on the network

Off duty once the device has not answered a ping for a number of minutes. Enter its **address** on your network, such as `192.168.1.40` or `office-printer.local`, and the number of minutes. The default is 2 minutes.

!!! warning "Use it together with a second proof"

    A device that crashed, lost its Wi-Fi or has a loose cable does not answer either. With this rule alone, Off Duty would unload its integration and hide the fault.

    So add a second condition, joined by **And**: [Its plug is off](#its-plug-is-off). The device is then off duty only when its plug is off *and* it does not answer. With its plug on and no answer, it stays on duty, and Home Assistant shows the fault as it should. See [More than one condition](#more-than-one-condition).

    Alone, the rule suits a device you switch off at the wall, where a fault and "off" look the same to you anyway.

How it works:

- Off Duty sends a ping to the address **once a minute**. Devices with the same address share one ping.
- **One answer ends it at once.** The pings go on while the integration is unloaded: that is how Off Duty sees that the device is back. The integration is set up again after the device's boot delay.
- A single lost ping changes nothing: the device has to stay silent for the whole number of minutes, from 1 minute to 24 hours. The wait carries on through a restart of Home Assistant.
- The log and the sensor say *office-printer.local does not answer*.
- The editor shows under the sentence at the top whether the address answers right now.

Some devices sleep and do not answer a ping while they are in fact on, many phones and battery devices for example. Check in the editor that yours answers while it is on.

### The address is filled in

When you choose this rule, the editor fills in the address if Home Assistant knows it. It looks in three places:

- the settings of the device's integration
- a router integration that tracks the device, by its MAC address
- the address of the device's own web page

**Check that it is right**, and change it if it is not. The line at the top of the editor says whether the address answers now. The field stays empty when Home Assistant does not know the address, when it is one of the internet, and when it belongs to a hub with many devices.

The rule keeps the address you save. If your router gives the device another one later, change the rule, or give the device a fixed address.

### An address of your own network only

Off Duty must not ping the internet every minute, so it only accepts:

- a private address: `10.x.x.x`, `172.16.x.x` to `172.31.x.x`, `192.168.x.x`, and `100.64.x.x` to `100.127.x.x` (used by some VPNs)
- a link-local address: `169.254.x.x`, or IPv6 `fe80:`
- a private IPv6 address: `fc00:` to `fdff:`
- a name without a dot, such as `printer`
- a name that ends in `.local`, `.lan`, `.home`, `.home.arpa` or `.internal`

Anything else is refused when you save. A name is also looked up before every ping. If it leads to an address outside your own network, no ping is sent.

A fixed address is the most reliable. Give the device one in your router (often called a *DHCP reservation*).

### Names

Many devices are no longer announced on the network once they are off, so their name cannot be looked up. Off Duty remembers the address a name last had, and asks that address while the name is not found.

A name that was **never** found is not counted as "no answer": it may be a typing mistake. The device stays on duty, and the overview shows *Its rule does not work: no device with that name was found on the network*. Correct the name, or enter the address.

### When no ping can be sent

- If Home Assistant itself has no network, or a ping cannot be sent for another reason, **the last answer stands**.
- If Home Assistant is not allowed to send pings, the device stays **on duty**, and the overview shows *Its rule does not work* with the reason. With a second condition joined by **or**, that condition still works on its own.
- Some installations do not allow Home Assistant to send pings: a container without the right to do so, for example. Home Assistant OS allows it. Off Duty tries the same two ways as the *Ping (ICMP)* integration of Home Assistant.

## While a template is true

For the cases no other rule can say. You write one [template](https://www.home-assistant.io/docs/configuration/templating/) of Home Assistant, and the device is off duty while it gives `true`.

Try the template in **Developer tools → Template** first. Then paste it into the field. The sentence at the top of the editor shows what it gives right now and how many entities it listens to, while you type.

!!! warning "A template can hide a real fault"

    Off Duty cannot tell what your template means. If it is true while the device is in fact broken, Off Duty unloads the integration and you see no error.

    So write a template that is true only when the device is **off on purpose**: a mode you set, a plug that is off, a time when nobody uses it. Do not write one that is true whenever the device does not respond.

Some examples:

```jinja
{{ is_state('input_select.house_mode', 'Away')
   and states('sensor.outside_temperature') | float(0) < 2 }}
```

Off duty while the house is in away mode and it is colder than 2 °C outside.

```jinja
{{ is_state('switch.workshop_power', 'off')
   or is_state('input_boolean.workshop_closed', 'on') }}
```

Off duty while the power of the workshop is off, or the workshop is closed.

```jinja
{{ now().month in [12, 1, 2] and is_state('binary_sensor.workday', 'off') }}
```

Off duty on the days of December, January and February that are not workdays.

How it works:

- Home Assistant works the template out again **when an entity it reads changes**, and once a minute if it uses `now()`. Off Duty acts on the new answer straight away. The integration is set up again after the device's boot delay.
- The answer counts as true for `true`, `on`, `yes`, `1` and any other number than 0. Everything else is false, as everywhere in Home Assistant. If your template gives another text, the editor says so.
- The log and the sensor say *Its template is true*. The template itself is not shown there.
- A template can have 5,000 characters at most.

### When the template has no answer

Off Duty only acts on an answer it can trust:

- While an entity the template names is *Unavailable*, *Unknown* or not in Home Assistant, **the last answer stands**. With `float(0)`, a thermometer that is unavailable would read as 0 °C, and that is not a reason to unload anything. A new rule starts on duty.
- While the template has **an error**, the last answer stands as well, and the overview shows *Its rule does not work: its template has an error*. A name the template does not know is an error too: a typing mistake does not count as false.
- A template that never gave an answer leaves the device **on duty**.

### What a template may not read

As in every rule, the template must not depend on what its own rule takes away. Off Duty refuses to save a template that reads:

- **an entity of the integration Off Duty would unload**, of this device or of another device of the same integration. Once unloaded, the entity is unavailable, and the template could never say "back on".
- **an entity of Off Duty itself**, because the rule could end up waiting for itself.
- **every entity in Home Assistant** (`states` without a domain). Such a template is worked out again on every change in the house.
- **every entity of one kind** (`states.sensor`) when the integration Off Duty would unload has an entity of that kind. `states.light` is fine for a device that has no lights. Home Assistant works such a template out at most once a second.
- **nothing at all**, such as `{{ true }}`: its answer would never change. Use [by hand](#i-decide-by-hand-or-with-an-automation) for that.

A template that takes more than a second to work out is refused as well.

A template can choose what it reads while it runs, with `expand`, `area_entities` or an `if`. So Off Duty looks again each time the template is worked out. If it has come to read one of the things above, the device goes **back on duty** and stays there, and the overview says why under the device.

With *[One rule for several devices](#one-rule-for-several-devices)*, the template is checked for each of those devices.

## I decide, by hand or with an automation

Two ways:

- **By hand, in this panel.** The device is only off duty when you choose *Set off*, or when an automation uses [`off_duty.set`](actions-and-events.md#off_dutyset).
- **With a switch for automations.** Off Duty creates `switch.off_duty_<device>`. On means off duty.

## More than one condition

A rule can have up to six conditions. Choose **Add a condition** under the rule, pick what it looks at, and choose **Done**. The editor then shows the conditions as a list, with one choice between them:

- **Or**: off duty when any of them is true. *Its plug is off* or *it is between 1 November and 31 March*.
- **And**: off duty only when all of them are true. *Its plug is off* and *nobody is home*.

Most conditions can also be [turned round](#the-other-way-round): off duty when it is *not* so. For something that must keep the device on duty whatever the rest says, use an [exception](#exceptions).

**Change** opens a condition, the cross removes it, and the arrow moves it up. The sentence under the list says the whole rule in words, and what it would do right now.

A condition can be any rule on this page except *I decide, by hand or with an automation*. A device set only by hand, or one that must stay on, has no other conditions.

### Groups

One choice between **And** and **Or** counts for the whole list. To mix the two, choose **Add a group**. A group is a box with conditions of its own and its own choice between **And** and **Or**, and it counts as one condition of the list.

For example, a printer that is off duty when its plug is off, or at night while nobody is home:

1. *Its plug is off*, with the printer's plug.
2. **Add a group**, and in it *Between two times of day*, 23:00 to 07:00.
3. **Add a condition** inside the group: *While somebody is away*, everybody. The group says **And**.
4. Between the plug and the group, choose **Or**.

The editor reads it back as "Off duty when Printer plug is off, or between 23:00 and 07:00 and while nobody is home".

- A rule can have three groups, and six conditions with those in the groups counted. A group cannot hold another group.
- A new group starts with the choice the list does not have, because a group joined the same way as the list changes nothing.
- A group with one condition left shows **Ungroup**, which puts that condition in the list. **Remove group** removes the group with its conditions.
- Conditions that wait, such as *Its plug draws less than* for 5 minutes, each count their own time, also when a rule has two of them.

The reason of a device that is off duty names the conditions that made it so, for example `Its plug is off (switch.printer_plug)`, or `Between 23:00 and 07:00 and everybody is away`. With more than three, it names the first two and then says how many more.

!!! note "Changing a rule under Settings"

    The steps under *Settings > Devices & services > Off Duty > Configure > Add or change a device* make rules with one condition. They do not replace a rule that has more, or that has [exceptions](#exceptions): change that one in the panel.

## The other way round

Some rules are easier to say by what is *not* so: off duty while the house mode is not *Guest*, while somebody is home, or outside the events of a calendar.

For [an entity](#when-another-entity-is-in-a-certain-state), choose **is not** in front of the state. With several states it means none of them. These have a tick **The other way round** instead:

- *Between two dates, every year*
- *While the sun is down*
- *When a number is above or below*
- *When another device is off duty*
- *While somebody is away*
- *During events of a calendar*
- *While a template is true*

It is one condition that is turned round, never the whole rule. Each condition has its own choice, also in a group.

What to know:

- **An outage is never a reason.** While an entity is `unavailable` or `unknown`, the last answer stands, as it does without the tick. A house mode that is unavailable is not *Guest* either, but nothing is unloaded for that. The same goes for a person nobody can locate and a template without an answer.
- **What cannot work leaves the device on duty**, as ever: a calendar or an entity that was deleted, or a device that is not watched any more.
- **Minutes belong to the condition itself.** *Nobody is home*, turned round, with 5 minutes: the device goes back on duty when everybody has been away for 5 minutes, and off duty at once when somebody comes home. For minutes before it goes off duty, use [Wait before unloading](#wait-before-unloading).
- Just after you save such a rule, Off Duty does not know how long a number has been past its limit, or somebody away. The device stays on duty until the minutes are over.
- The reason starts with *Not*, for example *Not: House mode is Guest*.
- *What happens next*, the timeline, the calendar, *Start early* and *Test on the past* all go by the turned-round condition.

*Between two times of day* has no tick, because [On duty between](#on-duty-hours) is the same thing. *Its plug is off*, *Its plug draws less than* and *It does not answer on the network* have none either: that a plug is on says that the device is probably there, so it is no reason to unload its integration. Nor have [When an entity was not used for a while](#when-an-entity-was-not-used-for-a-while), [While a room is empty](#while-a-room-is-empty) and [While its access point is down](#while-its-access-point-is-down), and there it says why.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know a condition that is turned round. There it never holds: such a device stays on duty until you update again. Other conditions of the rule that are joined with *or* still count.

## Exceptions

An exception keeps the device on duty, whatever its rule says: a printer that is off duty between 23:00 and 07:00, but never while it is still printing. Choose **Add an exception** below the condition, pick what it looks at, and choose **Done**. The editor lists it under **Never off duty**, and the sentence at the top reads "Off duty between 23:00 and 07:00, never when Printer draw is over 40 W".

A rule can have three exceptions, besides its conditions. One of them is enough to keep the device on duty.

An exception can look at:

- *Between two times of day*, where you choose **Between** or **Outside**, also [every other week](#every-other-week) and with [public holidays](#public-holidays)
- *Between two dates, every year*
- *While the sun is down*
- *When another entity is in a certain state*, or an [attribute](#an-attribute-of-the-entity) of it
- *When a number is above or below*
- *When another device is off duty*
- *While somebody is away*
- *During events of a calendar*
- *While a template is true*

Each can be [turned round](#the-other-way-round), as in a condition. The sentence then says *only*: "Off duty between 23:00 and 07:00, only while the sun is down".

A plug, its power and a ping are not in the list, because they say whether the device itself is off. To look at how much something draws, use *When a number is above or below* with its power sensor. It cannot be a sensor of the device itself, as in every rule: unloaded, that sensor would never say that the exception begins. *When an entity was not used for a while*, *While a room is empty* and *While its access point is down* are not in it either: join those to the rule [with **and**](#when-an-entity-was-not-used-for-a-while).

### What goes first

Several things can decide about a device. The first of these that has something to say wins:

1. [Wake](#set-off-and-wake): on duty, until the rule next changes or for the time you chose.
2. *Set off* by hand, or [holiday mode](holiday-mode.md): off duty.
3. A time you [planned once](#off-duty-once) that is going on: off duty.
4. A [mode](modes.md) that is on: off duty or on duty, as you chose for it.
5. An exception that holds: on duty.
6. The conditions of the rule: off duty while they hold.
7. [Wait before unloading](#wait-before-unloading): on duty until the wait is over.

So an exception does not stop you from setting the device off yourself, and it does not keep a device on duty that is on holiday. While Off Duty is [paused](pause.md), nothing is unloaded at all. [Why is it on duty?](the-panel.md#why-is-it-on-duty) shows the exceptions apart from the conditions, and says when one of them is the reason.

### What to know about exceptions

- When an exception begins while the device is off duty, the device comes back as it always does, with its [boot delay](how-it-works.md#coming-back). The log says *An exception of its rule holds*.
- When it ends and the conditions still hold, the device goes off duty again. A [wait](#wait-before-unloading) begins to count at that moment.
- **Minutes** of an exception are how long it has to hold before it counts. For a number they start at 0, so it counts at once. When the exception ends, that counts at once too.
- **While what it looks at is unavailable, the last answer stands**, as in a condition. Until there has been a first answer, the device stays on duty.
- **An exception that cannot work leaves the device on duty**: nobody can say whether it holds. When its entity was deleted, the device is listed under [Needs attention](#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable).
- *What happens next*, the timeline, [the calendar](entities.md#the-calendar), [Start early](#start-early) and [Test on the past](the-panel.md#test-on-the-past) take exceptions into account. An exception that begins at a known time can start the integration early, just as the end of the rule can.
- A rule for [a label or a room](#a-rule-for-a-label-or-a-room) can have exceptions too. Rules **by hand** and **with a switch** have none, and neither has a device that must stay on.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know exceptions. There, a rule that has one never holds: the device stays on duty until you update again.

## Saved conditions

Several rules with the same condition, such as the school holidays or a workshop that is closed? Give that condition a name of its own and use it in each of those rules. When it changes, you change it in one place.

**Save one** in the editor of a rule: fill in the condition, choose **Save this condition for other rules** below the list, and give it a name. The rule you are editing uses it from then on, once you save the rule as well. Or make one in **Settings**, at **Saved conditions**.

**Use one:** as soon as there is a saved condition, the editor has **A saved condition** at the end of its list. It can be the only condition of a rule, one of several, in a [group](#groups), or an [exception](#exceptions). A rule for [a label or a room](#a-rule-for-a-label-or-a-room) can use it too. Each rule can take it [the other way round](#the-other-way-round) with its own tick.

**Change, rename or delete one** in **Settings**, at **Saved conditions**. Each line says what the condition looks at and how many rules use it, and **Change** names those rules.

What can be saved is everything an [exception](#exceptions) can look at, also turned round, and besides that [an empty room](#while-a-room-is-empty) and [an access point that is down](#while-its-access-point-is-down). Those two cannot be an exception or be turned round, here either. A plug, its power, a ping and an entity that was not used are about one device, so they stay in the rule of that device. There can be 20 saved conditions, each with one condition: not a group, and not another saved one.

### When you change one

- **It counts for all its rules at once.** For each of them it is as if you had changed the condition in that rule: a [wait](#wait-before-unloading) and the minutes of the condition begin again, and so does what a [trial](#try-a-rule-first) has seen. When its first condition becomes one of another kind, a device that you set off duty by hand follows its rule again.
- **Another name changes nothing** in the rules.
- **All of them can have it, or nothing is saved.** Some conditions do not fit every device: a rule cannot read an entity of the integration it would unload, for example. The error then names the device, label or room that cannot have it.
- **Nothing else in the rules changes.** A device that must stay on has no conditions, so a saved condition can never take it off duty.

### When you delete one

One that a rule uses cannot be deleted: first choose another condition in those rules. Otherwise it goes, with a bar to [undo](the-panel.md#undo-after-deleting-a-rule).

If a rule asks for one that is not there after all, because somebody edited Home Assistant's storage for example, that condition is never true. As an exception it always holds. Either way it does not take the device off duty. The device is listed under **Needs attention**, as a [rule that cannot work](troubleshooting.md#a-rule-that-cannot-work).

### Who sees the name

Only administrators, in the panel and in a [file of rules](the-panel.md#rules-as-a-file). Reasons, the log, notifications and entities say what the condition looks at, as they do for any condition, and never its name.

!!! note "Going back to an older version"

    Off Duty 1.0.1 and older do not know saved conditions. There, such a condition is never true, so a rule that has only that one leaves its device on duty until you update again.

## Wake it for an event

*Film night* in the family calendar, and the TV is ready: choose **Wake it for an event** below the condition in the editor. This fills in an [exception](#exceptions) for a calendar, so the device is on duty from the start to the end of each event, whatever its rule says. Choose the calendar and enter a word from the name of the event, for example `film`. As in any calendar rule, only events with that word count.

Three more settings are shown with it. They are the same ones as under *More options*:

- **Start early** is how long before the event the integration starts. It begins at 10 minutes, and 0 is not early. The device itself stays off duty until the event begins. See [Start early](#start-early).
- **Turn on its plug for the event** has Off Duty turn a switch on by itself. It is off until you choose it. The switch is the one of [Waking turns this on first](#wake-turns-a-plug-on), so a wake by hand turns it on as well.
- **Wake it over the network** is there when Home Assistant knows the network card of the device. The [signal](#wake-it-over-the-network) goes at the early start, or when the event begins without one. With a plug it goes after that.

What turning on the plug does:

- **It happens without anybody asking for it**, also when nobody is at home. The log says *Turned on · For an event in the calendar*, and never which event.
- **When:** at the early start, or when the event begins without one. The device gets its [boot delay](how-it-works.md#coming-back) before its integration starts, so choose an early start that is longer than that.
- **Only when the device is off duty** at that moment and the switch is off. A device that is on duty already is left alone.
- **Once for each event.** When you turn the plug off again, it stays off for the rest of that event. The device stays on duty until the event is over, as with any exception. Set it off by hand if it should not.
- **It never turns off.** After the event the plug is still on. With the rule *its plug is off* the device therefore stays on duty until you, or an automation, turn the plug off. With that rule it is also on duty from the moment the plug goes on, a few minutes before the event.
- **If the plug is unavailable**, Off Duty waits 5 minutes for it. If that or the switching fails at the early start, it tries once more when the event begins. After that the log says *Could not turn it on*.

When the event changes:

- **Moved to later:** the early start is called off after a minute, and there is a new one for the new time. A plug that was turned on already stays on. A shift of up to 10 minutes is still the same event.
- **Removed:** before the early start nothing happens. While it is going on, the device goes off duty again if its rule says so.
- **Added while it should be going on already:** the device is woken as soon as Off Duty knows of the event, within 5 minutes.
- **Home Assistant was restarted.** If the event began in the meantime, the device is woken after the start. If the device was woken for it before the restart, nothing is turned on again.

Good to know:

- **What goes first.** A device that was set off by hand, is on [holiday](holiday-mode.md) or has a [planned time](#off-duty-once) stays off duty during the event, and nothing is turned on. The same goes for a [pause](pause.md) and a [rule on trial](#try-a-rule-first).
- **It is not a wake by hand.** Several devices for one event start [one after another](how-it-works.md#one-device-after-another), and after the devices they wait for.
- Rules **by hand** and **with a switch** have no exceptions, so an event cannot wake those devices. A rule for a label or a room can have the event, without the early start and the plug.
- Neither the early start nor the plug is [copied to other devices](#one-rule-for-several-devices). The event is.

## Wait before unloading

A plug that drops off the network for a moment, or a breaker that trips and is put back, looks like "off" for a few seconds. Without a wait, Off Duty unloads the integration and sets it up again a minute later.

**Wait before unloading**, under *More options* in the editor, is a number of minutes the rule must hold first. Empty or 0 means at once, as before. The highest value is 120 minutes.

- The whole rule counts, after all its conditions are put together. If it stops holding in between, the count starts again.
- While it counts, the device is **on duty** in every way: its integration is loaded and its Off Duty sensor is off. The Overview shows it at the top of *On duty*, with what the rule says and how long is left. Nothing is written in the log for a wait that did not finish. If the device is really off, its integration retries for as long as the wait lasts, so keep the wait short: a few minutes is enough for a plug that drops out.
- **Now** on that row ends the wait: the device goes off duty at once.
- Conditions with minutes of their own (plug power, a number, not used, an empty room, an access point, away, no answer) wait their own time first, and then this one.
- Going **back on duty is not delayed**. That is what the boot delay is for.
- A device whose integration is still unloaded, because its boot delay is running, goes off duty again at once: there is nothing to unload.
- *Set off*, the `off_duty.set` action, a time that is [planned once](#off-duty-once) and [holiday mode](holiday-mode.md) never wait. Rules **by hand** and **with a switch** have no wait, and neither has a device that must stay on.
- The count goes on through a restart of Home Assistant: if the rule held before and still holds after it, the time before it counts.
- It can be [another number at some hours](#another-wait-at-other-hours): long by day, none at night.
- A device that [follows another one](#when-another-device-is-off-duty) follows what that device really is. It goes off duty when the other one has finished its wait, and then after its own wait, if it has one.

### Another wait at other hours

A plug that somebody pulls out for the vacuum cleaner needs a long wait by day. At night nobody does that, and the device can go off duty at once. **Another wait at other hours**, below *Wait before unloading*, adds a line with a start, an end and a number of minutes. The first one is filled in with 23:00 to 07:00 and 0 minutes. There can be three. At all the other hours the plain wait counts.

The rule in the overview then reads *Off duty when TV plug is off, after 10 min (23:00 to 07:00: at once)*.

- **The moment the rule begins to hold decides.** A wait that has begun keeps its minutes, also when it goes on in hours with another wait: with the rule above, a plug that goes off at 22:55 has the device off duty at 23:05. A restart of Home Assistant does not change that.
- Hours can go over midnight. The start belongs to them and the end does not: from 23:00 to 07:00, the last minute is 06:59.
- Two lines may follow each other. Hours that overlap are refused, because nobody could say which wait counts.
- The times are in the time zone of Home Assistant. On the night the clocks go back, hours that come twice count twice. Hours that are skipped when the clocks go forward do not count that night. The wait itself is always real minutes.
- *What happens next*, *Why not*, *Test on the past* and the [calendar](entities.md) count with the wait of the hour. The [timeline](the-panel.md#timeline) shows the hours of the rule itself, before any wait, as it does with a plain one.
- If you change the minutes or the hours while a wait is running, the new ones count from the moment the rule began to hold.
- The form under *Settings > Devices & services* has only the plain wait. The other hours of a rule are kept when you save there.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older know one wait for the whole day. They use the longest one of the rule, so a device can go off duty later than you asked, and never sooner.

## Start early

Normally the integration is set up *after* the rule ends, plus the boot delay. For a rule whose end is known ahead, it can be ready at that moment instead: a TV that is on duty from 07:00 then answers at 07:00. Under *More options* in the editor, **Start early** is how many minutes before the end of the rule the integration starts, from 1 to 60. It is empty at first, which means not early, and each device has its own.

The device stays **off duty until the rule really ends**: in the panel, on the dashboard card, for voice, in the timeline and for your automations. Only the integration runs already, and the panel says so: *Running early: its rule ends at 07:00*. At the real end the device is on duty at once, without the boot delay, because there is nothing left to wait for.

It works with [times of day](#between-two-times-of-day), [dates](#between-two-dates-every-year), [the sun](#while-the-sun-is-down) by sunset and sunrise, and [calendar events](#during-events-of-a-calendar). Nobody knows ahead when a plug goes on, when a person comes home or how high a number will be, so a rule with only such conditions has no early start, and the editor says so. In a rule with [more than one condition](#more-than-one-condition), what nobody can know counts as it is now. With *between 23:00 and 07:00* **or** *its plug is off*, for example, nothing starts early while the plug is off, because the rule would not end at 07:00.

The device needs power in those minutes. For [an event in the calendar](#wake-it-for-an-event) Off Duty can turn its plug on. If a timer plug switches it on at 07:00 as well, leave this empty and let the [boot delay](how-it-works.md#coming-back) do its work.

When things go differently:

- **The rule does not end after all**, because an event was made longer or the plug went off in the meantime. After a minute the integration is unloaded again, and it does not start early a second time for that same end. An end that moves by up to 10 minutes keeps it running.
- **The integration does not start.** Off Duty goes on [trying](how-it-works.md#if-the-integration-does-not-start), but nothing counts as failed and there is no *did not come back* alert before the rule ends. If it still does not run then, it takes the normal way: the boot delay, and all the tries from the start.
- **The rule holds for a shorter time than it starts early.** The device goes off duty, but nothing is unloaded for those few minutes. *What happens next* in the editor says *too short to unload*.

Good to know:

- **Devices that share an integration.** It starts early for the first device with this setting whose rule ends. The others stay off duty, with a running integration, until their own rules end. If a device without this setting is the first to end, the integration is set up after its boot delay, as always.
- **By hand and on holiday** there is no early start: what you set yourself has priority, and when you do it in those minutes, the integration is unloaded at once. A time you [planned once](#off-duty-once) has a known end, so there it does start early. A [pause](pause.md) and *Wake* do what they always do.
- [Automations that are switched off too](#switch-automations-off-too) come back when the rule ends, not when the integration starts early. Devices that [follow](#when-another-device-is-off-duty) this one also wait for that moment, and for their own boot delay.
- The [script for when it is back](#scripts-before-and-after) runs when the rule ends, not when the integration starts early.
- An early start is no measurement for [how long the device needs](how-it-works.md#how-long-a-device-needs).
- It is not for a device that is only marked, one that must stay on, or a rule for a label or a room, and it is not copied to other devices.

## Try a rule first

To see at once what a rule would have done, without waiting, use [Test on the last 10 days](the-panel.md#test-on-the-past) in the editor. A trial is for what the past cannot tell.

A rule that is wrong unloads an integration you are using. So a new rule can start **on trial**: Off Duty works the rule out as always, but does nothing. It only notes what the rule would have done.

Turn on **Try it first** in the editor and say for how many days, from 1 to 30. A week shows both working days and a weekend.

While a rule is on trial:

- **Nothing is unloaded.** The device stays on duty, its integration stays loaded, and its Off Duty sensor stays off, so automations and other tools that read the sensor do nothing either. The sensor has the attribute `trial: true`.
- The device is under **On trial** on the Overview, not under *On duty*. The row says what was seen so far, for example *Would have been off duty 6 times, 41 h in all · every time it was really off · 4 days left*.
- The log has a line each time: **Would have gone off duty** with the reason, and **Would have come back**. These lines do not count as unloads in the summary above the log.
- [Wait before unloading](#wait-before-unloading) and the minutes of a condition count as they would for real.

### Was the device really off?

Because the integration keeps running, the device itself gives the answer. A device that is switched off shows as unavailable. A device that is in use stays available.

For each time the rule held, Off Duty adds up how long every entity of the device was unavailable. The log shows it when the rule stops holding: *It was unavailable 99% of that time*.

- Unavailable for **half of the time or more**: the device was really off.
- Less than half: the device was **not off**. One such time is enough for *this rule does not fit*, and the button on the row changes from **Make it real** to **Change rule**.
- Some integrations notice only after a minute or so that a device is gone. With a rule that holds for hours that makes no difference. With one that holds for a minute or two it can.
- A device without entities, the time Home Assistant was not running, and the time the integration was still unloaded after something you set by hand cannot be judged. Such a time is counted, without a verdict.
- While the device is off, its integration retries and may log errors, as it did before you had the rule. That stops when the rule is real.

### Make it real

**Make it real** on the row asks once and then removes the trial. From that moment the rule unloads. If the rule holds right then, the device goes off duty at once. Clearing **Try it first** in the editor and saving does the same.

**The trial never becomes real by itself.** When the days are over, the row says *The trial is over* with what was seen, and nothing is unloaded until you decide. **Decide** offers **Make it real**, **Change rule** and **Stop watching**. Nothing more is noted after the end. Saving the rule again with **Try it first** still on starts a new trial.

### What else to know

- *Set off*, the `off_duty.set` action and [holiday mode](holiday-mode.md) work for real on a device whose rule is on trial: you ask for them yourself, and they are not what is being tried out. While they hold, the trial notes nothing.
- What was seen is kept through a restart of Home Assistant. It starts again when you change the conditions of the rule, not when you change the days, the wait or the boot delay.
- A device that [follows](#when-another-device-is-off-duty) one whose rule is on trial stays on duty, because that device is on duty.
- A device that shares its integration with others keeps that integration loaded while its rule is on trial.
- A [rule for a label or a room](#a-rule-for-a-label-or-a-room) can be on trial too. Each of its devices has its own row and its own verdict. **Make it real** on one of them makes the rule real for all of them, and says so first.
- Rules **by hand** and **with a switch** cannot be on trial, and neither can a device that must stay on.
- Under *Settings > Devices & services > Off Duty > Configure*, the field **Try it first, for this many days** does the same. Making the rule real is done in the panel.

## Only mark it

Some devices should stay in Home Assistant while they are off: a sensor whose last value you still want to read, or a device on an integration that is slow or fragile to set up again. Turn on **Only mark it**, under *More options* in the editor, and Off Duty keeps the integration loaded. It only says that the device is off on purpose.

- The device goes off duty as with any rule: `binary_sensor.off_duty_<device>` turns on with its reason, the event is sent and the log has its line. [Shepherd](https://github.com/tempus2016/z2m-device-tracker) and your automations read that. The row on the Overview ends with *marked only, integration stays loaded*, and the attribute `note` says the same.
- The integration is **never unloaded for this device**. If it is really off, its entities read `unavailable` and its integration may retry and write in the log, as it did before Off Duty.
- Back on duty is at once. There is no boot delay and nothing is tried again, because nothing was unloaded. Off Duty does not raise the [did not come back](alerts-and-notifications.md) alert for it either, and learns no boot delay from it.
- [Wait before unloading](#wait-before-unloading) still counts before the device is marked.
- *Set off*, the `off_duty.set` action and [holiday mode](holiday-mode.md) also only mark such a device.
- With [Try it first](#try-a-rule-first) the trial comes first: nothing is marked until you make the rule real, and then it is marked only.
- During a [pause](pause.md) the device is on duty, like the others.
- It works for every rule that is off on purpose, also [by hand, with a switch](#i-decide-by-hand-or-with-an-automation) and [for a label or a room](#a-rule-for-a-label-or-a-room). A device that must stay on has no such setting.

**In an integration with more devices**, one device that is only marked keeps the integration loaded, also when all the others are off duty. Those are then marked too, with the note *Kept loaded for another device: marked only*. This also holds when another device has [Include all devices of this integration](#include-all-devices-of-an-integration) turned on: a device's own rule always counts.

Hubs such as Zigbee2MQTT are [marked only](how-it-works.md#marked-only) by themselves, so the setting is not shown for their devices.

## Switch automations off too

Some automations make no sense while a device is off: one that tells you a print is done, or one that complains every night that the printer does not answer. Under *More options* in the editor, **While it is off duty, also switch off** lists your automations. Tick the ones to switch off while the device is off duty. Off Duty switches them on again when the device is back.

The list first shows the automations that use the device or one of its entities. **Show all automations** shows the others, with a search field. A rule can have 20 at most.

This is the one place where Off Duty changes something you set up outside it, so it is careful:

- **Only the ones Off Duty switched off are switched on again.** An automation that was off already when the device went off duty is not touched, then or later.
- **Off Duty remembers which ones it switched off**, through a reload and a restart of Home Assistant. An automation that is off stays off through a restart, so this must not be forgotten either.
- **A run that is going on may finish.** Off Duty calls `automation.turn_off` with `stop_actions: false`.
- **What you switch on by hand stays on.** If you switch one of them on while the device is off duty, it is yours again: Off Duty does not switch it off a second time in that period, and does not switch it on later if you switch it off again. The next time the device goes off duty counts anew.
- **They come back when the device can be used again**, not at the moment its rule ends: after the boot delay, when its integration runs. The automations most likely use the device's entities, which are not there before. If the integration does not start, they stay off until it does, also after the last [try](how-it-works.md#if-the-integration-does-not-start). **Wake** switches them on at once, or when the integration runs if the wake had to [turn the plug on](#wake-turns-a-plug-on). For a device that is [only marked](#only-mark-it), or [marked only](how-it-works.md#marked-only) because of its integration, they come back the moment it is on duty.
- **An automation in the rules of two devices** stays off until both devices are back.
- **Nothing is switched off** by a rule that is [on trial](#try-a-rule-first), while a rule still [waits](#wait-before-unloading), or while Off Duty is [paused](pause.md). A pause also switches on again what was off. *Set off* and [holiday mode](holiday-mode.md) switch them off like the rule does.
- **When you change things**: taking an automation out of the rule, stopping to watch the device, or changing it to *must stay on* switches on again what Off Duty had switched off for it. Adding one while the device is off duty switches it off at once. Disabling or removing Off Duty switches them all on again. Stopping Home Assistant does not.
- **An automation you deleted**, or gave another entity id, is forgotten quietly. The editor shows it as *Not in Home Assistant any more* until you take the tick away.
- **If switching on again fails**, the [log](the-panel.md#log) says *Automation not switched*, and Off Duty tries again every 15 seconds until it works.

While they are off, the device's row on the Overview ends with *2 automations switched off*, the log has *Automations switched off* and later *Automations switched on again* with their names, and the attribute `automations_off` of `binary_sensor.off_duty_<device>` lists them.

For example, a 3D printer on a smart plug with the rule *Its plug is off* and the automation *Printer: tell me when a print is done* ticked. You switch the plug off in the evening: the printer goes off duty, its integration is unloaded and the automation is switched off. *Workshop: lights on at motion* was ticked too, but you had switched it off yourself last week: Off Duty leaves it alone. Next morning the plug goes on, the integration is set up after the boot delay, and the first automation is switched on again. The second one stays off, as you left it.

Saving is refused for an automation that is not in Home Assistant, or that is disabled there. Automations are not for a device that must stay on, and they are [not copied](#one-rule-for-several-devices) to other devices. In a [rule for a label or a room](#a-rule-for-a-label-or-a-room) each device of it holds them off, so they come back when the last one is back. Under *Settings > Devices & services > Off Duty > Configure*, the field **While it is off duty, also switch off** does the same.

## Scripts before and after

Some things belong to a device that goes to sleep or wakes up: park the print head, put the light in the workshop on, set the input of the receiver again. Under *More options* in the editor a rule can start one script for each:

- **Before it goes off duty, run** starts a script when the device goes off duty, before its integration is unloaded. The script can still use the entities of the device.
- **When it is back, run** starts a script once the device is really back: its integration runs, and the device answers. If its entities still read `unavailable` 60 seconds after its integration was set up, the script runs all the same.

You choose from the [scripts](https://www.home-assistant.io/docs/scripts/) you have in Home Assistant, and from nothing else. Off Duty only starts the script and hands it no data, so write one script for each device if they must do different things. The two fields are not there when you have no scripts.

For example, a 3D printer with the rule *Between two times of day*, 23:00 to 07:00, and the script *Printer: park and cool down* before. At 23:00 the printer goes off duty, the script moves the head aside, and 4 seconds later, when it is done, the integration is unloaded. At 07:00 the rule ends, the integration is set up after the boot delay, and as soon as the printer answers, *Workshop: morning light* runs.

### At most 10 seconds before

The integration stays loaded until the script before is done, for **at most 10 seconds**. A script that takes longer is **not stopped**: it goes on by itself, but the integration is unloaded meanwhile, so from then on the entities of the device read `unavailable` and its actions fail. Put what needs the device first in the script, and long waits last. Other devices do not wait: their integrations are unloaded and set up as always.

When the **plug of the device** is what goes off (the rule *Its plug is off*), the device has no power any more when the script starts. Such a script can still do something with other things in the house, but not with the device. To do something with the device first, let the script or an automation switch the plug off at its end.

### Once for each time

Each script runs once each time the device goes off duty and comes back, whatever the reason is: its rule, *Set off*, *Wake*, or a [holiday](holiday-mode.md) that starts or ends. It does **not** run again:

- after a restart of Home Assistant, a reload of Off Duty, or when you save the rule while the device is off duty;
- when an integration that was still unloaded has to be unloaded once more, or needs [more tries to start](how-it-works.md#if-the-integration-does-not-start): the script after waits for the try that works;
- when the integration [starts early](#start-early): the script after runs when the rule really ends;
- for a [pause](pause.md) and its end. A pause is about Off Duty, not about the device. If the rule ended during the pause, the device is back, and the script after runs then.

When things go differently:

- **The device goes off duty again before it was back**, for example during the boot delay. It never came back, so neither script runs for that. The script after runs when it does come back.
- **The rule ends while the script before runs.** The script goes on, and the integration stays loaded. The script after runs too, because the script before did.
- **The integration does not start.** The script after does not run until it does.
- **Home Assistant stops in the middle of a script.** The script is not started again.
- **[Try it first](#try-a-rule-first)**: a rule on trial starts nothing. *Set off* and a holiday are real for such a device, so then the scripts run.
- **You delete the rule**, or disable Off Duty, while the device is off duty. The script after does not run.
- **Devices that share an integration** each start their own scripts. The integration waits for all scripts before, 10 seconds at most for each.
- **A device that is only marked** starts both scripts too, when it goes off duty and when it is back.

### Who can start them

!!! warning "Everybody who can wake the device can start its scripts"
    Only an administrator chooses the scripts. But a wake brings the device back, and that starts the script after, whoever pressed *Wake*: in the panel, with the action, the Wake button, the [dashboard card](dashboard-card.md) or by [voice](voice.md). By default everybody who is logged in can also set a device off duty, which starts the script before. The script then runs without a user, so Home Assistant does not check whether that person may control what the script controls. Do not choose a script that opens a lock, switches a heater on, or does anything else that others may not start. See [Who may control it](the-panel.md#who-may-control-it).

An [import](the-panel.md#rules-as-a-file) never sets such a script by itself: a rule in a file that names one is not ticked, and says which script it would run.

### When a script does not run

The log says *Script started* with its name and why, and Home Assistant shows in *Activity* that Off Duty started it. If the script is gone, unavailable, or its action ends with an error, the log has one line *Script failed*, and everything else goes on as if there were no script. It is not tried again.

A script that was deleted or disabled also puts the device under **Needs attention**, with a Repairs issue, as [an entity of the rule](#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable) does. The rule itself goes on working. A script you give another entity ID is followed. *Turned off* does not exist for a script in Home Assistant: `off` only means that it is not running now.

If a script still runs when Off Duty starts it again, the script's own *mode* decides what happens, as always in Home Assistant.

These two are for one device: not for a device that must stay on, not for a [rule for a label or a room](#a-rule-for-a-label-or-a-room), and [not copied](#one-rule-for-several-devices) to other devices. To do more than start a script, use the [triggers](actions-and-events.md#triggers-and-conditions) of Off Duty in an automation.

## Stop an app too

Some [apps](https://www.home-assistant.io/apps/) of Home Assistant (add-ons, as they were called before) are only of use while one device is on: a server for the printer, a slicer, a small program that talks to one machine. Under *More options* in the editor, **Also stop an app** stops one app while the device is off duty. That gives its memory and its processor time back.

This is only there when Home Assistant has apps: with Home Assistant OS, or another installation with the Supervisor. The field appears when there is at least one app that can be stopped.

1. The device goes off duty. A [script before](#scripts-before-and-after) runs, and the integration is unloaded.
2. The app is stopped.
3. The rule ends, or somebody wakes the device. The app is started first.
4. When the app has started, the [boot delay](how-it-works.md#coming-back) is over, and the devices this one [starts after](how-it-works.md#one-device-after-another) are back, the integration is set up.

The integration waits **at most 90 seconds** for the app. It is set up anyway after that, or when the app cannot be started. *Started* is what the Supervisor says: a program that needs longer until it answers may need a longer boot delay.

It goes the same way whatever takes the device off duty and brings it back: its rule, *Set off*, *Wake*, a [pause](pause.md), a [mode](modes.md) or a [holiday](holiday-mode.md). A rule that is only [being tried](#try-a-rule-first) stops nothing. For a device that is [only marked](#only-mark-it) the app is stopped as well, while its integration stays loaded.

**Several rules can name the same app.** It is stopped when all of their devices are off duty, and started when the first one is back.

### Which apps it never stops

Stopping the wrong app can take down half a house. So Off Duty asks the Supervisor about every app, when you choose one and again each time before it stops one. It does not offer or stop:

- the official apps, such as Mosquitto broker, File editor, Samba share, and Terminal & SSH;
- apps that start before Home Assistant, that the system manages, or that offer something to integrations by themselves, such as a broker or a database;
- apps that need or offer MQTT, that may use a serial port or the pins of the machine, or that have more rights than an ordinary app, such as access to Home Assistant, to Docker or to the whole machine;
- apps on the ports 80 and 443, and apps whose name says what they are for: Zigbee, Z-Wave, a database, a proxy, a VPN, DNS, a backup, an editor;
- an app that an integration needs: one whose settings have the name or the address of the app in them. The integrations that are unloaded together with the app do not count;
- an app that is named in the settings of another app;
- an app with a device that must stay on, and an app whose own entities a rule reads.

When the Supervisor does not answer, or says something Off Duty does not understand, nothing is stopped.

!!! warning "What Off Duty cannot see"
    It does not know who opens an app **in a browser**, which programs on **other machines** use it, and what is set up for it **in YAML**: a REST sensor, a command, an automation. It does not see either what an integration found by itself and keeps nowhere. Think of those before you choose an app. If something else in the house uses it, leave it running.

If an app that you chose is needed by something later, it is not stopped any more. The [log](the-panel.md#log) says *App not stopped* with the reason, and the editor says so under the field.

### It always starts again

An app that stays stopped is worse than one that goes on running. Off Duty writes down that it is going to stop an app before it does so, and starts it again:

- when one of its devices is back;
- when you take the app out of the rule, delete the rule or remove the device;
- when you disable or remove Off Duty;
- after a restart of Home Assistant, if one of these happened meanwhile.

If the start fails, the log says *App did not respond* once. Off Duty tries again after 1, 5, 15 and 60 minutes, and then every hour. A stop that fails is not tried again until the next time off duty: the app goes on running.

**What you do yourself goes first.** An app that was stopped already when the device went off duty stays stopped afterwards. If you start the app while the device is off duty, it keeps running until the next time.

!!! warning "Remove Off Duty before you delete its files"
    When its files are gone, nobody starts the app again. [Remove or disable Off Duty](installation.md#removing-it) in Home Assistant first, or start the app yourself.

### Watchdog, Start on boot and updates

Off Duty does not change the settings of an app.

- **Watchdog**, the setting that starts an app again when it crashes, leaves an app alone that was stopped on request. So it does not work against Off Duty.
- **Start on boot** starts the app when the whole machine starts, also while its device is off duty. That counts as started by you: the app runs until the next time off duty. A restart of Home Assistant alone does not start it. Off Duty never turns this setting off, because then the app would stay stopped if Off Duty were gone.
- **An update** of the app, or of the device, is not interrupted. The app is stopped or started when it is done.
- **An automation of yours** that starts the app when it is stopped does work against Off Duty. Off Duty does not stop it again.

### Who can stop and start it

Only an administrator chooses the app. But as with a script, everybody who can wake the device starts the app that way, and everybody who can set it off duty stops it. See [Who may control it](the-panel.md#who-may-control-it). An [import](the-panel.md#rules-as-a-file) never sets it by itself: a rule in a file that names an app is not ticked, and says which one it would stop.

This is for one device: not for a device that must stay on, not for a [rule for a label or a room](#a-rule-for-a-label-or-a-room), and [not copied](#one-rule-for-several-devices) to other devices. A device with an app has no [minute at night](#a-minute-at-night-for-its-login-and-its-updates) while the app is stopped, because its integration would find nothing there.

To stop more than one app, or an app that is not in the list, use the [triggers](actions-and-events.md#triggers-and-conditions) of Off Duty in an automation with the actions `hassio.app_stop` and `hassio.app_start`. Then you decide yourself what is safe, and you have to start the app again yourself.

!!! note "After going back to an older version"
    Off Duty 1.0.1 and older stop and start no app, and go by the rest of the rule as before. Take the app out of the rule before you go back, so that it runs.

## Remind me to charge its battery

A battery that lies empty for months may not survive it: the one of the robot mower in the shed, or of the e-bike in winter. Under *More options* in the editor, **Remind me to charge its battery** takes a number of days, 7 to 365. Leave it empty for no reminder.

With 90 days, and a mower that went off duty on 1 November, the reminder comes at the end of January, at 10:00:

- a notification to [where alerts go](alerts-and-notifications.md#a-battery-to-charge): *Charge the battery of Robot mower. Robot mower: off duty for 90 days.*;
- a line in orange under **Needs attention** in the Overview, with the button **Done**. Press it when you charged the battery. The line goes, and the days are counted again from 0.

If nobody presses *Done*, the line stays, and the notification comes again after as many days.

**Off Duty does not know how full the battery is.** A device that is off does not say. Off Duty only counts days, so choose the number by what the maker of the device or its battery says about storing it.

### What is counted

The time the device is **off duty**, whatever the reason: its rule, *Set off* or a [holiday](holiday-mode.md). The count goes on while Off Duty is [paused](pause.md), and over a reload or a restart: the time Home Assistant itself was off is counted too.

A short time on duty in between **stops the count and does not start it again**. You wake the mower for an hour to look at a setting: that charges nothing, and the days before it still count. Once it was on duty for **24 hours in all** since the count began, the device is in use, and the count starts again from 0. A reminder that is there then goes by itself. So a device that is off every night never gets one.

The time between *on duty* and really back, when its integration is not set up yet or the device does not answer, counts as neither.

### Good to know

- You can turn it on for a device that is off duty already. It counts from the day the device went off duty, so the first reminder can come at the next 10:00.
- When you change the number of days, or anything else in the rule, the count goes on. The editor says how far it is: *Counted so far: 40 days*.
- A rule [on trial](#try-a-rule-first) keeps its device on duty, so nothing is counted.
- It is not for a device that [must stay on](must-stay-on.md). For those there is a [warning about a low battery](must-stay-on.md#low-battery-and-gone-quiet).
- The rule of [a label or a room](#a-rule-for-a-label-or-a-room) can have it. Each device has its own count and its own *Done*.
- The timeline and the [calendar](entities.md#the-calendar) do not show when a reminder comes. The Log has *Charge reminder* when it comes and *Charge reminder over* when it ends.

## Remind me to run it

Some things suffer from standing still. The ink of a printer dries, a pump gets stuck, water in a dehumidifier goes bad. Under *More options* in the editor, **Remind me to run it** takes a number of days, 7 to 365. Leave it empty for no reminder. Once there are days, **What to do** is a field for your own words, at most 100 characters: *print a page so the ink does not dry*.

With 45 days, and a photo printer that went off duty on 2 November, the reminder comes in the middle of December, at 10:00:

- a notification to [where alerts go](alerts-and-notifications.md#a-battery-to-charge): *Time to run Photo printer. Photo printer: off duty for 45 days.*;
- a line in orange under **Needs attention** in the Overview, with the button **Done**: *Time to run it · off duty for 45 days · print a page so the ink does not dry*. Press it when it has run. The line goes, and the days are counted again from 0.

**Off Duty only reminds you.** It never turns the device on for this, and never wakes it. It also does not know whether the device ran: only *Done* says so.

The days are [counted in the same way](#what-is-counted) as those for the battery, and what is [good to know](#good-to-know) about that reminder holds here too. The two are apart: a rule can have both, each with its own days and its own *Done*. When both are due on one day, they come in one notification. The Log has *Reminder to run it* when it comes and *Reminder to run it over* when it ends.

**Only administrators see what to do**, in the Overview, on the page of the device and in the editor. It is not in the notification, because that can go to a phone or a screen that others look at. It is [as private as a note](#a-note-and-where-the-device-is-kept). Like the note it is in a [file of rules](the-panel.md#rules-as-a-file), so read that file before you post it.

!!! note "After going back to an older version"
    Off Duty 1.0.1 and older leave this reminder out, and go by the rest of the rule as before.

## A minute at night, for its login and its updates

An integration that is unloaded all winter does nothing at all. Two things can go wrong in that time: a login that expires because nobody uses it, and an update nobody hears of. Under *More options* in the editor are two settings for that. Both are off until you choose them, and both do the same: **the integration runs for a minute at night, while the device stays off duty.**

| Setting | When | What for |
| --- | --- | --- |
| **Keep its login alive** | After so many days, 7 to 60, in which the integration did not run | Many cloud services forget a login that is not used for some weeks. Using it for a minute renews it. A login that has expired is found now, and not on the first warm day |
| **Look for updates** | Once a month | The row of the device in the Overview says which version waited and on which day that was: *update waiting, as of Mon 7 Dec: 2.1.0*. Off Duty only reads that. It never installs anything |

### What happens in that minute

Between 02:00 and 05:00 Off Duty loads the integration, waits for a minute, notes what it found and unloads it again. One integration at a time, and only while nothing else is going on. For Off Duty the device is off duty all the while: no event, no alert, no script, and nothing changes in the figures or the reminders.

The [Log](the-panel.md#log) has a line for each time: *Login kept alive*, *Looked for updates*, *Login expired* or *Short start failed*. After a short start that failed there is another one the next night, then after 2 days, after 4, and after that every 7.

!!! warning "Its entities say something for that minute"
    The entities of the device are not `unavailable` then, so an automation of yours that looks at one of them can start at night. If that is a problem, let Off Duty [switch the automation off](#switch-automations-off-too) while the device is off duty.

### When the login has expired

You get one message, at 10:00 in the morning: [*Robot mower asks to sign in again*](alerts-and-notifications.md#a-login-that-has-expired). The device is under **Needs attention** until somebody signed in. There are no more short starts until then: each of them would be one more login with a password that is wrong.

### When there is no such minute

- **Not every device of the integration asks for it.** An integration is loaded as a whole, so each of its devices needs one of the two settings. A device without a rule that is [included](#include-all-devices-of-an-integration) goes along. The editor names the devices it waits for.
- **The device has no power.** With a plug that is off, an address that does not answer, an [access point that is down](#while-its-access-point-is-down) or a switch that a wake turns on, nothing could answer. Then the settings are not in the editor. The login is, for an integration that works through the cloud: that can sign in without the device.
- **Nothing tells of updates.** *Look for updates* is only there for a device with an update entity in use.
- **Another rule or a setting of Off Duty uses an entity of that integration.** For a minute it would get another answer, and could send another device back on duty at night.
- **The integration ran not long ago.** The days count from when it last ran, whatever the reason was. If you restart Home Assistant every week, its integrations run each time, and there is no need for more.
- **Its rule [stopped an app](#stop-an-app-too).** The app stays stopped at night, and the integration may need it.
- Not while Off Duty is [paused](pause.md), nor right before the rule ends, nor for a rule [on trial](#try-a-rule-first).

If somebody [wakes](#set-off-and-wake) the device in that very minute, its integration stays loaded. After a restart of Home Assistant or of Off Duty in the middle, everything is as it was, and nothing is repeated that night.

!!! note "After going back to an older version"
    Off Duty 1.0.1 and older leave these two out, and go by the rest of the rule as before.

## A season checklist

A pool pump that is put away for the winter has to be drained first, and filled again in spring. Under *More options* in the editor, **Put on a to-do list** takes one of the [to-do lists](https://www.home-assistant.io/integrations/todo/) in Home Assistant. Once there is one, two fields are for your own words, one item on each line:

- **When it goes off duty**: *Drain the pump*, *Close the tap in the cellar*, *Carry it into the shed*.
- **When it is back**: *Fill the pump*, *Clean the filter*.

Off Duty puts them on that list, each with the name of the device in front: *Pool pump: Drain the pump*. You tick them off there, or in the app the list comes from. Each field takes at most 10 lines of 100 characters. The choice is not there when you have no to-do list that items can be added to: the integration [Local to-do](https://www.home-assistant.io/integrations/local_todo/) makes one that stays in Home Assistant.

### Only for a time that lasts

The lists are for a season, not for every night. They come when the device is off duty for **10 days or more**:

| | When the first list comes |
| --- | --- |
| The rule or a date says that it lasts, such as with dates or a calendar, *Set off* until a date, or [lent out](#lent-out) until a day | 5 minutes after the device went off duty |
| Nobody can know that ahead, such as with a plug, a person or a template | When it has been off duty for 10 days |

The second list comes 5 minutes after the device is on duty again, if the time before it lasted 10 days or the first list was put on the to-do list. It does not wait until the device answers, because that may take what the list says.

- **Somebody looks at the device in between.** A [wake](#set-off-and-wake) or an [exception](#exceptions) is no return at first: when the device goes off duty again within 24 hours, the season goes on and neither list comes again.
- **A plug that is moved for a moment** does not start the 10 days again.
- **A restart, a reload of Off Duty and a [pause](pause.md)** change nothing.
- **[Try it first](#try-a-rule-first)**: a rule on trial puts nothing on a list.
- **You add a list while the device is off duty already.** The first list does not come any more this time, the second does.
- **You delete the rule** while the device is off duty. The second list does not come.

The day such a season ends can be known too. Then Off Duty [looks ahead](alerts-and-notifications.md#before-a-device-comes-back) some days before, with or without a checklist, and tells you when something will be in the way.

### Never twice

Each list comes once for each season. Off Duty writes down that it is done before the first item goes on the list, so a crash in that moment can cost items, and never doubles them. An item that is **still open** from last year is not added again. The Log has *Checklist added* with how many items there were, and how many were still on the list.

When the to-do list is unavailable, Off Duty tries for 24 hours. When it was deleted or disabled, or refuses an item, the Log has one line *Checklist failed*, and it is not tried again. A list that was deleted or disabled also puts the device under **Needs attention**, as [an entity of the rule](#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable) does. The rule itself goes on working. A list you give another entity ID is followed.

### Who can read it

!!! warning "Everybody who can open the to-do list can read the items"
    So can the service that keeps the list, when it is one on the internet, and anything in Home Assistant that listens to actions. Off Duty itself shows the lines to administrators only. They are [as private as a note](#a-note-and-where-the-device-is-kept): not in the Log, a reason, an alert, the diagnostics file, or what somebody sees who only looks. Do not write a code or a place there that others must not know.

Like the note, they are in a [file of rules](the-panel.md#rules-as-a-file), so read that file before you post it. An import never sets them by itself: a rule in a file that would put items on a list is not ticked, and says which list.

Only an administrator chooses the list and writes the lines. But everybody who can set the device off duty until a date can have them put on the list that way. See [Who may control it](the-panel.md#who-may-control-it).

This is for one device: not for a device that must stay on, not for a [rule for a label or a room](#a-rule-for-a-label-or-a-room), and [not copied](#one-rule-for-several-devices) to other devices. A list that belongs to the integration of the device itself cannot be chosen: it is gone when that is unloaded.

!!! note "After going back to an older version"
    Off Duty 1.0.1 and older leave the checklist out, and go by the rest of the rule as before.

## Include all devices of an integration

Some integrations make several devices for one thing. A Bambu Lab printer, for example, has a device for the printer, one for each AMS and one for the external spool. Off Duty unloads an integration only while all its devices are off duty.

Turn on **Include all devices of this integration** in the printer's rule, and the devices without a rule of their own follow it. The switch is only there when the integration has more devices. It counts for one entry of the integration: a second printer with its own entry is not included.

A device with a rule of its own keeps that rule. One that must stay on keeps the integration loaded.

## What is known about a device

Of some devices it is written down how they behave: by the maker, or in the documentation or the code of their integration. Off Duty comes with a short list of those. When you open the rule of such a device, the editor says what is known, names the source with a link, and has a button that fills in the field:

- **How long it can take to start**, as a boot delay. For now this is for the FRITZ!Repeater 1200 AX and 3000. Only offered when it is longer than the boot delay you have, and not when Off Duty has [timed a start](how-it-works.md#how-long-a-device-needs) of this device: what was measured in your house goes first.
- **Its devices are parts of one thing**, for [Include all devices of this integration](#include-all-devices-of-an-integration). Such as a Bambu Lab printer with its AMS, a Synology NAS with its disks, a Yamaha MusicCast, Anthem, Arcam or Lyngdorf receiver with its zones, and a ToGrill thermometer with its probes. The hint names the devices that would follow, because the whole integration is then unloaded. It is only on the printer or the receiver itself, not on its parts, and never where one of the other devices must stay on.
- **It can leave the network when it is off**, for the rule [It does not answer on the network](#it-does-not-answer-on-the-network). For Arcam receivers in standby, and Enigma2 receivers in deep standby. Only for a device without a rule, whose address Home Assistant knows, and as long as you have not chosen anything else. Some Arcam models can keep their network on, and Enigma2 has an option for deep standby, so check that it fits yours.

**A hint never changes a field by itself, and nothing is saved until you press Save.** The list comes with Off Duty: nothing is loaded from the internet, and nothing about your devices is sent anywhere. The link only opens when you press it.

Do you know another one, with a page that says so? The [list is easy to add to](https://github.com/tempus2016/off-duty/blob/main/CONTRIBUTING.md#known-devices).

## One rule for several devices

Devices from different integrations often follow the same rule, such as everything in a holiday home that is off from October to May. Enter it once:

1. Open one of the devices, or add it with **Add a device**, and set its rule.
2. Open **Use this rule for other devices too** at the bottom of the editor.
3. Tick the other devices, from any integration, and choose **Save**.

Each device gets its own copy. If you change the rule of one device later, the others keep theirs until you save it for them again in the same way. For one rule that you change in one place, and that new devices get by themselves, use [a rule for a label or a room](#a-rule-for-a-label-or-a-room).

- The copies use the same plug or entity. That fits devices that share a plug, or a rule that looks at `person.sam`. For devices with a plug of their own, give each its own rule.
- The **boot delay** and **Include all devices of this integration** are not copied. A device that is watched already keeps its own.
- [Wait before unloading](#wait-before-unloading) is copied: it is part of when the device is off duty.
- [Try it first](#try-a-rule-first) is copied: the other devices start on trial too, until the same day.
- [Only mark it](#only-mark-it) is copied. A device that is only marked now stays so, also when the rule you copy does not have it turned on: a copy never starts to unload an integration you wanted left alone.
- *If it does not start*, the [number of tries](how-it-works.md#if-the-integration-does-not-start), is copied too.
- The [automations to switch off](#switch-automations-off-too) are not copied: they are about this device. A device that has some in its own rule keeps them. The same goes for its [scripts](#scripts-before-and-after), for the [app it stops](#stop-an-app-too), for its [checklist](#a-season-checklist), for the [switch a wake turns on](#wake-turns-a-plug-on), for [waking it over the network](#wake-it-over-the-network), for the devices it [starts after](how-it-works.md#one-device-after-another), for [Start early](#start-early), for [Ready when it answers](how-it-works.md#ready-when-it-answers), for a boot delay that [gets longer by itself](how-it-works.md#a-boot-delay-that-gets-longer-by-itself), for the reminders to [charge its battery](#remind-me-to-charge-its-battery) and to [run it](#remind-me-to-run-it), for the [minute at night](#a-minute-at-night-for-its-login-and-its-updates), and for [where the device is kept](#a-note-and-where-the-device-is-kept).
- The [note](#a-note-and-where-the-device-is-kept) is copied, because it says why the rule is there. A device that has a note already keeps its own.
- A device that has a rule already shows it in the list. Ticking the device replaces that rule.
- Devices that must stay on are not in the list. Change their rule in their own editor first.
- With a rule that [follows another device](#when-another-device-is-off-duty), that device is not in the list, and neither is one it follows: a device cannot follow itself. The same goes for the [access point](#while-its-access-point-is-down) a rule waits for.

If one of the devices cannot use the rule, for example because the entity belongs to its own integration, nothing is saved and the message names the device.

Is it one device that Home Assistant has through two integrations? Then turn on **Cover it in … too** in its editor: [the same device twice](suggestions.md#the-same-device-twice).

## A rule for a label or a room

Give a label or a room a rule, and every device with that label, or in that room, gets it. A device that gets the label later joins on its own, and so does a device you move to the room. There is one rule to change, and nothing to copy.

1. Give the devices a label in Home Assistant, for example *Seasonal*, or put them in a room.
2. In the panel, choose **Add a device** and then **Rule for a label or room**.
3. Choose the label or the room, set the rule and choose **Save**.

Do several devices there have the same rule already? With 4 or more, the Overview [suggests one rule for all of them](suggestions.md#one-rule-instead-of-many), and does these steps for you.

The editor lists the devices that get the rule. The Overview then has a card *Rules for labels and rooms*, and each of those devices says where its rule is from, such as *from label Seasonal*. Those devices are watched like any other: each has its `binary_sensor.off_duty_<device>`, and *Set off*, *Wake* and [holiday mode](holiday-mode.md) work for them.

### Which rule a device gets

1. Its own rule, always. So one device of a label can be an exception, or be one that [must stay on](must-stay-on.md).
2. Otherwise the rule of a label it has. With two such labels: the one whose rule was made first.
3. Otherwise the rule of the room it is in.

To make an exception, tap the device, press **Change rule** and choose **Give it its own rule**. *Stop watching* on that device later deletes its own rule, and the device gets the rule of its label or room again. The editor of a label or a room also lists the devices that are left out, and why.

Only devices count: the label of an entity, or of a room, does nothing. Off Duty's own device, services and disabled devices are never included.

### What such a rule can be

Every condition, [more than one](#more-than-one-condition), and [exceptions](#exceptions). Not these, which you choose for one device on purpose:

- **Must stay on**, **by hand** and **with a switch**. Give such a device a rule of its own.
- **Include all devices of this integration.** An integration is unloaded only while all its devices are off duty, so label each of them, or give one of them its own rule with that switch turned on.
- **[Waking turns this on first](#wake-turns-a-plug-on)**, also [for an event](#wake-it-for-an-event). Each device has its own plug.
- **[Scripts before and after](#scripts-before-and-after).** Each device has its own.
- **[Also stop an app](#stop-an-app-too).** An app belongs to one device, and not to every device that gets a label.
- **[A season checklist](#a-season-checklist).** What to do with a pump is not what to do with a mower.
- **[Start early](#start-early).** Each device needs its own time.
- **[Ready when it answers](how-it-works.md#ready-when-it-answers).** Each device has its own address.
- **[Start after](how-it-works.md#one-device-after-another).** Its devices would have to wait for each other.
- **[Make it longer by itself](how-it-works.md#a-boot-delay-that-gets-longer-by-itself).** Each device needs its own time.
- **[Keep its login alive and Look for updates](#a-minute-at-night-for-its-login-and-its-updates).** You choose that for each device of an integration.
- **[Where it is kept](#a-note-and-where-the-device-is-kept).** Each device has its own place. A note is fine, and so are [Remind me to charge its battery](#remind-me-to-charge-its-battery) and [Remind me to run it](#remind-me-to-run-it): each device has its own count. [Wake it over the network](#wake-it-over-the-network) is fine too: each device has its own network card.

The **boot delay**, [Wait before unloading](#wait-before-unloading) and *If it does not start* under *More options* are one setting for all its devices, and so are [Try it first](#try-a-rule-first), [Only mark it](#only-mark-it) and the [automations to switch off](#switch-automations-off-too). Each device counts its own wait. Hubs such as Zigbee2MQTT are [marked only](how-it-works.md#marked-only), as ever.

The rule must work for every device it is for. If it reads an entity of one device's own integration, saving is refused and the message names that device. A device that joins later is not asked first: if the rule cannot work for it, the device stays on duty, and the Overview says that the rule of its label or room does not work for it. The same goes for a rule that [follows another device](#when-another-device-is-off-duty), when that device gets the label itself.

### When devices come and go

Off Duty follows Home Assistant's device list, with no restart. A device that joins gets its entities, and the [log](the-panel.md#log) says *Rule added · It got the label Seasonal*. A device that leaves is not watched any more: its integration is set up again if it was unloaded, and its Off Duty entities are removed.

If you delete the label or the room in Home Assistant, its rule stays, and matches nothing. The card shows *Label was deleted* with **Remove**.

**Delete rule** in the editor of a label or a room stops watching all its devices. A device with a rule of its own keeps it. For 10 seconds you can [undo it](the-panel.md#undo-after-deleting-a-rule): the rule comes back in its place, and its devices carry on as they were.

!!! note "Home Assistant's own settings"
    The steps under *Settings > Devices & services > Off Duty > Configure* do not show or change the rules for labels and rooms. They leave them as they are.

## A note, and where the device is kept

Why does this rule exist? And in which box is that thing? Under *More options* in the editor are two fields for your own words. Off Duty never acts on them.

- **Note** is for the reason behind a rule, or anything else worth remembering: *the timer of the fence stops the Wi-Fi at night*. At most 500 characters. The first two lines are on the device's row in the Overview, and the editor has all of it. A device that [must stay on](must-stay-on.md) can have one too, and so can the rule of [a label or a room](#a-rule-for-a-label-or-a-room), where it is shown on the row of that rule.
- **Where it is kept** is for a device that is packed away, such as the Christmas lights: *loft, blue box*. At most 100 characters. The row says *Kept in: loft, blue box* while the device is off duty, and nothing while it is on duty. It is not for a device that must stay on, and not for a label or a room: each device has its own place.

The [search](the-panel.md#search-and-filter) finds both, as far as the Overview shows them. You can print the place on [a label with a QR code](the-panel.md#a-label-with-a-qr-code).

**Only administrators see them**, in the panel and nowhere else, unless you tick the place for a label. They are not in the log, a reason, the name of an integration, the calendar, a notification, an entity or the dashboard card, voice does not say them, and the [diagnostics](troubleshooting.md) only tell that a rule has them. Somebody who [can look](the-panel.md#who-sees-the-panel) does not get them.

| When you | The note | Where it is kept |
| --- | --- | --- |
| Use the rule [for other devices too](#one-rule-for-several-devices) | Goes along, unless the other device has a note of its own | Stays with this device |
| [Export](the-panel.md#rules-as-a-file) your rules | Is in the file, so read it before you post it | Is not in the file |
| Import a rule over this one | Becomes the one of the file, or goes when the file has none | Stays, unless the device must stay on from then |
| Change the rule under *Configure* | Is in the form, to keep or change | The same |
| Use an [earlier rule](the-panel.md#earlier-rules) again | Is the one of that time | The same |
| Delete the rule and choose *Undo* | Comes back | Comes back |

Writing a note changes nothing about the device: a wait goes on, and a device you woke stays awake.

## Set off and Wake

You can overrule any rule, from the panel or with an [action](actions-and-events.md):

- **Set off** puts a device off duty on top of its rule: until you wake it, until a date (that day included), until it is seen again, or because it is [lent out](#lent-out).
- **Set off**, *Later, once* plans that ahead, [from one moment to another](#off-duty-once).
- **Wake** puts it back on duty now, without the boot delay. It lasts until the device's rule next changes. After that, the rule decides again. If you like, it [turns the plug on first](#wake-turns-a-plug-on) or [starts the device over the network](#wake-it-over-the-network).

### Off duty once, from one moment to another { #off-duty-once }

For a time you know ahead that is not in any rule: the garden lights during a party, a printer while the room is painted. Choose **Set off** on the device, then **Later, once**, and fill in from when to when. For a device that is off duty now, or to see what is planned, open its rule and press **Plan…** under *More options*. An automation can do it with [`off_duty.plan`](actions-and-events.md#off_dutyplan).

The device goes off duty at the first moment, whatever its rule says, and its rule decides again at the second. Then the planned time deletes itself. It works with every kind of rule, also one [on trial](#try-a-rule-first), but not for a device that must stay on.

- **The times are those of Home Assistant**, also when your phone is in another time zone. When the clocks change in between, the end is still at the time you typed.
- **Up to 5 for each device**, which may touch but not overlap. The end can be 2 years ahead at most. A time that has passed is refused.
- **Taking it back.** The planned times are listed in the same question, each with *Remove*. One that is going on ends at once.
- **You see it coming** on the row of the device, under *What happens next* in the editor, under [Why is it on duty?](the-panel.md#why-is-it-on-duty) and in [the calendar](entities.md#the-calendar).

When it meets something else:

| Meanwhile | What happens |
| --- | --- |
| You **wake** the device, until its rule next changes | The planned time that is going on ends for good. What is planned for later stays |
| You wake it **for a while** | That only pauses it. What is left of it goes on afterwards |
| It begins while the device is awake | A wake without an end is over. A wake for a while lasts as long as you said, and what is left follows |
| It is also **set off by hand**, [lent out](#lent-out) or on [holiday](holiday-mode.md) | It stays off duty until the last of them is over. Neither one ends or changes the other |
| Its **rule** says off duty too | The same: nothing starts in between |
| An **exception** of its rule holds | It is off duty all the same |
| Off Duty is [paused](pause.md) | Nothing is unloaded. What is left of it begins when the pause ends |
| Home Assistant is **off** when it begins | What is left of it begins when Home Assistant is back. One that is over by then deletes itself, nothing is started late, and the log says so |
| You change the rule | It stays, unless the device must stay on from then |
| You delete the rule | It goes too, and *Undo* brings it back |

What else a rule does works here as with any other off duty time: [Start early](#start-early) before its end, the [scripts](#scripts-before-and-after), the [automations](#switch-automations-off-too) and the days that count for [charging the battery](#remind-me-to-charge-its-battery) and for [running it](#remind-me-to-run-it). [Wait before unloading](#wait-before-unloading) does not: a planned time begins at once. `off_duty.clear`, and turning the [by-hand switch](entities.md#wake-button-and-switch) off, end one that is going on.

!!! note "After going back to an older version"

    Off Duty 1.0.1 and older do not know planned times. There, the device is left to its rule.

### Wake for a while

*Wake* asks how long:

| Choice | What it does |
| --- | --- |
| **Until its rule next changes** | The wake has no end of its own. This is what *Wake* always did |
| **For a while** | Awake for the minutes you type, 1 to 1440 |
| **Until a time** | Awake until the clock next shows that time. A time that has passed today means tomorrow |

With the last two, the device goes off duty again by itself, if its rule still says so. The Overview counts down: *Woken by hand · off duty again in 24 min*. **Longer** on that line changes the end.

- At the end the rule decides. If it still says off duty, the device goes off duty at once: [Wait before unloading](#wait-before-unloading) does not start again, because the rule held all along. If it does not, the device simply stays on duty.
- If the rule changes before the end, the wake ends then, as any wake does.
- A device you had set off by hand, or that is on [holiday](holiday-mode.md), is off duty again at the end, for the same reason as before. A wake for a while only pauses that. *Until its rule next changes* clears it for good.
- The end survives a restart of Home Assistant. One that passed while Home Assistant was down counts at the start.
- If the device is still off, its integration may show as failed while it is awake. Off Duty raises no *did not come back* alert for a device you woke by hand.
- Waking one device of an integration that several devices share sets up the integration for all of them. At the end it is unloaded again, if all its devices are off duty.

### Lent out

Somebody borrows the projector, and you want to know who has it and when it should be back. Choose **Set off** and then **Lent out**. Type to whom, if you like (at most 50 characters), and the day it should be back.

The device is off duty from now on, like any device you set off by hand. Its row says *Lent to Sam · since Sun, 27 Dec · due back on 10 January*. On that day at 10:00 you get a reminder, and the device is listed under **Needs attention** with two buttons:

- **It is back** ends the loan. The rule of the device decides again: with a plug that is still off, the device stays off duty. The row in the list of devices that are off has this button too, for a device that is back early.
- **Still lent** asks for another day.

**A loan never ends by itself.** That is the difference with *Until a date*:

| | Until a date | Lent out |
| --- | --- | --- |
| On the last day | Nothing | A reminder, once, and a line under **Needs attention** |
| After it | The rule decides again, by itself | It stays off duty until you say that it is back |
| Says who has it | No | Yes, to administrators |

- **Only administrators see the name, and only in the panel.** It is not in the log, a reason, the reminder, the name of an integration, the calendar, an entity, the dashboard card or an exported file, voice does not say it, and the [diagnostics](troubleshooting.md) only tell that the device is lent out. Everybody else reads *Set by hand*. The name is in Home Assistant's own storage, and so in its backups, until the loan ends.
- *Wake* without an end ends the loan too, whoever does it, and so do [`off_duty.clear`](actions-and-events.md#off_dutyclear) and turning off the [switch](entities.md#wake-button-and-switch) of the device. A [wake for a while](#wake-for-a-while) only pauses it.
- [`off_duty.set`](actions-and-events.md#off_dutyset), for example from an automation, changes nothing for a device that is lent out: it is off duty already. A [holiday](holiday-mode.md) leaves it alone as well.
- The loan stays when you change the rule, unless the device must stay on from then. Deleting the rule ends it, and *Undo* brings it back.
- There is no action for it, because every user can read with which data an action is called.
- To lend several devices at once, [select them](the-panel.md#several-devices-at-once) and choose **Set off duty**. In the same way you can choose another day before the first one has come.
- Not for a device that must stay on.

### Wake turns a plug on

A device without power cannot answer, so waking it while its plug is off only gives you an integration that fails. Under *More options* in the editor, **Waking turns this on first** lets a wake turn the plug on for you. It is off until you choose a switch, for one device at a time. The plugs the rule reads come first in the list, but it can be any switch, light or toggle helper.

When somebody wakes the device and that switch is off, Off Duty turns it on, once. The device is on duty at once, and its integration is set up after the **boot delay** instead of straight away, because the device still has to start. **Now** skips the rest of that wait. When the switch is on already, the wake is as ever. The question *Wake* asks in the panel says when it will turn something on.

It never does more than that:

- **It only turns on.** Off Duty never switches the plug off, also not at the end of a [wake for a while](#wake-for-a-while).
- **Only for a wake**, and for [an event in the calendar](#wake-it-for-an-event) if you choose that. Any other rule that ends by itself, a holiday that ends, [`off_duty.clear`](actions-and-events.md#off_dutyclear) and the tries of an integration that did not start switch nothing. A device you only [try a rule on](#try-a-rule-first) is not switched on either.
- **Every wake of that device does it**: *Wake*, *Longer* and *Now* in the panel, the action, the Wake button, the [dashboard card](dashboard-card.md), [voice](voice.md) and the blueprint that wakes a device. Everybody who can wake the device can therefore turn on this switch, and no other one. See [Who may control it](the-panel.md#who-may-control-it). The buttons under an alert on a phone never wake a device, so they never do it.

Good to know:

- **Devices on one plug.** Everything on that plug gets power. Another device whose own rule is *its plug is off* comes back by itself, after its own boot delay. When you wake several devices on one plug in one action, the plug is turned on once.
- **With the rule *its plug is off*** the wake is over as soon as the plug is on, because the rule no longer holds. A wake for 30 minutes then has nothing to go back to: the device stays on duty until its plug is off again.
- **A plug that does not do it.** Off Duty waits 10 seconds at most for the plug to say that it is on. If it is unavailable, gone, or the switching fails, the log says *Could not turn it on* with the reason, and the wake goes on without it.
- A device that [follows](#when-another-device-is-off-duty) the one you wake comes back too, but only the switch of the device you woke is turned on.
- The switch may not belong to the integration that is unloaded. It is not for a device that must stay on, which has [its own way](must-stay-on.md) to be turned on again, not for a rule of a label or a room, and it is not copied to other devices.

### Wake it over the network

A PC, a NAS or a TV that sleeps can be started by a signal over the network, if the device supports it: Wake-on-LAN. Under *More options* in the editor, **Wake it over the network** has Off Duty send that signal. It is off by default. The choice is only there when Home Assistant knows the network card of the device, which it does when the integration of the device tells it.

The signal is sent, three times within two seconds:

- **When the device is woken**: by *Wake* in the panel, the action, the Wake button, the [dashboard card](dashboard-card.md), [voice](voice.md) or an automation. The device then gets its **boot delay** to start, instead of being set up straight away. **Now** skips the rest of that wait.
- **When the device comes back by itself and nothing says that it is on.** That is when a time, a date, sunset or sunrise, a calendar event, somebody coming home or another device it follows ends the rule, when a holiday or a [planned time](#off-duty-once) ends, and when what was set by hand ends. With [Start early](#start-early) it is sent at that earlier moment. The start of an [exception](#exceptions) of one of these kinds counts as well, such as [an event](#wake-it-for-an-event).

Otherwise it is **not** sent when the rule reads a plug, a power value, an entity, a template or the address of the device, also as one of several conditions. When such a rule ends, the device has just been seen coming on. Nor is it sent for a pause, a [rule on trial](#try-a-rule-first), a reload of Off Duty or a restart of Home Assistant.

So with a rule such as *off duty from 23:00 to 07:00*, a sleeping NAS is started every morning at 07:00, and so is a TV. If you only want that when somebody asks for it, leave this off and use a script under [When it is back, run](#scripts-before-and-after) or an automation instead.

Good to know:

- **Nobody can tell whether it arrived.** A device does not answer this signal. The log says *Wake-up signal sent*, which means that it left Home Assistant. If the device does not start, check that Wake-on-LAN is turned on in its own settings. Many devices only listen on a cable, not on Wi-Fi, and some only when they were shut down properly.
- **It stays in your own network.** The signal goes to every network that is turned on for Home Assistant under *Settings > System > Network*, and routers do not pass it on. A device in another network does not hear it. Nor does one when Home Assistant runs in a container without the network of its host.
- **With a plug.** When the wake also has to [turn a plug on](#wake-turns-a-plug-on), the plug goes first. The signal follows 10 seconds later, or after half the boot delay if that is shorter, because a network card without power hears nothing. If the plug could not be turned on, no signal is sent.
- **With [Start after](how-it-works.md#one-device-after-another).** A device that is woken waits for nobody. One that comes back by itself gets the signal at once, and once more when the devices it waited for are back, because the first one may have got lost while the network switch was still starting.
- **If it cannot be sent**, the log says *Wake-up signal not sent* with the reason, and everything goes on without it.
- **The address of the network card is private.** Off Duty reads it from Home Assistant each time, and does not store or show it. It is in no log line, attribute, export or diagnostics file.
- **In a rule for a label or a room** each device gets its own signal. One whose network card Home Assistant does not know gets none, and is woken as without this.
- It is not for a device that must stay on, and it is not copied to other devices.

*Until it is seen again* keeps the integration loaded, because that is how Off Duty sees the device return. It may therefore show as failed in the meantime.

## When an entity of a rule is renamed, deleted or unavailable

A rule remembers the plug, the entity, the person or the calendar it reads by its entity ID.

**Renamed.** When you give such an entity another entity ID in Home Assistant, Off Duty changes the rule to the new ID within a few seconds, as Home Assistant does for its own helpers. Nothing happens to the device: its waits and its state carry on. The log gets a line *Rule updated · switch.office_plug is now switch.printer_plug*. This covers every place a rule keeps an entity ID: the plug or entity of each condition, the person of *While somebody is away*, the calendar, the switch and the values of a device that must stay on, the switch [a wake turns on](#wake-turns-a-plug-on), the [scripts](#scripts-before-and-after) of a rule, the rules of labels and rooms, and the list of [automations to switch off](#switch-automations-off-too). When you rename several entities together, as Home Assistant offers when you rename a device, all of them are followed. The text of a [template](#while-a-template-is-true) is not changed: correct that yourself. A rename while Off Duty is not running (disabled, or Home Assistant is restarting) is not seen, and the old ID then counts as deleted.

**Deleted or disabled.** The entity will never report again. That condition then counts as **not true**, so the device goes back on duty instead of staying unloaded on an answer that can never change. For a deleted entity Off Duty first waits **5 minutes**, or the boot delay of the device when that is longer: an entity can be gone for a moment, when you reload your YAML for example, and until the wait is over the last answer stands. A disabled entity counts at once. In a rule with more conditions the others go on deciding: joined by **and** the rule no longer holds, joined by **or** the other conditions still work on their own. An [exception](#exceptions) that reads such an entity keeps the device on duty.

**Unavailable.** The last answer stands, as described under [How it works](how-it-works.md#when-something-is-unavailable). A sensor of [a room](#while-a-room-is-empty) that is unavailable does the same, unless another one says that somebody is there. After **24 hours** without a break Off Duty points the rule out, because by then the last answer may be far from the truth.

In all three cases the overview lists the device under **Needs attention**, and there is a Repairs issue. See [A rule that cannot work](troubleshooting.md#a-rule-that-cannot-work).

## Entities you cannot choose

- **An entity of the integration that would be unloaded.** Once unloaded, it could never say that the device is back. Choose the plug that powers the device instead.
- **Off Duty's own entities.** The rule could end up waiting for itself.
