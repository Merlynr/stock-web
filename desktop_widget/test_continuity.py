import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop_widget import pet_data as pd
from desktop_widget.companion import classify
from desktop_widget.life import Life


class Continuity(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(pd, 'protect', side_effect=lambda data, decrypt=False: data))
        self.home = self.root / 'old-package'
        self.home.mkdir()
        self.enterContext(patch.object(pd, 'HOME', self.home))
        self.enterContext(patch.dict(pd.os.environ, LOCALAPPDATA=str(self.root / 'account')))

    def test_migration_survives_new_package_and_preserves_rules(self):
        old = pd.Store(self.home / 'Xiaoman.json')
        life = Life(old.life)
        life.record('pet')
        old.cfg['rules'] = {'my-site': 'code'}
        old.save()
        migrated = pd.Store()
        self.assertEqual(migrated.life, old.life)
        self.assertEqual(migrated.cfg['rules'], old.cfg['rules'])
        new = self.root / 'new-package'
        new.mkdir()
        (new / 'Xiaoman.json').write_text('{}')
        with patch.object(pd, 'HOME', new):
            again = pd.Store()
        self.assertEqual(again.life, old.life)
        self.assertEqual(again.cfg['rules'], old.cfg['rules'])

    def test_backup_recovery_and_import_preserve_source(self):
        store = pd.Store()
        life = Life(store.life)
        life.record('minute')
        store.save()
        store.save()
        original = store.path.read_bytes()
        store.path.write_text('{broken')
        recovered = pd.Store()
        self.assertTrue(recovered.recovered)
        self.assertEqual(recovered.life['xp'], 1)
        source = self.root / 'backup.json'
        source.write_bytes(original)
        Life(recovered.life).record('minute')
        recovered.save()
        recovered.import_data(source)
        self.assertEqual(recovered.life['xp'], 1)
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue(recovered.path.with_suffix('.json.before-import').exists())

    def test_invalid_import_leaves_data_unchanged(self):
        store = pd.Store()
        before = store.path.read_bytes()
        bad = self.root / 'bad.json'
        bad.write_text('[]')
        with self.assertRaises(ValueError):
            store.import_data(bad)
        self.assertEqual(store.path.read_bytes(), before)

    def test_experience_survives_restart_and_has_daily_limits(self):
        store = pd.Store()
        life = Life(store.life)
        for _ in range(200):
            life.record('minute')
            life.record('pet')
        self.assertEqual(life.data['xp'], 186)
        store.save()
        resumed = Life(pd.Store().life)
        self.assertEqual(resumed.data['xp'], 186)
        self.assertIn('Lv.4', resumed.describe('idle')[0])

    def test_inference_is_optional_and_respects_idle(self):
        self.assertEqual(classify('unknown.exe', infer=True), 'think')
        self.assertEqual(classify('my-cursor-helper.exe', infer=True), 'pair')
        self.assertEqual(classify('unknown.exe', 'my-work', rules={'my-work': 'code'}, infer=True), 'code')
        self.assertEqual(classify('unknown.exe'), '')
        self.assertEqual(classify('unknown.exe', idle=400, infer=True), 'nap')

    def test_new_entries_notify_while_unusual_events_stay_in_history(self):
        entry = {'kind': 'dataset_admitted'}
        self.assertEqual(pd.notification_candidates([{'kind': 'volume_spike'}, entry]), [entry])
        self.assertEqual(pd.notification_candidates([{'kind': 'volume_spike'}]), [])
        self.assertEqual(pd.notification_candidates([entry], entries=False), [])
        self.assertLessEqual(pd.retry_delay(50, 3600), 60)

    def test_soft_chime_is_short_and_does_not_use_system_beep(self):
        import sys
        import wave
        from unittest.mock import Mock
        from desktop_widget.sounds import chime
        sound = Mock(SND_FILENAME=1, SND_ASYNC=2, SND_NODEFAULT=4)
        with patch.dict(sys.modules, winsound=sound):
            chime(self.root)
        sound.MessageBeep.assert_not_called()
        sound.PlaySound.assert_called_once()
        with wave.open(str(self.root / 'soft-chime.wav')) as wav:
            self.assertLess(wav.getnframes() / wav.getframerate(), 1)
            self.assertEqual(wav.getnchannels(), 1)
