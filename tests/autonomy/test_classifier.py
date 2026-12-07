import unittest
from classify import classify, POLICY


class ClassifierTests(unittest.TestCase):
    def test_matrix(self):
        base = dict(effects=['documentation'], ref_matches=True, binding_matches=True,
                    fresh=True, production=True, unchanged_closure=True,
                    unchanged_options=True, maintenance_clear=True,
                    probes={k: 'PASS' for k in POLICY['required_probes']})
        cases = [('benign', {}, 'SHADOW_ELIGIBLE')]
        cases += [(x, {'effects':['documentation', x]}, 'DENY') for x in POLICY['deny'] + ['unrecognized']]
        cases += [(x, {'effects':['documentation', x]}, 'OWNER_REVIEW') for x in POLICY['review']]
        cases += [(x, {x: False}, 'DENY') for x in ['ref_matches','binding_matches']]
        cases += [(x, {x: False}, 'UNQUALIFIED') for x in ['fresh','production','unchanged_closure','unchanged_options']]
        cases += [('absent manager', {'probes':dict(base['probes'], user_services='UNKNOWN')}, 'UNQUALIFIED'),
                  ('missing probes', {'probes':{}}, 'UNQUALIFIED'),
                  ('failed probe', {'probes':dict(base['probes'], recovery='FAIL')}, 'UNQUALIFIED'),
                  ('active work', {'maintenance_clear':False}, 'DEFER'),
                  ('empty effects', {'effects':[]}, 'DENY'),
                  ('bad effects', {'effects':[{}]}, 'DENY'),
                  ('deny precedence', {'effects':['golden','driver']}, 'DENY')]
        for name, changes, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(classify(base | changes), expected)
        print(f'{len(cases)} synthetic decision cases exercised')
