context:
let
  inherit (context) config lib;
  profile = config.programs.steam.package.passthru.args.profile;
in
# Configuration assertions establish the observability baseline, not runtime
# compatibility. Keep risky launch experiments possible on review branches;
# a Nix evaluation cannot prove whether a Steam game will show a window.
assert config.programs.steam.enable;
assert lib.hasInfix "MANGOHUD=1" profile;
assert lib.hasInfix "MANGOHUD_CONFIG=" profile;
assert lib.hasInfix "helix/game-benchmarks" profile;
true
