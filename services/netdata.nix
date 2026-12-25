{
  config,
  lib,
  pkgs,
  ...
}:

let
  infernalnexus = import ../config/infernalnexus.nix;
  parentAddress = infernalnexus.host;
  streamKeyFile = "/var/lib/netdata/parent-api-key";

  nvidiaCollector = pkgs.writeText "netdata-nvidia-smi.conf" ''
    update_every: 5
    autodetection_retry: 30

    jobs:
      - name: helix-gpu
        binary_path: ${config.hardware.nvidia.package}/bin/nvidia-smi
        loop_mode: yes
        timeout: 10
  '';

  smartCollector = pkgs.writeText "netdata-smartctl.conf" ''
    update_every: 10

    jobs:
      - name: helix-storage
        poll_devices_every: 60
  '';

  # Estate connectivity for the Gaze dashboard (owner request 2026-12-25): round trip and loss from Helix to the
  # router, the NAS and Cloudflare, and DNS lookup time against 1.1.1.1 (and the router's resolver for comparison).
  # Unprivileged UDP ping: Helix's net.ipv4.ping_group_range already admits every group, so no capability is added.
  estateRouter = "192.168.1.1";
  pingCollector = pkgs.writeText "netdata-ping.conf" ''
    update_every: 5

    jobs:
      - name: estate
        privileged: no
        packets: 5
        interval: 100ms
        hosts:
          - ${estateRouter}
          - ${parentAddress}
          - 1.1.1.1
  '';

  dnsQueryCollector = pkgs.writeText "netdata-dns-query.conf" ''
    update_every: 10

    jobs:
      - name: cloudflare
        record_types:
          - A
        domains:
          - cloudflare.com
        servers:
          - 1.1.1.1
      - name: router
        record_types:
          - A
        domains:
          - cloudflare.com
        servers:
          - ${estateRouter}
  '';

  systemdCollector = pkgs.writeText "netdata-systemdunits.conf" ''
    update_every: 5

    jobs:
      - name: services
        include:
          - '*.service'
        collect_unit_files: true
        collect_unit_files_every: 300
  '';
in
{
  config = lib.mkIf config.helix.monitoring.enable {
    helix.health.criticalUnits = [ "netdata.service" ];

    services.netdata = {
      enable = true;
      package = pkgs.netdata.override {
        withCloudUi = true;
        withNdsudo = true;
      };
      enableAnalyticsReporting = false;

      config = {
        global = {
          hostname = "helix";
          "update every" = 5;
        };

        db = {
          db = "ram";
          retention = 3600;
        };

        # Helix is a streaming child: the Infernalnexus parent runs anomaly
        # detection and alerts on the streamed data, so running them here too
        # only spends CPU and memory.
        ml.enabled = "no";
        health.enabled = "no";

        plugins = {
          # Helix runs no Nagios-style check scripts; without the config
          # directory, which NixOS never creates, scripts.d logs a watch
          # error every minute.
          "scripts.d" = "no";
          # Unused collectors: OpenTelemetry ingestion and viewer, live socket
          # viewer, kernel debugfs, netfilter accounting and traffic-control
          # QoS. Host, process, sensor, NVIDIA, SMART and systemd metrics stay.
          otel = "no";
          "otel-signal-viewer" = "no";
          "network-viewer" = "no";
          debugfs = "no";
          nfacct = "no";
          tc = "no";
          # Helix has no BMC: freeipmi polls one anyway, logging kernel
          # warnings for about ten minutes each boot before giving up.
          freeipmi = "no";
        };

        web = {
          "default port" = 19999;
          "bind to" = "127.0.0.1:19999";
          "allow connections from" = "localhost";
          "allow dashboard from" = "localhost";
          "allow streaming from" = "localhost";
          "allow management from" = "localhost";
          "allow netdata.conf from" = "localhost";
          "allow mcp from" = "localhost";
        };

        "host labels" = {
          role = "workstation";
          site = "home";
          gpu = "rtx-5080";
          owner = "nixos-helix";
        };
      };

      configDir = {
        # The NixOS Netdata module symlinks configDir entries into
        # /etc/netdata/conf.d. Keep stream.conf pointed at mutable runtime state
        # so the pairing UUID never enters the Nix store.
        "stream.conf" = "/run/netdata-stream.conf";
        "go.d/nvidia_smi.conf" = nvidiaCollector;
        "go.d/smartctl.conf" = smartCollector;
        "go.d/systemdunits.conf" = systemdCollector;
        "go.d/ping.conf" = pingCollector;
        "go.d/dns_query.conf" = dnsQueryCollector;
      };

      extraNdsudoPackages = [ pkgs.smartmontools ];
    };

    # netdata-stream-config renders the mutable target used by the configDir
    # symlink above. The API UUID never enters the Nix store.

    systemd.services.netdata-stream-config = {
      description = "Render Helix Netdata parent stream configuration";
      before = [ "netdata.service" ];
      requiredBy = [ "netdata.service" ];
      serviceConfig = {
        Type = "oneshot";
        User = "root";
        Group = "root";
      };
      script = ''
                key_file=${lib.escapeShellArg streamKeyFile}
                output=/run/netdata-stream.conf

                if [[ -s "$key_file" ]]; then
                  key=$(tr -d '\r\n' < "$key_file")
                  if [[ ! "$key" =~ ^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$ ]]; then
                    echo "Netdata parent stream key is malformed: $key_file" >&2
                    exit 1
                  fi

                  umask 077
                  cat > "$output" <<EOF
        [stream]
            enabled = yes
            destination = ${parentAddress}:19999
            api key = $key
            enable compression = yes
            send charts matching = *
            buffer size bytes = 10485760
            reconnect delay = 5s
        EOF
                else
                  umask 077
                  cat > "$output" <<'EOF'
        [stream]
            enabled = no
        EOF
                fi

                chown root:netdata "$output"
                chmod 0640 "$output"
      '';
    };

    systemd.services.netdata = {
      requires = lib.mkAfter [ "netdata-stream-config.service" ];
      after = lib.mkAfter [ "netdata-stream-config.service" ];
      path = lib.mkAfter [
        config.hardware.nvidia.package
        pkgs.smartmontools
      ];
    };

    users.users.netdata.extraGroups = lib.mkAfter [
      "video"
      "render"
    ];
  };
}
