"""Load the private configuration into the explicitly supported environment names."""
import os
from pathlib import Path
import shlex
import sys

import yaml

FIELDS = {
    'auth': {'public_origin': 'AUTH_PUBLIC_ORIGIN'},
    'realtime': {'public_url': 'PUBLIC_REALTIME_URL'},
    'cwa': {'api_key': 'CWA_API_KEY'},
    'model_api': {'provider': 'S2S_LLM_PROVIDER', 'base_url': 'DEEPSEEK_BASE_URL',
                  'model': 'DEEPSEEK_MODEL', 'api_key': 'DEEPSEEK_API_KEY',
                  'api_key_file': 'DEEPSEEK_API_KEY_FILE'},
    'edge_tts': {'enabled': 'EDGE_TTS_ENABLED', 'voice': 'EDGE_TTS_VOICE'},
    'stt': {'provider': 'S2S_STT_PROVIDER', 'model': 'S2S_STT_MODEL',
            'language': 'S2S_STT_LANGUAGE', 'device': 'S2S_STT_DEVICE',
            'compute_type': 'S2S_STT_COMPUTE_TYPE'},
    'icon_live_gpu': {'enabled': 'ICON_LIVE_GPU_ENABLED', 'base_url': 'ICON_LIVE_GPU_BASE_URL',
                      'api_key': 'ICON_LIVE_GPU_API_KEY'},
}


def load_config(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        with path.open(encoding='utf-8') as stream:
            data = yaml.safe_load(stream)
    except yaml.YAMLError:
        raise ValueError('Invalid private YAML configuration') from None
    if not isinstance(data, dict):
        raise ValueError('Private configuration must be a mapping')
    result = {}
    for section, fields in FIELDS.items():
        values = data.get(section, {})
        if not isinstance(values, dict):
            raise ValueError(f'Invalid configuration section: {section}')
        for field, env in fields.items():
            if field not in values:
                continue
            value = values[field]
            if section == 'model_api' and field == 'provider':
                if value != 'deepseek':
                    raise ValueError('model_api.provider currently supports deepseek only')
            elif field == 'enabled':
                if not isinstance(value, bool):
                    raise ValueError(f'Invalid {section}.{field}')
                value = str(value).lower()
            elif not isinstance(value, str):
                raise ValueError(f'Invalid {section}.{field}')
            if section == 'cwa' and field == 'api_key' and not value.strip():
                continue
            result[env] = value
    edge_settings = data.get('edge_tts', {})
    if isinstance(edge_settings, dict) and isinstance(edge_settings.get('enabled'), bool):
        result['S2S_TTS_MODE'] = 'edge' if edge_settings['enabled'] else 'qwen3'
    return result


def apply_config(path: Path) -> None:
    os.environ.update(load_config(path))
    deployment_config = os.environ.get('AI_FITNESS_PRIVATE_CONFIG', '').strip()
    if deployment_config:
        os.environ.update(load_config(Path(deployment_config)))


if __name__ == '__main__':
    for name, value in load_config(Path(sys.argv[1])).items():
        print(f'export {name}={shlex.quote(value)}')
