# Boot menu consolidation

## Inventory at the time of this change

14 `.conf` boot entries, 9 distinct closures: 10 main-profile generations
(74–83) representing only 8 distinct closures (confirmed duplicates:
generation 78 and 80 are byte-identical rebuilds; generation 79 is the exact
closure the historical golden GC root also protects), plus golden (2
generations), `helix-golden-next` (a leftover staging duplicate of golden's
own generation 2, from the completed gen82 promotion campaign — a real
cleanup candidate, not retired here since profile/GC-root removal is outside
this change's scope), and a qualification candidate (1 generation). Plus two
entries `bootctl` discovers automatically and that nothing here touches:
Windows Boot Manager and the firmware setup entry (NVRAM-registered, separate
from anything the NixOS systemd-boot module controls).

## What was investigated

Read the actual pinned `boot.loader.systemd-boot` module
(`modules/system/boot/loader/systemd-boot/systemd-boot.nix`) and both the
26.05 and 26.11 builder scripts directly, rather than inferring from generic
systemd-boot documentation:

- `configurationLimit` is one global option, but it's *applied* independently
  per profile — each named profile keeps its own last-N generations,
  unaffected by the main profile's count.
- `null` (the option's default) is substituted as the literal integer `0`,
  and Python's `list[-0:]` is the whole list — `0` means unlimited, not empty.
- It is not purely a display setting: both builders' garbage collection
  compute their "keep" set from the post-limit generation list and delete
  every other entry *and* every unreferenced kernel/initrd. Lowering it
  removes ESP artifacts for the generations it drops, not just menu rows.
- `distroName` (the lever behind entry titles like `NixOS [profile]`) is
  `internal = true` and consumed well beyond the boot menu — `plymouth.nix`,
  `getty.nix`, `bootspec.nix`, ISO image metadata. Not a scoped title knob;
  not used here.
- `sortKey` is baked into each generation's bootspec at build time; changing
  it only affects future generations, not the 14 entries already on the ESP.
- Windows/firmware entries are NVRAM-registered and auto-discovered by
  `bootctl` itself — structurally independent of everything above.

## Isolated qualification (fixture-tested against the real builder)

Reused the `bwrap` sandbox from the Zokor bootloader qualification (PR #164):
read-only root bind, scratch ESP and profile tree, real EFI variables masked.
The fixture mirrored the actual duplicate-closure structure above, not a
simplified stand-in. `CONFIGURATION_LIMIT` was overridden on the imported,
otherwise-unmodified builder module after import — the same late-bound
substitution Nix's own build would perform, not a change to builder logic.

| | 20 (previous) | 3 | **2 (chosen)** |
| --- | --- | --- | --- |
| Entries | 14 | 7 | 6 |
| EFI/nixos files | 4 | 4 | 4 |
| Golden gen1/gen2, candidate discoverable by closure identity | yes | yes | yes |
| Idempotent re-execution | — | confirmed byte-identical | same mechanism |
| Correct after a subsequent new generation | — | confirmed (window slides, count stable) | same mechanism |

The critical property confirmed by actually running the builder, not
reasoning about it: pruning the main profile's old generations never drops a
kernel/initrd a named profile still needs, even where a pruned generation
shares its closure with a protected one (generation 79/golden generation 1).
Golden's and the candidate's own recoverability is independent of the main
profile's retention count.

`2` was chosen over `3` because it matches the desired menu exactly —
"production" and "previous generation" are the only two main-profile rows
asked for, and `2` is precisely that; `3` keeps an extra, unasked-for row.

## Residual limitations, not fixed here

- **`helix-golden-next`** remains a third, separate entry for the same
  closure golden's own generation 2 already serves. It's a leftover staging
  artifact from the completed gen82 campaign. Retiring it requires profile
  and GC-root removal, explicitly out of scope for this change — a separate,
  owner-approved cleanup.
- **A pruned main-profile generation that happens to equal golden's current
  closure still shows as two lines** (e.g. "previous generation" and
  "golden" when they're the same build) — the builder generates entries
  per-profile, not deduplicated across profiles, and there's no safe native
  way to suppress one without custom post-processing, which this change
  deliberately avoids introducing.
- No version-string warning from a newer `bootctl` was actually observed
  during this work; it isn't addressed because it wasn't reproduced.

## Deployment

This is a plain configuration value — it takes effect the next time the
installed boot loader is regenerated (an ordinary `nixos-rebuild
switch`/`boot`, or ESP conversion as in the Zokor migration). No attended
procedure beyond the repo's normal change model is required: build, diff,
test-activate, health-check, switch.

## Reversal

Set `configurationLimit` back to `20` (or `null` for unlimited) and let the
next ordinary activation regenerate entries accordingly. Nothing about this
change deletes a generation, a profile, or a GC root — reverting the option
only changes how many entries the *next* builder run keeps; it does not need
to "undo" anything already removed, since nothing protected was ever at risk.
