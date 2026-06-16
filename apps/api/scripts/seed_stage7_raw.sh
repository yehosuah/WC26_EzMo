#!/bin/sh
set -eu

raw_root="${WC26_STAGE7_RAW_ROOT:-/app/data/raw/stage7}"
seed_root="${WC26_STAGE7_SEED_ROOT:-/app/data_seed/raw/stage7}"
lock_dir="${raw_root}/.seed.lock"

has_seeded_data() {
  [ -f "${raw_root}/worldcup/worldcup_2026.json" ]
}

if has_seeded_data; then
  exit 0
fi

mkdir -p "$(dirname "$raw_root")"
mkdir -p "$raw_root"

while ! mkdir "$lock_dir" 2>/dev/null; do
  if has_seeded_data; then
    exit 0
  fi
  sleep 0.2
done

cleanup() {
  rmdir "$lock_dir" 2>/dev/null || true
}
trap cleanup EXIT

if ! has_seeded_data; then
  cp -a "${seed_root}/." "$raw_root/"
fi
