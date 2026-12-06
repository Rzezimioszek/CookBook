#!/usr/bin/env python3
"""
Kontrola jakości przepisów w folderze `przepisy/`.

Sprawdza każdy plik .md tak, jak zobaczy go aplikacja, i zgłasza:

BŁĘDY (przepis działa źle albo wcale - akcja kończy się na czerwono):
- plik nie jest w UTF-8, jest pusty albo ma niedomknięty nagłówek `---`,
- nieznane pole w nagłówku (literówka, np. `tagii:`) albo zła wartość
  (`czas` nie jest liczbą minut, `porcje` nie jest liczbą/zakresem, zły adres URL),
- zdjęcie z folderu repozytorium, którego nie ma na dysku,
- zdjęcie przez `http://` (przeglądarka zablokuje je na stronie z https),
- dwa przepisy o tym samym tytule albo nazwie pliku różniącej się tylko wielkością liter/ogonkami,
- recipes.json nieaktualny względem plików.

OSTRZEŻENIA (warto poprawić):
- aplikacja nie znajdzie sekcji „Składniki” albo „Przygotowanie”
  (zobaczysz „Brak składników.” / „Brak opisu.”), składniki bez listy, bardzo krótki przepis,
- brak zdjęcia, zdjęcie na obcym serwerze (może zniknąć), duży plik zdjęcia,
- tagi różniące się tylko wielkością liter, znaki w nazwie pliku psujące linki,
- zdania w osobnych liniach bez pustej linii - Markdown skleja je w jeden akapit, czyli jeden krok
  (--napraw wstawia brakujące puste linie i usuwa niewidoczne znaki), całe przygotowanie jako jeden krok, bardzo długie kroki,
- pozostałości po kopiowaniu (HTML, puste linki, „undefined”, podwójne puste linie w listach),
- zdjęcia w folderach `zdjecia/`, których żaden przepis nie używa,
- (z --siec) niedziałające zdjęcia i linki do źródeł.

Użycie:
    python3 .github/scripts/kontrola_jakosci.py            # raport
    python3 .github/scripts/kontrola_jakosci.py --siec     # + sprawdzenie zdjęć i linków w sieci
    python3 .github/scripts/kontrola_jakosci.py --scisle   # ostrzeżenia też kończą się błędem
    python3 .github/scripts/kontrola_jakosci.py --napraw   # popraw automatycznie to, co bezpieczne
    python3 .github/scripts/kontrola_jakosci.py --plik "przepisy/Obiadowe/Żurek.md"   # uwagi dla jednego pliku

W GitHub Actions uwagi pojawiają się przy plikach (adnotacje) i w podsumowaniu uruchomienia.
"""
import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from to_json import FRONTMATTER_RE, build_recipe, generate_recipes_json, normalize, parse_frontmatter  # noqa: E402

RECIPES_DIR = os.path.join(ROOT, "przepisy")
KNOWN_FIELDS = {"tytul", "title", "zdjecie", "image", "tagi", "tags", "porcje", "ilosc", "czas", "zrodlo", "source"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
MAX_IMAGE_KB = 600
MIN_CHARS = 150

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
IMAGE_MD_RE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
IMAGE_HTML_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)", re.I)
LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(\s*([^)\s]*)")
URL_RE = re.compile(r"^https?://[^\s/$.?#][^\s]*$", re.I)
INGREDIENTS_RE = re.compile(r"składniki|skladniki", re.I)
PREPARATION_RE = re.compile(r"przygotowanie|wykonanie|instrukcja", re.I)
INVISIBLE_RE = re.compile("[\u200b\u200c\u200d\u2060\u00ad]")   # spacje zerowej szerokości, miękki dywiz
BAD_NAME_CHARS = re.compile(r"[#?%&+:;\"<>|\\*]")
HTML_LEFTOVER_RE = re.compile(r"<(?!br\s*/?>|img\b|!--)/?[a-z][a-z0-9]*[^>]*>|&nbsp;|&amp;|\bundefined\b|\bnull\b", re.I)


