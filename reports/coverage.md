# Discovery coverage report

Run 2026-12-09. Real player decks from Archidekt first, in tiers; EDHREC average decks only as filler where real decks can't reach 6 per cell. Moxfield is not used (no sanctioned automated access, see SPEC.md section 5). Every deck is checked with Commander Spellbook's bracket rules (computed locally) plus the real-deck checks in runner/archidekt.py.

- Selected: **2297** decks in 160 cells (target 15, minimum 6)
- Real decks: **2283** (99.4%), EDHREC average filler: **14** (0.6%)
- By tier: T1: **2206**, T2: **59**, T3: **7**, T4: **11**, filler: **14**
- Candidates: 8375 (archidekt: 6559, edhrec-average: 1816); rejected for hard flags: 1358
- Cells at target: 142, under 6: 0

## Thresholds

| Tier | Last updated | Popularity (Archidekt views) |
|---|---|---|
| T1 | within 183 days (6 months) | at least the cell's *recent floor* |
| T2 | within 365 days (12 months) | at least the cell's *recent floor* |
| T3 | within 730 days (24 months) | at least the cell's *T3 floor* |
| T4 | within 730 days | at least 60; only up to the cell minimum |
| filler | EDHREC average deck | only up to the cell minimum |

- *Recent floor* = views of the deck at the top 10% of that cell on Archidekt (but at least its top 25 decks qualify), clamped to **60..300** views.
- *T3 floor* = views at the top 3% of the cell (at least its top 8), clamped to **300..2000** views.
- Cells are exact color identity x declared bracket. Archidekt reports at most 1000 decks per cell, so for big cells the share is of the top 1000 and the solid cap applies.
- Likes (Archidekt points) are recorded but not used: search results don't carry them and most decks have 0.

