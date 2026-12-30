# Alerts and notifications

## The alerts

| Alert | When | Default |
| --- | --- | --- |
| **Is missing** | A [must-stay-on](must-stay-on.md) device has been unavailable | 5 minutes |
| **Is switched off** | The switch of a must-stay-on device has been off | 5 minutes |
| **A value is wrong** | A [value](must-stay-on.md#a-value-that-is-wrong) of a must-stay-on device, such as the temperature in a freezer, has been past the limit in its rule | Off. 30 minutes when you turn it on |
| **A value is stuck** | An [entity](must-stay-on.md#a-value-that-is-stuck) of a must-stay-on device, such as the temperature of a room, has said exactly the same all that time | Off. 48 hours when you turn it on |
| **Did not come back** | A device should be on duty again, but is still unavailable after its integration was set up | 10 minutes after the boot delay |

When Off Duty [turns the switch on again](must-stay-on.md#turning-it-on-again) and that fails, the message of *is switched off* says what was tried: that it was turned on and did not stay on, or that the [integration of the switch was reloaded](must-stay-on.md#if-turning-it-on-fails) and it is still off. While that reload runs, which is a minute at most, the alert waits for it.

Each one raises an issue in **Settings → System → Repairs**. The issue clears itself when the problem is solved.

While Off Duty is still [trying to start the integration again](how-it-works.md#if-the-integration-does-not-start), *did not come back* waits: it comes after the last try, and not before the 10 minutes are over. With the 4 tries a device has by default, the last one is 7 minutes after the first.

*Did not come back* is not raised for a device you woke by hand, because you may know that it is still off. Setting it to `0` turns it off for all devices.

## Solving it from the issue

Four of the issues have buttons, so you can act in **Settings → System → Repairs** without opening Off Duty. Open the issue to see them.

| Issue | Choice | What it does |
| --- | --- | --- |
| **Did not come back** | Try again now | Starts the integration of the device once more, now. When the device answers, the issue is gone. When the integration does not start, the issue stays and Off Duty [goes on trying](how-it-works.md#if-the-integration-does-not-start) as after the boot delay |
| | Change its rule | Gives a link that opens the rule of the device in Off Duty. A longer boot delay helps when the device needs more time to start |
| | Ignore until it is back | The same as *Ignore* on the issue: it moves to the ignored issues and its notification is [not repeated](#repeating). When the device is back the issue is deleted, so the next time is a new issue |
| **Is missing**, **Is switched off** | I am working on it | Marks the device as [being worked on](must-stay-on.md#working-on-it), without an end: no alerts and no turning on until you press **Done** in Off Duty |
| | Ignore until it is back | As above |
| **Is still marked as being worked on** | Submit | The work is finished: Off Duty watches the device again from that moment |

The issue of *did not come back* also says since when the device is expected, and the last error of its integration when it did not start.

*Try again now* is refused, with a text that says so, when a restart would take other devices along: the integration runs and has devices without a rule, the device is [only marked](rules.md#only-mark-it), or Off Duty [never unloads](how-it-works.md#marked-only) that integration. Reload it yourself in that case.

When something changed while the dialog was open (the device came back, its rule was removed), the choice does nothing and the dialog says why.

The issues about a value that is wrong or stuck, and the warnings about a battery, a quiet device, a weaker signal, a shared cause and a rule that cannot work have no buttons: what solves them is outside Home Assistant, or in the rule itself.

## Three warnings { #two-warnings }

A must-stay-on device on a battery can stop without ever showing as unavailable, and one with a bad signal drops out sooner or later. Three settings of its rule warn you before, or when, that happens:

| Warning | When | Default |
| --- | --- | --- |
| **Has a low battery** | Its battery is under the number in its rule | Off. 15 % when you turn it on |
| **Has gone quiet** | Nothing was received from it for the hours in its rule, although it shows as available | Off. 6 hours when you turn it on |
| **Has a weaker signal** | Its [signal](must-stay-on.md#a-signal-that-gets-weaker) has been much weaker than usual for 3 days | Off |

They are calmer than the alerts above. The device is listed under **Needs attention** in orange, not red. Each has its own Repairs issue, which clears itself, and its own notification, so one about a battery does not replace one that says the device is missing. You get one more message when the battery is fine again, when the device is heard again, or when the signal is better. `binary_sensor.off_duty_<device>_missing` stays `off`.

[How they work](must-stay-on.md#low-battery-and-gone-quiet), and what a restart of Home Assistant does to *gone quiet*, is on the must-stay-on page, and so is [what counts as a weaker signal](must-stay-on.md#a-signal-that-gets-weaker).

## A battery that runs out soon

The low battery warning comes when the battery *is* low. To hear it ahead, turn on **Tell me when a battery runs out soon** in **Settings → Where alerts go**. It is off until you do.

> **The battery of Leak sensor runs out soon**
> Leak sensor: at 22%, probably under 15% within 2 weeks.

- It is for every device that must stay on and has a battery sensor with [a forecast](must-stay-on.md#how-long-the-battery-lasts). The limit is the one in the rule of the device. Without one it is about an empty battery.
- Off Duty looks **once a day, at 10:00**, and once when you turn it on. Several devices are one message.
- Each battery is told **once**. A new or charged battery, more than 10 % up, counts as another one.
- A battery that is under its limit is not told here: the [warning](#two-warnings) says so. Nor is a device [you are working on](#while-you-work-on-a-device).
- It is only a notification. There is no Repairs issue, no event and no line in the Log, because nothing is wrong yet.

## A battery to charge

This one is no alert: nothing is wrong. A rule can [remind you to charge the battery](rules.md#remind-me-to-charge-its-battery) of a device that has been off duty for a number of days, because a battery that lies empty for months may not survive it.

- It comes **at 10:00**, never at night. When 10:00 is within [Do not disturb](#do-not-disturb), it comes at the end of those hours.
- Several devices are **one message**: *Charge 3 batteries*, with a line for each and the days it was off duty. It also names the ones of an earlier message that nobody charged yet, and replaces that message.
- On a phone it has the [button](#buttons-on-a-phone) **Done**, when it is about one device. With more devices it has none, because nobody could tell which one you charged: press *Done* in the Overview, for each of them.
- It is not [repeated](#repeating) every few hours. It comes again after as many days as the rule says, until somebody presses *Done*.
- It raises no Repairs issue.

A rule can also [remind you to run a device](rules.md#remind-me-to-run-it) that suffers from standing still, such as an inkjet printer: *Time to run Photo printer*. That one works in the same way, and both are in the **same message**. When there are reminders of the two kinds, the message is called *3 reminders*, and each line says which one it is. What you wrote under *What to do* is not in it.

## A device that is due back

On the day a device you [lent out](rules.md#lent-out) should be back, there is one reminder, at 10:00 or at the end of [Do not disturb](#do-not-disturb): *Due back*, with the name of the device and not to whom it is lent. It has no buttons and is not repeated, and there is no Repairs issue. The line under **Needs attention** stays until you say what happened. Several devices are one message.

## Before a device comes back

A robot mower that was off duty all winter comes back on 1 April, and only then you see that its login has expired. **7 days before** such a device comes back, Off Duty looks at what it knows, and sends one message when something needs a look:

> **Robot mower is back on 2027-04-01**
> Its integration asks to sign in again
> switch.garden_plug is not in Home Assistant any more

**When nothing is wrong, nothing is sent.** The days are in **Settings → Where alerts go → Look ahead before a device comes back**: 0 to 30, and 0 turns it off.

### What it looks at

Off Duty does not load the integration for this (it can on [other nights](rules.md#a-minute-at-night-for-its-login-and-its-updates), if you ask for that), so it can only tell what it knew before, or sees without it:

| | When it needs a look |
| --- | --- |
| Its login | The integration asked to sign in again when it was last unloaded. [Wake the device](rules.md#set-off-and-wake) to sign in: an integration that is not loaded cannot ask |
| Its integration | Somebody disabled it in Home Assistant |
| Its battery | It was at 20 % or less when the integration was last unloaded, or a sensor said that it was low. A device that is only marked still says it now. Also when the [reminder to charge it](#a-battery-to-charge) is open |
| An entity its rule uses | It was deleted, disabled, or is [unavailable for a long time](rules.md#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable): a plug, a script, a to-do list, or the [switch that a wake turns on](rules.md#wake-turns-a-plug-on) |

No message is no promise that the device starts. A login that expires during the winter, for example, is only seen when the integration is loaded again. And a battery that lay in a shed for months is probably lower than it was when it went.

### Which devices

- One that was off duty for **10 days or more** when it comes back. That is the same season as for the [checklist](rules.md#only-for-a-time-that-lasts), and somebody who wakes the device for a look does not end it.
- One where it is **certain when it comes back**: by dates, times or a calendar in its rule, by [holiday mode](holiday-mode.md) until a date, or because you set it off duty until a date. Nobody knows when a plug goes on again, or when somebody is home.
- Not one that must stay on, is [on trial](rules.md#try-a-rule-first), is awake, or is [lent out](#a-device-that-is-due-back), which has a reminder of its own.

### How it is told

- It comes **at 10:00**, or later when [Do not disturb](#do-not-disturb) is on at that time. Several devices are one message.
- A device is told **once for each season**. When something goes wrong in the last days, the message comes then.
- The device is under **Needs attention** in the Overview, in orange, with the day it is back. **Done** there takes the row and the message away until the next season. They also go by themselves when it is solved, or when the device is back.
- The Log has *Needs a look before it is back*, without what it was. There is no Repairs issue and no event.

## A login that has expired

With [Keep its login alive](rules.md#a-minute-at-night-for-its-login-and-its-updates) in its rule, the integration of a device that is off duty for months runs for a minute now and then. When it cannot sign in any more, you get one message:

> **Robot mower asks to sign in again**
> Its login has expired. Wake the device to sign in.

It comes **at 10:00**, or later when [Do not disturb](#do-not-disturb) is on at that time. Several devices are one message. It is not repeated, and there is no Repairs issue and no event of Off Duty. The device stays under **Needs attention** until somebody signed in, and then the message goes away as well. The look [before a device comes back](#before-a-device-comes-back) does not tell of the same login a second time, but the row then says when the device is back.

## One alert for one cause

When a Zigbee hub dies, every device behind it goes missing. Off Duty then sends **one** alert that names the hub, not one for each of its devices. It does so only when Home Assistant's own data shows the cause. There are three such cases:

| Cause | When devices share its alert | The alert |
| --- | --- | --- |
| **A hub** | Home Assistant lists the device as connected through another device (*Connected via* on its device page): a Zigbee2MQTT bridge, a Hue bridge, a ZHA coordinator, a Bluetooth proxy. That hub is gone: its integration is not running, or every entity of it is `unavailable` (a *connected* sensor that says *disconnected* counts too) | *Hallway hub is unavailable*, with how many devices behind it are gone, and which of them must stay on |
| **An integration** | Every must-stay-on device of one integration entry went missing within 2 minutes of each other, and there are at least 2 | *Shelly: its devices are missing* |
| **Everything** | Every must-stay-on device went missing within 2 minutes, at least 3 of them, from at least 2 integrations, and no single hub or integration explains them all | *Everything went missing at once*: check the network or the power |

A fourth cause, [the internet](#the-internet-is-down), needs a setting.

Nothing else is grouped. Off Duty does not guess which device hangs on which router or which fuse: Home Assistant does not know that.

- **Some devices of an integration are missing, others are fine:** each one gets its own alert.
- **Devices that went missing more than 2 minutes apart**, without a hub that is gone: each one gets its own alert.
- **A hub with one must-stay-on device behind it:** the alert still names the hub, because that is where to look.
- **A device whose switch is off, or that you are [working on](must-stay-on.md#working-on-it):** left out. The switch has its own alert.
- **A device that already had its own alert** before the cause appeared keeps that alert.
- **The alerts about a value that is wrong or stuck and the [three warnings](#two-warnings)** about a battery, a quiet device or a weaker signal are never grouped.

### What you get

- **One notification** that names the cause and up to 3 of the devices (*and 5 more* after that), and **one Repairs issue** that lists them all.
- It is sent when the first device has been missing for the 5 minutes. Devices of the same cause whose 5 minutes are not over yet are named in it already. They join without a second message when their time is up; the Repairs issue then lists them as well.
- **Repeat every** repeats it as one message. *Ignore* on its Repairs issue stops the repeats, and so does [I am on it](#with-a-shared-alert) for 24 hours.
- On the Overview, **Needs attention** shows one row for the cause. **Show 3** opens the devices below it, each with its own buttons. The number beside *Needs attention* still counts devices.
- The Log has a line for the cause, *One alert for one cause*, and the usual line for each device.

Each device is still missing for itself everywhere else: its `binary_sensor.off_duty_<device>_missing` is `on`, its [event](actions-and-events.md#events) `off_duty_missing` fires (with the cause in it), its [uptime](must-stay-on.md#uptime) counts the outage, and a plug is [turned on again](must-stay-on.md#turning-it-on-again) as always.

### When it is over

- **A hub is back** when it is available again. **An integration**, or **everything**, is back when the first of its devices is.
- From that moment the devices get the usual 5 minutes to follow. Then you get one message: *is back online*, with how many devices are back.
- **A device that is still missing then gets its own alert**, at that moment. It is a fault of its own now, so it is not hidden. That message names it as still missing.
- When all devices are back sooner, the message comes at once.
- A hub that goes again within those 5 minutes continues the same alert, without a new message.

### Turning it off

Turn off **One alert for one cause** in **Settings → Must-stay-on devices** to get an alert for every device, as before. If an alert about a cause is open at that moment, each of its devices gets its own.

### The internet is down

A doorbell or a heat pump that works through the cloud goes missing when your internet does. Nothing is wrong with the device then. Tell Off Duty how to see that, under **Settings → Must-stay-on devices → Sensor for the internet**: a sensor that is *on* while there is a connection.

| Good | Not good |
| --- | --- |
| [Ping](https://www.home-assistant.io/integrations/ping/) to an address on the internet, such as `1.1.1.1` | A ping to your own router: that one answers without the internet |
| The connection sensor of your router, when its integration works at home | A sensor of a service on the internet: without the internet it says nothing. Off Duty refuses it |

Off Duty does not try the internet itself. While that sensor is *off*, every must-stay-on device that goes missing and **needs the internet** shares one alert, *The internet is down*. One device is enough, and it does not matter how far apart they went.

- **Which devices need the internet** is what their integration says of itself: its page in the Home Assistant documentation has *Cloud polling* or *Cloud push* at the side. Custom integrations say it too, but not all of them.
- **Devices at home are never in it, and never wait for it.** A freezer that is missing has its own alert at its usual time, whatever the internet does. Its hub, its integration or *everything* can still be its cause, and only the devices at home count for that.
- **The alert of a device that needs the internet can come up to a minute later.** It and the sensor rarely change at the same moment. It only waits when the sensor says *on* and had no time to look since the device went. With a sensor that asks every 30 seconds, like Ping, there is mostly no wait.
- **A sensor that is unavailable, unknown or gone says nothing.** Then each device has its own alert, at its usual time.
- **When the internet is back**, the devices get the usual 5 minutes to follow. One that is still missing then gets its own alert, as with any other cause.
- **A device that is back while the sensor is still *off*** does not end the alert: some services come and go. When all of them are back, you get a message that says so.
- **After a power cut** the [report](#after-a-power-cut) says it too when the internet is down, and the shared alert is not sent beside it when the report named all its devices.
- There is no message when the internet is down and no must-stay-on device is missing with it.

Off Duty keeps the integration of that sensor loaded. You cannot choose a sensor of an integration it may unload, and when you make such a rule later, that device is only marked off duty. When the sensor is renamed, Off Duty follows it. Clear the setting while the alert is open, and each device gets its own.

## When Home Assistant itself is down { #outside-watchdog }

Off Duty cannot send an alert when Home Assistant is down, or when Off Duty itself has stopped. Something outside has to notice. With the **outside watchdog**, Off Duty calls an address every 5 minutes while all is well. The service behind that address warns you when the calls stop. **That warning comes from the service, not from Off Duty.** It is off until you give an address.

1. Make a check at a service that waits for calls, such as [Healthchecks](https://healthchecks.io), or a monitor of the type *Push* in [Uptime Kuma](https://uptime.kuma.pet). Off Duty has nothing to do with either of them.
2. Set these two times there:
    - **Period:** 5 minutes. Uptime Kuma calls it the heartbeat interval: use 300 seconds.
    - **Grace time:** 10 minutes. In Uptime Kuma: 2 retries with a retry interval of 300 seconds.
3. Copy the address the service gives you, and paste it in Off Duty under **Settings → Outside watchdog → Set up**.
4. Look at the **service** and see that the call is there. Some services answer that all is well to an address they do not know.

### What a call says

A call goes out at the end of a pass, in which Off Duty looked at all its devices. So it says that Home Assistant runs, and that Off Duty gets to the end of its work. When Off Duty hangs, the calls stop as well.

It says nothing about your devices. A freezer that is missing does not stop the calls: Off Duty sends you that alert itself. A pause, holiday mode and work on a device do not stop them either.

| What happens | What the service sees |
| --- | --- |
| A normal restart of Home Assistant, or a small update | A gap of a few minutes. The first call comes as soon as Home Assistant has started. With 10 minutes of grace there is no warning |
| A reload of Off Duty, or new settings | Nothing |
| An update of the operating system, or a restore | Perhaps a warning, when it takes longer than 15 minutes. Pause the check at the service first |
| Home Assistant is down, the power is out, or your internet is down | No calls, so it warns you after about 15 minutes |
| You turn Off Duty off, or remove it | No calls, so it warns you. Delete the check at the service |

A warning can mean that only your internet is down. The service cannot see the difference.

A service in your own house can be used too, such as Uptime Kuma on another machine. It sees when Home Assistant stops, but not when the power or the internet of the house is out. On the same machine as Home Assistant it goes down together with it.

### When a call does not arrive

**Settings → Outside watchdog** shows when the last call arrived, or why the last one did not. **Test** calls at once and shows what came of it. A call that fails is tried again after a minute, and after that every 5 minutes. Off Duty sends you no alert about it, because the service does that. After 10 minutes there is one line in the log of Home Assistant for each outage. When your [sensor for the internet](#the-internet-is-down) says that the internet is down, there is none.

A call is a plain request (GET) that may take 10 seconds. *Arrived* means that the answer had a status from 200 to 299. Off Duty reads nothing else of the answer, and only follows a redirect on the same server.

### The address is private

Whoever has the address can call it, and then the service thinks that all is well. So Off Duty treats it as a password:

- Only administrators can set it. After that the settings show the name of the server, and never the address again. To change it, enter the new one.
- It is not in the log, in the diagnostics, in an alert or in a [file of rules](the-panel.md#rules-as-a-file).
- Home Assistant keeps it with its other settings, as it does with the passwords of integrations, so it is in a **backup**. It is also in the debug log of Home Assistant when you save it while debug logging is on for `websocket_api`.
- The call has nothing about your house in it: no names, no device, no version. The service does see your IP address, as with every request.

An address that begins with `https://` is better than one with `http://`: with `http://` anybody on the way can read it.

## After a power cut

When the power was off, Home Assistant was off too, so it cannot have seen it. It can see what is left behind. After such a start you get one message instead of one for every device that is still missing:

> **Probably a power cut**
> Home Assistant went down without warning, and several devices were gone when it was back.
> When: between 02:10 and 02:55.
> Devices that are there: 22 of 24.
> Not back yet: Freezer, Office printer.

It comes a little over 4 minutes after Home Assistant has started, so that everything had time to start as well. What must stay on is named first. It names 10 devices at most, then *And 3 more*.

**Probably**, because nobody can be sure. It is only sent when all of this is so:

- **Home Assistant did not stop in an orderly way.** After a restart, an update or a normal shutdown there is no message.
- **The machine itself was started again**, where Off Duty can tell. On Linux it can, so a crash of Home Assistant alone, or a container that was killed, is no power cut.
- **Several devices were gone** half a minute after the start: 3 or more, or a third of them if that is at least 2. Only devices you watch count, and only those that should be there: must stay on, or on duty. One that was gone before does not count.

So a power cut after which everything is back sooner than Home Assistant is not reported, and neither is one that a UPS turned into a normal shutdown. A machine that hangs and is switched off and on can look like a power cut.

**When it was** is only known as a time in between. The first time is the last sign of life of Home Assistant, from the recorder when it runs, the second is when it was back. When the clock of the machine was wrong at the start, there are no times. After more than 7 days there is no message, because then it is more likely an old copy of the machine that you put back.

### The alerts of the devices that are not back

- **Nothing comes later because of it.** With the usual 5 minutes, a freezer that is not back is named in this message sooner than its own alert would come. If you chose less than 4 minutes, its own alert comes first as always, and the message then says that you were told of it already.
- **You are not told twice.** A must-stay-on device that is named gets no first alert of its own on the phone, unless that is due more than an hour later. The same goes for a [shared alert](#one-alert-for-one-cause) when all its devices are named.
- **All the rest is as always**: its Repairs issue, its [event](actions-and-events.md#events), the line in the Log, the [repeats](#repeating) with their buttons, and the message that it is back.
- When nobody reacts, the message is [sent on](#when-nobody-reacts) once, with the devices that are still not back. Not once for each of them.
- During [Do not disturb](#do-not-disturb) the message waits, unless a must-stay-on device that cannot wait is not back.

The Log has a line *Probably a power cut* with the times and the number of devices. To have none of this, turn off **Report after a power cut** in **Settings → Where alerts go**. Then each device gets its own alert again.

## I am on it

When an alert goes to several people, two of them may drive home for the same freezer. **I am on it** says that somebody takes care of it:

- **This alert is not repeated** for 24 hours, for everybody, and it is not [sent on](#when-nobody-reacts).
- **The others get one message**, in the place of the alert: *Freezer: somebody is on it*. It does not say who. The phone it was pressed on gets none, because whoever pressed knows.
- **Everything else stays as it was.** The device is still watched, still red under **Needs attention**, and its Repairs issue stays. Its switch is still turned on again if you chose that. You still get the message that it is solved.

It is about one alert of one device, or one [shared alert](#one-alert-for-one-cause). When something else goes wrong with the same device, that is a new alert and it is sent as always. So is the next time the same thing happens.

You find it in three places:

- **On a phone**, as a [button](#buttons-on-a-phone) under the alert.
- **On the Overview**, as a button under **Needs attention**. It is for every alert that row shows. After that the row says *Somebody is on it since 13:44*. Users who [may only look](the-panel.md#who-sees-the-panel) read that too.
- **In automations**, as the action [`off_duty.seen`](actions-and-events.md#off_dutyseen).

The buttons are there for every alert and warning, but only when they do something: alerts are [repeated](#repeating), they go to more than one place, or this one is sent on [when nobody reacts](#when-nobody-reacts).

### It ends after 24 hours

When the problem is still there 24 hours later, the alert is sent once more to everybody, also when **Repeat every** is `0`. From then on it is repeated as you chose, until somebody presses the button again. So a fault is never forgotten because somebody meant to look at it.

An issue you chose *Ignore* for in Repairs stays quiet.

### With a shared alert

One press is for all the devices the hub or the integration took along. It holds for the devices that are gone at that moment, and no other:

- **Another device goes missing with the same cause**, or one that was back goes again: the shared alert is sent again at once, with that device in it. It is no longer marked as seen.
- **The hub is back and a device is not:** that device gets its own alert, as always, and nobody has seen that one yet. The same goes for each device when you turn **One alert for one cause** off.
- **A device had its own alert before the hub died:** it keeps that alert, and that somebody is on it. The alert about the hub is a new one.

### Not the same as Working on it

**I am on it** only stops the repeats of one alert: Off Duty goes on watching the device, turns its switch on again if you chose that, and tells you when it is solved or when something else goes wrong. **[Working on it](must-stay-on.md#working-on-it)** stops the watching itself: no alert of any kind and no turning on, until the work is done.

## While you work on a device

A must-stay-on device you marked with [Working on it](must-stay-on.md#working-on-it) raises no alert and no warning until the work is done, and one that is open is cleared. The time before an alert starts fresh at the end.

Work without an end is the one thing Off Duty reminds you of: after 24 hours, and every 24 hours after that, there is a Repairs issue *is still marked as being worked on* and a notification.

## Who gets them

![The first part of the Settings tab: boot delay, alert times, where alerts go, and modes](images/settings.png)

In **Settings → Where alerts go**, choose the phones and other notifiers that should get a message as well: **Add a place** lists the ones your Home Assistant has, with a search field when there are many. The cross behind a place takes it away. **Send a test** beside a place [sends it a sample](#send-a-test), saved or not.

- Tapping the notification on a phone opens Off Duty.
- On a phone the alerts have [buttons](#buttons-on-a-phone): *Turn on again*, *I am on it*, *It is off on purpose*, *Working on it*.
- A new message about the same device replaces the old one.
- Devices that went missing with their hub or their integration [share one message](#one-alert-for-one-cause).
- You get one more message when the device is back.
- Other places can get an alert only [when nobody reacts](#when-nobody-reacts) to it.
- What can wait does not have to come at night: see [Do not disturb](#do-not-disturb).

## Send a test

**Send a test** beside a place sends it a sample of an alert, so you know what a real one looks like and that it gets there before you need it:

> **TEST: Freezer is switched off**
> It must stay on, but has been off for 5 min.
> This is how a real alert looks. Nothing is wrong.

It goes out the same way as a real alert, in the language of Home Assistant, and on a phone it has the [buttons](#buttons-on-a-phone) of a real one. One button is only there in a test: **It arrived**. It stands in front, and because an Android phone shows 3 buttons at most, a test leaves out the last ones a real alert can have.

**No button of a test does anything to a device.** Whichever you press, Off Duty only notes that the test arrived, and says so on the phone.

Under the name of the place you read what Off Duty knows:

| It says | What that means |
| --- | --- |
| *Sent at 14:05 · it arrived: a button was pressed after 4 s* | Somebody saw it. The whole way works, also the way back for the buttons |
| *Sent at 14:05 · no button pressed yet* | Home Assistant took it over. Whether the phone showed it, nobody knows until somebody presses a button |
| *Sent at 14:05* | It has no buttons, so it can never tell more: the place is no phone with the Home Assistant app, or **Buttons on phone alerts** is off. Look there yourself |
| *Not sent: …* | The notifier gave an error |

Things to know:

- **Sent is not arrived.** A phone that is off, or where notifications of the app are not allowed, gives no error.
- Each place can get one test every 10 seconds. A new test takes the place of the one before it.
- A test is not in the Log, raises no Repairs issue, fires no event and is not counted anywhere. The line under the place is there for 24 hours, or until Home Assistant restarts. After a restart the buttons of an old test do nothing.
- [Do not disturb](#do-not-disturb) does not hold a test back. The *Do not disturb* of the phone itself may.

## Buttons on a phone

An alert that goes to a phone with the Home Assistant app has buttons under it, so you can answer it without opening anything. Only phones get them: a notify group, a mail, a chat and Home Assistant's own notifications get the same text as always, without buttons.

| Alert | Button | What it does |
| --- | --- | --- |
| **Is switched off** | Turn on again | Off Duty turns the switch of the device on, now. It is a try like the ones Off Duty [makes by itself](must-stay-on.md#turning-it-on-again), and counts toward the same 3 an hour. The button is only there when the rule names the switch and that switch is off |
| **Every alert and warning**, also a [shared one](#one-alert-for-one-cause) | I am on it | This alert is not repeated for 24 hours, and the others are told that somebody is on it: see [I am on it](#i-am-on-it). The button is only there when alerts are repeated, go to more than one place, or are sent on [when nobody reacts](#when-nobody-reacts) |
| **Is switched off**, **Is missing** | It is off on purpose | No alerts and no turning on **until the device is back**: its switch is on again and it is available. From then on it is watched as before. Its rule is not changed: it stays a must-stay-on device |
| | Working on it | Marks the device as [being worked on](must-stay-on.md#working-on-it), without an end: no alerts and no turning on until you press **Done** in Off Duty |
| **Did not come back** | It is off on purpose | Puts the device off duty by hand, as **Set off** in the panel does: its integration is unloaded and the alert is over. Its rule is not changed. Choose **Wake** in Off Duty when the device is on again |
| [**A battery to charge**](#a-battery-to-charge) | Done | You charged it: the reminder goes from every phone and from the Overview, and the days are counted again. The button works for 14 days, and only when the message has one reminder. The same goes for a reminder [to run a device](rules.md#remind-me-to-run-it): you ran it |
| [**Sam asks: wake Games console**](the-panel.md#ask-for-a-wake) | 30 minutes, Until its rule changes, No | Answers a user who asks for a wake. Only the phones of administrators get it |

To have no buttons, turn off **Buttons on phone alerts** under **Settings → Where alerts go**. The alerts still come, and buttons under a notification you already got stop working.

After a press the notification is replaced, on every phone that got it, by one that says what was done:

- **Turn on again** worked: *is on again*, the same message as when Off Duty turns it on by itself.
- The switch does not say it is on yet: *is still off*, with the two other buttons. You get *is on again* when it is.
- Off Duty tried 3 times in the last hour already: *was not turned on*, with the two other buttons. A plug may switch itself off for safety, so the limit holds for the button as well.
- **It is off on purpose** and **Working on it**: what Off Duty does from now on, and how that ends.
- **I am on it**: *somebody is on it*, on every phone and other place but the one where it was pressed.

The Log has a line *Button on a notification* with the name of the button, before the lines of what it led to. For *I am on it* there is one line, *Somebody is on it*.

Things to know:

- **A button works once.** A second press, on this phone or another one, is answered with *already handled* and does nothing.
- **A button ends with its alert:** when the device is back, when somebody answered it, or when the alert is [sent again](#repeating) (the new message has new buttons). After 24 hours it ends in any case.
- **A restart of Home Assistant forgets the buttons.** The ones under a notification from before the restart do nothing, and are not answered. The alert itself goes on, and its next repeat has buttons again. Until then, use the panel or the [Repairs issue](#solving-it-from-the-issue). A reload of Off Duty, which every change of a rule or a setting causes, keeps them.
- **I am on it**, **It is off on purpose** and **Working on it** stop alerts, so the app asks to unlock the phone first (iPhone, and Android 12 or newer). On an older Android they work on a locked phone too: turn the buttons off if other people can reach it. *Turn on again* works from the lock screen.
- **Nothing is forgotten for ever.** After *It is off on purpose* and after *Working on it*, Off Duty [reminds you](#while-you-work-on-a-device) after 24 hours, and every 24 hours after that, while the device is still not watched.
- To end it sooner, press **Done** on the device in Off Duty. For a device that was put off duty, press **Wake**.
- The alert about [one cause](#one-alert-for-one-cause), the alerts about a value that is wrong or stuck and the [three warnings](#two-warnings) only have *I am on it*. The reminder of *Working on it* and the weekly summary have no buttons.
- An Android phone shows 3 buttons at most, so there are never more. When a device is switched off and *Turn on again* and *I am on it* are both there, *Working on it* is left out: use the panel or the [Repairs issue](#solving-it-from-the-issue) for that.

??? note "Can somebody else press them?"

    Home Assistant sends the same event, `mobile_app_notification_action`, for the buttons of every notification in the house, and an automation or another integration can send it too. So what a button sends back is a random number that Off Duty made for that one button of that one alert, and keeps in memory only. It holds no name and no id of a device. A number Off Duty does not know does nothing, and Off Duty looks whether the alert is still open before it acts. What the buttons can do is limited as well: turn on the switch of a must-stay-on device, at most 3 times an hour, silence an alert that is open or its repeats, say that a battery is charged or that a device has run, and answer a request for a wake, which counts only from the phone of an administrator. They never change or delete a rule.

## Repeating

**Repeat every** sends the alert again every so many hours until it is solved. `0` sends it once. To stop the repeats for one problem, choose *Ignore* on its issue in Repairs, or [**I am on it**](#i-am-on-it) to stop them for 24 hours and tell the others.

During [Do not disturb](#do-not-disturb) an alert that does not wait is repeated as well, because nobody may have heard the first one. An alert that waits is not repeated until the hours are over.

The [three warnings](#two-warnings) are repeated once a day at most, also when you chose fewer hours: a low battery every 6 hours is nagging. With `0` they are sent once as well.

## When nobody reacts

Your phone is on silent, and the freezer is off. Under **Settings → Where alerts go → When nobody reacts** you choose other places, such as the phone of somebody else or a speaker, and after how many minutes: 5 to 240, and 15 to begin with. When nobody has reacted to an alert by then, these places get it too, with the line *Nobody has reacted to this for 15 min*. It is off until you choose a place.

**Which alerts:** a must-stay-on device is missing or switched off, or a value of it is wrong or stuck, and the [one alert for one cause](#one-alert-for-one-cause). Never a warning such as a low battery, and not a device that did not come back.

**What counts as a reaction:**

| Reaction | What happens |
| --- | --- |
| [I am on it](#i-am-on-it), on a phone, in the panel or as an action | Nothing is sent on. When it is not solved after 24 hours, the alert comes again and the minutes begin again |
| *It is off on purpose* or [Working on it](must-stay-on.md#working-on-it) | The alert is over |
| *Ignore* on the issue in Repairs | Nothing is sent on |
| *Turn on again* | When the switch comes on, the alert is over. When it stays off, the minutes begin again |
| The device is back | The alert is over |

Swiping the notification away is no reaction: Off Duty does not hear of that.

**Once for each outage.** The second places do not get the [repeats](#repeating), which go to the first ones as always. What comes of the alert goes to everybody who got it: that somebody is on it, and that the device is back. The buttons work on every phone.

**Several devices, one message.** An alert that devices share is sent on once. So is the message [after a power cut](#after-a-power-cut), with the devices that are still not back and that nobody has reacted to.

Things to know:

- The minutes count from the first message. They go on while Home Assistant restarts, but nothing is sent on in the first 5 minutes after a start, because the device may be on its way.
- When you turn it on during an outage, the minutes begin at that moment.
- During [Do not disturb](#do-not-disturb) these alerts are sent on as well. One whose [rule lets it wait](#let-the-alerts-of-one-device-wait) is not sent on before the hours are over.
- A place that is in both lists gets the alert once, at the start. While nobody is in the first list, nothing is sent on.
- How loud it is depends on the place. A phone that is on silent stays silent for this message too.
- The Log has a line *Alert sent on*. It does not say where to.
- **Send a test** is there for these places as well.

## Do not disturb

A thermometer with a low battery does not have to wake you at 3 in the morning. A freezer that is gone does. Turn on **Do not disturb** in **Settings → Where alerts go** and choose its two times, such as 22:30 to 07:00. It is off until you do.

During those hours, what can wait is kept. When they are over you get it in **one message**:

> **Off Duty: what waited until now**
> Hallway sensor has a low battery
> Office printer did not come back
> Garage router is back online

### What waits and what does not

| Message | During Do not disturb |
| --- | --- |
| A must-stay-on device **is missing**, **is switched off**, or **a value of it is wrong or stuck** | Sent at once, and [repeated](#repeating) as always. It waits only when [its own rule says so](#let-the-alerts-of-one-device-wait) |
| [One alert for one cause](#one-alert-for-one-cause) | Sent at once and repeated as always, unless every device it names can wait. When a device that cannot wait joins one that is waiting, it is sent at that moment |
| An alert that is sent on [because nobody reacts](#when-nobody-reacts) | Sent on as always, unless the alert can wait |
| The message [after a power cut](#after-a-power-cut) | Sent at once when a must-stay-on device that cannot wait is not back. Otherwise it waits, and comes as its own message |
| **Has a low battery**, **has gone quiet**, **has a weaker signal**, **did not come back** | Waits, and so do its repeats |
| An alert that is sent again 24 hours after [*I am on it*](#i-am-on-it), or a shared one because another device went missing | Like the alert itself: sent at once, or it waits |
| What came of turning on [a spare](must-stay-on.md#a-spare-that-takes-over) | Told with the alert of its device: sent at once, or it waits. The spare itself is turned on at once |
| It is **solved**, or Off Duty turned it on again | Sent at once when the alert itself came during these hours, or somebody pressed *Turn on again* in them. Otherwise it waits |
| **Somebody is on it** | Sent at once when the alert itself came during these hours. Otherwise it waits |
| The answer to a [button](#buttons-on-a-phone) you pressed, and *already handled* | Always sent at once |
| The reminder that a device is [still marked as being worked on](#while-you-work-on-a-device) | Waits |
| [A battery that runs out soon](#a-battery-that-runs-out-soon) | Waits, and comes as its own message |
| [A battery to charge, or a device to run](#a-battery-to-charge) | Waits, and comes as its own message |
| [A device that is due back](#a-device-that-is-due-back) | Waits, and comes as its own message |
| [Something to look at before a device comes back](#before-a-device-comes-back) | Waits, and comes as its own message |
| [Somebody asks for a wake](the-panel.md#ask-for-a-wake) | Not sent, also not afterwards: it is in the panel |
| The [weekly summary](#a-summary-once-a-week) | Comes when the hours are over, as its own message |
| [Holiday mode](holiday-mode.md#start-by-itself) started or ended by itself | Waits. Started and ended in the same night is not told at all |
| A [mode](modes.md#start-by-itself) started or ended by itself | Waits. Started and ended in the same night is not told at all |
| [What needs a look](holiday-mode.md#before-you-go) in a holiday that started by itself | Waits, and comes as its own message, with what is true then |
| The [report after a holiday](holiday-mode.md#when-you-are-back) | Waits, and comes as its own message. It then also stands for the message that holiday mode ended |
| [**Send a test**](#send-a-test) and **Send now** | Always sent at once: you asked for them |

Only notifications wait. The Repairs issue, the Overview, the [events](actions-and-events.md#events), the [entities](entities.md) and the Log follow at once, as always. A switch is [turned on again](must-stay-on.md#turning-it-on-again) and a [spare](must-stay-on.md#a-spare-that-takes-over) is turned on at once too. The Log has a line *Message held back* for each thing that waits, with the time it waits for.

### The message at the end

- What is still wrong comes first, then what was solved. It has 10 lines at most, then *And 3 more*. Tapping it opens Off Duty.
- **One open alert alone** comes as its normal notification, with its text and its buttons.
- **What was wrong and solved itself** before anybody was told is left out. The Log has it.
- **An issue you chose *Ignore* for** in Repairs is left out.
- What waited is repeated from that moment on, as you chose under **Repeat every**.

### Let the alerts of one device wait

Not every must-stay-on device is a freezer. In the editor of a must-stay-on device, turn on **Its alerts can wait** under the other alerts: then its alerts come at the end as well, also when the device is gone, and are not repeated before that. The switch is only there while Do not disturb is on, or when the rule has it already. It does nothing outside the hours.

### Things to know

- **Nothing is lost.** What waits survives a restart of Home Assistant. When Home Assistant was off at the end of the hours, the message comes about 5 minutes after the next start, once every device had the time to say how it is.
- **Turning it off**, or moving the times so that the hours are over, sends what waited at once.
- The times are local time, and may go past midnight. When the clocks change, the hours still begin and end at the times you chose. An end that is skipped that night is one hour later on the clock. When a time comes twice, the hours begin at the first and end at the last.
- Two equal times hold nothing back. The settings do not let you save that while it is on.
- It is for every place alerts go to. The *Do not disturb* of a phone itself is something else, and Off Duty does not change it.
- It has nothing to do with the warning that a device [has gone quiet](must-stay-on.md#gone-quiet).

## A summary once a week

Alerts are for what cannot wait. The rest can come once a week, in one message: turn on **Weekly summary** in **Settings**, and choose the day and the time. It is off until you do. It goes to the places you turned on under *Where alerts go*, so with nothing turned on there nobody gets it.

> **Off Duty, this week**
> 41 unloaded, 39 set up again.
> Workshop 3D printer did not come back on Tuesday.
> 2 new suggestions. 1 rule not used for 60 days.

What is in it, each line only when there is something to say:

- How often a device went off duty and was unloaded, and how often one was set up again, in the last 7 days. What Off Duty unloads again after a restart of Home Assistant is not counted: nothing changed for that device.
- Each device that **did not come back**, and each must-stay-on device that was **missing** or **switched off**, with the day. A device that did it more than once is named once, with the last day. Three are named, then *And 4 more*.
- The [rules that cannot work](troubleshooting.md#a-rule-that-cannot-work) right now, by the name of the device.
- How many [suggestions](suggestions.md) are new since the last summary, how many rules were [not used for 60 days](suggestions.md#a-rule-that-is-not-used), and how many [trials](rules.md#try-a-rule-first) are over and wait for your decision.

A few things to know:

- **A week with nothing in it sends nothing.** No message means there was nothing to tell, so the summary never becomes one more thing to swipe away.
- The day and the time are local time. In the week the clocks change you still get one summary, at the time you chose.
- During [Do not disturb](#do-not-disturb) it waits until the hours are over.
- If Home Assistant was off at that time, the summary comes once, two minutes after the next start. It then covers the last 7 days.
- Turning it on, or moving it to another day or time, never sends one at once: the first comes at the next such time.
- You never get two close together. The next summary is the first chosen time that is at least 3 days after the last one, so moving it to later on the day it came, or to the day after, gives the next one a week later. It then covers the time since the last one.
- **Send now** sends the summary as it would be at this moment, to the saved places, and says *Nothing to report this week* when that is so. The week's own summary still comes.
- Tapping it on a phone opens Off Duty. It is in the language of Home Assistant.

## In automations

Each alert also fires an [event](actions-and-events.md#events), so you can add a siren or a light.