class Report:
    def __init__(self):
        self.items = []   # (poziom, plik, linia, komunikat)

    def error(self, path, msg, line=None):
        self.items.append(("błąd", path, line, msg))

    def warn(self, path, msg, line=None):
        self.items.append(("ostrzeżenie", path, line, msg))

    def count(self, level):
        return sum(1 for i in self.items if i[0] == level)


def rel(path):
    return os.path.relpath(path, ROOT).replace("\\", "/")


def is_remote(url):
    return bool(re.match(r"^(https?:)?//", url, re.I))


# --- Symulacja podziału z aplikacji (app.js: formatRecipeContent) -----------------

def split_sections(body):
    """Zwraca (składniki, przygotowanie) jako listy (nr linii, linia) - tak, jak podzieli je aplikacja."""
    section, prep_level, has_ingredients = 0, 0, False
    ingredients, preparation = [], []
    in_list = False
    for i, line in enumerate(body.splitlines()):
        heading = HEADING_RE.match(line)
        if heading:
            in_list = False
            level = len(heading.group(1))
            text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.group(2))
            # Jak w app.js: podnagłówek w przygotowaniu („## Krok 1: Przygotuj składniki”) nie wraca do składników.
            if INGREDIENTS_RE.search(text) and (section != 2 or level <= prep_level):
                section, has_ingredients = 1, True
            elif PREPARATION_RE.search(text) and section != 2:
                section, prep_level = 2, level
            (ingredients if section == 1 else preparation).append((i, line))
            continue
        is_item = bool(LIST_RE.match(line))
        if section == 0 and is_item and not has_ingredients and not in_list:
            section = 1   # pierwsza lista przed nagłówkami = składniki
        in_list = is_item or (in_list and line.startswith((" ", "\t")))
        (ingredients if section == 1 else preparation).append((i, line))
    return ingredients, preparation


def meaningful(lines):
    """Linie z treścią (bez nagłówków, obrazków i pustych)."""
    out = []
    for _, line in lines:
        s = line.strip()
        if not s or HEADING_RE.match(s) or IMAGE_MD_RE.fullmatch(s):
            continue
        out.append(s)
    return out


# --- Sprawdzenia pojedynczego pliku ------------------------------------------

def check_frontmatter(report, path, text, meta):
    stripped = text.lstrip("﻿")
    if stripped.startswith("---") and not FRONTMATTER_RE.match(text):
        report.error(path, "Nagłówek z metadanymi zaczyna się od `---`, ale nie jest domknięty drugim `---`.", 1)
        return
    if not meta:
        return
    for key in meta:
        if key not in KNOWN_FIELDS:
            report.error(path, f"Nieznane pole `{key}` w nagłówku (znane: tytul, zdjecie, tagi, porcje, ilosc, czas, zrodlo).", 1)

    czas = meta.get("czas")
    if czas not in (None, "") and not re.fullmatch(r"\d{1,4}", str(czas).strip()):
        report.error(path, f"`czas: {czas}` - podaj samą liczbę minut, np. `czas: 90`.", 1)
    elif czas not in (None, "") and not 1 <= int(czas) <= 72 * 60:
        report.warn(path, f"`czas: {czas}` minut wygląda podejrzanie.", 1)

    porcje = meta.get("porcje")
    if porcje not in (None, "") and not re.fullmatch(r"\d{1,3}(\s*[-–]\s*\d{1,3})?", str(porcje).strip()):
        report.error(path, f"`porcje: {porcje}` - podaj liczbę albo zakres, np. `4` lub `4-6`. Opis (np. „12 sztuk”) wpisz w `ilosc`.", 1)

    for key in ("zrodlo", "source"):
        value = meta.get(key)
        if value and not URL_RE.match(str(value)):
            report.error(path, f"`{key}: {value}` nie jest poprawnym adresem (https://…).", 1)

    tags = meta.get("tagi", meta.get("tags"))
    if tags is not None:
        if isinstance(tags, str):
            report.warn(path, "`tagi` zapisz jako listę w nawiasach, np. `tagi: [bez glutenu, zupa]`.", 1)
        elif any(not str(t).strip() for t in tags) or len(set(map(normalize, tags))) != len(tags):
            report.warn(path, "Puste albo powtórzone tagi.", 1)

    title = meta.get("tytul") or meta.get("title")
    if title is not None and not str(title).strip():
        report.error(path, "Pole `tytul` jest puste.", 1)


