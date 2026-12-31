# Helix Power Knob (prototype)

hamLife #831, increment 1. A Plasma 6 applet over `helix-environment knob status --json`: mode, requested and
enforced watts, measured GPU board draw, headroom, override status, why, undo, GPU temperature and the
governor's live policy (shadow only). When a knob action was interrupted it says to run `helix-environment knob
recover` in a terminal; it never runs it.

Prototype only. The profile buttons run `helix-environment knob set <mode>` **without** `--apply` and display
the plan. `desktop/plasmoids.nix` ships it with the other Helix panel applets. Place it in the Helix panel, directly
after the jewels, with an attended `python3 scripts/panel-consolidate.py add-knob --accept`; `remove-knob --accept`
takes it out. Shipping or placing it enables no unit and applies no limit. Preview it from a checkout with:

    plasmoidviewer -a plasmoids/org.alienrobot.helixknob

See [docs/environment-governor.md](../../docs/environment-governor.md) for the knob, its actuation adapter and
the attended activation steps.
