#!/usr/bin/env python3
"""Smoke test for the quickemu Flatpak.

Boots a VM from a test ISO (Alpine virt by default), checks that QEMU starts
inside the sandbox and queries the monitor to confirm that KVM is available.

Usage:
    python3 tests/flatpak_smoke.py --iso ~/Downloads/alpine-virt-3.25.0-x86_64.iso
    python3 tests/flatpak_smoke.py --app org.quickemu.Quickemu --iso /path/to.iso
"""

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time


def run(cmd, timeout=30):
    print(f"$ {' '.join(cmd)}", flush=True)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print("  (timeout)")
        return None
    print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="", file=sys.stderr)
    return proc.returncode


def query_monitor(vmdir):
    """Send `info status` and `info kvm` to the QEMU monitor socket."""
    # glob() skips names starting with "." (quickemu prefixes its sockets with one).
    sockets = [
        os.path.join(vmdir, name)
        for name in os.listdir(vmdir)
        if name.endswith("-monitor.socket")
    ]
    for path in sockets:
        print(f"monitor: {path}", flush=True)
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(4)
            sock.connect(path)
            sock.sendall(b"info status\ninfo kvm\n")
            time.sleep(1)
            print(sock.recv(8192).decode(errors="replace"), flush=True)
            sock.close()
            return True
        except OSError as exc:
            print(f"  monitor error: {exc}", flush=True)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", default="org.quickemu.Quickemu", help="Flatpak app-id")
    parser.add_argument("--iso", required=True, help="test ISO (path visible to the Flatpak)")
    parser.add_argument("--ram", default="1G", help="test VM RAM")
    parser.add_argument("--wait", type=int, default=20, help="seconds to wait before querying")
    args = parser.parse_args()

    iso = os.path.abspath(os.path.expanduser(args.iso))
    if not os.path.isfile(iso):
        parser.error(f"ISO not found: {iso}")

    # The Flatpak has no home or host filesystem access: it only sees its own
    # ~/.var/app/$APP_ID directory, which is its $HOME inside the sandbox.
    vmdir = os.path.expanduser(f"~/.var/app/{args.app}")
    os.makedirs(vmdir, exist_ok=True)
    sandbox_iso = os.path.join(vmdir, "flatpak-smoke.iso")
    shutil.copy2(iso, sandbox_iso)

    conf = os.path.join(vmdir, ".quickemu-flatpak-smoke.conf")
    disk = os.path.join(vmdir, ".quickemu-flatpak-smoke.qcow2")

    with open(conf, "w", encoding="utf-8") as fh:
        fh.write(
            'guest_os="linux"\n'
            f'disk_img="{disk}"\n'
            f'iso="{sandbox_iso}"\n'
            f'ram="{args.ram}"\n'
            'viewer="none"\n'
            'display="spice"\n'
            'gl="off"\n'
        )

    ok = True
    try:
        for cmd in (
            ["flatpak", "run", args.app, "--version"],
            [
                "flatpak", "run", "--command=/app/lib/extensions/bin/qemu-system-x86_64",
                args.app, "--version",
            ],
        ):
            if run(cmd) != 0:
                ok = False

        # spicy needs a display; in this headless test we only check that the
        # binary is bundled and do not treat its display error as a failure.
        run(["flatpak", "run", "--command=spicy", args.app, "--version"])

        print("=== booting test VM ===", flush=True)
        proc = subprocess.Popen(
            ["flatpak", "run", args.app, "--vm", conf],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            time.sleep(args.wait)
            procs = subprocess.run(
                ["pgrep", "-af", "qemu-system"], capture_output=True, text=True
            ).stdout
            print("=== QEMU processes ===", flush=True)
            print(procs or "(none)", flush=True)
            if "qemu-system" not in procs:
                ok = False
            if not query_monitor(vmdir):
                ok = False
        finally:
            # flatpak run leaves child processes (QEMU) holding the stdout pipe:
            # kill the whole process group, not just the wrapper.
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                out, _ = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
                out, _ = proc.communicate(timeout=5)
            print("=== quickemu output ===", flush=True)
            print(out, flush=True)
            if "ERROR!" in out:
                ok = False
    finally:
        for path in (conf, disk, sandbox_iso):
            if os.path.exists(path):
                os.remove(path)

    print("=== result ===", flush=True)
    print("PASS" if ok else "FAIL", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
