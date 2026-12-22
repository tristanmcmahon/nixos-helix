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
  # together. The move happens only from a terminal or login scope (app-*.scope,
  # session-*.scope): a session started by a user service (the hamLife pilot)
  # stays under that service's own stop and limits, and a deliberate
  # `systemd-run --scope` containment (run-*.scope) is never escaped. A `claude`
  # run from inside a session is already under claude.slice and is left alone.
  # Sessions that were running before the switch keep their scope; this applies
  # to new sessions. Zed runs as a user service (app-dev.zed.Zed@*.service),
  # so the agent sessions it starts are not covered.
  claudeSession = lib.hiPrio (
    pkgs.writeShellApplication {
      name = "claude";
      text = ''
        claude=${lib.getExe' pkgs.claude-code "claude"}
        # Without a readable cgroup (some sandboxes), run in place.
        { read -r cgroup </proc/self/cgroup; } 2>/dev/null || cgroup=
        cgroup=''${cgroup#0::}
        case ''${cgroup##*/} in
          app-*.scope | session-*.scope)
            if [[ $cgroup != */claude.slice/* && -S ''${XDG_RUNTIME_DIR:-/nonexistent}/systemd/private ]]; then
              exec ${config.systemd.package}/bin/systemd-run --user --scope --quiet --collect \
                --slice=claude.slice --unit="claude-$$" --description="Claude Code session" \
                -- "$claude" "$@"
            fi
            ;;
        esac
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
    # zram footprint of the slice's 4 GiB of swap (about 1-1.5 GiB with zstd).
    # MemoryHigh throttles and reclaims first; at MemoryMax the kernel kills
    # inside this slice only. systemd-oomd also kills the session cgroup
    # under sustained memory pressure in the slice, at 60% for 30 s: lower
    # than the 80% it uses for the root and user slices.
    systemd.user.slices.claude = {
      description = "Interactive Claude Code sessions";
      sliceConfig = {
        MemoryHigh = "10G";
        MemoryMax = "14G";
        MemorySwapMax = "4G";
        ManagedOOMMemoryPressure = "kill";
        ManagedOOMMemoryPressureLimit = "60%";
      };
    };
  };
}
