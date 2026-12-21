{ lib, pkgs, ... }:

let
  helix = import ../config/helix.nix;
  workspace = pkgs.writeShellScriptBin "helix-desktop-prime" ''
    export PATH="${
      lib.makeBinPath [
        pkgs.coreutils
        pkgs.jq
        pkgs.systemd
        pkgs.util-linux
        pkgs.kdePackages.kde-cli-tools
      ]
    }:$PATH"
    export HELIX_WORKSPACE_SCRIPT=${../config/workspace/recall.js}
    export HELIX_WORKSPACE_USER=${lib.escapeShellArg helix.user}
    exec ${pkgs.bash}/bin/bash ${../scripts/workspace-recall.sh} "$@"
  '';

  # nixos-helix#225: curated, reproducible Netdata views for the Gaze monitoring
  # slot. Read-only data in the Nix store (no secrets, no URLs, no ports, no
  # collectors, no daemon). Nothing consumes it yet: the Gaze slot keeps the bare
  # parent URL until the owner has reviewed the views visually. Contexts are
  # candidates; "coverage" says what the repo can and cannot evidence.
  # Rollback: delete the one environment.etc line below and rebuild.
  presetsJson = ''
    {
      "schema": 1,
      "issue": "nixos-helix#225",
      "status": "proposed",
      "linked_into_gaze": false,
      "owner_review": "pending",
      "rollback": "Remove environment.etc helix/netdata-presets.json from desktop/workspace.nix and rebuild. Nothing else reads it and the Gaze slot URL is unchanged.",
      "inventory": {
        "parent": "Infernalnexus Netdata parent",
        "streamed_nodes": ["infernalnexus", "helix"],
        "deployed_version": "unverified: not inventoried offline",
        "native_preset_mechanism": "unverified: confirm on the deployed parent before adoption",
        "metric_contexts": "candidates only: confirm against the parent contexts list",
        "mechanism_choice": "native dashboard views over the existing parent; no second stack",
        "if_native_unavailable": "propose a reversible supported alternative and obtain owner approval before implementing; none is implemented here"
      },
      "constraints": {
        "new_daemons": false,
        "new_ports": false,
        "new_metric_store": false,
        "new_collectors": false,
        "secrets": false
      },
      "layout": {
        "slot": "Gaze cell 1, top-right",
        "width_px": 1920,
        "height_px": 807,
        "height_note": "856 less the 49 px panel reservation; the inset is supplied at runtime",
        "columns": 3,
        "rows": 2,
        "max_panels": 6
      },
      "navigation": {
        "address": "view id",
        "order": ["estate", "network", "storage-services", "factory", "history"],
        "wraps": true
      },
      "states": {
        "live": "node connected and the series sampled recently",
        "idle": "node live and series sampled; a low or zero value is a measurement",
        "stale": "known series whose newest sample is older than three update intervals; show as a gap and never zero",
        "unknown": "the parent cannot say (node disconnected or query failed); never healthy",
        "uninstrumented": "no collector is evidenced for this node or series; shown as not collected, never as idle or healthy"
      },
      "coverage_profiles": {
        "host-default": {
          "helix": "configured: default host collectors are not disabled in services/netdata.nix",
          "infernalnexus": "unverified: no repo evidence of its collectors"
        },
        "helix-gpu": {
          "helix": "configured: go.d nvidia_smi job helix-gpu",
          "infernalnexus": "not evidenced: no GPU collector known"
        },
        "helix-smart": {
          "helix": "configured: go.d smartctl job helix-storage",
          "infernalnexus": "unverified: no repo evidence of its collectors"
        },
        "parent-only": {
          "helix": "not applicable",
          "infernalnexus": "unverified: no repo evidence of its collectors"
        }
      },
      "windows": [
        {"id": "15m", "seconds": 900, "kind": "short"},
        {"id": "1h", "seconds": 3600, "kind": "short", "note": "Helix child keeps one hour in RAM"},
        {"id": "24h", "seconds": 86400, "kind": "long", "requires": "parent retention, unverified"},
        {"id": "7d", "seconds": 604800, "kind": "long", "requires": "parent retention, unverified"}
      ],
      "views": [
        {
          "id": "estate",
          "title": "Estate overview",
          "series": [
            {"id": "estate.cpu", "context": "system.cpu", "title": "CPU utilisation", "unit": "percent", "scope": "per node, all cores; never summed across nodes", "coverage": "host-default"},
            {"id": "estate.ram", "context": "system.ram", "title": "Memory used", "unit": "MiB", "scope": "per node, host RAM; never summed across nodes", "coverage": "host-default"},
            {"id": "estate.io", "context": "system.io", "title": "Disk I/O read and write", "unit": "KiB/s", "scope": "per node, all block devices combined", "coverage": "host-default"},
            {"id": "estate.net", "context": "system.net", "title": "Network traffic in and out", "unit": "kilobits/s", "scope": "per node, Netdata host aggregate; each node is its own end, no cross-node sum", "coverage": "host-default"},
            {"id": "estate.nodes", "source": "node-state", "title": "Reachability and data freshness", "unit": "state and sample age", "scope": "per streamed node from the parent node list", "coverage": "parent-only"},
            {"id": "estate.gpu-temp", "context": "nvidia_smi.gpu_temperature", "title": "GPU temperature", "unit": "degrees Celsius", "scope": "per GPU where reported", "coverage": "helix-gpu"}
          ],
          "links": []
        },
        {
          "id": "network",
          "title": "Network",
          "series": [
            {"id": "network.phys", "context": "net.net", "title": "Physical interface RX and TX", "unit": "kilobits/s", "scope": "per node and interface, interface_type real only; virtual interfaces are never added", "coverage": "host-default"},
            {"id": "network.virt", "context": "net.net", "title": "Virtual interface RX and TX", "unit": "kilobits/s", "scope": "per node and interface, interface_type virtual only, shown apart from physical", "coverage": "host-default"},
            {"id": "network.speed", "context": "net.speed", "title": "Link speed where reported", "unit": "kilobits/s", "scope": "per physical interface; absent means unknown, saturation is not inferred", "coverage": "host-default"},
            {"id": "network.errors", "context": "net.errors", "title": "Interface errors", "unit": "errors/s", "scope": "per node and interface", "coverage": "host-default"},
            {"id": "network.drops", "context": "net.drops", "title": "Interface drops", "unit": "drops/s", "scope": "per node and interface", "coverage": "host-default"},
            {"id": "network.retrans", "context": "ip.tcperrors", "title": "TCP retransmitted segments", "unit": "segments/s", "scope": "per node, host TCP stack; dimension RetransSegs", "coverage": "host-default"}
          ],
          "links": []
        },
        {
          "id": "storage-services",
          "title": "Storage and services",
          "series": [
            {"id": "storage.io", "context": "disk.io", "title": "Storage throughput", "unit": "KiB/s", "scope": "per node and device; Infernalnexus is the subject, Helix devices are labelled", "coverage": "host-default"},
            {"id": "storage.await", "context": "disk.await", "title": "Storage latency", "unit": "milliseconds", "scope": "per node and device", "coverage": "host-default"},
            {"id": "storage.space", "context": "disk.space", "title": "Space used", "unit": "GiB", "scope": "per node and mount", "coverage": "host-default"},
            {"id": "storage.smart", "context": "smartctl.device_smart_overall_health_status", "title": "Drive SMART health", "unit": "status", "scope": "per device; Helix only until Infernalnexus is evidenced", "coverage": "helix-smart"},
            {"id": "storage.nas-net", "context": "net.net", "title": "NAS-facing traffic", "unit": "kilobits/s", "scope": "only the Infernalnexus interface facing the NAS, which is not yet identified; no panel until named", "coverage": "parent-only", "state_until_named": "unknown"}
          ],
          "links": [
            {"to": "hamfence", "slot": "Gaze cell 2", "purpose": "service-health authority; Netdata does not decide service health"}
          ]
        },
        {
          "id": "factory",
          "title": "Factory",
          "series": [
            {"id": "factory.cpu", "context": "system.cpu", "title": "Helix CPU utilisation", "unit": "percent", "scope": "node helix only", "coverage": "host-default"},
            {"id": "factory.gpu", "context": "nvidia_smi.gpu_utilization", "title": "Helix GPU utilisation", "unit": "percent", "scope": "per GPU on helix; whole-GPU, not per process", "coverage": "helix-gpu"},
            {"id": "factory.vram", "context": "nvidia_smi.gpu_frame_buffer_memory_usage", "title": "Helix GPU memory", "unit": "bytes", "scope": "per GPU on helix; whole-GPU, not per process", "coverage": "helix-gpu"},
            {"id": "factory.power", "context": "nvidia_smi.gpu_power_draw", "title": "Helix GPU power", "unit": "watts", "scope": "per GPU on helix; whole-GPU, not per process", "coverage": "helix-gpu"},
            {"id": "factory.io", "context": "system.io", "title": "Helix disk I/O", "unit": "KiB/s", "scope": "node helix only", "coverage": "host-default"},
            {"id": "factory.net", "context": "system.net", "title": "Helix network traffic", "unit": "kilobits/s", "scope": "node helix only; one end of each link", "coverage": "host-default"}
          ],
          "attribution": "none: no per-process or inference collector is evidenced, so activity is not attributed to a job",
          "links": [
            {"to": "observatory", "slot": "Gaze cell 0", "purpose": "hamLife progress; not recreated here"}
          ]
        },
        {
          "id": "history",
          "title": "History",
          "series_refs": ["estate.cpu", "estate.net", "estate.ram"],
          "windows": ["15m", "1h", "24h", "7d"],
          "links": []
        }
      ],
      "gaps": [
        {"id": "router", "layer": "router", "evidence": "none in this repo", "effect": "no panel", "decision": "owner"},
        {"id": "switches", "layer": "switches", "evidence": "none in this repo", "effect": "no panel", "decision": "owner"},
        {"id": "remote-nodes", "layer": "nodes other than infernalnexus and helix", "evidence": "none: the parent is documented to receive only those two", "effect": "no panel", "decision": "owner"},
        {"id": "wan", "layer": "WAN", "evidence": "none: no measured WAN source", "effect": "no panel", "decision": "owner"},
        {"id": "overlay", "layer": "overlay or VPN links", "evidence": "none: no distinct overlay collector", "effect": "virtual interfaces shown apart, not called overlay", "decision": "owner"},
        {"id": "nas", "layer": "NAS device metrics", "evidence": "none: no NAS-side collector", "effect": "NAS-facing traffic only as Infernalnexus interface counters once identified", "decision": "owner"},
        {"id": "infernalnexus-collectors", "layer": "Infernalnexus collector list", "evidence": "not in this repo", "effect": "its series stay unverified", "decision": "owner"},
        {"id": "inference", "layer": "inference and per-process attribution", "evidence": "none", "effect": "no attribution", "decision": "owner"}
      ]
    }
  '';
in
{
  environment.systemPackages = [ workspace ];
  environment.etc."helix/netdata-presets.json".text = presetsJson;
  environment.etc."xdg/autostart/helix-desktop-prime.desktop".text = ''
    [Desktop Entry]
    Type=Application
    Name=Desktop Prime
    Comment=Restore the canonical Helix recreational workspace
    Exec=${workspace}/bin/helix-desktop-prime --login
    OnlyShowIn=KDE;
    NoDisplay=true
  '';
}
