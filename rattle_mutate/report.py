"""Portable reports with embedded styles, a single script, and inert JSON."""
from base64 import b64encode
from hashlib import sha256
from importlib.resources import files
import json


def _hash(text: str) -> str:
    return b64encode(sha256(text.encode("utf-8")).digest()).decode("ascii")


def render(report: dict) -> str:
    assets = files("rattle_mutate").joinpath("assets")
    css, script, html = [
        assets.joinpath("report." + extension).read_text(encoding="utf-8")
        for extension in ("css", "js", "html")
    ]
    data = json.dumps(report, ensure_ascii=True, separators=(",", ":"))
    data = data.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return (html.replace("{{CSS_HASH}}", _hash(css))
            .replace("{{JS_HASH}}", _hash(script))
            .replace("{{CSS}}", css)
            .replace("{{JS}}", script)
            .replace("{{DATA}}", data))
