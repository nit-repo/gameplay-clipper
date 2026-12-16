from __future__ import annotations
import base64
import os
from .base import Ranker, PROMPT, parse_reply, post_with_retry


class NvidiaRanker(Ranker):
    name = "nvidia"

    def __init__(self, model="meta/llama-3.2-11b-vision-instruct", api_key=None, sleep=None):
        self.model = model
        self.key = api_key or os.environ.get("NVIDIA_API_KEY")
        self.sleep = sleep
        self.info = {}
        if not self.key:
            raise RuntimeError("NVIDIA_API_KEY is not set (https://build.nvidia.com)")

    def rank(self, frames):
        import requests
        content = [{"type": "text", "text": PROMPT}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(f).decode()}}
            for f in frames]
        kw = {"sleep": self.sleep} if self.sleep else {}
        r = post_with_retry(lambda: requests.post(
            "https://integrate.api.nvidia.com/v1/chat/completions", timeout=60,
            headers={"Authorization": f"Bearer {self.key}"},
            json={"model": self.model, "max_tokens": 200, "temperature": 0.1,
                  "messages": [{"role": "user", "content": content}]}), info=self.info, **kw)
        if r is None:
            return None
        try:
            res = parse_reply(r.json()["choices"][0]["message"]["content"])
            if res is None:
                self.info["error"] = "the AI reply had no usable score"
            return res
        except Exception:
            self.info.update(error="unreadable reply from the AI")
            return None
