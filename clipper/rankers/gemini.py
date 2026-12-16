from __future__ import annotations
import base64
import os
from .base import Ranker, PROMPT, parse_reply, post_with_retry


class GeminiRanker(Ranker):
    name = "gemini"

    def __init__(self, model="gemini-2.5-flash-lite", api_key=None, sleep=None):
        self.model = model
        self.key = api_key or os.environ.get("GEMINI_API_KEY")
        self.sleep = sleep
        self.info = {}
        if not self.key:
            raise RuntimeError("GEMINI_API_KEY is not set (free key: https://aistudio.google.com/apikey)")

    def rank(self, frames):
        import requests
        parts = [{"text": PROMPT}] + [{"inline_data": {"mime_type": "image/jpeg",
                                                       "data": base64.b64encode(f).decode()}} for f in frames]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        kw = {"sleep": self.sleep} if self.sleep else {}
        r = post_with_retry(lambda: requests.post(url, headers={"x-goog-api-key": self.key}, timeout=60,
                            json={"contents": [{"parts": parts}],
                                  "generationConfig": {"responseMimeType": "application/json"}}), info=self.info, **kw)
        if r is None:
            return None
        try:
            res = parse_reply(r.json()["candidates"][0]["content"]["parts"][0]["text"])
            if res is None:
                self.info["error"] = "the AI reply had no usable score"
            return res
        except Exception:
            self.info.update(error="unreadable reply from the AI")
            return None
