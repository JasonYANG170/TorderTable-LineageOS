"""Wrap a verified R10D whole image as Rockchip RKFW/RKAF update.img. No USB access."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import tempfile
import urllib.request
import uuid
from common import CHUNK, check_gpt, sha
from sparse_image import encode_range, expanded_hash

BASE = Path(__file__).resolve().parent
LOADER_NAME = 'r10d-stock-ddr-read-unlimited-RAM-test.bin'
LOADER_SHA = '74a6d1297b1a11b7332d41b80d364dbacf3b8d0fa53e5e54e48c5107b946171a'

def get_tools(folder):
    config = json.loads((BASE/'update-tools.json').read_text())
    folder.mkdir(parents=True,exist_ok=True)
    for name,digest in config['files'].items():
        path = folder/name
        if not path.exists():
            url = 'https://raw.githubusercontent.com/LubanCat/tools/'+config['commit']+'/'+config['path']+'/'+name
            with tempfile.NamedTemporaryFile(dir=folder,prefix=name+'.',suffix='.partial',delete=False) as temporary:
                partial = Path(temporary.name)
            print('Downloading pinned Rockchip packaging tool:',name,flush=True)
            with urllib.request.urlopen(url,timeout=120) as src,partial.open('wb') as dst:
                shutil.copyfileobj(src,dst,CHUNK)
            if sha(partial) != digest: raise ValueError('Downloaded tool hash mismatch: '+name)
            os.replace(partial,path)
        if sha(path) != digest: raise ValueError('Packaging tool hash mismatch: '+name)
        path.chmod(0o755)
    return config

def container_md5(path):
    h = hashlib.md5()
    with path.open('rb') as f:
        if f.read(4) != b'RKFW': raise ValueError('Outer firmware is not RKFW')
        f.seek(0); left = path.stat().st_size-32
        while left:
            data = f.read(min(CHUNK,left))
            if not data: raise ValueError('Truncated firmware')
            h.update(data); left -= len(data)
        if f.read(32) != h.hexdigest().encode('ascii'): raise ValueError('RKFW trailer MD5 mismatch')
    return h.hexdigest()

def verify_gpt_layout(full,rows,disk_bytes):
    with full.open('rb') as f:
        if check_gpt(f,1) != (1,disk_bytes//512-1) or check_gpt(f,disk_bytes//512-1) != (disk_bytes//512-1,1):
            raise ValueError('GPT header locations mismatch')
        f.seek(512); header = f.read(512)
        lba,count,size = struct.unpack_from('<QII',header,72)
        f.seek(lba*512); table = f.read(count*size)
        actual = []
        for i in range(count):
            entry = table[i*size:(i+1)*size]
            if entry[:16] == bytes(16): continue
            start,end = struct.unpack_from('<QQ',entry,32)
            name = entry[56:128].decode('utf-16le').split('\0')[0]
            actual.append((name,start,end,str(uuid.UUID(bytes_le=entry[16:32]))))
        if actual != [(r['name'],r['start_sector'],r['end_sector'],r['partition_guid']) for r in rows]:
            raise ValueError('Whole-image partition layout differs from device input manifest')

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--package',type=Path,required=True,help='ROM directory containing package.json')
    p.add_argument('--inputs',type=Path,required=True)
    p.add_argument('--out',type=Path,help='New output directory; default PACKAGE/upgrade')
    p.add_argument('--tools',type=Path,default=BASE/'update-tools',help='Pinned Linux afptool/rkImageMaker cache')
    a = p.parse_args()
    if os.name != 'posix' or platform.machine() != 'x86_64': raise ValueError('Run with Linux x86_64 / WSL')
    package,inputs = a.package.resolve(),a.inputs.resolve()
    out = a.out.resolve() if a.out else package/'upgrade'
    if out.exists(): raise ValueError('Upgrade output already exists; choose a new --out directory')
    m = json.loads((package/'package.json').read_text())
    device = json.loads((inputs/'device.json').read_text())
    disk_bytes = device['disk_bytes']
    if disk_bytes != 31474057216: raise ValueError('Wrong target device capacity')
    full = (package/m['full_image']['image']).resolve()
    if not full.is_relative_to(package): raise ValueError('Whole image path outside ROM package')
    if full.stat().st_size != disk_bytes or sha(full) != m['full_image']['sha256']:
        raise ValueError('Whole-image size or SHA256 mismatch')
    rows = sorted(device['parts'].values(),key=lambda r:r['number'])
    if len(rows) != 19 or any(r['offset_bytes'] != r['start_sector']*512 or r['size_bytes'] != (r['end_sector']-r['start_sector']+1)*512 for r in rows):
        raise ValueError('Invalid device partition geometry')
    verify_gpt_layout(full,rows,disk_bytes)
    loader = inputs/'rkdev/loaders'/LOADER_NAME
    if loader.stat().st_size != 459200 or sha(loader) != LOADER_SHA: raise ValueError('Wrong RAM Loader')
    tools = a.tools.resolve()
    tool_config = get_tools(tools)
    out.mkdir(parents=True)
    work = out/'work'; work.mkdir(); images = work/'Image'; images.mkdir()
    log = out/'build.log'; log.write_text('')
    def run(*args):
        result = subprocess.run([str(x) for x in args],cwd=work,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        text = result.stdout.decode('utf-8','replace')
        with log.open('a') as f: f.write(text+'\n')
        if result.returncode: raise RuntimeError('Rockchip tool failed; inspect '+str(log)+'\n'+text)
        return text
    shutil.copy2(loader,images/'MiniLoaderAll.bin')
    parameter = ('FIRMWARE_VER: 14.0\nMACHINE_MODEL: R10D\nMACHINE_ID: 007\nMANUFACTURER: incar\n'
        'MAGIC: 0x5041524B\nATAG: 0x00200800\nMACHINE: 0xffffffff\nCHECK_MASK: 0x80\n'
        'PWR_HLD: 0,0,A,0,1\nTYPE: GPT\nCMDLINE: mtdparts=rk29xxnand:')
    parameter += ','.join(f"0x{r['size_bytes']//512:08x}@0x{r['start_sector']:08x}({r['name']})" for r in rows)+'\n'
    parameter += ''.join(f"uuid:{r['name']}={r['partition_guid']}\n" for r in rows)
    (images/'parameter.txt').write_text(parameter,encoding='ascii')
    lines = ['package-file package-file','bootloader Image/MiniLoaderAll.bin','parameter Image/parameter.txt']
    checks = []
    for row in rows:
        name,size = row['name'],row['size_bytes']
        dst = images/(name+'.img')
        print('Encoding and verifying sparse partition:',name,flush=True)
        digest = encode_range(full,row['offset_bytes'],size,dst)
        if expanded_hash(dst,size) != digest: raise ValueError('Sparse roundtrip mismatch: '+name)
        checks.append({'name':name,'start_sector':row['start_sector'],'size_bytes':size,'expanded_sha256':digest,'file_sha256':sha(dst),'sparse_bytes':dst.stat().st_size})
        lines.append(name+' Image/'+name+'.img')
    (work/'package-file').write_text('\n'.join(lines)+'\n',encoding='ascii')
    print('Packing RKAF and RKFW...',flush=True)
    packing_log = run(tools/'afptool','-pack',work,work/'firmware.rkaf')
    addresses = dict(re.findall(r'([\w_]+),Add file:.*flash_address=0x([0-9a-fA-F]+)',packing_log))
    for row in rows:
        if row['name'] not in addresses or int(addresses[row['name']],16) != row['start_sector']:
            raise ValueError('RKAF flash address mismatch: '+row['name'])
    # Vendor tools preserve large sizes using sector allocations and wrapped byte fields.
    # The same pinned tools have round-tripped a >5 GiB Armbian container; do not silently
    # truncate or reject valid large files. Complete unpack/hash checks below remain mandatory.
    run(tools/'rkImageMaker','-RK3568',images/'MiniLoaderAll.bin',work/'firmware.rkaf',work/'update.img','-os_type:androidos','-storage:EMMC')
    outer_md5 = container_md5(work/'update.img')
    unpack = work/'roundtrip'; unpack.mkdir()
    run(tools/'rkImageMaker','-unpack',work/'update.img',unpack)
    inners = []
    for f in unpack.iterdir():
        if f.is_file():
            with f.open('rb') as stream:
                if stream.read(4) == b'RKAF': inners.append(f)
    if len(inners) != 1 or sha(inners[0]) != sha(work/'firmware.rkaf') or sha(unpack/'boot.bin') != LOADER_SHA:
        raise ValueError('RKFW loader/inner container roundtrip mismatch')
    extracted = work/'roundtrip-partitions'; extracted.mkdir()
    run(tools/'afptool','-unpack',inners[0],extracted)
    for rel in ['package-file','Image/parameter.txt','Image/MiniLoaderAll.bin']:
        other = extracted/rel
        if not other.exists(): other = extracted/Path(rel).name
        if sha(other) != sha(work/rel): raise ValueError('Control file roundtrip mismatch: '+rel)
    for row in checks:
        f = extracted/'Image'/(row['name']+'.img')
        if sha(f) != row['file_sha256'] or expanded_hash(f,row['size_bytes']) != row['expanded_sha256']:
            raise ValueError('Unpacked partition mismatch: '+row['name'])
    # Publish final name only after all checks pass; failed intermediates remain under work/.
    final = out/'update.img'
    (work/'update.img').rename(final)
    digest = sha(final)
    report = {'status':'PASS_OFFLINE_ROUNDTRIP','format':'RKFW wrapping RKAF','revision':m['revision'],'file':'update.img','size_bytes':final.stat().st_size,'sha256':digest,'whole_image_sha256':m['full_image']['sha256'],'platform':'RK3566/RK356x','chip_flag':'-RK3568','storage':'EMMC','loader':LOADER_NAME,'loader_sha256':LOADER_SHA,'loader_test_scope':'RAM download/read/write tested; upgrade mode IDB write not separately tested','hardware_flash_test':'NOT_PERFORMED','hardware_boot_test':'NOT_PERFORMED','device_writes_performed':False,'userdata':'Full original userdata partition encoded losslessly as RAW/FILL; no DONT_CARE','flash_addresses':'All 19 partition LBAs match verified original GPT','rkfw_md5':outer_md5,'tools':tool_config,'partitions':checks}
    (out/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    (out/'SHA256SUMS.txt').write_text(digest+'  update.img\n')
    for rel in ['package-file','Image/parameter.txt','Image/MiniLoaderAll.bin']: shutil.copy2(work/rel,out/Path(rel).name)
    (out/'README.txt').write_text('RK3566 R10D only. Rockchip RKFW/RKAF update firmware; use RKDevTool Upgrade Firmware tab.\nSelect update.img and verify the detected chip/firmware before starting Upgrade manually.\nIncludes all 19 partitions and full userdata contents from the clean source image; Android app data is reset.\nContains this device security snapshot and original boot chain.\nOffline unpack/hash verification passed; upgrade flashing and boot have NOT been tested.\nEmbedded loader was tested for RAM download, not for permanent IDB rewriting by Upgrade Firmware.\nNo USB device was accessed during packaging.\n')
    # Checked absolute build-owned path; no user inputs are removed.
    if work.resolve() != out/'work' or not work.is_relative_to(out): raise ValueError('Unsafe cleanup path')
    shutil.rmtree(work)
    print('PASS update.img:',final,final.stat().st_size,digest,flush=True)

if __name__ == '__main__': main()
