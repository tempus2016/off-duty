# The panel

**Off Duty** in the sidebar, for administrators. *Configure* on the integration's page opens the same panel. An administrator can let other users look at it, without being able to change anything: see [Who sees the panel](#who-sees-the-panel).

## Overview

![The Overview tab](images/overview.png)

What needs attention is always at the top, over the whole width. Below it, on a wide screen, are three columns that start with what is off duty and why, what must stay on, and what is on duty. Lower down are what is waking up, what is [on trial](rules.md#try-a-rule-first), [what is coming up](#coming-up), suggestions, the rules for labels and rooms, and what was saved this month. A narrower window has two columns, a phone one. You can [change that](#your-own-layout).

The mark in front of a heading shows the state: a ring is off duty, half filled is waking up or on trial, and filled is on duty. Green means that every must-stay-on device in the list is fine, orange that an alert is on its way, and red that something is wrong.

| Button | What it does |
| --- | --- |
| **Add a device** | Beside the search field. Adds a device, or a [rule for a label or a room](rules.md#a-rule-for-a-label-or-a-room) |
| **Set off** | Puts a device off duty by hand, on top of its rule. Now, or [later, once](rules.md#off-duty-once) |
| **Wake** | Puts it back on duty and sets its integration up straight away: until its rule next changes, for some minutes, or until a time. See [Wake for a while](rules.md#wake-for-a-while). It can [turn its plug on first](rules.md#wake-turns-a-plug-on) |
| **Longer** | On a device that was woken for a while: changes when it goes off duty again |
| **Now** | Sets up a device that is waking up without waiting for the rest of the boot delay. On a device that is [waiting before unloading](rules.md#wait-before-unloading): puts it off duty without waiting for the rest. On a device whose integration [did not start](how-it-works.md#if-the-integration-does-not-start): makes the next try at once |
| **Make it real** | On a device whose rule is [on trial](rules.md#try-a-rule-first): ends the trial, after asking. From then on the rule unloads |
| **Change rule** | On a device on trial whose rule does not fit: opens the editor |
| **Decide** | On a device whose trial is over: make the rule real, change it, or stop watching |
| **Turn on** | Switches the plug of a must-stay-on device back on |
| **Working on it** | On a must-stay-on device: [no alerts and no turning on again](must-stay-on.md#working-on-it) for 30 minutes, 2 hours, or until you say it is done |
| **Done** | On a device that is being worked on: watching starts again from now |
| **Review** | Opens a [suggestion](suggestions.md) in the editor. The arrow beside it shows [what Off Duty saw](suggestions.md#show-why) |
| **Watch it** | Gives a [suggested device](suggestions.md#a-device-that-must-stay-on) the rule Must stay on |
| **Yes**, **No** | On a [new device](suggestions.md#a-device-that-is-new): **Yes** opens the editor, **No** ends the question |
| **Holiday mode** | Starts [holiday mode](holiday-mode.md) |
| The switches under **Modes** | Turn a [mode](modes.md) of your own on or off. The card is there once you made one, in [Settings](#settings). Choose a mode to change it or to delete it |
| **Pause** | [Pauses](pause.md) Off Duty while you are fault finding: nothing is unloaded, for an hour, until a time, or until you resume |
| **I am on it** | Under **Needs attention**: the alerts of that row are not repeated for 24 hours, and the others are told that [somebody is on it](alerts-and-notifications.md#i-am-on-it). Only there when alerts are repeated or go to more than one place |
| **Note** | On a must-stay-on device with an open alert: [its outages](must-stay-on.md#outages-with-your-notes), to write down what it was |
| **Done** under **Needs attention** | On a device whose [battery is to be charged](rules.md#remind-me-to-charge-its-battery): you charged it, and its days are counted again. On a device that it is [time to run](rules.md#remind-me-to-run-it): it has run. On a device that [comes back soon](alerts-and-notifications.md#before-a-device-comes-back) and needs a look first: you looked at it, and it is not said again this season |
| **It is back**, **Still lent** | On a device that is [lent out](rules.md#lent-out): the loan is over, or it gets another day |
| **Decide** | On a device that has been off duty for half a year: [do you still have it?](suggestions.md#a-device-that-never-comes-back) |
| **Resume** | On the line that says Off Duty is paused: ends the pause |

Tap a device to open [its page](#the-page-of-a-device), with everything Off Duty knows about it and the way to its rule.

A must-stay-on device with a [low battery, or one that has sent nothing for hours](must-stay-on.md#low-battery-and-gone-quiet), or with a [weaker signal](must-stay-on.md#a-signal-that-gets-weaker), is listed under **Needs attention** in orange: it is still there. Red is for a device that is gone, or one with a value that is [wrong](must-stay-on.md#a-value-that-is-wrong) or [stuck](must-stay-on.md#a-value-that-is-stuck).

A device whose [rule cannot work](troubleshooting.md#a-rule-that-cannot-work) is listed there too, in orange, with the reason and the button **Fix rule**: *Office printer · Its rule uses switch.office_plug, which does not exist any more*, or *Garden fountain · Its rule uses Garden plug, unavailable for 9 days · the rule keeps its last answer*. **Fix rule** opens the editor with the reason at the top. The row is red when the device is off duty by that very part of its rule, so on an answer that cannot change. The device also stays in its own list, where its buttons are. For the rule of a label or a room the reason is on the card **Rules for labels and rooms**, once, and not on each of its devices.

A device with [Remind me to charge its battery](rules.md#remind-me-to-charge-its-battery) in its rule is listed there in orange once it was off duty for that many days: *Charge its battery · off duty for 90 days*. It also stays in its own list. So does one with [Remind me to run it](rules.md#remind-me-to-run-it), with what you wrote to do, and a device you [lent out](rules.md#lent-out), from the day it should be back.

So is a device whose [login has expired](rules.md#when-the-login-has-expired), found in a minute at night: *It asks to sign in again: wake it to sign in*. Its row among the devices that are off on purpose can also say *update waiting, as of Mon 7 Dec: 2.1.0*, when its rule [looks for updates](rules.md#a-minute-at-night-for-its-login-and-its-updates). Only administrators see these two. For a device whose integration runs, see [updates that wait](#updates-that-wait).

A device that comes back from 10 days or more off duty within a week, and that will probably not start well, is there too: *Back on 1 Apr · It asks to sign in again: wake it to sign in*. [What Off Duty looks at](alerts-and-notifications.md#before-a-device-comes-back).

A must-stay-on device shows its [uptime](must-stay-on.md#uptime) on its row: the percentage of the last 30 days it was there, and a bar for each of those days. Red is a day with an outage.

Once a label or a room has a rule, the card **Rules for labels and rooms** lists them, each with its rule and the number of devices that have it. **Edit** opens the rule, and **Rule for a label or room** makes another one. A device that has its rule from a label or a room says so, for example *from label Seasonal*. **Change rule** on [its page](#the-page-of-a-device) asks whether to change that rule for all its devices, or to give this device a rule of its own.

### Pinned devices

Pin the few devices you look at most, and they are together in a section **Pinned**, at the top of the first column. Each has the same row there as in its own section, with the same button, and it stays in its own section too. The numbers on the page do not count it twice.

To pin a device, or to unpin it:

- **with a mouse**, move over its row. The icon at the start turns into three dots: press them and choose **Pin**;
- **on a touch screen**, hold your finger on its row until the menu opens;
- **with the keyboard**, go to its row and press the menu key, or Shift and F10;
- **in any case**, open the device and press the pin at the top right of its page.

In **Pinned** every row has the three dots, also on a phone. They open a menu with **Unpin**, **Move up** and **Move down**. A new pin goes to the end of the list.

You can pin 12 devices. When a device is no longer watched it leaves the list, and it is back in its place when you undo that. After you change a pin, its place is free for another device.

The pins are yours, like [your layout](#your-own-layout): the same in every browser where you log in, and other users have their own. Users who [may only look](#who-sees-the-panel) can pin too, in the same ways. A search and the filters work in **Pinned** as in the other sections, and without pins the section is not there.

### Coming up

The next changes of the coming 7 days, soonest first, for example:

| | | |
| --- | --- | --- |
| Office printer | Off duty | 23:00 |
| Desk monitor and Speakers | Back on duty | Tomorrow at 07:00 |
| Garden fountain | Planned off duty: Wed, 13 Jan, 10:00 to 12:00 | Wednesday at 10:00 |
| Holiday mode ends | 6 devices | Friday at 00:00 |
| Projector | Trial ends | Saturday at 14:30 |

The other lines are *Watched again*, when you stop [working on a device](must-stay-on.md#working-on-it) at a time you gave, *Due back* for a device you [lent out](rules.md#lent-out), and *The rule decides again*, when a time you set by hand ends and nobody can know what the rule says then.

**Only what is certain is in the list.** A rule that looks at a plug, a person or another device has no lines, because nobody knows when that changes. Neither has a rule such as *between 23:00 and 07:00 and its plug is off*: it is not certain that the device goes off duty at 23:00. What Off Duty does know is the clock, dates, sunset and sunrise, the events of a calendar, and what you did by hand, such as a wake for an hour.

The list is short. Of each device it has the next time it goes off duty and the next time it is back, and there are never more than 8 lines. The [calendar](entities.md#the-calendar) has all the planned hours. Devices that do the same at the same moment share a line. A line of one device opens [its page](#the-page-of-a-device).

With nothing to tell, the section is not there. It is not shown while you search either.

### Your own layout

**Open and close.** Tap the heading of a section to close it, and again to open it. The heading, with its number and its mark, always stays. **Needs attention** opens again by itself when there is a problem that was not there when you closed it.

**Move.** Choose **Edit layout** beside the filters. Every section is now a tile, also one with nothing in it:

![Edit layout: the sections as tiles in three columns](images/layout.png)

- drag a tile to where you want it (on a touch screen by its handle), or use its arrows, which also work with the keyboard;
- **Reset layout** puts every section back in its usual place, for all screens. What you closed stays closed, and what you pinned stays pinned;
- **Done** shows the Overview again. Each move is saved at once.

**Needs attention** cannot be moved. A section with nothing in it is hidden, and is back in its place when it has something to show. While you search, the sections with a match are open, and closing one then is not remembered.

A layout is for the number of columns you made it with. Until you move something on a phone, the phone follows the order of your wide screen, row by row.

Home Assistant keeps all this with your user, as it does your language: it is the same in every browser and app where you log in, and other users have their own. Users who may only look can do it too: it changes nothing for anybody else.

### Figures at the top

Under the first line of the page are up to three figures. They are of the whole house, also while you search, and a line says so then. In [holiday mode](holiday-mode.md) they have a card of their own above **Off duty**. Home Assistant sends the page again every 15 seconds, so they follow what happens, and the day turns without loading the page again.

| Figure | What it is | Measured? |
| --- | --- | --- |
| **Pointless connection attempts avoided today (about)** | How often Home Assistant would have tried, and failed, to connect if Off Duty had not kept these integrations unloaded today | No: worked out, see below |
| **Unloaded in the last 7 days, set up again** | How often a device went off duty and its integration was unloaded, and how many of those were set up again after it | Yes: counted |
| **With a problem, of the devices that must stay on** | How many [must-stay-on](must-stay-on.md) devices are under **Needs attention** now, of all of them. Red when one of them is gone, switched off or has a value that is wrong or stuck, as the mark of that list. Not there when no device must stay on | Yes: the same devices as in the lists under it |

**How these are counted** under the figures says the same in short.

**The tries are an estimate, and nothing more.** An integration that is unloaded does nothing and writes nothing, so nobody can count the errors it would have made. Two things are known. Off Duty knows from when to when it kept each integration unloaded. And Home Assistant, when an integration cannot connect at setup, tries again after 5 seconds, then 10, 20, 40, 80, 160 and 320 seconds, and from then on every 10 minutes. The figure is the number of such tries that fit in each time an integration was unloaded, counting only the part that is in today. One hour unloaded is 11 tries, a whole day is 149.

So it is not the number of lines kept out of the log: Home Assistant writes these tries at the level *info*, which the log does not show unless you ask for it. What an integration writes by itself while its device is off differs from one to the next, and is not counted here. And an integration that stays loaded and asks its device by itself, every 30 seconds for example, tries more often than that, while one that only listens tries less. Read it as "about this many times something would have knocked on a door nobody opens".

- Today is the day in Home Assistant's time zone. The figure starts at 0 at midnight; an integration that is unloaded through midnight goes on from 0.
- It counts for each integration, not for each device: three devices on one integration are one.
- Only what Off Duty really unloaded counts. Not a device that is only marked, on trial, or held by a pause.
- A reload of Off Duty and a restart of Home Assistant keep the figure. The time Home Assistant is down is not counted. After a crash, the time that was going on is lost: the figure is then too low, never too high.

**The 7 days are counted.** A device that goes off duty and is unloaded counts once, and once more when it is set up again. Unloading it again after a restart of Home Assistant is no change, and does not count. These are the numbers of the [weekly summary](alerts-and-notifications.md#a-summary-once-a-week). The first line of the [Log](#log) leaves those out too. It can still differ a little: it also counts what was set up again after it went off duty more than 7 days ago. In the first week after the update to 1.0.0 the figure says *unloaded since* and the day the count began.

### Saved this month

A card at the end of the overview says about how much energy your devices did not use while they were off duty this month. **Every number on it is an estimate.** It is only there when at least one device has a figure, and not while you search.

**Off Duty did not save this energy.** Off Duty switches nothing off: your plug does, or you do. Off Duty only stops Home Assistant from trying to reach a device that is off. But it knows the hours each device was off duty, and a plug that measures power knows the rest.

Only a device whose rule has a plug that measures power gets a figure:

- a rule *Its plug draws less than*: the power sensor of that rule;
- a rule *Its plug is off*: the power sensor on the same device as the plug, when it has exactly one.

Each row shows the watts and the hours the figure is made of, so you can judge it: *about 11.5 W less while off, for 30 h* is 0.35 kWh. The card shows the five devices with the most; **Show all** shows the others.

| Number | Where it comes from |
| --- | --- |
| Power while on duty | The plug's 5-minute statistics of the last 14 days (or as many days as your recorder keeps), for the 5 minutes in which Off Duty's own sensor said the device was on duty. Of those the **low end** is taken: the value that only 1 in 5 of them is under |
| Power while off duty | The same statistics for the 5 minutes in which the device was off duty: the middle one. Often 0 W for a plug that is off, and the standby power for a device that sleeps |
| Watts less | The first less the second |
| Hours off duty | What `binary_sensor.off_duty_<device>` said, the same source as the [Timeline](#timeline), for each day of this month |
| kWh | Watts less × hours off duty, added up day by day |
| Money | kWh × the **Price of a kWh** in [Settings](#settings). Without a price there is no money: Off Duty never assumes one |

**Why the low end.** A printer that prints one hour a day draws a lot in that hour. Had it stayed on all night, it would not have printed: it would have stood idle. So the figure is what the device would have drawn doing nothing, the least it can be. A device that goes to sleep by itself after a while would have used less still, and one you would have used in those hours more. That is why every number says *about*.

10 minutes around every change between on duty and off duty are left out: the power moves before Off Duty notices.

**A device has no figure**, and **How this is counted** on the card says why, when:

- its plug does not measure power, or has more than one power sensor (Off Duty cannot know which one is the device);
- there is less than 2 hours of on-duty power or less than half an hour of off-duty power in the statistics. A device that was off the whole 14 days keeps the power that was measured the last time it was on;
- the plug measures more than 20 W while the device is off duty: that meter measures more than this device, the whole house for example;
- the device draws as much while it is off duty as while it is on.

**Devices behind the same plug** each show the figure of that plug. In the total it counts once.

A device whose rule has no plug in it, such as a rule with times only, is not on the card: nothing measures it.

- The month is the calendar month in Home Assistant's time zone, so the card starts empty on the 1st. In the first month the card says *Counted since* and the day.
- The statistics are read once a day, and when you open the panel and the last time is more than an hour ago. So the card can be an hour behind.
- The kWh of a day that is over stay what they were, also when the power of the device is measured differently later. They are kept for 62 days, because the recorder forgets after 10.
- Time of which nobody knows whether the device was off duty (Home Assistant was off, Off Duty was not running) counts for nothing: the figure is then too low, not too high.
- A device that is only marked off duty counts like any other. A device on trial, or held by a [pause](pause.md), is not off duty for Off Duty: those hours do not count, and when it was switched off in them its power of 0 W counts as power while on duty, which can only make the figure lower.
- There is no entity for this figure, on purpose: it is an estimate that can change afterwards, and it does not belong in Home Assistant's Energy dashboard.

### Search and filter

Above the lists is a search field. Type a part of a name, a room, an integration, a rule (*plug*, *sun*, the name of the plug a rule reads) a state (*off duty*, *must stay on*) or a word of your [note](rules.md#a-note-and-where-the-device-is-kept). Capitals and accents do not matter, and every word you type must be found, in any order: *office printer* finds the printer in the office. The key **/** puts the cursor in the field, and **Escape** empties it.

Under the field are the filters. The buttons show one list at a time: *Needs attention*, *Off duty*, *Waking up*, *On trial*, *On duty* or *Must stay on*. Each has the number of devices the search leaves in it. The two lists next to them narrow it to one room, or to rules of one kind. A filter is only there when the house has something to choose from: with all devices in one room there is no list of rooms. The search and the filters work together.

While you search, a line says how many devices are shown, for example *9 of 46 devices*, and every number in the headings counts only those. Lists that are closed are opened, so nothing that was found is hidden. Suggestions and the rules for labels and rooms are left out until you are done. The [figures at the top](#figures-at-the-top) stay those of the whole house, and say so. **Show all devices** clears the search and the filters.

The search stays as it is while you open a device, change its rule, or look at the log. It is gone when the page is loaded again.

### Several devices at once

**Select**, next to the filters, puts a box in front of every device. Tick the devices you mean, and a bar under the page says how many are chosen and what you can do with them:

- **Boot delay…** gives all of them the same boot delay. Leave the field empty to give them the default of the settings again. A delay that [gets longer by itself](how-it-works.md#a-boot-delay-that-gets-longer-by-itself) begins again from there.
- **Set off duty** puts all of them off duty by hand: until you wake them, until a date, or until they are seen again. Or [once, from one moment to another](rules.md#off-duty-once).
- **QR labels** makes a [label to print](#a-label-with-a-qr-code) for each of them. It changes nothing.
- **Stop watching** deletes their rules. It asks first, and says how many devices it is about.

Each change names the devices before anything happens, and saves all of them in one go. A device the change is not for is left as it is, and the question says which and why:

| | Left as it is |
|---|---|
| Boot delay | A device that must stay on (it is never set up again by Off Duty, so it has no boot delay), and a device that has its rule from a [label or room](rules.md#a-rule-for-a-label-or-a-room) (change that rule instead) |
| Set off duty | A device that must stay on, and one that is off duty already |
| Stop watching | A device that has its rule from a label or room: delete that rule, or take the label off the device |

Good to know:

- **Select all** at the top of each list ticks the devices of that list. While you [search](#search-and-filter), that is only the devices the search shows.
- With **Shift** held down, a click ticks every box from the last one you ticked to this one. With the keyboard, **Tab** reaches each box and **Space** ticks it.
- A device you ticked stays ticked when the search hides it. The bar then says so, for example *3 chosen · 1 not shown*, and what you do is for all 3.
- A tap on the device itself still opens [its page](#the-page-of-a-device).
- Stopping to watch several devices sets up the integrations that were unloaded for them, all at once and without the boot delay. There is **one** [Undo](#undo-after-deleting-a-rule) for all of them: it puts every rule back with what Off Duty knew, or none when one of the devices got another rule or was removed in the meantime.
- **Done** takes the boxes away again. Opening the Log or the Settings does too, and nothing stays ticked.

## The page of a device

Tap a device in the Overview, in **Coming up** or in the Timeline, and one page shows what is otherwise spread over the panel:

![The page of a TV: off duty because its plug is off, its rule, an NFC tag, the bar of the last 7 days and its log](images/device-page.png){ width="520" }

- **Its state** and why, with the buttons it has in the Overview, such as **Wake** or **Working on it**.
- **[Updates](#updates-that-wait)**, when one waits for it now.
- **[Why is it on duty?](#why-is-it-on-duty)**, or why it is off duty: closed until you open it.
- **[Uptime](must-stay-on.md#uptime)**, for a device that must stay on.
- **Rule**: what it says, whether it comes from a label or a room, the settings that differ from the usual ones, and your [note](rules.md#a-note-and-where-the-device-is-kept). With **Replace this device…** [another device takes its place](#replace-a-device).
- **[NFC tags](#nfc-tags)** that do something for the device.
- **[Outages](must-stay-on.md#outages-with-your-notes)**, with your notes on them, once a device that must stay on had one.
- **[Uptime by month](must-stay-on.md#month-by-month)** of a device that must stay on, for two years, with *Copy as text*. Users who may only look see it too.
- **The last 7 days**: the bar of the device from the [Timeline](#timeline).
- **Log**: the 10 newest lines about this device. **Show all** has the rest.

**Change rule** at the bottom opens [the editor](#the-editor) over the page. When you close the editor or save the rule, you are back on the page. The buttons **Review**, **Edit**, **Fix rule** and **Change rule** in the Overview go straight to the editor.

The page follows what happens while it is open, and it has an address of its own: `/off-duty?device=<device id>`. The easiest way to get it is to open the device and copy the address of the browser. Use it as a bookmark, or behind a button on a dashboard:

```yaml
type: button
name: Freezer
icon: mdi:fridge
tap_action:
  action: navigate
  navigation_path: /off-duty?device=0123456789abcdef0123456789abcdef
```

- **Back** closes the page, or what is open over it, one at a time. **Forward** opens the page again.
- Loading the page again shows the same device.
- For a device without a rule the page says *Off Duty does not watch this device*, with **Add a rule**. For one that was removed it says *This device is not in Home Assistant any more*.
- Somebody who [may only look](#who-sees-the-panel) can use the address too, and sees what they are allowed to see.

### Updates that wait

A device that was off for weeks often has a firmware update waiting when it is back. Its row then has the line *Update waiting: 8.1*, and its page has a part **Updates**, with one line for each update. **Open** shows Home Assistant's own dialog, where you read what is new and install it.

- **Off Duty never installs, skips or hides an update.** One that you skip in Home Assistant is not shown here any more either.
- The line is about now: it goes by the [update entities](https://www.home-assistant.io/integrations/update/) of the device, and one that is unavailable says nothing. For a device whose integration is unloaded, only [Look for updates](rules.md#a-minute-at-night-for-its-login-and-its-updates) can tell something, with the day it was seen. That one has no button, because its dialog cannot do anything until the device is back.
- A device that must stay on has no such line. Home Assistant tells you of its updates all the time.
- There is no message about it, and users who [may only look](#who-sees-the-panel) do not see it.

While an update is being installed, the integration of the device [stays loaded](how-it-works.md#while-an-update-is-being-installed).

### A label with a QR code

Which box are the Christmas lights in, and what is this plug for? **QR label** at the bottom of the page of a device makes a label to stick on it. Scan it with the camera of a phone, and the page of that device opens. For several labels at once, use **Select** in the Overview and then [**QR labels**](#several-devices-at-once).

On the label are the name of the device, its rule in words, and the code. You choose the rest:

- **Small** is 56 × 25 mm, for example for labels of 62 × 29 or 57 × 32 mm. **Large** is 90 × 48 mm, for example for 100 × 62 mm. With a very long address the label gets a little larger, so that a phone can still read the code. The size is under each label.
- **Rule** is on it unless you take the tick away. A long rule ends with …, and a large label has room for more of it.
- **Where it is kept** is only offered when you [wrote that down](rules.md#a-note-and-where-the-device-is-kept), and only on the label when you tick it: anybody who walks past can read a label. Your note is never on it.
- **Address in the code** is the one you have the panel open with. When Home Assistant knows other ones (*Settings → System → Network*, or Home Assistant Cloud), you can choose one of those. **The label only works where that address works**: one with an address at home, such as `http://192.168.1.10:8123`, opens on your own Wi-Fi and not elsewhere. When the address changes, print new labels.

**Print** opens the print window of your browser. On A4 or Letter the labels are side by side, with a line to cut along. On a label printer each label is a page of its own: choose the size of your labels as the paper size. Leave the scale at 100 %.

**Save picture** under a label saves it as a PNG file, or opens the menu for sharing on a phone that has one for pages like this. Use it for the app of a label printer, or when there is no print window: **the Home Assistant app for Android and iPhone has no way to print**. You can also open Home Assistant in the browser of the phone and print there.

Good to know:

- Whoever scans a label signs in to Home Assistant as usual, and sees what they [may see](#who-sees-the-panel). A user who may not see Off Duty gets no page of it: Home Assistant shows its own start page, or the panel says that they have no access. There is no password or token in the code, but anybody who scans it can read the address of your Home Assistant.
- The label shows the rule of the day you printed it. The page behind the code is always up to date.
- For a device that was removed, or has no rule any more, the page [says so](#the-page-of-a-device). A device that you remove from Home Assistant and add again can be a new one, which needs a new label.
- The code is made in your browser. Nothing is sent anywhere for it.
- Only administrators can make labels.

### NFC tags

Stick an NFC tag on the machine in the workshop, hold your phone to it, and Off Duty wakes the machine or sets it off duty. You need the Home Assistant app on the phone, or a tag reader that Home Assistant knows.

The tags are Home Assistant's own. Add them, write them and give them a name under *Settings → Tags*. A name helps: it is what you choose from here. Then open the page of the device in Off Duty and press **Link a tag**:

1. Choose the **tag**. The one that was scanned last is at the top, so for a tag without a name, scan it first and take the top one.
2. Choose what a scan does:

| Choice | What a scan does |
| --- | --- |
| **Switch between on duty and off duty** | Wakes the device when it is off duty, and sets it off duty when it is on duty |
| **Wake it** | The same as **Wake**: until its rule next changes. With the [switch](rules.md#wake-turns-a-plug-on) and the [scripts](rules.md#scripts-before-and-after) of its rule |
| **Set it off duty** | The same as **Set off** without an end: until somebody wakes it. When its rule says off duty anyway, because somebody woke the device or because it still waits some minutes, the rule decides again and nothing is set by hand |

A tag does one thing for one device. A device can have 5 tags. **Change** beside a tag has the other choices, and **Remove** takes the link away. The tag itself stays in Home Assistant.

**Who can use a tag.** The user who is logged in to the app on the phone that scans. They need what the button needs, so with [*Administrators only*](#who-may-control-it) the tag does nothing for anybody else. A reader on the wall has no user: nobody can tell who held the tag to it. It works for everybody while *Who may control it* is *Everybody*, and not at all with *Administrators only*. A scan that is refused changes nothing, and is only in the log of Home Assistant.

!!! warning "A tag is no lock"

    Every user of Home Assistant can read the ID of a tag there, and whoever has that ID can send a scan without holding the tag. So a tag does not prove that somebody stands at the device. The protection is *Who may control it*, not the tag. Off Duty itself never shows the ID: not in the panel, the log, a file of rules or the diagnostics.

Good to know:

- The log has the line *Its tag was scanned* with the name of the tag, and after it what happened.
- A second scan of the same tag within 5 seconds does nothing. Some phones send a scan twice.
- A device that must stay on has no tags, because it is never off duty.
- When you delete the tag in Home Assistant, its line here says so. **Remove the line too**: Home Assistant makes a tag again when it is scanned, and then it works here again.
- When you delete the rule of a device, its links go with it, and **Undo** brings them back.
- Links are not in a [file of rules](#rules-as-a-file). Importing a file leaves them as they are.
- Only administrators see the links and can change them. Somebody who can only look has the line in the log, without the name of the tag.

### Replace a device

A plug broke and you bought a new one, or you removed a device and paired it again. To Home Assistant that is another device, so without help it has no rule and its uptime starts from nothing. Open the page of the **old** device and press **Replace this device…** under its rule:

1. Choose the **new device**. It must be in Home Assistant already and have no rule of its own. One with exactly the same name is chosen for you.
2. When rules or settings use an entity of the old device, such as its switch or its power sensor, each one is listed with what takes its place. **Check these**: this changes every rule that uses them, also the rules of other devices.
3. Press **Replace**.

The new device gets:

- the rule with all its settings, its [earlier rules](#earlier-rules) and its [NFC tags](#nfc-tags), and its place in rules of other devices and in [modes](modes.md);
- the uptime with its months, the outages with your notes, its bars in the [Timeline](#timeline) and its lines in the log;
- the entities Off Duty made, with the same entity IDs. Dashboards, automations and their history go on.

What stays behind is about that moment or that piece of hardware: that it was set by hand, woken or lent out, an alert that is open, and the start times Off Duty measured.

Good to know:

- **There is no undo.** Off Duty changes nothing in Home Assistant itself: remove the old device there when you no longer need it, and point your own automations at the entities of the new one.
- It works when the old device was removed already, as long as you did not delete its rule. Off Duty then goes by the entities its rule names.
- A device that has its rule from a label or a room has no such button. Give the new one the same label or room.
- When the new device has no entity of that kind, change the rule that needs one first.
- Only administrators can do this.

## The editor

![The rule editor](images/editor.png)

The sentence at the top says what the rule does, and what it would do right now. It changes while you edit.

A link of the form `/off-duty?edit=<device id>` opens the editor of that device. The *Change its rule* choice on a [Repairs issue](alerts-and-notifications.md#solving-it-from-the-issue) uses it.

### What happens next

A rule with times of day, dates or the sun shows **What happens next** under the sentence: a bar of today from midnight to midnight with the hours the rule holds, and one line such as

*Off duty today at 23:00 · back on duty tomorrow at 07:00 (+ 60 s boot delay) · nothing on Sat, Sun*

It follows what you type, and nothing is saved until you press **Save**.

For a new rule, **Start from an example** fills in the editor for you: a TV behind a plug, Christmas lights, an office printer in the week. See [Start from an example](rules.md#start-from-an-example).

With an AI in Home Assistant, **Describe it in a sentence** fills in the editor from your own words, also for a rule you already have. See [Describe it in a sentence](rules.md#describe-it-in-a-sentence), which also says what is sent.

- The times are in the time zone of Home Assistant, not of the phone or computer you look at it with. Sunset and sunrise come from Home Assistant too.
- A [wait before unloading](rules.md#wait-before-unloading) is counted in: with a wait of 30 minutes, a window from 23:00 gives *today at 23:30 (after waiting 30 min)*. A window that is shorter than the wait never has the device off duty. With [another wait at other hours](rules.md#another-wait-at-other-hours) it is the wait of the hour the rule begins to hold.
- The boot delay is named and not added: the rule ends at 07:00, and the integration is set up that many seconds later. With [Start early](rules.md#start-early) it says when the integration starts instead: *(set up at 06:57)*.
- *nothing on Sat, Sun* names the days on which no off-duty period begins. A day that is off duty from start to end is not named.
- On the two nights a year the clocks change, a time that is skipped begins when the clocks jump, and a time that comes twice begins twice.
- Dates, and times that [skip weeks](rules.md#every-other-week), or that treat [public holidays](rules.md#public-holidays) in their own way, are looked for up to a year ahead, everything else for a week.
- With public holidays from a Workday sensor nobody knows the days to come. Where that makes a difference the line says *at the earliest* or *at the latest*, and ends with *the public holidays to come are not known*.

Nobody can know ahead when a plug is switched off, a number passes its limit, somebody leaves, an event starts, a template turns true or somebody uses an entity or comes into a room, or an access point goes down. A rule that has such a condition next to a time says what it can:

| The rule | It says |
|---|---|
| A time **or** a plug | *Off duty today at 23:00, or sooner when its plug is off · back on duty tomorrow at 07:00 at the earliest* |
| A time **and** a plug | *Off duty today at 23:00 at the earliest, and only when its plug is off · back on duty tomorrow at 07:00 at the latest* |

With another wait at other hours, a plug that goes off shortly before 23:00 can have begun a longer wait than the one that starts at 23:00. The line then adds the last moment that is possible: *tomorrow at 00:00 at the latest, if a wait began earlier*.

A rule for [an entity that was not used for a while](rules.md#when-an-entity-was-not-used-for-a-while) says when its hours are over if nobody uses the entity until then: *Off duty today at 21:40 at the earliest*. Nobody knows when it is used again, so the timeline and the calendar leave it out. A rule for [an empty room](rules.md#while-a-room-is-empty) does the same with its minutes.

On the bar, hours in which the rule only holds if such a condition does are striped. What is [planned once](rules.md#off-duty-once) for the device stands behind it. A rule without any time, date or sun condition has no other preview, and neither has the sun rule with a height: how high the sun will stand is not worked out ahead.

- **Off on purpose** or **Must stay on** decides what kind of device it is. See [Rules](rules.md) and [Must stay on](must-stay-on.md).
- For a must-stay-on device, **Alert when its battery is low** and **Alert when it goes quiet** are [two warnings](must-stay-on.md#low-battery-and-gone-quiet) about a device that still shows as available. Each shows what the device says now, and the battery also [about how long it lasts](must-stay-on.md#how-long-the-battery-lasts), when that can be told.
- **Alert when a value is wrong** is for a must-stay-on device that answers but does not do its work, such as [a freezer that gets warm](must-stay-on.md#a-value-that-is-wrong). **Alert when a value is stuck** under it is for one that [says the same for days](must-stay-on.md#a-value-that-is-stuck), such as a thermometer that hangs.
- **Include all devices of this integration** makes the other devices of the same integration follow this rule. See [Rules](rules.md#include-all-devices-of-an-integration).
- **Try it first** puts the rule [on trial](rules.md#try-a-rule-first) for a number of days: Off Duty notes what the rule would do and unloads nothing. For a rule on trial it shows what was seen so far.
- **Warn when its signal gets weaker** is under *More options* of a must-stay-on device that has a [sensor for its signal](must-stay-on.md#a-signal-that-gets-weaker). When it cannot be turned on, the line says why.
- **More options** has the device's own boot delay, with [how long the device needed](how-it-works.md#how-long-a-device-needs) on its last starts and a longer delay to use when it was too short. [Ready when it answers](how-it-works.md#ready-when-it-answers) ends that delay as soon as the device answers on the network, and [Make it longer by itself](how-it-works.md#a-boot-delay-that-gets-longer-by-itself) lets it follow the starts. It also has [Wait before unloading](rules.md#wait-before-unloading): how long the rule has to hold first. *If it does not start* is how many times Off Duty [tries to start its integration](how-it-works.md#if-the-integration-does-not-start). [Only mark it](rules.md#only-mark-it) keeps the integration loaded: the boot delay and the tries then go, because nothing is set up again. [Start early](rules.md#start-early) sets the integration up some minutes before a rule with times, dates, the sun or a calendar ends. [Start after](how-it-works.md#one-device-after-another) names devices that have to be back first. [While it is off duty, also switch off](rules.md#switch-automations-off-too) is a list of automations that are switched off with the device and on again when it is back. [Before it goes off duty, run and When it is back, run](rules.md#scripts-before-and-after) each start a script of yours. [Also stop an app](rules.md#stop-an-app-too) stops an app of Home Assistant that only this device needs, and starts it before the device is back. [Remind me to charge its battery](rules.md#remind-me-to-charge-its-battery) takes a number of days off duty. [Keep its login alive and Look for updates](rules.md#a-minute-at-night-for-its-login-and-its-updates) let its integration run for a minute at night. [Put on a to-do list](rules.md#a-season-checklist) is for what to do when it goes off duty for a season and when it is back. [Note and Where it is kept](rules.md#a-note-and-where-the-device-is-kept) are for your own words. It also says whether Off Duty can unload its integration or only mark the device.
- **Copy as YAML**, near the bottom of *More options*, shows the rule [as an automation](#copy-as-yaml).
- **Outages** lists [the outages of the device](must-stay-on.md#outages-with-your-notes) with your notes on them, and [what they have in common](must-stay-on.md#what-the-outages-have-in-common). It is only there once a must-stay-on device had one.
- **Earlier rules** lists what the rule was before, to [use one of them again](#earlier-rules).
- **Use this rule for other devices too** saves the rule for more devices at once. See [Rules](rules.md#one-rule-for-several-devices).
- **Stop watching** deletes the rule. The device and its entities stay in Home Assistant, and an unloaded integration is set up again. A device with a label or in a room that has a rule gets that rule instead, and stays watched.

The editor of a [rule for a label or a room](rules.md#a-rule-for-a-label-or-a-room) is the same, without *Must stay on* and the choices that are for one device. On top it lists the devices that get the rule and the ones that are left out. **Delete rule** stops watching all of them.

### Test on the past

**Test on the last 10 days** answers the question *would this rule have been right?* for the rule in the editor, before you save it. Off Duty reads the history that Home Assistant kept and shows two bars from 10 days ago to now:

- **Off duty with this rule**: when the rule would have had the device off duty.
- **It was really off**: when every entity of the device was unavailable.

Under the bars it says how well the two fit, such as *Right 7 of 9 times. 2 times it was still on. 1 time it was off while the rule had it on duty.* A test saves nothing and changes nothing: no rule, no line in the log, no device that goes off duty. When you change the rule, the answer goes away until you test again.

How the times are counted:

- **Right**: a period in which the rule has the device off duty, and it was off. The first or last 5 minutes do not have to fit, because many integrations notice an outage late.
- **Still on**: the device was there for more than 5 minutes of such a period (half of it, for a period shorter than 10 minutes).
- **Off while the rule had it on duty**: an outage of 10 minutes or more outside those periods. The boot delay after a period is not counted.
- **Cannot be told**: for part of such a period nobody knows whether the device was on.

What stays empty or striped:

- **Empty** is time that is not on record: Home Assistant was not running, the entity is left out of the recorder, the device was not there yet, or the recorder already deleted it.
- While Off Duty had the integration of the device unloaded, its entities are always unavailable, so nobody can tell whether the device was really off. Those hours are empty too, and the text says how many there were. A device that is watched already therefore has fewer hours to test on than a new one. The minutes in which an integration [started early](rules.md#start-early) count with them.
- **Striped** is time that depends on a condition the past does not tell: a template, a device that does not answer on the network, an access point that is down, another device that is off duty, or the switch for automations. An attribute that Home Assistant leaves out of its records, such as the elevation of the sun, is striped too, and so is the time an [exception](rules.md#exceptions) like that could have changed. For a rule with [public holidays](rules.md#public-holidays), so are the days nobody can say were one. A rule that has only such conditions has no button, and neither has *Must stay on* or a rule for a label or a room.

For a rule that is only [times of day](rules.md#between-two-times-of-day), the same every week and without exceptions, the test also looks for times that fit better. When it finds some, it shows them with their own count, and **Use these times** fills them in and tests again. You still decide whether to save.

What you should know:

- The recorder keeps 10 days unless you changed that. With fewer days, the bars begin later and the text says so.
- For [an entity that was not used for a while](rules.md#when-an-entity-was-not-used-for-a-while) the count begins at the first state on record. Until those hours are over or somebody used it, the bar is empty. The time Home Assistant was off is not counted, except after a crash: the recorder does not know then how long that was.
- For [an empty room](rules.md#while-a-room-is-empty) the test reads the sensors that are in the room now, also for the days before you put them there. While one of them has nothing on record and no other one is on, the bar is empty.
- Only the rule is tested. *Set off*, *Wake*, holiday mode and a pause in those days play no part, and with *Include all devices of this integration* only the device you are editing is looked at.
- Calendar events are read as they are in the calendar now. An event that was moved or deleted since then counts as it is today.
- Of an entity with very many changes, only the newest 100,000 are read, and the time before them stays empty. For [an attribute](rules.md#an-attribute-of-the-entity) it is the newest 20,000.
- Each open panel runs one test at a time, and one that takes longer than 30 seconds is stopped without an answer. Only administrators can run one.

### Why is it on duty?

For a device that has a rule already, the editor also has **Why is it on duty?**, or **Why is it off duty?** when it is. Open it to see every condition of the rule with its own answer. For a rule with more than one condition it is open by itself.

Each condition has a tick when it holds and a cross when it does not. Under it stands what Off Duty goes by:

- What it reads now: *TV plug is on now*, *Alex is home now*, *Somebody is in Study now* with the sensor that says so, *Shed access point is there now*, *192.168.1.40 answers now*.
- **Holds in 4 min if this lasts**: it is true already, but has to last some minutes. Off Duty's own count is shown, so it also is right after a restart.
- **The rule keeps its last answer**: what it reads is unavailable. The tick or cross is the answer from before that.
- Since when the answer is what it is, when Off Duty saw it change.
- **Next change**: when it begins or stops to hold, for times of day, dates, sunset and sunrise, and for a calendar in the next 24 hours. Nobody knows that of a plug.

The [exceptions](rules.md#exceptions) of the rule stand below them, under **Never off duty**. There a tick means the exception holds, and that keeps the device on duty.

**Still missing** then names the conditions that have to come true for the whole rule to hold. With *or* one of them is enough, with *and* it takes all of them.

A rule is not all that counts. Below the conditions stands what goes before the rule or keeps the integration loaded, when there is such a thing:

- The device was woken, was set off duty by hand, or is on holiday, a [mode](modes.md) decides for it, or an exception of its rule holds. These go before the rule, in [this order](rules.md#what-goes-first).
- Something is [planned once](rules.md#off-duty-once) for later.
- The [wait before unloading](rules.md#wait-before-unloading) is still running, the rule is [on trial](rules.md#try-a-rule-first), or Off Duty is [paused](pause.md).
- The integration is being set up again, or did not start and is tried again.
- The integration [starts early](rules.md#start-early): it runs already although the device is still off duty, it did not start yet, or the early start was called off because the rule no longer seemed to end then.
- The device is off duty, but its integration stays loaded: another device on it is in use (it is named), the device is only marked, the integration is a hub that is never unloaded, a rule reads one of its entities, it is disabled, or unloading it failed.
- Home Assistant is still starting.

What you should know:

- It is about the rule as it is **saved**. Once you change something in the editor, a line says so. The sentence at the top is the one that follows what you type.
- It follows what happens while it is open. Looking changes nothing: no wait begins or ends.
- A device that has its rule from a label or a room shows the same when you click it in the overview.
- A device that must stay on has no conditions, so there is nothing to explain. What is wrong with it is in the overview.
- Only administrators see it, because it shows states of other entities.

### Copy as YAML

Would you like to see a rule as an automation, or take it further by hand? **More options** in the editor of a saved rule has **Copy as YAML**. It shows a text for the automation editor: make a new automation, choose *Edit in YAML* in its menu, and paste. Nothing is saved or changed by looking at it, and it is a copy: when you change the rule later, the automation stays as it is. To move rules to another Home Assistant, use [Export](#rules-as-a-file) instead.

There are two kinds:

- **On its own** works without Off Duty. It uses Home Assistant's own triggers and conditions, and keeps a helper on for as long as the rule holds. Make that helper first, of the type *Toggle*: the first lines of the text have the entity ID it needs. Hang on it whatever you like. It cannot take the place of Off Duty, because Home Assistant has no action that unloads an integration.
- **With Off Duty** starts when Off Duty takes the device off duty and when it is back, with [the triggers of Off Duty](automation-examples.md). It works for every rule. For a device that must stay on it starts when the device goes missing or its switch is turned off. It only shows a notification: put your own action in its place.

The lines with a `#` at the top say what is not in it or works differently. Waking, setting by hand, pause, holiday mode, alerts and the boot delay never are, and neither are the wait of the rule and what it switches or runs. Home Assistant leaves these lines out when you save the automation.

The one on its own only exists when it does the same as the rule. Otherwise the panel says why there is none, and does not give half of it:

- Rules that only Off Duty can judge: set by hand or with a switch, must stay on, another device is off duty, not used for a while, a room is empty, its access point is down, no answer on the network.
- A template. Copy that from the editor yourself.
- Times that are not the same every week, public holidays, and a word in the events of a calendar.
- A condition that has to last some minutes, when it is not the only one or is turned round.
- Minutes before or after sunset or sunrise, when that is on another day at some time of the year where you live.
- An attribute with a text, and a state that looks like the ID of a helper: Home Assistant compares those in another way.

The text names your devices and the entities of the rule, and nothing else you wrote: no note, and not where a device is kept. Read it before you post it anywhere. **Copy** needs the browser's permission. When it does not get it, the text is selected and you copy it yourself. Only administrators can open it.

### Earlier rules

Did a rule work better before you changed it? The editor of a rule has the fold **Earlier rules**, near the bottom, as soon as the rule was changed once. It lists the last 10 versions, with the current one at the top. Each says in one sentence what the rule was, when it was saved, and what else is different from now, such as the boot delay or the note.

**Use again** first shows what would change, as *Now* and *After*, and saves nothing yet. Does the earlier rule do more than take the device off duty, such as turn a switch on or run a script, and the rule of now does not? Then it says so at the top. Press **Use again** there and the rule is saved, with a bar to [undo](#undo-after-deleting-a-rule) it.

- **Every change counts**, wherever it was made: here, for several devices at once, by an import, from a suggestion or under *Configure*. A restart, an update of Off Duty, or an entity that [got another ID](rules.md#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable) is no change. An earlier rule follows a new entity ID as well. Saving a rule without changing it adds nothing.
- **The whole rule comes back**, with the settings, the note and the place where the device is kept that it had then. A wait begins again. A device that was set off duty by hand is not any more when the earlier rule is of another kind. A [trial](rules.md#try-a-rule-first) that is over by now starts again, for 7 days.
- **Something it uses is gone?** The list names the entity, script or automation that is not in Home Assistant any more, and that rule cannot be used again.
- **A [saved condition](rules.md#saved-conditions)** is shown and comes back as it is today, not as it was then: a change of one is no new version of its rules. Was it deleted? Then the list says so, and that rule cannot be used again.
- **A rule for a label or a room** has its own list, in its own editor. A device that gets its rule from there has none.
- **When you stop watching** the device, its earlier rules go too. *Undo* brings them back.
- **What was there before.** The first version kept is the rule you had when this came to Off Duty, and it says *From before earlier rules were kept*.

Only administrators see them. They are kept in Home Assistant's own storage and are in its backups, but not in a [file of rules](#rules-as-a-file). The [diagnostics](troubleshooting.md#what-to-send-with-an-issue-report) only have how many there are.

### Undo after deleting a rule

After **Stop watching**, **Delete rule**, **Remove** or **Delete mode**, and after deleting a [saved condition](rules.md#saved-conditions), a bar at the bottom says what was deleted, with an **Undo** button. It stays for 10 seconds and then goes away by itself. While the pointer or the keyboard focus is on it, it waits a little longer. With the keyboard, the button is the first stop after the tabs.

**Undo** puts back:

- the rule exactly as it was, with every setting in it, and for a label or a room in its old place in the order;
- what Off Duty knew about each device that had the rule: since when it is off duty and why, how long its conditions have held, the tries to start its integration, a wake that is going on, what was set by hand or for a holiday, a trial and what it has seen, the measured start times, when the rule was last used, and for a must-stay-on device its uptime figures, its outages with your notes, an open alert and work that is going on.

So a device that was off duty is off duty again a moment later, with the same *since*.

What you should know:

- Deleting a rule sets an unloaded integration up again **at once**, without the boot delay, and undo unloads it again. The log shows both, as they happened.
- An alert that was open is shown again, without a second notification.
- The Off Duty entities of the device are removed with the rule and made again by the undo, with the same entity IDs.
- What you did after the delete stays as it is now: a device that got the rule of its label or room in the meantime and that you then set off duty or woke by hand is not put back to how it was before.
- Undo is refused, and nothing changes, when the device or the label or room got **another rule** in the meantime, or when the device was removed from Home Assistant. The bar says so.
- Delete two rules within those seconds and each gets its own bar, up to three.
- Off Duty keeps the deleted rule in memory for 30 seconds, and not through a restart of Home Assistant. After that, make the rule again: its [earlier rules](#earlier-rules) are gone as well.
- A rule removed in Home Assistant's own settings (*Settings > Devices & services > Off Duty > Configure*) has no undo.

## Timeline

![The Timeline tab](images/timeline.png)

A bar for each watched device over the last 7 days, today included. With **30 days** and **A year** above the bars you see [further back](#30-days-and-a-year). The days are the days where Home Assistant is, with a line at each midnight; in a week with a clock change one day is an hour wider or narrower.

| Colour | What it means |
|---|---|
| Blue | On duty. |
| Grey | Off duty. For a device that must stay on: somebody was [working on it](must-stay-on.md#working-on-it). |
| Red | For a device that must stay on: it had an alert. At least 2 pixels wide, so a short one shows. |
| Empty | Not known. See below. |
| Striped, in the bar under it | The hours of the rule. |
| Accent colour, in the bar under it | A time that is [planned once](rules.md#off-duty-once) and is going on or begins later today. |

**The hours of the rule** are drawn for what is known ahead: times, dates and the sun with offsets. When the rule has more than that, such as *between 23:00 and 07:00 and when the plug is off*, the stripes are the hours in which it can hold. A rule with nothing of the kind (a plug, a person, an entity) has its sentence only. So a device with a night rule should be grey where the stripes are, and you see at once on which night it was not.

For a rule with [public holidays](rules.md#public-holidays), a day nobody can tell anything about is drawn as an ordinary day. A note under the bars says so. With a Workday sensor that is every day from before you chose it, and every day to come.

The name of a device opens [its page](#the-page-of-a-device). The search field and the lists of rooms and rules are those of the [Overview](#search-and-filter), and what you typed there is still typed here.

The same bars can be on a dashboard, for the devices you choose: see [the card with the timeline](dashboard-card.md#timeline).

**Where it comes from.** Home Assistant's recorder, which keeps what Off Duty's own sensors said: `binary_sensor.off_duty_<device>` and, for a device that must stay on, `binary_sensor.off_duty_<device>_missing`. Nothing is read until you open the tab, and it is read again when you open it again or after 5 minutes.

**Not known** is time Off Duty will not guess about:

- Before the recorder's oldest line of the sensor. The recorder keeps 10 days unless you changed that, and a new device only has history from the day it got its rule. Its row says *Known from* and the day.
- While Home Assistant was off, and while Off Duty was not running.
- All of it, when the sensor is disabled: *No history*. A sensor you left out of the recorder is known from its last change, or from the last restart of Home Assistant.

A gap shorter than 2 minutes between two times the sensor said the same is closed: every change of a rule reloads Off Duty for a second. A bar has at most 96 stretches. A device that changed more often than that has its shortest stretches drawn together with the one before, and its row says so; the hours and the number of periods a screen reader reads out are counted before that, so they are exact.

**An alert is not an outage.** The red of a device that must stay on begins when the alert was raised, after the minutes you set, not at the second the device went. The [uptime figures](must-stay-on.md#uptime) count from the first second.

### 30 days and a year

Above the bars you choose how far back they go: **7 days**, **30 days** or **A year**. Users who may only look can choose as well.

For 30 days there is a column for each day, and for a year a column for each week, from Monday to Sunday. The height of the whole column is the whole day or week:

| Part of the column | What it means |
|---|---|
| Grey, at the bottom | Off duty. For a device that must stay on: somebody was working on it. |
| Blue, above it | On duty. |
| Red, at the very bottom | For a device that must stay on: it had an alert. A short one is drawn a little higher than it is, so you see it. |
| Empty | Not known. Today and this week are empty at the top until they are over. |

Under the name is what it comes to, such as *213 h off duty, 31% of the time*. The time is the time that is known, so days nobody counted make no difference.

**Off Duty counts this itself**, because the recorder keeps 10 days unless you changed that. It starts empty on the day you install the version that has this, and a line under the bars says since when it counts. Nothing is made up for the time before, and a day that was not counted is empty and not *on duty all day*. That is also why the last days can be empty here while the bars of 7 days have them.

- Time in which Home Assistant was off or starting, or in which Off Duty did not run, is not known.
- The count is written once an hour, when Home Assistant stops and before a backup. After a power cut up to an hour is missing.
- A day is a day where Home Assistant is. The day on which the clock changes has 23 or 25 hours, and a full column is that many hours.
- At most 460 days are kept for each device, in the file `.storage/off_duty.daily`. With 200 devices that is a little over 1 MB.
- The days belong to the device and not to its rule. When you delete the rule they are not shown any more, and when the device gets a rule again they are back, with the time in between not known. They go when they are too old, a month after the device was removed from Home Assistant, or when you remove Off Duty.

An alert is counted from the moment it was raised, as in the bars of 7 days. The [uptime figures](must-stay-on.md#uptime) count from the first second.

### What if it were another time

Above the bars you can ask which devices are off duty at another time: choose a date and a time, up to a year ahead, and press **Show**. The time is the time where Home Assistant is. Nothing is changed by asking.

| | |
| --- | --- |
| **Off duty** | Certain, from what is known now. Under the name is why: its rule, *Set by hand*, *Holiday mode*, *Off duty once* or *A mode is on*. |
| **It depends** | Nobody can know it ahead. Under the name is what it hangs on, such as *Depends on: TV plug*. |
| **On duty** | Certain as well. This list is folded. Under the name is its rule, or what keeps it on duty: *Its wait is not over then*, *Woken by hand*, *Its rule is on trial* or *Off Duty is paused*. |

Only what decides at that moment counts. A device with the rule *between 23:00 and 07:00 and its plug is off* depends on the plug at 23:30, and is on duty for certain at noon.

**What is known ahead** is the clock, dates, the sun, the events that are in a calendar now, public holidays as far as your source knows them, and what was done by hand: a wake, a pause, [holiday mode](holiday-mode.md), a time that is [planned once](rules.md#off-duty-once), or a device set off duty, each until the end that was given. The exceptions and the wait of a rule are counted in, and a device that follows another one goes by what that one does. A plug, a person, a number, an access point, a template or an address is never known ahead.

**What is not counted** is what somebody does until then, rules and events that are changed, a holiday or a mode that starts by itself, an outage, and the boot delay. A pause, or a device set off duty, without an end is taken to go on. A holiday that [started by itself](holiday-mode.md#start-by-itself) ends when somebody is home, so its devices are under *It depends*. So are the devices of a [mode](modes.md) that is on, unless their rule says the same as the mode. Devices that must stay on are left out, because they are never off duty.

**When the clocks change**, a time can be missing on that day, or come twice. For a missing time you see the moment the clocks change. Of a time that comes twice you see the first, with a button for the second.

The answer stays until you ask again. When a rule was changed since, or somebody did something, it says so. The search and the filters above the page narrow it down as they do the bars.

## Log

![The Log tab](images/log.png)

The last 500 things Off Duty did, each with the reason. On a busy system that is a day or two.

After a restart of Home Assistant, every integration is loaded again, and Off Duty unloads the ones of devices that are still off duty. That is one line for all of them, *Unloaded again*, with the names of up to three devices. Nothing changed for these devices, so the figures above the list do not count them.

Above the list:

- **All** and **Problems**: every line, or only what went wrong. Each has the number of lines.
- **Every device**: choose one device to see only its lines. The list has every device the log has a line about, also one you deleted since, and *Off Duty* for the lines about Off Duty itself. It is not shown while the log is about one device only.
- **CSV**: downloads the lines you see, with the filters applied, as a file for a spreadsheet. A line *Unloaded again* for several devices is a line for each of them there.

The newest line about an outage of a must-stay-on device has the button **Note**, and shows [what you wrote about it](must-stay-on.md#outages-with-your-notes).

While a filter is on, a line says how many lines are shown, and **Show all lines** takes the filters off.

### The CSV file

The file is named `off-duty-log-` plus the date, for example `off-duty-log-2026-06-01.csv`. It is made in your browser from the lines on the page. Excel, LibreOffice and Numbers open it as it is (UTF-8, with a comma between the fields).

| Column | What it has |
| --- | --- |
| `time` | The moment with its offset from UTC, for programs: `2026-06-01T14:10:03+01:00` |
| `local_time` | The same moment on your clock, for a spreadsheet: `2026-06-01 14:10:03` |
| `device` | The name on the page |
| `device_id` | The device's id in Home Assistant. Empty for a line about no device |
| `action` | What happened, as a fixed word that is the same in every language: `unloaded`, `set_up`, `not_back` |
| `what` | The same in the words of the page, in your language |
| `why` | The reason, as on the page |
| `problem` | `yes` for a line that is red on the page, otherwise `no` |

Your notes on outages are not in the file. The names of the columns and the words in `action` do not change with your language. The clock is the one the panel uses: the time zone of your browser, or the one of Home Assistant when your profile says so.

- A name or reason that starts with `=`, `+`, `-` or `@` gets a `'` in front in the file. A spreadsheet would otherwise read it as a formula.
- In the Home Assistant app on a phone the download may not start: that depends on the app. Open Home Assistant in a browser to download the file.

## Settings

![The first part of the Settings tab: the list of sections, the boot delay, must-stay-on devices, where alerts go, and modes](images/settings.png)

The list of sections beside the page stays in view and marks where you are. Choose one to go there. On a phone it is a row at the top that scrolls sideways.

| Setting | Default | Range |
| --- | --- | --- |
| Boot delay | 60 s | 0 to 900 s |
| [Time between two starts](how-it-works.md#several-devices-at-once) | 0 s (together) | 0 to 30 s |
| Alert if it is still unavailable after | 10 min | 0 (off) to 1440 min |
| Must-stay-on devices: alert after | 5 min | 1 to 1440 min |
| Must-stay-on devices: one alert for one cause | On | On or off |
| Where alerts go | Repairs only | Any notifier |
| Buttons on phone alerts | On | On or off |
| Repeat every | 0 (once) | 0 to 168 h |
| When nobody reacts | Off | Any notifier, after 5 to 240 min (15 to begin with) |
| Report after a power cut | On | On or off |
| Report after a holiday | On | On or off |
| Tell me when a battery runs out soon | Off | On or off |
| Look ahead before a device comes back | 7 days | 0 (off) to 30 days |
| Do not disturb | Off. 22:30 to 07:00 when you turn it on | On or off, and two times of day |
| Modes | None | Up to 8 [modes](modes.md) of your own: here you make the first one |
| Saved conditions | None | Up to 20 [conditions with a name](rules.md#saved-conditions), for several rules |
| Public holidays: where they come from | Not set | A calendar or a Workday sensor |
| Weekly summary | Off | On or off, a day of the week and a time |
| Suggest devices | On | On or off |
| Show the reason in the integration's name | Off | On or off |
| Energy that was not used: price of a kWh | 0 (no money shown) | 0 to 1000, in the currency of Home Assistant |
| Sensor for the internet | Not set | A binary sensor that is on while there is a connection |
| Outside watchdog | Not set | An address that Off Duty calls every 5 minutes |
| Other houses | None | Up to 3 other Home Assistants to look at |
| Who sees the panel | Administrators only | For each other user: *Not shown* or *Can look* |
| Who may control it | Everybody | *Everybody* or *Administrators only* |

*Save* appears as soon as something changed.

**One alert for one cause** sends one alert that names the hub or the integration when its must-stay-on devices go missing together, not one for each device. [When alerts are grouped, and when not](alerts-and-notifications.md#one-alert-for-one-cause).

**Sensor for the internet** is for devices that work through the cloud. While it is off, they share the alert *The internet is down* when they go missing. Under the field you read what it says now. It is about this house, so it is not in a [file of rules](#rules-as-a-file). [Which sensor to choose, and what it changes](alerts-and-notifications.md#the-internet-is-down).

**Outside watchdog** calls an address every 5 minutes while Home Assistant and Off Duty work, so that a service outside can warn you when that stops. It is saved at once, and the address is not shown again. [How to set it up](alerts-and-notifications.md#outside-watchdog).

**Other houses** shows administrators how Off Duty is doing in another Home Assistant, in a section of the overview. It only looks. [How to set it up](other-houses.md).

**When nobody reacts** sends an alert about a must-stay-on device to other places too, when nobody has reacted to it for a number of minutes. The places are of this house, so they are not in a [file of rules](#rules-as-a-file). [Which alerts, and what counts as a reaction](alerts-and-notifications.md#when-nobody-reacts).

**Report after a power cut** sends one message when Home Assistant went down without warning and several devices were gone after that: when it was, and which devices are not back. [When it comes, and how sure it is](alerts-and-notifications.md#after-a-power-cut).

**Report after a holiday** sends one message when a holiday of a day or more is over: how many devices were off duty, the outages of what must stay on, about how much energy was not used, and what is not back. [What is in it, and when it comes](holiday-mode.md#when-you-are-back).

**Tell me when a battery runs out soon** sends one message when the battery of a must-stay-on device will probably be under its limit, or empty, within 2 weeks. [What it goes by](alerts-and-notifications.md#a-battery-that-runs-out-soon).

**Look ahead before a device comes back** sends one message when a device comes back from 10 days or more off duty within this many days, and something will be in the way: a login, a battery, an entity its rule uses. When nothing is wrong, nothing is sent. [What it looks at](alerts-and-notifications.md#before-a-device-comes-back).

**Do not disturb** keeps warnings and other messages that can wait until the hours are over, and then sends them as one. A must-stay-on device that is gone, or that has a value that is wrong or stuck, is still told at once, and repeated as you chose. [What waits and what does not](alerts-and-notifications.md#do-not-disturb).

**Weekly summary** sends one notification a week, to the places the alerts go to, with what Off Duty did and what needs a look: new suggestions, rules that cannot work or were not used, and devices that did not come back. [What is in it](alerts-and-notifications.md#a-summary-once-a-week).

**Price of a kWh** is for the money on the card [Saved this month](#saved-this-month). It is the kWh times this price, nothing more: no standing charge, no day and night rate. While no device has a figure this month, the card is not on the overview and there is no money to see: the setting then says what a figure takes. It is not written to a [file of rules](#rules-as-a-file).

**Show the reason in the integration's name** helps when you look at *Settings → Devices & services*. Home Assistant only says *Not loaded* there, so Off Duty puts the reason behind the name, for example *Living room TV (off duty: its plug is off)*. The integration gets its own name back before it is loaded again, when Home Assistant stops, and when you turn the setting off or remove Off Duty. A name you change in the meantime is kept. The overview card of the integration still only counts the entries that are not loaded.

### Where public holidays come from

For rules with times that are [different on a public holiday](rules.md#public-holidays). Choose one of these:

| | A calendar | A Workday sensor |
| --- | --- | --- |
| Where to get it | Home Assistant's [Holiday](https://www.home-assistant.io/integrations/holiday/) integration adds one for your country or region. Any other calendar works too | Home Assistant's [Workday](https://www.home-assistant.io/integrations/workday/) integration |
| What counts | **Every event** in it, whatever its name: an all-day event, or one that takes up at least half of the day. So use a calendar with nothing else in it | A day that is no workday although its weekday is one |
| Known ahead | Yes, for more than a year | No, only today |
| On a Saturday or Sunday | Known | **Not known**, unless you count that day as a workday in Workday. It is then an ordinary Saturday or Sunday |

Choose the calendar when you can. *What happens next*, the timeline and `calendar.off_duty` then know the public holidays ahead.

Under the field you read what it says today and when the next one is. An event you add to the calendar is read within 15 minutes. You cannot choose Off Duty's own calendar, the calendar of Workday (it shows the days that are worked), or a Workday sensor that is about another day or that counts holidays as workdays. When the entity is renamed, Off Duty follows it.

The setting is about this house, so it is not in a [file of rules](#rules-as-a-file). An import says so for a rule that needs it: *asks about public holidays: choose in Settings where those come from*.

### Check the rules

**Check now**, near the bottom of the Settings tab, looks at every rule and says which ones do nothing, and which ones may work against something else in your home. It only runs when you press the button, it changes nothing, and what it found is gone when you close the panel. Only administrators see it.

It looks 12 months ahead, at every hour of every day. Each finding says why, shows the rule, and has a button that opens it in the editor.

**Not right**: these rules cannot do what they are for.

| It says | For example |
|---|---|
| *Never holds in the next 12 months: its days and times never come together* | On weekends **and** from 1 to 3 March, in a year in which those are weekdays |
| *Never holds in the next 12 months: whenever it could, one of its exceptions stands in the way* | Between 23:00 and 07:00, never between 22:00 and 08:00 |
| *Can never hold: TV plug would have to be two things at once* | The plug is off **and** the plug is on |
| *Holds all the time in the next 12 months, so with this rule a device never comes back on duty* | Between 08:00 and 20:00 **or** between 20:00 and 08:00 |
| *Never goes off duty in the next 12 months: the rule holds for 2 h at most, and its wait is not over by then* | Between 12:00 and 14:00, after a wait of 3 hours |

**Worth a look**: these can be just as you want them, so read them as a question.

| It says | What it may mean |
|---|---|
| *Follows Living room TV, and has a part of the rule of Living room TV as well. That part adds nothing* | The part can go, or you meant other hours for this device |
| *Goes off duty when Office plug is off. That is the switch of Network switch, which must stay on* | Two devices share a plug, and their rules want different things from it |
| *The automation "Evening lights" turns Printer plug on at 19:00, when this rule needs it off* | The rule has hours and a plug, and an automation ends it every day |
| *The automation "Good night" can switch Freezer plug off, and this device must stay on* | Leave the plug out of that automation. An automation that also turns the plug on again, such as one that restarts a router, is not named |
| *While Garage light is off duty, Off Duty can unload the integration of Garage plug. That is the switch of this device, and then nobody sees whether it is on* | The switch of a must-stay-on device is of an integration that Off Duty may unload for another device. Choose **Only mark it** in the rule of that other device |
| *While Garage light is off duty, Off Duty can unload the integration of Garage pump. That is the spare for this device, and then it cannot be turned on* | The same for a [spare](must-stay-on.md#a-spare-that-takes-over). The editor refuses such a spare when you choose it, but the other device may have got its rule later |

After you change a rule, what was found about it goes away. Press **Check now** again to see whether it is right now.

**When it says nothing.** The check only tells what is certain, so *Nothing found* is no proof that every rule does what you meant.

- A plug, a person, an event in a calendar, a template and a [public holiday](#where-public-holidays-come-from) can go either way. A rule is only called wrong when that holds whatever they do.
- Of an automation it reads the actions that name an entity, and the triggers at a fixed time. It leaves out templates, scripts, scenes, actions for a whole room, steps that are turned off, and automations that are off. When an automation has conditions of its own, it does not say at what time it turns something on.
- Rules on [trial](rules.md#try-a-rule-first), rules for a label or a room without devices, and rules with [a problem](troubleshooting.md#a-rule-that-cannot-work) that is on the overview already are left out. It says how many.
- Rules that were [not used for a long time](suggestions.md#a-rule-that-is-not-used) are under the suggestions, not here.

### What your rules need

Before you take a plug, a hub or a calendar out of your home, look here: **Show**, near the bottom of the Settings tab, lists everything your rules use, with the rules that hang on it. Only administrators see it, and it changes nothing.

Each line is one thing, with the number of devices, labels, rooms and settings that use it. The most used is at the top. Open a line to see who uses it and what for, and press a name to go to that device, rule or setting.

- **Used by a rule**: plugs, sensors, persons, calendars, scripts, automations and other devices that a rule names, and what holiday mode, [modes that start by themselves](modes.md#start-by-itself), public holidays and the sensor for the internet read. A plug is one line, also when one rule looks at its switch and another at its power. A label or room is here with the devices that have their rule from it. A room is also here with the rules that wait [until it is empty](rules.md#while-a-room-is-empty), and so is each presence or motion sensor in it.
- **Hubs and integrations**: no rule names these, but a device with a rule, or a plug that a rule looks at, is connected through that hub or belongs to that integration, as far as Home Assistant knows it. An integration is only listed when two or more need it.

Something that is not in Home Assistant any more is in the list too, with *not found* behind its name.

The list shows ten lines of each part, and *Show all* the rest. With more than ten things there is a search field, which also finds the names of the devices that use them: type *printer* to see everything the printer needs. When you change a rule, the list follows.

What is not in it:

- What a template reads. A template can look at anything, and at something else tomorrow. The list says how many rules have one.
- An address a rule waits for an answer from, because that is not in Home Assistant.
- An entity of the device itself.
- Where alerts are sent.

### Rules as a file

At the bottom of the Settings tab: **Export** and **Import**. For a backup before you try something, for a second house with the same devices, or to show your rules to somebody. The [rule gallery](rule-gallery.md) has files that work in any home.

**Export** downloads `off-duty-rules-<date>.json`: every rule and the settings.

| In the file | Not in the file |
| --- | --- |
| Every rule of a device as it is saved, with its [note](rules.md#a-note-and-where-the-device-is-kept) | Where a device is kept, and its serial numbers, MAC and IP addresses |
| Of each device: its name, the integration it is of, its manufacturer and model, and its ID in this Home Assistant | Anything of an integration's own configuration: passwords, tokens, keys |
| The rules for labels and rooms, with the name of the label or room | Where alerts are sent (your phones), [who sees the panel](#who-sees-the-panel), [where public holidays come from](#where-public-holidays-come-from) , the [sensor for the internet](alerts-and-notifications.md#the-internet-is-down), the address of the [outside watchdog](alerts-and-notifications.md#outside-watchdog) and your [other houses](other-houses.md) |
| Your [modes](modes.md): name, picture, what each does, and its devices | Which of them are on, and the persons, the zone, the calendar and the hours with which one [starts by itself](modes.md#start-by-itself) |
| Your [saved conditions](rules.md#saved-conditions), with their names | |
| The settings: boot delay, alert times, the weekly summary, suggestions, and the rest of this tab | The log, and what Off Duty knows about each device (since when, tries, uptime, outages and your notes on them), and [earlier rules](#earlier-rules) |
| The version of Off Duty and the date | Holiday mode, a pause, what you set by hand |

!!! warning "Read the file before you post it"
    A rule is exported as it is. So the file names the **entities** your rules read (`switch.tv_plug`, `person.anna`, a calendar), the **automations** they switch off, the **address** a *does not answer* rule asks, and the full text of your **templates** and **notes**. Device names are in it too. Open the file in a text editor and take out what you do not want others to see before you put it on a forum.

**Import** asks for a file and then shows what it would do. Nothing is saved before you press the button in that dialog.

- **Rules for devices found here** are ticked. It says how many are new and how many replace a rule you have now. Only plain rules are here: rules that take their own device off duty and do nothing else.
- **Rules for labels and rooms** are ticked too, when they are plain in the same way.
- **Rules that do more than take their device off duty** are not ticked, and each one says what it would do. Tick this only when you want Off Duty to do that:
    - *would switch … on again whenever it is off* (or *after an outage*): a must-stay-on rule with a switch. The switch is named, with its entity ID.
    - *would turn … on when somebody wakes the device*: a rule with a [switch for a wake](rules.md#wake-turns-a-plug-on) that the device's rule does not have already. The switch is named, with its entity ID.
    - *would turn … on by itself for an event in the calendar*: a rule with a [plug for an event](rules.md#wake-it-for-an-event), which the device's rule does not have already.
    - *would start the device over the network*: a rule with [Wake it over the network](rules.md#wake-it-over-the-network), which the device's rule does not have already.
    - *would start … when the device goes off duty* (or *when the device is back*): a [script](rules.md#scripts-before-and-after) that the device's rule does not start already. The script is named, with its entity ID.
    - *would stop the app … while the device is off duty*: an [app](rules.md#stop-an-app-too) that the device's rule does not stop already. The app is named as the Supervisor knows it, for example `a1b2c3d4_printer_server`.
    - *would put items on …*: a [checklist](rules.md#a-season-checklist) that the device's rule does not have already, or with other lines. The to-do list is named, with its entity ID.
    - *would turn … on when the device is gone*: a must-stay-on rule with a [spare](must-stay-on.md#a-spare-that-takes-over). The spare is named, with its entity ID.
    - *would switch off the automation … while it is off duty*: the automations are named. Ones the device's rule switches off already are not counted.
    - *would unload the whole integration with N more devices*: the rule includes the other devices of the integration.
    - *would unload its integration: today it is only marked*: the rule you have now only marks the device.
    - *would end its trial: today it unloads nothing*: the rule you have now is only [being tried](rules.md#try-a-rule-first).
    - *changes a rule of a device that must stay on*: any change to such a rule is here, also one that looks harmless, such as a rule without the switch that turns the device on again.
    - *would let Off Duty take it off duty: today it must stay on*.
- **Rules that read something that is not here** are not ticked: an entity of the rule is not in this Home Assistant. You can import them; Off Duty then [points them out](troubleshooting.md#a-rule-that-cannot-work) as rules that cannot work until the entity is there.
- **Rules that contain a template** are not ticked. Home Assistant runs a template, so read it (the rules are shown under the ticks) and only import one when you know what it does. A template is not worked out before you import it.
- **Rules for devices not found**, **rules that cannot work here** and rules that are **the same already** cannot be ticked. They are left out.
- **Modes** are ticked, on one line that says what each of them does here. A mode with a name you have already is replaced, and one that is on stays on. Devices that are not found here, have no rule here or must stay on are left out of it, and so is a mode with no devices left or one that would be the ninth. A mode that starts by itself where the file is from has only its switch here, until you choose the persons or the calendar: the line then says *when it starts by itself is not in the file*. A mode that is replaced keeps how it starts by itself here.
- **Saved conditions** come with the rules that use them, and the dialog names the ones that are new here. Is the same one here already, or one with the same name that looks at the same? Then the rule uses that one. One with the same name that looks at something else is never replaced: the one of the file gets a number behind its name, such as *School holidays 2*. A saved condition that no rule of the import uses is left out.
- **The settings too** is not ticked. Under it is each setting the file would change, as it is now and as the file has it, for example *Must-stay-on devices: Alert after: 5 min → 1,440 min*. Settings that are the same already are not listed. Where alerts are sent is never changed by an import, and neither is [holiday mode by itself](holiday-mode.md#start-by-itself): a file never turns it on, and never carries its calendar or persons.

A rule can be under one tick only, and the tick that asks the most of you wins. So a rule under *do more* also says when it contains a template or reads something that is not here.

The rules you can import are shown under the ticks as text, to read. Characters that cannot be seen but change how a text reads (the ones that turn the direction of writing around, and control characters) are written out there, for example `\u202e`, so a template cannot look different from what Home Assistant would run.

What an import does, and does not do:

- Rules that are **not in the file** stay as they are. An import never deletes a rule.
- A rule of the file **replaces** the rule the same device, label or room has now. [Where the device is kept](rules.md#a-note-and-where-the-device-is-kept) stays as you wrote it here.
- A device is found by its ID (the same Home Assistant, also after a restore), and else by its **name and integration**, when exactly one device here has both. Two devices with the same name are told apart by manufacturer and model. If that still leaves a doubt, the rule is left out: Off Duty does not guess.
- Every rule is checked as if you had made it in the editor. A rule that reads an entity of the integration it would unload, a calendar or a person that is not here, an automation that is not here, or an address outside your network is left out, with the reason.
- Everything you ticked is saved **together**, or nothing is. If one rule is refused at that moment (a template that does not work, for example), the dialog says which, and nothing was changed.
- A bar at the bottom offers **Undo**, as after deleting a rule. It puts the rules and settings back exactly as they were, as long as nothing else was changed in the meantime.

A file must be one that Off Duty wrote: a file with keys it does not know is refused as a whole, and a single rule with a key or a value it does not know is left out. A file from an **older** Off Duty is brought up to date as an update would do it. A file from a **newer** Off Duty is refused: update Off Duty first.

The limits of a file:

| Limit | What happens above it |
| --- | --- |
| 1,000,000 characters | The file is refused |
| 2,000 rules for devices, and 2,000 for labels and rooms | The file is refused |
| 6 conditions and 3 groups in a rule, 20 automations, 7 weekdays | That rule is left out |
| Text that cannot be saved again: half of a character (`\ud800`), or a number such as `NaN` or `1e999` | The file is refused |

An undo of an import does not undo what you did after it: maintenance you started or ended on a must-stay-on device, and a device you set off duty or woke by hand, stay as they are now.

## Who sees the panel { #who-sees-the-panel }

Only administrators see Off Duty, until one of them says otherwise. In **Settings**, the card **Who sees the panel** lists the users of Home Assistant:

| User | What they see |
| --- | --- |
| An administrator | *Everything*. This cannot be changed here. |
| Any other user | *Not shown* (the default), or *Can look*. |

Choose *Can look* for a user and press *Save*.

**What somebody who can look sees.** The **Overview**, the **Timeline** and the **Log**, with *Read only* at the top. The search, the filters and the CSV file of the log work. That is all:

- No button that changes anything: no *Add*, *Wake*, *Set off*, *Pause*, *Holiday mode*, *Working on it*, *Undo* or *Select*, no switch on a [mode](modes.md), no way to plan or take back a time that is [planned once](rules.md#off-duty-once), which they do see, and no *Done* on a [battery to charge](rules.md#remind-me-to-charge-its-battery) or a [device to run](rules.md#remind-me-to-run-it): they read the line, without the button and without what to do. A tap on a device opens [its page](#the-page-of-a-device) with its state, uptime, rule, timeline and log, and without **Change rule**, *Why is it on duty?*, the settings of the rule and the outages. They can [pin](#pinned-devices) devices for themselves, and ask [which devices are off duty at another time](#what-if-it-were-another-time). That answer has nothing they do not see elsewhere: a device that is lent out is *Set by hand* there too.
- No **Settings** tab. The settings, where alerts go, and the list of users are not sent to their browser at all.
- No suggestions and no first time guide: those are things to decide.
- No [other houses](other-houses.md): who may look there is decided in that house.
- No export. A [file of rules](#rules-as-a-file) names entities, addresses and templates, and stays with administrators.
- What an administrator wrote about a device, [the note and where it is kept](rules.md#a-note-and-where-the-device-is-kept), is not sent, and neither are its [earlier rules](#earlier-rules). Neither are the [notes on its outages](must-stay-on.md#outages-with-your-notes), or to whom a device is [lent](rules.md#lent-out), or until when: they read *Set by hand*. Their [Coming up](#coming-up) says nothing about it either. On the day it should be back, their log has *Due back* with the name of the device. What needs a look [before a device comes back](alerts-and-notifications.md#before-a-device-comes-back) is not sent either: their log only says that something does.
- Four things of a rule are not sent either: the text of a [template](rules.md#while-a-template-is-true), the word a calendar rule looks for in the names of events, the address a rule asks for an answer, and what [an attribute](rules.md#an-attribute-of-the-entity) has to say. The overview then says *during events of Shift rota*, *when its address does not answer for 3 min* and *when Receiver (Source) is …*.
- In the **Log**, the lines *Alert not sent*, *Unload failed* and *Could not turn it on* come without their reason. That reason can be what another integration said when it failed, and where the alert was going. The same goes for *Rule updated* when the switch [a wake turns on](rules.md#wake-turns-a-plug-on) got another entity ID: which switch that is, is not told either. The three lines about [a spare](must-stay-on.md#a-spare-that-takes-over) do not name it, and nor does anything else they see. That a device is [woken over the network](rules.md#wake-it-over-the-network) is only told by the line *Wake-up signal sent*, never with an address. Which [scripts](rules.md#scripts-before-and-after) your rules start is left out completely: there is no line for a script in their log, and no word about one that is gone. The two lines about [a checklist](rules.md#a-season-checklist) say neither which to-do list nor what is on it, and the lines about [an app](rules.md#stop-an-app-too) do not say which one. The line *Looked for updates* does not say which one is waiting. Every other line reads as it does for you.

**What they do see** is what the overview says in words. That names the entities, people, calendars, labels and rooms your rules use, and the automations Off Duty switched off. The card *Saved this month* shows the money too when you gave the price of a kWh, so they can work out that price.

Home Assistant itself checks this, not the page: every panel command that changes something is refused for a user who is no administrator, whatever sends it. The [actions](actions-and-events.md) are not part of that: as with most integrations, any user who is logged in can call `off_duty.wake`, `off_duty.pause` and the others, for example with a button on a dashboard, until you change [who may control it](#who-may-control-it). The same goes for the [entities](entities.md): every user can see them, and the `reason` of an off duty sensor names the address of a rule while that rule holds.

!!! warning "The sidebar entry is then there for every user"
    Home Assistant shows a sidebar entry to administrators only, or to everybody: it cannot show one to some users. So while at least one user *can look*, **Off Duty is in the sidebar of every user**. Only the ones you chose see what is in it. Everybody else gets one line, *You have no access to Off Duty*, and nothing about your devices. Set everybody back to *Not shown* and the entry is for administrators only again. The same happens by itself when the last user who could look is deleted or made inactive.

**Taking it back.** Set the user to *Not shown* and save. A panel they have open goes blank at once and says they have no access.

**A user who changes.** Somebody who is made an administrator sees everything, and is taken off the list: if they are an ordinary user again later, they see nothing until you choose *Can look* for them again. A user who is deleted or made inactive is taken off the list too.

**Waking a device** is not part of this. Somebody who should be able to wake a device, and nothing more, gets the [dashboard card](dashboard-card.md) or a [Wake button](entities.md#wake-button-and-switch) on a dashboard. When others have to [ask for a wake](#ask-for-a-wake), a user who can look has the button **Ask** on each device that is off duty.

Who may look is kept in this Home Assistant only. It is never written to a file of rules, and the diagnostics download only says how many users were chosen.

## Who may control it { #who-may-control-it }

Only administrators can change rules and settings. The [actions](actions-and-events.md) and [switches](entities.md) of Off Duty are for everybody who is logged in, as with most integrations. In **Settings**, the card **Who may control it** changes that:

| | Everybody (the default) | Administrators only |
| --- | --- | --- |
| Pause and resume, start and end a holiday, start and end work on a must-stay-on device, say that somebody is on an alert, set a device off duty by hand, plan that ahead, and clear or take that back | Every user | Administrators |
| All switches of Off Duty: paused, holiday, [modes](modes.md), by hand, and the one of the rule [A switch says so](rules.md) | Every user | Administrators |
| Wake a device, with the action, the Wake button, the [dashboard card](dashboard-card.md) or [voice](voice.md) | Every user | Every user, or administrators when the others [have to ask](#ask-for-a-wake) |
| Wake a device or set it off duty with an [NFC tag](#nfc-tags) | Everybody who scans it | As above, by the user of the phone. A reader without a user can do neither |
| Turn on the switch a rule names for that, by waking the device | Every user | Whoever may wake it |
| Start the script a rule names for when the device is back, by waking it | Every user | Whoever may wake it |
| Start the script a rule names for before it goes off duty, by setting it off duty | Every user | Administrators |
| Start the [app](rules.md#stop-an-app-too) a rule names, by waking the device | Every user | Whoever may wake it |
| Stop the app a rule names, by setting the device off duty | Every user | Administrators |
| Have the [checklist](rules.md#a-season-checklist) of a rule put on its to-do list, by setting the device off duty until a date | Every user | Administrators |

The line about the switch is only for devices where an administrator chose one under [Waking turns this on first](rules.md#wake-turns-a-plug-on). Everybody who can wake such a device then turns that switch on, also a user whom Home Assistant does not let control the switch itself. They can turn on no other switch, and never turn one off. Do not choose a switch there that others may not turn on, such as one for a heater.

The same goes for the two lines about a script: they are only for devices where an administrator chose [scripts](rules.md#scripts-before-and-after). Such a script runs without a user, so it can do things that the person who woke the device may not do. Do not choose a script there that others may not start.

Somebody who is refused reads that only an administrator can do this, and nothing changes. On the dashboard card the holiday switch cannot be pressed by them, and says *Administrators only*.

**Automations keep working**, also when something another user did set them off. A **script** is different: Home Assistant runs it as the user who started it, so a script with `off_duty.pause` in it is refused when an ordinary user starts it from a dashboard. To let everybody do that one thing, have the button change a helper, and an automation react to the helper.

The [buttons on phone alerts](alerts-and-notifications.md) are not part of this: whoever gets the alert can use them. You choose which phones get alerts, and can turn the buttons off.

This setting is never written to a file of rules, so importing a file cannot change it. Neither is the next one.

### Ask for a wake { #ask-for-a-wake }

The games console is off duty until the evening, and somebody wants it now. Turn on **Others ask before a device is woken**, which is there once you chose *Administrators only*. It is off until you do. From then on only administrators can wake a device, and everybody else asks:

1. On the [dashboard card](dashboard-card.md), and in the panel of a user who [can look](#who-sees-the-panel), each device that is off duty has **Ask** in the place of **Wake**.
2. The administrators get a message on their phones, *Sam asks: wake Games console*, with three buttons: **30 minutes**, **Until its rule changes** and **No**. In the panel the request is at the top of **Needs attention**, with **Answer** and the same three choices.
3. The first answer counts. The other administrators see who gave it, in the place of the request. Whoever asked sees *waiting for an answer*, and then that the device wakes up, that the answer was no, or that nobody answered.

A yes is the same as **Wake** in the panel, with the [switch](rules.md#wake-turns-a-plug-on) and the [scripts](rules.md#scripts-before-and-after) of its rule.

**Who can ask for what.** A user who can look at the panel, for every device in it. Any other user, for the devices whose off duty sensor they may read in Home Assistant, which are the ones their card shows. An administrator does not ask, and neither does an automation.

**Which phones get it.** Only phones with the Home Assistant app that are in the first list under **Where alerts go**, and only when the user who is logged in to that app is an administrator. Any other place in the list gets nothing: a notify group, a mail, or the phone of somebody who is no administrator. When no such phone is found, the request is only in the panel. The same goes when **Buttons on phone alerts** is off, and during [Do not disturb](alerts-and-notifications.md#do-not-disturb): it is not sent afterwards either.

**Limits.** One open request for each device. A user can ask 5 times an hour, and all users together 15 times. A request ends after an hour, and when the device comes back on duty for another reason.

What you should know:

- Everything is looked at again when a button is pressed: the request must still be open, the press must come from the user whose phone it was sent to, that user must still be an administrator, and the device must still be off duty. If not, nothing happens. The app asks to unlock the phone first.
- The **action** `off_duty.wake`, the **Wake button** and a wake by **voice** are refused for other users as well. Automations keep working. So does anything that has no user, such as a voice satellite, or a phone button in an automation of your own.
- A **wall tablet** that is logged in as an ordinary user has *Ask* too. The request then has the name of that user, not of who stands in front of it.
- **Only administrators see who asked and who answered**, in the message, in the panel and in the log. Users who can only look have the lines *Asked to wake it*, *Wake allowed*, *Wake refused* and *Request ended* in their log, without a name.
- Requests are in memory only. A change of a setting keeps them, a restart of Home Assistant ends them.

## First time guide

The first time anybody opens Off Duty, a short walk through opens by itself. It has three steps.

1. What Off Duty does, in two sentences.
2. The devices that go off with a plug, found in your history: up to 3, the surest first. Each says what it goes by, for example *Goes offline when TV plug turns off · 6 of 6 times*. The ones that fit nearly every time are ticked. Tick the ones that are off on purpose and choose **Use these**. With nothing ticked the button says **Next**, and nothing is saved.
3. What was saved, and where to go from here.

What you should know:

- **Only what you tick is saved.** Each ticked device gets the rule its suggestion comes with: *Its plug is off*, or *Its plug draws little power*. It is the rule you would get from **Review** and **Save** in the overview, with the same checks, and with none of the extra options turned on. All of them are saved in one go.
- **Only plugs.** A suggestion for a time of day, for a label or for a device to watch is not offered here: those need a look first. The guide says how many more are waiting under **Suggestions** in the overview. See [Suggestions](suggestions.md).
- **Nothing found yet?** Off Duty first looks through your history 2 minutes after a start. If you are there sooner, the guide looks at once. With nothing to offer it says so, and you can [add a device yourself](quick-start.md).
- **Skip**, **Done**, the Escape key and a tap next to it all close the guide, and each counts as seen: it does not open by itself again, on any screen or for any user of this Home Assistant.
- It never opens for somebody who already has a rule. An update of Off Duty does not bring it.
- To see it again: **Settings**, at the bottom, **First time guide**, **Open**.
- A rule from the guide is a rule like any other: change it in the editor, or stop watching the device, which can be [undone](#undo-after-deleting-a-rule) for a few seconds.

## Languages

The panel is in 21 languages: English, Brazilian Portuguese, Czech, Danish, Dutch, Finnish, French, German, Hungarian, Italian, Japanese, Korean, Norwegian Bokmål, Polish, Portuguese, Russian, Simplified Chinese, Spanish, Swedish, Turkish and Ukrainian. It uses the language of your profile. Norwegian Nynorsk gets the Bokmål texts, and any other language gets English. Dates, times and numbers follow your profile in every language. The [dashboard card](dashboard-card.md), the Repairs issues and the settings are translated too, and notifications use the language of Home Assistant.

Blueprints, the events in Off Duty's calendar and this site are in English only. You can [speak to Assist](voice.md#sentences) in 18 of the languages.

### Help with a translation

**Native speakers have not checked the translations.** They were written with care and with the words Home Assistant itself uses in each language, but a native speaker will find sentences that read stiff or wrong. Corrections are welcome, one word or a whole language:

- The quick way: [correct a text](#correct-a-text) in the panel itself.
- Or [open an issue](https://github.com/tempus2016/off-duty/issues/new/choose) that says the language, the text as it reads now and how it should read. That is also the way for the settings, notifications and names of entities, which are not in the panel.
- Or change the files in a pull request. A language has two, named after its code in Home Assistant (`sv`, `ja`, `pt-BR`):
    - `custom_components/off_duty/www/i18n/<language>.json`: the panel and the dashboard card. The English text is the key. A text with a number has the plural forms of the language (`one`, `few`, `many`, `other`).
    - `custom_components/off_duty/translations/<language>.json`: the settings, the names of entities, Repairs issues, actions, notifications and the answers to Assist.
- Keep every `{placeholder}` as it is, and do not translate the name Off Duty. The tests fail when a text or a placeholder is missing.
- Use one phrase for *off duty* and one for *on duty* everywhere in a language, and Home Assistant's own words for integration, device, entity, automation, label and Repairs. Write them down first, as a short word list, and the rest follows from it. A change to one of these words belongs in every text that has it.

[Contributing](https://github.com/tempus2016/off-duty/blob/main/CONTRIBUTING.md#texts-and-translations) has the rules for texts in the code.

### Correct a text

When the panel is in one of the 20 translated languages, **Settings → Translation** has *Correct a text*. English has it not, because the other languages are made from it.

1. Press **Start**. A bar appears at the top of the panel. From now on a tap chooses a text and presses nothing.
2. Tap the text that reads wrong. A dialog shows the English text and the translation. When several texts are in the same place, you choose which one.
3. Write a better one and press **Open the issue**. GitHub opens in a new tab with everything filled in.
4. Read it there and send it. You need a GitHub account, and everybody can read what you send.

- **To go to another page or open a dialog**, press *Choose a text* in the bar. Buttons work again, and the bar stays. Press it once more when you see the text.
- **All texts here** lists every text of the page or the dialog, with a search field. Use it with a keyboard or a screen reader, and for a text you cannot tap, such as the choices of a list.
- **By keyboard**, Enter or Space chooses the text of the button or field that has the focus. Escape stops the choosing.
- **Done** ends it. So does leaving the panel or loading the page again.
- **Keep what is between braces**, such as `{name}`. Off Duty fills something in there, and the dialog does not go on without it.

**What is sent.** Off Duty sends nothing: it only opens a page. That page gets the English text, the translation, your better text and the code of the language. It gets the texts as they are in Off Duty's files, with `{name}` in them. The names of your devices, rooms and entities, your notes and your addresses are never in it, unless you write them yourself.

**When Off Duty cannot tell** which text it is, it says so and offers nothing. Names, numbers and dates are not its own texts, and neither is what Home Assistant writes, such as an error of an integration. The [dashboard card](dashboard-card.md) uses many of the same texts, but you can only choose them in the panel.

Users who may only look have no Settings, so they do not have this.
