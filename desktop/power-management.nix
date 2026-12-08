{ lib, ... }:

{
  # PowerDevil 6 reads powerdevilrc, not the legacy powermanagementprofilesrc.
  # System-wide KConfig policy: only these three keys are immutable. User
  # display, brightness, buttons, other profiles and unrelated settings remain
  # user-owned. Inhibitors and the ordinary Plasma/logind sleep path remain.
  environment.etc."xdg/powerdevilrc".text = ''
    [AC][SuspendAndShutdown]
    AutoSuspendAction[$i]=1
    AutoSuspendIdleTimeoutSec[$i]=1800
    SleepMode[$i]=1
  '';

  # NixOS Plasma sets XDG_CONFIG_DIRS to include its look-and-feel defaults.
  # Explicitly retain the standard system configuration directory as well.
  environment.sessionVariables.XDG_CONFIG_DIRS = lib.mkAfter [ "/etc/xdg" ];
}
