// SPDX-License-Identifier: GPL-2.0-or-later
/* QEMU virt has no pipa UFS. Supply its virtio ESP and virtual board DT. */
#include <blk.h>
#include <command.h>
#include <fat.h>
#include <part.h>
#include <asm/global_data.h>

DECLARE_GLOBAL_DATA_PTR;
int pipa_esp_boot(struct blk_desc *desc, int part, void *fdt);

static int do_test_esp(struct cmd_tbl *cmdtp, int flag, int argc, char *const argv[])
{
	struct disk_partition info;
	struct blk_desc *desc;

	if (blk_get_device_by_str("virtio", "0", &desc) < 0 ||
	    part_get_info(desc, 1, &info) ||
	    !(info.bootable & PART_EFI_SYSTEM_PARTITION) || fat_register_device(desc, 1))
		return CMD_RET_FAILURE;
	return pipa_esp_boot(desc, 1, (void *)gd->fdt_blob);
}

U_BOOT_CMD(pipa_test_esp, 1, 0, do_test_esp, "exercise the pipa ESP handoff on QEMU", "");
