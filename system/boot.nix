_:

{
  boot.supportedFilesystems = [ "cifs" ];

  boot.loader = {
    systemd-boot = {
      enable = true;
      # Applies independently to the main profile and to each named profile
      # (golden, any qualification candidate) -- confirmed by fixture against
      # the real builder: lowering this never drops a kernel/initrd a named
      # profile still needs, even when a pruned main-profile generation shares
      # its closure with one. 2 keeps exactly "production + previous
      # generation" for the main profile; golden and any candidate keep their
      # own small generation counts regardless. See docs/boot-menu.md.
      configurationLimit = 2;
    };
    efi.canTouchEfiVariables = true;
    timeout = 5;
  };

  powerManagement.enable = true;
}
