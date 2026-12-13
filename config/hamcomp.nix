# hamComp discovery worker host facts. hamComp owns the application; Helix owns
# only the identity, mount, containment and gate described here.
let
  infernalnexus = import ./infernalnexus.nix;
in
rec {
  user = "hamcomp-discovery";
  group = user;
  # Fixed so the SMB mount, nftables and acceptance checks can name the
  # identity without resolving it at boot.
  uid = 3401;
  gid = 3401;

  # The worker sees only this mount: a dedicated SMB account whose server-side
  # ACL grants access to this one subtree. It never receives the owner's nas1
  # mount, which maps every file to tristan and is world-readable.
  mountPoint = "/mnt/hamcomp-discovery";
  source = "//${infernalnexus.host}/nas1/data/hamcomp/autonomy/discovery";
  credentialsFile = "/etc/nixos/secrets/hamcomp-discovery-smb";

  # Host-authority files. The worker identity cannot write /etc.
  stateDirectory = "/etc/hamcomp";
  qualificationMarker = "${stateDirectory}/discovery-qualified";
  changeFreeze = "${stateDirectory}/change-freeze";

  # Only the pinned resolver and the addresses the egress hosts resolve to
  # right now are reachable. GitHub's API sits on rotating cloud addresses (a
  # static range list failed the first attended probe: DNS returned
  # 4.237.22.34), so the egress set is refreshed from DNS by root before each
  # start, restricted to public addresses, and expires. A resolution failure
  # leaves the set empty and the worker defers.
  resolver = infernalnexus.host;
  # GitHub for discovery and README research; Wikipedia for cited review scores
  # (owner-approved 2026-12-13). Each resolves to a timeout-bound allow-set.
  egressHosts = [
    "api.github.com"
    "en.wikipedia.org"
  ];
  ollamaPort = 11434;

  # Admission thresholds. The worker defers rather than disrupt the owner.
  maxLoad1 = 4;
  minAvailableMemoryMiB = 4096;
  maxGpuUtilisationPercent = 20;
  maxGpuMemoryMiB = 4096;
  # Interactive or latency-sensitive programs whose presence blocks a tick.
  busyProcesses = [
    "gamescope"
    "retroarch"
    "pcsx2-qt"
    "rpcs3"
    "shadps4"
    "reaper"
    "dolphin-emu"
  ];
  # Prefix the default route's gateway must have (the home LAN, not a hotspot).
  lanGatewayPrefix = "192.168.1.";
}
