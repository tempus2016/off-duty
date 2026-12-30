# How it works

## Unloading

Off Duty unloads the device's integration entry. Home Assistant does the same when you reload an integration, but Off Duty waits before setting it up again.

While it is unloaded:

- the entry shows as *Not loaded*, and its retries stop;
- the entities stay where they are, and read `unavailable`;
- nothing is disabled or removed, and nothing is renamed unless you turned on [showing the reason](the-panel.md#settings) in the integration's name, so dashboards and automations keep their entities.

A rule can [wait before unloading](rules.md#wait-before-unloading): it then has to hold for a number of minutes first, so a plug that drops out for a moment changes nothing. It can also [run a script first](rules.md#scripts-before-and-after): the integration then stays loaded until the script is done, for at most 10 seconds. After the integration is unloaded, a rule can also [stop an app](rules.md#stop-an-app-too) that only this device needs. The app is started again before the integration is set up.

### While an update is being installed

Unloading an integration in the middle of a firmware update could break the installation off. So when an [update entity](https://www.home-assistant.io/integrations/update/) of an integration says that it is installing, Off Duty does not unload that integration. The device is off duty as always, and its row says *kept loaded while an update is being installed*. When the installation is done, the integration is unloaded within a minute.

- **At most 2 hours.** An entity that says "installing" for longer probably hangs, and the integration is unloaded anyway.
- **A device that restarts** in the middle is unavailable for a while. That counts as installing for 10 minutes.
- A [script that runs before](rules.md#scripts-before-and-after) the device goes off duty waits as well, because it could cut the power. So does [reloading the integration of a switch that hangs](must-stay-on.md).
- Off Duty only knows of an installation that Home Assistant shows. It does not see one that you started on the device or in the app of its maker, unless the integration reports it.
- It cannot help when you switch the plug of the device off yourself.

## Coming back

When the rule no longer applies, Off Duty waits for the **boot delay** and then sets the integration up. The delay gives the device time to start and join the network. It is 60 seconds by default, and each device can have its own under **More options** in the editor. The highest value is 900 seconds.

For a rule whose end is known ahead, such as one with times, the integration can [start a few minutes before that](rules.md#start-early) instead. The device then stays off duty until its rule ends, and is on duty at that moment, without the boot delay.

*Wake* skips the boot delay, unless it had to [turn the plug on](rules.md#wake-turns-a-plug-on) first or [starts the device over the network](rules.md#wake-it-over-the-network).

### Ready when it answers

A boot delay has to fit the slowest start, so most of the time a device is ready long before it is over. Under **More options** in the editor, **Ready when it answers** ends the boot delay as soon as the device answers on the network. It is off at first, and each device has its own.

While the boot delay runs, Off Duty sends the device a ping every 5 seconds. When it answers, and still does 3 seconds later, its integration is set up. The Overview shows *Waiting for an answer · 49 s at most*, and the log says what it saved: *Set up again · It answered after 11 s, 46 s sooner*.

**The boot delay is still the longest it waits.** An answer can only make the wait shorter, so choose a boot delay that is long enough without it. The whole delay counts when:

- **the device does not answer**, or no ping can be sent. Some devices never answer a ping;
- **it answered all the time.** Off Duty has to see it silent first. A device that is just being switched off, or that restarts, still answers for a moment, and that says nothing about being ready;
- **the integration does not start yet**, although the device answers. That try does not count: the integration is unloaded again, waits for the end of the boot delay, and then gets all its [tries](#if-the-integration-does-not-start). The log says *Did not start · Tried again when its boot delay is over*.

Good to know:

- The setting is only there when Home Assistant knows the address of the device: from the settings of its integration, from a router that tracks it, or from its own web page. The editor, which is for administrators, shows that address. It is looked up each time and not stored, and it is in no log line, attribute or notification.
- Only addresses in your own network are asked, as with the rule [*It does not answer on the network*](rules.md#it-does-not-answer-on-the-network).
- When devices share an integration, one that has no such setting still waits its own boot delay, and the integration with it.
- *Wake* skips the boot delay and asks nothing. When it had to [turn the plug on](rules.md#wake-turns-a-plug-on) first or [starts the device over the network](rules.md#wake-it-over-the-network), the device is asked.
- It is not for a device that is [marked only](#marked-only), one that must stay on, or a rule for a label or a room, and it is not copied to other devices.

### Several devices at once

When the power is back, or a rule for many devices ends, their integrations are set up at the same moment. On a small computer, or behind one router, that can be a lot at once. Under **Settings → When a device comes back**, **Time between two starts** puts some seconds between them: 0 to 30, and 0, the default, starts them together.

With 8 seconds and four devices that are due at the same moment, the Overview shows *Setting up in 5 s*, *13 s*, *21 s* and *29 s*. Those are the real moments, also in the `setup_at` attribute.

- Devices that share an integration are one start.
- A device that you **wake** goes first and is not held up. The others then wait from that moment.
- A [pause](pause.md), deleting a rule and turning Off Duty off set everything up at once, as ever.
- The time also counts for an [early start](rules.md#start-early) and for the next [tries](#if-the-integration-does-not-start) of Off Duty.
- After a restart, Home Assistant sets up all integrations by itself. Off Duty does not change that.

### One device after another

Some devices need another one first: the NAS needs the network switch, and the cameras need the NAS. Under **More options** in the editor, **Start after** names up to 3 devices that have to be back before this one starts.

The integration then waits for its own boot delay, and after that until all of those devices are **back**: on duty, with an integration that runs, and answering. One that says nothing for a minute after its integration runs counts as back too. The Overview says what a device waits for: *Waiting for NAS · 9 min at most*.

**It never waits longer than 10 minutes** after its own boot delay. Then it starts anyway, and the log says *Not waited any longer · NAS was not back after 10 min*.

It does not wait for a device that will not come:

- one that is off duty for longer. If the times, dates or events of its rule say that it is back within those 10 minutes, it is waited for;
- one that Off Duty already raised an alert about, that must stay on and is switched off, or that is [being worked on](must-stay-on.md#working-on-it);
- one whose integration is disabled, or did not start and is not tried again;
- one that Off Duty does not watch any more.

Good to know:

- Only devices that Off Duty watches can be chosen, also ones that must stay on. A device that is always on and not watched needs no place here.
- Two devices cannot wait for each other, also not by way of a third one. The editor does not offer such a device, and an import or an [earlier rule](the-panel.md#earlier-rules) that would do it is refused.
- When you **wake** a device, it waits for nobody. If that turns its plug on first, it still gets its boot delay.
- When both are set, the order goes first, and then the time between two starts.
- An [early start](rules.md#start-early) waits as well. If the other device is not back before the rule ends, the integration starts as without an early start.
- The *did not come back* alert and the [script for when it is back](rules.md#scripts-before-and-after) count from the moment the integration really starts.
- It is not for a rule for a label or a room, and it is not copied to other devices.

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

### How long a device needs

Off Duty times every start: from the moment the rule ends, which is the moment the boot delay starts, to the moment the device answers. It has answered when its integration is loaded and one of its entities is available again. Diagnostic entities, such as an uptime, only count when the device has no others. The last 8 starts of each device are kept.

- **The first try worked.** The device was ready within the boot delay, or within the shorter wait when it [answered sooner](#ready-when-it-answers). How long it really took is not known, so this is no measurement.
- **The first try failed, or the integration started before the device answered.** The time until the device answered is a measurement. Home Assistant and Off Duty try again at set moments, so it can be a little more than the device needed.

When at least 3 of those starts took longer than the boot delay, the editor shows what the device needs under **More options**, with a longer delay to use:

![Under the boot delay of 60 s: It needs about 95 s, measured on the last 8 starts, with a button Use 120 s](images/boot-delay.png)

The bars are the starts, and the dashed line is the boot delay of now. **Use 120 s** fills in the field: **nothing changes until you save.** The value is what the device usually needs plus a quarter, and never less than its longest start. It is rounded up to 10 seconds, or to 30 seconds above 2 minutes. If you would rather not press that button each time, let Off Duty [make the delay longer by itself](#a-boot-delay-that-gets-longer-by-itself).

When the first try failed 3 times in a row, the device also shows up under [Suggestions](suggestions.md#a-longer-boot-delay) in the Overview.

Without a suggestion, one line under the field says how the last starts went: *The last 8 starts were ready within 60 s*. A shorter delay is never suggested: when every first try works, nothing says how much less would also do.

These starts are not timed, because they say nothing about how long the device needs:

- **Wake**, and something set by hand or a holiday that ends: the device may have been on or off for hours.
- A start that was going on while Home Assistant restarted or Off Duty reloaded, for example because you saved a rule.
- A device that went off duty again before it answered.
- A start that was tried before the boot delay was over, because the device [answered on the network](#ready-when-it-answers) or somebody woke it, and that did not work at once. The later tries then came sooner too.
- A start that had to wait [for another device](#one-device-after-another), or for the [time between two starts](#several-devices-at-once) and then worked at once. The device had more time than its boot delay, so that says nothing about the delay.
- A start that took longer than 15 minutes, ended in the [did not come back](alerts-and-notifications.md) alert, or that Off Duty gave up on: somebody switched the device on later.
- A device that is [marked only](#marked-only): its integration was never unloaded.

A rule that ends before the device has power, such as a time rule with a timer plug that switches a minute later, counts that minute too. That is right: the boot delay has to cover it.

### A boot delay that gets longer by itself

Under **More options**, **Make it longer by itself** lets the boot delay of a device follow [its last starts](#how-long-a-device-needs). It is off at first, and Off Duty never changes the delay of a rule without it.

- **When it gets longer:** when at least 3 of the last 8 starts took longer than the boot delay. The new one is worked out as for the button: what the device usually needs plus a quarter, and never less than its longest start. One start that took far longer than the others does not decide: the new delay is at most twice what those starts usually took.
- **How often:** once a day at most, and never in the middle of a start. It never goes over 900 seconds.
- **It never gets shorter.** When every first try works, nothing says how much less would also do. Trying it out would make starts fail, after which the delay would have to grow again.

Each change is a line in the log: *Boot delay changed · 60 s to 120 s: it needed about 95 s*. The editor says which delay it uses now, and why: *Uses 120 s now, because its starts took longer than the 60 s it began with. Last changed on 28 Dec 2026.*

The boot delay in the field, or the default of the settings when it is empty, is where it begins. It stays as you set it. **To begin again**, for example with a shorter delay, change the field and save. If the starts Off Duty remembers took longer than that, it gets longer again at once.

Good to know:

- It does not go together with [Ready when it answers](#ready-when-it-answers): a delay that ends early says little about how long the device needs. Turning one on in the editor turns the other off. A file of rules that has both for one device is refused for that device.
- What it learned is kept through a restart, and comes back with *Undo*. It is not in a [file of rules](the-panel.md#rules-as-a-file), because it is about this device in this house.
- It is for the rule of one device, not for a rule of a [label or a room](rules.md#a-rule-for-a-label-or-a-room), and it is not copied to other devices.
- When devices share an integration, that still waits for the one with the longest boot delay.

## Marked only

Some devices are marked off duty, while their integration is left alone:

| Situation | What happens |
| --- | --- |
| The integration has only this device | Unloaded while the device is off duty |
| The integration has several devices | Unloaded only while **all** of them are off duty. Give each one a rule, or turn on [*Include all devices of this integration*](rules.md#include-all-devices-of-an-integration) in one of them. Until then they are marked only |
| The device has parts that Home Assistant shows as devices of their own, such as the channels of a relay | A part with a rule of its own counts like any other device: one that must stay on keeps the integration loaded. A part without a rule goes with the device it belongs to |
| The integration is a hub or a core part of Home Assistant | Never unloaded, always marked only |
| The device is off duty *until it is seen again* | Kept loaded, or it could never be seen |
| A rule reads an entity of this integration to know when to bring it back. For example, the PC is off duty while its plug draws little, and the plug follows the PC | Kept loaded: with the plug's integration unloaded, nothing could see the PC come on again |
| The rule of the device has [*Only mark it*](rules.md#only-mark-it) turned on | Never unloaded for this device, because you asked for that. Other devices of the same integration are then marked only too |

A marked device still has its `binary_sensor`, its reason and its line on the Overview. Only the unloading is left out. The editor says which case applies to a device under **More options**. The attribute `unloaded` of the sensor tells the two apart: it is `false` for a device that is only marked, and `note` says why.

### Never unloaded

Off Duty never unloads these integrations, because other things depend on them:

`backup`, `cloud`, `deconz`, `hassio`, `homeassistant`, `hue`, `matter`, `mqtt`, `otbr`, `recorder`, `sun`, `thread`, `zha`, `zwave_js`, and Off Duty itself.

Zigbee2MQTT devices come in through `mqtt`, so they are marked only. Zigbee2MQTT itself goes on looking for such a device for a while: see [how to make it stop](zigbee-esphome-frigate.md#zigbee2mqtt).

## When something is unavailable

A plug that is `unavailable` says nothing about the device behind it. While the plug, the entity or the sun in a rule has no usable state, Off Duty keeps the last answer. After 24 hours of that it warns you, see [A rule that cannot work](troubleshooting.md#a-rule-that-cannot-work).

An entity that was **deleted or disabled** is different: it will never report again. Its condition counts as not true, so the device goes back on duty. A disabled entity counts at once. A deleted one counts after it has been gone for 5 minutes, or for the boot delay of the device when that is longer: until then the last answer stands, so an entity that disappears for a moment while your YAML reloads changes nothing. Off Duty decides this only once Home Assistant has finished starting, because until then an entity may simply not have been made yet.

## Loaded for a minute

There is one case in which Off Duty loads an integration while its devices stay off duty: when their rules ask to [keep a login alive or to look for updates](rules.md#a-minute-at-night-for-its-login-and-its-updates). That takes a minute, at night, and is off unless you choose it.

## Restarts

Rules, the log, holiday mode, a [pause](pause.md) and anything set by hand or [planned once](rules.md#off-duty-once) survive a restart. Home Assistant sets up every integration when it starts. Off Duty unloads the ones that are off duty once the start has finished, so a few errors in the log during the start are normal.

## Privacy

Everything runs inside Home Assistant. Off Duty sends nothing to the internet by itself. It sends the notifications you choose, and pings to devices on your own network: for the rule *It does not answer on the network*, and before it suggests that rule. When you use [Describe it in a sentence](rules.md#describe-it-in-a-sentence), your sentence and the names of some entities go to the AI you set up in Home Assistant, and only when you press its button. With the [outside watchdog](alerts-and-notifications.md#outside-watchdog) it calls one address of yours every 5 minutes, with nothing about your house in the call. That is off until you give an address. When you add [other houses](other-houses.md), it keeps a connection to each of them and logs in with the token you gave. It sends nothing about this house.
