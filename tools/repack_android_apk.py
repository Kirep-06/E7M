"""Repack a cached MaaFwApp APK with a freshly prepared M7A assets/pi.zip."""

import argparse
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


PI_ENTRY = "assets/pi.zip"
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


def repack_apk(base_apk: Path, pi_zip: Path, out_apk: Path) -> None:
    out_apk.parent.mkdir(parents=True, exist_ok=True)
    pi_bytes = pi_zip.read_bytes()
    replaced = False

    with ZipFile(base_apk, "r") as src, ZipFile(out_apk, "w") as dst:
        for info in src.infolist():
            if info.is_dir() or SIGNATURE_ENTRY.fullmatch(info.filename):
                continue
            if info.filename == PI_ENTRY:
                dst.writestr(PI_ENTRY, pi_bytes, compress_type=ZIP_STORED)
                replaced = True
                continue
            dst.writestr(info, src.read(info.filename), compress_type=info.compress_type)

        if not replaced:
            dst.writestr(PI_ENTRY, pi_bytes, compress_type=ZIP_STORED)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-apk", required=True, type=Path, help="cached MaaFwApp APK")
    parser.add_argument("--bundle-dir", required=True, type=Path, help="prepared M7A bundle directory")
    parser.add_argument("--out-apk", required=True, type=Path, help="repacked output APK path")
    args = parser.parse_args()

    pi_zip = args.out_apk.with_suffix(".pi.zip")
    try:
        build_pi_archive(args.bundle_dir, pi_zip)
        repack_apk(args.base_apk, pi_zip, args.out_apk)
    finally:
        pi_zip.unlink(missing_ok=True)

    print(f"[OK] Repacked {args.out_apk} from {args.base_apk.name}", flush=True)


if __name__ == "__main__":
    main()
