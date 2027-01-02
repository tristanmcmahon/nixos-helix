from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path

from .packing import simulate_migration
from .storage import topology_fingerprint

CSV_FIELDS = ["appid","name","play_hours","playtime_confidence","ownership_confidence","ownership_reason",
              "last_played","metacritic","metacritic_source","metacritic_confidence","critic_score","critic_source",
              "critic_confidence","critic_url_or_identifier","critic_platform","critic_match_reason","engagement_priority",
              "desirability_score","install_priority","linux_priority_adjustment","linux_compatibility_score",
              "linux_compatibility_tier","linux_compatibility_confidence","linux_compatibility_source",
              "linux_compatibility_evidence","size_gib","size_confidence","size_source","currently_installed","current_library",
              "io_score","io_sensitivity","io_confidence","io_evidence","override_applied","candidate_status","proposed_tier",
              "migration_action","placement_reason"]


def _table(rows: list[dict]) -> str:
    out=["| App ID | Game | Hours | Critic | Source | Engage | Score | Linux | Install | GiB | I/O | Tier | Action |",
         "|---:|---|---:|---:|---|---:|---:|---:|---:|---:|---|---|---|"]
    for r in rows:
        source=r['critic_source'].replace('steam_metacritic','Steam Metacritic') or 'none'
        out.append(f"| {r['appid']} | {r['name'].replace('|','/')} | {r['play_hours']:.2f} | {r['critic_score'] if r['critic_score'] is not None else '—'} | {source} | {r['engagement_priority']:.1f} | {r['desirability_score'] if r['desirability_score'] is not None else '—'} | {r.get('linux_compatibility_score', 50):.0f} ({r.get('linux_compatibility_tier', 'UNKNOWN')}) | {r.get('install_priority', '—')} | {r['size_gib'] if r['size_gib'] is not None else '—'} | {r['io_sensitivity']} ({r['io_confidence']}) | {r['proposed_tier'] or 'NONE'} | {r['migration_action']} |")
    return "\n".join(out)


def _io_table(rows: list[dict]) -> str:
    out=["| Rank | App ID | Game | GiB | I/O score | Class | Confidence | Evidence | Override | Selected tier |",
         "|---:|---:|---|---:|---:|---|---|---|---|---|"]
    for rank,r in enumerate(rows,1):
        out.append(f"| {rank} | {r['appid']} | {r['name'].replace('|','/')} | {r['size_gib']:.2f} | {r['io_score']:.2f} | {r['io_sensitivity']} | {r['io_confidence']} | {r['io_evidence'].replace('|','/')} | {'yes' if r['override_applied'] else 'no'} | {r['proposed_tier'] or 'NONE'} |")
    return "\n".join(out)


def _capacity_table(rows: list[dict]) -> str:
    out=["| App ID | Game | Hours | Critic | Source | Desirability | Estimated GiB | Installed |",
         "|---:|---|---:|---:|---|---:|---:|---|"]
    for r in rows:
        out.append(f"| {r['appid']} | {r['name'].replace('|','/')} | {r['play_hours']:.2f} | {r['critic_score'] if r['critic_score'] is not None else '—'} | {r['critic_source'] or 'none'} | {r['desirability_score'] if r['desirability_score'] is not None else '—'} | {r['size_gib']:.2f} | {'yes' if r['currently_installed'] else 'no'} |")
    return "\n".join(out)


