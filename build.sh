#!/usr/bin/env bash
# Build a bootable live USB/ISO image (BIOS + UEFI, x86_64).
#
#   sudo ./build.sh            # console-only image (small, fast)
#   sudo ./build.sh --desktop  # XFCE graphical desktop image
#   add --iso-only to only redo the boot menu and ISO from the last build
#
# Output: out/<os_id>-<version>-<variant>-amd64.iso
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=config/os.conf
source "$ROOT_DIR/config/os.conf"

VARIANT="console"; ISO_ONLY=""
for arg in "$@"; do
  case "$arg" in
    --desktop)  VARIANT="desktop" ;;
    --iso-only) ISO_ONLY=1 ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

WORK="$ROOT_DIR/work"
CHROOT="$WORK/chroot"
IMAGE="$WORK/image"
OUT="$ROOT_DIR/out"
ISO="$OUT/${OS_ID}-${OS_VERSION}-${VARIANT}-amd64.iso"

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

[[ $EUID -eq 0 ]] || { echo "Run as root (sudo ./build.sh)"; exit 1; }
for t in debootstrap mksquashfs grub-mkimage grub-mkstandalone xorriso mkfs.vfat mcopy; do
  command -v "$t" >/dev/null || { echo "Missing tool: $t (see README: install dependencies)"; exit 1; }
done

umount_chroot() {
  for m in dev/pts dev proc sys run; do
    mountpoint -q "$CHROOT/$m" && umount -lf "$CHROOT/$m" || true
  done
}
trap umount_chroot EXIT

pkgs() { grep -vE '^\s*(#|$)' "$1" | tr '\n' ' '; }

if [[ -z $ISO_ONLY ]]; then
# ---------------------------------------------------------------- 1. rootfs
umount_chroot
rm -rf "$WORK"
mkdir -p "$CHROOT" "$IMAGE/casper" "$OUT"

log "Bootstrapping Ubuntu $UBUNTU_SUITE base system"
debootstrap --arch=amd64 --variant=minbase "$UBUNTU_SUITE" "$CHROOT" "$UBUNTU_MIRROR"

cat > "$CHROOT/etc/apt/sources.list" <<EOF
deb $UBUNTU_MIRROR $UBUNTU_SUITE main restricted universe multiverse
deb $UBUNTU_MIRROR $UBUNTU_SUITE-updates main restricted universe multiverse
deb $UBUNTU_MIRROR $UBUNTU_SUITE-security main restricted universe multiverse
EOF
echo "$HOSTNAME" > "$CHROOT/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 %s\n' "$HOSTNAME" > "$CHROOT/etc/hosts"

for m in dev dev/pts proc sys run; do mount --bind "/$m" "$CHROOT/$m"; done
# Don't let package scripts start services inside the build chroot.
printf '#!/bin/sh\nexit 101\n' > "$CHROOT/usr/sbin/policy-rc.d"; chmod +x "$CHROOT/usr/sbin/policy-rc.d"

PACKAGES="$(pkgs "$ROOT_DIR/config/packages-base.list")"
[[ $VARIANT == desktop ]] && PACKAGES+=" $(pkgs "$ROOT_DIR/config/packages-desktop.list")"

if [[ $VARIANT == desktop ]]; then
  # Ubuntu's own "firefox" package only installs the Snap, which doesn't work
  # well on a live USB. Use the Ubuntu Mozilla Team archive (regular .deb) instead.
  log "Adding Mozilla Team archive for Firefox"
  MOZ_KEY=0AB215679C571D1C8325275B9BDB3D89CE49EC21
  curl -fsSL "https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x$MOZ_KEY" \
    | gpg --dearmor > "$CHROOT/usr/share/keyrings/mozillateam.gpg"
  echo "deb [signed-by=/usr/share/keyrings/mozillateam.gpg] http://ppa.launchpad.net/mozillateam/ppa/ubuntu $UBUNTU_SUITE main" \
    > "$CHROOT/etc/apt/sources.list.d/mozillateam.list"
  printf 'Package: firefox*\nPin: release o=LP-PPA-mozillateam\nPin-Priority: 1001\n' \
    > "$CHROOT/etc/apt/preferences.d/mozillateam-firefox"
  PACKAGES+=" firefox"
fi

