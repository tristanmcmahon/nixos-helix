# hamComp's autonomous NVMe workspace: a fixed-size ext4 image on games_nvme,
# loop-mounted at /mnt/games_nvme/hamcomp. The filesystem size is the hard
# ceiling (kernel enforced, independent of the worker). Disabled by default;
# it is created once, never grown or reformatted unattended, and fails closed
# if allocating it would breach the headroom reserved for other data.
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
  nvme = helix.gamesNvme.mountPoint;
  mountPoint = "${nvme}/hamcomp";
  image = "${nvme}/.hamcomp-workspace.img";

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
      nvme=${lib.escapeShellArg nvme}
      max_gib=20
      min_gib=4
      reserve_gib=50
      owner=1000:100
    ''
    + builtins.readFile ../scripts/hamcomp-workspace-image.sh;
  };
in
{
  options.helix.hamcomp.workspace.enable =
    lib.mkEnableOption "hamComp's fixed-size 20 GiB NVMe workspace image";

  config = lib.mkIf cfg.enable {
    systemd = {
      services.helix-hamcomp-workspace-image = {
        description = "Create hamComp's fixed-size workspace image (once)";
        unitConfig.ConditionPathIsMountPoint = nvme;
        after = [ "${utils.escapeSystemdPath nvme}.mount" ];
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
