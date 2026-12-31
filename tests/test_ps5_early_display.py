"""Exercise production display start/wait bodies and PS5 pre-image boot barrier."""
from pathlib import Path
import subprocess,tempfile,re
ROOT=Path(__file__).resolve().parents[1]
def body(text,signature):
    start=text.index(signature);a=text.index('{',start);depth=1;i=a+1
    while depth:
        depth+=(text[i]=='{')-(text[i]=='}');i+=1
    return text[start:i]
def main():
    display=(ROOT/'host/posix/display_sdl.c').read_text();host=(ROOT/'host/hos_main.c').read_text()
    assert 'int hos_renderer_wait_ready(void)' in display,'PS5 has no success-aware renderer barrier before reading image.bin'
    early=host.index('hos_renderer_wait_ready()',host.index('static int game_main'))
    assert early<host.index('nup_romfs_open(hos_ps5_nup())',early), 'NUP opens before first successful loading frame'
    assert early<host.index('if (!reserve_guest())',early), 'guest memory is reserved before loading display readiness'
    fixture=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef void* HANDLE;typedef unsigned long DWORD;
#define WINAPI
#define TRUE 1
#define FALSE 0
#define INFINITE 0xffffffffu
#define WAIT_OBJECT_0 0
static volatile int renderer,start_asked,display_start_claimed;
static HANDLE renderer_up;
static int sdl_ready,headless,starts,event_count,event_signalled,result,resize_count;
static struct { int unused; } vk_window;
static int env_on(const char* x) { (void)x;return headless; }
static HANDLE CreateEventA(void*a,int b,int c,void*d){(void)a;(void)b;(void)c;(void)d;event_count++;return (HANDLE)(uintptr_t)event_count;}
static int SetEvent(HANDLE h){assert(h);event_signalled=1;return 1;}
static DWORD WaitForSingleObject(HANDLE h,DWORD ms){(void)ms;assert(h && event_signalled);return WAIT_OBJECT_0;}
static void Sleep(DWORD ms){(void)ms;assert(!"unexpected wait");}
static int rx_start(void* window){starts++;assert(window==(headless ? NULL : &vk_window));return result;}
static void rx_resize(int w,int h){assert(w==1920&&h==1080);resize_count++;}
static void hos_log(const char* text,...){(void)text;}
static void hos_log_flush(void){}
static struct {int unused;} pointer;
static void hos_pointer_size(void* p,int* w,int* h){(void)p;*w=1920;*h=1080;}
'''
    fixture+='\n'+body(display,'void hos_display_start(void)')+'\n'+body(display,'int hos_renderer_wait_ready(void)')+'\n'+body(display,'static DWORD WINAPI renderer_main(void *p)')
    fixture+=r'''
int main(void){
 headless=1;result=1;hos_display_start();assert(hos_renderer_wait_ready()==1);hos_display_start();assert(starts==1&&event_count==1);
 renderer=start_asked=display_start_claimed=0;renderer_up=NULL;event_signalled=0;starts=0;event_count=0;result=0;
 hos_display_start();assert(hos_renderer_wait_ready()==0);hos_display_start();assert(starts==1&&event_count==1);
 renderer=start_asked=display_start_claimed=0;renderer_up=NULL;event_signalled=0;starts=0;event_count=0;headless=0;sdl_ready=1;result=1;
 hos_display_start();assert(starts==0&&start_asked==1);renderer_main(NULL);assert(hos_renderer_wait_ready()==1&&resize_count==1);hos_display_start();assert(starts==1&&event_count==1);
 puts("PASS: native early display: idempotent start, headless/window success, failure barrier, single completion event");
}'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);source=d/'display.c';source.write_text(fixture);exe=d/'display'
        subprocess.run(['cc','-std=c11','-D__PROSPERO__','-Werror=implicit-function-declaration',str(source),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
if __name__=='__main__':main()
