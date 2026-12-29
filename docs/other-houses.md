# Other houses

If you look after a second Home Assistant, at a holiday home or at your parents' for example, the overview can show how Off Duty is doing there as well. You see what is off duty, what needs attention, and whether that house can be reached. A link opens its own panel for the rest.

**It only looks.** Off Duty never changes anything in the other house, and that house does not notice more than a user who has the panel open. You can add three houses.

This is about a second *Home Assistant*. For a second home that is part of this one, use a [mode that starts by itself](modes.md#a-second-home).

## What you need

- Off Duty in both houses, version 1.0.0 or newer in the other one.
- An address at which this Home Assistant can reach the other one, such as your own `https://` address or a VPN. Off Duty makes no connection of its own through a cloud.

## In the other house { #in-the-other-house }

Make a user that can look at Off Duty and nothing more there. Do not use your own.

1. Go to **Settings → People → Users** and add a user, *Other house* for example. Leave **Administrator** off. When this house calls from outside the network there, leave **Local access only** off too.
2. Open **Off Duty → Settings → Who sees the panel**, choose *Can look* for that user, and press **Save**. From then on Off Duty is in the sidebar of every user there, as [Who sees the panel](the-panel.md#who-sees-the-panel) explains.
3. Log in as that user, for example in a private window of your browser. Open the profile at the bottom left, choose **Security**, and make a **long-lived access token**. Copy it: Home Assistant shows it once.

## In this house

Open **Off Duty → Settings → Other houses → Add a house**. Enter a name, the address of the other Home Assistant and the token. Off Duty connects before it saves, so you know at once whether it works.

The overview then has the section **Other houses**. Each house has a row that says how many devices are off duty and how many need attention. **Show** opens the list, with at most 100 devices of each kind, and the link **Open its panel**. That link goes to the same address that Off Duty uses, so it only opens where your browser can reach that address too. You log in there with your own user.

Only administrators see this section.

## When a house is not reached

The row says why, and since when. What was known last stays, with the time it is from. Off Duty tries again by itself: after half a minute at first, and then less and less often, up to every 15 minutes. **Try again** in the settings tries at once.

| What it says | What to do |
| --- | --- |
| The other house rejects this token | The token was deleted, or the user was. Make a new one and enter it with **Change**. Off Duty stops trying, because each try with a wrong token counts there as a failed login |
| This token belongs to an administrator | Off Duty refuses it, and keeps nothing it was sent. Follow the steps [above](#in-the-other-house) with a user who is no administrator |
| That user may not look at Off Duty in the other house | Choose *Can look* for that user there. It is seen at the next try |
| Off Duty is not there, or that Home Assistant is still starting | Wait a few minutes. If it stays, install Off Duty there |
| That address sends on to another one | Enter the address your browser ends at. Off Duty does not follow, because the token would go with it |
| The certificate of that server is not trusted | Use an address with a valid certificate. There is no switch to ignore it |
| The answer had status 403 | That Home Assistant may have [banned the address](https://www.home-assistant.io/integrations/http/) of this house after failed logins. Look in `ip_bans.yaml` there. A proxy in front of it can give the same answer |
| The other house sends something this version cannot read | Update Off Duty in both houses |

## What it does not do

- It changes nothing in the other house. There is no wake, no pause and no rule from here.
- It counts for nothing in this house: not in the figures at the top, *Needs attention*, the log, the weekly summary, holiday mode, the entities or voice.
- **It sends no alerts, not even when a house is not reached.** The Off Duty in that house sends its own. To be warned when that whole Home Assistant is down, use the [outside watchdog](alerts-and-notifications.md#outside-watchdog) there.
- It keeps nothing of the other house. After a restart of Home Assistant the section fills again when the house answers.
- Houses are not passed on. When you connect two houses to each other, each one shows the other and nothing further.
- The number that needs attention can be lower than in the panel there. A user who may only look is not sent everything, and this counts devices only.

## The token is private

Off Duty sends one question with it, *may I look at Off Duty*, and nothing else. But **the token can do more than that**. Somebody who has it can do in the other house what that user can do there, and in Home Assistant every user who can log in can control devices. So Off Duty treats it as a password:

- Only administrators can enter it. After that the settings show the name of the server, and never the token or the whole address again.
- The token is not in the log, in the diagnostics, in an alert or in a [file of rules](the-panel.md#rules-as-a-file), and Off Duty sends it to that address only.
- Home Assistant keeps it with its other settings, as it does with the passwords of integrations, so it is in a **backup**. It is also in the debug log of Home Assistant when you save it while debug logging is on for `websocket_api`.
- With an address that begins with `http://` anybody on the way can read the token. The settings warn you. Use that only in your own network or over a VPN.

**Taking it back.** Press **Remove** here, and delete the token in the profile of that user in the other house as well. Deleting the user there ends it too.