def check_images(report, path, body, meta, used_images, remote_images):
    """Zdjęcia: lokalne pliki, http://, obce serwery."""
    base = os.path.dirname(path)
    found = [(m.group(1), body[:m.start()].count("\n")) for r in (IMAGE_MD_RE, IMAGE_HTML_RE) for m in r.finditer(body)]
    meta_image = meta.get("zdjecie") or meta.get("image")
    if meta_image:
        found.insert(0, (str(meta_image), None))
    offset = body_offset(path)

    if not found:
        report.warn(rel(path), "Przepis nie ma zdjęcia - na liście pojawi się zdjęcie zastępcze.")
    for url, line in found:
        lineno = line + offset + 1 if line is not None else 1
        if url.lower().startswith("http://"):
            report.error(rel(path), f"Zdjęcie przez http:// zostanie zablokowane na stronie (https): {url}", lineno)
        if is_remote(url):
            remote_images[url].append((rel(path), lineno))
            continue
        if url.startswith("data:"):
            report.warn(rel(path), "Zdjęcie wklejone jako data: - mocno powiększa plik przepisu.", lineno)
            continue
        local = os.path.normpath(os.path.join(ROOT if url.startswith("/") else base, urllib.parse.unquote(url.lstrip("/"))))
        used_images.add(local)
        if not os.path.isfile(local):
            report.error(rel(path), f"Brak pliku zdjęcia: {url}", lineno)
        elif os.path.getsize(local) > MAX_IMAGE_KB * 1024:
            report.warn(rel(path), f"Zdjęcie {url} ma {os.path.getsize(local) // 1024} KB - zmniejsz (np. do 1200 px).", lineno)


_offsets = {}


def body_offset(path):
    return _offsets.get(path, 0)


def check_content(report, path, body):
    ingredients, preparation = split_sections(body)
    ing, prep = meaningful(ingredients), meaningful(preparation)
    p = rel(path)

    if not ing:
        report.warn(p, "Aplikacja nie znajdzie składników (brak nagłówka „Składniki” i listy przed przygotowaniem) - pokaże „Brak składników.”.")
    elif not any(LIST_RE.match(line) for line in ing):
        report.warn(p, "Sekcja składników nie ma listy (`- składnik`) - nie da się ich odhaczać ani dodać do zakupów.")
    if not prep:
        report.warn(p, "Aplikacja nie znajdzie przygotowania (brak nagłówka „Przygotowanie”/„Wykonanie”) - pokaże „Brak opisu.”.")

    if prep:
        check_steps(report, p, preparation, body_offset(path))

    plain = re.sub(r"\s+", " ", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)).strip()
    if len(plain) < MIN_CHARS:
        report.warn(p, f"Bardzo krótki przepis ({len(plain)} znaków) - czy czegoś nie brakuje?")

    offset = body_offset(path)
    lines = body.splitlines()
    for i, line in enumerate(lines):
        n = i + offset + 1
        for m in LINK_RE.finditer(line):
            text, url = m.group(1), m.group(2)
            if not url:
                report.warn(p, f"Pusty link „[{text}]()”.", n)
            elif url.lower().startswith("http://"):
                report.warn(p, f"Link przez http:// - jeśli strona działa na https, zmień adres: {url}", n)
        leftover = HTML_LEFTOVER_RE.search(line)
        if leftover:
            report.warn(p, f"Pozostałość po kopiowaniu: „{leftover.group(0)[:40]}”.", n)
        if "\t" in line and LIST_RE.match(line.replace("\t", "    ")) and not line.startswith("\t"):
            report.warn(p, "Tabulator w środku pozycji listy.", n)
        if re.match(r"^\s*[-*+]\s*$", line):
            report.warn(p, "Pusta pozycja listy.", n)
        if re.match(r"^#{1,6}[^\s#]", line):
            report.warn(p, "Brak spacji po `#` - to nie zostanie nagłówkiem.", n)
        if re.match(r"^\s*•", line):
            report.warn(p, "Punktor „•” zamiast `-` - to nie będzie lista.", n)

    invisible = [i for i, line in enumerate(lines) if INVISIBLE_RE.search(line)]
    if invisible:
        report.warn(p, f"Niewidoczne znaki (np. spacja zerowej szerokości) w {len(invisible)} liniach - psują "
                       "wyszukiwanie. Naprawa: --napraw.", invisible[0] + offset + 1)
    if "\r" in body:
        report.warn(p, "Końce linii w stylu Windows (CRLF).")


