#!/usr/bin/env python3
"""Build and install the quickemu Flatpak inside a Fedora Toolbox.

The Toolbox provides flatpak-builder without touching the host system. Since
Toolbox shares $HOME, both the per-user Flatpak installation and the repo are
visible inside the container and on the host.

Examples:
    python3 build.py
    python3 build.py --bundle org.quickemu.Quickemu.flatpak
    python3 build.py --smoke ~/Downloads/alpine-virt-3.25.0-x86_64.iso
"""

import argparse
import os
import shutil
import subprocess
import sys

APP_ID = "org.quickemu.Quickemu"
MANIFEST = "org.quickemu.Quickemu.yml"
RUNTIME_VERSION = "26.08"
FLATHUB = "https://flathub.org/repo/flathub.flatpakrepo"
FLATHUB_RUNTIME_REPO = "https://dl.flathub.org/repo/flathub.flatpakrepo"
QEMU_EXTENSION = "org.virt_manager.virt_manager.Extension.Qemu"
DEFAULT_TOOLBOX = "quickemu-build"


def sh(cmd, check=True, capture=False, stdin=None):
    print(f"$ {' '.join(cmd)}", flush=True)
    proc = subprocess.run(
        cmd, check=False, text=True, capture_output=capture, input=stdin
    )
    if check and proc.returncode != 0:
        raise SystemExit(f"command failed ({proc.returncode}): {' '.join(cmd)}")
    if capture:
        return proc.stdout
    return proc.returncode


def inside(toolbox, cmd, check=True, capture=False):
    return sh(["toolbox", "run", "-c", toolbox, "--"] + cmd, check=check, capture=capture)


def ensure_toolbox(name, recreate=False):
    listing = sh(["toolbox", "list", "--containers"], check=True, capture=True)
    exists = name in listing
    if exists and recreate:
        sh(["toolbox", "rm", "-f", name])
        exists = False
    if not exists:
        # toolbox create has no -y flag: answer the image download prompt.
        sh(["toolbox", "create", "-c", name], stdin="y\n")
    else:
        print(f"Toolbox '{name}' already exists.")

    # dnf inside the Toolbox; the Toolbox user has passwordless sudo.
    installed = inside(name, ["bash", "-lc", "command -v flatpak-builder"], check=False)
    if installed != 0:
        inside(name, ["sudo", "dnf", "install", "-y", "flatpak", "flatpak-builder"])


def flatpak_target():
    """Prefer the system Flathub remote, enabling it through polkit if disabled."""
    all_remotes = (
        sh(["flatpak", "remote-list", "--system", "--show-disabled"],
           check=False, capture=True) or ""
    ).split()
    if "flathub" not in all_remotes:
        return "--user"

    enabled = (
        sh(["flatpak", "remote-list", "--system"], check=False, capture=True) or ""
    ).split()
    if "flathub" not in enabled:
        print("Enabling the system flathub remote; polkit may ask for your password.")
        # No sudo here: Flatpak triggers the GNOME polkit password dialog.
        sh(["flatpak", "remote-modify", "--system", "--enable", "flathub"])
    return "--system"


def ensure_runtime():
    target = flatpak_target()
    remotes = sh(["flatpak", "remote-list", target], check=False, capture=True) or ""
    if "flathub" not in remotes.split():
        sh(["flatpak", "remote-add", "--if-not-exists", target, "flathub", FLATHUB])

    # System installs normally need root; use non-interactive sudo when available.
    prefix = []
    if target == "--system" and sh(["sudo", "-n", "true"], check=False) == 0:
        prefix = ["sudo", "-n"]

    sh(
        prefix
        + [
            "flatpak", "install", "-y", target, "flathub",
            f"org.freedesktop.Platform/x86_64/{RUNTIME_VERSION}",
            f"org.freedesktop.Sdk/x86_64/{RUNTIME_VERSION}",
            QEMU_EXTENSION,
        ]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolbox", default=DEFAULT_TOOLBOX)
    parser.add_argument("--recreate", action="store_true", help="recreate the Toolbox")
    parser.add_argument("--bundle", metavar="PATH", help="export a single-file .flatpak")
    parser.add_argument("--smoke", metavar="ISO", help="run the smoke test with this ISO")
    parser.add_argument("--skip-build", action="store_true", help="only prepare prerequisites")
    args = parser.parse_args()

    root = os.path.dirname(os.path.abspath(__file__))
    manifest = os.path.join(root, MANIFEST)
    build_dir = os.path.join(root, "build-flatpak")

    if not os.path.isfile(manifest):
        parser.error(f"manifest not found: {manifest}")
    if shutil.which("toolbox") is None:
        parser.error("toolbox is not installed on the host")

    ensure_toolbox(args.toolbox, args.recreate)
    ensure_runtime()

    if not args.skip_build:
        inside(
            args.toolbox,
            [
                "flatpak-builder", "--force-clean", "--user", "--install",
                "--disable-rofiles-fuse", "--install-deps-from=flathub",
                build_dir, manifest,
            ],
        )

    print("=== permissions ===", flush=True)
    sh(["flatpak", "info", "--show-permissions", APP_ID], check=False)

    if args.bundle:
        repo = os.path.expanduser("~/.local/share/flatpak/repo")
        bundle = os.path.abspath(os.path.expanduser(args.bundle))
        sh(
            [
                "flatpak", "build-bundle", repo, bundle, APP_ID, "master",
                "--runtime-repo", FLATHUB_RUNTIME_REPO,
            ]
        )
        print(f"Bundle: {bundle}", flush=True)

    if args.smoke:
        smoke = os.path.join(root, "tests", "flatpak_smoke.py")
        sh([sys.executable, smoke, "--iso", os.path.abspath(os.path.expanduser(args.smoke))])

    print("Done.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
