import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
import lipsyncCuda
import lipsyncPath


def wav_bytes(rate=24000, channels=1):
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b'\0\0' * 2400 * channels)
    return buffer.getvalue()


class LipSyncTests(unittest.TestCase):
    def test_default_and_override_path(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(lipsyncPath.require_lipsync_module(), BACKEND / 'lipsyncCuda.py')
        with patch.dict(os.environ, {'AVATAR_LIPSYNC_MODULE': '/missing/engine.py'}):
            with self.assertRaisesRegex(RuntimeError, 'does not point to a file'):
                lipsyncPath.require_lipsync_module()
        with tempfile.NamedTemporaryFile(suffix='.py') as engine:
            with patch.dict(os.environ, {'AVATAR_LIPSYNC_MODULE': engine.name}):
                self.assertEqual(lipsyncPath.require_lipsync_module(), Path(engine.name).resolve())

    def test_configuration_and_missing_weights(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'AVATAR_MUSETALK_MODEL_DIR': tmp}):
            source = Path(tmp) / 'source'
            (source / 'musetalk').mkdir(parents=True)
            self.enterContext(patch.object(lipsyncCuda, '_SOURCE', source))
            engine = lipsyncCuda.MuseTalkLipSync(batch_size=2)
            self.assertEqual(engine.model_dir, Path(tmp))
            with self.assertRaisesRegex(RuntimeError, 'weights missing.*unet.pth'):
                engine.warmup('a', 'idle.mp4', 'idle.json')
        with self.assertRaises(ValueError):
            lipsyncCuda.MuseTalkLipSync(batch_size=0)

    def test_audio_contract_before_loading(self):
        engine = lipsyncCuda.MuseTalkLipSync()
        for audio in (b'bad', wav_bytes(rate=16000), wav_bytes(channels=2)):
            with self.assertRaisesRegex(ValueError, '24 kHz mono'):
                engine.render_chunk('a', 'idle', 'meta', audio, 0, 'out.mp4')
        with self.assertRaisesRegex(ValueError, 'start_frame'):
            engine.render_chunk('a', 'idle', 'meta', wav_bytes(), -1, 'out.mp4')

    def test_cuda_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in lipsyncCuda._REQUIRED:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'x')
            source = root / 'source'
            (source / 'musetalk').mkdir(parents=True)
            self.enterContext(patch.object(lipsyncCuda, '_SOURCE', source))
            fake_torch = type('Torch', (), {'cuda': type('Cuda', (), {'is_available': staticmethod(lambda: False)})})()
            with patch.dict(os.environ, {'AVATAR_MUSETALK_MODEL_DIR': tmp}), patch.dict(sys.modules, {'torch': fake_torch}):
                with self.assertRaisesRegex(RuntimeError, 'no CUDA device'):
                    lipsyncCuda.MuseTalkLipSync()._load()


if __name__ == '__main__':
    unittest.main()
