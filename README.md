# NovaOS: a live operating system you boot from a USB stick

NovaOS is a Linux operating system that runs straight from a USB stick, so you don't
have to install anything on the computer. It is built on the Ubuntu 24.04 LTS kernel
and packages. That gives it drivers for most PCs and laptops: Intel/AMD/NVIDIA graphics,
Wi-Fi, NVMe/SATA/USB storage.

| Works on | Notes |
|---|---|
| x86_64 PCs and laptops (Intel / AMD), roughly 2008 and newer | Boots on both **UEFI** and **legacy BIOS** |
| Virtual machines (VirtualBox, VMware, QEMU, Hyper-V) | Use the ISO directly |
| Apple Intel Macs | Hold **Option** at power-on |
| ARM devices (Raspberry Pi, Apple M-series, phones) | ❌ Not supported. They need a separate ARM build |
| Secure Boot | Turn Secure Boot **off** in the firmware settings (the GRUB used here is unsigned) |

![NovaOS desktop edition](docs/desktop.png)

## Two editions

- **console**: a small text-mode system with networking (`nmtui` for Wi-Fi), disk tools and rescue tools.
- **desktop**: XFCE graphical desktop with the Firefox web browser, a file manager, terminal, text editor, audio, and Arabic and emoji fonts.

## Getting the ISO

**Option A: download it from GitHub Actions.** Every push builds both editions. Go to
the repository's **Actions** tab, open the latest *Build ISO* run, and download
`iso-console` or `iso-desktop`.

**Option B: build it yourself** on Ubuntu or Debian (needs about 10 GB free disk and internet):

```bash
sudo apt-get install -y debootstrap xorriso grub-pc-bin grub-efi-amd64-bin grub-common mtools squashfs-tools dosfstools
```

```bash
sudo ./build.sh            # console edition
```

```bash
sudo ./build.sh --desktop  # desktop edition
```

The ISO is written to `out/`, with a `.sha256` checksum next to it.

## Writing it to a USB stick

⚠️ This **erases everything** on the USB stick.

- **Windows**: use [Rufus](https://rufus.ie) or [balenaEtcher](https://etcher.balena.io).
  In Rufus, choose **DD image mode** when it asks. ISO mode copies the files instead,
  and then saving your files won't work.
- **macOS**: use balenaEtcher.
- **Linux**: find the stick with `lsblk` (for example `/dev/sdb`), then run:

```bash
sudo dd if=out/novaos-0.1-desktop-amd64.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

- **Ventoy**: just copy the `.iso` file onto a Ventoy stick. Saving your files needs
  Ventoy's own persistence plugin in that case.

## Booting

1. Plug in the USB stick and restart the computer.
2. Open the boot menu. The key depends on the maker: **F12** (Dell, Lenovo), **F9** (HP),
   **F8** (ASUS), **F11** (MSI), **Esc**, or **Option** on a Mac.
3. Pick the USB stick. The NovaOS menu appears:
   - **saves your files and settings**: the normal boot, chosen automatically after 5 seconds.
   - **fresh session, nothing saved**: starts clean and ignores what you saved before. Useful on a
     computer you don't trust, or if something you changed stopped the system from working.
   - **safe graphics**: use this if the screen stays black.
   - **load into RAM**: copies the system into memory, so you can unplug the USB stick. Nothing is saved.
   - **text console, serial**: for servers and debugging.

You are logged in automatically as the user `nova`, which has no password and can use `sudo`.

## Saving your files (persistence)

The first time you start NovaOS from a USB stick, it creates a partition named `writable`
in the stick's free space. This takes a few seconds. From then on, everything you change
is kept there: your files, settings, Wi‑Fi passwords and programs you install with `apt`.
It works the same on every computer you plug the stick into.

- **How much room you get**: the stick's size minus about 1.5 GB. An 8 GB stick gives about 6.5 GB.
- **Starting over**: write the ISO to the stick again. That erases the `writable` partition.
  Or delete only that partition with any disk tool.
- **When nothing is saved**: when the ISO runs from a DVD or as a virtual CD, when you choose
  *fresh session* or *load into RAM*, or when the stick has less than 100 MB free.
- **Shut down properly** (menu → Log Out → Shut Down) before pulling the stick out, so the
  last changes are written.

## Making it your own

Everything you would normally change lives in `config/`:

- `config/os.conf`: the OS name, version, live username and hostname.
- `config/packages-base.list` and `config/packages-desktop.list`: one package name per line, from Ubuntu's archive.
- `overlay/`: any file here is copied into the system as-is. For example, `overlay/etc/motd`
  becomes `/etc/motd`.

## Testing without a USB stick

```bash
qemu-system-x86_64 -m 2048 -enable-kvm -cdrom out/novaos-0.1-console-amd64.iso
```

For UEFI, add `-bios /usr/share/ovmf/OVMF.fd`.

## How it works

1. `debootstrap` downloads a minimal Ubuntu root filesystem.
2. The packages, the kernel (`linux-generic` with firmware) and `casper` (the live-boot system) are installed inside it.
3. The NovaOS name and settings are applied.
4. The root filesystem is compressed into `casper/filesystem.squashfs`.
5. `xorriso` produces a hybrid ISO with BIOS and UEFI boot loaders, in the same layout as
   Ubuntu's own ISOs. The system is partition 1 and the UEFI boot files are partition 2. The
   same file works on a DVD, in a virtual machine, or written raw to a USB stick, and the free
   space after it on a stick is used for saving your files.

After changing only the boot menu, `sudo ./build.sh --iso-only` (add `--desktop` for that
edition) rebuilds just the ISO from the last build, in under a minute.

## Roadmap ideas

- An installer, to put NovaOS on the internal disk.
- Secure Boot support, using the signed shim and GRUB.
- An ARM64 build for Raspberry Pi and ARM laptops.
