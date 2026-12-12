#!/usr/bin/env bash
# Integration fixtures for helix-deploy-isolated.sh (GitHub issue #167 and
# its follow-up review): these drive the real main() and its real exit
# traps as a real subprocess, inside a fully isolated, mocked environment
# -- not just the pure helper functions scripts/test-helix-deploy-safety.sh
# already covers, and not source-grep assertions.
#
# The production origin allow-list in the script is never touched or
# weakened: each fixture's checkout really does have
# origin=https://github.com/tristanmcmahon/nixos-helix.git, exactly as the
# allow-list requires. The *fetch* is redirected to a local bare fixture
# repository using git's own `url.<base>.insteadOf` mechanism, configured
# in a disposable, scratch HOME's .gitconfig -- a standard git feature, not
# a modification to this script, and not a production test hook: nothing
# in helix-deploy-isolated.sh is aware this redirection exists.
#
# Real root/sudo, a real build, a real ESP and real EFI variables are
# never used or required; `sudo`, `nix-build`, `nvd`, `systemctl`,
# `cmp` and `df` are mocked on PATH, and `/run/current-system` /
# `/nix/var/nix/profiles/system` identity is mocked via `readlink`
# (the script never writes to those paths directly -- it only resolves
# them and passes the result to other mocked commands).
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script="$repo_root/scripts/helix-deploy-isolated.sh"
real_git=$(command -v git)

workdir=$(mktemp -d)
trap 'rm -rf -- "$workdir"' EXIT

fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

# One full fixture tree per scenario: a bare "origin" fixture repository, a
# scratch HOME (with the git insteadOf redirect and deploy state), a
# candidate/previous "system" pair, and a mock PATH. Returns nothing;
# scenario functions read the globals this sets.
new_env() {
  env_dir=$(mktemp -d "$workdir/env.XXXXXX")
  bare_origin="$env_dir/fixture-origin.git"
  checkout="$env_dir/checkout"
  home="$env_dir/home"
  control="$env_dir/control"
  mock_bin="$env_dir/bin"
  systems="$env_dir/systems"
  previous_sys="$systems/previous"
  candidate_sys="$systems/candidate"
  etc_helix="$env_dir/etc-helix"

  mkdir -p "$control" "$mock_bin" "$home" "$systems" "$etc_helix/ghostty"
  printf 'theme = fern\n' > "$etc_helix/ghostty/config.ghostty"
  mkdir -p "$home/.config/ghostty"
  cp "$etc_helix/ghostty/config.ghostty" "$home/.config/ghostty/config.ghostty"

  git init -q --bare "$bare_origin"
  git -c init.defaultBranch=main clone -q "$bare_origin" "$checkout" >/dev/null
  git -C "$checkout" config user.email test@example.invalid
  git -C "$checkout" config user.name 'Integration Fixture'
  mkdir -p "$checkout/scripts"
  cat > "$checkout/scripts/release-environment.sh" <<'EOF'
true
EOF
  cat > "$checkout/scripts/dev-shell.sh" <<'EOF'
#!/usr/bin/env bash
[[ $1 == --run ]]
shift
eval "$1"
EOF
  cat > "$checkout/scripts/check.sh" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  chmod +x "$checkout/scripts/dev-shell.sh" "$checkout/scripts/check.sh"
  git -C "$checkout" add -A
  git -C "$checkout" commit -q -m 'fixture commit'
  git -C "$checkout" push -q origin HEAD:refs/heads/main
  git -C "$checkout" remote set-url origin https://github.com/tristanmcmahon/nixos-helix.git

  cat > "$home/.gitconfig" <<EOF
[url "$bare_origin"]
	insteadOf = https://github.com/tristanmcmahon/nixos-helix.git
[credential "https://github.com"]
	helper =
	helper = !gh auth git-credential
EOF

  : > "$control/running"
  printf '%s' "$previous_sys" > "$control/running"
  printf '%s' "$previous_sys" > "$control/selected"
  printf '0' > "$control/fail-on-check"

  write_health_stub() {
    local dir=$1
    mkdir -p "$dir/sw/bin"
    cat > "$dir/sw/bin/helix-health" <<EOF2
#!/usr/bin/env bash
count_file="$control/health-calls-$(basename -- "$dir")"
n=\$(( \$(cat "\$count_file" 2>/dev/null || echo 0) + 1 ))
echo "\$n" > "\$count_file"
exit_file="$control/health-exit-$(basename -- "$dir")-\$n"
[[ -f "\$exit_file" ]] && exit "\$(cat "\$exit_file")"
exit 0
EOF2
    chmod +x "$dir/sw/bin/helix-health"
  }
  write_golden_stub() {
    local dir=$1
    mkdir -p "$dir/sw/bin"
    cat > "$dir/sw/bin/helix-golden-recovery-status" <<EOF2
#!/usr/bin/env bash
[[ \$1 == --verify-boot-entry ]]
exit_file="$control/golden-exit-$(basename -- "$dir")"
[[ -f "\$exit_file" ]] && exit "\$(cat "\$exit_file")"
exit 0
EOF2
    chmod +x "$dir/sw/bin/helix-golden-recovery-status"
  }
  write_switch_stub() {
    local dir=$1
    mkdir -p "$dir/bin"
    cat > "$dir/bin/switch-to-configuration" <<EOF2
#!/usr/bin/env bash
name=$(basename -- "$dir")
case "\$1" in
  test)
    sleep_file="$control/test-sleep-\$name"
    [[ -f "\$sleep_file" ]] && sleep "\$(cat "\$sleep_file")"
    exit_file="$control/test-exit-\$name"
    [[ -f "\$exit_file" ]] && exit "\$(cat "\$exit_file")"
    exit 0
    ;;
  switch)
    exit_file="$control/switch-exit-\$name"
    code=0
    [[ -f "\$exit_file" ]] && code=\$(cat "\$exit_file")
    no_update_file="$control/switch-no-update-\$name"
    if [[ \$code -eq 0 && ! -f "\$no_update_file" ]]; then
      printf '%s' "$dir" > "$control/running"
    fi
    exit "\$code"
    ;;