SENTENCE_END_RE = re.compile(r"[.!?:)…](?:\*\*|__|\*|_)?\s*$")
PLAIN_SKIP_RE = re.compile(r"^\s*(?:[|>`<]|!\[|```|~~~)")


def is_plain(line):
    """Zwykła linia tekstu (nie lista, nagłówek, tabela, cytat, kod, HTML, obrazek)."""
    s = line.strip()
    return bool(s) and not HEADING_RE.match(s) and not LIST_RE.match(line) and not PLAIN_SKIP_RE.match(line) \
        and not line.startswith(("    ", "\t"))


def merged_breaks(preparation):
    """Numery linii, po których brakuje pustej linii: kolejne zdania sklejone w jeden akapit/krok."""
    breaks, fence = [], False
    for (i, line), (j, nxt) in zip(preparation, preparation[1:]):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        if fence or j != i + 1:
            continue
        if is_plain(line) and is_plain(nxt) and SENTENCE_END_RE.search(line):
            breaks.append(i)
    return breaks


def prep_steps(preparation):
    """Kroki tak, jak zobaczy je widok „krok po kroku”: pozycje list i akapity - (nr linii, [linie])."""
    steps, block = [], None
    for i, line in preparation:
        s = line.strip()
        if not s or HEADING_RE.match(s) or IMAGE_MD_RE.fullmatch(s) or s.startswith(("|", "<", "```")):
            block = None   # tabele, HTML i kod nie są krokami do odhaczania
            continue
        if LIST_RE.match(line) or block is None:
            block = (i, [s])
            steps.append(block)
        else:
            block[1].append(s)   # dalsza linia tego samego akapitu / pozycji listy
    return steps


def check_steps(report, path, preparation, offset):
    steps = prep_steps(preparation)
    breaks = set(merged_breaks(preparation))
    if len(steps) == 1 and len(" ".join(steps[0][1])) > 300:
        report.warn(path, "Całe przygotowanie to jeden krok - podziel na akapity (pusta linia) albo listę `1.`, `2.`.",
                    steps[0][0] + offset + 1)
    for start, lines in steps:
        text = " ".join(lines)
        merged = sum(1 for k in range(start, start + len(lines)) if k in breaks)
        if merged:
            report.warn(path, f"{merged + 1} zdania w osobnych liniach bez pustej linii między nimi aplikacja "
                              f"pokaże jako jeden krok („{lines[0][:35]}…”). Naprawa: --napraw.", start + offset + 1)
        elif len(text) > 700:
            report.warn(path, f"Bardzo długi krok ({len(text)} znaków, „{lines[0][:35]}…”) - w widoku krok po kroku "
                              "lepiej czyta się krótsze.", start + offset + 1)


