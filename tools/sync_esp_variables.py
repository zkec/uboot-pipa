#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Persist the ESP profile's current U-Boot EFI runtime variables from Linux."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import uuid
import zlib

EFIVARS = Path("/sys/firmware/efi/efivars")
U_BOOT_GUID = "b2ac5fc9-92b7-4acd-aeac-11e818c3130c"
ESP_TYPE = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
STORE = "ubootefi.var"
HEADER = struct.Struct("<QQII")


def table(command, key):
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    rows = json.loads(result.stdout)[key]
    if len(rows) != 1:
        raise ValueError("Expected exactly one result from " + command[0])
    return rows[0]


def mounted_at(path):
    return table(["findmnt", "--json", "--mountpoint", str(path), "--output",
                  "SOURCE,FSTYPE,FSROOT,OPTIONS,MAJ:MIN"], "filesystems")


def check_esp(path, directory, expected):
    mount = mounted_at(path)
    dev = os.fstat(directory).st_dev
    if (mount["fstype"] != "vfat" or mount["fsroot"] != "/" or
            "rw" not in mount["options"].split(",") or
            mount["maj:min"] != f"{os.major(dev)}:{os.minor(dev)}"):
        raise ValueError("The destination must be the root of a mounted writable FAT ESP")
    part = table(["lsblk", "--json", "--nodeps", "--output", "PARTTYPE,PARTUUID,MAJ:MIN",
                  "--", mount["source"]], "blockdevices")
    if (part["maj:min"] != mount["maj:min"] or part["parttype"] != ESP_TYPE or
            not part["partuuid"] or uuid.UUID(part["partuuid"]) != expected):
        raise ValueError("Mount does not match the ESP type and the specified partition UUID")


def read_variable(directory, name):
    # Linux prepends the attributes as a little-endian u32. These two runtime
    # variables have BOOTSERVICE_ACCESS | RUNTIME_ACCESS, and are volatile.
    data = (directory / f"{name}-{U_BOOT_GUID}").read_bytes()
    if data[:4] != struct.pack("<I", 6):
        raise ValueError(f"Unexpected efivarfs attributes for {name}")
    return data[4:]


def snapshot(directory):
    if read_variable(directory, "RTStorageVolatile") != STORE.encode() + b"\x00":
        raise ValueError("Firmware advertises a different variable store")
    image = read_variable(directory, "VarToFile")
    if len(image) < HEADER.size:
        raise ValueError("Truncated EFI variables header")
    reserved, magic, length, crc = HEADER.unpack_from(image)
    if (reserved or magic != 0x0161566966456255 or length != len(image) or
            zlib.crc32(image[HEADER.size:]) != crc):
        raise ValueError("Invalid U-Boot variable store header, length or CRC")
    return image


def persist(directory, image):
    # Keep the directory pinned across rename and flush even if its mount
    # point is moved. Keep the previous snapshot if a write fails.
    root = Path(f"/proc/self/fd/{directory}")
    target = root / STORE
    if target.exists() and target.read_bytes() == image:
        return False
    fd, name = tempfile.mkstemp(dir=root, prefix=".ubootefi-")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(image)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, target)
        os.fsync(directory)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--esp", required=True, type=Path, help="The ESP mount point")
    parser.add_argument("--partuuid", required=True, type=uuid.UUID,
                        help="GPT partition UUID of the internal ESP used by U-Boot")
    args = parser.parse_args()
    try:
        path = args.esp.resolve(strict=True)
        if mounted_at(EFIVARS)["fstype"] != "efivarfs":
            raise ValueError("Linux must be EFI-booted with efivarfs mounted")
        directory = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            check_esp(path, directory, args.partuuid)
            changed = persist(directory, snapshot(EFIVARS))
        finally:
            os.close(directory)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Variable sync failed: {error}\n")
    print("Saved U-Boot EFI variables to the ESP." if changed else "ESP already up to date.")


if __name__ == "__main__":
    main()
