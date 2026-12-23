# Helix CI recipe registry (Operation Captive Power, increment 1).
#
# Each recipe is reviewed Nix data:
#   repoId                  the repository it may run for (pinned numeric id)
#   reviewedWorkflowsTrees  `.github/workflows` tree ids whose hosted CI it reproduces
#   reviewedRunnerBlobs     path -> git blob id for every candidate file that
#                           decides how tests are found, run or counted
#   mustBeAbsent            paths that would change discovery or interpreter
#                           start-up
#   stdlibShadowFree        directories that end up first on sys.path in the
#                           trusted runner: no entry there may shadow a
#                           standard-library module (json.py, tempfile.pyc,
#                           unittest/ ...) and no __init__ may be anything but
#                           source. Any mismatch refuses the job before
#                           candidate code runs (action_required; B3, H-B)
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
# directory holding the pinned blobs, so a step that executes a pinned file
# runs the reviewed bytes even if a test rewrites the checkout mid-run.
#
# A step's `count` says where its test count comes from: "channel" (the
# trusted image runner's report pipe, which includes skips) or "stdout" (the
# last stdout line of a pinned runner, which does not). The floor and the counts are accident detectors, not a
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
  # Files that change test discovery for every test process, at the root and
  # under tests/. (sitecustomize and usercustomize are only read from the
  # site directories, not the checkout; they are listed because it costs
  # nothing. The real start-up vector is stdlib shadowing: stdlibShadowFree.)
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
    suite-a = {
      repoId = 1495388375;
      reviewedWorkflowsTrees = [
        "40ec534f29e2a3e6a88d7b8774806e14595b154f"
        "9e16c5471518fab72ef6d75001ad5d2ee62477c6" # Captive Power D7 + L-a: added beside the reviewed tree; the old one is removed once the workflow PR merges
      ];
      # The suite runs under the image's runner, not the repository's own
      # parallel script, so skips are counted and nothing in scripts/ executes
      # as the runner. tests/__init__.py runs in the runner's process, so it
      # is pinned.
      reviewedRunnerBlobs = {
        "tests/__init__.py" = "0e84b34545aa63b44eddc3b910bd766d77e82f48";
        "pyproject.toml" = "b20e2ad72b2133cd0ef8a544ab280c2bb57ab2e8";
      };
      mustBeAbsent = absentDiscoveryFiles;
      stdlibShadowFree = [
        "."
        "tests"
      ];
      toolchain = base ++ [
        python
        pkgs.gitMinimal
        pkgs.bubblewrap
        pkgs.openssh
      ];
      # This repository's own tests drive bubblewrap, which needs unprivileged user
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
          # Serial, like hosted CI before the parallel runner; reports skips.
          name = "suite";
          argv = runTrusted "run" [
            "tests"
            "."
          ];
          env.CI = "1";
          timeoutSec = 1080;
          count = "channel";
        }
      ];
    };
    unit-b = {
      repoId = 1495421279;
      # The repository's main `.github/workflows` (unittest + compileall).
      reviewedWorkflowsTrees = [
        "549126af7776723a0c686bc6d9e25bb35e7d3ac0"
        "a51d862d2a3ba8386035b6c7115e418f0c52d8bd" # Captive Power D7 + L-a: added beside the reviewed tree; the old one is removed once the workflow PR merges
      ];
      # The runner is the image's own. The repository has no tests/__init__.py, so
      # one appearing would run code in every test process: it must stay absent.
      reviewedRunnerBlobs = { };
      mustBeAbsent = absentDiscoveryFiles ++ [ "tests/__init__.py" ];
      # Discovery runs with tests/ as the top level, so tests/ is first on
      # sys.path (this also refuses tests/__init__.pyc and friends).
      stdlibShadowFree = [ "tests" ];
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
          repoId
          reviewedWorkflowsTrees
          reviewedRunnerBlobs
          mustBeAbsent
          stdlibShadowFree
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
