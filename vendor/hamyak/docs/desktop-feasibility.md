# Native workspace feasibility

0.0.8 Firefox presentation is preserved as an experimental fallback, not the
product architecture. New standalone Qt/PySide6 workspace uses one native list
and one stacked conversation canvas. Google Chat is an isolated web engine
profile; Signal is a native pane calling the already-qualified local request
adapter. No QWebChannel, remote-page native bridge, cookie transfer, user-agent
spoof, sandbox override or credential scraping. The standalone app is a dev
prototype, not an installed Helix service.

First run `bash scripts/run-desktop.sh --probe`. This opens only the Google
authentication qualification window. Sign in directly if Google permits it.
Actual conversation view and successful outgoing/incoming Chat interaction
are the gate; a page load is not proof. Google's embedded browser restriction
may prevent sign-in; do not attempt to work around it by impersonating another
browser. See https://support.google.com/accounts/answer/7675428.
The separate profile persists under ~/.local/state/hamyak-lab/desktop/google.
No existing Firefox or Signal state copied, no account link operation.

If successful, close the probe, pause/close the Firefox hamYak Signal prototype
to avoid competing receives, and run `bash scripts/run-desktop.sh --app`.
Configure the Signal contact via Settings (local only), verify and connect.
Existing hamyak-lab/signal profile reused; existing executable pointer read
from local host registration. No re-link. Send is explicit and checked by the
existing adapter. No read receipts requested, no automatic retry, no new
message persistence. Ordinary text only, other queue events consumed/omitted.
Existing contact verification and no-expiry guard retained. Message transcript
in memory. Google contacts derived from accessible navigation rows, subject
to live markup qualification; Google original navigation remains as fallback.
No automatic hiding of unverified controls. No broad web access or native
bridge; top-level web navigation restricted to Chat and Google Accounts,
explicit external HTTPS links open in system browser. Popups disabled in
probe; if needed for normal login this is a qualification blocker.
Profile and contact settings private to current user, not encrypted at rest
by hamYak. No production configuration changes. Native UI palette presently
fixed; Helix palette integration later. No live GUI or build test performed
remotely; launcher uses local Nix channel and syntax check. If embedded login
fails, stop and reassess architecture before further UI development.

### Load diagnostics

Initial operator probe reported generic load failure. Add terminal diagnostics for allowed/blocked top-level navigation origins, blocked popups, load status/error domain/code and renderer termination. No full URL, credentials, page content, error strings or queries intentionally logged. Navigation allowlist unchanged until the failure is identified; no authentication bypass. Relaunch probe and inspect lines prefixed `hamYak`. A stopped redirect is not necessarily fatal if a subsequent load succeeds.

### Observed initial redirect

The attended probe allowed chat.google.com, then accounts.google.com, then blocked workspace.google.com (LoadStoppedStatus, internal code -3). This is a local navigation-policy refusal, not evidence of Google rejecting embedded authentication. Allow exactly workspace.google.com over HTTPS in addition to the two existing origins. Do not widen to wildcard Google hosts, copy cookies, alter browser identity or disable the sandbox. The probe still needs actual personal-account sign-in and a functional conversation test. Navigation metadata remains restricted to chat.google.com.

### User-initiated sign-in navigation

Landing page loaded (HTTP 200), but clicking its sign-in link repeatedly triggered the prototype's blanket popup refusal. Handle Qt newWindowRequested only for user-initiated HTTPS requests to the existing three exact Google hosts, default/443 port and no userinfo; load the copied requested URL in the existing view instead of creating a new privileged window. Automatic/unapproved popups remain blocked. No attempt to preserve opener-dependent popup semantics; qualification probe also exposes explicit Google AccountChooser (continue to Chat) and direct Chat buttons to exercise normal top-level login. No user-agent override, cookie import, certificate bypass or change to Google authentication policy. Verify the genuine Google sign-in page and actual conversations before proceeding. Qt reference: https://doc.qt.io/qtforpython-6/PySide6/QtWebEngineCore/QWebEngineNewWindowRequest.html .

### Account management redirect

Attended sign-in probe loaded accounts.google.com successfully (HTTP 200), then redirected to myaccount.google.com, which was stopped by the local allowlist (internal code -3). Add that exact HTTPS host to the allowlist. This does not establish completed authentication. No browser impersonation, cookie extraction, certificate override or sandbox changes. WebGPU context warning was observed but is not evidence of the navigation failure. If the account page loads, use the existing Open Chat button to test the session. Navigation metadata extraction remains restricted to chat.google.com.

### Native transport acceptance and appearance pass

