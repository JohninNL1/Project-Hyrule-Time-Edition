"""Publish driver completion only after a full real compilation and cold-cache verification."""
import hashlib
import json
from pathlib import Path
import struct
import re
import runpy

ARCHIVE=json.loads((Path(__file__).resolve().parent/'driver/manifest.json').read_text())['artifact']['sha256']

def sha256(path):
 with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def publish(directory,stats,compiler):
 directory=Path(directory)
 for kind in ('libraries','compute'):
  expected=stats.get(kind+'_expected');completed=stats.get(kind+'_completed')
  if type(expected) is not int or expected<1 or expected!=completed:raise ValueError('incomplete driver '+kind+' coverage')
 if stats.get('failed')!=0 or stats.get('cache_misses')!=0 or stats.get('known_expected')!=stats.get('known_completed'):
  raise ValueError('incomplete driver verification')
 if compiler.get('console_archive',{}).get('sha256')!=ARCHIVE:raise ValueError('driver compiler archive differs')
 profile_tools=runpy.run_path(str(Path(__file__).with_name('driver_profile.py')))
 profile=compiler.get('pipeline_profile')
 if not isinstance(profile,dict) or profile_tools['from_profile'](profile)!=profile or compiler.get('pipeline_profile_sha256')!=profile_tools['fingerprint'](profile):raise ValueError('driver pipeline profile proof is missing or differs')
 if not re.fullmatch('[0-9a-f]{64}',compiler.get('frontend_sha256','')):raise ValueError('driver frontend identity is missing')
 manifest=(directory/'programs.manifest').read_text()
 record=re.search(r'^records ([0-9]+)$',manifest,re.M)
 if not record or stats.get('programs')!=int(record[1]):raise ValueError('incomplete driver program record coverage')
 with (directory/'known_states.bin').open('rb') as stream:
  header=stream.read(16)
 if len(header)!=16 or header[:8]!=b'OBKNOWN1' or stats.get('known_expected')!=struct.unpack_from('<Q',header,8)[0]:raise ValueError('incomplete known graphics state coverage')
 program_hash=sha256(directory/'programs.manifest')
 compiler=dict(compiler,program_inputs={name:sha256(directory/name) for name in ('hyrule_programs.zst.bin','hyrule_programs.zst.idx','hyrule_programs.meta.bin','hyrule_programs.meta.idx','known_states.bin')})
 files={name:{'size':(directory/name).stat().st_size,'sha256':sha256(directory/name)} for name in ('hyrule_driver.pack','hyrule_driver.pack.idx','known_states.bin')}
 stamp=stats['stamp'];recipe=compiler.get('recipe_sha256','')
 if not re.fullmatch('[0-9a-f]{64}',recipe):raise ValueError('driver recipe identity is missing')
 coverage={k:stats[k] for k in ('libraries_expected','libraries_completed','compute_expected','compute_completed','known_expected','known_completed','failed')};coverage.update(skipped=0,capped=0,substituted_networks=stats.get('substituted_networks',0))
 text=('HYRULE_DRIVER_CACHE_1\nprogram_stamp '+stamp+'\narchive_sha256 '+ARCHIVE+'\nrecipe_sha256 '+recipe+'\nprogram_manifest_sha256 '+program_hash+'\npack_sha256 '+files['hyrule_driver.pack']['sha256']+'\nindex_sha256 '+files['hyrule_driver.pack.idx']['sha256']+'\n'+''.join(f'{key} {coverage[key]}\n' for key in ('libraries_expected','libraries_completed','compute_expected','compute_completed','failed','skipped','capped'))+'complete 1\n')
 marker=directory/'driver.manifest';temp=directory/'driver.manifest.tmp';temp.write_text(text);temp.replace(marker)
 files[marker.name]={'size':marker.stat().st_size,'sha256':sha256(marker)}
 data={'schema':1,'complete':True,'archive_sha256':ARCHIVE,'program_manifest_sha256':program_hash,'program_stamp':stamp,'recipe_sha256':recipe,'coverage':coverage,'statistics':stats,'files':files,'compiler':compiler,'verification':'Every record has an exact current program/module/metadata/cache identity bound to a separate-process cold proof with FAIL_ON_PIPELINE_COMPILE_REQUIRED and disabled empty Mesa disk cache. Unchanged proven records are reused; changed records are compiled and cold-verified per completed chunk. Zero cache misses.'}
 temp=directory/'driver.manifest.json.tmp';temp.write_text(json.dumps(data,indent=2,sort_keys=True)+'\n');temp.replace(directory/'driver.manifest.json')
 return data
