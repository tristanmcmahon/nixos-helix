# Firefox Appearance Authority

Native Firefox theme colors from the published Helix palette; no chrome CSS,
layout changes, site access or content scripts. Six normal palettes preserve
the accepted mapping. Hot Dog Stand uses dark foregrounds on bright surfaces.

The extension requests only theme and nativeMessaging. A browser-owned Python
host reads the bounded palette contract, accepts no commands, opens no network
sockets, and watches atomic pointer replacement with inotify. It exits when
the browser closes its pipe. Existing browser policies are preserved.

## Qualification

2026-12-13 NZDT: operator ran the two original fixtures successfully, loaded
the temporary extension, and accepted live changes including Hot Dog Stand
and Rosewood. CI and Greeter Presentation passed at 2f93491. All seven real
generated contracts are now exercised by the theme fixtures. This is not
physical rendering qualification for all seven palettes.

## Signing and adoption

Run scripts/firefox-theme-package.sh from the reviewed candidate. It produces
a deterministic ZIP containing only manifest.json and background.js. Upload
it through https://addons.mozilla.org/developers/ as a self-distributed
(unlisted) add-on. No API credentials belong in the repository. Download the
signed XPI. Put it at config/theme/firefox/signed.xpi and record its SHA-256
(hex digest plus newline) in config/theme/firefox/signed.sha256. Review and
commit both together. The Nix module verifies the hash and reviewed payload;
Firefox itself verifies the signature. Without the pair the native host is
packaged but neither the browser registration nor extension policy is activated. No signing bypass.

After CI and the normal isolated deployment, confirm the installed system
host package. Remove the temporary add-on and run
scripts/firefox-theme-cleanup.sh to remove only the unchanged live preview
and its user-scoped manifest. The Firefox wrapper installs the managed symlink on
launch; cleanup preserves that symlink if it already exists.
Restart Firefox normally, confirm the signed extension is enabled, and
inspect live Fern, Petrol, Plum, Oxide, Amber, Rosewood and Hot Dog Stand.
Restore the prior palette. Verify the default interface, extensions and
website behavior. No system reboot needed. Private windows are outside scope.

helix-theme --check checks the installed host package and, when signed, the user registration; it reports
signing/adoption state. Actual Firefox connection and rendering are explicitly
unverified; no fabricated live PASS. Before removing the preview, ensure
the signed policy and host are deployed. If adoption fails, retain or reload
the isolated preview. Removing the signed artifact and its hash in a reviewed
change withdraws managed installation; verify browser behavior on restart.

## Optional local tab strip (without an extension)

For an operator who wants only the tab strip to meet the Plasma panel's surface,
`python3 scripts/firefox-panel-palette.py '/exact/firefox/profile/path'` installs
a local, opt-in userChrome.css import and links its palette to
`$XDG_CONFIG_HOME/helix/theme/current/palette.css` (~/.config by default).
Use the Profile Directory shown in about:support and enable
`toolkit.legacyUserProfileCustomizations.stylesheets` in about:config.
Restart Firefox normally. No NixOS activation or extension signing is required.

This matches the published surface role, keeps Firefox's selected-tab styling
and the existing seam fix, and does not style web content. Firefox reads the
current palette on browser startup: changing the palette during a session
requires another Firefox restart. The signed native adapter remains the route
for live theme switching; do not combine the two approaches. userChrome.css
is an unsupported Firefox customization and may need adjustment after updates.
Actual rendering and the seam must be checked at the desk.

The installer preserves existing CSS, creates a backup when changing it, and
refuses conflicting files. To opt out, remove only the import line marked
`Helix panel palette` from userChrome.css (or restore the backup if no other
edits have been made), then restart Firefox. The two unused Helix CSS files
may also be removed from the profile chrome directory.
