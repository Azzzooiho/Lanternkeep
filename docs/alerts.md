# Alerts

## What you hear, and when

| What happens | What you get |
|---|---|
| Something is **down** | One message after about a minute, and one when it works again |
| Something **has a problem**, or can't be checked for half an hour | It's in the daily message, at 9:00 unless you change it |
| Something fails for less than a minute | Nothing. You can see it under **Problems** |
| Several projects fail because of one they all need | One message that names the likely cause |
| Something keeps failing and coming back | One problem that is called unstable. It ends after 30 calm minutes |
| Your internet is down | Nothing at that moment, and one summary when it's back |
| It's in maintenance | Nothing. If it's still broken when the time is up, you hear it then |

How the "likely cause" is found: under **Edit** you tell what a project needs. If that is broken too, it's the likely cause. It
stays a guess, so Lanternkeep always says "likely" or "probably".

A project can suggest how loud it is, and you decide: see `alerts` in [project files](project-files.md) or **Edit** on its page.

## What is in a message

The name of the project and check, what is wrong, what it affects and what to try. Web addresses and network addresses are taken
out, and private links and passwords are never in it. What a project calls itself and says about itself is in it, so
don't put secrets there.

If it's unclear whether a message arrived, it isn't sent again. The timeline of the problem says so.

## Adding another way of sending

One file in `app/channels/`, its words in `app/locales/en.json`, and its tests. `ntfy.py` is the shortest example. It
needs a name, its settings and one function that sends a message. The page to set it up appears by itself.
