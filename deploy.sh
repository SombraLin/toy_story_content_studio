#!/usr/bin/env bash
set -euo pipefail
umask 077
root_dir="$(cd "$(dirname "$0")" && pwd)"
ssh_target="${STUDIO_DEPLOY_TARGET:-root@182.92.117.29}"
[[ "$ssh_target" =~ ^[A-Za-z0-9_.-]+@[A-Za-z0-9_.:-]+$ ]] || exit 2
options=(-o ConnectTimeout=10)
if [[ -n "${STUDIO_SSH_CONTROL_PATH:-}" ]]; then options+=(-o "ControlPath=$STUDIO_SSH_CONTROL_PATH");fi
work_dir=$(mktemp -d /tmp/toy-studio-deploy.XXXXXX)
trap 'rm -rf "$work_dir"' EXIT
python3 "$root_dir/scripts/package.py" "$work_dir/release.tar.gz"
remote_dir=$(ssh "${options[@]}" "$ssh_target" 'mktemp -d /tmp/toy-studio-install.XXXXXX')
[[ "$remote_dir" =~ ^/tmp/toy-studio-install\.[A-Za-z0-9]+$ ]] || exit 2
python3 - "$root_dir/../volc_audio_generator/config.json" "$work_dir/volc.json" <<'PYCFG'
import json,sys,os
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text());allowed={k:p[k] for k in ['api_key','endpoint','default_model','request_timeout'] if k in p}
if not allowed.get('api_key'):raise ValueError('Volc API key is missing from the authorized project')
Path(sys.argv[2]).write_text(json.dumps(allowed));os.chmod(sys.argv[2],0o600)
PYCFG
scp "${options[@]}" "$work_dir/volc.json" "$ssh_target:$remote_dir/volc.json" >/dev/null
scp "${options[@]}" "$work_dir/release.tar.gz" "$root_dir/.access-code" "$root_dir/scripts/install_remote.py" "$ssh_target:$remote_dir/" >/dev/null
ssh "${options[@]}" "$ssh_target" "python3 '$remote_dir/install_remote.py' '$remote_dir/release.tar.gz' '$remote_dir/.access-code' '$remote_dir/volc.json'"
ssh "${options[@]}" "$ssh_target" "rm -rf '$remote_dir'"
