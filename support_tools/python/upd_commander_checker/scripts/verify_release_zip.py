"""Check a ZIP against an explicit file inventory without extracting it."""

import argparse
import json
import re
import stat
import struct
import sys
import zipfile
import zlib
from pathlib import Path

_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)
_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._ -]*")
MAX_BYTES = 512 * 1024 * 1024
MAX_FILES = 10000
_LOCAL_HEADER = struct.Struct("<4s5H3I2H")
_END_RECORD = struct.Struct("<4s4H2IH")


def verify_end_record(package: zipfile.ZipFile) -> None:
    """Reject ZIP64 and inconsistent or ambiguous archive endings."""
    stream = package.fp
    if stream is None:
        raise ValueError("ZIP is closed")
    stream.seek(0, 2)
    length = stream.tell()
    start = max(0, length - _END_RECORD.size - 65535)
    stream.seek(start)
    tail = stream.read()
    offset = tail.rfind(b"PK\x05\x06")
    if offset < 0 or offset + _END_RECORD.size > len(tail):
        raise ValueError("missing ZIP end record")
    _, disk, central_disk, disk_count, count, size, central, comment = (
        _END_RECORD.unpack_from(tail, offset)
    )
    end = start + offset
    if end >= 20:
        stream.seek(end - 20)
        if stream.read(4) == b"PK\x06\x07":
            raise ValueError("ZIP64 is unsupported")
    if (
        offset + _END_RECORD.size + comment != len(tail)
        or disk
        or central_disk
        or disk_count != count
        or count != len(package.infolist())
        or count == 0xFFFF
        or size == 0xFFFFFFFF
        or central == 0xFFFFFFFF
        or central != package.start_dir
        or central + size != end
    ):
        raise ValueError("inconsistent ZIP end record")


def verify_payload(package: zipfile.ZipFile, entry: zipfile.ZipInfo) -> None:
    """Check local metadata and the entire compressed stream independently."""
    # ZipFile checks local names and overlapping entry ranges when opening.
    with package.open(entry):
        pass
    stream = package.fp
    if stream is None:
        raise ValueError("ZIP is closed")
    stream.seek(entry.header_offset)
    header = stream.read(_LOCAL_HEADER.size)
    if len(header) != _LOCAL_HEADER.size:
        raise ValueError("truncated local header")
    signature, _, flags, method, _, _, crc, compressed, size, name_len, extra_len = (
        _LOCAL_HEADER.unpack(header)
    )
    if (
        signature != b"PK\x03\x04"
        or flags != entry.flag_bits
        or method != entry.compress_type
        or crc != entry.CRC
        or compressed != entry.compress_size
        or size != entry.file_size
        or extra_len
        or flags & 8
    ):
        raise ValueError("unsupported or inconsistent local ZIP metadata")
    stream.seek(name_len, 1)
    decoder = zlib.decompressobj(-15) if method == zipfile.ZIP_DEFLATED else None
    remaining = compressed
    count = 0
    checksum = 0
    while remaining:
        chunk = stream.read(min(1024 * 1024, remaining))
        if not chunk:
            raise ValueError("truncated compressed payload")
        remaining -= len(chunk)
        while chunk:
            output = decoder.decompress(chunk, 1024 * 1024) if decoder else chunk
            chunk = decoder.unconsumed_tail if decoder else b""
            count += len(output)
            if count > size:
                raise ValueError("expanded payload exceeds declared size")
            checksum = zlib.crc32(output, checksum)
            if decoder and decoder.unused_data:
                raise ValueError("trailing compressed payload")
    if decoder and not decoder.eof:
        raise ValueError("incomplete compressed payload")
    if count != size or checksum != crc:
        raise ValueError("payload size or CRC mismatch")


def validate_name(name: str) -> None:
    """Accept only portable relative file names without Windows aliases."""
    for part in name.split("/"):
        if (
            not _PART.fullmatch(part)
            or part.endswith((".", " "))
            or _DEVICE.fullmatch(part)
        ):
            raise ValueError(f"invalid archive path: {name!r}")


def verify(archive: Path, expected: list[str]) -> None:
    """Check exact names, file types, size limits and CRCs without extraction."""
    if not expected or len(expected) > MAX_FILES:
        raise ValueError("expected inventory must contain 1 to 10000 files")
    names = set()
    for name in expected:
        validate_name(name)
        if name.casefold() in names:
            raise ValueError("duplicate expected path")
        names.add(name.casefold())
    for name in names:
        parts = name.split("/")
        if any("/".join(parts[:index]) in names for index in range(1, len(parts))):
            raise ValueError("file path conflicts with a directory")
    with zipfile.ZipFile(archive) as package:
        verify_end_record(package)
        entries = package.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError("too many archive entries")
        seen = set()
        actual = set()
        total = 0
        for entry in entries:
            name = entry.orig_filename
            validate_name(name)
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if (
                entry.is_dir()
                or entry.external_attr & 0x18
                or kind not in (0, stat.S_IFREG)
                or entry.flag_bits & 1
            ):
                raise ValueError(f"non-regular or encrypted entry: {name!r}")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("unsupported ZIP compression method")
            if entry.extra or entry.flag_bits & ~0x806:
                raise ValueError(
                    "ZIP extra fields and data descriptors are unsupported"
                )
            if name.casefold() in seen:
                raise ValueError(f"duplicate archive path: {name!r}")
            seen.add(name.casefold())
            actual.add(name)
            total += entry.file_size
            if total > MAX_BYTES:
                raise ValueError("archive exceeds uncompressed size limit")
        if actual != set(expected):
            raise ValueError("archive inventory differs from expected files")
        next_offset = 0
        for entry in sorted(entries, key=lambda item: item.header_offset):
            if entry.header_offset != next_offset:
                raise ValueError("unregistered or overlapping local ZIP data")
            verify_payload(package, entry)
            if package.fp is None:
                raise ValueError("ZIP is closed")
            next_offset = package.fp.tell()
        if next_offset != package.start_dir:
            raise ValueError("unregistered local ZIP data before central directory")


def main() -> int:
    """Check a ZIP using a trusted JSON array of expected relative paths."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    try:
        expected = json.loads(args.inventory.read_text(encoding="utf-8"))
        if not isinstance(expected, list) or not all(
            isinstance(item, str) for item in expected
        ):
            raise ValueError("inventory must be a JSON array of strings")
        verify(args.archive, expected)
    except (
        OSError,
        ValueError,
        zipfile.BadZipFile,
        EOFError,
        zlib.error,
        RuntimeError,
    ) as exc:
        print(f"ZIP verification failed: {exc}", file=sys.stderr)
        return 1
    print(
        "ZIP inventory and CRC checks passed. This does not verify signatures or authorize release."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
