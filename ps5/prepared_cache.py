"""Validate and atomically stage a complete PC-prepared PS5 shader package."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import tempfile
import runpy

ROOT=Path(__file__).resolve().parents[1]
RECORD_HASHES=runpy.run_path(str(ROOT/'ps5/record_hashes.py'))
SELECTION=runpy.run_path(str(ROOT/'ps5/selection_coverage.py'))
PROGRAM_FILES=('hyrule_programs.zst.bin','hyrule_programs.zst.idx','programs.manifest','hyrule_programs.meta.bin','hyrule_programs.meta.idx')
# The one record of the driver this package is made for: ps5/driver/manifest.json
PINNED_ARCHIVE=json.loads((ROOT/'ps5/driver/manifest.json').read_text())['artifact']['sha256']
# The renderer's own large compute kernels (AMD FSR 4 Lite): optional. A package without them does not offer FSR 4.
KERNELS='hyrule_kernels.pack'


def kernels_identity():
    return runpy.run_path(str(ROOT/'nx2/fsr4_sets.py'))['kernels_identity'](str(ROOT))


def validate_kernels(path,identity=None):
    """The pack as gpu/vk/prepared_kernels.h reads it, every record's digest too; the records' names"""
    data=Path(path).read_bytes();head=struct.Struct('<8sII16s64sII');row=struct.Struct('<24sQQ64s')
    if len(data)<head.size:raise ValueError('prepared kernel pack is truncated')
    magic,vendor,device,uuid,kernels,count,zero=head.unpack_from(data)
    if magic!=b'OBKRN001' or zero or not 1<=count<=64:raise ValueError('prepared kernel pack header is invalid')
    pin=json.loads((ROOT/'ps5/driver/manifest.json').read_text())['pipeline_cache']
    if (vendor,device,uuid.hex())!=(pin['vendor_id'],pin['device_id'],pin['uuid']):raise ValueError('prepared kernel pack is for another driver')
    if kernels.decode('ascii','replace')!=(identity or kernels_identity()):raise ValueError('prepared kernel pack is for other kernels')
    at=head.size+row.size*count
    if len(data)<at:raise ValueError('prepared kernel pack is truncated')
    names=[]
    for number in range(count):
        name,offset,size,sha=row.unpack_from(data,head.size+row.size*number);name=name.rstrip(b'\0').decode('ascii')
        if not name or name in names or offset!=at or size<32 or offset+size>len(data):raise ValueError('prepared kernel pack table is invalid')
        if hashlib.sha256(data[offset:offset+size]).hexdigest().encode()!=sha:raise ValueError('prepared kernel record differs: '+name)
        names.append(name);at+=size
    if len(data)!=at+64 or hashlib.sha256(data[:head.size+row.size*count]).hexdigest().encode()!=data[at:]:
        raise ValueError('prepared kernel pack table digest differs')
    return names


def kernels_current(directory):
    path=Path(directory)/KERNELS
    try:return path.is_file() and bool(validate_kernels(path))
    except (OSError,ValueError):return False


def source_identity(profile=None):
    translator=runpy.run_path(str(ROOT/'nx2/translator_files.py'))['stamp'](str(ROOT/'gpu/vk'))
    model=runpy.run_path(str(ROOT/'nx2/offline_build_inputs.py'))['producer_identity'](ROOT)
    result={'translator_stamp':translator,'serializer_sha256':digest(ROOT/'gpu/vk/program_info_wire.h'),
            'target_model_sha256':model,'metadata_wire_version':2}
    result['known_state_sources_sha256']=known_state_identity(ROOT)
    if profile is not None:
        env={}
        for line in Path(profile).read_text().splitlines():
            line=line.strip()
            if line and not line.startswith('#') and '=' in line:
                key,value=line.split('=',1);env[key]=value
        names=re.findall(r'"((?:RX_VK_|EDEN_)[A-Z0-9_]+)"',(ROOT/'gpu/vk/program_stamp_env.h').read_text())
        names+=['RX_VK_HANDLE_TABLES','RX_VK_EARLY_FRAGMENT_TESTS','RX_VK_WARP64','RX_VK_NATIVE_FADD',
                'RX_VK_GP_TABLE','RX_VK_GP_LAYOUT','HOS_DEPTH_MINUS_W']
        env['RX_VK_GP_LAYOUT']='ps5'
        env.setdefault('RX_VK_GP_TABLE','1')
        result['translation_options']={name:env[name] for name in sorted(set(names)) if name in env}
    return result


def known_state_identity(root):
    root=Path(root);states=hashlib.sha256()
    pipeline=runpy.run_path(str(root/'nx2/pipeline_states.py'))
    for path in pipeline['sources'](str(root/'assets/pipeline_states')):
        path=Path(path)
        states.update(path.relative_to(root/'assets/pipeline_states').as_posix().encode())
        states.update(bytes.fromhex(digest(path)))
    states.update((root/'nx2/pipeline_states.py').read_bytes().replace(b'\r\n',b'\n'))
    return states.hexdigest()


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(4<<20),b''):h.update(block)
    return h.hexdigest()


def validate_programs(directory,seed):
    directory,seed=Path(directory),Path(seed)
    try:
        text=(directory/'programs.manifest').read_text(encoding='ascii')
        pattern=(r'HYRULE_PROGRAM_BANK_2\ncache_stamp ([0-9a-f]{16})\nseed_programs ([0-9]+)\n'
                 r'seed_stages ([0-9]+)\nseed_sha256 ([0-9a-f]{64})\nrecords ([0-9]+)\n'
                 r'failed ([0-9]+)\nskipped ([0-9]+)\ncapped ([0-9]+)\n'
                 r'bank_sha256 ([0-9a-f]{64})\nindex_sha256 ([0-9a-f]{64})\nmetadata_sha256 ([0-9a-f]{64})\nmetadata_index_sha256 ([0-9a-f]{64})\ncomplete 1\n')
        m=re.fullmatch(pattern,text)
        if m is None:raise ValueError('incomplete or malformed program manifest')
        stamp,programs,stages,seed_hash,records,failed,skipped,capped,bank_hash,index_hash,meta_hash,meta_index_hash=m.groups()
        stamp,programs,stages,records=int(stamp,16),int(programs),int(stages),int(records)
        if not min(programs,stages,records)>0 or records>1000000 or any(int(v) for v in (failed,skipped,capped)):
            raise ValueError('incomplete program inventory')
        if digest(seed)!=seed_hash:raise ValueError('owner seed content differs')
        with seed.open('rb') as f:header=f.read(16)
        if len(header)!=16 or header[:8]!=b'HKSEED01' or struct.unpack('<II',header[8:])!=(programs,stages):
            raise ValueError('owner seed inventory differs')
        bank=directory/PROGRAM_FILES[0];index=directory/PROGRAM_FILES[1]
        if digest(bank)!=bank_hash or digest(index)!=index_hash:raise ValueError('program bank or index content differs')
        if index.stat().st_size!=16+20*records:raise ValueError('incomplete program index')
        compute_keys=set()
        with bank.open('rb') as b,index.open('rb') as i:
            if b.read(16)!=struct.pack('<IIQ',0x32505348,0,stamp) or i.read(16)!=struct.pack('<IIQ',0x58495048,1,stamp):
                raise ValueError('program bank or index identity differs')
            end=bank.stat().st_size
            for _ in range(records):
                record=i.read(20)
                if b.read(20)!=record:raise ValueError('program index names a different record')
                key,size,kind=struct.unpack('<QQI',record)
                if not size or size>256<<20 or kind&~127 or size>end-b.tell():raise ValueError('invalid program record bounds')
                if kind&1 and not kind&64:compute_keys.add(key)
                b.seek(size,1)
            if b.tell()!=end:raise ValueError('program index does not cover the whole bank')
        metadata=directory/'hyrule_programs.meta.bin';meta_index=directory/'hyrule_programs.meta.idx'
        if digest(metadata)!=meta_hash or digest(meta_index)!=meta_index_hash:raise ValueError('program metadata content differs')
        with metadata.open('rb') as b,meta_index.open('rb') as i:
            if b.read(16)!=b'OBMETA02'+struct.pack('<Q',stamp):raise ValueError('program metadata identity differs')
            header=i.read(24)
            if len(header)!=24 or header[:16]!=b'OBMIDX02'+struct.pack('<Q',stamp):raise ValueError('program metadata index identity differs')
            count=struct.unpack('<Q',header[16:])[0]
            if count!=len(compute_keys) or i.seek(0,2)!=24+32*count:raise ValueError('incomplete compute metadata index')
            i.seek(24);at=16;seen=set();end=metadata.stat().st_size
            for _ in range(count):
                key,offset,stored,plain=struct.unpack('<QQQQ',i.read(32))
                if key not in compute_keys or key in seen or offset!=at or not stored or not plain or offset>end or stored>end-offset:
                    raise ValueError('invalid program metadata record')
                seen.add(key);at+=stored
            if at!=end or seen!=compute_keys:raise ValueError('program metadata does not cover compute inventory')
        return {'stamp':f'{stamp:016x}','programs':programs,'stages':stages,'records':records,'seed_sha256':seed_hash}
    except (OSError,UnicodeError,struct.error) as error:
        raise ValueError(f'prepared program package invalid: {error}') from error


def relative_file(directory,name):
    p=PurePosixPath(name)
    if not name or p.is_absolute() or '..' in p.parts or '\\' in name:
        raise ValueError('invalid prepared artifact path')
    path=directory.joinpath(*p.parts)
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(directory.resolve()):
        raise ValueError('missing or redirected prepared artifact: '+name)
    return path


def validate_driver(directory,profile=None):
    try:
        data=json.loads((directory/'driver.manifest.json').read_text())
    except (OSError,ValueError) as error:raise ValueError('complete driver manifest is required') from error
    if data.get('schema')!=1 or data.get('complete') is not True or data.get('archive_sha256')!=PINNED_ARCHIVE:
        raise ValueError('incomplete or incompatible driver preparation')
    import runpy
    expected_recipe=runpy.run_path(str(ROOT/'nx2/driver_recipe.py'))['stamp'](ROOT)
    if data.get('recipe_sha256')!=expected_recipe:raise ValueError('driver pipeline recipes differ from this source checkout')
    options=runpy.run_path(str(ROOT/'ps5/driver_profile.py'))
    compiler=data.get('compiler',{})
    stored_profile=compiler.get('pipeline_profile')
    try:
        profile_hash=options['fingerprint'](stored_profile)
    except ValueError as error:
        raise ValueError('driver pipeline profile identity is missing or incomplete') from error
    if compiler.get('pipeline_profile_sha256')!=profile_hash:
        raise ValueError('driver pipeline profile identity differs from its proof')
    if profile is not None and stored_profile!=options['from_profile'](profile):
        raise ValueError('driver pipeline profile differs from the requested startup profile')
    if data.get('program_manifest_sha256')!=digest(directory/'programs.manifest'):
        raise ValueError('driver cache was prepared for another program inventory')
    coverage=data.get('coverage',{})
    for kind in ('libraries','compute'):
        expected,completed=coverage.get(kind+'_expected'),coverage.get(kind+'_completed')
        if type(expected) is not int or expected<1 or type(completed) is not int or expected!=completed:
            raise ValueError('incomplete driver '+kind+' coverage')
    if any(coverage.get(key)!=0 for key in ('failed','skipped','capped')):
        raise ValueError('incomplete driver coverage')
    if type(coverage.get('known_expected')) is not int or coverage['known_expected']<1 or coverage.get('known_completed')!=coverage['known_expected']:
        raise ValueError('incomplete known graphics state coverage')
    files=data.get('files')
    if not isinstance(files,dict) or not files:raise ValueError('missing prepared driver files')
    if not {'driver.manifest','known_states.bin','hyrule_driver.pack','hyrule_driver.pack.idx'}.issubset(files):
        raise ValueError('missing prepared driver inventory files')
    for name,record in files.items():
        path=relative_file(directory,name)
        if record!={'size':path.stat().st_size,'sha256':digest(path)}:
            raise ValueError('driver cache artifact differs: '+name)
    stamp=re.search(r'^cache_stamp ([0-9a-f]{16})$',(directory/'programs.manifest').read_text(),re.M)[1]
    if data.get('program_stamp')!=stamp:raise ValueError('driver target differs from program stamp')
    text=('HYRULE_DRIVER_CACHE_1\nprogram_stamp '+stamp+'\narchive_sha256 '+PINNED_ARCHIVE+
          '\nrecipe_sha256 '+expected_recipe+'\nprogram_manifest_sha256 '+data['program_manifest_sha256']+
          '\npack_sha256 '+files['hyrule_driver.pack']['sha256']+
          '\nindex_sha256 '+files['hyrule_driver.pack.idx']['sha256']+'\n'+
          ''.join(f'{key} {coverage[key]}\n' for key in ('libraries_expected','libraries_completed',
              'compute_expected','compute_completed','failed','skipped','capped'))+'complete 1\n')
    if (directory/'driver.manifest').read_text()!=text:raise ValueError('runtime driver manifest differs from completed preparation')
    with (directory/'known_states.bin').open('rb') as f:header=f.read(16)
    if header!=b'OBKNOWN1'+struct.pack('<Q',coverage['known_expected']):
        raise ValueError('known graphics state inventory differs from completed preparation')
    if ('twin_driver_composition' in compiler or 'twin-driver-proof.json' in files
            or (directory/'twin-driver-proof.json').exists()):
        # Search twin records completed with their base known states; earlier layers are bound by the base completion.
        checker=runpy.run_path(str(ROOT/'ps5/twin_driver_cache.py'))['verify_composition']
        try:checker(directory,data)
        except (KeyError,IndexError,TypeError,struct.error,OSError) as error:
            raise ValueError('malformed twin driver composition proof') from error
    elif ('compute_search_composition' in compiler or 'compute-search-proof.json' in files
            or (directory/'compute-search-proof.json').exists()):
        # Appended compute search twins; its proof binds any strict-binding layer of the base by hash.
        checker=runpy.run_path(str(ROOT/'ps5/compute_search_cache.py'))['verify_composition']
        try:checker(directory,data)
        except (KeyError,IndexError,TypeError,struct.error,OSError) as error:
            raise ValueError('malformed compute search composition proof') from error
    elif ('strict_binding_composition' in compiler or 'strict-binding-proof.json' in files
            or (directory/'strict-binding-proof.json').exists()):
        checker=runpy.run_path(str(ROOT/'ps5/strict_binding_cache.py'))['verify_composition']
        try:checker(directory,data)
        except (KeyError,IndexError,TypeError,struct.error,OSError) as error:
            raise ValueError('malformed strict composition proof') from error
    return data


def seal(directory,seed,profile=None,target_identity=None,*,coverage_inputs=None):
    directory=Path(directory)
    programs=validate_programs(directory,seed);driver=validate_driver(directory,profile)
    if profile is None or target_identity is None:raise ValueError('actual PC target identity and startup profile are required to seal preparation')
    source=source_identity(profile)
    if (target_identity.get('cache_stamp')!=programs['stamp'] or
        target_identity.get('translator_stamp')!=source['translator_stamp'] or
        target_identity.get('metadata_wire_version')!=2 or target_identity.get('layout')!='ps5'):
        raise ValueError('actual PC target identity differs from prepared inventory')
    RECORD_HASHES['generate'](directory,seed)
    if coverage_inputs is not None:
        SELECTION['generate'](directory,seed,profile,target_identity,**coverage_inputs)
    SELECTION['validate'](directory,seed,profile,target_identity)
    names=set(PROGRAM_FILES)|{'driver.manifest.json',SELECTION['FILE']}|set(driver['files'])|set(RECORD_HASHES['FILES'])
    if (directory/KERNELS).is_file():
        validate_kernels(directory/KERNELS);names.add(KERNELS)
    files={name:{'size':relative_file(directory,name).stat().st_size,'sha256':digest(directory/name)} for name in sorted(names)}
    completion={'schema':1,'complete':True,'program_cache_format':2,'programs':programs,
                'source_identity':source,'target_identity':target_identity,
                'driver_archive_sha256':PINNED_ARCHIVE,'files':files}
    temp=directory/'completion.json.tmp'
    temp.write_text(json.dumps(completion,indent=2,sort_keys=True)+'\n')
    temp.replace(directory/'completion.json')
    return completion


def validate_inputs(directory,seed,profile=None,*,stale_kernels=False):
    # stale_kernels: a pack of older kernels, or none where one is listed, is let through (the preparation replaces it)
    directory=Path(directory)
    try:data=json.loads((directory/'completion.json').read_text())
    except (OSError,ValueError) as error:raise ValueError('complete PC-prepared shader package is required') from error
    if data.get('schema')!=1 or data.get('complete') is not True or data.get('program_cache_format')!=2:
        raise ValueError('incomplete prepared package')
    programs=validate_programs(directory,seed);driver=validate_driver(directory,profile)
    source=source_identity(profile)
    stored=data.get('source_identity',{})
    if any(stored.get(key)!=value for key,value in source.items()):
        raise ValueError('prepared translator, target model or translated profile differs from this checkout')
    target=data.get('target_identity',{})
    if (target.get('cache_stamp')!=programs['stamp'] or target.get('translator_stamp')!=source['translator_stamp'] or
        target.get('metadata_wire_version')!=2 or target.get('layout')!='ps5'):
        raise ValueError('prepared target identity differs from inventory')
    names=set(PROGRAM_FILES)|{'driver.manifest.json'}|set(driver['files'])|set(RECORD_HASHES['FILES'])
    if SELECTION['FILE'] in data.get('files',{}):names.add(SELECTION['FILE'])
    if KERNELS in data.get('files',{}):names.add(KERNELS)
    if data.get('programs')!=programs or data.get('driver_archive_sha256')!=PINNED_ARCHIVE or set(data.get('files',{}))!=names:
        raise ValueError('prepared package inventory differs')
    for name,record in data['files'].items():
        if name==KERNELS and stale_kernels:continue
        path=relative_file(directory,name)
        if record!={'size':path.stat().st_size,'sha256':digest(path)}:raise ValueError('prepared artifact differs: '+name)
    if KERNELS in data['files'] and not stale_kernels:validate_kernels(directory/KERNELS)
    RECORD_HASHES['validate'](directory,seed)
    return data


def validate(directory,seed,profile=None,*,stale_kernels=False):
    data=validate_inputs(directory,seed,profile,stale_kernels=stale_kernels)
    if SELECTION['FILE'] not in data['files']:
        raise ValueError('complete selection coverage proof is required before publication')
    SELECTION['validate'](Path(directory),seed,profile,data['target_identity'])
    return data


def stage(directory,app,seed,profile=None):
    directory,app=Path(directory),Path(app)
    data=validate(directory,seed,profile)
    destination=app/'prepared'
    if destination.exists():raise ValueError('prepared destination already exists; use fresh title staging')
    with tempfile.TemporaryDirectory(prefix='.prepared-',dir=app) as temp:
        temp=Path(temp)
        for name in (*data['files'],'completion.json'):
            target=temp/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(directory/name,target)
            target.chmod(0o666)
        validate(temp,seed,profile)
        temp.chmod(0o777)
        temp.rename(destination)
    return destination


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory',type=Path);p.add_argument('--seed',required=True,type=Path)
    p.add_argument('--seal',action='store_true');p.add_argument('--app',type=Path)
    p.add_argument('--profile',type=Path);p.add_argument('--target-identity',type=Path);args=p.parse_args()
    identity=json.loads(args.target_identity.read_text()) if args.target_identity else None
    result=seal(args.directory,args.seed,args.profile,identity) if args.seal else validate(args.directory,args.seed,args.profile)
    if args.app:stage(args.directory,args.app,args.seed,args.profile)
    print('Complete prepared cache:',result['programs'])
if __name__=='__main__':main()
