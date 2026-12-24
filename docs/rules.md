# Rules

Each watched device has one rule. Tap a device in the panel to change it.

| Rule | Example |
| --- | --- |
| [Its plug is off](#its-plug-is-off) | A printer behind a smart plug |
| [Its plug draws less than](#its-plug-draws-less-than) | A TV in standby on a metering plug |
| [Between two times of day](#between-two-times-of-day) | A desk that is switched off at night |
| [Between two dates, every year](#between-two-dates-every-year) | A garden fountain in winter |
| [While the sun is down](#while-the-sun-is-down) | A solar inverter |
| [When another entity is in a certain state](#when-another-entity-is-in-a-certain-state) | Everything in the guest room without a guest |
| [When another device is off duty](#when-another-device-is-off-duty) | A monitor that is off whenever the PC is |
| [While somebody is away](#while-somebody-is-away) | A games console, or an office printer while nobody is home |
| [During events of a calendar](#during-events-of-a-calendar) | A work laptop during the night shifts of a rota |
| [It does not answer on the network](#it-does-not-answer-on-the-network) | A printer with a fixed address, together with its plug |
| [I decide, by hand or with an automation](#i-decide-by-hand-or-with-an-automation) | Speakers you pack away |
| [Must stay on](must-stay-on.md) | A freezer. This one is never off duty |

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

## Between two dates, every year

Both days are included. A range can run over the new year: 1 November to 31 March.

## While the sun is down

Off duty while `sun.sun` is `below_horizon`: from sunset to sunrise. An inverter often goes to sleep some time after sunset and starts some time after sunrise, so you can move both ends, or use the height of the sun instead.

If you get *did not come back* alerts in the morning, end the rule later, give the device a longer boot delay, or use the power or time rule.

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

You cannot use `unavailable` or `unknown`: while an entity has no usable state, the last answer stands.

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

If you stop watching the other device, remove it from Home Assistant or change it to *Must stay on*, the rule has nothing to follow. The device then goes **back on duty** and stays there, and its integration is set up again. The overview shows *Its rule does not work* under the device, and the log says *Its rule no longer works*. Open the device and choose another device to follow, or another rule.

*Stop watching* warns you when other devices follow the one you are about to remove. With a second condition joined by **or**, that condition still works on its own.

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

If you delete the person, or remove their last device tracker, the rule cannot work. The device then goes **back on duty** and stays there. The overview shows *Its rule does not work* under the device, and the log says *Its rule no longer works*. Open the device and choose another person, or another rule. With a second condition joined by **or**, that condition still works on its own.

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

If you delete or disable the calendar, the rule cannot work. The device then goes **back on duty** and stays there. The overview shows *Its rule does not work* under the device, and the log says *Its rule no longer works*. Open the device and choose another calendar, or another rule. With a second condition joined by **or**, that condition still works on its own.

## It does not answer on the network

Off duty once the device has not answered a ping for a number of minutes. Enter its **address** on your network, such as `192.168.1.40` or `office-printer.local`, and the number of minutes. The default is 2 minutes.

!!! warning "Use it together with a second proof"

    A device that crashed, lost its Wi-Fi or has a loose cable does not answer either. With this rule alone, Off Duty would unload its integration and hide the fault.

    So add a second condition, joined by **And**: [Its plug is off](#its-plug-is-off). The device is then off duty only when its plug is off *and* it does not answer. With its plug on and no answer, it stays on duty, and Home Assistant shows the fault as it should. See [Two conditions](#two-conditions).

    Alone, the rule suits a device you switch off at the wall, where a fault and "off" look the same to you anyway.

How it works:

- Off Duty sends a ping to the address **once a minute**. Devices with the same address share one ping.
- **One answer ends it at once.** The pings go on while the integration is unloaded: that is how Off Duty sees that the device is back. The integration is set up again after the device's boot delay.
- A single lost ping changes nothing: the device has to stay silent for the whole number of minutes, from 1 minute to 24 hours. The wait carries on through a restart of Home Assistant.
- The log and the sensor say *office-printer.local does not answer*.
- The editor shows under the sentence at the top whether the address answers right now.

Some devices sleep and do not answer a ping while they are in fact on, many phones and battery devices for example. Check in the editor that yours answers while it is on.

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

## I decide, by hand or with an automation

Two ways:

- **By hand, in this panel.** The device is only off duty when you choose *Set off*, or when an automation uses [`off_duty.set`](actions-and-events.md#off_dutyset).
- **With a switch for automations.** Off Duty creates `switch.off_duty_<device>`. On means off duty.

## Two conditions

Choose **Add a second condition** to combine two conditions:

- **Or**: off duty when either is true. *Its plug is off* or *it is between 1 November and 31 March*.
- **And**: off duty only when both are true. *Its plug is off* and *nobody is home*.

The second condition can be any of the first seven rules. A device set only by hand, or one that must stay on, has no second condition.

## Include all devices of an integration

Some integrations make several devices for one thing. A Bambu Lab printer, for example, has a device for the printer, one for each AMS and one for the external spool. Off Duty unloads an integration only while all its devices are off duty.

Tick **Include all devices of this integration** in the printer's rule, and the devices without a rule of their own follow it. The box is only there when the integration has more devices. It counts for one entry of the integration: a second printer with its own entry is not included.

A device with a rule of its own keeps that rule. One that must stay on keeps the integration loaded.

## One rule for several devices

Devices from different integrations often follow the same rule, such as everything in a holiday home that is off from October to May. Enter it once:

1. Open one of the devices, or add it with **+**, and set its rule.
2. Open **Use this rule for other devices too** at the bottom of the editor.
3. Tick the other devices, from any integration, and choose **Save**.

Each device gets its own copy. If you change the rule of one device later, the others keep theirs until you save it for them again in the same way.

- The copies use the same plug or entity. That fits devices that share a plug, or a rule that looks at `person.sam`. For devices with a plug of their own, give each its own rule.
- The **boot delay** and **Include all devices of this integration** are not copied. A device that is watched already keeps its own.
- A device that has a rule already shows it in the list. Ticking the device replaces that rule.
- Devices that must stay on are not in the list. Change their rule in their own editor first.
- With a rule that [follows another device](#when-another-device-is-off-duty), that device is not in the list, and neither is one it follows: a device cannot follow itself.

If one of the devices cannot use the rule, for example because the entity belongs to its own integration, nothing is saved and the message names the device.

## Set off and Wake

You can overrule any rule, from the panel or with an [action](actions-and-events.md):

- **Set off** puts a device off duty on top of its rule: until you wake it, until a date (that day included), or until it is seen again.
- **Wake** puts it back on duty now, without the boot delay. It lasts until the device's rule next changes. After that, the rule decides again.

*Until it is seen again* keeps the integration loaded, because that is how Off Duty sees the device return. It may therefore show as failed in the meantime.

## Entities you cannot choose

- **An entity of the integration that would be unloaded.** Once unloaded, it could never say that the device is back. Choose the plug that powers the device instead.
- **Off Duty's own entities.** The rule could end up waiting for itself.
