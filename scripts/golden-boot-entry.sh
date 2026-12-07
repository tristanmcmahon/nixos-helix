#!/usr/bin/env bash
# Read-only legacy/content-hash entry verification. Never changes ESP.
# Usage: golden_find_boot_entry ESP PROFILE GENERATION CLOSURE
golden_find_boot_entry() {
  local esp=$1 profile=$2 generation=$3 closure=$4
  local entry name hash actual line key value token init_count kernel_count initrd_count valid
  local found=0 result="" title version rel
  [[ $profile =~ ^[a-zA-Z0-9_-]+$ && $generation =~ ^[0-9]+$ ]] || return 1
  for entry in "$esp"/loader/entries/nixos-*.conf; do
    [[ -f $entry && ! -L $entry && -r $entry ]] || continue
    name=${entry##*/}
    if [[ $name == "nixos-${profile}-generation-${generation}.conf" ]]; then
      hash=""
    elif [[ $name =~ ^nixos-([0-9a-f]{64})\.conf$ ]]; then
      hash=${BASH_REMATCH[1]}
      actual=$(sha256sum -- "$entry") || continue
      [[ ${actual%% *} == "$hash" ]] || continue
    else
      # Counted trial entries are deliberately not accepted as permanent golden.
      continue
    fi
    title="" version="" init_count=0 kernel_count=0 initrd_count=0 valid=1
    while IFS= read -r line || [[ -n $line ]]; do
      key=${line%% *}
      value=${line#* }
      case "$key" in
        title) title=$value ;;
        version) version=$value ;;
        options)
          # Split on whitespace without pathname expansion.
          local -a words=()
          read -r -a words <<< "$value"
          for token in "${words[@]}"; do
            if [[ $token == init=* ]]; then
              init_count=$((init_count + 1))
              [[ $token == "init=$closure/init" ]] || valid=0
            fi
          done ;;
        linux|initrd|devicetree)
          [[ $value == /* && $value != *//* && $value != */../* && $value != */.. && $value != */./* && $value != */. ]] || { valid=0; continue; }
          rel=${value#/}
          [[ -f "$esp/$rel" && -r "$esp/$rel" && ! -L "$esp/$rel" ]] || valid=0
          case "$key" in
            linux) kernel_count=$((kernel_count + 1)) ;;
            initrd) initrd_count=$((initrd_count + 1)) ;;
          esac ;;
      esac
    done < "$entry"
    if [[ -n $hash ]]; then
      [[ $title == "NixOS [$profile]" && $version == "Generation $generation "* ]] || valid=0
    fi
    if ((valid && init_count == 1 && kernel_count == 1 && initrd_count >= 1)); then
      found=$((found + 1))
      result=$entry
    fi
  done
  [[ $found == 1 ]] || return 1
  printf '%s\n' "$result"
}
