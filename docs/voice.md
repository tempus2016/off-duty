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

The [by-hand switch](entities.md#wake-button-and-switch), the [holiday switch](entities.md#the-holiday-switch) and the switches of your [modes](modes.md) are not exposed by themselves either. Expose one if you want to turn it on and off by voice.

A device that is not exposed is like one that does not exist: Off Duty does not hear a question about it, so Assist says in its own words that it does not know it, and *What is off duty?* leaves it out. A sentence of your own or an assistant with a language model gets *Off Duty watches no device called dishwasher that I may use.*

## Languages { #sentences }

There is no file to copy: expose the sensor of a device, and Assist knows the sentences a second later. They are there in the language of Home Assistant and in those of your assistants (*Settings → Voice assistants*). A language you add there is picked up within five minutes. Words such as *please*, *bitte* or *s'il vous plaît* are understood too.

| Language | Is it off duty? | Wake it | What is off duty? |
| --- | --- | --- | --- |
| [English](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/en/off_duty.yaml) | *Is the printer off duty?* | *Wake the printer* | *What is off duty?* |
| [Chinese (simplified)](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/zh-CN/off_duty.yaml) | *打印机在休息吗？* | *唤醒打印机* | *哪些设备在休息？* |
| [Czech](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/cs/off_duty.yaml) | *Je tiskárna v klidu?* | *Probuď tiskárnu* | *Co je v klidu?* |
| [Danish](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/da/off_duty.yaml) | *Er printeren i hvile?* | *Væk printeren* | *Hvad er i hvile?* |
| [Dutch](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/nl/off_duty.yaml) | *Is de printer in rust?* | *Wek de printer* | *Wat is er in rust?* |
| [Finnish](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/fi/off_duty.yaml) | *Onko tulostin levossa?* | *Herätä tulostin* | *Mikä on levossa?* |
| [French](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/fr/off_duty.yaml) | *L’imprimante est au repos ?* | *Réveille l'imprimante* | *Qu'est-ce qui est au repos ?* |
| [German](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/de/off_duty.yaml) | *Ist der Drucker außer Dienst?* | *Wecke den Drucker* | *Was ist außer Dienst?* |
| [Hungarian](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/hu/off_duty.yaml) | *Pihenőben van a nyomtató?* | *Ébreszd fel a nyomtatót* | *Mi van pihenőben?* |
| [Italian](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/it/off_duty.yaml) | *La stampante è a riposo?* | *Sveglia la stampante* | *Cosa è a riposo?* |
| [Norwegian](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/nb/off_duty.yaml) | *Er skriveren i hvile?* | *Vekk skriveren* | *Hva er i hvile?* |
| [Polish](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/pl/off_duty.yaml) | *Czy drukarka jest w spoczynku?* | *Obudź drukarkę* | *Co jest w spoczynku?* |
| [Portuguese](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/pt/off_duty.yaml) | *A impressora está em repouso?* | *Acorda a impressora* | *O que está em repouso?* |
| [Portuguese (Brazil)](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/pt-BR/off_duty.yaml) | *A impressora está em repouso?* | *Acorde a impressora* | *O que está em repouso?* |
| [Russian](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/ru/off_duty.yaml) | *Лампа в покое?* | *Разбуди лампу* | *Что в покое?* |
| [Spanish](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/es/off_duty.yaml) | *¿Está la impresora en descanso?* | *Despierta la impresora* | *¿Qué está en descanso?* |
| [Swedish](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/sv/off_duty.yaml) | *Är skrivaren i vila?* | *Väck skrivaren* | *Vad är i vila?* |
| [Ukrainian](https://github.com/tempus2016/off-duty/blob/main/custom_components/off_duty/custom_sentences/uk/off_duty.yaml) | *Чи лампа у спокої?* | *Розбуди лампу* | *Що у спокої?* |

Behind the name of each language is the file with all its sentences. They were written with care and tried against Home Assistant's own assistant, but not by native speakers. **A correction is very welcome**, as an issue or a pull request: how you would say it is all we need.

- Where a name changes in a sentence, the usual endings are known: *Obudź drukarkę* for the device *Drukarka*, *Væk printeren* for *Printer*. For a word that changes in another way, say *device* before the name (*Obudź urządzenie …*, *Probuď zařízení …*, *Разбуди устройство …*), or give the sensor an [alias](#which-device-you-mean).
- In Chinese a part of a name is only known when there is a space before it: *打印机* for *车间 打印机*.
- **Japanese, Korean and Turkish** are not there yet. Home Assistant itself knows few sentences in them, and we were not sure enough of ours. The answers are in [all languages of Off Duty](the-panel.md#languages), and an assistant with a language model understands any language.

These sentences go before those of Home Assistant and before an assistant with a language model. They only hold the names of the devices you exposed, so *Wake me at seven* or *Wake the children* goes where it always went. To take voice away again, stop exposing the sensors.

If you copied `off_duty.yaml` to your `custom_sentences` folder for an earlier version, you can delete it. It does no harm.

### Sentences of your own

Write them in `custom_sentences/<language>/<any name>.yaml` in your configuration folder, for one of [the intents](#the-intents), and run the action `conversation.reload`. `{off_duty_name:name}` stands for the name of the device:

```yaml
language: "en"
intents:
  OffDutyWake:
    data:
      - sentences:
          - "rise and shine {off_duty_name:name}"
lists:
  off_duty_name:
    wildcard: true
```

## An assistant with a language model { #language-model }

A conversation agent with a language model (OpenAI, Google, Anthropic, Ollama and others) needs no sentences: it words them itself. When the agent may control Home Assistant (*Assist* under *Control Home Assistant* in its settings), Off Duty gives it three tools: *Is a device off duty*, *What is off duty* and *Wake a device*. That works in any language.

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
