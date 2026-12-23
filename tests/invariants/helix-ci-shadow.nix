# Helix CI shadow mode (increment 4, Operation Captive Power): the broker is
# the only key holder and mints read-only tokens; the network units reach
# GitHub and the LAN resolver only; the root shadow unit has no network; and
# nothing in shadow mode can write to GitHub. Evaluated with shadow mode
# forced on (production keeps it off until the owner's activation).
context:
let
  inherit (context) config lib;
  enabledSystem = import <nixpkgs/nixos> {
    configuration =
      { lib, ... }:
      {
        imports = [ ../../configuration.nix ];
        helix.ci = {
          enable = lib.mkForce true;
          platform.enable = lib.mkForce true;
          shadow.enable = lib.mkForce true;
        };
      };
  };
  enabled = if config.helix.ci.shadow.enable then config else enabledSystem.config;
  shadow = enabled.helix.ci.shadow;
  pkg = shadow.package;
  services = enabled.systemd.services;
  sc = name: services.${name}.serviceConfig;
  networked = [
    "helix-token-broker"
    "helix-ci-poll"
    "helix-ci-github-fetch@"
  ];
  failed = map (a: a.message) (builtins.filter (a: !a.assertion) enabled.assertions);
  brokerJson = pkg.brokerData;
  githubJson = pkg.githubData;
  readOnlyNames = [
    "contents"
    "metadata"
    "pull_requests"
  ];
  execStarts = lib.concatMap (name: lib.toList ((sc name).ExecStart or [ ])) shadow.units;
in
assert failed == [ ];
assert
  lib.sort lib.lessThan shadow.units == lib.sort lib.lessThan (
    builtins.filter (name: builtins.elem name shadow.units) (builtins.attrNames services)
  );
# H5: exactly one unit loads a credential, and it is the App key.
assert
  builtins.attrNames (lib.filterAttrs (_: unit: unit.serviceConfig ? LoadCredential) services) == [
    "helix-token-broker"
  ];
assert (sc "helix-token-broker").LoadCredential == [ "app-key:${shadow.keyFile}" ];
assert
  !(lib.any (
    line:
    lib.hasInfix "Authorization" line
    || lib.hasInfix "extraHeader" line
    || lib.hasInfix "extraheader" line
  ) execStarts);
# Shadow mode can never write: every permission is read, and only three exist.
assert builtins.all (
  peer:
  builtins.all (level: level == "read") (builtins.attrValues peer)
  && builtins.all (name: builtins.elem name readOnlyNames) (builtins.attrNames peer)
) (builtins.attrValues brokerJson.peers);
assert !(lib.any (peer: peer ? checks) (builtins.attrValues brokerJson.peers));
assert
  lib.sort lib.lessThan (builtins.attrNames brokerJson.peers) == [
    "helix-ci-github"
    "helix-ci-poll"
  ];
# Only the enrolled recipes' repository ids, by number.
assert
  lib.sort lib.lessThan brokerJson.repository_ids
  == lib.sort lib.lessThan (lib.mapAttrsToList (_: r: r.repoId) enabled.helix.ci.package.recipes);
assert githubJson.authors == shadow.authorIds;
# The broker socket: its peers' group only; the group holds exactly the peers.
assert enabled.systemd.sockets.helix-token-broker.socketConfig.SocketMode == "0660";
assert enabled.systemd.sockets.helix-token-broker.socketConfig.SocketGroup == "helix-ci-peers";
assert
  lib.sort lib.lessThan (
    builtins.attrNames (
      lib.filterAttrs (
        _: user: builtins.elem "helix-ci-peers" (user.extraGroups or [ ])
      ) enabled.users.users
    )
  ) == [
    "helix-ci-github"
    "helix-ci-poll"
  ];
# The network units never join the CI groups that can read job state.
assert
  !(lib.any (name: builtins.elem "helix-ci" (enabled.users.users.${name}.extraGroups or [ ])) [
    "helix-ci-broker"
    "helix-ci-poll"
    "helix-ci-github"
  ]);
