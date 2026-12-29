# Both Helix CI guest images, evaluated once per Nix evaluation: `import` of a
# file is cached by path, so every system configuration that uses the
# launcher (production and each test boundary) shares this value instead of
# re-evaluating two guest NixOS systems. The images depend only on their own
# pinned nixpkgs, never on the host configuration.
{
  job = import ./image.nix { };
  probe = import ./image.nix { variant = "probe"; };
}
