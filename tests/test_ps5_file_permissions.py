"""Exercise title data permissions through real libc, stdio and atomic cache publication."""
from pathlib import Path
import os, subprocess, sys, tempfile
ROOT = Path(__file__).resolve().parents[1]
WRAPS = 'open openat creat fopen freopen mkdir mkdirat mkstemp mkstemps chmod fchmod fchmodat rename unlink rmdir remove readdir'.split()
FIXTURE = r'''
#define _GNU_SOURCE
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <dirent.h>
#include <assert.h>
#include "host/ps5/file_permissions.h"

static unsigned scans;
extern struct dirent *__real_readdir(DIR*);
struct dirent *__wrap_readdir(DIR *d){++scans;return __real_readdir(d);}
static void mode(const char *p) {struct stat s; assert(!stat(p,&s)); mode_t wanted=S_ISDIR(s.st_mode)?0777:0666; if((s.st_mode&07777)!=wanted){fprintf(stderr,"WRONG MODE: %s %o (wanted %o)\n",p,s.st_mode&07777,wanted);abort();}}
static void path(char *out,const char *root,const char *leaf){sprintf(out,"%s/%s",root,leaf);}
int main(int argc,char **argv){assert(argc==3);char p[4096],q[4096];umask(077);
#ifndef BASELINE
assert(!hos_ps5_permissions_prepare(argv[1],1));
#endif
assert(hos_ps5_permissions_prepare("/",0)<0);
path(p,argv[1],"missing/nope");assert(hos_ps5_permissions_prepare(p,0)<0);
path(p,argv[1],"escape");assert(hos_ps5_permissions_prepare(p,0)<0);
path(p,argv[1],"creat-file");int created=creat(p,0600);assert(created>=0);FILE *created_stream=fdopen(created,"w");assert(created_stream);fputs("new",created_stream);fclose(created_stream);mode(p);
path(p,argv[1],"native");int fd=open(p,O_CREAT|O_WRONLY|O_TRUNC,0600);assert(fd>=0);mode(p);assert(write(fd,"ok",2)==2);close(fd);mode(p);
path(p,argv[1],"stdio");FILE *f=fopen(p,"wb");assert(f);assert(fwrite("hello",1,5,f)==5);fclose(f);mode(p);
path(q,argv[1],"reopened");f=fopen(p,"rb");assert(f);f=freopen(q,"wb",f);assert(f);fputs("reopen",f);fclose(f);mode(q);
path(p,argv[1],"directory");assert(!mkdir(p,0700));mode(p);
fd=open(p,O_RDONLY|O_DIRECTORY);assert(fd>=0);int child=openat(fd,"relative",O_CREAT|O_WRONLY,0600);assert(child>=0);close(child);assert(!mkdirat(fd,"sub",0700));close(fd);path(p,argv[1],"directory/relative");mode(p);path(p,argv[1],"directory/sub");mode(p);
path(p,argv[1],"cache.tmp-XXXXXX");fd=mkstemp(p);assert(fd>=0);mode(p);assert(!fchmod(fd,0600));mode(p);assert(write(fd,"cache",5)==5);close(fd);path(q,argv[1],"old-private");assert(!rename(p,q));mode(q);
path(p,argv[1],"cache-XXXXXX.bin");fd=mkstemps(p,4);assert(fd>=0);close(fd);mode(p);
path(p,argv[1],"old-private");assert(!chmod(p,0600));mode(p);assert(!fchmodat(AT_FDCWD,p,0400,0));mode(p);
path(p,argv[1],"legacy/nested/private");struct stat legacy;assert(!stat(p,&legacy));assert((legacy.st_mode&0777)==0600&&legacy.st_size==3);assert(scans==0);
/* Existing files are touched only when this run explicitly opens them to write. */
fd=open(p,O_WRONLY);assert(fd>=0);mode(p);close(fd);
path(p,argv[1],"unchanged");struct stat before,after;assert(!stat(p,&before));assert(!hos_ps5_permissions_prepare(argv[1],0));assert(!stat(p,&after));assert(before.st_ctim.tv_sec==after.st_ctim.tv_sec&&before.st_ctim.tv_nsec==after.st_ctim.tv_nsec);
unsigned checkpoint=scans;assert(!hos_ps5_permissions_prepare(argv[1],0));assert(scans==checkpoint);
path(p,argv[1],"escape/file");errno=0;assert(!fopen(p,"wb"));path(p,argv[1],"link");assert(open(p,O_WRONLY|O_TRUNC)<0);assert(chmod(p,0777)<0);
path(p,argv[1],"../outside/file");assert(open(p,O_CREAT|O_TRUNC|O_WRONLY,0777)<0);path(p,argv[2],"file");struct stat s;assert(!stat(p,&s));assert((s.st_mode&0777)==0600&&s.st_size==8);
assert(open(p,O_WRONLY|O_TRUNC)<0);FILE *null=fopen("/dev/null","wb");assert(null);fputs("device",null);fclose(null);
path(p,argv[1],"hardlink");path(q,argv[2],"file");assert(!link(q,p));assert(open(p,O_WRONLY|O_TRUNC)<0);assert(!hos_ps5_permissions_prepare(argv[1],0));assert(!stat(q,&s));assert((s.st_mode&0777)==0600&&s.st_size==8);
path(p,argv[1],"missing/nope");assert(!fopen(p,"wb"));
path(p,argv[1],"native");assert(open(p,O_CREAT|O_EXCL|O_WRONLY,0777)<0&&errno==EEXIST);
char invalid[]="bad";assert(mkstemp(invalid)<0&&errno==EINVAL);
puts("PASS: native, stdio, relative APIs, atomic temp/publish, no root traversal, unchanged ctime, symlink/hardlink/parent escape, special devices");
}
'''
CPP_FIXTURE = r"""
#include <cassert>
#include <cstring>
#include <filesystem>
#include <string>
#include <windows.h>
#include "host/ps5/file_permissions.h"
#define __PROSPERO__ 1
#include "gpu/vk/pipeline_cache_file.h"
extern "C" int __real_chmod(const char*,mode_t);
static void mode(const std::string& p){struct stat s;assert(!stat(p.c_str(),&s));assert((s.st_mode&07777)==(S_ISDIR(s.st_mode)?0777:0666));}
int main(int argc,char **argv){assert(argc==2);std::string root=argv[1];assert(!hos_ps5_permissions_prepare(root.c_str(),1));umask(077);
auto win=root+"/win32";assert(CreateDirectoryA(win.c_str(),nullptr));mode(win);
auto a=win+"/created";HANDLE f=CreateFileA(a.c_str(),GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,0,nullptr);assert(f!=INVALID_HANDLE_VALUE);DWORD put;assert(WriteFile(f,"win32",5,&put,nullptr)&&put==5);assert(CloseHandle(f));mode(a);
auto b=win+"/copied";assert(CopyFileA(a.c_str(),b.c_str(),FALSE));mode(b);
auto tree=root+"/filesystem/nested";assert(std::filesystem::create_directories(tree));mode(tree);mode(root+"/filesystem");
auto dest=root+"/pipeline.bin";FILE *old=fopen(dest.c_str(),"wb");assert(old);fputs("old",old);fclose(old);assert(!__real_chmod(dest.c_str(),0600));
auto cache=mkwvk::PipelineCacheFile::writable(dest,64);assert(cache.size()==64);memset(cache.data(),0x41,64);
for(const auto& item:std::filesystem::directory_iterator(root))if(item.path().string().find(".tmp-")!=std::string::npos)mode(item.path().string());
assert(cache.publish(64));mode(dest);auto read=mkwvk::PipelineCacheFile::read(dest,[](const uint8_t*,uint64_t n){return n==64;});assert(read.size()==64&&read.data()[63]==0x41);
assert(DeleteFileA(b.c_str()));puts("PASS: actual Win32 CreateFile/CopyFile/CreateDirectory, static C++ filesystem, PS5 PipelineCacheFile temp/replacement over old0600");}
"""
ALIASES = r"""
#define _GNU_SOURCE
#include <fcntl.h>
#include <sys/stat.h>
#include <stdarg.h>
#include <stdio.h>
#include <unistd.h>
#include <stdlib.h>
#include <string.h>
static void absolute(int dir,const char *p,char *out){if(p[0]=='/'||dir==AT_FDCWD){snprintf(out,4096,"%s",p);return;}char proc[64];snprintf(proc,64,"/proc/self/fd/%d",dir);ssize_t n=readlink(proc,out,4095);if(n<0)abort();out[n]=0;strcat(out,"/");strcat(out,p);}
int ps5_openat(int dir,const char *p,int flags,...){mode_t m=0;if(flags&O_CREAT){va_list a;va_start(a,flags);m=va_arg(a,int);va_end(a);}char out[4096];absolute(dir,p,out);return open(out,flags,m);}
int ps5_mkdirat(int dir,const char *p,mode_t m){char out[4096];absolute(dir,p,out);return mkdir(out,m);}
int ps5_fchmodat(int dir,const char *p,mode_t m,int f){(void)f;char out[4096];absolute(dir,p,out);return chmod(out,m);}
int ps5_mkstemp(char *p){(void)p;abort();}
int ps5_mkstemps(char *p,int n){(void)p;(void)n;abort();}
"""
ERROR_FIXTURE = r"""
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "host/ps5/file_permissions.h"
extern int __real_chmod(const char*,mode_t);
int main(int argc,char **argv){assert(argc==3);char p[4096];snprintf(p,sizeof p,"%s/foreign",argv[1]);
if(!strcmp(argv[2],"init")){assert(!hos_ps5_permissions_prepare(argv[1],1));int fd=open(p,O_WRONLY|O_CREAT,0777);assert(fd>=0);assert(write(fd,"preserve",8)==8);close(fd);assert(!__real_chmod(p,0600));}
else{assert(!hos_ps5_permissions_prepare(argv[1],0));assert(open(p,O_WRONLY|O_TRUNC)<0);assert(!fopen(p,"wb"));puts("PASS: failed permission check prevents native/stdio truncation before writing");}}
"""

