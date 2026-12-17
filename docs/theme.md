# Helix Graphite theme family

Graphite + Fern is Helix's repository-owned dark appearance policy: layered
graphite surfaces, restrained fern-green interaction states, readable neutral
text, and distinct amber/red warning states. It uses maintained Breeze
components rather than a theme-store stack, excessive transparency, or a new
theme engine.

Fern is the default. Every theme lives in `config/theme/palettes.nix`: its name,
description, whether `helix-theme random` may pick it, and eight colour roles
(accent, bright accent, deep accent, selection, and four surface steps), plus
the neutral `base` colours shared by all themes. Fern's values: `#0B0D0C` deep canvas,
`#181C19` primary surface, `#232824` raised surface, `#303832` hover surface,
`#3A443C` border,
`#E4E8E5` primary text, `#AEB8B1` secondary text, `#7E8981` muted text,
`#67B87A` primary green, `#81C995` active green, `#3E7650` deep green,
`#315E3E` accessible selection green, `#D6AD63` warning, and `#D77A78` error.

The generated family adds restrained Petrol, Plum, Oxide, Amber, and Rosewood
siblings plus an intentionally violent yellow/red/black/white Hot Dog Stand
variant. Geometry, fonts, Breeze widgets/decorations, borders, and shadows are
shared. Select one without root:

```bash
helix-theme list
helix-theme current
helix-theme petrol
helix-theme random
```

At each graphical login, Helix automatically chooses a different theme from the
civilized pool: Fern, Petrol, Plum, Oxide, Amber, or Rosewood. The theme used by
the previous login is excluded from the draw, so the appearance genuinely
changes each time. Hot Dog Stand is never selected automatically; if it was
chosen manually, the next login returns to one of the six civilized themes.
Plasma performs the draw from its session autostart.

The current choice is persisted in `~/.local/state/helix/theme`. Manual
`helix-theme NAME` commands still work normally during a session, and
`helix-theme random` performs the same non-Hot-Dog, different-from-current draw
on demand. Switching updates Plasma, Konsole, Ghostty Main, Fuzzel, Zed, the
wallpaper, and AdwSteamGtk custom CSS. Running Steam is never killed;
restart it when convenient to see new CSS. `helix-apply-theme` remains a Fern
compatibility command.

## Desktop integration

Plasma, Qt applications, Dolphin, settings, dialogs, panel surfaces, launcher,
tray, notifications, and task states use the active `Helix Graphite` KDE colour
scheme with Breeze rendering.

Plasma's own surfaces come from the **Helix Plasma Style** (`config/plasma/desktoptheme/helix`, applied at login). It
replaces `breeze-dark` because that style ships a fixed `colors` file (Window background `#202326`, a blue-grey) which
overrides the active scheme on every Plasma surface, so the panel looked like stock KDE whatever palette was chosen. The
Helix style has no `colors` file, so the panel, popups and tooltips take the active palette's own surface, text and
highlight colours (warm graphite under Oxide, and so on); a static check requires that it stays that way. It also quiets
the task-button chrome: no tiles at all; state is a 2 px line on the panel's top edge (muted focus colour for the focused window,
a much dimmer neutral line for running ones, nothing for launchers that are not running). It overrides only `widgets/tasks`; everything else falls
back to Plasma's default style, except `widgets/panel-background`, which is regenerated with square corners, a solid fill and no shadow so the panel meets adjacent windows in a clean edge (every margin and size hint is untouched, so geometry does not change). Breeze also remains the icon, cursor, widget,
and KWin decoration family. Active windows gain the selected theme's restrained
blend/focus cue, inactive windows recede, and Breeze uses a small border with
conservative outline and shadow settings. The existing Plasma panel layout
remains mutable and is not rearranged.

The desktop uses its existing local scalable SVG. A separate 4K vector
`lockscreen.svg` gives the wake/lock screen a restrained double-helix emblem,
subtle curves and a dark graphite canvas in the active palette. It contains
no text, hostname, clock or date. `helix-theme` sets the native image wallpaper
plugin and its image in `kscreenlockerrc`, and disables the native clock and
media controls using the Plasma screen locker appearance settings. The
upstream authentication controls, accessibility and locking/security policy
remain intact; see the minimal presentation section below. SDDM uses the same artwork
in canonical Fern and disables its clock; its native login UI is retained. GTK 3/4 use maintained Breeze-Dark, Breeze Dark icons, and the native
appearance preference derived from the active palette (dark for regular themes,
light for Hot Dog Stand); no global GTK or Qt environment override is set.

