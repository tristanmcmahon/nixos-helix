context:
let
  inherit (context) config lib;
  hc = import ../../config/hamcomp.nix;
  enabled =
    (import <nixpkgs/nixos> {
      configuration = {
        imports = [ ../../configuration.nix ];
        helix.hamcomp.workspace.enable = true;
        helix.hamcomp.discovery = {
          enable = true;
          inference.enable = true;
          timer.enable = true;
        };
      };
    }).config;
  service = enabled.systemd.services.hamcomp-discovery.serviceConfig;
  dedicatedMount = builtins.head (
    builtins.filter (mount: mount.where == hc.mountPoint) enabled.systemd.mounts
  );
  asList = value: if builtins.isList value then value else [ value ];
in
# Production Helix ships the worker declared but inert.
assert !config.helix.hamcomp.discovery.enable;
assert !config.helix.hamcomp.discovery.timer.enable;
assert !(builtins.hasAttr "hamcomp-discovery" config.systemd.services);
assert !(builtins.hasAttr "hamcomp-discovery" config.systemd.timers);
assert !(builtins.hasAttr "hamcomp-discovery" config.users.users);
# Ollama is cloud-disabled so inference can ever be admitted.
assert config.services.ollama.environmentVariables.OLLAMA_NO_CLOUD == "1";
# The owner's nas1 mount is untouched: still tristan's, never the worker's.
assert !(builtins.any (mount: mount.where == hc.mountPoint) config.systemd.mounts);
# Enabled: the identity, containment and gate are all structurally present.
assert enabled.users.users.${hc.user}.uid == hc.uid;
assert enabled.users.users.${hc.user}.isSystemUser;
assert enabled.users.users.${hc.user}.extraGroups == [ ];
assert service.User == hc.user;
assert service.NoNewPrivileges;
assert service.CapabilityBoundingSet == "";
# Egress is enforced by the root-owned nftables table, refreshed from DNS by
# root before every start; the worker identity cannot widen it.
assert lib.hasInfix "hamcomp-discovery.nft"
  enabled.systemd.services.hamcomp-discovery-egress.serviceConfig.ExecStart;
assert builtins.any (lib.hasInfix "hamcomp-discovery-egress-refresh") (asList service.ExecStartPre);
assert service.ProtectSystem == "strict";
assert service.ReadWritePaths == [ hc.mountPoint ];
assert builtins.elem "-/mnt/infernalnexus" (asList service.InaccessiblePaths);
assert builtins.elem "-/mnt/games_nvme" (asList service.InaccessiblePaths);
assert lib.hasPrefix "+" service.ExecCondition;
assert lib.hasInfix "hamcomp-discovery-gate" service.ExecCondition;
assert lib.hasInfix "discovery-inference" service.ExecCondition;
assert service.SuccessExitStatus == 2;
assert builtins.elem "hamcomp-discovery-egress.service"
  enabled.systemd.services.hamcomp-discovery.requires;
# Credentials and marker live outside the store and the worker's reach.
assert !(lib.hasInfix "/nix/store" hc.credentialsFile);
assert hc.qualificationMarker == "/etc/hamcomp/discovery-qualified";
# The dedicated mount is not the owner's: other credentials, its own subtree.
assert lib.hasInfix "credentials=${hc.credentialsFile}" dedicatedMount.options;
assert lib.hasSuffix "/data/hamcomp/autonomy/discovery" hc.source;
# No timer unless explicitly enabled.
assert enabled.systemd.timers.hamcomp-discovery.timerConfig.OnUnitActiveSec == "6h";
# The workspace image is off by default and, when on, is a loop-mounted ext4 file
# on games_nvme created by a one-shot that never touches an existing image.
assert !config.helix.hamcomp.workspace.enable;
assert !(builtins.hasAttr "helix-hamcomp-workspace-image" config.systemd.services);
assert !(builtins.any (mount: mount.where == "/mnt/hamcomp-workspace") config.systemd.mounts);
assert enabled.helix.hamcomp.workspace.enable;
assert builtins.any (
  mount:
  mount.where == "/mnt/hamcomp-workspace"
  && mount.what == "/mnt/helix_ssd_a/.hamcomp-workspace.img"
  && lib.hasInfix "loop" mount.options
  && lib.hasInfix "nodev" mount.options
) enabled.systemd.mounts;
assert
  enabled.systemd.services.helix-hamcomp-workspace-image.unitConfig.ConditionPathIsMountPoint
  == "/mnt/helix_ssd_a";
true
