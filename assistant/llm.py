"""大模型客户端：默认对接阿里云百炼（通义千问），也支持任何 OpenAI 兼容服务。

联网搜索走百炼原生 generation 接口的 enable_search 参数；
OpenAI 兼容模式不支持该参数，因此两条链路分开实现。
"""

from __future__ import annotations

import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

DASHSCOPE_SEARCH_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"


class LLMError(RuntimeError):
    """大模型调用异常，调用方可据此回退到本地规则引擎。"""


def is_configured() -> bool:
    return bool((settings.LLM_API_KEY or "").strip())


def model_name() -> str:
    return settings.LLM_MODEL


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.LLM_API_KEY}",
        "Content-Type": "application/json",
    }


def _is_dashscope() -> bool:
    return "dashscope" in (settings.LLM_BASE_URL or "")


def chat(messages: list[dict], temperature: float = 0.5, timeout: int = 60, search: bool = False) -> str:
    """非流式对话；search=True 时优先走百炼联网搜索，失败自动回退普通对话。"""
    if not is_configured():
        raise LLMError("未配置大模型 API Key")
    if search and settings.LLM_SEARCH and _is_dashscope():
        try:
            return _search_chat(messages, temperature, timeout)
        except LLMError:
            logger.warning("联网搜索调用失败，回退普通对话", exc_info=True)
    return _plain_chat(messages, temperature, timeout)


def _search_chat(messages: list[dict], temperature: float, timeout: int) -> str:
    body = {
        "model": settings.LLM_MODEL,
        "input": {"messages": messages},
        "parameters": {
            "result_format": "message",
            "enable_search": True,
            "temperature": temperature,
        },
    }
    try:
        response = requests.post(DASHSCOPE_SEARCH_URL, headers=_headers(), json=body, timeout=timeout)
    except requests.RequestException as exc:
        raise LLMError(f"联网搜索网络请求失败：{exc}") from exc
    if response.status_code >= 400:
        raise LLMError(f"联网搜索返回 {response.status_code}：{response.text[:200]}")
    try:
        return response.json()["output"]["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, ValueError) as exc:
        raise LLMError("联网搜索返回内容格式异常") from exc


def _plain_chat(messages: list[dict], temperature: float, timeout: int) -> str:
    url = f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions"
    try:
        response = requests.post(
            url,
            headers=_headers(),
            json={
                "model": settings.LLM_MODEL,
                "messages": messages,
                "temperature": temperature,
                "stream": False,
                "max_tokens": 600,
            },
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise LLMError(f"网络请求失败：{exc}") from exc

    if response.status_code == 401:
        raise LLMError("API Key 无效或已过期，请检查 .env 中的 LLM_API_KEY")
    if response.status_code == 402:
        raise LLMError("账户余额不足或模型未开通，请检查百炼控制台的额度和模型权限")
    if response.status_code >= 400:
        raise LLMError(f"接口返回 {response.status_code}：{response.text[:200]}")

    try:
        payload = response.json()
        return payload["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, ValueError) as exc:
        raise LLMError("大模型返回内容格式异常") from exc


def events(payload):
    """额度或网络异常时，以本地分析替代不完整的回答。"""
    import json

    def line(obj):
        return json.dumps(obj, ensure_ascii=False) + "\n"

    body = dict(model=model_name(), messages=payload.pop("prompt"), stream=True, max_tokens=600)
    try:
        url = settings.LLM_BASE_URL.rstrip("/") + "/chat/completions"
        with requests.post(url, headers=_headers(), json=body, stream=True, timeout=(6, 40)) as response:
            response.raise_for_status()
            complete = False
            text = ""
            for raw in response.iter_lines(chunk_size=256):
                if not raw.startswith(b"data:"):
                    continue
                chunk = raw[5:].strip()
                if chunk == b"[DONE]":
                    complete = True
                    break
                for choice in json.loads(chunk).get("choices", []):
                    part = choice.get("delta", {}).get("content")
                    if part:
                        text += part
                        yield line({"delta": part})
            if complete and text:
                payload["answer"] = text
            else:
                payload["engine"] = "本地数据引擎"
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        payload["engine"] = "本地数据引擎"
    yield line(payload)
