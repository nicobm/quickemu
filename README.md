# nicobm/quickemu — Flatpak build

This fork adds a reproducible, terminal-only Flatpak build of quickemu. It does
not modify quickemu itself: the upstream `4.9.10` code is used as-is, wrapped
only by a launcher that puts the QEMU extension on `PATH`.

## Index

1. [Quick start](#1-quick-start)
2. [How to run a VM](#2-how-to-run-a-vm)
3. [What is included](#3-what-is-included)
4. [Dependencies](#4-dependencies)
5. [The build script](#5-the-build-script)
6. [Permissions and security](#6-permissions-and-security)
7. [Smoke test](#7-smoke-test)
8. [Troubleshooting](#8-troubleshooting)
9. [Upstream README](#9-upstream-readme)

## 1. Quick start

Requirements: `flatpak`, `toolbox` and a Fedora-based host (the script installs
`flatpak-builder` inside a Toolbx container). Building needs no root: system
changes are requested through GNOME's polkit dialog.

```shell
python3 build.py
flatpak run org.quickemu.Quickemu --version
# 4.9.10, using qemu 11.0.1
```

To boot the bundled Alpine example in one command:

```shell
flatpak run --command=quickemu-alpine org.quickemu.Quickemu
# equivalent to:
flatpak run org.quickemu.Quickemu --alpine
```

The entry point copies `alpine.conf` into the sandbox home, downloads and
verifies the ISO if needed, and starts the VM. It is a wrapper around the
unmodified quickemu script, so no upstream code is patched.

`--alpine` starts the VM and attaches the terminal to its serial console in
one step, so you land directly at `localhost login:` (no SPICE client needed):

```shell
flatpak run org.quickemu.Quickemu --alpine
# --attach (and --console) are accepted as explicit aliases
# log in as root (no password); Ctrl+C detaches, the VM keeps running
flatpak run org.quickemu.Quickemu --alpine --kill
```

On a fresh start the wrapper extracts the kernel and initramfs from the
verified ISO and boots them with `console=ttyS0`. If the VM is already
running, `--alpine` simply reattaches to it.

The VM is persistent by default: `alpine.qcow2` and the EFI variables survive
restarts. Add `--rm` for a disposable VM:

```shell
flatpak run org.quickemu.Quickemu --alpine --rm
```

When you detach (Ctrl+C) or use `--alpine --rm --kill`, the wrapper stops the
VM and deletes its disk and EFI variables, so the next start is fresh — the
equivalent of `podman run --rm`.

VM sizing and networking accept podman-like flags:

```shell
flatpak run org.quickemu.Quickemu --alpine -m 5G --disc 60 --no-network
```

- RAM accepts `-m`, `--memory`, `-memory`, `--ram` and `-ram`.
- Disk accepts `-d`, `--d`, `-disc`, `--disc`, `-disk` and `--disk`. Podman
  has no `--disc`; this maps to quickemu's `disk_size` and needs `--rm` to
  take effect on an existing VM.
- A bare number means GiB (`-m 4` → `4G`, `-d 60` → `60G`).
- `--no-network` boots with `network="none"` (podman's equivalent of
  `--network none`).
- SSH forwarding is enabled by default; `--no-ssh` / `-no-ssh` disables it
  (with `--ssh` / `-ssh` as the explicit aliases to turn it back on).

Optional build modes:

```shell
python3 build.py --bundle org.quickemu.Quickemu.flatpak   # single-file bundle
python3 build.py --smoke ~/Downloads/alpine-virt-3.25.0-x86_64.iso
python3 build.py --recreate                              # recreate the Toolbox
python3 build.py --skip-build                            # prerequisites only
```

## 2. How to run a VM

quickemu is a CLI tool. Running it without arguments prints the help banner; it
has no interactive ISO picker.

Create a VM with `quickget` (runs inside the Flatpak, so everything is stored
in its own sandbox home):

```shell
flatpak run --command=quickget org.quickemu.Quickemu alpine 3.25
```

Then edit the generated `.conf` in `~/.var/app/org.quickemu.Quickemu/` and add:

```shell
viewer="none"
```

Finally boot it:

```shell
flatpak run org.quickemu.Quickemu \
  --vm ~/.var/app/org.quickemu.Quickemu/alpine-3.25.conf
```

`--viewer none` can also be passed on the command line instead of editing the
config. The SPICE GTK viewer is deliberately not bundled, so this is a
headless build: use the serial console or SSH (`-p 22220` by default).

A ready-made `alpine.conf` is included in the repo and installed at
`/app/share/quickemu/alpine.conf`. It points at the official Alpine 3.25 virt
ISO and records its SHA256 so a manual download can be verified:

```shell
iso_url="https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64/alpine-virt-3.25.0-x86_64.iso"
iso_sha256="185c413aa9120a3a44caa6a63f8591fd4780f20a551fd3f9a7c96851f3c83360"
```

Copy the config and the ISO into the Flatpak home, verify the download, then
boot it:

```shell
iso_dir="$HOME/.var/app/org.quickemu.Quickemu"
mkdir -p "$iso_dir"
curl -fL -o "$iso_dir/alpine-virt-3.25.0-x86_64.iso" "$iso_url"
(cd "$iso_dir" && echo "$iso_sha256  alpine-virt-3.25.0-x86_64.iso" | sha256sum -c -)
flatpak run --command=sh org.quickemu.Quickemu -c 'cp /app/share/quickemu/alpine.conf $HOME/.var/app/org.quickemu.Quickemu/'
flatpak run org.quickemu.Quickemu --vm "$iso_dir/alpine.conf"
```

The config itself uses `$HOME` paths, so the same file also works outside the
Flatpak.

VM disks, EFI variables, logs and sockets all live inside
`~/.var/app/org.quickemu.Quickemu/` because the Flatpak has no host filesystem
access.

## 3. What is included

| File | Purpose |
| --- | --- |
| `org.quickemu.Quickemu.yml` | Flatpak manifest: one module (`quickemu`), desktop file, metainfo and icon |
| `org.quickemu.Quickemu.desktop` | Desktop entry (`Exec=quickemu`) |
| `org.quickemu.Quickemu.metainfo.xml` | AppStream metadata |
| `build.py` | Build helper: Toolbox, flatpak-builder, remote management, optional bundle and smoke test |
| `tests/flatpak_smoke.py` | Headless boot test through the QEMU monitor |
| `flatpak/quickemu-wrapper.py` | Launcher adding `--alpine` and the `quickemu-alpine` entry point |
| `alpine.conf` | Ready-to-use Alpine 3.25 VM config with ISO URL and SHA256 |
| `.gitignore` | Ignores local Flatpak build output; allows `alpine.conf` and the metainfo |
| `README.md` | This fork guide; upstream README is kept below the separator |

Files that belong to this fork (everything else in the tree is upstream):

- `.gitignore`
- `README.md`
- `alpine.conf`
- `build.py`
- `org.quickemu.Quickemu.desktop`
- `org.quickemu.Quickemu.metainfo.xml`
- `org.quickemu.Quickemu.yml`
- `tests/flatpak_smoke.py`
- `flatpak/quickemu-wrapper.py`

Not bundled on purpose: QEMU, UEFI firmware, the SPICE GTK viewer (`spicy`),
phodav/WebDAV and their build dependencies. QEMU and firmware come from a
Flathub extension; the viewer is not needed for terminal use.

## 4. Dependencies

**Runtime (inside the Flatpak)**

- `org.freedesktop.Platform//26.08` and `org.freedesktop.Sdk//26.08` from
  Flathub — installed from the **system** remote by `build.py`.
- `org.virt_manager.virt_manager.Extension.Qemu` (QEMU 11.0.1) from Flathub.
  The manifest declares its extension point, so Flatpak mounts it at
  `/app/lib/extensions`. A three-line wrapper prepends `/app/lib/extensions/bin`
  to `PATH`; this is how `command -v qemu-system-x86_64` works without patching
  quickemu. The extension also provides the OVMF/AAVMF firmware.
- The bundled quickemu scripts are the unmodified upstream `4.9.10` tag.

**Host (build time)**

- `flatpak`, `toolbox` and `pkexec`.
- `flatpak-builder` is installed with `dnf` inside the Toolbx container.
- `sudo` is not required on the host: system Flathub changes go through
  `pkexec`, which shows the GNOME password dialog.

## 5. The build script

`build.py` reproduces the same pattern used in the `senjin-recomp` project:

1. Creates/uses the Toolbx container `quickemu-build`, answering the image
   download prompt automatically (`toolbox --assumeyes create`).
2. Installs `flatpak` and `flatpak-builder` inside it with `dnf`.
3. Makes sure the **system** `flathub` remote exists and is enabled (using
   `pkexec` through `flatpak-spawn --host` when running inside Toolbx).
4. Installs the platform, SDK and QEMU extension from that system remote.
5. Builds with `flatpak-builder --disable-rofiles-fuse --repo=repo/ ...`.
6. Adds a user remote named `quickemu-local` pointing at the local `repo/`,
   installs the app with `--no-deps` (runtimes are already system-installed),
   then **disables** the remote so it does not appear in `flatpak remotes`.
7. Removes stale `*-origin` remotes left by earlier builds.

Local build output (`repo/`, `build-flatpak/`, `.flatpak-builder/`, etc.) is
gitignored and never committed.

## 6. Permissions and security

The Flatpak requests only two permissions:

- `--share=network` — needed by `quickget` and for user-mode VM networking.
  Note that Flatpak's network permission also exposes abstract Unix sockets
  from the host; this is a Flatpak limitation.
- `--device=kvm` — the narrowest device permission that grants `/dev/kvm`.

There is no host/home filesystem access, no PulseAudio, no X11/Wayland and no
D-Bus access. VM files are confined to the app's sandbox home, and the 9P
shared folder points there too, not to the real home directory.

Other notes:

- `quickemu-local` uses `--no-gpg-verify`, which is normal for a local OSTree
  repo owned by the user.
- QEMU comes from the Flathub-maintained extension, not from an unofficial
  binary.
- Use official guest images: as with any virtualizer, a malicious guest could
  exploit a QEMU bug. The sandbox limits the blast radius but does not remove
  the risk.

License: the fork's code stays MIT, as upstream. Bundled components keep their
own licenses (QEMU GPL-2.0+, SPICE LGPL-2.1+, EDK2 BSD-2-Clause-Patent).

## 7. Smoke test

```shell
python3 tests/flatpak_smoke.py --iso ~/Downloads/alpine-virt-3.25.0-x86_64.iso
```

It copies the ISO into the sandbox home, starts a VM with `viewer="none"`,
`display="spice"` and `gl="off"`, checks that the QEMU process is alive, queries
the monitor with `info status` / `info kvm`, and prints `PASS` or `FAIL`. A
successful run reports `VM status: running` with QEMU 11.0.1.

## 8. Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `spicy is not installed` | The viewer is not bundled; add `viewer="none"` to the config or pass `--viewer none` |
| `Remote "flathub" not found` during install | Handled: the app is installed with `--no-deps`; runtimes come from the system remote |
| `Failure spawning rofiles-fuse` | Handled: `flatpak-builder` runs with `--disable-rofiles-fuse` |
| No `/dev/kvm` | The host must expose KVM; the Flatpak only requests `--device=kvm` |
| `quickemu-local` not visible | Expected: it is disabled. Use `flatpak remotes --show-disabled` |
| polkit password dialog | Required to enable/add the system Flathub remote; it is triggered with `pkexec` |

## 9. Upstream README

Everything below the separator is the original upstream README, unchanged.

----

<!-- tailor:social-header:start -->
<p align="center">
  <a href="https://quickemu.wimpys.world"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/hero-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/hero-light.svg" alt="Quickemu"></picture></a>
</p>
<!-- tailor:social-header:end -->

<!-- tailor:social-links:start -->
<p align="center">
  <a href="https://bsky.app/profile/wimpys.world"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/link-bluesky-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/link-bluesky-light.svg" alt="Bluesky"></picture></a>
  <a href="https://wimpysworld.social/@martin"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/link-mastodon-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/link-mastodon-light.svg" alt="Mastodon"></picture></a>
  <a href="https://linkedin.com/in/martinwimpress"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/link-linkedin-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/link-linkedin-light.svg" alt="LinkedIn"></picture></a>
</p>
<!-- tailor:social-links:end -->

<!-- tailor:social-community:start -->
<p align="center">
  <a href="https://discord.com/invite/vUsydfP"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/community-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/community-light.svg" alt="Discord community"></picture></a>
</p>
<!-- tailor:social-community:end -->

**Quickemu** is a wrapper for the excellent [QEMU](https://www.qemu.org/) that
automatically *"does the right thing"* when creating virtual machines. No
requirement for exhaustive configuration options. You decide what operating
system you want to run and Quickemu takes care of the rest 🤖

- `quickget` **automatically downloads the upstream OS** and creates the configuration 📀
- `quickemu` enumerates your hardware and launches the virtual machine with the **optimum configuration best suited to your computer** ⚡️

The original objective of the project was to [enable quick testing of Linux
distributions](https://github.com/quickemu-project/quickemu/wiki/02-Create-Linux-virtual-machines)
where the virtual machines and their configuration can be stored anywhere (such
as external USB storage or your home directory) and no elevated permissions are
required to run the virtual machines.

**Today, Quickemu includes comprehensive support for [macOS](https://github.com/quickemu-project/quickemu/wiki/03-Create-macOS-virtual-machines),
[Windows](https://github.com/quickemu-project/quickemu/wiki/04-Create-Windows-virtual-machines)**, most of the BSDs, novel non-Linux operating systems such as FreeDOS, Haiku, KolibriOS, OpenIndiana, ReactOS, and more.

## Features

- Host support for **Linux and macOS**
- **macOS** Sequoia, Sonoma, Ventura, Monterey, Big Sur, Catalina & Mojave
- **Windows** 10 and 11 including TPM 2.0
- **Windows Server** 2022 2019 2016
- **ARM64 guest support** for running aarch64 VMs (native on ARM hosts, emulated on x86_64)
- [Ubuntu](https://ubuntu.com/desktop) and all the **[official Ubuntu
  flavours](https://ubuntu.com/download/flavours)**
- **Nearly 1000 operating system editions are supported!**
- Full SPICE support including host/guest clipboard sharing
- VirtIO-webdavd file sharing for Linux and Windows guests
- VirtIO-9p file sharing for Linux and macOS guests
- [QEMU Guest Agent
  support](https://wiki.qemu.org/Features/GuestAgent); provides access
  to a system-level agent via standard QMP commands
- Samba file sharing for Linux, macOS and Windows guests (*if `smbd`
  is installed on the host*)
- VirGL acceleration
- USB device pass-through
- Smartcard pass-through
- Automatic SSH port forwarding to guests
- Network port forwarding
- Full duplex audio
- Braille support
- EFI (with or without SecureBoot) and Legacy BIOS boot

<!-- tailor:social-stats:start -->
<p align="center">
  <a href="https://github.com/quickemu-project/quickemu/pulse"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/stats-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/stats-light.svg" alt="Quickemu statistics"></picture></a>
</p>
<!-- tailor:social-stats:end -->

## Install

Install Quickemu from the first-party signed Linux package repositories, macOS (Homebrew), and Nix on `wimpys.world`. Each repository page gives the setup steps and keeps Quickemu up to date.

<!-- tailor:social-packages:start -->
<p align="center">
  <a href="https://apt.wimpys.world/#quickemu"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-apt-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-apt-light.svg" alt="Debian and Ubuntu"></picture></a>
  <a href="https://rpm.wimpys.world/#quickemu"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-rpm-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-rpm-light.svg" alt="Fedora and openSUSE"></picture></a>
  <a href="https://pkg.wimpys.world/#quickemu"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-pkg-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-pkg-light.svg" alt="Arch Linux"></picture></a>
  <br>
  <a href="https://apk.wimpys.world/#quickemu"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-apk-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-apk-light.svg" alt="Alpine Linux"></picture></a>
  <a href="https://brew.wimpys.world/#quickemu"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-brew-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-brew-light.svg" alt="macOS (Homebrew)"></picture></a>
  <a href="https://nix.wimpys.world/#quickemu"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-nix-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/pkg-nix-light.svg" alt="Nix and NixOS"></picture></a>
</p>
<!-- tailor:social-packages:end -->

For distribution packages and installing from source, see the [Installation guide](https://github.com/quickemu-project/quickemu/wiki/01-Installation).

<!-- tailor:social-sponsors:start -->
<p align="center">
  <a href="https://github.com/sponsors/flexiondotorg"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/sponsors-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/sponsors-light.svg" alt="Quickemu sponsors"></picture></a>
</p>
<!-- tailor:social-sponsors:end -->

## Quick start

[Once Quickemu is installed](https://github.com/quickemu-project/quickemu/wiki/01-Installation), there are two simple steps to create and run a virtual machine:

- `quickget` automatically downloads the ISO image for the operating system you want to run and creates a configuration file for the virtual machine.

``` shell
quickget nixos unstable minimal
```

- `quickemu` starts the virtual machine using the configuration file created by `quickget`.

``` shell
quickemu --vm nixos-unstable-minimal.conf
```

Execute `quickget` (with no arguments) to see a list of all the supported operating systems.

### Demo

<div align="center">

<a href="https://asciinema.org/a/658148?autoplay=1" target="_blank"><img src=".github/demo.svg" alt="Quickemu terminal demo on asciinema"/></a>

</div>

## Documentation

The wiki describes how to get up and running with Quickemu and also covers more advanced configuration and usage.

- [**Installation**](https://github.com/quickemu-project/quickemu/wiki/01-Installation) 💾
- [**Create Linux virtual machines**](https://github.com/quickemu-project/quickemu/wiki/02-Create-Linux-virtual-machines) 🐧
- [**Create macOS virtual machines**](https://github.com/quickemu-project/quickemu/wiki/03-Create-macOS-virtual-machines) 🍏
- [**Create Windows virtual machines**](https://github.com/quickemu-project/quickemu/wiki/04-Create-Windows-virtual-machines) 🪟
- [**Advanced quickemu configuration**](https://github.com/quickemu-project/quickemu/wiki/05-Advanced-quickemu-configuration) 🔧
- [**Advanced quickget features**](https://github.com/quickemu-project/quickemu/wiki/06-Advanced-quickget-features) 🤓
- [**Alternative frontends**](https://github.com/quickemu-project/quickemu/wiki/07-Alternative-frontends) 🧑‍💻
- [**References**](https://github.com/quickemu-project/quickemu/wiki/08-References) 📚️

## As featured on [Linux Matters](https://linuxmatters.sh) podcast!

The presenters of Linux Matters 🐧🎙️ are the creators of each of the principal Quickemu projects. We discussed Quickemu's 2024 reboot in [Episode 30 - Quickemu Rising From the Bashes](https://linuxmatters.sh/30). <!-- and in [Episode 32 - Quick, quicker, quickest](https://linuxmatters.sh/32) [Martin](https://github.com/flexiondotorg) unveils macOS host support for [**Quickemu**](https://github.com/quickemu-project/quickemu), [Mark](https://github.com/marxjohnson) explains the origins of the [**Quickgui**](https://github.com/quickemu-project/quickgui) desktop app and upcoming improvements, and [Alan](https://github.com/popey) debuts [**Quicktest**](https://github.com/quickemu-project/quicktest); a framework for automatically testing operating systems via Quickemu -->

<div align="center">

<a href="https://linuxmatters.sh" target="_blank"><img src=".github/linuxmatters.png" alt="Linux Matters Podcast"/></a>
<br />
<em>Linux Matters Podcast</em>

</div>

<!-- tailor:social-stars:start -->
<p align="center">
  <a href="https://github.com/quickemu-project/quickemu"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/stars-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/stars-light.svg" alt="Quickemu star history"></picture></a>
</p>
<!-- tailor:social-stars:end -->

<!-- tailor:social-contributors:start -->
<p align="center">
  <a href="https://github.com/quickemu-project/quickemu/graphs/contributors"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/contributors-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/contributors-light.svg" alt="Quickemu contributors"></picture></a>
</p>
<!-- tailor:social-contributors:end -->

<!-- tailor:social-footer:start -->
<p align="center">
  <a href="https://tailor.wimpys.world"><picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/footer-dark.svg"><img src="https://raw.githubusercontent.com/quickemu-project/quickemu/social-assets/footer-light.svg" alt="Fitted by Tailor"></picture></a>
</p>
<!-- tailor:social-footer:end -->
