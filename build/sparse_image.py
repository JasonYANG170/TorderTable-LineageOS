"""Lossless Android sparse RAW/FILL encoder; never emits DONT_CARE chunks."""
import hashlib
import struct
from pathlib import Path
from common import CHUNK

BLOCK = 4096
ZERO = bytes(BLOCK)

def encode_range(src, offset, size, dest):
    if size % BLOCK: raise ValueError('Partition size must be 4096-byte aligned')
    digest = hashlib.sha256()
    chunks, kind, blocks, header_at = 0, None, 0, 0
    with Path(src).open('rb') as inp,Path(dest).open('xb+') as out:
        inp.seek(offset)
        out.write(struct.pack('<IHHHHIIII',0xed26ff3a,1,0,28,12,BLOCK,size//BLOCK,0,0))
        def finish():
            nonlocal chunks
            if kind is None: return
            end = out.tell()
            out.seek(header_at)
            out.write(struct.pack('<HHII',kind,0,blocks,12+(4 if kind == 0xcac2 else blocks*BLOCK)))
            out.seek(end); chunks += 1
        left = size
        while left:
            buf = inp.read(min(CHUNK,left))
            if not buf: raise ValueError('Unexpected source EOF')
            digest.update(buf); left -= len(buf)
            for pos in range(0,len(buf),BLOCK):
                block = buf[pos:pos+BLOCK]
                next_kind = 0xcac2 if block == ZERO else 0xcac1
                if next_kind != kind or blocks >= 65536:
                    finish()
                    kind, blocks, header_at = next_kind,0,out.tell()
                    out.write(bytes(12))
                    if kind == 0xcac2: out.write(bytes(4))
                if kind == 0xcac1: out.write(block)
                blocks += 1
        finish()
        out.seek(20); out.write(struct.pack('<I',chunks))
    return digest.hexdigest()

def expanded_hash(path, expected_size):
    digest = hashlib.sha256(); total = 0
    with Path(path).open('rb') as f:
        header = f.read(28)
        if len(header) != 28: raise ValueError('Truncated sparse header')
        magic,major,minor,hs,cs,bs,nb,nc,checksum = struct.unpack('<IHHHHIIII',header)
        if (magic,major,minor,hs,cs,bs) != (0xed26ff3a,1,0,28,12,BLOCK) or nb*bs != expected_size:
            raise ValueError('Invalid sparse geometry')
        for _ in range(nc):
            typ,reserved,count,encoded = struct.unpack('<HHII',f.read(12))
            left = count*bs; total += left
            if typ == 0xcac1:
                if encoded != 12+left: raise ValueError('Invalid RAW size')
                while left:
                    data = f.read(min(CHUNK,left))
                    if not data: raise ValueError('Truncated RAW chunk')
                    digest.update(data); left -= len(data)
            elif typ == 0xcac2:
                if encoded != 16: raise ValueError('Invalid FILL size')
                fill = f.read(4)
                if fill != bytes(4): raise ValueError('Only zero FILL is expected')
                data = bytes(CHUNK)
                while left:
                    take = min(CHUNK,left); digest.update(data[:take]); left -= take
            else: raise ValueError('Unexpected sparse chunk type; DONT_CARE is forbidden')
        if f.read(1) or total != expected_size: raise ValueError('Sparse stream length mismatch')
    return digest.hexdigest()
