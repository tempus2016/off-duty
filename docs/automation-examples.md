# Automation examples

Change the entity ids to your own. For three of the most asked ones there is a [blueprint](blueprints.md): a form to fill in, with no YAML.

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

## Leave out what is off on purpose { #silence-other-alerts }

Many people have an automation or a template that reports entities that are unavailable. It also reports the TV you switched off. [`sensor.off_duty_devices_off_duty`](entities.md#off-on-purpose) lists every entity and every device that is off on purpose, so those can be left out.

If your Home Assistant is not in English, this sensor may have another entity id. Look it up under *Settings → Devices & services → Off Duty*.

### A list of what is unavailable

A template sensor for `configuration.yaml` that counts the entities that are unavailable and *not* off on purpose, and names them:

```yaml
template:
  - sensor:
      - name: Unavailable by surprise
        unique_id: unavailable_by_surprise
        icon: mdi:alert-circle-outline
        state: >
          {% set skip = state_attr('sensor.off_duty_devices_off_duty', 'entities') or [] %}
          {{ states | selectattr('state', 'eq', 'unavailable')
             | rejectattr('entity_id', 'in', skip) | list | count }}
        attributes:
          entities: >
            {% set skip = state_attr('sensor.off_duty_devices_off_duty', 'entities') or [] %}
            {{ states | selectattr('state', 'eq', 'unavailable')
               | rejectattr('entity_id', 'in', skip) | map(attribute='entity_id') | list }}
```

To be told, let an automation look at that sensor. The five minutes matter: an entity is also unavailable for a moment when its integration starts, or when Off Duty does.

```yaml
alias: Tell me what is unavailable by surprise
triggers:
  - trigger: numeric_state
    entity_id: sensor.unavailable_by_surprise
    above: 0
    for: "00:05:00"
actions:
  - action: persistent_notification.create
    data:
      title: Unavailable
      message: "{{ state_attr('sensor.unavailable_by_surprise', 'entities') | join(', ') }}"
```

It tells you when the count goes from 0 to more, and not again before it was 0. If some entities are always unavailable in your house, remove them, or set `above` to how many there are.

### A condition in an automation you have

For an automation that is started by an entity that becomes unavailable:

```yaml
alias: Tell me when a sensor is lost
triggers:
  - trigger: state
    entity_id:
      - sensor.workshop_printer_nozzle
      - sensor.garage_door_battery
    to: unavailable
    for: "00:05:00"
conditions:
  - condition: template
    value_template: >
      {{ trigger.entity_id not in
         (state_attr('sensor.off_duty_devices_off_duty', 'entities') or []) }}
actions:
  - action: persistent_notification.create
    data:
      message: "{{ trigger.entity_id }} is unavailable"
```

This looks once, five minutes after the entity became unavailable. If the device was off duty then and does not come back later, this automation does not start again. Off Duty's own *did not come back* alert tells you about that, and so does the list above.

To ask about a device instead of an entity:

```yaml
{{ device_id('sensor.workshop_printer_nozzle') in
   (state_attr('sensor.off_duty_devices_off_duty', 'device_ids') or []) }}
```

### When Off Duty is not running

Then there is no list. Keep the `or []` in the templates: without it they end in an error, and you hear nothing at all. With it nothing is left out, so you get an alert too many instead of one too few. While Off Duty is turned off this is right as well, because it has started all integrations again and nothing is off on purpose any more.

When you change a rule, Off Duty starts again and the list is gone for a second or so. A template that looks at all entities is worked out at most once a minute, so its count can be too high for that long. The five minutes above cover that.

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

With the [trigger](actions-and-events.md#triggers-and-conditions) *Went missing (must stay on)*. In the editor: *Add trigger*, search for *duty*, and choose the freezer's sensor as the target.

```yaml
alias: Freezer alarm
triggers:
  - trigger: off_duty.went_missing
    target:
      entity_id: binary_sensor.off_duty_freezer_missing
  - trigger: off_duty.was_switched_off
    target:
      entity_id: binary_sensor.off_duty_freezer_missing
actions:
  - action: light.turn_on
    target:
      entity_id: light.kitchen
    data:
      flash: long
```

The same with a state trigger. The binary sensor covers both a missing device and one that is switched off:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.off_duty_freezer_missing
    to: "on"
```

Or with the events, which is how it was done before the triggers:

```yaml
triggers:
  - trigger: event
    event_type: off_duty_missing
    event_data:
      missing: true
  - trigger: event
    event_type: off_duty_switched_off
    event_data:
      switched_off: true
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.name == 'Freezer' }}"
```

## Tell me when the printer did not come back

The plug is on again, but the printer's integration does not start. The trigger has the name of the device and its rule:

```yaml
alias: Printer did not come back
triggers:
  - trigger: off_duty.did_not_come_back
    target:
      entity_id: binary_sensor.off_duty_workshop_3d_printer
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "{{ trigger.name }} did not come back"
      message: "It is on duty since {{ as_timestamp(trigger.since) | timestamp_custom('%H:%M') }}, but still unavailable."