- Views of the searched decks (each cell's most viewed) updated within 6 months (n=20644): median 1457, 75th pct 2452, 90th 3984, 97th 7513
- Views of the searched decks (each cell's most viewed) 6-12 months (n=7855): median 354, 75th pct 1307, 90th 2542, 97th 5007
- Views of the searched decks (each cell's most viewed) 12-24 months (n=9270): median 352, 75th pct 890, 90th 2365, 97th 5344
- Recent floor per cell: 156 cells at the solid 300, 0 at the minimum 60, median 300
- T3 floor per cell: 86 cells at 2000, 0 at 300, median 2000

## Selected decks per cell

Each cell: total selected, then T1/T2/T3/T4/filler. Bold = under the target.

| Colors | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| C | **9: 9/0/0/0/0** | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 13/2/0/0/0 |
| W | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| U | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| B | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| R | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| G | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| WU | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| WB | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 13/2/0/0/0 |
| WR | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| WG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| UB | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| UR | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| UG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| BR | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| BG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| RG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 9/6/0/0/0 |
| WUB | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| WUR | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| WUG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| WBR | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 13/2/0/0/0 |
| WBG | 15: 12/3/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 9/2/1/0/3 |
| WRG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 14/1/0/0/0 |
| UBR | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 14/1/0/0/0 |
| UBG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |
| URG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 13/2/0/0/0 |
| BRG | 15: 12/3/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 12/3/0/0/0 |
| WUBR | **6: 4/0/0/2/0** | 15: 14/1/0/0/0 | 15: 12/3/0/0/0 | 15: 14/1/0/0/0 | **11: 9/0/0/0/2** |
| WUBG | **6: 2/4/0/0/0** | 15: 14/0/0/0/1 | **13: 10/1/0/0/2** | **11: 8/1/0/0/2** | **7: 7/0/0/0/0** |
| WURG | **12: 8/2/1/0/1** | 15: 15/0/0/0/0 | 15: 14/0/0/0/1 | 15: 13/2/0/0/0 | **10: 7/0/1/0/2** |
| WBRG | **6: 2/1/2/1/0** | 15: 13/2/0/0/0 | **14: 11/3/0/0/0** | **11: 9/2/0/0/0** | **6: 3/0/0/3/0** |
| UBRG | **6: 2/2/0/2/0** | **13: 10/2/1/0/0** | **11: 9/2/0/0/0** | **9: 7/2/0/0/0** | **6: 1/1/1/3/0** |
| WUBRG | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 | 15: 15/0/0/0/0 |

## Popularity floors per cell

recent floor / T3 floor (Archidekt decks in the cell, capped at 1000).

| Colors | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| C | 262 / 510 (347) | 300 / 1247 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 838 (499) |
| W | 300 / 973 (664) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1446 (401) |
| U | 300 / 742 (687) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1607 (1000) |
| B | 300 / 847 (726) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1830 (1000) |
| R | 300 / 692 (729) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1884 (1000) |
| G | 300 / 746 (710) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1755 (808) |
| WU | 300 / 902 (620) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1255 (688) |
| WB | 300 / 960 (461) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1461 (365) |
| WR | 300 / 953 (627) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1637 (617) |
| WG | 300 / 982 (604) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1950 (403) |
| UB | 300 / 984 (468) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) |
| UR | 300 / 787 (647) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) |
| UG | 300 / 870 (617) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1344 (1000) |
| BR | 300 / 911 (677) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1815 (1000) |
| BG | 300 / 1212 (651) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1544 (638) |
| RG | 300 / 718 (628) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1376 (1000) |
| WUB | 300 / 1121 (488) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1843 (1000) |
| WUR | 300 / 889 (507) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1025 (662) |
| WUG | 300 / 1021 (564) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1585 (805) |
| WBR | 300 / 854 (431) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1473 (810) |
| WBG | 300 / 887 (295) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1301 (437) |
| WRG | 300 / 699 (588) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1492 (493) |
| UBR | 300 / 966 (603) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) |
| UBG | 300 / 875 (489) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1251 (1000) |
| URG | 300 / 834 (452) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1297 (1000) |
| BRG | 300 / 670 (340) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 1156 (515) |
| WUBR | 254 / 473 (115) | 300 / 1125 (1000) | 300 / 1490 (1000) | 300 / 1555 (1000) | 300 / 1220 (939) |
| WUBG | 300 / 568 (176) | 300 / 1098 (1000) | 300 / 1912 (1000) | 300 / 2000 (1000) | 300 / 1494 (847) |
| WURG | 300 / 981 (322) | 300 / 1350 (1000) | 300 / 2000 (1000) | 300 / 1461 (1000) | 300 / 1042 (299) |
| WBRG | 300 / 584 (84) | 300 / 1247 (463) | 300 / 1287 (592) | 300 / 1062 (268) | 253 / 593 (77) |
| UBRG | 159 / 312 (56) | 300 / 894 (397) | 300 / 1423 (685) | 300 / 1893 (364) | 300 / 622 (159) |
| WUBRG | 300 / 1652 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) | 300 / 2000 (1000) |

## Cells using EDHREC average filler

- WBG bracket 5: 3 filler, 12 real
- WUBR bracket 5: 2 filler, 9 real
- WUBG bracket 2: 1 filler, 14 real
- WUBG bracket 3: 2 filler, 11 real
- WUBG bracket 4: 2 filler, 9 real
- WURG bracket 1: 1 filler, 11 real
- WURG bracket 3: 1 filler, 14 real
- WURG bracket 5: 2 filler, 8 real

## Real decks

- Full lists read: **6559**, passed every check: **5252**, selected: **2283**
- Selected views: median 3052, min 61; likes: median 0, with any like 1114
- Selected last updated: median 41 days ago, oldest 661 days
- Theorycrafted (never built in paper): 20
- Same commander twice in a cell (different primary strategy): 86
- Titles replaced with "<Commander> (<Bracket>)": junk 6, crude 3, copy 1

Rejections (hard flags on real decks; a deck can have several):

- size not 100: 404
- N lands: 287
- not legal in Commander: 195
- N Game Changer(s) in bracket 1: 141
- declared bracket 1, Spellbook Ruthless: 130
- declared bracket 2, Spellbook Ruthless: 114
- two-card combo in declared bracket 2: 89
- declared bracket 1, Spellbook Powerful: 81
- declared bracket 1, Spellbook Spicy: 68
- two-card combo in declared bracket 1: 66
- N card(s) outside color identity: 59
- banned: 57
- not singleton: 51
- declared bracket 4, Spellbook Exhibition: 27
- declared bracket 5, Spellbook Exhibition: 26
- N Game Changer(s) in bracket 2: 24
- commander setup: 10
- N Game Changers in bracket 3: 8
- declared bracket 4, Spellbook Core: 5
- excluded by hand: 2
- declared bracket 5, Spellbook Core: 1

