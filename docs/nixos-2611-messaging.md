# NixOS 26.11 messaging compatibility — proposed change

The exact pinned release 3fa8acbc070dd90e4fca0ddf94ed5d7a891c889b removes Pidgin because it uses GTK2. Canonical production evaluation and the core, desktop and emulation invariant groups all failed on that same package alias (migration CI run [47733836616](https://github.com/tristanmcmahon/nixos-helix/actions/runs/47733836616)). Pidgin and Signal were deliberate Alpha 3 additions, not expendable packages.

This draft substitutes two maintained native packages from the same reviewed Nixpkgs release: Gajim 2.7.0 (GTK4, XMPP/Jabber, pinned recipe [here](https://github.com/NixOS/nixpkgs/blob/3fa8acbc070dd90e4fca0ddf94ed5d7a891c889b/pkgs/by-name/ga/gajim/package.nix)) and KDE Konversation (IRC, [recipe](https://github.com/NixOS/nixpkgs/blob/3fa8acbc070dd90e4fca0ddf94ed5d7a891c889b/pkgs/kde/gear/konversation/default.nix)). Signal remains unchanged. Do not import an end-of-support Nixpkgs tree, reintroduce GTK2, add a third-party packaging system, or enable insecure-package exemptions to rescue a single GUI app.

This is **not full protocol or feature parity**. Pidgin also supports Bonjour, Gadu-Gadu, GroupWise, Sametime, SILC, SIMPLE and Zephyr (and optional plugins); neither client is a universal replacement. No configured accounts or required protocol inventory has been independently observed. Owner acceptance of the proposed XMPP/IRC split remains a pre-activation gate; if another protocol is needed, choose and qualify its replacement before retiring Pidgin. Do not interpret a green build as messaging acceptance.

Preserve all existing user state, including the Pidgin profile (normally ~/.purple), logs, custom plugins and credentials. Do not read or export credential-bearing configuration into CI or Git. The existing home backup coverage remains intact; verify backup freshness and recoverability before any attended application migration. No automatic import, deletion, autostart, account sign-in, firewall exposure, service or mutable-state migration is introduced. Existing generation 83 remains unchanged; do not rely on golden generation 82 as the sole protection of mutable data.

Qualification:
1. Evaluate the canonical system and all original invariant groups, updating only explicit package expectations for the disclosed substitution.
2. Build the two new native package outputs, check executable and desktop entries and absence of autostart. Full closure checks still require Signal and both replacements.
3. Owner verifies needed protocols and authorizes the substitution before merge/activation; attended launch and test using a non-sensitive test account or owner-controlled account, confirm connectivity and required workflow, without changing the old profile. Mark unsupported or untested protocols explicitly.
4. Preserve all recovery protections and the existing release compatibility floor. No production activation, reboot, GC, or migration of user state is authorized by this PR.
