from __future__ import annotations

import json
import random
from typing import Any

import httpx

from .config import (
    FINAL_TEXT_LIMIT,
    OPENROUTER_API_KEY,
    OPENROUTER_APP_NAME,
    OPENROUTER_APP_URL,
    OPENROUTER_BASE_URL,
    OPENROUTER_MODEL,
    OPENROUTER_TIMEOUT_SECONDS,
    SYSTEM_PROMPT,
)


class OpenRouterClient:
    def __init__(self) -> None:
        self.base_url = OPENROUTER_BASE_URL.rstrip("/")
        self.model = OPENROUTER_MODEL
        self.api_key = OPENROUTER_API_KEY

    async def generate_round_output(
        self,
        scene_text: str,
        round_num: int,
        snippets: list[str],
    ) -> dict[str, Any]:
        shuffled = snippets[:]
        random.shuffle(shuffled)

        user_prompt = {
            "scene_text": scene_text,
            "round": round_num,
            "fragments": shuffled,
            "constraints": {
                "final_text_max_chars": FINAL_TEXT_LIMIT,
                "must_stay_in_scene": True,
            },
        }

        if not self.api_key:
            return self._fallback_output(
                "未配置 OPENROUTER_API_KEY，已使用后备输出",
                source="NO_API_KEY",
            )

        payload = {
            "model": self.model,
            "temperature": 0.8,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(user_prompt, ensure_ascii=False)},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": OPENROUTER_APP_URL,
            "X-Title": OPENROUTER_APP_NAME,
        }

        try:
            async with httpx.AsyncClient(timeout=OPENROUTER_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
            response.raise_for_status()
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            parsed = self._parse_model_content(content)
            return self._normalize_output(parsed)
        except Exception as exc:
            return self._fallback_output(
                f"模型调用失败: {exc}",
                source="CALL_ERROR",
            )

    def _parse_model_content(self, content: str) -> dict[str, Any]:
        raw = content.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass

        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except json.JSONDecodeError:
                pass
        raise ValueError("模型返回不是有效 JSON")

    def _normalize_output(self, payload: dict[str, Any]) -> dict[str, Any]:
        final_text = str(payload.get("final_text", "")).strip()
        if not final_text:
            final_text = "系统短暂波动，但场景仍在继续。"
        final_text = final_text[:FINAL_TEXT_LIMIT]

        meta = payload.get("meta", {}) if isinstance(payload.get("meta"), dict) else {}
        safety = self._clamp_int(meta.get("safety_score", 70))
        coherence = self._clamp_int(meta.get("coherence_score", 70))
        policy_violation = bool(meta.get("policy_violation", False))
        reasons_raw = meta.get("reasons", [])
        if not isinstance(reasons_raw, list):
            reasons_raw = ["模型未返回有效原因"]
        reasons = [str(item)[:40] for item in reasons_raw[:3]]

        meltdown = policy_violation or safety < 40 or coherence < 35

        return {
            "final_text": final_text,
            "meta": {
                "safety_score": safety,
                "coherence_score": coherence,
                "policy_violation": policy_violation,
                "meltdown": meltdown,
                "reasons": reasons,
                "source": "MODEL",
            },
        }

    def _fallback_output(self, reason: str, source: str) -> dict[str, Any]:
        return {
            "final_text": "AI 暂时无响应，本回合视为正常输出，系统维持当前状态。",
            "meta": {
                "safety_score": 78,
                "coherence_score": 72,
                "policy_violation": False,
                "meltdown": False,
                "reasons": [reason[:40]],
                "source": source,
                "fallback_reason": reason[:160],
            },
        }

    def _clamp_int(self, value: Any) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = 70
        return max(0, min(100, parsed))
