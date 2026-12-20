"""Provider configuration for the realtime speech pipeline."""

import os
from urllib.parse import urlsplit


DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_DEFAULT_MODEL = "deepseek-flash"


def apply_provider_environment(module_kwargs, open_api_kwargs, environ=None):
    """Apply an explicit LLM provider override without logging credentials.

    Call after ``prepare_all_args`` so this provider choice takes precedence over
    platform defaults and normalized OpenAPI handler arguments.
    """
    env = os.environ if environ is None else environ
    provider = env.get("S2S_LLM_PROVIDER", "").strip().lower()
    if provider in ("", "local", "lmstudio"):
        return False
    if provider != "deepseek":
        raise ValueError("S2S_LLM_PROVIDER supports only 'deepseek', 'local', or unset")

    api_key = env.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise ValueError(
            "S2S_LLM_PROVIDER=deepseek requires DEEPSEEK_API_KEY in the local environment"
        )

    model_name = env.get("DEEPSEEK_MODEL", DEEPSEEK_DEFAULT_MODEL).strip()
    module_kwargs.llm = "open_api"
    open_api_kwargs.model_name = model_name or DEEPSEEK_DEFAULT_MODEL
    open_api_kwargs.base_url = env.get("DEEPSEEK_BASE_URL", "").strip() or DEEPSEEK_BASE_URL
    open_api_kwargs.api_key = api_key
    open_api_kwargs.stream = True
    open_api_kwargs.disable_thinking = True
    return True


def provider_extra_body(base_url, disable_thinking):
    """Return the provider-specific low-latency thinking control, if enabled."""
    if not disable_thinking or not base_url:
        return None
    try:
        parsed = urlsplit(base_url)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        hostname = ""
        port = None
    if hostname == "api.deepseek.com" or port == 1234:
        # DeepSeek and LM Studio Responses APIs accept reasoning.effort='none'.
        return {"reasoning": {"effort": "none"}}
    return {"chat_template_kwargs": {"enable_thinking": False}}
