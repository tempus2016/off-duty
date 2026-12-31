# FAQ

## Does Off Duty switch my devices off?

No. It never switches a device off. It only switches *on* the switch of a [must-stay-on](must-stay-on.md) device, if you ask for that, the [spare](must-stay-on.md#a-spare-that-takes-over) you chose for one, and the switch you chose for a device under [Waking turns this on first](rules.md#wake-turns-a-plug-on), when somebody wakes it or, if you choose that, for [an event in your calendar](rules.md#wake-it-for-an-event). Everybody who can wake the device can turn that switch on this way. When you tick automations in a rule, it switches those off while the device is off duty, and on again afterwards. If you choose so, it also [starts a sleeping device over the network](rules.md#wake-it-over-the-network). It can also start [a script you chose](rules.md#scripts-before-and-after) before a device goes off duty and when it is back: what that script does is up to you. And if you choose one, it [stops an app](rules.md#stop-an-app-too) of Home Assistant while the device is off duty, and starts it again.

## Why not disable the integration instead?

Disabling removes its entities from your dashboards and automations. Off Duty unloads it, so the entities stay and read `unavailable`.

## Do my automations break while a device is off duty?

No. Its entities read `unavailable`, as they do now when the device is off, and automations keep their references to them. An automation that triggers on the device simply does not run. The exception is a rule that has the integration [run for a minute at night](rules.md#a-minute-at-night-for-its-login-and-its-updates), which is off unless you choose it.

If an automation should not run at all while the device is off duty, for example one that warns you that the device does not answer, tick it under [While it is off duty, also switch off](rules.md#switch-automations-off-too) in the device's rule. Off Duty switches it off, and on again when the device is back. It only switches on what it switched off itself.

## Can I use it with Zigbee devices?

Yes, but they are [marked only](how-it-works.md#marked-only). The integration also runs your other Zigbee devices, so Off Duty leaves it alone. *Must stay on* works fully for them. Zigbee2MQTT may write in its log that it cannot reach them: see [Zigbee2MQTT](zigbee-esphome-frigate.md#zigbee2mqtt).

## Does an ESPHome device that sleeps need a rule?

No. It says goodbye before a deep sleep, and Home Assistant keeps its entities available. See [ESPHome devices that sleep](zigbee-esphome-frigate.md#esphome-deep-sleep), also for how to hear about an empty battery.

## Can it stop the errors of Frigate about a camera that is off?

Not by itself, but [one automation](zigbee-esphome-frigate.md#frigate) can: it turns the camera off in Frigate while it is off duty, and on again afterwards.

## Can I keep an integration loaded and still mark the device off duty?

Yes. Turn on [Only mark it](rules.md#only-mark-it) under *More options* in the device's rule. Off Duty then says that the device is off on purpose, for Shepherd and your automations, and leaves its integration alone. Hubs work like this by themselves.

## Can a device have two rules?

One rule, with up to [six conditions](rules.md#more-than-one-condition), joined by *And* or *Or* and in groups when you need both, and up to three [exceptions](rules.md#exceptions) that keep the device on duty whatever the conditions say. For anything more complicated, use the rule [*While a template is true*](rules.md#while-a-template-is-true), or let an automation flip an Off Duty switch.

## Can several devices share one rule?

Yes. Give a [label or a room a rule](rules.md#a-rule-for-a-label-or-a-room): every device with the label, or in the room, has it, a new device joins on its own, and you change the rule in one place. To give several devices the same rule once, without a label, tick them under [*Use this rule for other devices too*](rules.md#one-rule-for-several-devices): each then has its own copy.

## Can devices start in a certain order?

Yes. In the editor of a device, under *More options*, **Start after** names the devices that have to be back first, such as the network switch before the NAS. And in *Settings*, **Time between two starts** keeps devices that come back together from all starting at the same moment. See [Coming back](how-it-works.md#several-devices-at-once).

## Can it wake a PC or a NAS with Wake-on-LAN?

Yes, when Home Assistant knows the network card of the device. Turn on **Wake it over the network** under *More options* in its editor. See [Wake it over the network](rules.md#wake-it-over-the-network) for when the signal is sent.

## Can an event in my calendar wake a device?

Yes. Choose **Wake it for an event** in its editor, with the calendar and a word such as `film`. If you like, Off Duty starts the integration some minutes before the event, and turns the plug of the device on. See [Wake it for an event](rules.md#wake-it-for-an-event).

## What happens to the history?

Nothing is deleted. The history shows the entities as unavailable while the device is off duty.

## I replaced a broken plug. How does the new one keep the rule and the uptime?

Open the page of the old one in the panel and press **Replace this device…**. Its rule, uptime, outages and log go to the new one. See [Replace a device](the-panel.md#replace-a-device).

## Does it work with Shepherd?

Yes. [Shepherd](https://github.com/tempus2016/z2m-device-tracker) watches the health of your Zigbee, Matter, Z-Wave, Wi-Fi and Bluetooth devices. Since its version 4.0.0 it leaves out devices that are off duty: no problem, no alert and no outage in their history. Nothing needs setting up.

## Can another integration ask whether a device is off duty?

Yes, there is a small [interface for developers](for-developers.md). An automation or a template can read the [entities](entities.md).

## Who warns me when Home Assistant itself is down?

Not Off Duty: it is down as well then. A service outside can do it with the [outside watchdog](alerts-and-notifications.md#outside-watchdog). Off Duty calls it every 5 minutes, and the service warns you when the calls stop.

## Can I see two Home Assistants in one panel?

Yes, to look at. Under **Settings → Other houses** you add up to three of them, and the overview shows what is off duty there and what needs attention. To change something you open the panel of that house. [How to set it up](other-houses.md).

## Does Off Duty use AI?

Only if you want it to. When Home Assistant has an AI that can generate data, the editor can fill in a rule [from a sentence](rules.md#describe-it-in-a-sentence). It sends something only when you press the button, and you check the rule before you save it. Off Duty decides everything else without any AI.

## Can other users see the panel?

Only administrators, until one of them chooses users who may look: **Settings → Who sees the panel**. Those users see the overview, the timeline and the log, and can change nothing. [Who sees the panel](the-panel.md#who-sees-the-panel) has the details, and what it does to the sidebar. Everybody can use the [entities](entities.md) and the [dashboard card](dashboard-card.md) on a dashboard. To leave all but waking a device to administrators, see [Who may control it](the-panel.md#who-may-control-it).
