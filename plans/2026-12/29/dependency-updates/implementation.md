Status: Open

# Dependency updates: progress

- 2026-12-29: Updates tested in a cloud container and merged. No code change was needed. Nothing is installed on silent yet.
- 2026-12-30: Installed on silent with the owner's approval. The Influx writer has `urllib3` 2.8.1 and `requests` 2.34.2, and `pip check` found no conflict. It, `telemetry-policy` and `pc_power` were restarted at 16:52 and 16:53, stayed active and logged no errors until 17:03. Climate sensors, sockets and window contacts kept writing points, but no window was opened for the test. The 6 tests of PC control passed. The buttons and the PC were not tried.
- 2026-12-30: `pyarrow` raised to 26.0.1 for a critical alert about Brotli. The environment of the export on silent was made again with Python 3.12. The check and an export of `weather` for December into a test folder passed.
