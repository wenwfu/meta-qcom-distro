# Prepare the ESP in initramfs

`initramfs-module-earlyesp` lets the real-root systemd manager discover an
already processed EFI System Partition (ESP) during its initial device
enumeration. This can bring `/boot` up earlier when it otherwise waits for
main-system udev coldplug.

The module is optional and disabled unless a valid ESP PARTUUID is supplied.
It uses initramfs-framework and systemd's udev implementation. It works with
the standard initramfs udev module and with a root-only coldplug variant.
Root-only coldplug is a separate optimization and is not enabled by this
package. The main system must retain its normal coldplug and mount setup.

## Enable

Add the package to the initramfs image, rather than the main rootfs. For
the OSTree image, put this in the build configuration:

```bitbake
PACKAGE_INSTALL:append:pn-initramfs-ostree-image = " initramfs-module-earlyesp"
```

For a non-OSTree image using `initramfs-rootfs-image`, use:

```bitbake
PACKAGE_INSTALL:append:pn-initramfs-rootfs-image = " initramfs-module-earlyesp"
```

Identify the intended ESP with `lsblk -o NAME,FSTYPE,PARTTYPE,PARTUUID,MOUNTPOINTS`
on the target. Use the GPT **PARTUUID**, not the FAT filesystem UUID, disk
name, or partition label. Its partition type must be
`c12a7328-f81f-11d2-ba4b-00a0c93ec93b` and its filesystem must be vfat.

Add its actual lower-case PARTUUID to the kernel command line. For example,
after replacing the placeholder below in the build configuration:

```bitbake
KERNEL_CMDLINE_EXTRA:append = " initramfs.early-esp-partuuid=<ESP-PARTUUID>"
```

Rebuild and deploy the boot image containing the updated initramfs, and check
`/proc/cmdline` after boot. On deployments whose boot entry supplies the
command line, such as an existing OSTree deployment, also set the parameter
through that deployment's boot-entry update mechanism.

Select the ESP used by `/boot` explicitly, especially on multi-disk systems.
There is no board-specific UUID or automatic first-ESP selection in the
package. An image with randomized partition UUIDs needs its boot parameter
set to the UUID assigned during provisioning.

Remove the parameter, or set `initramfs.early-esp-partuuid=off`, to disable
early processing without changing the initramfs contents.

## Boot sequence and fallback

Before initramfs udev starts, `00-earlyesp` finds the selected partition in
the kernel's sysfs uevent data and installs an initramfs-local udev rule.
The rule requires the selected PARTUUID, GPT ESP type and vfat before adding
`TAG+="systemd"`. It does not set `SYSTEMD_READY` or mount the filesystem.

After the existing udev module finishes, the post hook triggers that one
partition and waits up to five seconds for the initramfs udev queue to
settle. Unlike the research prototype's `trigger --settle`, this uses a
separate `settle --timeout=5` to bound the additional queue wait. No other
devices are explicitly triggered by this hook. Existing initramfs shutdown
and real-root udev handling still apply if events remain outstanding.

The standard initramfs-framework finish module transfers `/dev` and `/run`
to the real root. The udev database, including the systemd tag and device
links, is therefore available to PID1. An initramfs that cleans that database
or replaces `/run` during handover needs separate integration.

An absent/invalid parameter, missing partition, or duplicate PARTUUID skips
the optimization. A trigger or settle failure warns and continues normal
boot. A non-ESP or non-vfat partition does not receive the tag from this
rule. `/boot` still follows its normal device, fsck and local-fs dependencies;
missing or damaged media must be handled by that normal boot path.

The module does not wait for late partition discovery before udev starts.
If the selected partition is not visible then, the main system handles it.
Its rule stays in the initramfs `/etc`; it is not installed into the real-root
rules directory. No research snapshots or diagnostic files are collected.

## Validation

Run the shell behavior tests on the build host:

```sh
python3 -m unittest discover -s tests -p 'test_initramfs_earlyesp.py' -v
```

The tests use temporary sysfs/rule paths and a fake udev command; they do not
trigger host devices. They cover enablement, UUID selection, hook ordering,
trigger/settle failures and rule syntax when `udevadm verify` is available.
They do not replace a package build or a target boot test.

For target comparison, use the same boot image with the parameter disabled
and enabled, alternate at least three boots per group, and keep SELinux and
the main-system coldplug configuration identical. Record distinct boot IDs,
the `/init` start, `UserspaceTimestampMonotonic`, and the device/mount/target
`ActiveEnterTimestampMonotonic` values. Include initramfs overhead when
reporting time to `sysinit.target` or `multi-user.target`.

Check the ESP device links, `/boot`'s actual generated device dependency,
normal filesystem activation and required device functions. Also validate
missing/damaged ESPs, multiple disks and cold boots on the supported platform.

The initial RB3 Gen 2 experiment used a root-only initramfs and three warm
boots per configuration. The instrumented prototype added about 47 ms to
initramfs (difference of group medians) and brought the ESP device forward
by about 2.76 s relative to real-root PID1. Overall `/init` to sysinit improved
by 198 ms when subtracting group medians, but the median adjacent-pair gain
was only 66 ms. End-to-end ranges overlapped; this is not a stable boot-time
guarantee. The packaged version omits instrumentation and uses a bounded
queue wait, so it needs fresh target measurements.
