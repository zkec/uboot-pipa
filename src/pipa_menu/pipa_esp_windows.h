// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef PIPA_ESP_WINDOWS_H
#define PIPA_ESP_WINDOWS_H

/* Per-device firmware apertures. Never give these pages to EFI allocators. */
#define PIPA_FB_BASE 0x9c000000ULL
#define PIPA_FB_SIZE 0x02300000ULL
#define PIPA_CMD_DB_BASE 0x80860000ULL
#define PIPA_CMD_DB_SIZE 0x00020000ULL
#define PIPA_SMEM_BASE 0x80900000ULL
#define PIPA_SMEM_SIZE 0x00200000ULL
#endif
