# Zigbee, ESPHome and Frigate

Some programs keep asking for a device that is off on purpose, or have their own way to say that it sleeps. This page says what to set in them. Off Duty changes nothing in these programs itself and sends nothing to your MQTT broker.

This page was written from the source of the versions it names. It was not tried with a real Zigbee network, a real ESPHome device or a real Frigate.

## Zigbee2MQTT

*Checked with Zigbee2MQTT 2.14.4.*

A Zigbee2MQTT device is [marked only](how-it-works.md#marked-only), so Zigbee2MQTT goes on looking for it. With **Availability** turned on, it pings a device on mains power that it does not hear, and writes `Failed to ping` in its log each time.

It already does so less and less: after about 10 minutes, then 15, 30, 60, 120 and so on. That is its setting *Backoff*, which is on by default. To make it stop altogether after a few tries, use **Pause on backoff greater than** (Zigbee2MQTT 2.3.0 or newer). It is in the settings of Zigbee2MQTT under *Availability*, or in its `configuration.yaml`:

```yaml
availability:
  enabled: true
  active:
    pause_on_backoff_gt: 5
```

Restart Zigbee2MQTT after that. With 5, it gives up on a device after about two hours. It looks again as soon as the device sends something, which most lamps and plugs do when they get power. The device stays *offline* in the meantime, so this hides nothing from Off Duty, and a device that [must stay on](must-stay-on.md) still counts as missing. The setting is for all devices on mains power.

!!! warning "Do not turn Availability off for one device while it is off"

    Zigbee2MQTT takes that setting without a restart, but only half of it works at once. Home Assistant is told to stop looking at the availability of the device, so a lamp without power shows as **available**, with its last state. The pings that were planned go on until Zigbee2MQTT is restarted. A longer *timeout* for the device makes it look online as well. *Disabled* for a device needs a restart too.

    That is why Off Duty has no switch for this.

## ZHA

*Checked with Home Assistant 2026.12.4.*

There is nothing to set. ZHA asks a silent device a few times, calls it unavailable, and then stops asking until it hears the device again.

How long that takes is in the options of ZHA: *Consider mains-powered devices unavailable after (seconds)*, 2 hours by default, and the same for battery-powered devices, 6 hours by default. Each is for all devices of its kind and not for one. A shorter time lets Off Duty see sooner that a device that must stay on is gone. It makes no difference to a rule that looks at a plug or at the time.

## ESPHome devices that sleep { #esphome-deep-sleep }

*Checked with ESPHome 2026.12.3 and Home Assistant 2026.12.4.*

A device with [`deep_sleep`](https://esphome.io/components/deep_sleep/) needs **no rule** for its sleep. It says goodbye before it goes to sleep, and Home Assistant then keeps its entities available, with their last values.

- **Do not give it a rule for the hours it sleeps, or the rule [*It does not answer on the network*](rules.md#it-does-not-answer-on-the-network).** Off Duty would unload its integration. The device is often awake for some seconds only, and what it sends then would be lost.
- **A rule for a longer time is fine**, such as [dates](rules.md#between-two-dates-every-year) for a garden sensor that you take inside for the winter.

### When its battery is empty

If the battery runs out while the device sleeps, nothing says so: the device said goodbye as always, and its entities stay available. So [*Must stay on*](must-stay-on.md) alone does not notice it.

Give the device the rule *Must stay on* and turn on [gone quiet](must-stay-on.md#gone-quiet) as well. Choose more than twice the time it sleeps: 13 hours for a device that wakes every 6 hours. One missed wake then does not warn you.

## Frigate

*For Frigate 0.16 or newer. Checked with Frigate 0.18.4 and version 5.16.0 of its integration.*

Frigate starts its video process for a camera without power again and again, and writes an error each time. Turning off *Detect* or *Recordings* does not end that. Turning off the **camera** in Frigate does: the video process stops, and with it detection and recording.

This automation does that while the camera is off duty, and turns the camera on again afterwards:

```yaml
alias: Frigate leaves the shed camera alone while it is off duty
triggers:
  - trigger: state
    entity_id: binary_sensor.off_duty_shed_camera
    to: ["on", "off"]
  - trigger: mqtt
    topic: frigate/available
    payload: online
  - trigger: homeassistant
    event: start
conditions:
  - condition: state
    entity_id: binary_sensor.off_duty_shed_camera
    state: ["on", "off"]
actions:
  - action: mqtt.publish
    data:
      topic: frigate/shed/enabled/set
      payload: "{{ 'OFF' if is_state('binary_sensor.off_duty_shed_camera', 'on') else 'ON' }}"
mode: queued
```

Change three things: the sensor of your camera (in three places), `shed` in the topic to the name of the camera in Frigate, and `frigate` in both topics if you chose another `topic_prefix`. Frigate and Home Assistant have to use the same MQTT broker.

Why it is made like this:

- **It sends an MQTT message and does not use `camera.turn_off`.** A camera without power is unavailable in Home Assistant, and Home Assistant skips an action for an unavailable entity without an error.
- **It also runs when Frigate or Home Assistant starts.** Frigate 0.16 and 0.17 forget at a restart that a camera was turned off.
- **It is an automation, not the [scripts before and after](rules.md#scripts-before-and-after).** Each of those runs once. If the one that turns the camera on again were missed, the camera would stay off, and nothing would record. The automation sets it right at the next start.

Good to know:

- Use a rule that looks at something else than Frigate, such as the [plug of the camera](rules.md#its-plug-is-off) or the time. A camera that is turned off in Frigate shows as *available* in Home Assistant, so its Frigate entities do not say whether it has power.
- A camera that you turned off in Frigate by hand is turned on again by this automation the next time Frigate or Home Assistant starts, if it is not off duty then.
- **Before you delete the rule or remove Off Duty, wake the camera.** Without the sensor, the automation does nothing, and the camera stays off in Frigate until you turn it on there.
- A camera that is disabled in the configuration file of Frigate cannot be turned on this way.
- Somebody who watches the camera through go2rtc still makes go2rtc connect to it.
