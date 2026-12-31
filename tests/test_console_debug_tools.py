"""The menu's Debug page works on the PS5 too: the host code that carries out its rows (teleport, flight, free camera, inventory,
clock, age) is compiled there. It was left out while the menu still showed the rows, so Travel only closed the menu."""
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[1]


def main():
    text=(ROOT/'host/hos_main.c').read_text()
    guards=re.findall(r'^#if .*\(the debug tools:.*$',text,re.M)
    assert len(guards)==9,len(guards)
    assert all('defined(__PROSPERO__)' in g for g in guards),guards
    # what the player's update runs is inside such a part: the menu's action, taken once and carried out
    hook=text[text.index('void hos_oot_lift_player('):]
    hook=hook[:hook.index('\n}\n')]
    assert hook.index('defined(__PROSPERO__)')<hook.index('oot_update_player_cheats(c, actor, components);')
    assert 'rx_option(HOS_OPT_CHEAT_ACTION, 0)' in text and 'oot_teleport(c, actor,' in text
    print('PASS: the Debug page\'s tools are in the PS5 build')


if __name__=='__main__':main()
