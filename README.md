# Cherry Shelf

日本語 | [English](README.en.md)

**このアプリは[Claude](https://claude.com)を用いて制作されました。**

持っているアイワナのカタログと、[Delicious Fruit](https://delicious-fruit.com)を手元で快適に見られる画面を1つにした、Windows用のデスクトップアプリです。日本語と英語で使えます。

> 個人が作った非公式のツールです。Delicious Fruit、Fangame Library、I Wanna Wikiの運営とは関係ありません。

## できること

### カタログ

![カタログの画面](docs/catalog-ja.webp)

ゲームのフォルダをドラッグ＆ドロップすると、Delicious Fruitの作品と自動で照合し、サムネイル・評価・タグ・作者が付きます。自分で作ったタグでの整理、絞り込み、メモ、クリア記録も使えます。

「プレイ」を押すとゲームが起動します。GameMaker 8とGameMaker Studioのゲームには、初回の起動時に、入力や表示の遅れを減らすパッチを自動で当てます（設定でオフにできます）。OBSなど、いつも使うプログラムを一緒に起動することもできます（起動セット）。セーブデータは起動前と終了後に自動でバックアップし、前の状態に戻せます。ゲーム中にF11（変更可）を押すと、スクリーンショットを撮れます。

### Delicious Fruit

![Delicious Fruitの画面](docs/df-ja.webp)

約15,000作品を、評価・難易度・タグ・クリア状況で絞り込めます。条件を決めてランダムに選ぶこともできます。Fangame Libraryにあるファイルは、ダウンロードから展開、カタログへの登録まで自動です。外部リンクだけの作品は、配布ページをブラウザで開きます。GameMaker Studioへの移植版（Studio版）がある作品は、ダウンロードするときに選べます。

ログインすると、クリア・お気に入り・ブックマークを付けられます。オフラインで付けた分は、つながったときに送ります。

### パック

![パックの画面](docs/packs-ja.webp)

FSR（Adventure、Needle、Avoidance、Sudoku、Precision）、Avoidance Hall of Fame、Needle Hall of Fame、VocAvoidance、K2 Savage Mountain Challenge、K3 Storm Peak Challenge、Beginner Fangame Festival、Monthly Avoidance Challengeの作品を、区分ごとに見られます。持っている数とクリアした数が分かり、まだ持っていない作品はまとめてダウンロードできます。移植版や修正版がある作品は、バージョンを選べます。

作者のページでも、その作者の作品をまとめてダウンロードしたり、パックと同じようにカタログに表示したりできます。

### 統計

![統計の画面](docs/stats-ja.webp)

プレイ時間、デス数、クリアを自動で記録し、月や年ごとに表示します。クリアした作品の一覧はスプレッドシートにも書き出せます。カレンダーから、その日に遊んだゲームも見られます（画像の記録は見本です）。

### 見た目

![4つのテーマ](docs/themes.webp)

テーマは9種類です。色の変更や壁紙の設定もできます。

### OBS用オーバーレイ

![OBS用オーバーレイの12種類の見た目](docs/obs.webp)

遊んでいるゲームの名前・デス数・タイム・今日の日付を、配信画面に出せます。見た目は12種類あり、色や大きさも変えられます。設定画面のボタンをOBSの画面へドラッグすると追加できます。

### そのほか

- **更新のお知らせ**：I Wanna Wikiで更新されたゲーム、登録した作者・タグの新作、Cherry Shelfの新しいバージョンを知らせます。ゲームの新しいバージョンには、セーブデータを引き継げます。

## 使い始める

1. [Releases](https://github.com/reido-iw/CherryShelf/releases/latest)から `CherryShelf-（版）.zip` をダウンロードします。
2. 好きな場所に展開します（`C:\Program Files` の中は避けてください）。
3. `CherryShelf.exe` を起動します（`runtime` フォルダは隣に置いたままにしてください）。

必要なもの：Windows 10 / 11（64ビット）。画面の表示にMicrosoft Edge WebView2を使います（たいていは最初から入っています）。

個人制作で署名のないexeなので、初回にWindowsの確認画面が出ることがあります。心配な場合は、このリポジトリのソースから自分でビルドできます（下の「開発」）。

使い方はアプリの「ヘルプ」にあります。

## 新しいバージョンにする

1. Cherry Shelfを閉じます。
2. 新しいzipの中身を、今のフォルダに**上書き**します。

カタログ・設定・ゲーム・セーブデータはzipに入っていないので、上書きしても消えません。

## データの置き場所

すべて `CherryShelf.exe` と同じフォルダの中です。

| 場所 | 中身 |
|---|---|
| `data` | カタログ、設定、記録、Delicious Fruitにログインした状態 |
| `data\save-history` | セーブの自動バックアップ（ゲームごとに新しい30回分） |
| `data\game-saves` | 専用の保存先に分けたゲームのセーブデータ |
| `Catalog` | 追加したゲーム（設定で変更できます） |
| `Screenshots` | 撮ったスクリーンショット |
| `runtime` | アプリの部品（exeと一緒に置いてください） |

**`data` フォルダは人に渡さないでください。** Delicious Fruitにログインした状態が入っています。パスワードは保存しません。

GameMaker Studio製のゲームは、セーブデータを `%LOCALAPPDATA%` に置きます（専用の保存先に分けたゲームを除く）。

## 通信について

- **作品データ**：Delicious FruitとFangame Libraryに負担をかけないよう、作品の一覧はこのリポジトリが1日1回だけまとめて取得し、アプリはそれを受け取ります（約2MB、1日1回まで）。配布しているアプリが、Delicious Fruitから作品の一覧を直接取得することはありません。
- **使っているAPI**：Delicious Fruitと[Fangame Library](https://fangame-archive.com)が公開しているAPIを使います。アプリからDelicious Fruitへの通信は、一度に30回、その後は1秒に3回までに抑えています。
- **作品のページ**：開いたときに、その作品の詳細とレビューをDelicious Fruitから読みます。画像は各サイトから読み込みます。
- **I Wanna Wiki**：更新の一覧はGitHubが1日1回だけまとめて読み、全員がその結果を受け取ります。作品をダウンロードした直後だけ、その作品の情報を1回読みます。
- **Delicious Fruitのアカウント**：ログインした場合だけ、クリア・お気に入り・ブックマークなどをDelicious Fruitとやり取りします。続けて何度も切り替えたときは、まとめて最後の状態だけを送ります。
- **新しいバージョンの確認**：1日1回、GitHubに最新の版を問い合わせます。
- 利用状況などの情報は、どこにも送りません。

## 開発

Python 3.11以降が必要です。

```powershell
pip install -r requirements.txt
```

| やること | コマンド |
|---|---|
| 起動（エラーを表示） | `python run.py --debug` |
| テスト | `python -m unittest discover -s tests` |
| 作品データを用意 | `gh release download data --pattern "feed.json.gz" --dir cherryshelf/seed` |
| exeを作る（PyInstallerとPillowが必要） | `python tools/build_exe.py` |
| 配布用のzipを作る | `python tools/make_release.py` |

作品データは [data.yml](.github/workflows/data.yml) が毎日作り、[data リリース](https://github.com/reido-iw/CherryShelf/releases/tag/data)に置きます（Delicious Fruitの新着は毎日、全件は週1回）。

Delicious Fruitで公開日が仮の日付（2000/01/01）になっている作品は、アプリでは「日付不明」と表示します。正しい日付が分かったら [dates.csv](dates.csv) の `date` に書くと（`2014`、`2014/05`、`2014/05/10` のどれでも可）、翌日の作品データから反映されます。

Fangame Libraryの作品が違うDelicious Fruitの作品につながっているときは、links.csv（`fa_id,df_id`。`df_id` が空なら、どれにもつながない）で直します。

## 利用について

- 個人で使う範囲なら、ソースコードを自由に改造してかまいません。
- 通信回数の制限を外すなど、Delicious Fruit、Fangame Library、I Wanna Wikiに負担をかける使い方はしないでください。
- 同梱している他の方のソフトには、それぞれの利用条件が適用されます。

## 使わせていただいているもの

- 作品情報・レビュー：[Delicious Fruit](https://delicious-fruit.com)
- 保存ファイル・スクリーンショット：[Fangame Library](https://fangame-archive.com)
- Studio版の一覧：[Studio Ports](https://docs.google.com/spreadsheets/d/1p8cKbqIbIxNSsVz0T7U3DmiKqSSlsZbvIzSMGHmwokU/)
- 更新情報：[I Wanna Wiki](https://www.iwannawiki.com)
- 起動前のパッチ：[Improved Debugger Helper](https://x.com/tinpo_iw/status/2136977561234423808)。[Game Maker Patch Tool - Debugger Helper](https://delicious-fruit.com/game/23936)（renex、Floogle、Samiboule）が元になっています。gm8x_fix、VPatch、7-Zipを含みます。
- Flash（swf）のゲームの再生：[Ruffle](https://ruffle.rs)（MIT / Apache License 2.0）。同梱はしておらず、swfのゲームを初めて起動したときにダウンロードします。
- 画面：[pywebview](https://pywebview.flowrl.com)
- ロゴの文字：Quicksand（SIL Open Font License 1.1）
