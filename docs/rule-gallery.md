# Rule gallery

Ready rules for common devices, to start from. For most of them there is a file that *Import* in the panel takes. A rule that needs your own plug or sensor has the steps instead.

These rules are our own examples. When somebody [shares a rule](#share-a-rule), it can come on this page too, after a check. Off Duty itself never loads anything from here: you download a file, and you choose to import it.

## Use a file

A file cannot know what your devices are called, so each one is a [rule for a label](rules.md#a-rule-for-a-label-or-a-room). You make the label and choose which devices get it.

1. In Home Assistant, open **Settings → Areas, labels & zones → Labels** and make a label with exactly the name that the rule says, for example *Christmas lights*. Capitals do not matter.
2. Give your devices that label. You find it on the page of each device, behind the pencil.
3. Press **Download the file** here.
4. In Off Duty, open the **Settings** tab, and choose **Import** under *Rules as a file*. Off Duty shows what the file would do, and saves nothing before you press the button there.
5. Change the dates or times to what fits you: on the **Overview**, under *Rules for labels and rooms*, open the rule.

Good to know:

- **Without the label, the rule is left out.** *Rule for a device not found* in the dialog means that no label has that name.
- **Every device with the label gets the rule**, unless it has a rule of its own. So give the label only to devices that may be off, and never to a freezer or a leak sensor. A device that already [must stay on](must-stay-on.md) stays that way.
- When the label has a rule already, the file replaces it. The dialog says so, and you can undo it for a short time.
- **A rule does not switch anything off or on.** It says when a device is off on purpose. You, a plug or an automation of yours does the switching.
- A device behind a hub, such as a Zigbee plug, is [only marked](how-it-works.md#marked-only) off duty: its hub keeps running for the others.
- None of these files starts a script, stops an app, turns a switch on or touches an automation. The page would say so.
- You can also make the same rule by hand in the editor. For many of these, [Start from an example](rules.md#start-from-an-example) fills it in.

## Rules with a file

### Christmas lights

For lights and plugs that are in a box for most of the year.

*Off duty between 7 Jan and 30 Nov, every year.*

- **Change** the two dates to when you put them away, and to the day before you need them again.
- **Label:** **Christmas lights**. One rule for all of them.

[Download the file](gallery/christmas-lights.json){ download="christmas-lights.json" }

### Garden fountain

For a fountain, an irrigation controller or a garden light that you disconnect in winter.

*Off duty between 1 Nov and 31 Mar, every year.*

- **Change** the dates to your first and last frost. South of the equator, turn them round: for example 1 May to 30 September.
- **Label:** **Garden fountain**

[Download the file](gallery/garden-fountain.json){ download="garden-fountain.json" }

### Pool pump

For the pump, the heater and the thermometer of a pool that is closed in winter.

*Off duty between 1 Oct and 30 Apr, every year.*

- **Change** the dates to your season.
- **Not** for a pump that has to run in frost to protect the pipes. That one [must stay on](must-stay-on.md).
- **Label:** **Pool**

[Download the file](gallery/pool-pump.json){ download="pool-pump.json" }

### Robot mower

For a mower that is in the shed in winter. After 60 days off duty, Off Duty also [reminds you to charge its battery](rules.md#remind-me-to-charge-its-battery).

*Off duty between 1 Nov and 15 Mar, every year.*

- **Change** the dates, and the days to what the maker says about storing the battery.
- **Label:** **Robot mower**

[Download the file](gallery/robot-mower.json){ download="robot-mower.json" }

### Heaters in summer

For electric heaters, and other things you unplug when it is warm.

*Off duty between 1 May and 30 Sep, every year.*

- **Change** the dates. South of the equator, turn them round.
- **Not** for a heater that protects a room or pipes from frost.
- **Label:** **Winter heaters**

[Download the file](gallery/summer-heaters.json){ download="summer-heaters.json" }

### Holiday home in winter

For the devices of a holiday home that you close for the winter, with the power off.

*Off duty between 1 Nov and 31 Mar, every year.*

- **Change** the dates to when you close it and open it again.
- **Not** for what still has to work there: a frost or leak sensor, the router, a camera. Give those [Must stay on](must-stay-on.md) and not the label.
- Do you come and go all year? Then a [mode](modes.md), or *Set off* for a device, fits better than dates.
- **Label:** **Holiday home in winter**

[Download the file](gallery/holiday-home.json){ download="holiday-home.json" }

### Office printer

For a printer that is only on during working hours.

*On duty Mon to Fri from 08:00 to 17:00.*

- **Change** the days and the times.
- **Label:** **Office hours**. It also fits a monitor or a scanner on the same desk.

[Download the file](gallery/office-printer.json){ download="office-printer.json" }

### Solar inverter

For an inverter that goes to sleep when there is no sun.

*Off duty while the sun is down.*

- **Change** the [minutes after sunset and sunrise](rules.md#minutes-before-or-after-sunset-and-sunrise) when you get *did not come back* in the morning: many inverters start some time after sunrise.
- **Label:** **Solar inverter**

[Download the file](gallery/solar-inverter.json){ download="solar-inverter.json" }

### Games console

For a console or a TV that is switched off whenever everybody is out, for 5 minutes or longer.

*Off duty while nobody is home.*

- **Needs** a person in Home Assistant with a device tracker, such as a phone with the app.
- **Change** the minutes, or choose one person.
- When the device breaks while nobody is home, you do not hear about it before somebody is back.
- **Label:** **Only when somebody is home**

[Download the file](gallery/games-console.json){ download="games-console.json" }

## Rules with your own plug or sensor

These read something that only your home has, so a file from us could not work. Choose **Add a device** in the panel, choose the device, and follow the line here.

### TV behind a plug

For any device you switch off with a smart plug. It is the surest rule there is.

1. Under *Off on purpose*, choose [**Its plug is off**](rules.md#its-plug-is-off).
2. Choose the plug.

**Change:** a TV that starts slowly needs a longer boot delay, under *More options*.

### TV or console in standby

For a device whose plug stays on, and that uses almost no power while it is off.

1. Choose [**Its plug draws less than**](rules.md#its-plug-draws-less-than).
2. Choose the power sensor of the plug. Start with 3 W for 2 minutes.

**Change:** look at the history of the sensor in standby, and choose a little more than that.

### 3D printer with all its devices

For a printer behind a plug, with more devices in Home Assistant for the same thing, such as an AMS and a spool.

1. Choose [**Its plug is off**](rules.md#its-plug-is-off), and the plug.
2. Turn on [**Include all devices of this integration**](rules.md#include-all-devices-of-an-integration).

**This does more than take the printer off duty:** the other devices of that integration that have no rule of their own go off duty with it.

### Inkjet printer that dries out

For a photo printer that is off for weeks, and whose ink dries when it never prints.

1. Choose [**Its plug is off**](rules.md#its-plug-is-off), and the plug.
2. Under *More options*, fill in [**Remind me to run it**](rules.md#remind-me-to-run-it), for example after 45 days.

**Change** the days to what your printer needs. Off Duty only reminds you. It never turns the printer on for this.

### Freezer that must stay on

For a freezer, a fridge, a router or a leak sensor. This rule never takes the device off duty: it tells you when the device is gone.

1. Choose [**Must stay on**](must-stay-on.md).
2. Under [*Its switch*](must-stay-on.md#its-switch), choose the plug of the freezer. Leave *If it is off* on **Only tell me**.
3. Check in Settings [where alerts go](alerts-and-notifications.md).

**Change:** Off Duty can also [turn the plug on again](must-stay-on.md#turning-it-on-again). That switches a plug by itself, so choose it only when that is safe. For a freezer that is on and gets warm, add [a limit for its temperature](must-stay-on.md#a-value-that-is-wrong).

## Share a rule

Do you have a rule that would help somebody else with the same kind of device? There are two ways:

- **Open an issue.** Use [this form](https://github.com/tempus2016/off-duty/issues/new?template=feature_request.yml&title=Rule%20gallery%3A%20) and say in your own words for which device it is, when the device is off, and what the rule does. You need no file.
- **Open a pull request** with one file and one short text. The steps are in [CONTRIBUTING.md](https://github.com/tempus2016/off-duty/blob/main/CONTRIBUTING.md#rule-gallery).

Everybody can read both. Do not put any of this in them:

- names of people, and names of devices that have one in them;
- addresses: of your home, of your network, of e-mail;
- your notes on a rule, and where a device is kept;
- entity IDs, calendars, templates and other things of your own home.

So **never post the whole file that *Export* makes**: it has [all your rules in it](the-panel.md#rules-as-a-file).
