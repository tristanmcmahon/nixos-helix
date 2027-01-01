# hamYak

Massive simplicity. Formidable capability. Uncompromising integrity.

Own the presentation. Reuse the machinery.

## Current baseline — 2026-12-13

Native PySide6 messaging workspace for Helix, with two concurrently visible
conversations. The original direct-protocol-only ambition was revised after
feasibility testing: Google Chat uses its own authenticated Qt WebEngine
profile, and Signal uses a qualified signal-cli linked device. No hosted
bridges, cross-protocol DOM injection, or custom cryptography.

- Signal: one verified direct contact, supported non-expiring text, automatic
  connection, contact avatar, explicit sends. The original send/receive path
  was physically demonstrated. Local encrypted history is implemented; its
  real Secret Service persistence still requires explicit acceptance.
- Google Chat: personal Google account, native Google recent roster and active
  conversation, compact chrome, reversible full view for search and navigation.
  The operator accepted the reclaimed gutter and shared canvas background.
- Appearance: live Helix palette contract; operator accepted live recolouring.
- WhatsApp is deferred.

## Run the accepted development workspace

```bash
git switch prototype/chat-shell
git pull --ff-only
bash scripts/run-desktop.sh --app
```

This assumes the existing qualified local linked Signal device and Google
profile. See [desktop feasibility](docs/desktop-feasibility.md) for the
qualification record. Close an existing instance normally before launching.
Never remove the workspace lock to bypass a live process.

The launcher runs focused unit tests. The optional Nix desktop package and
`bash scripts/register-desktop.sh` are prepared but require an attended build
and app identity check. Keep the existing Signal and Google Chat clients.

## Scope and limitations

History is prospective only, encrypted using AES-GCM with a Secret Service
key. It remains local and retains qualifying messages indefinitely until
deliberately removed; remote edits/deletes are not synchronized. The key is
provisioned in the Secret Service (unlocking the default collection with a
prompt if needed; every prompt times out after 120 s) before anything is
written to disk. A journal left by an interrupted first setup is recovered and
history stays off for that session; no key is created while a journal exists. If that fails, the
application runs session-only and the status line reads "history off:
<reason>"; the same reason is printed to the log without key material. A
missing or wrong key never replaces or deletes an existing database.
Signal runs through one `signal-cli jsonRpc` process per connected session
instead of a new JVM for every command (hamLife#16). It starts on connect,
receives only when polled (`--receive-mode manual`), holds the profile's
`receive.lock` while it runs, and stops on Pause, on failure and on close.
After a crash or timeout the failed operation is reported (a send as
uncertain, never retried) and restarts are bounded: a backoff of 0, 2, 5, 15
and 60 s after consecutive failures, and at most 6 starts in 5 minutes.
While hamYak is connected, the Firefox native host and manual signal-cli
diagnostics report the profile as busy; pause hamYak first.
No background receiver, historical import, calls, attachments, group or
disappearing-message support is claimed. A receive/commit crash gap remains.
This is a usable prototype, not a production-qualified replacement for Signal.

Desktop Prime integration is deferred until the packaged app and history
are qualified. Firefox palette integration belongs to nixos-helix PR #193.
