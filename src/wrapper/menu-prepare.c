/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Experimental pipa RAM bridge. No device MMIO or persistent-storage writes. */
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <libfdt.h>
#include "layout.h"
#define HIDDEN __attribute__((visibility("hidden")))
extern unsigned char selector_entry[] HIDDEN, selector_end[] HIDDEN, dt_scratch[] HIDDEN;
extern unsigned char uboot_blob[] HIDDEN, uboot_end[] HIDDEN, fit_blob[] HIDDEN, fit_end[] HIDDEN;
extern unsigned char control_dtb[] HIDDEN, control_dtb_end[] HIDDEN, android_sha256[] HIDDEN;
extern unsigned char reference_dtb[] HIDDEN, reference_dtb_end[] HIDDEN;
extern void clean_range(void *, size_t) HIDDEN;
#define DT_BYTES 0x200000ULL
struct range { uint64_t start, size; };
static int valid(struct range a) { return a.size && a.start <= UINT64_MAX-a.size; }
static int overlap(struct range a, struct range b) {
    return !valid(a) || !valid(b) || (a.start<b.start+b.size && b.start<a.start+a.size);
}
static int cells64(const void *fdt,int node) {
    const fdt32_t *p; int len;
    p=fdt_getprop(fdt,node,"#address-cells",&len);
    if (!p || len!=4 || fdt32_to_cpu(*p)!=2) return 0;
    p=fdt_getprop(fdt,node,"#size-cells",&len);
    return p && len==4 && fdt32_to_cpu(*p)==2;
}
static int same_prop(const void *a,int an,const void *b,int bn,const char *key) {
    int al,bl; const void *av=fdt_getprop(a,an,key,&al),*bv=fdt_getprop(b,bn,key,&bl);
    return av && bv && al==bl && !memcmp(av,bv,al);
}
static int memory_node(const void *fdt) {
    int depth=-1,n=-1,result=-1,len; const char *v;
    while ((n=fdt_next_node(fdt,n,&depth))>=0) {
        v=fdt_getprop(fdt,n,"device_type",&len);
        if (v && len==7 && !memcmp(v,"memory",7)) {
            if (result>=0 || depth!=1) return -1;
            result=n;
        }
    }
    return result;
}
static int in_ram(const void *fdt,int memory,struct range area) {
    const fdt64_t *p; int len,i;
    if (!valid(area)) return 0;
    p=fdt_getprop(fdt,memory,"reg",&len);
    if (!p || len<=0 || len>24*16 || len%16) return 0;
    for(i=0;i<len/8;i+=2) {
        struct range bank={fdt64_to_cpu(p[i]),fdt64_to_cpu(p[i+1])};
        if (!valid(bank)) return 0;
        if(bank.start<=area.start && area.start+area.size<=bank.start+bank.size) return 1;
    }
    return 0;
}
static int outside_reserved(const void *fdt,struct range area) {
    int root,node,len,i,count; const fdt64_t *p;
    uint64_t a,n;
    count=fdt_num_mem_rsv(fdt); if(count<0 || count>256) return 0;
    for(i=0;i<count;i++) {
        if(fdt_get_mem_rsv(fdt,i,&a,&n) || overlap(area,(struct range){a,n})) return 0;
    }
    root=fdt_path_offset(fdt,"/reserved-memory");
    if(root<0 || !cells64(fdt,root)) return 0;
    p=fdt_getprop(fdt,root,"ranges",&len); if(p && len) return 0;
    fdt_for_each_subnode(node,fdt,root) {
        p=fdt_getprop(fdt,node,"reg",&len);
        if(!p) continue; /* Dynamic reservations are assigned by Linux. */
        if(len<=0 || len%16) return 0;
        for(i=0;i<len/8;i+=2)
            if(overlap(area,(struct range){fdt64_to_cpu(p[i]),fdt64_to_cpu(p[i+1])})) return 0;
    }
    return 1;
}
static int same_reserved(const void *a,const void *b) {
    int ar=fdt_path_offset(a,"/reserved-memory"),br=fdt_path_offset(b,"/reserved-memory");
    int n,m,count,i; char path[256]; uint64_t aa,as,ba,bs;
    if(ar<0 || br<0) return 0;
    fdt_for_each_subnode(n,a,ar) {
        if(fdt_get_path(a,n,path,sizeof(path))) return 0;
        m=fdt_path_offset(b,path);if(m<0) return 0;
        if(fdt_getprop(a,n,"reg",NULL) && !same_prop(a,n,b,m,"reg")) return 0;
    }
    count=fdt_num_mem_rsv(a);
    if(count!=fdt_num_mem_rsv(b)) return 0;
    for(i=0;i<count;i++) {
        if(fdt_get_mem_rsv(a,i,&aa,&as) || fdt_get_mem_rsv(b,i,&ba,&bs) || aa!=ba || as!=bs) return 0;
    }
    return 1;
}
static int initrd(const void *fdt,int chosen,struct range *r) {
    int al,bl; const fdt64_t *a=fdt_getprop(fdt,chosen,"linux,initrd-start",&al);
    const fdt64_t *b=fdt_getprop(fdt,chosen,"linux,initrd-end",&bl);
    if(!a && !b) { r->start=r->size=0; return PIPA_ANDROID_REQUIRES_INITRD ? -1:0; }
    if(!a || !b || al!=8 || bl!=8 || fdt64_to_cpu(*b)<=fdt64_to_cpu(*a)) return -1;
    *r=(struct range){fdt64_to_cpu(*a),fdt64_to_cpu(*b)-fdt64_to_cpu(*a)};
    return valid(*r) ? 1:-1;
}
HIDDEN void *prepare_menu(const void *original,uintptr_t android_image) {
    uintptr_t input=(uintptr_t)original;
    uint64_t end=(uintptr_t)selector_end;
    int sm,rm,cm,chosen,source_chosen,len,i,j,have_initrd;
    struct range old_initrd={0,0},source_tree={input,DT_BYTES};
    struct range areas[]={
        {PIPA_ANDROID_LOAD,0}, {PIPA_CONTROL_DTB,DT_BYTES}, {PIPA_LINUX_DTB,DT_BYTES},
        {PIPA_LINUX_LOAD,PIPA_LINUX_CAPACITY}, {PIPA_LINUX_INITRD,PIPA_INITRD_CAPACITY},
        {PIPA_UBOOT_ARENA_START,PIPA_UBOOT_ARENA_SIZE}};
    const void *value;
    const struct range framebuffer={0x9c000000,0x2300000};
    if(android_image!=PIPA_ANDROID_LOAD || end<=android_image) return NULL;
    areas[0].size=(end-android_image+0x1fffff)&~0x1fffffULL;
    if(areas[0].size>0x6000000 || !valid(areas[0]) || android_image+areas[0].size>0x100000000ULL) return NULL;
    if((input&7) || input<0x80000000ULL || input>0x100000000ULL-DT_BYTES) return NULL;
    if(overlap(framebuffer,source_tree)) return NULL;
    for(i=0;i<6;i++) if(overlap(areas[i],source_tree)) return NULL;
    if(fdt_check_header(original)) return NULL;
    len=fdt_totalsize(original);
    if(len<40 || len>DT_BYTES-4096 || fdt_check_full(original,len)) return NULL;
    if(fdt_check_full(reference_dtb,reference_dtb_end-reference_dtb) ||
       fdt_check_full(control_dtb,control_dtb_end-control_dtb)) return NULL;
    if(!cells64(original,0) || !same_prop(original,0,reference_dtb,0,"compatible") ||
       !same_prop(original,0,reference_dtb,0,"qcom,board-id")) return NULL;
    sm=memory_node(original);rm=memory_node(reference_dtb);cm=memory_node(control_dtb);
    if(sm<0 || rm<0 || cm<0 || !same_prop(original,sm,reference_dtb,rm,"reg") ||
       !same_prop(original,sm,control_dtb,cm,"reg")) return NULL;
    if(!same_reserved(original,reference_dtb) || !same_reserved(reference_dtb,original)) return NULL;
    source_chosen=fdt_path_offset(original,"/chosen"); if(source_chosen<0) return NULL;
    have_initrd=initrd(original,source_chosen,&old_initrd);
    if(have_initrd<0 || (have_initrd && !in_ram(original,sm,old_initrd))) return NULL;
    if(have_initrd && overlap(framebuffer,old_initrd)) return NULL;
    for(i=0;i<6;i++) {
        if(!in_ram(original,sm,areas[i]) || !outside_reserved(original,areas[i]) ||
           !outside_reserved(control_dtb,areas[i]) || (have_initrd && overlap(areas[i],old_initrd))) return NULL;
        for(j=i+1;j<6;j++) if(overlap(areas[i],areas[j])) return NULL;
    }
    if(uboot_end<=uboot_blob || uboot_end-uboot_blob>0x300000 ||
       fit_end<=fit_blob || fit_end-fit_blob>0x2000000) return NULL;
    if(fdt_open_into(control_dtb,dt_scratch,DT_BYTES)) return NULL;
    chosen=fdt_path_offset(dt_scratch,"/chosen"); if(chosen<0) return NULL;
    value=fdt_getprop(original,source_chosen,"bootargs",&len);
    if(!value || len<=0 || len>8192 || ((const char *)value)[len-1] ||
       fdt_setprop(dt_scratch,chosen,"bootargs",value,len)) return NULL;
    chosen=fdt_path_offset(dt_scratch,"/chosen");
    if(fdt_setprop_u64(dt_scratch,chosen,"linux,initrd-start",(uintptr_t)fit_blob) ||
       fdt_setprop_u64(dt_scratch,chosen,"linux,initrd-end",(uintptr_t)fit_end) ||
       fdt_setprop_u64(dt_scratch,chosen,"pipa,android-image",android_image) ||
       fdt_setprop_u64(dt_scratch,chosen,"pipa,android-fdt",input) ||
       fdt_setprop_u64(dt_scratch,chosen,"pipa,android-image-bytes",ORIGINAL_BYTES) ||
       fdt_setprop(dt_scratch,chosen,"pipa,android-sha256",android_sha256,32)) return NULL;
    if(fdt_pack(dt_scratch)) return NULL;
    len=fdt_totalsize(dt_scratch);
    if(len<40 || len>DT_BYTES || fdt_check_full(dt_scratch,len)) return NULL;
    memcpy((void *)(uintptr_t)PIPA_CONTROL_DTB,dt_scratch,len);
    clean_range((void *)(uintptr_t)PIPA_CONTROL_DTB,len);
    return (void *)(uintptr_t)PIPA_CONTROL_DTB;
}
