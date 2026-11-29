"""Verify the selected package and prepare RKDevTool; never starts a flash."""
import argparse, hashlib, json, struct, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = [('userdata',0xa13c00,16777216),('metadata',0x20b000,16777216),('cache',0x14b000,402653184),('vbmeta_a',0x12000,1048576),('vbmeta_b',0x12800,1048576),('super',0x213c00,4294967296),('misc',0xc000,4194304)]

def verified(path, size, digest):
    if path.stat().st_size != size: raise ValueError('Size mismatch: '+str(path))
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''): h.update(b)
    if h.hexdigest() != digest: raise ValueError('SHA256 mismatch: '+str(path))

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--package', required=True, type=Path)
    ap.add_argument('--mode', choices=['fast','full'], default='fast')
    ap.add_argument('--prepare-only', action='store_true')
    a = ap.parse_args()
    package = a.package.resolve()
    if not package.is_relative_to(ROOT): raise ValueError('Package outside delivery root')
    relative = package.relative_to(ROOT).parts
    if len(relative) != 2 or relative[0] != 'LineageOS' or relative[1] not in ('GApps', 'Vanilla'):
        raise ValueError('Unknown package')
    m = json.loads((package/'package.json').read_text(encoding='utf-8'))
    layout = [(s['name'], s['start_lba'], s['bytes']) for s in m['steps']]
    if layout != EXPECTED:
        raise ValueError('Unexpected partition layout')
    loader = ROOT/'rkdev/loaders/r10d-stock-ddr-read-unlimited-RAM-test.bin'
    verified(loader,459200,'74a6d1297b1a11b7332d41b80d364dbacf3b8d0fa53e5e54e48c5107b946171a')
    entries = [('LoaderToDDR',loader,0xcccccccc)]
    steps = m['steps'] if a.mode == 'fast' else [dict(m['full_image'],name='Image',start_lba=0)]
    for s in steps:
        p = (package/s['image']).resolve()
        if not p.is_relative_to(package): raise ValueError('Path outside package')
        verified(p,s['bytes'],s['sha256'])
        entries.append((s['name'],p,s['start_lba']))
    template = (ROOT/'rkdev/template.cfg').read_bytes()
    if len(template) != 1249 or struct.unpack_from('<H',template,27)[0] != 610: raise ValueError('Bad template')
    cfg = bytearray(template[:29]); cfg[22] = len(entries)
    for name,path,lba in entries:
        row = bytearray(template[639:1249])
        for off,size,text in [(2,80,name),(82,512,str(path))]:
            data = (text+'\0').encode('utf-16le')
            if len(data)>size: raise ValueError('Path too long; move git folder closer to drive root')
            row[off:off+size] = data+bytes(size-len(data))
        row[594:602] = bytes(8)
        struct.pack_into('<II',row,602,lba,1)
        cfg.extend(row)
    # Prepared configs are generated for this location; do not distribute stale absolute paths.
    generated = package/('prepared-'+a.mode+'.cfg')
    generated.write_bytes(cfg)
    tool = ROOT/'rkdev/RKDevTool_Release_v2.96'
    if not a.prepare_only:
        listing = subprocess.run(['tasklist','/FI','IMAGENAME eq RKDevTool.exe'],capture_output=True,text=True).stdout
        if 'RKDevTool.exe' in listing: raise RuntimeError('Close existing RKDevTool before switching package')
        (tool/'config.cfg').write_bytes(cfg)
        ini = tool/'config.ini'
        text = ini.read_text(encoding='utf-16')
        import re
        for key in ['RESET_AFTER_DOWNLOAD','RB_CHECK_OFF']:
            text = re.sub(r'(?m)^'+key+r'=[^\r\n]*',key+'=FALSE',text)
        ini.write_text(text,encoding='utf-16')
        subprocess.Popen([str(tool/'RKDevTool.exe')],cwd=tool)
    print('PASS:',m['revision'],a.mode,'rows:',len(entries))
    print('MASKROM required. Storage: blank/current. Force address writing: enabled.')
    print('This package replaces Android and resets application data. Review rows, then press Run manually.')

if __name__ == '__main__': main()
