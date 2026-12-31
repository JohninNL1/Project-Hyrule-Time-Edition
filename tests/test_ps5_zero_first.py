"""Run the actual PS5 commit path with shared mappings and a deterministic intervening game store."""
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from srccut import block
ROOT=Path(__file__).resolve().parents[1]
s=(ROOT/'host/ps5/win32_ps5.c').read_text()
pre=r'''
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <sys/mman.h>
#include <unistd.h>
#define UNIT 0x10000ULL
#define PS5_KERNEL_MAP_FIXED 0x10
#define PS5_KERNEL_PROT_CPU_READ 1
#define PS5_KERNEL_PROT_CPU_WRITE 2
#define GPU_RW 0x30
#define U_COMMITTED 1
static unsigned char *guest;
#define HOS_PS5_GUEST_LO ((uintptr_t)guest)
static unsigned char states[1], *unit_state=states;
static int64_t unit_phys[1], frees[1], *free_units=frees, block_next=0;
static uint64_t *swap_slot, free_count, committed_bytes;
static int fd, fail_own, fail_fixed, fail_unmap, fixed_calls, own_live;
static const uint64_t marker=0x1122334455667788ULL;
static int private_zeroed_before_fixed;
static double now_ms(void) { return 0; }
static uint32_t swap_restore(uint64_t u, uint64_t most) { (void)u; (void)most; return 0; }
static uint32_t swap_ahead(uint64_t u) { (void)u; return 1; }
static void swap_ahead_got(uint64_t next) { (void)next; }
static int64_t direct_take(uint64_t n,uint64_t *got) { *got=n; int64_t p=block_next; block_next+=(int64_t)n; return p; }
static void hos_ps5_klog_now(const char *fmt,...) { (void)fmt; }
static int sceKernelMapDirectMemory(void **at,uint64_t n,int prot,int flags,int64_t phys,uint64_t align) {
    (void)align;
    int fixed=flags==PS5_KERNEL_MAP_FIXED;
    if ((!fixed && fail_own) || (fixed && fail_fixed)) return -12;
    if (!fixed && (prot & GPU_RW)) abort();
    void *p=mmap(fixed ? *at : NULL,n,PROT_READ|PROT_WRITE,MAP_SHARED|(fixed ? MAP_FIXED : 0),fd,phys);
    if(p==MAP_FAILED) return -12;
    *at=p;
    if(fixed) {
        fixed_calls++;
        private_zeroed_before_fixed=1;
        for(uint64_t i=0;i<n;i++) if(((unsigned char*)p)[i]) private_zeroed_before_fixed=0;
        // Another game thread writes as soon as the mapping is visible, before the mapping call returns.
        *(uint64_t*)((unsigned char*)p+32)=marker;
    } else own_live++;
    return 0;
}
static int sceKernelMunmap(void *p,uint64_t n) {
    if(fail_unmap) return -5;
    own_live--;
    return munmap(p,n);
}
#define CHECK(x) do { if(!(x)) { fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x); exit(1); } } while(0)
'''
checks=r'''
static void reset(void) {
    munmap(guest,UNIT);
    guest=mmap(NULL,UNIT,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    CHECK(guest!=MAP_FAILED);
    unsigned char dirty[UNIT]; memset(dirty,0xab,sizeof dirty);
    CHECK(pwrite(fd,dirty,UNIT,0)==UNIT);
    unit_state[0]=0; committed_bytes=0; block_next=0; free_count=0; fixed_calls=0;
    private_zeroed_before_fixed=0;
}
int main(void) {
    fd=memfd_create("authored-direct-memory",0); CHECK(fd>=0 && ftruncate(fd,UNIT)==0);
    guest=mmap(NULL,UNIT,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0); CHECK(guest!=MAP_FAILED);
    reset();
    CHECK(commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(*(uint64_t*)(guest+32)==marker);
    CHECK(private_zeroed_before_fixed && own_live==0 && unit_state[0]==U_COMMITTED);
    reset(); fail_own=1;
    CHECK(!commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(!fixed_calls && !unit_state[0] && block_next==0);
    fail_own=0;
    CHECK(commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    reset(); fail_fixed=1;
    CHECK(!commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(!fixed_calls && !unit_state[0] && block_next==0 && own_live==0);
    fail_fixed=0;
    CHECK(commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    reset(); fail_unmap=1;
    CHECK(!commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(!fixed_calls && !unit_state[0] && block_next==0 && own_live==1);
    CHECK(!commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(own_live==1 && block_next==0); // retry must not lose another scratch mapping
    fail_unmap=0;
    CHECK(commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(own_live==0 && *(uint64_t*)(guest+32)==marker);
    reset(); free_units[0]=0; free_count=1; fail_own=1;
    CHECK(!commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(free_count==1 && block_next==0);
    fail_own=0;
    CHECK(commit_units(HOS_PS5_GUEST_LO,HOS_PS5_GUEST_LO+UNIT));
    CHECK(free_count==0 && block_next==0 && committed_bytes==UNIT);
    puts("PASS: guest commit preserves intervening stores; mapping failures neither publish dirty memory nor consume allocator reservations");
    munmap(guest,UNIT); close(fd); return 0;
}
'''
header=ROOT/'host/ps5/zero_first.h'
helpers=''
if header.exists():
    helpers='#include "'+str(header)+'"\nstatic ps5_zero_first_state zero_state;\n'+block(s,'static int guest_map(')+block(s,'static int guest_unmap(')
with tempfile.TemporaryDirectory() as d:
    cpp,exe=Path(d)/'commit.c',Path(d)/'commit'
    cpp.write_text(pre+helpers+block(s,'static int commit_units(uintptr_t lo, uintptr_t hi) {')+checks)
    subprocess.run(['gcc','-std=gnu11','-O1','-Wall','-Wextra','-Wno-unused-function',str(cpp),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