def fix_file(path):
    """Wstawia puste linie między sklejonymi zdaniami w przygotowaniu. Zwraca liczbę poprawek."""
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    _, body = parse_frontmatter(text)
    head = text[:len(text) - len(body)]
    newline = "\r\n" if "\r\n" in body else "\n"
    lines = body.split(newline)
    _, preparation = split_sections(body.replace("\r\n", "\n"))
    breaks = set(merged_breaks(preparation))
    invisible = len(INVISIBLE_RE.findall(body))
    if not breaks and not invisible:
        return 0
    lines = [INVISIBLE_RE.sub("", line) for line in lines]
    out = []
    for i, line in enumerate(lines):
        out.append(line)
        if i in breaks:
            out.append("")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(head + newline.join(out))
    return len(breaks) + invisible


def check_filename(report, path):
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    p = rel(path)
    if not name.endswith(".md"):
        report.warn(p, "Rozszerzenie pliku pisane wielkimi literami - użyj `.md`.")
    if stem != stem.strip() or "  " in stem:
        report.warn(p, "Nazwa pliku ma spacje na początku/końcu albo podwójne spacje.")
    if BAD_NAME_CHARS.search(stem):
        report.warn(p, f"Znaki {''.join(sorted(set(BAD_NAME_CHARS.findall(stem))))} w nazwie pliku mogą psuć linki.")


# --- Sprawdzenia całej kolekcji ------------------------------------------

def check_duplicates(report, recipes):
    by_title, by_name = defaultdict(list), defaultdict(list)
    for r in recipes:
        by_title[normalize(r["title"]).strip()].append(r["path"])
        by_name[normalize(os.path.basename(r["path"]))].append(r["path"])
    for paths in by_title.values():
        if len(paths) > 1:
            for path in paths:
                report.error(path, f"Ten sam tytuł co: {', '.join(x for x in paths if x != path)}.")
    for paths in by_name.values():
        if len(paths) > 1 and len({os.path.basename(x) for x in paths}) > 1:
            for path in paths:
                report.error(path, f"Nazwa pliku różni się tylko wielkością liter/ogonkami od: {', '.join(x for x in paths if x != path)}.")


def check_tags(report, recipes):
    variants = defaultdict(set)
    for r in recipes:
        for tag in r.get("tags", []):
            variants[normalize(tag)].add(tag)
    for forms in variants.values():
        if len(forms) > 1:
            users = [r["path"] for r in recipes if forms & set(r.get("tags", []))]
            report.warn(users[0], f"Ten sam tag zapisany różnie: {', '.join(sorted(forms))} (przepisy: {len(users)}). Ujednolić?")


def check_orphans(report, used_images):
    for dirpath, _, files in os.walk(RECIPES_DIR):
        for f in files:
            full = os.path.normpath(os.path.join(dirpath, f))
            if os.path.splitext(f)[1].lower() in IMAGE_EXT and full not in used_images:
                report.warn(rel(full), "Zdjęcie nieużywane przez żaden przepis - można usunąć.")
            elif not f.lower().endswith(".md") and os.path.splitext(f)[1].lower() not in IMAGE_EXT:
                report.warn(rel(full), "Nieoczekiwany plik w folderze przepisów.")