Operator successfully signed into personal Google Chat within the isolated Qt profile, sent a real message and observed it on the phone. Operator also confirmed the native workspace switches between Signal and Google Chat and reported working transport. Screenshot shows native Signal connected, but Google roster still empty. Do not claim unified discovery is qualified. Preserve Google native navigation; new ellipsis control opens the Google canvas and prints only structural counts (roles, section types, anchors, frames), never names, messages or URLs. Use these counts to target the next attended discovery correction. Native rail/composer compressed, empty session state explained, render uses canonical Helix roles. Consume published schemaVersion 1 palette from XDG_CONFIG_HOME/helix/theme/current/palette.json, watch parent and file with a periodic fallback, reopen after pointer replacement and retain last good valid palette. No Helix config writes, no Google page palette injection, no production change. GUI and live palette changes still require local validation. Session-only Signal history remains intentional; no history import. Existing transport and Google authentication path unchanged.

### Curated conversation rail

Operator prefers a small explicit shortlist and squared-off conversation canvas. Replace native search field and Google Chat row with a single Find chat button opening the existing Google canvas and focusing the visible search field if uniquely matched. Local favorites added explicitly via menu using a Google-generated chat/message link, no contact enumeration needed. Validate exact HTTPS chat.google.com dm/room link paths; keep generated message suffix (may jump to a particular message), strip query/fragment; persist only display label and link under private desktop state. No automatic contact inference, no credential handling, no transmission of Signal names to Google. Remove shortcuts without changing Google conversations. Actual link reopening and search focus require local qualification. Native surfaces have restrained corner radii; Google main surfaces get a bounded square-corner style only on Chat origin. Do not hide unidentified conversation controls: the cropped reference was not accessible to the implementation session. Google internal navigation and split pane remain visible until verified. Native transport unchanged.

### Compact two-pane Google canvas

Attended screenshot shows Rosewood native palette and the exact remaining problem: Google top bar, collapsed icon rail and Workspace side strip take space around the wanted recent chats plus conversation. Keep the actual Google split-pane UI, not a speculative duplicate roster. Introduce reversible native viewport clipping calibrated to that screenshot (top 64, left 86, right 54, bottom 12 logical pixels), retaining the underlying authenticated webview and its events. The Chats rail entry selects compact view; Find chat expands the complete original UI and Done returns to compact. Sign-in/account hosts remain unclipped. Menu permits adjusting margins for responsive layout or scale changes. Only large rounded surfaces are squared in compact mode; regular Google mode removes the style markers. No changes to credentials, transport, history or Google controls. Geometry and CSS visual qualification on the real window still needed; responsive reflow may require crop adjustment. No production deployment.

### Replace fixed crop with reversible DOM layout edits

The wider attended screenshot exposed a partly cropped expanded Google navigation column. Remove all negative-positioned webview geometry and the manual crop adjustment. Compact mode now identifies real chrome containers from Chat's semantic section markers, search control and Workspace labels, bounded by geometry and guarded against containing recent-list headings or composer. Hide identified containers via reversible CSS, leave unmatched containers visible rather than cutting them off. Full view removes all markers; no sign-in-page manipulation. Structural outcome printed as hamYak layout (booleans/counts only). The exact live Google markup is still not available remotely, so this is not a physically qualified CSS adapter; if any target is unmatched use the report and a structural diagnostic. No changes to transport or credentials.

### Compact reflow and profile exclusivity

Attended screenshot showed a bottom white strip after the header was removed and a remaining left gutter. Guard early document initialization (head/body unavailable), use Helix page/root background, and reclaim the missing height only on a broad live content-shell ancestor of recent headings and, when visible, the composer. Remove reserved left inset only from a broad content ancestor with measured margin/padding. Full mode removes all markers. The structural report includes measured viewport, recent-heading offset, reclaimed height and inset matches; a missing match is not claimed as success. These reflow heuristics still require attended visual testing. Add a process-held nonblocking flock for both probe and workspace to prevent future concurrent access to the same persistent Google profile. Existing unguarded processes must be closed normally before launch. IndexedDB LOCK errors could indicate an existing process or another storage issue; do not delete profile files or Chromium lock files. No account or message-state migrations.


### Layout-only density pass

Operator's latest screenshot shows the bottom white strip resolved; recent column still has excess gutter and round group cards. Narrow native rail to 160 logical pixels and square rail controls. In compact Google mode identify recent column by its actual Today/Earlier heading ancestors, bounded width and height, excluding composer. Reclaim excessive inline padding/margins on its internal wrappers and square group cards within that column (including short Today card); use current Helix surface on marked list containers. No fixed cropping, no hiding new controls or changing message/navigation behaviour. Full mode clears all new markers. Report list bounds and matches; residual gutter outside identified column may need further structural evidence. Local visual acceptance outstanding.

