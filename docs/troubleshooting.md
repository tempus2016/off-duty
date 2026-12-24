# Troubleshooting

Start with the **Log** tab in the panel. Every line has a reason, and **Problems** shows only what went wrong. Choose a device above the list to see only its lines, and use **CSV** to [download them](the-panel.md#the-csv-file), for example to add to an issue.

## I am fault finding and want everything loaded

Choose **Pause** on the Overview. Nothing is unloaded until the pause ends, and what is unloaded now is set up again at once. See [Pause](pause.md).

## The device is off duty, but its integration still shows as failed

It is probably [marked only](how-it-works.md#marked-only). Open the device and look under **More options**, or read the `note` attribute of its binary sensor:

| Note | What to do |
| --- | --- |
| *Shares its integration with other devices* | Open the device and tick **Include all devices of this integration**, or give the other devices a rule too. It is unloaded only while all of them are off duty |
| *… is never unloaded* | Nothing. Other things depend on that integration |
| *Kept loaded so it can be seen again* | Choose *Set off* again, with a date or *until I wake it* |

## The device stays unavailable although it is on

- The Overview shows it as waking up: the boot delay is still running. Choose **Wake** to skip it.
- The Overview shows it as waking up with *Did not start*: its integration failed to start after the boot delay, and Off Duty or Home Assistant is [trying again](how-it-works.md#if-the-integration-does-not-start). **Now** makes the next try at once. If that happens every day, give the device a longer boot delay.
- It is still off duty: the reason says which rule or setting holds it. The [time of day](rules.md#between-two-times-of-day), date and sun rules do not look at whether the device is on.
- It is on duty: reload its integration in **Settings → Devices & services** and read the error there.

## "Did not come back", but the device is fine

It needs longer to start than the boot delay plus 10 minutes, or the rule ends before the device is really on. Give the device a longer boot delay, or change the times. Under **More options**, the editor says [how long the device needed](how-it-works.md#how-long-a-device-needs) on its last starts. You can also raise the 10 minutes in the settings.

## The log says "Gave up after 4 tries"

The integration failed to start 4 times in 7 minutes, with an error that Home Assistant does not try again by itself. Off Duty stops there and leaves it as it is. Open **Settings → Devices & services**, read the error on the integration and reload it there once the device is on. If the device only needs more time, raise *If it does not start* under **More options** in its rule: up to 6 tries, which take 31 minutes.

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
| *Its rule does not work: …* | The rule follows a device that is not watched any more, waits for a person or a calendar that is gone, asks a host that was never found, or has a template with an error. | See that rule under [Rules](rules.md) |

The row is **orange** as long as the device is on duty, or off duty for another reason. It is **red** when the device is off duty by the very condition that cannot be worked out: it is then held there by an old answer, and stays unloaded even when you switch it on.

To fix it, press **Fix rule**. The editor opens with the reason at the top. Choose another plug or entity, or remove that condition, and save. If the entity is only unavailable, getting it back online is enough: the warning goes away when it reports a real state. Or press **Wake** on the device if you need it now.

If you only **renamed** the entity, there is nothing to fix: Off Duty [follows a rename](rules.md#when-an-entity-of-a-rule-is-renamed-deleted-or-unavailable) by itself. A template is the exception, because an entity ID is plain text in it.

A plug that drops off the Wi-Fi overnight is not pointed out: the limit is 24 hours in a row. Off Duty remembers since when an entity has been unavailable through a restart of Home Assistant.

An entity that is **gone for a moment** is not pointed out either, and changes nothing. Reloading your YAML takes a template switch away for a second, and some integrations delete an entity and make it again. Only when the entity has been gone for **5 minutes** does its condition count as not true. If the device has a boot delay longer than 5 minutes, Off Duty waits that long instead. Until then the rule keeps its last answer.

Two things are never pointed out:

- An entity that says nothing because **Off Duty itself unloaded its integration**. A rule may read an entity of another watched device, and that device may be off duty for weeks. The 24 hours start to count when its integration is set up again.
- The switch of a device that must stay on while you are [working on it](must-stay-on.md#working-on-it).

A rule that cannot work is not also [suggested as unused](suggestions.md#a-rule-that-is-not-used).

**Changed in this version:** before, a rule whose plug or entity was deleted kept its last answer for ever. A device that was off duty at that moment stayed unloaded until you noticed. It now goes back on duty: 5 minutes after the entity was deleted (or after the boot delay of the device, when that is longer), and at once when the entity was disabled.

## I cannot save a rule: the entity belongs to the integration that would be unloaded

Once unloaded, that entity could never say that the device is back. Choose the smart plug, or another entity from a different integration.

## No suggestions

- Off Duty first looks 2 minutes after a start, then once a day. **Settings → Look now** does it straight away.
- Most suggestions need at least 3 outages in your history. See [Suggestions](suggestions.md).
- A device whose integration cannot connect is suggested after 10 minutes of retrying, without history. Not when the integration says *Failed to set up* without *will retry*, and not for integrations that are never unloaded.
- The recorder must be running, and must record the device and its plug.

## Notifications do not arrive

Use **Send a test** in the settings. The log has a line *Alert not sent* with the error when a notifier fails.

## Off Duty is not in the sidebar

Only administrators see it. If you are one, check that the integration is loaded in **Settings → Devices & services**, and reload the page.

## Off Duty does not start after I went back to an older version

Off Duty keeps its rules, and what it knows about each device, under a version number. An update may change how they are kept. It then saves a copy of the old ones first, and the log gets a line *Stored data updated*.

An older Off Duty cannot always read what a newer one wrote. When it cannot, it does not start and changes nothing: the integration shows an error that says so. Update Off Duty again, or restore the Home Assistant backup from before the update.

The copies are in the `.storage` folder of Home Assistant's configuration, and their names start with `off_duty.backup_`. They are removed when you remove Off Duty.

## Still stuck

[Open an issue](https://github.com/tempus2016/off-duty/issues/new/choose) and add the diagnostics: **Settings → Devices & services → Off Duty → ⋮ → Download diagnostics**. The file has your rules, the names of the watched devices and the last 50 log lines. Read it before you post it.
