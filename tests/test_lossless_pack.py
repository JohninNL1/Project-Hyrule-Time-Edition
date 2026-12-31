"""Validate the native pack loader without a Vulkan driver or private assets in source."""
from pathlib import Path
import argparse
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pack', type=Path)
    args = parser.parse_args()
    assert (ROOT/'gpu/vk/lossless_pack.h').exists(), 'Lossless pack loader is missing'
    loader=(ROOT/'gpu/vk/lossless_pack.h').read_text()
    assert loader.count('std::fread(')==1, 'Hash and parse must share one bounded pack snapshot'
    fixture = r'''
#include <cstdio>
#include <cstring>
#include <array>
#include <string>
#include <map>
#include <vector>
const char* mutate_path=nullptr;
namespace std {
size_t audit_fread(void* out,size_t size,size_t count,FILE* file){
    const size_t got=std::fread(out,size,count,file);
    if(mutate_path && std::ftell(file)==327948){
        FILE* changing=std::fopen(mutate_path,"rb+");
        std::fseek(changing,28,SEEK_SET);const int byte=std::fgetc(changing);
        std::fseek(changing,28,SEEK_SET);std::fputc(byte^1,changing);std::fclose(changing);mutate_path=nullptr;
    }
    return got;
}
}
#define fread audit_fread
#include "lossless_pack.h"
#undef fread
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x); return 1; } } while(0)
int main(int argc,char** argv) {
    mkwvk::asset_hash::Sha256 a;
    CHECK(a.finish()=="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    mkwvk::asset_hash::Sha256 b;b.update("a",1);b.update("bc",2);
    CHECK(b.finish()=="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    mkwvk::asset_hash::Sha256 c;
    for(int i=0;i<1000000;i++) c.update("a",1);
    CHECK(c.finish()=="cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
    mkwvk::lossless::ShaderModules modules{{42,{1,2,3}}};std::string error;
    CHECK(!mkwvk::lossless::load_pack(argv[1],modules,error));
    CHECK(modules.empty() && !error.empty());
    modules[42]={1};error.clear();
    CHECK(!mkwvk::lossless::load_pack(argv[2],modules,error));
    CHECK(modules.empty() && !error.empty());
    if(argc>3) {
        CHECK(mkwvk::lossless::load_pack(argv[3],modules,error));
        CHECK(modules.size()==25 && error.empty());
        for(auto& [id,words]:modules) CHECK(mkwvk::lossless::valid_module(words));
        auto pinned=modules;
        mutate_path=argv[4];
        CHECK(mkwvk::lossless::load_pack(argv[4],modules,error));
        CHECK(modules==pinned && "parse must use the exact bytes that passed the hash, even during in-place edits");
        CHECK(!mkwvk::lossless::load_pack(argv[4],modules,error)); // the changed file fails on the next load
        auto words=pinned.begin()->second;words[5]=0;
        CHECK(!mkwvk::lossless::valid_module(words));
    }
    puts("PASS: Lossless pack missing/corrupt rejection, bounded SPIR-V, SHA256 known vectors and optional pinned pack");
}
'''
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);c=p/'pack.cpp';exe=p/'pack';bad=p/'bad.pack';c.write_text(fixture)
        bad.write_bytes(bytes(327948))
        subprocess.run(['c++','-std=c++20','-Wall','-Wextra','-Werror','-I'+str(ROOT/'gpu/vk'),
                        str(c),'-o',str(exe)],check=True)
        command=[str(exe),str(p/'missing'),str(bad)]
        if args.pack:
            changing=p/'changing.pack';changing.write_bytes(args.pack.read_bytes())
            command.extend([str(args.pack.resolve()),str(changing)])
        subprocess.run(command,check=True)


if __name__=='__main__':main()
