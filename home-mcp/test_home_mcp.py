import json
import unittest

from fastmcp import Client

from fake_home import FakeHome, reading
from home_api import HomeApi
from server import build, load_names


class HomeMcpTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.home = FakeHome().start()
        self.addCleanup(self.home.server.server_close)
        self.addCleanup(self.home.server.shutdown)
        self.api = HomeApi(self.home.url, command_timeout=2, busy_seconds=2)
        self.client = Client(build(self.api, load_names()))
        await self.client.__aenter__()
        self.addAsyncCleanup(self.client.__aexit__, None, None, None)

    async def call(self, tool, **args):
        return (await self.client.call_tool(tool, args)).structured_content

    async def fails(self, tool, **args):
        result = await self.client.call_tool(tool, args, raise_on_error=False)
        self.assertTrue(result.is_error)
        return result.content[0].text

    # Finding the way around

    async def test_surface_is_five_tools_with_room_names(self):
        tools = {tool.name: tool for tool in await self.client.list_tools()}
        self.assertEqual(set(tools), {"get_home", "get_room", "set_lights", "set_heating", "set_away"})
        self.assertEqual([name for name, tool in tools.items() if tool.annotations.read_only_hint],
                         ["get_home", "get_room"])

        def rooms(name):
            return tools[name].input_schema["properties"]["room"]["enum"]
        self.assertEqual(rooms("get_room"), ["Living room", "Office", "Kitchen", "Corridor", "Bathroom", "Balcony"])
        self.assertEqual(rooms("set_lights"), ["Living room", "Office", "Kitchen", "Corridor", "all"])
        self.assertEqual(rooms("set_heating"), ["Living room", "Office", "Kitchen", "Bathroom"])
        self.assertIn("Office (Cold 16, Cosy 20, Warm 22)", self.client.instructions)
        self.assertIn("Bathroom (no presets)", self.client.instructions)

    async def test_no_technical_ids_reach_the_agent(self):
        seen = json.dumps([await self.call("get_home"), await self.call("get_room", room="Living room"),
                           await self.call("set_lights", room="all", on=False)])
        for word in ("hue:", "livingroom", "lzig", "observedAt", "requestId", "fresh"):
            self.assertNotIn(word, seen)

    async def test_wrong_names_list_the_valid_ones(self):
        self.assertIn("Rooms: Living room, Office", await self.fails("get_room", room="Garage"))
        self.assertIn("Lights: Office ceiling, Office desk, Office lamp",
                      await self.fails("set_lights", room="Office", light="lava lamp", on=True))
        self.assertIn("Groups: Living Malms", await self.fails("set_lights", room="Living room", light="x", on=True))
        self.assertIn("Presets: Cold, Cosy, Warm", await self.fails("set_heating", room="Office", target="Toasty"))
        self.assertIn("no heating", await self.fails("set_heating", room="Corridor", target=20))
        self.assertEqual(self.home.commands, [])

    # Looking

    async def test_home(self):
        home = await self.call("get_home")
        self.assertEqual(home["outside"], {"temperature_c": 0.7, "sky": "fog", "daylight": False})
        rooms = home["rooms"]
        self.assertEqual(rooms["Living room"], {"temperature_c": 20, "humidity_pct": 55.3,
                                                "heating": "idle, target 21", "lights": "1 of 3 on"})
        self.assertEqual(rooms["Office"]["lights"], "on, 1 not reachable")
        self.assertEqual(rooms["Office"]["heating"], "heating, target 18")
        self.assertEqual(rooms["Kitchen"]["heating"], "paused, window open, target 20")
        self.assertEqual(rooms["Kitchen"]["open"], ["kitchen window"])
        self.assertEqual(home["attention"], ["Kitchen: kitchen window open for 40 min, heating paused"])

    async def test_missing_and_old_values_are_not_zero(self):
        rooms = (await self.call("get_home"))["rooms"]
        self.assertEqual(rooms["Balcony"], {"temperature_c": "4.2, 3 h ago", "humidity_pct": "unknown"})
        self.assertEqual(rooms["Bathroom"]["heating"], "unknown, target 19.5")

    async def test_room(self):
        self.assertEqual(await self.call("get_room", room="office"), {
            "room": "Office", "temperature_c": 20, "humidity_pct": 55.3,
            "heating": {"state": "heating", "target_c": 18, "presets": {"Cold": 16, "Cosy": 20, "Warm": 22}},
            "windows": {"office window left": "closed, but the sensor has gone silent"},
            "lights": {"Office ceiling": "80 %", "Office desk": "not reachable", "Office lamp": "on"},
            "sockets": {"PC": "94 W"}})
        living = await self.call("get_room", room="Living room")
        self.assertEqual(living["light_groups"], {"Living Malms": ["Living Malm 1", "Living Malm 2"]})
        self.assertEqual(living["sockets"], {"Sonos Rear": "off"})
        self.assertEqual((await self.call("get_room", room="Bathroom"))["sockets"], {"Dryer": "486.4 W"})

    async def test_lost_connections_are_reported(self):
        self.home.state["hue"]["reachable"] = False
        self.home.state["brokerConnected"] = False
        notes = " ".join((await self.call("get_home"))["attention"])
        self.assertIn("Hue bridge", notes)
        self.assertIn("readings are old", notes)

    # Lights

    async def test_dim_a_group(self):
        result = await self.call("set_lights", room="Living room", light="living malms", brightness=30)
        self.assertEqual(result, {"result": "done", "changed": {
            "Living Malm 1": {"before": "off", "after": "30 %"}, "Living Malm 2": {"before": "off", "after": "30 %"}}})
        self.assertEqual(self.home.commands, [("/lighting/commands", {
            "scope": "group", "id": "livingroom-malms", "field": "brightness", "value": 30})])

    async def test_clean_and_current_names_find_the_same_light(self):
        for name in ("Office ceiling", "office main", "OFFICE  MAIN"):
            await self.call("set_lights", room="Office", light=name, on=False)
        self.assertEqual({body["id"] for _, body in self.home.commands}, {"hue:27"})

    async def test_room_and_light_with_the_same_name(self):
        await self.call("set_lights", room="Kitchen", on=True)
        await self.call("set_lights", room="Kitchen", light="Kitchen", on=True)
        self.assertEqual([body["scope"] for _, body in self.home.commands], ["room", "light"])

    async def test_unreachable_light_is_named(self):
        result = await self.call("set_lights", room="Office", on=False)
        self.assertEqual(result["result"], "partly done")
        self.assertEqual(result["not_reachable"], ["Office desk"])
        self.assertEqual(set(result["changed"]), {"Office ceiling", "Office lamp"})
        result = await self.call("set_lights", room="Office", light="Office desk", on=True)
        self.assertEqual(result, {"result": "not possible", "not_reachable": ["Office desk"]})

    async def test_all_lights_only_go_off(self):
        result = await self.call("set_lights", room="all", on=False)
        self.assertEqual(result["result"], "partly done")
        self.assertNotIn("Corridor ceiling", json.dumps(result))
        for args in ({"on": True}, {"brightness": 10}, {"on": False, "light": "Office desk"}):
            self.assertIn("every light off", await self.fails("set_lights", room="all", **args))
        self.assertEqual(len(self.home.commands), 1)

    async def test_impossible_light_requests_send_nothing(self):
        self.assertIn("seen but not switched", await self.fails("set_lights", room="Corridor", on=False))
        self.assertIn("no lights", await self.fails("set_lights", room="Bathroom", on=False))
        self.assertIn("not dimmed", await self.fails("set_lights", room="Office", light="Office lamp", brightness=5))
        self.assertIn("Say what to do", await self.fails("set_lights", room="Office"))
        for args in ({"brightness": 0}, {"brightness": 101}, {"on": False, "brightness": 20}):
            self.assertIn("1 to 100", await self.fails("set_lights", room="Office", **args))
        self.assertEqual(self.home.commands, [])

    async def test_nothing_to_change(self):
        result = await self.call("set_lights", room="Kitchen", on=False)
        self.assertEqual(result, {"result": "done", "note": "It was already like this"})

    # Heating

    async def test_preset_and_temperature(self):
        result = await self.call("set_heating", room="Office", target="cosy")
        self.assertEqual(result, {"result": "done", "changed": {"Office": {"before": 18, "after": 20}}})
        for target in (19.5, "19.5", "19,5"):
            await self.call("set_heating", room="Office", target=target)
        self.assertEqual([body["valueC"] for _, body in self.home.commands], [20, 19.5, 19.5, 19.5])

    async def test_bad_targets_send_nothing(self):
        for target in (4, 30, 20.3, "nan", "inf"):
            self.assertIn("between 5 and 27", await self.fails("set_heating", room="Office", target=target))
        self.assertEqual(self.home.commands, [])

    async def test_open_window(self):
        result = await self.call("set_heating", room="Kitchen", target=18)
        self.assertEqual(result["changed"], {"Kitchen": {"before": 20, "after": 18}})
        self.assertEqual(result["paused"]["rooms"], ["Kitchen"])
        self.assertIn("window is open", result["paused"]["why"])

    async def test_away_and_back(self):
        result = await self.call("set_away")
        self.assertEqual(result["result"], "done")
        before = {room: values["before"] for room, values in result["changed"].items()}
        self.assertEqual(before, {"Living room": 21, "Kitchen": 20, "Bathroom": 19.5, "Office": 18})
        for room, target in before.items():
            await self.call("set_heating", room=room, target=target)
        self.assertEqual({room["name"]: room["resumeTargetC"] for room in self.home.state["heatingRooms"]}, before)

    # When things go wrong

    async def test_silent_device_is_not_a_success(self):
        self.home.unconfirmed = {"office", "hue:27"}
        result = await self.call("set_heating", room="Office", target=20)
        self.assertEqual((result["result"], result["not_confirmed"]), ("not confirmed", ["Office"]))
        self.assertNotIn("changed", result)
        result = await self.call("set_away")
        self.assertEqual((result["result"], result["not_confirmed"]), ("partly done", ["Office"]))
        result = await self.call("set_lights", room="Office", light="Office ceiling", on=False)
        self.assertEqual(result["result"], "not confirmed")

    async def test_busy_api_is_asked_again_once_free(self):
        self.home.busy = 2
        self.assertEqual((await self.call("set_lights", room="Kitchen", on=True))["result"], "done")
        self.assertEqual(len(self.home.commands), 1)

    async def test_lost_answer_is_never_sent_twice(self):
        self.api.command_timeout = 0.2
        self.home.delay = 0.6
        result = await self.call("set_heating", room="Office", target=20)
        self.assertEqual((result["result"], result["before"]), ("not confirmed", {"Office": 18}))
        self.assertEqual(len(self.home.commands), 1)

    async def test_home_api_down(self):
        self.api.base = "http://127.0.0.1:9/api/home/v1"
        self.assertIn("not answering", await self.fails("get_home"))
        self.assertIn("not answering", await self.fails("set_away"))

    async def test_old_target_shows_its_age(self):
        self.home.state["heatingRooms"][3]["targetC"] = reading(18.0, 10800, False)
        self.assertEqual((await self.call("get_room", room="Office"))["heating"]["target_c"], "18, 3 h ago")


if __name__ == "__main__":
    unittest.main()
