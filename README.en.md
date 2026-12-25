# Cherry Shelf

[日本語](README.md) | English

A Windows desktop app that combines a catalog of the I Wanna fangames you have with a fast local browser for [Delicious Fruit](https://delicious-fruit.com). The interface is available in English and Japanese (Settings → このアプリ / This app).

> This is an unofficial tool made by one person. It is not connected to Delicious Fruit, Fangame Archive (Kureist) or I Wanna Wiki.

## Features

### Catalog

![The catalog](docs/catalog-en.webp)

Drag and drop a game's folder to add it. It is matched with Delicious Fruit automatically and gets its thumbnail, rating, tags and authors. You can sort games into folders, filter them, and keep notes and clear records.

“Play” starts the game, together with OBS or other programs you always use if you like (startup set). Saves are backed up before and after playing, and you can go back to an earlier one. Press F11 (can be changed) in a game to take a screenshot.

### Delicious Fruit

![The Delicious Fruit list](docs/df-en.webp)

Filter about 15,000 games by rating, difficulty, tag and clear status, or pick one at random. Files stored on Fangame Archive (Kureist) are downloaded, unpacked and added to the catalog automatically. For games that only have an external link, the download page opens in your browser.

Log in to set clears, favorites and bookmarks. What you set while offline is sent once you are connected again.

### Statistics

![The statistics](docs/stats-en.webp)

Play time, deaths and clears are recorded automatically and shown by month, year and game. The calendar shows what you played on each day (the records in the picture are samples).

### Appearance

![Four of the themes](docs/themes.webp)

There are nine themes. You can also change the colors and set a wallpaper.

### Other

- **Notifications**: Games updated on I Wanna Wiki, new games by authors and tags you follow, and new versions of Cherry Shelf. Your saves can be carried over to a game's new version.
- **Overlay for OBS**: Show the current game's name, deaths and time on your stream.

## Getting started

1. Download `CherryShelf-(version).zip` from [Releases](https://github.com/reido-iw/CherryShelf/releases/latest).
2. Unpack it wherever you like, except inside `C:\Program Files`.
3. Start `CherryShelf.exe`. Keep the `runtime` folder next to it.

You need 64-bit Windows 10 or 11. The interface uses Microsoft Edge WebView2, which most PCs already have.

The exe is not signed, so Windows may show a warning the first time. If you prefer, you can build it yourself from the source here (see “Development”).

Instructions are under “Help” in the app.

## Updating

1. Close Cherry Shelf.
2. Unpack the new zip over your current folder and **overwrite** the files.

Your catalog, settings, games and saves are not in the zip, so overwriting does not remove them.

## Where your data is

Everything is in the same folder as `CherryShelf.exe`.

| Location | Contents |
|---|---|
| `data` | Catalog, settings, records and your Delicious Fruit login |
| `data\save-history` | Automatic save backups (the latest 30 for each game) |
| `data\game-saves` | Saves of games that were given their own save location |
| `Catalog` | The games you added (can be changed in Settings) |
| `Screenshots` | Your screenshots |
| `runtime` | Parts of the app (keep it next to the exe) |

**Do not give your `data` folder to anyone.** It contains your Delicious Fruit login. Your password is never stored.

GameMaker Studio games keep their saves in `%LOCALAPPDATA%`, unless they were given their own save location.

## Network use

- **Game lists**: To spare Delicious Fruit and Fangame Archive (Kureist), this repository collects the lists once a day and the app downloads the result (about 2 MB, at most once a day). The app you download never reads the full lists from Delicious Fruit itself.
- **APIs**: The app uses the public APIs of Delicious Fruit and [Fangame Archive (Kureist)](https://fangame-archive.com). Its requests to Delicious Fruit are limited to 30 at once and 3 per second after that.
- **Game pages**: Opening a page reads that game's details and reviews from Delicious Fruit. Pictures are loaded from each site.
- **I Wanna Wiki**: GitHub reads the list of updates once every 3 hours for everybody. Only right after you download a game does the app read that one game's entry.
- **Delicious Fruit account**: Clears, favorites, bookmarks and so on are exchanged with Delicious Fruit only if you log in. If you switch one back and forth quickly, only the final state is sent.
- **New versions**: The app asks GitHub for the latest version once a day.
- No usage data is sent anywhere.

## Development

You need Python 3.11 or later.

```powershell
pip install -r requirements.txt
```

| Task | Command |
|---|---|
| Run (showing errors) | `python run.py --debug` |
| Test | `python -m unittest discover -s tests` |
| Get the game lists | `gh release download data --pattern "feed.json.gz" --dir cherryshelf/seed` |
| Build the exe (needs PyInstaller and Pillow) | `python tools/build_exe.py` |
| Make the zip | `python tools/make_release.py` |

[data.yml](.github/workflows/data.yml) makes the game lists every day and puts them in the [data release](https://github.com/reido-iw/CherryShelf/releases/tag/data) (new Delicious Fruit games daily, all of them once a week).

Games with a placeholder release date on Delicious Fruit (2000/01/01) are shown as “date unknown”. Correct dates go in the `date` column of [dates.csv](dates.csv) (`2014`, `2014/05` or `2014/05/10`) and appear in the next day's lists.

## Credits

- Game information and reviews: [Delicious Fruit](https://delicious-fruit.com)
- Stored files and screenshots: [Fangame Archive (Kureist)](https://fangame-archive.com)
- Game updates: [I Wanna Wiki](https://www.iwannawiki.com)
- Patches applied before starting a game: Improved Debugger Helper, a tool by the author of Cherry Shelf based on [Game Maker Patch Tool - Debugger Helper](https://delicious-fruit.com/game/23936) (renex, Floogle, Samiboule). It includes gm8x_fix, VPatch, 7-Zip and Node.js.
- Interface: [pywebview](https://pywebview.flowrl.com)
- Logo lettering: Zen Maru Gothic (SIL Open Font License 1.1)
