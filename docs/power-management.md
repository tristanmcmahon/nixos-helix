# Desktop power management

Helix owns the AC automatic suspend policy declaratively through `desktop/power-management.nix`. Plasma PowerDevil 6.6.6 (26.05) and 6.8.3 (26.11) both use `powerdevilrc`, group `[AC][SuspendAndShutdown]`:

- AutoSuspendAction=1 (Sleep)
- AutoSuspendIdleTimeoutSec=1800 (30 minutes; seconds, not milliseconds)
- SleepMode=1 (suspend to RAM, not hybrid sleep or suspend-then-hibernate)

See the exact [6.6.6 schema](https://github.com/KDE/powerdevil/blob/v6.6.6/PowerDevilProfileSettings.kcfg), [action enums](https://github.com/KDE/powerdevil/blob/v6.6.6/daemon/powerdevilenums.h), [idle implementation](https://github.com/KDE/powerdevil/blob/v6.6.6/daemon/actions/bundled/suspendsession.cpp), and [6.8.3 schema](https://github.com/KDE/powerdevil/blob/v6.8.3/PowerDevilProfileSettings.kcfg).

The NixOS module exposes the three keys in /etc/xdg/powerdevilrc using KConfig's per-entry immutable flag. This is a system-wide policy, intentionally not editable in the GUI until the declaration is changed. It does not replace ~/.config/powerdevilrc or remove legacy powermanagementprofilesrc; other groups, profiles and keys remain writable. No timer, new daemon, forced suspension, inhibitor override or user-home activation script is introduced. The standard /etc/xdg configuration search directory is already supplied by NixOS and is asserted in the evaluated session environment.

Incident 2026-12-09: writes to the legacy file and a PowerDevil restart did not establish effective settings; the owner read all three current-schema keys as UNSET. UNSET does not mean automatic suspend was disabled: compiled defaults and inhibitors still matter. The actual cause of missed idle suspend remains unproved.

After an explicitly authorized activation, log out and back in once (or reboot during a separate attended qualification) so PowerDevil loads the newly installed system policy. Do not automatically restart Plasma or PowerDevil during a build. Confirm the actual PowerDevil user service is active and its process environment includes /etc/xdg. Check all three effective values with kreadconfig6 --file powerdevilrc --group AC --group SuspendAndShutdown --key KEY --default UNSET. The focused Nix test checks effective precedence over conflicting user and look-and-feel values and verifies unrelated user preferences remain editable. It is not proof of idle detection.

Physical acceptance: leave an otherwise idle logged-in AC session undisturbed for more than 30 minutes with no intentional inhibitor; confirm actual sleep and clean resume, collect the kernel suspend entry/exit and PowerDevil/logind journal evidence. Also check an intentional media/game inhibitor remains respected. If sleep does not occur, inspect inhibitors, actual session idle state, PowerDevil logs and kernel sleep results before changing policy. Do not treat manual systemctl suspend as proof of the automatic path.
