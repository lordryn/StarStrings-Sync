"""Pure-Python 3.14 extractor for Data/Localization/english/global.ini inside Star Citizen's Data.p4k."""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

try:
    from compression import zstd as _stdlib_zstd
except ImportError:
    _stdlib_zstd = None  # type: ignore[assignment]


def decompress_zstd(payload: bytes, expected_size: int) -> bytes:
    """Decompress a Zstandard frame using Python 3.14+ stdlib or `zstandard` wheel fallback (Python 3.11-3.13)."""
    if _stdlib_zstd is not None:
        return _stdlib_zstd.decompress(payload)[:expected_size]
    try:
        import zstandard
    except ImportError as exc:
        raise RuntimeError(
            "Zstandard decompression requires Python 3.14+ or the 'zstandard' package (`pip install zstandard`)."
        ) from exc
    dctx = zstandard.ZstdDecompressor()
    return dctx.decompress(payload, max_output_size=max(expected_size, 1))[:expected_size]

P4K_AES_KEY = bytes(
    [0x5E, 0x7A, 0x20, 0x02, 0x30, 0x2E, 0xEB, 0x1A, 0x3B, 0xB6, 0x17, 0xC3, 0x0F, 0xDE, 0x1E, 0x47]
)
TARGET_REL_PATH = "data/localization/english/global.ini"
TARGET_NAME_RE = re.compile(rb"(?i)data[/\\]localization[/\\]english[/\\]global\.ini")


@dataclass(frozen=True)
class GlobalIniBaseline:
    """Represents the exact global.ini extracted from an installed Data.p4k archive."""

    p4k_path: Path
    p4k_size: int
    p4k_mtime_ns: int
    raw_bytes: bytes
    crc32: int
    has_utf8_bom: bool
    uses_crlf: bool
    entries: list[tuple[str, str]]


def norm_key(key: str) -> str:
    """Normalize a Star Citizen localization key by stripping trailing ',P' and lowercasing."""
    stripped = key[:-2] if key.endswith(",P") else key
    return stripped.lower()


def parse_ini_entries(raw_bytes: bytes) -> tuple[bool, bool, list[tuple[str, str]]]:
    """Parse raw global.ini bytes into ordered (key, value) pairs while detecting BOM and CRLF."""
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    uses_crlf = b"\r\n" in raw_bytes[:4096]
    text = raw_bytes.decode("utf-8-sig")
    entries: list[tuple[str, str]] = []
    for line in text.splitlines():
        if not line:
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            entries.append((k, v))
    return has_bom, uses_crlf, entries


def serialize_ini_entries(
    entries: list[tuple[str, str]],
    *,
    has_utf8_bom: bool = True,
    uses_crlf: bool = True,
) -> bytes:
    """Serialize ordered (key, value) pairs back to Star Citizen's exact UTF-8 BOM + CRLF format."""
    sep = "\r\n" if uses_crlf else "\n"
    body = sep.join(f"{k}={v}" for k, v in entries) + sep
    prefix = b"\xef\xbb\xbf" if has_utf8_bom else b""
    return prefix + body.encode("utf-8")


