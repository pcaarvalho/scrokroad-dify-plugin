import logging
from collections.abc import Generator
from typing import Optional, Union

import requests
from dify_plugin import OAICompatLargeLanguageModel
from dify_plugin.entities import I18nObject
from dify_plugin.entities.model import AIModelEntity, FetchFrom, ModelType
from dify_plugin.entities.model.llm import LLMMode, LLMResult
from dify_plugin.entities.model.message import PromptMessage, PromptMessageTool
from dify_plugin.errors.model import CredentialsValidateFailedError

logger = logging.getLogger(__name__)

SCROKROAD_API_BASE = "https://api.scrokroad.com/v1"
PLUGIN_VERSION = "0.0.2"  # keep in step with manifest.yaml
# Names this plugin's traffic so Scrokroad can count calls per integration (a label, not tracking).
USER_AGENT = f"scrokroad-dify/{PLUGIN_VERSION}"


class ScrokroadLargeLanguageModel(OAICompatLargeLanguageModel):
    """Scrokroad chat models over the OpenAI-compatible Chat Completions API."""

    def _invoke(
        self,
        model: str,
        credentials: dict,
        prompt_messages: list[PromptMessage],
        model_parameters: dict,
        tools: Optional[list[PromptMessageTool]] = None,
        stop: Optional[list[str]] = None,
        stream: bool = True,
        user: Optional[str] = None,
    ) -> Union[LLMResult, Generator]:
        self._add_custom_parameters(credentials)
        if stream:
            # Without this the API sends no usage on a stream and the SDK falls back to estimating tokens from the
            # first prompt message only, so Dify would record the wrong token counts.
            model_parameters = {**model_parameters, "stream_options": {"include_usage": True}}
        return super()._invoke(model, credentials, prompt_messages, model_parameters, tools, stop, stream, user)

    def validate_credentials(self, model: str, credentials: dict) -> None:
        """Check the key and that the model id exists with GET /v1/models: free, no inference, no charge.

        The SDK default sends a 5-token completion, which some models reject (minimum max_tokens) and which would
        bill the user for adding a model."""
        api_key = credentials.get("scrokroad_api_key") or credentials.get("api_key")
        if not api_key:
            raise CredentialsValidateFailedError("A Scrokroad API key is required")
        try:
            response = requests.get(
                f"{SCROKROAD_API_BASE}/models",
                headers={"Authorization": f"Bearer {api_key}", "User-Agent": USER_AGENT},
                timeout=10,
            )
        except requests.exceptions.RequestException as ex:
            raise CredentialsValidateFailedError(f"Could not reach the Scrokroad API: {type(ex).__name__}")
        if response.status_code in (401, 403):
            raise CredentialsValidateFailedError("Invalid or revoked Scrokroad API key")
        if response.status_code != 200:
            raise CredentialsValidateFailedError(f"Scrokroad API returned HTTP {response.status_code}")
        ids = {m.get("id") for m in response.json().get("data", []) if isinstance(m, dict)}
        if model not in ids:
            raise CredentialsValidateFailedError(
                f"Model '{model}' is not available on Scrokroad; see https://scrokroad.com/models"
            )

    def get_customizable_model_schema(self, model: str, credentials: dict) -> AIModelEntity:
        return AIModelEntity(
            model=model,
            label=I18nObject(en_us=model, zh_hans=model),
            model_type=ModelType.LLM,
            features=[],
            fetch_from=FetchFrom.CUSTOMIZABLE_MODEL,
            model_properties={},
            parameter_rules=[],
        )

    @staticmethod
    def _add_custom_parameters(credentials: dict) -> None:
        credentials["endpoint_url"] = SCROKROAD_API_BASE
        credentials["mode"] = LLMMode.CHAT.value
        credentials["function_calling_type"] = "tool_call"
        credentials["stream_function_calling"] = "support"
        if "scrokroad_api_key" in credentials:
            credentials["api_key"] = credentials["scrokroad_api_key"]
        # The SDK merges credentials["extra_headers"] into every request it sends.
        credentials["extra_headers"] = {**(credentials.get("extra_headers") or {}), "User-Agent": USER_AGENT}
