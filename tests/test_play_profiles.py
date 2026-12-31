"""The play profiles: their settings against the real option enums and host rules, and one prepared package for all."""
from pathlib import Path
import runpy
ROOT=Path(__file__).resolve().parents[1]
PROFILES={'4K-FSR1-30':('1920x1080','auto','4k-fsr1-30'),'1080P-FSR1-60':('1280x720','1920x1080','1080p-fsr1-60')}
TEMPORAL={'1080P-FSR4-60':('1920x1080','1920x1080','1080p-fsr4-60'),'1080P-FSR4-FG60':('1920x1080','1920x1080','1080p-fsr4-fg60'),
          '1440P-FSR4-FG60':('2560x1440','auto','1440p-fsr4-fg60'),'4K-FSR4-30':('3840x2160','auto','4k-fsr4-30')}
GENERATED={'1080P-FSR4-FG60','1440P-FSR4-FG60'}   # (30 of the game's, 60 shown)
LOCKED={'4K-FSR4-30'}   # (30, none made: no memory for frames of 4K)
SHARE={'1440P-FSR4-FG60':'3','4K-FSR4-30':'4'}   # (the Render resolution row: 67 % and 50 %; the others 83 %)


def settings(path):
    return dict(line.strip().split('=',1) for line in path.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith('#') and '=' in line)


