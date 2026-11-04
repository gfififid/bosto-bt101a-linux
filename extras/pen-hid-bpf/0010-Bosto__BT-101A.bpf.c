// SPDX-License-Identifier: GPL-2.0-only
/* Bosto BT-101A Touch: expose both barrel buttons in physical order
 * (near the nib = primary; farther away = secondary) and correct the duplicate
 * X usage in report 02.
 * The original descriptor must match byte for byte. No reports are sent.
 */
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wmissing-declarations"
#include "vmlinux.h"
#pragma clang diagnostic pop
/* Old libbpf headers otherwise conflict with the kernel 7.0+ kfunc. */
#define bpf_stream_vprintk __bosto_unused_bpf_stream_vprintk
#include <bpf/bpf_tracing.h>
#undef bpf_stream_vprintk
#include "bosto_descriptor.h"

extern __u8 *hid_bpf_get_data(struct hid_bpf_ctx *ctx, unsigned int offset,
                            const size_t __sz) __ksym;

/* udev-hid-bpf's documented BTF device matching interface. */
union {
    struct {
        __uint(name, 0);
        __uint(bus, 0x03);
        __uint(group, 0x01);
        __uint(vid, 0x0ed1);
        __uint(pid, 0x7821);
    } bosto;
} _device_ids SEC(".hid_bpf_config");

struct hid_bpf_probe_args {
    unsigned int hid;
    unsigned int rdesc_size;
    unsigned char rdesc[4096];
    int retval;
};

SEC("struct_ops/hid_rdesc_fixup")
int BPF_PROG(bosto_bt101a_rdesc_fixup, struct hid_bpf_ctx *hctx)
{
    __u8 *data = hid_bpf_get_data(hctx, 0, BOSTO_RDESC_FIXED_SIZE);
    if (!data)
        return 0;
    return bosto_descriptor_fixup(data, hctx->size);
}

SEC(".struct_ops.link")
struct hid_bpf_ops bosto_bt101a = {
    .hid_rdesc_fixup = (void *)bosto_bt101a_rdesc_fixup,
};

SEC("syscall")
int probe(struct hid_bpf_probe_args *ctx)
{
    ctx->retval = bosto_descriptor_matches(ctx->rdesc, ctx->rdesc_size) ? 0 : -22;
    return 0;
}

char _license[] SEC("license") = "GPL";