esac
EOF2
    chmod +x "$dir/bin/switch-to-configuration"
  }

  mkdir -p "$previous_sys" "$candidate_sys"
  write_health_stub "$previous_sys"
  write_golden_stub "$previous_sys"
  write_switch_stub "$previous_sys"
  write_health_stub "$candidate_sys"
  write_golden_stub "$candidate_sys"
  write_switch_stub "$candidate_sys"

  cat > "$mock_bin/nix-build" <<EOF
#!/usr/bin/env bash
outlink=""
for ((i = 1; i <= \$#; i++)); do
  if [[ \${!i} == --out-link ]]; then
    j=\$((i + 1))
    outlink=\${!j}
  fi
done
build_exit_file="$control/build-exit"
if [[ -f "\$build_exit_file" ]]; then
  exit "\$(cat "\$build_exit_file")"
fi
rm -f -- "\$outlink"
ln -s -- "$candidate_sys" "\$outlink"
EOF
  chmod +x "$mock_bin/nix-build"

  # The real nix-output-monitor, if it happens to be on the ambient PATH,
  # expects nix-build's actual JSON progress protocol on stdin; feeding it
  # this mock's plain output is undefined and was observed to misbehave.
  # Mocking it as a plain passthrough keeps "if command -v nom" exercising
  # the same branch deterministically.
  cat > "$mock_bin/nom" <<'EOF'
#!/usr/bin/env bash
cat
EOF
  chmod +x "$mock_bin/nom"

  cat > "$mock_bin/nvd" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  chmod +x "$mock_bin/nvd"

  # Controllable per-call: defaults to always succeeding. $CONTROL/sync-
  # fail-on-call names which numbered call (1 = the pre-mutation "started"
  # write, 2 = the terminal "exit" write in a normal run) should fail,
  # letting a fixture fail the *second* journal_write's fsync specifically
  # while its append still lands normally.
  cat > "$mock_bin/sync" <<EOF
#!/usr/bin/env bash
count_file="$control/sync-call-count"
count=\$(( \$(cat "\$count_file" 2>/dev/null || echo 0) + 1 ))
echo "\$count" > "\$count_file"
fail_on=\$(cat "$control/sync-fail-on-call" 2>/dev/null || echo 0)
if [[ "\$count" == "\$fail_on" ]]; then
  exit 1
fi
exit 0
EOF
  chmod +x "$mock_bin/sync"

  real_readlink=$(command -v readlink)
  cat > "$mock_bin/readlink" <<EOF
#!/usr/bin/env bash
case "\$*" in
  '-e /run/current-system') cat "$control/running" ;;
  '-e /nix/var/nix/profiles/system') cat "$control/selected" ;;
  # 'command readlink' would re-resolve to this same script via PATH --
  # command only bypasses shell functions/aliases, not another external
  # file of the same name earlier on PATH -- so the real tool is called
  # by its captured absolute path instead.
  *) exec $real_readlink "\$@" ;;
