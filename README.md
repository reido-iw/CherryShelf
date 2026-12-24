# Cherry Shelf

日本語 | [English](README.en.md)

持っているアイワナのカタログと、[Delicious Fruit](https://delicious-fruit.com)（DF）を手元で快適に見られる画面を1つにした、Windows用のデスクトップアプリです。日本語と英語で使えます。

> 個人が作った非公式のツールです。Delicious Fruit、Fangame Archive、iwannawikiの運営とは関係ありません。

## できること

- **カタログ**：フォルダをドラッグ＆ドロップするだけで登録。DFの作品と自動で照合し、サムネイル・評価・タグ・作者が付きます。フォルダ分け、絞り込み、並び替え、メモ、クリア記録も付けられます。
- **ワンクリック起動**：ゲームと一緒に、OBSなどいつものプログラムもまとめて起動できます（起動セット）。
- **遊んだ記録と統計**：プレイ時間、デス数、クリアを自動で記録し、月ごと・年ごと・ゲームごとに振り返れます。日ごとの日記もあります。
- **OBS用の表示**：遊んでいるゲームの名前・デス数・タイムを配信画面に出せます（設定の「OBS用の表示」。ボタンをOBSの画面へドラッグするだけ）。
- **サムネイル表示**：カタログとDelicious Fruitの一覧を、画像を並べた表示に切り替えられます。
- **オフラインでも**：つながらないときに付けたクリア・お気に入り・ブックマークは、つながったときにDelicious Fruitへ送ります。
- **セーブの自動バックアップ**：起動前と遊び終わりに保存し、好きな時点に戻せます。保存先が重なるStudio製のゲームは、専用の保存先に分けられます。
- **お知らせ**：登録した作者・タグの新作と、Cherry Shelfの新しい版を知らせます。
- **DFの閲覧**：約15,000作品を、評価・難易度・タグ・クリア状況ですばやく絞り込み。ランダム選択もできます。
- **ダウンロード**：Fangame Archiveにあるファイルは、ダウンロードから展開・登録まで自動です。
- **更新チェック**：iwannawikiで更新されたゲームを知らせます。新しい版へはセーブデータを引き継げます。
- **スクリーンショット**：ゲーム中にF11（変更可）で保存できます。
- **見た目**：7種類のテーマ、色の変更、壁紙。

## 使い始める

1. [Releases](https://github.com/reido-iw/CherryShelf/releases/latest)から `CherryShelf-（版）.zip` をダウンロードします。
2. 好きな場所に展開します（`C:\Program Files` の中は避けてください）。
3. `CherryShelf.exe` を起動します（`runtime` フォルダは隣に置いたままにしてください）。

必要なもの：Windows 10 / 11（64ビット）。画面の表示にMicrosoft Edge WebView2を使います（たいていは最初から入っています）。

個人制作で署名のないexeなので、初回にWindowsの確認画面が出ることがあります。心配な場合は、このリポジトリのソースから自分でビルドできます（下の「開発」）。

使い方はアプリの「ヘルプ」にあります。

## 新しい版にする

1. Cherry Shelfを閉じます。
2. 新しいzipの中身を、今のフォルダに**上書き**します。

カタログ・設定・ゲーム・セーブデータはzipに入っていないので、上書きしても消えません。

## データの置き場所

すべて `CherryShelf.exe` と同じフォルダの中です。

| 場所 | 中身 |
|---|---|
| `data` | カタログ、設定、記録、DFにログインした状態 |
| `data\save-history` | セーブの自動バックアップ（ゲームごとに新しい30回分） |
| `data\game-saves` | 専用の保存先に分けたゲームのセーブデータ |
| `Catalog` | 追加したゲーム（設定で変更できます） |
| `Screenshots` | 撮ったスクリーンショット |
| `runtime` | アプリの部品（exeと一緒に置いてください） |

**`data` フォルダは人に渡さないでください。** DFにログインした状態が入っています。パスワードは保存しません。

GameMaker Studio製のゲームは、セーブデータを `%LOCALAPPDATA%` に置きます（専用の保存先に分けたゲームを除く）。

## 通信について

- **作品データ**：DFとFangame Archiveに負担をかけないよう、作品の一覧はこのリポジトリが1日1回だけまとめて取得し、アプリはそれを受け取ります（約2MB、1日1回まで）。配布しているアプリが、DFから作品の一覧を直接取得することはありません。
- **作品のページ**：開いたときに、その作品の詳細とレビューをDFから読みます。画像は各サイトから読み込みます。
- **iwannawiki**：3時間ごとにGitHubで1回だけ更新一覧を読み、全員がその結果を受け取ります。作品をダウンロードした直後だけ、その作品の情報を1回読みます。
- **DFのアカウント**：ログインした場合だけ、クリア・お気に入り・ブックマークなどをDFとやり取りします。
- **新しい版の確認**：1日1回、GitHubに最新の版を問い合わせます。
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

作品データは [data.yml](.github/workflows/data.yml) が毎日作り、[data リリース](https://github.com/reido-iw/CherryShelf/releases/tag/data)に置きます（DFの新着は毎日、全件は週1回）。

DFで公開日が仮の日付（2000/01/01）になっている作品は、アプリでは「日付不明」と表示します。正しい日付が分かったら [dates.csv](dates.csv) の `date` に書くと（`2014`、`2014/05`、`2014/05/10` のどれでも可）、翌日の作品データから反映されます。

Fangame Archiveの作品が違うDFの作品につながっているときは、links.csv（`fa_id,df_id`。`df_id` が空なら、どれにもつながない）で直します。どちらのファイルも、管理者用タブから編集してGitHubへ送れます。

## 使わせていただいているもの

- 作品情報・レビュー：[Delicious Fruit](https://delicious-fruit.com)
- 保存ファイル・スクリーンショット：[Fangame Archive](https://fangame-archive.com)
- 更新情報：[iwannawiki](https://www.iwannawiki.com)
- 起動前のパッチ：Improved Debugger Helper（[元のツール](https://delicious-fruit.com/game/23936)、gm8x_fix、VPatch、7-Zip、Node.jsを含みます）
- 画面：[pywebview](https://pywebview.flowrl.com)
- ロゴの文字：Zen Maru Gothic（SIL Open Font License 1.1）