### Layout template runtime regression

Operator reported repeated AttributeError from JavaScript-style replaceAll on a Python str in square_chat. Fix using a pure Python template helper with str.replace (replaces all occurrences by default). Exercise actual JS template in compact/full modes and repeated substitutions before GUI launch. This is a runtime regression, not caught by py_compile. No change to layout rules or transport. Separate Chromium storage warnings remain uninvestigated.

### Desktop Prime target and density rollback

Operator clarified that hamYak will occupy the combined messaging slot, not the small standalone test window. Verified against nixos-helix main config/workspace/recall.js and docs/workspace-recall.md: Signal frame x=1919 y=1532 w=1023 h=628, Google Chat x=2942 y=1529 w=898 h=631 (Plane aligns it to y=1532 h=628). Combined target frame x=1919 y=1532 w=1921 h=628. Development client starts 1900×590, allowing for decorations; actual placement belongs to Desktop Prime when separately authorized. No workspace config changes or automatic window placement.

Screenshot after the template fix shows a widened empty gutter and clipped conversation. Restore the Google compact layout rules from 498e2c9, retaining the Python runtime regression fix and narrow native rail. Emit structural recent-heading ancestor/sibling geometry when left offset exceeds 55 CSS pixels, without names, messages, IDs, URLs or raw markup. The prior screenshot cannot identify the exact layout constraint; validate at the intended width before further edits. No message, profile or interaction changes.

### Wide-slot styling pass

Operator authorized speculative aesthetics while away from keyboard. Native rail now uses restrained Helix selection with a thin accent, a compact conversations heading, low-emphasis options and search controls; Signal has a flat full-width header and a centered bounded-width reading/composer column (1120 logical pixels maximum) for the wide shallow slot. Native transcript text gets consistent sender/time hierarchy without pseudo-bubble background spans. Google compact mode additionally squares qualifying short group cards inside a recent-heading column; no new geometry edits, hiding or palette injection. The last qualified-ish layout rules and gutter diagnostics remain unchanged. No interaction, transport, profile or Desktop Prime modifications. Visual acceptance and Qt rendering remain untested on the actual machine.


### Desktop Prime split presentation

Operator explicitly prefers Signal and Google Chat simultaneously visible, as in the original messaging plane, rather than switching a single conversation canvas. Replace the native navigation rail and stacked widget with a horizontal QSplitter: Signal left, Google recent list and active conversation right. Initial development proportions 850:1050 in the existing 1900×590 client; adjustable divider, neither pane collapsible, minimum widths 300/460. Both live views remain instantiated. Matched native header bands, Helix divider, Google Find chat/Done and existing favorite shortcuts in the right header menu. Signal contact/connection controls stay in its own header. Preserve Signal transport, manual connection, in-memory transcript, Google session/profile, compact DOM layout rules, explicit shortcut storage, and full Google fallback. No Desktop Prime placement/config changes. The known Google compact gutter remains a separate unqualified DOM-layout problem; reducing the Google viewport may expose its responsive constraints. Native split and menu require attended GUI verification.

### Wide split follow-up

Attended screenshot confirms both panes are visible and a Google conversation is open. The native split initially allocated slightly more than half to Signal; Google rendered its responsive icon-only search toolbar rather than the wide search input. Use equal splitter stretch factors and apply 45:55 sizes after initial layout. Extend the reversible compact header matcher to bounded top-row search buttons and semantic banners; Find chat can focus/click the corresponding unique search button in full view. Keep existing recent-list/composer guards. No new crop, transport, history, account, or Desktop Prime changes. Actual compact header matching and resulting height require attended verification; if unmatched the full toolbar remains available. Structural reports include search/banner anchor counts.

### Compact header bands and Signal avatar

User requested slimmer headers and the existing Signal contact's avatar. Both bands use single-row layout, matching heights (at least 38 logical pixels); Signal shows 28px circular portrait, name and status inline; Google uses one label and existing Find chat/options. Desktop-only avatar helper invokes verified signal-cli v0.14.10 getAvatar --profile command (JSON data field base64), after exact saved contact and single-account validation under existing receive lock. Source: https://github.com/AsamK/signal-cli/blob/v0.14.10/src/main/java/org/asamk/signal/commands/GetAvatarCommand.java . Profile retrieval may refresh from Signal; no scraping Signal Desktop, no Google exposure, no new persisted avatar file. Bounded decoded data and Qt image dimensions, initials on failure. Fetch queued on existing serial worker once per saved peer at launch and after contact verification; no parallel receives. Missing image does not prevent transport. Close waits for in-progress avatar operation, as for message operations. Unit fixtures check decode and invalid peer; launcher runs them, but physical GUI and real avatar availability remain unverified. No changes to Google DOM, Signal request adapter, messaging or Desktop Prime configuration.

