"""XDG location and preferences. Credentials never enter the JSON file."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

DEFAULTS = dict(endpoint="https://api.openai.com/v1", enabled=False,
                translation="gpt-4.1-mini", verify=True, verification="",
                analysis="gpt-4.1-mini", vision="gpt-4.1-mini",
                context=32768, output_tokens=16384, prefetch=2, concurrency=2,
                input_price=0., output_price=0.,
                limit=0., size=19, serif="DejaVu Serif", sans="DejaVu Sans", family="Serif",
                spacing=1.4, margin=56, measure=40, theme="System", length=1000, alignment="Paragraphs",
                mode="Literary", visible=True, ocr="eng")


def xdg(kind, fallback):
    path = Path(os.environ.get("XDG_" + kind + "_HOME", ""))
    root = (path if path.is_absolute() else Path.home()/fallback) / "simpletranslate"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def config_path():
    return xdg("CONFIG", ".config")/"settings.json"


def load():
    try:
        data = json.loads(config_path().read_text())
        if not isinstance(data, dict):
            return DEFAULTS.copy()
        cfg = {k: data[k] if k in data and type(data[k]) is type(v) else v
               for k, v in DEFAULTS.items()}
        if "output_tokens" not in data:
            # Only lift the old default on native GPT-5. Local servers can have
            # very small context windows. Preserve explicit limits and opt-outs.
            if (cfg["context"] == 8192 and cfg["translation"].startswith("gpt-5")
                    and urlsplit(cfg["endpoint"]).hostname == "api.openai.com"):
                cfg["context"] = DEFAULTS["context"]
            if cfg["prefetch"] == 3:
                cfg["prefetch"] = DEFAULTS["prefetch"]
        validate(cfg)
        return cfg
    except (ValueError, TypeError, OSError):
        return DEFAULTS.copy()


def validate(cfg):
    if (not 1 <= cfg["concurrency"] <= 8 or not 0 <= cfg["prefetch"] <= 24
            or not 256 <= cfg["output_tokens"] <= 128000
            or cfg["family"] not in ("Serif", "Sans") or cfg["length"] < 1
            or cfg["mode"] not in ("Literal", "Literary", "Interlinear", "Grammatical")):
        raise ValueError("Invalid reading or request settings.")
    url = urlsplit(cfg["endpoint"])
    if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
            or url.query or url.fragment or any(c.isspace() for c in cfg["endpoint"])):
        raise ValueError("Enter an HTTP(S) base URL without credentials, query or fragment.")
    if any(not cfg[k].strip() for k in ("translation", "analysis", "vision")):
        raise ValueError("Translation, analysis and vision model names are required.")
    if cfg["limit"] and not (cfg["input_price"] and cfg["output_price"]):
        raise ValueError("Set both prices to enable the estimated spending limit.")


def save(cfg):
    validate(cfg)
    path = config_path()
    temp = path.with_suffix(".new")
    temp.write_text(json.dumps({k: cfg[k] for k in DEFAULTS}, indent=2))
    temp.replace(path)


def keyring(endpoint, value=None):
    import gi
    gi.require_version("Secret", "1")
    from gi.repository import Secret
    schema = Secret.Schema.new("org.simplesuite.Simpletranslate", Secret.SchemaFlags.NONE,
                               {"endpoint": Secret.SchemaAttributeType.STRING})
    attrs = {"endpoint": endpoint}
    if value is None:
        return Secret.password_lookup_sync(schema, attrs, None) or ""
    if value:
        if not Secret.password_store_sync(schema, attrs, Secret.COLLECTION_DEFAULT,
                                          "SimpleTranslate • " + endpoint, value, None):
            raise RuntimeError("Keyring declined to save the key.")
    else:
        Secret.password_clear_sync(schema, attrs, None)
