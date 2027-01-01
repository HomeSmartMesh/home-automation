# Home Webapp, retired on 2027-01-01

The browser page for heating and switches on port 4000. The owner retired it because web pages of the home become part of this repository. The Home App has all its controls.

- The code is in the archived repository [astro-home-control](https://github.com/MicroWebStacks/astro-home-control). Its last deployed commit is `aa21c6d`.
- On silent the service is stopped and disabled. The unit file and the built checkout `~/websites/astro-home-control` are still there, so `systemctl --user enable --now home-web` brings it back.
- It isn't in [service_health.py](../../home-api/service_health.py) any more. While a service is listed there and doesn't run, the monitor raises an urgent warning.