# A root-level leaf has '/' as its parent. The old walk opened /proc as
# the parent of /proc, making prepare('/app0') try /app0/app0 on console.
ROOT_PARENT_FIXTURE = r"""
#include "host/ps5/file_permissions.c"
#include <assert.h>
int main(void) {
    char leaf[PATH_MAX]; struct stat expected, actual;
    assert(!stat("/", &expected));
    int fd = parent_fd("/proc", leaf, 0);
    assert(fd >= 0); assert(!strcmp(leaf, "proc"));
    assert(!fstat(fd, &actual)); close(fd);
    assert(actual.st_dev == expected.st_dev && actual.st_ino == expected.st_ino);
    puts("PASS: root-level leaf retains the filesystem root as its parent");
}
"""

# The PS5 title fstat reports zero links for newly created regular files.
# Simulate only that field on real descriptors and exercise the real guards.
ZERO_LINK_FIXTURE = r"""
#include "host/ps5/file_permissions.c"
#include <assert.h>
static nlink_t reported_links;
extern int __real_fstat(int, struct stat *);
int __wrap_fstat(int fd, struct stat *s) {
    int result = __real_fstat(fd, s);
    if (!result && S_ISREG(s->st_mode)) s->st_nlink = reported_links;
    return result;
}
#ifdef __PROSPERO__
mode_t ps5_umask(mode_t mask) { return umask(mask); }
int ps5p_resolve_at(int dir, const char *path, char *out, size_t size) {
    char proc[64], base[4096];
    snprintf(proc, sizeof proc, "/proc/self/fd/%d", dir);
    ssize_t n = readlink(proc, base, sizeof base - 1);
    if (n < 0) return -1;
    base[n] = 0;
    return snprintf(out, size, "%s/%s", base, path) >= (int)size ? -1 : 0;
}
void hos_ps5_klog_now(const char *fmt, ...) { (void)fmt; }
#endif
static void content(const char *p, const char *expected) {
    char bytes[16] = {0};
    int fd = open(p, O_RDONLY); assert(fd >= 0);
    assert(read(fd, bytes, sizeof bytes) == (ssize_t)strlen(expected));
    close(fd); assert(!strcmp(bytes, expected));
}
int main(int argc, char **argv) {
    assert(argc == 2); char p[4096];
    assert(!hos_ps5_permissions_prepare(argv[1], 1));
    snprintf(p, sizeof p, "%s/probe", argv[1]);
    int fd = __real_open(p, O_RDWR | O_CREAT | O_EXCL, 0777); assert(fd >= 0);
    assert(write(fd, "original", 8) == 8);
    reported_links = 0;
#ifdef __PROSPERO__
    assert(!public_fd(fd)); close(fd);
    fd = open(p, O_WRONLY | O_TRUNC); assert(fd >= 0);
    struct stat status; assert(!fstat(fd, &status)); assert((status.st_mode & 07777) == 0666);
    assert(write(fd, "updated", 7) == 7); close(fd);
    content(p, "updated");
#else
    assert(public_fd(fd) < 0 && errno == EMLINK); close(fd);
    assert(open(p, O_WRONLY | O_TRUNC) < 0 && errno == EMLINK);
    content(p, "original");
#endif
    reported_links = 2;
    fd = open(p, O_RDONLY); assert(fd >= 0);
    assert(public_fd(fd) < 0 && errno == EMLINK); close(fd);
    assert(open(p, O_WRONLY | O_TRUNC) < 0 && errno == EMLINK);
#ifdef __PROSPERO__
    content(p, "updated");
    puts("PASS: PS5 zero links accepted; multiple links rejected before truncation");
#else
    content(p, "original");
    puts("PASS: native zero and multiple links rejected before truncation");
#endif
}
"""

