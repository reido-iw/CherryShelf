import gzip
import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest
import zipfile
from unittest import mock
from pathlib import Path

from cherryshelf import api as api_defaults, feed, library, obs, saves
from cherryshelf.db import Database
from cherryshelf.matcher import Matcher, judge, loose, normalize, strip_suffixes

api_defaults.default_catalog_dir = lambda: Path(tempfile.gettempdir()) / "cherryshelf-tests-catalog"  # never the real one


def make_game(folder: Path, exe: str = "game.exe", size: int = 10) -> Path:
    path = folder / exe
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


class MatcherTests(unittest.TestCase):
    def setUp(self):
        games = [(1, "I wanna A", ""), (2, "I wanna be the Guy", ""), (3, "I wanna B", ""),
                 (4, "I wanna Kill the Kamilia 3", ""), (5, "I wanna A", ""),
                 (6, "I Wanna be the Senbonzakura Acoustic Ver.", "")]
        self.matcher = Matcher([(i, n, normalize(n)) for i, n, _ in games])

    def test_normalize_ignores_case_spacing_and_width(self):
        self.assertEqual(normalize("I WANNA  Ａ"), normalize("iwanna a"))

    def test_version_suffixes_are_stripped(self):
        self.assertEqual(strip_suffixes("I wanna A v1.0"), "I wanna A")
        self.assertEqual(strip_suffixes("I wanna A_ver1.1.00"), "I wanna A")
        self.assertEqual(strip_suffixes("I wanna A (fixed)"), "I wanna A")
        self.assertEqual(strip_suffixes("I wanna A 1.02 eng"), "I wanna A")

    def test_folder_variants_match(self):
        for folder in ("IwannaA", "I WANNA A", "I wanna A v1.0"):
            top = self.matcher.candidates([folder])[0]
            self.assertIn(top["id"], (1, 5))
            self.assertEqual(top["score"], 1.0)

    def test_iwbt_abbreviation(self):
        self.assertEqual(self.matcher.candidates(["IWBTG"])[0]["id"], 2)

    def test_suffix_inside_real_title_still_matches(self):
        self.assertEqual(self.matcher.candidates(["I Wanna be the Senbonzakura Acoustic Ver"])[0]["id"], 6)

    def test_namesakes_need_checking(self):
        status, _ = judge(self.matcher.candidates(["I wanna A"]))
        self.assertEqual(status, "check")

    def test_symbols_break_ties(self):
        matcher = Matcher([(i, n, normalize(n)) for i, n in ((10, "I Wanna Kill The Kamilia 3"),
                                                            (11, "I Wanna Kill The Kamilia 3+"))])
        candidates = matcher.candidates(["I wanna kill the kamilia 3"])
        self.assertEqual(candidates[0]["id"], 10)
        self.assertEqual(judge(candidates)[0], "auto")
        candidates = matcher.candidates(["I wanna kill the kamilia 3+ v1.1"])
        self.assertEqual(candidates[0]["id"], 11)
        self.assertEqual(judge(matcher.candidates(["IwannaKillTheKamilia3"]))[0], "check")

    def test_exact_match_beats_close_sequel(self):
        matcher = Matcher([(i, n, normalize(n)) for i, n in ((20, "I wanna Love the Winter"),
                                                            (21, "I wanna Love the Winter 2"))])
        candidates = matcher.candidates(["I wanna Love the Winter 2"])
        self.assertEqual((candidates[0]["id"], judge(candidates)[0]), (21, "auto"))

    def test_unique_exact_match_is_automatic(self):
        status, _ = judge(self.matcher.candidates(["I wanna Kill the Kamilia 3 v1.1"]))
        self.assertEqual(status, "auto")

    def test_generic_exe_names_are_ignored(self):
        self.assertEqual(self.matcher.candidates(["game", "Game"]), [])


class NamingTests(unittest.TestCase):
    def test_invalid_characters_become_underscore(self):
        self.assertEqual(library.safe_folder_name('I wanna "be": the?/guy*'), "I wanna _be__ the__guy_")

    def test_trailing_dots_and_reserved_names(self):
        self.assertEqual(library.safe_folder_name("I wanna..."), "I wanna")
        self.assertEqual(library.safe_folder_name("CON"), "CON_")

    def test_author_added_for_namesakes(self):
        self.assertEqual(library.catalog_folder_name("I wanna A", ["Kid", "Boshy"], True), "I wanna A (Kid, Boshy)")
        self.assertEqual(library.catalog_folder_name("I wanna A", ["Kid"], False), "I wanna A")
        self.assertEqual(library.catalog_folder_name("I wanna A", ["A", "B", "C"], True), "I wanna A (A ほか)")


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_exe_ranking_prefers_game_over_tools(self):
        game = self.root / "IwannaA"
        make_game(game, "unins000.exe", 999)
        make_game(game, "IwannaA.exe", 50)
        make_game(game, "other.exe", 100)
        self.assertEqual(library.find_exes(game, "IwannaA")[0], "IwannaA.exe")
        self.assertNotIn("unins000.exe", library.find_exes(game))

    def test_gms_exe_with_data_win_ranks_first(self):
        game = self.root / "G"
        make_game(game, "big.exe", 999)
        make_game(game / "sub", "runner.exe", 5)
        (game / "sub" / "data.win").write_bytes(b"")
        self.assertEqual(library.find_exes(game)[0], str(Path("sub/runner.exe")))

    def test_classify_game_and_collection(self):
        make_game(self.root / "pack" / "A")
        make_game(self.root / "pack" / "B" / "inner")
        make_game(self.root / "single" / "inner")
        self.assertEqual(library.classify(self.root / "pack"), "collection")
        self.assertEqual(library.classify(self.root / "single"), "game")
        self.assertEqual(len(library.collection_members(self.root / "pack")), 2)

    def test_place_game_moves_into_title_folder(self):
        source = self.root / "dl" / "IwannaA"
        make_game(source)
        catalog = self.root / "Catalog"
        placed = library.place_game(source, catalog, "I wanna A", "move")
        self.assertEqual(placed, catalog / "I wanna A" / "IwannaA")
        self.assertTrue((placed / "game.exe").is_file())
        self.assertFalse(source.exists())

    def test_place_game_copy_keeps_source_and_avoids_overwrite(self):
        source = self.root / "dl" / "IwannaA"
        make_game(source)
        catalog = self.root / "Catalog"
        first = library.place_game(source, catalog, "I wanna A", "copy")
        second = library.place_game(source, catalog, "I wanna A", "copy")
        self.assertTrue(source.exists())
        self.assertNotEqual(first, second)
        self.assertEqual(second.name, "IwannaA (2)")

    def test_7z_with_lzma2_is_unpacked_and_a_broken_one_is_an_error(self):
        import subprocess
        source = self.root / "src" / "ゲーム"
        source.mkdir(parents=True)
        (source / "ゲーム.exe").write_bytes(b"MZ" * 5000)
        archive = self.root / "game.7z"
        subprocess.run([str(library._SEVENZIP), "a", "-m0=lzma2", str(archive), str(source)], check=True,
                       capture_output=True, creationflags=library._NO_WINDOW)
        out = self.root / "out7"
        library.extract_archive(archive, out)
        self.assertEqual((out / "ゲーム" / "ゲーム.exe").read_bytes(), b"MZ" * 5000)
        broken = self.root / "broken.7z"
        broken.write_bytes(archive.read_bytes()[:-40])
        with self.assertRaises(RuntimeError):
            library.extract_archive(broken, self.root / "outb")

    def test_a_password_the_maker_published_opens_the_archive(self):
        import subprocess
        self.assertEqual(library.published_passwords("https://x/(password=companion)I+Wanna+Ver+1.01.zip/file", "NAPG+-+password+=+napg.zip/file", "Games (Password is 29)", "I wanna pass the test"),
                         ["companion", "napg", "napg.zip", "29"])
        source = self.root / "src" / "Game"
        source.mkdir(parents=True)
        (source / "Game.exe").write_bytes(b"MZ" * 5000)
        for kind in ("zip", "7z"):
            archive = self.root / f"1.{kind}"
            subprocess.run([str(library._SEVENZIP), "a", "-pcompanion", str(archive), str(source)], check=True, capture_output=True, creationflags=library._NO_WINDOW)
            library.extract_archive(archive, self.root / f"ok-{kind}", passwords=["wrong", "companion"])
            self.assertEqual((self.root / f"ok-{kind}" / "Game" / "Game.exe").read_bytes(), b"MZ" * 5000)
            for passwords in (None, ["wrong"]):
                with self.assertRaises(library.PasswordNeeded):
                    library.extract_archive(archive, self.root / f"no-{kind}", passwords=passwords)

    def test_zip_extraction_handles_shift_jis_names_and_wrappers(self):
        import zipfile
        archive = self.root / "1200.zip"
        # Write the entry name as raw Shift_JIS without the UTF-8 flag, like Japanese zip tools do.
        class SjisInfo(zipfile.ZipInfo):
            def _encodeFilenameFlags(self):
                return self.filename.encode("cp932"), self.flag_bits

        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(SjisInfo("ゲーム/ゲーム.exe"), b"MZ")
            bundle.writestr("../evil.txt", b"no")
        out = self.root / "out"
        library.extract_archive(archive, out)
        self.assertTrue((out / "ゲーム" / "ゲーム.exe").is_file())
        self.assertFalse((self.root / "evil.txt").exists())
        self.assertEqual(library.extracted_root(out), out / "ゲーム")

    def test_readme_detection_and_text_encodings(self):
        game = self.root / "G"
        make_game(game)
        (game / "readme.txt").write_bytes("説明".encode("cp932"))
        (game / "options.ini").write_text("x")
        self.assertEqual(library.readme_files(game), ["readme.txt"])
        self.assertEqual(library.read_text(game / "readme.txt"), "説明")

    def test_place_game_refuses_catalog_inside_source(self):
        source = self.root / "games"
        make_game(source)
        with self.assertRaises(ValueError):
            library.place_game(source, source / "Catalog", "X", "move")


