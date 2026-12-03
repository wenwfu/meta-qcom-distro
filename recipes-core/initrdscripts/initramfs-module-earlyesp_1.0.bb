SUMMARY = "Prepare an EFI System Partition for systemd in initramfs"
DESCRIPTION = "Optional initramfs-framework module that processes a configured \
EFI System Partition with udev and tags it for the real-root systemd manager."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://earlyesp"
S = "${UNPACKDIR}"

inherit allarch features_check

REQUIRED_DISTRO_FEATURES = "systemd"

RDEPENDS:${PN} = "initramfs-module-udev ${VIRTUAL-RUNTIME_base-utils}"

do_install() {
    install -D -m 0755 ${S}/earlyesp ${D}/init.d/00-earlyesp
}

FILES:${PN} = "/init.d/00-earlyesp"
