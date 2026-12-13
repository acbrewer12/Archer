#!/usr/bin/env bash
# Puts the offline map on Archer's Pi: one file of Missouri roads and places,
# plus the two small libraries the map screen draws it with.
#
# Run it on the Pi, once, while the Pi has internet (home Wi-Fi):
#     bash scripts/get_offline_map.sh
# Run it again every month or two to pick up new roads. It replaces the old
# file only after the new one has fully downloaded.
#
# Where it goes: $ARCHER_MAP_DIR, or the maps/ folder beside archer.py
# (/opt/archer/maps on the truck). archer.py reads the same place.
#
# Map data: OpenStreetMap contributors, packaged by Protomaps (build.protomaps.com).
# Only the Missouri box is downloaded, not the whole planet.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAP_DIR="${ARCHER_MAP_DIR:-$(dirname "$HERE")/maps}"
LIB_DIR="$MAP_DIR/lib"
BBOX="-95.78,35.99,-89.09,40.62"          # Missouri: west,south,east,north
PMTILES_VERSION="1.28.0"                  # the extract tool, pinned
LEAFLET_VERSION="1.9.4"
PROTOMAPS_LEAFLET_VERSION="5.0.0"
# Published by Leaflet at leafletjs.com/download.html
LEAFLET_JS_SHA256="20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="
LEAFLET_CSS_SHA256="p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY="
NEED_FREE_MB=1500                         # room for the new file while the old one is still there

say()  { printf '%s\n' "$*"; }
fail() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }

for tool in curl tar date df awk python3; do
  command -v "$tool" >/dev/null || fail "this needs '$tool' installed."
done

mkdir -p "$MAP_DIR" "$LIB_DIR"
WORK="$(mktemp -d "$MAP_DIR/.get-map.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

free_mb=$(df -Pm "$MAP_DIR" | awk 'NR==2 {print $4}')
if [ "${free_mb:-0}" -lt "$NEED_FREE_MB" ]; then
  fail "only ${free_mb} MB free where the map goes ($MAP_DIR). It needs about ${NEED_FREE_MB} MB."
fi

# ── 1. The two map libraries ─────────────────────────────────────────
check_sri() {   # file, expected base64 sha256 (the form Leaflet publishes)
  local got
  got="$(python3 -c 'import base64,hashlib,sys; print(base64.b64encode(hashlib.sha256(open(sys.argv[1],"rb").read()).digest()).decode())' "$1")"
  [ "$got" = "$2" ] || fail "$(basename "$1") did not match its published fingerprint, so it was not installed."
}

say "Downloading the map libraries..."
curl -fsSL --retry 3 -o "$WORK/leaflet.js"  "https://cdn.jsdelivr.net/npm/leaflet@${LEAFLET_VERSION}/dist/leaflet.js"
curl -fsSL --retry 3 -o "$WORK/leaflet.css" "https://cdn.jsdelivr.net/npm/leaflet@${LEAFLET_VERSION}/dist/leaflet.css"
check_sri "$WORK/leaflet.js"  "$LEAFLET_JS_SHA256"
check_sri "$WORK/leaflet.css" "$LEAFLET_CSS_SHA256"
curl -fsSL --retry 3 -o "$WORK/protomaps-leaflet.js" \
  "https://cdn.jsdelivr.net/npm/protomaps-leaflet@${PROTOMAPS_LEAFLET_VERSION}/dist/protomaps-leaflet.js"
grep -q 'protomapsL' "$WORK/protomaps-leaflet.js" || fail "protomaps-leaflet.js did not look right, so it was not installed."
mv -f "$WORK/leaflet.js" "$WORK/leaflet.css" "$WORK/protomaps-leaflet.js" "$LIB_DIR/"
say "  Libraries are in $LIB_DIR"

# ── 2. The extract tool (one program, nothing else installed) ────────
case "$(uname -m)" in
  aarch64|arm64) ARCH=arm64 ;;
  x86_64|amd64)  ARCH=x86_64 ;;
  *) fail "this Pi reports '$(uname -m)'. The map tool comes for 64-bit Pi OS (arm64) or x86_64 only. A 32-bit Pi OS needs reinstalling as 64-bit first." ;;
esac
say "Downloading the map extract tool for $ARCH..."
curl -fsSL --retry 3 -o "$WORK/pmtiles.tar.gz" \
  "https://github.com/protomaps/go-pmtiles/releases/download/v${PMTILES_VERSION}/go-pmtiles_${PMTILES_VERSION}_Linux_${ARCH}.tar.gz"
tar -xzf "$WORK/pmtiles.tar.gz" -C "$WORK" pmtiles
PMTILES="$WORK/pmtiles"

# ── 3. Missouri, cut from the newest planet build ────────────────────
# Builds are named by date and are not made every day, so look back two weeks.
SOURCE=""
for back in $(seq 0 14); do
  day="$(date -u -d "-$back day" +%Y%m%d)"
  url="https://build.protomaps.com/${day}.pmtiles"
  if curl -fsI --retry 2 "$url" >/dev/null 2>&1; then SOURCE="$url"; break; fi
done
[ -n "$SOURCE" ] || fail "could not find a recent map build at build.protomaps.com. Try again later."

say "Cutting Missouri out of $SOURCE"
say "  This reads only the Missouri part. Expect a few hundred MB and some minutes on home Wi-Fi."
"$PMTILES" extract "$SOURCE" "$WORK/missouri.pmtiles" --bbox="$BBOX" --download-threads=4
[ -s "$WORK/missouri.pmtiles" ] || fail "the Missouri file came out empty."
"$PMTILES" verify "$WORK/missouri.pmtiles" >/dev/null 2>&1 || fail "the Missouri file did not pass its own check."

mv -f "$WORK/missouri.pmtiles" "$MAP_DIR/missouri.pmtiles"
size_mb=$(( $(stat -c %s "$MAP_DIR/missouri.pmtiles") / 1048576 ))
say ""
say "Done. Map file: $MAP_DIR/missouri.pmtiles (${size_mb} MB, from ${SOURCE##*/})."
say "If Archer runs as the 'archer' user, give it the folder:"
say "    sudo chown -R archer:archer \"$MAP_DIR\""
say "Then open More > Map on Archer. No restart is needed."
