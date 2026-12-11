#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Exercise U-Boot's real FAT-backed EFI variables on a disposable host disk."""
import argparse
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from unittest.mock import patch
import uuid

import sync_esp_variables as sync


def expect(condition, message):
    if not condition:
        raise RuntimeError(message)


def make_disk(directory):
    # Build both files privately. mkfs and sfdisk only receive regular files
    # we have just created in this directory, never a caller's disks.
    disk = directory / "disk.img"
    with disk.open("xb") as out:
        out.truncate(72 << 20)
    subprocess.run(["sfdisk", "--no-reread", str(disk)], text=True, capture_output=True,
                   input="label: gpt\nstart=2048,size=131072,type=uefi\n", check=True)
    volume = directory / "fat.img"
    with volume.open("xb") as out:
        out.truncate(64 << 20)
    subprocess.run(["mkfs.fat", "-F", "32", str(volume)], check=True, capture_output=True)
    with volume.open("rb") as src, disk.open("r+b") as out:
        out.seek(1 << 20)
        shutil.copyfileobj(src, out)
    volume.unlink()
    return disk


def run_sandbox(uboot, dtb, directory, commands):
    result = subprocess.run(
        [str(uboot), "-d", str(dtb), "-c", "host bind 0 disk.img; " + commands],
        cwd=directory, env=dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy"),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=60)
    if result.returncode:
        raise RuntimeError(result.stdout)
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", result.stdout)


def hexdump(output, name):
    _, marker, section = output.partition(name + ":\n")
    expect(bool(marker), "U-Boot did not report " + name)
    rows = re.findall(r"^\s*[0-9a-f]{8}: ((?:[0-9a-f]{2} ){1,16})", section, re.M)
    expect(bool(rows), "U-Boot did not print " + name)
    return bytes.fromhex("".join(rows))


def check(uboot, dtb, directory):
    disk = make_disk(directory)

    def boot(commands):
        return run_sandbox(uboot, dtb, directory, commands)

    # Each invocation starts a new process with fresh guest RAM.
    boot("setenv -e -nv -bs -rt PipaProbe first-value; "
         "setenv -e -bs -rt PipaVolatile only-in-ram; "
         "efidebug boot add -b 6050 PipaTest host 0:1 /EFI/BOOT/BOOTAA64.EFI; "
         "efidebug boot order 6050")
    result = boot("efidebug boot dump; printenv -e BootOrder PipaProbe PipaVolatile; "
                  "fatls host 0:1")
    for marker in ("label: PipaTest", "Boot6050:", "first-value", "ubootefi.var"):
        expect(marker in result, marker + " missing after restart")
    expect("PipaVolatile:" not in result, "Volatile variable persisted")
    expect(hexdump(boot("printenv -e BootOrder"), "BootOrder") == b"\x50\x60",
           "Saved boot order changed")

    # Save an earlier disk, then get U-Boot itself to export a new canonical
    # snapshot. Recreate only Linux's four-byte efivarfs envelope on the host.
    baseline = directory / "baseline.img"
    shutil.copyfile(disk, baseline)
    result = boot("setenv -e -nv -bs -rt PipaProbe second-value; "
                  f"printenv -e -guid {sync.U_BOOT_GUID} VarToFile")
    export = hexdump(result, "VarToFile")
    os.replace(baseline, disk)
    expect("first-value" in boot("printenv -e PipaProbe"), "Baseline restore failed")
    variables = directory / "efivars"
    variables.mkdir()
    filename = variables / f"RTStorageVolatile-{sync.U_BOOT_GUID}"
    filename.write_bytes(struct.pack("<I", 6) + b"ubootefi.var\0")
    variable = variables / f"VarToFile-{sync.U_BOOT_GUID}"
    envelope = struct.pack("<I", 6) + export
    variable.write_bytes(envelope)
    destination = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        # Check destination guards with synthetic mount metadata. Nothing
        # on the host is mounted or written outside the temporary directory.
        dev = os.fstat(destination).st_dev
        majmin = f"{os.major(dev)}:{os.minor(dev)}"
        partuuid = uuid.uuid4()
        mount = {"source": "/dev/test", "fstype": "vfat", "fsroot": "/",
                 "options": "rw", "maj:min": majmin}
        part = {"parttype": sync.ESP_TYPE, "partuuid": str(partuuid), "maj:min": majmin}
        with patch.object(sync, "mounted_at", return_value=mount), patch.object(sync, "table", return_value=part):
            sync.check_esp(directory, destination, partuuid)
            try:
                sync.check_esp(directory, destination, uuid.uuid4())
            except ValueError:
                pass
            else:
                raise RuntimeError("Different ESP accepted")
        expect(sync.persist(destination, sync.snapshot(variables)), "Initial sync failed")
        expect(not sync.persist(destination, sync.snapshot(variables)), "Repeat sync wrote again")
        for bad in (envelope[:-1], envelope[:-1] + bytes([envelope[-1] ^ 1])):
            variable.write_bytes(bad)
            try:
                sync.snapshot(variables)
            except ValueError:
                pass
            else:
                raise RuntimeError("Invalid runtime snapshot accepted")
        expect((directory / sync.STORE).read_bytes() == export, "Valid snapshot changed")
    finally:
        os.close(destination)
    # Copy the sync helper's output onto FAT using U-Boot, without mounting
    # the test image or requiring root. This simulates a completed Linux sync.
    boot("host load hostfs - 4000000 ubootefi.var && "
         "fatwrite host 0:1 4000000 ubootefi.var ${filesize}")
    result = boot("printenv -e PipaProbe")
    expect("second-value" in result, "Firmware failed to restore the synced variable")
    # The upstream test calls the actual runtime functions after exit, then
    # waits indefinitely for a key to reset the sandbox. Stop that wait.
    command = 'host bind 0 disk.img; env set efi_selftest "variables at runtime"; bootefi selftest'
    try:
        result = subprocess.run(
            [str(uboot), "-d", str(dtb), "-c", command], cwd=directory, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=12,
            env=dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy"))
        output = result.stdout
    except subprocess.TimeoutExpired as timeout:
        output = timeout.stdout or b""
    for marker in (b"Boot services terminated", b"Executing 'variables at runtime' succeeded",
                   b"Summary: 0 failures"):
        expect(marker in output, "Sandbox EFI self-test failed: " + output.decode(errors="replace"))
    print("PASS: cold-process EFI variable and boot-order persistence, Linux snapshot "
          "round-trip, invalid snapshot rejection, repeat sync and EFI runtime self-test")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sandbox", type=Path, required=True, help="Pinned host sandbox u-boot ELF")
    parser.add_argument("--dtb", type=Path, required=True, help="Sandbox DTB")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pipa-esp-vars-") as name:
        check(args.sandbox.resolve(), args.dtb.resolve(), Path(name))


if __name__ == "__main__":
    main()
