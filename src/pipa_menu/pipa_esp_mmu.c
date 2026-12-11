// SPDX-License-Identifier: GPL-2.0-or-later
/* Identity translations for EFI on SM8250. initr_caches runs before malloc.
 * Build the primary and emergency tables from the same sparse map before
 * enabling the MMU, so firmware-owned DDR never becomes ordinary memory.
 */
#include <asm/armv8/mmu.h>
#include <asm/global_data.h>
#include <asm/unaligned.h>
#include <cpu_func.h>
#include <linux/errno.h>
#include <linux/libfdt.h>
#include <linux/sizes.h>
#include <sort.h>
#include <vsprintf.h>
#include "pipa_direct.h"
#include "pipa_esp_windows.h"

DECLARE_GLOBAL_DATA_PTR;

#define GRANULE SZ_4K
#define DDR_BASE 0x80000000ULL
#define PA_LIMIT (1ULL << 48)
#define XN (PTE_BLOCK_PXN | PTE_BLOCK_UXN)
#define DEVICE (PTE_BLOCK_MEMTYPE(MT_DEVICE_NGNRNE) | PTE_BLOCK_NON_SHARE | XN)
#define NORMAL (PTE_BLOCK_MEMTYPE(MT_NORMAL) | PTE_BLOCK_INNER_SHARE)
#define SHARED (PTE_BLOCK_MEMTYPE(MT_NORMAL_NC) | PTE_BLOCK_INNER_SHARE | XN)

struct window { u64 begin, end; };
/* Fail closed on unusually fragmented device trees. Never truncate a list. */
static struct window holes[512];
static struct mm_region regions[512];
static unsigned int hole_count, region_count;

/* Exact pipa resources used by simplefb, RPMh command DB and Qualcomm SMEM.
 * All other fixed DDR reservations remain unmapped. */
static const struct window shared[] = {
	{PIPA_FB_BASE, PIPA_FB_BASE + PIPA_FB_SIZE},
	{PIPA_CMD_DB_BASE, PIPA_CMD_DB_BASE + PIPA_CMD_DB_SIZE},
	{PIPA_SMEM_BASE, PIPA_SMEM_BASE + PIPA_SMEM_SIZE},
};

static int order(const void *a, const void *b)
{
	const struct window *x = a, *y = b;
	return (x->begin > y->begin) - (x->begin < y->begin);
}

static int exclude(u64 start, u64 bytes)
{
	struct window h;
	unsigned int i;

	if (!bytes || start >= PA_LIMIT || bytes > PA_LIMIT - start)
		return -EINVAL;
	h.begin = ALIGN_DOWN(start, GRANULE);
	h.end = ALIGN(start + bytes, GRANULE);
	for (i = 0; i < hole_count; i++)
		if (h.begin == holes[i].begin && h.end == holes[i].end)
			return 0;
	if (hole_count == ARRAY_SIZE(holes))
		return -E2BIG;
	holes[hole_count++] = h;
	return 0;
}

static int exclude_firmware(const void *dt)
{
	int i, node, len, count = fdt_num_mem_rsv(dt);
	int bus = fdt_path_offset(dt, "/reserved-memory");
	u64 base, bytes;
	const u8 *reg;

	if (count < 0 || bus < 0 || fdt_address_cells(dt, bus) != 2 ||
	    fdt_size_cells(dt, bus) != 2)
		return -EINVAL;
	for (i = 0; i < count; i++)
		if (fdt_get_mem_rsv(dt, i, &base, &bytes) || exclude(base, bytes))
			return -EINVAL;
	fdt_for_each_subnode(node, dt, bus) {
		reg = fdt_getprop(dt, node, "reg", &len);
		if (!reg)
			continue;
		if (!len || len % 16)
			return -EINVAL;
		for (i = 0; i < len; i += 16)
			if (exclude(get_unaligned_be64(reg + i),
				    get_unaligned_be64(reg + i + 8)))
				return -EINVAL;
	}
	return 0;
}

static bool matches(const void *dt, int node, const struct window *w)
{
	int len;
	const u8 *reg = fdt_getprop(dt, node, "reg", &len);
	return reg && len == 16 && get_unaligned_be64(reg) == w->begin &&
		get_unaligned_be64(reg + 8) == w->end - w->begin;
}

static int add(u64 start, u64 end, u64 attrs)
{
	if (start >= end)
		return 0;
	if (region_count + 1 >= ARRAY_SIZE(regions))
		return -E2BIG;
	regions[region_count++] = (struct mm_region){
		.virt = start, .phys = start, .size = end - start, .attrs = attrs,
	};
	return 0;
}

static bool normally_mapped(u64 addr, u64 bytes)
{
	unsigned int i;
	for (i = 0; i < region_count; ++i) {
		const struct mm_region *r = &regions[i];
		if (r->attrs == NORMAL && addr >= r->phys && bytes <= r->size &&
		    addr - r->phys <= r->size - bytes)
			return true;
	}
	return false;
}

/* Use the exact current handoff, already fully validated by pipa_prepare_fdt.
 * Called while translation remains disabled. Returns the number of regions. */
