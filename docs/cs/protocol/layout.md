# Rozvržení a geometrie

> [← Přehled](../../../README.cs.md) · [🇬🇧 English](../../en/protocol/layout.md)

Rozvržení popisuje skutečný displej, ne jen počet modulů. Určuje, které ID modulu
padne do které buňky rámu, a které aplikace mohou běžet.

## Rozvržení a ID modulů

```text
row_counts = 3,3,1     rám = 3 řady × 3 sloupce

řada 1: modul 1  modul 2  modul 3
řada 2: modul 4  modul 5  modul 6
řada 3:          modul 7
```

Pravidla:

- `row_counts` je počet modulů v každé řadě oddělený čárkou, shora dolů.
- `rows` / `cols` jsou rozměry rámu; `0` znamená odvodit.
- ID modulů se přidělují zleva doprava, pak shora dolů.
- Kratší řada se v rámu vycentruje.
- Rozvržení smí nechat nejvýše jednu řadu prázdných buněk. 7 modulů v rámu 3×3 je
  platné; 7 modulů v rámu 3×15 se odmítne.
- Uložené rozvržení, které neodpovídá zjištěnému počtu modulů, se odmítne a panel
  zobrazí chybu místo toho, aby tiše použil špatné moduly.

## Automatická velikost tabule

Když není nastavené explicitní rozvržení, `auto_board()` zvolí rám zjištěného
počtu:

| Modulů | Rám | Modulů | Rám |
| --- | --- | --- | --- |
| 24 | 2×12 | 45 | 3×15 |
| 30 | 2×15 | 48 | 4×12 |
| 32 | 2×16 | 50 | 5×10 |
| 36 | 3×12 | 54 | 3×18 |
| 40 | 4×10 | 56 | 4×14 |
| 42 | 3×14 | 60 | 4×15 |
| | | 64 | 4×16 |

- Do 12 modulů se zobrazí jako jedna řada.
- Ostatní počty použijí široký bannerový rám odvozený z počtu.
- Uživatel může pevně zadat jeden rozměr a druhý nechat automatický.

## Dostupnost aplikací

Aplikace deklarují `min_rows` a `min_cols` ve svém manifestu. Podpora se kontroluje
proti výšce rámu a **nejužší řadě**, ne proti průměrné šířce, takže neuspořádané
rozvržení jako `3,3,1` (nejužší řada 1) datové aplikace zakáže.

| Aplikace | Minimální rám |
| --- | --- |
| Animations | jakákoli velikost |
| Clock | 1 × 2 |
| Date | 3 × 11 |
| Dashboard | 3 × 11 |
| Weather | 3 × 10 |
| Stocks | 3 × 7 |
| Countdown | 3 × 12 |

Režimy hodin `full`, `time` a `date` stále potřebují 3 × 9. Na menším rámě hodiny
automaticky zobrazí dvoumístný režim `minutes`.

- Textové stránky a barevné animace fungují na jakémkoli platném rozvržení, včetně
  jednoho modulu.
- Pokud je rozvržení neplatné, zůstanou dostupné jen aplikace s oběma minimy `1`.
- Nepodporované karty jsou zakázané s důvodem; spuštění z panelu nebo služby
  vyvolá `ValueError`.
- Když se běžící aplikace stane nepodporovanou kvůli změně rozvržení, engine ji
  zastaví.

## Ladící přepínač

Nastavení `debug_ignore_module_limit` je určeno pro vývoj s nekompletní tabulí.
Když je zapnuté:

- použije se nastavený rám `rows`/`cols` (nebo `row_counts`), i když je nalezeno
  méně modulů;
- kontroly počtu modulů, kapacity a příliš mnoha prázdných buněk se přeskočí;
- požadavky aplikací na velikost se ignorují, takže lze spustit každou kartu;
- buňky, pro které neexistuje nalezený modul, se zobrazí v náhledu, ale chybí
  v odesílaném seznamu modulů a v pořadí odesílání;
- mřížka modulů v záložce Tuning zobrazí jen moduly, které odpověděly na scan,
  aby je větší testovací plocha neskryla.

Strukturální chyby nastavení platí dál. Panel po dobu zapnutí zobrazí odznak
**LADĚNÍ**. Před běžným použitím přepínač vypněte.

## Offline simulátor modulů

Simulaci modulů řídí dvě nastavení displeje: přepínač `debug_simulation_enabled`
a počítadlo `debug_simulate_modules` (`0`–`255`, výchozí `0`). Simulace je
aktivní jen tehdy, když je splněno obojí: přepínač je zapnutý **a** počítadlo je
vyšší než nula. Samotné počítadlo nikdy nepotlačí hardwarový provoz, takže
testovací tabuli lze mít nastavenou i při vypnutém přepínači. Nenulový efektivní
počet vždy přebije zjištěný počet, i když master hlásí skutečné moduly. Integrace
vytvoří virtuální ID modulů `1…N` a rám vyřeší stejně jako u hardwaru: `45` dá
`3 × 15`, `100` dá `5 × 20` a `row_counts` dál určuje krátké řady.
Poskytovatelé aplikací se kontrolují proti simulovanému rámu, takže aplikace pro
velkou tabuli lze vyvíjet s několika fyzickými moduly.

Po dobu simulace:

- panel zobrazí odznak **SIM N** a vykreslí virtuální tabuli;
- každý MQTT příkaz se potlačí na jediném odesílacím místě v coordinatoru, takže
  se žádný modul nehýbe, neskenuje, nekalibruje ani nepřepisuje;
- příkazy scan, sync, update, kalibrace, home/record, firmware a OTA masteru
  skončí oznámením o simulaci;
- živé stavové payloady se ignorují a poslední skutečný stav modulů se obnoví po
  vypnutí přepínače nebo snížení počtu na `0`.

Existující přepínač `debug_ignore_module_limit` je nezávislý: ponechte jej
zapnutý, pokud chcete mít povolené všechny karty aplikací bez ohledu na velikost
simulované tabule. Když automatický rám nevyhovuje, nastavte `rows`, `cols`
nebo `row_counts`.

## Souřadnicový systém a mapy pozic

- Modul počítá `pos` od náběžné hrany hall senzoru.
- Lístek `0` je na `homeOffset`.
- Když záznam mapy chybí, záložní pozice je
  `homeOffset + round(index * totalStepsPerRev / 64)`, modulo `totalStepsPerRev`.
- Integrace používá stejný vzorec při odhadu lístku.
- `record` s `index: 0` uloží aktuální pozici jako `map[0]` a předefinuje
  `homeOffset`.
- `0xFFFF` znamená „nenastaveno“. Integrace tyto záznamy vynechá a nikdy je
  nezobrazí jako naladěné. Explicitní `65535` v objektu `positions` u `calibrate`
  vymaže jeden záznam na modulu.
- Záporné nebo mimořádné záznamy se ignorují.

Pozice je mezi homingy na nasazeném firmwaru modulů otevřená smyčka. Firmware s
průběžným referencováním hall senzoru během pohybu vynuluje `pos` na náběžné hraně
při každém pohybu přes magnet a přepočítá zbývající vzdálenost, takže drift nemůže
přežít přejezd magnetu. Po mechanických změnách nebo špatném počtu otáček
každopádně znovu spusťte homing.

## Viz také

- [Příkazy](commands.md#calibrate)
- [Panel a nastavení](../use/panel.md)
- [Tvorba aplikace](../apps/authoring.md#pozadavky-na-rozvrzeni)