def check_index(report, recipes_on_disk):
    """recipes.json zgodny z plikami (w akcji generowany przed sprawdzeniem)."""
    path = os.path.join(ROOT, "recipes.json")
    try:
        with open(path, encoding="utf-8") as f:
            current = json.load(f)
    except (OSError, ValueError) as e:
        report.error("recipes.json", f"Nie da się odczytać: {e}")
        return
    indexed = {r["path"]: r for c in current for r in c["recipes"]}
    disk = {r["path"]: r for r in recipes_on_disk}
    missing, extra = disk.keys() - indexed.keys(), indexed.keys() - disk.keys()
    changed = [p for p in disk.keys() & indexed.keys() if disk[p] != indexed[p]]
    if missing or extra or changed:
        parts = []
        if missing:
            parts.append(f"brak {len(missing)}")
        if extra:
            parts.append(f"nieistniejące {len(extra)}")
        if changed:
            parts.append(f"nieaktualne {len(changed)}")
        report.error("recipes.json", f"Indeks niezgodny z plikami ({', '.join(parts)}) - uruchom `python to_json.py`.")


# --- Sieć (opcjonalnie) ---------------------------------------------------

def fetch_status(url):
    headers = {"User-Agent": "Mozilla/5.0 (CookBook link check)", "Accept": "*/*"}
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url if not url.startswith("//") else "https:" + url, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=15) as res:
                return res.status, res.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code in (403, 405, 501):
                continue   # część serwerów nie obsługuje HEAD
            return e.code, ""
        except Exception as e:  # noqa: BLE001 - timeout, DNS, SSL
            if method == "GET":
                return None, type(e).__name__
    return None, ""


def check_network(report, remote_images, sources):
    urls = list(remote_images) + [u for u in sources if u not in remote_images]
    print(f"Sprawdzanie {len(urls)} adresów w sieci…", file=sys.stderr)
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = dict(zip(urls, pool.map(fetch_status, urls)))
    for url, places in remote_images.items():
        status, ctype = results[url]
        if status is None or status >= 400:
            for path, line in places:
                report.warn(path, f"Zdjęcie nie działa ({status or ctype or 'brak odpowiedzi'}): {url}", line)
        elif ctype and not ctype.startswith("image/"):
            for path, line in places:
                report.warn(path, f"Adres zdjęcia zwraca {ctype.split(';')[0]}, a nie obrazek: {url}", line)
    for url, paths in sources.items():
        status, ctype = results[url]
        if status is None or status in (404, 410) or status >= 500:
            for path in paths:
                report.warn(path, f"Link do źródła nie działa ({status or ctype or 'brak odpowiedzi'}): {url}")


# --- Raport ---------------------------------------------------------------

def stats(recipes, with_source):
    n = len(recipes) or 1
    def pct(key):
        have = sum(1 for r in recipes if r.get(key) or (key == "source" and r["path"] in with_source))
        return f"{key_names[key]} {have}/{len(recipes)} ({round(100 * have / n)}%)"
    key_names = {"image": "zdjęcie", "time": "czas", "servings": "porcje", "tags": "tagi", "source": "źródło"}
    local = sum(1 for r in recipes if r.get("image") and not is_remote(r["image"]))
    return ("Metadane: " + ", ".join(pct(k) for k in key_names)
            + f". Zdjęcia w repozytorium: {local}/{sum(1 for r in recipes if r.get('image'))}.")


