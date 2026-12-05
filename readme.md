# CookBook
Elektroniczna książka kucharska.

Kliknij w link poniżej, aby przetestować!

[![favicon.png](icons/icon-512.png)](https://rzezimioszek.github.io/CookBook/)

## Jak dodać przepis

W aplikacji kliknij **➕ Dodaj** na dolnym pasku. Są trzy sposoby:

1. **Import z linku.** Wklej adres przepisu i wybierz kategorię. Otworzy się formularz zgłoszenia na GitHubie. Po jego wysłaniu akcja *Import przepisu ze zgłoszenia* pobierze przepis (schema.org/Recipe, mikrodane albo sekcje „Składniki” / „Przygotowanie”), zapisze go w `przepisy/<Kategoria>/` i zamknie zgłoszenie. Ten sam formularz jest dostępny bezpośrednio w zakładce *Issues → New issue → Nowy przepis*. Można w nim też wkleić samą treść przepisu.
2. **Napisz przepis.** Wypełnij formularz w aplikacji. Otworzy się GitHub z gotowym plikiem `.md`, wystarczy kliknąć *Commit changes*.
3. **Ręcznie.** Dodaj plik `przepisy/<Kategoria>/<Tytuł>.md`.

Po każdej zmianie w `przepisy/` akcja *Aktualizacja Listy Przepisów* przebudowuje `recipes.json`.

### Metadane (opcjonalne)

```markdown
---
tytul: Żurek bez glutenu
zdjecie: https://example.com/zurek.jpg
tagi: [bez glutenu, zupa]
porcje: 4            # liczba lub zakres, np. 4-6
ilosc: 12 sztuk      # zamiast porcji, gdy to nie porcje
czas: 60             # minuty
zrodlo: https://example.com/przepis
---
```

Brakujące `czas`, `porcje`, `ilosc` i część tagów można uzupełnić automatycznie na podstawie treści przepisów:

```bash
python3 .github/scripts/uzupelnij_metadane.py           # podgląd
python3 .github/scripts/uzupelnij_metadane.py --zapisz  # zapis
```

Tagi pojawiają się jako filtry w panelu wyszukiwania. Wyszukiwarka przeszukuje tytuły, tagi i składniki, także bez polskich znaków.

### Zdjęcia

Zdjęcia wrzucone na **i.ibb.co** są automatycznie pobierane do repozytorium
(`przepisy/<Kategoria>/zdjecia/`), zmniejszane do max 1200 px (JPEG), a link w przepisie
jest podmieniany na ścieżkę względną. Robi to akcja *Aktualizacja Listy Przepisów* po każdej
zmianie w `przepisy/` oraz co poniedziałek (ponowna próba dla zdjęć, których nie udało się pobrać).

Ręcznie (zmniejszanie wymaga `pip install pillow`):

```bash
python3 .github/scripts/pobierz_zdjecia.py           # podgląd
python3 .github/scripts/pobierz_zdjecia.py --zapisz  # pobranie
```

Zdjęcia z serwisów kulinarnych (np. aniagotuje.pl) zostają linkami – to cudze zdjęcia,
a repozytorium jest publiczne. Nowe własne zdjęcie można też od razu dodać do folderu
`zdjecia/` obok przepisu i wstawić jako `![opis](zdjecia/nazwa.jpg)`.