Ghostty has eight repository-owned profiles, each a palette and a font: Main
(JetBrains Mono), Moss (Maple Mono), Slate (Iosevka), Ember, Tide, Dusk, Sand
and Frost (Monaspace Neon, Argon, Xenon, Krypton and Radon). One table in
`desktop/ghostty.nix` drives everything below; add a profile by adding a file
in `config/ghostty/profiles` and a table entry.

- **Default profile:** in Plasma, launch **Ghostty Profile** or press
  `Meta+Shift+Return` to switch the default font and palette live. Main follows
  the current Helix theme, so `helix-theme` updates it; any other choice is
  recorded in `~/.config/ghostty/profile-name` and survives theme changes and
  logins until Main is chosen again.
- **New surfaces:** every split, tab or window after the first gets a random
  profile's colours before Bash starts. This runs inside the new PTY, so it
  needs no compositor hooks. The font stays the default profile's.
- **This surface:** run `ghostty-theme` inside any split or tab to pick its
  colours from the menu, or `ghostty-theme NAME` directly. Ghostty's right-click
  menu cannot be extended with custom entries, so this is a command. A matching Konsole colour scheme/profile is installed and selected
when the applicator runs in Plasma. VS Code uses built-in Default Dark Modern
syntax colours with owned workbench surface, selection, focus, and status
colours. Zed keeps its built-in "One Dark" theme for syntax highlighting and
gets the same treatment through its own `experimental.theme_overrides`
setting: surfaces, borders, text, the accent/success colour, and error/warning
follow the current theme the same way VS Code's workbench colours do. Browser
chrome uses the graphite base where policy supports it. Dark Reader remains
available without fragile per-site CSS.

Obsidian remains per-vault: select its Dark base colour scheme when necessary.

Steam does not inherit KDE colours. NixOS therefore installs the maintained
AdwSteamGtk wrapper and a repository-owned Graphite custom-colour file.
Applying it remains an explicit runtime operation because the upstream tool
patches mutable Steam client files, requires a network connection to retrieve
the skin, and may need to be rerun after a Steam update. Close Steam completely,
then run:

```bash
helix-apply-steam-theme
```

The helper refuses to run while Steam is open, selects the upstream OLED base,
disables rounded elements, uses conventional window controls, and enables the
repository-owned colour override when the AdwSteamGtk settings schema is
available. Launch AdwSteamGtk from Plasma to change or uninstall the skin.
Store, Community, and profile web pages remain controlled by Steam and cannot
be recoloured by this mechanism.

## Lock and login qualification

Before promoting this change, use the normal isolated qualification workflow,
not the active production checkout. In a candidate session apply Fern and
Petrol with `helix-theme`, lock and unlock after each, confirm the matching
artwork and absence of clock/date/hostname, then suspend and resume. Confirm
that the native password prompt, wrong-password feedback, keyboard input,
and successful unlock still work. Check cold SDDM login separately. The artwork remains unblurred while the prompt is visible. Do not promote on visual inspection alone.
The ordinary theme applicator owns these appearance keys at login; changing
back to an older system generation does not itself undo mutable user settings.
Use System Settings > Screen Locking > Appearance to reset them if needed.

## Minimal authentication presentation

The repository's greeter package copies the pinned Plasma desktop shell data
and Breeze SDDM theme at build time, then applies exact-match presentation
patches. It has higher priority in the NixOS system profile than the original
shell data, and its real store share directory is prepended to the session's
XDG_DATA_DIRS for KPackage discovery. Preview with the canonical package path,
not the merged system-profile directory (KPackage rejects its external
symlinks). Plasma binaries, the locker executable, PAM and session policy
are not replaced. A missing or changed upstream QML anchor fails the build.

The single-user avatar and large action row are hidden in the normal prompt.
The password control and its native error handling are unchanged. The
wallpaper reveal no longer runs the full-screen blur shader. A compact power
button at bottom left remains visible when its native actions are available.
Both cold login and locked sessions expose restart and shutdown when the
native backend permits them. In the locker the existing SessionManagement
API is capability-gated; a greeter-local confirmation dialog precedes the
native logout/restart or logout/shutdown request. No sudo, polkit overrides,
new privileges or shell commands are introduced. Sleep, hibernate and switch
user retain their original capability checks. The
alternate-user login path and keyboard/session controls remain accessible.