def print_report(report, total, network, statistics="", listing=False):
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    by_file = defaultdict(list)
    for level, path, line, msg in report.items:
        by_file[path].append((level, line, msg))
        if in_actions:
            kind = "error" if level == "błąd" else "warning"
            prop = path.replace("%", "%25").replace(",", "%2C").replace(":", "%3A")   # format adnotacji GitHuba
            loc = f"file={prop}" + (f",line={line}" if line else "")
            print(f"::{kind} {loc}::{msg.replace('%', '%25').replace(chr(10), '%0A')}")

    errors, warnings = report.count("błąd"), report.count("ostrzeżenie")
    lines = []
    for path in sorted(by_file, key=normalize):
        lines.append(f"\n{path}")
        for level, line, msg in sorted(by_file[path], key=lambda x: (x[0] != "błąd", x[1] or 0)):
            mark = "✖" if level == "błąd" else "⚠"
            lines.append(f"  {mark} {f'[l. {line}] ' if line else ''}{msg}")
    summary = (f"Sprawdzono {total} przepisów{' (z siecią)' if network else ''}: "
               f"{errors} błędów, {warnings} ostrzeżeń w {len(by_file)} plikach.")
    if listing or not in_actions:
        print("\n".join(lines))
    print(f"\n{summary}\n{statistics}")

    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(f"## Kontrola jakości przepisów\n\n{summary}\n\n{statistics}\n\n")
            if report.items:
                f.write("| | Plik | Linia | Uwaga |\n|---|---|---|---|\n")
                for level, path, line, msg in sorted(report.items, key=lambda x: (x[0] != "błąd", normalize(x[1]))):
                    f.write(f"| {'❌' if level == 'błąd' else '⚠️'} | `{path}` | {line or ''} | {msg.replace('|', '/')} |\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--siec", action="store_true", help="sprawdź też zdjęcia i linki do źródeł w sieci")
    parser.add_argument("--scisle", action="store_true", help="ostrzeżenia też kończą się błędem")
    parser.add_argument("--napraw", action="store_true",
                        help="popraw automatycznie to, co bezpieczne (puste linie między sklejonymi krokami)")
    parser.add_argument("--plik", help="pokaż uwagi tylko dla tego pliku (np. świeżo zaimportowanego przepisu)")
    args = parser.parse_args()

    report = Report()
    recipes, used_images = [], set()
    remote_images, sources = defaultdict(list), defaultdict(list)
    with_source = set()

    files = sorted(
        os.path.join(d, f) for d, _, fs in os.walk(RECIPES_DIR) for f in fs if f.lower().endswith(".md"))
    if args.napraw:
        fixed = {rel(path): n for path in files if (n := fix_file(path))}
        for path, n in fixed.items():
            print(f"Naprawiono {path}: {n} poprawek")
        print(f"Naprawiono {len(fixed)} plików.\n")
        if fixed:
            generate_recipes_json(RECIPES_DIR)   # poprawki zmieniają tekst do wyszukiwania
    for path in files:
        p = rel(path)
        check_filename(report, path)
        if os.path.dirname(os.path.dirname(path)) != RECIPES_DIR:
            report.error(p, "Przepis musi leżeć bezpośrednio w folderze kategorii: przepisy/<Kategoria>/<Tytuł>.md - aplikacja go nie zobaczy.")
            continue
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError:
            report.error(p, "Plik nie jest zapisany w UTF-8 - polskie znaki będą zepsute.")
            continue
        if not text.strip():
            report.error(p, "Pusty plik.")
            continue

        meta, body = parse_frontmatter(text)
        _offsets[path] = text[:len(text) - len(body)].count("\n")
        check_frontmatter(report, p, text, meta)
        check_images(report, path, body, meta, used_images, remote_images)
        check_content(report, path, body)

        recipe = build_recipe(path, os.path.basename(path))
        recipes.append(recipe)
        # Źródło: pole `zrodlo` albo link w nagłówku / akapicie „[Źródło](…)” (tak jak w app.js)
        source = recipe.get("source") or next(
            (m.group(1) for m in re.finditer(r"^(?:#{1,6} .*?|\[[^\]]*(?:źródło|zrodlo|przepis|link|source)[^\]]*\])\((https?://[^)\s]+)\)", body, re.M | re.I)), None)
        if source:
            sources[source].append(p)
            with_source.add(recipe["path"])

    check_duplicates(report, recipes)
    check_tags(report, recipes)
    check_orphans(report, used_images)
    check_index(report, recipes)
    if args.siec:
        check_network(report, remote_images, sources)

    if args.plik:
        wanted = args.plik.replace("\\", "/")
        report.items = [i for i in report.items if i[1] == wanted]
    print_report(report, len(files), args.siec, stats(recipes, with_source), listing=bool(args.plik))
    failed = report.count("błąd") or (args.scisle and report.count("ostrzeżenie"))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
