# Contributing

Thanks for looking. This page is the short version of what makes a change easy to accept.

## How the repository is laid out

Everything is in `custom_components/off_duty/`:

- `rules.py`: pure functions that decide whether one device is off duty. No Home Assistant
  objects, so they are easy to test.
- `manager.py`: watches the rule entities, keeps each device's state, and unloads or sets up
  config entries. It also keeps the log and the must-stay-on Repairs issues.
- `alerts.py`: the Repairs issues and the notifications.
- `suggestions.py`: finds devices that seem to need a rule. Plain functions, plus the recorder
  queries. `scanner.py` runs it once a day.
- `__init__.py`: setup, unload and the actions.
- `binary_sensor.py`, `sensor.py`, `switch.py`, `entity.py`: the entities.
- `config_flow.py`: the setup and options flows.
- `websocket.py`: the panel's commands. `panel.py` adds the sidebar entry.
- `www/off-duty-panel.js`: the panel, one web component in plain JavaScript with no build step.
  Escape everything that goes into the page with `esc()`, and use Home Assistant's theme variables
  for colours.
- `strings.json` and `translations/en.json`: keep them the same. The other files in `translations/`
  hold the same keys in other languages. Notifications use the texts under `common`.
- `www/i18n/<language>.json`: the panel's texts in other languages.

## Checks

```bash
pip install ruff
ruff check custom_components tests
ruff format --check custom_components tests
```

The settings are in `pyproject.toml`. CI also runs hassfest and HACS validation.

## Tests

The tests use `pytest-homeassistant-custom-component` and a fake integration with one device per
config entry, so they unload and set up real config entries. They need Python 3.14:

```bash
pip install -r requirements_test.txt
python -m pytest
```

A change to a rule, or to when Off Duty unloads or sets something up, should come with a test.
Anything that can be a pure function should go in `rules.py`.

## Documentation

