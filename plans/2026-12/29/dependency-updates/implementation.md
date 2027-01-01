Status: Open

# Dependency updates: progress

- 2026-12-29: Updates tested in a cloud container and merged. No code change was needed. Nothing is installed on silent yet.
- 2026-12-30: Installed on silent with the owner's approval. The Influx writer has `urllib3` 2.8.1 and `requests` 2.34.2, and `pip check` found no conflict. It, `telemetry-policy` and `pc_power` were restarted at 16:52 and 16:53, stayed active and logged no errors until 17:03. Climate sensors, sockets and window contacts kept writing points, but no window was opened for the test. The 6 tests of PC control passed. The buttons and the PC were not tried.
- 2026-12-30: `pyarrow` raised to 26.0.1 for a critical alert about Brotli. The environment of the export on silent was made again with Python 3.12. The check and an export of `weather` for December into a test folder passed.
- 2027-01-01: Four more packages of the Influx writer updated on silent with the owner's approval: `certifi` 2026.11.20, `msgpack` 1.2.4, `idna` 3.22 and `python-dotenv` 1.2.5. `pip check` and the 4 unit tests passed. Only `influx_mqtt` was restarted, at 13:54, because `telemetry-policy` uses none of the four. At 14:20 it was still active without errors, and climate, socket and window sensor points kept arriving. Rollback: `venv/bin/pip install -r ~/influx-packages-before-2027-01-01.txt` in `~/raspi/py/influx`, then restart `influx_mqtt`. Delete that file together with the older copies.
- 2027-01-01: `pip` and `setuptools` in the same environment also have advisories. They are only used to install packages and were left as they are.
