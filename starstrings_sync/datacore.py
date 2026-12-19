"""Zero-dependency pure-Python DataCore / DataForge (`Game2.dcb`) reader for Star Citizen."""

from __future__ import annotations

import re
import struct
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from starstrings_sync.p4k import decompress_zstd

GAME2_DCB_RE = re.compile(rb"(?i)data[/\\]game2\.dcb")

_PRIMITIVE_SIZES: dict[int, int] = {
    0x0001: 1,   # Boolean
    0x0002: 1,   # Int8
    0x0003: 2,   # Int16
    0x0004: 4,   # Int32
    0x0005: 8,   # Int64
    0x0006: 1,   # UInt8
    0x0007: 2,   # UInt16
    0x0008: 4,   # UInt32
    0x0009: 8,   # UInt64
    0x000A: 4,   # String (u32 offset)
    0x000B: 4,   # Single (f32)
    0x000C: 8,   # Double (f64)
    0x000D: 4,   # Locale (u32 offset)
    0x000E: 16,  # Guid
    0x000F: 4,   # Enum (u32 offset)
    0x0110: 8,   # StrongPointer
    0x0210: 8,   # WeakPointer
    0x0310: 20,  # Reference
}


@dataclass(slots=True)
class StructDef:
    name_offset: int
    parent_type_index: int
    attribute_count: int
    first_attribute_index: int
    node_type: int
    size: int = 0


@dataclass(slots=True)
class PropDef:
    name_offset: int
    struct_index: int
    data_type: int
    conversion_type: int


@dataclass(slots=True)
class RecordDef:
    name_offset: int
    file_name_offset: int
    struct_index: int
    guid_bytes: bytes
    variant_index: int
    other_index: int


def extract_dcb_bytes_from_p4k(p4k_path: Path) -> bytes:
    """Extract and decompress `Data\\Game2.dcb` directly from `Data.p4k`."""
    target_len = len("data/game2.dcb")
    with p4k_path.open("rb") as f:
        f.seek(0, 2)
        file_size = f.tell()
        tail_len = min(file_size, 65536 + 128)
        f.seek(file_size - tail_len)
        tail = f.read(tail_len)

        eocd_pos = tail.rfind(b"PK\x05\x06")
        loc64_pos = tail.rfind(b"PK\x06\x07", 0, eocd_pos)
        _, _, eocd64_offset, _ = struct.unpack_from("<4sIQI", tail, loc64_pos)
        f.seek(eocd64_offset)
        (_, _, _, _, _, _, _, _, cd_size, cd_offset) = struct.unpack("<4sQHHIIQQQQ", f.read(56))

        chunk_size = 32 * 1024 * 1024
        overlap = 256
        cd_end = cd_offset + cd_size
        pos = cd_offset
        found: tuple[int, int, int, int] | None = None

        while pos < cd_end and found is None:
            read_len = min(chunk_size, cd_end - pos)
            f.seek(pos)
            buf = f.read(read_len)
            for m in GAME2_DCB_RE.finditer(buf):
                abs_hdr = pos + m.start() - 46
                if abs_hdr < cd_offset:
                    continue
                f.seek(abs_hdr)
                hdr = f.read(46)
                if len(hdr) < 46 or hdr[:4] != b"PK\x01\x02":
                    continue
                (_, _, _, _, method, _, _, _, csize, usize, fn_len, ex_len, _, _, _, _, lhoff) = struct.unpack(
                    "<4sHHHHHHIIIHHHHHII", hdr
                )
                if fn_len != target_len:
                    continue
                fname = f.read(fn_len).decode("utf-8", errors="replace").replace("\\", "/").lower()
                if fname != "data/game2.dcb":
                    continue
                extra = f.read(ex_len)
                ep = 0
                while ep + 4 <= len(extra):
                    eid, elen = struct.unpack_from("<HH", extra, ep)
                    edata = extra[ep + 4 : ep + 4 + elen]
                    if eid == 0x0001:
                        eo = 0
                        if usize == 0xFFFFFFFF and eo + 8 <= len(edata):
                            (usize,) = struct.unpack_from("<Q", edata, eo)
                            eo += 8
                        if csize == 0xFFFFFFFF and eo + 8 <= len(edata):
                            (csize,) = struct.unpack_from("<Q", edata, eo)
                            eo += 8
                        if lhoff == 0xFFFFFFFF and eo + 8 <= len(edata):
                            (lhoff,) = struct.unpack_from("<Q", edata, eo)
                            eo += 8
                    ep += 4 + elen
                found = (method, csize, usize, lhoff)
                break
            if read_len < chunk_size:
                break
            pos += chunk_size - overlap

        if found is None:
            raise RuntimeError(f"Data\\Game2.dcb not found in {p4k_path}")

        method, csize, usize, lhoff = found
        f.seek(lhoff)
        lhdr = f.read(30)
        _, _, _, _, _, _, _, _, _, lfn_len, lex_len = struct.unpack("<4sHHHHHIIIHH", lhdr)
        f.seek(lhoff + 30 + lfn_len + lex_len)
        payload = f.read(csize)

    if method in (100, 93):
        return decompress_zstd(payload, usize)
    if method == 0:
        return payload[:usize]
    raise ValueError(f"Unsupported compression method {method} for Game2.dcb")