The [documentation](https://tempus2016.github.io/off-duty/) is the Markdown in `docs/`. When a change
makes a page out of date, update the page in the same pull request. The site is published with the
next release, so it always describes the released version. To see it while you write:

```bash
pip install -r requirements_docs.txt
zensical serve
```

The page [Try it](docs/try-it.md) shows the real panel with an invented house. The panel and its texts in
`docs/assets/try-it/` are links to `custom_components/off_duty/www/`, so they are never a copy. `house.js` answers the
panel there. `tests/test_try_it.py` fails when the panel asks something the house does not know, or when an
answer of the house does not look like the real one:

- A new command needs an answer in `house.js`, or a line in `CANNOT` that says why a demo cannot do it.
- A new key in what the panel gets needs the same key there.
- A new icon goes in `icons.js`, and a new language needs a link in `docs/assets/try-it/i18n/` and its code in
  `panel.js`.

On Windows, Git makes links only with `core.symlinks` on. Without them the demo does not load in your preview.

CI builds it with `zensical build --strict`, which fails on a broken link.

## Rule gallery

[The gallery](docs/rule-gallery.md) has ready rules by kind of device. A new one is one file in `docs/gallery/` and one
short part on that page. Start from this template, which is `docs/gallery/christmas-lights.json`:

```json
{
  "format": "off_duty_rules",
  "format_version": 1,
  "options_version": [1, 1],
  "groups": [
    {
      "label": { "name": "Christmas lights" },
      "rule": { "rule": "dates", "start": "01-07", "end": "11-30" }
    }
  ]
}
```

1. Save it under a name for the kind of device, with small letters and dashes: `dehumidifier.json`.
2. Choose a label no other file has, and write the rule. To see how Off Duty writes one, make it in the panel for a label,
   press *Export*, and copy only the part `rule` of that label out of the file.
3. Add a part to `docs/rule-gallery.md`: when it fits, what the rule does, what to change, the name of the label in bold,
   and the link to the file. When the rule could do harm to some device, say for which one it is not.
4. Run `python -m pytest tests/test_gallery.py`. It imports the file in a real Home Assistant, and compares the page with
   the words the panel has for the rule. When those differ, it shows them: copy them. It needs Node.js for that.

A file must work in every house, so it is a rule for a label, and it can only have times, dates, the sun and *nobody is
home*. The test refuses the rest:

- **Nothing of your own house:** no names of people, addresses, notes, places, entity IDs, calendars, templates, settings
  or modes, and no ID of a label.
- **Nothing that acts on other things:** no scripts, apps, automations, switches or signals over the network.

A rule that needs a plug or a sensor goes on the page without a file, as steps for the editor. When such a rule acts on
something else, the page says so in bold.

Say in the pull request that you use the rule, and with which device. The page has no counts, votes or reviews, so please
do not add any.

## Texts and translations

The panel's texts are written in English in `off-duty-panel.js`, and the English text is the key in
`www/i18n/<language>.json`. There is no English file.

- `t("Text with a {name}", { name })` for a text. Escape the values, not the text.
- `tn(n, "{n} device", "{n} devices")` for a text with a number. Its key is the second one, and its
  translation has the plural forms of the language (`one`, `few`, `many`, `other`; `other` always).
- `N("Text")` marks a text that `t()` gets later through a variable.
- Always pass a plain `"..."` string, on one line, so the tests can find it.
- Write whole sentences. Do not glue pieces together: the word order differs between languages.
- No `"`, `<`, `>` or `&` in a translation: they go into the page as they are.
- Reasons and notes in the log stay English in Python. Each one needs its pattern in `REASONS`.

When you add, change or remove a text, do the same in every language. `tests/test_translations.py`
fails when a language misses a text or has one too many, or when placeholders differ. A new language
needs a file in both folders, named after its code in Home Assistant, and that code in `LANGUAGES`
in the panel and in the dashboard card.

Off Duty has 20 languages besides English. Native speakers have not checked them, so a correction
is as welcome as a new language. *Correct a text* in the panel's settings
opens an issue with one filled in. For either one:

- Use the words Home Assistant itself has in that language for integration, device, entity,
  automation, label, area and Repairs. Its own translations show them.
- Choose one phrase for *off duty*, *on duty*, *must stay on*, *wake*, *boot delay* and *holiday
  mode* and use it in every text. A short word list, written before the first text, keeps a
  language the same from the panel to the notifications.
- Never translate the name Off Duty, and keep every `{placeholder}`.
- Keep texts short: a button has to fit a phone that is 320 pixels wide.

## Known devices

`custom_components/off_duty/known_devices.json` has what is known about some kinds of devices. The editor shows it as
a hint. To add one, add an entry:

```json
{
  "integration": "fritz",
  "manufacturer": "FRITZ!",
  "model": "^FRITZ!Repeater 3000$",
  "boot_delay": 120,
  "source": "https://example.com/manual.pdf",
  "where": "Page 27: The FRITZ!Repeater starts and reconnects to the FRITZ!Box via Wi-Fi. Wait 1-2 minutes."
}
```

- `integration` is its domain. `manufacturer` and `model` are as Home Assistant shows them on the page of the device.
  `model` is a regular expression for the whole name, from `^` to `$`. Leave the two out when the source says it of
  every device of the integration.
- One fact in each entry: `boot_delay` (seconds, and always with a manufacturer and a model), `"one_thing": true` (the
  devices of one entry of the integration are parts of one thing and go off together) or `"leaves_network": true` (it
  can leave the network when it is switched off).
- `source` is the page where it is written, and `where` is the sentence or the place in it.

**What counts as a source:** documentation of the maker, and the documentation or the code of the integration. Link to
code at a release or a commit, with the lines, because a branch changes. When the source gives a range, use its longest
time. **What does not count:** a forum, a review, a video, an AI, or what you measured at home. That a source only says
it takes "a moment" is no reason to pick a number. Off Duty times the starts in each house by itself, so an entry that
is missing does less harm than one that is wrong.

`tests/test_known_devices.py` checks every entry. A reviewer opens every link.

## Trying it in Home Assistant

Copy `custom_components/off_duty` into your Home Assistant's `custom_components` folder and
restart. A device whose integration fails to set up while it is off (a TV, a printer, an
ESPHome node on a plug) is the best test. Check the log for errors and deprecation warnings.

## Pull requests

- One change per pull request.
- Say what you checked, not only that the checks pass.
- Reference an issue with `Refs #123`. Issues close when a release ships the change, not when
  it merges.
