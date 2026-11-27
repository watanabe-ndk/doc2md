# doc2md

Excel(.xlsx)、Word(.docx)、PDF(.pdf)をローカルで Markdown に変換する CLI ツールです。変換処理は外部ネットワークに接続しません。

## 特長

- 見出し、段落、リスト、表(結合セルは HTML 表)、脚注、リンク、画像を出現順に Markdown 化します。
- Excel は非表示シート、空行・空列、数式の計算結果、コメント、方眼紙シートを扱います。
- PDF は段組み、見出し、表、ページ区切りを扱います。行の折り返しは同じ段落に連結します。スキャンページはローカル OCR で文字化できます。
- 図は `assets/<文書名>/` に画像として切り出し、キャプションと前後の文章を併記します。PDF の埋め込みラスター画像も `assets/<文書名>/` に切り出します。PDF のベクター図は画像化しません(未対応)。
- Excel の描画図形(グループ図形を含む)内のテキストを、アンカーのセル範囲(例: `A12:B21`)付きで出力します。コネクタとブロック矢印は「> [図形の関係: AA → BB]」の形式で関係を出力します。Word のテキストボックス(wps、DrawingML、VML)内のテキストは、アンカー段落の直後に出力します。
- 任意機能として、ローカルの視覚モデル(Ollama 互換 API)で図の説明文を生成できます。許可するエンドポイントは localhost、127.0.0.1、::1 のみです。
- 変換結果を独立に抽出した原文テキストと照合し(Fidelity 検証)、差異をレポートします。
- 出力を指定サイズで Chunk 分割できます。
- 変換結果の概要を `conversion_report.json` に出力します。

## 必要環境

- Python 3.10 以上

## インストール(初回セットアップ)

Windows の PowerShell を前提にした手順です。順序を変えないでください。特に、仮想環境の作成と有効化は `pip install` より前に行います。

| 手順 | 内容 | 実行する頻度 |
|---|---|---|
| 0 | Python と Git を確認 | 初回 |
| 1 | リポジトリをクローン | 初回 |
| 2 | プロジェクトフォルダへ移動 | 毎回 |
| 3 | 仮想環境を作成 | 初回 |
| 4 | 仮想環境を有効化 | PowerShell を開くたび |
| 5 | pip を更新 | 初回 |
| 6 | doc2md をインストール | 初回 |
| 7 | 動作確認 | 初回 |

### 0. Python と Git を確認

```powershell
python --version
git --version
```

- Python は 3.10 以上が必要です。
- `python` が見つからない場合は `py -3 --version` を試します。この場合、以降の `python` は `py -3` に読み替えます。
- どちらも見つからない場合は、インストールしてください。Python のインストーラーでは「Add python.exe to PATH」にチェックを入れます。

### 1. リポジトリをクローン

```powershell
cd C:\work
git clone <リポジトリURL> pdftool
```

- `C:\work` は任意のフォルダです。パスに日本語や空白が含まれない場所を勧めます。
- `<リポジトリURL>` は、配布元から案内された URL に置き換えます。
- クローン済みの場合、この手順は不要です。手順 2 へ進みます。
- `-e` 付きでインストールするため、インストール後にこのフォルダを移動、削除すると `doc2md` が動かなくなります。置き場所を決めてから進めてください。

### 2. プロジェクトフォルダへ移動

```powershell
cd C:\work\pdftool
Test-Path .\pyproject.toml
```

- `pyproject.toml` はクローンしたフォルダ直下(例: `C:\work\pdftool\pyproject.toml`)にあります。
- `True` と表示されれば正しい場所です。`False` の場合はフォルダが違うので、先へ進まないでください。
- 以降のコマンドはすべて、このフォルダで実行します。

### 3. 仮想環境を作成

```powershell
python -m venv .venv
```

- `pdftool\.venv` が作成されます。数秒かかります。
- 作成は初回の1回だけです。
- `.venv` が壊れている場合は、削除して作り直します。

  ```powershell
  Remove-Item -Recurse -Force .venv
  python -m venv .venv
  ```

### 4. 仮想環境を有効化

```powershell
.\.venv\Scripts\Activate.ps1
```

- 成功すると、プロンプトの先頭に `(.venv)` が付きます。
- PowerShell を新しく開くたびに必要です。
- 「このシステムではスクリプトの実行が無効になっているため…」というエラーが出た場合は、次を実行してから再度有効化します。この設定は、開いているウィンドウ内でだけ有効です。

  ```powershell
  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
  .\.venv\Scripts\Activate.ps1
  ```

- 有効化できたか確認します。

  ```powershell
  (Get-Command python).Source
  ```

  `C:\work\pdftool\.venv\Scripts\python.exe` のように、`.venv` 配下のパスが表示されれば成功です。別のパスが表示された場合は、有効化に失敗しています。

