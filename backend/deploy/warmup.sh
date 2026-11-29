#!/usr/bin/env bash
# Wake the free servers and check every demo feature before going on stage (about 1-2 minutes).
#
#   backend/deploy/warmup.sh [api-url] [demo-ui-url]
#
# Free Render services sleep after 15 minutes without visitors and take about a minute to wake.
# Run this 5 minutes before a demo, then keep a browser tab open on the demo UI.
set -uo pipefail
API="${1:-https://crimeradar-0dvf.onrender.com}"
UI="${2:-}"
pass=0; fail=0

check() {  # name, curl args...
  local name="$1"; shift
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 60 "$@")
  if [[ "$code" == 2* ]]; then printf '  ok    %s\n' "$name"; pass=$((pass+1))
  else printf '  FAIL  %s (HTTP %s)\n' "$name" "$code"; fail=$((fail+1)); fi
}

printf 'Waking %s ' "$API"
for i in $(seq 1 24); do
  if curl -s -m 10 "$API/api/health" | grep -q '"crimeData":true'; then echo " awake"; break; fi
  printf '.'; sleep 5
  [[ $i == 24 ]] && { echo " still asleep after 2 minutes"; exit 1; }
done

J='content-type: application/json'
check "risk meta"           "$API/api/risk/meta"
check "heatmap (walk, 9pm)" "$API/api/risk/heatmap?lens=walk&dayType=weekend&hour=21&minLevel=elevated"
check "routes (Pike Place -> Capitol Hill)" -X POST -H "$J" "$API/api/routes" \
  -d '{"from":{"lat":47.6097,"lng":-122.3422},"to":{"lat":47.6192,"lng":-122.3202}}'
check "parking (Lumen Field)" -X POST -H "$J" "$API/api/parking" -d '{"near":{"lat":47.5952,"lng":-122.3316}}'
check "assistant"           -X POST -H "$J" "$API/api/assistant" -d '{"message":"How is Pioneer Square at night?"}'
check "alerts"              -X POST -H "$J" "$API/api/alerts/active" -d '{"lat":47.6062,"lng":-122.3321}'
check "safe places"         -X POST -H "$J" "$API/api/safe-places/nearest" -d '{"lat":47.6062,"lng":-122.3321,"hazard":"earthquake"}'
check "outlook"             -X POST -H "$J" "$API/api/outlook" -d '{"lat":47.58,"lng":-122.33}'
check "simulator presets"   "$API/api/simulate/presets"
check "data freshness"      "$API/api/data/status"
if [[ -n "$UI" ]]; then check "demo UI" "$UI"; fi

echo; echo "$pass passed, $fail failed"
curl -s -m 20 "$API/api/data/status" | python3 -c "import json,sys; d=json.load(sys.stdin); print('Crime data as of', (d.get('dataAsOf') or '?')[:10])" 2>/dev/null
[[ $fail == 0 ]]
