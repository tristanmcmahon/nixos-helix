# Desktop Prime — Plane composition

Operator approved the graphite/rosewood visual concept on 13 December 2026. Treat the reference as visual direction, not a literal replacement shell. Preserve the live application arrangement, identity, shortcuts, and all interaction.

## Composition

The combined hamYak candidate (#196) establishes the exact DP-3 3840 x 2160 lattice: x=1920; y=856 and 1532. Firefox fills the left half; a single Ghostty window with two existing panes fills the top-right; hamTunes occupies the middle; hamYak occupies the bottom. Keep all other canonical recall slots, focus and minimized states. Do not manufacture Ghostty panes. Do not change #196 or assume it is merged. The concept's global top bar, application labels, and shifted division are illustrative, not approved functional changes: retain current borderless screen-filling Plane arrangement unless a separately qualified design change is accepted.

## Visual contract

- Appearance Authority is the only colour source. This branch refines the existing Rosewood roles; other six palettes and the v1 contract are unchanged. Use surface for content, surfaceRaised for navigation/header, border for hairlines, text/textSecondary/textMuted for hierarchy, accent for focus, selection for selected surfaces. Keep semantic warnings/errors and artwork intact.
- Native application interface family Noto Sans (already installed and qualified in hamTunes), terminal JetBrains Mono (existing installed family). Verify availability through the pinned package set and local fontconfig. Do not change the user's explicit Ghostty profile without an opt-in. Do not change terminal contents or process state.
- Suggested logical spacing 4/8/12/16/24; 1 logical pixel separators, 32 logical pixel existing headers where feasible, 14 logical pixel body, 12 secondary, 20–24 main headings. Tune against actual 43-inch display and existing scaling; these are starting values, not forced across external pages.
- Square external edges, no duplicate borders, no shadows between tiled surfaces. Keep native focus indication and keyboard accessibility. No new persistent bar in the first pass. Align text baselines and existing internal headers where possible without fabricating redundant chrome.

## Implementation sequence

1. Build candidate theme assets in isolated worktree; test all seven generated contracts, verify contrast and the existing managed-state checks. Review Rosewood on actual screen before adopting. No automatic activation.
2. hamTunes: inspect current active development branch rather than assuming main is current. Use existing optional theme interface or a bounded palette contract adapter, keeping standalone defaults. Harmonize library, playback, queue surfaces, typography, album art alignment and separator rhythm. Preserve queue behavior, clickability, realtime volume and fixed slider geometry. Test mock first; then attended live test.
3. hamYak: work from current prototype branch; retain existing accepted palette and compact/full toggle. Align Signal and Google Chat header heights, padding, dividers, input baselines and typography without modifying messaging semantics, linked device, encryption, storage, or authentication. Reuse existing narrow presentation adapters. Do not touch browser profile data.
4. Firefox: use existing accepted native palette adapter where available (#195); it recolours browser chrome, not ChatGPT. Keep vertical tabs and actual navigation. ChatGPT page styling is a separate, optional, narrowly scoped and reversible local presentation adapter; never bypass extension signing, introduce new broad permissions, or promise permanent Firefox registration without evidence. Preserve site functionality and contrast; leave native page layout if a safe adapter is unavailable.
5. Ghostty: preview only supported presentation settings; use common palette when explicitly opted in, consistent font metrics/padding and understated split divider. No restarting or synthetic input to manufacture panes; no override of explicit profiles.
6. Compare actual before/after screenshots at the same geometry and scale. Test both existing shortcuts and return from Plane; verify geometry readback, no lost sessions, controls, keyboard access and helix-theme --check. Test another civilised palette then restore Rosewood. Record mismatches and actual evidence. No reboot, GC, deploy, merge, or golden changes merely for preview.

This branch refines Rosewood, parameterizes the shared canvas in generated assets, and adds a Main-profile Ghostty split divider and baseline padding refinement. Existing explicit Ghostty profiles remain selected. Independent hamTunes and hamYak candidates live on aesthetics/plane-composition in their respective repositories; local builds and physical acceptance are outstanding. Firefox chrome remains on its separate candidate. The separate optional ChatGPT dark-page preview is in config/theme/chatgpt-plane (its README documents the temporary add-on). It follows the existing Firefox native theme without a second palette source or native host; actual page tokens and rendering are not qualified.

## Coordinated local preparation

From a clean checkout of this candidate, run `bash scripts/plane-preview.sh`.
This creates a fresh private directory under ~/Projects, records three exact
revisions, builds the theme family and hamYak package, and runs the Helix
palette fixtures, page adapter fixtures and hamTunes offscreen tests. No live
settings are written. The generated music-mock.sh accepts any of the seven
palette IDs and runs against isolated XDG paths; it never starts Soloist.
The retained package and temporary extension can be inspected independently.
This is preparation, not a claim that the live desktop has been changed.
