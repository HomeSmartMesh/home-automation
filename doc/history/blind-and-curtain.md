# Bedroom blind and curtain light

2020 to 2022. Not running. The blind is no longer in use, as the owner said on 2027-01-01.

## Blind

Two buttons moved an IKEA blind over Zigbee2MQTT.

| Topic | Use |
| --- | --- |
| `lzig/roll button 1`, `lzig/roll button 2` | Buttons. `click` is `on`, `open` or `brightness_up` for up, `off`, `close` or `brightness_down` for down, `release` or `brightness_stop` for stop |
| `lzig/bedroom window` | `contact` is `true` when the window is closed |
| `lzig/bedroom roll/set` | `open`, `close`, `stop`, or `{"position": 50}` |

**The rule worth keeping:** with an open window the blind did not follow the button. It went to position 97, waited one second and opened again, as a sign that the window is open.

A rotary knob, `lzig/volume white`, was also tried. Each `rotate_left` or `rotate_right` changed the target by 5, and `rotate_stop` sent it. It was not in use at the end.

In Home Assistant the same blind was an MQTT `cover` with `position_topic` `lzig/bedroom roll`.

Code: [`js/window_roll`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/js/window_roll)

## Curtain light

A single click on `lzig/office button` faded a LIFX light strip on in 1 s, or off in 2 s. It used Node.js with `node-lifx-lan`, which needs the MAC and IP address of the light and works without the LIFX cloud. Colours for a LIFX tile of 64 pixels could be sent with `tileSetTileState64`.

Code: [`archive/lifx`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/lifx)
