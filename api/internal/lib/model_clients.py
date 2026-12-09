"""Central configuration for utility text and image API calls."""
import base64
import os

from internal.lib.safe_http import request as safe_request
from openai import OpenAI
from internal.lib.provider_settings import sdk_kwargs, openai_http_kwargs, model_default

from internal.core.language_model.providers.openai.chat import Chat


def utility_chat(max_tokens: int = 4096) -> Chat:
    return Chat(model=model_default("utility_model", "UTILITY_MODEL", "gpt-6-luna"),
                **sdk_kwargs("openai"),
                reasoning_effort=os.getenv("UTILITY_REASONING_EFFORT", "low"),
                max_tokens=max_tokens, timeout=float(os.getenv("MODEL_REQUEST_TIMEOUT", "60")), max_retries=1)


def openai_client() -> OpenAI:
    return OpenAI(**openai_http_kwargs(),
                  timeout=float(os.getenv("MODEL_REQUEST_TIMEOUT", "60")), max_retries=1)


def generate_image_bytes(prompt: str, size: str = "1024x1024", style: str = "natural") -> bytes:
    # Preserve stored DALL-E tool settings while mapping sizes to GPT Image.
    size = {"1792x1024": "1536x1024", "1024x1792": "1024x1536"}.get(size, size)
    if style == "vivid":
        prompt = "Use a vivid, expressive visual style. " + prompt
    with openai_client() as client:
        response = client.images.generate(model=os.getenv("IMAGE_GENERATION_MODEL", "gpt-image-2.6-flare"),
                                          prompt=prompt, size=size, n=1, extra_body={"output_format": "png"})
    if not response.data:
        raise ValueError("绘图接口未返回图片")
    image = response.data[0]
    if image.b64_json:
        return base64.b64decode(image.b64_json, validate=True)
    if image.url:
        downloaded = safe_request("GET", image.url, max_bytes=15_000_000)
        downloaded.raise_for_status()
        return downloaded.content
    raise ValueError("绘图接口未返回图片内容或下载地址")
