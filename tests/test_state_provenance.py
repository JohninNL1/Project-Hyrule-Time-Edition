"""Verify that only authenticated plain recipes get the special state kind."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RECIPE = 'contrib/pmwork-personal-fritchii-recipe-plain.bin.xz'


def original(key):
    row = bytearray(552)
    struct.pack_into('<Q', row, 0, key)
    struct.pack_into('<3I', row, 44, 3, 1, 1)  # topology, targets, samples
    return bytes(row)


def resolved(key):
    row = bytearray(528)
    struct.pack_into('<Q', row, 0, key)
    struct.pack_into('<3I', row, 44, 3, 1, 1)
    struct.pack_into('<I', row, 64, 37)  # Device-resolved color format
    return bytes(row)


class StateProvenance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        helper = ROOT / 'ps5/state_provenance.py'
        if not helper.is_file():
            raise AssertionError('The shipped state provenance helper is missing')
        cls.api = runpy.run_path(str(helper))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cwd = self.root / 'assets/pipeline_states'
        (self.cwd / 'contrib').mkdir(parents=True)
        (self.root / 'nx2').mkdir()
        script = self.root / 'nx2/pipeline_states.py'
        shutil.copyfile(ROOT / 'nx2/pipeline_states.py', script)
        self.pipeline = runpy.run_path(str(script))
        self.pipeline['write'](str(self.cwd / 'tour.bin.xz'),
                               [original(1), self.pipeline['compute_record'](5)])
        self.recipe = self.cwd / RECIPE
        self.pipeline['write'](str(self.recipe), [original(1), original(2)])
        self.note = self.recipe.with_suffix('').with_suffix('.md')
        self.note.write_text('The plain recipe is intentionally unbound.\n')
        self.pipeline['write'](str(self.cwd / 'contrib/zzz-captured.bin.xz'), [original(3)])
        self.requests = self.root / 'requests.bin'
        self.requests.write_bytes(struct.pack('<8sQ', b'OBSTATE1', 3) + b''.join(map(resolved, (1, 2, 3))))
        self.flags = self.root / 'flags.bin'
        self.proof = self.root / 'proof.json'
        self.exporter = self.root / 'driver'
        self.icd = self.root / 'vulkan.so'
        self.exporter.write_bytes(b'exporter fixture')
        self.icd.write_bytes(b'pinned driver fixture')
        self.native_bytes = self.requests.read_bytes()
        self.expected_merged = self.pipeline['pack'](
            [original(1), self.pipeline['compute_record'](5), original(2), original(3)]
        )
        self.pins = {'RECIPE_ARCHIVE_SHA256': hashlib.sha256(self.recipe.read_bytes()).hexdigest(),
                     'RECIPE_NOTE_SHA256': hashlib.sha256(self.note.read_bytes()).hexdigest()}

    def native_export(self, exporter, icd, source, output, env):
        self.assertEqual(exporter, self.exporter)
        self.assertEqual(icd, self.icd)
        self.assertEqual(source.read_bytes(), self.expected_merged)
        output.write_bytes(self.native_bytes)

    def generate(self):
        generate = self.api['generate']
        with patch.dict(generate.__globals__, dict(self.pins, export_states=self.native_export)):
            return generate(self.requests, self.flags, self.proof, exporter=self.exporter,
                            icd=self.icd, root=self.root)

    def validate(self):
        validate = self.api['validate']
        with patch.dict(validate.__globals__, self.pins):
            return validate(self.requests, self.flags, self.proof, root=self.root)

    def test_only_recipe_origin_marks_plain_and_earliest_duplicate_wins(self):
        report = self.generate()
        self.assertEqual(self.flags.read_bytes(), struct.pack('<8sQ', b'OBPROV01', 3) + bytes([0, 1, 0]))
        self.assertEqual(report['coverage'], {'states': 3, 'plain_recipe': 1, 'captured_or_unknown': 2})
        self.assertEqual(report['flags']['sha256'], hashlib.sha256(self.flags.read_bytes()).hexdigest())
        self.assertEqual(self.validate(), report)

    def test_full_native_export_checks_device_resolved_formats(self):
        edited = bytearray(self.requests.read_bytes())
        struct.pack_into('<I', edited, 16 + 64, 38)
        self.requests.write_bytes(edited)
        with self.assertRaisesRegex(ValueError, 'native export'):
            self.generate()
        self.assertFalse(self.flags.exists())

    def test_rejects_changed_archive_or_note(self):
        old_recipe = self.recipe.read_bytes()
        self.pipeline['write'](str(self.recipe), [original(1), original(3)])
        with self.assertRaisesRegex(ValueError, 'recipe provenance'):
            self.generate()
        self.recipe.write_bytes(old_recipe)
        self.note.write_text('An archive name alone should not be sufficient.\n')
        with self.assertRaisesRegex(ValueError, 'recipe provenance'):
            self.generate()

    def test_rejects_flag_retagging_even_if_its_record_is_rehashed(self):
        self.generate()
        edited = struct.pack('<8sQ', b'OBPROV01', 3) + bytes([1, 0, 0])
        self.flags.write_bytes(edited)
        report = json.loads(self.proof.read_text())
        report['flags']['sha256'] = hashlib.sha256(edited).hexdigest()
        self.proof.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, 'derived source flags'):
            self.validate()

    def test_sealed_check_uses_bound_hash_without_shipping_requests(self):
        report = self.generate()
        self.requests.unlink()
        verify = self.api['validate_sealed']
        with patch.dict(verify.__globals__, self.pins):
            self.assertEqual(verify(self.flags, self.proof, requests_sha256=report['requests']['sha256'],
                                    count=3, root=self.root), report)
            with self.assertRaisesRegex(ValueError, 'exported requests'):
                verify(self.flags, self.proof, requests_sha256='0' * 64, count=3, root=self.root)


if __name__ == '__main__':
    unittest.main()
