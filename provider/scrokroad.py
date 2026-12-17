import logging
from collections.abc import Mapping

import requests
from dify_plugin import ModelProvider
from dify_plugin.errors.model import CredentialsValidateFailedError

logger = logging.getLogger(__name__)

SCROKROAD_API_BASE = "https://api.scrokroad.com/v1"


class ScrokroadModelProvider(ModelProvider):
    def validate_provider_credentials(self, credentials: Mapping) -> None:
        """Validate the key with GET /v1/models: free, no inference, no charge."""
        api_key = credentials.get("scrokroad_api_key")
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
