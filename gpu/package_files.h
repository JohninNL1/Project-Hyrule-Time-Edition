// The files that the start-up checks of the prepared shaders open (gpu/vk/prepared_program_bank.h, prepared_driver_cache.h), and the
// text for the screen when some of them are not in the title's folder. A copy to the PS5 can leave files out: a start without the two
// .sha256 files was reported as wrong shaders, while one copied file was all it needed. Asked only after the checks refused the
// package: a good start opens nothing extra. tests/test_ps5_prepared_startup.py keeps the list equal to what the checks open.
#pragma once
#include <cstdio>
#include <string>
#include <vector>

namespace hyrule {
inline constexpr const char* kPackageFiles[] = {
    "hyrule_env.txt", "hyrule_shaders.bin",
    "prepared/records.manifest", "prepared/programs.manifest", "prepared/driver.manifest",
    "prepared/hyrule_programs.zst.bin", "prepared/hyrule_programs.zst.idx",
    "prepared/hyrule_programs.meta.bin", "prepared/hyrule_programs.meta.idx", "prepared/hyrule_programs.records.sha256",
    "prepared/hyrule_driver.pack", "prepared/hyrule_driver.pack.idx", "prepared/hyrule_driver.records.sha256",
};

/// Whether a file is there with something in it (an empty one is a copy that broke off)
inline bool package_file_there(const std::string& path) {
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) return false;
    const bool filled = std::fgetc(f) != EOF;
    std::fclose(f);
    return filled;
}

/// The files of the list that are not in the title's folder (which ends in a slash)
inline std::vector<std::string> missing_package_files(const std::string& folder) {
    std::vector<std::string> missing;
    for (const char* name : kPackageFiles) {
        if (package_file_there(folder + name)) continue;
        // (a test's own switches replace hyrule_env.txt: host/hos_main.c)
        if (std::string(name) == "hyrule_env.txt" && package_file_there(folder + "hyrule_test_env.txt")) continue;
        missing.push_back(name);
    }
    return missing;
}

/// The text for the screen: three names at the most, so that it fits under the picture
inline std::string missing_files_text(const std::vector<std::string>& missing) {
    std::string text = missing.size() == 1 ? "This file was not copied to the PS5:\n" : "These files were not copied to the PS5:\n";
    for (size_t i = 0; i < missing.size() && i < 3; ++i) text += missing[i] + "\n";
    if (missing.size() > 3) text += "and " + std::to_string(missing.size() - 3) + " more\n";
    return text + "Copy them from the finished title folder on your computer. The shaders do not have to be made again.";
}
} // namespace hyrule