### Automatic Signal connection

Operator requested automatic connection. On native workspace startup with a saved peer, run the existing exact contact verification asynchronously before enabling receive polling. No configured peer means no connection attempt. Verification failure stays paused with its reason. Successful newly configured contact also connects automatically. First successful receive marks Connected and schedules the optional avatar fetch on the same serial worker, so avatar retrieval does not delay initial receipt. Pause stops new polling for the current session (an in-flight receive may finish); subsequent launches attempt connection again. Existing failure-stop and explicit send behaviour remain unchanged; no automatic message sending or retry, no relinking. Closing prevents a pending startup verification from activating polling. Session history and filtering limitations unchanged: automatic receive consumes the linked device's queue and displays only supported selected direct text. No background service or Desktop Prime modification. Requires attended startup/pause/close validation.

### Right-edge recent conversation list

Operator requested moving the scrolling part to the right. Interpret as the Google recent-chat list; keep Signal on the left, Google active conversation adjacent, and Google's scrolling list at the far right. In compact mode only, identify two distinct in-flow siblings containing a visible recent heading and either the Google composer or empty-conversation prompt, respectively. Apply reversible CSS grid ordering to that pair, verify resulting geometry, and roll back if incompatible. Do not move DOM nodes, change message logic, or alter the existing Signal startup path. Full Google view removes the markers. Structural report includes reordered boolean. Existing gutter outside the common pair may remain; live markup and visual qualification required. No changes to Desktop Prime configuration.

### Layout diagnostic transport correction

Operator supplied complete launch output after 7fae721: both existing test groups passed, Google Chat loaded successfully, but neither layout report nor gutter geometry appeared. Visual layout remains unchanged (scrolling list still on the left). The old callback silently ignored non-dict and unsuccessful results. Serialize the layout result to a primitive JSON string in the isolated JS world, catch runtime exceptions with only a coarse error category, decode in Python and report failed/missing/invalid results as well as success. No change to CSS, matching heuristics, messaging, or stored data in this commit. Actual live DOM structure and reordering remain unqualified. The separate WebEnginePage teardown warning and IndexedDB lock errors are not resolved by this change; prefer normal window closure and do not remove profile files.

### Observed three-child layout correction

Attended diagnostic from 5b18e0d gives viewport 1043×552; heading x=274; actual flex row x=250 y=0 w=777 h=536; direct children list x=250 w=320, divider x=570 w=8, conversation x=578 w=449. The two-child condition excluded the real row, and no broad inline margin/padding match existed. Match the three-child flex structure, retaining the divider and the measured list width; use flex order rather than replacing the entire row with grid. In compact mode, after header removal, attempt a viewport-aligned CSS fixed layout of the identified real row to reclaim the 250px reserved gutter, keeping measured trailing/bottom clearance. No DOM reparenting, pixel clipping, or webview geometry tricks. Require reordered geometry and interior hit-testing of both panes, roll back failed changes. Full mode clears the layout markers. Report pairReason, pairBounds and gutterReclaimed. Native divider drag semantics after reversal and popover behaviour remain unqualified; no messaging/authentication/Signal changes. Real UI still needs attended acceptance. Chromium storage warnings remain separate.

### Preserve original Google roster order

Operator clarified preference for the gutter-free layout without moving the roster to the right. Retain the observed flex row matching and viewport expansion from aa89cb4, but keep the recent list, divider and conversation in their original left-to-right order. Verify geometry and hit-testing in that order; report pairMatched and gutterReclaimed independently. No native split, transport, profile or interaction changes. Live verification remains outstanding.

### In-flow navigation allocation correction

Latest attended report proves pairMatched true, gutterReclaimed false, original-order-expansion-rejected; row x=250, width 777, left list 320, divider 8, conversation 449, viewport 1043. The fixed-position approach failed its geometry/hit test; its exact failing subcondition was not recorded. Remove fixed positioning. First attempt to collapse an identified wrapper of the already-hidden nav only when its measured footprint is the unused left strip and it has no other visible interactive controls. If that fails, attempt to expand an in-flow outer content ancestor at the measured boundary between the offset row and full-width parent. Each change must recover width, preserve height and trailing edge, retain original order and pass hit testing; failed candidates are rolled back. Report attempted geometry and per-pane hit tests; extend failure diagnostics from the matched pair outward rather than the heading's internal wrappers. No changes to Signal, account, profiles, or Desktop Prime. Actual live verification outstanding.
### Qualified layout baseline and shared palette surface pass

