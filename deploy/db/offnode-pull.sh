#!/usr/bin/env bash
# Copy the newest pg_dump files from the in-cluster backup PVC to this machine (#355).
# The CronJob keeps dumps on the K3s node's local-path PVC, so losing the node loses them. This copies them outside the cloud.
# Read-only: the helper pod mounts the PVC read-only and is deleted at the end. Dump contents are never printed.
#
# env: KUBECONFIG (required), ARG_NAMESPACE (default arg-data), ARG_OFFNODE_DIR (default ./.arg/offnode-backup),
#      ARG_OFFNODE_KEEP (local copies to keep, default 14), ARG_OFFNODE_COUNT (newest dumps to fetch, default 3)
set -euo pipefail
: "${KUBECONFIG:?KUBECONFIG 필요}"
NS="${ARG_NAMESPACE:-arg-data}"; DIR="${ARG_OFFNODE_DIR:-./.arg/offnode-backup}"
KEEP="${ARG_OFFNODE_KEEP:-14}"; COUNT="${ARG_OFFNODE_COUNT:-3}"; POD="arg-offnode-reader-$$"
umask 077; mkdir -p "$DIR"
cleanup() { kubectl -n "$NS" delete pod "$POD" --ignore-not-found --wait=false >/dev/null 2>&1 || true; }
trap cleanup EXIT

kubectl -n "$NS" apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata: {name: $POD, labels: {app.kubernetes.io/name: arg-offnode-reader}}
spec:
  restartPolicy: Never
  securityContext: {runAsNonRoot: true, runAsUser: 999, fsGroup: 999, seccompProfile: {type: RuntimeDefault}}
  containers:
  - name: r
    image: postgres:17
    imagePullPolicy: IfNotPresent
    command: ["sleep", "600"]
    securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
    resources: {requests: {cpu: 10m, memory: 32Mi}, limits: {cpu: 200m, memory: 128Mi}}
    volumeMounts: [{name: b, mountPath: /backup, readOnly: true}]
  volumes: [{name: b, persistentVolumeClaim: {claimName: arg-db-backup, readOnly: true}}]
EOF
kubectl -n "$NS" wait --for=condition=Ready "pod/$POD" --timeout=120s >/dev/null

for f in $(kubectl -n "$NS" exec "$POD" -- sh -c "ls -1 /backup/*.dump 2>/dev/null | sort | tail -n $COUNT"); do
  name="$(basename "$f")"
  if [[ -s "$DIR/$name" ]]; then echo "있음: $name"; continue; fi
  kubectl -n "$NS" exec "$POD" -- cat "$f" > "$DIR/$name.part"
  remote="$(kubectl -n "$NS" exec "$POD" -- sha256sum "$f" | cut -d' ' -f1)"
  local_sum="$( (sha256sum "$DIR/$name.part" 2>/dev/null || shasum -a 256 "$DIR/$name.part") | cut -d' ' -f1)"
  if [[ "$remote" != "$local_sum" ]]; then rm -f "$DIR/$name.part"; echo "ERROR: $name 체크섬 불일치" >&2; exit 1; fi
  mv "$DIR/$name.part" "$DIR/$name"; echo "복사: $name sha256=${remote:0:16}…"
done
# keep the newest $KEEP local copies
total="$(ls -1 "$DIR"/*.dump 2>/dev/null | wc -l | tr -d ' ')"
if (( total > KEEP )); then ls -1 "$DIR"/*.dump | sort | head -n "$((total - KEEP))" | while read -r old; do rm -f "$old"; done; fi
echo "OK: $(ls -1 "$DIR"/*.dump 2>/dev/null | wc -l | tr -d ' ')개 보관 ($DIR)"