# ---------------------------------------------------------------- 2. packages
log "Installing packages ($VARIANT)"
chroot "$CHROOT" /bin/bash -e <<EOF
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
apt-get update
apt-get install -y --no-install-recommends $PACKAGES
locale-gen en_US.UTF-8 ar_EG.UTF-8
update-locale LANG=en_US.UTF-8
apt-get clean
rm -rf /var/lib/apt/lists/* /tmp/*
EOF

# ---------------------------------------------------------------- 3. branding
log "Applying branding: $OS_NAME $OS_VERSION"
cp -a "$ROOT_DIR/overlay/." "$CHROOT/"
sed -i "s/__OS_NAME__/$OS_NAME/g; s/__OS_VERSION__/$OS_VERSION/g" \
  "$CHROOT/etc/motd" "$CHROOT/usr/share/applications/install-to-disk.desktop"
cat > "$CHROOT/etc/os-release" <<EOF
NAME="$OS_NAME"
PRETTY_NAME="$OS_NAME $OS_VERSION"
ID=$OS_ID
ID_LIKE="ubuntu debian"
VERSION="$OS_VERSION"
VERSION_ID="$OS_VERSION"
UBUNTU_CODENAME=$UBUNTU_SUITE
EOF
echo "$OS_NAME $OS_VERSION \\n \\l" > "$CHROOT/etc/issue"

# Gold and black look (artwork made by branding/make-branding.py).
B="$ROOT_DIR/branding"
PLY="$CHROOT/usr/share/plymouth/themes/$OS_ID"
mkdir -p "$PLY" "$CHROOT/usr/share/grub/themes/$OS_ID" "$CHROOT/usr/share/backgrounds/$OS_ID"
cp "$B"/plymouth/*.png "$PLY/"
sed "s/rethinking/$OS_ID/g" "$B/plymouth/rethinking.plymouth" > "$PLY/$OS_ID.plymouth"
cp "$B/plymouth/rethinking.script" "$PLY/$OS_ID.script"
sed -i "s/^ScriptFile=.*/ScriptFile=\/usr\/share\/plymouth\/themes\/$OS_ID\/$OS_ID.script/" "$PLY/$OS_ID.plymouth"
chroot "$CHROOT" update-alternatives --install /usr/share/plymouth/themes/default.plymouth \
  default.plymouth "/usr/share/plymouth/themes/$OS_ID/$OS_ID.plymouth" 200
chroot "$CHROOT" update-alternatives --set default.plymouth "/usr/share/plymouth/themes/$OS_ID/$OS_ID.plymouth"
cp "$B"/grub/* "$CHROOT/usr/share/grub/themes/$OS_ID/"
cp "$B/wallpaper.png" "$B/logo.png" "$CHROOT/usr/share/backgrounds/$OS_ID/"
# Gold welcome text and prompt.
GOLD=$'\e[38;2;225;171;70m'; DIM=$'\e[38;2;225;171;70m'; RST=$'\e[0m'
sed -i "1s/^/$GOLD/; \$s/\$/$RST/" "$CHROOT/etc/motd"
cat >> "$CHROOT/etc/skel/.bashrc" <<'EOT'

# ReThinking gold prompt
PS1='\[\e[38;2;225;171;70m\]\u@\h\[\e[0m\]:\[\e[38;2;248;246;240m\]\w\[\e[0m\]\$ '
EOT
install -D -m 644 "$B/desktop/gtk.css" "$CHROOT/etc/skel/.config/gtk-3.0/gtk.css"
# Live session user (created automatically at boot by casper, no password).
printf 'export USERNAME="%s"\nexport USERFULLNAME="%s live user"\nexport HOST="%s"\nexport BUILD_SYSTEM="Ubuntu"\nexport FLAVOUR="%s"\n' \
  "$LIVE_USER" "$OS_NAME" "$HOSTNAME" "$OS_NAME" > "$CHROOT/etc/casper.conf"

# Create the live user now (no password, passwordless sudo) instead of at boot.
chroot "$CHROOT" /bin/bash -e <<EOF
id "$LIVE_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash -c "$OS_NAME live user" "$LIVE_USER"
for g in sudo adm audio video plugdev netdev dialout cdrom; do
  getent group \$g >/dev/null && usermod -aG \$g "$LIVE_USER" || true
done
passwd -d "$LIVE_USER"
echo "$LIVE_USER ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/live-user
chmod 440 /etc/sudoers.d/live-user
EOF

if [[ $VARIANT == desktop ]]; then
  # Log straight into the XFCE desktop; keep a tidy greeter for when the user logs out.
  mkdir -p "$CHROOT/etc/lightdm/lightdm.conf.d"
  printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\nautologin-session=xfce\nuser-session=xfce\n' \
    "$LIVE_USER" > "$CHROOT/etc/lightdm/lightdm.conf.d/50-live-autologin.conf"
  sed "s/rethinking/$OS_ID/g" "$B/desktop/lightdm-gtk-greeter.conf" > "$CHROOT/etc/lightdm/lightdm-gtk-greeter.conf"
  # XFCE's default backdrop path; image loaders go by content, not file name.
  mkdir -p "$CHROOT/usr/share/backgrounds/xfce"
  for f in xfce-shapes.svg xfce-verticals.png xfce-teal.jpg; do
    cp "$B/wallpaper.png" "$CHROOT/usr/share/backgrounds/xfce/$f"
  done
  XS="$CHROOT/etc/xdg/xfce4/xfconf/xfce-perchannel-xml"
  mkdir -p "$XS"
  if [[ -f "$XS/xsettings.xml" ]]; then
    sed -i 's/"Greybird"/"Greybird-dark"/; s/name="FontName" type="string" value="[^"]*"/name="FontName" type="string" value="Liberation Sans 10"/' "$XS/xsettings.xml"
  fi
  if [[ -f "$XS/xfwm4.xml" ]]; then
    sed -i 's/name="theme" type="string" value="[^"]*"/name="theme" type="string" value="Greybird-dark"/' "$XS/xfwm4.xml"
  else
    printf '<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xfwm4" version="1.0">\n  <property name="general" type="empty">\n    <property name="theme" type="string" value="Greybird-dark"/>\n  </property>\n</channel>\n' > "$XS/xfwm4.xml"
  fi
  install -D -m 644 "$B/desktop/terminalrc" "$CHROOT/etc/xdg/xfce4/terminal/terminalrc"
  install -D -m 644 "$B/desktop/terminalrc" "$CHROOT/home/$LIVE_USER/.config/xfce4/terminal/terminalrc"
  # Make Firefox the default web browser in XFCE (file comes from xfce4-helpers).
  sed -i 's/^WebBrowser=.*/WebBrowser=firefox/' "$CHROOT/etc/xdg/xfce4/helpers.rc"
  grep -q '^WebBrowser=' "$CHROOT/etc/xdg/xfce4/helpers.rc" || echo 'WebBrowser=firefox' >> "$CHROOT/etc/xdg/xfce4/helpers.rc"
  # "Install" icon on the live desktop.
  install -D -m 755 "$CHROOT/usr/share/applications/install-to-disk.desktop" \
    "$CHROOT/home/$LIVE_USER/Desktop/install-to-disk.desktop"
  chroot "$CHROOT" chown -R "$LIVE_USER:$LIVE_USER" "/home/$LIVE_USER/Desktop" "/home/$LIVE_USER/.config"
  # Mark the launcher as trusted when the live session starts, so XFCE runs it
  # without an "untrusted launcher" warning. (This has to happen on the running
  # system: GVFS records the mark against the file's location there.)
  cat > "$CHROOT/etc/xdg/autostart/trust-install-launcher.desktop" <<'EOT'
