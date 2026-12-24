# Holiday mode

Holiday mode puts several devices off duty until you are back.

![The holiday mode dialog: a last day away and a list of devices](images/holiday.png)

1. On the Overview, choose **Holiday mode**.
2. Choose your **last day away**. Leave it empty to end it yourself.
3. Tick the devices, and choose **Start**.

The devices are off duty whatever their rule says. On the day after your last day away, or when you choose **End now**, the rules decide again. Off Duty remembers your choice for next time.

- **Change** lets you alter the day or the devices while it is on.
- A device you had already set off duty by hand keeps its own end date.
- [Must-stay-on](must-stay-on.md) devices cannot be chosen, and keep their alerts.
- **Wake** on one device takes it out of the holiday. [Wake for a while](rules.md#wake-for-a-while) only pauses the holiday for that device: at the end it is off duty again.

Holiday mode does not switch anything off. It tells Off Duty that these devices are off on purpose.

## From an automation

Use [`off_duty.start_holiday` and `off_duty.end_holiday`](actions-and-events.md#off_dutystart_holiday). There is an [example](automation-examples.md#holiday-mode-from-a-helper) too.
