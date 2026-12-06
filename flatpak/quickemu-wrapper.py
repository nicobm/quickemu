#!/usr/bin/env python3
"""Flatpak launcher for quickemu.

Adds an ``--alpine`` shortcut (and a ``quickemu-alpine`` alias) without
modifying the upstream quickemu scripts. ``--alpine --console`` also attaches
an interactive serial console to the running VM.
"""

import hashlib
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import termios
import time
import tty
import urllib.request

REAL_QUICKEMU = "/app/lib/quickemu/quickemu"
SHIPPED_CONF = "/app/share/quickemu/alpine.conf"
SANDBOX_HOME = os.path.expanduser("~/.var/app/org.quickemu.Quickemu")
CONF = os.path.join(SANDBOX_HOME, "alpine.conf")
ISO = os.path.join(SANDBOX_HOME, "alpine-virt-3.25.0-x86_64.iso")
BOOT_DIR = os.path.join(SANDBOX_HOME, "alpine-boot")
VMLINUZ = os.path.join(BOOT_DIR, "boot/vmlinuz-virt")
INITRAMFS = os.path.join(BOOT_DIR, "boot/initramfs-virt")
MONITOR = os.path.join(SANDBOX_HOME, "alpine-monitor.socket")
SERIAL = os.path.join(SANDBOX_HOME, "alpine-serial.socket")
LOG = os.path.join(SANDBOX_HOME, "alpine-qemu.log")


def exec_quickemu(args):
    os.execv(REAL_QUICKEMU, [REAL_QUICKEMU] + args)


