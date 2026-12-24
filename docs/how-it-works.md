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
