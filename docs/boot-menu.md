# Boot menu consolidation

## Inventory

Written against production generation 83 on 26.05, before this change's
`configurationLimit` edit had been deployed: 14 `.conf` boot entries, 9
distinct closures. 10 main-profile generations (74–83) represented only 8
distinct closures (confirmed duplicates: generation 78 and 80 were
byte-identical rebuilds; generation 79 was the exact closure the historical
golden GC root also protects), plus golden (2 generations), `helix-golden-next`
(a leftover staging duplicate of golden's own generation 2 — a real cleanup
candidate, not retired here, profile/GC-root removal being out of scope), and
a qualification candidate (1 generation). Plus two entries `bootctl`
discovers automatically and that nothing here touches: Windows Boot Manager
and the firmware setup entry (NVRAM-registered, separate from anything the
NixOS systemd-boot module controls).

**Update — production is now generation 84, on 26.11.** Operation Zokor's
promotion completed: production was rebuilt onto the exact closure that had
been staged as the `helix-candidate-2611` named profile, so generation 84 and
that named profile now reference the *identical* store path. This is exactly
the collision documented below, and it is the reason this file now also
covers default-selection, not just entry count. This change's own
`configurationLimit = 2` had not yet been deployed when generation 84 was
built — the entry count immediately after promotion still reflects the old
limit of 20, now with one more generation added. It will actually take
effect on whatever deployment follows this PR's merge.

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

## Default-selection collision when production and a named profile share a closure

Observed for real during Zokor's promotion, not anticipated in advance: once
production generation 84 was built onto the exact closure `helix-candidate-2611`
had staged, the builder wrote `loader.conf`'s `default` pointing at the
**candidate's** entry (`NixOS [helix-candidate-2611]`), not generation 84's
own plain `NixOS` entry — despite both being byte-identical closures. The
owner corrected this manually with `sudo bootctl set-default` against
generation 84's own content-hash entry.

**Root cause, confirmed by reading the loop and reproducing it in the same
fixture-sandbox technique used throughout this work** (not inferred): in
`install_bootloader()`, `gens` is built as the main profile's generations
followed by every named profile's generations, and the loop sets
`is_default = Path(bootspec.init).parent == default_config` for *every*
generation in that list, unconditionally overwriting `default_entry_id` on
each match with no first-match-wins or profile-priority logic. When two
entries legitimately match (same closure, different profile), whichever is
processed *last* — always a named profile, since they're appended after the
main profile — wins. Reproduced directly: a fixture with generation 84 and
`helix-candidate-2611` both pointing at the same real candidate closure
produced exactly this — `loader.conf`'s default resolved to the
`[helix-candidate-2611]` entry, not the plain one.

This is upstream, unconfigurable behavior — there is no `boot.loader.systemd-boot`
option to make the main profile take priority, and patching the pinned
builder itself is exactly the kind of elaborate, non-native machinery this
change avoids. The fix is procedural, using `bootctl`'s own native commands,
not a Nix-level change:

```bash
# After any deployment, check which entry actually ended up default:
sudo bootctl status | grep -A2 "Default Boot Loader Entry"
# If it names a bracketed named-profile title instead of the plain
# production one, correct it the same way the owner already did:
sudo bootctl set-default nixos-<production's own content hash>.conf
```

**The stale-override risk this creates, and its native fix.** `bootctl
set-default` writes the `LoaderEntryDefault` EFI variable, and per
`loader.conf(5)`: "The default entry may be changed in the boot menu itself,
in which case the name of the selected entry will be stored as an EFI
variable, **overriding this option**." That override does not expire — it
persists across every future `install-systemd-boot.sh` run regardless of
what `loader.conf` says next, until explicitly changed or cleared. Confirmed
on the live system: `LoaderEntryDefault-4a67b082-...` exists in `efivarfs`
right now. The next time production is rebuilt onto a genuinely new closure,
this override will keep pointing boot at today's now-stale generation 84
entry rather than naturally following the new default, unless cleared first.
The native clear command, directly from `bootctl(1)`: "When an empty string
is specified as the ID, the corresponding EFI variable will be unset" —

```bash
sudo bootctl set-default ""
```

which hands control back to whatever `loader.conf` computes on its own. This
belongs in the attended post-deployment procedure below, not left as a
one-time manual fix that's forgotten about until it silently misfires again.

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
- **Correction**: an earlier version of this document claimed the
  version-string warning from a newer `bootctl` was never observed. It *was*
  — physically, during Zokor's own promotion — and that claim was wrong.
  It still isn't fixed here, because fixing it would mean touching
  upstream-generated entry content, which this change deliberately avoids;
  it's recorded as a known, live characteristic rather than a reproduced-or-not
  open question.

## Deployment

This is mostly a plain configuration value, but Zokor's own promotion proved
that "no attended procedure needed" was wrong — the default-selection
collision above happened on exactly this kind of ordinary deployment, with
no warning from any automated gate. Attended post-deployment verification is
now required, not optional, every time the boot loader is regenerated
(`nixos-rebuild switch`/`boot`, or an ESP conversion):

```bash
sudo bootctl status | grep -A2 "Default Boot Loader Entry"
# Confirm it names the plain production entry, not a bracketed named-profile
# title, even when they happen to share a closure. Correct with
# `bootctl set-default` if not, per the section above.

sudo bootctl list | grep -B1 -A6 "helix-golden\|helix-candidate"
# Confirm golden's and any staged candidate's entries are still present and
# reference readable kernel/initrd artifacts.

ls /sys/firmware/efi/efivars/ | grep LoaderEntryDefault
# If present from a previous manual correction and no longer needed (the
# current loader.conf default is already correct on its own), clear it:
#   sudo bootctl set-default ""
```

## Reversal

Set `configurationLimit` back to `20` (or `null` for unlimited) and let the
next ordinary activation regenerate entries accordingly. Nothing about this
change deletes a generation, a profile, or a GC root — reverting the option
only changes how many entries the *next* builder run keeps; it does not need
to "undo" anything already removed, since nothing protected was ever at risk.
