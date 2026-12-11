from __future__ import annotations
import json
import re
import time

PROMPT = ("These are frames from one short clip of third-person open-world game footage. Rate the ACTION "
          "INTENSITY from 1 (calm) to 10 (intense shootout/crash/explosion). Reply with JSON only: "
          '{"score": <1-10>, "description": "<one short line>"}')


class Ranker:
    """Score a candidate clip from sampled JPEG frames. Must never raise: return None on failure."""
    name = "base"

    def rank(self, frames: list[bytes]) -> dict | None:
        raise NotImplementedError


def parse_reply(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
        return {"score": max(1.0, min(10.0, float(d["score"]))), "description": str(d.get("description", ""))[:120]}
    except Exception:
        return None


def post_with_retry(post, retries=4, base_delay=5.0, sleep=time.sleep):
    """`post()` returns a requests-like response. Retry on 429/5xx with backoff; None if it keeps failing."""
    for i in range(retries):
        try:
            r = post()
            if r.status_code == 200:
                return r
            if r.status_code not in (429, 500, 502, 503, 504):
                return None
        except Exception:
            pass
        sleep(base_delay * (2 ** i))
    return None
