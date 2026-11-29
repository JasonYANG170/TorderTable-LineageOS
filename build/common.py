"""Portable file utilities; offline image generation only, no device access."""
import hashlib
import json
import os
import shutil
import struct
import zlib
from pathlib import Path

CHUNK = 8 * 1024 * 1024
SUPER_SIZE = 4294967296

def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda:f.read(CHUNK), b''): h.update(data)
    return h.hexdigest()

def sparse_create(path, size):
    with Path(path).open('xb') as f:
        if os.name == 'nt':
            import ctypes, msvcrt
            k = ctypes.WinDLL('kernel32', use_last_error=True)
            k.DeviceIoControl.argtypes = [ctypes.c_void_p,ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32,ctypes.POINTER(ctypes.c_uint32),ctypes.c_void_p]
            done = ctypes.c_uint32()
            if not k.DeviceIoControl(msvcrt.get_osfhandle(f.fileno()),0x900c4,None,0,None,0,ctypes.byref(done),None):
                raise ctypes.WinError(ctypes.get_last_error())
        f.truncate(size)

def copy_sparse(src, dst):
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True,exist_ok=True)
    sparse_create(dst,src.stat().st_size)
    zero = bytes(1024*1024)
    with src.open('rb') as fi, dst.open('r+b') as fo:
        for b in iter(lambda:fi.read(len(zero)),b''):
            if b == zero: fo.seek(len(b),1)
            else: fo.write(b)

def range_hash(f, offset, size):
    f.seek(offset)
    h = hashlib.sha256()
    while size:
        data = f.read(min(CHUNK,size))
        if not data: raise ValueError('Unexpected EOF')
        h.update(data); size -= len(data)
    return h.hexdigest()

def check_gpt(f,lba):
    f.seek(lba*512)
    h = bytearray(f.read(512))
    if h[:8] != b'EFI PART': raise ValueError('Invalid GPT signature')
    size, crc = struct.unpack_from('<II',h,12)
    if not 92 <= size <= 512: raise ValueError('Invalid GPT header size')
    h[16:20] = bytes(4)
    if zlib.crc32(h[:size]) != crc: raise ValueError('GPT header CRC mismatch')
    entries_lba,count,es,crc = struct.unpack_from('<QIII',h,72)
    if count*es > 1024*1024: raise ValueError('Unexpected GPT entry size')
    f.seek(entries_lba*512)
    if zlib.crc32(f.read(count*es)) != crc: raise ValueError('GPT entries CRC mismatch')
    return struct.unpack_from('<QQ',h,24)
