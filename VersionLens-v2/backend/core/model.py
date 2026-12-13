"""Optional OpenAI-compatible model adapter.

Off unless VERSIONLENS_MODEL_BASE_URL, VERSIONLENS_MODEL_NAME and
VERSIONLENS_MODEL_API_KEY are set. The rest of the app works without it, and
the UI must label extractive answers as such.

Guardrails:
- the model only sees evidence from the requested version scope;
- it must return a JSON object and at least one evidence index;
- unknown indices or an empty answer reject the response and we fall back;
- one retry at most, short timeout, capped tokens.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .config import Settings


class ModelError(RuntimeError):
    pass


SYSTEM_PROMPT = """You are VersionLens, a technical documentation question answerer.
Rules:
1. Use ONLY the numbered evidence supplied in the user message. Do not use outside knowledge.
2. If the evidence does not answer the question, return {"answer": "", "evidence_indices": []}.
3. Every factual claim must come from the cited evidence. Cite by index in "evidence_indices".
4. Do not mix versions. The evidence is already limited to one product version.
5. Answer in the language of the question, briefly, with concrete detail.
Return ONLY JSON: {"answer": "...", "evidence_indices": [1,2]}"""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError as exc:
                raise ModelError("model returned non-JSON content") from exc
        raise ModelError("model returned non-JSON content")


def generate_answer(settings: Settings, question: str, product: str, version: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Ask the configured chat model; raise ModelError on any guardrail failure."""
    if not settings.model_enabled:
        raise ModelError("model is not configured")

    evidence_lines = []
    for index, chunk in enumerate(candidates, start=1):
        evidence_lines.append(
            f"[{index}] {chunk['title']} ({product} {version})\n{chunk['text']}"
        )
    user_prompt = (
        f"Question: {question}\nProduct: {product}\nVersion: {version}\n\n"
        "Evidence:\n" + "\n\n".join(evidence_lines)
    )
    payload = {
        "model": settings.model_name,
        "temperature": 0.0,
        "max_tokens": settings.model_max_tokens,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    url = settings.model_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.model_api_key}", "Content-Type": "application/json"}

    last_error: Exception | None = None
    for _ in range(2):
        try:
            response = httpx.post(url, headers=headers, json=payload, timeout=settings.model_timeout)
            response.raise_for_status()
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            parsed = _extract_json(content)
            break
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ModelError) as exc:
            last_error = exc
            parsed = None
    if parsed is None:
        raise ModelError(f"model call failed: {type(last_error).__name__}")

    answer = str(parsed.get("answer", "")).strip()
    raw_indices = parsed.get("evidence_indices") or []
    if not answer or not isinstance(raw_indices, list) or not raw_indices:
        raise ModelError("model answer had no usable evidence")
    indices: list[int] = []
    for value in raw_indices:
        try:
            index = int(value)
        except (TypeError, ValueError):
            raise ModelError("model returned a non-integer evidence index")
        if index < 1 or index > len(candidates):
            raise ModelError("model cited evidence outside the provided scope")
        if index not in indices:
            indices.append(index)
    if len(answer) > 4000:
        answer = answer[:4000].rstrip() + "..."
    return {"answer": answer, "indices": indices}
