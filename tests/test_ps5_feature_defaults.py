"""The PS5's own features are on from the first start: the light bar, the trigger feel, HD rumble, the controller speaker and 5.1. In the
profiles a new player's settings come from, and where a settings file does not name them. The microphone stays off until it is turned on."""
from pathlib import Path
import re, subprocess, tempfile
ROOT = Path(__file__).resolve().parents[1]
WANTED = {"light_bar": "1", "trigger_feel": "1", "hd_rumble": "1", "controller_speaker": "1", "controller_speaker_volume": "100",
          "audio_output": "2", "controller_microphone": "0"}


def main():
    profiles = sorted((ROOT / "PREMADE-PROFILES").glob("*.ini"))
    assert len(profiles) == 7
    for path in profiles:
        lines = [line.split("=", 1) for line in path.read_text().splitlines() if "=" in line]
        for key, value in WANTED.items():
            assert [v for k, v in lines if k == key] == [value], f"{path.name}: {key} is to be there once, as {value}"

    menu = (ROOT / "gpu/vk/vk_menu.cpp").read_text()
    init = menu[menu.index("\nvoid menu_init() {"):]
    before = init[:init.index("fopen(ini_path()")]
    assert re.search(r"#ifdef __PROSPERO__\n[^#]*opts\.pad_light = opts\.pad_triggers = opts\.pad_speaker = 1, opts\.audio_output = 2;[^#]*#endif", before), \
        "the menu's own values, before the settings file is read"

    audio = (ROOT / "host/nn_audio.c").read_text()
    start = audio.index("static int au_menu_output(void) {")
    body = audio[start:audio.index("\n}\n", start) + 3]
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        source = folder / "layout.c"
        source.write_text("#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\nstatic const char *at;\n"
                          "static const char *hos_options_file(void) { return at; }\n" + body +
                          "int main(int n, char **a) { at = a[n - 1]; printf(\"%d\", au_menu_output()); return 0; }\n")
        saved = folder / "saved.ini"
        for flags, none in ((["-D__PROSPERO__"], 2), (["-U__PROSPERO__"], 0)):
            exe = folder / "layout"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", *flags, str(source), "-o", str(exe)], check=True)
            for text, want in ((None, none), ("volume=80\n", none), ("audio_output=0\n", 0), ("audio_output=1\n", 1), ("audio_output=2\n", 2), ("audio_output=9\n", 3)):
                saved.unlink(missing_ok=True)
                if text is not None:
                    saved.write_text(text)
                got = int(subprocess.run([str(exe), str(saved)], check=True, capture_output=True, text=True).stdout)
                assert got == want, (flags, text, got, want)
    print("PASS: light bar, trigger feel, HD rumble, controller speaker and 5.1 are on from the first start; the microphone is not")


if __name__ == "__main__":
    main()
