# Helix v0.3.0-beta.1 — release qualification

## Release intent

First beta of the NixOS 26.05 personal workstation after
generation-independent recovery was qualified on physical hardware.
This is a **single-host, hardware-qualified beta**, not a general
distribution or a claim that the workstation survives total loss
of independent backup storage.

Source of truth: the exact Git commit to which the beta tag resolves,
not a moving `main` or an arbitrary local checkout.
`nixpkgs.json` remains pinned to the qualified NixOS
`26.05.12400.da6dc0e7b260` baseline. Leave the unrelated
Nixpkgs bump PR #150 unmerged for Beta 1.

## Established evidence (7 December 2026)

- Production NixOS generation **83** (`xjcam46...`) booted,
  ran and remained selected consistently after recovery qualification;
  `helix-health --check` returned PASS.
- Recovery generation **82** (`ln8f9sb...`) booted independently
  through both the staged entry and permanent
  `nixos-helix-golden-generation-2.conf` entry, with successful
  returns to normal production. The permanent golden profile and
  GC root passed privileged recovery-readiness verification.
- The golden system had no retired Helix-owned NAS backup timer,
  while its workstation Restic timer remained enabled.
  Older generation 75 is still GC-protected and retains its
  historical recovery tag.
- GitHub **CI** and **Emulation CI** passed at designation commit
  `0482f4c3246635dabcfad44ae846df915e344ea3`.
- A local `scripts/check.sh --full` run from `main` following
  the recovery work completed system closure, desktop, monitoring,
  network and applications checks and returned to the shell with no
  reported failure. **This must be repeated against the exact
  release-candidate commit after the release-doc PR lands.**
- Previous real-machine acceptance on an earlier production
  generation covered Steam, a visible playable Noita session,
  Tekken 7, Space Marine 2, audio and DualSense; **the final beta
  candidate still requires its own targeted smoke**.

## Final no-shortcuts release gate

1. Merge the *documentation-only* Beta 1 preparation PR after green
   CI. Do not merge unrelated updates into the release candidate.
2. In a **clean, detached worktree** based on the exact reviewed
   `origin/main` commit, run:

   ```bash
   cd ~/Projects/nixos-helix
   git fetch --no-tags origin main
   candidate=$(git rev-parse refs/remotes/origin/main)
   printf 'Release candidate commit: %s\n' "$candidate"
   # Choose a fresh path. Refuse an existing worktree or unrelated files.
   test ! -e "$HOME/Projects/nixos-helix-beta1-check"
   git worktree add --detach "$HOME/Projects/nixos-helix-beta1-check" "$candidate"
   cd "$HOME/Projects/nixos-helix-beta1-check"
   test -z "$(git status --porcelain)"
   ./scripts/dev-shell.sh --run './scripts/check.sh --full'
   ```

   If this exits nonzero, **stop**. Do not tag. Record the tested
   commit and exit code. The expensive full build evaluates an
   intentionally reduced CUDA/emulation configuration for its
   system-closure check; it is not a substitute for the owner's
   actual production use.
3. On the already deployed production generation, verify
   `helix-health --check`, confirm a normal Plasma login and a
   real lock/unlock cycle, inspect that the supported locker exposes
   native restart and shutdown controls **without invoking them**,
   and actually launch Steam and **Noita**.
   Report any QML binding-loop warnings honestly. If a functional
   regression occurs, **stop** rather than tagging a broken build.
4. Before tagging verify the tested commit is still `origin/main`,
   CI passed for that exact SHA, there is no existing remote beta tag,
   and the checkout remains clean. Review `CHANGELOG.md` and the
   known limitations below.
5. Create and push the annotated release tag at the **tested SHA**,
   not at a possibly moving `HEAD`:

   ```bash
   # In the detached validation worktree after steps 2–4 pass:
   test "$(git rev-parse HEAD)" = "$candidate"
   test "$(git ls-remote origin refs/heads/main | cut -f1)" = "$candidate"
   test -z "$(git ls-remote --tags origin refs/tags/v0.3.0-beta.1)"
   git tag -a v0.3.0-beta.1 "$candidate" \
     -m "Helix v0.3.0-beta.1: qualified single-host beta"
   git push origin refs/tags/v0.3.0-beta.1
   ```

   Verify GitHub resolves the annotated tag to the tested SHA,
   then publish GitHub release notes based on `CHANGELOG.md`
   with the GitHub pre-release flag enabled. The tag is the
   immutable release; no automatic deployment or GC follows.

## Known beta limitations

- **Disaster-recovery scope:** independently decryptable off-NAS
  data copies and a complete loss-of-NAS reinstall/restore drill
  remain unqualified. Golden verifies boot fallback on the
  existing system storage; it cannot replace separate backups.
- **Graphics:** NVIDIA 620.70.06 works in recorded local tests,
  but Xid 109 is still monitored. A newer Nixpkgs/kernel/driver
  pin requires independent acceptance.
- **Game instrumentation:** MangoHud automatic telemetry is
  qualified for Vulkan; OpenGL/Noita automatic capture is
  deliberately disabled after the earlier Noita launch regression.
- **Greeter:** an earlier QML implicit-width binding-loop warning
  was observed during greeter/locker development. Functional
  real-machine acceptance is required; do not claim that warning
  eliminated unless checked.
- **Engineering backlog:** evaluation deduplication, remaining
  assertion refactoring and behavioural test expansion are
  tracked in [roadmap.md](roadmap.md). They do not prevent this
  single-host beta if the actual acceptance gate passes.

## Release invariants

Never advance or prune `helix-golden` automatically; no cleanup
of generation 75 or staged protections during release. Do not
trigger hamology's NAS-internal backups from Helix. Retain the
existing Restic retention policy. Keep release evidence and
claims at the scope actually tested.
