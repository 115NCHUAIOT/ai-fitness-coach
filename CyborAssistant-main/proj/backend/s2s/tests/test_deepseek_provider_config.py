import unittest
from types import SimpleNamespace

from provider_config import (
    apply_provider_environment,
    provider_extra_body,
)


class DeepSeekProviderConfigTests(unittest.TestCase):
    def make_args(self):
        return (
            SimpleNamespace(llm="transformers"),
            SimpleNamespace(
                model_name="local-model",
                api_key=None,
                base_url="http://127.0.0.1:1234/v1",
                stream=False,
                disable_thinking=True,
            ),
        )

    def test_deepseek_environment_selects_open_api_streaming_model(self):
        module, api = self.make_args()

        applied = apply_provider_environment(
            module,
            api,
            {
                "S2S_LLM_PROVIDER": "deepseek",
                "DEEPSEEK_API_KEY": "unit-test-key-not-a-credential",
            },
        )

        self.assertTrue(applied)
        self.assertEqual(module.llm, "open_api")
        self.assertEqual(api.model_name, "deepseek-flash")
        self.assertEqual(api.base_url, "https://api.deepseek.com")
        self.assertTrue(api.stream)
        self.assertTrue(api.disable_thinking)
        self.assertEqual(api.api_key, "unit-test-key-not-a-credential")

    def test_deepseek_requires_key_without_echoing_secret(self):
        module, api = self.make_args()

        with self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY") as caught:
            apply_provider_environment(
                module,
                api,
                {"S2S_LLM_PROVIDER": "deepseek"},
            )

        self.assertNotIn("unit-test-key", str(caught.exception))

    def test_unset_provider_leaves_local_arguments_unchanged(self):
        module, api = self.make_args()
        before = (module.llm, api.model_name, api.base_url, api.stream)

        applied = apply_provider_environment(module, api, {})

        self.assertFalse(applied)
        self.assertEqual(
            before,
            (module.llm, api.model_name, api.base_url, api.stream),
        )

    def test_deepseek_disables_thinking_with_responses_api_parameter(self):
        self.assertEqual(
            provider_extra_body("https://api.deepseek.com", True),
            {"reasoning": {"effort": "none"}},
        )

    def test_lm_studio_disables_reasoning_but_other_compatible_api_uses_template_flag(self):
        expected_reasoning = {"reasoning": {"effort": "none"}}
        self.assertEqual(provider_extra_body("http://127.0.0.1:1234/v1", True), expected_reasoning)
        self.assertEqual(provider_extra_body("http://172.17.64.1:1234/v1", True), expected_reasoning)
        self.assertEqual(
            provider_extra_body("https://api.together.xyz", True),
            {"chat_template_kwargs": {"enable_thinking": False}},
        )
        self.assertIsNone(provider_extra_body("https://api.deepseek.com", False))


if __name__ == "__main__":
    unittest.main()
