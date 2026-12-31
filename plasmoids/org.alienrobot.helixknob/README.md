# Helix Power Knob (prototype)

hamLife #831, increment 1. A Plasma 6 applet over `helix-environment knob status --json`: mode, requested and
enforced watts, measured GPU board draw, headroom, override status, why and undo.

Prototype only. The profile buttons run `helix-environment knob set <mode>` **without** `--apply` and display
the plan. It is not listed in `desktop/plasmoids.nix`. Preview it from a checkout with:

    plasmoidviewer -a plasmoids/org.alienrobot.helixknob

See [docs/environment-governor.md](../../docs/environment-governor.md) for the knob, its actuation adapter and
the attended activation steps.