[Desktop Entry]
Type=Application
Name=Trust installer launcher
Exec=/usr/local/bin/trust-install-launcher
OnlyShowIn=XFCE;
NoDisplay=true
EOT
  chroot "$CHROOT" groupadd -f -r autologin
  chroot "$CHROOT" usermod -aG autologin "$LIVE_USER"
fi

chroot "$CHROOT" update-initramfs -u -k all
rm -f "$CHROOT/usr/sbin/policy-rc.d"
umount_chroot

# ---------------------------------------------------------------- 4. image tree
log "Building squashfs root filesystem"
cp "$(ls -1 "$CHROOT"/boot/vmlinuz-* | sort -V | tail -1)" "$IMAGE/casper/vmlinuz"
cp "$(ls -1 "$CHROOT"/boot/initrd.img-* | sort -V | tail -1)" "$IMAGE/casper/initrd"
mksquashfs "$CHROOT" "$IMAGE/casper/filesystem.squashfs" -comp xz -noappend -wildcards -e 'boot/initrd.img*'
du -sx --block-size=1 "$CHROOT" | cut -f1 > "$IMAGE/casper/filesystem.size"
else
  [[ -f "$IMAGE/casper/filesystem.squashfs" ]] || { echo "--iso-only needs a previous full build in work/"; exit 1; }
  log "Reusing root filesystem from the last build"
fi

