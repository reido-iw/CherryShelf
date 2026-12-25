import gzip
import http.client
import json
import os
import shutil
import socket
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from cherryshelf import corrections, feed, library, obs, saves
from cherryshelf.db import Database
from cherryshelf.matcher import Matcher, judge, normalize, strip_suffixes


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
        self.db.upsert_df_games([{"id": 3, "name": "100% Fruit", "authors": ["Pat_Q"]}])
        self.assertEqual(self.db.df_game(3)["size"], 1234)  # link survives a DF refresh

    def test_groups(self):
        group = self.db.add_group("Needle", "#123456")
        owned_id = self.db.add_owned(1, "I wanna A", r"C:\Old Shelf\Catalog\I wanna A", "a.exe")
        self.db.update_owned(owned_id, group_id=group)
        self.assertEqual(self.db.groups()[0]["count"], 1)
        self.db.delete_group(group)
        self.assertIsNone(self.db.owned(owned_id)["group_id"])

    def test_unrated_games_sort_last(self):
        games, _ = self.db.search_df({}, sort="rating", direction="asc")
        self.assertEqual(games[-1]["id"], 2)

    def test_settings_default_and_validate(self):
        self.assertEqual(self.db.settings()["register_mode"], "move")
        self.assertEqual(self.db.save_settings({"register_mode": "bogus"})["register_mode"], "move")
        self.assertEqual(self.db.save_settings({"register_mode": "copy"})["register_mode"], "copy")


class ArchiveVersionTests(unittest.TestCase):
    def test_old_versions_in_the_list_match_the_plain_title(self):
        # Fangame Archive keeps old builds as "<title> v1.0.0 (Old version)" with no DF id.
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
        # the archive stored an older file: the wiki's newer version is announced at once
        with mock.patch.object(wiki_api, "fetch_game", return_value=game):
            Api._wiki_after_download(fake, owned, datetime(2026, 10, 1, tzinfo=timezone.utc))
        self.assertIn(str(owned), db.get_meta("wiki_updates"))
        self.assertTrue(events and events[-1]["downloaded"])
        # a file newer than the wiki change is not an update
        Api.wiki_dismiss(fake, owned)
        db.set_meta("wiki_ack", {})
        with mock.patch.object(wiki_api, "fetch_game", return_value=game):
            Api._wiki_after_download(fake, owned, datetime(2026, 12, 15, tzinfo=timezone.utc))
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
        self.db.update_owned(owned, group_id=group)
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
        self.assertEqual(self.db.owned(owned)["group_id"], group)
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
        db.upsert_df_games([{"id": 5, "name": "I wanna A", "difficulty": 42.0}, {"id": 6, "name": "I wanna B", "difficulty": 100.0}])
        game, _ = self.game("A")
        db.update_owned(game, df_id=5, deaths_total=500)
        db.add_play_time(game, 1000)
        item = db.owned(game)
        db.add_play(item, "2025-12-31T23:00:00", 100, 3)
        db.add_play(item, "2026-02-01T10:00:00", 200, 4)
        db.save_record("df:5", cleared_at="2026-02-01")
        db.save_record("df:6", memo="only a note")
        year = stats.build(db, 2026, date(2026, 12, 21))
        self.assertEqual((year["seconds"], year["deaths"], year["clears"], year["days"]), (200, 4, 1, 1))
        self.assertEqual((year["months"][1]["seconds"], year["hardest"]["title"]), (200, "I wanna A"))
        total = stats.build(db, 0, date(2026, 12, 21))
        self.assertEqual((total["seconds"], total["deaths"], total["years"]), (1000, 500, [2026, 2025]))
        self.assertEqual(total["months"][0]["month"], "2026-01")
        db.remove_owned(game)  # the diary stays
        self.assertEqual(stats.build(db, 0, date(2026, 12, 21))["seconds"], 300)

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
        for direct, auto in ((True, False), (False, True)):
            try:
                self.api.sync(direct, auto)
            except self.module.feed.FeedError:
                pass
        self.assertEqual(asked, [])
        (self.dir / self.module.DIRECT_FILE).write_text("")
        self.api.sync(True, False)
        self.assertEqual(asked, [1])
        self.api._run = run

    def test_versions(self):
        from cherryshelf.app_update import newer
        self.assertTrue(newer("v0.10.0", "0.9.3"))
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


