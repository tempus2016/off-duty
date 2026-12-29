# Holiday mode

Holiday mode puts several devices off duty until you are back. For rules that are different on a public holiday, see [Public holidays](rules.md#public-holidays).

![The holiday mode dialog: a last day away and a list of devices](images/holiday.png)

1. On the Overview, choose **Holiday mode**.
2. Choose your **last day away**. Leave it empty to end it yourself.
3. Tick the devices, and choose **Start**.

The devices are off duty whatever their rule says. On the day after your last day away, or when you choose **End now**, the rules decide again. Off Duty remembers your choice for next time.

- **Change** lets you alter the day or the devices while it is on.
- A device you had already set off duty by hand keeps its own end date.
- A time you [planned once](rules.md#off-duty-once) stays planned. When the holiday ends before it does, the device stays off duty until the planned end.
- [Must-stay-on](must-stay-on.md) devices cannot be chosen, and keep their alerts.
- **Wake** on one device takes it out of the holiday. [Wake for a while](rules.md#wake-for-a-while) only pauses the holiday for that device: at the end it is off duty again.

Holiday mode does not switch anything off. It tells Off Duty that these devices are off on purpose.

For other occasions, such as guests or a workshop that is closed, make a [mode of your own](modes.md). For a second home that rests while nobody is there, make a mode that [starts by itself](modes.md#a-second-home).

## Before you go

Under the last day the dialog lists what is worth a look while you can still do something about it, the most serious first:

| The list says | When |
| --- | --- |
| Off Duty is paused | The [pause](pause.md) has no end, so a holiday would unload nothing |
| Nobody gets an alert | A device must stay on, and no place for [alerts](alerts-and-notifications.md) is chosen, or none of them is there any more |
| An open alert or warning of a [must-stay-on](must-stay-on.md) device | It is missing, switched off, quiet, stuck, or has a wrong value or a weaker signal |
| A must-stay-on device is being worked on | The [work](alerts-and-notifications.md#while-you-work-on-a-device) has no end. Nobody is told about the device until you say that it is done |
| A low battery of a must-stay-on device | It is under the limit in its rule, or at 20% or less when the rule has none |
| The battery will probably be empty before you are back | You chose a last day, and the [forecast](alerts-and-notifications.md#a-battery-that-runs-out-soon) ends before it. It is an estimate |
| A plug is still on | It is the plug of a device you ticked: the one that a wake turns on, or the one whose *off* is in its rule |

The list follows the devices you tick and the day you choose. Choose a line to open [the page of the device](the-panel.md#the-page-of-a-device); when you close that, the dialog is as you left it. When there is nothing, it says *Nothing needs a look before you go*.

It is only a list. **Start** works whatever is on it, and Off Duty switches nothing off for you. A plug that also feeds a must-stay-on device, or a device that stays on duty, is not on it. Neither is work or a pause that ends by itself, nor a rule that is [on trial](rules.md#try-a-rule-first), because a holiday puts that device off duty all the same.

## From a dashboard or an automation

`switch.off_duty_holiday` is on while a holiday runs. Turning it on starts a holiday for the devices you last chose, without a last day; turning it off ends it. The [dashboard card](dashboard-card.md) has this switch, and [Entities](entities.md#the-holiday-switch) says exactly what it does. Before you have chosen devices once in the dialog above, it cannot be turned on.

## Start by itself

Holiday mode can start without you. It is off until you turn it on: open **Holiday mode** on the Overview, tick what you want under **Start by itself**, and choose **Save** (that saves, and starts nothing now) or **Start**.

- **When everybody has been away for** some hours, 24 unless you change it (1 to 720). Under it you choose **who has to be away**: everybody Home Assistant can locate, or only the persons you tick. A house sitter you do not tick does not count.
- **During events of a calendar**: it starts when an event begins and ends when the event is over. With **Only events with the word**, only events with that word in their name count, for example *holiday*.
- **End when the first person is home**: a holiday that started by itself ends as soon as one of those persons is home, also when the calendar event is still going on. The devices are then set up after their boot delay, as always.
- **Already when somebody is on the way home**: see [Ready when you walk in](#ready-when-you-walk-in). Off until you turn it on.

The devices are the ones you ticked in the same dialog. Must-stay-on devices are never part of it.

While such a holiday runs, the Overview says *Started by itself*, with since when everybody is away or the name of the calendar. **End now** ends it.

### Ready when you walk in

Devices need their boot delay before they work again, and with [Start after](how-it-works.md#one-device-after-another) they come one after the other. With **Already when somebody is on the way home** the holiday ends while you are still on the road, so the devices can be ready when you walk in. You choose how near you have to be: 1 to 50 km, or 1 to 30 miles, depending on the units of your Home Assistant. It begins with 5 km (3.1 miles).

It is only for a holiday that started because **everybody was away**. A holiday you started yourself is yours. In one that a calendar started, or while an event of your holiday calendar is going on, the event says that you are away, so only somebody at home ends it.

Somebody is on the way home when Off Duty has seen all of this from their phone, or another tracker with a place on the map:

1. They were outside the distance during this holiday.
2. They came nearer twice, one after the other, each time by at least 300 m and by more than the accuracy of the positions.
3. They are now within the distance.

| What happens | What Off Duty does |
| --- | --- |
| You come home | The holiday ends on the way. Phones send their place every few minutes at most, so on a short trip it can still be at the door |
| One of you comes home, the others stay away | The holiday ends, as it does when the first person is home |
| You stay near home the whole time, or work there | Nothing: you were never outside the distance |
| The GPS is wrong once | Nothing. One wrong position is never enough |
| A place is not accurate (over 500 m), or more than half an hour older than the next one | It does not count |
| You drive past, or stop near home | The holiday ends, because nobody can know where you are going. When nobody is home **an hour** later, it comes back for the same devices, without the ones you woke in the meantime. After that only somebody at home ends it, so it does not go on and off all evening |
| Home Assistant restarts | Off Duty follows everybody from the start. Who is still far away is seen again; who was nearly home ends the holiday at the door |
| Your phone is only seen by the router | Nothing: a router knows no place. The holiday ends when you are home |

You are told when the holiday ends this way, and when it comes back.

**Where you are stays private.** Off Duty looks at the places Home Assistant already has, and only while such a holiday runs. It never stores, logs or shows a place, a distance, or who it was: the Log says *Somebody is on the way home* and nothing more.

The setting cannot be turned on when Home Assistant does not know where home is, or when nobody who counts has a tracker with a place. The dialog says which of the two it is.

### What it never does

A house that unloads its devices by itself must not surprise you. So:

- **You are told.** When holiday mode starts or ends by itself, a notification goes to [where alerts go](alerts-and-notifications.md), and the Log has a line with the reason. During [Do not disturb](alerts-and-notifications.md#do-not-disturb) the notification waits until the hours are over. Without a place for alerts there is only the line in the Log.
- **What needs a look comes in one more message.** When something of the list [Before you go](#before-you-go) is true when a holiday starts by itself, you get it as *Worth a look while you are away*, once for each holiday and with 10 lines at most. When there is nothing, there is no message. It comes a few minutes later when Home Assistant has only just started. A battery that will be empty is only in it when you turned on [that warning](alerts-and-notifications.md#a-battery-that-runs-out-soon). The message goes away when the holiday ends. A holiday you start yourself, or one from an action or the switch, sends none.
- **A holiday you start, or change, is yours.** It is never ended by this, whoever comes home and whatever the calendar says.
- **Ended is ended.** When you end a holiday that started by itself, it does not start again while the same people are still away, or during the same calendar event. The next one can start after somebody was home, or with the next event.
- **Coming home during an event** ends the holiday, and that event does not start it again when you leave once more.
- **Unknown is not away.** A person whose phone cannot be located could be at home: that starts nothing and ends nothing, and the hours go on counting from when everybody was last seen to leave. Nothing starts while Home Assistant is starting. The hours are kept through a restart.
- **A calendar that cannot be read** starts nothing. A holiday that runs goes on until the calendar can be read again, or until somebody is home, or until you end it.
- **Somebody at home when the event begins** is not "coming home": the holiday starts, and it ends when everybody has left and the first one is back, or when the event is over.
- When the event is over and everybody has been away for the set hours all the same, the holiday goes on, now for that reason.
- While Off Duty is [paused](pause.md), no holiday starts.

Home Assistant only knows where a person is from that person's device tracker. A phone that is left at home, or one with an empty battery that last reported *away*, gives the wrong answer here as it does anywhere else.

A file of [exported rules](the-panel.md#rules-as-a-file) carries the hours and *End when the first person is home*, but never whether this is on, the calendar, the persons or the distance: those are of your house, and a file from somebody else must not be able to unload it.

## When you are back

After a holiday of a day or more you get one message about it, however it began and ended:

> **Holiday report**
> From 2026-12-12 to 2026-12-26. Devices that were off duty: 9.
> Outages of Loft sensor: 2, 40 min in all.
> About 6.2 kWh not used.
> Not back yet: Office printer.

| Line | What it says |
| --- | --- |
| Devices that were off duty | Every device that was off duty for this holiday at some time, also one you woke before the end |
| Outages of a device | From the [outages](must-stay-on.md#outages-with-your-notes) of each [must-stay-on](must-stay-on.md) device: how many, and how long they lasted together during the holiday. The longest first, 3 devices at most. When there were none it says *What must stay on had no outage* |
| Nothing is known about some hours | Home Assistant or Off Duty was off for 2 hours or more in all |
| Energy that was not used | An estimate, as on the card [Saved this month](the-panel.md#saved-this-month), for the devices of this holiday. Only when there is a figure for them, and it goes back to the first day of the holiday. Off Duty keeps 62 days |
| Not back yet | The devices that should be there after the holiday, and are not |

A line with nothing to say is left out.

**When it comes.** When every device is back, or had its time: the boot delay and the minutes of *Alert if it is still unavailable after*. After 3 hours it comes in any case. It takes the place of the message *Holiday mode ended* on your phone. During [Do not disturb](alerts-and-notifications.md#do-not-disturb) it waits until the hours are over.

- A holiday you change while it runs is one holiday. So is one that begins again before its report was sent.
- When it ended because [somebody was on the way home](#ready-when-you-walk-in), the report comes once somebody is home. When nobody arrives and the holiday comes back, there is none until it is really over.
- When Home Assistant stops at the very moment the report is sent, it may be lost. It is never sent twice.
- A holiday that was running when you updated to the version with this report gets none, because its beginning was not kept.

The Log has a line *Holiday report* with the days and the numbers, without names of devices. When no place for alerts is chosen, that line is all there is. To have none of this, turn off **Report after a holiday** in **Settings → Where alerts go**.

## From an automation

Use [`off_duty.start_holiday` and `off_duty.end_holiday`](actions-and-events.md#off_dutystart_holiday). There is an [example](automation-examples.md#holiday-mode-from-a-helper) too, and a [blueprint](blueprints.md#holiday-mode-when-everybody-is-away) that starts it when everybody is away.
