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
porcje: 4
czas: 60
zrodlo: https://example.com/przepis
---
```

Tagi pojawiają się jako filtry w panelu wyszukiwania. Wyszukiwarka przeszukuje tytuły, tagi i składniki, także bez polskich znaków.
