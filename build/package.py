"""Build R10D super + whole-disk RAW from a GSI and portable device inputs on Linux."""
import argparse
import gzip
import importlib.util
import json
import lzma
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from common import CHUNK, SUPER_SIZE, check_gpt, copy_sparse, range_hash, sha, sparse_create
from super_verify import check_super

ROOT = Path(__file__).resolve().parents[1]

def verify(path, record):
    if path.stat().st_size != record['bytes'] or sha(path) != record['sha256']:
        raise ValueError('Input hash/size mismatch: '+str(path))

def fetch(url, path, expected):
    if path.exists():
        if sha(path) == expected: return
        raise ValueError('Existing download has wrong SHA256: '+str(path))
    req = urllib.request.Request(url,headers={'User-Agent':'R10D-local-builder/1.0'})
    try:
        with urllib.request.urlopen(req,timeout=120) as src,path.with_suffix('.partial').open('xb') as dst:
            shutil.copyfileobj(src,dst,CHUNK)
    except urllib.error.URLError as error:
        raise RuntimeError('GSI download failed; use --system with a verified local image') from error
    temp = path.with_suffix('.partial')
    if sha(temp) != expected: raise ValueError('Downloaded GSI hash mismatch')
    temp.rename(path)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rom',choices=['lineageos'],required=True)
    p.add_argument('--variant',choices=['gapps','vanilla'],default='gapps')
    p.add_argument('--inputs',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path,help='New delivery root, with ROM and rkdev subdirectories')
    p.add_argument('--system',type=Path,help='Raw or sparse system.img, optionally gzip/xz compressed')
    p.add_argument('--custom-system',action='store_true',help='Allow a newly source-built GSI instead of requiring the tested GSI hash')
    p.add_argument('--cache',type=Path,default=ROOT/'build/downloads')
    p.add_argument('--update-img',action='store_true',help='Also generate and roundtrip-verify Rockchip upgrade/update.img')
    p.add_argument('--update-tools',type=Path,help='Optional directory containing pinned Linux afptool/rkImageMaker')
    a = p.parse_args()
    if os.name != 'posix': raise ValueError('Run in Linux or WSL; the AOSP host tools are Linux x86_64')
    if platform.machine() != 'x86_64': raise ValueError('The bundled AOSP tools require Linux x86_64')
    inputs,out,cache = a.inputs.resolve(),a.out.resolve(),a.cache.resolve()
    key = a.rom+'-'+a.variant
    cfg = json.loads((ROOT/'build/versions.json').read_text())
    version = cfg[key]
    m = json.loads((inputs/'device.json').read_text())
    if m['disk_bytes'] != 31474057216 or m['prefix_bytes'] != 1115160576: raise ValueError('Wrong device layout')
    if out.exists(): raise ValueError('Choose a new output root; existing output is never overwritten')
    print('Verifying device input bundle...',flush=True)
    for rel,record in m['files'].items():
        path = (inputs/rel).resolve()
        if not path.is_relative_to(inputs): raise ValueError('Input path escapes device directory')
        verify(path,record)
    if m['files']['vendor_a.img']['sha256'] != '0490685155aae02faee33bdaab056a1736d0bb0349dccee77a5a7f2933fe87ba': raise ValueError('Wrong vendor revision')
    tools = inputs/'tools/bin'
    env = dict(os.environ,LD_LIBRARY_PATH=str(inputs/'tools/lib64'))
    for name in ['lpmake','simg2img','lpunpack']: (tools/name).chmod(0o755)
    cache.mkdir(parents=True,exist_ok=True)
    source = a.system.resolve() if a.system else cache/Path(version['url']).name
    if a.custom_system and not a.system: raise ValueError('--custom-system requires --system')
    if not a.system: fetch(version['url'],source,version['compressed_sha256'])
    out.mkdir(parents=True)
    work = out/'work'; work.mkdir()
    system = source
    if source.suffix in ['.gz','.xz']:
        system = work/'system-decompressed.img'
        opener = gzip.open if source.suffix == '.gz' else lzma.open
        with opener(source,'rb') as fi,system.open('xb') as fo: shutil.copyfileobj(fi,fo,CHUNK)
    with system.open('rb') as f: magic = f.read(4)
    if magic == b'\x3a\xff\x26\xed':
        raw = work/'system-raw.img'
        subprocess.run([str(tools/'simg2img'),str(system),str(raw)],env=env,check=True)
        system = raw
    with system.open('rb') as f:
        f.seek(1080)
        if f.read(2) != b'\x53\xef': raise ValueError('This recipe requires an ext4 ARM64 A/B GSI')
    digest = sha(system)
    if not a.custom_system and digest != version['system_sha256']: raise ValueError('GSI does not match pinned release; source-built images require --custom-system')
    # Both prebuilt and source-compiled GSIs use the same hardware adaptation.
    spec = importlib.util.spec_from_file_location('vendor_graphics',ROOT/'build/patch-vendor-graphics.py')
    graphics = importlib.util.module_from_spec(spec); spec.loader.exec_module(graphics)
    vendor = work/'vendor-graphics.img'
    graphics_report = graphics.patch(inputs/'vendor_a.img',vendor)
    if graphics_report['vendor_sha256'] != version['vendor_graphics_sha256']:
        raise ValueError('Patched vendor differs from pinned graphics/performance revision')
    logical = {'system_a':system,'vendor_a':vendor,'odm_a':inputs/'odm_a.img'}
    if sum(f.stat().st_size for f in logical.values()) > SUPER_SIZE-3*1048576:
        raise ValueError('System + vendor + odm exceed the original 4 GiB super partition')
    folder = 'LineageOS/'+('GApps' if a.variant == 'gapps' else 'Vanilla')
    package = out/folder; images = package/'images'; images.mkdir(parents=True)
    super_image = images/'super.img'
    args = [str(tools/'lpmake'),'--device-size',str(SUPER_SIZE),'--metadata-size','65536','--metadata-slots','3','--block-size','4096','--alignment','1048576','--super-name','super','--virtual-ab','--force-full-image','--group','rockchip_dynamic_partitions_a:'+str(SUPER_SIZE-1048576),'--group','rockchip_dynamic_partitions_b:0']
    for name in ['system','system_ext','vendor','product','odm']:
        for slot in ['a','b']:
            part = name+'_'+slot
            size = logical[part].stat().st_size if part in logical else 0
            args += ['--partition',f'{part}:readonly:{size}:rockchip_dynamic_partitions_{slot}']
            if size: args += ['--image',part+'='+str(logical[part])]
    args += ['--output',str(super_image)]
    print('Building 4 GiB super...',flush=True)
    subprocess.run(args,env=env,check=True)
    if super_image.stat().st_size != SUPER_SIZE: raise ValueError('Wrong super size')
    empty = [n+'_'+s for n in ['system','system_ext','vendor','product','odm'] for s in ['a','b'] if n+'_'+s not in logical]
    verified = check_super(super_image,{k:sha(v) for k,v in logical.items()},empty)
    steps = []
    partition_files = [('userdata','userdata-format-trigger-16MiB.img'),('metadata','metadata-clean.img'),('cache','cache-clean.img'),('vbmeta_a','vbmeta-test.img'),('vbmeta_b','vbmeta-test.img'),('super','super.img')]
    partition_files.append(('misc','misc-a.img'))
    for name,filename in partition_files:
        image = images/filename
        if not image.exists():
            if name == 'userdata': sparse_create(image,16*1024**2)
            else: copy_sparse(inputs/filename,image)
        steps.append({'name':name,'start_lba':m['parts'][name]['start_sector'],'bytes':image.stat().st_size,'sha256':sha(image),'image':'images/'+filename})
    firmware = package/'firmware'; firmware.mkdir()
    full = firmware/('r10d-'+key+'-emmc.img')
    sparse_create(full,m['disk_bytes'])
    print('Assembling sparse whole disk, preserving original boot chain...',flush=True)
    with full.open('r+b') as dst:
        for src,off in [(inputs/'boot-prefix.img',0),(inputs/'gpt-tail.img',m['tail_offset'])]+[(package/s['image'],s['start_lba']*512) for s in steps if s['name'] != 'userdata']:
            dst.seek(off)
            with src.open('rb') as fi: shutil.copyfileobj(fi,dst,CHUNK)
        dst.flush(); os.fsync(dst.fileno())
    with full.open('rb') as f:
        if check_gpt(f,1) != (1,m['disk_bytes']//512-1): raise ValueError('Primary GPT location mismatch')
        if check_gpt(f,m['disk_bytes']//512-1) != (m['disk_bytes']//512-1,1): raise ValueError('Backup GPT location mismatch')
        for s in steps:
            if range_hash(f,s['start_lba']*512,s['bytes']) != s['sha256']: raise ValueError('Full image partition mismatch: '+s['name'])
    full_digest = sha(full)
    reference_verified = not a.custom_system and bool(version.get('full_sha256'))
    if reference_verified and full_digest != version['full_sha256']: raise ValueError('Rebuilt whole image differs from the validated package')
    manifest = {'revision':version['revision']+('-custom-system' if a.custom_system else ''),'expected_device':m['device'],'disk_bytes':m['disk_bytes'],'steps':steps,'full_image':{'image':'firmware/'+full.name,'bytes':m['disk_bytes'],'sha256':full_digest},'custom_system_input':a.custom_system,'system_sha256':digest,'graphics_performance':graphics_report}
    (package/'package.json').write_text(json.dumps(manifest,indent=2)+'\n')
    reports = package/'reports'; reports.mkdir()
    (reports/'build-validation.json').write_text(json.dumps({'status':'PASS_OFFLINE_REBUILD','device_writes_performed':False,'matches_validated_whole_image':reference_verified,'super':verified,'manifest':manifest},indent=2)+'\n')
    (reports/'graphics-performance.json').write_text(json.dumps(graphics_report,indent=2)+'\n')
    shutil.copytree(inputs/'rkdev',out/'rkdev')
    scripts = out/'rkdev/scripts'; scripts.mkdir()
    shutil.copy2(ROOT/'rkdev/scripts/open-firmware.py',scripts/'open-firmware.py')
    for mode in ['fast','full']:
        (package/('Start_'+mode.title()+'.cmd')).write_bytes(('@echo off\r\npython "%~dp0..\\..\\rkdev\\scripts\\open-firmware.py" --package "%~dp0." --mode '+mode+'\r\nif errorlevel 1 pause\r\n').encode())
    (out/'SHA256SUMS.txt').write_text(full_digest+'  '+full.relative_to(out).as_posix()+'\n'+''.join(s['sha256']+'  '+folder+'/'+s['image']+'\n' for s in steps))
    (out/'README.txt').write_text('R10D RK3566 only. See package reports/build-validation.json.\nRun Start_Fast.cmd on Windows with Python 3.10+ and Rockusb driver.\nUse MASKROM, remove shorting tool, storage blank/current, force address writing enabled.\nThis replaces the OS and resets app data. No flashing starts automatically.\nWhole RAW is for Download Image, not Upgrade Firmware. AVB must already be unlocked for Fast.\nSource-built outputs require new hardware testing.\n')
    # Only build-owned decompression files are removed; externally supplied source images are untouched.
    for temporary in work.iterdir(): temporary.unlink()
    work.rmdir()
    print('PASS:',full,full_digest,flush=True)
    if a.update_img:
        command = [sys.executable,str(ROOT/'build/make-update.py'),'--package',str(package),'--inputs',str(inputs)]
        if a.update_tools: command += ['--tools',str(a.update_tools.resolve())]
        subprocess.run(command,check=True)
        update = json.loads((package/'upgrade/validation.json').read_text())
        with (out/'SHA256SUMS.txt').open('a') as f:
            f.write(update['sha256']+'  '+(package/'upgrade/update.img').relative_to(out).as_posix()+'\n')
        with (out/'README.txt').open('a') as f:
            f.write('upgrade/update.img is an RKFW/RKAF container for Upgrade Firmware. See its validation.json; hardware upgrade has not been tested.\n')

if __name__ == '__main__': main()
