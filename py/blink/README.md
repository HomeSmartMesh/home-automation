# Blink cameras

Blink cameras are reached through Blink's internet service, not over the home network. The home server can therefore read the cameras of several homes, without a connection between the homes.

## Files on the home server

Each home has its own folder, outside this repository and readable by its owner only:

| File in `~/.config/blink/<home>/` | Content |
| --- | --- |
| `credentials.json` | User name and password, never changed by the script |
| `session.json` | Session written by `home_status.py`, renewed on each run |

One Blink account can hold several systems. If two homes are in the same account, one folder covers both.

Never print, commit or send these files.

## Install

```bash
uv venv ~/.local/share/blink/venv
uv pip install --python ~/.local/share/blink/venv/bin/python -r requirements.txt
```

## Sign in once per account

Blink sends a code to the account owner, who types it in the terminal:

```bash
~/.local/share/blink/venv/bin/python home_status.py <home> --sign-in
```

If Blink refuses, wait before trying again, because repeated attempts can lock the account. A `credentials.json` copied from another computer isn't enough by itself, as Blink still asks for the code.

## Read the state

```bash
~/.local/share/blink/venv/bin/python home_status.py <home>
```

It lists the systems of the account with their sync modules and cameras. It doesn't arm, disarm, or take pictures. Without a valid session it stops instead of signing in.

`list_cameras.py` and `time_image.py` are older. They read `credentials.json` from the current folder and haven't been tested with the present blinkpy version. `time_image.py` takes a new picture.
