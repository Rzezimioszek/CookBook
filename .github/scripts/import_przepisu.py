#!/usr/bin/env python3
"""
Tworzy plik przepisu .md na podstawie zgłoszenia (issue) z formularza „Nowy przepis”.

Wejście (zmienne środowiskowe):
    ISSUE_BODY  - treść zgłoszenia wygenerowana przez formularz GitHuba

Gdy podano link, skrypt pobiera stronę i odczytuje dane przepisu ze znacznika
schema.org/Recipe (JSON-LD), który ma większość serwisów kulinarnych.
Gdy podano treść, zapisuje ją jako przepis.

Wyjście: zapisany plik w przepisy/<Kategoria>/<Tytuł>.md oraz wartości `path` i `title`
w $GITHUB_OUTPUT. Przy błędzie kończy się kodem 1 i opisem w `error`.

Użycie lokalne (test):
    ISSUE_BODY="$(cat issue.md)" python3 .github/scripts/import_przepisu.py
"""
import html
import json
from html.parser import HTMLParser
import os
import re
import sys
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RECIPES_DIR = os.path.join(ROOT, "przepisy")
NO_RESPONSE = "_No response_"


class ImportError_(Exception):
    pass


# --- Formularz zgłoszenia ----------------------------------------------------

FIELD_LABELS = {
    "link": "Link",
    "kategoria": "Kategoria",
    "tytul": "Tytuł (opcjonalnie)",
    "tagi": "Tagi (opcjonalnie)",
    "tekst": "Treść przepisu (gdy nie ma linku albo strona nie jest obsługiwana)",
}


def parse_issue_body(body):
    """Formularz GitHuba zapisuje pola jako '### Etykieta\\n\\nwartość'."""
    sections = {}
    for match in re.finditer(r"^### (.+?)\s*\n(.*?)(?=^### |\Z)", body, re.S | re.M):
        value = match.group(2).strip()
        sections[match.group(1).strip()] = "" if value == NO_RESPONSE else value
    return {key: sections.get(label, "") for key, label in FIELD_LABELS.items()}


# --- Pobieranie i JSON-LD ----------------------------------------------------

def fetch(url):
    if not re.match(r"^https?://", url):
        raise ImportError_(f"Nieprawidłowy link: {url}")
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; CookBookImporter/1.0)",
        "Accept-Language": "pl,en;q=0.8",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def iter_json_ld(page):
    for raw in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            yield json.loads(raw.strip())
        except json.JSONDecodeError:
            continue


def find_recipe(node):
    if isinstance(node, list):
        for item in node:
            found = find_recipe(item)
            if found:
                return found
    elif isinstance(node, dict):
        types = node.get("@type")
        types = types if isinstance(types, list) else [types]
        if "Recipe" in types:
            return node
        for key in ("@graph", "mainEntity", "itemListElement"):
            if key in node:
                found = find_recipe(node[key])
                if found:
                    return found
    return None


def clean(text):
    text = html.unescape(str(text or ""))
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"[ \t ]+", " ", text).strip()


def first_image(value):
    if isinstance(value, list):
        return first_image(value[0]) if value else None
    if isinstance(value, dict):
        return value.get("url") or value.get("contentUrl")
    return value or None