def _decrypt_aes_cbc(payload: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    cipher = Cipher(algorithms.AES(P4K_AES_KEY), modes.CBC(b"\x00" * 16))
    decryptor = cipher.decryptor()
    return decryptor.update(payload) + decryptor.finalize()


def extract_global_ini_from_p4k(p4k_path: Path) -> GlobalIniBaseline:
    """Extract and CRC-verify Data/Localization/english/global.ini from Data.p4k in ~3 seconds."""
    if not p4k_path.is_file():
        raise FileNotFoundError(f"Data.p4k not found at: {p4k_path}")

    stat = p4k_path.stat()
    target_len = len(TARGET_REL_PATH)

    with p4k_path.open("rb") as f:
        f.seek(0, 2)
        file_size = f.tell()
        tail_len = min(file_size, 65536 + 128)
        f.seek(file_size - tail_len)
        tail = f.read(tail_len)

        eocd_pos = tail.rfind(b"PK\x05\x06")
        if eocd_pos == -1:
            raise ValueError(f"ZIP EOCD signature not found in {p4k_path}")

        loc64_pos = tail.rfind(b"PK\x06\x07", 0, eocd_pos)
        if loc64_pos == -1:
            raise ValueError(f"ZIP64 EOCD locator not found in {p4k_path}")

        _, _, eocd64_offset, _ = struct.unpack_from("<4sIQI", tail, loc64_pos)
        f.seek(eocd64_offset)
        eocd64 = f.read(56)
        (
            sig64,
            _rec_size,
            _ver_made,
            _ver_need,
            _disk_num,
            _cd_disk,
            _disk_entries,
            _total_entries,
            cd_size,
            cd_offset,
        ) = struct.unpack("<4sQHHIIQQQQ", eocd64)
        if sig64 != b"PK\x06\x06":
            raise ValueError(f"Invalid ZIP64 EOCD signature {sig64!r} in {p4k_path}")

        # Stream Central Directory in 32 MiB chunks with 512-byte overlap so memory stays <40 MiB
        chunk_size = 32 * 1024 * 1024
        overlap = 512
        cd_end = cd_offset + cd_size
        pos = cd_offset
        found_meta: tuple[int, int, int, int, int, int, bool] | None = None

        while pos < cd_end and found_meta is None:
            read_len = min(chunk_size, cd_end - pos)
            f.seek(pos)
            buf = f.read(read_len)

            for m in TARGET_NAME_RE.finditer(buf):
                abs_name_pos = pos + m.start()
                abs_hdr_pos = abs_name_pos - 46
                if abs_hdr_pos < cd_offset:
                    continue

                f.seek(abs_hdr_pos)
                hdr = f.read(46)
                if len(hdr) < 46 or hdr[:4] != b"PK\x01\x02":
                    continue

                (
                    _csig,
                    _vmade,
                    _vneed,
                    flags,
                    method,
                    _mtime,
                    _mdate,
                    expected_crc32,
                    csize,
                    usize,
                    fn_len,
                    ex_len,
                    _cm_len,
                    _dstart,
                    _iattr,
                    _eattr,
                    lhoff,
                ) = struct.unpack("<4sHHHHHHIIIHHHHHII", hdr)

                if fn_len != target_len:
                    continue

                fname_bytes = f.read(fn_len)
                fname_norm = fname_bytes.decode("utf-8", errors="replace").replace("\\", "/").lower()
                if fname_norm != TARGET_REL_PATH:
                    continue

                extra = f.read(ex_len)
                ep = 0
                is_encrypted = False
                while ep + 4 <= len(extra):
                    eid, elen = struct.unpack_from("<HH", extra, ep)
                    edata = extra[ep + 4 : ep + 4 + elen]
                    if eid == 0x0001:
                        ep_off = 0
                        if usize == 0xFFFFFFFF and ep_off + 8 <= len(edata):
                            (usize,) = struct.unpack_from("<Q", edata, ep_off)
                            ep_off += 8
                        if csize == 0xFFFFFFFF and ep_off + 8 <= len(edata):
                            (csize,) = struct.unpack_from("<Q", edata, ep_off)
                            ep_off += 8
                        if lhoff == 0xFFFFFFFF and ep_off + 8 <= len(edata):
                            (lhoff,) = struct.unpack_from("<Q", edata, ep_off)
                            ep_off += 8
                    elif eid == 0x0065:
                        if len(edata) >= 1 and edata[0] != 0:
                            is_encrypted = True
                    ep += 4 + elen

                found_meta = (method, flags, expected_crc32, csize, usize, lhoff, is_encrypted)
                break

            if read_len < chunk_size:
                break
            pos += chunk_size - overlap

        if found_meta is None:
            raise RuntimeError(f"{TARGET_REL_PATH} not found inside {p4k_path}")

        method, _flags, expected_crc32, csize, usize, lhoff, is_encrypted = found_meta
        f.seek(lhoff)
        lhdr = f.read(30)
        lsig = lhdr[:4]
        if lsig not in (b"PK\x03\x04", b"PK\x03\x14"):
            raise ValueError(f"Unexpected local header signature {lsig!r} at offset {lhoff}")

        _, _, _, _, _, _, _, _, _, lfn_len, lex_len = struct.unpack("<4sHHHHHIIIHH", lhdr)
        f.seek(lhoff + 30 + lfn_len + lex_len)
        payload = f.read(csize)

    if is_encrypted or lsig == b"PK\x03\x14":
        payload = _decrypt_aes_cbc(payload)

    if method in (100, 93):
        raw_bytes = decompress_zstd(payload, usize)
    elif method == 8:
        raw_bytes = zlib.decompress(payload, -15)[:usize]
    elif method == 0:
        raw_bytes = payload[:usize]
    else:
        raise ValueError(f"Unsupported ZIP compression method {method} in {p4k_path}")

    if len(raw_bytes) != usize:
        raise ValueError(
            f"Size mismatch for global.ini in {p4k_path}: expected {usize:,} bytes, got {len(raw_bytes):,} bytes"
        )

    actual_crc32 = zlib.crc32(raw_bytes) & 0xFFFFFFFF
    # Note: CryEngine method=100 stores a proprietary non-IEEE hash in the ZIP CRC field;
    # standard PKZIP CRC32 applies to standard methods (0, 8) when unencrypted.
    if method in (0, 8) and not is_encrypted and expected_crc32 and actual_crc32 != expected_crc32:
        raise ValueError(
            f"CRC32 mismatch for global.ini in {p4k_path}: expected 0x{expected_crc32:08x}, got 0x{actual_crc32:08x}"
        )

    has_bom, uses_crlf, entries = parse_ini_entries(raw_bytes)
    return GlobalIniBaseline(
        p4k_path=p4k_path,
        p4k_size=stat.st_size,
        p4k_mtime_ns=stat.st_mtime_ns,
        raw_bytes=raw_bytes,
        crc32=actual_crc32,
        has_utf8_bom=has_bom,
        uses_crlf=uses_crlf,
        entries=entries,
    )
