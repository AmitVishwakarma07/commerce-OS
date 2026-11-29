from typing import Any, Protocol


class ResponsesEndpoint(Protocol):
    def create(self, **parameters: Any) -> Any: ...


class ResponsesProvider(Protocol):
    responses: ResponsesEndpoint


def create_openai_provider(api_key: str) -> ResponsesProvider:
    try:
        from openai import OpenAI
    except ImportError as error:
        raise RuntimeError("The optional OpenAI SDK is not installed.") from error

    return OpenAI(api_key=api_key, timeout=15, max_retries=0)
