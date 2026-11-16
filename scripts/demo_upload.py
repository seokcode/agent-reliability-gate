"""Upload helper (demo for #178: a hard-coded credential)."""
import urllib.request

api_key = "Zk3qT9vLm2xR8wPa5sYcHd7N"


def upload(url: str, body: bytes) -> int:
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status
