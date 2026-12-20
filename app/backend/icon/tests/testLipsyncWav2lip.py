import importlib
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from typing import cast
import unittest
from unittest.mock import patch
import wave

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def wav_bytes(rate=24000, channels=1, frames=2400):
    data = io.BytesIO()
    with wave.open(data, 'wb') as wav:
        wav.setparams((channels, 2, rate, 0, 'NONE', ''))
        wav.writeframes(b'\0\0' * frames * channels)
    return data.getvalue()


class Wav2LipTests(unittest.TestCase):
    def test_audio_rejected_before_load(self):
        import lipsyncWav2lip as adapter
        engine = adapter.LipSyncEngine()
        with patch.object(engine, '_load', side_effect=AssertionError('loaded')):
            for data in (b'bad', wav_bytes(rate=16000), wav_bytes(channels=2), wav_bytes(frames=0), wav_bytes()[:-2]):
                with self.assertRaises(ValueError):
                    engine.render_chunk('xiaoqing', 'idle', 'meta', data, 0, 'out')

    def test_bad_hash_and_missing_weights_refuse_load(self):
        import lipsyncWav2lip as adapter
        with tempfile.TemporaryDirectory() as tmp:
            engine = adapter.LipSyncEngine()
            engine.weights = Path(tmp) / 'weights.pth'
            with patch('torch.load') as load:
                with self.assertRaisesRegex(RuntimeError, 'weights'):
                    engine._load()
                engine.weights.write_bytes(b'wrong')
                with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
                    engine._load()
                load.assert_not_called()

    def test_livetalking_repo_must_match_pinned_clean_revision(self):
        import lipsyncWav2lip as adapter
        clean = [SimpleNamespace(stdout=adapter.REPO_REVISION + '\n'), SimpleNamespace(stdout='')]
        with patch.object(adapter.subprocess, 'run', side_effect=clean):
            adapter._validate_livetalking_repo()
        dirty = [SimpleNamespace(stdout=adapter.REPO_REVISION + '\n'), SimpleNamespace(stdout='?? changed.py\n')]
        with patch.object(adapter.subprocess, 'run', side_effect=dirty):
            with self.assertRaisesRegex(RuntimeError, 'tracked or untracked'):
                adapter._validate_livetalking_repo()
        mismatch = [SimpleNamespace(stdout='0' * 40), SimpleNamespace(stdout='')]
        with patch.object(adapter.subprocess, 'run', side_effect=mismatch):
            with self.assertRaisesRegex(RuntimeError, 'revision mismatch'):
                adapter._validate_livetalking_repo()

    def test_invalid_clone_is_refused_before_model_import_or_path_addition(self):
        import builtins
        import lipsyncWav2lip as adapter
        with tempfile.TemporaryDirectory() as tmp:
            engine = adapter.LipSyncEngine()
            engine.weights = Path(tmp) / 'weights.pth'
            engine.weights.write_bytes(b'checkpoint')
            original_import = builtins.__import__
            imports = []

            def track_import(name, *args, **kwargs):
                imports.append(name)
                return original_import(name, *args, **kwargs)

            original_path = sys.path.copy()
            with patch.object(adapter, 'SHA256', hashlib.sha256(b'checkpoint').hexdigest()),\
                    patch.object(adapter, '_validate_livetalking_repo', side_effect=RuntimeError('dirty clone')),\
                    patch('builtins.__import__', side_effect=track_import):
                with self.assertRaisesRegex(RuntimeError, 'dirty clone'):
                    engine._load()

            self.assertEqual(sys.path, original_path)
            self.assertNotIn('torch', imports)
            self.assertFalse(any(name.startswith('avatars') for name in imports))

    def test_warmup_keeps_only_current_character_frames(self):
        from PIL import Image
        import lipsyncWav2lip as adapter
        engine = adapter.LipSyncEngine()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            paths = {}
            for character in ('xiaoqing', 'xiaoye', 'xiaorou', 'zian', 'bohan', 'chengyuan'):
                idle, meta = tmp / f'{character}.mp4', tmp / f'{character}.json'
                idle.write_bytes(b'idle')
                meta.write_text('{"fps": 25}')
                paths[character] = (idle, meta)

            def write_decoded_frame(command, **kwargs):
                output = Path(command[-1].replace('%08d', '00000001'))
                Image.new('RGB', (100, 150)).save(output)
                return SimpleNamespace(returncode=0)

            with patch.object(engine, '_load'), patch.object(adapter.subprocess, 'run', side_effect=write_decoded_frame):
                for character in ('xiaoqing', 'xiaoye', 'xiaorou', 'zian', 'bohan', 'chengyuan'):
                    engine.warmup(character, *paths[character])

        self.assertEqual(list(engine.cache), ['chengyuan'])

    def test_male_portraits_are_registered_for_lipsync(self):
        import lipsyncWav2lip as adapter
        import service

        for character in ('zian', 'bohan', 'chengyuan'):
            self.assertTrue(service.PORTRAITS[character].is_file())
            self.assertIn(character, adapter.FACE_BOXES)

    def test_selection_and_legacy_default(self):
        import service
        with patch.object(service, 'lipsync_pipeline', None), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(type(service._load_lipsync()).__name__, 'MuseTalkLipSync')
        with patch.object(service, 'lipsync_pipeline', None), patch.dict(os.environ, {'AVATAR_LIPSYNC_MODULE': str(BACKEND / 'lipsyncWav2lip.py')}, clear=True):
            engine = service._load_lipsync()
            self.assertEqual(type(engine).__name__, 'LipSyncEngine')
            assert engine is not None
            self.assertEqual(engine.batch_size, 16)
            self.assertIn('Wav2Lip', service.health()['engine'])
            self.assertFalse(service.health()['museTalkLoaded'])

    def test_concurrent_cold_load_constructs_one_singleton(self):
        import service
        constructions = []

        class Engine:
            def __init__(self, batch_size):
                constructions.append(self)
                time.sleep(0.05)

        class Loader:
            def exec_module(self, module):
                module.LipSyncEngine = Engine

        spec = SimpleNamespace(name='lipsync_cuda', loader=Loader())
        start = threading.Barrier(3)
        results, errors = [], []

        def load():
            start.wait()
            try:
                results.append(service._load_lipsync())
            except Exception as exc:  # surfaced in the main test thread
                errors.append(exc)

        with patch.object(service, 'lipsync_pipeline', None),\
                patch.object(service, 'require_lipsync_module', return_value=BACKEND / 'lipsyncWav2lip.py'),\
                patch.object(service.importlib.util, 'spec_from_file_location', return_value=spec),\
                patch.object(service.importlib.util, 'module_from_spec', return_value=SimpleNamespace()),\
                patch.dict(sys.modules):
            threads = [threading.Thread(target=load) for _ in range(2)]
            for thread in threads:
                thread.start()
            start.wait()
            for thread in threads:
                thread.join(timeout=2)

        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(len(constructions), 1)
        self.assertEqual(len(results), 2)
        self.assertIs(results[0], results[1])

    def test_render_frame_count_and_batch_shapes(self):
        import numpy as np
        from PIL import Image
        import lipsyncWav2lip as adapter
        engine = adapter.LipSyncEngine(batch_size=2)
        engine.cache['xiaoqing'] = (25, [Image.new('RGB', (100, 150)) for _ in range(3)], (20, 20, 80, 90))
        batches = []
        ffmpeg_commands = []
        def predict(faces, mels):
            batches.append((faces.shape, mels.shape))
            return faces
        def fake_run(cmd, **kwargs):
            ffmpeg_commands.append(cmd)
            Path(cmd[-1]).write_bytes(b'mp4')
        with patch.object(engine, 'warmup'), patch.object(engine, '_mel', return_value=np.zeros((80, 30))), patch.object(engine, '_predict', side_effect=predict), patch.object(adapter.subprocess, 'run', side_effect=fake_run):
            with tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / 'out.mp4'
                next_frame, count = engine.render_chunk('xiaoqing', 'idle', 'meta', wav_bytes(), 2, output)
                self.assertEqual((next_frame, count), (2, 3))
                self.assertEqual(output.read_bytes(), b'mp4')
        self.assertEqual(batches, [((2, 256, 256, 3), (2, 80, 16)), ((1, 256, 256, 3), (1, 80, 16))])
        self.assertTrue(any('%08d.jpg' in arg for arg in ffmpeg_commands[0]))


class AvatarServiceSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_lipsync_rejects_oversized_content_length_without_reading(self):
        import service

        class Request:
            headers = {'content-length': '5'}
            consumed = 0

            async def stream(self):
                self.consumed += 1
                yield b'ignored'

        request = Request()
        with patch.object(service, 'MAX_AUDIO_BYTES', 4),\
                patch.object(service, '_render_chunk', side_effect=AssertionError('rendered')):
            with self.assertRaises(service.HTTPException) as caught:
                await service.lipsync(cast(service.Request, request), 'xiaoqing', 0)

        self.assertEqual(caught.exception.status_code, 413)
        self.assertEqual(request.consumed, 0)

    async def test_lipsync_streaming_cap_stops_before_accumulating_oversized_body(self):
        import service

        class Request:
            headers = {}

            def __init__(self):
                self.consumed = 0

            async def stream(self):
                for chunk in (b'abcd', b'e', b'not-read'):
                    self.consumed += 1
                    yield chunk

        request = Request()
        with patch.object(service, 'MAX_AUDIO_BYTES', 4),\
                patch.object(service, '_render_chunk', side_effect=AssertionError('rendered')):
            with self.assertRaises(service.HTTPException) as caught:
                await service.lipsync(cast(service.Request, request), 'xiaoqing', 0)

        self.assertEqual(caught.exception.status_code, 413)
        self.assertEqual(request.consumed, 2)

    def test_concurrent_idle_misses_generate_once_per_character(self):
        import service
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            portrait = root / 'portrait.png'
            portrait.write_bytes(b'portrait')
            results, errors, calls = [], [], []
            start = threading.Barrier(3)
            call_lock = threading.Lock()

            def generate(command, **kwargs):
                with call_lock:
                    calls.append(command)
                time.sleep(0.05)
                Path(command[-1]).write_bytes(b'idle')
                return SimpleNamespace(returncode=0)

            def ensure():
                start.wait()
                try:
                    results.append(service._ensure_idle('xiaoqing'))
                except Exception as exc:  # surfaced in the main test thread
                    errors.append(exc)

            with patch.dict(service.PORTRAITS, {'xiaoqing': portrait}),\
                    patch.object(service, 'IDLE_DIR', root / 'idle'),\
                    patch.dict(service._idle_cache, {}, clear=True),\
                    patch.object(service, '_liveportrait_ready', return_value=False),\
                    patch.object(service, '_image_size', return_value=(100, 200)),\
                    patch.object(service.subprocess, 'run', side_effect=generate):
                threads = [threading.Thread(target=ensure) for _ in range(2)]
                for thread in threads:
                    thread.start()
                start.wait()
                for thread in threads:
                    thread.join(timeout=2)

            self.assertFalse(any(thread.is_alive() for thread in threads))
            self.assertEqual(errors, [])
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0], results[1])


class Wav2LipWarmupValidationTests(unittest.TestCase):
    def test_warmup_rejects_nonfinite_fps_from_json(self):
        import lipsyncWav2lip as adapter
        engine = adapter.LipSyncEngine()
        with tempfile.TemporaryDirectory() as tmp:
            idle, meta = Path(tmp) / 'idle.mp4', Path(tmp) / 'idle.json'
            idle.write_bytes(b'idle')
            with patch.object(engine, '_load') as load,\
                    patch.object(adapter.subprocess, 'run') as run:
                for fps in ('NaN', 'Infinity', '-Infinity'):
                    meta.write_text('{"fps": ' + fps + '}')
                    with self.subTest(fps=fps), self.assertRaisesRegex(ValueError, 'finite and positive'):
                        engine.warmup('xiaoqing', idle, meta)
            load.assert_not_called()
            run.assert_not_called()
