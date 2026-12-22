# Helix CI recipe registry (Operation Captive Power, increment 1).
#
# Each recipe is reviewed Nix data:
#   repo, repoId            the repository it may run for (pinned numeric id)
#   reviewedWorkflowsTrees  `.github/workflows` tree ids whose hosted CI it reproduces
#   reviewedRunnerBlobs     path -> git blob id for every candidate file that
#                           decides how tests are found, run or counted
#   mustBeAbsent            paths that would change discovery or interpreter
#                           start-up; either kind of mismatch refuses the job
#                           before any candidate code runs (action_required, B3)
#   toolchain               packages baked into the image; the guest fetches nothing
#   userNamespaces          whether steps may create user namespaces (M3)
#   minTests                the declared test-count floor
#   timeoutSec              whole-recipe wall clock
#   cpuFloorUsec            host-side: a timeout with less guest CPU use than this
#                           was host starvation, so `neutral`, not `timed_out`
#                           (M8; initial values, calibrated in Phase 5 Q5)
#   steps                   argv lists run as uid `ci` in the verified checkout
#
# argv placeholders the supervisor substitutes: {runner} is a root-owned
# directory holding the pinned runner files, written from their pinned blobs,
# so a step executes the reviewed bytes even if the checkout differs or a test
# rewrites them mid-run.
#
# A step's `count` says where its test count comes from: "channel" (the
# trusted image runner's report on fd 3) or "stdout" (the last stdout line of
# a pinned runner). The floor and the counts are accident detectors, not a
# security control: in-process test code can still lie (docs/helix-ci.md).
{ pkgs }:
let
  inherit (pkgs) lib;
  python = pkgs.python312;
  trustedRunner = ./test-runner.py;
  # The trusted runner, under the image's interpreter, isolated from the
  # environment and the user site directory.
  runTrusted =
    mode: args:
    [
      "${python}/bin/python3"
      "-I"
      "${trustedRunner}"
      mode
    ]
    ++ args;
  base = [
    pkgs.bashNonInteractive
    pkgs.coreutils
    pkgs.diffutils
    pkgs.findutils
    pkgs.gawk
    pkgs.gnugrep
    pkgs.gnused
    pkgs.gnutar
    pkgs.gzip
    pkgs.procps
    pkgs.util-linux
  ];
  # Files that change test discovery or interpreter start-up for every test
  # process, at the root and under tests/.
  absentDiscoveryFiles =
    lib.concatMap
      (name: [
        name
        "tests/${name}"
      ])
      [
        "conftest.py"
        "setup.cfg"
        "sitecustomize.py"
        "usercustomize.py"
      ];
  definitions = {
    hamlife-suite = {
      repo = "tristanmcmahon/hamLife";
      repoId = 1495388375;
      # hamLife origin/main 6622bf67: `.github/workflows` runs scripts/run-suite.sh.
      reviewedWorkflowsTrees = [ "40ec534f29e2a3e6a88d7b8774806e14595b154f" ];
      reviewedRunnerBlobs = {
        "scripts/run-suite.sh" = "c08e3f1d93246c6dfffca1bfb8b68351ce0d9f07";
        "tests/__init__.py" = "0e84b34545aa63b44eddc3b910bd766d77e82f48";
        "pyproject.toml" = "b20e2ad72b2133cd0ef8a544ab280c2bb57ab2e8";
      };
      mustBeAbsent = absentDiscoveryFiles;
      toolchain = base ++ [
        python
        pkgs.gitMinimal
        pkgs.bubblewrap
        pkgs.openssh
      ];
      # hamLife's own tests drive bubblewrap, which needs unprivileged user
      # namespaces. That widens the guest kernel surface reachable from uid
      # `ci` (review M3); it is accepted for this recipe only and recorded.
      userNamespaces = true;
      # Hosted main ran 3132 tests on 2026-12-22.
      minTests = 3000;
      timeoutSec = 1200;
      cpuFloorUsec = 120000000;
      steps = [
        {
          name = "git-identity";
          argv = [
            "git"
            "config"
            "--global"
            "user.email"
            "ci@example.invalid"
          ];
          timeoutSec = 30;
        }
        {
          name = "git-name";
          argv = [
            "git"
            "config"
            "--global"
            "user.name"
            "ci"
          ];
          timeoutSec = 30;
        }
        {
          # Collection-only, by the image's runner: the count the suite must equal.
          name = "collect";
          argv = runTrusted "collect" [
            "tests"
            "."
          ];
          timeoutSec = 120;
          count = "channel";
        }
        {
          # The pinned blob of scripts/run-suite.sh, not the checkout's copy.
          name = "suite";
          argv = [
            "${pkgs.bashNonInteractive}/bin/bash"
            "{runner}/scripts/run-suite.sh"
            "."
          ];
          env = {
            CI = "1";
            HAM_SUITE_JOBS = "4";
            HAM_SUITE_PROGRESS = "0";
          };
          timeoutSec = 1080;
          count = "stdout";
        }
      ];
    };
    hamlights-unit = {
      repo = "tristanmcmahon/hamLights";
      repoId = 1495421279;
      # hamLights main `.github/workflows` (test.yml: unittest + compileall).
      reviewedWorkflowsTrees = [ "549126af7776723a0c686bc6d9e25bb35e7d3ac0" ];
      # The runner is the image's own. hamLights has no tests/__init__.py, so
      # one appearing would run code in every test process: it must stay absent.
      reviewedRunnerBlobs = { };
      mustBeAbsent = absentDiscoveryFiles ++ [ "tests/__init__.py" ];
      toolchain = base ++ [ python ];
      userNamespaces = false;
      # Hosted main ran 61 tests on 2026-12-21.
      minTests = 50;
      timeoutSec = 300;
      cpuFloorUsec = 15000000;
      steps = [
        {
          name = "collect";
          argv = runTrusted "collect" [ "tests" ];
          timeoutSec = 60;
          count = "channel";
        }
        {
          name = "unittest";
          argv = runTrusted "run" [ "tests" ];
          timeoutSec = 180;
          count = "channel";
        }
        {
          name = "compileall";
          argv = [
            "${python}/bin/python3"
            "-I"
            "-m"
            "compileall"
            "-q"
            "server.py"
            "scripts"
          ];
          timeoutSec = 60;
        }
      ];
    };
  };
  # What the guest and the host read. Store paths make the digest cover the
  # exact toolchain and runner; changing any of it changes the recipe digest.
  render =
    name: recipe:
    let
      data = {
        inherit name;
        inherit (recipe)
          repo
          repoId
          reviewedWorkflowsTrees
          reviewedRunnerBlobs
          mustBeAbsent
          userNamespaces
          minTests
          timeoutSec
          cpuFloorUsec
          ;
        path = lib.makeBinPath recipe.toolchain;
        steps = map (
          step:
          {
            env = { };
            count = null;
          }
          // step
        ) recipe.steps;
      };
    in
    data // { digest = builtins.hashString "sha256" (builtins.toJSON data); };
in
{
  inherit definitions;
  recipes = lib.mapAttrs render definitions;
}