mkdir -p "$IMAGE/.disk" "$IMAGE/boot/grub/themes/$OS_ID"
cp "$ROOT_DIR"/branding/grub/* "$IMAGE/boot/grub/themes/$OS_ID/"
echo "$OS_NAME $OS_VERSION ($VARIANT) amd64" > "$IMAGE/.disk/info"
touch "$IMAGE/$OS_ID.marker"

cat > "$IMAGE/boot/grub/grub.cfg" <<EOF
search --set=root --file /$OS_ID.marker
insmod all_video
insmod gfxterm
insmod png
serial --unit=0 --speed=115200
terminal_input console serial
set default=0
set timeout=5
set menu_color_normal=light-gray/black
set menu_color_highlight=black/yellow
# An explicit list: with "auto" alone GRUB can pick a mode its fonts don't fit.
set gfxmode=1920x1080,1280x1024,1280x800,1024x768,800x600,auto
set gfxpayload=keep
if loadfont /boot/grub/themes/$OS_ID/sans_16.pf2; then
  loadfont /boot/grub/themes/$OS_ID/sans_20.pf2
  loadfont /boot/grub/themes/$OS_ID/mono_12.pf2
  terminal_output gfxterm serial
  background_color "#222225"
  set theme=/boot/grub/themes/$OS_ID/theme.txt
else
  terminal_output console serial
fi

# "persistent": on a USB stick, casper creates a partition labelled "writable"
# in the free space after the OS on first boot and keeps all changes there.
menuentry "Start $OS_NAME (saves your files and settings)" {
  linux  /casper/vmlinuz boot=casper persistent quiet splash ---
  initrd /casper/initrd
}
menuentry "Start $OS_NAME (fresh session, nothing saved)" {
  linux  /casper/vmlinuz boot=casper nopersistent quiet splash ---
  initrd /casper/initrd
}
menuentry "Start $OS_NAME (safe graphics)" {
  linux  /casper/vmlinuz boot=casper persistent nomodeset ---
  initrd /casper/initrd
}
menuentry "Start $OS_NAME (load into RAM, then USB can be removed)" {
  linux  /casper/vmlinuz boot=casper toram ---
  initrd /casper/initrd
}
menuentry "Start $OS_NAME (text console, serial)" {
  linux  /casper/vmlinuz boot=casper persistent console=tty0 console=ttyS0,115200 ---
  initrd /casper/initrd
}
EOF

# ---------------------------------------------------------------- 5. ISO
# Same layout as Ubuntu's own ISOs: the ISO filesystem is partition 1 and the
# UEFI boot files are an appended partition 2. That leaves the free space on a
# USB stick usable for the "writable" persistence partition.
log "Creating hybrid ISO (BIOS + UEFI, writable to USB)"
GRUBTMP="$WORK/grub"; rm -rf "$GRUBTMP"; mkdir -p "$GRUBTMP" "$IMAGE/boot/grub/i386-pc"

# Legacy BIOS: El Torito boot image plus GRUB modules on the ISO.
cp /usr/lib/grub/i386-pc/*.mod /usr/lib/grub/i386-pc/*.lst "$IMAGE/boot/grub/i386-pc/"
grub-mkimage -O i386-pc-eltorito -p /boot/grub -o "$IMAGE/boot/grub/i386-pc/eltorito.img" \
  biosdisk iso9660 part_msdos part_gpt normal search configfile

# UEFI: a standalone GRUB (all modules built in) that hands over to the ISO's grub.cfg.
printf 'search --set=root --file /%s.marker\nconfigfile ($root)/boot/grub/grub.cfg\n' "$OS_ID" > "$GRUBTMP/embedded.cfg"
grub-mkstandalone -O x86_64-efi -o "$GRUBTMP/BOOTX64.EFI" "boot/grub/grub.cfg=$GRUBTMP/embedded.cfg"
mkfs.vfat -n EFIBOOT -C "$GRUBTMP/efi.img" 10240 >/dev/null
mmd -i "$GRUBTMP/efi.img" ::/EFI ::/EFI/BOOT
mcopy -i "$GRUBTMP/efi.img" "$GRUBTMP/BOOTX64.EFI" ::/EFI/BOOT/BOOTX64.EFI

# Checksums let the live system verify the USB stick at boot (casper-md5check).
( cd "$IMAGE" && find . -type f ! -name md5sum.txt -print0 | xargs -0 md5sum > md5sum.txt )

rm -f "$ISO"
xorriso -as mkisofs -r -J -joliet-long -V "${OS_ID^^}_${OS_VERSION//./}" -o "$ISO" \
  --grub2-mbr /usr/lib/grub/i386-pc/boot_hybrid.img \
  -partition_offset 16 --mbr-force-bootable \
  -append_partition 2 28732ac11ff8d211ba4b00a0c93ec93b "$GRUBTMP/efi.img" \
  -appended_part_as_gpt -iso_mbr_part_type a2a0d0ebe5b9334487c068b6b72699c7 \
  -c /boot.catalog \
  -b /boot/grub/i386-pc/eltorito.img -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
  -eltorito-alt-boot -e '--interval:appended_partition_2:::' -no-emul-boot \
  "$IMAGE"
( cd "$OUT" && sha256sum "$(basename "$ISO")" > "$(basename "$ISO").sha256" )

log "Done: $ISO ($(du -h "$ISO" | cut -f1))"
