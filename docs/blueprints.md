# Blueprints

Ready-made automations. Import one, fill in the form, and save: there is no YAML to write.

1. Press **Import blueprint** below and choose your Home Assistant. Or go to *Settings → Automations & scenes → Blueprints → Import blueprint* and paste the address of the file.
2. Choose *Preview*, then *Import blueprint*.
3. Open the blueprint in the list and fill in the form. Each save makes one automation, so you can use a blueprint as often as you like.

The blueprints are not installed with Off Duty: Home Assistant keeps blueprints in your own configuration, where you may change them. *Re-import blueprint* in the list gets the newest one, and replaces what you changed.

They need Off Duty 1.0.0 or newer, for its [triggers](actions-and-events.md#triggers-and-conditions) and [buttons](entities.md).

## Tell me when a must stay on device is missing

Sends a message when a device that [must stay on](must-stay-on.md) goes missing or is switched off, says it again every few hours while that lasts, and tells you when it is back. *Freezer is missing. It must stay on. It is unavailable since 13:38.*

[![Import this blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftempus2016%2Foff-duty%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Foff_duty%2Ftell_me_when_missing.yaml)

| Input | Default | Meaning |
| --- | --- | --- |
| Devices | | The *Missing* sensors of the devices, such as `binary_sensor.off_duty_freezer_missing`. Only these are offered |
| Phones | None | Phones and tablets with the Home Assistant app |
| Notify entities | None | Other ways to send a message, such as a chat or an e-mail integration |
| Show it in Home Assistant | Off | A notification in the sidebar |
| Say it again every | 4 h | While the device is still missing. 0 says it once |
| Tell me when it is back | On | |

Choose at least one of *Phones*, *Notify entities* and *Show it in Home Assistant*, or nobody is told.

Good to know:

- Off Duty sends [alerts of its own](alerts-and-notifications.md) to the people in its settings. Use the blueprint for other people or other devices than those, or turn the alerts off there, or you are told twice.
- It starts when Off Duty calls the device missing: after the minutes you set in **Settings → Must-stay-on devices → Alert after**, not at once.
- While somebody is [working on the device](must-stay-on.md#working-on-it), nothing is said, and the end of the work is not called *back*.
- A phone must allow notifications from Home Assistant. One that has no `notify.mobile_app_…` action stops the automation with an error, after the other ways were told.
- A restart of Home Assistant ends the repeats for a device that is missing at that moment. The next time it goes missing they start again.

## Wake a device before I need it

Wakes devices that are off duty when something happens: a print is sent, somebody comes home, a button is pressed. It can turn their plug on first and wait until they have started. A device that is on duty already is left as it is.

[![Import this blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftempus2016%2Foff-duty%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Foff_duty%2Fwake_before_needed.yaml)

| Input | Default | Meaning |
| --- | --- | --- |
| Devices to wake | | The *Wake* buttons of the devices, such as `button.off_duty_workshop_3d_printer_wake`. Only these are offered |
| When | | One or more triggers: what happens just before you need the devices |
| Turn on first | Nothing | The plug or switch that gives the devices power |
| Then wait | 30 s | The time the devices need to start. Only used when something is turned on first |
| Only if | Nothing | Conditions that must all be true |
| Keep awake for | 0 min | After that the rule decides again. 0 keeps the devices awake until their rule next changes |

Good to know:

- A wake skips the boot delay of the rule. So when the blueprint turns the plug on, give the device time under *Then wait*, or its integration starts before the device answers and has to try again.
- With the rule *Its plug is off* a device comes back by itself once its plug is on, after its boot delay. The blueprint is for when you do not want to wait for that, or when the rule is another one, such as hours of the day.
- If the rule of a device has a switch under [Waking turns this on first](rules.md#wake-turns-a-plug-on), the wake turns the plug on and waits the boot delay by itself. The blueprint then needs no plug and no wait.
- A second trigger while the devices are starting changes nothing.
- Devices that must stay on have no *Wake* button: they are never off duty.

## Holiday mode when everybody is away

Starts [holiday mode](holiday-mode.md) when everybody has been away for a day, and ends it when the first person is back.

[![Import this blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftempus2016%2Foff-duty%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Foff_duty%2Fholiday_when_away.yaml)

| Input | Default | Meaning |
| --- | --- | --- |
| People | | Holiday mode starts when none of them is home |
| Start after everybody has been away for | 24 h | |
| End when the first person is home | On | The devices wake before you are through the door |

Good to know:

- Off Duty can do this by itself: [*Start by itself*](holiday-mode.md#start-by-itself) under *Holiday mode* in the panel. That one also survives a restart of Home Assistant. Use the blueprint when you want to change it or add to it, and do not use both.
- Holiday mode is for the devices you chose last time in the panel. Start it there once, or the automation has no devices and stops with an error.
- Somebody without a device tracker is left out, and being in another zone, such as *Work*, is away.
- A restart of Home Assistant starts the count of the hours again.
- With *End when the first person is home*, a holiday you started by hand ends in the same way: when somebody comes into an empty house.
