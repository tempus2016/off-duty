## What this changes

<!-- One or two sentences. What behaviour is different afterwards? -->

## Why

<!-- The problem being solved. Link the issue if there is one: Refs #123 -->

## How it was verified

<!--
Delete what does not apply. "Lint passes" is not verification on its own. Off Duty unloads and
sets up other integrations, so say what you actually looked at.
-->

- [ ] `ruff check` and `ruff format --check` pass
- [ ] `python -m pytest` passes, with a test for the change
- [ ] Tried in a real Home Assistant: the device's integration unloads and sets up again as expected
- [ ] Checked the Home Assistant log for errors and deprecation warnings
- [ ] New option or action added to `strings.json`, `translations/en.json` and the README

## Anything to watch

<!-- New minimum HA version, changes to stored data, docs that need updating. -->