class CorrectionTests(unittest.TestCase):
    """dates.csv and links.csv, as the maintainer's tab writes them and the daily job reads them."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cherryshelf-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.db = Database(self.dir / "db.sqlite3")
        self.addCleanup(self.db.close)
        self.db.upsert_df_games([{"id": i, "name": n, "authors": ["A, B"], "date_created": "2000-01-01"} for i, n in ((1, "One"), (2, "Two"))])
        self.db.replace_fa_games([{"id": 10, "df_id": 1, "title": "One"}, {"id": 11, "df_id": 1, "title": "Two 100%"}])

    def test_dates_are_checked_and_kept_in_order(self):
        path = self.dir / "dates.csv"
        self.assertEqual(corrections.set_date(path, self.db.df_game(2), "2014/5"), "2014-05")
        corrections.set_date(path, self.db.df_game(1), "2013.4.9")
        corrections.set_date(path, self.db.df_game(2), "")
        self.assertEqual([r["id"] for r in corrections.date_rows(path)], ["2", "1"])
        self.assertEqual(corrections.read_dates(path), {1: "2013-04-09"})
        for bad in ("2014-13", "soon", "2014/2/30"):
            self.assertRaises(ValueError, corrections.set_date, path, self.db.df_game(1), bad)
        self.db.set_release_dates({1: "2013-04-09"})
        self.assertEqual([g["id"] for g in self.db.undated_games()], [2])
        self.db.set_release_dates({1: ""})
        self.assertEqual([g["id"] for g in self.db.undated_games()], [1, 2])

    def test_a_link_can_be_moved_and_put_back(self):
        path = self.dir / "links.csv"
        corrections.set_link(path, self.db.fa_game(11), self.db.df_game(2))
        self.db.set_fa_links(corrections.read_links(path))
        self.assertEqual([[e["id"] for e in self.db.fa_for_df(i)] for i in (1, 2)], [[10], [11]])
        self.assertEqual(self.db.df_game(2)["fa_id"], 11)
        corrections.set_link(path, self.db.fa_game(11), None)
        self.db.set_fa_links(corrections.read_links(path))
        self.assertIsNone(self.db.df_game(2)["fa_id"])
        self.assertEqual(corrections.drop_link(path, 11), 1)
        self.assertEqual(corrections.read_links(path), {})

    def test_archive_search_takes_symbols_literally(self):
        self.assertEqual([e["id"] for e in self.db.search_fa("100%")], [11])
        self.assertEqual(self.db.search_fa("%"), self.db.search_fa("100%"))
        self.assertEqual(len(self.db.search_fa("1")), 2)  # "100%" by title, both by the DF id


class OverlayTests(unittest.TestCase):
    def test_settings_are_cleaned(self):
        c = obs.clean({"width": 99999, "size": "x", "align": "up", "on": 1, "extra": 1, "layout": "column", "sample": " a\n b "})
        self.assertEqual(c["sample"], "a b")
        self.assertEqual(obs.clean({"width": 0})["width"], 480)
        self.assertEqual((c["width"], c["size"], c["align"], c["on"], c["layout"]), (1920, 28, "center", True, "column"))
        self.assertNotIn("extra", c)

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

    def test_reading_new_games_reads_pictures(self):
        self.api._db.apply_feed([self._df(1), self._df(2)], [])
        with mock.patch.object(self.mod.df_api, "sync_games", lambda *_a, **_k: 0), \
                mock.patch.object(self.mod.df_api, "fetch_screenshot_index", lambda: {2: "https://x.test/2"}):
            self.api._read_new_games()
        self.assertEqual(self._thumbs(), {1: "", 2: "https://x.test/2"})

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

    def test_only_the_maintainers_copy_asks_the_site(self):
        from types import SimpleNamespace
        from cherryshelf import wiki_api
        from cherryshelf.api import Api
        db = Database(self.dir / "w.sqlite3")
        self.addCleanup(db.close)
        missing = mock.patch.object(feed, "fetch_wiki", side_effect=feed.FeedError("404"))
        site = mock.patch.object(wiki_api, "fetch_recent", return_value={"updated": [self.GAME], "new": []})
        with missing, site as asked:
            with self.assertRaises(feed.FeedError):
                Api._wiki_recent(SimpleNamespace(_db=db, _direct_allowed=lambda: False), True)
            asked.assert_not_called()
            mine = SimpleNamespace(_db=db, _direct_allowed=lambda: True)
            self.assertEqual(Api._wiki_recent(mine, False)["updated"], [self.GAME])
            db.set_meta("wiki_at", feed.to_local(feed.utc_now()))
            self.assertEqual(Api._wiki_recent(mine, False)["updated"], [])  # asked less than 3 hours ago
            self.assertEqual(asked.call_count, 1)


if __name__ == "__main__":
    unittest.main()
