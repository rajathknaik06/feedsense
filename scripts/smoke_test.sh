#!/usr/bin/env bash
# Smoke test of a running service:  scripts/smoke_test.sh [base_url] [api_key]
set -euo pipefail
BASE="${1:-http://localhost:8000}"; KEY="${2:-}"
for i in $(seq 1 60); do curl -fsS "$BASE/ready" >/dev/null 2>&1 && break; sleep 2; [ "$i" = 60 ] && { echo "service never became ready"; exit 1; }; done
curl -fsS "$BASE/api/meta" | python3 -c "import sys,json; m=json.load(sys.stdin); print('model', m['model_version'])"
SAMPLE=$(curl -fsS "$BASE/api/demo/sample?feed_type=cattle_feed&adulterant=urea&seed=1")
echo "$SAMPLE" | python3 -c "import sys,json; s=json.load(sys.stdin); print(json.dumps({'feed_type':'cattle_feed','spectrum':s['spectrum'],'lang':'en'}))" > /tmp/fs_req.json
curl -fsS -X POST -H 'Content-Type: application/json' -d @/tmp/fs_req.json "$BASE/api/analyze" | python3 -c "import sys,json; r=json.load(sys.stdin); print('overall:', r['overall']); assert r['advisories']"
curl -fsS "$BASE/data/models.json" -o /dev/null && curl -fsS "$BASE/" | grep -q FeedSense && echo "web app served"
H=(); [ -n "$KEY" ] && H=(-H "X-API-Key: $KEY")
curl -fsS "${H[@]}" "$BASE/api/dashboard/summary" >/dev/null && echo "dashboard api ok"
echo "SMOKE TEST PASSED"
