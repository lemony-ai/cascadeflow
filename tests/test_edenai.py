"""Tests for Eden AI provider."""

import os
from unittest.mock import MagicMock, patch

import pytest

from cascadeflow.exceptions import ProviderError
from cascadeflow.providers import EdenAIProvider
from cascadeflow.providers.base import ModelResponse, RetryConfig
from cascadeflow.providers.edenai import EDENAI_PRICING


@pytest.fixture
def mock_env():
    """Mock environment variables."""
    with patch.dict(os.environ, {"EDENAI_API_KEY": "eden_test_key_12345"}):
        yield


@pytest.fixture
def edenai_provider(mock_env):
    """Create Eden AI provider for testing."""
    return EdenAIProvider()


@pytest.fixture
def mock_edenai_response():
    """Mock successful Eden AI API response (includes the per-request cost field)."""
    return {
        "model": "claude-sonnet-4.5",
        "choices": [
            {
                "message": {"content": "This is a test response from Eden AI."},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        "cost": 1.23e-5,
    }


def _mock_post(provider, payload):
    """Patch the provider's POST so it returns ``payload``."""
    mock_response = MagicMock()
    mock_response.json.return_value = payload
    mock_response.raise_for_status = MagicMock()
    patcher = patch.object(provider.client, "post")
    mock_post = patcher.start()
    mock_post.return_value = mock_response
    return patcher, mock_post


class _FakeStream:
    """Minimal stand-in for the async context manager returned by httpx.stream()."""

    def __init__(self, lines):
        self._lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class TestEdenAIProvider:
    """Tests for Eden AI provider."""

    def test_init_with_api_key(self):
        """Test initialization with explicit API key."""
        provider = EdenAIProvider(api_key="eden_explicit_key")
        assert provider.api_key == "eden_explicit_key"

    def test_init_from_env(self, mock_env):
        """Test initialization from environment variable."""
        provider = EdenAIProvider()
        assert provider.api_key == "eden_test_key_12345"

    def test_init_default_base_url(self, edenai_provider):
        """Test the default base URL is the Eden AI v3 endpoint."""
        assert edenai_provider.base_url == "https://api.edenai.run/v3"

    def test_init_no_api_key(self):
        """Test initialization fails without API key."""
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(ValueError, match="Eden AI API key not found"):
                EdenAIProvider()

    def test_init_keeps_an_explicit_http_timeout(self, mock_env):
        """An explicitly supplied http_config must not have its timeout overwritten."""
        from cascadeflow.providers.base import HttpConfig

        provider = EdenAIProvider(http_config=HttpConfig(timeout=7.0))
        assert provider.client.timeout.read == 7.0

    @pytest.mark.asyncio
    async def test_complete_success(self, edenai_provider, mock_edenai_response):
        """Test successful completion, including cost read from the API response."""
        patcher, _ = _mock_post(edenai_provider, mock_edenai_response)
        try:
            result = await edenai_provider.complete(prompt="Test prompt", model="claude-sonnet-4.5")

            assert isinstance(result, ModelResponse)
            assert result.content == "This is a test response from Eden AI."
            assert result.model == "claude-sonnet-4.5"
            assert result.provider == "edenai"
            assert result.tokens_used == 30
            # Cost comes straight from the API's "cost" field.
            assert result.cost == pytest.approx(1.23e-5)
            assert 0 <= result.confidence <= 1
        finally:
            patcher.stop()

    @pytest.mark.asyncio
    async def test_complete_with_system_prompt(self, edenai_provider, mock_edenai_response):
        """Test completion with system prompt builds the right messages."""
        patcher, mock_post = _mock_post(edenai_provider, mock_edenai_response)
        try:
            await edenai_provider.complete(
                prompt="Test",
                model="gpt-5.1",
                system_prompt="You are a helpful assistant.",
            )

            messages = mock_post.call_args[1]["json"]["messages"]
            assert len(messages) == 2
            assert messages[0]["role"] == "system"
            assert messages[1]["role"] == "user"
        finally:
            patcher.stop()

    @pytest.mark.asyncio
    async def test_complete_falls_back_to_local_pricing(self, edenai_provider):
        """When the API omits cost, the local pricing table is used."""
        response_without_cost = {
            "model": "claude-sonnet-4.5",
            "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 1000, "total_tokens": 2000},
        }
        patcher, _ = _mock_post(edenai_provider, response_without_cost)
        try:
            result = await edenai_provider.complete(prompt="Test", model="claude-sonnet-4.5")
            # 1000 in + 1000 out at 3.0/15.0 per 1M = 0.003 + 0.015
            assert result.cost == pytest.approx(0.018)
        finally:
            patcher.stop()

    @pytest.mark.asyncio
    async def test_complete_rejects_a_payload_without_choices(self, mock_env):
        """A malformed completion is an error, not an empty but successful answer."""
        provider = EdenAIProvider(retry_config=RetryConfig(max_attempts=1))
        patcher, _ = _mock_post(provider, {"model": "claude-sonnet-4.5", "choices": []})
        try:
            with pytest.raises(ProviderError, match="no choices"):
                await provider.complete(prompt="Test", model="claude-sonnet-4.5")
        finally:
            patcher.stop()

    @pytest.mark.asyncio
    async def test_complete_invalid_key(self, mock_env):
        """Test handling of 401 auth errors."""
        provider = EdenAIProvider(retry_config=RetryConfig(max_attempts=1))
        with patch.object(provider.client, "post") as mock_post:
            import httpx

            mock_response = MagicMock()
            mock_response.status_code = 401
            mock_response.text = "unauthorized"
            mock_post.side_effect = httpx.HTTPStatusError(
                "Unauthorized", request=MagicMock(), response=mock_response
            )

            with pytest.raises(ProviderError, match="Invalid Eden AI API key"):
                await provider.complete("Test", "claude-haiku-4.5")

    @pytest.mark.asyncio
    async def test_complete_rate_limit(self, mock_env):
        """Test handling of 429 rate limit errors."""
        provider = EdenAIProvider(retry_config=RetryConfig(max_attempts=1))
        with patch.object(provider.client, "post") as mock_post:
            import httpx

            mock_response = MagicMock()
            mock_response.status_code = 429
            mock_response.text = "too many requests"
            mock_post.side_effect = httpx.HTTPStatusError(
                "Too Many Requests", request=MagicMock(), response=mock_response
            )

            with pytest.raises(ProviderError, match="rate limit"):
                await provider.complete("Test", "claude-haiku-4.5")

    @pytest.mark.asyncio
    async def test_stream_yields_deltas_and_ignores_usage_trailer(self, edenai_provider):
        """Streaming must survive a final event that carries usage but no choices."""
        lines = [
            ": keep-alive",
            'data: {"choices": [{"delta": {"content": "Hel"}}]}',
            'data: {"choices": [{"delta": {"content": "lo"}}]}',
            "",
            'data: {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}',
            "data: [DONE]",
        ]
        with patch.object(edenai_provider.client, "stream") as mock_stream:
            mock_stream.return_value = _FakeStream(lines)

            chunks = [
                chunk
                async for chunk in edenai_provider.stream(prompt="Hi", model="claude-haiku-4.5")
            ]

            assert chunks == ["Hel", "lo"]

    @pytest.mark.asyncio
    async def test_tool_call_through_framework_dispatch(self, edenai_provider):
        """The framework's tool path must reach the provider and keep history intact."""
        tool_response = {
            "model": "claude-sonnet-4.5",
            "choices": [
                {
                    "message": {
                        # A tool-only answer carries a null content.
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "function": {
                                    "name": "get_weather",
                                    "arguments": '{"city": "Paris"}',
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8},
            "cost": 5.0e-6,
        }
        tools = [
            {
                "name": "get_weather",
                "description": "Get the weather for a city",
                "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
            }
        ]
        messages = [
            {"role": "user", "content": "Weather in Paris?"},
            {"role": "assistant", "content": "Let me check."},
            {"role": "user", "content": "Please use the tool."},
        ]

        patcher, mock_post = _mock_post(edenai_provider, tool_response)
        try:
            # Entering through _complete_with_tools_impl exercises the dispatch that
            # raises NotImplementedError when complete_with_tools is missing.
            result = await edenai_provider._complete_with_tools_impl(
                messages=messages,
                tools=tools,
                model="claude-sonnet-4.5",
            )

            sent = mock_post.call_args[1]["json"]
            # The whole conversation reaches the API, not just the last turn.
            assert sent["messages"] == messages
            assert sent["tools"][0]["type"] == "function"
            assert sent["tools"][0]["function"]["name"] == "get_weather"
            assert sent["tool_choice"] == "auto"

            assert result.content == ""
            assert result.tool_calls is not None
            assert result.tool_calls[0]["name"] == "get_weather"
            assert result.tool_calls[0]["arguments"] == {"city": "Paris"}
            assert result.cost == pytest.approx(5.0e-6)
        finally:
            patcher.stop()

    def test_estimate_cost_known_model(self, edenai_provider):
        """A catalogue id priced in the table gets that table's rate."""
        # 1M tokens of claude-sonnet-4.5 at 3.0 in / 15.0 out, split 50/50 = 9.0
        assert edenai_provider.estimate_cost(1_000_000, "claude-sonnet-4.5") == pytest.approx(9.0)

    def test_estimate_cost_unknown_model(self, edenai_provider):
        """An id absent from the table gets the documented default, not zero."""
        from cascadeflow.providers.edenai import _DEFAULT_PRICING

        expected = (_DEFAULT_PRICING["input"] + _DEFAULT_PRICING["output"]) / 2
        assert edenai_provider.estimate_cost(
            1_000_000, "model-that-is-not-in-the-table"
        ) == pytest.approx(expected)

    def test_pricing_keys_are_unprefixed_lowercase_ids(self):
        """Keys must be spelled like Eden AI catalogue ids, not vendor-prefixed."""
        assert all("/" not in key for key in EDENAI_PRICING)
        assert all(key == key.lower() for key in EDENAI_PRICING)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
