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

### OCR を Tesseract で使う(Windows)

日本語のスキャン PDF を変換する場合は、Tesseract をおすすめします。既定の RapidOCR が使う認識モデルは中国語用のため、ひらがなやカタカナが別の漢字に化けることがあります。

Tesseract は、使う PC ごとに最初の 1 回だけ次の準備が必要です。`convert` はネットワークに接続しません。`doc2md setup-ocr` は RapidOCR 用のモデルを取得するコマンドなので、Tesseract では不要です。

| 必要なもの | 入手方法 |
|---|---|
| Tesseract 本体 | インストーラ `tesseract-ocr-w64-setup-5.x.x.exe` を実行する |
| 日本語データ `jpn.traineddata` | Tesseract の `tessdata` フォルダに置く |
| `pytesseract` | `pip install -e ".[ocr-tesseract]"` |
| PATH の設定 | `C:\Program Files\Tesseract-OCR` を PATH に追加する |

#### 1. Tesseract 本体をインストールする

[UB Mannheim の配布ページ](https://github.com/UB-Mannheim/tesseract/wiki)から、64 ビット版のインストーラ(`tesseract-ocr-w64-setup-5.x.x.exe`)をダウンロードして実行します。

- 5.x 系の最新版を選びます。ファイル名に `alpha`、`beta`、`dev` が付いた試験版は避けます。
- インストール先は既定の `C:\Program Files\Tesseract-OCR` のままにします。
- `git clone` は不要です。clone してもソースコードしか取得できません。

`winget` が使える場合は、管理者権限の PowerShell で次のコマンドでも導入できます。

```powershell
winget install --id UB-Mannheim.TesseractOCR -e
```

#### 2. 日本語データを入れる

インストーラの「Additional language data (download)」で Japanese を選んだ場合、この手順は不要です。一覧で見つからない場合や選び忘れた場合は、管理者権限の PowerShell で次を実行します。

```powershell
Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_best/raw/main/jpn.traineddata" -OutFile "C:\Program Files\Tesseract-OCR\tessdata\jpn.traineddata"
```

`tessdata_best` は精度を重視したデータです。処理が遅い場合は、URL の `tessdata_best` を `tessdata` に替えると速くなります。

#### 3. PATH を通す

doc2md は PATH 上の `tesseract.exe` を使います。ユーザー環境変数に追加します(管理者権限は不要です)。

```powershell
$p = [Environment]::GetEnvironmentVariable("Path", "User")
[Environment]::SetEnvironmentVariable("Path", "$p;C:\Program Files\Tesseract-OCR", "User")
```

追加したら、PowerShell(Kiro や VS Code の中のターミナルを含む)を開き直します。開き直さないと、新しい PATH が反映されません。

#### 4. doc2md 側の準備と確認

仮想環境を有効化した状態で実行します。

```powershell
pip install -e ".[ocr-tesseract]"
tesseract --list-langs
doc2md doctor --ocr-engine tesseract
```

- `tesseract --list-langs` の一覧に `jpn` と `eng` があれば、日本語データは入っています。
- `doctor` の結果に `OCR依存(tesseract)` の不足がなければ、準備完了です。

#### 5. 変換する

```powershell
doc2md convert scan.pdf --output-dir out --ocr-engine tesseract
```

#### インターネットに接続できない PC に導入する

インストーラと `jpn.traineddata` は、どちらも単体のファイルです。接続できる PC で取得したものを、共有フォルダなどで配ります。`pytesseract` は、接続できる PC で `pip download pytesseract -d wheels` を実行して取得します。導入先の PC では、`pip install --no-index --find-links wheels pytesseract` でインストールします。

#### Tesseract で困ったとき

| 症状 | 原因 | 対処 |
|---|---|---|
| `Tesseract 本体がインストールされていません` | `tesseract.exe` が PATH にない | 手順 3 を実行し、PowerShell を開き直す |
| `Tesseractに言語データがありません: jpn` | `jpn.traineddata` がない | 手順 2 を実行する |
| 日本語の単語の間に空白が入る | Tesseract は日本語を細かい単語に分けて返す | 対処は不要です。日本語の文字の間と、日本語と英数字(`A-Z`、`a-z`、`0-9`)の間の空白は、変換時に自動で取り除きます。ASCII の語の間(`Operation Only` など)と、日本語と記号の間の空白は残ります |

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

RapidOCR で OCR を使う場合は、先に `pip install -e ".[ocr]"` と `doc2md setup-ocr` を実行してください。Tesseract を使う場合は「OCR を Tesseract で使う(Windows)」の手順に従います。`convert` 中にモデルをダウンロードすることはありません。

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
| `--fidelity-confidence-threshold` | 0.80 | OCR 信頼度の閾値。未満の行に `ocr-low-confidence` のマーカーを付ける |
| `--ocr-exclude-threshold` | 0.50 | この値未満の信頼度の OCR 行を本文から除外する。0 以上 1 以下、0 で除外なし |
| `--config` | なし | YAML または TOML の設定ファイル。CLI 引数が優先されます |
| `--verbose` | 無効 | 詳細を標準エラー出力へ |

優先順位は、CLI 引数、設定ファイル、既定値の順です。設定ファイルでは、`--ocr-exclude-threshold` に対応するキーは `ocr_exclude_threshold` です(例: `ocr_exclude_threshold: 0.5`)。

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
- OCR したページは、ページ画像へのリンク `![page N](assets/<文書名>/pNNN-scan.png)` が、OCR 結果(`<!-- ocr-text: ... -->`)の直前の行に出力されます。Markdown のプレビューでページ画像を確認できます。

## 変換した Markdown を AI ツールに安全に読ませる

OCR 由来の Markdown には、誤字や、図の中を読み取ったゴミの文字列が含まれることがあります。GitHub Copilot は主にテキストだけを読み、リンクされた画像を開けません。そのため、ゴミの文字列が事実として扱われるおそれがあります。

doc2md は、信頼度が `--ocr-exclude-threshold`(既定 0.50)未満の OCR 行を本文から除外します。連続する除外行は、次の2行に置き換わります。

```
<!-- ocr-excluded: {"page": 1, "lines": 2, "reason": "low_confidence", "threshold": 0.5} -->
(図内の文字は判読できないため省略しました。ページ画像を参照してください)
```

- `ocr-excluded` コメントの `lines` は除外した行数、`threshold` は使った閾値です。
- 注記の行は、内容が欠けているのではなく、判読できない文字を省略したことを示します。
- 除外した行と信頼度は `conversion_report.json` に残り、ページごとに警告が1件出ます。
- 信頼度が 0.50 以上 0.80 未満の行は本文に残り、`ocr-low-confidence` のマーカーが付きます。

AI ツールには、次の指示を、**自分のプロジェクトのリポジトリ**に置きます(doc2md のリポジトリには置きません)。Claude Code では、プロジェクト直下の `CLAUDE.md` に書きます。GitHub Copilot では、`.github/copilot-instructions.md` に書きます。内容は同じです。そのままコピーして使えます。

````markdown
## 変換した Markdown の扱い

- フロントマターに `ocr_used: true` がある Markdown は OCR 由来です。誤字を含む可能性があります。
- 図やグラフの内容は、各ページの `![page N](assets/...)` の画像で確認してください。
- `ocr-excluded` の箇所は、判読できない文字を省略しています。内容を推測で補わず、ページ画像を確認してください。
- 画像を確認できない場合は、図の内容を推測で補わないでください。
````

補足です。Claude Code は、パスを指定して画像ファイルを開けます。VS Code の Copilot は、一般に、画像をチャットに添付する必要があります。そのため、Markdown のテキスト自体が利用者を誤解させないように、ゴミの除外と省略の注記を出力します。

## 既知の制約

- 画像は文書ごとの `assets/<文書名>/` に保存され、同じ出力フォルダの文書同士で上書きしません。`--overwrite` は対象文書の `assets/<文書名>/` だけを置き換えます。
- 以前のバージョンが作った `assets/` 直下の画像は移動も削除もしません。混在する場合は手動で削除するか、別の出力先を使ってください。
- 同じフォルダの `a.docx`、`a.xlsx`、`a.pdf` はすべて `a.md` と `assets/a/` になります。2 つ目以降は、`--overwrite` を付けない限りスキップされます。
- OCR の実動作と `setup-ocr` のモデル取得 URL は未検証です。
- OCR したページは、ページ全体の画像を `![page N](...)` として出力します。グラフや図の領域だけを切り出すことはしません。
- OCR の信頼度が 0.50 未満の行(`--ocr-exclude-threshold` で変更可能)は本文から除外されます。除外の目印は `<!-- ocr-excluded: ... -->` コメントと省略の注記です。除外した行と信頼度は `conversion_report.json` で確認できます。
- Fidelity 検証は、空白・改行・行頭の採番マーカーの違いを無視します。ドット付きの数字で始まる行頭は両側から除いて比較するため、その部分の欠落は検出できません。
- PDF の背景画像と下敷き画像は、図として出力しません。ページ上の部分が画像の50%未満の画像(`background_on_page`)、ページ面積の90%以上を覆う画像で、ほかのラスター画像かベクター図形があるページのもの(`background_coverage`)、後から描かれた画像の面積の90%以上を覆い、その画像が自身の面積の50%以上の大きさである下敷きの画像(`underlay`)が対象です。判定は画像の位置・大きさ・描画順だけで行い、本文の量は使いません。除外した画像ごとに、ページ番号、図 ID、規則名を含む警告を `conversion_report.json` に1件記録します。残る図の ID は変わらないため、除外した画像の番号は欠番になります。しきい値は `pdf_parser.py` のモジュール定数(`BACKGROUND_PAGE_COVERAGE=0.90`、`MIN_ON_PAGE_RATIO=0.50`、`CONTAINMENT_RATIO=0.90`、`MIN_INNER_AREA_RATIO=0.50`)で、設定ファイルと CLI オプションにはありません。
- PDF の画像はページ上の範囲を描画して切り出すため、残した画像の上に本文や他の描画物が重なっていると、画像に写り込みます。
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