### 5. pip を更新

```powershell
python -m pip install --upgrade pip
```

### 6. doc2md をインストール

```powershell
pip install -e .
```

- プロンプトの先頭に `(.venv)` が付いていることを確認してから実行します。付いていないと、グローバルの Python にインストールされます。
- 末尾の `.` は「今いるフォルダ(`pyproject.toml` がある場所)」を指します。
- 依存パッケージ(python-docx、openpyxl、pdfplumber など)も自動でインストールされます。数分かかることがあります。
- 先にグローバルへインストールしてしまった場合は、仮想環境を有効化してから、この手順をやり直します。グローバル側を消したいときは、仮想環境を有効化していない PowerShell で `pip uninstall doc2md` を実行します。

### 7. 動作確認

```powershell
pip show doc2md
doc2md --help
```

- `pip show doc2md` の `Editable project location` が `...\pdftool\src` なら、仮想環境に正しく入っています。
- `doc2md --help` でヘルプが表示されれば完了です。
- `doc2md` が見つからない場合は、次のいずれかを使います。

  ```powershell
  python -m doc2md.cli.main --help
  .\.venv\Scripts\doc2md.exe --help
  ```

### 2回目以降

PowerShell を新しく開いたときは、移動と有効化だけで使えます。

```powershell
cd C:\work\pdftool
.\.venv\Scripts\Activate.ps1
doc2md convert report.docx --output-dir out
```

### インストールで困ったとき

| 症状 | 原因 | 対処 |
|---|---|---|
| `pip install -e .` で `does not appear to be a Python project` | `pyproject.toml` のないフォルダで実行した | 手順 2 に戻り、`Test-Path .\pyproject.toml` が `True` になるフォルダで実行する |
| `doc2md` が見つからない | 有効化していない、または別の Python にインストールした | 手順 4 を実行し、手順 6 をやり直す。代わりに `python -m doc2md.cli.main` も使える |
| `Activate.ps1` が実行できない | PowerShell の実行ポリシー | 手順 4 の `Set-ExecutionPolicy` を実行する |
| `pip install -e ".[ocr]"` が解釈エラーになる | PowerShell で引用符を付けていない | `".[ocr]"` のように引用符で囲む |
| フォルダを移動したら動かなくなった | `-e` は元のフォルダを参照する | 新しい場所で手順 3〜6 をやり直す |

## オプションのインストール

仮想環境を有効化した状態で、`pyproject.toml` があるフォルダから実行します。PowerShell では `[...]` を必ず引用符で囲みます。

| 目的 | コマンド |
|---|---|
| OCR(RapidOCR) | `pip install -e ".[ocr]"` |
| OCR(Tesseract。本体は別途インストール) | `pip install -e ".[ocr-tesseract]"` |
| 視覚モデル連携 | `pip install -e ".[vision]"` |
| テスト | `pip install -e ".[dev]"` |

## 使い方

```powershell
# 1 ファイルを変換
doc2md convert report.docx --output-dir out

# ディレクトリを再帰的に変換(サブコマンド convert は省略可)
doc2md docs --recursive --output-dir out

# Fidelity 差異があれば失敗にする
doc2md convert data.xlsx --strict

# 4000 文字ごとに Chunk 分割
doc2md convert manual.pdf --chunk-size 4000
```

`doc2md` コマンドが見つからない場合は `python -m doc2md.cli.main` を使ってください。

### サブコマンド

| コマンド | 内容 |
|---|---|
| `convert` | 変換します。省略可能です。 |
| `doctor` | Python、OCR 依存、OCR モデル、視覚モデルの接続を確認します。不足があれば終了コード 1 を返します。 |
| `setup-ocr` | OCR モデルを取得してローカルにキャッシュします。ネットワークに接続する唯一のコマンドです。 |

OCR を使う場合は、先に `pip install -e ".[ocr]"` と `doc2md setup-ocr` を実行してください。`convert` 中にモデルをダウンロードすることはありません。

### 主なオプション

全オプションは `doc2md convert --help` で確認できます。