Operator supplied successful 7952277 diagnostics: row x=0 w=1027, roster 320, divider 8, conversation 699; both panes hit-testable, navigation reserve collapsed. Screenshot confirms the corrected composition, Signal Connected and contact portrait visible. Preserve that layout and all transport. For Google Chat only, compact mode maps existing neutral dark backgrounds inside the structurally matched pair to canonical background/surface/surfaceRaised/surfaceHover, with foreground contrast checks; selected text and divider inherit canonical selection/border. No global text or link rewrite, no message-content processing or DOM reparenting. Bright/saturated semantic controls and message bubbles are left intact. Extreme bright palette surfaces fall back to the canonical background where appropriate to preserve readability. Full Google view removes theme markers. Live palette changes use existing Appearance watcher. This is a bounded first colour pass, not full Google design-token support; outgoing bubble/accent controls and actual rendering remain to be qualified. The related Firefox adapter is developed separately in nixos-helix PR #193. No Desktop Prime or production changes.

### Release preparation and everyday interactions

Operator accepted live shared palette and messaging layout. Keep CSS unchanged. Signal Enter sends explicitly, Shift+Enter inserts newline; button remains usable during a receive poll by holding one explicit in-memory intent until the current serialized operation finishes. Pause, failure, peer change or close cancels an unstarted intent and preserves the draft in memory; uncertain sends never retry. Draft editing while paused; changing contacts with unsent text requires confirmation. Manual reconnect re-verifies the contact. Normal close waits for bounded operations and destroys the view before its profile. No history persistence or background service introduced. Add a Nix desktop package and explicit user-local registration script; the package is GC-rooted by nix-build and uses the already-qualified signal-cli version 0.14.10 (fails closed if different). Same profile/contact state, no migration or relinking. App ID org.helix.hamYak. Package build and real GUI, send, close, keyboard and window identity remain to be qualified. Existing standalone Signal and Google Chat stay installed; WhatsApp, attachments, edits/deletes, receipts, calls and historical Signal messages remain out of scope for this prototype.

Operator-requested presentation refinement: Google recent roster background is black across palettes, including neutral mapped cards; internal Google divider is visually transparent, retaining its existing dimensions and pointer interaction. No layout or transport change. Live visual acceptance pending.

Correction: roster and conversation pane base backgrounds share the canonical canvas background, not literal black. Keep conversation-specific surfaces and invisible divider unchanged. Live visual verification pending.

### Encrypted local Signal history (prototype)
New qualifying direct non-expiring text, including confirmed sends and supported sync echoes, is retained in authenticated-encrypted SQLite records under ~/.local/state/hamyak-lab/desktop/signal-history. AES-GCM via cryptography; separate HMAC-derived indexes and encryption key; Secret Service stores the random master key, never a plaintext fallback. Ciphertexts, row counts and sizes remain observable. History is account/contact scoped; verified CLI account identity is checked before send/receive. Existing local history can be read offline. Latest 200 displayed by default; Older messages loads another 200 without deleting stored messages. Keyring unavailable/locked or missing key on an existing database means session-only mode with visible status; a write fault pauses transport, retains current messages in memory and requires restart. Do not delete the key or database to repair a failure. This is not a complete Signal client: no earlier server history, no deletion/edit synchronization, no disappearing messages, and no guarantee against loss between CLI receive acknowledgment and database commit. History retained indefinitely until deliberately removed; only use for conversations where retaining non-expiring messages is appropriate. No background receiver or automatic retry. Local encryption protects copied database without the key, not an unlocked user session. Tests cover restart, dedup, account/peer separation, ciphertext, incorrect key, tamper and atomic batch rollback. Real KDE Secret Service, offline reload and send/receive persistence need attended validation.

## Closeout — 2026-12-13

The operator accepted the corrected side-by-side composition, the shared Helix palette behaviour, and the unified Google canvas without a visible internal divider. The operator subsequently requested a stop at the current encrypted-history prototype. This is acceptance of the current scope, not evidence that all history fixtures, real keyring persistence, package builds, clean shutdown or the new send interaction paths passed. Retain the linked profile, Google profile and existing standalone clients. No further visual changes, no WhatsApp work and no production Desktop Prime replacement in this engagement. The next release gate is an attended launcher test run, actual restart persistence, packaged app launch and exact KWin identity verification. Firefox's signed XPI and native-host deployment are tracked separately in nixos-helix #193. Historical exploratory PR #1 remains preserved. No credentials or messages in release records.