esac
EOF
  chmod +x "$mock_bin/readlink"

  cat > "$mock_bin/systemctl" <<EOF
#!/usr/bin/env bash
case "\$*" in
  '--user show-environment') exit \$(cat "$control/user-session-exit" 2>/dev/null || echo 0) ;;
  '--user show -p Result --value helix-ghostty-config.service')
    printf '%s\n' "\$(cat "$control/ghostty-result" 2>/dev/null || echo success)" ;;
  '--user show -p Result --value helix-git-credential-helper.service')
    printf '%s\n' "\$(cat "$control/git-cred-result" 2>/dev/null || echo success)" ;;
  *) printf 'Unexpected mocked systemctl call: %s\n' "\$*" >&2; exit 2 ;;
esac
EOF
  chmod +x "$mock_bin/systemctl"

  # Compares with a bash builtin ($(< file)), not an external cmp binary:
  # a path to the real cmp captured outside the sandbox is not guaranteed
  # to resolve the same way once nested inside it (observed directly: this
  # was fine on nixpkgs' bubblewrap locally, but not on the older
  # distro-packaged bubblewrap CI actually runs, for reasons not fully
  # root-caused -- removing the external dependency entirely sidesteps the
  # question rather than guessing further at its cause).
  cat > "$mock_bin/cmp" <<EOF
#!/usr/bin/env bash
if [[ -f "$control/ghostty-content-mismatch" ]]; then
  exit 1
fi
# The real call is "cmp -s file1 file2": skip leading flag-shaped
# arguments (confirmed by debugging this exact mock -- treating \$1 as the
# first *file* unconditionally reads the literal path "-s", which always
# fails open, masking a real content match as a false mismatch) rather
# than assuming no flags are ever passed.
files=()
for a in "\$@"; do
  [[ \$a == -* ]] && continue
  files+=("\$a")
done
if [[ -n \${HELIX_DEBUG_CMP:-} ]]; then
  # The real call site is "cmp -s ... 2>/dev/null": this mock's own
  # stderr is thrown away there, so a previous attempt to debug via >&2
  # produced no output at all. A file survives that redirection.
  {
    printf 'DEBUG cmp args: %s\n' "\$*"
    printf 'DEBUG files[0]=%s exists=%s content=%q\n' "\${files[0]}" "\$([[ -f \${files[0]} ]] && echo yes || echo no)" "\$(cat -- "\${files[0]}" 2>&1)"
    printf 'DEBUG files[1]=%s exists=%s content=%q\n' "\${files[1]}" "\$([[ -f \${files[1]} ]] && echo yes || echo no)" "\$(cat -- "\${files[1]}" 2>&1)"
    printf 'DEBUG XDG_CONFIG_HOME=%s HOME=%s\n' "\${XDG_CONFIG_HOME:-unset}" "\${HOME:-unset}"
  } >> "$control/debug-cmp.log"
fi
a=\$(< "\${files[0]}") 2>/dev/null || exit 1
b=\$(< "\${files[1]}") 2>/dev/null || exit 1
[[ \$a == "\$b" ]]
EOF
  chmod +x "$mock_bin/cmp"

  cat > "$mock_bin/df" <<EOF
#!/usr/bin/env bash
out=""
for a in "\$@"; do
  case \$a in
    --output=avail) out=avail ;;
    --output=itotal) out=itotal ;;
    --output=iavail) out=iavail ;;
    --output=target) out=target ;;
  esac
