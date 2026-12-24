# How it works

## Unloading

Off Duty unloads the device's integration entry. Home Assistant does the same when you reload an integration, but Off Duty waits before setting it up again.

While it is unloaded:

- the entry shows as *Not loaded*, and its retries stop;
- the entities stay where they are, and read `unavailable`;
- nothing is disabled, removed or renamed, so dashboards and automations keep their entities.

A rule can [wait before unloading](rules.md#wait-before-unloading): it then has to hold for a number of minutes first, so a plug that drops out for a moment changes nothing.

## Coming back

When the rule no longer applies, Off Duty waits for the **boot delay** and then sets the integration up. The delay gives the device time to start and join the network. It is 60 seconds by default, and each device can have its own under **More options** in the editor. The highest value is 900 seconds.

*Wake* skips the boot delay.

### If the integration does not start

A device can need longer than its boot delay, or answer with an error the first time. What happens then depends on how the integration fails:

- **Home Assistant tries again by itself.** Most integrations say "not ready yet" when they cannot reach their device. Home Assistant then tries again after 5 seconds, 10, 20 and so on, up to every 10 minutes, for as long as it takes. Off Duty leaves that alone. The Overview shows *Did not start · Home Assistant is trying again*.
- **Nothing tries again.** Some integrations fail with an error instead, and then stay failed until somebody reloads them. Off Duty tries these again itself: **4 tries in all**, with 1 minute before the second, 2 before the third and 4 before the fourth. The Overview shows *Did not start · try 3 of 4 in 2 min*, and **Now** makes that try at once.

The log has a line for each try: *Did not start · Try 2 in 1 min*, and at the end *Set up again · On try 3* or *Set-up failed · Gave up after 4 tries*.

The number of tries is under **More options** in the editor, as *If it does not start*: 1 to 6, where 1 means no more tries. Each wait is twice as long as the one before, so 6 tries take 31 minutes. Devices of one integration share the tries, and the highest number among their rules counts.

- The [did not come back](alerts-and-notifications.md) alert waits for the last try. It never comes while a try is still to come.
- If the rule says off duty again in between, the tries stop and the device goes off duty as ever, without an alert.
- An integration that asks you to sign in again is not tried again: every try would be one more login with a password that is refused.
- The tries carry on after a restart of Home Assistant.

## Marked only

Some devices are marked off duty, while their integration is left alone:

| Situation | What happens |
| --- | --- |
| The integration has only this device | Unloaded while the device is off duty |
| The integration has several devices | Unloaded only while **all** of them are off duty. Give each one a rule, or tick [*Include all devices of this integration*](rules.md#include-all-devices-of-an-integration) in one of them. Until then they are marked only |
| The integration is a hub or a core part of Home Assistant | Never unloaded, always marked only |
| The device is off duty *until it is seen again* | Kept loaded, or it could never be seen |

A marked device still has its `binary_sensor`, its reason and its line on the Overview. Only the unloading is left out. The editor says which case applies to a device under **More options**.

### Never unloaded

Off Duty never unloads these integrations, because other things depend on them:

`backup`, `cloud`, `deconz`, `hassio`, `homeassistant`, `hue`, `matter`, `mqtt`, `otbr`, `recorder`, `sun`, `thread`, `zha`, `zwave_js`, and Off Duty itself.

Zigbee2MQTT devices come in through `mqtt`, so they are marked only.

## When something is unavailable

A plug that is `unavailable` says nothing about the device behind it. While the plug, the entity or the sun in a rule has no usable state, Off Duty keeps the last answer.

## Restarts

Rules, the log, holiday mode and anything set by hand survive a restart. Home Assistant sets up every integration when it starts. Off Duty unloads the ones that are off duty once the start has finished, so a few errors in the log during the start are normal.

## Privacy

Everything runs inside Home Assistant. Off Duty sends nothing anywhere, apart from the notifications you choose.
