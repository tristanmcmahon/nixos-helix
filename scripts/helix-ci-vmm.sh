#!/usr/bin/env bash
# Helix CI job launcher (increment 2): the ExecStart of every
# helix-ci-<kind>-<recipe>@ template. services/helix-ci.nix substitutes the
# @...@ values at build time; nothing here comes from the candidate.
#
# The dispatcher binds exactly five job files into the unit (review H6):
#   /job/args        one line "<nonce> <sha> <tree>" (read-only)
#   /job/input.raw   the framed bundle (read-only)      -> vdb
#   /job/result.raw  64 MiB, dispatcher-created          -> vdc
#   /job/serial.log  marker port (ttyS0)
#   /job/console.log virtio console (hvc0)
# Every disk has an explicit raw image type and backing files off; a guest
# reset exits the VMM instead of re-opening the disks; there is no network,
# vsock or API socket (review H7, L6).
set -euo pipefail

recipe=@recipe@
image=@image@

if [[ ${HELIX_CI_PROBE:-0} == 1 ]]; then
  # The posture probe sibling: same unit properties, probe instead of VMM.
  exec @python@ -I @postureProbe@ @postureSpec@ /job/console.log
fi

read -r nonce sha tree extra < /job/args
if [[ -n ${extra:-} || ! $nonce =~ ^[0-9a-f]{32}$ || ! $sha =~ ^[0-9a-f]{40}$ || ! $tree =~ ^[0-9a-f]{40}$ ]]; then
  printf 'helix-ci-vmm: malformed /job/args\n' >&2
  exit 2
fi

read -r base_cmdline < "$image/cmdline"

exec @cloudHypervisor@ \
  --seccomp true \
  --kernel "$image/vmlinux" \
  --initramfs "$image/initrd" \
  --cmdline "$base_cmdline helix_ci.recipe=$recipe helix_ci.nonce=$nonce helix_ci.sha=$sha helix_ci.tree=$tree" \
  --cpus boot=@vcpus@,nested=off \
  --memory size=@memoryMiB@M \
  --disk "path=$image/root.erofs,readonly=on,image_type=raw,backing_files=off" \
  "path=/job/input.raw,readonly=on,image_type=raw,backing_files=off" \
  "path=/job/result.raw,readonly=off,image_type=raw,backing_files=off" \
  --serial file=/job/serial.log \
  --console file=/job/console.log \
  --guest-reset-action exit-vmm \
  --guest-shutdown-action exit-vmm
