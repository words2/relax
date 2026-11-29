# GitHub.io článkový feed

Feed sleduje zoznam zdrojov v `sources.json` a cez GitHub Actions sa aktualizuje každých 15 minút.

## Nasadenie

1. Vytvor nové GitHub repository, napr. `my-feed`.
2. Nahraj celý obsah tohto projektu.
3. V **Settings → Actions → General** povoľ workflow a write permissions.
4. V **Settings → Pages** nastav:
   - Source: **GitHub Actions**
5. Spusť workflow ručne cez **Actions → Update feed → Run workflow**.
6. Stránka bude dostupná na:
   `https://TVOJ-USERNAME.github.io/my-feed/`

## Zdroje

Zoznam tvojich URL je v `sources.json`. Skript sa najprv pokúsi nájsť RSS/Atom feed a až potom použije HTML fallback.

## Poznámka

Niektoré weby môžu blokovať automatické požiadavky alebo meniť HTML štruktúru. Preto je dobré po prvom spustení skontrolovať log workflow a prípadne doplniť pre konkrétny zdroj presný RSS feed.


## Vzhľad postu

Ak zdroj poskytuje metadata článku, post zobrazí:
- titulnú fotografiu článku (`og:image` / RSS media),
- nadpis článku,
- zdroj a dátum,
- krátky úryvok (`og:description` / RSS description).

Fotografia aj nadpis sú klikateľné a vedú na pôvodný článok.