done
path=\${*: -1}
case \$out in
  target)
    [[ \$path == /boot ]] && echo /mocked-esp || echo /mocked-root
    ;;
  avail)
    if [[ \$path == / ]]; then
      count_file="$control/capacity-check-count"
      count=\$(( \$(cat "\$count_file" 2>/dev/null || echo 0) + 1 ))
      echo "\$count" > "\$count_file"
      fail_on=\$(cat "$control/fail-on-check" 2>/dev/null || echo 0)
      if [[ \$count == "\$fail_on" ]]; then
        echo 1000
      else
        echo 20000000000
      fi
    else
      echo 20000000000
    fi
    ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
esac
EOF
  chmod +x "$mock_bin/df"

  cat > "$mock_bin/sudo" <<EOF
#!/usr/bin/env bash
if [[ \$1 == -v ]]; then
  exit 0
fi
[[ \$1 == -n ]] && shift
case "\$1" in
  install | ln | mv | rm)
    exit \$(cat "$control/gcroot-exit" 2>/dev/null || echo 0)
    ;;
  nix-env)
    path=\${*: -1}
    exit_file="$control/nix-env-exit-\$(basename -- "\$path")"
    code=0
    [[ -f "\$exit_file" ]] && code=\$(cat "\$exit_file")
    [[ \$code -eq 0 ]] && printf '%s' "\$path" > "$control/selected"
    exit "\$code"
    ;;
  cat)
    case "\${*: -1}" in
      /boot/loader/loader.conf)
        printf 'default %s\n' "\$(cat "$control/loader-default-id" 2>/dev/null || echo nixos-abc.conf)"
        ;;
      *)
        printf 'title %s\n' "\$(cat "$control/entry-title" 2>/dev/null || echo NixOS)"
        printf 'options init=%s foo=bar\n' "\$(cat "$control/entry-init" 2>/dev/null || cat "$control/running")/init"
        ;;
    esac
    ;;
  bootctl)
    printf 'Default Boot Loader Entry:\n'
    printf '    title: NixOS\n'
    printf '   source: /boot/loader/entries/%s\n' "\$(cat "$control/status-id" 2>/dev/null || echo nixos-abc.conf)"
    ;;
  find)
    pattern=""
    for a in "\$@"; do
      case \$a in
        LoaderEntryDefault-*) pattern=default ;;
        LoaderEntryOneShot-*) pattern=oneshot ;;
      esac
    done
    if [[ -f "$control/efi-inspect-fail" ]]; then
      exit 1
    fi
    if [[ \$pattern == default && -f "$control/efi-override" ]]; then
      cat "$control/efi-override"
    elif [[ \$pattern == oneshot && -f "$control/efi-oneshot-override" ]]; then
      cat "$control/efi-oneshot-override"
    fi
    ;;
  *)
    "\$@"
    ;;
esac
EOF
  chmod +x "$mock_bin/sudo"

  # `git remote get-url` deliberately *expands* insteadOf/pushInsteadOf
  # when displaying a URL (documented in git-remote(1)), so the
  # insteadOf redirect above would otherwise leak into exactly the string
  # the production origin allow-list compares against. This wrapper
  # narrowly intercepts only that one subcommand, rewriting it to the
  # equivalent `config --get`, which does not expand insteadOf -- every
  # other git invocation (including the real fetch, which must and does
  # still use the insteadOf redirect) passes straight through untouched.
  # The allow-list itself, in helix-deploy-isolated.sh, is never modified.
  cat > "$mock_bin/git" <<EOF
#!/usr/bin/env bash
args=("\$@")
n=\${#args[@]}
if ((n >= 3)) && [[ \${args[n-3]} == remote && \${args[n-2]} == get-url && \${args[n-1]} == origin ]]; then
  unset 'args[n-1]' 'args[n-2]' 'args[n-3]'
  exec $real_git "\${args[@]}" config --get remote.origin.url
fi
exec $real_git "\${args[@]}"
EOF
  chmod +x "$mock_bin/git"
}

