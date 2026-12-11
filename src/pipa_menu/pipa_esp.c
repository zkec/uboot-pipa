// SPDX-License-Identifier: GPL-2.0-or-later
/* Load EFI boot options and the AArch64 default from the internal pipa ESP. */
#include <blk.h>
#include <command.h>
#include <dm.h>
#include <dm/device-internal.h>
#include <efi_device_path.h>
#include <efi_loader.h>
#include <fat.h>
#include <linux/libfdt.h>
#include <malloc.h>
#include <part.h>
#include <scsi.h>
#include <asm/global_data.h>
#include <asm/unaligned.h>
#include "pipa_direct.h"

DECLARE_GLOBAL_DATA_PTR;

static bool has_disks(struct udevice *controller)
{
	struct udevice *disk;

	device_foreach_child(disk, controller)
		if (device_get_uclass_id(disk) == UCLASS_BLK)
			return true;
	return false;
}

static int find_esp(struct blk_desc **selected, int *part)
{
	struct udevice *host, *controller, *disk, *partition;
	struct uclass *uc;
	int ret;

	*selected = NULL;
	ret = uclass_get(UCLASS_SCSI, &uc);
	if (ret)
		return ret;
	uclass_foreach_dev(controller, uc) {
		host = dev_get_parent(controller);
		if (!host || device_get_uclass_id(host) != UCLASS_UFS)
			continue;
		/* Repeated scsi_scan() unbinds live EFI handles. Enumerate each
		 * UFS controller once, and inspect its partition children. */
		if (!has_disks(controller)) {
			ret = scsi_scan_dev(controller, false);
			if (ret)
				return ret;
		}
		device_foreach_child(disk, controller) {
			struct blk_desc *desc;

			if (device_get_uclass_id(disk) != UCLASS_BLK)
				continue;
			ret = device_probe(disk);
			if (ret)
				return ret;
			desc = dev_get_uclass_plat(disk);
			if (desc->part_type != PART_TYPE_EFI || desc->removable)
				continue;
			device_foreach_child(partition, disk) {
				struct disk_part *p;

				if (device_get_uclass_id(partition) != UCLASS_PARTITION)
					continue;
				p = dev_get_uclass_plat(partition);
				if (!(p->gpt_part_info.bootable & PART_EFI_SYSTEM_PARTITION))
					continue;
				if (*selected)
					return -ENOTUNIQ;
				*selected = desc;
				*part = p->partnum;
			}
		}
	}
	if (!*selected)
		return -ENOENT;
	return fat_register_device(*selected, *part);
}

static efi_status_t fallback(struct blk_desc *desc, int part, efi_handle_t *handle)
{
	struct efi_device_path *dp, *file;
	efi_status_t status;

	dp = efi_dp_from_part(desc, part);
	if (!dp)
		return EFI_OUT_OF_RESOURCES;
	file = efi_dp_from_file(dp, "/EFI/BOOT/BOOTAA64.EFI");
	efi_free_pool(dp);
	if (!file)
		return EFI_OUT_OF_RESOURCES;
	status = EFI_CALL(efi_load_image(true, efi_root, file, NULL, 0, handle));
	efi_free_pool(file);
	return status;
}

/* gd->fdt_blob remains U-Boot's control tree and ABL's Android tree is
 * untouched. Rebuild the OS copy on every attempt, including after return. */
static void *os_tree(void)
{
	const void *ctrl = gd->fdt_blob;
	int len, node = fdt_path_offset(ctrl, "/chosen"), prop, next, child;
	const void *addr = fdt_getprop(ctrl, node, "pipa,os-fdt", &len);
	void *os;

	if (!addr || len != 8)
		return NULL;
	os = (void *)(uintptr_t)get_unaligned_be64(addr);
	if (fdt_open_into(ctrl, os, PIPA_FDT_SPACE))
		return NULL;
	node = fdt_path_offset(os, "/chosen");
	for (prop = fdt_first_property_offset(os, node); prop >= 0; prop = next) {
		const char *key;

		/* fdt_next_property_offset() requires a live property. */
		next = fdt_next_property_offset(os, prop);
		if (!fdt_getprop_by_offset(os, prop, &key, NULL))
			return NULL;
		if (!strncmp(key, "pipa,", 5) || !strcmp(key, "bootargs") ||
		    !strcmp(key, "linux,initrd-start") || !strcmp(key, "linux,initrd-end")) {
			if (fdt_nop_property(os, node, key))
				return NULL;
		}
	}
	/* fdt_path_offset(".../framebuffer") can also match framebuffer@ADDR.
	 * Preserve that board node and remove only our exact synthetic node. */
	fdt_for_each_subnode(child, os, node) {
		const char *name = fdt_get_name(os, child, NULL);

		if (name && !strcmp(name, "framebuffer")) {
			if (fdt_nop_node(os, child))
				return NULL;
			break;
		}
	}
	return fdt_pack(os) ? NULL : os;
}

int pipa_esp_boot(struct blk_desc *desc, int part, void *fdt)
{
	efi_handle_t handle;
	void *options = NULL;
	efi_status_t status;

	if (efi_system_partition.uclass_id != UCLASS_INVALID &&
	    (efi_system_partition.uclass_id != desc->uclass_id ||
	     efi_system_partition.devnum != desc->devnum || efi_system_partition.part != part)) {
		puts("EFI system partition changed. Restart before retrying.\n");
		return CMD_RET_FAILURE;
	}
	efi_system_partition.uclass_id = desc->uclass_id;
	efi_system_partition.devnum = desc->devnum;
	efi_system_partition.part = part;
	status = efi_init_obj_list();
	if (status != EFI_SUCCESS)
		goto fail;
	/* Only fallback when loading failed. Never restart a returned EFI app. */
	status = efi_bootmgr_load(&handle, &options);
	if (status != EFI_SUCCESS) {
		options = NULL;
		status = fallback(desc, part, &handle);
		if (status != EFI_SUCCESS)
			goto fail;
	}
	status = efi_install_fdt(fdt);
	if (status != EFI_SUCCESS) {
		if (EFI_CALL(efi_unload_image(handle)) == EFI_SUCCESS)
			free(options);
		goto fail;
	}
	status = do_bootefi_exec(handle, options);
	if (status == EFI_SUCCESS)
		return CMD_RET_SUCCESS;
fail:
	printf("ESP boot failed (%lx)\n", status & ~EFI_ERROR_MASK);
	return CMD_RET_FAILURE;
}

static int do_pipa_esp(struct cmd_tbl *cmdtp, int flags, int argc, char *const argv[])
{
	struct blk_desc *desc;
	void *fdt;
	int ret, part = 0;

	ret = find_esp(&desc, &part);
	if (ret) {
		printf("Cannot select one internal GPT/FAT ESP (%d)\n", ret);
		return CMD_RET_FAILURE;
	}
	fdt = os_tree();
	if (!fdt)
		return CMD_RET_FAILURE;
	return pipa_esp_boot(desc, part, fdt);
}

U_BOOT_CMD(pipa_esp, 1, 0, do_pipa_esp, "boot an EFI application from the internal ESP", "");
