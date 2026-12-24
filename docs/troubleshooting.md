# Troubleshooting

Start with the **Log** tab in the panel. Every line has a reason, and **Problems** shows only what went wrong.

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
