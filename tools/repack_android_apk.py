"""Repack a cached MaaFwApp APK with a freshly prepared E7M assets/pi.zip."""

import argparse
from copy import copy
from pathlib import Path
import re
from struct import Struct
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo


PI_ENTRY = "assets/pi.zip"
LOCAL_FILE_HEADER = Struct("<4s5H3I2H")
COPY_BUFFER_SIZE = 1024 * 1024
SIGNATURE_ENTRY = re.compile(
    r"META-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA|EC)|SIG-[^/]+)",
    re.IGNORECASE,
)


def build_pi_archive(bundle_dir: Path, output_zip: Path) -> None:
    bundle_dir = bundle_dir.resolve()
    if not (bundle_dir / "interface.json").is_file():
        raise FileNotFoundError(f"Missing interface.json in bundle directory: {bundle_dir}")
    with ZipFile(output_zip, "w", compression=ZIP_DEFLATED, compresslevel=1) as archive:
        for path in sorted(bundle_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(bundle_dir).as_posix())


def copy_zip_entry(src: ZipFile, dst: ZipFile, info: ZipInfo) -> None:
    """Copy one local ZIP record without changing its metadata or compressed data."""
    src.fp.seek(info.header_offset)
    header = src.fp.read(LOCAL_FILE_HEADER.size)
    if len(header) != LOCAL_FILE_HEADER.size:
        raise BadZipFile(f"Truncated local header: {info.filename}")
    signature, _, flags, _, _, _, _, compressed_size, size, name_len, extra_len = (
        LOCAL_FILE_HEADER.unpack(header)
    )
    if signature != b"PK\x03\x04":
        raise BadZipFile(f"Invalid local header: {info.filename}")

    data_end = src.fp.tell() + name_len + extra_len + info.compress_size
    record_end = data_end
    if flags & 0x08:
        # A data descriptor follows the payload when sizes were unknown at write time.
        src.fp.seek(data_end)
        descriptor_format = Struct("<IQQ" if 0xFFFFFFFF in (compressed_size, size) else "<III")
        descriptor = descriptor_format.pack(info.CRC, info.compress_size, info.file_size)
        signed_descriptor = b"PK\x07\x08" + descriptor
        descriptor_bytes = src.fp.read(len(signed_descriptor))
        if descriptor_bytes == signed_descriptor:
            record_end += len(signed_descriptor)
        elif descriptor_bytes.startswith(descriptor):
            record_end += len(descriptor)
        else:
            raise BadZipFile(f"Invalid data descriptor: {info.filename}")
    if record_end > info._end_offset:
        raise BadZipFile(f"Invalid local record length: {info.filename}")

    entry = copy(info)
    entry.header_offset = dst.fp.tell()
    src.fp.seek(info.header_offset)
    remaining = record_end - info.header_offset
    while remaining:
        chunk = src.fp.read(min(remaining, COPY_BUFFER_SIZE))
        if not chunk:
            raise BadZipFile(f"Truncated local record: {info.filename}")
        dst.fp.write(chunk)
        remaining -= len(chunk)

    # Let zipfile write the central directory using the relocated local header.
    dst.start_dir = dst.fp.tell()
    dst.filelist.append(entry)
    dst.NameToInfo[entry.filename] = entry


def repack_apk(base_apk: Path, pi_zip: Path, out_apk: Path, abis: set[str] | None = None) -> None:
    out_apk.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".e7m-repack-", dir=out_apk.parent) as temp_dir:
        staged_apk = Path(temp_dir) / out_apk.name
        with ZipFile(base_apk, "r") as src, ZipFile(staged_apk, "w") as dst:
            for info in src.infolist():
                parts = info.filename.split("/", 2)
                if abis is not None and len(parts) == 3 and parts[0] == "lib" and parts[1] not in abis:
                    continue
                if info.filename != PI_ENTRY and not SIGNATURE_ENTRY.fullmatch(info.filename):
                    copy_zip_entry(src, dst, info)
            # Only entry records are copied, so the old APK Signing Block is omitted.
            dst.write(pi_zip, PI_ENTRY, compress_type=ZIP_STORED)
            dst.comment = src.comment
        staged_apk.replace(out_apk)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-apk", required=True, type=Path, help="cached MaaFwApp APK")
    parser.add_argument("--bundle-dir", required=True, type=Path, help="prepared E7M bundle directory")
    parser.add_argument("--out-apk", required=True, type=Path, help="repacked output APK path")
    parser.add_argument("--abis", nargs="+", help="retain native libraries only for these ABIs")
    args = parser.parse_args()

    args.out_apk.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".e7m-pi-", dir=args.out_apk.parent) as temp_dir:
        pi_zip = Path(temp_dir) / "pi.zip"
        build_pi_archive(args.bundle_dir, pi_zip)
        repack_apk(args.base_apk, pi_zip, args.out_apk, set(args.abis) if args.abis else None)

    print(f"[OK] Repacked {args.out_apk} from {args.base_apk.name}", flush=True)


if __name__ == "__main__":
    main()
