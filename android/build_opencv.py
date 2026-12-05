"""Cross-compile the OpenCV operations used by the Android Python agent."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath

OPENCV_VERSION = "4.14.0"
OPENCV_DIGEST = "ee8fb9b30eb60850431b4656447080e3737b56e45719c92b67f245950609f86e"
OPENCV_URLS = (
    f"https://codeload.github.com/opencv/opencv/tar.gz/refs/tags/{OPENCV_VERSION}",
    f"https://github.com/opencv/opencv/archive/refs/tags/{OPENCV_VERSION}.tar.gz",
)
CPYTHON_VERSION = "3.13.15"
CPYTHON_ARCHIVES = {
    "arm64-v8a": (
        "aarch64",
        "a51d1e153f68f1c40f612a5431e9f79870d993da795173b3d27564e42b056271",
    ),
    "x86_64": (
        "x86_64",
        "2096ecd6e180274ad1637cf140f7d6c2a160fe5ef9bfb47fd318e3d963f2d929",
    ),
}
MAVEN_REPOS = (
    "https://maven-central.storage-download.googleapis.com/maven2",
    "https://repo.maven.apache.org/maven2",
    "https://repo1.maven.org/maven2",
    "https://maven.aliyun.com/repository/central",
)
REQUEST_HEADERS = {"User-Agent": "M7A-Android-Builder/1.0"}
RETRYABLE_HTTP_CODES = (404, 405, 408, 429, 500, 502, 503, 504)
RETRY_BACKOFF_SECONDS = (5, 15)


def cpython_sdk_spec(abi):
    machine, digest = CPYTHON_ARCHIVES[abi]
    archive_name = f"python-{CPYTHON_VERSION}-{machine}-linux-android.tar.gz"
    sdk_path = f"/com/chaquo/python/python/{CPYTHON_VERSION}/{archive_name}"
    urls = tuple(f"{repo}{sdk_path}" for repo in MAVEN_REPOS)
    return archive_name, digest, urls


def _is_retryable(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in RETRYABLE_HTTP_CODES
    return isinstance(error, (urllib.error.URLError, TimeoutError))


def _retry_delay(attempt, error):
    if isinstance(error, urllib.error.HTTPError) and error.headers:
        retry_after = error.headers.get("Retry-After")
        if retry_after and retry_after.strip().isdigit():
            return min(max(int(retry_after.strip()), 1), 60)
    return RETRY_BACKOFF_SECONDS[attempt]


def probe_url(url, timeout=20):
    for method, extra_headers in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        headers = {**REQUEST_HEADERS, **extra_headers}
        request = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status
        except urllib.error.HTTPError as error:
            if method == "HEAD" and error.code == 405:
                continue
            raise
    raise RuntimeError(f"Failed to probe {url}")


def preflight_sources(abis):
    targets = [(f"OpenCV {OPENCV_VERSION}", OPENCV_URLS)]
    for abi in abis:
        _, _, urls = cpython_sdk_spec(abi)
        targets.append((f"CPython {CPYTHON_VERSION} ({abi})", urls))

    failures = []
    max_rounds = len(RETRY_BACKOFF_SECONDS) + 1
    for label, urls in targets:
        ok = False
        errors = []
        for round_idx in range(max_rounds):
            errors = []
            last_retryable = None
            for source_url in urls:
                try:
                    status = probe_url(source_url)
                    print(f"[OK] {label}: {source_url} (HTTP {status})", flush=True)
                    ok = True
                    break
                except (urllib.error.URLError, TimeoutError, RuntimeError) as error:
                    errors.append(f"{source_url} -> {error}")
                    if _is_retryable(error):
                        last_retryable = error
            if ok:
                break
            if round_idx < len(RETRY_BACKOFF_SECONDS) and last_retryable is not None:
                delay = _retry_delay(round_idx, last_retryable)
                print(
                    f"[RETRY] {label}: all mirrors failed, retrying in {delay}s...",
                    flush=True,
                )
                time.sleep(delay)
                continue
            break
        if not ok:
            failures.append(f"{label}: " + "; ".join(errors))

    if failures:
        raise RuntimeError("Android source preflight failed:\n" + "\n".join(failures))


def verify_digest(archive, digest):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch for {archive}. Delete it and retry.")


def unpack(urls, directory, digest, downloads, archive_name, subtree=None):
    archive = downloads / archive_name
    if archive.is_file():
        verify_digest(archive, digest)
    else:
        if isinstance(urls, str):
            urls = (urls,)
        max_rounds = len(RETRY_BACKOFF_SECONDS) + 1
        with tempfile.TemporaryDirectory(prefix=".download-", dir=downloads) as temp:
            partial = Path(temp) / archive_name
            downloaded = False
            for round_idx in range(max_rounds):
                last_error = None
                for source_url in urls:
                    print(f"Downloading {source_url}", flush=True)
                    request = urllib.request.Request(source_url, headers=REQUEST_HEADERS)
                    try:
                        with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as sink:
                            shutil.copyfileobj(response, sink)
                    except (urllib.error.URLError, TimeoutError) as error:
                        last_error = error
                        if not _is_retryable(error):
                            raise
                        if source_url != urls[-1]:
                            print(f"Download failed: {error}. Trying fallback mirror.", flush=True)
                        continue
                    verify_digest(partial, digest)
                    partial.replace(archive)
                    downloaded = True
                    break
                if downloaded:
                    break
                if round_idx < len(RETRY_BACKOFF_SECONDS) and last_error is not None:
                    delay = _retry_delay(round_idx, last_error)
                    print(f"All mirrors failed ({last_error}). Retrying in {delay}s...", flush=True)
                    time.sleep(delay)
                    continue
                if last_error is not None:
                    raise last_error
    with tarfile.open(archive) as source:
        members = None
        if subtree is not None:
            members = [
                member for member in source
                if PurePosixPath(member.name).is_relative_to(subtree)
            ]
        source.extractall(directory, members=members, filter="data")


def build_binding(source, work, bundle, abi, toolchain, cmake, downloads):
    manifest = json.loads((bundle / "agent-core.json").read_text(encoding="utf-8"))
    if manifest["abi"] != abi or manifest["python"] != CPYTHON_VERSION:
        raise ValueError(f"{bundle} must contain the CPython {CPYTHON_VERSION} core for {abi}")

    # The prebuilt core supplies the target library and NumPy headers. It strips
    # CPython headers, so use the matching Android headers from Chaquopy.
    sdk_archive, digest, sdk_urls = cpython_sdk_spec(abi)
    cpython_sdk = work / f"python-{abi}"
    include_path = PurePosixPath("prefix/include/python3.13")
    unpack(
        sdk_urls,
        cpython_sdk,
        digest,
        downloads,
        sdk_archive,
        include_path,
    )
    python_headers = cpython_sdk / include_path
    python_library = bundle / "prefix/lib/libpython3.13.so"
    site_packages = bundle / "site-packages"
    numpy_include = site_packages / "numpy/_core/include"
    for file in (
        python_library,
        python_headers / "Python.h",
        python_headers / "pyconfig.h",
        numpy_include / "numpy/arrayobject.h",
    ):
        if not file.is_file():
            raise FileNotFoundError(file)

    build = work / f"opencv-{abi}"
    subprocess.run(
        [
            cmake, "-S", str(source), "-B", str(build), "-G", "Ninja",
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}",
            f"-DANDROID_ABI={abi}",
            "-DANDROID_PLATFORM=android-24",
            "-DANDROID_STL=c++_static",
            "-DCMAKE_BUILD_TYPE=Release",
            "-DBUILD_LIST=core,imgproc,python3",
            "-DBUILD_SHARED_LIBS=OFF",
            "-DBUILD_TESTS=OFF",
            "-DBUILD_PERF_TESTS=OFF",
            "-DBUILD_EXAMPLES=OFF",
            "-DBUILD_JAVA=OFF",
            "-DBUILD_ANDROID_PROJECTS=OFF",
            "-DBUILD_ANDROID_EXAMPLES=OFF",
            "-DWITH_ADE=OFF",
            "-DWITH_IPP=OFF",
            "-DWITH_ITT=OFF",
            "-DWITH_KLEIDICV=OFF",
            "-DWITH_OPENCL=OFF",
            "-DOPENCV_PYTHON_SKIP_DETECTION=ON",
            "-DOPENCV_SKIP_PYTHON_LOADER=ON",
            "-DOPENCV_FORCE_PYTHON_LIBS=ON",
            "-DPYTHON_DEFAULT_AVAILABLE=ON",
            f"-DPYTHON_DEFAULT_EXECUTABLE={Path(sys.executable).as_posix()}",
            "-DPYTHON3_VERSION_MAJOR=3",
            "-DPYTHON3_VERSION_MINOR=13",
            f"-DPYTHON3_INCLUDE_PATH={python_headers.as_posix()}",
            f"-DPYTHON3_LIBRARIES={python_library.as_posix()}",
            f"-DPYTHON3_NUMPY_INCLUDE_DIRS={numpy_include.as_posix()}",
            "-DPYTHON3_CVPY_SUFFIX=.so",
            "-DOPENCV_PYTHON3_INSTALL_PATH=.",
        ],
        check=True,
    )
    subprocess.run([cmake, "--build", str(build), "--target", "opencv_python3"], check=True)
    subprocess.run(
        [cmake, "--install", str(build), "--component", "python", "--strip", "--prefix", str(site_packages)],
        check=True,
    )
    extension = site_packages / "cv2.so"
    if not extension.is_file():
        raise FileNotFoundError(extension)
    shutil.copyfile(source / "LICENSE", site_packages / "opencv-LICENSE.txt")
    print(f"Built {extension} for {abi}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-dist", type=Path)
    parser.add_argument("--ndk", type=Path)
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--download-dir", type=Path, help="reuse verified source archives in this directory")
    parser.add_argument("--abi", choices=CPYTHON_ARCHIVES, action="append")
    parser.add_argument("--preflight-only", action="store_true", help="verify download URLs without building")
    args = parser.parse_args()
    abis = args.abi or ["arm64-v8a"]
    if args.preflight_only:
        preflight_sources(abis)
        return
    if not args.agent_dist or not args.ndk:
        parser.error("--agent-dist and --ndk are required unless --preflight-only is set")
    toolchain = args.ndk.resolve() / "build/cmake/android.toolchain.cmake"
    if not toolchain.is_file():
        parser.error(f"Android NDK toolchain not found at {toolchain}")

    with tempfile.TemporaryDirectory(prefix="m7a-android-opencv-") as temp:
        work = Path(temp)
        sources = work / "sources"
        downloads = args.download_dir or (work / "downloads")
        downloads.mkdir(parents=True, exist_ok=True)
        unpack(
            OPENCV_URLS,
            sources,
            OPENCV_DIGEST,
            downloads,
            f"opencv-{OPENCV_VERSION}.tar.gz",
        )
        source = sources / f"opencv-{OPENCV_VERSION}"
        # OpenCV normally disables Python on Android. Here the target Python
        # headers and library are explicitly supplied to CMake.
        python_cmake = source / "modules/python/CMakeLists.txt"
        config = python_cmake.read_text(encoding="utf-8")
        guard = "if(ANDROID OR APPLE_FRAMEWORK OR WINRT)"
        if config.count(guard) != 1:
            raise ValueError("Unexpected OpenCV Python build guard")
        python_cmake.write_text(config.replace(guard, "if(APPLE_FRAMEWORK OR WINRT)"), encoding="utf-8")
        for abi in abis:
            bundle = args.agent_dist.resolve() / abi / "bundle"
            build_binding(source, work, bundle, abi, toolchain, args.cmake, downloads)


if __name__ == "__main__":
    main()
