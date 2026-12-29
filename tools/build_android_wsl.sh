#!/usr/bin/env bash
# Run from Ubuntu in WSL. Only the generated input mirrors are pruned.
set -euo pipefail
umask 077
die() { echo "$*" >&2; exit 1; }
root=$(cd "$(dirname "$0")/.." && pwd -P)
base=/mnt/d/DevCache/e7m-build/android
src=$root/.cache/MaaFwApp
work=$HOME/.cache/e7m-v2/arm64-release
rev=ef25bedca10785e446d8c2d891390f23d6019df6
host=$work/MaaFwApp-$rev
abi=arm64-v8a
export JAVA_HOME=$work/jdk ANDROID_HOME=$work/sdk ANDROID_SDK_ROOT=$work/sdk
export GRADLE_USER_HOME=$work/gradle GRADLE_RO_DEP_CACHE=$work/readonly
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/build-tools/36.0.0:$PATH"
export BUILD_NDK_VERSION=28.2.13676358 BUILD_VERSION_NAME=0.1.0
export PI_PROFILE=$work/input/Android/profile.yaml
mkdir -p "$work"
[[ $(stat -f -c %T "$work") == ext2/ext3 ]] || die "Use a native WSL ext4 home"
exec 9>"$work/build.lock"
flock -n 9 || die "Another E7M build holds the lock"
case ${1:-build} in
prepare)
    [[ ! -e $work/ready ]] || die "Already prepared. Run build."
    grep -q '^JAVA_VERSION="17\.' "$root/.cache/jdk-linux/release"
    test -d "$base/sdk/ndk/$BUILD_NDK_VERSION"
    test -f "$base/sdk/build-tools/36.0.0/apksigner"
    test -f "$base"/gradle/wrapper/dists/gradle-9.4.1-bin/*/gradle-9.4.1/bin/gradle
    df -h "$work" /mnt/c /mnt/d
    (( $(df -Pk "$work" | awk 'END {print $4}') > 12*1024*1024 )) || die "Need 12 GiB free"
    seed() {
        echo "Preparing $2"
        mkdir -p "$2"
        rsync -a --exclude='*.lock' --exclude='*.lck' --exclude=gc.properties "$1/" "$2/"
    }
    seed "$root/.cache/jdk-linux" "$JAVA_HOME"
    seed "$base/sdk" "$ANDROID_HOME"
    seed "$base/gradle/wrapper" "$GRADLE_USER_HOME/wrapper"
    seed "$base/gradle/init.d" "$GRADLE_USER_HOME/init.d"
    seed "$base/gradle/caches/modules-2" "$GRADLE_RO_DEP_CACHE/modules-2"
    for cache in modules-2 build-cache-1; do
        seed "$root/.cache/gradle-linux/caches/$cache" "$GRADLE_USER_HOME/caches/$cache"
    done
    java -version
    touch "$work/ready"
    echo "Prepared in ${SECONDS}s"
    exit 0 ;;
build) test -f "$work/ready" || die "Run prepare first" ;;
*) die "Usage: bash tools/build_android_wsl.sh [prepare|build]" ;;
esac

# --offline is interpreted by Gradle only after the Wrapper has bootstrapped.
dist="$GRADLE_USER_HOME/wrapper/dists/gradle-9.4.1-bin/arn2x92ynaizyzdaamcbpbhtj"
[[ -f $dist/gradle-9.4.1-bin.zip.ok && -x $dist/gradle-9.4.1/bin/gradle ]] ||
    die "Missing offline Gradle 9.4.1 distribution"

check_host() {
    [[ $(git -C "$1" rev-parse HEAD) == "$rev" &&
       $(git -C "$1" rev-list --count HEAD) == 609 &&
       $(git -C "$1" rev-parse --is-shallow-repository) == false ]] || die "Check host checkout: $1"
}
check_host "$src"
# Windows checkout uses CRLF. Let its native Git check the worktree.
dirty=$(git.exe --no-optional-locks -C "$(wslpath -w "$src")" status --porcelain </dev/null)
[[ -z $dirty ]] || die "Dirty Windows host checkout"
if [[ ! -d $host ]]; then
    # Reuse the detached checkout's history without switching any branches.
    [[ $(cat "$src/.git/HEAD") == "$rev" ]] || die "Expected detached host revision"
    mkdir -p "$host/.git"
    rsync -a "$src/.git/"{HEAD,index,objects,refs,packed-refs} "$host/.git/"
    git -C "$src" archive "$rev" | tar -x -C "$host"
fi
check_host "$host"
# A copied Windows index has different stat data. Compare actual contents.
git --no-optional-locks -C "$host" diff --quiet HEAD -- || die "Modified host sources"
git --no-optional-locks -C "$host" diff --cached --quiet HEAD -- || die "Modified host index"
extra=$(git -C "$host" ls-files --others --exclude-standard)
[[ -z $extra ]] || die "Untracked host inputs"
[[ $(tr -d '\r' < "$src/.maafwversion") == v6.1.0-rc.1 ]] || die "Check framework version"
[[ -z ${KEYSTORE_PATH:-} ]] || die "Unsigned APK only"
mkdir -p "$work/input/Android" "$host/app/src/main/jniLibs"
sync_inputs() {
    rsync -rct "$@" "$root/Android/profile.yaml" "$root/Android/E7M.png" "$work/input/Android/"
    rsync -rct "$@" "$src/.maafwversion" "$host/"
    rsync -rct --delete "$@" "$root/assets/" "$work/input/assets/"
    rsync -rct --delete "$@" "$root/Android/agent-dist/$abi/" "$work/input/Android/agent-dist/$abi/"
    rsync -rct --delete "$@" "$src/app/src/main/jniLibs/" "$host/app/src/main/jniLibs/"
}
mkdir -p "$work/input/Android/agent-dist"
sync_inputs
python3 "$root/tools/check_android_profile.py" --profile "$PI_PROFILE"
cd "$host"
printf 'build.releaseAbi=%s\n' "$abi" > local.properties
# Keep E7M permission and log export changes in the offline build as well.
cat "$root/Android/"{clicker,host-permissions,host-logs}.patch > "$work/input/Android/host.patch"
git apply "$work/input/Android/host.patch"
trap 'git apply --reverse "$work/input/Android/host.patch"' EXIT
start=$SECONDS
bash gradlew --offline --no-daemon --max-workers=4 --console=plain \
    :app:packPiArchive :app:assembleRelease
echo "Gradle: $((SECONDS-start))s"
apk=app/build/outputs/apk/release/app-release-unsigned.apk
zipalign -c -P 16 4 "$apk"
badging=$(aapt dump badging "$apk")
grep -F "package: name='com.aliothmoon.maafw.e7m' versionCode='609' versionName='0.1.0'" <<< "$badging"
grep -Fx "native-code: 'arm64-v8a'" <<< "$badging"
if grep -q '^application-debuggable' <<< "$badging"; then die "Debug APK"; fi
python3 -B "$root/tools/verify_android_release.py" "$apk" "$work/input" "$host"
changes=$(sync_inputs -ni)
[[ -z $changes ]] || die "Inputs changed during build. Run again."
out=$root/Android/build
mkdir -p "$out"
dest=$out/E7M-v2-wsl-$abi-release-unsigned.apk
cp "$apk" "$dest.partial"
cmp "$apk" "$dest.partial"
mv -f "$dest.partial" "$dest"
sha256sum "$dest"
echo "Total: ${SECONDS}s"