# Runs the real script as a real subprocess with its own exit traps.
# Captures combined output to $out and the exit code to $code.
# check_consequential_configuration's default source path
# (/etc/helix/ghostty/config.ghostty) is a real, root-owned absolute path
# on an actual Helix host -- not something a non-root test can write, and
# not something to add a test-only override for in the production script.
# bwrap (already this project's established technique for exercising real
# absolute paths without root or real mutation -- see the 26.11 bootloader
# builder qualification) binds the fixture content over just that one
# path; everything else is a real, read-only view of the host, with this
# scenario's own scratch directory re-exposed read-write on top of it.
# A read-only bind (--ro-bind / /) genuinely cannot have new entries
# created under it -- confirmed directly: a host where /etc/helix does not
# already exist (every host except Helix itself, e.g. CI) fails with
# "Can't mkdir /etc/helix: Read-only file system" even with a preceding
# --dir, since --dir still has to create that entry somewhere, and
# "somewhere" is still inside the read-only bind. --tmpfs /etc replaces
# just that one subtree with a fresh, writable, empty directory first (not
# the whole root), so --dir and the real bind onto /etc/helix both land in
# a writable tmpfs instead. Nothing else in this script reads the host's
# real /etc (network name resolution is irrelevant here: the git fetch is
# redirected to a local bare repository, and the only other network-using
# command, nix-build, is itself mocked).
run_deploy() {
  out="$env_dir/output"
  mkdir -p "$env_dir/tmp-unused"
  set +e
  bwrap \
    --ro-bind / / \
    --dev /dev \
    --proc /proc \
    --bind "$env_dir" "$env_dir" \
    --tmpfs /etc \
    --dir /etc/helix \
    --bind "$etc_helix" /etc/helix \
    --unshare-net \
    --unshare-pid \
    --die-with-parent \
    -- \
    env \
    HOME="$home" \
    PATH="$mock_bin:$PATH" \
    GIT_CONFIG_GLOBAL="$home/.gitconfig" \
    GIT_CONFIG_NOSYSTEM=1 \
    helix_checkout="$checkout" \
    TMPDIR="$env_dir/tmp-unused" \
    HELIX_DEBUG_CMP=1 \
    bash "$script" "$1" > "$out" 2>&1
  code=$?
  set -e
  # When backgrounded (run_deploy ... &), this function body runs in a
  # subshell: the "code" assignment above never reaches the parent shell,
  # and the subshell's own exit status is otherwise whatever the last
  # command here returns (set -e always succeeds) -- not the deploy's
  # actual exit code. An explicit return makes `wait` report it correctly.
  return "$code"
}

journal_file_path() {
  printf '%s' "$home/.local/state/helix/isolated-deploy/journal"
}
last_journal_outcome() {
  tail -n1 -- "$(journal_file_path)" 2>/dev/null | cut -f7
}
journal_line_count() {
  wc -l < "$(journal_file_path)" 2>/dev/null || echo 0
}
assert_order() {
  local first=$1 second=$2
  local first_line second_line
  first_line=$(grep -n -F "$first" "$out" | head -n1 | cut -d: -f1)
  second_line=$(grep -n -F "$second" "$out" | head -n1 | cut -d: -f1)
  [[ -n $first_line && -n $second_line && $first_line -lt $second_line ]] || {
    printf 'Expected "%s" (line %s) before "%s" (line %s) in:\n' \
      "$first" "${first_line:-absent}" "$second" "${second_line:-absent}" >&2
    cat "$out" >&2
    fail "command ordering assertion failed"
  }
}

###############################################################################
# Scenario: successful deployment
###############################################################################
new_env
run_deploy --execute || true
[[ $code -eq 0 ]] || { cat "$out" >&2; printf 'DEBUGMARKER checking %s\n' "$control/debug-cmp.log" >&2; ls -la "$control" >&2 || true; cat "$control/debug-cmp.log" >&2 2>&1 || true; fail "successful deployment exited $code"; }
grep -Fq 'Successful isolated deployment' "$out" || fail "success message missing"
[[ $(last_journal_outcome) == verified_success ]] || fail "journal did not record verified_success"
[[ $(journal_line_count) -eq 2 ]] || fail "expected exactly 2 journal lines (started, exit)"
assert_order 'Checking storage capacity before validation' 'Fetching reviewed main'
assert_order 'Fetching reviewed main' 'Building production candidate'
assert_order 'Building production candidate' 'Checking storage capacity again before activating'
assert_order 'Checking storage capacity again before activating' 'Test-activating isolated candidate'
assert_order 'Test-activating isolated candidate' 'Registering candidate as a system generation'
assert_order 'Registering candidate as a system generation' 'Selecting candidate as boot generation'
assert_order 'Selecting candidate as boot generation' 'Checking the effective boot default'
[[ $(cat "$control/running") == "$candidate_sys" ]] || fail "running system was not updated to the candidate"
[[ $(cat "$control/selected") == "$candidate_sys" ]] || fail "selected profile was not updated to the candidate"
printf 'PASS: successful deployment\n'

