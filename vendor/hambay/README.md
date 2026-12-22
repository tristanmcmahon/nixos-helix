# hamBay - The Acceptance Bay

Native Helix/Qt product showroom and commissioning station (charter: hamLife #249). The Observatory is the command bridge; hamBay is where the owner tries what the
machines made, then accepts, returns or defers it. The existing hamLife owner inbox is the single source of truth; a UI click is never a signed decision.

Open hamBay on Summary, tick arrivals to shortlist them for review, see what the factory made and why you would want it, inspect it, then accept it, return it for work with a note, or defer it to a date. See what happened, and close the app.

![New arrivals](docs/screens/01-arrivals-1080p.png)

## Launch

    nix run path:.                      # or: nix build path:. ; result/bin/hambay
    nix develop path:. -c python3 -m hambay   # from a checkout

The flake installs `hambay` (the window), `hambay-decide` (the ceremony helper), `share/applications/hambay.desktop` and the scalable icon.
hamBay reads the inbox from the hamLife pilot checkout at `~/Projects/hamlife-pilot`. That path is fixed on purpose: the checkout's code runs during reads and decisions. To cross-check against
the Observatory, point `HAMBAY_LIVE_FEED` (or the `observatory/feed` preference) at its `live.json`. Preferences such as the window, zoom,
grouping and last selected item are non-sensitive and live in `~/.config/hamLife/hamBay.conf`.

Keys: arrows or h/l browse; Enter inspect; Esc back; A accept, R return for work, D defer; O open the reviewed change; I exact identity;
0 Summary, 1 New arrivals, 2 My collection; G group the collection by Ham or by time; F5 refresh; Ctrl +/-/0 zoom.

## What it shows, and where each fact comes from

| Shown | Source |
|---|---|
| New arrivals | hamLife's `inbox.build()` owner lanes (`owner_decision`, `ready_for_acceptance`), computed by hamLife's own code |
| Ham, title, why | merge-on-accept marker in the ledger, the commission's release objective, the estate or tracked book |
| Qualification | the independent review record (verdict, summary, findings) and the `ci:` ref hamLife records only when every check passed at that head |
| What acceptance authorises | the brief's `changed` text, plus the exact head and pull request |
| My collection | `done`-lane capabilities. Accepted is shown as signed, delegated or claimed. Merged is shown only when the ledger advanced a merge-on-accept capability. Installed is always shown as unknown, because hamLife does not observe it. |
| Unreadable / unavailable | shown as such, with the reason. These states are never shown as an empty bay. |

No isolated preview is qualified yet, so none is offered. The detail view says so and links the reviewed change instead.

## Layout

- `hambay/model.py`: the reused contracts. `cards`/`summary` (#299), `shelves` (#327), `decision_request` (#329, aligned to hamLife's
  400-character single-line feedback) and `select`/`reselect` (#326).
- `hambay/export_probe.py` + `source.py`: the read-only adapter (see `docs/hamlife-changes.md`).
- `hambay/catalog.py`, `hams.py`: product language, collection rows, Ham identities, Observatory agreement.
- `hambay/decide.py`, `ceremony.py`: the decision hand-off. **`ceremony.py` is the trust boundary and needs owner review** (`docs/trust-boundary.md`).
  Attended acceptance steps, including checking the 1Password approval setting: `docs/acceptance-itinerary.md`.
- `hambay/app/`: the window, with vector art drawn in code. `design/`: the three composition studies and the screenshot driver.

Tests: `python3 -m unittest discover -s tests -t .` (the Qt render tests skip without PySide6; the nix build runs all of them offscreen).

## Summary and adoption

Summary opens on every launch. Review selected cycles through checked items. Use Back or Esc from detail to return to the list.
The shortlist lives only in the window and drops changed revisions on refresh. Ticking a box never signs or records anything.

A recorded acceptance launches a short, click-through burst with the Ham’s emblem. A FIT review adds a second wave.
Passing CI and zero findings alongside FIT add the third. This affects the artwork only. A recorded acceptance does not establish merge or installation.
