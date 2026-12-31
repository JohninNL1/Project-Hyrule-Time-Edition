#include "startup_loading.h"
#include "../gpu/start_screen.h"
#include "startup_content.h"
#include <cassert>
#include <cmath>
#include <atomic>
#include <thread>
#include <cstdio>
using namespace mkwvk::loading_ui;
static bool near(float a,float b) { return std::abs(a-b)<0.001f; }
int main() {
    start_content_tracking();
    auto submission=begin_content_recording(1);use_content_recording(submission);submission->complete(true);
    GuestContent content, copy;
    assert(!content.valid()); // allocation clear / dry pass never mark content
    content.dispatch(0, 1, 1); assert(!content.valid());
    content.dispatch(1, 0, 1); assert(!content.valid());
    content.dispatch(1, 1, 0); assert(!content.valid());
    copy.copy(content, true); assert(!copy.valid());
    content.write(false); assert(!content.valid()); // no accepted nonempty command
    content.dispatch(1, 1, 1); assert(content.valid());
    copy.copy(content, false); assert(!copy.valid());
    copy.copy(content, true); assert(copy.valid());
    Loading s;
    assert(!s.visible()); s.begin(); assert(s.active());
    assert(!s.presented(false,true)); assert(s.active());
    assert(!s.presented(true,false)); assert(s.active());
    assert(!s.presented(false,false)); assert(s.active());
    assert(s.presented(true,true)); assert(!s.visible());
    s.fail("stale failure"); assert(!s.visible());
    s.begin(); assert(!s.active()); // stale callbacks cannot resurrect the view
    Loading error; error.begin(); error.fail("Rebuild this package");
    assert(error.visible() && !error.active() && error.failed());
    assert(!error.presented(true,true)); assert(error.message()=="Rebuild this package");
    for (auto size : {std::pair{1280.f,720.f}, {1920.f,1080.f},{3840.f,2160.f}}) {
        auto p=layout(size.first,size.second,1052,786,0);
        assert(near(p.artwork_w,size.first*0.25f));
        assert(near(p.artwork_h,p.artwork_w*786.f/1052.f));
        assert(near(p.artwork_x+p.artwork_w/2,size.first/2));
        assert(near(p.artwork_y+(p.artwork_h+p.gap+p.spinner_diameter)/2,size.second/2));
        assert(p.spinner_diameter>=22 && p.spinner_diameter<=36);
        assert(p.gap>=24 && p.gap<=48);
        auto start=start_layout(size.first,size.second,1536,1024,0);   // (the wide start-up logo: as high as the square one)
        assert(near(start.artwork_w,size.first*0.375f) && near(start.artwork_h,size.first*0.25f) && start.artwork_y>0);
        assert(near(start.artwork_y+(start.artwork_h+start.gap+start.spinner_diameter)/2,size.second/2));
        auto square=start_layout(size.first,size.second,1254,1254,0);
        assert(near(square.artwork_w,size.first*0.25f) && near(square.artwork_x,size.first*0.375f));
        auto alone=layout(size.first,size.second,0,0,0);   // (the spinner alone, over the loading screens in the game)
        assert(near(alone.spinner_x,size.first/2) && alone.artwork_h==0 && std::fabs(alone.spinner_y-size.second/2)<=alone.gap);
        auto turn=layout(size.first,size.second,1052,786,0.85);
        auto quarter=layout(size.first,size.second,1052,786,0.2125);
        assert(near(turn.arc_start,p.arc_start));
        assert(near(quarter.arc_start-p.arc_start,3.14159265358979323846f/2));
    }
    std::atomic<int> ticks{0}; Pump pump;
    pump.start([&]{return ++ticks < 4;});
    for(int n=0;ticks<4 && n<100;n++) std::this_thread::sleep_for(std::chrono::milliseconds(2));
    pump.stop(); assert(ticks==4);
    pump.start([&]{++ticks;return true;}); pump.stop();
    const int stopped=ticks;
    std::this_thread::sleep_for(std::chrono::milliseconds(35)); assert(ticks==stopped);
    puts("PASS: native loading layout, real-present handoff, errors and joined pump");
}