def _migration(rows: list[dict], storage: dict, generated_at: str) -> tuple[str, int]:
    simulation=simulate_migration(rows,storage)
    lines=["# Transactional Steam migration plan","",f"Generated: `{generated_at}`","",
           "**INERT PLAN — DO NOT EXECUTE WITHOUT A SEPARATE HUMAN-APPROVED EXECUTION PASS.**","",
           "Every future move must follow: copy/move → verify destination bytes/files → verify destination manifest and Steam recognition → only then remove the source. On failure, keep the verified source, remove only an incomplete destination after explicit approval, and stop the batch.","",
           "| Step | App ID | Game | Source | Destination | GiB | Expected free NVMe | Expected free destination | Verification |",
           "|---:|---:|---|---|---|---:|---:|---:|---|"]
    for snapshot in simulation["steps"]:
        number=snapshot["step"]; row=snapshot["row"]
        action=row["migration_action"]
        dest=row["proposed_tier"]; source=row["current_library"] if row["currently_installed"] else "not installed"
        size=row["size_gib"]
        if action=="REMOVE_OR_LEAVE_UNINSTALLED":
            dest="NONE (approved removal)"; destination_free="—"
            verify="human approval, Steam uninstall, source manifest absent, free-space check"
        else:
            destination_free=f"{snapshot['after_verified_source_removal'][dest]:.1f}"; verify="destination capacity before copy, byte-size/files, manifest, Steam recognition, then source removal"
        lines.append(f"| {number} | {row['appid']} | {row['name'].replace('|','/')} | {source} | {dest} | {size:.2f} | {snapshot['after_verified_source_removal']['NVME']:.1f} | {destination_free} | {verify} |")
    lines += ["","## Mandatory batch gates","",
              "After every batch: re-run storage discovery; confirm UUIDs and labels; confirm Steam is not updating affected titles; verify manifests; compare expected and actual free space; ensure the 150 GiB Ollama reserve remains intact. Stop on any discrepancy.","",
              "No commands in this document perform a migration."]
    lines += ["",f"Simulation minimum physical NVMe free space: **{simulation['minimum_nvme_free']:.1f} GiB**."]
    return "\n".join(lines)+"\n",len(simulation["steps"])


