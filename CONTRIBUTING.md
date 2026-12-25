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

CI builds it with `zensical build --strict`, which fails on a broken link.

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
is as welcome as a new language. For either one:

- Use the words Home Assistant itself has in that language for integration, device, entity,
  automation, label, area and Repairs. Its own translations show them.
- Choose one phrase for *off duty*, *on duty*, *must stay on*, *wake*, *boot delay* and *holiday
  mode* and use it in every text. A short word list, written before the first text, keeps a
  language the same from the panel to the notifications.
- Never translate the name Off Duty, and keep every `{placeholder}`.
- Keep texts short: a button has to fit a phone that is 320 pixels wide.

## Trying it in Home Assistant

Copy `custom_components/off_duty` into your Home Assistant's `custom_components` folder and
restart. A device whose integration fails to set up while it is off (a TV, a printer, an
ESPHome node on a plug) is the best test. Check the log for errors and deprecation warnings.

## Pull requests

- One change per pull request.
- Say what you checked, not only that the checks pass.
- Reference an issue with `Refs #123`. Issues close when a release ships the change, not when
  it merges.
