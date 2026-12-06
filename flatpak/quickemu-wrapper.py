#!/usr/bin/env python3
"""Flatpak launcher for quickemu.

Adds an ``--alpine`` shortcut (and a ``quickemu-alpine`` alias) without
modifying the upstream quickemu scripts.
"""

import hashlib
import os
import re
import shutil
import socket
import sys
import urllib.request

REAL_QUICKEMU = "/app/lib/quickemu/quickemu"
SHIPPED_CONF = "/app/share/quickemu/alpine.conf"
SANDBOX_HOME = os.path.expanduser("~/.var/app/org.quickemu.Quickemu")
CONF = os.path.join(SANDBOX_HOME, "alpine.conf")
ISO = os.path.join(SANDBOX_HOME, "alpine-virt-3.25.0-x86_64.iso")
MONITOR = os.path.join(SANDBOX_HOME, "alpine-monitor.socket")


def monitor_socket():
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(3)
    sock.connect(MONITOR)
    return sock


def vm_is_running():
    try:
        monitor_socket().close()
        return True
    except OSError:
        return False


def stop_vm():
    """Hard-stop the VM through its QEMU monitor (pidfiles use sandbox PIDs)."""
    try:
        sock = monitor_socket()
        sock.sendall(b"quit\n")
        sock.close()
    except OSError as exc:
        raise SystemExit(f"ERROR! Could not stop the VM: {exc}")


def exec_quickemu(args):
    os.execv(REAL_QUICKEMU, [REAL_QUICKEMU] + args)


def conf_value(name):
    with open(CONF, encoding="utf-8") as stream:
        text = stream.read()
    match = re.search(rf'^{name}="([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit(f"ERROR! {name} not found in {CONF}")
    return match.group(1)


def download(url, path):
    print(f"Downloading {os.path.basename(path)}...", file=sys.stderr, flush=True)
    with urllib.request.urlopen(url, timeout=60) as response, open(path, "wb") as out:
        shutil.copyfileobj(response, out)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def boot_alpine(args):
    os.makedirs(SANDBOX_HOME, exist_ok=True)
    if not os.path.isfile(CONF):
        shutil.copy2(SHIPPED_CONF, CONF)

    if vm_is_running():
        if "--kill" in args:
            stop_vm()
            print("Alpine VM stopped.", file=sys.stderr, flush=True)
            raise SystemExit(0)
        raise SystemExit(
            "ERROR! The Alpine VM is already running. Stop it with:\n"
            "  flatpak run org.quickemu.Quickemu --alpine --kill"
        )

    url = conf_value("iso_url")
    expected = conf_value("iso_sha256")

    if not os.path.isfile(ISO):
        try:
            download(url, ISO)
        except OSError as exc:
            raise SystemExit(f"ERROR! Could not download the ISO: {exc}")

    actual = sha256(ISO)
    if actual != expected:
        raise SystemExit(
            f"ERROR! ISO checksum mismatch (got {actual}, expected {expected}). "
            f"Delete {ISO} and retry."
        )
    print(f"ISO verified: {actual}", file=sys.stderr, flush=True)
    # CLI overrides win over whatever the user has in an existing config.
    exec_quickemu(
        ["--vm", CONF, "--viewer", "none", "--sound-card", "none"] + args
    )


def main():
    os.environ["PATH"] = "/app/lib/extensions/bin:" + os.environ.get("PATH", "")
    argv = sys.argv
    alias = os.path.basename(argv[0]) == "quickemu-alpine"

    if alias or (len(argv) > 1 and argv[1] == "--alpine"):
        rest = argv[2:] if not alias else argv[1:]
        boot_alpine(rest)
    exec_quickemu(argv[1:])


if __name__ == "__main__":
    main()
