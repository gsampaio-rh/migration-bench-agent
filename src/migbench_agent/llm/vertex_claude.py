"""Vertex AI Claude (Anthropic Messages) provider for migbench-agent.

Uses stdlib HTTP. Auth: ADC (google-auth at request time) or API key.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable

from migbench_agent.llm.port import ProviderResult
from migbench_agent.llm.vertex_messages import (
    ANTHROPIC_VERTEX_VERSION,
    anthropic_response_to_provider_result,
    build_vertex_request_body,
    openai_messages_to_anthropic,
    openai_tools_to_anthropic,
)

SUPPORTED_AUTH = frozenset({"adc", "api_key"})
DEFAULT_MAX_TOKENS = 8192

# Re-export helpers for tests / callers.
__all__ = [
    "ANTHROPIC_VERTEX_VERSION",
    "VertexClaudeProvider",
    "anthropic_response_to_provider_result",
    "build_vertex_request_body",
    "openai_messages_to_anthropic",
    "openai_tools_to_anthropic",
    "vertex_raw_predict_url",
]


def _env_nonempty(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    value = raw.strip()
    return value if value else None


def _require_vertex_env() -> tuple[str, str, str, str]:
    missing: list[str] = []
    project = _env_nonempty("MIGBENCH_VERTEX_PROJECT")
    region = _env_nonempty("MIGBENCH_VERTEX_REGION")
    model = _env_nonempty("MIGBENCH_VERTEX_MODEL")
    auth = _env_nonempty("MIGBENCH_VERTEX_AUTH")
    if project is None:
        missing.append("MIGBENCH_VERTEX_PROJECT")
    if region is None:
        missing.append("MIGBENCH_VERTEX_REGION")
    if model is None:
        missing.append("MIGBENCH_VERTEX_MODEL")
    if auth is None:
        missing.append("MIGBENCH_VERTEX_AUTH")
    elif auth not in SUPPORTED_AUTH:
        raise ValueError(
            f"MIGBENCH_VERTEX_AUTH must be one of "
            f"{sorted(SUPPORTED_AUTH)}, got {auth!r}"
        )
    if missing:
        raise ValueError(
            "missing or empty Vertex config: " + ", ".join(missing)
        )
    assert project and region and model and auth
    if auth == "api_key" and _env_nonempty("MIGBENCH_VERTEX_API_KEY") is None:
        raise ValueError(
            "MIGBENCH_VERTEX_AUTH=api_key requires MIGBENCH_VERTEX_API_KEY"
        )
    return project, region, model, auth


def vertex_raw_predict_url(*, project: str, region: str, model: str) -> str:
    """Build Agent Platform Anthropic :rawPredict URL."""
    if region in {"global", "us", "eu"}:
        host = (
            "aiplatform.googleapis.com"
            if region == "global"
            else f"aiplatform.{region}.rep.googleapis.com"
        )
        location = region
    else:
        host = f"{region}-aiplatform.googleapis.com"
        location = region
    return (
        f"https://{host}/v1/projects/{project}/locations/{location}"
        f"/publishers/anthropic/models/{model}:rawPredict"
    )


def _default_adc_token() -> str:
    try:
        import google.auth
        from google.auth.transport.requests import Request
    except ImportError as exc:
        raise RuntimeError(
            "MIGBENCH_VERTEX_AUTH=adc requires the google-auth package"
        ) from exc
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(Request())
    token = getattr(credentials, "token", None)
    if not token:
        raise RuntimeError("ADC produced an empty access token")
    return str(token)


class VertexClaudeProvider:
    """Claude on Vertex AI Agent Platform via :rawPredict."""

    def __init__(
        self,
        *,
        project: str | None = None,
        region: str | None = None,
        model: str | None = None,
        auth: str | None = None,
        api_key: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        request_timeout: float | None = None,
        token_provider: Callable[[], str] | None = None,
        urlopen: Callable[..., Any] | None = None,
    ) -> None:
        if project is None or region is None or model is None or auth is None:
            env_project, env_region, env_model, env_auth = _require_vertex_env()
            project = project or env_project
            region = region or env_region
            model = model or env_model
            auth = auth or env_auth
        else:
            auth = auth.strip()
            if auth not in SUPPORTED_AUTH:
                raise ValueError(
                    f"MIGBENCH_VERTEX_AUTH must be one of "
                    f"{sorted(SUPPORTED_AUTH)}, got {auth!r}"
                )
            for label, value in (
                ("MIGBENCH_VERTEX_PROJECT", project),
                ("MIGBENCH_VERTEX_REGION", region),
                ("MIGBENCH_VERTEX_MODEL", model),
            ):
                if not str(value).strip():
                    raise ValueError(f"missing or empty Vertex config: {label}")

        self.project = str(project).strip()
        self.region = str(region).strip()
        self.model = str(model).strip()
        self.auth = auth
        if api_key is not None:
            self.api_key = api_key.strip() if api_key.strip() else None
        else:
            self.api_key = _env_nonempty("MIGBENCH_VERTEX_API_KEY")
        if self.auth == "api_key" and not self.api_key:
            raise ValueError(
                "MIGBENCH_VERTEX_AUTH=api_key requires MIGBENCH_VERTEX_API_KEY"
            )

        if max_tokens is not None:
            self.max_tokens = max_tokens
        else:
            raw_mt = _env_nonempty("MIGBENCH_VERTEX_MAX_TOKENS")
            self.max_tokens = int(raw_mt) if raw_mt else DEFAULT_MAX_TOKENS

        if temperature is not None:
            self.temperature = temperature
        else:
            raw_temp = os.environ.get(
                "MIGBENCH_VERTEX_TEMPERATURE",
                os.environ.get("MIGBENCH_AGENT_TEMPERATURE", "0.0"),
            )
            self.temperature = float(raw_temp)

        if request_timeout is not None:
            self.request_timeout = request_timeout
        else:
            raw_to = os.environ.get("MIGBENCH_AGENT_REQUEST_TIMEOUT", "180")
            self.request_timeout = float(raw_to)

        self._token_provider = token_provider or _default_adc_token
        self._urlopen = urlopen or urllib.request.urlopen
        self.endpoint = vertex_raw_predict_url(
            project=self.project, region=self.region, model=self.model
        )

    def _auth_headers(self) -> dict[str, str]:
        if self.auth == "api_key":
            if not self.api_key:
                raise RuntimeError(
                    "MIGBENCH_VERTEX_AUTH=api_key requires MIGBENCH_VERTEX_API_KEY"
                )
            return {"x-goog-api-key": self.api_key}
        token = self._token_provider()
        if not token or not str(token).strip():
            raise RuntimeError("ADC produced an empty access token")
        return {"Authorization": f"Bearer {token}"}

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ProviderResult:
        body = build_vertex_request_body(
            messages,
            tools,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        data = json.dumps(body).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            **self._auth_headers(),
        }
        req = urllib.request.Request(
            self.endpoint,
            data=data,
            headers=headers,
            method="POST",
        )
        try:
            with self._urlopen(req, timeout=self.request_timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Vertex Claude HTTP {exc.code}: {detail}") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("Vertex Claude response is not a JSON object")
        return anthropic_response_to_provider_result(payload, model=self.model)
