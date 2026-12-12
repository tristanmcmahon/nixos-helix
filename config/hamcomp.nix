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

  # Only the pinned resolver and GitHub's published API ranges are reachable.
  # Ranges come from https://api.github.com/meta ("api", 2026-12-12); the
  # per-address Azure entries are omitted because they rotate. A range that
  # moves makes the worker fail closed and defer, never widen.
  resolver = infernalnexus.host;
  githubV4 = [
    "192.30.252.0/22"
    "185.199.108.0/22"
    "140.82.112.0/20"
    "143.55.64.0/20"
  ];
  githubV6 = [
    "2a0a:a440::/29"
    "2606:50c0::/32"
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
