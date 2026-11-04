// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "bosto_descriptor.h"

int main(void)
{
    unsigned char data[4096];
    memset(data, 0xcc, sizeof(data));
    memcpy(data, bosto_original_descriptor, BOSTO_RDESC_ORIGINAL_SIZE);
    assert(bosto_descriptor_fixup(data, BOSTO_RDESC_ORIGINAL_SIZE) == 462);
    assert(data[15] == 0x5a); /* bit1, farther button, is Secondary Barrel Switch */
    assert(data[17] == 0x45); /* bit2 remains Eraser */
    assert(memcmp(data + 22, "\x09\x44", 2) == 0); /* bit5, near button, is primary */
    assert(data[31] == 6); /* six flag bits */
    assert(data[35] == 2); /* two remaining padding bits */
    assert(memcmp(data + 188, "\x0b\x30\x00\x0d\x00", 5) == 0);
    assert(data[462] == 0xcc);
    for (unsigned int i = 0; i < 457; ++i) {
        if (i == 15 || i == 29 || i == 33 || i == 186 || i == 187)
            continue;
        assert(data[i < 22 ? i : i < 188 ? i + 2 : i + 5] == bosto_original_descriptor[i]);
    }
    /* No repeat patch and no writes on an unknown revision or wrong size. */
    assert(bosto_descriptor_fixup(data, 462) == 0);
    for (unsigned int i = 0; i < 457; ++i) {
        memcpy(data, bosto_original_descriptor, 457);
        data[i] ^= 1;
        unsigned char before[4096];
        memcpy(before, data, sizeof(data));
        assert(bosto_descriptor_fixup(data, 457) == 0);
        assert(memcmp(before, data, sizeof(data)) == 0);
    }
    memcpy(data, bosto_original_descriptor, 457);
    assert(bosto_descriptor_fixup(data, 456) == 0);
    assert(bosto_descriptor_fixup(data, 458) == 0);
    puts("Descriptor guard, button usage, pressure usage and untouched fields: PASS");
    return 0;
}
