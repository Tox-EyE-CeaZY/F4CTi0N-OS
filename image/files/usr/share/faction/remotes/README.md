# Built-in remote profiles

Read by `faction-inputd` (src/faction/input/profiles.py). Users add their own in
`~/.config/faction/remotes/profiles/*.json`; learned buttons go to `~/.config/faction/remotes/<device-id>.json`.
Schema is documented at the top of `profiles.py`. Key names are Linux `input-event-codes.h` names
(`evtest` prints them). To add a remote: run `evtest`, note `KEY_*`/`MSC_SCAN` values, write a
profile that `extends` `generic-remote` or `generic-gamepad`, and send a PR.
