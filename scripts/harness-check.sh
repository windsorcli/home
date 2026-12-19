#!/usr/bin/env bash
# Runs the harness checks in the current Windsor context and prints their log.
# It makes a Job from the suspended CronJob harness-check, waits for it, and exits non-zero on a failure.
# Run it with the kubeconfig of the context, for example: windsor exec -- scripts/harness-check.sh

set -euo pipefail

NAMESPACE=harness
LIMIT="${HARNESS_CHECK_TIMEOUT:-300}"
job="harness-check-$(date +%s)"

kubectl -n "$NAMESPACE" create job "$job" --from=cronjob/harness-check >/dev/null
trap 'kubectl -n "$NAMESPACE" delete job "$job" --ignore-not-found >/dev/null' EXIT

result=""
for _ in $(seq 1 "$((LIMIT / 2))"); do
  succeeded=$(kubectl -n "$NAMESPACE" get "job/$job" -o jsonpath='{.status.succeeded}')
  failed=$(kubectl -n "$NAMESPACE" get "job/$job" -o jsonpath='{.status.failed}')
  if [ "${succeeded:-0}" -ge 1 ]; then
    result=ok
    break
  fi
  if [ "${failed:-0}" -ge 1 ]; then
    result=failed
    break
  fi
  sleep 2
done

kubectl -n "$NAMESPACE" logs "job/$job" --all-containers || true
if [ "$result" != ok ]; then
  echo "error: the job $job did not succeed (${result:-timeout})" >&2
  exit 1
fi
