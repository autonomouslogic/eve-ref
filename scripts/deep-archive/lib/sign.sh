# Shared code for the signing steps. Source this file, then call:
#
#     sign_step <previous step> <file name>
#
# It follows the same rules as Workflow in lib/workflow.py for settings, the lock, logs and completion files. It signs
# the file in SCRATCH_DIR with minisign in Docker, and verifies the signature with the public key in this checkout. The
# container has no network. The passphrase is always typed in, and never stored in a setting.

set -euo pipefail

LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELF_DIR="$(dirname "$LIB_DIR")"
STEP_NAME="$(basename "$0" .sh)"
PUBLIC_KEY="$SELF_DIR/../../ui/public/.well-known/minisign.pub"
# Pinned by digest, because the container gets the private key and its passphrase. lib/workflow.py must use the same
# one.
MINISIGN_IMAGE="jedisct1/minisign@sha256:ee60186c5d05e342e66cbc81133aa744d026752d909d8ea021a15c4d16b1193b"

die() {
  echo "🔴 $1" >&2
  exit 1
}

# Runs Python code after load_env, so that every step reads torrents.env in the same way.
with_settings() {
  python3 -I -c "import os, sys; sys.path.insert(0, sys.argv[1]); import workflow; workflow.load_env(); $1" "$LIB_DIR"
}

load_settings() {
  # begin_step shows this after the log starts.
  SETTINGS_NOTE="$(with_settings 'workflow.print_env_overrides()')"
  SCRATCH_DIR="$(with_settings 'print(os.environ.get("SCRATCH_DIR", ""))')"
  MINISIGN_KEY_PATH="$(with_settings 'print(os.environ.get("MINISIGN_KEY_PATH", ""))')"
  [[ -n "$SCRATCH_DIR" ]] || die "SCRATCH_DIR is not set (environment or torrents.env)"
  [[ -n "$MINISIGN_KEY_PATH" ]] || die "MINISIGN_KEY_PATH is not set (environment or torrents.env): path to the minisign private key"
  [[ -d "$SCRATCH_DIR" ]] || die "SCRATCH_DIR does not exist: $SCRATCH_DIR"
  [[ -f "$MINISIGN_KEY_PATH" ]] || die "MINISIGN_KEY_PATH does not exist: $MINISIGN_KEY_PATH"
  SCRATCH_DIR="$(cd "$SCRATCH_DIR" && pwd -P)"
}

read_torrent_id() {
  python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["torrent_id"])' "$SCRATCH_DIR/01-find.done"
}

# Does the same checks as Workflow.begin.
begin_step() {
  local previous="$1"
  mkdir -p "$SCRATCH_DIR/log"
  exec 9>"$SCRATCH_DIR/log/.lock"
  flock -n 9 || die "Another step is running in this SCRATCH_DIR ($SCRATCH_DIR/log/.lock is locked)"
  DONE_FILE="$SCRATCH_DIR/$STEP_NAME.done"
  [[ ! -f "$DONE_FILE" ]] || die "$STEP_NAME already completed, refusing to rerun. To redo it on purpose, delete $DONE_FILE and every later step's by hand"
  [[ -f "$SCRATCH_DIR/$previous.done" ]] || die "Earlier step $previous has not completed yet ($SCRATCH_DIR/$previous.done missing)"
  TORRENT_ID="$(read_torrent_id)"
  # minisign asks for the passphrase on fds 3 and 4, so the prompt doesn't go to the log.
  exec 3>&1 4>&2
  exec > >(tee -a "$SCRATCH_DIR/log/$STEP_NAME-$(date -u +%Y%m%dT%H%M%SZ).log") 2>&1
  echo "🚀 $STEP_NAME: $TORRENT_ID"
  [[ -z "$SETTINGS_NOTE" ]] || echo "$SETTINGS_NOTE"
}

# Writes the same format as Workflow.complete.
complete_step() {
  local name="$1" sig_name="$2" tmp="$DONE_FILE.tmp"
  cat >"$tmp" <<EOF
{
  "completed_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "step": "${STEP_NAME#[0-9][0-9]-}",
  "summary": {
    "signature": "$sig_name",
    "signed": "$name"
  },
  "torrent_id": "$TORRENT_ID"
}
EOF
  mv "$tmp" "$DONE_FILE"
}

sign_step() {
  local previous="$1" name_template="$2" name sig_name file sig_file key_file
  load_settings
  begin_step "$previous"
  name="${name_template//<ID>/$TORRENT_ID}"
  sig_name="$name.minisig"
  file="$SCRATCH_DIR/$name"
  sig_file="$SCRATCH_DIR/$sig_name"
  key_file="$(cd "$(dirname "$MINISIGN_KEY_PATH")" && pwd)/$(basename "$MINISIGN_KEY_PATH")"

  [[ -f "$file" ]] || die "Not found: $file (from $previous)"
  [[ ! -f "$sig_file" ]] || die "Already signed: $sig_file (delete it by hand to redo)"
  [[ -f "$PUBLIC_KEY" ]] || die "Public key not found: $PUBLIC_KEY"

  echo "🔵 Signing"
  echo "$file"
  docker run -it --rm --network none -u "$(id -u):$(id -g)" \
    -v "$SCRATCH_DIR:/data" -v "$key_file:/key/minisign.key:ro" \
    "$MINISIGN_IMAGE" -S -s /key/minisign.key -m "/data/$name" -x "/data/$sig_name" >&3 2>&4
  [[ -f "$sig_file" ]] || die "minisign didn't write $sig_file"
  echo "Written: $sig_file"

  echo "🔵 Verifying against $PUBLIC_KEY"
  docker run --rm --network none \
    -v "$SCRATCH_DIR:/data:ro" -v "$(cd "$(dirname "$PUBLIC_KEY")" && pwd):/pub:ro" \
    "$MINISIGN_IMAGE" -V -p "/pub/$(basename "$PUBLIC_KEY")" -m "/data/$name" -x "/data/$sig_name"

  complete_step "$name" "$sig_name"
  echo "✅ $STEP_NAME OK for $TORRENT_ID"
}
