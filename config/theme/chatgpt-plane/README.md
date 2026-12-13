# ChatGPT page preview (optional, independent)

This is a separate temporary Firefox extension. It follows the browser's existing
extension-supplied theme, which in Helix is populated by Appearance Authority.
No new native host, remote requests, credentials, storage, page-content reading,
or browser chrome changes. Permission is limited to the ChatGPT origin and
Firefox's theme API. Private tabs are skipped. The native palette adapter must
already be active for meaningful Helix colours.

Run `node config/theme/chatgpt-plane/test.cjs` from the checkout. In Firefox,
open about:debugging#/runtime/this-firefox and load this directory's manifest.json
as a temporary add-on. The page must be in its own dark mode. No restart needed
to try it. It only overrides candidate CSS custom colour tokens, not page
layout, text content, controls or navigation. Unknown/unused site tokens have
no effect; site updates may invalidate the mapping. Actual ChatGPT rendering
and CSS token names have not been inspected or physically qualified.

Change Helix palettes and inspect the ChatGPT page, including contrast, input,
buttons, links, code blocks and selections. Incompatible or light browser
themes are ignored. Saturated diagnostic surfaces fall back to a readable
dark background where needed. Remove the temporary add-on and reload the
ChatGPT tab to guarantee restoration. It does not persist after Firefox
restart; any permanent distribution must follow Mozilla signing. Do not
disable signing or automatically install this optional adapter.
