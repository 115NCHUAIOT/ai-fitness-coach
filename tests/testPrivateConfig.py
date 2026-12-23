import os
import subprocess
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from backend.privateConfig import apply_config, load_config
from install import copy_config, node_version_error


class PrivateConfigTests(unittest.TestCase):
    def test_node_minimum_matches_playwright_requirement(self):
        self.assertIsNone(node_version_error('v20.0.0'))
        self.assertIsNone(node_version_error('v22.1.0'))
        error = node_version_error('v18.19.1')
        self.assertIsNotNone(error)
        self.assertIn('Node.js >=20', error or '')

    def test_mapping_and_authoritative_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.yaml'
            path.write_text('auth:\n  public_origin: https://cyb.hackmad.net\nrealtime:\n  public_url: wss://cyb.hackmad.net/v1/realtime\nmodel_api:\n  provider: deepseek\n  api_key: synthetic-key\nedge_tts:\n  enabled: false\nstt:\n  language: zh\nicon_live_gpu:\n  enabled: false\n  api_key: synthetic-icon-key\n', encoding='utf-8')
            with patch.dict(os.environ, {}, clear=True):
                apply_config(path)
                self.assertEqual(os.environ['AUTH_PUBLIC_ORIGIN'], 'https://cyb.hackmad.net')
                self.assertEqual(os.environ['PUBLIC_REALTIME_URL'], 'wss://cyb.hackmad.net/v1/realtime')
                self.assertEqual(os.environ['EDGE_TTS_ENABLED'], 'false')
                self.assertEqual(os.environ['S2S_TTS_MODE'], 'qwen3')
                self.assertEqual(os.environ['S2S_STT_LANGUAGE'], 'zh')
                self.assertEqual(os.environ['DEEPSEEK_API_KEY'], 'synthetic-key')
                self.assertEqual(os.environ['ICON_LIVE_GPU_ENABLED'], 'false')
                self.assertEqual(os.environ['ICON_LIVE_GPU_API_KEY'], 'synthetic-icon-key')

    def test_deployment_config_overlays_source_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.yaml'
            deployment = root / 'deployment.yaml'
            source.write_text('auth:\n  public_origin: ""\nmodel_api:\n  provider: deepseek\n  api_key: synthetic-key\n', encoding='utf-8')
            deployment.write_text('auth:\n  public_origin: https://cyb.hackmad.net\nrealtime:\n  public_url: wss://cyb.hackmad.net/v1/realtime\n', encoding='utf-8')
            with patch.dict(os.environ, {'AI_FITNESS_PRIVATE_CONFIG': str(deployment)}, clear=True):
                apply_config(source)
                self.assertEqual(os.environ['AUTH_PUBLIC_ORIGIN'], 'https://cyb.hackmad.net')
                self.assertEqual(os.environ['PUBLIC_REALTIME_URL'], 'wss://cyb.hackmad.net/v1/realtime')
                self.assertEqual(os.environ['DEEPSEEK_API_KEY'], 'synthetic-key')

    def test_invalid_and_unsafe_yaml(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.yaml'
            for content in ('auth:\n  public_origin: false', '!!python/object/apply:os.system ["false"]', 'model_api:\n  provider: [bad]'):
                path.write_text(content, encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_config(path)

    def test_cwa_key_mapping_and_empty_setting_preserves_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.yaml'
            with patch.dict(os.environ, {'CWA_API_KEY': 'existing-key'}, clear=True):
                path.write_text('cwa:\n  api_key: ""\n', encoding='utf-8')
                apply_config(path)
                self.assertEqual(os.environ['CWA_API_KEY'], 'existing-key')
                path.write_text('cwa:\n  api_key: "test-cwa-key"\n', encoding='utf-8')
                apply_config(path)
                self.assertEqual(os.environ['CWA_API_KEY'], 'test-cwa-key')

    def test_shell_exports_quote_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.yaml'
            path.write_text("model_api:\n  api_key: \"synthetic; $(false)\"\n", encoding='utf-8')
            loader = Path(__file__).resolve().parents[1] / 'app/backend/privateConfig.py'
            output = subprocess.check_output([sys.executable, str(loader), str(path)], text=True)
            result = subprocess.check_output(['bash', '-c', output + '\nprintf %s "$DEEPSEEK_API_KEY"'], text=True)
            self.assertEqual(result, 'synthetic; $(false)')

    def test_installer_copies_only_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'config').mkdir()
            (root / 'config/config.yaml.example').write_text('first', encoding='utf-8')
            copy_config(root)
            if os.name != 'nt':
                self.assertEqual(stat.S_IMODE((root / 'config/config.yaml').stat().st_mode), 0o600)
            (root / 'config/config.yaml.example').write_text('second', encoding='utf-8')
            copy_config(root)
            self.assertEqual((root / 'config/config.yaml').read_text(encoding='utf-8'), 'first')

    def test_example_stt_language(self):
        example = Path(__file__).resolve().parents[1] / 'config/config.yaml.example'
        self.assertEqual(load_config(example)['S2S_STT_LANGUAGE'], 'zh')
        self.assertEqual(load_config(example)['S2S_STT_PROVIDER'], 'faster-whisper')
        self.assertEqual(load_config(example)['EDGE_TTS_ENABLED'], 'false')
        self.assertEqual(load_config(example)['ICON_LIVE_GPU_ENABLED'], 'false')