## Hard flags, EDHREC average decks (not selected)

- N Game Changer(s) in bracket 2: 22
- N Game Changers in bracket 3: 18
- N Game Changer(s) in bracket 1: 11

## Review notes on selected decks

- two-card combo in bracket 3: 13
- Spellbook tag Ruthless: 11
- extra turns in bracket 2: 6
- Spellbook tag Spicy: 6
- extra turns in bracket 1: 3
- Spellbook tag Core: 2

## Spellbook tag vs. bracket (selected)

| Bracket | Exhibition | Core | Oddball | Powerful | Spicy | Ruthless |
|---|---|---|---|---|---|---|
| 1 | 432 | 2 | 0 | 0 | 0 | 1 |
| 2 | 466 | 4 | 2 | 0 | 6 | 0 |
| 3 | 120 | 9 | 0 | 270 | 64 | 10 |
| 4 | 0 | 0 | 1 | 40 | 43 | 382 |
| 5 | 0 | 0 | 0 | 11 | 6 | 428 |

## Strategy spread (selected)

- Tokens / Go-wide: 518
- Tribal (Typal): 493
- Combo: 441
- Artifacts: 390
- +1/+1 Counters: 329
- Aggro / Combat: 324
- Graveyard / Reanimator: 315
- Voltron: 306
- Spellslinger: 257
- Control: 239
- Ramp / Big Mana: 226
- Aristocrats: 210
- Burn / Group Slug: 175
- Theft / Clones: 154
- Group Hug / Politics: 151
- Lands / Landfall: 142
- Lifegain: 135
- Wheels / Discard: 116
- Blink / ETB: 110
- Enchantments: 100
- Stax / Hatebears: 86
- Mill: 69
- Planeswalkers: 38
- Chaos: 37
- Infect / Poison: 31
- Extra Turns: 24

## Vibe spread (selected)

- Spicy: 956
- Fast: 938
- Chill: 904
- Jank: 520
- Flavorful / Typal: 493
- Mean: 399
- Slow & Grindy: 366
- Political: 151
- Big Dumb Creatures: 137

## Gaps (cells under 6)

None

## Examples

