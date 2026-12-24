# Cherry Shelf

[日本語](README.md) | English

A Windows desktop app that combines a catalog of the I Wanna fangames you have with a fast local browser for [Delicious Fruit](https://delicious-fruit.com) (DF). The interface is available in English and Japanese (Settings → 言語 / Language).

> This is an unofficial tool made by one person. It is not connected to Delicious Fruit, Fangame Archive or iwannawiki.

## Features

- **Catalog**: Drag and drop a folder to add a game. It is matched with DF automatically and gets its thumbnail, rating, tags and authors. Folders, filters, sorting, notes and clear records are included.
- **One-click start**: Start OBS and your other usual programs together with a game (startup set).
- **Play records and statistics**: Play time, deaths and clears are recorded automatically and shown by month, year and game, with a diary for each day.
- **Overlay for OBS**: Show the current game's name, deaths and time on your stream (“Overlay for OBS” in Settings; just drag the button into OBS).
- **Thumbnail view**: Show the catalog and the Delicious Fruit list as a grid of pictures.
- **Offline**: Clears, favorites and bookmarks you set while offline are sent to Delicious Fruit once you are connected again.
- **Automatic save backups**: Saves are backed up before and after playing, and you can go back to any of them. GameMaker Studio games that share a save location can be given their own.
- **Notifications**: New games by authors and tags you follow, and new versions of Cherry Shelf.
- **Browsing DF**: Filter about 15,000 games by rating, difficulty, tag and clear status, or pick one at random.
- **Downloads**: Files stored on Fangame Archive are downloaded, unpacked and added automatically.
- **Game updates**: Tells you when a game you have was updated on iwannawiki. Your saves can be carried over to the new version.
- **Screenshots**: Press F11 (can be changed) while playing.
- **Appearance**: Seven themes, custom colors and wallpapers.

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
| `data` | Catalog, settings, records and your DF login |
| `data\save-history` | Automatic save backups (the latest 30 for each game) |
| `data\game-saves` | Saves of games that were given their own save location |
| `Catalog` | The games you added (can be changed in Settings) |
| `Screenshots` | Your screenshots |
| `runtime` | Parts of the app (keep it next to the exe) |

**Do not give your `data` folder to anyone.** It contains your DF login. Your password is never stored.

GameMaker Studio games keep their saves in `%LOCALAPPDATA%`, unless they were given their own save location.

## Network use

- **Game lists**: To spare DF and Fangame Archive, this repository collects the lists once a day and the app downloads the result (about 2 MB, at most once a day). The app you download never reads the full lists from DF itself.
- **Game pages**: Opening a page reads that game's details and reviews from DF. Pictures are loaded from each site.
- **iwannawiki**: GitHub reads the list of updates once every 3 hours for everybody. Only right after you download a game does the app read that one game's entry.
- **DF account**: Clears, favorites, bookmarks and so on are exchanged with DF only if you log in.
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

[data.yml](.github/workflows/data.yml) makes the game lists every day and puts them in the [data release](https://github.com/reido-iw/CherryShelf/releases/tag/data) (new DF games daily, all of them once a week).

Games with a placeholder release date on DF (2000/01/01) are shown as “date unknown”. Correct dates go in the `date` column of [dates.csv](dates.csv) (`2014`, `2014/05` or `2014/05/10`) and appear in the next day's lists.

## Credits

- Game information and reviews: [Delicious Fruit](https://delicious-fruit.com)
- Stored files and screenshots: [Fangame Archive](https://fangame-archive.com)
- Game updates: [iwannawiki](https://www.iwannawiki.com)
- Patches applied before starting a game: Improved Debugger Helper ([original tool](https://delicious-fruit.com/game/23936); includes gm8x_fix, VPatch, 7-Zip and Node.js)
- Interface: [pywebview](https://pywebview.flowrl.com)
- Logo lettering: Zen Maru Gothic (SIL Open Font License 1.1)
