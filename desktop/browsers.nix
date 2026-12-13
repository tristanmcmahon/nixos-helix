{ lib, pkgs, ... }:

let
  palette = (import ../config/theme/palettes.nix).base;
  chrome1PasswordId = "aeblfdkhhhdcdjpifhhbdiojplfjncoa";
  chromeDarkReaderId = "eimadpbcbfnmbkopoojfekhnkhdbieeh";
  firefox1PasswordId = "{d634138d-c276-4fc8-924b-40a0ea21d284}";
  firefoxDarkReaderId = "addon@darkreader.org";
  firefoxTheme = import ../packages/helix-firefox-theme.nix { inherit lib pkgs; };
in
{
  # Chromium and Chrome consume the same managed policy without modifying
  # either browser's user profile.
  programs.chromium = {
    enable = true;
    extensions = [
      chrome1PasswordId
      chromeDarkReaderId
    ];
    extraOpts = {
      BrowserThemeColor = palette.background;
      PasswordManagerEnabled = false;
    };
  };

  environment.etc."helix/firefox/native-host.json".source =
    "${firefoxTheme.host}/lib/mozilla/native-messaging-hosts/org.helix.firefox_theme.json";
  environment.etc."helix/firefox/adoption".text =
    if firefoxTheme.signed then "signed\n" else "pending-signing\n";

  programs.firefox = {
    enable = true;
    nativeMessagingHosts.packages = lib.optional firefoxTheme.signed firefoxTheme.host;
    preferences = {
      "browser.theme.content-theme" = 0;
      "browser.theme.toolbar-theme" = 0;
      "layout.css.prefers-color-scheme.content-override" = 0;
      "ui.systemUsesDarkTheme" = 1;
    };
    policies = {
      OfferToSaveLogins = false;
      ExtensionSettings = {
        ${firefox1PasswordId} = {
          installation_mode = "force_installed";
          install_url = "https://addons.mozilla.org/firefox/downloads/latest/1password-x-password-manager/latest.xpi";
        };
        ${firefoxDarkReaderId} = {
          installation_mode = "force_installed";
          install_url = "https://addons.mozilla.org/firefox/downloads/latest/darkreader/latest.xpi";
        };
      }
      // lib.optionalAttrs firefoxTheme.signed {
        "firefox-theme@helix.local" = {
          installation_mode = "force_installed";
          install_url = "file://${firefoxTheme.xpi}/helix-firefox-theme.xpi";
        };
      };
    };
  };
}
