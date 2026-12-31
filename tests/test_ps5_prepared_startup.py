"""Exercise the actual startup dispatch: PS5 never enters legacy shader preparation."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]

def function(text, signature):
    start = text.index(signature)
    # Function has comments with braces: matching by lines is sufficient for its top-level closing line.
    end = text.index('\n}\n', start) + 3
    return text[start:end]

def main():
    body = function((ROOT/'gpu/vk/vk_main.cpp').read_text(), 'bool started_up() {')
    fixture = r'''
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <string>
#include <vector>
using DWORD=uint32_t; using HANDLE=void*;
constexpr auto GENERIC_WRITE=1,FILE_SHARE_WRITE=2,OPEN_EXISTING=3;
#define INVALID_HANDLE_VALUE ((void*)-1)
struct { bool offscreen=false; } dev;
static bool replay_ok=true, display_ok=true, bank_ok=true, driver_ok=true, healthy=true, ui_ok=true, only=false;
static std::vector<std::string> calls;
static void record(const char* x) { calls.emplace_back(x); }
bool replay_start_display(){record("display");return display_ok;}
bool replay_start(){record("replay");return replay_ok;}
bool startup_loading_start(){record("logo");return ui_ok;}
bool startup_loading_healthy(){record("healthy");return healthy;}
void startup_loading_stop(){record("stop");}
void startup_loading_error(const char*){record("error");}
bool prepared_program_bank_admit(std::string* why){record("bank");if(!bank_ok)*why="missing required prepared bank";return bank_ok;}
bool prepared_driver_cache_admit(std::string* why){record("driver");if(!driver_ok)*why="missing required prepared driver parts";return driver_ok;}
void logf(const char*,...){}
void driver_cache_log(const char*){record("driver-log");}
bool prepare_only(){return only;}
void Sleep(DWORD){record("sleep");}
std::string skipped_path(){return "/this-file-does-not-exist";}
struct PrepareBar{bool counted[3]{};void at(int,size_t,size_t){}double fraction(){return 0;}void guess(int,size_t){}void skip(int){}void reach(int){}};
void prepare_watchdog(){record("watchdog");}
void prepare_moved(int,size_t,size_t){}
void prepare_guess(size_t*){record("guess");}
bool prepare_run(void(*)(size_t,size_t),bool,bool){record("translate-all");return true;}
bool compile_all(){return true;} bool predict_pending(){return true;}bool predicted_complete(){return false;}
void predict_run(void(*)(size_t,size_t)){record("predict-all");}
void precompile_run(void(*)(size_t,size_t)){record("compile-all");}
void pipeline_cache_save(bool){} bool prepare_left_workers(){return false;}int driver_faults(){return 0;}
void prepare_end(int){record("exit-after-preparation");}
bool precompile_wanted(){return true;}bool screen_wanted(){return true;}
void prepare_with_screen(){record("hyrule-screen");}
bool AllocConsole(){return false;}void SetConsoleTitleA(const char*){}
HANDLE CreateFileA(const char*,int,int,void*,int,int,void*){return nullptr;}
DWORD GetTickCount(){return 0;}void WriteFile(HANDLE,const char*,DWORD,DWORD*,void*){}
bool prepare_is_update(){return false;}bool shipped_states_changed(){return true;}
bool driver_cache_off_for_prepare=false;void state_list_run(){record("state-list");}
bool prepare_stopped(){return false;}void shipped_states_mark(){}void prepare_background(){record("background-convert");}
void CloseHandle(HANDLE){}void FreeConsole(){}
'''
    fixture += body
    fixture += r'''
int main(){
  // Old preparation switches must never bypass package admission or open the legacy screen.
  for(bool headless:{false,true})for(bool prepare:{false,true}){
    calls.clear();dev.offscreen=headless;only=prepare;bank_ok=true;replay_ok=true;
    assert(started_up());
    std::vector<std::string> want={"display"};if(!headless)want.push_back("logo");want.push_back("replay");want.push_back("bank");want.push_back("driver");if(!headless)want.push_back("healthy");
    assert(calls==want);
  }
  calls.clear();dev.offscreen=false;bank_ok=false;
  assert(!started_up());
  assert((calls==std::vector<std::string>{"display","logo","replay","bank","error","stop"}));
  calls.clear();bank_ok=true;driver_ok=false;assert(!started_up());assert((calls==std::vector<std::string>{"display","logo","replay","bank","driver","error","stop"}));
  calls.clear();driver_ok=true;healthy=false;assert(!started_up());assert((calls==std::vector<std::string>{"display","logo","replay","bank","driver","healthy","stop"}));
  calls.clear();replay_ok=false;assert(!started_up());assert((calls==std::vector<std::string>{"display","logo","replay","stop"}));
  calls.clear();display_ok=false;assert(!started_up());assert((calls==std::vector<std::string>{"display"}));
  puts("PASS: actual PS5 startup requires a prepared bank before guest start and never converts shaders");
}
'''
    with tempfile.TemporaryDirectory() as d:
        src=Path(d)/'startup.cpp';exe=Path(d)/'startup'
        src.write_text(fixture)
        subprocess.run(['c++','-std=c++20','-D__PROSPERO__',str(src),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)

if __name__=='__main__':main()
