# Warnings of the home

`alerts.py` keeps every warning in one table and notifies each of them once. No agent is involved.

Rules of the owner, 2026-12-28:

- A warning is notified at most once, when it is first found, and never again.
- Notifications go out only between 9:00 and 21:00, also the urgent ones. What is found at night waits until 9:00, and is dropped if it is not there then.
- Only phones with the role `admin` get them.
- One SQLite database, `~/.local/state/home-automation/home.db` on silent, is for all home automation services. The Home API still has its own older one, `state.db`.

## From a device to the phone

1. The Home API collects what the devices report, and systemd knows the services.
2. The timer `home-alerts` starts `alerts.py run` every 5 minutes. It runs the checks in `config.json`: [the monitor](../monitor), and `agent problems` for an ending sign-in of the agents.
3. The table `warnings` is updated with what the checks see.
4. Open warnings that were never notified go out through `agent notify` of [agent-runner](https://github.com/VectorMind/agent-runner), which only lends its Firebase key and its list of phones. Several at once are one notification.

agent-runner runs the monitor on its own as well, and starts an agent for an urgent problem. That sends no notification. The answer is in the Agents tab.

## The table

| State | Meaning |
| --- | --- |
| `new` | Seen by one run. It is deleted when the next run doesn't see it |
| `open` | Seen by two runs in a row. From here it can be notified |
| `gone` | Not seen at the moment. If it returns, it is the same warning and stays silent |
| `ended` | Gone for 7 days, or 1 day for an urgent one. If it returns later, it is a new warning |

`notified_at` is written before the notification is sent, so that a crash can't cause a second one. It is removed only when no phone was reached, and then the next run tries again. A phone that is offline until 21:00 doesn't get the notification any more, so the table can say notified although nobody saw it.

A battery warning belongs to the battery that is recorded in the Home App. After recording a new one, a low value of the new battery is a new warning. Values from before the change are ignored.

## Use

```sh
~/raspi/alerts/alerts.py list          # all warnings and when each was notified
journalctl --user -u home-alerts       # the runs
systemctl --user stop home-alerts.timer
sh ~/raspi/alerts/user/install.sh      # installs or updates the timer
```

The hours and the days are in `config.json`. Tests: `python3 -m unittest` in this folder.