- HARD [Choose Your Destiny (Prismatic Piper)](https://archidekt.com/decks/3771703): 1 Game Changer(s) in bracket 1: The One Ring; declared bracket 1, Spellbook Spicy (bracket 3+)
- HARD [Never Miss a Land Drop](https://archidekt.com/decks/26287235): 1 Game Changer(s) in bracket 1: Field of the Dead; 99 lands (joke or unfinished deck?); declared bracket 1, Spellbook Powerful (bracket 3+)
- HARD [Karn,Brown Golem](https://archidekt.com/decks/21910164): size 104 (not 100); banned: Black Lotus, Chaos Orb, Library of Alexandria, Mana Crypt; 7 Game Changer(s) in bracket 1: Ancient Tomb, Glacial Chasm, Grim Monolith, Mana Vault, Mishra's Workshop, The One Ring, The Tabernacle at Pendrell Vale; not legal in Commander: Black Lotus, Chaos Orb, Library of Alexandria, Mana Crypt; two-card combo in declared bracket 1: Salvaging Station + Karn, Silver Golem + Mana Crypt
- HARD [Hammer of Dawnsire](https://archidekt.com/decks/19599696): not legal in Commander: Rock Lobster; declared bracket 1, Spellbook Ruthless (bracket 4+); two-card combo in declared bracket 1: Dawnsire, Sunstar Dreadnought + Stuffy Doll
- HARD [Construct N Equipment](https://archidekt.com/decks/21078736): size 104 (not 100)
- HARD [Colorless Counters](https://archidekt.com/decks/6016176): size 110 (not 100)
- HARD [Any soul's a golem](https://archidekt.com/decks/17386014): declared bracket 1, Spellbook Spicy (bracket 3+)
- HARD [Book Shop](https://archidekt.com/decks/21616960): not legal in Commander: Autograph Book, My First Tome
- HARD [Karn](https://archidekt.com/decks/5277802): declared bracket 1, Spellbook Ruthless (bracket 4+); two-card combo in declared bracket 1: Basalt Monolith + Forsaken Monument
- HARD [1 - Karn, Silver Golem](https://archidekt.com/decks/1116810): size 104 (not 100); declared bracket 1, Spellbook Ruthless (bracket 4+); two-card combo in declared bracket 1: Voltaic Construct + Karn, Silver Golem + Everflowing Chalice; Voltaic Construct + Basalt Monolith + Karn, Silver Golem; Voltaic Construct + Dreamstone Hedron + Karn, Silver Golem
- review [WHY DO WE BUILD THE WALL](https://archidekt.com/decks/24380950): extra turns in bracket 1: Rise of the Eldrazi; Spellbook tag Core (suggests bracket 2+)
- review [Omnath, Locus of the Void](https://archidekt.com/decks/26480212): Spellbook tag Ruthless (suggests bracket 4+)
- review [Butcher of Piss](https://archidekt.com/decks/7795525): Spellbook tag Ruthless (suggests bracket 4+)
- review [Lulu, Stern Guardian (Core)](https://archidekt.com/decks/19732231): extra turns in bracket 2: Part the Waterveil
- review [Eluge, the Shoreless Sea](https://archidekt.com/decks/8429525): Spellbook tag Ruthless (suggests bracket 4+)
- review [Kami of the Crescent Moon (Upgraded)](https://archidekt.com/decks/1084505): two-card combo in bracket 3: Triskaidekaphile + Drown in Dreams
- review [2. ★ Blue | Fblthp, the Lost | Draw Your Last Pathetic Card](https://archidekt.com/decks/5837515): two-card combo in bracket 3: Enter the Infinite + Psychosis Crawler; Triskaidekaphile + Drown in Dreams
- review [Sheoldred, the Apocalypse - The Drawpocalypse](https://archidekt.com/decks/3540781): two-card combo in bracket 3: Sheoldred, the Apocalypse + Lich's Mastery; Sheoldred, the Apocalypse + Peer into the Abyss; Spellbook tag Ruthless (suggests bracket 4+)
- review [BBM (Big Black Mana)](https://archidekt.com/decks/2337852): two-card combo in bracket 3: Bloodletter of Aclazotz + Shard of the Nightbringer
- review [Mikaeus, the Unhallowed | Mono Black | Undying Army](https://archidekt.com/decks/1404303): two-card combo in bracket 3: Mikaeus, the Unhallowed + Umbral Collar Zealot + Plague Belcher; Mikaeus, the Unhallowed + Ashnod's Altar + Plague Belcher; Mikaeus, the Unhallowed + Altar of Dementia + Plague Belcher; Spellbook tag Ruthless (suggests bracket 4+)
- renamed (crude): "Thalia, A Slow Game Is A Good Game (bitchless)" -> "Thalia, Heretic Cathar (cEDH)"
- renamed (junk): "White Deck" -> "Lulu, Stern Guardian (Core)"
- renamed (junk): "Mono Blue" -> "Kami of the Crescent Moon (Upgraded)"
- renamed (junk): "Mono Black" -> "Gonti, Night Minister (Core)"
- renamed (crude): "Brimaz Bitch-Breaker" -> "Brimaz, Blight of Oreskos (cEDH)"
- renamed (junk): "🌞" -> "Otharri, Suns' Glory (Exhibition)"
- renamed (junk): "😽🐶" -> "Jinnie Fay, Jetmir's Second (Optimized)"
- renamed (copy): "Copy of a Copy of a Copy" -> "Kalamax, the Stormsire (cEDH)"
- renamed (crude): "Big Fucking Spells" -> "Cecily, Haunted Mage + Sophina, Spearsage Deserter (Upgraded)"
- renamed (junk): "WBRG" -> "Bruse Tarl, Boorish Herder + Reyhan, Last of the Abzan (Upgraded)"