# Every network unit is a peer except the broker itself.
# Network units: public IPv4 only, names through nscd's socket (no resolver
# address, no IPv6, no private range); every other ceiling as for CI.
assert builtins.all (
  name:
  let
    s = sc name;
  in
  !(s.PrivateNetwork or false)
  && s.IPAddressDeny == pkg.networkDeny
  && !(s ? IPAddressAllow)
  && builtins.elem "::/0" s.IPAddressDeny
  && builtins.elem "192.168.0.0/16" s.IPAddressDeny
  && builtins.elem "localhost" s.IPAddressDeny
  &&
    s.RestrictAddressFamilies == [
      "AF_UNIX"
      "AF_INET"
    ]
  && s.CapabilityBoundingSet == ""
  && s.NoNewPrivileges
  && s.ProtectSystem == "strict"
  && s.ProtectHome
  && s.PrivateTmp == "disconnected"
  && s.ProtectProc == "invisible"
  && s.LimitCORE == 0
  && s ? LimitFSIZE
  && s ? MemoryMax
  && s.MemorySwapMax == "0"
  && s.User != "root"
  && !(s ? DynamicUser)
  # No root step in a network unit (review of #265, B1).
  && !(s ? ExecStartPre)
  && !(lib.hasPrefix "+" (toString s.ExecStart))
  && (if s.Type == "oneshot" then s ? TimeoutStartSec else s ? RuntimeMaxSec)
) networked;
# The download sees only its own request and download directory.
assert (sc "helix-ci-github-fetch@").TemporaryFileSystem == [ "/var/lib/helix-ci:ro" ];
assert (sc "helix-ci-github-fetch@").BindPaths == [ "/var/lib/helix-ci/scratch/%i/spool/download" ];
assert
  (sc "helix-ci-github-fetch@").BindReadOnlyPaths == [
    "/var/lib/helix-ci/scratch/%i/spool/request.json"
  ];
assert !((sc "helix-ci-github-fetch@") ? SupplementaryGroups);
# The root shadow unit: no network, four capabilities, nothing else;
# CAP_FSETID keeps the spool's setgid bit (review B2).
assert (sc "helix-ci-shadow").PrivateNetwork;
assert (sc "helix-ci-shadow").IPAddressDeny == "any";
assert (sc "helix-ci-shadow").RestrictAddressFamilies == [ "AF_UNIX" ];
assert
  (sc "helix-ci-shadow").CapabilityBoundingSet == [
    "CAP_CHOWN"
    "CAP_FOWNER"
    "CAP_FSETID"
    "CAP_DAC_OVERRIDE"
  ];
assert (sc "helix-ci-shadow").NoNewPrivileges;
# The directories the poller writes are made by root, under a root-owned
# github/, by a unit with no network that the poller requires (B1).
assert (sc "helix-ci-github-dirs").PrivateNetwork;
assert (sc "helix-ci-github-dirs").User == "root";
assert
  (sc "helix-ci-github-dirs").CapabilityBoundingSet == [
    "CAP_CHOWN"
    "CAP_FOWNER"
  ];
assert builtins.elem "helix-ci-github-dirs.service" services.helix-ci-poll.requires;
assert
  (sc "helix-ci-poll").ReadWritePaths == [
    "/var/lib/helix-ci/github/queue"
    "/var/lib/helix-ci/github/state"
  ];
# The broker is outside `helix-ci-*`, so no platform drop-in (gaming
# condition, sleep conflict) can skip its socket-activated start (S7).
assert !(lib.hasPrefix "helix-ci-" "helix-token-broker");
# Timers never wake the machine and never re-fire at once after a skipped
# start (calendar, not inactivity); nothing in shadow mode keeps it awake.
assert builtins.all
  (
    name:
    let
      t = enabled.systemd.timers.${name}.timerConfig;
    in
    t.WakeSystem == false && t ? OnCalendar && !(t ? OnUnitInactiveSec)
  )
  [
    "helix-ci-poll"
    "helix-ci-shadow"
  ];
# Production: off until the owner's activation, which changes this line.
assert !config.helix.ci.shadow.enable;
true
