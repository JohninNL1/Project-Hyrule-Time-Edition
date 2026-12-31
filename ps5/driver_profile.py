"""Portable identity for the exact driver options consumed by the pipeline producer."""
import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

KEYS=('RADV_DEBUG','RX_VK_GPL','RX_VK_GPL_NO_CACHE','RX_VK_NOOPT','RX_VK_NO_A2C','RX_VK_MESH_OPT')

def from_environment(environment):
    return {name:'' if environment.get(name) is None else str(environment[name]) for name in KEYS}

def from_profile(profile=None):
    environment={'RADV_DEBUG':'nongg'}
    if isinstance(profile,Mapping):environment.update(profile)
    elif profile is not None:
        for line in Path(profile).read_text().splitlines():
            line=line.strip()
            if line and not line.startswith('#') and '=' in line:
                key,value=line.split('=',1);environment[key]=value
    def enabled(value):return value is not None and str(value).strip(' \t\r\n').lower() not in ('','0','false','off','no')
    if 'RX_VK_GPL' in environment and not enabled(environment['RX_VK_GPL']):raise ValueError('prepared driver requires graphics pipeline libraries')
    if any(enabled(environment.get(name)) for name in ('RX_VK_NOOPT','RX_VK_GPL_NO_CACHE','HOS_PS5_NGG')):raise ValueError('prepared driver requires optimized cached GPL and RADV nongg')
    environment['RX_VK_GPL']='1'
    result=from_environment(environment)
    if result['RADV_DEBUG']!='nongg':raise ValueError('prepared driver requires pinned RADV_DEBUG=nongg')
    return result

def fingerprint(profile):
    if not isinstance(profile,Mapping) or set(profile)!=set(KEYS):raise ValueError('incomplete prepared pipeline profile')
    return hashlib.sha256(json.dumps(from_environment(profile),sort_keys=True,separators=(',',':')).encode()).hexdigest()
