#!/usr/bin/env python3
"""
Uzupełnia brakujące metadane (frontmatter) w plikach przepisów na podstawie ich treści.

Co wykrywa:
- czas   - z linii typu „Czas przygotowania: ok. 20 minut + 1,5 godziny duszenia”
           (sumuje części, z zakresów bierze dolną wartość, pomija nawiasy),
- porcje - z „Ilość: 4 porcje”, „2 PORCJE”, „Składniki (… dla 3 osób)”,
- ilosc  - gdy „Ilość:” to nie porcje, np. „12 sztuk”, „Obiad na 2 dni”,
- tagi   - z tytułu (np. „bez glutenu”, „dla niemowlaka”, „TM21”, „Zupa …”)
           oraz z opcjonalnej listy --tag.

Nigdy nie nadpisuje pól, które już są w pliku – tylko dopisuje brakujące.
Treść przepisu zostaje bez zmian.

Użycie:
    python3 .github/scripts/uzupelnij_metadane.py            # podgląd zmian
    python3 .github/scripts/uzupelnij_metadane.py --zapisz   # zapis do plików
    python3 .github/scripts/uzupelnij_metadane.py --zapisz --tag "bez glutenu" "przepisy/Inne/Ketchup.md"
"""
import argparse
import glob
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from to_json import parse_frontmatter  # noqa: E402  - ten sam parser co generator indeksu

FIELD_ORDER = ["tytul", "zdjecie", "tagi", "porcje", "ilosc", "czas", "zrodlo"]

TITLE_TAGS = [
    (r"bez ?glutenu|bez ?glutenow", "bez glutenu"),
    (r"bez mleka|bez laktozy|bezmleczn", "bez mleka"),
    (r"niemowla|dla dzieci|blw", "dla dzieci"),
    (r"\bTM ?\d+\b|thermomix", "Thermomix"),
    (r"^(zupa|barszcz|żurek|rosół|krem z)", "zupa"),
]

TIME_LINE = re.compile(r"^[\s*_>-]*czas (przygotowania|pieczenia|gotowania|duszenia|całkowity)[*_\s]*:[*_\s]*(.+)$",
                       re.I | re.M)
AMOUNT_LINE = re.compile(r"^[\s*_>-]*ilość( porcji)?[*_\s]*:[*_\s]*(.+)$", re.I | re.M)
NUM = r"\d+(?:[.,]\d+)?"
RANGE = rf"({NUM})(?:\s*[-–]\s*({NUM}))?"


def to_float(text):
    return float(text.replace(",", "."))


def parse_minutes(text):
    """„ok. 20 minut pracy + 8–12h (zaczyn) + ok. 3,5h” -> 710"""
    text = re.sub(r"\([^)]*\)", "", text)
    total = 0
    for part in text.split("+"):
        match = re.search(rf"{RANGE}\s*(minut\w*|min\b|godzin\w*|godz\w*|h\b)", part, re.I)
        if not match:
            continue
        value = to_float(match.group(1))
        total += value * 60 if match.group(3).lower().startswith(("g", "h")) else value
    return int(round(total)) or None


def number_range(match):
    low, high = match.group(1), match.group(2)
    return f"{low}-{high}" if high else low


def detect_amount(body):
    """Zwraca (porcje, ilosc)."""
    match = AMOUNT_LINE.search(body)
    if match:
        text = re.sub(r"[*_]+", "", match.group(2)).strip().rstrip(".")
        portions = re.search(rf"{RANGE}\s*(porcj|osób|osoby)", text, re.I)
        if portions:
            return number_range(portions), None
        return None, re.sub(r"\s*\([^)]*\)", "", text)[:60]
    match = re.search(rf"{RANGE}\s*porcj", body[:400], re.I)
    if match:
        return number_range(match), None
    match = re.search(r"^#+\s*składniki\s*\(([^)]+)\)", body, re.I | re.M)   # „# Składniki (na 2 dni dla 3 osób)”
    if match:
        return None, match.group(1).strip()
    return None, None


def detect(path, body, meta):
    found = {}
    times = [parse_minutes(m.group(2)) for m in TIME_LINE.finditer(body)]
    times = [t for t in times if t]
    if times:
        found["czas"] = str(sum(times))

    portions, amount = detect_amount(body)
    if portions:
        found["porcje"] = portions
    elif amount:
        found["ilosc"] = amount

    title = meta.get("tytul") or os.path.splitext(os.path.basename(path))[0]
    found["tagi"] = [tag for pattern, tag in TITLE_TAGS if re.search(pattern, title, re.I)]
    return found


def format_value(value):
    return f"[{', '.join(value)}]" if isinstance(value, list) else str(value)


def build_frontmatter(meta):
    keys = [k for k in FIELD_ORDER if k in meta] + [k for k in meta if k not in FIELD_ORDER]
    lines = [f"{k}: {format_value(meta[k])}" for k in keys if meta[k] not in (None, "", [])]
    return "---\n" + "\n".join(lines) + "\n---\n" if lines else ""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--zapisz", action="store_true", help="zapisz zmiany (domyślnie tylko podgląd)")
    parser.add_argument("--tag", nargs="+", action="append", metavar=("TAG", "PLIK"), default=[],
                        help="dodaj TAG do wskazanych plików (można powtarzać)")
    args = parser.parse_args()

    extra_tags = {}
    for tag, *files in args.tag:
        for f in files:
            extra_tags.setdefault(os.path.normpath(os.path.join(ROOT, f)), []).append(tag)

    changed = 0
    for path in sorted(glob.glob(os.path.join(ROOT, "przepisy", "*", "*.md"))):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        meta, body = parse_frontmatter(text)
        found = detect(path, body, meta)
        found["tagi"] += extra_tags.pop(os.path.normpath(path), [])

        updated = dict(meta)
        for key, value in found.items():
            if key == "tagi":
                current = meta.get("tagi") or []
                current = [current] if isinstance(current, str) else current
                merged = current + [t for t in value if t not in current]
                if merged != current:
                    updated["tagi"] = merged
            elif value and not meta.get(key):
                if key == "ilosc" and meta.get("porcje"):
                    continue
                updated[key] = value

        if updated == meta:
            continue
        changed += 1
        diff = {k: v for k, v in updated.items() if meta.get(k) != v}
        print(f"{os.path.relpath(path, ROOT)}: " + "; ".join(f"{k}={format_value(v)}" for k, v in diff.items()))
        if args.zapisz:
            with open(path, "w", encoding="utf-8") as f:
                f.write(build_frontmatter(updated) + body)

    for path in extra_tags:
        print(f"UWAGA: nie znaleziono pliku {os.path.relpath(path, ROOT)}", file=sys.stderr)

    action = "Zaktualizowano" if args.zapisz else "Do zmiany (podgląd, użyj --zapisz)"
    print(f"\n{action}: {changed} plików.")


if __name__ == "__main__":
    main()
