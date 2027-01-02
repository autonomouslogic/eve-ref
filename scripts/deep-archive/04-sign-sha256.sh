#!/usr/bin/env bash
# Step 04 of the torrent workflow: signs SCRATCH_DIR/<ID>.sha256 with minisign and verifies the signature. It asks for
# the passphrase of the key. The signature goes into the torrent and isn't published separately.

# shellcheck source=lib/sign.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/sign.sh"

sign_step 03-load "<ID>.sha256"
