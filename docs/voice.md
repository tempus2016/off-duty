# Voice

Ask Home Assistant's voice assistant, Assist, about your devices, or tell it to wake one.

> **Is the printer off duty?**
> Yes. Workshop 3D printer is off duty since 00:02, because its plug is off.
>
> **Wake the printer**
> Its plug is still off, so it cannot start. Turn the plug on first.

Voice can ask and wake, nothing else. (A wake can [turn a plug on](rules.md#wake-turns-a-plug-on), if an administrator chose one for the device, and it starts [the script for when the device is back](rules.md#scripts-before-and-after), if there is one.) It cannot change or delete a rule, set a device off duty, or start holiday mode.

## What you can say

| Say | Answer |
| --- | --- |
| *Is the printer off duty?* · *Is the printer on duty?* · *Why is the printer off duty?* | *Yes*, since when and why, or *No. Workshop 3D printer is on duty.* |
| *What is off duty?* · *Which devices are off duty?* · *Is anything off duty?* | The names of the devices that are off duty |
| *Wake the printer* · *Wake up the printer* · *Put the printer back on duty* | *Waking Workshop 3D printer.* The same as [Wake](the-panel.md) in the panel: back on duty now, until its rule next changes |

Where others [have to ask for a wake](the-panel.md#ask-for-a-wake), Assist does not wake a device for a user who is no administrator, and says to ask in Off Duty. A voice satellite has no user, so it goes on waking the devices you exposed: expose them only where that is fine.

For a device that [must stay on](must-stay-on.md) the answer is *Freezer must stay on, and it is there*, or that it is missing and since when, that one of its values is [wrong](must-stay-on.md#a-value-that-is-wrong) or [stuck](must-stay-on.md#a-value-that-is-stuck), or that somebody is working on it. It cannot be woken: there is nothing to wake.

A wake is refused while the plug in the device's rule is still off: setting the device up would only fail. Turn the plug on first, by voice if the plug is exposed to Assist (*Turn on the workshop plug*). When an administrator chose that plug under [Waking turns this on first](rules.md#wake-turns-a-plug-on), the wake turns it on instead, whether the plug is exposed or not.

## Which device you mean

Say the name of the device as Off Duty lists it, or:

- **a part of the name**, when only one device has it: *the printer* for *Workshop 3D printer*,
- **the room and the name**: *the office printer* for the device *Printer* in the room *Office*,
- **an alias**: one you gave to an entity of the device, or to an entity Off Duty made for it such as `binary_sensor.off_duty_<device>`, under *Settings → Voice assistants → Expose* or in the entity's own settings.

When a name fits more than one device, Assist names them and does nothing: *That can be more than one device: Office printer, Workshop 3D printer. Say the whole name.* It never guesses.

## Expose the device { #expose }

Voice is off for every device until you turn it on. Go to *Settings → Voice assistants → Expose* and expose the Off Duty sensor of each device you want to ask about or wake:

- `binary_sensor.off_duty_<device>`, or
- `binary_sensor.off_duty_<device>_missing` for a device that must stay on.

Only that sensor counts. Home Assistant exposes many new lights, switches and media players by itself, so an exposed entity of the device itself does not give voice to Off Duty.

The [by-hand switch](entities.md#wake-button-and-switch) and the [holiday switch](entities.md#the-holiday-switch) are not exposed by themselves either. Expose one if you want to turn it on and off by voice.

A device that is not exposed is answered like one that does not exist: *Off Duty watches no device called dishwasher that I may use.* *What is off duty?* leaves it out.

## Install the sentences { #sentences }

An integration can teach Assist what a question *means*, and Off Duty does. It cannot add the *sentences*: Home Assistant only reads those from the folder `custom_sentences` in your own configuration. So this is one file to copy, once:

1. Open your configuration folder (where `configuration.yaml` is), with the File editor or Studio Code Server add-on, or over Samba.
2. Copy `custom_components/off_duty/custom_sentences/en/off_duty.yaml` to `custom_sentences/en/off_duty.yaml`. Make the folders `custom_sentences` and `en` if they are not there.
3. Restart Home Assistant, or run the action `conversation.reload` under *Developer tools → Actions*.

From a terminal that is:

```bash
mkdir -p /config/custom_sentences/en
cp /config/custom_components/off_duty/custom_sentences/en/off_duty.yaml /config/custom_sentences/en/
```

The file is [here on GitHub](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/en/off_duty.yaml) too. It is yours once copied: an update of Off Duty does not change your copy, so copy it again when the release notes say the sentences changed. You may add sentences of your own to it.

To take voice away again, delete your copy and reload.

### Other languages

The sentences are in **English** only. The answers are in all the [languages Off Duty has](the-panel.md#languages). To ask in your own language, copy the file to `custom_sentences/<language>/off_duty.yaml`, change `language:` and write the sentences as you would say them. Keep the names of the intents and `{off_duty_name:name}`, which stands for the name of the device:

```yaml
language: "de"
intents:
  OffDutyStatus:
    data:
      - sentences:
          - "ist [der|die|das] {off_duty_name:name} außer dienst"
  OffDutyWake:
    data:
      - sentences:
          - "wecke [den|die|das] {off_duty_name:name} [auf]"
  OffDutyList:
    data:
      - sentences:
          - "was ist außer dienst"
lists:
  off_duty_name:
    wildcard: true
```

Sentences that work well in your language are welcome as a pull request.

## An assistant with a language model { #language-model }

A conversation agent with a language model (OpenAI, Google, Anthropic, Ollama and others) needs no sentences file. When the agent may control Home Assistant (*Assist* under *Control Home Assistant* in its settings), Off Duty gives it three tools: *Is a device off duty*, *What is off duty* and *Wake a device*. The model words the questions and the answers itself, in any language.

The same rule holds for what is exposed: the tools only reach the devices from [Expose the device](#expose), and they are not offered at all when no Off Duty sensor is exposed. When a wake is refused because a plug is off, the model is told which plug, so it can offer to turn it on: it can only do that when the plug is exposed too.

## The intents

For your own sentences, an [intent script](https://www.home-assistant.io/integrations/intent_script/) or the intent API:

| Intent | Slots | What it does |
| --- | --- | --- |
| `OffDutyStatus` | `name`, and `area` if you like | Says whether the device is off duty, since when and why |
| `OffDutyList` | | Says which devices are off duty |
| `OffDutyWake` | `name`, and `area` if you like | Wakes the device |

## Good to know

- A device on [trial](rules.md), and one that is on duty only because Off Duty is [paused](pause.md), is on duty: that is what the answer says.
- A wake by voice ends what was set by hand for that device, a [planned time](rules.md#off-duty-once) that is going on, and its part in a holiday, as the Wake button does.
- *Since* is a time for today (*since 00:02*), *since yesterday 23:10*, or a number of days.
- At most 5 names are read out; after that the answer says how many more there are.