def conf_value(name, path=CONF):
    with open(path, encoding="utf-8") as stream:
        text = stream.read()
    match = re.search(rf'^{name}="([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit(f"ERROR! {name} not found in {CONF}")
    return match.group(1)


def socket_connect(path, timeout=3):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect(path)
    return sock


def vm_is_running():
    try:
        socket_connect(MONITOR).close()
        return True
    except OSError:
        return False


def stop_vm():
    """Hard-stop the VM through its QEMU monitor (pidfiles use sandbox PIDs)."""
    try:
        sock = socket_connect(MONITOR)
        sock.sendall(b"quit\n")
        sock.close()
    except OSError as exc:
        raise SystemExit(f"ERROR! Could not stop the VM: {exc}")


def remove_vm_files():
    """Delete the disk and EFI vars so the next boot starts from scratch."""
    for path in (
        os.path.join(SANDBOX_HOME, "alpine.qcow2"),
        os.path.join(SANDBOX_HOME, "OVMF_VARS.fd"),
    ):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    print("VM disk and EFI variables removed (--rm).", file=sys.stderr, flush=True)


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


def prepare_console_config(ram=None, disc=None, no_network=False, ssh=True):
    """Boot the ISO kernel directly with console=ttyS0 so the serial socket
    provides a login prompt instead of an empty VGA console."""
    if not (os.path.isfile(VMLINUZ) and os.path.isfile(INITRAMFS)):
        os.makedirs(BOOT_DIR, exist_ok=True)
        print("Extracting Alpine kernel and initramfs from the ISO...",
              file=sys.stderr, flush=True)
        subprocess.run(
            ["bsdtar", "-xf", ISO, "-C", BOOT_DIR,
             "boot/vmlinuz-virt", "boot/initramfs-virt"],
            check=True,
        )
    with open(CONF, "w", encoding="utf-8") as stream:
        stream.write(
            'guest_os="linux"\n'
            f'disk_img="{os.path.join(SANDBOX_HOME, "alpine.qcow2")}"\n'
            f'iso="{ISO}"\n'
            f'ram="{ram or "1G"}"\n'
            + (f'disk_size="{disc}"\n' if disc else "")
            + ('network="none"\n' if no_network else "")
            # quickemu always auto-picks an SSH port; neutralizing get_port
            # leaves ssh_port empty so no hostfwd rule is added to QEMU.
            + ('' if ssh else 'get_port() { :; }\nssh_port=""\n')
            + 'viewer="none"\n'
            'display="spice"\n'
            'gl="off"\n'
            'sound_card="none"\n'
            f'extra_args="-kernel {VMLINUZ} -initrd {INITRAMFS} '
            '-append console=ttyS0"\n'
        )


def size_value(value):
    """Normalize a size and reject anything that could inject shell code into
    the config, which quickemu sources as a shell script."""
    if not re.fullmatch(r"\d+[KMGT]?", value, re.IGNORECASE):
        raise SystemExit(f"ERROR! Invalid size: {value} (use e.g. 5, 5G, 512M)")
    return value + "G" if value[-1].isdigit() else value.upper()


def print_connection_info(
    persistent=True, ram=None, disc=None, no_network=False, ssh=True
):
    print("=== Alpine VM ready ===", file=sys.stderr, flush=True)
    print("  Console: attached below (Ctrl+C to detach).", file=sys.stderr, flush=True)
    if no_network:
        print("  Network: none (--no-network).", file=sys.stderr, flush=True)
    if not ssh:
        print("  SSH:     disabled (--no-ssh).", file=sys.stderr, flush=True)
    elif not no_network:
        print(
            "  SSH:     ssh <user>@localhost -p 22220 "
            "(requires sshd enabled in the guest).",
            file=sys.stderr, flush=True,
        )
    print(f"  RAM:     {ram or '1G'}", file=sys.stderr, flush=True)
    print(
        f"  Disk:    {os.path.join(SANDBOX_HOME, 'alpine.qcow2')}"
        + (f" ({disc})" if disc else ""),
        file=sys.stderr, flush=True,
    )
    print(
        "  Mode:    " + ("persistent" if persistent else "disposable (--rm)"),
        file=sys.stderr, flush=True,
    )


def attach_console():
    """Relay the terminal to the QEMU serial socket until Ctrl+C."""
    for _ in range(30):
        try:
            sock = socket_connect(SERIAL)
            break
        except OSError:
            time.sleep(1)
    else:
        raise SystemExit("ERROR! Serial console did not become available.")

    # On a fresh boot the kernel output arrives immediately, so no wake-up is
    # needed. On a reattach to an already booted VM the socket is silent and
    # getty will not redraw the prompt until it receives input: send a single
    # newline only in that case (sending it always caused a flood of blanks).
    ready, _, _ = select.select([sock.fileno()], [], [], 0.6)
    if not ready:
        sock.sendall(b"\n")

    stdin = sys.stdin.fileno()
    if not os.isatty(stdin):
        # No TTY (e.g. CI or a pipe): just stream the boot output for a while.
        deadline = time.time() + 25
        while time.time() < deadline:
            readable, _, _ = select.select([sock.fileno()], [], [], 1)
            for _fd in readable:
                data = sock.recv(4096)
                if not data:
                    sock.close()
                    return
                os.write(1, data)
        sock.close()
        return

    saved = termios.tcgetattr(stdin)
    print("Connected to Alpine serial console (Ctrl+C to detach).",
          file=sys.stderr, flush=True)
    try:
        # cbreak keeps ISIG: Ctrl+C detaches instead of going to the guest,
        # while typed characters are still delivered immediately.
        tty.setcbreak(stdin)
        while True:
            readable, _, _ = select.select([stdin, sock.fileno()], [], [])
            for fd in readable:
                if fd == stdin:
                    data = os.read(fd, 4096)
                    if not data:
                        return
                    sock.sendall(data)
                else:
                    data = sock.recv(4096)
                    if not data:
                        return
                    os.write(1, data)
    except (KeyboardInterrupt, OSError):
        pass
    finally:
        termios.tcsetattr(stdin, termios.TCSADRAIN, saved)
        sock.close()


def boot_alpine(
    args, console=True, rm=False, ram=None, disc=None, no_network=False, ssh=True
):
    os.makedirs(SANDBOX_HOME, exist_ok=True)
    if not os.path.isfile(CONF):
        shutil.copy2(SHIPPED_CONF, CONF)

    if vm_is_running():
        if "--kill" in args:
            stop_vm()
            print("Alpine VM stopped.", file=sys.stderr, flush=True)
            if rm:
                remove_vm_files()
            raise SystemExit(0)
        print_connection_info(
            persistent=not rm, ram=ram, disc=disc, no_network=no_network, ssh=ssh
        )
        attach_console()
        if rm:
            stop_vm()
            remove_vm_files()
        return

    url = conf_value("iso_url", SHIPPED_CONF)
    expected = conf_value("iso_sha256", SHIPPED_CONF)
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
    if disc and os.path.exists(os.path.join(SANDBOX_HOME, "alpine.qcow2")):
        print(
            "WARNING! --disc only applies when the disk is created; "
            "use --rm to start with a fresh disk.",
            file=sys.stderr, flush=True,
        )

    if console:
        prepare_console_config(ram, disc, no_network, ssh)
        with open(LOG, "wb") as log:
            subprocess.Popen(
                [REAL_QUICKEMU, "--vm", CONF, "--viewer", "none",
                 "--sound-card", "none"],
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
        print_connection_info(
            persistent=not rm, ram=ram, disc=disc, no_network=no_network, ssh=ssh
        )
        attach_console()
        if rm:
            stop_vm()
            remove_vm_files()
        return

    # CLI overrides win over whatever the user has in an existing config.
    exec_quickemu(
        ["--vm", CONF, "--viewer", "none", "--sound-card", "none"] + args
    )


def main():
    os.environ["PATH"] = "/app/lib/extensions/bin:" + os.environ.get("PATH", "")
    argv = sys.argv
    alias = os.path.basename(argv[0]) == "quickemu-alpine"
    args = argv[2:] if not alias else argv[1:]

    if alias or (len(argv) > 1 and argv[1] == "--alpine"):
        # --attach / --console are accepted as explicit aliases; attaching is
        # the default behaviour of --alpine.
        rm = "--rm" in args
        no_network = "--no-network" in args
        ssh = not any(a in ("--no-ssh", "-no-ssh") for a in args)
        ram = disc = None
        rest = []
        index = 0
        while index < len(args):
            flag = args[index]
            if flag in (
                "-m", "--memory", "-memory", "--ram", "-ram",
                "--disc", "-disc", "--disk", "-disk", "--d", "-d",
            ):
                if index + 1 >= len(args):
                    raise SystemExit(f"ERROR! {flag} needs a size (e.g. 5G)")
                value = size_value(args[index + 1])
                if flag in ("-m", "--memory", "-memory", "--ram", "-ram"):
                    ram = value
                else:
                    disc = value
                index += 2
                continue
            if flag not in (
                "--attach", "--console", "--rm", "--no-network",
                "--ssh", "-ssh", "--no-ssh", "-no-ssh",
            ):
                rest.append(flag)
            index += 1
        boot_alpine(
            rest, rm=rm, ram=ram, disc=disc,
            no_network=no_network, ssh=ssh,
        )
        return
    exec_quickemu(argv[1:])


if __name__ == "__main__":
    main()