OTHER_USER = r"""
import os,sys
p=sys.argv[1]
with open(p+'/native','r+b') as f: assert f.read()==b'ok';f.seek(0);f.write(b'RW')
os.unlink(p+'/native')
os.mkdir(p+'/other-user-directory')
with open(p+'/other-user-directory/file','w') as f:f.write('public')
os.unlink(p+'/other-user-directory/file');os.rmdir(p+'/other-user-directory')
print('PASS: another uid reads, writes, creates and deletes within the public title root')
"""

def main():
    with tempfile.TemporaryDirectory() as td:
        d=Path(td); root=d/'title';root.mkdir(); outside=d/'outside';outside.mkdir();(outside/'file').write_bytes(b'preserve');(outside/'file').chmod(0o600)
        (root/'legacy/nested').mkdir(parents=True);(root/'legacy/nested/private').write_bytes(b'old');(root/'legacy/nested/private').chmod(0o600)
        (root/'old-private').write_bytes(b'old');(root/'old-private').chmod(0o600)
        (root/'unchanged').write_bytes(b'same');(root/'unchanged').chmod(0o777)
        (root/'escape').symlink_to(outside,target_is_directory=True);(root/'link').symlink_to(outside/'file')
        c=d/'fixture.c';c.write_text(FIXTURE);exe=d/'fixture'
        source=ROOT/'host/ps5/file_permissions.c'
        subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-I',str(ROOT),str(c),str(source),*[f'-Wl,--wrap={w}' for w in WRAPS],'-o',str(exe)],check=True)
        subprocess.run([str(exe),str(root),str(outside)],check=True)
        # Compile and call the actual root allowlist: HOS_PS5_DATA must never
        # select an arbitrary system folder or change its permissions.
        data_source=(ROOT/'host/ps5/data_dir.c').read_text()
        begin=data_source.index('static int ps5_owned_data_path(')
        end=data_source.index('static int ps5_dir_writable(',begin)
        allow=d/'allowlist.c';allow.write_text('#include <string.h>\n#include <assert.h>\n#include <stddef.h>\n#define HOS_PS5_PRIVATE_ROOT "/download0"\n'+data_source[begin:end]+r'''
int main(void){
const char *good[]={"/download0","/download0/user","/data/homebrew/PPSA93339","/data/homebrew/custom-title","/data/hyrule","/tmp/hyrule","/tmp/hyrule/title","/mnt/ext1/PPSA93339","/mnt/ext0/PPSA93339/cache"};
const char *bad[]={"/","/app0","/app0/cache","/download0-other","/data","/data/homebrew","/system","/system_data","/mnt/ext1","/mnt/ext1/other-title","/tmp","/tmp/hyrule-other","/app0-other","/data/homebrew/","/data/homebrew/.","/data/homebrew//","/data/homebrew/./","/data/homebrew/custom/../other","/app0/../data"};
for(size_t i=0;i<sizeof good/sizeof *good;++i)assert(ps5_owned_data_path(good[i]));
for(size_t i=0;i<sizeof bad/sizeof *bad;++i)assert(!ps5_owned_data_path(bad[i]));}
''');allowexe=d/'allowlist'
        subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror',str(allow),'-o',str(allowexe)],check=True)
        subprocess.run([str(allowexe)],check=True)

        # Exercise the same SDK shim calls and lld wrap flags as the title link.
        alias=d/'aliases.c';alias.write_text(ALIASES);aliasexe=d/'alias-fixture'
        clang=ROOT/'deps/llvm/bin/clang'
        rootc=d/'root-parent.c';rootc.write_text(ROOT_PARENT_FIXTURE)
        for shim in (False, True):
            rootexe=d/('root-parent-shim' if shim else 'root-parent-native')
            subprocess.run([str(clang),'-fuse-ld=lld','-std=c11','-I',str(ROOT),str(rootc),
                            *(['-DHOS_PS5_SDK_AT_SHIMS',str(alias)] if shim else []),
                            *[f'-Wl,--wrap={w}' for w in WRAPS if w!='readdir'],
                            '-o',str(rootexe)],check=True)
            subprocess.run([str(rootexe)],check=True)
        zeroc=d/'zero-link.c';zeroc.write_text(ZERO_LINK_FIXTURE)
        for target in (False, True):
            zeroexe=d/('zero-link-ps5' if target else 'zero-link-native')
            zeroroot=d/('zero-title-ps5' if target else 'zero-title-native')
            subprocess.run([str(clang),'-fuse-ld=lld','-std=c11','-I',str(ROOT),str(zeroc),
                            *(['-D__PROSPERO__',str(alias)] if target else []),
                            *[f'-Wl,--wrap={w}' for w in WRAPS if w!='readdir'],
                            '-Wl,--wrap=fstat','-o',str(zeroexe)],check=True)
            subprocess.run([str(zeroexe),str(zeroroot)],check=True)
        subprocess.run([str(clang),'-fuse-ld=lld','-DHOS_PS5_SDK_AT_SHIMS','-std=c11','-I',str(ROOT),str(c),str(source),str(alias),*[f'-Wl,--wrap={w}' for w in WRAPS],'-o',str(aliasexe)],check=True)
        # The second run needs fresh filenames, while retaining old private data.
        aliasroot=d/'alias-title';aliasroot.mkdir();(aliasroot/'legacy/nested').mkdir(parents=True);(aliasroot/'legacy/nested/private').write_bytes(b'old');(aliasroot/'legacy/nested/private').chmod(0o600);(aliasroot/'unchanged').write_bytes(b'same');(aliasroot/'unchanged').chmod(0o777);(aliasroot/'escape').symlink_to(outside,target_is_directory=True);(aliasroot/'link').symlink_to(outside/'file')
        subprocess.run([str(aliasexe),str(aliasroot),str(outside)],check=True)
        cpp=d/'cache.cpp';cpp.write_text(CPP_FIXTURE);obj=d/'permissions.o';win=d/'win32.o';cppexe=d/'cpp-fixture'
        subprocess.run(['cc','-std=c11','-ffunction-sections','-fdata-sections','-I',str(ROOT),'-c',str(source),'-o',str(obj)],check=True)
        subprocess.run(['cc','-std=c11','-Wno-format-truncation','-ffunction-sections','-fdata-sections','-I',str(ROOT/'host/posix'),'-c',str(ROOT/'host/posix/win32_posix.c'),'-o',str(win)],check=True)
        subprocess.run(['c++','-std=c++17','-static-libstdc++','-I',str(ROOT),'-I',str(ROOT/'host/posix'),str(cpp),str(obj),str(win),*[f'-Wl,--wrap={w}' for w in WRAPS if w!='readdir'],'-Wl,--gc-sections','-pthread','-ldl','-o',str(cppexe)],check=True)
        subprocess.run([str(cppexe),str(d/'cpp-title')],check=True)
        if os.getuid()==0:
            d.chmod(0o755)
            subprocess.run([sys.executable,'-I','-c',OTHER_USER,str(root)],user=65534,group=65534,extra_groups=[],check=True)
            errorc=d/'error.c';errorc.write_text(ERROR_FIXTURE);errorexe=d/'error';errorroot=d/'error-title'
            subprocess.run(['cc','-std=c11','-I',str(ROOT),str(errorc),str(source),*[f'-Wl,--wrap={w}' for w in WRAPS if w!='readdir'],'-o',str(errorexe)],check=True)
            subprocess.run([str(errorexe),str(errorroot),'init'],check=True)
            subprocess.run([str(errorexe),str(errorroot),'fail'],user=65534,group=65534,extra_groups=[],check=True)
            assert (errorroot/'foreign').read_bytes()==b'preserve'
            assert (errorroot/'foreign').stat().st_mode&0o777==0o600


if __name__=='__main__':main()
