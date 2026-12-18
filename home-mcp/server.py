"""Home MCP: lets an agent use the home the way a person uses the Home App."""

import argparse
import os
import time
import tomllib
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from home_api import HomeApi, HomeApiError, NoAnswer
from home_view import ALL, Home, NotFound, key, tidy

LOOK = {"readOnlyHint": True, "openWorldHint": False}
ACT = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
NOT_CONFIRMED = "Sent, but not confirmed. It may still happen. Look again before sending it a second time."


def load_names(path=Path(__file__).with_name("lights.toml")):
    return tomllib.loads(path.read_text(encoding="utf-8"))


def instructions(home):
    presets = []
    for room in home.rooms.values():
        if "heating" in room:
            options = ", ".join(f"{item['name']} {tidy(item['targetC'])}"
                                for item in room["heating"]["control"]["presets"])
            presets.append(f"{room['name']} ({options or 'no presets'})")
    return (
        "You are in someone's home. Think in rooms and use the names people use.\n"
        "If a request is clear, act straight away. Otherwise start with get_home, and open one room with "
        "get_room for its lights, windows, sockets and heating presets.\n"
        f"Rooms with heating and their presets in °C: {'; '.join(presets)}.\n"
        "Values are current unless they carry an age. 'unknown' and 'not reachable' mean nobody knows, not off "
        "or zero.\n"
        "Actions report what changed, with the value before. Keep those values in case the person wants it back. "
        "Only say something worked if the result is 'done'."
    )


def outcome(statuses, names, changed, not_reachable):
    """One result word for a command to several devices, and the devices that did not follow."""
    groups = {"confirmed": [], "unavailable": [], "other": []}
    for entity, status in statuses.items():
        groups[status if status in groups else "other"].append(names[entity])
    done, lost, open_ = groups["confirmed"], groups["unavailable"], groups["other"]
    if done and not lost and not open_:
        result = {"result": "done"}
    elif done:
        result = {"result": "partly done"}
    elif open_:
        result = {"result": "not confirmed"}
    else:
        result = {"result": "not possible"}
    if changed:
        result["changed"] = changed
    elif result["result"] == "done":
        result["note"] = "It was already like this"
    if open_:
        result["not_confirmed"] = open_
        result["note"] = NOT_CONFIRMED
    if lost:
        result[not_reachable] = lost
    return result