###############################################################################
# Scenario: capacity gate before validation
###############################################################################
new_env
printf 1 > "$control/fail-on-check"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "capacity gate before validation unexpectedly exited 0"
grep -Fq 'below the' "$out" || fail "capacity floor message missing"
[[ $(last_journal_outcome) == rejected_before_mutation ]] || fail "expected rejected_before_mutation"
if grep -Fq 'Fetching reviewed main' "$out"; then
  fail "fetch unexpectedly ran after the capacity gate refused"
fi
printf 'PASS: capacity gate before validation\n'

###############################################################################
# Scenario: capacity gate immediately before activation
###############################################################################
new_env
printf 2 > "$control/fail-on-check"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "capacity gate before activation unexpectedly exited 0"
grep -Fq 'below the' "$out" || fail "capacity floor message missing"
[[ $(last_journal_outcome) == rejected_before_mutation ]] || fail "expected rejected_before_mutation"
assert_order 'Building production candidate' 'Checking storage capacity again before activating'
if grep -Fq 'Test-activating isolated candidate' "$out"; then
  fail "activation unexpectedly began after the second capacity gate refused"
fi
printf 'PASS: capacity gate immediately before activation\n'

###############################################################################
# Scenario: failed test activation -> verified rollback
###############################################################################
new_env
printf 1 > "$control/test-exit-candidate"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a failed test-activation unexpectedly exited 0"
[[ $(last_journal_outcome) == verified_rollback ]] || fail "expected verified_rollback after a failed test-activation"
grep -Fq 'Rollback verified' "$out" || fail "rollback-verified message missing"
[[ $(cat "$control/running") == "$previous_sys" ]] || fail "running system was not restored to previous"
printf 'PASS: failed test activation\n'

###############################################################################
# Scenario: failed registration -> verified rollback
###############################################################################
new_env
printf 1 > "$control/nix-env-exit-candidate"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a failed registration unexpectedly exited 0"
[[ $(last_journal_outcome) == verified_rollback ]] || fail "expected verified_rollback after a failed registration"
assert_order 'Test-activating isolated candidate' 'Registering candidate as a system generation'
grep -Fq 'Rollback verified' "$out" || fail "rollback-verified message missing"
printf 'PASS: failed registration\n'

###############################################################################
# Scenario: false-green final switch (reports success, selection does not
# actually move) -> caught by the post-switch identity check, not trusted
# from switch-to-configuration's own exit code
###############################################################################
new_env
touch "$control/switch-no-update-candidate"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a false-green final switch unexpectedly exited 0"
grep -Fq 'reported success but running or selected is not the candidate' "$out" || \
  fail "false-green detection message missing"
[[ $(last_journal_outcome) == verified_rollback ]] || fail "expected verified_rollback after a false-green switch"
printf 'PASS: false-green final switch\n'

###############################################################################
# Scenario: configuration output failure -> recovery_required, not a
# silent success and not a rollback (the running system is otherwise fine)
###############################################################################
new_env
touch "$control/ghostty-content-mismatch"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a configuration output failure unexpectedly exited 0"
grep -Fq 'does not match the generated source' "$out" || fail "configuration-mismatch message missing"
[[ $(last_journal_outcome) == recovery_required ]] || fail "expected recovery_required for a configuration output failure"
[[ $(cat "$control/running") == "$candidate_sys" ]] || \
  fail "a non-rollback-triggering check incorrectly triggered a rollback"
printf 'PASS: configuration output failure\n'

###############################################################################
# Scenario: stale EFI override -> recovery_required, not a rollback
###############################################################################
new_env
printf 'nixos-stale.conf' > "$control/status-id"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a stale EFI override unexpectedly exited 0"
grep -Fq 'stale EFI override' "$out" || fail "stale-override message missing"
[[ $(last_journal_outcome) == recovery_required ]] || fail "expected recovery_required for a stale EFI override"
[[ $(cat "$control/running") == "$candidate_sys" ]] || \
  fail "a non-rollback-triggering check incorrectly triggered a rollback"
