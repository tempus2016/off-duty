---
title: Off Duty for Home Assistant
hide:
  - navigation
  - toc
  - path
---

<div class="hero">
<div class="hero-text">
<h1>Devices you switch off on purpose stop showing as failed</h1>
<p>Home Assistant treats a device you switched off as a broken one. Off Duty knows which ones are off on purpose, and lets them rest until they are back.</p>
<p><a class="md-button md-button--primary" href="installation.md">Install Off Duty</a>
<a class="md-button" href="try-it.md">Try it in the browser</a></p>
</div>
<div class="demo" id="demo">
  <p class="demo-ask">Flip a plug and compare.</p>
  <div class="dev" data-device="printer">
    <button class="plug" type="button" role="switch" aria-checked="false"><span class="name">Printer</span><span class="track"></span></button>
    <dl><div class="bad"><dt>Home Assistant alone</dt><dd>Failed setup, will retry</dd></div><div class="rest"><dt>With Off Duty</dt><dd>Off duty: its plug is off</dd></div></dl>
  </div>
  <div class="dev" data-device="tv">
    <button class="plug" type="button" role="switch" aria-checked="true"><span class="name">Living room TV</span><span class="track"></span></button>
    <dl><div><dt>Home Assistant alone</dt><dd>Working</dd></div><div><dt>With Off Duty</dt><dd>On duty</dd></div></dl>
  </div>
  <div class="dev" data-device="freezer">
    <button class="plug" type="button" role="switch" aria-checked="true"><span class="name">Freezer</span><span class="track"></span></button>
    <dl><div><dt>Home Assistant alone</dt><dd>Working</dd></div><div class="good"><dt>With Off Duty</dt><dd>Must stay on, and it is</dd></div></dl>
  </div>
</div>
</div>

## What it does

While a device is off duty, Off Duty unloads its integration. Nothing retries, nothing fills the log and nothing shows as failed. Its entities stay on your dashboards and read `unavailable`. When the device should be back, Off Duty sets the integration up again.

Some devices should never be off. Mark a freezer plug or a leak sensor as [must stay on](must-stay-on.md), and you get an alert when it goes missing. If you want, Off Duty switches it on again.

![The Off Duty panel: a freezer that needs attention, two devices off on purpose, one waking up, and four on duty](images/overview.png){ .shot }

## When is a device off duty?

You choose [a rule](rules.md) for each device:

- its plug is off, or draws next to nothing
- it is a certain time of day, or time of year
- the sun is down
- another entity, or one of its attributes, has a certain state or one of several, or has *not*, such as guest mode
- a number is above or below a limit, such as the temperature outside
- electricity costs more than your limit
- nobody has used something for a few hours, such as the motion sensor of a room
- a room has been empty for some minutes, as all its presence and motion sensors say
- another device is off duty, such as the TV for the soundbar
- its access point, switch or repeater is down
- somebody is away, or nobody is home
- a calendar has an event, such as a shift rota
- it does not answer on the network
- a template you write is true
- you say so, by hand or from an automation

A rule can have several of these, and exceptions: *never while it is still printing*.

Not sure which devices need one? Off Duty looks through your history and [suggests them](suggestions.md), with a rule that fits.

## Find your way

| I want to… | Read |
| --- | --- |
| Try the panel before I install it | [Try it in the browser](try-it.md) |
| Set up my first device | [Quick start](quick-start.md) |
| Start from a ready rule for my kind of device | [Rule gallery](rule-gallery.md) |
| Know what it does to my integrations | [How it works](how-it-works.md) |
| Choose who gets alerts | [Alerts and notifications](alerts-and-notifications.md) |
| Rest several devices while I am away | [Holiday mode](holiday-mode.md) |
| Rest or keep several devices with one switch of my own | [Modes](modes.md) |
| Use one condition, such as the school holidays, in several rules | [Saved conditions](rules.md#saved-conditions) |
| Rest the devices of a second home while nobody is there | [A second home](modes.md#a-second-home) |
| Stop all unloading while I look for a fault | [Pause](pause.md) |
| Use it in automations and dashboards | [Automation examples](automation-examples.md) |
| Get an automation without writing one | [Blueprints](blueprints.md) |
| Ask Assist what is off duty, or to wake a device | [Voice](voice.md) |
| Fix something | [Troubleshooting](troubleshooting.md) |

Off Duty is free and open source, and everything runs inside Home Assistant. What changed in each version is on the [releases page](https://github.com/tempus2016/off-duty/releases).
