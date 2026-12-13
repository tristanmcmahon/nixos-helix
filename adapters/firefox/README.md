# Firefox Appearance Authority — attended prototype

Firefox Default / Device / Use Linux system theme is the baseline, not a third-party theme. The existing KDE/GTK portal contract is verified; actual Firefox chrome inheritance is not. Before loading, record the current palette and screenshot Firefox, rotate to a contrasting regular palette and inspect native chrome. Restore the original palette. Browser geometry, vertical tabs, toolbar arrangement, fonts and websites are out of scope.

## Development qualification (no production deployment)

From this branch, run:

```bash
nix-shell -p python3 nodejs --run 'python3 -m unittest discover -s adapters/firefox && node adapters/firefox/test-palette.cjs && python3 adapters/firefox/register.py'
```

In Firefox open about:debugging#/runtime/this-firefox, Load Temporary Add-on, choose adapters/firefox/extension/manifest.json. The initial theme colors are logged in extension Inspect console; compare before/after. Apply Fern, Petrol, Rosewood and Hot Dog Stand using helix-theme, confirm chrome follows in seconds, no restart, web pages keep system colour preference. Restore original palette. Verify new windows, menus, sidebar, unreadable text and removing the temporary extension (return to Default if needed). Firefox 157+ retains certain default UI highlights; this adapter does not promise to override them.

The native host accepts only palette requests, returns only validated v1 roles, never accesses tabs, cookies, browsing history, website DOM or network. It is started by Firefox, not a separate daemon. The extension polls through one native port every two seconds, keeps last valid theme, and automatically follows the atomic pointer. Explicitly loading the add-on opts into palette ownership until removed. Firefox API may override the default theme's gradients. No signing bypass, browser prefs changes, or profile writes. Temporary add-ons do not survive browser restart. Permanent installation requires signing and separate declarative native-host packaging; dev interpreter is a Nix store path and may be collected if unrooted. Remove registration with register.py --remove after removing temporary add-on. Native rendering qualification and permanent packaging/signing remain outstanding.

References: https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/theme/update and https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/manifest.json/theme .
