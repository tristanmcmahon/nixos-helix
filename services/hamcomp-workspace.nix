# hamComp's autonomous workspace: a fixed-size ext4 image on an approved data
# disk, loop-mounted at /mnt/hamcomp-workspace. The filesystem size is the hard
# ceiling (kernel enforced, independent of the worker). The 20 GiB figure is a
# maximum, not a requirement: the creator sizes the image from the space the
# host can spare above the owner's headroom reserve (greater of 10% of the disk
# or 50 GiB, plus a small margin), starts at 8 GiB, and fails closed rather than
# eat into that reserve. It is created once and never grown, reformatted or
# deleted unattended. Disabled by default.
{
  config,
  lib,
  pkgs,
  utils,
  ...
}:

let
  cfg = config.helix.hamcomp.workspace;
  helix = import ../config/helix.nix;
  hostSsd = lib.findFirst (ssd: ssd.id == cfg.host) null helix.ssds;
  hostMount = hostSsd.mountPoint;
  mountPoint = "/mnt/hamcomp-workspace";
  image = "${hostMount}/.hamcomp-workspace.img";

  create = pkgs.writeShellApplication {
    name = "hamcomp-workspace-image";
    runtimeInputs = with pkgs; [
      coreutils
      e2fsprogs
      gawk
      util-linux
    ];
    text = ''
      image=${lib.escapeShellArg image}
      host_mount=${lib.escapeShellArg hostMount}
      initial_gib=${toString cfg.initialGiB}
      max_gib=20
      min_gib=2
      margin_gib=2
      reserve_gib=50
      owner=1000:100
    ''
    + builtins.readFile ../scripts/hamcomp-workspace-image.sh;
  };
in
{
  options.helix.hamcomp.workspace = {
    enable = lib.mkEnableOption "hamComp's fixed-size build workspace image";
    host = lib.mkOption {
      type = lib.types.str;
      default = "a";
      description = ''
        Data SSD (an id from config/helix.nix) that hosts the image. games_nvme
        had no headroom for any image on 2026-12-12 (89 GiB free against a
        91.6 GiB reserve); helix_ssd_a had room. hamComp verifies the same host
        in hamcomp.paths.WORKSPACE_HOSTS.
      '';
    };
    initialGiB = lib.mkOption {
      type = lib.types.ints.between 2 20;
      default = 8;
      description = "Starting image size; reduced automatically if headroom requires.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = hostSsd != null;
        message = "helix.hamcomp.workspace.host must name a data SSD declared in config/helix.nix.";
      }
    ];

    systemd = {
      services.helix-hamcomp-workspace-image = {
        description = "Create hamComp's fixed-size workspace image (once)";
        unitConfig.ConditionPathIsMountPoint = hostMount;
        after = [ "${utils.escapeSystemdPath hostMount}.mount" ];
        wants = [ "${utils.escapeSystemdPath hostMount}.mount" ];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          ExecStart = "${create}/bin/hamcomp-workspace-image";
        };
      };

      mounts = [
        {
          description = "hamComp workspace (fixed-size loop image)";
          what = image;
          where = mountPoint;
          type = "ext4";
          options = "loop,noatime,nosuid,nodev";
          requires = [ "helix-hamcomp-workspace-image.service" ];
          after = [ "helix-hamcomp-workspace-image.service" ];
          # A missing image means the workspace is unavailable, never a local
          # directory fallback.
          unitConfig.ConditionPathExists = image;
        }
      ];
      # On demand only: an unqualified or blocked workspace never fails boot.
      automounts = [
        {
          description = "Automount hamComp workspace";
          where = mountPoint;
          wantedBy = [ "multi-user.target" ];
          automountConfig.TimeoutIdleSec = "0";
        }
      ];
    };

    environment.systemPackages = [ create ];
  };
}
