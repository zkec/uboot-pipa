/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef PIPA_REBOOT_POLICY_H
#define PIPA_REBOOT_POLICY_H

/* PM8150 has a PON spare register, not Sheng's PM8550 SDAM cell.
 * Linux drivers/power/reset/qcom-pon.c defines PON_SOFT_RB_SPARE=0x8f
 * and GEN2_REASON_SHIFT=1 for qcom,pm8998-pon. Pipa's upstream DT
 * supplies PON base 0x800 and mode-bootloader=2. Keep bit 0 intact.
 */
#define PIPA_PON_REASON_REG 0x88f
#define PIPA_PON_REASON_MASK 0xfe
#define PIPA_PON_BOOTLOADER_VALUE (2 << 1)

static int pipa_property_u32(const void *fdt, int node, const char *name,
                             unsigned int expected)
{
    int len;
    const fdt32_t *p = fdt_getprop(fdt, node, name, &len);

    return p && len == 4 && fdt32_to_cpu(*p) == expected;
}

static int pipa_node_enabled(const void *fdt, int node)
{
    int len;
    const char *p;

    while (node >= 0) {
        p = fdt_getprop(fdt, node, "status", &len);
        if (p && !((len == 5 && !memcmp(p, "okay", 5)) ||
                   (len == 3 && !memcmp(p, "ok", 3))))
            return 0;
        node = fdt_parent_offset(fdt, node);
    }
    return 1;
}

/* Resolve only the exact source-verified Pipa PMIC path. A different DT,
 * ambiguous PON node, changed mode value or disabled device fails closed.
 * No MMIO, PMIC access or state changes take place in this function.
 */
static int pipa_reboot_pmic_node(const void *fdt)
{
    int pon, pmic, len;
    const fdt32_t *p;

    if (fdt_check_header(fdt) ||
        fdt_node_check_compatible(fdt, 0, "xiaomi,pipa") ||
        fdt_node_check_compatible(fdt, 0, "qcom,sm8250"))
        return -1;
    pon = fdt_node_offset_by_compatible(fdt, -1, "qcom,pm8998-pon");
    if (pon < 0 ||
        fdt_node_offset_by_compatible(fdt, pon, "qcom,pm8998-pon") >= 0 ||
        !pipa_node_enabled(fdt, pon) ||
        !pipa_property_u32(fdt, pon, "reg", 0x800) ||
        !pipa_property_u32(fdt, pon, "mode-bootloader", 2))
        return -1;
    pmic = fdt_parent_offset(fdt, pon);
    if (pmic < 0 || fdt_node_check_compatible(fdt, pmic, "qcom,pm8150") ||
        fdt_node_check_compatible(fdt, pmic, "qcom,spmi-pmic"))
        return -1;
    p = fdt_getprop(fdt, pmic, "reg", &len);
    if (!p || len != 8 || fdt32_to_cpu(p[0]) != 0 ||
        fdt32_to_cpu(p[1]) != 0)
        return -1;
    return pmic;
}
#endif
