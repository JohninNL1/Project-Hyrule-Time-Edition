"""Use the NVN-side proof map. Destroying a pool and reusing its address requires a new virtual binding."""
from pathlib import Path
import tempfile,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
from srccut import block
s=(ROOT/'host/nvn_native.c').read_text()
if 'table_owner_set(' not in s: raise SystemExit('FAIL: virtual page proof does not distinguish a finalized physical pool from its replacement')
pre=r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#define VBASE (1ull<<40)
#define VPAGE (65536ull)
#define TABLE_VBLOCKS (65536ull)
typedef struct {int unused;} nvn_pool;
static const nvn_pool **table_owners;
static int table_owner_lost, fail_alloc;
static void *try_allocate(size_t size,size_t n){return fail_alloc?NULL:calloc(size,n);}
#define calloc try_allocate
typedef int SRWLOCK;
static SRWLOCK vmap_lock;
static int lock_state;
#define AcquireSRWLockShared(x) assert(++lock_state==1)
#define ReleaseSRWLockShared(x) assert(--lock_state==0)
#define AcquireSRWLockExclusive(x) assert(++lock_state==1)
#define ReleaseSRWLockExclusive(x) assert(--lock_state==0)
#define InterlockedIncrement(x) (++*(x))
struct nvn_vmap {uint64_t gpu,size,*page;struct nvn_vmap* next;};
static struct nvn_vmap* vmaps;
static int vpage_gen, vmap_gen;
uint32_t nvn_vmap_generation(void){return vpage_gen+vmap_gen;}
"""
case=r"""
static void count_alias(uint64_t gpu,void* context) {
    *(unsigned*)context |= 1u << ((gpu - VBASE)/VPAGE);
}
int main(void) {
    nvn_pool pool, other;
    uint64_t page[]={7*VPAGE,7*VPAGE};
    struct nvn_vmap m={VBASE,2*VPAGE,page,NULL};
    vmaps=&m;
    table_owner_set(VBASE,VPAGE,&pool);
    table_owner_set(VBASE+VPAGE,VPAGE,&other);
    unsigned active=0; nvn_table_aliases(count_alias,&active); assert(active==3);
    assert(nvn_table_mapping(VBASE)==7*VPAGE);
    unsigned old=nvn_table_mapping(0);
    table_owner_gone(&pool);
    assert(!nvn_table_mapping(VBASE) && nvn_table_mapping(0)!=old);
    active=0; nvn_table_aliases(count_alias,&active); assert(active==2);
    assert(nvn_table_mapping(VBASE+VPAGE)==7*VPAGE);
    table_owner_set(VBASE,VPAGE,&pool);
    assert(nvn_table_mapping(VBASE)==7*VPAGE);
    table_owner_set(VBASE,VPAGE,NULL);
    assert(!nvn_table_mapping(VBASE));
    assert(!nvn_table_mapping(VBASE+(4ull<<30)));
    free(table_owners);table_owners=NULL;fail_alloc=1;
    assert(!nvn_table_tracking_available());
    table_owner_set(VBASE,VPAGE,&pool);
    fail_alloc=0;
    assert(!nvn_table_tracking_available()); // an earlier MapVirtual lost its owner
    table_owner_lost=0;
    assert(nvn_table_tracking_available());free(table_owners);
    puts("PASS: NVN owner finalization, same-address reuse, aliased physical pools and unmapping");
}
"""
assert 'table_owner_gone(o)' in block(s,'NV(nvnMemoryPoolFinalize)')
assert 'table_owner_set(' in block(s,'NV(nvnMemoryPoolMapVirtual)')
with tempfile.TemporaryDirectory() as d:
    src=Path(d)/'map.c';exe=Path(d)/'map'
    src.write_text(pre+block(s,'int nvn_table_tracking_available(')+block(s,'static void table_owner_set(')+block(s,'static void table_owner_gone(')+block(s,'void nvn_table_aliases(')+block(s,'uint64_t nvn_table_mapping(')+case)
    subprocess.run(['cc','-std=c11',src,'-o',exe],check=True)
    subprocess.run([exe],check=True)