def build(api, names):
    """Create the server. Room names and presets come from the Home API at startup."""
    first = Home(api.state(), names)
    mcp = FastMCP("Home", instructions=instructions(first))

    def choice(options, text):
        # The schema offers the names. Matching stays lenient, and errors list the valid names.
        return Field(description=text, json_schema_extra={"enum": options})

    AnyRoom = Annotated[str, choice(first.names(), "Room name")]
    LightRoom = Annotated[str, choice([*first.names("lighting"), ALL],
                                      "Room name, or 'all' to switch off every light in the home")]
    HeatedRoom = Annotated[str, choice(first.names("heating"), "Room name")]

    def look():
        try:
            return Home(api.state(), names)
        except HomeApiError as error:
            raise ToolError(str(error)) from None

    def look_again(fallback):
        """The state after a command. The command's outcome still counts if this fails."""
        try:
            return Home(api.state(), names)
        except HomeApiError:
            return fallback

    def find(method, *args):
        try:
            return method(*args)
        except NotFound as error:
            raise ToolError(str(error)) from None

    def send(route, body):
        """Return the statuses, or the answer for the agent if there are none."""
        try:
            return api.command(route, body), None
        except NoAnswer:
            return None, {"result": "not confirmed", "note": NOT_CONFIRMED}
        except HomeApiError as error:
            return None, {"result": "not possible", "reason": str(error)}

    @mcp.tool(annotations=LOOK)
    def get_home() -> dict[str, Any]:
        """Look at the whole home: climate, heating, lights and open windows of each room, the weather
        outside, and what needs attention. Answers questions such as "did I leave a light on?"."""
        return look().overview()

    @mcp.tool(annotations=LOOK)
    def get_room(room: AnyRoom) -> dict[str, Any]:
        """Look at one room in detail: each light by name, light groups, windows, sockets with their power
        use, and heating with its presets.

        Heating 'heating' means the radiator valve asks for heat, not that the radiator is already warm."""
        home = look()
        return home.details(find(home.find_room, room))

    @mcp.tool(annotations=ACT)
    def set_lights(
        room: LightRoom,
        on: Annotated[bool | None, Field(description="true or false. Not needed with brightness")] = None,
        brightness: Annotated[int | None, Field(
            description="1 to 100 percent. Also turns the light on. Lights that cannot dim ignore it")] = None,
        light: Annotated[str | None, Field(
            description="One light or light group in the room. Leave out for the whole room")] = None,
    ) -> dict[str, Any]:
        """Switch or dim a whole room, a light group, or a single light. Takes up to a few seconds."""
        if on is None and brightness is None:
            raise ToolError("Say what to do: on true or false, or a brightness from 1 to 100.")
        if brightness is not None and (on is False or not 1 <= brightness <= 100):
            raise ToolError("Brightness is 1 to 100 and turns the light on. To switch off, use only on: false.")
        field, value = ("on", on) if brightness is None else ("brightness", brightness)
        home = look()
        if key(room) == ALL:
            if field != "on" or value or light:
                raise ToolError("'all' can only switch every light off. Go room by room for anything else.")
            scope, entity = ALL, ""
            targets = [item for each in home.rooms.values() if each.get("lighting", {}).get("controllable")
                       for item in each["lighting"]["lights"]]
        else:
            place = find(home.find_room, room)
            if "lighting" not in place:
                raise ToolError(f"{place['name']} has no lights. Rooms with lights: "
                                f"{', '.join(home.names('lighting'))}.")
            if not place["lighting"]["controllable"]:
                raise ToolError(f"The light in {place['name']} can be seen but not switched.")
            if light:
                scope, entity, targets = find(home.find_light, place, light)
            else:
                scope, entity, targets = "room", place["id"], place["lighting"]["lights"]
        if field == "brightness" and not any(item["dimmable"] for item in targets):
            raise ToolError("This can only be switched on or off, not dimmed.")
        statuses, answer = send("/lighting/commands",
                                {"scope": scope, "id": entity, "field": field, "value": value})
        if answer:
            return answer
        after = {item["id"]: item for each in look_again(home).rooms.values()
                 for item in each.get("lighting", {}).get("lights", [])}
        changed = {}
        for item in targets:
            if statuses.get(item["id"]) == "confirmed":
                was, now = home.light(item), home.light(after[item["id"]])
                if was != now:
                    changed[home.light_name(item)] = {"before": was, "after": now}
        return outcome(statuses, {item["id"]: home.light_name(item) for item in targets}, changed, "not_reachable")

    def heat(home, rooms, body, value):
        before = {room["id"]: home.target(room) for room in rooms}
        statuses, answer = send("/heating/commands", {**body, "requestId": str(uuid4())})
        if answer:
            return {**answer, "before": {room["name"]: before[room["id"]] for room in rooms}} \
                if answer["result"] == "not confirmed" else answer
        changed = {room["name"]: {"before": before[room["id"]], "after": tidy(value)} for room in rooms
                   if statuses.get(room["id"]) == "confirmed" and before[room["id"]] != value}
        result = outcome(statuses, {room["id"]: room["name"] for room in rooms}, changed, "not_available")
        paused = [room["name"] for room in rooms if room["heating"]["paused"]]
        if paused and result["result"] != "not possible":
            result["paused"] = {"rooms": paused, "why": "A window is open. The target applies once it is closed."
                                if any(home.open_contacts(room) for room in rooms if room["heating"]["paused"])
                                else "Heating is switched off at the radiator."}
        return result

    @mcp.tool(annotations=ACT)
    def set_heating(
        room: HeatedRoom,
        target: Annotated[float | str, Field(
            description="Temperature in °C in half degrees, or a preset of the room such as 'Cosy'")],
    ) -> dict[str, Any]:
        """Set the target temperature of one room.

        Radiators sleep to save battery, so this can take up to 40 seconds. Wait for the answer instead of
        sending it again."""
        home = look()
        place = find(home.find_room, room)
        if "heating" not in place:
            raise ToolError(f"{place['name']} has no heating. Rooms with heating: "
                            f"{', '.join(home.names('heating'))}.")
        control = place["heating"]["control"]
        presets = {key(item["name"]): item["targetC"] for item in control["presets"]}
        try:
            value = presets[key(target)] if key(target) in presets else float(str(target).replace(",", "."))
        except ValueError:
            options = ", ".join(item["name"] for item in control["presets"]) or "none"
            raise ToolError(f"No preset called '{target}' in {place['name']}. Presets: {options}. "
                            f"A temperature works too.") from None
        low, high, step = control["minC"], control["maxC"], control["stepC"]
        if not low <= value <= high or not ((value - low) / step).is_integer():
            raise ToolError(f"The target must be between {low} and {high} °C in steps of {step}.")
        return heat(home, [place], {"scope": "room", "id": place["id"], "valueC": value}, value)

    away = tidy(first.state["heatingAway"]["targetC"])

    @mcp.tool(annotations=ACT, description=(
        f"Nobody is home: set every radiator to {away} °C. Lights stay as they are, so use set_lights with "
        "room 'all' for those. There is no way back with one call: the answer has the earlier target of each "
        "room, and set_heating restores them one by one. Can take up to 40 seconds."))
    def set_away() -> dict[str, Any]:
        home = look()
        rooms = [room for room in home.rooms.values() if "heating" in room]
        return heat(home, rooms, {"scope": "away"}, home.state["heatingAway"]["targetC"])

    return mcp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default=os.environ.get("HOME_API_URL", "http://127.0.0.1:8077"))
    parser.add_argument("--http", metavar="HOST:PORT", help="serve over HTTP at /mcp instead of stdio")
    args = parser.parse_args()
    api, names = HomeApi(args.api), load_names()
    if not args.http:
        build(api, names).run(show_banner=False)
        return
    while True:
        try:
            mcp = build(api, names)
            break
        except HomeApiError as error:
            print(error, "Trying again in 5 seconds.", flush=True)
            time.sleep(5)
    host, port = args.http.rsplit(":", 1)
    # Stateless, so a restart of the service does not strand connected agents.
    mcp.run(transport="http", host=host, port=int(port), stateless_http=True, show_banner=False,
            host_origin_protection=True, allowed_hosts=[args.http, f"127.0.0.1:{port}", f"localhost:{port}"])


if __name__ == "__main__":
    main()
