#!/usr/bin/env bash
# Step 06 of the torrent workflow: signs SCRATCH_DIR/<ID>.torrent with minisign and verifies the signature. It asks for
# the passphrase of the key. 09-publish uploads the signature, so that people can verify the .torrent before they use
# it.

# shellcheck source=lib/sign.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib/sign.sh"

sign_step 05-make-torrent "<ID>.torrent"
