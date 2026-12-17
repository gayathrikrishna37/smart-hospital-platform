#!/usr/bin/env bash
# Phase 15: deploy the six workbooks (section 7.6) and the query pack (section 7.10 + own queries).
# Prerequisite: an Application Insights resource (workspace-based) that the services send telemetry to
#   (APPLICATIONINSIGHTS_CONNECTION_STRING in .env).
# Usage: RG=Beulix APPINSIGHTS=<app-insights-name> bash infra/monitoring/deploy_monitoring.sh
set -euo pipefail
export MSYS_NO_PATHCONV=1 PYTHONIOENCODING=utf-8
: "${RG:?set RG}" "${APPINSIGHTS:?set APPINSIGHTS (Application Insights resource name)}"
cd "$(dirname "$0")"

python build_templates.py
AI_ID=$(az monitor app-insights component show -g "$RG" -a "$APPINSIGHTS" --query id -o tsv)

for f in workbooks/*.json; do
  echo "deploying $f"
  az deployment group create -g "$RG" -n "wb-$(basename "$f" .json)" --template-file "$f" \
     --parameters appInsightsResourceId="$AI_ID" -o none
done

echo "deploying querypack.json"
az deployment group create -g "$RG" -n qp-smart-hospital --template-file querypack.json \
   --parameters queryPackName="${QUERYPACK:-qp-smart-hospital}" -o none

echo "Done. Portal: Application Insights > Workbooks (6 'Smart Hospital - ...' workbooks);"
echo "Logs > Queries > Query packs > qp-smart-hospital."