int pipa_esp_build_mmu_map(const void *dt, const void *live)
{
	int node, count, i, len, smem;
	bool allow[ARRAY_SIZE(shared)] = { true, false, false };
	const u8 *banks, *ref;
	const struct pipa_directory *dir;
	u64 base;
	unsigned int j, k;

	region_count = hole_count = 0;
	if (exclude_firmware(dt) || exclude_firmware(live))
		return -EINVAL;
	if (!matches(dt, fdt_path_offset(dt, "/chosen/framebuffer"), &shared[0]))
		return -EINVAL;

	node = fdt_node_offset_by_compatible(dt, -1, "qcom,cmd-db");
	if (node >= 0) {
		if (!matches(dt, node, &shared[1]) ||
		    fdt_parent_offset(dt, node) != fdt_path_offset(dt, "/reserved-memory"))
			return -EINVAL;
		allow[1] = true;
	}
	smem = fdt_node_offset_by_compatible(dt, -1, "qcom,smem");
	if (smem >= 0) {
		ref = fdt_getprop(dt, smem, "memory-region", &len);
		if (!ref || len != 4)
			return -EINVAL;
		node = fdt_node_offset_by_phandle(dt, get_unaligned_be32(ref));
		if (!matches(dt, node, &shared[2]) ||
		    fdt_parent_offset(dt, node) != fdt_path_offset(dt, "/reserved-memory"))
			return -EINVAL;
		allow[2] = true;
	}
	for (k = 0; k < ARRAY_SIZE(shared); k++) {
		const struct window *w = &shared[k];
		/* Do not map a shared aperture overlapping an unrelated carveout. */
		if (allow[k])
			for (j = 0; j < hole_count; j++)
				if (w->begin < holes[j].end && holes[j].begin < w->end &&
				    (w->begin != holes[j].begin || w->end != holes[j].end))
					return -EINVAL;
		if (exclude(w->begin, w->end - w->begin))
			return -E2BIG;
	}
	qsort(holes, hole_count, sizeof(holes[0]), order);
	if (add(GRANULE, DDR_BASE, DEVICE))
		return -E2BIG;
	for (k = 0; k < ARRAY_SIZE(shared); k++)
		if (allow[k] && add(shared[k].begin, shared[k].end, SHARED))
			return -E2BIG;

	banks = fdt_getprop(dt, fdt_path_offset(dt, "/memory"), "reg", &len);
	if (!banks || len <= 0 || len % 16 || len / 16 > CONFIG_NR_DRAM_BANKS)
		return -EINVAL;
	count = len / 16;
	for (i = 0; i < count; i++) {
		u64 start = get_unaligned_be64(banks + i * 16);
		u64 size = get_unaligned_be64(banks + i * 16 + 8);
		u64 end;
		if (start < DDR_BASE || start >= PA_LIMIT || !size || size > PA_LIMIT - start)
			return -EINVAL;
		end = ALIGN_DOWN(start + size, GRANULE);
		start = ALIGN(start, GRANULE);
		for (j = 0; j < hole_count && start < end && holes[j].begin < end; j++) {
			if (holes[j].end <= start)
				continue;
			if (add(start, holes[j].begin, NORMAL))
				return -E2BIG;
			start = holes[j].end;
		}
		if (add(start, end, NORMAL))
			return -E2BIG;
	}
	node = fdt_path_offset(dt, "/chosen");
	ref = fdt_getprop(dt, node, "pipa,android-load", &len);
	if (!ref || len != 8)
		return -EINVAL;
	base = get_unaligned_be64(ref);
	if (!normally_mapped(base, PIPA_DIRECTORY_OFFSET + sizeof(*dir)))
		return -ERANGE;
	dir = (const void *)(uintptr_t)(base + PIPA_DIRECTORY_OFFSET);
	if (!normally_mapped(base, dir->total_size) ||
	    !normally_mapped(dir->control_dtb, PIPA_FDT_SPACE) ||
	    !normally_mapped(dir->linux_dtb, PIPA_FDT_SPACE) ||
	    !normally_mapped(dir->uboot_arena_start, dir->uboot_arena_size) ||
	    !normally_mapped((uintptr_t)dt, fdt_totalsize(dt)) ||
	    !normally_mapped((uintptr_t)live, fdt_totalsize(live)))
		return -ERANGE;
	regions[region_count] = (struct mm_region){0};
	/* U-Boot get_tcr() and setup_pgtables() both read this pointer. */
	mem_map = regions;
	return region_count;
}

void pipa_esp_enable_caches(void)
{
	const void *dt = gd->fdt_blob;
	int node = fdt_path_offset(dt, "/chosen"), len;
	const u8 *p = fdt_getprop(dt, node, "pipa,android-fdt", &len);
	const void *live;
	int ret;

	if (!p || len != 8)
		panic("Missing original pipa device tree");
	live = (const void *)(uintptr_t)get_unaligned_be64(p);
	ret = pipa_esp_build_mmu_map(dt, live);
	if (ret < 0 || !gd->arch.tlb_size ||
	    !normally_mapped(gd->arch.tlb_addr, gd->arch.tlb_size))
		panic("Cannot build pipa EFI tables in mapped RAM (%d)", ret);

	/* dcache_enable installs both tables, programs TTBR/TCR/MAIR, then
	 * enables translation and D-cache. Android OS_GO later disables them. */
	icache_enable();
	dcache_enable();
}
