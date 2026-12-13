"""Synthetic classifier only. No signature verification, collector, or activation."""
import json
from pathlib import Path

POLICY = json.loads(Path(__file__).with_name('policy.json').read_text())


def classify(record):
    if not isinstance(record, dict):
        return 'DENY'
    effects = record.get('effects')
    if not isinstance(effects, list) or not effects or any(type(x) is not str for x in effects):
        return 'DENY'
    known = set(POLICY['allow'] + POLICY['deny'] + POLICY['review'])
    if set(effects) - known or set(effects) & set(POLICY['deny']):
        return 'DENY'
    if record.get('ref_matches') is not True or record.get('binding_matches') is not True:
        return 'DENY'
    if set(effects) & set(POLICY['review']):
        return 'OWNER_REVIEW'
    probes = record.get('probes')
    if (record.get('fresh') is not True or record.get('production') is not True
            or record.get('unchanged_closure') is not True
            or record.get('unchanged_options') is not True
            or not isinstance(probes, dict)
            or any(probes.get(k) != 'PASS' for k in POLICY['required_probes'])):
        return 'UNQUALIFIED'
    if record.get('maintenance_clear') is not True:
        return 'DEFER'
    return 'SHADOW_ELIGIBLE'
