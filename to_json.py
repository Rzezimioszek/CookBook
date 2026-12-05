#!/usr/bin/env python3
"""
Generuje recipes.json na podstawie plików markdown w folderze `przepisy/`.

Struktura:
    przepisy/<Kategoria>/<Tytuł przepisu>.md

Każdy plik może (nie musi) zaczynać się od nagłówka z metadanymi:

    ---
    tytul: Żurek bez glutenu
    zdjecie: https://example.com/zurek.jpg
    tagi: [bez glutenu, zupa]
    porcje: 4                 # liczba lub zakres, np. 4-6
    ilosc: 12 sztuk           # gdy to nie porcje (opcjonalnie)
    czas: 60                  # minuty
    zrodlo: https://example.com/przepis
    ---

Brakujące pola są uzupełniane automatycznie:
- tytuł  -> z nazwy pliku,
- zdjęcie -> z pierwszego obrazka `![...](...)` w treści.

Wynik (recipes.json):
    [
      {
        "category": "Obiadowe",
        "recipes": [
          {
            "title": "Żurek bez glutenu",
            "path": "przepisy/Obiadowe/Żurek bez glutenu.md",
            "image": "https://...",
            "tags": ["bez glutenu"],
            "servings": "4",
            "amount": "12 sztuk",
            "time": 60,
            "source": "https://...",
            "search": "zurek bez glutenu kielbasa ..."   # do wyszukiwania po składnikach
          }
        ]
      }
    ]
"""
import json
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))

FRONTMATTER_RE = re.compile(r"^﻿?---\s*\n(.*?)\n---\s*(?:\n|$)", re.S)
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
PREPARATION_RE = re.compile(r"przygotowanie|wykonanie|instrukcja", re.I)


# --- Pomocnicze -------------------------------------------------------------

def normalize(text):
    """Małe litery, bez polskich znaków - do wyszukiwania i sortowania."""
    text = text.lower().replace("ł", "l")
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def strip_markdown(text):
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)        # obrazki
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)    # linki -> tekst
    text = re.sub(r"[*_`>#]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_value(raw):
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        return [parse_value(v) for v in raw[1:-1].split(",") if v.strip()]
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    return raw


def parse_frontmatter(text):
    """Prosty parser 'klucz: wartość' (bez zależności od PyYAML)."""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    meta = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            key, value = line.split(":", 1)
            meta[key.strip().lower()] = parse_value(value)
    return meta, text[match.end():]


def extract_ingredients_text(body):
    """Pozycje list z części przed sekcją 'Przygotowanie' (zwykle składniki)."""
    items = []
    for line in body.splitlines():
        heading = HEADING_RE.match(line)
        if heading and PREPARATION_RE.search(heading.group(1)):
            break
        item = LIST_ITEM_RE.match(line)
        if item:
            items.append(strip_markdown(item.group(1)))
    return " ".join(items)


def title_from_filename(filename):
    title = os.path.splitext(filename)[0].replace("_", " ").strip()
    return title[:1].upper() + title[1:]


def to_int(value):
    match = re.search(r"\d+", str(value or ""))
    return int(match.group()) if match else None


# --- Główna logika ----------------------------------------------------------

def build_recipe(file_path, filename):
    with open(file_path, encoding="utf-8") as f:
        text = f.read()
    meta, body = parse_frontmatter(text)

    title = meta.get("tytul") or meta.get("title") or title_from_filename(filename)
    image = meta.get("zdjecie") or meta.get("image")
    if not image:
        match = IMAGE_RE.search(body)
        image = match.group(1) if match else None
    if image and not re.match(r"^(https?:)?//|^/", image):
        # ścieżka względna do pliku .md (np. zdjecia/zurek.jpg) -> względna do katalogu aplikacji
        image = os.path.relpath(os.path.join(os.path.dirname(file_path), image), ROOT).replace("\\", "/")

    tags = meta.get("tagi") or meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]

    recipe = {
        "title": title,
        "path": os.path.relpath(file_path, ROOT).replace("\\", "/"),
        "image": image,
        "tags": tags,
        "servings": meta.get("porcje") or None,
        "amount": meta.get("ilosc") or None,
        "time": to_int(meta.get("czas")),
        "source": meta.get("zrodlo") or meta.get("source") or None,
        "search": re.sub(r"\s+", " ", normalize(f"{title} {' '.join(tags)} {extract_ingredients_text(body)}")).strip(),
    }
    # Nie zapisuj pustych pól - mniejszy plik
    return {k: v for k, v in recipe.items() if v not in (None, [], "")}


def generate_recipes_json(base_directory):
    if not os.path.isdir(base_directory):
        print(f"Folder '{base_directory}' nie istnieje!")
        return None

    data = []
    for category_dir in sorted(os.listdir(base_directory), key=normalize):
        category_path = os.path.join(base_directory, category_dir)
        if not os.path.isdir(category_path):
            continue

        recipes = [
            build_recipe(os.path.join(category_path, name), name)
            for name in os.listdir(category_path)
            if name.lower().endswith(".md")
        ]
        recipes.sort(key=lambda r: normalize(r["title"]))
        if recipes:
            data.append({"category": category_dir.replace("_", " "), "recipes": recipes})

    out_path = os.path.join(ROOT, "recipes.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")

    total = sum(len(c["recipes"]) for c in data)
    print(f"Zapisano {out_path}: {len(data)} kategorii, {total} przepisów.")
    return data


if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "przepisy")
    generate_recipes_json(base)
