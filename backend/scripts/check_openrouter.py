#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check whether OpenRouter model calls are working."
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override model name. Defaults to OPENROUTER_MODEL from backend/.env.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=25.0,
        help="Request timeout in seconds. Defaults to 25.",
    )
    parser.add_argument(
        "--prompt",
        default="Return one short sentence saying this model call is healthy.",
        help="Health-check prompt text.",
    )
    return parser.parse_args()


def load_backend_env() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    load_dotenv(backend_dir / ".env")


def build_payload(model: str, prompt: str) -> dict:
    return {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 96,
        "messages": [
            {"role": "system", "content": "You are a health check probe."},
            {"role": "user", "content": prompt},
        ],
    }


def main() -> int:
    args = parse_args()
    load_backend_env()

    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    model = (args.model or os.getenv("OPENROUTER_MODEL", "")).strip()
    base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    app_url = os.getenv("OPENROUTER_APP_URL", "https://localhost")
    app_name = os.getenv("OPENROUTER_APP_NAME", "pollution-protocol-mvp")

    if not api_key:
        print("FAIL: OPENROUTER_API_KEY is empty.")
        return 2
    if not model:
        print("FAIL: OPENROUTER_MODEL is empty.")
        return 2

    url = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": app_url,
        "X-Title": app_name,
    }
    payload = build_payload(model, args.prompt)

    try:
        started = time.perf_counter()
        with httpx.Client(timeout=args.timeout) as client:
            response = client.post(url, headers=headers, json=payload)
        latency_ms = (time.perf_counter() - started) * 1000.0
    except Exception as exc:
        print(f"FAIL: network error: {exc}")
        return 1

    if response.status_code >= 400:
        snippet = response.text.replace("\n", " ").strip()[:400]
        print(f"FAIL: HTTP {response.status_code} from OpenRouter.")
        print(f"error_body={snippet}")
        return 1

    try:
        data = response.json()
    except json.JSONDecodeError:
        snippet = response.text.replace("\n", " ").strip()[:400]
        print(f"FAIL: non-JSON response. status={response.status_code}")
        print(f"body={snippet}")
        return 1

    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        keys = ",".join(sorted(data.keys()))
        print("FAIL: response JSON has no choices.")
        print(f"response_keys={keys}")
        return 1

    message = choices[0].get("message", {})
    content = message.get("content", "")
    preview = str(content).replace("\n", " ").strip()
    if not preview:
        print("FAIL: model returned empty content.")
        return 1

    print("OK: model call succeeded.")
    print(f"model={model}")
    print(f"status={response.status_code}")
    print(f"latency_ms={latency_ms:.1f}")
    print(f"content_preview={preview[:160]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