def main():
    assert sorted(p.stem for p in (ROOT/'PREMADE-PROFILES').glob('*.txt'))==sorted([*PROFILES,*TEMPORAL,'PS5']),'only the play profiles'
    assert sorted(p.stem for p in (ROOT/'PREMADE-PROFILES').glob('*.ini'))==sorted([*PROFILES,*TEMPORAL,'PS5'])   # (PS5: tests/test_picture_modes.py)
    package=runpy.run_path(str(ROOT/'ps5/prepared_cache.py'));driver=runpy.run_path(str(ROOT/'ps5/driver_profile.py'))
    identities=set()
    for name,(size,display,options) in PROFILES.items():
        stem=ROOT/'PREMADE-PROFILES'/name
        env,opts=settings(stem.with_suffix('.txt')),settings(stem.with_suffix('.ini'))
        assert env['HOS_HANDHELD']=='0' and opts['handheld_profile']=='0'
        assert env['HOS_OUTPUT_RES']==opts['output_res']==size,name
        assert float(env['HOS_RES_SCALE'])==1 and opts['resolution']=='1'
        assert env['HOS_PS5_DISPLAY']==display and env['HOS_OPTIONS_PROFILE']==options
        assert env['RX_VK_FRAMEGEN']=='0' and opts['frame_generation']=='0' and env['RX_VK_FSR_FG']=='0'
        assert opts['upscaling']=='3' and opts['dlss']=='6' # spatial FSR1, temporal Off
        assert opts['vsync']=='1' and opts['motion_controls']=='1' and opts['hdr']=='0'
        assert env['RX_VK_GPL']=='1' and env['RX_VK_NO_STATE_LIST']=='1'
        identities.add(repr((package['source_identity'](stem.with_suffix('.txt'))['translation_options'],
                             driver['from_profile'](stem.with_suffix('.txt')))))
    for name,(size,display,options) in TEMPORAL.items():
        stem=ROOT/'PREMADE-PROFILES'/name
        env,opts=settings(stem.with_suffix('.txt')),settings(stem.with_suffix('.ini'))
        assert env['HOS_HANDHELD']=='0' and opts['handheld_profile']=='0'
        assert env['HOS_OUTPUT_RES']==opts['output_res']==size and env['HOS_PS5_DISPLAY']==display,name
        assert env['HOS_OPTIONS_PROFILE']==options
        if name in GENERATED:   # (a made frame needs a refresh of its own: gpu/vk/framegen_rules.h; and the console's default is off)
            assert env['HOS_PERF_30']=='1' and env['HOS_FPS_MAX']=='30' and env['RX_VK_FRAMEGEN']=='1'
            assert opts['frame_generation']==opts['frame_generation_by']=='2' and opts['frame_pacing']=='1' and 'RX_VK_FSR_FG' not in env
        elif name in LOCKED:
            assert env['HOS_PERF_30']=='1' and env['HOS_FPS_MAX']=='30' and env['RX_VK_FRAMEGEN']==opts['frame_generation']=='0'
        else:
            assert env['HOS_PERF_30']=='0' and 'HOS_FPS_MAX' not in env and env['RX_VK_FRAMEGEN']==opts['frame_generation']=='0'
        # AMD FSR 4 in the Upscaler row at the profile's share, and nothing in the .txt that holds the two rows
        assert opts['dlss']=='4' and opts['resolution']==SHARE.get(name,'8') and opts['upscaling']=='3'
        assert env['HOS_DYNRES']==env['HOS_RES_SCALE']=='menu' and not {'RX_VK_FSR4','RX_VK_FSR'}&set(env)
        assert opts['vsync']=='1' and opts['motion_controls']=='1' and opts['hdr']=='0'
        assert env['RX_VK_GPL']=='1' and env['RX_VK_NO_STATE_LIST']=='1' and env.get('RX_VK_CAPTURE','0')=='0'
        identities.add(repr((package['source_identity'](stem.with_suffix('.txt'))['translation_options'],
                             driver['from_profile'](stem.with_suffix('.txt')))))
    assert len(identities)==1,'all profiles must select the same prepared shader package'
    for path in (ROOT/'PREMADE-PROFILES').glob('*.txt'):   # (fewer GPU waits: the native 60 with FSR 4 only, until a console has shown them good)
        lines=path.read_text().splitlines(); own=path.stem=='1080P-FSR4-60'
        assert ('RX_VK_DISPATCH_WAIT=0' in lines)==own and ('RX_VK_BARRIER_LEAN=1' in lines)==own,path.stem
        assert not any(l.startswith('HOS_PS5_SWAP_WANT_MB') for l in lines),path.stem   # (1536 cost Oberon stutters: docs/memory-limits.md)
        assert ('RX_VK_VRAM_MB=1280' in lines)==(path.stem in GENERATED|LOCKED),path.stem
    four,sixty=(settings(ROOT/'PREMADE-PROFILES'/f'{n}.txt') for n in PROFILES)
    assert four['HOS_FPS_MAX']=='30' and four['HOS_PERF_30']=='1'   # a locked, evenly paced 30
    assert sixty['HOS_PERF_30']=='0' and 'HOS_FPS_MAX' not in sixty  # the display's 60 is the cap
    rows=(ROOT/'gpu/vk/upscaler_rows.h').read_text()
    assert 'OFF = 6' in rows and 'FSR4 = 4' in rows and 'kPercent[] = {0, 100, 75, 67, 50, 58, 33, 42, 83, 92}' in rows
    menu=(ROOT/'gpu/vk/vk_menu.cpp').read_text()
    vi=(ROOT/'host/nn_vi.c').read_text();applet=(ROOT/'host/nn_applet.c').read_text()
    assert 'getenv("HOS_RES_SCALE")' in vi and 'e || ini_text("output_res"' in applet
    assert 'opts.framegen_by == 2 ? 1u : 0u' in (ROOT/'gpu/vk/vk_fsr3fi.cpp').read_text()   # the row's 2 asks for FSR 3.1 by name
    assert '&opts.framegen_by, 0, 2, 1' in menu and 'want = flip && hos_vi_fps_now() == 30 && !framegen_on()' in (ROOT/'gpu/vk/vk_replay.cpp').read_text()
    assert 'strcmp(e, "menu") ? e : NULL' in vi and 'getenv("HOS_DYNRES"); e && strcmp(e, "menu")' in menu  # the row decides
    fsr1=(ROOT/'gpu/vk/fsr1_output.h').read_text()
    assert 'filter == 3' in fsr1 and '(dw > w || dh > h)' in fsr1   # FSR1 enlarges both profiles' 3D to the display
    print('PASS: 4K (1080p, 30) and 1080p (720p, 60) FSR1 profiles, FSR 4 profiles at 1080p, 1440p and 4K, one prepared package')


if __name__=='__main__':main()
