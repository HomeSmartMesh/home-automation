# Assessed security advisories

Rule of the owner, 2027-01-01. Every advisory is assessed against how the software is really used before anything is updated. Attacks and overload from the home network are out of scope, because these services are only reachable there. The focus is on code the owner publishes on GitHub. The rule for all repositories is in [WORKSPACE.md](https://github.com/VectorMind/electro-context/blob/main/WORKSPACE.md#rules).

An entry holds as long as its reason does. Assess it again when a service becomes reachable from the internet.

| Software on silent | Finding, 2027-01-01 | Result |
| --- | --- | --- |
| Zigbee2MQTT 2.14.4 | Four high advisories in `ws` 8.23.0, fixed in 8.23.4. The other findings are development tools that do not run | Accepted by the owner. The page is for the home network only and needs no login. Zigbee2MQTT stays on its normal releases, without a patch of our own |
| InfluxDB 2.7.1 | No advisory of its own found in a web search. Port 8086 is open to the home network | No action, by the rule |
| System-wide Python packages: `requests` 2.19.1, `urllib3` 1.23, `idna` 2.7, `certifi` 2020.6.20, `PyYAML` 5.4.1 | Old versions with known advisories | No action. `bathroom.py`, `heat.py` and `hue.py` do not load `requests`, `urllib3`, `idna` or `certifi`. They use `paho-mqtt` and `phue`, and `phue` talks to the Hue bridge with Python's own HTTP client |
