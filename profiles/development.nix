{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.helix.development;

  # Explicit, user-run helper: Zed reads agent_servers only from user settings.
  zedAgentSetup = pkgs.writeShellApplication {
    name = "helix-zed-agent-setup";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      exec python3 ${../scripts/helix-zed-agent-setup.py} "$@"
    '';
  };
  # Nixpkgs installs Zed as `zeditor`; `zed` is the name people type. hiPrio
  # makes this win over any other package that also ships a `zed` binary.
  zedAlias = lib.hiPrio (
    pkgs.writeShellScriptBin "zed" ''
      exec zeditor "$@"
    ''
  );
  # On 2026-12-22 a runaway agent test grew to 24.6 GB inside the Ghostty
  # surface scope of a Claude Code session and the kernel had to make a global
  # OOM kill (owner decision 5). An interactive `claude` therefore starts in its
  # own scope under claude.slice, whose ceiling bounds every interactive session
  # together. The move is decided from the whole cgroup path
  # (scripts/helix-claude-placement.sh): any scope under app.slice, including
  # scopes a terminal nests (Konsole's tab(N).scope), and login session-*.scope
  # move. A session started by a user service (an agent pilot) stays under
  # that service's own stop and limits, and a deliberate `systemd-run --scope`
  # containment (run-*.scope, at any depth) is never escaped. A `claude` run
  # from inside a session is already under claude.slice and is left alone.
  # Sessions that were running before the switch keep their scope; this applies
  # to new sessions. Zed runs as a user service (app-dev.zed.Zed@*.service),
  # so the agent sessions it starts are not covered. An agent's own
  # `systemd-run --user --scope` lands outside claude.slice unless it passes
  # `--slice=claude.slice`. If the user manager cannot be reached, the session
  # still starts, in place and without the ceiling, with a warning.
  claudeSession = lib.hiPrio (
    pkgs.writeShellApplication {
      name = "claude";
      text = builtins.readFile ../scripts/helix-claude-placement.sh + ''
        claude=${lib.getExe' pkgs.claude-code "claude"}
        # Without a readable cgroup (some sandboxes), run in place.
        { read -r cgroup </proc/self/cgroup; } 2>/dev/null || cgroup=
        cgroup=''${cgroup#0::}
        if claude_session_movable "$cgroup"; then
          # systemd-run's own failure cannot be told apart from Claude's
          # exit status after exec, so reach the manager first.
          if ${config.systemd.package}/bin/systemctl --user show --property=Version >/dev/null 2>&1; then
            exec ${config.systemd.package}/bin/systemd-run --user --scope --quiet --collect \
              --slice=claude.slice --unit="claude-$$" --description="Claude Code session" \
              -- "$claude" "$@"
          fi
          printf 'claude: user service manager unreachable; starting without the claude.slice memory ceiling\n' >&2
        fi
        exec "$claude" "$@"
      '';
    }
  );
in
{
  # Editors, publishing tools, coding agents, compilers and runtimes. This adds
  # no system service policy; it is a boundary so the set can be disabled.
  options.helix.development.enable = lib.mkEnableOption "the development toolset";

  config = lib.mkIf cfg.enable {
    environment.systemPackages = with pkgs; [
      vscode
      zed-editor
      zedAlias
      helix
      gh
      git-lfs
      codex
      claude-code
      claudeSession
      claude-agent-acp
      zedAgentSetup
      (callPackage ../packages/hamllm.nix { })
      (callPackage ../packages/hambay.nix { })
      # The interpreter hamLife's contained verification runs Ham test suites
      # with (PySide6 included); see the package for why it is separate.
      (callPackage ../packages/hamlife-verify-python.nix { })

      fzf
      dust

      gcc
      gnumake
      pkg-config
      python3
      # The Nixpkgs Node.js package includes npm.
      nodejs
      nil
      nixfmt
      shellcheck
    ];

    # The shared ceiling for interactive Claude Code sessions (see
    # claudeSession). Helix has 31.25 GiB of RAM: with every session at
    # MemoryMax the desktop and games keep about 17 GiB, less the compressed
    # zram footprint of the slice's 1 GiB of swap (about 0.3 GiB with zstd),
    # so on its own this leaves at least 16 GiB. It does not when nix-daemon
    # is at its own ceiling too (services/maintenance.nix). MemoryHigh
    # throttles and reclaims first; at MemoryMax the kernel kills inside this
    # slice only. The practical sustained ceiling is 10G: above MemoryHigh the
    # throttling drives the slice's memory pressure over 60%, and after 30 s
    # systemd-oomd kills the whole session scope under the most pressure
    # (oomd uses 80% for the root and user slices).
    systemd.user.slices.claude = {
      description = "Interactive Claude Code sessions";
      sliceConfig = {
        MemoryHigh = "10G";
        MemoryMax = "14G";
        MemorySwapMax = "1G";
        ManagedOOMMemoryPressure = "kill";
        ManagedOOMMemoryPressureLimit = "60%";
      };
    };
  };
}
