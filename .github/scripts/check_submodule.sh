#!/usr/bin/env bash
# Adapted from MaaEnd/MaaEnd@bd22e81 .github/workflows/check-submodule.yml (AGPL-3.0).
set -euo pipefail

if [[ "$GITHUB_EVENT_NAME" == pull_request ]]; then
    range="$BASE...$PR_HEAD"
else
    if [[ -z "$BASE" || "$BASE" =~ ^0+$ ]]; then BASE=HEAD^; fi
    range="$BASE..HEAD"
    TITLE=$(git log --format=%s "$range")
fi

changed=$(git diff --name-only --no-renames "$range" -- .gitmodules agent/cpp-algo/MaaUtils assets/resource/model Android/MaaFwApp)
if [[ -n "$changed" ]] && ! grep -qiE 'submodule|子模块' <<< "$TITLE"; then
    echo "::error::更新子模块时，请在标题中加上 submodule 或 子模块。"
    exit 1
fi
