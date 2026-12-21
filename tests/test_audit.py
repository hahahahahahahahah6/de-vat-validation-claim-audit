import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from de_vat_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('German VAT', 'Germany VAT number', 'DE VAT', 'USt-IdNr.', 'Umsatzsteuer-Identifikationsnummer', 'German Umsatzsteuernummer', 'de.vat'):
            self.assertEqual(claims('We validate ' + subject), (True, False))
            self.assertEqual(claims(subject + ' is verified'), (True, False))
            self.assertEqual(claims('We do not check ' + subject), (False, True))
        for text in ('We validate VAT number', 'We check VAT', 'Umsatzsteuernummer is checked'):
            self.assertEqual(claims(text), (False, False))
        self.assertEqual(claims(prose('```\nvalidate German VAT\n```\n~~~\ncheck DE VAT\n~~~')), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.de.vat\nstdnum.de.vat.validate(x)', 'import stdnum.de.vat as c\nc.is_valid(x)', 'from stdnum.de import vat\nvat.validate(x)', 'from stdnum.de import vat as c\nc.validate(x)', 'from stdnum.de.vat import validate as v\nv(x)', 'validate_de_vat(x)', 'is_valid_de_vat(x)', 'check_german_vat(x)', 'verify_ust_idnr(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.de.vat import validate\nvalidate = other\nvalidate(x)', 'from stdnum.de import vat as c\nc = other\nc.validate(x)', 'import stdnum.de.stnr\nstdnum.de.stnr.validate(x)', 'import stdnum.de.idnr\nstdnum.de.idnr.validate(x)', 'from stdnum.be.vat import validate as validate_de_vat\nvalidate_de_vat(x)', 'import stdnum.bg.vat as c\nc.validate(x)', 'import stdnum.de.leitweg as c\nc.validate(x)', 'from stdnum.de import handelsregisternummer as c\nc.validate(x)', 'broken !'):
            self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate German VAT.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.de.vat import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'de_vat_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-de-vat-validation-claim-false'
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--fail-on', finding).returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'README.md').write_text('It does not validate German VAT.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            (root / 'app.py').write_text('from stdnum.de.vat import is_valid\nis_valid(x)\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-de-vat-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'README.md').write_text('We check German VAT.\n')
            self.assertFalse(audit(root)['findings'])
            self.assertEqual(run('--bad').returncode, 1)
            self.assertEqual(subprocess.run(cmd[:-1] + [str(root / 'missing')], env=env, capture_output=True).returncode, 1)

    def test_self_audit_and_version(self):
        self.assertFalse(audit(ROOT)['findings'])
        self.assertEqual(claims(prose((ROOT / 'README.md').read_text())), (False, False))
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-m', 'de_vat_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))
        result = subprocess.run([sys.executable, '-m', 'de_vat_validation_claim_audit', 'audit', str(ROOT)], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_interface(self):
        from stdnum.de import vat as m
        for name in ('compact', 'validate', 'is_valid'):
            self.assertTrue(callable(getattr(m, name)))
        for name in ('format', 'calc_check_digit', 'calc_check_digits', 'checksum', 'info', 'split', 'mask', 'get_state'):
            self.assertFalse(hasattr(m, name))

    def test_values(self):
        from stdnum.de import vat as m
        for value, expected in (('DE136695976', '136695976'), ('de136695976', '136695976'), ('136695976', '136695976'), ('123456788', '123456788'), ('876543219', '876543219')):
            with self.subTest(value=value):
                self.assertEqual(m.validate(value), expected)
                self.assertTrue(m.is_valid(value))
        for value, expected in (('DE 136,695 976', '136695976'), (' 136.695.976 ', '136695976'), ('136-695-976', '136695976'), ('136/695/976', '136695976'), ('abcdefghij', 'ABCDEFGHIJ'), ('DEDE136695976', 'DE136695976')):
            self.assertEqual(m.compact(value), expected)

    def test_errors(self):
        from stdnum.de import vat as m
        from stdnum.exceptions import InvalidChecksum, InvalidFormat, InvalidLength
        for error, values in ((InvalidChecksum, ('136695978', '123456789', '111111111', '999999999')), (InvalidLength, ('13669597', 'DE13669597', '1366959760')), (InvalidFormat, ('', 'abcdefghij', '13669597a', '036695976', 'DE036695976', 'DEDE136695976'))):
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(error):
                        m.validate(value)
                    self.assertFalse(m.is_valid(value))
