#!/usr/bin/env bash
set -euo pipefail
: "${KEYSTORE_BASE64:?Missing E7M_DEBUG_KEYSTORE_BASE64}"
: "${KEYSTORE_PASSWORD:?Missing E7M_DEBUG_KEYSTORE_PASSWORD}"
umask 077
key=$(mktemp)
trap 'rm -f "$key"' EXIT
printf '%s' "$KEYSTORE_BASE64" | base64 -d > "$key"
tools="$ANDROID_HOME/build-tools/36.0.0"
signed="$RUNNER_TEMP/app-debug.apk"
"$tools/apksigner" sign --ks "$key" --ks-key-alias e7m-debug \
  --ks-pass env:KEYSTORE_PASSWORD --v4-signing-enabled false --out "$signed" "$APK_PATH"
certs=$("$tools/apksigner" verify --print-certs "$signed")
actual=$(awk '/^Signer #[0-9]+ certificate SHA-256 digest:/ {print $NF}' <<< "$certs")
expected=3aba2f76be372efbfac8faa11a93f9d59ac7f33d385888285e354f3899301f71
[[ "$actual" == "$expected" ]] || { echo "::error::Unexpected Debug signing certificate"; exit 1; }
"$tools/zipalign" -c -P 16 4 "$signed"
mv "$signed" "$APK_PATH"
