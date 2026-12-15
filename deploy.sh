#!/usr/bin/env bash
set -euo pipefail
umask 077
root_dir="$(cd "$(dirname "$0")" && pwd)"
ssh_target="${STUDIO_DEPLOY_TARGET:-root@182.92.117.29}"
secrets_dir="${STUDIO_SECRETS_DIR:-$root_dir/.secrets}"
[[ "$ssh_target" =~ ^[A-Za-z0-9_.-]+@[A-Za-z0-9_.:-]+$ ]] || exit 2
options=(-o ConnectTimeout=10)
if [[ -n "${STUDIO_SSH_CONTROL_PATH:-}" ]]; then options+=(-o "ControlPath=$STUDIO_SSH_CONTROL_PATH"); fi

for req in qwen.json volc.json oss.json access-code; do
  if [[ ! -f "$secrets_dir/$req" ]]; then
    echo "Missing secret file: $secrets_dir/$req" >&2
    echo "See $root_dir/deploy/secrets.example/ for expected format." >&2
    exit 1
  fi
done

work_dir=$(mktemp -d /tmp/toy-studio-deploy.XXXXXX)
trap 'rm -rf "$work_dir"' EXIT
python3 "$root_dir/scripts/package.py" "$work_dir/release.tar.gz"
remote_dir=$(ssh "${options[@]}" "$ssh_target" 'mktemp -d /tmp/toy-studio-install.XXXXXX')
[[ "$remote_dir" =~ ^/tmp/toy-studio-install\.[A-Za-z0-9]+$ ]] || exit 2

# Upload clean deployment archive and installer
scp "${options[@]}" "$work_dir/release.tar.gz" "$root_dir/scripts/install_remote.py" "$ssh_target:$remote_dir/" >/dev/null
# Upload secrets separately (never inside release.tar.gz)
ssh "${options[@]}" "$ssh_target" "mkdir -m 700 -p '$remote_dir/secrets'"
scp "${options[@]}" "$secrets_dir/qwen.json" "$secrets_dir/volc.json" "$secrets_dir/oss.json" "$secrets_dir/access-code" "$ssh_target:$remote_dir/secrets/" >/dev/null

ssh "${options[@]}" "$ssh_target" "python3 '$remote_dir/install_remote.py' '$remote_dir/release.tar.gz' '$remote_dir/secrets/access-code' --secrets-dir '$remote_dir/secrets'"
ssh "${options[@]}" "$ssh_target" "rm -rf '$remote_dir'"
