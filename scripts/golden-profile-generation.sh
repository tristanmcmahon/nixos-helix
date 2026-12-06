#!/usr/bin/env bash
# Named Nix profiles advance generations when repointed.
golden_profile_current_generation() {
  local profile=$1 name=$2 link generation
  link=$(readlink -- "$profile") || return 1
  link=${link##*/}
  [[ $link == "$name"-*-link ]] || return 1
  generation=${link#"$name"-}
  generation=${generation%-link}
  [[ $generation =~ ^[0-9]+$ ]] || return 1
  printf '%s\n' "$generation"
}
