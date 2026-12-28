# Praca dyplomowa — szkielet w LaTeX-u

Szkielet projektu dyplomowego „Oprogramowanie sterujące stanowiskiem pomiarowym kompaktowego magnetometru kwantowego do zastosowań kosmicznych”.

Układ łączy dwie prace wzorcowe z `literatura/`:
- M. Zepp (Informatyka Stosowana): wymagania, warsztat, architektura, logika sterowania, interfejs, weryfikacja (u Ciebie rozdziały 3–5);
- K. Grzywa (Fizyka Techniczna): podstawy fizyczne, aparatura, wyniki i dyskusja (u Ciebie rozdziały 2 i 6).

Każdy podrozdział zawiera:
- niebieską ramkę **Do opisania** z listą rzeczy do napisania;
- szary wiersz **Źródła i materiały** z cytowaniami i plikami repozytorium;
- czerwone ramki **Uwaga** tam, gdzie trzeba coś ustalić przed pisaniem;
- obecne wykresy z podpisami.

Na początku każdego rozdziału jest jego objętość i odpowiadający mu rozdział u Zeppa lub Grzywy, a pod każdym podrozdziałem budżet stron.

## Objętość

Wydział wymaga 26–35 stron, najlepiej 30. Tak jak u Zeppa (26) i Grzywy (35) liczy się cały PDF: strona tytułowa, streszczenie, spis treści i bibliografia. Dodatków nie ma.

| Część | Strony |
|---|---|
| Strona tytułowa, Streszczenie z Abstract (jedna strona), spis treści | 3 |
| 1. Wstęp | 2 |
| 2. Magnetometr z centrami NV i stanowisko pomiarowe | 5 |
| 3. Projekt oprogramowania | 5,5 |
| 4. Procedury pomiarowe i interfejs użytkownika | 3,5 |
| 5. Weryfikacja działania | 2 |
| 6. Wyniki pomiarów i dyskusja | 5,5 |
| 7. Podsumowanie (z podrozdziałem o narzędziach AI) | 1,5 |
| Bibliografia | 2 |
| Razem | 30 |

Budżety obejmują rysunki i tabele. W pracy jest 8 rysunków, 7 tabel i 1 listing. Wersja z `\szkicfalse` bez tekstu ma 17 stron, więc na tekst zostaje około 13 stron, czyli mniej więcej 6000 słów.

Rysunki, tabele i listingi wyjęte z pracy leżą w `rozdzialy/rezerwa.tex` (plik nie jest kompilowany). Są tam m.in. zdjęcia stanowiska, zależność Rabiego od mocy, kontrole poza rezonansem, widma w funkcji pola, dynamika spinu, zrzuty GUI, rysunek audytu CW, tabela bibliotek, listingi portów i wyboru wyjścia HMP4040 oraz treść dawnych dodatków. Element dodany z rezerwy wymaga usunięcia czegoś o podobnej objętości.

## Kompilacja

- Overleaf: wgraj cały folder `praca/`. Ustawienia domyślne (pdfLaTeX, biber) działają.
- Lokalnie: `latexmk -pdf main.tex`. Wymaga TeX Live albo MiKTeX z biberem.
- XeLaTeX i LuaLaTeX też działają; preambuła sama wybiera fonty.

W `main.tex` wiersz `\szkictrue` zmień na `\szkicfalse`, gdy tekst będzie gotowy. Ramki, źródła i czerwone notatki pod rysunkami znikną, a zostanie sam tekst pracy.

## Rysunki

| Folder | Źródło | Uwagi |
|---|---|---|
| `rysunki/pole/` | `scripts/Create-FieldReport.py --figures` | Wykresy kampanii w funkcji pola, styl Origin |
| `rysunki/model_linii/` | `scripts/Compare-ODMRLineModels.py` | Porównanie modeli Lorentza i dubletów |
| `rysunki/kampania_20261220/` | `scripts/Create-MeasurementReport.py` | Dawny styl; do wygenerowania na komputerze z danymi |
| `rysunki/wysoka_rozdzielczosc/` | `scripts/Create-HighPrecisionReport.py` | Dawny styl |
| `rysunki/gui/` | `docs/images/` | Zrzuty z symulatora; do zastąpienia aktualnymi |
| `rysunki/stanowisko/` | zdjęcia z katalogu głównego | Pomniejszone do 1800 px |

Odświeżanie po nowych pomiarach (z katalogu głównego repozytorium):

```
python scripts/Create-FieldReport.py --campaign dist/campaign-field-20261222-log8-hires --output dist/raport_pomiarowy/magnetyka_20261222_log8_hires --figures praca/rysunki/pole
python scripts/Compare-ODMRLineModels.py --campaign dist/campaign-field-20261222-log8-hires
python scripts/Collect-ThesisFigures.py
```

`--figures` zapisuje osobno wykres z każdej strony raportu (bez tabel i tekstu) jako wektorowy PDF. Nazwa pliku powstaje z tytułu strony.
