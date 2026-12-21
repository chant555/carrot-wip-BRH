#!/usr/bin/env bash
# Install a reviewed copy. Never execute code from an incoming merge as a Git hook.
set -euo pipefail
if git config --get core.hooksPath >/dev/null; then
  echo 'Custom core.hooksPath found. Integrate the checker into your existing hooks.' >&2
  exit 1
fi
hooks=$(git rev-parse --path-format=absolute --git-path hooks)
mkdir -p "$hooks"
guard="$hooks/carrot-merge-assets.py"
source_file="$(dirname "$0")/check_merge_assets.py"
names=(pre-merge-commit pre-commit pre-push)
wrapper() {
  printf '%s\n' '#!/bin/sh' 'exec python3 -I "$(dirname "$0")/carrot-merge-assets.py" --hook '"$1"
}
for name in "${names[@]}"; do
  if [[ -L "$hooks/$name" ]] || { [[ -e "$hooks/$name" ]] && ! wrapper "$name" | cmp -s - "$hooks/$name"; }; then
    echo "Existing hook preserved: $hooks/$name" >&2
    exit 1
  fi
done
if [[ -L "$guard" ]] || { [[ -e "$guard" ]] && ! cmp -s "$source_file" "$guard" && [[ ! -f "$hooks/pre-push" ]]; }; then
  echo "Existing checker preserved: $guard" >&2
  exit 1
fi
install -m 644 "$source_file" "$guard"
for name in "${names[@]}"; do
  wrapper "$name" > "$hooks/$name"
  chmod +x "$hooks/$name"
done
echo "Installed merge and push checks in $hooks"
