<p align="center">
  <img src="https://raw.githubusercontent.com/tempus2016/off-duty/main/custom_components/off_duty/brand/icon.png" alt="Off Duty" width="120">
</p>

<h1 align="center">Off Duty</h1>

<p align="center">
  <strong>Devices you switch off on purpose stop showing as failed.</strong><br>
  A Home Assistant integration that unloads their integration while they are off, and sets it up again when they are back.
</p>

<!-- ha-marketplace:exclude-start -->
<p align="center">
  <a href="https://github.com/tempus2016/off-duty/releases"><img src="https://img.shields.io/github/v/release/tempus2016/off-duty" alt="Latest Release"></a>
  <a href="https://github.com/tempus2016/off-duty#install"><img src="https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg" alt="Marketplace custom repository"></a>
  <a href="https://github.com/tempus2016/off-duty/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.10+-blue" alt="HA Version">
  <a href="https://github.com/tempus2016/off-duty/releases"><img src="https://img.shields.io/github/downloads/tempus2016/off-duty/total" alt="Downloads"></a>
  <a href="https://community.home-assistant.io/t/off-duty-devices-you-switch-off-on-purpose-stop-showing-as-failed/1040966"><img src="https://img.shields.io/badge/community-forum-41BDF5?logo=home-assistant&logoColor=white" alt="Community Forum"></a>
</p>

<p align="center">
  <a href="https://github.com/tempus2016/off-duty/actions/workflows/lint.yml"><img src="https://github.com/tempus2016/off-duty/actions/workflows/lint.yml/badge.svg" alt="Lint and test"></a>
  <a href="https://github.com/tempus2016/off-duty/actions/workflows/hacs.yml"><img src="https://github.com/tempus2016/off-duty/actions/workflows/hacs.yml/badge.svg" alt="Marketplace validation"></a>
  <a href="https://github.com/tempus2016/off-duty/actions/workflows/hassfest.yml"><img src="https://github.com/tempus2016/off-duty/actions/workflows/hassfest.yml/badge.svg" alt="hassfest"></a>
  <a href="https://github.com/tempus2016/off-duty/actions/workflows/codeql.yml"><img src="https://github.com/tempus2016/off-duty/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://github.com/tempus2016/off-duty/commits/main"><img src="https://img.shields.io/github/commit-activity/y/tempus2016/off-duty" alt="Commit activity"></a>
</p>
<!-- ha-marketplace:exclude-end -->

**Home Assistant treats a device you switched off on purpose as a broken one.** The TV in standby, the
printer behind a smart plug, the fountain that is off all winter, the solar inverter at night: each
one shows up as a failed integration, retries its connection over and over and fills the log.

Off Duty knows which devices are off on purpose. While a device is off duty, Off Duty unloads its
integration, so nothing retries, nothing logs errors and nothing shows as failed. The device's
entities stay where they are and read `unavailable`. When the device should be back, Off Duty sets
the integration up again after a short boot delay, or as soon as the device answers on the network if you like.

It also does the reverse: mark a device **must stay on** (a freezer plug, a leak sensor) and Off Duty
raises a Repairs issue when it goes missing, and can tell your phone.

