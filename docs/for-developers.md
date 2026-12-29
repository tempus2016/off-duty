# For developers

You write a custom integration that watches devices, and it should leave a device alone that is off on purpose. Off Duty has a small Python interface for that.

```python
from custom_components.off_duty import api

api.is_off_duty(hass, device_id)            # True or False
api.why(hass, device_id)                    # "plug_off", "holiday", ... or None
api.async_listen(hass, device_id, changed)  # calls changed(True) or changed(False)
```

`device_id` is the id of the device in Home Assistant's device registry. Call all three from the event loop, not from another thread.

## What to use { #which-one }

| You have | Use |
| --- | --- |
| An automation, a template or a dashboard | [`binary_sensor.off_duty_<device>`](entities.md), or the [triggers and conditions](actions-and-events.md#triggers-and-conditions) |
| An alert about everything that is unavailable | The [lists of what is off on purpose](entities.md#off-on-purpose) |
| Your own custom integration in Python | This page |
| A program outside Home Assistant | The binary sensor, over Home Assistant's own API |

## An example

An integration that watches one device. Off Duty may be there or not: it is asked for in `manifest.json` with `after_dependencies`. Then Home Assistant starts Off Duty first and installs what it needs, and goes on without it when it is not there. Do not use `dependencies`, or your integration does not start without Off Duty.

```json
{
  "domain": "my_watcher",
  "name": "My watcher",
  "version": "1.0.0",
  "config_flow": true,
  "after_dependencies": ["off_duty"]
}
```

`__init__.py`:

```python
"""Watches a device, and leaves it alone while it is off on purpose."""

import logging

from homeassistant.core import callback

try:
    from custom_components.off_duty import api as off_duty
except ImportError:
    # Off Duty is not installed, or is older than this interface.
    off_duty = None

_LOGGER = logging.getLogger(__name__)


def may_alert(hass, device_id):
    """Whether it is a problem when this device does not answer."""
    return off_duty is None or not off_duty.is_off_duty(hass, device_id)


async def async_setup_entry(hass, entry):
    device_id = entry.data["device_id"]

    @callback
    def changed(is_off):
        if is_off:
            _LOGGER.info("Not watching it: %s", off_duty.why(hass, device_id))
        else:
            _LOGGER.info("Watching it again")

    if off_duty is not None:
        entry.async_on_unload(off_duty.async_listen(hass, device_id, changed))
    return True


async def async_unload_entry(hass, entry):
    return True
```

## `is_off_duty(hass, device_id)` { #is-off-duty }

`True` while the device is off on purpose, the same as `binary_sensor.off_duty_<device>`. Otherwise `False`, also for a device Off Duty does not know. It never raises an error because of the state Off Duty is in.

| The device | Answer |
| --- | --- |
| Is off duty, also when it is [marked only](how-it-works.md#marked-only) | `True` |
| Has no rule and follows the rule of another device of its integration | The same as that device. With more than one of those: `True` while all of them are off duty |
| [Must stay on](must-stay-on.md) | `True` only while [somebody is working on it](must-stay-on.md#working-on-it), never because it is missing |
| Has a rule [on trial](rules.md#try-a-rule-first), or is on duty because Off Duty is [paused](pause.md) | `False` |
| Is on duty again and waits for its boot delay | `False`, though it can still be unavailable |
| Any, while Off Duty is not set up, is starting or reloading, or is turned off | `False` |

For the boot delay: wait a few minutes before you alert, or read the `device_ids` of the [lists](entities.md#off-on-purpose), which have the device until its integration is started.

## `why(hass, device_id)` { #why }

Why it is off duty, as a short code for your code to use. `None` while `is_off_duty` is `False`. It never holds a name, a note or another text of the user.

| Code | The device is off duty because |
| --- | --- |
| `plug_off`, `plug_power` | Its plug is off, or uses little power |
| `times`, `dates`, `sun_down` | Of the time of day, the time of year, or the sun |
| `entity`, `number` | An entity is in a certain state, or a number is above or below a limit |
| `idle`, `room`, `away` | An entity is not used, a room is empty, or somebody is away |
| `follows`, `gone` | Another device is off duty, or its access point is down |
| `calendar`, `no_answer`, `template`, `switch` | Of an event, an address that does not answer, a template, or the Off Duty switch |
| `by_hand`, `holiday`, `planned`, `mode` | Somebody set it off duty, it is on holiday, it was planned once, or a [mode](modes.md) has it off duty |
| `maintenance` | Somebody is working on a must-stay-on device |
| `other` | Of something else |

With several conditions it is the first one that counts at that moment. All codes are in `api.REASONS`. A later version can have more, so treat one you do not know as `other`.

## `async_listen(hass, device_id, changed)` { #async-listen }

Calls `changed` with `True` or `False` each time the answer of `is_off_duty` becomes another one, and returns a function that ends it.

- It does not call for how things are when you start to listen: ask `is_off_duty` for that.
- You can listen before Off Duty is set up, and for a device that has no rule yet.
- It goes on when Off Duty reloads, which it does after every change of a rule. You hear of a reload only when the answer is another one afterwards. `is_off_duty` says `False` for that second or so, so when you listen, go by what you were told.
- When Off Duty is turned off, removed or does not start, you get `False` if the device was off duty. When it is turned on again, you hear from it again.
- `changed` is a plain function, not an `async def`, and has to be quick. An error in it is logged and stops nobody else.
- Call the returned function when your own entry is unloaded, as in the example. A second call does nothing.

## What stays { #what-stays }

These three functions, `REASONS`, what you give them and what they return stay as they are on this page. Codes can be added and are not renamed or removed. If something ever has to go, the release notes say so first, and it keeps working for at least one more version.

Everything else inside Off Duty can change in any version: import nothing but `api`, and do not read its stored files.
