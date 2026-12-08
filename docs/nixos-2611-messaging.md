# NixOS 26.11 messaging compatibility — owner-approved retirement

The pinned Nixpkgs release 3fa8acbc070dd90e4fca0ddf94ed5d7a891c889b removed Pidgin because it uses GTK2. Canonical production evaluation and the core, desktop and emulation invariant groups originally failed on that package alias ([CI run 47733836616](https://github.com/tristanmcmahon/nixos-helix/actions/runs/47733836616)).

The first migration proposal replaced Pidgin with Gajim and Konversation. The owner subsequently confirmed on 2026-12-09 that Pidgin is unused and instructed its removal without replacement. This supersedes the earlier proposal and its protocol-acceptance gate. Neither replacement is installed. Signal Desktop remains unchanged and must retain its executable, desktop entry and no-autostart checks. No other application or security policy is changed.

The declared Pidgin package and active-closure expectations are removed; the checks require its absence. Existing user data, including any ~/.purple profile, logs and credentials, are not modified or deleted. No old Nixpkgs imports, compatibility packages, services, mutable-state migration or new autostart entries are introduced. Historical recovery closures remain intact and may contain Pidgin. No production activation, reboot or garbage collection is authorized.

The previous migration commit b1aaa8dfdb5d23b3f008b0b51f7ce8ee1e661106 passed standard CI, greeter, emulation and canonical derivation qualification with the proposed replacements. Requalify the exact new commit without them; do not transfer previous CI results to the new closure.
