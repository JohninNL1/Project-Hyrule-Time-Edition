#pragma once
#include "startup_content.h"
namespace mkwvk::loading_ui {
enum class UploadResult { Failed, Skipped, RuntimeClear, GuestTransfer, GuestCopy };
inline bool upload_succeeded(UploadResult result) { return result!=UploadResult::Failed; }
inline void upload_content(GuestContent& content,UploadResult result) {
    if (result==UploadResult::RuntimeClear) content.clear();
    if (result==UploadResult::GuestTransfer) content.write(true);
}
}
