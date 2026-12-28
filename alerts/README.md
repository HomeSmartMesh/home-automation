# Warnings of the home

`alerts.py` keeps every warning in one table and notifies each of them once. No agent is involved.

Rules of the owner, 2026-12-28:

- A warning is notified at most once, when it is first found.
- No notification of any kind goes out outside 9:00 to 21:00, also not an urgent one or an answer of an agent. What is found at night waits until 9:00, and is dropped if it is not there then or was read in the app before.
- Only phones with the role `admin` get them.
- A battery warning is the change into the section of the Home App that needs attention, with the same threshold.
- What goes and comes back is new only after it was gone for 24 hours.
- Warnings can be read. The Home App shows a dot until the list was opened. While the app is open, the dot is enough.
- The warnings are in the existing database of the Home API, `~/.config/home-automation-api/state.db` on silent. No second database.

## From a device to the phone

1. The Home API collects what the devices report, and systemd knows the services.
2. The timer `home-alerts` starts `alerts.py run` every 5 minutes. It runs the checks in `config.json`: [the monitor](../monitor), and `agent problems` for an ending sign-in of the agents.
3. The table `warnings` is updated with what the checks see.
4. Open warnings that were never notified or read go out through [notify.py](../home-api/README.md#devices-and-notifications). Several at once are one notification.

`notify.py` also refuses to send outside the hours.

This is the only place that runs the checks and remembers what they found. Others read it: `alerts.py problems` prints the open warnings as JSON, with an `id` that stays the same until a warning has ended. It fails when the last run is older than 15 minutes. [agent-runner](https://github.com/VectorMind/agent-runner) reads it every 5 minutes and starts an agent for an urgent warning with a new id. That sends no notification. The answer is in the Agents tab.

## The table

| State | Meaning |
| --- | --- |
| `new` | Seen by one run. It is deleted when the next run doesn't see it |
| `open` | Seen by two runs in a row. From here it can be notified |
| `gone` | Not seen at the moment. If it returns, it is the same warning and stays silent |
| `ended` | Gone for 24 hours. If it returns later, it is a new warning |

`notified_at` is written before the notification is sent, so that a crash can't cause a second one. It is removed only when no phone was reached, and then the next run tries again. A phone that is offline until 21:00 doesn't get the notification any more, so the table can say notified although nobody saw it.

`read_at` is set when the list is opened in the Home App, for all phones. The list shows what was seen in the last 30 days.

The warnings about open windows in the same list come from the sensor history. They are not in the table, so they send no notification and have no dot.

## Use

```sh
~/raspi/alerts/alerts.py list          # all warnings and when each was notified
~/raspi/alerts/alerts.py problems      # the open ones, for other programs
journalctl --user -u home-alerts       # the runs
systemctl --user stop home-alerts.timer
sh ~/raspi/alerts/user/install.sh      # installs or updates the timer
```

The hours are in `config.json`. Tests: `python3 -m unittest` in this folder.