@dataclass
class DataCoreReader:
    """Lightweight read-only view over a decompressed `Game2.dcb` buffer."""

    buf: memoryview
    version: int = 8
    structs: list[StructDef] = field(default_factory=list)
    props: list[PropDef] = field(default_factory=list)
    records: list[RecordDef] = field(default_factory=list)
    guid_to_record_idx: dict[bytes, int] = field(default_factory=dict)
    _pool_offsets: dict[str, int] = field(default_factory=dict)
    _struct_data_offsets: dict[int, int] = field(default_factory=dict)
    _struct_data_counts: dict[int, int] = field(default_factory=dict)
    _text1_start: int = 0
    _text1_end: int = 0
    _text2_start: int = 0
    _text2_end: int = 0

    @classmethod
    def from_bytes(cls, raw: bytes | memoryview) -> "DataCoreReader":
        mv = raw if isinstance(raw, memoryview) else memoryview(raw)
        total_len = len(mv)
        if total_len < 124:
            raise ValueError(f"Buffer too small for DataCore ({total_len} B)")

        _unk0, version = struct.unpack_from("<ii", mv, 0)
        has_text2 = version >= 6
        num_counts = 26 if has_text2 else 25

        hdr_candidates = (16, 24, 8) if version >= 8 else (24, 16, 8)
        rec_candidates = (36, 32, 28) if version >= 8 else (32, 28, 36)
        matched: tuple[int, int, int, tuple[int, ...]] | None = None

        for hdr_prefix in hdr_candidates:
            if hdr_prefix + num_counts * 4 > total_len:
                continue
            counts = struct.unpack_from(f"<{num_counts}I", mv, hdr_prefix)
            if counts[0] == 0 or counts[0] > 500_000 or counts[4] > 5_000_000:
                continue
            for dm_size in (8, 4):
                for rec_size in rec_candidates:
                    fixed = (
                        hdr_prefix
                        + num_counts * 4
                        + counts[0] * 16
                        + counts[1] * 12
                        + counts[2] * 8
                        + counts[3] * dm_size
                        + counts[4] * rec_size
                        + counts[5] * 1
                        + counts[6] * 1
                        + counts[7] * 2
                        + counts[8] * 4
                        + counts[9] * 8
                        + counts[10] * 1
                        + counts[11] * 2
                        + counts[12] * 4
                        + counts[13] * 8
                        + counts[14] * 4
                        + counts[15] * 8
                        + counts[16] * 16
                        + counts[17] * 4
                        + counts[18] * 4
                        + counts[19] * 4
                        + counts[20] * 8
                        + counts[21] * 8
                        + counts[22] * 20
                        + counts[23] * 4
                        + counts[24]
                        + (counts[25] if has_text2 else 0)
                    )
                    if fixed <= total_len:
                        t1_end = fixed - (counts[25] if has_text2 else 0)
                        if t1_end > 0 and mv[t1_end - 1] == 0 and mv[fixed - 1] == 0:
                            matched = (hdr_prefix, dm_size, rec_size, counts)
                            break
                if matched:
                    break
            if matched:
                break

        if matched is None:
            raise ValueError("Failed to align DataCore header layout")

        hdr_prefix, dm_size, rec_size, counts = matched
        db = cls(buf=mv, version=version)
        cursor = hdr_prefix + num_counts * 4

        for _ in range(counts[0]):
            name_off, parent_idx, attr_cnt, first_attr, node_type = struct.unpack_from("<IIHHI", mv, cursor)
            db.structs.append(StructDef(name_off, parent_idx, attr_cnt, first_attr, node_type))
            cursor += 16

        for _ in range(counts[1]):
            name_off, s_idx, dtype, conv_type, _pad = struct.unpack_from("<IHHHH", mv, cursor)
            db.props.append(PropDef(name_off, s_idx, dtype, conv_type & 0xFF))
            cursor += 12

        size_memo: dict[int, int] = {}

        def calc_size(s_i: int) -> int:
            if s_i in size_memo:
                return size_memo[s_i]
            s_def = db.structs[s_i]
            tot = 0
            if s_def.parent_type_index != 0xFFFFFFFF and s_def.parent_type_index < len(db.structs):
                tot += calc_size(s_def.parent_type_index)
            for p_i in range(s_def.first_attribute_index, s_def.first_attribute_index + s_def.attribute_count):
                p_def = db.props[p_i]
                if p_def.conversion_type == 0:
                    tot += calc_size(p_def.struct_index) if p_def.data_type == 0x0010 else _PRIMITIVE_SIZES.get(p_def.data_type, 4)
                else:
                    tot += 8
            size_memo[s_i] = tot
            s_def.size = tot
            return tot

        for idx in range(counts[0]):
            calc_size(idx)

        cursor += counts[2] * 8

        data_mappings: list[tuple[int, int]] = []
        for _ in range(counts[3]):
            s_cnt, s_idx = struct.unpack_from("<II" if dm_size == 8 else "<HH", mv, cursor)
            data_mappings.append((s_cnt, s_idx))
            cursor += dm_size

        for r_idx in range(counts[4]):
            if rec_size == 36:
                name_off, fname_off, _tag_off, s_idx, guid_b, var_idx, oth_idx = struct.unpack_from("<IIII16sHH", mv, cursor)
            elif rec_size == 32:
                name_off, fname_off, s_idx, guid_b, var_idx, oth_idx = struct.unpack_from("<III16sHH", mv, cursor)
            else:
                name_off, s_idx, guid_b, var_idx, oth_idx = struct.unpack_from("<II16sHH", mv, cursor)
                fname_off = name_off
            db.records.append(RecordDef(name_off, fname_off, s_idx, guid_b, var_idx, oth_idx))
            db.guid_to_record_idx[guid_b] = r_idx
            cursor += rec_size

        for pname, pcount, psize in [
            ("int8", counts[6], 1),
            ("int16", counts[7], 2),
            ("int32", counts[8], 4),
            ("int64", counts[9], 8),
            ("uint8", counts[10], 1),
            ("uint16", counts[11], 2),
            ("uint32", counts[12], 4),
            ("uint64", counts[13], 8),
            ("boolean", counts[5], 1),
            ("single", counts[14], 4),
            ("double", counts[15], 8),
            ("guid", counts[16], 16),
            ("string", counts[17], 4),
            ("locale", counts[18], 4),
            ("enum", counts[19], 4),
            ("strong", counts[20], 8),
            ("weak", counts[21], 8),
            ("reference", counts[22], 20),
            ("enum_option", counts[23], 4),
        ]:
            db._pool_offsets[pname] = cursor
            cursor += pcount * psize

        db._text1_start = cursor
        db._text1_end = cursor + counts[24]
        cursor = db._text1_end

        if has_text2:
            db._text2_start = cursor
            db._text2_end = cursor + counts[25]
            cursor = db._text2_end
        else:
            db._text2_start = db._text1_start
            db._text2_end = db._text1_end

        for s_cnt, s_idx in data_mappings:
            db._struct_data_offsets[s_idx] = cursor
            db._struct_data_counts[s_idx] = s_cnt
            cursor += s_cnt * db.structs[s_idx].size

        return db

    def _read_cstr(self, base: int, end: int, offset: int) -> str:
        pos = base + offset
        if pos < base or pos >= end:
            return ""
        raw_slice = bytes(self.buf[pos : min(end, pos + 512)])
        nul = raw_slice.find(b"\x00")
        if nul != -1:
            return raw_slice[:nul].decode("utf-8", errors="replace")
        cur = pos
        while cur < end and self.buf[cur] != 0:
            cur += 1
        return bytes(self.buf[pos:cur]).decode("utf-8", errors="replace")

    def read_val_str(self, offset: int) -> str:
        return self._read_cstr(self._text1_start, self._text1_end, offset)

    def read_schema_str(self, offset: int) -> str:
        return self._read_cstr(self._text2_start, self._text2_end, offset)

    def struct_name(self, struct_idx: int) -> str:
        return self.read_schema_str(self.structs[struct_idx].name_offset)

    def record_name(self, rec: RecordDef) -> str:
        return self.read_schema_str(rec.name_offset)

    def record_file(self, rec: RecordDef) -> str:
        return self.read_val_str(rec.file_name_offset)

    def _inherited_props(self, struct_idx: int) -> list[PropDef]:
        chain: list[int] = []
        cur = struct_idx
        while cur != 0xFFFFFFFF and 0 <= cur < len(self.structs):
            chain.append(cur)
            cur = self.structs[cur].parent_type_index
        chain.reverse()
        out: list[PropDef] = []
        for s_i in chain:
            s_def = self.structs[s_i]
            out.extend(self.props[s_def.first_attribute_index : s_def.first_attribute_index + s_def.attribute_count])
        return out

    def read_record(self, rec_idx: int, max_depth: int = 5, resolve_refs: bool = False) -> dict[str, Any]:
        rec = self.records[rec_idx]
        return self.read_struct_instance(rec.struct_index, rec.variant_index, max_depth=max_depth, resolve_refs=resolve_refs)

    def read_struct_instance(
        self,
        struct_idx: int,
        variant_index: int,
        *,
        max_depth: int = 5,
        resolve_refs: bool = False,
    ) -> dict[str, Any]:
        if max_depth <= 0 or struct_idx not in self._struct_data_offsets:
            return {}
        s_size = self.structs[struct_idx].size
        base_off = self._struct_data_offsets[struct_idx] + variant_index * s_size
        if base_off + s_size > len(self.buf):
            return {}
        obj, _ = self._read_struct_at(struct_idx, base_off, max_depth, resolve_refs)
        return obj

    def _read_struct_at(
        self,
        struct_idx: int,
        offset: int,
        max_depth: int,
        resolve_refs: bool,
    ) -> tuple[dict[str, Any], int]:
        result: dict[str, Any] = {"__type": self.struct_name(struct_idx)}
        cur = offset
        for prop in self._inherited_props(struct_idx):
            pname = self.read_schema_str(prop.name_offset)
            if prop.conversion_type == 0:
                val, consumed = self._read_scalar(prop.data_type, prop.struct_index, cur, max_depth, resolve_refs)
                result[pname] = val
                cur += consumed
            else:
                arr_cnt, first_idx = struct.unpack_from("<II", self.buf, cur)
                cur += 8
                result[pname] = self._read_array(prop.data_type, prop.struct_index, arr_cnt, first_idx, max_depth, resolve_refs)
        return result, cur - offset

    def _read_scalar(
        self,
        dtype: int,
        struct_idx: int,
        pos: int,
        max_depth: int,
        resolve_refs: bool,
    ) -> tuple[Any, int]:
        if dtype == 0x0001:
            return bool(self.buf[pos]), 1
        if dtype == 0x0002:
            return struct.unpack_from("<b", self.buf, pos)[0], 1
        if dtype == 0x0003:
            return struct.unpack_from("<h", self.buf, pos)[0], 2
        if dtype == 0x0004:
            return struct.unpack_from("<i", self.buf, pos)[0], 4
        if dtype == 0x0005:
            return struct.unpack_from("<q", self.buf, pos)[0], 8
        if dtype == 0x0006:
            return self.buf[pos], 1
        if dtype == 0x0007:
            return struct.unpack_from("<H", self.buf, pos)[0], 2
        if dtype == 0x0008:
            return struct.unpack_from("<I", self.buf, pos)[0], 4
        if dtype == 0x0009:
            return struct.unpack_from("<Q", self.buf, pos)[0], 8
        if dtype in (0x000A, 0x000D, 0x000F):
            s_off = struct.unpack_from("<I", self.buf, pos)[0]
            return self.read_val_str(s_off), 4
        if dtype == 0x000B:
            return round(struct.unpack_from("<f", self.buf, pos)[0], 5), 4
        if dtype == 0x000C:
            return struct.unpack_from("<d", self.buf, pos)[0], 8
        if dtype == 0x000E:
            return str(uuid.UUID(bytes_le=bytes(self.buf[pos : pos + 16]))), 16
        if dtype == 0x0010:
            if max_depth <= 1:
                return {}, self.structs[struct_idx].size
            return self._read_struct_at(struct_idx, pos, max_depth - 1, resolve_refs)
        if dtype in (0x0110, 0x0210):
            target_s, target_v = struct.unpack_from("<II", self.buf, pos)
            if target_s == 0xFFFFFFFF or target_v == 0xFFFFFFFF or max_depth <= 1:
                return None, 8
            return self.read_struct_instance(target_s, target_v, max_depth=max_depth - 1, resolve_refs=resolve_refs), 8
        if dtype == 0x0310:
            _item1, guid_b = struct.unpack_from("<I16s", self.buf, pos)
            rec_i = self.guid_to_record_idx.get(guid_b)
            if rec_i is not None:
                rname = self.record_name(self.records[rec_i])
                if resolve_refs and max_depth > 1:
                    sub = self.read_record(rec_i, max_depth=max_depth - 1, resolve_refs=resolve_refs)
                    sub["__record"] = rname
                    return sub, 20
                return {"__ref": rname, "__rec_idx": rec_i}, 20
            return None, 20
        return None, _PRIMITIVE_SIZES.get(dtype, 4)

    def _read_array(
        self,
        dtype: int,
        struct_idx: int,
        count: int,
        first_idx: int,
        max_depth: int,
        resolve_refs: bool,
    ) -> list[Any]:
        if count <= 0 or count > 10000 or max_depth <= 1:
            return []
        if dtype == 0x0010:
            return [
                self.read_struct_instance(struct_idx, first_idx + i, max_depth=max_depth - 1, resolve_refs=resolve_refs)
                for i in range(count)
            ]
        pool_map: dict[int, tuple[str, int]] = {
            0x0001: ("boolean", 1),
            0x0002: ("int8", 1),
            0x0003: ("int16", 2),
            0x0004: ("int32", 4),
            0x0005: ("int64", 8),
            0x0006: ("uint8", 1),
            0x0007: ("uint16", 2),
            0x0008: ("uint32", 4),
            0x0009: ("uint64", 8),
            0x000A: ("string", 4),
            0x000B: ("single", 4),
            0x000C: ("double", 8),
            0x000D: ("locale", 4),
            0x000E: ("guid", 16),
            0x000F: ("enum", 4),
            0x0110: ("strong", 8),
            0x0210: ("weak", 8),
            0x0310: ("reference", 20),
        }
        spec = pool_map.get(dtype)
        if not spec:
            return []
        pname, esize = spec
        base = self._pool_offsets[pname] + first_idx * esize
        items: list[Any] = []
        for i in range(count):
            pos = base + i * esize
            if pos + esize > len(self.buf):
                break
            val, _ = self._read_scalar(dtype, struct_idx, pos, max_depth, resolve_refs)
            items.append(val)
        return items
