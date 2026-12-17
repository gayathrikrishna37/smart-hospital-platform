#!/usr/bin/env bash
# Deploy the Smart Hospital Platform to Azure Container Apps.
# Prereqs: az login; az extension add -n containerapp; resources from README "Azure resources" (RG, ACR, Key Vault,
# Container Apps environment, App Insights, Storage, Foundry; Service Bus / AI Search / Postgres optional).
# Usage: cp infra/deploy.env.example infra/deploy.env && edit && bash infra/deploy.sh
set -euo pipefail
export PYTHONIOENCODING=utf-8 PYTHONUTF8=1 MSYS_NO_PATHCONV=1  # Windows Git Bash: az log streaming + /subscriptions paths
cd "$(dirname "$0")/.."
source infra/deploy.env

: "${RG:?}" "${LOCATION:?}" "${ACR:?}" "${ACA_ENV:?}" "${KV:?}"
TAG=${TAG:-$(date +%Y%m%d%H%M%S)}
# login server may carry a hash suffix when a domain-name-label scope is used, so read it instead of assuming <name>.azurecr.io
LOGIN=$(az acr show -n "$ACR" --query loginServer -o tsv)
az acr update -n "$ACR" --admin-enabled true -o none
IMAGE="$LOGIN/smart-hospital:$TAG"
PREFIX=${APP_PREFIX:-$ACR}   # app names <prefix>-<service>; must be unique in the resource group
ENV_ID=$(az containerapp env show -g "$RG" -n "$ACA_ENV" --query id -o tsv)
SERVICES=(broker identity patient doctor_staff appointment emr lab pharmacy billing bed_ward notification agents gateway)

if [ "${SKIP_BUILD:-0}" = 1 ]; then echo "==> Reusing image $IMAGE"; else
  echo "==> Build image in ACR ($IMAGE)"
  az acr build -r "$ACR" -t "smart-hospital:$TAG" -t "smart-hospital:latest" . --only-show-errors
fi

echo "==> Read secrets from Key Vault $KV (never stored in Git)"
kv() { az keyvault secret show --vault-name "$KV" -n "$1" --query value -o tsv 2>/dev/null || true; }
JWT_SECRET=$(kv jwt-secret); HMAC=$(kv patient-ref-hmac-key)
if [ -z "$JWT_SECRET" ]; then JWT_SECRET=$(openssl rand -hex 32); az keyvault secret set --vault-name "$KV" -n jwt-secret --value "$JWT_SECRET" -o none; fi
if [ -z "$HMAC" ]; then HMAC=$(openssl rand -hex 32); az keyvault secret set --vault-name "$KV" -n patient-ref-hmac-key --value "$HMAC" -o none; fi
AOAI_KEY=$(kv aoai-api-key); APPI=$(kv appinsights-connection-string); STORAGE=$(kv storage-connection-string)
SB=$(kv servicebus-connection-string); SEARCH_KEY=$(kv search-api-key); PG_PASS=$(kv postgres-password)

ACR_USER=$(az acr credential show -n "$ACR" --query username -o tsv)
ACR_PASS=$(az acr credential show -n "$ACR" --query 'passwords[0].value' -o tsv)

if [ -n "$SB" ]; then
  echo "==> Service Bus topic + one subscription per consumer, filtered by event_type"
  NS=$(echo "$SB" | sed -E 's#.*sb://([^.]+)\..*#\1#')
  az servicebus topic create -g "$RG" --namespace-name "$NS" -n "${SERVICEBUS_TOPIC:-hospital-events}" -o none 2>/dev/null || true
  python - <<'PY' > /tmp/subs.txt
import sys; sys.path.insert(0, ".")
from common.catalog import all_subscriptions
for sub, events in all_subscriptions().items():
    print(sub, "event_type IN (" + ",".join(f"'{e}'" for e in events) + ")")
PY
  while read -r SUB FILTER; do
    az servicebus topic subscription create -g "$RG" --namespace-name "$NS" --topic-name "${SERVICEBUS_TOPIC:-hospital-events}" -n "$SUB" \
      --max-delivery-count "${MAX_DELIVERY_COUNT:-5}" --enable-dead-lettering-on-message-expiration true -o none 2>/dev/null || true
    az servicebus topic subscription rule delete -g "$RG" --namespace-name "$NS" --topic-name "${SERVICEBUS_TOPIC:-hospital-events}" --subscription-name "$SUB" -n '$Default' -o none 2>/dev/null || true
    az servicebus topic subscription rule create -g "$RG" --namespace-name "$NS" --topic-name "${SERVICEBUS_TOPIC:-hospital-events}" --subscription-name "$SUB" \
      -n by-event-type --filter-sql-expression "$FILTER" -o none 2>/dev/null || true
    echo "   $SUB: $FILTER"
  done < /tmp/subs.txt
