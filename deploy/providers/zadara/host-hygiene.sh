#!/usr/bin/env bash
# Keep small Ubuntu VM root disks (K3s node, DB VM, bastion) from filling up.
# Background: root disk 100% -> kubelet DiskPressure -> every pod evicted (2026-10-31, 12 days;
# 2026-11-13, 47 hours). Causes were apt lists/cache, kernel headers pulled by unattended-upgrades,
# and snap revisions. See docs/cloud/zadara.md "함정 4".
#
# Idempotent. Run as root on each VM:  sudo bash host-hygiene.sh
# Output protocol: HOST_HYGIENE_OK (exit 0) / HOST_HYGIENE_ERROR: <msg> (exit 1)
#
# Env (optional):
#   MIN_ROOT_GIB      root size below which kernel auto-updates stay blocked (default 8)
#   WARN_ROOT_PCT     fail if root usage stays above this after cleanup (default 80)
set -Eeuo pipefail
# Any unexpected failure still prints the protocol line.
trap 'echo "HOST_HYGIENE_ERROR: line $LINENO: $BASH_COMMAND"' ERR

MIN_ROOT_GIB="${MIN_ROOT_GIB:-8}"
WARN_ROOT_PCT="${WARN_ROOT_PCT:-80}"
KERNEL_BLOCK=/etc/apt/apt.conf.d/52arg-no-kernel-autoupdate
# Never let needrestart bounce k3s/postgres from this script; list only.
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
# Wait for a running unattended-upgrades instead of failing on the dpkg lock.
APT=(apt-get -y -q -o DPkg::Lock::Timeout=300)

fail() { echo "HOST_HYGIENE_ERROR: $*"; exit 1; }
# The whole body runs in main() with stdin from /dev/null: when this file is piped via
# `ssh host 'sudo bash -s' < host-hygiene.sh`, bash has read all of main() before it runs,
# so apt/dpkg/snap cannot swallow the rest of the script.
main() {
  [[ $EUID -eq 0 ]] || fail "run as root"
  grep -qi ubuntu /etc/os-release || fail "Ubuntu only"

  # 1. Grow root partition/filesystem if the volume was enlarged (no-op otherwise).
  root_src="$(findmnt -no SOURCE /)"
  root_disk="/dev/$(lsblk -no PKNAME "$root_src")"
  root_part="${root_src##*[!0-9]}"
  if command -v growpart >/dev/null && growpart --dry-run "$root_disk" "$root_part" >/dev/null 2>&1; then
    growpart "$root_disk" "$root_part" >/dev/null
    resize2fs "$root_src" >/dev/null 2>&1 || fail "resize2fs $root_src"
    echo "grew $root_src"
  fi
  root_gib=$(( $(df --output=size -B1G / | tail -1) ))

  # 2. Bound journald.
  mkdir -p /etc/systemd/journald.conf.d
  if ! grep -qs '^SystemMaxUse=' /etc/systemd/journald.conf.d/*.conf; then
    printf '[Journal]\nSystemMaxUse=50M\n' > /etc/systemd/journald.conf.d/arg-size.conf
    systemctl restart systemd-journald
  fi

  # 3. apt: clean downloaded packages and remove superseded kernels automatically.
  cat > /etc/apt/apt.conf.d/51arg-disk-hygiene <<'EOF'
APT::Periodic::AutocleanInterval "1";
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
Unattended-Upgrade::Remove-New-Unused-Dependencies "true";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
EOF

  # 4. Kernel headers are only needed for DKMS modules. Without DKMS, track kernel images only
  #    (linux-virtual pulls ~140 MiB of headers per kernel version).
  #    Hosts without internet egress (e.g. a locked-down bastion) skip the steps that download.
  # No pipe here: with pipefail, `dpkg-query | grep -q` can report false via SIGPIPE.
  installed() { [[ "$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null)" == "install ok installed" ]]; }
  online=0
  # apt-get update exits 0 even when every fetch fails, so look at its output too.
  if upd="$(timeout 120 apt-get update -q -o Acquire::Retries=0 2>&1)" \
     && ! grep -qE '^(Err:|W: Failed|E: )' <<<"$upd"; then
    online=1
  fi
  (( online )) || echo "no apt egress: skipping package installs"
  if ! installed dkms; then
    if installed linux-virtual; then
      if (( online )) && ! installed linux-image-virtual; then "${APT[@]}" install linux-image-virtual >/dev/null; fi
      installed linux-image-virtual && apt-mark manual linux-image-virtual >/dev/null
      metas=()
      for p in linux-virtual linux-headers-virtual linux-headers-generic; do installed "$p" && metas+=("$p"); done
      "${APT[@]}" purge "${metas[@]}" >/dev/null
    fi
    mapfile -t hdrs < <(dpkg-query -W -f='${Status} ${Package}\n' 'linux-headers-*' 2>/dev/null \
                        | awk '/install ok installed/{print $NF}')
    if (( ${#hdrs[@]} )); then
      "${APT[@]}" purge "${hdrs[@]}" >/dev/null
      echo "purged ${#hdrs[@]} header packages"
    fi
  fi

  # 5. Kernel auto-updates: allowed only when root is large enough to hold two kernels.
  if (( root_gib >= MIN_ROOT_GIB )); then
    rm -f "$KERNEL_BLOCK"
    if (( online )) && ! installed linux-image-virtual; then "${APT[@]}" install linux-image-virtual >/dev/null; fi
  else
    echo 'Unattended-Upgrade::Package-Blacklist { "linux-"; };' > "$KERNEL_BLOCK"
    echo "root ${root_gib}G < ${MIN_ROOT_GIB}G: kernel auto-updates blocked, enlarge the root volume"
  fi

  # 6. snap: drop LXD if it has no instances (check the snap first; calling `lxc` on a host
  #    without the snap triggers lxd-installer), keep at most 2 revisions.
  if command -v snap >/dev/null; then
    if snap list lxd >/dev/null 2>&1; then
      # Fail closed: if lxc cannot answer, keep lxd (removal is irreversible).
      if inst="$(lxc list --format csv 2>/dev/null)" && [[ -z "$inst" ]]; then
        snap remove --purge lxd >/dev/null && echo "removed unused lxd snap"
      fi
    fi
    snap set system refresh.retain=2
  fi

  # 7. Clean and report.
  "${APT[@]}" autoremove --purge >/dev/null
  apt-get clean
  journalctl --vacuum-size=50M >/dev/null 2>&1 || true
  pct=$(df --output=pcent / | tail -1 | tr -dc '0-9')
  echo "root: ${root_gib}G, ${pct}% used"
  (( pct <= WARN_ROOT_PCT )) || fail "root ${pct}% > ${WARN_ROOT_PCT}% after cleanup"
  echo "HOST_HYGIENE_OK"
}

main "$@" </dev/null