def write_reports(root: Path, rows: list[dict], storage: dict, steam: dict, allocation: dict,
                  benchmark: dict, config: dict, remote_visibility: str) -> dict:
    generated=dt.datetime.now(dt.timezone.utc).isoformat()
    with (root/"steam-storage-plan.csv").open("w",newline="") as handle:
        writer=csv.DictWriter(handle,fieldnames=CSV_FIELDS,extrasaction="ignore",lineterminator="\n"); writer.writeheader(); writer.writerows(rows)
    plan_json={"schema_version":1,"generated_at":generated,"topology":topology_fingerprint(storage),
               "policy":config,"allocation":allocation,"games":rows}
    (root/"steam-storage-plan.json").write_text(json.dumps(plan_json,indent=2,sort_keys=True))
    selected=[r for r in rows if r["proposed_tier"]]
    manual=sorted([r for r in rows if r["candidate_status"].startswith("MANUAL")],key=lambda r:r["play_hours"],reverse=True)
    unscored=sorted([r for r in rows if r["candidate_status"]=="RECOMMENDED — NO CRITIC SCORE"],key=lambda r:r["play_hours"],reverse=True)
    excluded=[r for r in rows if r["candidate_status"]=="EXCLUDED <=10H"]
    cap=[r for r in rows if r["candidate_status"]=="EXCLUDED CAPACITY"]
    disks=[storage["nvme"],*storage["sata"]]
    storage_lines="\n".join(f"| {d.role} | `{d.path}` | {d.model or 'unknown'} | {d.label} | {d.uuid} | `{d.mountpoint}` | {d.capacity_bytes/1024**3:.1f} | {d.available_bytes/1024**3:.1f} |" for d in disks)
    capacity_rows=[]
    legacy=config["legacy_comparison"]
    for disk in disks:
        capacity=disk.capacity_bytes/1024**3; steam_bytes=allocation["used"][disk.role]
        if disk.role=="NVME":
            ollama=config["nvme"]["ollama_reserve_gib"]; operational=config["nvme"]["operational_headroom_gib"]
            patch=config["nvme"]["patch_staging_reserve_gib"]; floor=0.0
            legacy_effective=(capacity-ollama-operational)/(1+legacy["nvme_per_title_allowance"])
        else:
            ollama=0.0; operational=0.0; patch=config["sata"]["patch_staging_reserve_gib"]
            floor=capacity*config["sata"]["permanent_free_fraction"]
            legacy_effective=capacity*legacy["sata_max_utilisation"]/(1+legacy["sata_per_title_allowance"])
        genuinely_free=capacity-steam_bytes-ollama-operational-patch-floor
        if genuinely_free < -1e-6: raise ValueError(f"reserve accounting exceeds {disk.role} capacity")
        capacity_rows.append({"role":disk.role,"capacity":capacity,"steam":steam_bytes,"physical_free":capacity-steam_bytes,
                              "ollama":ollama,"operational":operational,"patch":patch,"floor":floor,
                              "genuinely_free":genuinely_free,"legacy_effective":legacy_effective,"budget":allocation["budgets"][disk.role]})
    capacity_lines="\n".join(f"| {x['role']} | {x['capacity']:.1f} | {x['steam']:.1f} | {x['physical_free']:.1f} | {x['ollama']:.1f} | {x['operational']:.1f} | {x['patch']:.1f} | {x['floor']:.1f} | {x['genuinely_free']:.1f} |" for x in capacity_rows)
    comparison_lines="\n".join(f"| {x['role']} | {x['legacy_effective']:.1f} | {x['budget']:.1f} | {x['budget']-x['legacy_effective']:+.1f} |" for x in capacity_rows)
    benchmark_lines="\n".join(f"| {role} | {result.get('seq_read_mib_s','—'):.1f} | {result.get('randread_qd1_iops','—'):.0f} | {result.get('randread_qd1_latency_us','—'):.1f} | {result.get('mixed_qd8_total_iops','—'):.0f} |" for role,result in benchmark.get("results",{}).items())
    io_top=sorted((r for r in rows if r["size_gib"] is not None and r["play_hours"]>config["eligibility"]["minimum_play_hours"] and r["candidate_status"]!="EXCLUDED NON-GAME"),
                  key=lambda r:(r["io_score"],r["engagement_priority"]),reverse=True)[:25]
    action_order=["KEEP","MOVE","NEW INSTALL","NOT SELECTED","MANUAL"]
    action_counts={key:0 for key in action_order}
    for row in rows:
        action=row["migration_action"]
        key="KEEP" if action=="KEEP" else "MOVE" if action.startswith("MOVE_") else "NEW INSTALL" if action.startswith("INSTALL_") else "MANUAL" if action=="MANUAL_REVIEW" else "NOT SELECTED"
        action_counts[key]+=1
    action_lines="\n".join(f"| {key} | {action_counts[key]} |" for key in action_order)
    eligible=[r for r in rows if r["play_hours"]>config["eligibility"]["minimum_play_hours"]]
    steam_mc=sum(r["critic_source"]=="steam_metacritic" for r in eligible)
    direct_mc=sum(r["critic_source"]=="metacritic" for r in eligible)
    opencritic=sum(r["critic_source"]=="opencritic" for r in eligible)
    no_critic=sum(r["critic_score"] is None for r in eligible)
    warning="\n> **WARNING: hamSteam remote is public and generated reports contain personal Steam/machine metadata.**\n" if remote_visibility=="PUBLIC" else ""
    md=f'''# hamSteam live storage plan

Generated: `{generated}`. Planning only; no Steam data was modified.{warning}

## Safety boundary

Root partition: `{storage['root_partition']}`. Entire physical root disk: **`{storage['root_disk']}` — FORBIDDEN**. Runtime discovery refused root-disk targets, missing/read-only mounts, rotational targets, and ambiguous GAMES_NVME labels.

| Tier | Device | Model | Label | UUID | Mount | Capacity GiB | Available GiB |
|---|---|---|---|---|---|---:|---:|
{storage_lines}

## Steam reconstruction

Steam root: `{steam['root']}`. Accounts discovered: {', '.join(a['account_id'] for a in steam['accounts'])}. Account-local playtime records: {len(rows)}. Installed manifests matched to records: {sum(r['currently_installed'] for r in rows)}. Historical app records are MEDIUM ownership evidence unless corroborated by a current manifest; global app cache alone is never ownership evidence.

## Ranking and I/O model

Eligibility is strictly greater than {config['eligibility']['minimum_play_hours']} hours. Scored titles use `{config['ranking']['metacritic_weight']:.2f} × normalized critic score + {config['ranking']['playtime_weight']:.2f} × log-scaled playtime`. The critic score is Steam-linked Metacritic first, direct PC Metacritic second, then OpenCritic Top Critic Average. Source metrics remain distinct and visible. Unscored titles retain a separate engagement priority. The transparent I/O model considers App-ID metadata, install size, release/engine era, streaming-language indicators, SATA-biased indicators, measured tier differences, and optional audited overrides. Weak evidence defaults to SATA.

## Critic enrichment

| Measure | Titles |
|---|---:|
| Eligible titles | {len(eligible)} |
| With Steam Metacritic | {steam_mc} |
| Enriched from direct Metacritic | {direct_mc} |
| Enriched from OpenCritic | {opencritic} |
| Still without critic score | {no_critic} |
| Manual review before enrichment | {len(manual)} |
| Manual review after enrichment | {len(manual)} |

Direct matches require an exact normalized title/edition and a PC critic page. Steam user-review values are never used as critic scores.

### Top 25 eligible titles by modeled I/O sensitivity

This table exposes whether NVMe selection is driven by general metadata or an override. The model is App-ID agnostic: unseen titles with the same size, era, and streaming signals receive the same classification.

{_io_table(io_top)}

## Benchmark cache

Timestamp: `{benchmark.get('timestamp','missing')}`. Parameters: `{benchmark.get('parameters','missing')}`. Results are keyed by current device identity and are not automatically rerun by `plan`.

| Tier | Seq read MiB/s | 4K QD1 read IOPS | QD1 latency us | Mixed QD8 total IOPS |
|---|---:|---:|---:|---:|
{benchmark_lines}

## Proposed NVMe

{_table(sorted([r for r in selected if r['proposed_tier']=='NVME'],key=lambda r:(r['io_score'],r['engagement_priority']),reverse=True))}

## Proposed SATA filesystems

{_table(sorted([r for r in selected if r['proposed_tier'].startswith('SSD_')],key=lambda r:(r['proposed_tier'],-r['engagement_priority'])))}

## High-engagement titles without a critic aggregate

{_table(unscored)}

These are recommended through a separate engagement track; they are not assigned a fake score.

## Manual review (highest playtime first)

{_table(manual)}

## Capacity exclusions

{_capacity_table(cap) if cap else 'None.'}

## Excluded at or below threshold

{_table(excluded)}

## Capacity summary

All quantities below are disjoint. `physical free = capacity - projected Steam`; reserved buckets plus genuinely unallocated space partition that physical free.

| Tier | Capacity | Projected Steam bytes | Physical free | Ollama | Operational | Patch staging | Permanent free floor | Genuinely unallocated |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
{capacity_lines}

For every row: `Steam + Ollama + operational + patch staging + permanent floor + genuinely unallocated = capacity`. GAMES_NVME reserves {config['nvme']['ollama_reserve_gib']:.0f} GiB for Ollama, {config['nvme']['operational_headroom_gib']:.0f} GiB operational space, and {config['nvme']['patch_staging_reserve_gib']:.0f} GiB tier-level patch staging. Ollama's default path is `~/.ollama/models`; reserving space does not relocate it.

### Headroom model comparison

The previous model combined a 90% SATA utilisation ceiling with 15% inflation on every title, effectively limiting nominal games to 78.3% of capacity. The new model uses actual projected installed bytes and disjoint tier-level reserves; Steam does not patch every installed game simultaneously.

| Tier | Previous effective game capacity | New actual-byte game budget | Change |
|---|---:|---:|---:|
{comparison_lines}

## Current disposition counts

| Disposition | Titles |
|---|---:|
{action_lines}

## Reproducibility and uncertainty

The machine snapshot is regenerated from structured `lsblk`/`findmnt` output. Store metadata is App-ID keyed and cached with timestamps/status. Store requirement sizes remain estimates. Historical playtime proves activity, not current licensing. The generated JSON contains the topology fingerprint used by future stale-plan preflight validation.
'''
    (root/"steam-storage-plan.md").write_text(md)
    migration,steps=_migration(rows,storage,generated); (root/"steam-migration-plan.md").write_text(migration)
    return {"generated_at":generated,"records":len(rows),"eligible":sum(r["play_hours"]>config["eligibility"]["minimum_play_hours"] for r in rows),
            "manual":len(manual),"nvme":sum(r["proposed_tier"]=="NVME" for r in rows),
            "sata":sum(r["proposed_tier"].startswith("SSD_") for r in rows),"migration_steps":steps}