fi

SVC_URLS=""
for s in "${SERVICES[@]}"; do SVC_URLS+=" SVC_${s^^}_URL=http://$PREFIX-${s//_/-}"; done

for s in "${SERVICES[@]}"; do
  app="$PREFIX-${s//_/-}"
  ingress=internal; [ "$s" = gateway ] && ingress=external
  # SQLite state is per replica, so keep 1 replica unless Postgres is configured.
  min=1; max=1
  SECRETS="jwt-secret=$JWT_SECRET patient-ref-key=$HMAC"
  ENVV="SERVICE=$s OTEL_SERVICE_NAME=${s//_/-}-service PORT=8000 BROKER_URL=http://$PREFIX-broker JWT_SECRET=secretref:jwt-secret PATIENT_REF_HMAC_KEY=secretref:patient-ref-key$SVC_URLS"
  [ -n "$APPI" ] && SECRETS+=" appi=$APPI" && ENVV+=" APPLICATIONINSIGHTS_CONNECTION_STRING=secretref:appi"
  [ -n "$SB" ] && [ "$s" != broker ] && SECRETS+=" sb=$SB" && ENVV+=" SERVICEBUS_CONNECTION_STRING=secretref:sb SERVICEBUS_TOPIC=${SERVICEBUS_TOPIC:-hospital-events}"
  if [ -n "$PG_PASS" ] && [ -n "${PG_SERVER:-}" ] && [ "$s" != broker ] && [ "$s" != gateway ]; then
    az postgres flexible-server db create -g "$RG" -s "$PG_SERVER" -d "sh_$s" -o none 2>/dev/null || true
    SECRETS+=" db=postgresql+psycopg://${PG_USER:-shadmin}:$PG_PASS@$PG_SERVER.postgres.database.azure.com:5432/sh_$s?sslmode=require"
    ENVV+=" DATABASE_URL=secretref:db"; max=3
  fi
  case $s in
    gateway) max=3 ;;
    agents) [ -n "$AOAI_KEY" ] && SECRETS+=" aoai=$AOAI_KEY" && ENVV+=" AOAI_API_KEY=secretref:aoai AOAI_ENDPOINT=${AOAI_ENDPOINT} CHAT_DEPLOYMENT=${CHAT_DEPLOYMENT:-chat} EMBED_DEPLOYMENT=${EMBED_DEPLOYMENT:-embed}"
            [ -n "$SEARCH_KEY" ] && SECRETS+=" search=$SEARCH_KEY" && ENVV+=" SEARCH_API_KEY=secretref:search SEARCH_ENDPOINT=${SEARCH_ENDPOINT} SEARCH_INDEX=${SEARCH_INDEX:-hospital-kb}" ;;
    billing) [ -n "$STORAGE" ] && SECRETS+=" storage=$STORAGE" && ENVV+=" AZURE_STORAGE_CONNECTION_STRING=secretref:storage" ;;
  esac
  echo "==> $app (ingress=$ingress, replicas $min-$max)"
  EXISTING_ENV=$(az containerapp show -g "$RG" -n "$app" --query properties.environmentId -o tsv 2>/dev/null || true)
  if [ -n "$EXISTING_ENV" ] && [ "${EXISTING_ENV,,}" != "${ENV_ID,,}" ]; then
    echo "!! $app exists in another environment ($EXISTING_ENV) - not ours, refusing to touch it. Set APP_PREFIX." >&2; exit 1
  fi
  if [ -n "$EXISTING_ENV" ]; then
    az containerapp secret set -g "$RG" -n "$app" --secrets $SECRETS -o none
    az containerapp registry set -g "$RG" -n "$app" --server "$LOGIN" --username "$ACR_USER" --password "$ACR_PASS" -o none
    az containerapp update -g "$RG" -n "$app" --image "$IMAGE" --set-env-vars $ENVV --min-replicas $min --max-replicas $max -o none
  else
    az containerapp create -g "$RG" -n "$app" --environment "$ACA_ENV" --image "$IMAGE" \
      --registry-server "$LOGIN" --registry-username "$ACR_USER" --registry-password "$ACR_PASS" \
      --target-port 8000 --ingress "$ingress" --cpu 0.5 --memory 1.0Gi --min-replicas $min --max-replicas $max \
      --scale-rule-name http --scale-rule-type http --scale-rule-http-concurrency 50 \
      --secrets $SECRETS --env-vars $ENVV -o none
  fi
done

URL=$(az containerapp show -g "$RG" -n "$PREFIX-gateway" --query properties.configuration.ingress.fqdn -o tsv)
echo "==> Done. Open https://$URL"
