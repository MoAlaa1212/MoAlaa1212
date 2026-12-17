#!/usr/bin/env bash
# Build a bootable live USB/ISO image (BIOS + UEFI, x86_64).
#
#   sudo ./build.sh            # console-only image (small, fast)
#   sudo ./build.sh --desktop  # XFCE graphical desktop image
#
# Output: out/<os_id>-<version>-<variant>-amd64.iso
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=config/os.conf
source "$ROOT_DIR/config/os.conf"

VARIANT="console"
[[ "${1:-}" == "--desktop" ]] && VARIANT="desktop"

WORK="$ROOT_DIR/work"
CHROOT="$WORK/chroot"
IMAGE="$WORK/image"
OUT="$ROOT_DIR/out"
ISO="$OUT/${OS_ID}-${OS_VERSION}-${VARIANT}-amd64.iso"

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

[[ $EUID -eq 0 ]] || { echo "Run as root (sudo ./build.sh)"; exit 1; }
for t in debootstrap mksquashfs grub-mkrescue xorriso mformat; do
  command -v "$t" >/dev/null || { echo "Missing tool: $t (see README: install dependencies)"; exit 1; }
done

umount_chroot() {
  for m in dev/pts dev proc sys run; do
    mountpoint -q "$CHROOT/$m" && umount -lf "$CHROOT/$m" || true
  done
}
trap umount_chroot EXIT

pkgs() { grep -vE '^\s*(#|$)' "$1" | tr '\n' ' '; }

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
sed -i "s/__OS_NAME__/$OS_NAME/g; s/__OS_VERSION__/$OS_VERSION/g" "$CHROOT/etc/motd"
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
  printf '[greeter]\nbackground=#1d2b3a\nindicators=~host;~spacer;~clock;~spacer;~power\n' \
    > "$CHROOT/etc/lightdm/lightdm-gtk-greeter.conf"
  # Make Firefox the default web browser in XFCE (file comes from xfce4-helpers).
  sed -i 's/^WebBrowser=.*/WebBrowser=firefox/' "$CHROOT/etc/xdg/xfce4/helpers.rc"
  grep -q '^WebBrowser=' "$CHROOT/etc/xdg/xfce4/helpers.rc" || echo 'WebBrowser=firefox' >> "$CHROOT/etc/xdg/xfce4/helpers.rc"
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
mksquashfs "$CHROOT" "$IMAGE/casper/filesystem.squashfs" -comp xz -noappend -e boot
du -sx --block-size=1 "$CHROOT" | cut -f1 > "$IMAGE/casper/filesystem.size"

mkdir -p "$IMAGE/.disk" "$IMAGE/boot/grub"
echo "$OS_NAME $OS_VERSION ($VARIANT) amd64" > "$IMAGE/.disk/info"
touch "$IMAGE/$OS_ID.marker"

cat > "$IMAGE/boot/grub/grub.cfg" <<EOF
search --set=root --file /$OS_ID.marker
insmod all_video
serial --unit=0 --speed=115200
terminal_input console serial
terminal_output console serial
set default=0
set timeout=5
set menu_color_normal=white/black
set menu_color_highlight=black/light-cyan

menuentry "Start $OS_NAME" {
  linux  /casper/vmlinuz boot=casper quiet splash ---
  initrd /casper/initrd
}
menuentry "Start $OS_NAME (safe graphics)" {
  linux  /casper/vmlinuz boot=casper nomodeset ---
  initrd /casper/initrd
}
menuentry "Start $OS_NAME (load into RAM, then USB can be removed)" {
  linux  /casper/vmlinuz boot=casper toram ---
  initrd /casper/initrd
}
menuentry "Start $OS_NAME (text console, serial)" {
  linux  /casper/vmlinuz boot=casper console=tty0 console=ttyS0,115200 ---
  initrd /casper/initrd
}
EOF

# Checksums let the live system verify the USB stick at boot (casper-md5check).
( cd "$IMAGE" && find . -type f ! -name md5sum.txt -print0 | xargs -0 md5sum > md5sum.txt )

# ---------------------------------------------------------------- 5. ISO
log "Creating hybrid ISO (BIOS + UEFI, writable to USB)"
grub-mkrescue -o "$ISO" "$IMAGE" -- -volid "${OS_ID^^}_${OS_VERSION//./}"
( cd "$OUT" && sha256sum "$(basename "$ISO")" > "$(basename "$ISO").sha256" )

log "Done: $ISO ($(du -h "$ISO" | cut -f1))"
