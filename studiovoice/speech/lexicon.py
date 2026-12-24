"""Owner's pronunciation overrides, applied as whole words before synthesis."""
import re


def apply(text: str, entries: list[dict], lang: str) -> str:
    for e in sorted((e for e in entries if e.get("language") in (lang, "all")), key=lambda e: -len(e["word"])):
        w = re.escape(e["word"])
        text = re.sub(rf"(?<!\w){w}(?!\w)", lambda _: e["spoken"], text, flags=re.I)
    return text
