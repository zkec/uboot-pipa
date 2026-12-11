// SPDX-License-Identifier: GPL-2.0-or-later
/* Only safe page-aligned RAM enters the EFI allocator. The stock kernel and
 * its live ABL handoff must survive an EFI application returning to the menu. */
#include <alist.h>
#include <asm/global_data.h>
#include <asm/unaligned.h>
#include <efi.h>
#include <lmb.h>
#include <linux/kernel.h>
#include <linux/libfdt.h>
#include <vsprintf.h>
#include <sort.h>
#include "pipa_direct.h"
#include "pipa_esp_windows.h"

DECLARE_GLOBAL_DATA_PTR;

struct hole { u64 start, end; };

static int order_holes(const void *a, const void *b)
{
	const struct hole *x = a, *y = b;

	return (x->start > y->start) - (x->start < y->start);
}

static void exclude(struct alist *holes, u64 start, u64 size)
{
	struct hole h;

	if (!size || start > U64_MAX - size || start + size > U64_MAX - EFI_PAGE_MASK)
		panic("Invalid EFI memory exclusion");
	h.start = ALIGN_DOWN(start, EFI_PAGE_SIZE);
	h.end = ALIGN(start + size, EFI_PAGE_SIZE);
	if (!alist_add(holes, h))
		panic("Cannot allocate EFI memory exclusions");
}

static u64 cell(const void *dt, int node, const char *key)
{
	int len;
	const void *prop = fdt_getprop(dt, node, key, &len);

	if (!prop || len != sizeof(u64))
		panic("Missing handoff property %s", key);
	return get_unaligned_be64(prop);
}

static void firmware_exclusions(const void *dt, struct alist *holes)
{
	int i, node, len, bus = fdt_path_offset(dt, "/reserved-memory");
	u64 addr, size;
	const u8 *reg;

	for (i = 0; i < fdt_num_mem_rsv(dt); ++i) {
		if (fdt_get_mem_rsv(dt, i, &addr, &size))
			panic("Invalid EFI memory reservation");
		exclude(holes, addr, size);
	}
	if (bus < 0 || fdt_address_cells(dt, bus) != 2 || fdt_size_cells(dt, bus) != 2)
		panic("Invalid reserved-memory bus");
	fdt_for_each_subnode(node, dt, bus) {
		reg = fdt_getprop(dt, node, "reg", &len);
		if (!reg)
			continue; /* Kernel-assigned dynamic reservation. */
		if (len <= 0 || len % 16)
			panic("Invalid reserved-memory tuple");
		for (i = 0; i < len; i += 16)
			exclude(holes, get_unaligned_be64(reg + i), get_unaligned_be64(reg + i + 8));
	}
}

static void add_gap(u64 start, u64 end)
{
	if (start < end && lmb_add(start, end - start))
		panic("Cannot add pipa EFI memory");
}

void lmb_arch_add_memory(void)
{
	const void *dt = gd->fdt_blob;
	int chosen = fdt_path_offset(dt, "/chosen"), orig_chosen, i;
	u64 base = cell(dt, chosen, "pipa,android-load");
	const u8 *image = (const void *)(uintptr_t)base;
	const void *orig = (const void *)(uintptr_t)cell(dt, chosen, "pipa,android-fdt");
	const struct pipa_directory *d = (const void *)(image + PIPA_DIRECTORY_OFFSET);
	struct alist holes;
	struct hole *h;

	if (!alist_init_struct(&holes, struct hole))
		panic("Cannot initialize pipa EFI memory map");
	exclude(&holes, PIPA_FB_BASE, PIPA_FB_SIZE);
	exclude(&holes, PIPA_CMD_DB_BASE, PIPA_CMD_DB_SIZE);
	exclude(&holes, PIPA_SMEM_BASE, PIPA_SMEM_SIZE);
	firmware_exclusions(dt, &holes);
	firmware_exclusions(orig, &holes);
	exclude(&holes, base, get_unaligned_le64(image + 16));
	exclude(&holes, (uintptr_t)orig, fdt_totalsize(orig));
	exclude(&holes, d->control_dtb, PIPA_FDT_SPACE);
	exclude(&holes, cell(dt, chosen, "pipa,os-fdt"), PIPA_FDT_SPACE);
	orig_chosen = fdt_path_offset(orig, "/chosen");
	if (fdt_getprop(orig, orig_chosen, "linux,initrd-start", NULL)) {
		u64 start = cell(orig, orig_chosen, "linux,initrd-start");
		u64 end = cell(orig, orig_chosen, "linux,initrd-end");

		exclude(&holes, start, end - start);
	}
	qsort(holes.data, holes.count, sizeof(*h), order_holes);
	for (i = 0; i < CONFIG_NR_DRAM_BANKS; ++i) {
		u64 start = ALIGN(gd->dram[i].start, EFI_PAGE_SIZE);
		u64 end = ALIGN_DOWN(gd->dram[i].start + gd->dram[i].size, EFI_PAGE_SIZE);

		alist_for_each(h, &holes) {
			if (start >= end || h->start >= end)
				break;
			if (h->end <= start)
				continue;
			add_gap(start, h->start);
			start = h->end;
		}
		add_gap(start, end);
	}
	alist_uninit(&holes);
	/* Generic LMB init subsequently reserves U-Boot's stack/heap/text in
	 * its validated relocation arena and creates the EFI runtime descriptors. */
}
