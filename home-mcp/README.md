# Home MCP

An MCP server that lets an agent use the home the way a person uses the Home App. It is its own service and only talks to the [Home API](../home-api/README.md). The design is in [electro-context](https://github.com/VectorMind/electro-context/tree/main/projects/home-automation/agentic-control).

| Tool | Does |
| --- | --- |
| `get_home` | The whole home, one short entry per room |
| `get_room` | One room in detail |
| `set_lights` | Switch or dim a room, a group or one light. `all` switches every light off |
| `set_heating` | Set a room to a temperature or a preset |
| `set_away` | Set every radiator to the Away temperature |

## Files

| File | Holds |
| --- | --- |
| `server.py` | The tools, their descriptions and their answers |
| `home_view.py` | Joins the Home API state by room and puts values into words |
| `home_api.py` | Reads the state and sends commands. A command is never repeated, unless the Home API says it is busy |
| `lights.toml` | The light names agents see, keyed by Home API ID |
| `fake_home.py` | A simulated Home API for tests and for trying things out |

Room names and presets are read from the Home API at startup. Restart Home MCP after changing them or `lights.toml`.

## Test and try

```sh
uv sync
uv run python -m unittest
```

To try it with an agent without touching the home, run `uv run python fake_home.py` and leave it open. Then, from this folder, add the server to Claude Code:

```sh
claude mcp add home -- uv run --project "$PWD" python "$PWD/server.py"
```

It uses the Home API at `http://127.0.0.1:8077`, which is the simulated one here. For the real home, stop the simulation and run `ssh -N -L 8077:127.0.0.1:8077 silent` instead.

## Run on Silent

`sh user/install.sh` installs or updates the user service `home-mcp.service`. It needs `uv` and internet access, because `uv` fetches the pinned packages and a Python 3.12 if none is there. Agents connect over HTTP:

```sh
claude mcp add --transport http home http://10.0.0.91:8094/mcp
```

There is no login. Anyone on the home network can use it, as with the Home API. Do not make the port reachable from outside.

To remove it: `systemctl --user disable --now home-mcp.service`. Nothing else depends on it.