| オプション | 既定値 | 内容 |
|---|---|---|
| `--output-dir` | `output` | 出力先 |
| `--recursive` | 無効 | ディレクトリを再帰走査 |
| `--overwrite` | 無効 | 既存の出力を上書き。無効時はスキップして警告 |
| `--image-format` | `png` | `png` または `jpeg` |
| `--include-hidden-sheets` | 無効 | 非表示シートも変換 |
| `--grid-sheet-mode` | `auto` | `auto`、`force`、`off` |
| `--ocr` / `--no-ocr` | 有効 | スキャンページの OCR |
| `--ocr-engine` | `rapidocr` | `rapidocr` または `tesseract` |
| `--ocr-lang` | `jpn+eng` | `jpn`、`eng`、`jpn+eng` |
| `--exclude-headers-footers` | 無効 | PDF の繰り返しヘッダー・フッターを除外 |
| `--vision` | 無効 | 図の説明文を視覚モデルで生成 |
| `--vision-endpoint` | `http://127.0.0.1:11434` | ループバックのみ許可 |
| `--vision-model` | `qwen2.5-vl` | モデル名 |
| `--vision-timeout` | 60 | 秒(1〜600) |
| `--chunk-size` / `--chunk-unit` | 分割なし / `chars` | Chunk 分割。単位は `chars` または `tokens` |
| `--jobs` | 1 | 並列数(1〜32) |
| `--timeout` | 600 | 1 ファイルあたりの秒数(1〜86400) |
| `--strict` | 無効 | Fidelity 差異があるファイルを失敗にする |
| `--fidelity-confidence-threshold` | 0.80 | OCR 信頼度の閾値 |
| `--config` | なし | YAML または TOML の設定ファイル。CLI 引数が優先されます |
| `--verbose` | 無効 | 詳細を標準エラー出力へ |

優先順位は、CLI 引数、設定ファイル、既定値の順です。

## 出力

```
output/
├── report.md
├── assets/                  # 文書ごとの画像フォルダの親
│   └── report/              # 文書名ごとのフォルダ。切り出した画像、スキャンページ画像
│       └── p001-001.png
└── conversion_report.json   # 成否、警告、エラー、Figure 数、Fidelity 結果など
```

- Markdown は UTF-8(BOM なし)で、先頭に Front Matter(元ファイル名、形式、変換日時、ツールバージョンなど)が付きます。
- 入力にディレクトリを指定した場合、相対パス構造を出力先に再現します。
- 終了コードは、失敗したファイルが 1 件以上あるか、設定やオプションが不正な場合に 1 です。

## 既知の制約

- 画像は文書ごとの `assets/<文書名>/` に保存され、同じ出力フォルダの文書同士で上書きしません。`--overwrite` は対象文書の `assets/<文書名>/` だけを置き換えます。
- 以前のバージョンが作った `assets/` 直下の画像は移動も削除もしません。混在する場合は手動で削除するか、別の出力先を使ってください。
- 同じフォルダの `a.docx`、`a.xlsx`、`a.pdf` はすべて `a.md` と `assets/a/` になります。2 つ目以降は、`--overwrite` を付けない限りスキップされます。
- OCR の実動作と `setup-ocr` のモデル取得 URL は未検証です。
- Fidelity 検証は、空白・改行・行頭の採番マーカーの違いを無視します。ドット付きの数字で始まる行頭は両側から除いて比較するため、その部分の欠落は検出できません。
- PDF のベクター図は画像化されません。
- Excel の図形と矢印は画像化しません。図形内のテキストと関係だけを出力し、画像データを取り出せない図は、Markdown には出力せず、`conversion_report.json` の警告にだけ記録します。画像化できなかった図形・グラフは、Markdown に何も出ません。失敗した図のキャプションも Markdown には出力せず、`conversion_report.json` の `exclusions`(`category` が `failed_figure_caption`)に記録します。Fidelity 検証は、このキャプションを欠落として報告しません。
- ブロック矢印(右・左・上・下・左右)の関係は、矢印の向きの両側に、交差方向の重なりが 50% 以上の図形がちょうど1つある場合だけ出力します。回転・反転を反映し、90度の倍数でない回転は曖昧として扱います。曖昧な矢印と、片側しか解決できないコネクタは、関係行を出力せず `conversion_report.json` の警告に記録します(変換は失敗にならず、`--strict` でも同じです)。「不明」は出力しません。同じ関係は1回だけ出力します。
- コネクタの矢じりの向きは解釈しません。関係は常に「始点 → 終点」で出力します。
- Word のテキストボックスで、本文中のアンカー位置を特定できないものは出力せず、警告を記録します。Fidelity 検証では欠落として報告されます。ヘッダーとフッターのテキストボックスは対象外です。
- PDF で「•」などの記号だけの行が本文の行と別に抽出される場合、記号を見出しにせず、縦位置が重なる右側の本文と対応づけて `- 本文` のリスト項目にします。対応する本文がない記号は見出しにせず段落として残し、ページ位置つきの警告を1件記録します。画像や図形で描かれた記号は対象外で、本文は従来どおり段落になります。
- PDF の見出しの検出は限定的です。たとえば本文と同じサイズの番号付き見出し(「1.1 手順」など)は、見出しにならないことがあります。

## テスト

```powershell
pip install -e ".[dev,vision]"
pytest tests -q
```

## 仕様

要件、設計、タスクは `.kiro/specs/document-to-markdown-converter/` にあります。
