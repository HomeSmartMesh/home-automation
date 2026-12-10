#!/usr/bin/env python3
"""Install the stable serial names and service configuration for Silent."""

import argparse
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
RULE = Path("/etc/udev/rules.d/99-silent-radios.rules")
GUARD = Path("/etc/systemd/system/otbr-agent.service.d/10-radio-required.conf")
OTBR = Path("/etc/default/otbr-agent")
ZIGBEE = Path("/opt/zigbee2mqtt/data/configuration.yaml")
BACKUPS = Path("/var/backups")
ZIGBEE_ID = Path("/dev/serial/by-id/usb-ITead_Sonoff_Zigbee_3.0_USB_Dongle_Plus_56834eb409a1ef11a056a1a361ce3355-if00-port0")
THREAD_ID = Path("/dev/serial/by-id/usb-Nordic_Semiconductor_ASA_Thread_Co-Processor_556E4B5960F0669B-if00")
ZIGBEE_ALIAS = Path("/dev/silent-zigbee")
THREAD_ALIAS = Path("/dev/silent-thread")

SPINEL_PORT = re.compile(r"spinel\+hdlc\+uart://(?P<port>/dev/[^\s'\"?]+)")
SERIAL_BLOCK = re.compile(r"(?m)^serial:[ \t]*(?:#[^\n]*)?\n(?P<body>(?:[ \t][^\n]*\n|\n)*)")
SERIAL_PORT = re.compile(r"(?m)^[ \t]+port:[ \t]*(['\"]?)(?P<port>/dev/[^\s'\"]+)\1(?=[ \t]*(?:#|$))")


def run(*args):
    subprocess.run(args, check=True, timeout=30)


def replace_port(config, pattern, device, by_id, alias):
    matches = list(pattern.finditer(config))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one port for {alias}")
    match = matches[0]
    old_port = Path(match.group("port"))
    if old_port not in (device, by_id, alias):
        raise ValueError(f"Unexpected port for {alias}: {old_port}")
    start, end = match.span("port")
    return config[:start] + str(alias) + config[end:]


def write_file(path, content, metadata):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(content)
            pending.flush()
            if metadata:
                os.fchown(pending.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(pending.fileno(), stat.S_IMODE(metadata.st_mode) if metadata else 0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def backup_and_write(path, content, backups):
    metadata = path.stat() if path.exists() else None
    if metadata:
        saved = backups / path.name
        shutil.copy2(path, saved)
        os.chown(saved, metadata.st_uid, metadata.st_gid)
    write_file(path, content, metadata)


def restore(backups, applied):
    for path in reversed(applied):
        saved = backups / path.name
        if saved.exists():
            write_file(path, saved.read_bytes(), saved.stat())
        else:
            path.unlink(missing_ok=True)


def refresh_links(links):
    run("udevadm", "control", "--reload-rules")
    for device in links.values():
        run("udevadm", "trigger", "--action=change", "--subsystem-match=tty", f"--sysname-match={device.name}")
    run("udevadm", "settle", "--timeout=10")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate attached radios and configuration without writing")
    args = parser.parse_args()
    if not args.check and os.geteuid() != 0:
        parser.exit(1, "Run the installer with interactive sudo, or use --check.\n")
    try:
        links = {ZIGBEE_ALIAS: ZIGBEE_ID.resolve(strict=True), THREAD_ALIAS: THREAD_ID.resolve(strict=True)}
        if len(set(links.values())) != 2 or not all(p.is_char_device() for p in links.values()):
            raise ValueError("Both distinct, verified USB serial radios must be attached")
        if any(path.is_symlink() for path in (RULE, GUARD, OTBR, ZIGBEE)):
            raise ValueError("Expected regular configuration and rule files")

        otbr = replace_port(OTBR.read_text(), SPINEL_PORT, links[THREAD_ALIAS], THREAD_ID, THREAD_ALIAS)
        zigbee = ZIGBEE.read_text()
        blocks = list(SERIAL_BLOCK.finditer(zigbee))
        if len(blocks) != 1:
            raise ValueError("Expected one Zigbee2MQTT serial block")
        start, end = blocks[0].span("body")
        body = replace_port(zigbee[start:end], SERIAL_PORT, links[ZIGBEE_ALIAS], ZIGBEE_ID, ZIGBEE_ALIAS)
        desired = {RULE: (SOURCE / RULE.name).read_bytes(),
                   GUARD: (SOURCE / GUARD.name).read_bytes(), OTBR: otbr.encode(),
                   ZIGBEE: (zigbee[:start] + body + zigbee[end:]).encode()}
        changes = {path: value for path, value in desired.items() if not path.exists() or path.read_bytes() != value}
        for alias, device in links.items():
            print(f"{alias} -> {device}")
        if args.check:
            print(f"Preflight passed. Configuration files to update: {len(changes)}.")
            return

        backups = Path(tempfile.mkdtemp(prefix="silent-radios-", dir=BACKUPS)) if changes else None
        applied = []
        try:
            if RULE in changes:
                backup_and_write(RULE, changes.pop(RULE), backups)
                applied.append(RULE)
            refresh_links(links)
            if any(alias.resolve(strict=True) != device for alias, device in links.items()):
                raise ValueError("A radio alias resolved to the wrong device")
            for path, content in changes.items():
                backup_and_write(path, content, backups)
                applied.append(path)
            run("systemctl", "daemon-reload")
        except Exception:
            if backups is not None:
                restore(backups, applied)
                refresh_links(links)
                run("systemctl", "daemon-reload")
            raise
        if backups is not None:
            print(f"Previous files saved under {backups}.")
        print("Radio aliases verified. Services will use them at their next start.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Radio installation stopped: {error}\n")


if __name__ == "__main__":
    main()