```

For every watched device at once, choose the device **Off Duty** as the target in the editor.

With the event instead:

```yaml
triggers:
  - trigger: event
    event_type: off_duty_not_back
    event_data:
      not_back: true
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "{{ trigger.event.data.name }} did not come back"
      message: Still unavailable.
```

## Turn the amplifier off when the TV goes off duty

A trigger and a condition: only when the games console is off duty too.

```yaml
alias: Amplifier follows the TV
triggers:
  - trigger: off_duty.went_off_duty
    target:
      entity_id: binary_sensor.off_duty_living_room_tv
conditions:
  - condition: off_duty.is_off_duty
    target:
      entity_id: binary_sensor.off_duty_games_console
actions:
  - action: switch.turn_off
    target:
      entity_id: switch.amplifier_plug
```

With the event instead, the trigger is:

```yaml
triggers:
  - trigger: event
    event_type: off_duty_changed
    event_data:
      name: Living Room TV
      off_duty: true
```

## Put batteries on the shopping list

A must-stay-on device with [Alert when its battery is low](must-stay-on.md#low-battery-and-gone-quiet) fires an event when the warning starts. There is no trigger in the list for the two warnings, so this one uses the event. It has the name of the device:

```yaml
alias: Batteries on the shopping list
triggers:
  - trigger: event
    event_type: off_duty_battery_low
    event_data:
      battery_low: true
actions:
  - action: todo.add_item
    target:
      entity_id: todo.shopping_list
    data:
      item: "Battery for {{ trigger.event.data.name }}"
```

## Tell me on Sunday which devices were below 99%

Each must-stay-on device has an [uptime sensor](must-stay-on.md#uptime). Its `days_7` attribute is the percentage over the last 7 days:

```yaml
alias: Weekly uptime report
triggers:
  - trigger: time
    at: "18:00:00"
conditions:
  - condition: time
    weekday:
      - sun
actions:
  - variables:
      low: >-
        {% set found = namespace(lines=[]) %}
        {% for sensor in states.sensor
           if sensor.entity_id.startswith('sensor.off_duty_')
           and sensor.attributes.days_7 is number
           and sensor.attributes.days_7 < 99 %}
          {% set found.lines = found.lines + [sensor.name ~ ': ' ~ sensor.attributes.days_7 ~ '%, '
             ~ sensor.attributes.outages_7 ~ ' outages'] %}
        {% endfor %}
        {{ found.lines | join('\n') }}
  - if:
      - condition: template
        value_template: "{{ low | trim != '' }}"
    then:
      - action: notify.mobile_app_your_phone
        data:
          title: Below 99% this week
          message: "{{ low }}"
```

Only the uptime sensors have `days_7`, so the two counts are left out by themselves. A sensor that has less than an hour of numbers has no figure yet and is left out too.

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

The wait gives the TV time to start, because *Wake* skips the boot delay. With the plug chosen under [Waking turns this on first](rules.md#wake-turns-a-plug-on) in the TV's rule, the last action alone is enough: it turns the plug on and waits by itself.

## Wake the printer before a print

`button.off_duty_<device>_wake` does the same as the action, without a device id. Pressing it while the printer is on duty does nothing, so there is no need to check first:

```yaml
triggers:
  - trigger: state
    entity_id: input_button.start_print
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.printer_plug
  - delay: "00:01:00"
  - action: button.press
    target:
      entity_id: button.off_duty_workshop_3d_printer_wake
```

With the rule *Its plug is off* the printer comes back by itself once the plug is on, after its boot delay. The button is for when you do not want to wait for that, or when the rule is another one, such as hours of the day.

## Guest room off duty with one switch

`switch.off_duty_<device>_manual` sets a device off duty by hand, on top of its rule. Follow a helper with it:

```yaml
triggers:
  - trigger: state
    entity_id: input_boolean.guests_staying
actions:
  - action: "switch.turn_{{ 'off' if trigger.to_state.state == 'on' else 'on' }}"
    target:
      entity_id:
        - switch.off_duty_guest_room_tv_manual
        - switch.off_duty_guest_room_speaker_manual
```

## Tell me before the printer goes off duty

[`calendar.off_duty`](entities.md#the-calendar) has the off duty hours that are planned, so Home Assistant's calendar trigger can run something before they start. This sends a message 10 minutes before the printer's hours begin:

```yaml
triggers:
  - trigger: calendar
    entity_id: calendar.off_duty
    event: start
    offset: "-00:10:00"
conditions:
  - condition: template
    value_template: "{{ trigger.calendar_event.summary == 'Workshop 3D printer' }}"
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: Printer goes off duty in 10 minutes
      message: "{{ trigger.calendar_event.description }}"
```

The calendar has the events of every device, so the condition picks one by its name. Leave the condition out to hear about all of them. Use `event: end` to run something when the hours are over.

This only works for rules whose hours are known ahead: hours of the day, dates, the sun, and events of a calendar. For a plug there is nothing to announce. Home Assistant's calendar trigger looks for new events every 15 minutes, so a rule you change takes that long to reach the automation.
