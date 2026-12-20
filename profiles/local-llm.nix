{
  config,
  lib,
  pkgs,
  utils,
  ...
}:

let
  helix = import ../config/helix.nix;
  helixLib = import ../lib/helix.nix { inherit lib pkgs utils; };
  cfg = config.helix.localLlm;
  modelStore = "${helix.gamesNvme.mountPoint}/ollama/models";
  desiredModels = [
    "deepseek-r1:8b"
    "gemma4:12b"
    "gpt-oss:20b"
    "qwen3.6:27b"
    "qwen3-embedding:4b"
  ];
  updateModels = pkgs.writeShellApplication {
    name = "helix-ollama-update-models";
    runtimeInputs = [ config.services.ollama.package ];
    text = ''
      ${helixLib.noArguments "helix-ollama-update-models" "Pull the latest version of every declared Ollama model tag."}
      if ! ollama list >/dev/null; then
        printf 'Ollama is unavailable at %s. Start the service before refreshing models.\n' \
          "''${OLLAMA_HOST:-http://127.0.0.1:11434}" >&2
        exit 1
      fi

      for model in ${lib.escapeShellArgs desiredModels}; do
        ollama pull "$model"
      done
    '';
  };
in
{
  options.helix.localLlm.enable = lib.mkEnableOption "local CUDA inference with Ollama";

  config = lib.mkIf cfg.enable {
    services.ollama = {
      enable = true;
      package = pkgs.ollama-cuda;
      user = "ollama";
      group = "ollama";
      modelsDir = modelStore;

      # Binding explicitly to loopback prevents model access from the LAN without
      # relying on firewall policy alone.
      host = "127.0.0.1";
      openFirewall = false;
      environmentVariables = {
        OLLAMA_CONTEXT_LENGTH = "32768";
        # At 32k context the KV cache is a large share of the RTX 5080's
        # 16 GB. Flash attention plus an 8-bit cache roughly halves it, so
        # more of each model stays on the GPU; q8_0 is close to lossless.
        OLLAMA_FLASH_ATTENTION = "1";
        OLLAMA_KV_CACHE_TYPE = "q8_0";
        # Keep 1.5 GiB of VRAM for the desktop. Measured 2026-12-17: with the 27B resident the GPU holds 15.6 of 16.3 GiB (650 MiB left),
        # and the compositor then fails to allocate (nvidia-drm "Failed to allocate NVKMS memory", pageflip timeouts; ~144,000 log lines in six
        # minutes on 2026-12-16 22:37). Ollama offloads fewer layers to honour this, trading some throughput for a usable desktop.
        OLLAMA_GPU_OVERHEAD = "1610612736";
        # Local models only: hamComp's discovery gate refuses inference unless
        # the running Ollama proves cloud features are off.
        OLLAMA_NO_CLOUD = "1";
      };
      loadModels = desiredModels;
      syncModels = false;
    };

    # The service's CUDA build doubles as the user-facing CLI; Nix deduplicates
    # the shared store closure.
    helix.health.criticalUnits = [ "ollama.service" ];

    environment.systemPackages = [
      config.services.ollama.package
      updateModels
    ];

    systemd.services = {
      ollama = {
        requires = [ "helix-ollama-model-storage.service" ];
        after = [ "helix-ollama-model-storage.service" ];
      };
      # The loader exits after pulling, so every activation used to start it
      # again and re-pull all declared tags. Staying active keeps it to once
      # per boot, and again whenever ollama.service restarts (it BindsTo it).
      ollama-model-loader.serviceConfig.RemainAfterExit = true;
      helix-ollama-model-storage = helixLib.mkMountedDirectory {
        description = "Create the Ollama model store on GAMES_NVME";
        inherit (helix.gamesNvme) mountPoint;
        path = modelStore;
        owner = "ollama";
        group = "ollama";
        mode = "0750";
      };
    };
  };
}
