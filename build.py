#!/usr/bin/env python3
"""Build and install the quickemu Flatpak using a Fedora Toolbox.

The Toolbox only provides flatpak-builder. Runtimes are installed from the
system Flathub remote (enabled with pkexec through GNOME's polkit agent when
needed). The build is exported to a local repo and installed from a stable,
disabled remote named ``quickemu-local``, so no ``*-origin`` remote is left
behind.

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
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_ID = "org.quickemu.Quickemu"
MANIFEST = "org.quickemu.Quickemu.yml"
LOCAL_REMOTE = "quickemu-local"
FLATHUB = "flathub"
FLATHUB_URL = "https://flathub.org/repo/flathub.flatpakrepo"
FLATHUB_RUNTIME_REPO = "https://dl.flathub.org/repo/flathub.flatpakrepo"
RUNTIME_VERSION = "26.08"
RUNTIME = f"org.freedesktop.Platform/x86_64/{RUNTIME_VERSION}"
SDK = f"org.freedesktop.Sdk/x86_64/{RUNTIME_VERSION}"
QEMU_EXTENSION = "org.virt_manager.virt_manager.Extension.Qemu"
DEFAULT_TOOLBOX = "quickemu-build"


def output(cmd):
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return proc.stdout if proc.returncode == 0 else ""


def run(cmd, check=False, stdin=None):
    print(f"$ {' '.join(str(c) for c in cmd)}", flush=True)
    proc = subprocess.run(cmd, check=False, text=True, input=stdin)
    if check and proc.returncode != 0:
        raise SystemExit(f"command failed ({proc.returncode})")
    return proc.returncode


def in_toolbox():
    return Path("/run/.toolboxenv").exists()


def on_host(args):
    """Run on the real host from Toolbx so polkit uses the GNOME dialog."""
    if in_toolbox() and shutil.which("flatpak-spawn"):
        return ["flatpak-spawn", "--host"] + args
    return args


def remote_state(scope, name):
    """'enabled', 'disabled' or 'missing' for a remote, including disabled ones."""
    for extra in (["--show-disabled"], []):
        proc = subprocess.run(
            ["flatpak", "remotes", scope] + extra + ["--columns=name,options"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
        if proc.returncode != 0:
            continue
        for line in proc.stdout.splitlines():
            fields = line.split("\t")
            if fields and fields[0] == name:
                options = fields[1].split(",") if len(fields) > 1 else []
                return "disabled" if "disabled" in options else "enabled"
        return "missing"
    return "missing"


def ensure_flathub_system():
    state = remote_state("--system", FLATHUB)
    if state == "enabled":
        return True
    if not shutil.which("pkexec"):
        print("error: pkexec is not available; cannot change the system remote.", file=sys.stderr)
        return False
    if state == "disabled":
        print("Enabling the system flathub remote (GNOME will ask for the password).")
        command = ["flatpak", "remote-modify", "--system", "--enable", FLATHUB]
    else:
        print("Adding the system flathub remote (GNOME will ask for the password).")
        command = ["flatpak", "remote-add", "--system", "--if-not-exists", FLATHUB, FLATHUB_URL]
    if run(on_host(["pkexec"] + command)) != 0:
        return False
    return remote_state("--system", FLATHUB) == "enabled"


def ref_installed(ref, scope=None):
    command = ["flatpak", "info"]
    if scope:
        command.append(scope)
    command.append(ref)
    return subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def install_ref(ref):
    """Install runtimes from the system Flathub remote."""
    if ref_installed(ref, "--system"):
        return True
    if not ensure_flathub_system():
        return False
    print(f"Installing {ref} from flathub (system)...")
    run(["flatpak", "install", "-y", "--system", FLATHUB, ref])
    return ref_installed(ref, "--system")


def toolbox_has_container(name):
    return name in output(["toolbox", "list", "--containers"]).split()


def ensure_toolbox(name, recreate=False):
    if recreate and toolbox_has_container(name):
        run(["toolbox", "rm", "-f", name])
    if not toolbox_has_container(name):
        # --assumeyes answers the Fedora image download prompt.
        run(["toolbox", "--assumeyes", "create", "--container", name], check=True)
    if subprocess.run(
        ["toolbox", "run", "-c", name, "--", "bash", "-lc", "command -v flatpak-builder"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ).returncode != 0:
        run(["toolbox", "run", "-c", name, "--", "sudo", "dnf", "install", "-y",
             "flatpak", "flatpak-builder"], check=True)


def inside(name, cmd, check=False):
    return run(["toolbox", "run", "-c", name, "--"] + cmd, check=check)


def install_local(repo_uri):
    """Install from a stable local remote, then leave it disabled."""
    # Recreate the remote instead of using --enumerate: that flag is not
    # available on older Flatpak versions. A fresh remote enumerates by default.
    if remote_state("--user", LOCAL_REMOTE) != "missing":
        run(["flatpak", "remote-delete", "--user", "--force", LOCAL_REMOTE])
    run(["flatpak", "remote-add", "--user", "--no-gpg-verify",
         "--no-use-for-deps", LOCAL_REMOTE, repo_uri], check=True)

    refs = [
        line for line in output(["flatpak", "remote-ls", "--user", "--all",
                                 "--columns=ref", LOCAL_REMOTE]).splitlines()
        if line.startswith(APP_ID + "/") or line.startswith("app/" + APP_ID + "/")
    ]
    if not refs:
        raise SystemExit(f"{LOCAL_REMOTE} does not provide {APP_ID}")

    # --reinstall looks up the origin recorded on the installed app (which may
    # be an old flathub/*-origin remote). Remove the old install first instead.
    subprocess.run(
        ["flatpak", "uninstall", "--user", "--noninteractive", APP_ID],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    # Runtimes are already installed system-wide and Flatpak finds them at
    # runtime; --no-deps stops install from looking for a flathub remote in
    # the user installation.
    run(["flatpak", "install", "--user", "--noninteractive", "--no-deps",
         LOCAL_REMOTE] + refs, check=True)
    run(["flatpak", "remote-modify", "--user", "--disable", LOCAL_REMOTE])

    # Remove stale flatpak-builder origin remotes left by earlier builds.
    for remote in output(["flatpak", "remotes", "--user", "--show-disabled",
                          "--columns=name"]).splitlines():
        if remote == FLATHUB or not remote.endswith("-origin"):
            continue
        if remote in output(["flatpak", "list", "--user", "--all", "--columns=origin"]).splitlines():
            continue
        run(["flatpak", "remote-delete", "--user", "--force", "--noninteractive", remote])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolbox", default=DEFAULT_TOOLBOX)
    parser.add_argument("--recreate", action="store_true", help="recreate the Toolbox")
    parser.add_argument("--bundle", metavar="PATH", help="export a single-file .flatpak")
    parser.add_argument("--smoke", metavar="ISO", help="run the smoke test with this ISO")
    parser.add_argument("--skip-build", action="store_true", help="only prepare prerequisites")
    args = parser.parse_args()

    manifest = ROOT / MANIFEST
    if not manifest.is_file():
        parser.error(f"manifest not found: {manifest}")
    if not shutil.which("toolbox"):
        parser.error("toolbox is not installed on the host")

    ensure_toolbox(args.toolbox, args.recreate)

    for ref in (RUNTIME, SDK, QEMU_EXTENSION):
        if not install_ref(ref):
            raise SystemExit(f"could not install {ref} from the system Flathub remote")

    if not args.skip_build:
        repo = ROOT / "repo"
        build_dir = ROOT / "build-flatpak"
        inside(args.toolbox, [
            "flatpak-builder", "--user", "--force-clean", "--disable-rofiles-fuse",
            "--repo=" + str(repo),
            str(build_dir), str(manifest),
        ], check=True)
        install_local(repo.as_uri())

    print("=== permissions ===", flush=True)
    run(["flatpak", "info", "--show-permissions", APP_ID])

    if args.bundle:
        bundle = Path(args.bundle).expanduser().resolve()
        run(["flatpak", "build-bundle", str(ROOT / "repo"), str(bundle), APP_ID, "master",
             "--runtime-repo", FLATHUB_RUNTIME_REPO], check=True)
        print(f"Bundle: {bundle}")

    if args.smoke:
        smoke = ROOT / "tests" / "flatpak_smoke.py"
        run([sys.executable, str(smoke), "--iso", str(Path(args.smoke).expanduser().resolve())])

    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
