"""Check a ZIP against an explicit file inventory without extracting it."""

import argparse
import json
import re
import stat
import sys
import zipfile
import zlib
from pathlib import Path

_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)
_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._ -]*")
MAX_BYTES = 512 * 1024 * 1024
MAX_FILES = 10000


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
            if entry.is_dir() or kind not in (0, stat.S_IFREG) or entry.flag_bits & 1:
                raise ValueError(f"non-regular or encrypted entry: {name!r}")
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("unsupported ZIP compression method")
            if name.casefold() in seen:
                raise ValueError(f"duplicate archive path: {name!r}")
            seen.add(name.casefold())
            actual.add(name)
            total += entry.file_size
            if total > MAX_BYTES:
                raise ValueError("archive exceeds uncompressed size limit")
        if actual != set(expected):
            raise ValueError("archive inventory differs from expected files")
        for entry in entries:
            with package.open(entry) as stream:
                while stream.read(1024 * 1024):
                    pass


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
