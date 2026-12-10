#!/usr/bin/env bash
# Check that PostgreSQL (5432) is not reachable from the internet (#355). Run from a machine OUTSIDE the cloud network.
# Usage: deploy/db/check-exposure.sh <public-ip-or-host> [...]   (pass every public IP of the deployment: node EIP, bastion, ...)
# Exit 0 when 5432 is closed on all of them, 1 otherwise. 80/443 are reported for context only.
set -uo pipefail
[[ $# -gt 0 ]] || { echo "사용: $0 <공인 IP 또는 호스트> [...]" >&2; exit 2; }
bad=0
probe() { timeout 5 bash -c "exec 3<>/dev/tcp/$1/$2" 2>/dev/null; }
for h in "$@"; do
  if probe "$h" 5432; then echo "FAIL $h:5432 열림"; bad=1; else echo "ok   $h:5432 닫힘"; fi
  for p in 80 443; do probe "$h" "$p" && echo "     $h:$p 열림(참고)"; done
done
exit $bad