class LayoutTests(unittest.TestCase):
    """A folder named exactly like the title is not repeated inside the title folder."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.catalog = self.tmp / "Catalog"

    def place(self, inside: str, mode="move", top=None):
        source = self.tmp / "dl" / (top or inside.split("/")[0])
        make_game(self.tmp / "dl", inside)
        placed = library.place_game(source, self.catalog, "I wanna A", mode)
        return placed, sorted(p.relative_to(self.catalog).as_posix() for p in self.catalog.rglob("*.exe"))

    def test_same_name_goes_straight_in(self):
        for mode in ("move", "copy"):
            for path in ("I wanna A/I wanna A.exe", "I wanna A/I wanna A/I wanna A.exe"):
                with self.subTest(mode=mode, path=path):
                    placed, exes = self.place(path, mode)
                    self.assertEqual(exes, ["I wanna A/I wanna A.exe"])
                    self.assertEqual(placed, self.catalog / "I wanna A")
                    self.assertEqual((self.tmp / "dl" / "I wanna A").exists(), mode == "copy")
                    library.shutil.rmtree(self.catalog)
                    library.shutil.rmtree(self.tmp / "dl")

    def test_other_names_stay(self):
        self.assertEqual(self.place("I wanna A v1/I wanna A/I wanna A.exe")[1], ["I wanna A/I wanna A v1/I wanna A/I wanna A.exe"])
        library.shutil.rmtree(self.catalog)
        self.assertEqual(self.place("I Wanna A/a.exe")[1], ["I wanna A/I Wanna A/a.exe"])

    def test_second_version_never_mixes_with_the_first(self):
        self.place("I wanna A/I wanna A.exe")
        (self.catalog / "I wanna A" / "save1").write_bytes(b"mine")
        _, exes = self.place("I wanna A/I wanna A.exe")
        self.assertEqual(exes, ["I wanna A/I wanna A (2)/I wanna A.exe", "I wanna A/I wanna A.exe"])
        self.assertEqual((self.catalog / "I wanna A" / "save1").read_bytes(), b"mine")
        self.assertEqual(library.version_dir(self.catalog / "I wanna A", "I wanna A").name, "I wanna A (3)")

    def test_saves_of_a_flat_game_leave_other_versions_out(self):
        root = self.catalog / "I wanna A"
        make_game(root)
        make_game(root / "v2")
        for path in (root / "save1", root / "Data" / "save2", root / "v2" / "save1"):
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"s")
        found = library.find_save_files(root, self.tmp / "new", None, library.other_versions(root))
        self.assertEqual(sorted(Path(f["path"]).as_posix() for f in found), ["Data/save2", "save1"])


class DeathCountTests(unittest.TestCase):
    def play(self, state, *shown, seconds=1):
        for n in shown:
            state = library.count_deaths(state, n, seconds)
        return library.leave_deaths(state)

    def test_total_over_save_data(self):
        state = self.play({"total": 0, "max": 0, "ends": [], "last": None}, 0, 0, 1, 2, 3)
        self.assertEqual(state["total"], 3)
        state = self.play(state, 0, 3, 4, 5)             # the save is loaded again: 3 is not counted twice
        self.assertEqual(state["total"], 5)
        state = self.play(state, 0, 1, 2)                # new data: the count starts over, the total does not
        self.assertEqual(state["total"], 7)
        state = self.play(state, 0, 5, 6, 0, 2, 3)       # both saves in one session
        self.assertEqual(state["total"], 9)
        state = self.play(state, 6, 4, 5)                # quit without saving: deaths after it still count
        self.assertEqual(state["total"], 10)
        self.assertEqual(self.play(state, 30)["total"], 34)  # played elsewhere up to 30 (6 was the most seen)

    def test_first_reading_of_an_old_save(self):
        state = self.play({"total": 0, "max": 0, "ends": [], "last": None}, 0, 1234, 1235)
        self.assertEqual(state["total"], 1235)

    def test_title_forms(self):
        for title, n in (("A Death[1]:1111", 1111), ("A Deaths: 12", 12), ("A Death -- [2222]", 2222), ("A D[3333]", 3333),
                         ("A Death : 4444", 4444), ("I wanna be the Deathless", None)):
            self.assertEqual(library.title_stats(title)[0], n, title)

    def test_death_time_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(library.death_slots(Path(tmp)))
            file = Path(tmp) / "DeathTime"
            file.write_bytes(bytes.fromhex("000000010000000900000002"))  # as I wanna be the Machinary writes it
            self.assertEqual(library.death_slots(Path(tmp)), [1])
            file.write_bytes(b"".join(n.to_bytes(4, "big") for n in (5, 100, 0, 0, 300, 9)))
            self.assertEqual(library.death_slots(Path(tmp)), [5, 0, 300])

    def test_session_from_the_file(self):
        from cherryshelf.api import DeathCounter
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "db.sqlite3")
            try:
                oid = db.add_owned(None, "A", tmp, "a.exe")
                write = lambda *n: (Path(tmp) / "DeathTime").write_bytes(b"".join(v.to_bytes(4, "big") for v in n))
                write(5, 100, 0, 0, 0, 0)
                counter = DeathCounter(db, oid, Path(tmp))
                write(7, 100, 0, 0, 0, 0)
                counter.look(["A"])
                counter.finish()
                self.assertEqual((db.owned(oid)["deaths"], db.owned(oid)["deaths_total"]), (7, 7))
                counter = DeathCounter(db, oid, Path(tmp))
                write(0, 0, 3, 9, 0, 0)  # slot 1 started over, three deaths in slot 2
                counter.finish()
                self.assertEqual(db.owned(oid)["deaths_total"], 10)
            finally:
                db.close()

    def test_session_from_the_title(self):
        from cherryshelf.api import DeathCounter
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "db.sqlite3")
            try:
                oid = db.add_owned(None, "A", tmp, "a.exe")
                db.update_owned(oid, deaths=1)  # read by an older version of the app
                counter = DeathCounter(db, oid, Path(tmp))
                for title in ("A Deaths: 0", "A Deaths: 1", "A Deaths: 2 Time: 0:01"):
                    counter.look([title])
                counter.finish()
                row = db.owned(oid)
                self.assertEqual((row["deaths"], row["deaths_total"], row["game_time"]), (2, 2, "0:01"))
            finally:
                db.close()

    def clock_session(self, db, oid, folder, titles):
        """One session with a title every second -> (its seconds by the game's clock, those of all save data)."""
        from unittest import mock
        from cherryshelf import api
        with mock.patch.object(api.time, "monotonic") as now:
            now.return_value = 100.0
            counter = api.DeathCounter(db, oid, Path(folder))
            for title in titles:
                now.return_value += 1
                counter.look([title])
            counter.finish()
        return counter.played, db.owned(oid)["clock_total"]

    def test_the_games_own_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "db.sqlite3")
            try:
                oid = db.add_owned(None, "A", tmp, "a.exe")
                db.add_play_time(oid, 500)
                self.assertEqual(self.clock_session(db, oid, tmp, ["A"] * 9), (None, None))
                self.assertEqual(db.owned(oid)["play_seconds"], 500)  # it shows no time: how long it was open
                clock = lambda a, b: [f"A Time: 0:{n // 60:02}:{n % 60:02}" for n in range(a, b)]
                self.assertEqual(self.clock_session(db, oid, tmp, clock(0, 1) * 5 + clock(1, 31)), (30, 30))
                self.assertEqual(db.owned(oid)["play_seconds"], 30)
                # the title screen, then the save as it was left: only what is played now is added
                self.assertEqual(self.clock_session(db, oid, tmp, clock(0, 1) * 3 + clock(30, 41)), (10, 40))
                self.assertEqual(self.clock_session(db, oid, tmp, clock(0, 1) * 2 + clock(40, 41) * 9), (0, 40))  # a look at the menu
                self.assertEqual(self.clock_session(db, oid, tmp, clock(0, 21)), (20, 60))  # new save data
                self.assertEqual(self.clock_session(db, oid, tmp, clock(100, 111)), (10, 130))  # an old save this app never saw
                db.reset_play_record(oid)
                self.assertEqual(db.owned(oid)["play_seconds"], 0)
            finally:
                db.close()

    def test_the_games_own_time_from_the_file(self):
        from cherryshelf.api import DeathCounter
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "db.sqlite3")
            try:
                oid = db.add_owned(None, "A", tmp, "a.exe")
                write = lambda *n: (Path(tmp) / "DeathTime").write_bytes(b"".join(v.to_bytes(4, "big") for v in n))
                write(5, 100, 0, 0, 1, 50)
                for change, expected in (((6, 130, 0, 0, 1, 50), (30, 180)), ((6, 130, 2, 9, 1, 50), (9, 189))):
                    counter = DeathCounter(db, oid, Path(tmp))
                    write(*change)
                    counter.finish()
                    self.assertEqual((counter.played, db.owned(oid)["clock_total"]), expected)
            finally:
                db.close()

    def test_an_older_database_begins_with_the_last_time(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "db.sqlite3"
            db = Database(file)
            oid = db.add_owned(None, "A", tmp, "a.exe")
            db.update_owned(oid, game_time="0:02:13")
            db.add_play_time(oid, 160)
            db.close()
            old = sqlite3.connect(file)
            for column in ("clock_total", "clock_max"):
                old.execute(f"ALTER TABLE owned DROP COLUMN {column}")
            old.commit()
            old.close()
            db = Database(file)
            self.assertEqual([db.owned(oid)[k] for k in ("play_seconds", "clock_max", "open_seconds")], [133, 133, 160])
            db.close()


class ProgramTests(unittest.TestCase):
    def test_java_programs_and_shortcuts_are_found(self):
        from cherryshelf.winutil import _match_programs
        kps, obs, link, other = r"E:\T\KeysPerSecond-v8.9.exe", r"C:\obs\obs64.exe", r"C:\d\obs.lnk", r"C:\x\other.exe"
        lines = [r"C:\OBS\obs64.exe", r'java|"C:\java\javaw.exe" -classpath "E:\T\KeysPerSecond-v8.9.exe;lib\a.jar" Main',
                 rf"link|{link}|{obs}"]
        self.assertEqual(_match_programs([kps, obs, link, other], lines), {kps, obs, link})


class SyncWindowTests(unittest.TestCase):
    def test_year_windows_leave_no_gap(self):
        from cherryshelf.df_api import _year_windows
        windows = _year_windows(2008)
        self.assertEqual(windows[0], ("1900-01-01", "2008-01-01"))
        for (_, end), (start, _) in zip(windows, windows[1:]):
            self.assertEqual(end, start)  # Dec 31 afternoon was lost when a window ended at "YYYY-12-31"


class LinkKindTests(unittest.TestCase):
    def test_link_kinds(self):
        from cherryshelf.fa_api import link_kind
        self.assertEqual(link_kind("https://file.fangame-archive.com/Game/1.rar"), "direct")
        self.assertEqual(link_kind("https://example.com/files/game.zip"), "direct")
        self.assertEqual(link_kind("https://www.mediafire.com/file/abc"), "external")
        self.assertEqual(link_kind(""), "")


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.sqlite3")
        self.db.upsert_df_games([
            {"id": 1, "name": "I wanna A", "authors": ["Kid"], "rating": 8.5, "difficulty": 40, "rating_count": 3},
            {"id": 2, "name": "I WANNA A", "authors": ["Boshy"], "rating": None, "difficulty": None},
            {"id": 3, "name": "100% Fruit", "authors": ["Pat_Q"], "rating": 5.0, "difficulty": 10},
            {"id": 4, "name": "I wanna A+", "authors": ["X"]},
        ])

    def tearDown(self):
        self.db.conn.close()
        self.tmp.cleanup()

    def test_namesakes(self):
        self.assertEqual(self.db.df_namesakes(1), [2])
        self.assertEqual(self.db.df_namesakes(3), [])

    def test_search_escapes_wildcards_and_marks_owned(self):
        games, total = self.db.search_df({"query": "100%"})
        self.assertEqual((total, games[0]["id"]), (1, 3))
        games, total = self.db.search_df({"query": "Pat_"})
        self.assertEqual(total, 1)
        self.db.add_owned(1, "I wanna A", "C:/x/I wanna A", "a.exe")
        games, total = self.db.search_df({"scope": "owned"})
        self.assertEqual([g["id"] for g in games], [1])
        games, total = self.db.search_df({"scope": "unplayed"})
        self.assertEqual([g["id"] for g in games], [1])
        owned_id = self.db.owned_by_df(1)[0]["id"]
        self.db.record_launch(owned_id)
        self.assertEqual(self.db.search_df({"scope": "unplayed"})[1], 0)

    def test_score_filters_and_clear_marks(self):
        games, _ = self.db.search_df({"rating_min": 6})
        self.assertEqual([g["id"] for g in games], [1])
        self.db.set_user_list("clear", [1])
        games, _ = self.db.search_df({"clear": "uncleared", "rating_min": 1})
        self.assertEqual([g["id"] for g in games], [3])

    def test_fa_link_tags_and_size(self):
        self.db.replace_fa_games([{"id": 900, "df_id": 3, "title": "100% Fruit v1.1", "tags": ["Needle"],
                                   "url": "https://file.fangame-archive.com/Game/900.zip", "file_size": 1234,
                                   "screenshots": ["https://x/a.png"]}])
        game = self.db.df_game(3)
        self.assertEqual((game["size"], game["fa_screenshots"]), (1234, ["https://x/a.png"]))
        self.assertEqual([g["id"] for g in self.db.search_df({"tag": "needle"})[0]], [3])
        self.assertEqual([g["id"] for g in self.db.search_df({"download": "direct"})[0]], [3])
        self.db.set_df_tags(3, [{"name": "Trap", "count": 2}])
        ids = lambda **f: sorted(g["id"] for g in self.db.search_df(f)[0])
        everything = ids()
        self.assertEqual(ids(tags=["needle", "TRAP"]), [3])
        self.assertEqual(ids(tags=["needle", "boss"]), [])
        self.assertEqual(ids(not_tags=["Trap"]), [i for i in everything if i != 3])
        self.assertEqual(ids(tags=["needle"], not_tags=["trap"]), [])
        self.assertEqual(ids(tags=[], not_tags=[""]), everything)
        self.db.upsert_df_games([{"id": 3, "name": "100% Fruit", "authors": ["Pat_Q"]}])
        self.assertEqual(self.db.df_game(3)["size"], 1234)  # link survives a DF refresh

    def test_release_years_and_review_order(self):
        self.db.upsert_df_games([{"id": i, "name": f"Year {i}", "authors": [], "date_created": date, "rating_count": n}
                                 for i, date, n in ((101, "2014-12-31", 5), (102, "2015-01-01", 40), (103, "2016-12-31", 0), (104, "", 9))])
        ids = lambda sort="date", **f: [g["id"] for g in self.db.search_df({"query": "Year", **f}, sort)[0]]
        self.assertEqual(ids(year="2015"), [102])
        self.assertEqual(ids(year="2016", month="12"), [103])
        self.assertEqual(ids(year="2016", month="1"), [])
        self.assertEqual(sorted(ids(month="12")), [101, 102, 103, 104])  # a month alone means nothing
        self.assertEqual([y for y in self.db.release_years() if y in (2014, 2015, 2016)], [2016, 2015, 2014])
        self.assertEqual(ids("count"), [102, 104, 101, 103])

    def test_groups(self):
        group = self.db.add_group("Needle", "#123456")
        owned_id = self.db.add_owned(1, "I wanna A", r"C:\Old Shelf\Catalog\I wanna A", "a.exe")
        other = self.db.add_group("Hard", "#123456")
        tags = lambda: self.db.list_owned()[0]["groups"]
        for number in (group, other, group):
            self.db.tag([owned_id], number, True)
        self.assertEqual((tags(), [g["count"] for g in self.db.groups()]), ([group, other], [1, 1]))
        self.db.tag([owned_id], group, False)
        self.assertEqual(tags(), [other])
        self.db.delete_group(other)
        self.assertEqual((tags(), self.db.owned(owned_id)["title"]), ([], "I wanna A"))
        self.db.tag([owned_id], group, True)
        self.db.untag([owned_id])
        self.assertEqual(tags(), [])

    def test_the_folder_a_game_was_in_becomes_its_tag(self):
        group = self.db.add_group("Needle", "#123456")
        owned = self.db.add_owned(1, "I wanna A", "C:/A", "a.exe")
        self.db.conn.execute("UPDATE owned SET group_id = ? WHERE id = ?", (group, owned))
        self.db.conn.commit()
        old = {**self.db.export_catalog(), "owned_groups": []}  # a backup from before
        self.db._tags_from_folders()
        self.assertEqual(self.db.list_owned()[0]["groups"], [group])
        self.db.import_catalog(old)
        self.assertEqual(self.db.list_owned()[0]["groups"], [group])

    def test_packs_among_the_tags(self):
        a = self.db.add_group("A", "#123456")
        self.db.keep_pack_groups({"clear": ("FSR Adv", "#d7263d"), "nhof": ("NHoF", "#e08a1e")})
        clear, nhof = (next(g["id"] for g in self.db.groups() if g["pack"] == p) for p in ("clear", "nhof"))
        self.db.update_group(clear, "Mine", None)
        self.assertTrue(self.db.place_group(nhof, None, a))
        self.db.add_set("S", "#123456", [a, clear])
        self.assertEqual(self.tree(), "NHoF S* -A Mine")
        owned = self.db.add_owned(1, "I wanna A", "C:/A", "a.exe")
        self.db.tag([owned], clear, True)  # its games come from the list
        self.assertEqual(self.db.list_owned()[0]["groups"], [])
        self.db.keep_pack_groups({"clear": ("FSR Adv", "#d7263d")})
        self.assertEqual(self.tree(), "S* -A Mine")

    def test_a_release_is_never_later_than_the_day_a_site_has(self):
        self.db.upsert_df_games([{"id": i, "name": f"I wanna {i}", "date_created": d} for i, d in ((80, "2026-12-11"), (81, "2026-12-15"), (82, "2000-01-01"), (83, "2026-12-01"))])
        self.db.replace_fa_games([{"id": i, "df_id": i, "title": "x", "url": "", "release_date": d} for i, d in ((80, "2026-12-14"), (81, "2020-05-05"), (82, "2019-01-02"), (83, ""))])
        self.assertEqual([self.db.df_game(i)["release"] for i in (80, 81, 82, 83)], ["2026-12-11", "2020-05-05", "2019-01-02", "2026-12-01"])

    def test_the_number_of_reviews(self):
        self.db.upsert_df_games([{"id": 70, "name": "I wanna Z", "rating_count": 6}])
        self.assertIn(70, self.db.uncounted(99))
        self.db.count_reviews(70, 3)
        self.assertEqual((self.db.df_game(70)["hidden_count"], 70 in self.db.uncounted(99)), (3, False))
        self.db.set_hidden_counts({"70": 2})
        self.assertEqual(self.db.hidden_counts(), {"70": 2})

    def tree(self):
        return " ".join("-" * g["depth"] + g["name"] + ("*" if g["is_set"] else "") for g in self.db.groups())

    def test_groups_of_folders(self):
        a, b, c = (self.db.add_group(n, "#123456") for n in "ABC")
        self.assertFalse(self.db.place_group(a, b))  # a folder holds no folders
        s = self.db.add_set("S", "#123456", [b, c, 999])
        self.assertEqual(self.tree(), "A S* -B -C")
        self.assertTrue(self.db.place_group(a, s, c))
        self.assertEqual(self.tree(), "S* -B -A -C")
        self.db.place_group(c, s, a)
        self.assertEqual(self.tree(), "S* -B -C -A")
        t = self.db.add_set("T", "#123456", [a])  # out of the other group, in its place
        self.assertEqual(self.tree(), "T* -A S* -B -C")
        self.assertFalse(self.db.place_group(t, s))  # no groups in groups
        self.assertTrue(self.db.place_group(s, None, t))
        self.assertTrue(self.db.place_group(b, None))
        self.assertEqual(self.tree(), "S* -C T* -A B")
        owned = self.db.add_owned(1, "I wanna A", r"C:\Old Shelf\Catalog\I wanna A", "a.exe")
        self.db.tag([owned], c, True)
        saved = self.db.export_catalog()
        self.db.delete_group(s)  # its folders stay, with their games
        self.assertEqual(self.tree(), "C T* -A B")
        self.assertEqual(self.db.list_owned()[0]["groups"], [c])
        self.db.import_catalog(saved)
        self.assertEqual(self.tree(), "S* -C T* -A B")

    def test_folders_in_folders_become_groups(self):
        a, b, c, d, e = (self.db.add_group(n, "#123456") for n in "ABCDE")
        owned = self.db.add_owned(1, "I wanna A", r"C:\Old Shelf\Catalog\I wanna A", "a.exe")
        self.db.tag([owned], d, True)
        self.db.conn.execute("UPDATE groups SET parent = ? WHERE id IN (?, ?)", (a, b, d))
        self.db.conn.execute("UPDATE groups SET parent = ? WHERE id = ?", (d, c))
        self.assertEqual(self.tree(), "A -B -D --C E")
        self.db._tidy_groups()
        self.assertEqual(self.tree(), "A* -B -D -C E")
        self.db.conn.execute("UPDATE groups SET parent = ? WHERE id = ?", (d, e))
        self.db.conn.execute("UPDATE groups SET parent = NULL WHERE id = ?", (d,))
        self.db._tidy_groups()  # D has a game: it stays a folder in a group of its name
        self.assertEqual(sorted(self.tree().split(" ")), sorted("A* -B -C D* -D -E".split(" ")))
        self.assertEqual(self.db.list_owned()[0]["groups"], [d])
        before = self.tree()
        self.db._tidy_groups()
        self.assertEqual(self.tree(), before)
        self.db.conn.execute("UPDATE groups SET parent = ? WHERE id = ?", (b, a))  # damaged: inside each other
        self.db._tidy_groups()
        self.assertEqual({g["name"] for g in self.db.groups()}, set("ABCDE"))

    def test_unrated_games_sort_last(self):
        games, _ = self.db.search_df({}, sort="rating", direction="asc")
        self.assertEqual(games[-1]["id"], 2)

    def test_settings_default_and_validate(self):
        self.assertEqual(self.db.settings()["register_mode"], "move")
        self.assertEqual(self.db.save_settings({"register_mode": "bogus"})["register_mode"], "move")
        self.assertEqual(self.db.save_settings({"register_mode": "copy"})["register_mode"], "copy")


class DraftStateTests(unittest.TestCase):
    def test_a_draft_taken_to_df_is_no_longer_unfinished(self):
        from unittest import mock
        from cherryshelf.api import Api
        meta = {}
        api = Api.__new__(Api)
        api._db = mock.Mock(get_meta=meta.get, set_meta=meta.__setitem__)
        api._df_window = mock.Mock()
        draft = {"rating": 7, "difficulty": None, "comment": "a", "tags": "Needle"}
        self.assertFalse(api._has_draft(5))
        api.save_review_draft(5, draft)
        self.assertTrue(api._has_draft(5))
        api.review_on_df(5, draft)
        self.assertFalse(api._has_draft(5))
        url, script = api._df_window.call_args[0][:2]
        self.assertTrue(url.endswith("/game/5") and '"comment": "a"' in script)
        api.save_review_draft(5, draft)
        self.assertTrue(api._has_draft(5))


class CropTests(unittest.TestCase):
    def test_the_chosen_part_is_cut_as_16_9(self):
        from PIL import Image
        from cherryshelf import screenshots
        image = Image.new("RGB", (800, 608))
        image.paste((255, 0, 0), (0, 0, 800, 100))
        self.assertEqual(screenshots.crop_16x9(image).size, (800, 450))
        top = screenshots.crop_16x9(image, [0, 0, 1])
        self.assertEqual((top.size, top.getpixel((5, 5))), ((800, 450), (255, 0, 0)))
        self.assertEqual(screenshots.crop_16x9(image, [.9, .9, .5]).size, (400, 225))  # kept inside
        self.assertEqual(screenshots.crop_16x9(image, [-1, 5, 9]).size, (800, 450))


class ArchiveVersionTests(unittest.TestCase):
    def test_old_versions_in_the_list_match_the_plain_title(self):
        # Fangame Library keeps old builds as "<title> v1.0.0 (Old version)" with no DF id.
        m = Matcher([(1, "I wanna Love the Winter 2", normalize("I wanna Love the Winter 2")),
                     (2, "I wanna Love the Winter 2 v1.0.0 (Old version)", normalize("I wanna Love the Winter 2 v1.0.0 (Old version)")),
                     (3, "I wanna Love the Winter", normalize("I wanna Love the Winter"))])
        found = {c["id"]: c["score"] for c in m.candidates(["I wanna Love the Winter 2"])}
        self.assertEqual(found[1], 1.0)
        self.assertEqual(found[2], 1.0)
        self.assertLess(found[3], 1.0)


class ExtendedTitleTests(unittest.TestCase):
    def test_title_with_more_words_is_offered_but_not_sequels(self):
        m = Matcher([(1, "I wanna A", ""), (2, "I wanna A old version but with boss", ""), (3, "I wanna A 2", ""),
                     (4, "I wanna A II", ""), (5, "I wanna A Remake", ""), (6, "I wanna AB", "")])
        self.assertEqual(m.extended("I wanna A"), [2])


class ScreenshotTests(unittest.TestCase):
    def test_crop_is_the_largest_centred_16x9(self):
        from PIL import Image
        from cherryshelf.screenshots import crop_16x9
        for size, expect in (((800, 608), (800, 450)), ((1920, 1080), (1920, 1080)), ((1000, 400), (704, 396))):
            out = crop_16x9(Image.new("RGB", size))
            self.assertEqual(out.size, expect)
            self.assertEqual(out.size[0] * 9, out.size[1] * 16)

    def test_hotkey_parsing(self):
        from cherryshelf.screenshots import MOD_CONTROL, MOD_SHIFT, parse_hotkey
        self.assertEqual(parse_hotkey("F11"), (0, 0x7A))
        self.assertEqual(parse_hotkey("Ctrl+Shift+S"), (MOD_CONTROL | MOD_SHIFT, ord("S")))
        self.assertEqual(parse_hotkey("PrintScreen"), (0, 0x2C))
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+")


class ReviewTests(unittest.TestCase):
    def test_owner_comment_comes_from_owner_bio_object(self):
        from unittest import mock
        from cherryshelf import df_api
        data = {"id": 5, "name": "BigKid", "author": ["x"], "owner_bio": None, "dateCreated": "2026-11-12T13:56:06.000Z",
                "ownerBio": {"id": 9, "comment": "[b]Original Remark from Creator[/b]\n\nhello", "user_name": "bot",
                             "owner_review": 1, "tags": [{"name": "Boss"}], "like_count": 0, "date_created": "2026-11-24"},
                "ratings": {}, "reviews": [], "tags": [], "screenshots": []}
        with mock.patch.object(df_api, "_get", return_value=data):
            game = df_api.fetch_detail(5)
        self.assertIn("hello", game["owner_comment"]["comment"])
        self.assertEqual(game["owner_comment"]["tags"], ["Boss"])

    def test_reviews_sorted_by_likes(self):
        from unittest import mock
        from cherryshelf import df_api
        rows = [{"id": i, "user_name": f"u{i}", "comment": "c", "like_count": likes, "date_created": f"2020-01-0{i}"}
                for i, likes in enumerate([0, 5, 2, 5], start=1)]
        with mock.patch.object(df_api, "_get", return_value=rows):
            out = df_api.fetch_all_reviews(1)
        self.assertEqual([r["id"] for r in out], [4, 2, 3, 1])

    def test_screenshot_index_takes_newest_approved(self):
        from unittest import mock
        from cherryshelf import df_api
        rows = [{"id": 10, "game_id": 1, "approved": True, "removed": False},
                {"id": 12, "game_id": 1, "approved": True, "removed": False},
                {"id": 15, "game_id": 1, "approved": None, "removed": False},   # waiting for approval
                {"id": 20, "game_id": 2, "approved": False, "removed": False},  # rejected
                {"id": 30, "game_id": 3, "approved": True, "removed": True}]
        with mock.patch.object(df_api, "_get", return_value=rows):
            index = df_api.fetch_screenshot_index()
        self.assertEqual(index, {1: df_api.screenshot_url(1, 12)})

    def test_user_reviews_keep_game_and_scale(self):
        from unittest import mock
        from cherryshelf import df_api
        page = [{"id": 1, "game_id": 7, "user_id": 3, "rating": 85, "difficulty": 40, "comment": ""}]
        with mock.patch.object(df_api, "_get", return_value=page):
            out = df_api.fetch_user_reviews(3)
        self.assertEqual((out[0]["game_id"], out[0]["rating"], out[0]["difficulty"]), (7, 8.5, 40))


class WikiUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_latest_note_takes_newest_dated_block(self):
        from cherryshelf import wiki_api
        remark = "intro\n\n- 2026/10/06 -\nVer3.5\n- 2026/12/03 -\nVer4.0 fixes\nmore"
        self.assertEqual(wiki_api.latest_note(remark), {"date": "2026-12-03", "text": "Ver4.0 fixes\nmore"})
        self.assertEqual(wiki_api.latest_note("2021/06/29 a\n\n2026/12/03 link only")["date"], "2026-12-03")
        self.assertEqual(wiki_api.latest_note("no dates here")["date"], "")

    def test_version_numbers_of_an_update(self):
        from cherryshelf.wiki_api import installed_version, new_version
        mf = "https://www.mediafire.com/file/abc/"
        for url, note, name, want in [
            (mf + "Muri_Exhibition_Ver_0.94.7z/file", "", "Muri Exhibition", "0.94"),
            (mf + "I+wanna+Return+ver1.3.zip/file", "ver1.2", "", "1.3"),
            (mf + "Happil+0.6.1+EZ(V1.02).zip/file", "", "", "1.02"),
            (mf + "sleepy_screens_1.02.zip/file", "", "", "1.02"),
            ("https://mega.nz/file/A3dygYwA#v3-x", "Ver 8.52→Ver 8.74", "", "8.74"),
            (mf + "Asteroid.zip/file", "バージョン1.4.0に更新しました。", "", "1.4.0"),
            ("https://drive.google.com/file/d/1v2/view", "bug fixes", "Needles v2.0", "2.0"),
            (mf + "v4jwe5v59fupcho", "3 stages, 100 needles", "I wanna be the 100", ""),
            ("", "", "", ""),
        ]:
            self.assertEqual(new_version(url, note, name), want, (url, note, name))
        for exe, want in [
            ("Muri Exhibition Ver 0.93\\Muri Exhibition Ver 0.93.exe", "0.93"),
            ("Octophobia_1.2\\I Wanna Be The Octophobia.exe", "1.2"),
            ("I wanna get the rainbow feather ver1.02\\a\\b.exe", "1.02"),
            ("I wanna challenge 100 trials!!\\I wanna challenge 100 trials!!.exe", ""), ("Winter2.exe", ""), (None, ""),
        ]:
            self.assertEqual(installed_version(exe), want, exe)

    def test_edited_entry_with_the_same_version_is_still_told(self):
        from types import SimpleNamespace
        from cherryshelf import fa_api
        from cherryshelf.api import Api
        db = Database(self.root / "t.sqlite3")
        db.replace_fa_games([fa_api.normalize_game({"id": 1, "title": "A", "source": [{"type": "df", "id": 10}, {"type": "wiki", "id": 500}]})])
        owned = db.add_owned(10, "A", str(self.root / "A"), "A Ver1.2\\a.exe")
        fake = SimpleNamespace(_db=db)
        game = {"id": 500, "name": "A", "url": "https://x.test/A_ver1.2.zip", "broken_link": False, "remark": "",
                "created_at": "", "updated_at": "2099-01-01T00:00:00Z"}
        self.assertEqual(Api._wiki_apply(fake, [game]), 1)  # the file may have changed: the person decides
        self.assertEqual(Api._wiki_apply(fake, [{**game, "url": "https://x.test/A_ver1.3.zip", "updated_at": "2099-01-02T00:00:00Z"}]), 1)
        self.assertEqual(db.get_meta("wiki_updates")[str(owned)]["version"], "1.3")
        self.assertEqual(Api._update_versions(db.owned(owned), db.get_meta("wiki_updates")[str(owned)]), {"old": "1.2", "new": "1.3"})
        db.conn.close()

    def test_update_found_only_after_the_game_was_added(self):
        from types import SimpleNamespace
        from cherryshelf import fa_api
        from cherryshelf.api import Api
        db = Database(self.root / "t.sqlite3")
        db.replace_fa_games([fa_api.normalize_game({"id": 1, "title": "A", "source": [{"type": "df", "id": 10}, {"type": "wiki", "id": 500}]})])
        owned = db.add_owned(10, "A", str(self.root / "A"), "A\\a.exe")
        db.conn.execute("UPDATE owned SET added_at = '2026-12-01T12:00:00' WHERE id = ?", (owned,))
        db.conn.commit()
        fake = SimpleNamespace(_db=db)
        game = {"id": 500, "name": "A", "url": "u", "broken_link": False, "remark": "- 2026/12/05 -\nfix",
                "created_at": "", "updated_at": "2026-11-20T00:00:00Z"}
        self.assertEqual(Api._wiki_apply(fake, [game]), 0)  # changed before it was added
        self.assertEqual(Api._wiki_apply(fake, [{**game, "updated_at": "2026-12-05T00:00:00Z"}]), 1)
        self.assertEqual(Api._wiki_apply(fake, [{**game, "updated_at": "2026-12-05T00:00:00Z"}]), 0)  # already known
        self.assertEqual(db.get_meta("wiki_updates")[str(owned)]["note"], "fix")
        Api.wiki_dismiss(fake, owned)
        self.assertEqual(db.get_meta("wiki_updates"), {})
        self.assertEqual(Api._wiki_apply(fake, [{**game, "updated_at": "2026-12-05T00:00:00Z"}]), 0)  # dismissed
        db.conn.close()

    def test_downloaded_copy_compared_by_file_date(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from unittest import mock
        from cherryshelf import fa_api, wiki_api
        from cherryshelf.api import Api
        db = Database(self.root / "t.sqlite3")
        db.replace_fa_games([fa_api.normalize_game({"id": 1, "title": "A", "source": [{"type": "df", "id": 10}, {"type": "wiki", "id": 500}]})])
        owned = db.add_owned(10, "A", str(self.root / "A"), "A\\a.exe")  # added now
        events = []
        import threading
        fake = SimpleNamespace(_db=db, _wiki_lock=threading.Lock(), _emit=events.append)
        fake._wiki_apply = lambda games: Api._wiki_apply(fake, games)
        game = {"id": 500, "name": "A", "url": "u", "broken_link": False, "remark": "- 2026/11/30 -\nv2",
                "created_at": "", "updated_at": "2026-11-30T00:00:00Z"}
        # the archive stored an older file: the newer version in the wiki's list is an update
        Api._wiki_after_download(fake, owned, datetime(2026, 10, 1, tzinfo=timezone.utc))
        self.assertEqual(Api._wiki_apply(fake, [game]), 1)
        self.assertIn(str(owned), db.get_meta("wiki_updates"))
        # a file newer than the wiki change is not an update
        Api.wiki_dismiss(fake, owned)
        db.set_meta("wiki_ack", {})
        Api._wiki_after_download(fake, owned, datetime(2026, 12, 15, tzinfo=timezone.utc))
        self.assertEqual(Api._wiki_apply(fake, [game]), 0)
        self.assertEqual(db.get_meta("wiki_updates"), {})
        db.conn.close()

    def test_save_files_found_and_copied_with_backup(self):
        import os, time
        old, new, backup = self.root / "v1", self.root / "v2", self.root / "bk"
        (old / "Data").mkdir(parents=True)
        new.mkdir()
        (old / "game.exe").write_bytes(b"MZ")
        (old / "bgm.ogg").write_bytes(b"x")
        (old / "Data" / "save1").write_bytes(b"s1")
        (old / "config.ini").write_text("x")
        (old / "readme.txt").write_text("x")
        (new / "config.ini").write_text("new")
        added = time.time() - 3600
        for f in (old / "game.exe", old / "bgm.ogg", old / "Data" / "save1", old / "readme.txt"):
            os.utime(f, (added - 100, added - 100))
        found = {f["path"]: f for f in library.find_save_files(old, new, added)}
        self.assertEqual(set(found), {str(Path("Data/save1")), "config.ini"})
        self.assertEqual(found["config.ini"]["why"], "written")
        self.assertTrue(found["config.ini"]["exists"])
        self.assertEqual(library.copy_saves(old, new, list(found) + ["../evil"], backup), 2)
        self.assertEqual((new / "Data" / "save1").read_bytes(), b"s1")
        self.assertEqual((new / "config.ini").read_text(), "x")
        self.assertEqual((backup / "new-before" / "config.ini").read_text(), "new")
        self.assertEqual((old / "config.ini").read_text(), "x")  # the old version is untouched


class RecordAuthorBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "t.sqlite3")
        self.addCleanup(self.db.close)

    def test_title_stats(self):
        self.assertEqual(library.title_stats("I wanna be the X - Deaths: 120 Time: 1:02:33"), (120, "1:02:33"))
        self.assertEqual(library.title_stats("I wanna Y Death[7] Time[0:05]"), (7, "0:05"))
        self.assertEqual(library.title_stats("I wanna Z 死亡回数：15 時間：0:1:2"), (15, "0:1:2"))
        self.assertEqual(library.title_stats("I wanna kill the time 2"), (None, ""))

    def test_record_follows_relink_and_survives_removal(self):
        owned = self.db.add_owned(None, "A", "C:/x/A", None)
        self.db.save_record(f"own:{owned}", memo="hello", deaths=5)
        self.db.save_record(f"own:{owned}", cleared_at="2026-12-21")
        self.db.update_owned(owned, df_id=10)
        self.db.move_record(f"own:{owned}", "df:10")
        self.db.remove_owned(owned)
        record = self.db.record("df:10")
        self.assertEqual((record["memo"], record["deaths"], record["cleared_at"]), ("hello", 5, "2026-12-21"))
        self.db.save_record("df:10", memo="", deaths=None, cleared_at="")
        self.assertEqual(self.db.records(), {})

    def test_authors_match_whole_names(self):
        self.db.upsert_df_games([{"id": 1, "name": "A", "authors": ["キタミ"]}, {"id": 2, "name": "B", "authors": ["Kitami", "X"]},
                                 {"id": 3, "name": "C", "authors": ["キタミさん"]}])
        self.assertEqual({g["id"] for g in self.db.games_by_authors(["キタミ"])}, {1})
        self.assertEqual({g["id"] for g in self.db.games_by_authors(["キタミ", "kitami"])}, {1, 2})

    def _api(self):
        from types import SimpleNamespace
        from cherryshelf.api import Api
        catalog = self.root / "Catalog"
        catalog.mkdir(exist_ok=True)
        fake = SimpleNamespace(_db=self.db, _hotkey=SimpleNamespace(start=lambda key: True), _catalog_root=lambda: catalog,
                               _backups=lambda: self.root / "backups", _wallpapers=lambda: self.root / "wallpapers",
                               _shots_root=lambda: self.root / "Screenshots")
        fake._write_backup = lambda *a: Api._write_backup(fake, *a)
        fake._aliases_of = lambda names: Api._aliases_of(fake, names)
        return Api, fake, catalog

    def test_alias_merge_and_split(self):
        Api, fake, _ = self._api()
        Api.author_merge(fake, "A", "B")
        Api.author_merge(fake, "B", "C")
        self.assertEqual(set(Api._aliases_of(fake, ["a"])), {"a", "A", "B", "C"})
        Api.author_split(fake, "B")
        self.assertEqual(set(Api._aliases_of(fake, ["A"])), {"A", "C"})

    def test_backup_round_trip(self):
        import zipfile
        Api, fake, catalog = self._api()
        (catalog / "A").mkdir()
        shots = self.root / "Screenshots" / "A"
        shots.mkdir(parents=True)
        (shots / "1.png").write_bytes(b"one")
        group = self.db.add_group("G", "#fff")
        owned = self.db.add_owned(10, "A", r"Z:\\old\\Catalog\\A", "a.exe")
        self.db.tag([owned], group, True)
        self.db.save_record("df:10", memo="note")
        self.db.set_meta("df_auth", {"token": "SECRET-TOKEN"})
        fake._catalog_root = lambda: Path(r"Z:\\old\\Catalog")
        path = self.root / "b.zip"
        Api._write_backup(fake, path, {"cs-prefs": "{}"}, True)
        fake._catalog_root = lambda: catalog
        with zipfile.ZipFile(path) as zf:
            self.assertFalse(any(b"SECRET-TOKEN" in zf.read(n) for n in zf.namelist()))
        # changed since: another game, no record, one screenshot gone and a new one with other content
        self.db.add_owned(None, "B", "C:/B", None)
        self.db.save_record("df:10", memo="")
        (shots / "1.png").unlink()
        result = Api.backup_restore(fake, str(path), {})
        self.assertEqual((result["owned"], result["missing"], result["files"]), (1, 0, 1))
        self.assertEqual(self.db.owned(owned)["folder"], str(catalog / "A"))  # moved with the catalog folder
        self.assertEqual(self.db.list_owned()[0]["groups"], [group])
        self.assertEqual(self.db.record("df:10")["memo"], "note")
        self.assertEqual((shots / "1.png").read_bytes(), b"one")
        self.assertEqual(self.db.get_meta("df_auth"), {"token": "SECRET-TOKEN"})  # still logged in
        # and back again to the state before the restore
        (saved,) = (self.root / "backups").glob("before-restore-*.zip")
        Api.backup_restore(fake, str(saved), {})
        self.assertEqual(len(self.db.list_owned()), 2)

    def test_bad_backup_changes_nothing(self):
        Api, fake, _ = self._api()
        self.db.add_owned(None, "A", "C:/A", None)
        bad = self.root / "bad.zip"
        bad.write_bytes(b"not a zip")
        with self.assertRaises(ValueError):
            Api.backup_restore(fake, str(bad), {})
        with self.assertRaises(Exception):
            self.db.import_catalog({"owned": [{"id": 1, "title": None}]})
        self.assertEqual(len(self.db.list_owned()), 1)


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.source = Database(self.dir / "a.sqlite3")
        self.source.upsert_df_games([
            {"id": 1, "name": "I wanna A", "authors": ["x"], "rating": 8.0, "difficulty": 50.0, "date_created": "2020-01-01"},
            {"id": 2, "name": "I wanna B", "authors": [], "rating": None, "difficulty": None, "date_created": "2021-01-01"}])
        self.source.replace_fa_games([{"id": 7, "df_id": 1, "title": "I wanna A", "tags": ["needle"]}])
        self.source.set_df_thumb(1, "https://example.test/1")
        self.source.set_meta("df_auth", {"token": "secret-token"})
        self.user = Database(self.dir / "b.sqlite3")

    def tearDown(self):
        self.source.close()
        self.user.close()
        shutil.rmtree(self.dir)

    def test_round_trip_holds_only_public_lists(self):
        info = feed.write(self.source, self.dir / "out", feed.utc_now(), None)
        packed = (self.dir / "out" / feed.DATA).read_bytes()
        self.assertNotIn(b"secret-token", gzip.decompress(packed))
        lists = feed.unpack(packed)
        self.assertEqual((info["df"], info["fa"]), (2, 1))
        self.assertEqual(self.user.apply_feed(lists["df"], lists["fa"]), 3)
        self.assertEqual(self.user.feed_rows(), self.source.feed_rows())
        self.assertEqual(self.user.df_game(1)["fa_tags"], ["needle"])
        self.assertEqual(self.user.apply_feed(lists["df"], lists["fa"]), 0)  # nothing new, nothing written

    def test_update_keeps_what_the_user_has(self):
        rows = self.source.feed_rows()
        self.user.apply_feed(rows["df"], rows["fa"])
        self.user.set_df_thumb(2, "https://example.test/found")
        self.user.set_df_tags(1, [{"name": "Needle", "count": 3}])
        self.user.set_user_list("clear", [1])
        self.source.upsert_df_games([{"id": 1, "name": "I wanna A2", "authors": ["x"], "rating": 9.0}])
        self.source.replace_fa_games([{"id": 8, "df_id": 2, "title": "I wanna B"}])
        rows = self.source.feed_rows()
        self.user.apply_feed(rows["df"], rows["fa"])
        one, two = self.user.df_game(1), self.user.df_game(2)
        self.assertEqual((one["name"], one["rating"], one["df_tags"], one["fa_id"]), ("I wanna A2", 9.0, [["Needle", 3]], None))
        self.assertEqual((two["df_thumb"], two["fa_id"]), ("https://example.test/found", 8))
        self.assertEqual(self.user.user_marks([1]), {1: {"clear"}})

    def test_a_broken_file_is_refused(self):
        for bad in (b"", b"abc", gzip.compress(b"{}"), gzip.compress(b'{"format": 99, "df": [1], "fa": [1]}')):
            with self.assertRaises(feed.FeedError):
                feed.unpack(bad)


class ReleaseDateTests(FeedTests):
    """2000-01-01 is DF's placeholder for "unknown"."""

    def test_placeholder_is_unknown_and_sorted_last(self):
        self.source.upsert_df_games([{"id": 3, "name": "I wanna C", "date_created": "2000-01-01"}])
        self.source.replace_fa_games([{"id": 9, "df_id": 3, "title": "I wanna C", "release_date": "2000-01-01"}])
        self.assertIsNone(self.source.df_game(3)["release"])
        for direction in ("asc", "desc"):
            self.assertEqual(self.source.search_df({}, "date", direction)[0][-1]["id"], 3)

    def test_dates_file(self):
        from cherryshelf.corrections import read_dates
        path = self.dir / "dates.csv"
        path.write_text("id,date,name\n1,2014/5/1,A\n2,2013,B\n3,,C\n4,2014-13-01,D\n5,soon,E\n6,2012-7,F\n", encoding="utf-8-sig")
        dates = read_dates(path)
        self.assertEqual(dates, {1: "2014-05-01", 2: "2013", 6: "2012-07"})
        self.assertEqual(self.source.set_release_dates(dates), 2)
        self.assertEqual(self.source.df_game(1)["release"], "2014-05-01")


class OfflineTests(unittest.TestCase):
    def test_page_opens_while_df_is_down(self):
        import cherryshelf.api as api_module
        folder = Path(tempfile.mkdtemp())
        old_dir, old_fetch = api_module.data_dir, api_module.df_api.fetch_detail
        api_module.data_dir = lambda: folder

        def down(_game_id):
            raise api_module.df_api.DFError(api_module.df_api.DOWN)
        api_module.df_api.fetch_detail = down
        api = api_module.Api()
        try:
            api._db.upsert_df_games([{"id": 1, "name": "I wanna A", "authors": ["x"], "rating": 8.0}])
            detail = api.df_detail(1)
            self.assertEqual((detail["name"], detail["problem"]), ("I wanna A", api_module.df_api.DOWN))
            self.assertIsNone(api._db.df_game(1)["df_thumb"])  # not remembered as "has no picture"
            self.assertNotIn(1, api._detail_cache)
            with self.assertRaises(api_module.df_api.DFError):
                api.df_detail(2)
        finally:
            api._db.close()
            api_module.data_dir, api_module.df_api.fetch_detail = old_dir, old_fetch
            shutil.rmtree(folder, ignore_errors=True)


def _data_win(name: str) -> bytes:
    """The start of a GameMaker Studio data.win: only what saves.studio_name reads."""
    import struct
    text = name.encode()
    head = bytearray(16 + 44)
    head[:4], head[8:12] = b"FORM", b"GEN8"
    struct.pack_into("<I", head, 16 + 40, len(head) + 4)
    return bytes(head) + struct.pack("<I", len(text)) + text + b"\0"


class SaveTests(unittest.TestCase):
    def setUp(self):
        import cherryshelf.api as api_module
        self.module, self.dir = api_module, Path(tempfile.mkdtemp())
        self.old_dir, self.old_local = api_module.data_dir, os.environ.get("LOCALAPPDATA")
        (self.dir / "data").mkdir()
        api_module.data_dir = lambda: self.dir / "data"
        os.environ["LOCALAPPDATA"] = str(self.dir / "Local")
        self.api = api_module.Api()
        self.api._db.save_settings({"catalog_root": str(self.dir / "Catalog")})  # never the real one

    def tearDown(self):
        self.api._db.close()
        self.module.data_dir = self.old_dir
        os.environ["LOCALAPPDATA"] = self.old_local or ""
        shutil.rmtree(self.dir, ignore_errors=True)

    def game(self, title, studio=None):
        folder = self.dir / "Catalog" / title
        folder.mkdir(parents=True)
        (folder / "game.exe").write_bytes(b"MZ")
        if studio:
            (folder / "data.win").write_bytes(_data_win(studio))
        return self.api._db.add_owned(None, title, str(folder), "game.exe"), folder

    def test_backup_only_when_changed_and_restore_can_be_undone(self):
        game, folder = self.game("Old engine")
        (folder / "save1").write_bytes(b"one")
        self.assertTrue(self.api.save_backup_now(game))
        self.assertFalse(self.api.save_backup_now(game))
        (folder / "save1").write_bytes(b"two")
        (folder / "save2").write_bytes(b"new")
        first = self.api.saves_info(game)["backups"][0]["id"]
        self.api.save_restore(game, first)
        self.assertEqual((folder / "save1").read_bytes(), b"one")
        self.assertEqual((folder / "save2").read_bytes(), b"new")  # never deleted
        latest = self.api.saves_info(game)["backups"][0]
        self.assertEqual(latest["why"], "restore")
        self.api.save_restore(game, latest["id"])
        self.assertEqual((folder / "save1").read_bytes(), b"two")

    def test_oldest_backup_can_be_restored_when_the_list_is_full(self):
        game, folder = self.game("Many")
        for n in range(saves.KEEP + 3):
            (folder / "save1").write_bytes(b"%d" % n)
            self.api.save_backup_now(game)
        listed = self.api.saves_info(game)["backups"]
        self.assertEqual(len(listed), saves.KEEP)
        (folder / "save1").write_bytes(b"now")
        self.api.save_restore(game, listed[-1]["id"])
        self.assertEqual((folder / "save1").read_bytes(), b"3")

    def test_studio_games_with_one_name_are_asked_and_split(self):
        one, _ = self.game("One", "SameName")
        self.assertIsNone(self.api._save_place(self.api._db.owned(one))["ask"])
        two, _ = self.game("Two", "SameName")
        shared = self.dir / "Local" / "SameName"
        shared.mkdir(parents=True)
        (shared / "save.dat").write_bytes(b"of game one")
        ask = self.api.launch(two)["ask"]
        self.assertEqual((ask["others"], ask["has_saves"]), (["One"], True))
        self.api.set_save_mode(two, "own", False)
        info = self.api.saves_info(two)
        self.assertEqual((info["mode"], info["own_exists"]), ("own", False))
        self.api.set_save_mode(one, "own", True)
        own = Path(self.api.saves_info(one)["folder"])
        self.assertEqual((own / "save.dat").read_bytes(), b"of game one")
        self.assertTrue((shared / "save.dat").is_file())
        (own / "save.dat").write_bytes(b"later")
        self.api.set_save_mode(one, "own", True)  # bringing again never overwrites
        self.assertEqual((own / "save.dat").read_bytes(), b"later")

    def test_engine_names_are_asked_even_alone(self):
        game, _ = self.game("Solo", "IWBT_Studio_Engine_YoYoYo_Edition_v1_22")
        self.assertTrue(self.api._save_place(self.api._db.owned(game))["ask"])
        self.api.set_save_mode(game, "shared")
        self.assertIsNone(self.api._save_place(self.api._db.owned(game))["ask"])

    def test_no_restore_while_playing_and_no_way_out_of_the_folder(self):
        import zipfile
        game, folder = self.game("Busy")
        self.api._playing.add(game)
        with self.assertRaises(ValueError):
            self.api.save_restore(game, "x")
        self.api._playing.clear()
        history = self.api._save_history(self.api._db.owned(game))
        history.mkdir(parents=True)
        with zipfile.ZipFile(history / "bad.zip", "w") as zf:
            zf.writestr("info.json", "{}")
            zf.writestr("game/../../evil", "x")
            zf.writestr("local/save", "x")
        self.assertEqual(saves.restore(history, "bad", folder, None), 0)

    def test_strange_data_win(self):
        for name in ("../up", "a/b", "", "x" * 300):
            folder = self.dir / "w"
            folder.mkdir(exist_ok=True)
            (folder / "data.win").write_bytes(_data_win(name))
            self.assertIsNone(saves.studio_name(folder))

    def test_statistics(self):
        from datetime import date
        from cherryshelf import stats
        db = self.api._db
        db.upsert_df_games([{"id": 5, "name": "I wanna A", "difficulty": 42.0}, {"id": 6, "name": "I wanna B", "authors": ["Bo", "Cy"], "difficulty": 100.0}])
        game, _ = self.game("A")
        db.update_owned(game, df_id=5, deaths_total=500)
        db.add_play_time(game, 1000)
        item = db.owned(game)
        db.add_play(item, "2025-12-31T23:00:00", 100, 3)
        db.add_play(item, "2026-02-01T10:00:00", 200, 4)
        db.save_record("df:5", cleared_at="2026-02-01")
        db.save_record("df:6", memo="only a note")
        year = stats.build(db, 2026, date(2026, 12, 21))
        self.assertEqual((year["seconds"], year["deaths"], year["clears"], year["days"]), (200, 4, 1, 1))  # its own time is not known: how long it was open
        self.assertEqual((year["months"][1]["open"], year["open"], year["cleared"][0]["title"]), (200, 200, "I wanna A"))
        self.assertEqual((year["months"][1]["days"], year["calendar"]["2026-02-01"]["clears"][0]["title"]), (1, "I wanna A"))
        db.toggle_user_list("clear", 6, True)
        total = stats.build(db, 0, date(2026, 12, 21))
        self.assertEqual((total["seconds"], total["open"], total["deaths"], total["games"], total["years"]), (1000, 1000, 500, 1, [2026, 2025]))
        self.assertEqual([(g["title"], g["date"]) for g in total["cleared"]], [("I wanna B", ""), ("I wanna A", "2026-02-01")])
        mine = stats.build(db, 0, date(2026, 12, 21), {"5": [9, 101.0], "7": [1, 2.0]})  # only the own ratings count
        self.assertEqual([(g["title"], g["difficulty"]) for g in mine["cleared"]], [("I wanna A", 101.0), ("I wanna B", None)])
        self.assertEqual([g["rating"] for g in mine["cleared"]], [9, None])
        self.assertEqual([g["authors"] for g in total["cleared"]], [["Bo", "Cy"], []])
        self.assertEqual([(g["deaths"], g["memo"]) for g in total["cleared"]], [(None, "only a note"), (500, "")])
        db.update_owned(game, clock_total=3725)  # the game's own time takes the place of the measured one
        db.add_play(item, "2026-03-01T10:00:00", 900, 0, 60)
        clock = stats.build(db, 0, date(2026, 12, 21))
        self.assertEqual((clock["seconds"], clock["by_time"][0]["seconds"], clock["calendar"]["2026-03-01"]["seconds"]), (3725, 3725, 60))
        self.assertEqual([g["time"] for g in clock["cleared"]], ["", "1:02:05"])
        db.save_record("df:5", time="0:50:00")  # what was written down comes first
        self.assertEqual(stats.build(db, 0, date(2026, 12, 21))["cleared"][1]["time"], "0:50:00")
        self.assertEqual(stats.build(db, 0, date(2026, 12, 21))["seconds"], 3725)  # never less than what the game showed
        db.save_record("df:6", cleared_at="2026-05-05", time="2:00:00")  # never played from here
        self.assertEqual([stats.build(db, y, date(2026, 12, 21))["seconds"] for y in (0, 2025, 2026)], [10925, 100, 10200])
        db.save_record("df:6", cleared_at="", time="")
        db.conn.execute("DELETE FROM plays WHERE clock IS NOT NULL")
        self.assertEqual(total["months"][0]["month"], "2026-01")
        db.remove_owned(game)  # the diary stays
        db.save_record("df:5", time="")
        self.assertEqual(stats.build(db, 0, date(2026, 12, 21))["open"], 300)

    def test_a_screenshot_is_made_to_fit_df(self):
        import io, os
        from PIL import Image
        from cherryshelf import screenshots
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        Image.new("RGB", (800, 608), "red").save(folder / "small.png")
        Image.frombytes("RGB", (1920, 1080), os.urandom(1920 * 1080 * 3)).save(folder / "big.png")
        for name, kind, size in (("small.png", "png", (800, 608)), ("big.png", "jpeg", (1024, 576))):
            data, got = screenshots.df_upload(folder / name)
            self.assertLessEqual(len(data), 1024 * 1024)
            self.assertEqual((got, Image.open(io.BytesIO(data)).size), (kind, size))

    def test_the_packs(self):
        ids = [p["id"] for p in self.api.packs()]
        self.assertEqual(ids, ["clear", "needle", "avoidance", "sudoku", "precision", "ahof", "nhof", "vocaloid", "k2", "k3", "bff", "monthly"])
        self.assertEqual([[len(t["games"]) for part in p["parts"] for t in part["tiers"]] for p in self.module.packs.every() if p["id"] in ("k2", "k3")],
                         [[1, 10, 10, 10, 10, 10, 10, 1], [2, 12, 12, 12, 12, 1]])
        for pack in self.api.packs():
            for part in pack["parts"]:
                self.assertTrue(part["tiers"], (pack["id"], part["name"]))

    def test_a_newer_list_without_a_pack_that_came_with_the_program(self):
        packs = self.module.packs
        own = json.loads((packs.HERE / "packs.json").read_text(encoding="utf-8"))
        extra = {**own["packs"][0], "id": "new", "name": "New"}
        first = {**own["packs"][0], "name": "Changed"}
        path = self.dir / "packs.json"
        path.write_text(json.dumps({**own, "made_at": "2999", "packs": [extra, first, *(p for p in own["packs"][1:] if p["id"] not in ("k2", "k3"))]}), encoding="utf-8")
        before = packs._newer
        self.addCleanup(lambda: packs.use(before))
        packs.use(path)
        self.assertEqual([p["id"] for p in packs.every()], [p["id"] for p in own["packs"]] + ["new"])
        self.assertEqual(packs.every()[0]["name"], "Changed")

    def test_a_file_the_archive_does_not_tie_to_the_game(self):
        db = self.api._db
        db.upsert_df_games([{"id": 5, "name": "I wanna Alpha"}])
        db.replace_fa_games([{"id": 9, "df_id": None, "title": "Alpha ver", "url": "https://file.fangame-archive.com/9.zip", "file_size": 7, "creator": "c"}])
        self.assertEqual(self.api.bulk_plan(["df:5"])["count"], 0)
        with mock.patch.object(self.module.packs, "extra_files", lambda: {5: 9}):
            self.assertEqual((self.api.bulk_plan(["df:5"])["count"], self.api.bulk_plan(["df:5"])["size"]), (1, 7))

    def test_more_than_one_file_to_start(self):
        game, folder = self.game("Two in one")
        db = self.api._db
        first = db.owned(game)["exe"]
        for name in ("Easy.exe", "Hard.exe"):
            shutil.copy(folder / first, folder / name)
        starts = lambda: (db.owned(game)["exe"], self.api.owned_detail(game)["starts"])
        self.assertEqual(starts(), (first, [first]))
        db.update_owned(game, patched="done")
        self.api.add_exe(game, "Easy.exe")
        self.api.add_exe(game, "Easy.exe")
        self.api.add_exe(game, "nowhere.exe")
        self.assertEqual(starts(), (first, [first, "Easy.exe"]))
        self.api._use_start(db.owned(game), "Easy.exe")  # what was patched is kept for each of them
        self.assertEqual((starts(), db.owned(game)["patched"]), (("Easy.exe", [first, "Easy.exe"]), None))
        self.api._use_start(db.owned(game), first)
        self.assertEqual(db.owned(game)["patched"], "done")
        self.api.set_exe(game, "Hard.exe", "Easy.exe")
        self.assertEqual((starts(), db.owned(game)["patched"]), ((first, [first, "Hard.exe"]), "done"))
        with mock.patch.object(self.module.winutil, "running_exes", lambda: {os.path.normcase(str(folder / "Hard.exe"))}):
            self.assertEqual(self.api._running_ids(db.list_owned()), {game})
        item = db.owned(game)
        (folder / "Hard.exe").rename(folder / "Harder.exe")
        self.api._renamed_start(item, "Hard.exe", "Harder.exe")
        self.assertEqual(starts()[1], [first, "Harder.exe"])
        db.import_catalog(db.export_catalog())
        self.assertEqual(starts()[1], [first, "Harder.exe"])
        self.api.remove_exe(game, first)
        self.assertEqual((starts(), db.owned(game)["starts"]), (("Harder.exe", ["Harder.exe"]), None))
        self.api.remove_exe(game, "Harder.exe")  # one always stays
        self.assertEqual(starts()[1], ["Harder.exe"])

    def test_a_download_asks_for_the_password_it_does_not_know(self):
        import subprocess
        library, downloader, db = self.module.library, self.module.downloader, self.api._db
        self.api._catalog_root().mkdir(parents=True, exist_ok=True)
        source = self.dir / "src" / "Game"
        source.mkdir(parents=True)
        (source / "Game.exe").write_bytes(b"MZ" * 500)
        subprocess.run([str(library._SEVENZIP), "a", "-popen me", str(self.dir / "7.zip"), str(source)], check=True, capture_output=True, creationflags=library._NO_WINDOW)
        db.upsert_df_games([{"id": 7, "name": "I wanna Alpha"}, {"id": 8, "name": "I wanna Beta"}])
        entry = {"df_id": None, "wiki_id": None, "creator": "", "tags": [], "engine": "", "release_date": "", "file_size": 5, "screenshots": [], "page_url": ""}
        db.replace_fa_games([{**entry, "id": i, "df_id": i, "title": n, "url": f"https://file.fangame-archive.com/Game/{i}.zip"} for i, n in ((7, "I wanna Alpha"), (8, "I wanna Beta"))])
        fetched, events, answers = [], [], []

        def download(url, folder, **_more):
            fetched.append(url)
            folder.mkdir(parents=True, exist_ok=True)
            if url.endswith("7.zip"):
                return Path(shutil.copy2(self.dir / "7.zip", folder)), None
            with zipfile.ZipFile(folder / "8.zip", "w") as bundle:
                bundle.writestr("Beta/Beta.exe", b"MZ")
            return folder / "8.zip", None

        def emit(event):
            events.append(event)
            if event["type"] == "password" and not event.get("gone"):
                self.api.password_give(event["token"], answers.pop(0))
        with mock.patch.object(downloader, "download", download), mock.patch.object(self.api, "_emit", emit), \
                mock.patch.object(self.api, "_run", lambda name, work: work()), mock.patch.object(self.api._download_cancel, "wait", lambda s: False):
            answers[:] = ["no", " open me "]
            self.api.bulk_start(["df:7", "df:8"], "x")  # the one with the password waits until the other is here
            self.assertEqual([e["wrong"] for e in events if e["type"] == "password"], [False, True])
            self.assertEqual([e["name"] for e in events if e.get("state") == "added"], ["I wanna Beta", "I wanna Alpha"])
            self.assertEqual((events[-1]["done"], events[-1]["failed"], len(fetched)), (2, [], 2))
            self.assertEqual(sorted(o["title"] for o in db.list_owned()), ["I wanna Alpha", "I wanna Beta"])
            answers[:] = [""]
            self.api.download_start(7, "https://file.fangame-archive.com/Game/7.zip")
            self.assertEqual((events[-1]["state"], events[-1]["message"]), ("failed", "パスワードが必要なファイルです"))
            answers[:] = ["open me"]
            self.api.download_start(7, "https://file.fangame-archive.com/Game/7.zip")
            self.assertEqual([e["state"] for e in events if e.get("state") in ("done", "failed")][-1], "done")
        self.assertEqual(list(self.api._staging().glob("*")) if self.api._staging().exists() else [], [])
        self.assertTrue(self.api.analyze_paths([str(self.dir / "7.zip")])["skipped"][0]["locked"])
        self.assertEqual(len(self.api.analyze_paths([str(self.dir / "7.zip")], "open me")["rows"]), 1)

    def test_many_downloads(self):
        db, file = self.api._db, "https://file.fangame-archive.com/%d.zip"
        db.upsert_df_games([{"id": 5, "name": "I wanna Alpha"}, {"id": 6, "name": "I wanna Beta", "url": "https://x.y/page"},
                            {"id": 7, "name": "I wanna Gamma"}, {"id": 8, "name": "I wanna Delta"}])
        db.replace_fa_games([{"id": i, "df_id": d, "title": t, "url": file % i, "file_size": 1000, "creator": "c"} for i, d, t in
                             ((1, 5, "Alpha v1"), (2, 7, "Gamma"), (3, None, "Loose one"), (4, 8, "Delta"))])
        game, _ = self.game("I wanna Gamma")
        db.update_owned(game, df_id=7)
        keys = ["df:5", "df:6", "df:7", "own:3", "df:5", "df:8"]
        plan = self.api.bulk_plan(keys)
        self.assertEqual((plan["count"], plan["size"], plan["have"], [(p["name"], p["url"], p["why"], p["host"]) for p in plan["pages"]]),
                         (2, 2000, 1, [("I wanna Beta", "https://x.y/page", "page", "x.y")]))
        events, asked = [], []

        def fetch(url, staging, progress=None, cancel=None, **_more):
            asked.append(url)
            if url == file % 4:
                raise OSError("gone")
            work = Path(tempfile.mkdtemp(dir=self.dir))
            make_game(work / "1")
            return work, work / "1", None
        with mock.patch.object(self.module.downloader, "fetch_and_unpack", fetch), mock.patch.object(self.api, "_emit", events.append), \
                mock.patch.object(self.api, "_run", lambda name, work: work()), mock.patch.object(self.api._download_cancel, "wait", lambda s: False):
            self.assertTrue(self.api.bulk_start(keys, "x"))
            self.assertEqual(sorted(o["title"] for o in db.list_owned()), ["I wanna Alpha", "I wanna Gamma"])
            end = events[-1]
            self.assertEqual((end["end"], end["done"], end["of"], end["failed"]), ("done", 1, 2, ["I wanna Delta"]))
            self.assertEqual(self.api.bulk_plan(keys)["count"], 1)  # the first is here now; the failed one can be tried again
            with mock.patch.object(self.api, "_catalog_room", lambda: 1000):
                self.api.bulk_start(["df:8"], "x")
            self.assertEqual((events[-1]["end"], len(asked)), ("full", 2))
            self.assertFalse(self.api.bulk_start(["df:7"], "x"))

    def test_a_second_place_when_the_first_fails(self):
        db, old = self.api._db, ("https://f005.backblazeb2.com/file/fangame-archive/A.zip", 9)
        db.upsert_df_games([{"id": 5, "name": "I wanna Alpha"}])
        db.replace_fa_games([{"id": 1, "df_id": 5, "title": "Alpha", "url": "https://file.fangame-archive.com/1.zip", "file_size": 7}])

        def fetch(url, staging, progress=None, cancel=None, **_more):
            if "backblaze" not in url:
                raise OSError("gone")
            work = Path(tempfile.mkdtemp(dir=self.dir))
            make_game(work / "1")
            (work / "1" / "Hard.exe").write_bytes(b"MZ")
            return work, work / "1", None
        events = []
        with mock.patch.object(self.module.downloader, "fetch_and_unpack", fetch), mock.patch.object(self.api, "_emit", events.append), \
                mock.patch.object(self.module.packs, "old_file", lambda i: old), mock.patch.object(self.module.packs, "tiers", lambda: {"clear/A-Side/Bronze": ["df:5"]}), \
                mock.patch.object(self.api, "_run", lambda name, work: work()), mock.patch.object(self.api._download_cancel, "wait", lambda s: False):
            self.api.bulk_start(["df:5"], "x", ["clear/A-Side/Bronze"])
            self.assertEqual((events[-1]["done"], events[-1]["failed"]), (1, []))
            game = db.list_owned()[0]
            self.assertEqual(game["groups"], [])  # the tag of a pack is not given, it follows the list
            tree = self.api.list_owned()["packs"]
            self.assertEqual([(n["name"], n["games"], n["of"]) for n in tree], [(n, [game["id"]], 1) for n in ("FSR Adventure", "A-Side", "Bronze")])
            choose = next(e for e in events if e.get("state") == "batch")["choose"]
            hard = choose[0]["exes"][1]
            self.assertEqual((choose[0]["id"], Path(hard).name), (game["id"], "Hard.exe"))
            self.api.choose_starts(game["id"], [hard])
            self.assertEqual((db.owned(game["id"])["exe"], self.api.owned_detail(game["id"])["starts"]), (hard, [hard]))
            self.api.choose_starts(game["id"], choose[0]["exes"])
            self.assertEqual(len(self.api.owned_detail(game["id"])["starts"]), 2)
            self.api.show_packs(["clear"], False)
            self.assertEqual(self.api.list_owned()["packs"], [])

    def test_a_choice_is_offered_only_where_the_list_means_it(self):
        db, file = self.api._db, "https://file.fangame-archive.com/%d.zip"
        db.upsert_df_games([{"id": 21716, "name": "I wanna \u2193"}, {"id": 21715, "name": "Kamilia 2 WARPED"}])
        db.replace_fa_games([{"id": i, "df_id": d, "title": t, "url": file % i, "file_size": 7} for i, d, t in
                             ((1, 21716, "a"), (2, 21715, "b"), (15228, None, "K2W Bottomless Abyss"))])
        choices = lambda key, *tiers: [[(o["key"], o["name"]) for o in c["options"]] for c in self.api.bulk_plan([key], list(tiers))["choices"]]
        self.assertEqual(choices("df:21716"), [])
        special = "name:" + loose("I wanna \u2193 (special version)")
        self.assertEqual(choices(special, "precision/Main/Diamond"), [[("", "I wanna \u2193 (special version)"), ("df:21716", "I wanna \u2193")]])
        self.assertEqual(choices("df:21716", "nhof/Precision/All"), [])  # that list wants the usual one
        self.assertEqual(choices("fa:15228", "avoidance/DLC/DLC"), [[("fa:15228", "K2W Bottomless Abyss"), ("df:21715", "I wanna kill the Kamilia 2 WARPED")]])
        plan = self.api.bulk_plan([], ["precision/Main/Diamond"])
        self.assertNotIn(special, [r["key"] for r in plan["pages"]])  # it stands among the choices
        self.assertEqual(choices("df:21715", "ahof/All/All"), [])
        pack = lambda name: next(p for p in self.api.packs() if p["id"] == name)
        card = lambda name, title: next(g for part in pack(name)["parts"] for t in part["tiers"] for g in t["games"] if g["title"] == title)
        self.assertEqual((card("avoidance", "K2W Bottomless Abyss")["df_id"], card("avoidance", "K2W Bottomless Abyss")["owned_id"]), (None, None))
        whole = db.add_owned(21715, "x", "C:/K", "k.exe")  # the boss is in the whole game too
        self.assertEqual(card("avoidance", "K2W Bottomless Abyss")["owned_id"], whole)
        self.api.show_packs(["avoidance", "ahof"])
        self.assertEqual({n["key"]: n["games"] for n in self.api.list_owned()["packs"] if n["games"]}, {"avoidance": [whole], "avoidance/DLC": [whole], "ahof": [whole]})
        db.save_record("df:21715", cleared_at="2026-01-01")
        self.assertEqual((pack("avoidance")["cleared"], pack("ahof")["cleared"]), (1, 1))
        usual = db.add_owned(21716, "x", "C:/D", "d.exe")  # either of the two counts
        self.assertEqual((card("precision", "I wanna \u2193 (special version)")["owned_id"], pack("precision")["have"], pack("nhof")["have"]), (usual, 1, 1))
        self.assertEqual(card("avoidance", "K2W Bottomless Abyss")["marks"], ["clear"])
        choice = self.api.bulk_plan([], ["precision/Main/Diamond"])["choices"][0]  # the other one can still be had
        self.assertEqual((choice["have"], [(o["name"], o["done"]) for o in choice["options"]]), (True, [("I wanna \u2193 (special version)", False), ("I wanna \u2193", True)]))
        there = db.add_owned(None, "I wanna \u2193 (special version)", "C:/S", "s.exe")
        self.assertEqual(card("precision", "I wanna \u2193 (special version)")["owned_id"], there)
        self.assertNotEqual(usual, there)

    def test_the_file_of_a_special_version_is_a_game_of_its_own(self):
        self.api._db.upsert_df_games([{"id": 21716, "name": "I wanna \u2193"}])
        make_game(self.dir / "I_wanna_sp_ver")
        row = self.api.analyze_paths([str(self.dir / "I_wanna_sp_ver")])["rows"][0]
        self.assertEqual((row["name"], row["df_id"], row["note"]), ("I wanna \u2193 (special version)", None, ""))

    def test_a_game_only_the_older_storage_has(self):
        packs = self.module.packs
        pack = [{"id": "x", "name": "X", "short": "X", "page": "", "parts": [{"name": "All", "tiers": [{"name": "All", "games": [{"title": "Lost One"}]}]}]}]

        def fetch(url, staging, progress=None, cancel=None, **_more):
            self.assertEqual(url, "https://f005.backblazeb2.com/file/fangame-archive/Lost%20One.zip")
            work = Path(tempfile.mkdtemp(dir=self.dir))
            make_game(work / "1")
            return work, work / "1", None
        with mock.patch.object(packs, "every", lambda: pack), mock.patch.object(packs, "tiers", packs.tiers.__wrapped__), mock.patch.object(packs, "choices", lambda: {}), \
                mock.patch.object(packs, "twins", lambda: {}), mock.patch.object(packs, "_old", lambda: {f"name:{loose('Lost One')}": ["Lost One.zip", 5]}), \
                mock.patch.object(self.module.downloader, "fetch_and_unpack", fetch), mock.patch.object(self.api, "_run", lambda name, work: work()):
            keys = self.api.packs()[0]["parts"][0]["tiers"][0]["keys"]
            self.assertEqual((keys, self.api.bulk_plan(keys, ["x/All/All"])["size"]), ([f"name:{loose('Lost One')}"], 5))
            self.assertTrue(self.api.bulk_start(keys, "x"))
            self.assertEqual([(o["df_id"], o["title"]) for o in self.api._db.list_owned()], [(None, "Lost One")])
            self.assertEqual(self.api.packs()[0]["have"], 1)

    def test_a_game_that_got_a_page_is_not_new_in_its_pack(self):
        feed, packs = self.module.feed, self.module.packs
        made = lambda day, *games: json.dumps({"format": 1, "made_at": f"2099-01-0{day}", "packs": [{"id": "x", "name": "X", "short": "X", "page": "", "parts": [  # noqa: E731
            {"name": "All", "tiers": [{"name": "All", "games": list(games)}]}]}]})
        old = json.dumps({"made_at": "2099-01-01", "name:b": ["B.zip", 3]})
        try:
            with mock.patch.object(feed, "fetch_old_files", lambda: old):
                for text in (made(1, {"title": "A"}, {"df": 1}), made(2, {"title": "A", "df": 7}, {"df": 1}, {"title": "B"})):
                    with mock.patch.object(feed, "fetch_packs", lambda: text):
                        self.api._read_packs()
            self.assertEqual(list(self.api._db.get_meta("packs_added")["x"]), ["name:b"])
            self.assertEqual(packs.old_file("name:b")[1], 3)
        finally:
            for path in (self.api._packs_file(), self.api._packs_file().with_name("old_files.json")):
                path.unlink(missing_ok=True)
            packs.use(self.api._packs_file())

    def test_a_date_that_cannot_be_is_not_taken(self):
        db = self.api._db
        db.upsert_df_games([{"id": i, "name": f"I wanna {i}", "date_created": day} for i, day in ((1, "2016-05-02"), (2, "2016-05-02"), (3, "2000-01-01"), (4, "2016-05-02"))])
        db.replace_fa_games([{"id": i, "df_id": i, "title": "x", "url": "", "release_date": day} for i, day in ((1, "1970-01-01"), (2, "2099-01-01"), (3, "2015-01-01"), (4, "2016-04-01"))])
        self.assertEqual([db.df_game(i)["release"] for i in (1, 2, 3, 4)], ["2016-05-02", "2016-05-02", "2015-01-01", "2016-04-01"])

    def test_another_version_is_the_same_game(self):
        db = self.api._db
        db.upsert_df_games([{"id": 11552, "name": "I wanna fly the Far away"}])
        db.replace_fa_games([{"id": i, "df_id": d, "title": t, "url": f"https://file.fangame-archive.com/{i}.zip", "file_size": 7} for i, d, t in
                             ((1, 11552, "a"), (10259, None, "I wanna Fly the Far Away [studio port]"))])
        self.assertEqual([(f["df_id"], f["title"]) for f in self.api._bulk(["df:11552", "fa:10259"])["files"]], [(11552, "a"), (11552, "I wanna fly the Far away (Studio port)")])
        self.assertEqual([(o["fa_id"], o["linked"]) for o in self.api.download_options(11552)["options"]], [(1, True), (10259, True)])
        owned = db.add_owned(11552, "x", "C:/K", "k.exe")
        self.assertEqual(self.api._bulk(["fa:10259"])["files"], [])
        self.assertEqual(len(self.api._bulk(["df:11552", "fa:10259"], ["df:11552"])["files"]), 2)
        db.save_record("df:11552", cleared_at="2026-01-01")
        db.set_meta("catalog_packs", ["nhof/Consistency/EX", "vocaloid/Main List/90-85", "vocaloid/Main List/60-0", "vocaloid/Bounties/Bounties", "needle/A-Side/Legend"])
        self.assertEqual(self.api._packs_shown()[:4], ["nhof/Consistency +/All", "vocaloid/All/85-89.99", "vocaloid/All/50-59.99", "vocaloid/All/Bounties"])
        self.assertTrue(set(self.api._packs_shown()) <= set(self.module.packs.tiers()))
        node = next(n for n in self.api.list_owned()["packs"] if n["key"] == "needle")
        self.assertEqual((node["of"], node["have"], node["cleared"], node["games"]), (8, 1, 1, [owned]))

    def test_studio_ports_can_be_chosen_for_any_game(self):
        db, packs = self.api._db, self.module.packs
        db.upsert_df_games([{"id": i, "name": n, "url": u} for i, n, u in ((1, "Has a file", "https://x.example/a.zip"), (2, "Has a page", "https://www.mediafire.com/file/abcdefghij"),
                                                                        (3, "Has nothing", ""), (4, "No port", "https://www.mediafire.com/file/klmnopqrst"))])
        db.replace_fa_games([{"id": 9, "df_id": None, "title": "Has a page (Studio port)", "url": "https://file.fangame-archive.com/9.zip", "file_size": 7}])
        page = lambda i: {"title": f"{i} (Studio port)", "label": "Studio版", "url": f"https://mega.nz/file/{i}"}  # noqa: E731
        everything = {"packs": [], "ports": {"1": page(1), "2": {"title": "Has a page (Studio port)", "label": "Studio版", "fa": 9}, "3": page(3)}}
        with mock.patch.object(packs, "_all", lambda: everything):
            for made in (packs.every, packs.choices, packs.twins, packs.versions):
                made.cache_clear()
            try:
                got = lambda i: [(o["source"], o["kind"], o.get("label")) for o in self.api.download_options(i)["options"]]  # noqa: E731
                self.assertEqual(got(1), [("df", "direct", None), ("list", "external", "Studio版")])
                self.assertEqual(got(2), [("df", "external", None), ("fa", "direct", "Studio版")])  # not only the page any more
                self.assertEqual(got(3), [("list", "external", "Studio版")])
                self.assertTrue(self.api.download_options(4)["page"])
                games = {g["id"]: g["versions"] for g in self.api.df_search()["games"]}
                self.assertEqual(games, {1: False, 2: True, 3: True, 4: False})  # a file that comes by itself has the usual button
            finally:
                for made in (packs.every, packs.choices, packs.twins, packs.versions):
                    made.cache_clear()

    def test_the_games_of_an_author_as_a_pack(self):
        db, file = self.api._db, "https://file.fangame-archive.com/%d.zip"
        db.upsert_df_games([{"id": 11552, "name": "Far away", "authors": ["Ann"]}, {"id": 6, "name": "Beta", "authors": ["ann2", "Bob"], "url": "https://x.y/page"},
                            {"id": 7, "name": "Gamma", "authors": ["Ann"]}, {"id": 8, "name": "Delta", "authors": ["Bob"]}])
        db.replace_fa_games([{"id": i, "df_id": d, "title": t, "url": file % i, "file_size": s} for i, d, t, s in
                             ((1, 11552, "a", 5), (10259, None, "b", 9), (3, 8, "d", 7))])
        self.api.author_merge("Ann", "ann2")
        page = self.api.author_page("Ann")
        self.assertEqual((page["get"], page["shown"]), ({"keys": ["df:11552"], "left": ["df:6"], "more": [], "gone": ["df:7"]}, False))
        plan = self.api.bulk_plan(page["get"]["keys"], None, "Ann")
        self.assertEqual((plan["count"], plan["size"], plan["have"], plan["all"], sorted((p["name"], p["why"]) for p in plan["pages"])), (1, 5, 0, 3, [("Beta", "page"), ("Gamma", "none")]))
        self.assertEqual([[(o["key"], o["label"]) for o in c["options"]] for c in plan["choices"]], [[("df:11552", "通常版"), ("fa:10259", "Studio版")]])

        def fetch(url, staging, progress=None, cancel=None, **_more):
            work = Path(tempfile.mkdtemp(dir=self.dir))
            make_game(work / "1")
            return work, work / "1", None
        with mock.patch.object(self.module.downloader, "fetch_and_unpack", fetch), mock.patch.object(self.api, "_run", lambda name, work: work()), \
                mock.patch.object(self.api._download_cancel, "wait", lambda s: False), mock.patch.object(self.api, "_emit", lambda e: None):
            self.api.bulk_start(["fa:10259"], "Ann", None, None, "Ann")
        got = db.list_owned()[0]
        shown = lambda: [(n["key"], n["games"], n["have"], n["of"]) for n in self.api.list_owned()["packs"]]
        self.assertEqual((got["df_id"], shown()), (11552, [("au:Ann", [got["id"]], 1, 3)]))
        self.assertEqual([(g["name"], g["pack"]) for g in db.groups()], [("Ann", "au:Ann")])
        self.assertEqual((self.api.author_page("ann2")["shown"], self.api.author_page("Ann")["get"]["more"]), (True, ["df:11552"]))
        db.upsert_df_games([{"id": 9, "name": "New", "authors": ["Ann"]}])  # a new game of the author comes to it
        db.save_record("df:11552", cleared_at="2026-01-01")
        node = self.api.list_owned()["packs"][0]
        self.assertEqual((node["of"], node["cleared"]), (4, 1))
        self.api.show_author("ann2")  # another name of the same person: still one
        self.assertEqual([n["key"] for n in self.api.list_owned()["packs"]], ["au:ann2"])
        self.api.show_packs(["clear"])
        self.api.show_author("Ann", False)
        self.assertEqual([n["key"] for n in self.api.list_owned()["packs"] if not n["parent"]], ["clear"])
        self.assertEqual(len(db.list_owned()), 1)

    def test_two_versions_of_a_game_at_once(self):
        db = self.api._db
        db.upsert_df_games([{"id": 11552, "name": "I wanna fly the Far away"}])
        db.replace_fa_games([{"id": i, "df_id": d, "title": t, "url": f"https://file.fangame-archive.com/{i}.zip", "file_size": 7} for i, d, t in
                             ((1, 11552, "a"), (10259, None, "b"))])

        def fetch(url, staging, progress=None, cancel=None, **_more):
            work = Path(tempfile.mkdtemp(dir=self.dir))
            make_game(work / "1")
            return work, work / "1", None
        events = []
        with mock.patch.object(self.module.downloader, "fetch_and_unpack", fetch), mock.patch.object(self.api, "_run", lambda name, work: work()), \
                mock.patch.object(self.api._download_cancel, "wait", lambda s: False), mock.patch.object(self.api, "_emit", events.append):
            self.api.bulk_start(["df:11552", "fa:10259"], "x")
        owned = db.list_owned()  # one game with two folders in it, and the person is asked which to start
        self.assertEqual([o["df_id"] for o in owned], [11552])
        self.assertEqual(len(library.find_exes(Path(owned[0]["folder"]), "x")), 2)
        self.assertEqual([(c["id"], len(c["exes"])) for c in events[-1]["choose"]], [(owned[0]["id"], 2)])

    def test_the_pack_page_reads_the_catalog_once(self):
        db = self.api._db
        with mock.patch.object(db, "list_owned", wraps=db.list_owned) as owned, mock.patch.object(db, "df_games_by_id", wraps=db.df_games_by_id) as games:
            self.api.packs()
        self.assertEqual((owned.call_count, games.call_count), (1, 1))

    def test_the_zip_does_not_tell_the_time_zone(self):
        import runpy
        make = runpy.run_path(str(Path(__file__).resolve().parent.parent / "tools" / "make_release.py"))["main"]
        there = self.dir / "built"
        (there / "runtime").mkdir(parents=True)
        for file in (there / "CherryShelf.exe", there / "runtime" / "a.dll"):
            file.write_bytes(b"x")
            os.utime(file, (1_767_225_600, 1_767_225_600))  # 2026-01-01 00:00 in UTC
        with mock.patch.dict(make.__globals__, {"ROOT": self.dir}), mock.patch.object(sys, "argv", ["make_release.py", "--from", str(there)]), \
                mock.patch("builtins.print"):
            make()
        with zipfile.ZipFile(next((self.dir / "dist").glob("*.zip"))) as z:
            self.assertEqual({i.date_time for i in z.infolist()}, {(2026, 1, 1, 0, 0, 0)})

    def test_what_is_new_in_a_pack_is_told_once(self):
        self.api._db.set_meta("packs_added", {"ahof": {"df:1": "2026-12-28"}, "nhof": {"df:2": "2026-12-28"}})
        self.api.packs_seen("ahof")
        self.assertEqual(list(self.api._db.get_meta("packs_added")), ["nhof"])

    def test_a_game_only_the_library_has(self):
        db = self.api._db
        entry = {"id": 9, "df_id": None, "title": "I wanna Lap v1.05", "url": "https://file.fangame-archive.com/9.zip", "file_size": 7, "creator": "Kid"}
        db.replace_fa_games([entry])
        pack = [{"id": "x", "name": "X", "short": "X", "page": "", "parts": [{"name": "All", "tiers": [{"name": "One", "games": [
            {"fa": 9, "title": "I wanna Lap"}, {"title": "Hidden"}]}, {"name": "Two", "games": [{"title": "Josua", "url": "https://cdn.discordapp.com/a.exe"}]}]}]}]

        def fetch(url, staging, progress=None, cancel=None, **_more):
            work = Path(tempfile.mkdtemp(dir=self.dir))
            make_game(work / "1")
            return work, work / "1", None
        packs = self.module.packs
        with mock.patch.object(self.module.downloader, "fetch_and_unpack", fetch), mock.patch.object(packs, "every", lambda: pack), \
                mock.patch.object(packs, "tiers", packs.tiers.__wrapped__), mock.patch.object(packs, "choices", lambda: {}), \
                mock.patch.object(self.api, "_run", lambda name, work: work()), mock.patch.object(self.api._download_cancel, "wait", lambda s: False):
            away = self.api.packs()[0]
            self.assertEqual([len(t["gone"]) for t in away["parts"][0]["tiers"]], [1, 0])
            self.assertEqual([([g["key"] for g in t["games"]], t["keys"], len(t["left"])) for t in away["parts"][0]["tiers"]], [(["fa:9", "name:hidden"], ["fa:9"], 0), (["name:josua"], [], 1)])
            self.assertEqual([(g["title"], g["why"]) for t in away["parts"][0]["tiers"] for g in t["games"] if g["key"].startswith("name:")], [("Hidden", "none"), ("Josua", "discord")])
            plan = self.api.bulk_plan(["fa:9"], ["x/All/One", "x/All/Two"])  # the same number as on the page
            self.assertEqual((plan["count"], [g["name"] for g in plan["pages"]], plan["have"], away["of"]), (1, ["Hidden", "Josua"], 0, 3))
            self.api.bulk_start(["fa:9"], "x", ["x/All/One"])
            item = db.list_owned()[0]
            self.assertEqual((item["df_id"], item["fa_id"], item["title"], item["author"]), (None, 9, "I wanna Lap", "Kid"))
            self.assertEqual((self.api.bulk_plan([], ["x/All/One"])["have"], self.api.packs()[0]["parts"][0]["tiers"][0]["games"][0]["owned_id"]), (1, item["id"]))
            self.assertEqual(self.api.list_owned()["packs"][0]["games"], [item["id"]])
            db.update_owned(item["id"], fa_id=None)  # one that was added by hand
            self.assertEqual((self.api.bulk_plan(["fa:9"])["have"], self.api.list_owned()["packs"][0]["games"]), (1, [item["id"]]))
            db.update_owned(item["id"], fa_id=9)
            db.save_record(f"own:{item['id']}", memo="note")
            db.upsert_df_games([{"id": 50, "name": "I wanna Lap!"}])  # it got a page on DF
            db.replace_fa_games([{**entry, "df_id": 50}])
            self.assertEqual(db.now_on_df(), [(item["id"], 50)])
            self.api._now_on_df(item["id"], 50)
            self.assertEqual((db.owned(item["id"])["title"], db.record("df:50")["memo"], db.now_on_df()), ("I wanna Lap!", "note", []))
            db.save_record("df:50", cleared_at="2026-01-01")  # the pack goes on with the entry of Fangame Library
            self.assertEqual((self.api.bulk_plan(["fa:9"])["have"], self.api.packs()[0]["have"], self.api.packs()[0]["cleared"], self.api.list_owned()["packs"][0]["games"]), (1, 1, 1, [item["id"]]))

    def test_another_version_of_a_game_that_is_here(self):
        db, file = self.api._db, "https://file.fangame-archive.com/%d.zip"
        db.upsert_df_games([{"id": 1, "name": "A"}])
        db.replace_fa_games([{"id": i, "df_id": d, "title": t, "url": file % i, "file_size": 7} for i, d, t in ((1, 1, "A"), (2, None, "A Studio"))])
        packs = self.module.packs
        pack = [{"id": "x", "name": "X", "short": "X", "page": "", "parts": [{"name": "All", "tiers": [{"name": "All", "games": [
            {"df": 1, "or": [{"fa": 2, "title": "A Studio", "label": "Studio"}, {"url": "https://e.x/a.zip", "title": "A en", "label": "en"}]}]}]}]}]
        got = []

        def fetch(url, staging, progress=None, cancel=None, **_more):
            got.append(url)
            work = Path(tempfile.mkdtemp(dir=self.dir))
            make_game(work / f"v{len(got)}")
            return work, work / f"v{len(got)}", None
        with mock.patch.object(packs, "every", lambda: pack), mock.patch.object(self.module.downloader, "fetch_and_unpack", fetch), \
                mock.patch.object(self.api, "_run", lambda name, work: work()), mock.patch.object(self.api._download_cancel, "wait", lambda s: False):
            for made in (packs.tiers, packs.choices, packs.twins, packs.versions, packs.extra_files):
                made.cache_clear()
            try:
                self.api.bulk_start(["df:1"], "x")
                plan = self.api.bulk_plan([], ["x/All/All"])
                choice = plan["choices"][0]
                self.assertEqual((plan["count"], plan["have"], choice["have"]), (0, 1, True))
                self.assertEqual([(o["key"], o["had"], o["done"]) for o in choice["options"]], [("df:1", True, False), ("fa:2", False, False), ("", False, False)])
                self.assertEqual(self.api.packs()[0]["parts"][0]["tiers"][0]["more"], ["df:1"])
                self.api.bulk_start(["fa:2"], "x", again=["df:1"])
                self.assertEqual((got, len(db.list_owned())), ([file % 1, file % 2], 1))
                self.assertEqual([o["had"] for o in self.api.bulk_plan([], ["x/All/All"])["choices"][0]["options"]], [True, True, False])
            finally:
                for made in (packs.tiers, packs.choices, packs.twins, packs.versions, packs.extra_files):
                    made.cache_clear()


    def test_the_room_a_game_takes(self):
        game, folder = self.game("A")
        with mock.patch.object(self.api, "_run", lambda name, work: work()):
            self.api.list_owned()
        self.assertEqual(self.api._db.owned(game)["disk"], sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()))

    def test_updates_are_read_whole_only_once(self):
        from cherryshelf import wiki_api
        day = lambda n, i=1, note="": {"id": i, "name": f"g{i}", "creator": "", "url": "", "broken_link": False, "remark": note,
                                       "created_at": "2025-01-01T00:00:00Z", "updated_at": f"2026-12-{n:02d}T00:00:00Z"}
        self.assertFalse(wiki_api.reaches_back([day(5)], None))
        self.assertFalse(wiki_api.reaches_back([day(5)], "2026-12-04T00:00:00+00:00"))
        self.assertTrue(wiki_api.reaches_back([day(5), day(3)], "2026-12-04T00:00:00+00:00"))
        got = wiki_api.merged([day(1), day(1, 2)], [day(6, 1, "2026/12/06 v2"), {**day(6, 3), "created_at": "2026-12-06T00:00:00Z"}], "2025-06-01")
        self.assertEqual([(g["id"], g["updated_at"][:10], g["remark"]) for g in got], [(2, "2026-12-01", ""), (1, "2026-12-06", "2026/12/06 v2")])

    def test_pictures_from_elsewhere(self):
        from PIL import Image
        game, _ = self.game("A")
        for name in ("one.jpg", "two.png"):
            Image.new("RGB", (80, 60), (9, 99, 9)).save(self.dir / name)
        (self.dir / "no.png").write_text("x")
        with mock.patch.object(self.api, "_shots_dir", lambda item: self.dir / "shots"):
            got = self.api.import_shots(game, [str(self.dir / n) for n in ("one.jpg", "two.png", "no.png")])
        self.assertEqual((got["added"], got["failed"], len(list((self.dir / "shots").glob("*.png")))), (2, ["no.png"], 2))
        self.assertTrue((self.dir / "one.jpg").exists() and self.api._db.owned(game)["thumb"])

    def test_the_stage_of_turbowarp(self):
        from PIL import Image
        from cherryshelf import screenshots
        for w, h in ((1264, 761), (900, 700), (640, 760), (1920, 1040)):
            stage = min(w - 20, (h - 60) * 4 // 3) // 2 * 2
            high, left = stage * 3 // 4, (w - stage) // 2
            image = Image.new("RGB", (w, h), (17, 17, 17))
            image.paste((90, 200, 90), (left, 10, left + 30, 36))
            image.paste((0, 60, 200), (left, 52, left + stage, 52 + high))
            self.assertEqual(screenshots.stage_only(image).size, (stage - 2, high - 2), (w, h))
        whole = Image.frombytes("RGB", (300, 200), os.urandom(180000))
        self.assertEqual(screenshots.stage_only(whole).size, whole.size)

    def test_the_sheet_without_games_df_does_not_have(self):
        from cherryshelf import sheet
        game = {"no": 1, "date": "2026-01-01", "title": "Secret", "authors": [], "rating": None, "difficulty": None, "deaths": 1, "time": "1:00", "video": "", "memo": ""}
        cleared = [{**game, "df_id": None, "owned_id": 3}, {**game, "df_id": 5, "owned_id": 4, "title": "Open"}]
        config = sheet.clean({})
        self.assertEqual([len(sheet.rows({**config, "nodf": on}, cleared, {})) for on in (True, False)], [2, 1])

    def test_old_backup_keeps_the_diary(self):
        db = self.api._db
        game, _ = self.game("A")
        db.add_play(db.owned(game), "2026-01-01T10:00:00", 5, 0)
        saved = db.export_catalog()
        self.assertEqual(len(saved.pop("plays")), 1)
        db.import_catalog(saved)
        self.assertEqual(len(db.plays()), 1)

    def test_session_deaths_do_not_count_an_old_save(self):
        game, folder = self.game("Deaths")
        counter = self.module.DeathCounter(self.api._db, game, folder)
        for shown in (0, 500, 501, 503):
            counter.at -= 5
            counter.look([f"I wanna be the X - Deaths: {shown} Time: 0:01:00"])
        counter.finish()
        self.assertEqual(counter.session_deaths(), 3)


class NewsTests(unittest.TestCase):
    def setUp(self):
        import cherryshelf.api as api_module
        self.module, self.dir = api_module, Path(tempfile.mkdtemp())
        for obj, name, value in ((api_module.feed, "SEED", self.dir / "none"),
                                 (api_module.df_api, "fetch_screenshot_index", lambda: {})):  # no request, no real list
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.old = api_module.data_dir, api_module.feed.fetch_info, api_module.df_api.sync_games
        api_module.data_dir = lambda: self.dir
        self.api = api_module.Api()
        self.api._db.save_settings({"catalog_root": str(self.dir / "Catalog")})  # never the real one

    def tearDown(self):
        self.api._db.close()
        self.module.data_dir, self.module.feed.fetch_info, self.module.df_api.sync_games = self.old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_only_new_games_of_followed_names(self):
        from datetime import datetime, timedelta
        now, old = datetime.now().strftime("%Y-%m-%d"), (datetime.now() - timedelta(days=400)).strftime("%Y-%m-%d")
        db = self.api._db
        db.upsert_df_games([{"id": 1, "name": "A", "authors": ["Kitami"], "date_created": now}])
        self.api.set_follow("author", "kitami", True)
        self.api._find_news()
        self.assertEqual(self.api.get_state()["news"], 0)  # was there before following
        db.upsert_df_games([{"id": 2, "name": "B", "authors": ["KITAMI"], "date_created": now},
                            {"id": 3, "name": "C", "authors": ["Other"], "date_created": now},
                            {"id": 4, "name": "D", "authors": ["Kitami"], "date_created": old}])
        self.api._find_news()
        self.api._find_news()
        self.assertEqual([g["id"] for g in self.api.news()["items"]], [2])
        self.api.news_read()
        self.assertEqual(self.api.get_state()["news"], 0)

    def test_download_offers_only_the_games_own_files(self):
        def file(n, title, df_id=None, url="https://archive.example/f.zip"):
            return {"id": n, "df_id": df_id, "wiki_id": None, "title": title, "creator": "", "url": url, "tags": [],
                    "engine": "", "release_date": "", "file_size": 0, "screenshots": [], "page_url": ""}
        db = self.api._db
        page = "https://www.mediafire.com/file/abc"
        db.upsert_df_games([
            {"id": 1, "name": "I wanna be the Snoel", "authors": ["alpha"], "url": page},
            {"id": 2, "name": "I wanna be the Novel", "authors": ["b"], "url": ""},
            {"id": 3, "name": "I wanna be the Lost", "authors": ["c"], "url": ""}])
        db.replace_fa_games([file(1, "I wanna be the Novel", 2), file(2, "I wanna be the Novels"),
                            file(3, "I wanna be the Lost"), file(4, "I wanna be the Snoel")])
        # only a download page: that page, no look-alikes
        got = self.api.download_options(1)
        self.assertEqual((got["page"], got["options"]), (page, []))
        # its own file first; a similar title is not offered
        got = self.api.download_options(2)
        self.assertEqual((got["page"], [(o["fa_id"], o["linked"]) for o in got["options"]][0]), ("", (1, True)))
        self.assertNotIn(3, [o["fa_id"] for o in got["options"]])
        # no link anywhere: a free file of exactly this name, marked as found by name
        self.assertEqual([(o["fa_id"], o["linked"]) for o in self.api.download_options(3)["options"]], [(3, False)])

    def test_downloaded_copies_never_read_lists_from_df(self):
        asked = []
        self.module.df_api.sync_games = lambda *_a, **_k: asked.append(1)

        def gone():
            raise self.module.feed.FeedError("404")
        self.module.feed.fetch_info = gone
        db = self.api._db
        db.upsert_df_games([{"id": 1, "name": "A"}])
        db.replace_fa_games([{"id": 1, "df_id": 1, "title": "A"}])
        run = self.api._run
        self.api._run = lambda _name, work: work()
        for auto in (False, True):
            try:
                self.api.sync(auto)
            except self.module.feed.FeedError:
                pass
        self.assertEqual(asked, [])
        self.api._run = run

    def test_versions(self):
        from cherryshelf.app_update import newer
        self.assertTrue(newer("v0.10.0", "0.9.3"))
        self.assertTrue(newer("1.1.1", "1.1"))
        self.assertTrue(newer("v1.2", "1.1.1"))
        self.assertTrue(newer("1.0", "0.9.9"))
        for same in ("0.6.0", "v0.6", "0.5.9", "data", ""):
            self.assertFalse(newer(same, "0.6.0"))


class TitleTimeTests(unittest.TestCase):
    def test_times_seen_in_real_games(self):
        for title, expected in (
            ("I wanna be the Octophobia/ Data 1/ 4 Deaths/ 0H 0M 3S", (4, "0:00:03")),
            ("I wanna get the rainbow feather Hard  SaveData1   [Esc]:end Death[1]:4 Time[1]:0:0:2", (4, "0:0:2")),
            ("I wanna be the Spirit ver1.01... --- Death[13] Time[0:02:23]", (13, "0:02:23")),
            ("I wanna Jerryfish --- ファイルA: [ Death=3 / Time=0:00:03 ]", (3, "0:00:03")),
            ("I wanna X Data 1 Deaths: 12", (12, "")), ("I wanna X Data 1 Deaths 12", (12, "")),
            ("I wanna be the Octophobia/ Data 2/ 1 Death/ 0H 12M 2S", (1, "0:12:02")),
            ("I wanna go the Spook House   Game A   Death: 0   Time: 0:0:8 ", (0, "0:0:8"))):
            self.assertEqual(library.title_stats(title), expected)


class NameTests(unittest.TestCase):
    """Characters no code page has (an emoji) stand for the ones this PC's lacks."""

    def setUp(self):
        import cherryshelf.api as apimod
        self.mod, self.tmp = apimod, Path(tempfile.mkdtemp())
        for name, value in (("data_dir", lambda: self.tmp / "data"), ("app_dir", lambda: self.tmp / "app"),
                            ("default_catalog_dir", lambda: self.tmp / "Catalog")):
            p = mock.patch.object(apimod, name, value)
            p.start()
            self.addCleanup(p.stop)
        (self.tmp / "data").mkdir()
        (self.tmp / "app").mkdir()
        self.api = apimod.Api()
        self.addCleanup(lambda: (self.api._db.close(), shutil.rmtree(self.tmp, ignore_errors=True)))

    def make(self, *parts, data=b"MZ" + bytes(5000)):
        exe = self.tmp.joinpath(*parts)
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(data)
        return exe

    def test_names_on_the_way_to_the_exe_are_fitted(self):
        from cherryshelf import names
        self.make("Catalog", "A (\U0001f352)", "v1 \U0001f352", "a\U0001f352.exe")
        folder, exe = names.fit(self.tmp / "Catalog" / "A (\U0001f352)", os.path.join("v1 \U0001f352", "a\U0001f352.exe"))
        self.assertEqual((folder.name, exe), ("A", os.path.join("v1", "a.exe")))
        self.assertTrue((folder / exe).is_file())
        self.assertEqual(names.plain_folder("\U0001f352"), "game")

    def test_studio_games_and_good_names_stay(self):
        from cherryshelf import names
        exe = self.make("Catalog", "B \U0001f352", "b.exe")
        (exe.parent / "data.win").write_bytes(b"x")
        self.assertEqual(names.fit(exe.parent, "b.exe"), (exe.parent, "b.exe"))
        plain = self.make("Catalog", "C", "c.exe")
        self.assertEqual(names.fit(plain.parent, "c.exe"), (plain.parent, "c.exe"))

    def test_nothing_is_renamed_when_one_name_is_in_use(self):
        from cherryshelf import names
        exe = self.make("Catalog", "D \U0001f352", "d\U0001f352.exe")
        real = Path.rename

        def rename(path, target):
            if path == exe.parent:
                raise PermissionError("in use")
            return real(path, target)
        with mock.patch.object(Path, "rename", rename), self.assertRaises(OSError):
            names.fit(exe.parent, exe.name)
        self.assertTrue(exe.is_file())

    def test_the_same_game_again_finds_its_folder_and_keeps_its_files(self):
        self.api._db.upsert_df_games([{"id": 1, "name": "I wanna \U0001f352 E", "authors": ["x"]}])
        root = self.tmp / "Catalog"
        root.mkdir()
        source = self.make("in", "e v1", "e.exe").parent
        first = self.api._register_one(source, 1, root, "move")["id"]
        item = self.api._db.owned(first)
        self.assertEqual(Path(item["folder"]).name, "I wanna E")
        shutil.rmtree(item["folder"])
        source = self.make("in", "e v2", "e.exe").parent
        self.assertEqual(self.api._register_one(source, 1, root, "move")["id"], first)
        self.assertTrue(self.api.folders_state()[str(first)][1])

    def test_a_picture_is_saved_to_downloads_and_read_only_once(self):
        import io
        from PIL import Image
        buffer = io.BytesIO()
        Image.new("RGB", (8, 6)).save(buffer, "PNG")
        reads = []

        def answer(request, timeout=0):
            reads.append(request.full_url)
            return io.BytesIO(buffer.getvalue())
        with mock.patch.object(self.mod, "urlopen", answer), \
                mock.patch.object(self.mod.winutil, "downloads_dir", lambda: self.tmp / "Downloads"):
            names = [Path(self.api.save_image("https://x.test/1", "a/b")).name for _ in range(2)]
        self.assertEqual(len(set(names)), 2)  # nothing is written over
        self.assertTrue(all((self.tmp / "Downloads" / n).read_bytes() == buffer.getvalue() for n in names))
        self.assertEqual(reads, ["https://x.test/1"])
        self.assertTrue(self.mod.winutil.downloads_dir().is_absolute())

    def test_files_and_links_become_games_and_their_time_is_kept(self):
        swf = self.tmp / "in" / "my flash.swf"
        swf.parent.mkdir()
        swf.write_bytes(b"FWS")
        binned = []
        r = self.api.analyze_paths([str(swf), "https://www.roblox.com/games/77/I-wanna-test?x=1", str(self.tmp / "nothing.txt")])
        self.assertEqual([(x["name"], x["url"], x["packed"]) for x in r["rows"]],
                         [("my flash", "", True), ("I wanna test", "https://www.roblox.com/games/77/I-wanna-test?x=1", False)])
        self.assertEqual(len(r["skipped"]), 1)
        r["rows"][0].update(df_id=None, title="Flash A")
        r["rows"][1].update(df_id=None, title="Roblox B")
        with mock.patch.object(self.api, "_run", lambda _name, work: work()), \
                mock.patch.object(self.mod.winutil, "recycle", lambda p: binned.append(Path(p).name)):
            self.api.register(r["rows"], "move", r["works"])
        self.assertEqual(binned, ["my flash.swf"])
        made = {o["title"]: o for o in self.api.list_owned()["items"] if o["title"] in ("Flash A", "Roblox B")}
        flash, page = made["Flash A"], made["Roblox B"]
        self.assertEqual((flash["exe"], Path(flash["folder"]).name, flash["opens"], flash["exe_ok"]), ("my flash.swf", "Flash A", not flash["flash"], True))
        self.assertEqual(self.api.owned_detail(page["id"])["url"], "https://www.roblox.com/games/77/I-wanna-test?x=1")
        targets = []
        with mock.patch.object(self.mod.opened, "open_it", targets.append), \
                mock.patch.object(self.mod.opened, "program_for", lambda kind: r"C:\x\chrome.exe"), \
                mock.patch.object(self.mod.winutil, "window_titles", lambda: []), \
                mock.patch.object(self.mod.winutil, "is_window", lambda h: True), \
                mock.patch.object(self.mod.winutil, "show_window", lambda h: True), \
                mock.patch.object(self.mod.screenshots, "foreground_window", lambda: (5, r"C:\x\chrome.exe", "Roblox B - Chrome")):
            self.api.launch(page["id"])
            time.sleep(2.7)
            self.assertEqual(self.api.launch(page["id"]), {"running": True, "shown": True})
            self.api.stop_opened(page["id"])
        self.assertEqual(targets, ["https://www.roblox.com/games/77/I-wanna-test?x=1"])
        now = self.api._db.owned(page["id"])
        self.assertIn(now["play_seconds"], (1, 2))
        self.assertEqual((now["launches"], self.api._opened, self.api._is_running(now)), (1, {}, False))

    def test_a_flash_game_starts_in_the_player_that_comes_along(self):
        ruffle, folder = self.mod.ruffle, self.tmp / "flash 花"
        folder.mkdir()
        (folder / "g 1.swf").write_bytes(b"FWS")
        command = ruffle.command(Path("r.exe"), folder / "g 1.swf", folder / "ruffle-saves", self.tmp / "own")
        self.assertEqual((command[-1], command[-2]), (str(folder / "g 1.swf"), "file:///g%201.swf"))
        i = self.api._db.add_owned(None, "flash", str(folder), "g 1.swf")
        save = folder / "ruffle-saves" / "localhost" / "g%201.swf" / "s.sol"
        code = "import pathlib,sys,time; p=pathlib.Path(sys.argv[1]); p.parent.mkdir(parents=True); p.write_bytes(b'1'); time.sleep(1.2)"
        with mock.patch.object(ruffle, "fetch", lambda *a: Path(sys.executable)), \
                mock.patch.object(ruffle, "command", lambda *a: [sys.executable, "-c", code, str(save)]):
            row = next(o for o in self.api.list_owned()["items"] if o["id"] == i)
            self.assertEqual((row["flash"], row["opens"]), ("ruffle", False))
            self.api.launch(i)
            self.assertTrue(self.api.launch(i)["running"])  # never twice
            until = time.monotonic() + 15
            while i in self.api._flash and time.monotonic() < until:
                time.sleep(0.05)
        now = self.api._db.owned(i)
        self.assertEqual((now["launches"], now["play_seconds"] >= 1, self.api._is_running(now)), (1, True, False))
        self.assertEqual([b["why"] for b in self.api.saves_info(i)["backups"]], ["played"])
        (folder / "flashplayer_32_sa.exe").write_bytes(b"x")  # the game's own player goes first
        self.assertEqual(self.api._owned_summary(now)["flash"], "player")

    def test_the_flash_player_is_fetched_once_and_only_the_right_file(self):
        import hashlib
        import threading
        import zipfile
        ruffle, root, asked = self.mod.ruffle, self.tmp / "ruffle", []
        good = self.tmp / "good.zip"
        with zipfile.ZipFile(good, "w") as z:
            for name in (*ruffle.FILES, "setup.msi"):
                z.writestr(name, name)

        def download(url, folder, progress, cancel):
            asked.append(url)
            if cancel is not None and cancel.is_set():
                raise InterruptedError
            return Path(shutil.copy(good, folder / "r.zip")), None
        with mock.patch.object(ruffle.downloader, "download", download):
            with self.assertRaises(OSError):  # another file than the one named in ruffle.py
                ruffle.fetch(root)
            stop = threading.Event()
            stop.set()
            with self.assertRaises(InterruptedError):
                ruffle.fetch(root, None, stop)
            self.assertEqual(list(root.iterdir()), [])  # nothing half done stays
            with mock.patch.object(ruffle, "SHA256", hashlib.sha256(good.read_bytes()).hexdigest()):
                player = ruffle.fetch(root)
            self.assertEqual(ruffle.fetch(root), player)
        self.assertEqual((len(asked), sorted(p.name for p in player.parent.iterdir())), (3, sorted(ruffle.FILES)))

    def test_own_scores_of_a_game_that_is_not_on_df(self):
        db = self.api._db
        i = db.add_owned(None, "own game", str(self.tmp / "own game"), None)
        self.api.set_own_score(i, 8.25, 71)
        row = next(o for o in self.api.list_owned()["items"] if o["id"] == i)
        self.assertEqual((row["my_rating"], row["my_difficulty"]), (8.2, 71))
        self.api.set_clear_date(None, i, "2026-05-01")
        for mine in (None, {}):
            clear = next(c for c in self.mod.stats.build(db, mine=mine)["cleared"] if c["owned_id"] == i)
            self.assertEqual((clear["rating"], clear["difficulty"]), (8.2, 71))
        db.save_record(f"own:{i}", memo="x")
        self.assertEqual(db.record(f"own:{i}")["difficulty"], 71)
        self.api.set_own_score(i, None, None)
        self.assertIsNone(db.record(f"own:{i}")["rating"])

    def test_a_shot_of_a_page_whose_title_changed(self):
        from cherryshelf.opened import Watch
        i = self.api._db.add_owned(None, "page", str(self.tmp / "page"), "page.url")
        watch = Watch("page", r"C:\x\chrome.exe", "https://x.test")
        watch.look(5, r"C:\x\chrome.exe", "First - Chrome", 1)
        watch.look(5, r"C:\x\chrome.exe", "Second - Chrome", 60)
        self.assertEqual(watch.front, 0)
        self.api._opened[i] = (watch, None, None)
        from PIL import Image
        seen = []
        with mock.patch.object(self.mod.screenshots, "foreground_window", lambda: (5, r"C:\x\chrome.exe", "Second - Chrome")), \
                mock.patch.object(self.mod.screenshots, "page_window", lambda h: 77), \
                mock.patch.object(self.mod.winutil, "beep", lambda error=False: seen.append(error)), \
                mock.patch.object(self.mod.screenshots, "capture_client", lambda h: seen.append(h) or Image.new("RGB", (64, 48))):
            self.api._on_hotkey()
        self.assertEqual(seen, [77, False])
        self.assertTrue(self.api._db.owned(i)["thumb"])
        self.assertTrue(watch.look(5, r"C:\x\chrome.exe", "Second - Chrome", 61))  # its time counts from now on
        self.assertFalse(watch.claim(9, r"C:\y\obs64.exe", "OBS", 62))
        self.api._opened.clear()

    def test_the_order_of_clears_of_one_day(self):
        db = self.api._db
        ids = [db.add_owned(None, name, str(self.tmp / name), None) for name in ("a", "b", "c")]
        for i in ids:
            self.api.set_clear_date(None, i, "2026-05-01")
        clears = lambda: [c["title"] for c in sorted((c for c in self.mod.stats.build(db)["cleared"] if c["date"] == "2026-05-01"), key=lambda c: c["no"])]
        self.assertEqual(clears(), ["a", "b", "c"])  # as they were marked
        db.save_record(f"own:{ids[0]}", memo="x")  # nothing else moves it
        self.assertEqual(clears(), ["a", "b", "c"])

    def test_archives_and_games_that_are_not_on_df_can_be_added(self):
        import zipfile
        self.api._db.upsert_df_games([{"id": 1, "name": "I wanna Pack", "authors": ["x"]}])
        box = self.tmp / "in"
        box.mkdir()
        for name, inner in (("I wanna Pack.zip", "wrap/"), ("mine.zip", "")):
            with zipfile.ZipFile(box / name, "w") as z:
                z.writestr(inner + "g.exe", b"MZ" + bytes(5000))
        (box / "broken.zip").write_bytes(b"no archive")
        (box / "note.txt").write_text("x")
        r = self.api.analyze_paths([str(box / n) for n in ("I wanna Pack.zip", "mine.zip", "broken.zip", "note.txt")])
        self.assertEqual([(x["name"], x["df_id"], x["packed"]) for x in r["rows"]], [("I wanna Pack", 1, True), ("mine", None, True)])
        self.assertEqual((len(r["skipped"]), len(r["works"])), (2, 2))
        rows = [{**r["rows"][0]}, {**r["rows"][1], "title": "I wanna Mine", "author": "me"}]
        with mock.patch.object(self.api, "_run", lambda _name, work: work()):
            self.assertTrue(self.api.register(rows, "copy", r["works"]))
        items = {o["title"]: o for o in self.api.list_owned()["items"]}
        self.assertEqual((items["I wanna Mine"]["authors"], items["I wanna Mine"]["df_id"], items["I wanna Pack"]["df_id"]), (["me"], None, 1))
        self.assertTrue(all(o["exe_ok"] for o in items.values()))
        self.assertTrue((box / "mine.zip").is_file())
        self.assertFalse(self.api._staging().exists())
        mine = items["I wanna Mine"]["id"]
        self.api.set_own_info(mine, "I wanna Yours", "you")
        got = self.api.owned_detail(mine)
        self.assertEqual((Path(got["folder"]).name, got["author"], got["exe_ok"]), ("I wanna Yours", "you", True))
        r = self.api.analyze_paths([str(box / "mine.zip")])
        self.api.add_cancel(r["works"])
        binned = []
        r = self.api.analyze_paths([str(box / "mine.zip"), str(box / "I wanna Pack.zip")])
        with mock.patch.object(self.api, "_run", lambda _name, work: work()), \
                mock.patch.object(self.mod.winutil, "recycle", lambda p: binned.append(Path(p).name)):
            self.api.register(r["rows"][:1], "move", r["works"])
        self.assertEqual(binned, ["mine.zip"])  # the other one was not added: it stays
        self.assertFalse(self.api._staging().exists())

    def test_screenshots_follow_a_new_folder_name(self):
        exe = self.make("Catalog", "F \U0001f352", "f.exe")
        game = self.api._db.add_owned(None, "F", str(exe.parent), "f.exe")
        shot = self.make("app", "Screenshots", "F \U0001f352", "1.png")
        save = self.make("data", "save-history", "F \U0001f352", "1.zip")
        item = self.api._fit_names(self.api._db.owned(game))
        self.assertEqual(self.api._shots_dir(item).name, "F")
        self.assertTrue((self.api._shots_dir(item) / shot.name).is_file())
        self.assertTrue((self.api._save_history(item) / save.name).is_file())

    def test_recycled_games_leave_the_catalog(self):
        exe = self.make("Catalog", "G", "g.exe")
        (exe.parent / "save1").write_bytes(b"s")
        game = self.api._db.add_owned(None, "G", str(exe.parent), "g.exe")
        root = self.api._db.add_owned(None, "root", str(self.tmp / "Catalog"), None)
        binned = []
        with mock.patch.object(self.mod.winutil, "recycle", binned.append):
            with self.assertRaises(ValueError):
                self.api.recycle_games([root])  # holds the whole catalog
            self.api._playing.add(game)
            with self.assertRaises(ValueError):
                self.api.recycle_games([game])
            self.api._playing.clear()
            item = self.api._db.owned(game)
            self.api.recycle_games([game])
        self.assertEqual(binned, [str(exe.parent)])
        self.assertIsNone(self.api._db.owned(game))
        self.assertEqual(saves.listing(self.api._save_history(item))[0]["why"], "recycle")

    def test_a_game_back_from_the_recycle_bin_can_be_added_again(self):
        folder = self.make("Catalog", "J", "j.exe").parent
        entry = self.api._register_one(folder, None, folder.parent, "move")
        self.assertEqual(Path(self.api._db.owned(entry["id"])["folder"]), folder)
        self.assertTrue((folder / "j.exe").is_file())
        with self.assertRaises(ValueError):
            library.place_game(folder.parent, folder.parent, "K", "move")  # the catalog itself

    def test_a_running_game_is_not_started_twice(self):
        exe = self.make("Catalog", "R", "r.exe")
        game = self.api._db.add_owned(None, "R", str(exe.parent), "r.exe")
        self.assertFalse(self.api.folders_state()[str(game)][2])
        there = {os.path.normcase(str(exe)): [1]}  # also when it was started from Explorer
        with mock.patch.object(self.mod.winutil, "running_exes", lambda: there), \
                mock.patch.object(self.mod.winutil, "show_window_under", lambda _folder: True), \
                mock.patch.object(self.mod.library, "launch") as start:
            self.assertEqual(self.api.launch(game), {"running": True, "shown": True})
            self.assertEqual(self.api.show_game(game), {"running": True, "shown": True})
            self.assertTrue(self.api.folders_state()[str(game)][2])
            self.assertTrue(self.api.list_owned()["items"][0]["running"])
            with self.assertRaises(ValueError):
                self.api.recycle_games([game])
            start.assert_not_called()
        self.assertFalse(self.api._db.owned(game)["launches"])

    def test_running_exes_and_ending_one(self):
        import subprocess
        import time
        winutil = self.mod.winutil
        copy = self.tmp / "ping copy.exe"
        shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", copy)
        process = subprocess.Popen([str(copy), "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL, creationflags=0x08000000)
        try:
            time.sleep(0.3)
            self.assertIn(process.pid, winutil.running_exes()[os.path.normcase(str(copy.resolve()))])
            self.assertFalse(winutil.show_window_under(str(self.tmp)))
            winutil.end_program(str(copy.resolve()))
            self.assertEqual(process.wait(timeout=5), 1)
        finally:
            process.kill()

    def test_missing_folder_says_so(self):
        game = self.api._db.add_owned(None, "H", str(self.tmp / "Catalog" / "H"), "h.exe")
        with self.assertRaisesRegex(FileNotFoundError, "フォルダが見つかりません"):
            self.api.launch(game)

    def test_zip_names_use_one_code_page(self):
        import zipfile
        files = {"游戏/修复版.exe": b"MZ", "游戏/a.txt": b"x"}
        path = self.tmp / "cn.zip"
        with mock.patch.object(zipfile.ZipInfo, "_encodeFilenameFlags", lambda info: (info.filename.encode("gbk"), 0)):
            with zipfile.ZipFile(path, "w") as zf:
                for name, data in files.items():
                    zf.writestr(name, data)
        library.extract_archive(path, self.tmp / "out")
        self.assertEqual({p.relative_to(self.tmp / "out").as_posix() for p in (self.tmp / "out").rglob("*") if p.is_file()}, set(files))


class HelperTests(unittest.TestCase):
    def test_bundled_helper_has_what_it_needs(self):
        from cherryshelf import patcher
        from cherryshelf.vendor.dbghelper import dbghelper, vpatch
        for file in (dbghelper.SEVENZIP, dbghelper.DBGHELP, dbghelper.GM8X_FIX):
            self.assertTrue(os.path.isfile(file), file)
        self.assertIn("cherryshelf", vpatch.__file__)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "x.exe"
            exe.write_bytes(b"MZ" + bytes(5000))
            result = patcher.patch(exe)
        self.assertEqual((result["kind"], result["exe"]), ("fail", str(exe)))


class OverlayTests(unittest.TestCase):
    def test_settings_are_cleaned(self):
        c = obs.clean({"width": 99999, "size": "x", "align": "up", "on": 1, "extra": 1, "layout": "column", "sample": " a\n b "})
        self.assertEqual(c["sample"], "a b")
        self.assertEqual(obs.clean({"width": 0})["width"], 480)
        self.assertEqual((c["width"], c["size"], c["align"], c["on"], c["layout"]), (1920, 28, "center", True, "column"))
        self.assertNotIn("extra", c)
        self.assertEqual((c["style"], c["date"]), ("simple", False))  # an overlay from before the looks stays as it was
        c = obs.clean({"style": "slant", "date": 1, "format": "jp", "place": "inline",
                       "palette": {"slant": ["#12aBcd", "red;}"], "neon": ["#000000", ""], "text": "#000000"}})
        self.assertEqual([c[k] for k in ("style", "date", "format", "place")], ["slant", True, "jp", "inline"])
        self.assertEqual(c["palette"], {"slant": ["#12aBcd", ""]})
        c = obs.clean({"style": "neon", "format": 1, "place": None, "palette": 3, "theme": "red;}"})
        self.assertEqual([c[k] for k in ("style", "format", "place", "palette", "theme")], ["simple", "ymd", "bottom", {}, "#d7263d"])
        self.assertEqual(obs.clean({"density": {"hand": 250, "text": True, "neon": 5}})["density"], {"hand": 100})
        self.assertEqual(obs.clean({"theme": "#0f766e"})["theme"], "#0f766e")

    def test_the_page_knows_every_look_and_date(self):
        script = (Path(obs.__file__).parent / "ui" / "overlay.js").read_text(encoding="utf-8")
        for name in obs._CHOICES["style"]:
            self.assertRegex(script, rf"(?m)^  {name}: {{ pad")
        self.assertIn(json.dumps(list(obs._CHOICES["format"])), script)

    def test_only_its_own_page_on_its_own_address(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        overlay = obs.Overlay(lambda: {"game": {"title": "作品"}}, port)
        overlay.set(True)
        self.addCleanup(overlay.set, False)
        def ask(path, host=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", path, headers={"Host": host or f"127.0.0.1:{port}"})
            r = c.getresponse()
            body = r.read()
            c.close()
            return r.status, body.decode(), r.getheader("Access-Control-Allow-Origin")
        self.assertEqual(json.loads(ask("/data")[1]), {"game": {"title": "作品"}})
        self.assertEqual([ask(p)[0] for p in ("/", "/?layer-width=480")], [200, 200])
        self.assertIn("drawOverlay", ask("/overlay.js")[1])
        self.assertIsNone(ask("/data")[2])
        self.assertEqual([ask(p)[0] for p in ("/../api.py", "/data?x", "/app.js")], [404] * 3)
        self.assertEqual(ask("/data", "evil.example")[0], 403)
        second = obs.Overlay(dict, port)
        second.set(True)
        self.assertFalse(second.running)
        self.assertTrue(second.error)
        overlay.set(False)
        self.assertRaises(OSError, ask, "/data")


class PagePortTests(unittest.TestCase):
    """Two Cherry Shelf versions open at once must not show each other's pages."""

    def setUp(self):
        try:
            from cherryshelf import main
        except ImportError:
            self.skipTest("pywebview is not installed")
        self.main = main
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name in ("ours", "theirs", "data"):
            (self.tmp / name).mkdir()
        (self.tmp / "ours" / "index.html").write_text("new", encoding="utf-8")
        import functools, http.server, threading
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Quiet, directory=str(self.tmp / "theirs")))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        for name, value in (("PAGE_PORT", self.port), ("ui_dir", lambda: self.tmp / "ours"), ("data_dir", lambda: self.tmp / "data")):
            patcher = mock.patch.object(main, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_same_pages_share_the_port(self):
        (self.tmp / "theirs" / "index.html").write_text("new", encoding="utf-8")
        self.assertEqual(self.main._page_port(), self.port)

    def test_other_version_gets_another_port_and_a_new_folder_keeps_it(self):
        (self.tmp / "theirs" / "index.html").write_text("old", encoding="utf-8")
        other = self.main._page_port()
        self.assertNotEqual(other, self.port)
        self.assertEqual((self.tmp / "data" / "port.txt").read_text(encoding="utf-8"), str(other))

    def test_folder_with_settings_does_not_move_for_good(self):
        (self.tmp / "data" / "webview").mkdir()
        self.assertNotEqual(self.main._page_port(), self.port)
        self.assertFalse((self.tmp / "data" / "port.txt").exists())


class OfflineMarkTests(unittest.TestCase):
    """Marks made without a connection must survive a restart and reach DF later."""

    def setUp(self):
        try:
            import cherryshelf.api as apimod
        except ImportError:
            self.skipTest("pywebview is not installed")
        self.mod, self.df = apimod, apimod.df_api
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.online, self.refuse, self.server, self.calls = False, 0, {"clear": {1}, "favorite": set(), "bookmark": set()}, []
        for obj, name, value in ((apimod, "data_dir", lambda: self.tmp), (apimod, "default_catalog_dir", lambda: self.tmp / "Catalog"),
                                 (self.df, "set_mark", self._set), (self.df, "user_lists", lambda *_: {k: sorted(v) for k, v in self.server.items()}),
                                 (self.df, "refresh_login", self._login), (self.df, "fetch_user_reviews", lambda *_: []),
                                 (apimod.Api, "_watch_marks", lambda *_a, **_k: None), (apimod, "MARK_AGAIN", 3600.0)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.api = self._start()
        self.api._db.set_meta("df_auth", {"id": 7, "name": "me", "token": "t"})
        self.api._db.set_user_list("clear", [1])

    def _start(self):
        api = self.mod.Api()
        self.addCleanup(api._db.conn.close)
        self.events = []
        api._emit = self.events.append
        return api

    def _login(self, token):
        if not self.online:
            raise self.df.DFUnreachable(self.df.OFFLINE)
        return {"id": 7, "name": "me", "token": "t2"}

    def _set(self, _token, kind, game_id, on):
        if not self.online:
            raise self.df.DFUnreachable(self.df.OFFLINE)
        self.calls.append((kind, game_id, on))
        if self.refuse:
            error = self.df.DFError("no")
            error.status = self.refuse
            raise error
        (self.server[kind].add if on else self.server[kind].discard)(game_id)

    def _clears(self, api):
        return {g for g, kinds in api._db.user_marks().items() if "clear" in kinds}

    def test_sent_after_a_restart(self):
        self.assertTrue(self.api.df_mark(5, "clear", True)["queued"])
        self.api.df_mark(1, "clear", False)
        api = self._start()
        self.assertEqual(self._clears(api), {5})
        api._refresh_account(quiet=True)  # still offline
        self.assertEqual(self._clears(api), {5})
        self.assertEqual(api.get_state()["pending_marks"], 2)
        self.online = True
        api._refresh_account(quiet=True)
        self.assertEqual((self.server["clear"], self._clears(api)), ({5}, {5}))
        self.assertEqual(api.get_state()["pending_marks"], 0)
        self.assertIn({"type": "marks_sent", "count": 2}, self.events)

    def test_changed_back_is_not_sent(self):
        self.api.df_mark(5, "clear", True)
        self.assertFalse(self.api.df_mark(5, "clear", False)["queued"])
        self.assertEqual(self.api._pending_marks(7), [])

    def test_switching_fast_asks_once(self):
        self.online = True
        for on in (True, False) * 10:
            self.assertFalse(self.api.df_mark(5, "clear", on)["queued"])
        self.assertEqual(self.calls, [("clear", 5, True)])
        self.assertEqual((self._clears(self.api), self.api.get_state()["pending_marks"]), ({1}, 0))
        self.api._held_timer.cancel()
        self.assertTrue(self.api._send_marks({"id": 7, "token": "t"}))  # what the timer does
        self.assertEqual((self.calls[1:], self.server["clear"]), ([("clear", 5, False)], {1}))
        self.assertNotIn("marks_sent", [e["type"] for e in self.events])

    def test_switching_back_asks_nothing_more(self):
        self.online = True
        for on in (True, False, True):
            self.api.df_mark(5, "clear", on)
        self.api._held_timer.cancel()
        self.assertEqual((self.calls, self.api._pending_marks(7)), ([("clear", 5, True)], []))
        self.api.df_mark(6, "clear", True)  # another game is sent at once
        self.assertEqual(self.calls[1:], [("clear", 6, True)])

    def test_same_like_again_and_again_is_stopped(self):
        sent = []
        with mock.patch.object(self.df, "set_review_like", lambda *a: sent.append(a)):
            self.api.df_like(3, True)
            self.api.df_like(3, False)
            with self.assertRaises(ValueError):
                self.api.df_like(3, True)
            self.api.df_like(4, True)
        self.assertEqual(len(sent), 3)

    def test_refused_mark_is_undone(self):
        self.api.df_mark(5, "clear", True)
        self.online, self.refuse = True, 400
        self.assertTrue(self.api._send_marks({"id": 7, "token": "t"}))
        self.assertEqual((self._clears(self.api), self.api._pending_marks(7)), ({1}, []))
        self.assertEqual(self.events[-1]["type"], "mark_refused")

    def test_a_clear_marked_here_has_a_date(self):
        from datetime import datetime
        db, today = self.api._db, datetime.now().strftime("%Y-%m-%d")
        self.assertEqual(self.api.df_mark(5, "clear", True)["dated"], today)
        self.assertEqual(db.record("df:5")["cleared_at"], today)
        self.api.df_mark(5, "clear", False)
        self.assertEqual(db.record("df:5")["cleared_at"], "")
        self.assertEqual(self.api.df_mark(1, "clear", True)["dated"], "")  # cleared before: the day is not known
        self.api.set_clear_date(5, None, "2020-02-03")
        self.assertEqual(self.api.df_mark(5, "clear", True)["dated"], "")  # the user's own date stays
        self.api.df_mark(5, "clear", False)
        self.assertEqual(db.record("df:5")["cleared_at"], "2020-02-03")
        self.api.set_clear_date(5, None, "")
        self.api.df_mark(5, "clear", True)
        db.save_record("df:5", time="1:00")  # something was written since: nothing is taken away
        self.api.df_mark(5, "clear", False)
        self.assertEqual(db.record("df:5")["cleared_at"], today)

    def test_other_account_does_not_get_them(self):
        self.api.df_mark(5, "clear", True)
        self.online = True
        self.api._send_marks({"id": 8, "token": "x"})
        self.assertEqual((self.calls, len(self.api._pending_marks(7))), ([], 1))

    def test_mark_made_while_the_lists_are_read_stays(self):
        self.online = True
        def lists(*_):
            old = {k: sorted(v) for k, v in self.server.items()}
            self.api.df_mark(9, "clear", True)
            return old
        with mock.patch.object(self.df, "user_lists", lists):
            self.api._refresh_account(quiet=True)
        self.assertEqual(self._clears(self.api), {1, 9})


class ThumbTests(unittest.TestCase):
    """A game with a picture on its page must have it in the lists too."""

    def setUp(self):
        try:
            import cherryshelf.api as apimod
        except ImportError:
            self.skipTest("pywebview is not installed")
        self.mod, self.tmp = apimod, Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name in ("data_dir", "default_catalog_dir", "app_dir"):
            p = mock.patch.object(apimod, name, lambda: self.tmp)
            p.start()
            self.addCleanup(p.stop)
        self.api = apimod.Api()
        self.addCleanup(self.api._db.conn.close)

    def _thumbs(self):
        return {g["id"]: g["thumb"] for g in self.api.df_search()["games"]}

    @staticmethod
    def _df(i):
        return [i, f"I wanna {i}", "", "[]", "", None, None, 0, "2026-12-01", None]

    def test_picture_of_another_archive_copy(self):
        fa = [[n, 1, None, "I wanna 1", "", "", "[]", "", "", 0, shots, ""] for n, shots in ((8, "[]"), (9, '["https://x.test/9"]'))]
        self.api._db.apply_feed([self._df(1)], fa)
        self.assertEqual(self._thumbs(), {1: "https://x.test/9"})

    def test_newer_list_of_a_new_version(self):
        self.api._db.set_meta("df_synced_at", "2026-12-20T00:00:00")
        self.assertTrue(self.api._newer_list("2026-12-25T00:00:00+00:00"))
        self.assertFalse(self.api._newer_list("2026-12-10T00:00:00+00:00"))
        self.api._db.set_meta("feed_at", "2026-12-26T00:00:00+00:00")
        self.assertFalse(self.api._newer_list("2026-12-25T00:00:00+00:00"))

    def test_requests_are_paced(self):
        import time
        pace, slept = self.mod.df_api._Pace(), []
        with mock.patch.object(time, "sleep", slept.append):
            for _ in range(pace.BURST + 6):
                pace.wait()
        self.assertEqual(len(slept), 6)
        self.assertAlmostEqual(slept[-1], 2.0, delta=0.2)


class OfflineWatchTests(unittest.TestCase):
    def test_goes_out_by_itself_when_the_network_is_back(self):
        try:
            import cherryshelf.api as apimod
        except ImportError:
            self.skipTest("pywebview is not installed")
        import time
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        state, sent = {"online": False}, []
        def ask(result):
            if not state["online"]:
                raise apimod.df_api.DFUnreachable("offline")
            return result
        with mock.patch.object(apimod, "data_dir", lambda: tmp), \
                mock.patch.object(apimod.df_api, "refresh_login", lambda _t: ask({"id": 7, "name": "me", "token": "t"})), \
                mock.patch.object(apimod.df_api, "set_mark", lambda _t, *a: (ask(None), sent.append(a))):
            api = apimod.Api()
            self.addCleanup(api._db.conn.close)
            api._db.set_meta("df_auth", {"id": 7, "name": "me", "token": "t"})
            api.df_mark(5, "clear", True)
            api.marks_send()  # still offline: it goes on waiting
            time.sleep(0.3)
            self.assertEqual(sent, [])
            state["online"] = True
            api.marks_send()
            end = time.monotonic() + 5
            while api._marks_thread and time.monotonic() < end:
                time.sleep(0.05)
            self.assertEqual((sent, api._pending_marks(7)), ([("clear", 5, True)], []))


class WikiFeedTests(unittest.TestCase):
    GAME = {"id": 5, "name": "I wanna A", "creator": "x", "url": "https://example.test", "broken_link": False,
            "remark": "2026/12/03 fix", "created_at": "", "updated_at": "2026-12-05T00:00:00Z"}

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def test_round_trip(self):
        path = feed.write_wiki({"updated": [self.GAME], "new": []}, self.dir)
        with mock.patch.object(feed, "_get", return_value=path.read_bytes()):
            got = feed.fetch_wiki()
        self.assertEqual((got["updated"], got["new"]), ([self.GAME], []))
        for bad in (b"", b"[]", b"{}", b'{"format": 99}', b'{"format": 1, "made_at": "2026-12-24T00:00:00+00:00", "updated": [1], "new": []}'):
            with mock.patch.object(feed, "_get", return_value=bad), self.assertRaises(feed.FeedError):
                feed.fetch_wiki()

    def test_the_wiki_itself_is_never_asked(self):
        """Only GitHub's machine does (tools/make_wiki.py)."""
        import inspect
        import cherryshelf.api as api_module
        source = inspect.getsource(api_module)
        self.assertNotIn("fetch_recent", source)
        self.assertNotIn("fetch_game(", source)


class NetTest(unittest.TestCase):
    """One address of a site is dead: the other one is used at once, not after Windows' 21 seconds."""

    def connect(self, *places, timeout=5):
        import socket
        from cherryshelf import net
        found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", place) for place in places]
        with mock.patch.object(net.socket, "getaddrinfo", lambda *a, **k: found):
            return net.create_connection(("x.test", 443), timeout)

    def test_a_dead_address_costs_no_time(self):
        import socket
        import time
        with socket.create_server(("127.0.0.1", 0)) as server:
            start = time.monotonic()
            with self.connect(("192.0.2.1", 443), server.getsockname()) as sock:
                self.assertLess(time.monotonic() - start, 2)
                self.assertEqual(sock.getpeername(), server.getsockname())
                self.assertEqual(sock.gettimeout(), 5)

    def test_no_address_answers(self):
        with self.assertRaises(OSError):
            self.connect(("192.0.2.1", 443), ("192.0.2.2", 443), timeout=0.6)


class OpenedTest(unittest.TestCase):
    """Games that another program opens: what counts is the time their window is in front."""
    CHROME, FLASH = r"C:\x\chrome.exe", r"C:\x\flash.exe"

    def play(self, watch, looks):
        """looks: (seconds, hwnd, exe, title), looked at twice a second."""
        now = watch.start
        for seconds, *seen in looks:
            for _ in range(int(seconds * 2)):
                now += 0.5
                watch.look(*seen, now)
        return round(watch.seconds), now

    def test_a_page_counts_only_while_its_tab_is_in_front(self):
        from cherryshelf.opened import Watch
        watch = Watch("I wanna be the Web", self.CHROME, "https://x.test/g", before=["News - Google Chrome"])
        seconds, now = self.play(watch, [
            (1, 1, r"C:\y\CherryShelf.exe", "Cherry Shelf"), (1, 7, self.CHROME, "News - Google Chrome"),
            (20, 7, self.CHROME, "Play! 0 deaths - Google Chrome"), (30, 7, self.CHROME, "News - Google Chrome"),
            (10, 7, self.CHROME, "Play! 12 deaths - Google Chrome"), (30, 9, r"C:\y\obs64.exe", "OBS"),
            (5, 7, self.CHROME, "I wanna be the Web 2F - Google Chrome")])
        self.assertAlmostEqual(seconds, 35, delta=3)
        self.assertFalse(watch.over(lambda h: True, now))
        self.assertTrue(watch.over(lambda h: True, now + 1801))  # nobody came back to the page
        self.assertTrue(watch.over(lambda h: False, now))        # the browser was closed

    def test_back_to_another_tab_right_after_the_start(self):
        from cherryshelf.opened import Watch
        watch = Watch("a", self.CHROME, "https://x.test/g", before=["Video - Google Chrome"])
        seconds, _ = self.play(watch, [(4, 7, self.CHROME, "Play! 0 - Google Chrome"), (20, 7, self.CHROME, "Video - Google Chrome")])
        self.assertAlmostEqual(seconds, 4, delta=1)
        watch = Watch("a", self.CHROME, "https://x.test/g", before=["Play! 0 - Google Chrome"])  # it was open already
        seconds, _ = self.play(watch, [(20, 7, self.CHROME, "Play! 3 - Google Chrome"), (20, 7, self.CHROME, "Video - Google Chrome")])
        self.assertAlmostEqual(seconds, 20, delta=1)

    def test_the_page_its_address_was_copied_from_is_still_open(self):
        from cherryshelf.opened import Watch
        same = "The Game - Site - Google Chrome"
        for between in ("x.test/g/15 - Google Chrome", "Site - Google Chrome"):
            for wait in ((1, 6) if "/" in between else (1,)):  # a slow page shows its address for long
                watch = Watch("game", self.CHROME, "https://x.test/g/15", before=[same])
                seconds, _ = self.play(watch, [(1, 7, self.CHROME, same), (wait, 7, self.CHROME, between), (60, 7, self.CHROME, same),
                                               (30, 7, self.CHROME, "Video - Google Chrome")])
                self.assertAlmostEqual(seconds, 61 + wait, delta=2)

    def test_a_player_and_roblox(self):
        from cherryshelf.opened import Watch
        watch = Watch("a", self.FLASH, ignore=[r"C:\t\AiwanaDCount.exe"])
        seconds, _ = self.play(watch, [(3, 2, r"C:\t\AiwanaDCount.exe", "Deaths"), (10, 3, self.FLASH, "Player"), (10, 4, self.CHROME, "Web"), (10, 3, self.FLASH, "")])
        self.assertAlmostEqual(seconds, 20, delta=2)
        watch = Watch("a game", self.CHROME, "https://www.roblox.com/games/1/a")
        seconds, _ = self.play(watch, [(5, 3, self.CHROME, "a game - Roblox"), (60, 8, r"C:\r\RobloxPlayerBeta.exe", "Roblox")])
        self.assertAlmostEqual(seconds, 65, delta=2)
        self.assertFalse(watch.over(lambda h: h == 8, 100))  # the page may be closed, the game goes on
        watch = Watch("a", self.FLASH)
        self.assertTrue(watch.over(lambda h: True, 91))      # nothing ever came

    def test_links_and_names(self):
        from cherryshelf import opened
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "a.url"
            opened.write_link(link, "https://scratch.mit.edu/projects/1/")
            self.assertEqual(opened.read_link(link), "https://scratch.mit.edu/projects/1/")
            link.write_text("[InternetShortcut]\nURL=file:///C:/Windows/system32/calc.exe\n")
            self.assertEqual(opened.read_link(link), "")  # only pages
        self.assertEqual(opened.name_of("https://www.roblox.com/games/5/I-wanna-be"), "I wanna be")
        self.assertEqual(opened.web_url("javascript:alert(1)"), "")

    def test_what_can_be_started_in_a_folder(self):
        from cherryshelf import library
        with tempfile.TemporaryDirectory() as tmp:
            def folder(name, *files):
                for f in files:
                    path = Path(tmp) / name / f
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"x")
                return Path(tmp) / name
            self.assertEqual(library.find_games(folder("web", "readme.html", "index.html", "js/a.js")), ["index.html", "readme.html"])
            self.assertEqual(library.find_games(folder("exe", "game.exe", "manual.html", "site.url")), ["game.exe"])
            swf = folder("swf", "game.swf", "flashplayer_32_sa.exe")
            self.assertEqual(library.find_games(swf), ["game.swf"])
            self.assertEqual(library.flash_player(swf).name, "flashplayer_32_sa.exe")
            self.assertEqual(library.find_games(folder("link", "a.url")), ["a.url"])
            self.assertEqual(library.classify(folder("none", "a.txt", "b.url")), "none")


class SheetTests(unittest.TestCase):
    URL = "https://script.google.com/macros/s/abc_-1/exec"

    def game(self, **more):
        return {"no": 1, "df_id": 7, "owned_id": None, "title": "=1+1", "authors": ["A", "B"], "date": "2026-01-02", "rating": 8.0,
                "difficulty": 50, "deaths": None, "time": "0:01:02", "video": "", "memo": "", **more}

    def test_what_is_written(self):
        from cherryshelf import sheet
        col = lambda key, style="", text="": {"key": key, "name": "", "style": style, "text": text}
        config = sheet.checked({**sheet.DEFAULTS, "url": self.URL, "app": "aa", "columns": [col("title"), col("gap1"), col("date"), col("my_rating"), col("deaths"), col("nonsense"), col("title")]})
        self.assertEqual([c["key"] for c in config["columns"]], ["title", "gap1", "date", "my_rating", "deaths", "id"])
        games = [self.game(), self.game(no=None, date="", df_id=None, owned_id=3, title="x", rating=None), self.game(df_id=None)]  # the last: its game is gone
        self.assertEqual(sheet.rows(config, games, {"7": [9, 1]}, "D.M.Y"), [
            ["df:7", "=1+1", ["=1+1", "02.01.2026", "9.0", ""], ""], ["own:aa:3", "x", ["x", "", "", ""], ""]])
        self.assertEqual(len(sheet.rows({**config, "undated": False}, games, {})), 1)
        for wrong in ({"columns": [col("id"), col("gap1")]}, {"tab": " "}):
            with self.assertRaises(ValueError):
                sheet.checked({**config, **wrong})
        self.assertEqual(sheet.clean({"url": "https://example.com/exec", "on": True, "columns": "x"}), sheet.DEFAULTS)

        config = sheet.clean({"columns": [col("difficulty", "stars"), col("rating", "stars"), col("date", "M/D/Y"), col("video", "text", "見る"), col("df_url"), col("memo", "stars")]})
        self.assertEqual(sheet.rows(config, [self.game(difficulty=79.9, rating=10, video="https://y.t/1", memo="'a")], {})[0][2],
                         ["★★★★★★★☆☆☆", "★" * 10, "01/02/2026", ["見る", "https://y.t/1"], ["https://delicious-fruit.com/game/7"] * 2, "'a"])
        self.assertEqual(sheet.rows(sheet.clean({"columns": [col("video", "text")]}), [self.game(video="https://y.t/1")], {})[0][2], [["リンク", "https://y.t/1"]])
        self.assertEqual((sheet.stars(0, 10), sheet.stars(150, 10)), ("☆" * 10, "★" * 10))

    def test_order_of_the_rows(self):
        from cherryshelf import sheet
        games = [self.game(no=n, df_id=n, title=t, time=time, deaths=d) for n, t, time, d in
                 ((1, "b", "1:00:00", None), (2, "ア", "", 5), (3, "Ａ", "59:59", 50), (4, "い", "0:0:1", 7))]
        for sort, up, want in (("", False, [1, 2, 3, 4]), ("no", False, [4, 3, 2, 1]), ("date", True, [1, 2, 3, 4]), ("title", True, [3, 1, 2, 4]),
                               ("time", False, [1, 3, 4, 2]), ("time", True, [4, 3, 1, 2]), ("deaths", False, [3, 4, 2, 1])):
            lines = sheet.rows(sheet.clean({"sort": sort, "up": up}), games, {})
            self.assertEqual([int(line[0][3:]) for line in lines], want, (sort, up))
        same = [self.game(no=n, df_id=i) for i, n in ((1, None), (2, 9), (3, 4), (4, None))]  # as hard as each other: the earlier clear first
        for up in (True, False):
            self.assertEqual([line[0] for line in sheet.rows(sheet.clean({"sort": "difficulty", "up": up}), same, {})], ["df:3", "df:2", "df:1", "df:4"])

    def test_the_first_form_of_the_setting(self):
        from cherryshelf import sheet
        config = sheet.clean({"url": self.URL, "id": "F", "columns": [["A", "no", "番号"], ["B", "title", "題名"], ["D", "date", ""]]})
        self.assertEqual([(c["key"], c["name"]) for c in config["columns"]], [("no", "番号"), ("title", "題名"), ("gap1", ""), ("date", ""), ("gap2", ""), ("id", "")])

    def test_the_old_headings(self):
        from cherryshelf import sheet
        old = [{"key": k, "name": n} for k, n in (("rating", "評価"), ("my_rating", "自分の評価"), ("df_url", "DFのページ"), ("title", "題名"), ("id", "Cherry Shelf ID"))]
        config = sheet.clean({"columns": old, "sort": ""})
        self.assertEqual([sheet.name_of(c) for c in config["columns"]], ["デリフル評価", "評価", "作品ページ", "題名", "ID"])
        self.assertEqual((config["sort"], config["up"]), ("no", True))
        self.assertEqual(sheet.clean({**config, "columns": old[:1]})["columns"][0]["name"], "評価")  # chosen since: it stays
        self.assertEqual(sheet.rows(sheet.clean({"columns": [{"key": "rating"}, {"key": "my_rating"}]}), [self.game(df_id=None, owned_id=3)], {})[0][2], ["", "8.0"])

    def test_columns_moved_in_the_spreadsheet(self):
        from cherryshelf import sheet
        config = sheet.clean({"columns": [{"key": k, "name": ""} for k in ("no", "gap1", "title", "id")]})
        new = sheet.found(config, {"at": {"no": 2, "gap1": 3, "title": 4, "id": 5}, "head": ["", "番号", "感想", "題名", "Cherry Shelf ID", ""]})
        self.assertEqual([(c["key"], c["name"]) for c in new], [("gap2", ""), ("no", "番号"), ("gap1", "感想"), ("title", "題名"), ("id", "Cherry Shelf ID")])
        self.assertEqual(sheet.found(config, {}), config["columns"])

    def test_answers_of_google(self):
        import io
        from cherryshelf import sheet
        config = {**sheet.DEFAULTS, "url": self.URL}
        with mock.patch("urllib.request.urlopen") as ask:
            ask.side_effect = lambda *a, **k: io.BytesIO(b"<html>log in</html>")
            with self.assertRaisesRegex(sheet.SheetError, "全員"):
                sheet.check(config)
            ask.side_effect = lambda *a, **k: io.BytesIO(b'{"error": "id-column"}')
            with self.assertRaisesRegex(sheet.SheetError, "照合用ID"):
                sheet.check(config)
            ask.side_effect = OSError("offline")
            with self.assertRaises(sheet.SheetOffline):
                sheet.check(config)
            with self.assertRaises(sheet.SheetError):
                sheet.check({**config, "url": "https://example.com/exec"})
            self.assertEqual(ask.call_count, 3)
            ask.side_effect = lambda *a, **k: io.BytesIO(b'{"name": "x"}')
            with self.assertRaisesRegex(sheet.SheetError, "コードが古く"):
                sheet.check(config)

    def test_only_changes_are_sent(self):
        from cherryshelf import api as api_module, sheet
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(api_module, "data_dir", lambda: Path(tmp)), \
                mock.patch.object(api_module, "default_catalog_dir", lambda: Path(tmp) / "Catalog"), mock.patch.object(sheet, "write") as write:
            write.side_effect = lambda _config, lines, *_: {"added": 0, "written": len(lines)}
            api = api_module.Api()
            try:
                api._db.upsert_df_games([{"id": i, "name": f"G{i}"} for i in (1, 2)])
                for i in (1, 2):
                    api._db.save_record(f"df:{i}", cleared_at=f"2026-01-0{i}")
                self.assertIsNone(api._sheet_timer)  # off: nothing waits
                api._sheet_set(url=self.URL)
                self.assertEqual(api.sheet_save({"on": True, "columns": [{"key": "title"}, {"key": "deaths"}]})["written"], 2)
                self.assertEqual(api._sheet_send()["written"], 0)
                self.assertEqual(write.call_count, 1)
                self.assertEqual(write.call_args[0][3:], ([], True))
                api.save_settings({"date_format": "nonsense"})
                self.assertEqual(api._sheet_send()["written"], 0)
                api._db.save_record("df:2", deaths=5)
                self.assertTrue(api._sheet_timer.is_alive())
                write.side_effect = sheet.SheetOffline("offline")
                with self.assertRaises(sheet.SheetOffline):
                    api._sheet_send()
                self.assertEqual(api.sheet_state()["error"], "offline")
                write.side_effect = lambda _config, lines, *_: {"added": 0, "written": len(lines)}
                self.assertEqual(api._sheet_send()["written"], 1)  # still to be sent
                self.assertEqual([[(w["key"], w["col"]) for w in write.call_args[0][3]], write.call_args[0][4]], [[("title", 1), ("deaths", 2), ("id", 3)], False])
                api.save_settings({"date_format": "D/M/Y"})
                self.assertEqual(api._sheet_send()["written"], 2)
                api._sheet_set(columns=[["A", "title", "題名"], ["C", "deaths", ""]], id="D")  # as 1.0.4 was tried out first
                api._db.set_meta("sheet_sent", {"layout": "x", "tab": ["クリアアイワナ", 1], "heads": {"A": "題名"}, "rows": {}, "at": "2026-12-28", "error": ""})
                self.assertTrue(api.sheet_state()["old"])
                self.assertEqual([(w["key"], w["name"], w["col"]) for w in api._sheet_sent()["cols"]], [("title", "題名", 1), ("gap1", "", 2), ("deaths", "デス", 3), ("id", "ID", 4)])
                self.assertEqual(api.sheet_state()["error"], "")
                key = api.sheet_state()["config"]["key"]
                api.sheet_leave()
                self.assertEqual((api.sheet_state()["config"]["key"], api.sheet_state()["config"]["on"]), (key, False))
            finally:
                if api._sheet_timer:
                    api._sheet_timer.cancel()
                api._db.conn.close()


class StudioPorts(unittest.TestCase):
    """tools/make_packs.py reads the list of them once a day, on GitHub."""
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("make_packs", Path(__file__).resolve().parents[1] / "tools" / "make_packs.py")
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)

    def find(self, *rows, archive=()):
        games = {1: ("I wanna A", ["x"], "https://mega.nz/file/own"), 2: ("I wanna B", ["y"], ""), 3: ("I wanna B", ["z"], ""), 4: ("I wanna C", ["c"], "")}
        with mock.patch("builtins.print"):
            found = self.tool.find_ports([dict(zip(("Name", "Author", "Link", "Notes"), r)) for r in rows], games, list(archive), lambda url: url)
        return {n: p.get("fa") or p["url"] for n, p in found.items()}

    def test_a_port_goes_to_its_game(self):
        link = "https://mega.nz/file/p"
        self.assertEqual(self.find(("i wanna a", "?", link, "")), {"1": link})
        self.assertEqual(self.find(("I wanna B", "z, w", link, "")), {"3": link})  # of namesakes, the one of the same author
        self.assertEqual(self.find(("I wanna B", "q", link, ""), ("I wanna Z", "x", link, ""), ("", "", "", "")), {})
        self.assertEqual(self.find(("I wanna A", "x", "https://mega.nz/file/own", "")), {})  # the game's own link is the port
        self.assertEqual(self.find(("I wanna A", "x", "https://bad.example/a", ""), ("I wanna C", "c", "", "")), {})
        self.assertEqual(self.find(("I wanna A", "x", link, "Impossible due to vines"), ("I wanna C", "c", link, "Fixed impossible segments")), {"4": link})

    def test_a_file_of_the_archive_goes_first(self):
        archive = [(7, None, "I wanna A [studio port]", "https://f/7.zip"), (8, None, "I wanna C Studio", "https://f/8.zip"), (9, 5, "I wanna B (Studio)", "https://f/9.zip")]
        self.assertEqual(self.find(("I wanna A", "x", "https://mega.nz/file/p", ""), ("I wanna C", "c", "https://mega.nz/file/q", ""), archive=archive), {"1": 7, "4": 8})
        self.assertEqual(self.find(archive=archive), {"1": 7})  # the other name says it too loosely to be taken alone

    def test_a_pack_keeps_what_was_looked_at_by_hand(self):
        port = {"title": "t", "label": "Studio版", "url": "https://mega.nz/file/new"}
        def after(entry, ports=None):
            self.tool.with_port(entry, {"1": port} if ports is None else ports)
            return entry.get("or")
        self.assertEqual(after({"df": 1}), [{**port, "port": 1}])
        self.assertIsNone(after({"df": 1, "or": [{**port, "port": 1}]}, {}))  # gone from the list
        self.assertEqual(after({"df": 1, "or": [{"title": "t", "label": "Studio版", "url": "https://mega.nz/file/old"}]}), [port])  # a new address
        for other in ({"label": "Studio版", "fa": 5}, {"label": "スピードラン版（Studio版）", "url": "u"}, {"label": "x", "df": 2, "apart": 1}):
            self.assertEqual(after({"df": 1, "or": [other]}), [other])


class PublicTests(unittest.TestCase):
    def test_the_program_does_not_need_an_extension(self):
        from cherryshelf import main
        with mock.patch.object(main, "find_spec", lambda name: None):
            self.assertIs(main.own_api(), main.Api)
        self.assertEqual([n for n in dir(main.Api) if "admin" in n], [])
        ui = Path(main.__file__).parent / "ui"
        self.assertNotIn("管理者用", "".join((ui / f).read_text(encoding="utf-8") for f in ("app.js", "pages.js", "index.html", "style.css")))


if __name__ == "__main__":
    unittest.main()