"""Apply the hardware-tested ARM64 YUV fallback and boot GPU profile to vendor ext4.

Linux/WSL, e2fsprogs only. No mount, root, ADB or device writes required.
The closed Mali binary is patched by verified file block mapping, preserving inode/xattrs.
"""
import argparse, hashlib, json, os, re, shutil, struct, subprocess, tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
ORIGINAL_VENDOR = '0490685155aae02faee33bdaab056a1736d0bb0349dccee77a5a7f2933fe87ba'
ORIGINAL_MALI = '01a4a8b58d3720a9b94112a1a831e84bdf717c93497935067059d6b0f1e3bd2f'
PATCHED_MALI = '3242d8208adcdeb93b3d3e8c91d10f318fe8d041efedfe6997233dcb21f476a7'
OFFSET = 0x6f8ab8
LIB = '/lib64/egl/libGLES_mali.so'
RC = BASE.parent/'rkdev/compat-source/device/r10d-gpu.rc'

def sha(path):
    with Path(path).open('rb') as f: return hashlib.file_digest(f, 'sha256').hexdigest()

def run_debug(image, command, write=False):
    executable = shutil.which('debugfs') or '/usr/sbin/debugfs'
    r = subprocess.run([executable, *(['-w'] if write else []), '-R', command, str(image)],
                       capture_output=True, text=True, check=True,
                       env=dict(os.environ, E2FSPROGS_FAKE_TIME='1792281600'))
    # debugfs can exit zero on command errors; callers also validate every result.
    if any(x in r.stderr.lower() for x in ['not found', 'error', 'not enough', 'no free']):
        raise ValueError(r.stdout+r.stderr)
    return r.stdout

def patch(source, destination):
    if sha(source) != ORIGINAL_VENDOR: raise ValueError('Unexpected original vendor hash')
    if destination.exists(): raise ValueError('Choose a new vendor output file')
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    with tempfile.TemporaryDirectory(prefix='r10d-graphics-') as temporary:
        dump = Path(temporary)/'mali.so'
        run_debug(destination, f'dump {LIB} {dump}')
        if sha(dump) != ORIGINAL_MALI: raise ValueError('Unexpected Mali library')
        with destination.open('r+b') as f:
            f.seek(1024+24); block_size = 1024 << struct.unpack('<I', f.read(4))[0]
            logical, inside = divmod(OFFSET, block_size)
            mapped = run_debug(destination, f'bmap {LIB} {logical}').strip()
            if not re.fullmatch(r'\d+', mapped) or int(mapped) == 0:
                raise ValueError('Cannot map Mali patch block')
            address = int(mapped)*block_size+inside
            f.seek(address)
            if f.read(4) != bytes.fromhex('f6031f2a'): raise ValueError('Instruction mismatch')
            f.seek(address); f.write(bytes.fromhex('36008052'))
        dump.unlink()
        run_debug(destination, f'dump {LIB} {dump}')
        if sha(dump) != PATCHED_MALI: raise ValueError('Patched Mali SHA256 mismatch')
        if '"' in str(RC) or '\n' in str(RC): raise ValueError('Unsupported recipe path')
        run_debug(destination, f'write "{RC}" /etc/init/r10d-gpu.rc', True)
        for field, value in [('mode','0100644'),('uid','0'),('gid','0'),('atime','1792281600'),('mtime','1792281600'),('ctime','1792281600'),('crtime','1792281600')]:
            run_debug(destination, f'set_inode_field /etc/init/r10d-gpu.rc {field} {value}', True)
        run_debug(destination, 'ea_set /etc/init/r10d-gpu.rc security.selinux "u:object_r:vendor_configs_file:s0\\000"', True)
        rc_dump = Path(temporary)/'readback.rc'
        run_debug(destination, f'dump /etc/init/r10d-gpu.rc {rc_dump}')
        if rc_dump.read_bytes() != RC.read_bytes(): raise ValueError('Init script readback mismatch')
        label = run_debug(destination, 'ea_list /etc/init/r10d-gpu.rc')
        if 'vendor_configs_file:s0' not in label: raise ValueError('Missing init SELinux label')
        fsck = shutil.which('e2fsck') or '/usr/sbin/e2fsck'
        r = subprocess.run([fsck,'-fn',str(destination)],capture_output=True,text=True)
        if r.returncode: raise ValueError('Patched ext4 check failed: '+r.stdout+r.stderr)
    report = {'status':'PASS_VENDOR_GRAPHICS_AND_GPU_PATCH','original_vendor_sha256':ORIGINAL_VENDOR,
              'vendor_sha256':sha(destination),'mali_arm64_sha256':PATCHED_MALI,
              'mali_arm32_changed':False,'patch_file_offset':OFFSET,'old_instruction':'f6031f2a',
              'new_instruction':'36008052','gpu_init_sha256':sha(RC),
              'gpu_default_min_hz':400000000,'gpu_stock_min_hz':200000000,
              'maximum_governor_thermal_changed':False,'fsck':'PASS_READ_ONLY',
              'hardware_test':'LineageOS GApps: video corrected; camera confirmed normal by user. EvolutionX and new packaged boot profile require boot testing.'}
    destination.with_suffix('.graphics.json').write_text(json.dumps(report,indent=2)+'\n')
    return report

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
    a = p.parse_args(); print(json.dumps(patch(a.input.resolve(),a.output.resolve()),indent=2),flush=True)
