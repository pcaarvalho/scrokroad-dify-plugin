import json
import logging
from collections.abc import Generator
from typing import Optional, Union

import requests
from dify_plugin import OAICompatLargeLanguageModel
from dify_plugin.config.config import DifyPluginEnv
from dify_plugin.entities import I18nObject
from dify_plugin.entities.model import AIModelEntity, FetchFrom, ModelFeature, ModelType
from dify_plugin.entities.model.llm import LLMMode, LLMResult
from dify_plugin.entities.model.message import PromptMessage, PromptMessageFunction, PromptMessageTool
from dify_plugin.errors.model import CredentialsValidateFailedError, InvokeError

from models.llm.resilience import ScrokroadAPIError, call_with_retries, can_fall_back, describe, parse_retries

logger = logging.getLogger(__name__)

SCROKROAD_API_BASE = "https://api.scrokroad.com/v1"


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
        parameters = dict(model_parameters)
        # Plugin settings: read here, never sent to the API.
        retries = parse_retries(parameters.pop("retries", None))
        fallback_model = str(parameters.pop("fallback_model", None) or "").strip()
        failures: list[str] = []

        def call(target: str, target_parameters: dict) -> Union[LLMResult, Generator]:
            return self._generate(target, credentials, prompt_messages, target_parameters, tools, stop, stream, user)

        try:
            try:
                return call_with_retries(lambda: call(model, parameters), retries, failures)
            except ScrokroadAPIError as error:
                if not fallback_model or fallback_model == model or not can_fall_back(error):
                    raise
                fallback_parameters = self._fallback_parameters(fallback_model, credentials, parameters, tools)
                if fallback_parameters is None:
                    raise
                logger.warning("Scrokroad: using fallback model %s after %s", fallback_model, failures[-1])
                try:
                    return call(fallback_model, fallback_parameters)
                except Exception as fallback_error:
                    failures.append(f"{fallback_model}: {describe(fallback_error)}")
                    raise
        except (ScrokroadAPIError, requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            if len(failures) < 2:
                raise
            # Show every attempt, so a repeated call is never hidden from whoever reads the error.
            kind = InvokeError if isinstance(error, ScrokroadAPIError) else type(error)
            raise kind(f"{error} [{len(failures)} attempts: {'; '.join(failures)}]") from error

    def _generate(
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
        """One request. Same body as the SDK's version; replaced because the SDK drops the status and headers of an
        error reply, and the retry rules need both (Retry-After in particular)."""
        data = {"model": model, "stream": stream, **model_parameters}
        if stream:
            # Without this the API sends no usage on a stream and the SDK falls back to estimating tokens from the
            # first prompt message only, so Dify would record the wrong token counts.
            data["stream_options"] = {"include_usage": True}
        data["messages"] = [self._convert_prompt_message_to_dict(m, credentials) for m in prompt_messages]
        if tools:
            data["tool_choice"] = "auto"
            data["tools"] = [PromptMessageFunction(function=tool).model_dump() for tool in tools]
        if stop:
            data["stop"] = stop
        if user:
            data["user"] = user

        headers = {
            "Content-Type": "application/json",
            "Accept-Charset": "utf-8",
            **(credentials.get("extra_headers") or {}),
        }
        if credentials.get("api_key"):
            headers["Authorization"] = f"Bearer {credentials['api_key']}"
        response = requests.post(
            self._join_endpoint_url(credentials["endpoint_url"], "chat/completions"),
            headers=headers,
            data=json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8", "backslashreplace"),
            timeout=(10, DifyPluginEnv().MAX_REQUEST_TIMEOUT),
            stream=stream,
        )
        if response.encoding is None or response.encoding == "ISO-8859-1":
            response.encoding = "utf-8"
        if response.status_code != 200:
            raise ScrokroadAPIError(response)
        handle = self._handle_generate_stream_response if stream else self._handle_generate_response
        return handle(model, credentials, response, prompt_messages)

    def _fallback_parameters(
        self, model: str, credentials: dict, parameters: dict, tools: Optional[list[PromptMessageTool]]
    ) -> Optional[dict]:
        """The parameters the fallback model accepts, or None when it cannot take this call."""
        schema = self.get_model_schema(model, credentials)
        if schema is None or (tools and ModelFeature.TOOL_CALL not in (schema.features or [])):
            return None
        rules = {rule.name: rule for rule in schema.parameter_rules}
        accepted = {}
        for name, value in parameters.items():
            rule = rules.get(name)
            if rule is None or (rule.options and value not in rule.options):
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if rule.max is not None:
                    value = min(value, type(value)(rule.max))
                if rule.min is not None:
                    value = max(value, type(value)(rule.min))
            accepted[name] = value
        return accepted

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
                headers={"Authorization": f"Bearer {api_key}"},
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
