# Verify effective KConfig behavior using actual pinned KDE tooling.
let
  system = import <nixpkgs/nixos> { configuration = ../configuration.nix; };
  inherit (system) config pkgs;
  policy = config.environment.etc."xdg/powerdevilrc".source;
in
pkgs.runCommand "helix-power-management-policy-check"
  { nativeBuildInputs = [ pkgs.kdePackages.kconfig ]; }
  ''
    export HOME="$TMPDIR/home"
    export XDG_CONFIG_HOME="$HOME/.config"
    export XDG_CONFIG_DIRS="$TMPDIR/look-and-feel:$TMPDIR/system"
    mkdir -p "$XDG_CONFIG_HOME" "$TMPDIR/look-and-feel" "$TMPDIR/system"
    cp "${policy}" "$TMPDIR/system/powerdevilrc"

    # Existing local preferences and look-and-feel defaults may disagree.
    cat > "$XDG_CONFIG_HOME/powerdevilrc" <<'EOF'
    [AC][SuspendAndShutdown]
    AutoSuspendAction=0
    AutoSuspendIdleTimeoutSec=99
    SleepMode=3
    PowerButtonAction=16
    [AC][Display]
    DimDisplayIdleTimeoutSec=123
    [Battery][SuspendAndShutdown]
    AutoSuspendIdleTimeoutSec=456
    EOF
    cat > "$TMPDIR/look-and-feel/powerdevilrc" <<'EOF'
    [AC][SuspendAndShutdown]
    AutoSuspendIdleTimeoutSec=60
    EOF
    cp "$XDG_CONFIG_HOME/powerdevilrc" "$TMPDIR/original"
    read_key() {
      kreadconfig6 --file powerdevilrc --group "$1" --group "$2" --key "$3" --default UNSET
    }
    test "$(read_key AC SuspendAndShutdown AutoSuspendAction)" = 1
    test "$(read_key AC SuspendAndShutdown AutoSuspendIdleTimeoutSec)" = 1800
    test "$(read_key AC SuspendAndShutdown SleepMode)" = 1
    test "$(read_key AC SuspendAndShutdown PowerButtonAction)" = 16
    test "$(read_key AC Display DimDisplayIdleTimeoutSec)" = 123
    test "$(read_key Battery SuspendAndShutdown AutoSuspendIdleTimeoutSec)" = 456
    cmp "$TMPDIR/original" "$XDG_CONFIG_HOME/powerdevilrc"
    if kwriteconfig6 --file powerdevilrc --group AC --group SuspendAndShutdown --key AutoSuspendIdleTimeoutSec 42; then
      echo "Managed idle timeout was writable" >&2
      exit 1
    fi
    test "$(read_key AC SuspendAndShutdown AutoSuspendIdleTimeoutSec)" = 1800
    cmp "$TMPDIR/original" "$XDG_CONFIG_HOME/powerdevilrc"
    kwriteconfig6 --file powerdevilrc --group AC --group Display --key DimDisplayIdleTimeoutSec 321
    test "$(read_key AC Display DimDisplayIdleTimeoutSec)" = 321
    test "$(read_key AC SuspendAndShutdown AutoSuspendIdleTimeoutSec)" = 1800
    echo "PowerDevil KConfig policy, precedence and unrelated settings: PASS"
    touch "$out"
  ''
