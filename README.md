# TTS Deck Picker

A Tabletop Simulator tablet that picks Commander decks by color, bracket, strategy and vibe, and spawns them onto the table. See [SPEC.md](SPEC.md) for the full design.

## Current status: proof of concept

`src/deckpicker.lua` is a plain block with a **SPAWN DECK** button. It sends a hard-coded 100-card Teysa list to [rikrassen's MTG Deck Importer](https://steamcommunity.com/sharedfiles/filedetails/?id=2265064081) server, spawns the deck, commander and tokens in front of your seat, and privately tells you how the deck wins.

To try any other list, paste it into the block's **Description** (right-click → Description). Use the importer's text format, for example:

```
Commander
1 Teysa Karlov

Deck
1 Sol Ring
...
```

## Build and install

```bash
python3 tools/build_object.py --install
```

This writes `dist/DeckPicker.json` and copies it into TTS's Saved Objects folder. In TTS, open **Objects → Saved Objects → DeckPicker**, take a seat, and click **SPAWN DECK**.

## Credits

Deck spawning is done by rikrassen's MTG Deck Importer server. Card images are served by the `img.klrmngr.com` mirror of [Scryfall](https://scryfall.com) images. Card images © Wizards of the Coast. This is unofficial Fan Content, permitted under the Wizards of the Coast Fan Content Policy.
