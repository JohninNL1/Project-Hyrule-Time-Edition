"""Run actual PS5 options choice/carry with an existing user INI and profile switches."""
from pathlib import Path
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]

def main():
    host=(ROOT/'host/hos_main.c').read_text()
    game=host[host.index('static int game_main'):]
    assert game.index('hos_options_carry();') < game.index('hos_display_start();'), 'PS5 renderer reads defaults before importing first-launch settings'
    source=(ROOT/'host/options_path.c').read_text()
    source=source.replace('#include "hos_paths.h"','').replace('#include "options_path.h"','')
    fixture=r'''
#include <filesystem>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <cassert>
#define __PROSPERO__ 1
#define MAX_PATH 4096
#define INVALID_FILE_ATTRIBUTES (~0u)
#define TRUE 1
using DWORD=unsigned long;
std::string app, data;
const char* hos_ps5_data_dir(){return data.c_str();}
DWORD hos_game_path_a(char* s,DWORD n){auto p=app+"/image.bin";snprintf(s,n,"%s",p.c_str());return p.size();}
DWORD GetCurrentDirectoryA(DWORD n,char* s){auto p=std::filesystem::current_path().string();snprintf(s,n,"%s",p.c_str());return p.size();}
DWORD GetFileAttributesA(const char* p){return std::filesystem::exists(p)?0:INVALID_FILE_ATTRIBUTES;}
int CreateDirectoryA(const char* p,void*){return std::filesystem::create_directories(p);}
bool no_copy;
int CopyFileA(const char* a,const char* b,int){if(no_copy)return 0;return std::filesystem::copy_file(a,b,std::filesystem::copy_options::none);}
DWORD GetLastError(){return 0;}
void hos_log(const char*,...){}
''' + source + r'''
void write(const std::string& p,const char* s){FILE* f=fopen(p.c_str(),"w");assert(f);fputs(s,f);fclose(f);}
std::string read(const char* p){FILE* f=fopen(p,"r");assert(f);char b[512]{};const auto count=fread(b,1,511,f);b[count]=0;fclose(f);return b;}
int main(int argc,char** argv){assert(argc==5);app=argv[1];data=argv[2];
std::string label=argv[3],phase=argv[4];
if(phase!="clean")std::filesystem::create_directories(data+"/user");
if(phase!="clean" && !std::filesystem::exists(data+"/user/hyrule_options.ini"))
write(data+"/user/hyrule_options.ini","frame_generation=0\nupscaling=1\n");
write(app+"/hyrule_options.ini",label=="720p"?"frame_generation=2\noutput_res=1280x720\n":"frame_generation=2\noutput_res=1920x1080\n");
setenv("HOS_OPTIONS_PROFILE",("lossless-fsr1-"+label).c_str(),1);char* args[]={argv[0]};
if(phase=="full"){no_copy=true;hos_options_choose(1,args);hos_options_carry();assert(std::string(hos_options_file()).rfind(data+"/",0)==0);puts("PASS: settings that cannot be copied are never saved in the title's folder");return 0;}
hos_options_choose(1,args);hos_options_carry();
assert(std::string(hos_options_file())==data+"/user/hyrule_options-lossless-fsr1-"+label+".ini");
if(phase=="revisit")assert(read(hos_options_file())=="frame_generation=3\n");
else {
assert(read(hos_options_file()).find(label=="720p"?"1280x720":"1920x1080")!=std::string::npos);
write(hos_options_file(),"frame_generation=3\n");
}
if(phase!="clean")assert(read((data+"/user/hyrule_options.ini").c_str()).find("frame_generation=0")!=std::string::npos);
puts("PASS: existing settings isolated; selected profile seeded and edits survive switching");}

'''
    with tempfile.TemporaryDirectory() as d:
        d=Path(d);app=d/'app';app.mkdir();c=d/'fixture.cpp';c.write_text(fixture);exe=d/'fixture'
        subprocess.run(['c++','-std=c++17','-O1',str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe),str(app),str(d/'clean-data'),'1080p','clean'],check=True)
        subprocess.run([str(exe),str(app),str(d/'full-data'),'1080p','full'],check=True)
        for label,phase in [('1080p','first'),('720p','first'),('1080p','revisit'),('720p','revisit')]:
            subprocess.run([str(exe),str(app),str(d/'data'),label,phase],check=True)
    envs=[dict(line.split('=',1) for line in (ROOT/f'PREMADE-PROFILES/{name}.txt').read_text().splitlines() if '=' in line and not line.startswith('#')) for name in ['4K-FSR1-30','1080P-FSR1-60']]
    assert envs[0]['HOS_OPTIONS_PROFILE']=='4k-fsr1-30'
    assert envs[1]['HOS_OPTIONS_PROFILE']=='1080p-fsr1-60'

if __name__=='__main__':main()