Qualification must confirm that the running KPackage loader selects the
patched shell files (not just that they exist in the system profile). Test
idle/reveal, correct and incorrect passwords, Escape, keyboard-only navigation,
opening/dismissing the power menu and its confirmation dialog, suspend/resume,
multi-user/alternate-user login and SDDM. The Plasma SessionManagement test
backend (PLASMA_SESSION_GUI_TEST=1) can exercise restart/shutdown requests
without performing them. Never assume that this disables the locker's direct
sleep/hibernate methods or SDDM power actions. Do not test destructive power
actions with unsaved work.
Retain the previous boot generation and use an attended isolated promotion
only after these checks. No automatic deployment.

## Belligerent Simplicity — Dolphin

The interface-complexity pass is independent of the seven colour palettes.
See [Dolphin presentation](dolphin-presentation.md) for mode behavior,
ownership and qualification.

## How themes are rendered

`packages/helix-theme-family.nix` passes `palettes.nix` as JSON to
`scripts/generate-theme-family.py`, which renders the templates in
`config/theme/templates`. Templates mark each themed value explicitly as
`@role@`, `@role:lower@`, `@role:bare@` (hex without `#`, as Fuzzel uses),
`@role:rgb@` or `@role:rgb_spaced@`, plus `@scheme@` and `@name@`, so a colour
that merely equals a Fern value is never rewritten. `helix-theme`'s list,
accepted names, scheme names and random pool are all derived from
`palettes.nix`; adding a theme means adding one entry there. Ghostty Main is the
Fern rendering of the Ghostty template, and the per-surface colour sequences
are generated from each Ghostty profile file. Every chooser and prompt runs
through `helix-menu`, which uses the current theme's Fuzzel configuration.

## Ownership and mutable state

`desktop/theme.nix` owns packaging, SDDM, deployment, and the KDE login
autostart that rotates among civilized themes; each login applies exactly one
theme. The same login script also force-writes Plasma's performance baseline
(animations, compositor effects, splash, tearing, Baloo indexing) every time,
so a change made through System Settings does not outlive the next login.

The screen-edge glow (the approach hint before an auto-hidden panel appears)
is disabled with the native KWin `[Plugins] screenedgeEnabled=false` setting.
The theme applicator also explicitly unloads the running `screenedge` effect
through KWin's D-Bus interface: reconfigure alone was insufficient on Helix.
A failed live unload is non-fatal; the persisted setting remains. This affects
the visual hint at all screen edges, not the underlying panel or edge activation.
To inspect the live state:

```bash
busctl --user call org.kde.KWin /Effects org.kde.kwin.Effects isEffectLoaded s screenedge
```

Expected: `b false`. This tweak uses stock KDE and is independent of the
parked Dolphin presentation experiment.
Theme application updates selected KDE keys and merges only repository-owned
GTK and Zed keys (`theme` and `experimental.theme_overrides`; Zed's
`agent_servers`, set separately by `helix-zed-agent-setup`, is untouched).
`desktop/ghostty.nix` deploys Ghostty; `desktop/fonts.nix` remains the sole
font owner.

Plasma panel geometry, widget order, desktop icon layout, per-monitor geometry,
and application-specific settings remain mutable user state. This preserves the
working layout and avoids introducing Home Manager or plasma-manager for visual
settings the current architecture already handles cleanly.

Inspect or force the current theme with:

```bash
helix-theme current
helix-theme random
helix-apply-theme --force
```

To preview without selecting a persistent boot generation, run
`./scripts/rebuild.sh test`, then use `helix-theme NAME`. Apply persistently with
`./scripts/rebuild.sh switch`. Roll back the system generation with
`sudo nixos-rebuild switch --rollback`; ordinary Breeze Dark can be selected
temporarily with `plasma-apply-colorscheme BreezeDark` and
`plasma-apply-desktoptheme breeze-dark`.

## Appearance Authority

See [Appearance Authority](appearance-authority.md) for the v1 palette contract,
managed-state verification, repair and physical qualification procedure.
