# Troubleshooting

Start with the **Log** tab in the panel. Every line has a reason, and **Problems** shows only what went wrong. Choose a device above the list to see only its lines, and use **CSV** to [download them](the-panel.md#the-csv-file), for example to add to an issue.

## I am fault finding and want everything loaded

Choose **Pause** on the Overview. Nothing is unloaded until the pause ends, and what is unloaded now is set up again at once. See [Pause](pause.md).

## The device is off duty, but its integration still shows as failed

Open the rule of the device: [Why is it off duty?](the-panel.md#why-is-it-on-duty) says why its integration is still loaded.

It is probably [marked only](how-it-works.md#marked-only). Open the device and look under **More options**, or read the `note` attribute of its binary sensor:

| Note | What to do |
| --- | --- |
| *Shares its integration with other devices* | Open the device and turn on **Include all devices of this integration**, or give the other devices a rule too. It is unloaded only while all of them are off duty |
| *… is never unloaded* | Nothing. Other things depend on that integration |
| *Kept loaded so it can be seen again* | Choose *Set off* again, with a date or *until I wake it* |
| *Kept loaded for another device* | Another device of the same integration is off *until it is seen again*, or its rule says *Only mark it* |
| *Kept loaded because a rule reads it* | Nothing. The rule that brings the device back reads an entity of this integration, so without it the device would stay unloaded for ever |
| *Kept loaded while an update is being installed* | Nothing. It is unloaded when [the update is done](how-it-works.md#while-an-update-is-being-installed), or after 2 hours |
| *Marked only, integration stays loaded* | The rule says **Only mark it**. Turn that off if you want the integration unloaded |

## The device stays unavailable although it is on

Open the rule of the device: [Why is it off duty?](the-panel.md#why-is-it-on-duty) shows which condition holds and what it reads now.

- The Overview shows it as waking up: the boot delay is still running. Choose **Wake** to skip it. [Ready when it answers](how-it-works.md#ready-when-it-answers) ends it by itself once the device answers on the network.
- The Overview shows it as waking up with *Did not start*: its integration failed to start after the boot delay, and Off Duty or Home Assistant is [trying again](how-it-works.md#if-the-integration-does-not-start). **Now** makes the next try at once. If that happens every day, give the device a longer boot delay, or let it [get longer by itself](how-it-works.md#a-boot-delay-that-gets-longer-by-itself).
- The Overview shows *Waiting for* and the name of another device: that one [has to be back first](how-it-works.md#one-device-after-another), for 10 minutes at most. **Now** does not wait for it.
- It is still off duty: the reason says which rule or setting holds it. The [time of day](rules.md#between-two-times-of-day), date and sun rules do not look at whether the device is on.
- It is on duty: reload its integration in **Settings → Devices & services** and read the error there.

## A device never goes off duty, or never comes back

Press **Check now** under [Check the rules](the-panel.md#check-the-rules) in the Settings tab. It finds rules that never hold or always do, and waits that are longer than the hours of their rule. For one device at one moment, [Why is it on duty?](the-panel.md#why-is-it-on-duty) in the editor says more.

## A must-stay-on device is dead, but there is no alert

Tap the device in the panel and press **Change rule**. Under **Must stay on** the editor says *Missing when all of these are unavailable*, with the entities. The alert comes when every one of them has been `unavailable` for 5 minutes.

- **One of them still has a state.** Look at where that entity comes from. An entity that another tool or integration added should be under *Not counted*: see [which entities decide](must-stay-on.md#which-entities-decide) for how Off Duty tells them apart, and what it cannot tell.
- **All of them still have a state.** Home Assistant has not noticed that the device is gone. With Zigbee2MQTT, turn on **Availability** in its settings. For a device that stops sending while it shows as available, use [gone quiet](must-stay-on.md#gone-quiet).

## A must-stay-on device is missing since the update, but it was never reported before

Since version 1.0.0, entities that something else added to a device [do not count](must-stay-on.md#which-entities-decide). A device whose own entities were unavailable all along, while an add-on's entities on it were fine, is reported now. The alert is right: look at the device.

## "Did not come back", but the device is fine

It needs longer to start than the boot delay plus 10 minutes, or the rule ends before the device is really on. Give the device a longer boot delay, or change the times. Under **More options**, the editor says [how long the device needed](how-it-works.md#how-long-a-device-needs) on its last starts. You can also raise the 10 minutes in the settings.

## The log says "Gave up after 4 tries"

The integration failed to start 4 times in 7 minutes, with an error that Home Assistant does not try again by itself. Off Duty stops there and leaves it as it is. Open **Settings → Devices & services**, read the error on the integration and reload it there once the device is on. If the device only needs more time, raise *If it does not start* under **More options** in its rule: up to 6 tries, which take 31 minutes.

## The log says "Wake-up signal sent", but the device does not start

The signal left Home Assistant, and nothing can say whether the device got it. Check that Wake-on-LAN is turned on in the settings of the device itself, that it is on a cable or can be woken over Wi-Fi, and that it is in the same network as Home Assistant. See [Wake it over the network](rules.md#wake-it-over-the-network).

*Wake-up signal not sent* means that Home Assistant does not know the network card of the device any more, or that its network did not take the signal.

## The log says "Could not turn it on · Try 3 of 3"

Off Duty asked the switch of a must-stay-on device to turn on 3 times, and the switch never reported *on*. The plug or its integration does not answer. Look at the plug in Home Assistant: can you switch it there? If a reload of its integration helps, choose [Reload its integration, then alert](must-stay-on.md#if-turning-it-on-fails) in the device's rule, and Off Duty does that for you the next time.

## The log says "Reloaded its integration" for an integration I did not expect

Off Duty reloads the integration of the **switch** you chose under *Its switch*, not the one of the device behind it. It does so once, after 3 tries without an answer, and at most once an hour for an integration. Hubs such as Zigbee, Z-Wave and MQTT are never reloaded. To stop it, choose *Alert at once* under [If turning it on fails](must-stay-on.md#if-turning-it-on-fails).

## I reload the integration and it is unloaded again

The device is still off duty, so Off Duty unloads it again. Use **Wake** instead, or [pause](pause.md) Off Duty while you work on it.

## "Unload failed" in the log

The integration did not let Home Assistant unload it. Home Assistant usually needs a restart before that integration works again. Please report it to the integration's own project, with the error from the log.

## A rule that cannot work

A rule reads a plug, an entity, a person or a calendar. When that is deleted, disabled, or unavailable for a long time, the rule can no longer tell whether the device is off. Off Duty checks this for every rule and says it in two places:

- On the Overview, under **Needs attention**, with the button **Fix rule**.
- As a **Repairs** issue in Home Assistant's settings, one for each device, or one for the rule of a label or a room. It clears itself when the rule works again. No notification is sent for it.

| What the row says | What it means | What happens to the device |
|---|---|---|
| *Its rule uses switch.office_plug, which does not exist any more* | The entity was deleted, and has been gone for 5 minutes. | That condition counts as not true. With one condition the device goes back on duty and its integration is set up again |
| *Its rule uses Office plug, which is disabled in Home Assistant* | Somebody disabled the entity. | The same, at once |
| *Its rule uses Garden plug, unavailable for 9 days · the rule keeps its last answer* | The entity has been unavailable or unknown for more than 24 hours without a break, or its integration is not loaded. | Nothing changes: a device that was off duty stays off duty, and one that was on duty stays on duty |
| *Its rule uses script.park_the_printer, which does not exist any more* | A [script](rules.md#scripts-before-and-after) of the rule was deleted. A disabled one is named the same way | Nothing changes: the rule goes on working, only that script does not run |
| *Its rule uses todo.garden, which does not exist any more* | The to-do list of a [checklist](rules.md#a-season-checklist) was deleted. A disabled one is named the same way | Nothing changes: the rule goes on working, only its checklist is not put on a list |
| *Its rule uses switch.spare_pump, which does not exist any more* | The [spare](must-stay-on.md#a-spare-that-takes-over) of a must-stay-on device was deleted. A disabled one is named the same way | Nothing changes: the device is watched as before, only its spare cannot be turned on |
| *Its rule asks about public holidays, and nobody says which days those are: every day counts as an ordinary day* | Nothing is chosen under [Settings > Public holidays](the-panel.md#where-public-holidays-come-from), or the calendar or sensor there is gone or does not answer. The rule itself is fine: look at the setting. | The rule goes on as if there were no public holidays |
| *Its rule does not work: …* | The rule follows a device that is not watched any more, uses a [saved condition](rules.md#saved-conditions) that is not there any more, waits for a person or a calendar that is gone, goes by a [room](rules.md#while-a-room-is-empty) that was deleted or has no presence or motion sensor left, waits for an [access point](rules.md#while-its-access-point-is-down) that was deleted or that nothing reports on any more, asks a host that was never found, or has a template with an error. | See that rule under [Rules](rules.md) |

The row is **orange** as long as the device is on duty, or off duty for another reason. It is **red** when the device is off duty by the very condition that cannot be worked out: it is then held there by an old answer, and stays unloaded even when you switch it on.

To fix it, press **Fix rule**. The editor opens with the reason at the top. Choose another plug or entity, or remove that condition, and save. If the entity is only unavailable, getting it back online is enough: the warning goes away when it reports a real state. Or press **Wake** on the device if you need it now.

If you only **renamed** the entity, there is nothing to fix: Off Duty [follows a rename](rules.md#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable) by itself. A template is the exception, because an entity ID is plain text in it.

A plug that drops off the Wi-Fi overnight is not pointed out: the limit is 24 hours in a row. Off Duty remembers since when an entity has been unavailable through a restart of Home Assistant.

An entity that is **gone for a moment** is not pointed out either, and changes nothing. Reloading your YAML takes a template switch away for a second, and some integrations delete an entity and make it again. Only when the entity has been gone for **5 minutes** does its condition count as not true. If the device has a boot delay longer than 5 minutes, Off Duty waits that long instead. Until then the rule keeps its last answer.

A condition that looks at [an attribute](rules.md#an-attribute-of-the-entity) is pointed out when the entity is there but the attribute has been missing for **a week**, not after 24 hours: many attributes are only there while a device is on. The row then names both, for example *Receiver (Source)*.

Two things are never pointed out:

- An entity that says nothing because **Off Duty itself unloaded its integration**. A rule may read an entity of another watched device, and that device may be off duty for weeks. The 24 hours start to count when its integration is set up again.
- The switch of a device that must stay on while you are [working on it](must-stay-on.md#working-on-it).

A rule that cannot work is not also [suggested as unused](suggestions.md#a-rule-that-is-not-used).

**Changed in version 1.0.0:** before, a rule whose plug or entity was deleted kept its last answer for ever. A device that was off duty at that moment stayed unloaded until you noticed. It now goes back on duty: 5 minutes after the entity was deleted (or after the boot delay of the device, when that is longer), and at once when the entity was disabled.

## I cannot save a rule: the entity belongs to the integration that would be unloaded

Once unloaded, that entity could never say that the device is back. Choose the smart plug, or another entity from a different integration.

## No suggestions

- Off Duty first looks 2 minutes after a start, then once a day. **Settings → Look now** does it straight away.
- Most suggestions need at least 3 outages in your history. See [Suggestions](suggestions.md).
- A device whose integration cannot connect is suggested after 10 minutes of retrying, without history. Not when the integration says *Failed to set up* without *will retry*, and not for integrations that are never unloaded.
- The recorder must be running, and must record the device and its plug.

## Notifications do not arrive

Use [**Send a test**](alerts-and-notifications.md#send-a-test) beside the place in the settings, and press **It arrived** on the phone. The log has a line *Alert not sent* with the error when a notifier fails.

## Off Duty is not in the sidebar

Only administrators see it, unless an administrator lets other users look ([Who sees the panel](the-panel.md#who-sees-the-panel)). If you are an administrator, check that the integration is loaded in **Settings → Devices & services**, and reload the page.

## Off Duty says I have no access

You are no administrator, and no administrator chose you under **Settings → Who sees the panel**. The entry is in your sidebar because somebody else was chosen: Home Assistant cannot show a sidebar entry to some users only. [Who sees the panel](the-panel.md#who-sees-the-panel).

## Off Duty does not start after I went back to an older version

Off Duty keeps its rules, and what it knows about each device, under a version number. An update may change how they are kept. It then saves a copy of the old ones first, and the log gets a line *Stored data updated*.

An older Off Duty cannot always read what a newer one wrote. When it cannot, it does not start and changes nothing: the integration shows an error that says so. Update Off Duty again, or restore the Home Assistant backup from before the update.

The copies are in the `.storage` folder of Home Assistant's configuration, and their names start with `off_duty.backup_`. They are removed when you remove Off Duty.

## A quick look: system information

**Settings → System → Repairs → ⋮ → System information** has a block **Off Duty** with a few figures:

| Line | What it says |
|---|---|
| Devices watched | How many devices have a rule, their own or the one of a label or a room. |
| Off duty now | How many are off duty, and for how many of them the integration is unloaded. |
| Must stay on | How many, and whether any of them needs attention: missing, switched off, a wrong or stuck value, a low battery, a weaker signal or quiet. |
| Last look for suggestions | When Off Duty last went through the history, how long that took and how many suggestions it found. |
| Last error | When something last went wrong, and what kind of thing: an integration that did not start or could not be unloaded, a device that did not come back or went missing, a switch that could not be turned on, a notification that could not be sent. It is the last such line of the [log](the-panel.md). *None* when the log has no such line. |
| Turned on again this week | How often Off Duty turned the switch of a must-stay-on device on again in the last 7 days. |

**Manage** opens the panel. When Off Duty is not running, the block has one line, *Status*, that says so.

The block names no device: the page has a **Copy** button, and what it copies often ends up in an issue report. The texts behind the labels are in English for the same reason.

## What to send with an issue report

Two things help most:

1. **The diagnostics.** **Settings → Devices & services → Off Duty → ⋮ → Download diagnostics** saves a file. Attach it to the issue.
2. **What you saw**, and when: the device, what it did, what you expected. The time matters, because the file has the log with times.

The file is made to be posted in public. It has:

- the version of Off Duty, and the versions its rules and its stored data are kept under;
- the settings: boot delay, the minutes before a device counts as missing or not back, whether suggestions, the weekly summary and the reason in the name are on, and how many places alerts go to;
- the counts of the system information block, and the last error;
- every watched device: the shape of its rule (which kinds of conditions, joined how, with their numbers, times and dates), whether it is off duty and since when, what each condition last said, waits, tries, wakes, how often people woke it in 4 weeks (never when), trials, by hand or holiday, and for a must-stay-on device its switch, battery and maintenance;
- of the integration of each device: which integration it is and whether it is loaded;
- what is wrong with a rule, as Off Duty sees it;
- the last look for suggestions: when, how long, how many of each kind, how many new devices are asked about, and how many integrations fill the log (never which lines);
- the timers that are running, the pause and holiday mode;
- the last 100 lines of the log: the time, the device and the kind of line.

It leaves out, or replaces:

| What | What the file has instead |
|---|---|
| Names of devices, rooms, labels and integrations | Nothing. A device is its id, a random text Home Assistant made. |
| Entity ids: plugs, sensors, people, calendars, automations, scripts, to-do lists | A number, the same one everywhere in the file: `switch.entity_3`. So it still shows that two rules read the same plug. |
| The [app](rules.md#stop-an-app-too) a rule stops | `app_1`, and whether Off Duty stopped it. |
| The address or name of a *no answer* rule | `host_1`, and whether it is an address or a name. |
| The text of a template | How long it is, and a mark that only shows whether two templates are the same. |
| The word of a calendar rule | How long it is. |
| The [note and where the device is kept](rules.md#a-note-and-where-the-device-is-kept) | Only that the rule has them. |
| The lines of a [checklist](rules.md#a-season-checklist) | Only that the rule has them. |
| A state an entity rule waits for | Kept for plain ones such as `on`, `off` and `home`. Any other is `state_1`. |
| Where alerts go to | How many places, and how many are phones. |
| The reasons and names in the log | Nothing: only the kind of each line. |

Anything the file's maker does not know, such as a key somebody wrote into a rule by hand, is left out with only its name listed.

Home Assistant adds a few things of its own to every diagnostics file: its version and kind of installation, the list of your custom integrations with their versions, and the **Repairs issues of Off Duty that are open**. Those issues carry the name of the device they are about. Off Duty cannot change that part. So read the file before you post it, and take a name out of `issues` if you want to.

## Still stuck

[Open an issue](https://github.com/tempus2016/off-duty/issues/new/choose) and add the diagnostics, as described in [What to send with an issue report](#what-to-send-with-an-issue-report).
