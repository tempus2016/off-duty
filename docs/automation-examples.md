# Automation examples

Change the entity ids to your own.

## Hide a tile while the device is off

Add a visibility condition to the card:

```yaml
type: tile
entity: media_player.living_room_tv
visibility:
  - condition: state
    entity: binary_sensor.off_duty_living_room_tv
    state: "off"
```

## List what is off duty

A Markdown card:

```yaml
type: markdown
content: >
  {{ state_attr('sensor.off_duty_devices_off_duty', 'devices') | join(', ')
     or 'Nothing is off duty' }}
```

## Guest room devices follow the guest

You may not need an automation: the rule [*When another entity is in a certain state*](rules.md#when-another-entity-is-in-a-certain-state) does this for each device. With an Off Duty switch instead:

```yaml
alias: Guest room off duty without a guest
triggers:
  - trigger: state
    entity_id: input_boolean.guest_mode
    to: ["on", "off"]
actions:
  - action: "switch.turn_{{ 'off' if trigger.to_state.state == 'on' else 'on' }}"
    target:
      entity_id: switch.off_duty_guest_room_tv
```

## Holiday mode from a helper

Uses the devices you chose last time in the panel.

```yaml
alias: Holiday mode follows the helper
triggers:
  - trigger: state
    entity_id: input_boolean.away
    to: ["on", "off"]
actions:
  - if:
      - condition: state
        entity_id: input_boolean.away
        state: "on"
    then:
      - action: off_duty.start_holiday
    else:
      - action: off_duty.end_holiday
```

## Flash a light when the freezer drops out

The binary sensor covers both a missing device and one that is switched off:

```yaml
alias: Freezer alarm
triggers:
  - trigger: state
    entity_id: binary_sensor.off_duty_freezer_missing
    to: "on"
actions:
  - action: light.turn_on
    target:
      entity_id: light.kitchen
    data:
      flash: long
```

## Wake the TV before a film

```yaml
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.tv_plug
  - delay: "00:00:30"
  - action: off_duty.wake
    data:
      device_id: "{{ device_id('media_player.living_room_tv') }}"
```

The wait gives the TV time to start, because *Wake* skips the boot delay.
