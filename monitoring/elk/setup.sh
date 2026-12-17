#!/bin/sh
# Sets the kibana_system password and imports Kibana saved objects (data view, saved searches, dashboard).
set -e
ES=http://elasticsearch:9200; KB=http://kibana:5601
until curl -s -u "elastic:$ELASTIC_PASSWORD" "$ES/_cluster/health" | grep -q status; do sleep 3; done
curl -s -u "elastic:$ELASTIC_PASSWORD" -H 'content-type: application/json' \
  -X POST "$ES/_security/user/kibana_system/_password" -d "{\"password\":\"$KIBANA_SYSTEM_PASSWORD\"}" >/dev/null
echo "kibana_system password set"
until curl -s -u "elastic:$ELASTIC_PASSWORD" "$KB/api/status" | grep -q '"level":"available"'; do sleep 5; done
curl -s -u "elastic:$ELASTIC_PASSWORD" -H 'kbn-xsrf: true' -X POST "$KB/api/saved_objects/_import?overwrite=true" \
  -F file=@/elk/kibana-objects.ndjson | head -c 300; echo
echo "Kibana objects imported"
