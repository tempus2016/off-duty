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

## From a dashboard or an automation

`switch.off_duty_holiday` is on while a holiday runs. Turning it on starts a holiday for the devices you last chose, without a last day; turning it off ends it. The [dashboard card](dashboard-card.md) has this switch, and [Entities](entities.md#the-holiday-switch) says exactly what it does. Before you have chosen devices once in the dialog above, it cannot be turned on.

## Start by itself

Holiday mode can start without you. It is off until you turn it on: open **Holiday mode** on the Overview, tick what you want under **Start by itself**, and choose **Save** (that saves, and starts nothing now) or **Start**.

- **When everybody has been away for** some hours, 24 unless you change it (1 to 720). Under it you choose **who has to be away**: everybody Home Assistant can locate, or only the persons you tick. A house sitter you do not tick does not count.
- **During events of a calendar**: it starts when an event begins and ends when the event is over. With **Only events with the word**, only events with that word in their name count, for example *holiday*.
- **End when the first person is home**: a holiday that started by itself ends as soon as one of those persons is home, also when the calendar event is still going on. The devices are then set up after their boot delay, as always.

The devices are the ones you ticked in the same dialog. Must-stay-on devices are never part of it.

While such a holiday runs, the Overview says *Started by itself*, with since when everybody is away or the name of the calendar. **End now** ends it.

### What it never does

A house that unloads its devices by itself must not surprise you. So:

- **You are told.** When holiday mode starts or ends by itself, a notification goes to [where alerts go](alerts-and-notifications.md), and the Log has a line with the reason. During [Do not disturb](alerts-and-notifications.md#do-not-disturb) the notification waits until the hours are over. Without a place for alerts there is only the line in the Log.
- **A holiday you start, or change, is yours.** It is never ended by this, whoever comes home and whatever the calendar says.
- **Ended is ended.** When you end a holiday that started by itself, it does not start again while the same people are still away, or during the same calendar event. The next one can start after somebody was home, or with the next event.
- **Coming home during an event** ends the holiday, and that event does not start it again when you leave once more.
- **Unknown is not away.** A person whose phone cannot be located could be at home: that starts nothing and ends nothing, and the hours go on counting from when everybody was last seen to leave. Nothing starts while Home Assistant is starting. The hours are kept through a restart.
- **A calendar that cannot be read** starts nothing. A holiday that runs goes on until the calendar can be read again, or until somebody is home, or until you end it.
- **Somebody at home when the event begins** is not "coming home": the holiday starts, and it ends when everybody has left and the first one is back, or when the event is over.
- When the event is over and everybody has been away for the set hours all the same, the holiday goes on, now for that reason.
- While Off Duty is [paused](pause.md), no holiday starts.

Home Assistant only knows where a person is from that person's device tracker. A phone that is left at home, or one with an empty battery that last reported *away*, gives the wrong answer here as it does anywhere else.

A file of [exported rules](the-panel.md#rules-as-a-file) carries the hours and *End when the first person is home*, but never whether this is on, the calendar or the persons: those are of your house, and a file from somebody else must not be able to unload it.

## From an automation

Use [`off_duty.start_holiday` and `off_duty.end_holiday`](actions-and-events.md#off_dutystart_holiday). There is an [example](automation-examples.md#holiday-mode-from-a-helper) too, and a [blueprint](blueprints.md#holiday-mode-when-everybody-is-away) that starts it when everybody is away.
