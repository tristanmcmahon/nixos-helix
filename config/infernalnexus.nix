let
  host = "192.168.1.8";
  nas1 = "/mnt/infernalnexus/nas1";
  # The NAS's own service tooling keeps its service-state archives in
  # /volume1/nas1/data/backups; over the nas1 share that is this directory.
  # Every Helix backup lives beside them, each in its own subdirectory, so
  # that tooling's retention (which only touches its own state archives) and
  # Helix's never meet.
  backupRoot = "${nas1}/data/backups";
in
{
  inherit host;
  credentialsFile = "/etc/nixos/secrets/infernalnexus-smb";
  user = "tristan";
  group = "users";
  smbPort = 445;
  smbVersion = "2.0";
  security = "ntlmssp";
  mountTimeout = "15s";
  idleTimeout = "10min";

  backups = {
    # Nightly backups keep the two newest copies, Helix's and the NAS's own alike.
    keep = 2;
    restic = "${backupRoot}/helix-restic";
    reinstall = "${backupRoot}/helix-reinstall";
  };

  # Acceptance floor for "the ROM archive is populated" (helix-roms-check).
  romsMinPlatforms = 5;
  romsMinFiles = 100;

  shares = {
    nas1 = {
      source = "//${host}/nas1";
      mountPoint = nas1;
    };
    # The authoritative ROM library lives in nas1/roms (DSM /volume1/nas1/roms:
    # 23 platform directories). The separate DSM shared folder "roms" holds only
    # a 0-byte placeholder, so mounting it showed an empty archive (found
    # 2026-12-12). Mounting the library's real path read-only fixes Helix
    # without moving, copying or deleting anything on the NAS; relocating the
    # data into the dedicated share is the owner's DSM decision. The subpath
    # mount keeps the same /mnt/infernalnexus/roms mount point for consumers.
    roms = {
      source = "//${host}/nas1/roms";
      mountPoint = "/mnt/infernalnexus/roms";
    };
  };
}
