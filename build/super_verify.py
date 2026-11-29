import hashlib, struct
from common import CHUNK, SUPER_SIZE

def check_super(path, expected, allowed_empty=None):
    """Independent Python decoder verifies all LP metadata copies and image extents."""
    result = []
    with path.open('rb') as f:
        for geometry_offset in [4096, 8192]:
            f.seek(geometry_offset)
            g = bytearray(f.read(52))
            assert struct.unpack_from('<I', g)[0] == 0x616C4467
            saved = bytes(g[8:40])
            g[8:40] = bytes(32)
            assert hashlib.sha256(g).digest() == saved
            max_size, slots, block_size = struct.unpack_from('<III', g, 40)
            assert (max_size, slots, block_size) == (65536, 3, 4096)
        metadata = None
        for copy in range(2):
            for slot in range(slots):
                f.seek(12288 + (copy * slots + slot) * max_size)
                h = bytearray(f.read(256))
                magic, major, minor, hs = struct.unpack_from('<IHHI', h)
                assert magic == 0x414C5030 and major == 10
                saved = bytes(h[12:44])
                h[12:44] = bytes(32)
                assert hashlib.sha256(h[:hs]).digest() == saved
                assert struct.unpack_from('<I', h, 128)[0] & 1
                ts = struct.unpack_from('<I', h, 44)[0]
                f.seek(12288 + (copy * slots + slot) * max_size + hs)
                tables = f.read(ts)
                assert hashlib.sha256(tables).digest() == bytes(h[48:80])
                if metadata is None:
                    metadata = (h, tables)
                else:
                    assert tables == metadata[1]
        h, tables = metadata
        po, pn, ps = struct.unpack_from('<III', h, 80)
        eo, en, es = struct.unpack_from('<III', h, 92)
        occupied = []
        for i in range(pn):
            name, attrs, first, count, group = struct.unpack_from('<36sIIII', tables, po + i * ps)
            name = name.split(b'\0')[0].decode()
            digest = hashlib.sha256()
            size = 0
            for j in range(first, first + count):
                sectors, kind, sector, source = struct.unpack_from('<QIQI', tables, eo + j * es)
                assert kind == 0 and source == 0
                off, length = sector * 512, sectors * 512
                assert off >= 1048576 and off + length <= SUPER_SIZE
                occupied.append((off, off + length, name))
                f.seek(off)
                size += length
                while length:
                    data = f.read(min(CHUNK, length))
                    assert data
                    digest.update(data)
                    length -= len(data)
            if size:
                assert digest.hexdigest() == expected[name]
            else:
                assert name in (allowed_empty if allowed_empty is not None else ['product_a', 'product_b', 'system_ext_a', 'system_ext_b'])
            result.append({'name': name, 'size_bytes': size,
                           'sha256': digest.hexdigest() if size else None})
        occupied.sort()
        assert all(left[1] <= right[0] for left, right in zip(occupied, occupied[1:]))
        assert len(result) == 10
    return result
