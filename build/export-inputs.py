"""Export a portable device-input bundle from the original workspace. No USB access."""
import argparse
import json
import os
from pathlib import Path
import shutil
from common import copy_sparse, sha, sparse_create

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a = p.parse_args()
    base, out = a.workspace.resolve(), a.out.resolve()
    if out.exists(): raise ValueError('Choose a new output directory; existing files are never overwritten')
    organized = base if (base/'StockFirmware').is_dir() else base/'git'
    legacy = organized/'Misc/LegacyAndroid' if (organized/'Misc/LegacyAndroid').is_dir() else base/'android'
    partitions = organized/'StockFirmware/partitions' if (organized/'StockFirmware/partitions').is_dir() else base/'disk2-genesys-20261008-193159-partitions'
    src = legacy/'lineageos21/gapps'
    original = json.loads((src/'reports/validation.json').read_text())
    full = src/original['full_image']
    if sha(full) != original['sha256']: raise ValueError('Reference whole image hash mismatch')
    parts = json.loads((partitions/'partitions.json').read_text())['partitions']
    parts = {x['name']:x for x in parts}
    out.mkdir(parents=True)
    files = {}
    def record(path):
        files[path.relative_to(out).as_posix()] = {'bytes':path.stat().st_size,'sha256':sha(path)}
    # Copy the original boot area and backup GPT; exclude super and all userdata.
    ranges = [('boot-prefix.img',0,parts['super']['offset_bytes']),('gpt-tail.img',parts['userdata']['offset_bytes']+parts['userdata']['size_bytes'],original['size_bytes']-(parts['userdata']['offset_bytes']+parts['userdata']['size_bytes']))]
    for name,off,size in ranges:
        dst = out/name
        sparse_create(dst,size)
        with full.open('rb') as fi,dst.open('r+b') as fo:
            fi.seek(off)
            while size:
                b = fi.read(min(1024*1024,size))
                if not b: raise ValueError('Unexpected reference EOF')
                if b == bytes(len(b)): fo.seek(len(b),1)
                else: fo.write(b)
                size -= len(b)
        record(dst)
    selected = {
        'vendor_a.img':src/'fix-device/vendor_a.img',
        'odm_a.img':partitions/'super-logical/odm_a.img',
        'metadata-clean.img':src/'images/metadata-clean.img',
        'cache-clean.img':src/'images/cache-clean.img',
        'vbmeta-test.img':src/'images/vbmeta-test.img',
        'misc-a.img':src/'images/misc-lineageos21-a.img',
    }
    for name,path in selected.items():
        dst = out/name
        copy_sparse(path,dst); record(dst)
    # Linux host tools built locally from AOSP 11, including their AOSP shared libraries.
    tools = legacy/'host-tools'
    for name in ['lpmake','simg2img','lpunpack']:
        dst = out/'tools/bin'/name
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(tools/'bin'/name,dst); record(dst)
    for src_lib in (tools/'lib64').glob('*.so'):
        dst = out/'tools/lib64'/src_lib.name
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src_lib,dst); record(dst)
    # Portable Windows flasher assets; configs are generated at the final location.
    portable = organized/'rkdev' if (organized/'rkdev').is_dir() else base/'rkdev'
    for rel in ['template.cfg','loaders/r10d-stock-ddr-read-unlimited-RAM-test.bin']:
        dst = out/'rkdev'/rel
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(portable/rel,dst); record(dst)
    for f in (portable/'RKDevTool_Release_v2.96').rglob('*'):
        if f.is_file() and f.name != 'config.cfg':
            dst = out/'rkdev/RKDevTool_Release_v2.96'/f.relative_to(portable/'RKDevTool_Release_v2.96')
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(f,dst); record(dst)
    manifest = {'schema':1,'device':'R10D RK3566, this device only','disk_bytes':original['size_bytes'],'parts':parts,'prefix_bytes':ranges[0][2],'tail_offset':ranges[1][1], 'vendor_sha256':'0490685155aae02faee33bdaab056a1736d0bb0349dccee77a5a7f2933fe87ba','contains_device_security_snapshot':True,'files':files}
    if files['vendor_a.img']['sha256'] != manifest['vendor_sha256']: raise ValueError('Unexpected vendor revision')
    (out/'device.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    (out/'SHA256SUMS.txt').write_text(''.join(v['sha256']+'  '+k+'\n' for k,v in files.items()))
    print('PASS exported portable device inputs:',out,flush=True)
    print('Device-specific security state is included; no userdata or source GSI is included.',flush=True)

if __name__ == '__main__': main()
