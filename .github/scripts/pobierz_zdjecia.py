#!/usr/bin/env python3
"""
Pobiera zdjęcia przepisów z zewnętrznych hostingów do repozytorium.

Zdjęcie z `przepisy/<Kategoria>/<Tytuł>.md` trafia do
`przepisy/<Kategoria>/zdjecia/<tytul-bez-polskich-znakow>.jpg`, a link w pliku
(w treści i w polu `zdjecie:`) jest zamieniany na ścieżkę względną `zdjecia/....jpg`
- działa to zarówno w aplikacji, jak i w podglądzie pliku na GitHubie.

Domyślnie pobiera tylko z hostingów, na które wrzucasz własne zdjęcia (HOSTS).
Zdjęcia z serwisów kulinarnych (np. aniagotuje.pl) zostają linkami - to cudze zdjęcia,
a repozytorium jest publiczne.

Jeśli jest zainstalowany Pillow, zdjęcia są zmniejszane (max 1200 px) i zapisywane
jako JPEG (~100-250 KB). Bez Pillow zapisywany jest oryginalny plik.

Zdjęcia, których nie udało się pobrać, zostają linkami - kolejne uruchomienie
spróbuje ponownie.

Użycie:
    python3 .github/scripts/pobierz_zdjecia.py            # podgląd
    python3 .github/scripts/pobierz_zdjecia.py --zapisz   # pobranie i zapis
"""
import argparse
import glob
import io
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from urllib.parse import urlparse

try:
    from PIL import Image, ImageOps
except ImportError:  # lokalnie bez Pillow - zapisujemy oryginał
    Image = None

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
HOSTS = {"i.ibb.co", "ibb.co"}
IMAGE_DIR = "zdjecia"
MAX_SIZE = 1200
JPEG_QUALITY = 82
MAX_BYTES = 25 * 1024 * 1024
FALLBACK_IMAGE = os.path.join(ROOT, "dish.jpeg")

MD_IMAGE = re.compile(r"(!\[[^\]]*\]\()(https?://[^)\s]+)(\))")
FRONT_IMAGE = re.compile(r"^(zdjecie:\s*)(https?://\S+)\s*$", re.M)
CONTENT_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


def slugify(text):
    text = text.lower().replace("ł", "l")
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:80] or "zdjecie"


def download(url, attempts=2, timeout=30, max_seconds=90):
    """
    Zwraca (bajty, content-type). i.ibb.co bywa bardzo powolne, więc oprócz timeoutu
    na połączenie jest też limit na całe pobieranie (max_seconds) - wolny transfer
    nie zablokuje skryptu.
    """
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; CookBookImages/1.0)",
        "Accept": "image/*",
    })
    last_error = None
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                ctype = (response.headers.get_content_type() or "").lower()
                if not ctype.startswith("image/"):
                    raise ValueError(f"to nie obrazek ({ctype})")
                chunks, size = [], 0
                while chunk := response.read(64 * 1024):
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError("plik za duży")
                    if time.monotonic() - started > max_seconds:
                        raise TimeoutError(f"pobieranie trwa ponad {max_seconds} s")
                return b"".join(chunks), ctype
        except (urllib.error.URLError, TimeoutError, ValueError, ConnectionError, OSError) as err:
            last_error = err
            if isinstance(err, urllib.error.HTTPError) and err.code == 404:
                break
            if attempt < attempts:
                time.sleep(3)
    raise RuntimeError(last_error)