def iso_minutes(value):
    """PT1H30M -> 90"""
    match = re.match(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?", str(value or ""))
    if not match or not any(match.groups()):
        return None
    hours, minutes = (int(g or 0) for g in match.groups())
    return hours * 60 + minutes or None


def servings(value):
    if isinstance(value, list):
        value = next((v for v in value if re.search(r"\d", str(v))), value[0] if value else "")
    text = str(value or "").strip()
    match = re.search(r"\d+", text)
    if not match:
        return None
    # "około 1200 gramów" to nie porcje - akceptuj tylko liczby lub "4 porcje / osoby / sztuki"
    if text.isdigit() or re.search(r"porcj|osob|osób|sztuk|szt\b|serving|people", text, re.I):
        return match.group()
    return None


def instructions_markdown(value):
    """recipeInstructions: tekst, lista HowToStep lub HowToSection."""
    out = []

    def walk(node):
        if isinstance(node, str):
            for line in clean(node).split("\n"):
                line = line.strip()
                if line.startswith("#"):
                    out.append(f"\n{line}")
                elif line:
                    out.append(f"1. {line}")
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if node.get("@type") == "HowToSection":
                if node.get("name"):
                    out.append(f"\n## {clean(node['name'])}")
                walk(node.get("itemListElement", []))
            else:
                walk(node.get("text") or node.get("name") or "")

    walk(value)
    return "\n".join(out).strip()


class MicrodataParser(HTMLParser):
    """
    Odczytuje dane przepisu zapisane jako mikrodane (itemscope/itemprop),
    których używają m.in. aniagotuje.pl i kwestiasmaku.com.
    Zbiera tylko właściwości należące bezpośrednio do elementu typu Recipe.
    """
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    BLOCK = {"p", "div", "li", "ul", "ol", "section", "article", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
    HEADINGS = {"h2", "h3", "h4", "h5", "h6"}
    LIST_PROPS = {"recipeIngredient", "ingredients", "recipeInstructions"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []          # [(tag, is_scope, scope_type)]
        self.captures = []       # [[prop, stack_depth, parts]]
        self.recipe = None
        self.skip = 0            # wewnątrz <script>/<style>

    def _scope_type(self):
        for _, is_scope, scope_type in reversed(self.stack):
            if is_scope:
                return scope_type
        return None

    def _store(self, prop, value):
        value = value.strip() if isinstance(value, str) else value
        if not value or self.recipe is None:
            return
        if prop in self.LIST_PROPS:
            self.recipe.setdefault(prop, []).append(value)
        else:
            self.recipe.setdefault(prop, value)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        if tag in self.BLOCK or tag == "br":
            for c in self.captures:
                c[2].append("\n## " if tag in self.HEADINGS else "\n")

        is_scope = "itemscope" in a
        item_type = (a.get("itemtype") or "").rstrip("/").rsplit("/", 1)[-1] if is_scope else None
        prop = a.get("itemprop")

        if is_scope and item_type == "Recipe" and self.recipe is None:
            self.recipe = {}
        elif prop and not is_scope and self._scope_type() == "Recipe":
            prop = prop.split()[0]
            if tag == "meta":
                self._store(prop, a.get("content", ""))
            elif tag in ("link", "a") and a.get("href") and prop != "recipeInstructions":
                self._store(prop, a["href"])
            elif tag in ("img", "source"):
                self._store(prop, a.get("src") or a.get("data-src") or "")
            elif tag == "time" and a.get("datetime"):
                self._store(prop, a["datetime"])
            elif tag not in self.VOID:
                self.captures.append([prop, len(self.stack), []])

        if tag not in self.VOID:
            self.stack.append((tag, is_scope, item_type))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        if tag in self.VOID or not any(t == tag for t, _, _ in self.stack):
            return
        while self.stack:
            open_tag, _, _ = self.stack.pop()
            depth = len(self.stack)
            while self.captures and self.captures[-1][1] >= depth:
                prop, _, parts = self.captures.pop()
                text = "".join(parts)
                self._store(prop, text if prop == "recipeInstructions" else " ".join(text.split()))
            if open_tag == tag:
                break
        if tag in self.BLOCK:
            for c in self.captures:
                c[2].append("\n")

    def handle_data(self, data):
        if not self.skip:
            for c in self.captures:
                c[2].append(data)


class BlockParser(HTMLParser):
    """Zamienia stronę na listę bloków (nagłówek / punkt listy / akapit) i zbiera meta og:*."""
    KINDS = {"h1": "h", "h2": "h", "h3": "h", "h4": "h", "h5": "h", "h6": "h", "li": "li", "p": "p"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.meta = {}
        self.current = None   # [kind, parts]
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "noscript", "nav", "footer"):
            self.skip += 1
        elif tag == "meta" and a.get("content"):
            key = a.get("property") or a.get("name")
            if key:
                self.meta.setdefault(key.lower(), a["content"])
        elif tag in self.KINDS and not self.skip:
            self._flush()
            self.current = [self.KINDS[tag], []]
        elif tag == "br" and self.current:
            self.current[1].append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "nav", "footer"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.KINDS:
            self._flush()

    def handle_data(self, data):
        if self.current and not self.skip:
            self.current[1].append(data)

    def _flush(self):
        if self.current:
            text = " ".join("".join(self.current[1]).split())
            if text:
                self.blocks.append((self.current[0], text))
        self.current = None


INGREDIENTS_HEADING = re.compile(r"^składniki\b", re.I)
STEPS_HEADING = re.compile(r"^(sposób )?(przygotowani|wykonani)", re.I)


def heading_recipe(page):
    """Szuka nagłówka „Składniki” i listy pod nim oraz nagłówka „Przygotowanie” i kroków pod nim."""
    parser = BlockParser()
    parser.feed(page)
    parser.close()
    blocks, meta = parser.blocks, parser.meta

    def section(start_re, kinds):
        for i, (kind, text) in enumerate(blocks):
            if kind == "h" and start_re.search(text):
                items = []
                for kind2, text2 in blocks[i + 1:]:
                    if kind2 == "h":
                        if items:
                            break
                        continue
                    if kind2 in kinds:
                        items.append(text2)
                if items:
                    return items
        return []

    h1 = next((t for k, t in blocks if k == "h"), "")
    return {
        "name": meta.get("og:title") or h1,
        "image": meta.get("og:image"),
        "description": meta.get("og:description") or meta.get("description"),
        "recipeIngredient": section(INGREDIENTS_HEADING, {"li"}),
        "recipeInstructions": section(STEPS_HEADING, {"li", "p"}),
    }


def tidy_instruction_blob(text, ingredients):
    """
    Gdy instrukcje to cały artykuł (mikrodane na aniagotuje.pl), odetnij wszystko do listy
    składników włącznie i pomiń krótkie śmieci typu „Kopiuj”, „Ukryj zdjęcia”.
    """
    lines = text.split("\n")
    known = {" ".join(i.split()).lower() for i in ingredients}
    last = max((n for n, l in enumerate(lines) if l.strip().lower() in known or l.strip().lower().rstrip(":") == "składniki"),
               default=-1)
    kept = []
    for line in lines[last + 1:]:
        line = line.strip()
        if line.startswith("##") or len(line) >= 30:
            kept.append(line)
    return "\n".join(kept)


def microdata_recipe(page):
    parser = MicrodataParser()
    parser.feed(page)
    parser.close()
    recipe = parser.recipe or {}
    if "recipeInstructions" in recipe:
        text = "\n".join(recipe["recipeInstructions"])
        lines = [" ".join(l.split()) for l in text.split("\n")]
        recipe["recipeInstructions"] = tidy_instruction_blob(
            "\n".join(l for l in lines if l and l != "##"),
            recipe.get("recipeIngredient") or recipe.get("ingredients") or [])
    return recipe if (recipe.get("recipeIngredient") or recipe.get("ingredients")
                      or recipe.get("recipeInstructions")) else None


def recipe_from_url(url):
    page = fetch(url)
    recipe = None
    for data in iter_json_ld(page):
        recipe = find_recipe(data)
        if recipe:
            break
    if not recipe:
        recipe = microdata_recipe(page)
    if not recipe:
        fallback = heading_recipe(page)
        if fallback["recipeIngredient"] and fallback["recipeInstructions"]:
            recipe = fallback
    if not recipe:
        raise ImportError_(
            "Na tej stronie nie znaleziono danych przepisu (schema.org/Recipe). "
            "Wklej treść przepisu w polu „Treść przepisu” i utwórz zgłoszenie ponownie."
        )

    ingredients = [clean(i) for i in recipe.get("recipeIngredient") or recipe.get("ingredients") or []]
    steps = instructions_markdown(recipe.get("recipeInstructions"))
    if not ingredients and not steps:
        raise ImportError_("Strona ma dane przepisu, ale bez składników i kroków.")

    body = []
    description = clean(recipe.get("description")).split("\n")[0]
    if len(description) > 400:
        description = description[:400].rsplit(" ", 1)[0] + "…"
    if description:
        body += [description, ""]
    body.append("# Składniki")
    body += [f"- {i}" for i in ingredients if i]
    body += ["", "# Przygotowanie", steps or "_Brak opisu na stronie źródłowej._"]

    return {
        "title": clean(recipe.get("name")),
        "image": first_image(recipe.get("image")),
        "servings": servings(recipe.get("recipeYield")),
        "time": iso_minutes(recipe.get("totalTime")) or iso_minutes(recipe.get("cookTime")),
        "body": "\n".join(body),
    }


# --- Zapis pliku -------------------------------------------------------------

def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|#%\n\r\t]', " ", name)
    return re.sub(r"\s+", " ", name).strip().strip(".")[:120]


def resolve_category(name):
    """Dopasowuje do istniejącego folderu bez względu na wielkość liter."""
    name = safe_name(name) or "Inne"
    if os.path.isdir(RECIPES_DIR):
        for existing in os.listdir(RECIPES_DIR):
            if existing.lower() == name.lower():
                return existing
    return name[:1].upper() + name[1:]


def unique_path(directory, title):
    path = os.path.join(directory, f"{title}.md")
    n = 2
    while os.path.exists(path):
        path = os.path.join(directory, f"{title} ({n}).md")
        n += 1
    return path


def build_file(recipe, tags, source):
    front = ["---", f"tytul: {recipe['title']}"]
    if recipe.get("image"):
        front.append(f"zdjecie: {recipe['image']}")
    if tags:
        front.append(f"tagi: [{', '.join(tags)}]")
    if recipe.get("servings"):
        front.append(f"porcje: {recipe['servings']}")
    if recipe.get("time"):
        front.append(f"czas: {recipe['time']}")
    if source:
        front.append(f"zrodlo: {source}")
    front += ["---", ""]

    body = []
    if recipe.get("image"):
        body += [f"![{recipe['title']}]({recipe['image']})", ""]
    body.append(recipe["body"].strip())
    return "\n".join(front) + "\n".join(body) + "\n"


def run(issue_body):
    fields = parse_issue_body(issue_body)
    link, text = fields["link"].strip(), fields["tekst"].strip()

    if link and not text:
        recipe = recipe_from_url(link)
    elif text:
        recipe = {"title": "", "body": text}
        if link:   # link + treść: treść wygrywa, ale spróbuj dobrać zdjęcie i tytuł ze strony
            try:
                scraped = recipe_from_url(link)
                recipe.update({k: v for k, v in scraped.items() if k != "body" and v})
            except Exception as err:  # noqa: BLE001 - dane ze strony są tylko dodatkiem
                print(f"Nie udało się pobrać danych ze strony: {err}")
    else:
        raise ImportError_("Podaj link albo treść przepisu.")

    title = safe_name(fields["tytul"] or recipe.get("title") or "")
    if not title:
        raise ImportError_("Nie udało się ustalić tytułu – wpisz go w polu „Tytuł”.")
    recipe["title"] = title

    tags = [t.strip() for t in fields["tagi"].split(",") if t.strip()]
    category = resolve_category(fields["kategoria"])
    directory = os.path.join(RECIPES_DIR, category)
    os.makedirs(directory, exist_ok=True)
    path = unique_path(directory, title)

    with open(path, "w", encoding="utf-8") as f:
        f.write(build_file(recipe, tags, link or None))

    return os.path.relpath(path, ROOT).replace("\\", "/"), title


def set_output(**values):
    out = os.environ.get("GITHUB_OUTPUT")
    if not out:
        return
    with open(out, "a", encoding="utf-8") as f:
        for key, value in values.items():
            f.write(f"{key}<<__EOF__\n{value}\n__EOF__\n")


if __name__ == "__main__":
    try:
        rel_path, recipe_title = run(os.environ.get("ISSUE_BODY", ""))
    except Exception as err:  # noqa: BLE001 - komunikat trafia do komentarza w zgłoszeniu
        print(f"Błąd: {err}", file=sys.stderr)
        set_output(error=str(err))
        sys.exit(1)
    print(f"Zapisano {rel_path}")
    set_output(path=rel_path, title=recipe_title)