printf 'PASS: stale EFI override\n'

###############################################################################
# Scenario: the actual generation-84 same-closure collision -> loader.conf
# resolves to a named-profile's bracketed title even though its init=
# matches the candidate -- recovery_required, not a silent pass
###############################################################################
new_env
printf 'NixOS [helix-candidate-2611]' > "$control/entry-title"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "the same-closure collision unexpectedly exited 0"
grep -Fq 'default-selection collision' "$out" || fail "collision message missing"
[[ $(last_journal_outcome) == recovery_required ]] || fail "expected recovery_required for the same-closure collision"
printf 'PASS: same-closure collision\n'

###############################################################################
# Scenario: failed rollback verification -> recovery_required, exact
# attended commands printed, never looped or retried
###############################################################################
new_env
printf 1 > "$control/test-exit-candidate"
printf 1 > "$control/switch-exit-previous"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a failed rollback verification unexpectedly exited 0"
grep -Fq 'the previous profile is selected but switch-to-configuration failed' "$out" || \
  fail "rollback-failure message missing"
[[ $(last_journal_outcome) == recovery_required ]] || fail "expected recovery_required for a failed rollback"
printf 'PASS: failed rollback verification\n'

###############################################################################
# Scenario: rollback itself restores identity/health/boot selection/golden
# cleanly, but consequential configuration cannot be confirmed afterward ->
# recovery_required, not a false verified_rollback. Directly exercises
# verified_rollback_restore's new check_consequential_configuration call.
###############################################################################
new_env
printf 1 > "$control/test-exit-candidate"
touch "$control/ghostty-content-mismatch"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a rollback with unconfirmable consequential configuration unexpectedly exited 0"
grep -Fq 'consequential generated configuration could not be independently confirmed' "$out" || \
  fail "rollback consequential-configuration message missing"
[[ $(last_journal_outcome) == recovery_required ]] || \
  fail "expected recovery_required, not verified_rollback, when rollback's own consequential configuration is unconfirmed"
[[ $(cat "$control/running") == "$previous_sys" ]] || \
  fail "the running system was not actually restored to previous despite the unconfirmed configuration"
printf 'PASS: rollback with unconfirmable consequential configuration\n'

###############################################################################
# Scenario: journal write failure must not permit verified_success or exit 0
###############################################################################
new_env
printf 3 > "$control/test-sleep-candidate"
out="$env_dir/output"
run_deploy --execute &
deploy_pid=$!
journal_path=$(journal_file_path)
waited=0
while [[ ! -s $journal_path ]] && ((waited < 50)); do
  sleep 0.2
  waited=$((waited + 1))
done
[[ -s $journal_path ]] || fail "the journal's pre-mutation line never appeared to race against"
chmod 400 "$journal_path"
code=0
wait "$deploy_pid" || code=$?
chmod 600 "$journal_path"
[[ $code -ne 0 ]] || fail "a journal write failure unexpectedly still exited 0"
grep -Fq "could not durably record this deployment's outcome" "$out" || fail "journal-write-failure message missing"
[[ $(tail -n1 -- "$journal_path" | cut -f7) == started ]] || \
  fail "the journal unexpectedly gained a terminal line despite the write failure"
printf 'PASS: journal write failure\n'

###############################################################################
# Scenario: the terminal journal append succeeds but its own fsync fails --
# distinct from the whole-write failure above (chmod 400 there blocks the
# append itself). Required invariant: a failed terminal durability
# operation must leave the transaction unresolved and must not permit a
# subsequent unattended deployment to proceed as if it had been.
###############################################################################
new_env
printf 2 > "$control/sync-fail-on-call"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a terminal sync failure unexpectedly still exited 0"
journal_path=$(journal_file_path)
grep -Fq "could not durably record this deployment's outcome" "$out" || \
  fail "the terminal durability-failure message is missing"
if [[ $(tail -n1 -- "$journal_path" | cut -f7) == verified_success ]]; then
  fail "the journal's last line looks like a clean, resolved outcome despite the unconfirmed terminal sync"
fi
[[ $(last_journal_outcome) == recovery_required ]] || \
  fail "expected the corrective recovery_required line to be the journal's last line, got: $(last_journal_outcome)"