def to_jpeg(data):
    """Zmniejsza i zapisuje jako JPEG. Przezroczystość -> białe tło."""
    image = Image.open(io.BytesIO(data))
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.getchannel("A"))
        image = background
    else:
        image = image.convert("RGB")
    image.thumbnail((MAX_SIZE, MAX_SIZE), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    return out.getvalue()


def save_image(data, ctype, directory, slug):
    if Image is not None:
        data, ext = to_jpeg(data), ".jpg"
    else:
        ext = CONTENT_EXT.get(ctype, ".jpg")
    os.makedirs(directory, exist_ok=True)
    name, n = f"{slug}{ext}", 2
    while os.path.exists(os.path.join(directory, name)):
        name = f"{slug}-{n}{ext}"
        n += 1
    with open(os.path.join(directory, name), "wb") as f:
        f.write(data)
    return name, len(data)


def compress_fallback():
    """Domyślne zdjęcie kafelka (dish.jpeg) - zmniejsz, jeśli jest duże."""
    if Image is None or not os.path.exists(FALLBACK_IMAGE) or os.path.getsize(FALLBACK_IMAGE) < 400_000:
        return
    before = os.path.getsize(FALLBACK_IMAGE)
    with open(FALLBACK_IMAGE, "rb") as f:
        data = to_jpeg(f.read())
    with open(FALLBACK_IMAGE, "wb") as f:
        f.write(data)
    print(f"dish.jpeg: {before // 1024} KB -> {len(data) // 1024} KB")


def find_urls(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    urls = [m.group(2) for m in MD_IMAGE.finditer(text)] + [m.group(2) for m in FRONT_IMAGE.finditer(text)]
    return list(dict.fromkeys(u for u in urls if urlparse(u).hostname in HOSTS))


def apply_replacements(path, replacements):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    text = MD_IMAGE.sub(lambda m: m.group(1) + replacements.get(m.group(2), m.group(2)) + m.group(3), text)
    text = FRONT_IMAGE.sub(lambda m: m.group(1) + replacements.get(m.group(2), m.group(2)), text)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--zapisz", action="store_true", help="pobierz zdjęcia i zmień linki w plikach")
    parser.add_argument("--limit-minut", type=float, default=15,
                        help="po tylu minutach nie zaczynaj nowych pobrań (reszta przy kolejnym uruchomieniu)")
    parser.add_argument("--watki", type=int, default=6, help="ile zdjęć pobierać jednocześnie")
    parser.add_argument("pliki", nargs="*", help="tylko te pliki .md (domyślnie wszystkie)")
    args = parser.parse_args()

    files = [os.path.abspath(p) for p in args.pliki] or sorted(glob.glob(os.path.join(ROOT, "przepisy", "*", "*.md")))
    tasks = [(path, url) for path in files for url in find_urls(path)]

    if not args.zapisz:
        for path, url in tasks:
            print(f"{os.path.relpath(path, ROOT)}: {url}")
        print(f"\nDo pobrania: {len(tasks)} zdjęć (podgląd, użyj --zapisz)")
        return

    if Image is None:
        print("Uwaga: brak Pillow (pip install pillow) - zdjęcia nie będą zmniejszane.", file=sys.stderr)
    print(f"Do pobrania: {len(tasks)} zdjęć, {args.watki} naraz, limit {args.limit_minut:g} min", flush=True)

    deadline = time.monotonic() + args.limit_minut * 60

    def job(task):
        if time.monotonic() > deadline:
            return task, None, "pominięto - koniec limitu czasu"
        try:
            return task, download(task[1]), None
        except Exception as err:  # noqa: BLE001 - jedno zdjęcie nie może zatrzymać reszty
            return task, None, str(err)

    results = {}   # path -> {url: (data, ctype)}
    failed = skipped = 0
    with ThreadPoolExecutor(max_workers=args.watki) as pool:
        for (path, url), downloaded, error in pool.map(job, tasks):
            rel = os.path.relpath(path, ROOT)
            if downloaded:
                results.setdefault(path, {})[url] = downloaded
                print(f"OK   {rel}", flush=True)
            elif error.startswith("pominięto"):
                skipped += 1
            else:
                failed += 1
                print(f"BŁĄD {rel}: {url}: {error}", flush=True)

    # Zapis po kolei - nazwy plików muszą być unikalne w obrębie folderu.
    saved = 0
    for path, images in results.items():
        slug = slugify(os.path.splitext(os.path.basename(path))[0])
        directory = os.path.join(os.path.dirname(path), IMAGE_DIR)
        replacements = {}
        for url, (data, ctype) in images.items():
            try:
                name, size = save_image(data, ctype, directory, slug)
            except Exception as err:  # noqa: BLE001 - np. uszkodzony plik graficzny
                failed += 1
                print(f"BŁĄD {os.path.relpath(path, ROOT)}: nie da się przetworzyć {url}: {err}")
                continue
            replacements[url] = f"{IMAGE_DIR}/{name}"
            saved += 1
            print(f"     {os.path.relpath(path, ROOT)} -> {IMAGE_DIR}/{name} ({size // 1024} KB)")
        if replacements:
            apply_replacements(path, replacements)

    compress_fallback()
    rest = failed + skipped
    print(f"\nZapisano: {saved}, nie udało się: {failed}, pominięto (limit czasu): {skipped}"
          + (" - pozostałe przy kolejnym uruchomieniu" if rest else ""))


if __name__ == "__main__":
    main()
