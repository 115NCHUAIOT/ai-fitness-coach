"""Load the private configuration into the explicitly supported environment names."""
import os
from pathlib import Path
import re
import shlex
import sys

import yaml

FIELDS = {
    'auth': {'email_whitelist': 'AUTH_EMAIL_WHITELIST', 'secret': 'AUTH_SECRET',
             'cookie_secure': 'AUTH_COOKIE_SECURE', 'public_origin': 'AUTH_PUBLIC_ORIGIN',
             'cookie_domain': 'AUTH_COOKIE_DOMAIN', 'db_path': 'AUTH_DB_PATH',
             'code_ttl_seconds': 'AUTH_CODE_TTL_SECONDS',
             'session_ttl_hours': 'AUTH_SESSION_TTL_HOURS'},
    'realtime': {'public_url': 'PUBLIC_REALTIME_URL'},
    'gmail': {'user': 'GMAIL_USER', 'app_password': 'GMAIL_APP_PASSWORD'},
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
            if field == 'email_whitelist':
                if not isinstance(value, list) or any(not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9.!#$%&'+/=?^_`{|}~-]+@gmail\.com", v) for v in value):
                    raise ValueError('Invalid auth.email_whitelist')
                value = ','.join(value)
            elif section == 'model_api' and field == 'provider':
                if value != 'deepseek':
                    raise ValueError('model_api.provider currently supports deepseek only')
            elif field in ('enabled', 'cookie_secure'):
                if not isinstance(value, bool):
                    raise ValueError(f'Invalid {section}.{field}')
                value = str(value).lower()
            elif field in ('code_ttl_seconds', 'session_ttl_hours'):
                if type(value) is not int or value < 1:
                    raise ValueError(f'Invalid {section}.{field}')
                value = str(value)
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


if __name__ == '__main__':
    for name, value in load_config(Path(sys.argv[1])).items():
        print(f'export {name}={shlex.quote(value)}')
