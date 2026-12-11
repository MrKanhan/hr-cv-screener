"""Merge namespaced translation sources into the three runtime files.

Sources:  app/static/i18n/src/<namespace>.<lang>.json   (flat dot-keys, any number of namespaces)
Output :  app/static/i18n/{en,ar,ckb}.json              (sorted keys)

Usage:   python tools/build_i18n.py            (merge)
         python tools/build_i18n.py --check    (exit 1 when key sets differ between languages)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
I18N = ROOT / "app" / "static" / "i18n"
SRC = I18N / "src"
LANGS = ("en", "ar", "ckb")


def load(lang):
    merged = {}
    for f in sorted(SRC.glob(f"*.{lang}.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        dup = set(merged) & set(data)
        if dup:
            print(f"warning: {f.name} redefines {sorted(dup)[:5]}")
        merged.update(data)
    return merged


def main(check=False):
    data = {lang: load(lang) for lang in LANGS}
    keys = {lang: set(d) for lang, d in data.items()}
    ok = True
    for lang in ("ar", "ckb"):
        missing, extra = keys["en"] - keys[lang], keys[lang] - keys["en"]
        if missing or extra:
            ok = False
            print(f"[{lang}] missing {len(missing)} {sorted(missing)[:8]} | extra {len(extra)} {sorted(extra)[:8]}")
    if not check:
        for lang in LANGS:
            (I18N / f"{lang}.json").write_text(
                json.dumps(dict(sorted(data[lang].items())), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print({lang: len(d) for lang, d in data.items()})
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv))
