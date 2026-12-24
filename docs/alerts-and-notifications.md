# Alerts and notifications

## The alerts

| Alert | When | Default |
| --- | --- | --- |
| **Is missing** | A [must-stay-on](must-stay-on.md) device has been unavailable | 5 minutes |
| **Is switched off** | The switch of a must-stay-on device has been off | 5 minutes |
| **Did not come back** | A device should be on duty again, but is still unavailable after its integration was set up | 10 minutes after the boot delay |

When Off Duty [turns the switch on again](must-stay-on.md#turning-it-on-again) and that fails, the message of *is switched off* says what was tried: that it was turned on and did not stay on, or that the [integration of the switch was reloaded](must-stay-on.md#if-turning-it-on-fails) and it is still off. While that reload runs, which is a minute at most, the alert waits for it.

Each one raises an issue in **Settings → System → Repairs**. The issue clears itself when the problem is solved.

While Off Duty is still [trying to start the integration again](how-it-works.md#if-the-integration-does-not-start), *did not come back* waits: it comes after the last try, and not before the 10 minutes are over. With the 4 tries a device has by default, the last one is 7 minutes after the first.

*Did not come back* is not raised for a device you woke by hand, because you may know that it is still off. Setting it to `0` turns it off for all devices.

## Two warnings

A must-stay-on device on a battery can stop without ever showing as unavailable. Two settings of its rule warn you before, or when, that happens:

| Warning | When | Default |
| --- | --- | --- |
| **Has a low battery** | Its battery is under the number in its rule | Off. 15 % when you tick it |
| **Has gone quiet** | Nothing was received from it for the hours in its rule, although it shows as available | Off. 6 hours when you tick it |

They are calmer than the alerts above. The device is listed under **Needs attention** in orange, not red. Each has its own Repairs issue, which clears itself, and its own notification, so one about a battery does not replace one that says the device is missing. You get one more message when the battery is fine again, or when the device is heard again. `binary_sensor.off_duty_<device>_missing` stays `off`.

[How they work](must-stay-on.md#low-battery-and-gone-quiet), and what a restart of Home Assistant does to *gone quiet*, is on the must-stay-on page.

## While you work on a device

A must-stay-on device you marked with [Working on it](must-stay-on.md#working-on-it) raises no alert and no warning until the work is done, and one that is open is cleared. The time before an alert starts fresh at the end.

Work without an end is the one thing Off Duty reminds you of: after 24 hours, and every 24 hours after that, there is a Repairs issue *is still marked as being worked on* and a notification.

## Who gets them

![The Settings tab: boot delay, alert times, where alerts go, and suggestions](images/settings.png)

In **Settings → Where alerts go**, tick the phones and other notifiers that should get a message as well. **Send a test** uses the boxes you ticked, saved or not.

- Tapping the notification on a phone opens Off Duty.
- A new message about the same device replaces the old one.
- You get one more message when the device is back.

## Repeating

**Repeat every** sends the alert again every so many hours until it is solved. `0` sends it once. To stop the repeats for one problem, choose *Ignore* on its issue in Repairs.

The [two warnings](#two-warnings) are repeated once a day at most, also when you chose fewer hours: a low battery every 6 hours is nagging. With `0` they are sent once as well.

## In automations

Each alert also fires an [event](actions-and-events.md#events), so you can add a siren or a light.
