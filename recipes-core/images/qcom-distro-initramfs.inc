# Shared by the initramfs images that qcom-distro uses as INITRAMFS_IMAGE.
#
# The initramfs only runs the initramfs-framework scripts (busybox sh,
# udevd/udevadm and ostree-prepare-root). Nothing in it logs in, adds users
# or looks up MIME types, so drop what package dependencies pull in for
# those: less for the kernel to unpack and for switch_root to delete.

# Recommended, but not used by the initramfs scripts: shared-mime-info
# (and libxml2/libstdc++) via glib, ldconfig via libc, udhcpc via busybox
# and the legacy provider via openssl.
BAD_RECOMMENDATIONS:append:qcom-distro = " \
    busybox-udhcpc \
    ldconfig \
    openssl-ossl-module-legacy \
    shared-mime-info \
"

# udev groupadds at rootfs time, so useradd.bbclass makes it RDEPEND on
# shadow and base-passwd, which bring in PAM and the SELinux management
# libraries. Remove them once the image is built, as for a read-only
# rootfs, together with the packages only they need. Also remove audit
# and the PAM configuration: shadow requires them, and libsystemd-shared
# only recommends them for audit logging and PAM sessions, which the
# initramfs does not use.
FORCE_RO_REMOVE:qcom-distro = "1"
ROOTFS_RO_UNNEEDED:append:qcom-distro = " audit libpam-runtime"
ROOTFS_POSTPROCESS_COMMAND:append:qcom-distro = " qcom_initramfs_unneeded_deps"

# The removal only takes the ROOTFS_RO_UNNEEDED packages, and it runs
# after ROOTFS_POSTPROCESS_COMMAND. Add the installed packages that only
# they need, through RDEPENDS or RRECOMMENDS, found from pkgdata so that
# no package list has to follow upstream. PACKAGE_INSTALL, and what the
# removed packages do not need, are kept along with all they need.
python qcom_initramfs_unneeded_deps() {
    import oe.packagedata
    from oe.rootfs import image_list_installed_packages

    if d.getVar("FORCE_RO_REMOVE") != "1":
        return

    installed = image_list_installed_packages(d)
    removed = set(installed) & set(d.getVar("ROOTFS_RO_UNNEEDED").split())

    pkgdata_dir = d.getVar("PKGDATA_DIR")
    needs = {}
    providers = {}
    for pkg in installed:
        fn = os.path.join(pkgdata_dir, "runtime-reverse", pkg)
        if not os.path.exists(fn):
            bb.warn("No pkgdata for %s, keeping what %s need"
                    % (pkg, " ".join(sorted(removed))))
            return
        name = os.path.basename(os.path.realpath(fn))
        data = oe.packagedata.read_pkgdatafile(fn)
        needs[pkg] = bb.utils.explode_deps(data.get("RDEPENDS:" + name, "")) + \
            bb.utils.explode_deps(data.get("RRECOMMENDS:" + name, ""))
        for prov in [pkg, name] + bb.utils.explode_deps(data.get("RPROVIDES:" + name, "")):
            providers.setdefault(prov, set()).add(pkg)

    def closure(pkgs):
        found = set()
        todo = list(pkgs)
        while todo:
            for dep in needs[todo.pop()]:
                for prov in providers.get(dep, ()):
                    if prov not in removed and prov not in found:
                        found.add(prov)
                        todo.append(prov)
        return found

    pulled = closure(removed)
    requested = set()
    for pkg in d.getVar("PACKAGE_INSTALL").split():
        requested |= providers.get(pkg, set())
    roots = (set(installed) - removed - pulled) | (requested - removed)
    unneeded = sorted(pulled - roots - closure(roots))
    if unneeded:
        bb.note("Only needed by %s: %s" % (" ".join(sorted(removed)), " ".join(unneeded)))
        d.appendVar("ROOTFS_RO_UNNEEDED", " " + " ".join(unneeded))
}
