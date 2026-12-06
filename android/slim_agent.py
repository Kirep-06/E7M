"""Prepare one freshly built ABI bundle before Gradle archives and hashes it."""

import argparse
import filecmp
import hashlib
import json
from pathlib import Path
import re
import shutil


LIBRARY = re.compile(r"(libcrypto|libssl|libsqlite3)(?:_python)?\.so(?:\.\d+)*")


def slim_bundle(bundle: Path) -> None:
    bundle = bundle.resolve()
    manifest = bundle / "agent-core.json"
    core = json.loads(manifest.read_text(encoding="utf-8"))
    if core["abi"] != bundle.parent.name:
        raise ValueError(f"Agent ABI mismatch: {manifest}")
    version = ".".join(core["python"].split(".")[:2])
    stdlib = bundle / "prefix/lib" / f"python{version}"
    if (stdlib / "test").is_dir():
        shutil.rmtree(stdlib / "test")
    for pattern in ("_test*.so", "_ctypes_test*.so", "_xxtestfuzz*.so"):
        for extension in (stdlib / "lib-dynload").glob(pattern):
            extension.unlink()

    mapping = bundle / "library-aliases.json"
    # A previous run may have stopped between publishing the map and pruning copies.
    aliases = json.loads(mapping.read_text(encoding="utf-8")) if mapping.exists() else {}
    libraries = sorted(
        (p for p in bundle.rglob("lib*") if LIBRARY.fullmatch(p.name) and p.is_file()),
        key=lambda p: (p.name.endswith("_python.so"), not p.name.endswith(".so"), p.as_posix()),
    )
    for alias, source in aliases.items():
        alias_path, source_path = bundle / alias, bundle / source
        family = LIBRARY.fullmatch(alias_path.name)
        if (not family or not LIBRARY.fullmatch(source_path.name)
                or family[1] != LIBRARY.fullmatch(source_path.name)[1]
                or source in aliases
                or any(not p.resolve().is_relative_to(bundle) for p in (alias_path, source_path))):
            raise ValueError(f"Invalid Agent library alias: {alias} -> {source}")
    sources = {}
    for path in libraries:
        relative = path.relative_to(bundle).as_posix()
        if relative in aliases:
            continue
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").digest()
        source = sources.setdefault((LIBRARY.fullmatch(path.name)[1], digest), path)
        if source != path and filecmp.cmp(source, path, shallow=False):
            aliases[relative] = source.relative_to(bundle).as_posix()

    pending = mapping.with_suffix(".tmp")
    pending.write_text(json.dumps(aliases, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    pending.replace(mapping)
    for alias, source in aliases.items():
        original, duplicate = bundle / source, bundle / alias
        if not original.is_file() or (duplicate.exists() and not filecmp.cmp(original, duplicate, shallow=False)):
            raise ValueError(f"Stale Agent library alias: {alias} -> {source}")
        duplicate.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    slim_bundle(parser.parse_args().bundle)
