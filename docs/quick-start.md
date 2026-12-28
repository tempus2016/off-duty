# Quick start

This example uses a printer behind a smart plug.

On your first visit a [short guide](the-panel.md#first-time-guide) opens by itself and offers the devices Off Duty found in your history. The steps below make a rule by hand.

1. Open **Off Duty** in the sidebar and choose **Add a device**.
2. Pick the printer. Devices that Off Duty [suggests](suggestions.md) come first, the others are listed by room.
3. Leave **Off on purpose** selected and choose **Its plug is off**.
4. Pick the plug that powers the printer.
5. Read the sentence at the top. It says what the rule does, and what it would do right now.
6. Not sure about the rule yet? Turn on **Try it first**. For a week Off Duty only notes what the rule would do, and unloads nothing. See [Try a rule first](rules.md#try-a-rule-first).
7. Choose **Save**.

![The rule editor for one device](images/editor.png)

## See it work

Turn the plug off. Within a few seconds:

- the printer moves to the off-duty group on the Overview, with the reason;
- its integration shows as *Not loaded* in **Settings → Devices & services**;
- its entities read `unavailable`, and stop retrying;
- `binary_sensor.off_duty_<device>` turns `on`.

Turn the plug on again. The printer shows as waking up for the length of the boot delay, 60 seconds unless you change it. Then Off Duty sets its integration up.

## Then

- No smart plug? [Start from an example](rules.md#start-from-an-example), or see the other [rules](rules.md).
- Add your freezer as a [must-stay-on](must-stay-on.md) device.
- Choose which phones get [alerts](alerts-and-notifications.md).