[[ $(cat "$control/running") == "$candidate_sys" ]] || \
  fail "the running system was unexpectedly not the candidate despite activation having actually succeeded"
printf 'PASS: a terminal journal sync failure leaves the transaction unresolved\n'

# The next invocation must refuse to proceed before activation, exactly as
# any other unresolved transaction would -- never silently retried or
# resumed unattended.
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a deployment following an unresolved terminal sync failure unexpectedly exited 0"
grep -Fq 'was never resolved' "$out" || \
  fail "the next invocation did not refuse to proceed after an unresolved terminal sync failure"
if grep -Fq 'Fetching reviewed main' "$out"; then
  fail "fetch unexpectedly ran despite an unresolved terminal sync failure"
fi
printf 'PASS: a deployment following an unresolved terminal sync failure refuses to proceed\n'

# A normally committed terminal record (sync succeeds) still permits the
# next deployment to proceed -- the fix above must not make every run
# unresolved, only a genuinely unconfirmed one.
mv "$journal_path" "$journal_path.reviewed.0"
rm -f "$control/sync-fail-on-call" "$control/sync-call-count"
run_deploy --execute || true
[[ $code -eq 0 ]] || fail "a normal run after archiving an unresolved journal unexpectedly failed"
[[ $(last_journal_outcome) == verified_success ]] || \
  fail "expected verified_success for a normal run with no durability failure"
printf 'PASS: a normally committed terminal record still permits subsequent deployment\n'

###############################################################################
# Scenario: a malformed journal record blocks the next run, never silently
###############################################################################
new_env
mkdir -p "$(dirname -- "$(journal_file_path)")"
printf 'not\ta\tvalid\trecord\n' > "$(journal_file_path)"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a malformed journal unexpectedly allowed a new run"
grep -Fq "journal's last record is malformed" "$out" || fail "malformed-journal message missing"
if grep -Fq 'Fetching reviewed main' "$out"; then
  fail "fetch unexpectedly ran despite a malformed journal"
fi
printf 'PASS: malformed journal blocks the next run\n'

###############################################################################
# Scenario: an uncatchable termination mid-transaction leaves the journal's
# non-terminal "started" line as the last one, and the next invocation
# refuses to start until it is reviewed and archived -- never auto-resumed.
# This demonstrates catchable interruption handling (the subprocess is
# SIGKILLed, which the EXIT trap genuinely cannot intercept) and discovery
# on the next run; it is not, and does not claim to be, proof of behavior
# under a real physical power loss (see docs/deployment-integrity-167.md).
###############################################################################
new_env
printf 5 > "$control/test-sleep-candidate"
run_deploy --execute &
deploy_pid=$!
journal_path=$(journal_file_path)
waited=0
while [[ ! -s $journal_path ]] && ((waited < 50)); do
  sleep 0.2
  waited=$((waited + 1))
done
[[ -s $journal_path ]] || fail "the journal's pre-mutation line never appeared to kill against"
[[ $(tail -n1 -- "$journal_path" | cut -f7) == started ]] || fail "expected a non-terminal 'started' line"
kill -KILL "$deploy_pid" 2>/dev/null || true
wait "$deploy_pid" 2>/dev/null || true
[[ $(tail -n1 -- "$journal_path" | cut -f7) == started ]] || \
  fail "the killed run's journal line changed after being killed"
run_deploy --execute || true
[[ $code -ne 0 ]] || fail "a dangling non-terminal journal entry unexpectedly allowed a new run"
grep -Fq 'was never resolved' "$out" || fail "interrupted-transaction message missing"
if grep -Fq 'Fetching reviewed main' "$out"; then
  fail "fetch unexpectedly ran despite an unresolved prior transaction"
fi
grep -Fq 'archive the journal' "$out" || fail "archive instructions missing"
mv "$journal_path" "$journal_path.reviewed.0"
run_deploy --execute || true
[[ $code -eq 0 ]] || fail "a fresh run after archiving the journal unexpectedly failed"
[[ $(last_journal_outcome) == verified_success ]] || fail "expected verified_success after archiving and retrying"
printf 'PASS: interrupted transaction discovery\n'

printf 'All integration fixtures passed.\n'
