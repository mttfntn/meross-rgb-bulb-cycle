# Security policy

## Supported versions

Only the latest release receives fixes. It supports Windows and macOS with Python 3.11 or later.

## What counts as a security problem

The program holds an access key to a Meross account and can move roller shutters. For example: a way
for another website, program or person to read the saved key or send commands; the password or key
ending up in a file, log or message; or commands reaching lights the user didn't choose.

Known and by design: the page opened with `start-phone` has no password, so anyone on the same Wi-Fi
can use it. The remote control, which can move shutters, opens only on the computer it runs on.

Problems in the Meross cloud or devices should go to Meross, and those in the
[MerossIot](https://github.com/albertogeniola/MerossIot) library to its project.

## Reporting a problem

**Please don't open a public issue.** Report it privately instead: go to the repository's
**Security** tab and choose **Report a vulnerability**
([direct link](https://github.com/mttfntn/meross-rgb-bulb-cycle/security/advisories/new)).

Please describe the problem and how to reproduce it. Never include your password or the contents of
`.meross_rgb_cycle.json`. You'll get a reply as soon as possible, and the fix will be released before
the details are made public.
