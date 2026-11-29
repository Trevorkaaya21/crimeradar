#!/bin/sh
# Downloads the Seattle OpenStreetMap extract (BBBike, about 70 MB, updated weekly) for local routing.
# Data (c) OpenStreetMap contributors, ODbL. Saved under data/ (git-ignored).
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$ROOT/data/routing"
mkdir -p "$OUT/osm" "$OUT/osrm-foot" "$OUT/osrm-bike" "$OUT/valhalla"
URL="${SEATTLE_PBF_URL:-https://download.bbbike.org/osm/bbbike/Seattle/Seattle.osm.pbf}"
if [ ! -f "$OUT/osm/seattle.osm.pbf" ] || [ "${1:-}" = "--refresh" ]; then
  curl -fSL -o "$OUT/osm/seattle.osm.pbf.part" "$URL"
  mv "$OUT/osm/seattle.osm.pbf.part" "$OUT/osm/seattle.osm.pbf"
fi
# Valhalla builds from any .pbf in its folder.
cp "$OUT/osm/seattle.osm.pbf" "$OUT/valhalla/seattle.osm.pbf"
ls -l "$OUT/osm/seattle.osm.pbf"
