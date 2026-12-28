# Upkeep of silent and the home

Opened 2026-12-28. Small open points that belong to no other plan. [Progress](implementation.md)

## Restart silent

Installed updates wait for a restart, among them a new Linux kernel. Silent has been running for 312 days. The owner parked this on 2026-12-28.

- After the [backup](../../27/silent-backup/plan.md#open-points), and while the owner is at home. If silent doesn't come back, somebody has to be at the machine, and the lights, heating and the app don't work through it until then.
- It is also the first real test of the [agent run after a restart](https://github.com/VectorMind/agent-runner/blob/main/use-cases.yaml). 10 minutes later an agent looks whether all services came back.
- Done when the services run, the warning about the restart has ended, and the note of the agent is there.

## Battery of the Bathroom hue Switch

At 5% on 2026-12-28. It needs one CR2450. The warning ends by itself once the switch reports a good level.

## Radiator valves without batteries

The owner took the batteries out of the four Eurotronic valves in the bathroom, kitchen, office and bedroom, because the old valves aren't trusted. All may be replaced if the new Shelly valve in the living room proves stable for a month or two.

`expected_silent` in [monitor/config.json](../../../../monitor/config.json) names them, but `home()` in `monitor/check.py` only applies it to silent devices and not to silent batteries. So four warnings stay open that need no action. The daily check of 2026-12-28 found this.

## Sign-in for the Blink cameras

The sign-in file of ElMourouj is on silent since 2026-12-26. Blink accepted the password and wants a code, which only the owner can enter, with `home_status.py elmourouj --sign-in` as in the [Blink notes](../../../../py/blink/README.md). No sign-in for Valerystr was found on silent. It may be in the same account, because the camera list of 2023 has two systems. After the sign-in, `home_status.py elmourouj` lists them. Avoid repeated attempts.

## An alert when silent itself is down

All checks and notifications run on silent. When it is off or has no internet, nobody is told. The usual way is a service outside the home that expects a sign of life from silent and sends a message when it stays away. The owner said on 2026-12-26 that this isn't needed, because they would notice it. Only for the case that this changes.