**[Try the panel in your browser](https://tempus2016.github.io/off-duty/try-it/)**, with an invented house and nothing to install.

<p align="center">
  <img src="https://raw.githubusercontent.com/tempus2016/off-duty/main/docs/images/overview.png" alt="The Off Duty panel: a freezer that needs attention, two devices off on purpose, one waking up, and four on duty" width="760">
</p>

📖 **The full documentation is at [tempus2016.github.io/off-duty](https://tempus2016.github.io/off-duty/).** What changed in each version is on the
[releases page](https://github.com/tempus2016/off-duty/releases).

## When a device is off duty

Each watched device has a rule:

| Rule | Example |
| --- | --- |
| Its plug is off | A printer behind `switch.printer_plug` |
| Its plug draws less than a number of watts for a number of minutes | A TV on a metering plug, under 3 W for 2 min |
| Between two times of day, on the days you choose, every week or every other week, with public holidays as a Sunday if you like | A desk that is switched off from 23:00 to 07:00, a work screen during two weeks of shifts |
| Between two dates, every year | A garden fountain, 1 Nov to 31 Mar |
| While the sun is down | A solar inverter |
| Another entity, or one of its attributes such as the source of a receiver, has a certain state or one of several, or has not | Everything in the guest room while `input_boolean.guest_mode` is `off` |
| A number is above or below a limit for a number of minutes | A garden fountain while the outside temperature is under 5 °C for 10 min |
| Electricity costs more than a limit | A dehumidifier that your plug switches off while power is over 0.24 GBP/kWh |
| An entity was not used for a number of hours | The TV in a study where the motion sensor saw nobody for 3 h |
| A room has been empty for a number of minutes, as all its presence and motion sensors say | A TV that an automation switches off when nobody is in the living room |
| Another device is off duty | A monitor that is off whenever the PC is |
| Its access point, switch or repeater is down | The plugs and the camera in a shed whose access point has no power |
| Somebody is away, or nobody is home | A games console while Alex is away, an office printer while the house is empty |
| During events of a calendar | A work laptop during the *Nights* events of a shift rota, the TV of a holiday let between bookings |
| It does not answer on the network | A printer at `192.168.1.40` that has not answered a ping for 2 min. Best together with *its plug is off*, so a real fault is not hidden |
| A template is true | Anything the other rules cannot say: a garden fountain while `input_select.house_mode` is `Away` and it is colder than 2 °C outside |
| A switch Off Duty creates for you | `switch.off_duty_guest_room_tv`, flipped by your automations |
| By hand | *Set off* in the panel or the `off_duty.set` action: until a date, until you wake it, or until the device is seen again. Or once, planned ahead: from Friday 18:00 to Sunday 12:00 |
| Must stay on | Never off duty. Raises a Repairs issue when it goes missing, or when a value such as its temperature is wrong or stuck |

Between two times of day, the device is off duty whether it is on or not: switched on early, it stays
unavailable until the period ends or you choose *Wake*. If it is not back 10 minutes after the period, you
get the *did not come back* alert.

A new rule can **start from an example**, such as *TV behind a plug* or *Christmas lights*. It fills in the
editor, and nothing is saved until you press *Save*.

With an AI in Home Assistant you can also **describe it in a sentence**, such as *off when its plug is off, but
never on Friday evening*. The editor shows what is sent, and you check the rule before you save it.

A rule can have **more conditions**, up to six, joined with *Or* (its plug is off **or** it is between
1 Nov and 31 Mar) or with *And* (its plug is off **and** nobody is home). Groups mix the two: its plug is
off, **or** it is night **and** nobody is home.

Most conditions can be **turned round**: off duty while the house mode is *not* Guest, or while
somebody is home. While something is unavailable the last answer stands, so an outage is never a reason.

A rule can have up to three **exceptions**: off duty between 23:00 and 07:00, *never* while the printer draws
over 40 W. While one of them holds, the device is on duty whatever the conditions say. Only what you set by
hand, holiday mode and a mode of your own go before it.

Several rules with the same condition, such as *School holidays*? **Save** it with a name, use it in each of those
rules, and change it in one place, in *Settings*.

## How it keeps things quiet

Off Duty unloads the device's integration entry, the same as Home Assistant does when you reload an
integration, but without setting it up again. The entry shows as *Not loaded*, its retries stop and
its entities are written back as `unavailable`. Nothing is disabled or removed, and
nothing is renamed unless you ask to see the reason in the integration's name.

It only unloads an entry that belongs to the watched device alone (a TV, a printer, an ESPHome node,
WLED, most Wi-Fi devices). A hub that runs many devices from one entry, such as Zigbee2MQTT, ZHA or
Hue, is never unloaded: its devices are marked off duty, and nothing else changes. Off Duty never
unloads hubs and core parts of Home Assistant (`mqtt`, `zha`, `hue`, `zwave_js`, `matter`, `recorder` and
[a few more](https://tempus2016.github.io/off-duty/how-it-works/#never-unloaded)) or itself.

Some integrations make several devices for one thing, such as a 3D printer with its filament unit and
spool holder. Turn on *Include all devices of this integration* in the printer's rule, and the devices that
have no rule of their own follow it. Off Duty then unloads the integration while the printer is off. A
device with its own rule keeps it, so one that must stay on keeps the integration loaded.

Devices from different integrations can get the same rule in one go: open *Use this rule for other
devices too* in the rule editor and tick them. Each one gets its own copy.

A label or a room can have a rule too: every device with the label *Seasonal*, say, is off duty from
November to March. A device that gets the label later joins on its own, you change the rule in one
place, and a device with a rule of its own is an exception.

Not sure a rule is right? Turn on *Try it first*. For a week, or as many days as you say, Off Duty unloads
nothing and only notes what the rule would do. The Overview then says, for example, *Would have been
off duty 6 times, 41 h in all · every time it was really off*, or *this rule does not fit* when the
device was in use at one of those times. The rule only starts to unload when you choose *Make it real*.

Removing or disabling Off Duty sets up every entry it unloaded.

## Alerts

Off Duty raises a Repairs issue, and sends a notification to the phones you choose, when:

- a **must-stay-on** device has been unavailable, or switched off, for 5 minutes;
- a device **did not come back**: it should be on duty again, but is still unavailable 10 minutes
  after its integration was set up.

Both times can be changed in the panel's settings, where you also choose who gets the notifications
and whether to repeat them until the device is back. Ignoring the issue in *Repairs* stops the
repeats. You get one more message when the device is back online.

The issues have buttons, so you can act where you see them: *Try again now*, *Change its rule* and
*Ignore until it is back* on a device that did not come back, and *I am working on it* on a
must-stay-on device that is missing or switched off.

On a phone with the Home Assistant app the alerts have buttons as well: *Turn on again* (the switch
of a must-stay-on device, with the same limit of 3 tries an hour), *It is off on purpose* (no alerts
until it is back) and *Working on it*. A button works once, and never changes a rule.

When alerts are repeated or go to several people there is also *I am on it*, on the phone and in the
panel: that one alert is not repeated for 24 hours, and the others are told that somebody is on it.
The device stays watched.

**When nobody reacts** to an alert about a must-stay-on device, it can go to other places too, after as many
minutes as you choose: another phone, or a speaker. Once for each outage, and off until you choose a place.

**Send a test** beside a phone or another place in the settings sends it a sample of an alert, marked as
a test. Its buttons do nothing to a device, but a press tells Off Duty that it arrived.

After a **power cut** that took Home Assistant down as well there is one message: between which times it
was, how many devices are there again and which are not, what must stay on first. It says "probably",
because Home Assistant can only see what is left behind.

At night, **Do not disturb** in the settings keeps what can wait, such as a low battery or the
news that something is solved, and sends it in one message in the morning. A must-stay-on device that
is gone, or that has a value that is wrong or stuck, still gets through at once, repeats included,
unless you say in its rule that its alerts can wait.

What is not urgent comes once a week, if you turn on **Weekly summary** in the settings: one notification
on the day and at the time you choose, with how often something was unloaded and set up again, the
devices that did not come back, the rules that cannot work or were not used, and how many suggestions
are new. A week with nothing in it sends nothing.

A rule can also **remind you to charge the battery** of a device that has been off duty for a number of
days, such as a robot mower in winter: one message at 10:00, and a line in the panel until you press
*Done*. Off Duty counts the days, it does not know how full the battery is. In the same way it can
**remind you to run** a device that suffers from standing still, such as an inkjet printer or a pump,
with what to do in your own words. It never turns the device on by itself.

Some days before a device comes back from a **season off duty**, Off Duty looks ahead: did its integration
ask to sign in again, was its battery low, is an entity of its rule gone? You get one message when
something needs a look, and none when nothing does.

The integration of a device that is off duty for months can **run for a minute at night** now and then, so that
its login does not expire, and once a month to look for updates. The device stays off duty, nothing is ever
installed, and you hear of a login that has expired long before you need the device. Both are off by default.

A device that is back on duty says so when a **firmware update waits** for it, and its page opens Home Assistant's own
dialog to install it. While an update is being installed, its integration is not unloaded.

A device you lend to somebody can be **lent out**: off duty until you say it is back, with to whom and
until when in the panel, for administrators only, and a reminder on the day.

### Turning it on again

A smart plug can come back from a power cut switched off, with the freezer behind it. Choose the
switch of a must-stay-on device, and what to do when it is off:

- **Only tell me.** The default.
- **Turn it on after an outage.** For a plug that was unavailable, or a restart of
  Home Assistant, and is off afterwards. A plug that somebody switches off stays off, and you get
  the alert.
- **Always turn it on**, also when somebody switched it off.

Off Duty waits 10 seconds, turns it on, checks that it is on and tells your phone. It tries at most
3 times an hour: a plug that keeps switching itself off may do so for safety, and then you get the
alert instead. A plug that does not answer at all is another matter: its integration may hang. With
*Reload its integration, then alert*, Off Duty reloads the integration of the switch once after the
third try, tries one more time, and alerts only if the switch is still off. Hubs such as Zigbee and
MQTT are never reloaded. A power cut so short that Home Assistant never saw the plug go unavailable looks the
same as somebody switching it off. If your plug has its own setting for what to do after a power
cut, set that to *on* as well: it works without Home Assistant.

If something else can take over, such as a second pump, choose it under *When it is gone, turn this on*.
Off Duty turns it on once for each outage, the alert says whether that worked, and it is never switched
off again.

### Working on it

Before you defrost the freezer or move the router, choose **Working on it** on its row: for 30
minutes, for 2 hours, or until you say it is done. For that time there is no alert and Off Duty does
not turn the plug on again, because your hands may be in it. At the end, or when you choose *Done*,
watching starts fresh: the device gets the usual 5 minutes, and a plug that is still off is turned
on if its rule says so. Work without an end is not forgotten: after 24 hours, and every day after
that, Off Duty reminds you with a Repairs issue and a notification.

### A value that is wrong

A freezer at −9 °C still answers, so it never goes missing. Turn on **Alert when a value is wrong** in the
editor of a must-stay-on device, and choose its temperature (or any other number), a limit and how long:
*over −15 °C for 30 min*. The device is then listed under *Needs attention* in red, with a Repairs issue and a
notification, until the value is within the limit again. A sensor that drops out, or a restart of Home
Assistant, does not end the alert.

### A value that is stuck

A thermometer that hangs still answers, with a temperature that looks fine. Turn on **Alert when a value is
stuck**, and choose an entity and a number of hours (48 to begin with). When it has said exactly the same for that
long, you get the same red alert, until it says something else. Choose something that always moves a little, such
as a temperature with a decimal: a closed door or a full tank may rightly say the same for days.

### A signal that gets weaker

A device with a bad signal drops out sooner or later. Under *More options* of a must-stay-on device,
**Warn when its signal gets weaker** compares the last two weeks of its signal once a day, and warns
when it is much weaker for days on end: *Its signal is -84 dBm now, 14 dB weaker than before*. One bad day
is not enough. It needs a signal sensor that Home Assistant keeps statistics of, and at least 9 days.

### Low battery and gone quiet

A leak sensor with an empty battery often still shows as available, so it never goes missing. Turn on
**Alert when its battery is low** (under 15 %, or your own number) and **Alert when it goes quiet**
(nothing received for 6 hours, or your own number) in the editor of a must-stay-on device. Both are
warnings: the device is listed under *Needs attention* in orange, with a Repairs issue and one
notification, and `binary_sensor.off_duty_<device>_missing` stays off. The battery warning ends 5 %
above the limit, so a battery around the limit is told once. When the battery went down evenly for two
weeks or more, the editor also says **about how many weeks it lasts**, and a setting that is off at
first tells you when less than two weeks are left. That is an estimate. A Zigbee2MQTT device needs its *Last
seen* sensor for the second one, because Home Assistant only hears an MQTT sensor when its value
changes. After a restart of Home Assistant the hours start again, so that warning can come late,
never early.

### One alert for one cause

When a Zigbee hub dies, you get one alert that names the hub (*Hallway hub is unavailable: 18 devices
behind it are gone, 3 of them must stay on*), not one for each device behind it. The same when every
must-stay-on device of one integration goes missing within 2 minutes, and when all of them do
(*Everything went missing at once: check the network or the power*). Only causes that Home Assistant
itself knows are used: the *connected via* link of a device, and the integration it belongs to. One
notification, one Repairs issue, one row under *Needs attention* that opens to show the devices. Each
device still has its own sensor and event. When the hub is back the devices get 5 minutes to follow,
and one that is still missing then gets its own alert. You can turn it off in Settings.

Choose a **sensor for the internet** in Settings (Ping, or the connection sensor of your router), and
devices that work through the cloud share the alert *The internet is down* while it is off. Devices at
home are never in it and never wait for it. Off Duty does not try the internet itself.

When Home Assistant itself is down, nothing in it can warn you. With an **outside watchdog** Off Duty
calls an address every 5 minutes, and a service such as Healthchecks or Uptime Kuma warns you when the
calls stop. It is off until you give an address, and nothing about your house is in the call.

### Other houses

If you look after a second Home Assistant, the overview can show what is off duty there and what needs
attention, with a link to its own panel. It only looks, and it needs the token of a user there who is no
administrator. The page *Other houses* of the documentation has the steps.

### Uptime

Each must-stay-on device has its uptime on its row: the percentage of the last 30 days it was
there, and a bar for each day, red for a day with an outage. `sensor.off_duty_<device>_uptime` has
the same figure, with the last 7 days and the number of outages as attributes. Down is what raises
the alert: every entity that comes from the device unavailable, or its switch off. Time you were working on it is left out,
and so is time Home Assistant was not running. Off Duty counts from the day it first watches the device, so the
first figures are over fewer days. Devices that are off on purpose have no uptime: their time off is
not downtime. The page of the device has the same for each month, for two years, with what nobody watched, and copies it
as text.

### Outages, with your notes

Write down what an outage was, and what helped. The note is on the row of the device when it is
missing again. The last 50 outages of each device are kept, and only administrators see the notes.
From five outages on it also says what stands out: an hour (*7 of 9 between 02:00 and 03:00*), a weekday, or
another device that goes at the same time. When chance could explain it, it says *No pattern*.

## Holiday mode

*Holiday mode* on the Overview puts the devices you tick off duty until the day you are back, and
remembers your choice for next time. On the day after your last day away, or when you choose *End
now*, the rules decide again. A device you had already set off duty by hand stays that way, and
must-stay-on devices keep their alerts. Under *Before you go* it lists what is worth a look first: an
open alert, a battery that will not last, a plug that is still on, or alerts that reach nobody.

Holiday mode can also start by itself (off until you turn it on): when everybody has been away for
24 hours, or during the events of a calendar. It ends when the first person is home, or when the
event is over. You get a notification both times, and a holiday you start yourself is never ended by
it. If you like, it already ends when somebody is within a few km and on the way home, so that the
devices are ready when you walk in. Where somebody is, is never stored or shown.

After a holiday of a day or more you get one message: how many devices were off duty, the outages of what
must stay on, about how much energy was not used, and what is not back.

Automations can use `off_duty.start_holiday` (without devices, it takes the ones you chose last) and
`off_duty.end_holiday`.

## Modes

Make up to 8 switches of your own beside holiday mode, such as *Guests*, *Night* or *Workshop closed*.
While a mode is on, it sets the devices you chose off duty, or keeps them on duty, whatever their rule
says. When you turn it off, the rules decide again. Each one is a switch in Home Assistant, so an
automation can turn it. A mode can also start and end by itself: when everybody has been away from a
place for some hours, such as a second home, or during the events of a calendar. You make the first one
in *Settings*, at *Modes*.

## Pause

*Pause* on the Overview stops all unloading while you are fault finding: for an hour, until a time,
or until you choose *Resume*. What is unloaded is set up again at once, and nothing gets unloaded for
any reason. Must-stay-on devices are watched as always. At the end the rules, a holiday and what you
set by hand decide again.

Automations can use `switch.off_duty_paused`, or `off_duty.pause` (with `minutes` or `until_time`) and
`off_duty.resume`.

## Suggestions

Off Duty looks through your history once a day for devices that seem to need a rule, and lists them
in the panel. A device whose integration cannot connect right now is listed the same day:

- **A plug that powers a device**, also a relay that shows up as a light, or a network port with PoE. When a device goes offline within 2 minutes of the same plug
  turning off, at least 3 times and at least 3 out of 4 times, Off Duty suggests that plug and shows
  the evidence: *Goes offline when Lounge plug turns off, 4 of 5 times in the last 10 days, within 28 s*.
- **A plug that is always on, but draws next to nothing while the device is off**, such as a TV in
  standby on a metering plug. When the device is offline each time the power is low, at least 3
  times, Off Duty suggests the power rule with a fitting number of watts.
- **A device that is off at about the same time every day**, for example because somebody switches it
  off at night. When it goes offline and comes back at about the same times (within 20 minutes) on at
  least 3 out of 4 days, and at least 4 times, Off Duty suggests that period: *Usually offline between
  23:10 and 07:05, 9 of 10 days, going by the last 14 days*. It also notices when it is only on weekdays or
  only at the weekend. It is always a suggestion, so a fault that comes back every day is not hidden.
- **A device that follows the sun**, such as an inverter that is offline every night. Off Duty suggests the rule
  *While the sun is down*, with the minutes before or after that fit.
- **A device that is away for a season every year**, such as a pool pump in winter. When it went again within three
  weeks of the same day as last year, Off Duty suggests a rule with those dates. One year is never enough.
- **Something else that is off at the same times**: another device you watch, a second integration of the same
  TV, a receiver, a schedule, or your router's tracker of the device.
- **A device that goes offline now and then**, on at least 3 different days. When it answers a ping while it is on,
  Off Duty suggests the rule *It does not answer on the network*, with its address filled in.
- **A device that is mostly offline**: unavailable for at least half of the last 7 days, or of the days on record if
  there are only 3 to 6.
- **A device whose integration cannot connect.** When Home Assistant has kept retrying an integration for
  10 minutes, its devices without a rule are suggested at once, with no history needed: *Its integration cannot
  connect since 23:31*. Off Duty keeps its own record of these periods for 14 days, so after a few days it says
  *3 nights in a row from about 23:30*. An integration that failed for good, or asks you to sign in, is left out.
- **An integration that fills the log.** Some stay loaded while their device is off and write an error at every try.
  After 3 days with such outages and 100 lines it says so: *About 1,180 of the 1,204 warnings and errors its
  integration wrote in 7 days came while it was unavailable*. Errors at all hours are more likely a real fault, so
  those are not suggested. Off Duty only counts lines and never keeps their text.
- **A device with a label named *Off Duty*.** Use it to mark several devices from the device list,
  then give each one a rule.
- **A device that must stay on.** A smoke, carbon monoxide, gas or leak sensor, a thermometer named fridge
  or freezer, or a router, extender or access point, that has no rule and was never offline in at least 7 days on record: *Never offline in the 10 days
  on record · smoke sensor*. *Watch it* gives it the rule *Must stay on*, so you get an alert when it goes missing.
  Zigbee, Z-Wave and Matter devices are suggested here too.
- **A device that is new.** There is no history yet, so it asks once: *is it ever off on purpose?*, or for a smoke
  alarm or a freezer *must it always be on?* Many devices of one integration are one line. It is gone after your
  answer or after 30 days.
- **A device that needs a longer boot delay.** Off Duty times how long each watched device takes to answer after
  its rule ends. When the first try to start its integration failed 3 times in a row, it says so: *Needs longer to
  start: about 95 s, its boot delay is 60 s*. The editor shows the last 8 starts and a button, *Use 120 s*. Off Duty
  only changes a boot delay by itself for a rule with *Make it longer by itself* turned on: once a day at most, and
  never to a shorter one.
- **What is known about a device.** Of some kinds of devices it is written down how long they take to start, that their
  devices are parts of one thing, or that they leave the network when they are off. The editor says so, with a link to
  the source and a button that fills in the field. The list comes with Off Duty and has only what can be checked.
- **A rule that is not used.** Off Duty keeps when each rule last had its device off duty. After 60 days without
  use (a year for a rule with dates) it says so: *Its rule was last used 74 days ago (Projector plug is never
  off)*. *Review* opens the editor, where you stop watching the device or press *Keep it*. Off Duty never removes
  a rule by itself.
- **A rule you correct by hand.** Somebody wakes the TV every Friday evening while its rule has it off duty. After 3
  of the last 4 Fridays it says so: *Fri: woken by hand around 20:00, 4 of the last 4 times*. *Review* opens the editor
  with a changed rule filled in, such as the same hours except on Fridays. Nothing changes until you save. Only
  administrators see it, and who it was is not kept.
- **A device that never comes back.** Off duty for 180 days without a break, and it asks: *do you still have it?*
  Ask again in 6 months, never ask again, or stop watching it. Not for a rule with dates or a device you lent out.
- **One rule instead of many.** When at least 4 devices in one room, or with one label, have exactly the same rule,
  it says so: *6 devices in Studio have the same rule*. *Make it one rule* gives the room that rule and takes away
  the single ones, with an undo. Only suggested when no device gets another rule by it.

A suggestion from the history shows why: a small chart of the device's outages against the plug (or its power,
or the suggested hours), and how sure it is, with the numbers behind it: *Very sure · Every outage starts 12 to
20 s after the plug, and none without it*.

<p align="center">
  <img src="https://raw.githubusercontent.com/tempus2016/off-duty/main/docs/images/suggestions.png" alt="Three suggestions: a monitor that is offline every night, a printer that was unavailable all week, and speakers that go offline with their plug" width="420">
</p>

Nothing changes until you save a rule. *Review* opens the editor with the rule filled in, and
*Ignore* in the editor stops suggesting a device. Off Duty looks back 14 days, or as far as your recorder keeps
history (10 days unless you changed it), and sends nothing to the internet: it only pings devices on your own
network, to check before it suggests the network rule. You can turn suggestions off in the panel's settings.

## Rules that stop working

A rule reads a plug or an entity, and those get renamed, deleted or left unplugged. Off Duty checks every rule:

- **Renamed.** When you give the entity another entity ID, the rule follows it, and the log says
  *Rule updated · switch.office_plug is now switch.printer_plug*. Templates are the exception.
- **Deleted or disabled.** That condition counts as not true, so the device goes back on duty instead of
  staying unloaded for ever on an old answer. A deleted entity counts after 5 minutes (or the device's boot delay, when that is longer), so one that is gone
  for a moment changes nothing.
- **Unavailable for more than 24 hours.** The rule keeps its last answer, and Off Duty says for how long.

The device is listed under *Needs attention* with the reason and a button, *Fix rule*: *Its rule uses Garden
plug, unavailable for 9 days · the rule keeps its last answer*. There is a Repairs issue too, which clears
itself. See [A rule that cannot work](https://tempus2016.github.io/off-duty/troubleshooting/#a-rule-that-cannot-work).

## The panel

**Off Duty** in the sidebar, for administrators:

- **First time guide**: on your first visit a short walk through opens by itself, with up to 3 devices that go off with a plug, found in your history. Tick the ones that are off on purpose and they get their rule in one go. It never opens for somebody who already has a rule, and *Settings* opens it again.
- **Overview**: what needs attention, what is off duty and why, what is waking up, which devices are
  suggested, what must stay on and what is on duty. Devices whose rule is on trial have their own list,
  with what the rule would have done and *Make it real*.
  *Wake* sets a device's integration up straight away, if you like only for some minutes or until a time. If you choose so for a device, it turns the plug on first, or starts the device over the network (Wake-on-LAN), and waits the boot delay. An event in a calendar, such as *Film night*, can wake it by itself. *Set off* puts a device off duty by hand, on
  top of its rule. *Turn on* switches the plug of a must-stay-on device back on. *Working on it* silences one must-stay-on device while you work on it. *Pause* stops all unloading while you are fault finding.
- **Pinned**: up to 12 devices you want at the top, chosen by each user for themselves.
- **Coming up**: the next changes Off Duty is certain of, up to 7 days ahead: which device goes off duty or is back on duty, and when a holiday, a trial or a loan ends.
- **Figures at the top**: about how many pointless connection attempts were avoided today (worked out from the time integrations were unloaded, not measured), how often devices were unloaded and set up again in the last 7 days, and how many must-stay-on devices have a problem.
- **Saved this month**: about how many kWh each device did not use while it was off duty, for devices behind a plug that measures power. An estimate from the plug's own figures (the least the device draws while on, times the hours it was off), with the watts and hours shown, and money only when you give a price. Off Duty switches nothing off, so it does not claim to have saved it.
- **Search and filter**: the field above the lists finds devices by name, room, integration, rule or state, and the filters under it
  show one list, one room or one kind of rule. A line says how many devices are shown, such as *9 of 46 devices*.
- **Several at once**: *Select* puts a box in front of every device. Tick some, then change the boot delay of all of them, set them off duty, or stop watching them, in one go and with one *Undo*.
- **Tap a device**: one page with its state and why, its uptime, its rule and your note, its outages, its last 7 days and its log. It has an address of its own for a bookmark or a dashboard button.
- **QR label**: print a label for a device, with its name, its rule and a QR code that opens its page. For the box in the loft, one or several at once. The code is made in your browser.
- **NFC tags**: hold a phone to a tag on the machine to wake it, set it off duty, or switch between the two. With the tags Home Assistant knows, and only for who may do it.
- **Change rule** on that page, or **Add a device**, with the suggested devices first and the others by room: choose whether it is off on purpose or must stay on, and when.
  The top of the editor says in one sentence what the rule does, and what it would do right now, while you
  change it. For a rule with times, dates or the sun, *What happens next* under it shows when the device next goes off duty and when it is back, in Home Assistant's time: *Off duty today at 23:00 · back on duty tomorrow at 07:00 (+ 60 s boot delay) · nothing on Sat, Sun*. *Test on the last 10 days* reads Home Assistant's history and shows when the rule would have had the device off duty next to when it was really off, before you save anything. *Why is it on duty?* shows every condition of the saved rule with a tick or a cross, what it reads now, what is still missing, and what goes before the rule, such as a wake or another device on the same integration. When the integration has more devices, one switch includes them all. *Try it first* puts the rule on trial for some days. *More options* has the device's own boot delay, with a longer one to use when Off Duty measured that the device needs more, how long the rule has to hold before anything is unloaded and how often a start that failed is tried again, *Start early*, which has the integration running some minutes before a rule with times, dates, the sun or a calendar ends, *Only mark it*, which keeps the integration loaded and only says that the device is off on purpose, and *While it is off duty, also switch off*, a list of automations that are switched off with the device and on again when it is back (only the ones Off Duty switched off itself). It can also start a script of yours before the device goes off duty and one when it is back, and put a checklist for the season on a to-do list, such as *Drain the pump* before the winter and *Fill the pump* after it. With the Supervisor, it can stop an app that only this device needs, such as a printer server, and start it again before the device is back. *Note* and *Where it is kept* are for your own words, such as *loft, blue box*: only administrators see them. It also says whether Off Duty can unload the
  device's integration or only mark the device.
  After you delete a rule, *Undo* at the bottom brings it back for 10 seconds, with what Off Duty knew about its devices.
- **Earlier rules**: Off Duty keeps the last 10 versions of each rule. The editor lists them with what is different, and *Use again* brings one back after showing what would change.
- **Copy as YAML**: the editor shows a rule as an automation, to read or to take further by hand. A comment at the top says what is not in it, and a rule that an automation cannot do the same way says so.
- **Check the rules**: a button in *Settings* looks 12 months ahead and names rules that never hold or always do, waits that are never over, and automations that switch a plug against a rule. Each finding says why, and it only tells what is certain.
- **What your rules need**: a list in *Settings* of every plug, hub, person, calendar and device your rules use, the most used first, with the rules that hang on it. Look there before you take something away.
- **Rules as a file**: in *Settings*, *Export* saves every rule and the settings as a JSON file, and *Import* loads one again. You see what would change before anything is saved, rules that are not in the file stay, and a rule whose device is not found is left out. The file names your entities and addresses: read it before you post it.
- **Timeline**: a bar for each device over the last 7 days, blue while it was on duty and grey while it was off duty, with the hours of its rule under it, so you see on which night a rule did not do what you expected. Red is an alert of a device that must stay on. Time nobody knows about, such as before the recorder's oldest line, stays empty. **30 days** and **A year** show how much of each day or week a device was off duty, which Off Duty counts itself from the day you install it.
- **What if it were another time**: on the timeline, choose a date and a time up to a year ahead and see which devices are off duty then, which are on duty, and which depend on something nobody can know, such as a plug.
- **Log**: the last 500 things Off Duty did, each with the reason. *Problems* shows only what went wrong, the list of devices shows the lines of one device, and *CSV* downloads the lines you see as a file for a spreadsheet.
- **One after the other**: a setting puts some seconds between the starts of devices that come back together, and a rule can name devices that have to be back first, such as the network switch before the NAS. The overview says what a device waits for, and for how long at most.
- **Settings**: the default boot delay, the time between two starts, the alerts and who gets them, the hours not to disturb you, the weekly summary, suggestions (on or off, *Look now*,
  and bringing back ignored devices), and the integrations that are never unloaded. One setting, off by
  default, shows why an integration is not loaded in its name under *Devices & services*, for example
  *Living room TV (off duty: its plug is off)*. *Save* appears as soon as something changed.
- **Who sees the panel**: in *Settings*, an administrator can let other users look: they see the overview, the timeline and the log, read only, and Home Assistant refuses every panel command that would change something. While somebody can look, Off Duty is in the sidebar of every user (Home Assistant cannot show it to some only); the ones who were not chosen read that they have no access. See the [documentation](https://tempus2016.github.io/off-duty/the-panel/#who-sees-the-panel).
- **Who may control it**: by default every user can use Off Duty's actions and switches, as with most integrations. *Administrators only* leaves pause, holiday mode, maintenance and setting a device off duty to administrators. Everybody can still wake a device (and so turn on the plug, or start the script, a rule names for that), and automations keep working. With *Others ask before a device is woken* they ask for that too: the administrators get a message with *30 minutes*, *Until its rule changes* and *No* on their phones. See the [documentation](https://tempus2016.github.io/off-duty/the-panel/#who-may-control-it).

<p align="center">
  <img src="https://raw.githubusercontent.com/tempus2016/off-duty/main/docs/images/editor.png" alt="The rule editor for one device" width="500">
</p>

## What you get

- The **Off Duty** panel.
- A **dashboard card**, `custom:off-duty-card`: the devices that are off duty, a *Wake* button for
  each, and the holiday switch. It comes with Off Duty, with no resource to add, and works for
  everybody who can open the dashboard, not only for administrators. See the
  [documentation](https://tempus2016.github.io/off-duty/dashboard-card/).
- A second card, `custom:off-duty-must-stay-on-card`: the devices that must stay on, each with its
  uptime, a bar for each of the last 30 days, its last outage and its battery.
- A third card, `custom:off-duty-timeline-card`: when each device was off duty over 7 days, 30 days or
  a year. For administrators, and the users you let look at the panel.
- `custom:off-duty-wrap`, which holds any other card and dims or hides it while its device is off duty.
- `custom:off-duty-wake`, a feature for Home Assistant's own tile card: buttons to wake its device, for as
  long as you choose.
- `binary_sensor.off_duty_<device>`: on while the device is off on purpose. Attributes: `reason`,
  `since`, `rule`, `unloaded`, and `included_devices` for the devices that follow its rule. Use it in a
  card's visibility condition to hide tiles while the device is off.
- `binary_sensor.off_duty_<device>_missing` for each must-stay-on device, and
  `binary_sensor.off_duty_<device>`, which is on while somebody is working on it. The first has the
  attributes `battery_low`, `battery`, `quiet`, `last_heard`, `signal_weak` and `signal` for the three warnings, `value_wrong`,
  `value` and `value_since` for a value past its limit, `stuck` and `stuck_since` for one that says the
  same all the time, and `cause` while it shares one alert with other devices.
- `sensor.off_duty_<device>_uptime` for each must-stay-on device: the percentage of the last 30 days
  it was there. Attributes: `days_7`, `outages_30`, `outages_7`, `downtime_30`, `maintenance_30`,
  `since`, and for the dashboard card `today`, `days` and `outage_days`.
- `sensor.off_duty_devices_off_duty` and `sensor.off_duty_devices_missing`. The first one lists in
  `entities` and `device_ids` everything that is off on purpose, so your own alerts about unavailable
  entities can leave it out.
- `button.off_duty_<device>_wake` and `switch.off_duty_<device>_manual` for each device with an
  off-duty rule: press the button to wake it, turn the switch on to set it off duty by hand. For a
  dashboard, or an automation that wakes the printer before a print.
- `switch.off_duty_<device>` for each device with the *switch* rule.
- `switch.off_duty_paused`: on while Off Duty is paused.
- `switch.off_duty_holiday`: on while holiday mode is on. Turning it on starts a holiday for the
  devices that were last chosen for one, turning it off ends it.
- `switch.off_duty_mode_<name>` for each [mode](https://tempus2016.github.io/off-duty/modes/) you made.
- `calendar.off_duty`: the off duty hours and dates that are planned, of all devices, for Home
  Assistant's calendar. Hours of the day, dates, the sun and events of a calendar are in it; a plug
  is not, because nobody knows ahead when it goes off.
- Triggers in the automation editor: *Went off duty*, *Came back on duty*, *Did not come back*,
  *Went missing* and *Was switched off*, for one device or for all of them, and the conditions
  *Is off duty* and *Is on duty*. No event names to type.
- [Blueprints](https://tempus2016.github.io/off-duty/blueprints/) to import, in `blueprints/`: *Tell me when a
  must stay on device is missing*, *Wake a device before I need it* and *Holiday mode when everybody
  is away*. A form to fill in, no YAML.
- [Voice](https://tempus2016.github.io/off-duty/voice/): ask Assist *Is the printer off duty?* or
  *What is off duty?*, or say *Wake the printer*. Off until you expose the Off Duty sensor of a device to Assist. In
  18 languages, with nothing to copy; an assistant with a language model gets the same as tools.
- Events `off_duty_changed`, `off_duty_missing` (with the `cause` when devices went missing
  together), `off_duty_switched_off`, `off_duty_not_back`, `off_duty_battery_low`,
  `off_duty_quiet`, `off_duty_signal`, `off_duty_value` and `off_duty_stuck`.
- Actions `off_duty.set`, `off_duty.plan`, `off_duty.cancel_plan`, `off_duty.clear`, `off_duty.wake`, `off_duty.start_holiday`,
  `off_duty.end_holiday`, `off_duty.pause`, `off_duty.resume`, `off_duty.start_maintenance`,
  `off_duty.end_maintenance` and `off_duty.seen`.

## Languages

The panel, the dashboard card, the settings, the Repairs issues and the notifications are in 21
languages: English, Brazilian Portuguese, Czech, Danish, Dutch, Finnish, French, German, Hungarian,
Italian, Japanese, Korean, Norwegian Bokmål, Polish, Portuguese, Russian, Simplified Chinese,
Spanish, Swedish, Turkish and Ukrainian. Norwegian Nynorsk gets the Bokmål texts.
The panel uses the language of your profile; notifications use the language of Home Assistant.
Reasons in attributes and events stay in English, so automations can rely on them.

Home Assistant names new entities in its own language, so an entity id such as
`binary_sensor.off_duty_freezer_missing` can end differently on yours. Existing ids do not change.

The translations have not been checked by native speakers. A word that reads wrong in your
language is a fault like any other. With *Correct a text*, in the panel's settings, you tap it and
write a better one, and GitHub opens with the issue filled in. Off Duty sends nothing itself.
[Help with a translation](https://tempus2016.github.io/off-duty/the-panel/#help-with-a-translation)
says which files to change.

## With Shepherd

[Shepherd](https://github.com/tempus2016/z2m-device-tracker) watches the health of your Zigbee,
Matter, Z-Wave, Wi-Fi and Bluetooth devices. Since its version 4.0.0 it leaves out the devices that
are off duty: no problem, no alert, and no outage in their history. Nothing needs setting up.

## Install

Off Duty is not in the Marketplace's default catalogue yet. Add it as a custom repository:

1. **Settings → Marketplace** (HACS on Home Assistant before 2026.11) → ⋮ → **Custom repositories**
2. Add `https://github.com/tempus2016/off-duty` with the type **Integration**
3. Search **Off Duty** → **Download**, then restart Home Assistant

[![Open Off Duty in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tempus2016&repository=off-duty&category=integration)

Requires **Home Assistant 2026.10** or newer.

## Setup

Add **Off Duty** from *Settings → Devices & services*, then open **Off Duty** in the
sidebar and choose **Add a device**. *Configure* on the integration's page opens the same panel.

[![Add Off Duty](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=off_duty)

## Help and feedback

- How something works, and what to do when it does not: the [documentation](https://tempus2016.github.io/off-duty/)
- Bugs and feature requests: [issues](https://github.com/tempus2016/off-duty/issues)
- Questions and setups: [discussions](https://github.com/tempus2016/off-duty/discussions) or the [community forum](https://community.home-assistant.io/t/off-duty-devices-you-switch-off-on-purpose-stop-showing-as-failed/1040966)
- Security problems: see [SECURITY.md](SECURITY.md)
- Changes are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md)

## Licence

MIT
