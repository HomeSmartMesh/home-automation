import datetime, hashlib, os, pathlib, sqlite3, sys, tempfile, zipfile

os.umask(0o077)
home = pathlib.Path.home()
day = datetime.date.today().isoformat()
out_dir = home / "backups" / "secrets"
out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
out = out_dir / f"silent-secrets-{day}.zip"
if out.exists():
    sys.exit(f"{out} exists already, nothing written")

# (group, meaning, paths). Paths are relative to the home folder unless absolute.
GROUPS = [
    ("Home App signing key. Updates install only with this key", [".android/debug.keystore"]),
    ("Certificate authority of the gateway. The app and browsers trust it", [".local/share/home-console-ingress/caddy"]),
    ("Home API: configuration, Caddyfile, Influx read token", [
        ".config/home-automation-api/Caddyfile", ".config/home-automation-api/environment",
        ".config/home-automation-api/influx-read-token", ".config/home-automation-api/config.json",
        ".config/home-automation-api/zigbee-parents.json", ".config/home-automation-api/zigbee-contacts.json",
        ".config/home-automation-api/zigbee-fields.json"]),
    ("Home API database: approved phones, battery replacements, presets, commands, warnings", [".config/home-automation-api/state.db"]),
    ("Firebase: key for sending, and the file for app builds", [
        ".config/home-automation-api/firebase-key.json", "android/home-console/android/app/google-services.json"]),
    ("Agent service: keys, chats", [".config/agent-runner", ".local/state/agent-runner/agents.db"]),
    ("Google Drive access of rclone", [".config/rclone/rclone.conf"]),
    ("Blink sign-in", [".config/blink"]),
    ("Hue bridge user", [".python_hue"]),
    ("Influx tokens of the collector and tools", ["raspi/.env", "raspi/py/influx/.env"]),
    ("Website and photo page settings, Google sign-in of the photo page", [
        "websites/astro-home-control/.env",
        "dev/HomeSmartMesh/homesmartmesh.github.io/tools/photos/.env",
        "dev/HomeSmartMesh/homesmartmesh.github.io/tools/photos/work/.google.json"]),
    ("SSH keys of silent", [".ssh"]),
    ("Telegraf configuration, holds an Influx token", ["/etc/telegraf/telegraf.conf"]),
]
DATABASES = {".config/home-automation-api/state.db", ".local/state/agent-runner/agents.db"}

def sha(data):
    return hashlib.sha256(data).hexdigest()

readme = [f"Secrets of silent, copied on {day}.", "",
          "home/ is the home folder of the user on silent, etc/ is /etc.",
          "Restore: copy each file back to the same place with the same rights (secret files 600),",
          "then restart its service. Databases: stop the service first and delete old -wal and -shm files.",
          "The Zigbee network is in its own zip, zigbee2mqtt-silent-<date>.zip.", ""]
checks, missing = [], []
with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as z:
    for meaning, paths in GROUPS:
        readme.append(meaning + ":")
        for p in paths:
            src = pathlib.Path(p) if p.startswith("/") else home / p
            if not src.exists():
                missing.append(p); continue
            files = sorted(f for f in src.rglob("*") if f.is_file()) if src.is_dir() else [src]
            for f in files:
                name = f"home/{f.relative_to(home)}" if f.is_relative_to(home) else str(f).lstrip("/")
                real = f
                if p in DATABASES:
                    real = pathlib.Path(tmp) / f.name
                    a = sqlite3.connect(f"file:{f}?mode=ro", uri=True); b = sqlite3.connect(real)
                    a.backup(b); b.execute("pragma journal_mode=delete")
                    assert b.execute("pragma integrity_check").fetchone()[0] == "ok"
                    a.close(); b.close()
                z.write(real, name)
                checks.append((name, sha(real.read_bytes())))
                readme.append(f"  {name}")
        readme.append("")
    z.writestr("README.txt", "\n".join(readme))

with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
    bad = [n for n, h in checks if sha(z.read(n)) != h]
print("\n".join(readme))
print("files:", len(checks), "different after reading back:", bad, "missing:", missing)
print(out, out.stat().st_size, oct(out.stat().st_mode & 0o777), sha(out.read_bytes()))
