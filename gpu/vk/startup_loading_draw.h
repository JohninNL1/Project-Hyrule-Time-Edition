#pragma once
#include "startup_loading.h"
#include "imgui.h"
namespace mkwvk::loading_ui {
inline void draw(ImDrawList* d,float w,float h,double seconds,ImTextureRef artwork,float aw,float ah,const char* error=nullptr) {
    const Layout p=layout(w,h,aw,ah,seconds);
    d->AddRectFilled(ImVec2(0,0),ImVec2(w,h),IM_COL32(0,0,0,255));
    if (aw>0 && ah>0) d->AddImage(artwork,ImVec2(p.artwork_x,p.artwork_y),ImVec2(p.artwork_x+p.artwork_w,p.artwork_y+p.artwork_h));
    if (error && *error) {
        const float width=std::min(w-48.f,900.f);
        const ImVec2 text=ImGui::CalcTextSize(error,nullptr,false,width);
        d->AddText(nullptr,0,ImVec2((w-text.x)*0.5f,p.spinner_y-p.spinner_diameter*0.5f),IM_COL32_WHITE,error,nullptr,width);
        return;
    }
    const ImVec2 center(p.spinner_x,p.spinner_y);
    const float radius=p.spinner_diameter*0.5f-1.f;
    d->AddCircle(center,radius,IM_COL32(255,255,255,46),64,2.f);
    d->PathArcTo(center,radius,p.arc_start,p.arc_end,16);
    d->PathStroke(IM_COL32_WHITE,ImDrawFlags_None,2.f);
}
}
