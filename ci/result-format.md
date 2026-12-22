# Helix CI guest I/O formats

Shared by the guest supervisor (`ci/supervisor.py`) and the host launcher and
parser (increment 2). Every disk is attached with an explicit raw image type;
the host never lets the VMM probe a format (review H7).

## Kernel command line

The image's `cmdline` file, followed by exactly one of each:

```
helix_ci.recipe=<name>   [a-z0-9][a-z0-9-]{0,63}, a key of recipes.json
helix_ci.nonce=<N>       32 lowercase hex, fresh for every job
helix_ci.sha=<S>         40 lowercase hex: the commit the host fetched
helix_ci.tree=<T>        40 lowercase hex: S's tree, from the raw commit object on the host
```

A missing, repeated or malformed value is a supervisor fault. The supervisor
writes `HELIX-CI-BOOT <N>` to the marker port as soon as it has parsed them.

## Ports

- `hvc0` (virtio console): kernel, boot and step output. Untrusted text.
- `ttyS0` (serial): only the supervisor's markers, one per line:
  `HELIX-CI-BOOT <N>`, `HELIX-CI-INPUT <N> <S> <T>`, `HELIX-CI-SECOND-BOOT`.
  The kernel console does not use it, no getty runs on it and `ci` cannot
  open it.

**Marker rule** (the same in docs/helix-ci.md): the host reads markers from
the serial port only, strips a trailing `\r` before parsing (it must accept
`\n` and `\r\n`), and keys on the first occurrence of each marker. More
than one `HELIX-CI-INPUT` line gives `neutral`, as does an `INPUT` line
whose N, S or T differs from the host's.

## Input disk (`vdb`, read-only)

```
offset 0   8 bytes   magic "HXCIBNDL"
offset 8   8 bytes   big-endian u64 length L, 0 < L <= 512 MiB
offset 16  L bytes   a git bundle whose refs include S, carrying S's full history
then       zeros to the end of the disk
```

The host writes these bytes from its own mirror (`git bundle create`) and
never checks out, builds or runs anything from the candidate tree (review
B2). The guest copies the bundle into its tmpfs, and uid `ci` initialises a
repository, fetches the bundle's refs under `refs/helix-ci/bundle/*` (so a
bundled `refs/replace/*` is never honoured), runs `git fsck --strict` and
checks S out detached. Every git call runs with no system or global
configuration, `GIT_NO_REPLACE_OBJECTS=1`, `core.useReplaceRefs=false`, hooks
and fsmonitor off and fsck on transfer.

Guest root then checks, before any candidate code runs:

- `.git/shallow` and `.git/info/grafts` do not exist;
- `S^{commit}` and `HEAD` both resolve to S;
- the first line of the raw commit object S is `tree T`.

On success it writes `HELIX-CI-INPUT <N> <S> <T>` to the marker port. The verdict
requires exactly one such line, matching the host's N, S and T (review H1).
Any failure is a `fault`. The recipe's pinned runner blobs and must-be-absent
paths, and the stdlib-shadow-free directories, are then checked from the
verified commit object (`git ls-tree`); a mismatch is a `refusal`.

## Result disk (`vdc`, read-write, all zeros at launch)

```
offset 0   8 bytes   magic "HELIXCI\0"
offset 8   4 bytes   big-endian u32 version = 1
offset 12  4 bytes   big-endian u32 payload length N <= 65536
offset 16  N bytes   ASCII JSON (non-ASCII escaped), sorted keys, no spaces
then       zeros up to the next 4096-byte boundary
```

Before doing anything else, the supervisor writes an in-progress block: the
8 bytes `HELIXRUN` followed by zeros to 4096 bytes. The final record
replaces it. If the disk starts with `HELIXRUN` or the record magic at boot,
a reset or panic re-ran the guest: the supervisor writes
`HELIX-CI-SECOND-BOOT` to the marker port and powers off without running or
writing anything (H7, H-C). A disk still holding `HELIXRUN` when the VM
exits means the job never finished: `neutral`. The host should also end the
job on any reset.

### Payload

Exactly these keys, with exactly these types (`type(x) is int`, so a boolean
is never a number):

| Key | Type | Meaning |
|---|---|---|
| `fault` | null or string ≤ 1000 | Infrastructure fault (bad input, failed verification, supervisor error). Gives `neutral`. |
| `refusal` | null or string ≤ 1000 | A pinned runner file differs (B3). Gives `action_required`. |
| `steps` | list (≤ 64) of step objects | The recipe steps that ran, in order, stopping at the first failure. |
| `tests_collected` | null or int 0 … 9 999 999 | Sum of the trusted runner's collection-only counts. |
| `tests_ran` | null or int 0 … 9 999 999 | Sum of counted test runs, skips included; null when any counting step gave no well-formed count or reported failure. |
| `tests_skipped` | null or int ≤ `tests_ran` | Skipped tests, when every run count came from the trusted runner; null when unknown (a pinned suite runner's summary line). |
| `log_tail` | string ≤ 49 152 characters | The last 48 KiB of combined step output. Untrusted text: escape before display. |

A step object has exactly `name` (recipe step name), `exit` (int −64 … 255;
negative is a signal), `ms` (int 0 … 10⁹) and `timed_out` (bool).

The parser rejects `NaN`, `Infinity` and every float, duplicate keys, missing
or extra keys, oversize lengths and non-zero padding (`decode_result` in the
supervisor is the reference; review M4).

### What a pass needs from the record

The host's verdict also needs its own facts (verified fetch, the console
line, the guest's own poweroff before the deadline, a reviewed workflows
tree). From the record it needs all of the following (`may_pass` is the
reference):

- `fault` and `refusal` are null;
- the step names equal the recipe's step names, in order, and the list is not
  empty;
- every step has `exit == 0` and `timed_out == false`;
- `tests_ran` is an int, and `tests_ran − tests_skipped` (skips never count)
  is at or above the effective floor and at least 1;
- when the recipe has a `collect` step, `tests_ran == tests_collected`.
