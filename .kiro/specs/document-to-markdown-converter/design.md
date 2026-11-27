# 設計書

## Overview

本機能は、Excel(.xlsx)、Word(.docx)、PDF(.pdf)の設計書をMarkdownへ変換するPythonパッケージ兼CLIツールである。すべての処理(テキスト抽出、表構造の再構成、図の切り出し、OCR、任意の視覚モデル呼び出し)をローカルマシン上で実行し、ループバックアドレス以外への通信を行わない。

設計方針は以下の3点である。

1. **フォーマット非依存の中間表現(IR)を導入する**: Word/Excel/PDFの各パーサは、共通の中間表現(`DocumentModel`)へ変換する責務のみを持つ。Markdown生成、Figure参照の解決、Front Matter生成、Chunk分割はすべてこの中間表現に対して行う。これにより、要件3〜12で求められる「出現順序の保持」「Figureの位置情報」「Front Matterのラウンドトリップ」などの横断的要件を、フォーマットごとに重複実装せずに満たす。
2. **ローカル境界を1箇所に集約する**: ネットワーク接続を行うのはVision_DescriberクライアントとSetup_Command(OCRモデル取得)のみであり、いずれも接続前に必ず「許可されたホスト(localhost/127.0.0.1/::1)検証」または「ネットワーク取得はSetup_Command実行時のみ」という共通ガード(`LoopbackGuard`、`NoNetworkDuringConvertGuard`)を経由させる。これにより要件1.4〜1.6、1.18、10.6、10.8を一か所の実装・テストで保証する。
3. **失敗の分離**: 複数Source_Documentのバッチ処理において、1件の失敗が他件に影響しないよう、ファイル単位でtry/exceptし、Conversion_Reportに記録してから処理を継続する(要件2.11、14.8)。
4. **導入の最小化**: OSレベルのバイナリ導入を避け、`uv`による1コマンド導入を第一の案内とし、OCRは既定でONNX Runtimeベースの`RapidOCR`(Pythonパッケージのみで導入可能)を用いる。Tesseractは任意の代替エンジンとして選択可能にする(要件1.10〜1.14)。`doctor`/`setup-ocr`サブコマンドにより、環境診断とモデル取得を変換処理から分離する(要件1.15〜1.22)。
5. **文字の忠実性を独立した検証ステップで保証する**: パーサ・レンダラのロジックに「文字を変更しない」という制約を実装規約として課すだけでなく、それが実際に守られているかを変換完了ごとに機械的に再検証する`FidelityChecker`を導入する(要件16)。`FidelityChecker`は、各パーサの出力(`DocumentModel`)に依存せず、Source_Documentから独立した経路でテキストを再抽出し、出力Markdownから`Converter_Notation`を除去して復元したテキストと比較する。これにより「パーサのロジックが正しい」という前提に依存せず、実際の出力に対する欠落・余剰・差異を検出できる。本文文字列に対しては、Unicode正規化・空白変更・全角半角統一などの"文字を変える"処理を一切呼び出さないことをコーディング規約として定め、`Reversible_Escape`(本設計の「Converter_Notationとエスケープ規則」参照)のみで構文衝突を回避する。

### 対象外（本設計のスコープ外）

- クラウドLLM/クラウドOCRの利用(要件1により禁止)
- GUIの提供(CLIのみ)
- .doc/.xls等の旧バイナリ形式(.docx/.xlsx/.pdfのみ対応)

## Architecture

### 全体構成

```mermaid
flowchart TB
    CLI[CLI<br/>argparse based] --> ConfigLoader[ConfigLoader<br/>CLI引数 + 設定ファイル統合]
    ConfigLoader --> Orchestrator[ConversionOrchestrator]
    Orchestrator --> FileWalker[FileWalker<br/>単一/ディレクトリ/再帰]
    FileWalker --> Orchestrator
    Orchestrator --> ParallelExecutor[並列実行制御<br/>concurrent.futures]
    ParallelExecutor --> PipelineDocx[DocxPipeline]
    ParallelExecutor --> PipelineXlsx[XlsxPipeline]
    ParallelExecutor --> PipelinePdf[PdfPipeline]

    PipelineDocx --> Parser1[DocxParser] --> IR[DocumentModel<br/>中間表現]
    PipelineXlsx --> Parser2[XlsxParser] --> IR
    PipelinePdf --> Parser3[PdfParser] --> OCR[OcrEngine<br/>任意]
    OCR --> IR
    Parser3 --> IR

    IR --> FigureExtractor[FigureExtractor]
    FigureExtractor --> Assets[Assets_Directory]
    IR --> VisionDescriber[VisionDescriber<br/>任意・既定無効]
    VisionDescriber -. loopbackのみ .-> LoopbackGuard[LoopbackGuard]

    IR --> MarkdownRenderer[MarkdownRenderer]
    MarkdownRenderer --> FrontMatter[FrontMatterBuilder]
    MarkdownRenderer --> RenderedMd[レンダリング済みMarkdown文字列]

    RenderedMd --> FidelityChecker[FidelityChecker]
    SourceDoc[Source_Document] -. 独立抽出経路 .-> IndependentExtractor[IndependentTextExtractor<br/>パーサ出力に依存しない]
    IndependentExtractor --> FidelityChecker
    FidelityChecker --> FidelityResult[FidelityResult<br/>差異一覧]
    FidelityResult --> Report
    FidelityResult -. strict時に差異1件以上 .-> StrictFail[変換失敗として扱う]

    RenderedMd --> MdFile[Markdownファイル書き込み]
    MdFile --> Chunker[Chunker<br/>任意]
    Chunker --> ChunkFiles[Chunkファイル群]

    Orchestrator --> Report[ConversionReportBuilder]
    Report --> ReportJson[Conversion_Report JSON]
```

`FidelityChecker`はMarkdownRendererが文字列を生成した後、ファイルへの書き込み前に実行される(要件16.8)。これにより、書き込み前に`--strict`判定を行い、不完全なDocument_Outputをディスクに残さずに変換を失敗として扱うことができる(要件16.10)。

### レイヤー構成

| レイヤー | 責務 | 主なモジュール |
|---|---|---|
| CLI層 | 引数解析、Config確定、終了コード制御 | `cli.py` |
| オーケストレーション層 | ファイル走査、並列実行、エラー分離、レポート集約 | `orchestrator.py`, `file_walker.py` |
| パーサ層 | フォーマット別に`DocumentModel`を構築 | `parsers/docx_parser.py`, `parsers/xlsx_parser.py`, `parsers/pdf_parser.py` |
| 補助処理層 | OCR、Figure切り出し、視覚モデル呼び出し | `ocr/`, `figures/`, `vision/` |
| 出力層 | Markdown生成、Front Matter、Chunk分割 | `render/markdown_renderer.py`, `render/front_matter.py`, `chunk/chunker.py` |
| 忠実性検証層 | 独立テキスト抽出、記法除去、差異検出 | `fidelity/independent_extractor.py`, `fidelity/notation.py`, `fidelity/checker.py` |
| 横断関心 | Config、ネットワークガード、レポート | `config.py`, `net_guard.py`, `report.py` |

### 配布とインストール

- パッケージ名: `doc2md`(仮)。`pyproject.toml`でビルドし、Python 3.10以上を対象とする(要件1.1)。
- **推奨導入方法**: `uv tool install doc2md`(常駐インストール)または`uvx doc2md ...`(その場実行)による1コマンド導入を第一に案内する。`uv`が未導入のPython環境でも、`uv`自身がPython 3.10以上を取得して動作させる(要件1.10、1.11)。`pip install doc2md`も同等に利用可能とする。
- エントリポイントは`console_scripts`で`doc2md`コマンドを登録する(要件1.2)。CLIは`convert`(既定)/`doctor`/`setup-ocr`のサブコマンド構成とする(後述「CLIサブコマンド構成」参照)。
- 必須依存は純粋にローカル処理に閉じるライブラリ(`python-docx`, `openpyxl`, `pypdf`または`pdfplumber`, `Pillow`等)のみとし、OSレベルのバイナリ(Tesseract、Poppler、Java、Ghostscript等)を一切要求しない(要件1.12)。
- **OCRのoptional-dependencies**: 既定のOCR_Engineは`doc2md[ocr]`で導入する`rapidocr-onnxruntime`(ONNX Runtimeベース、Pythonパッケージのみで導入可能、OSバイナリ不要)とする(要件1.13)。任意の代替として`pytesseract`(Tesseract呼び出し用、Tesseract本体のOS導入が別途必要)を選択できるようにするが、これは必須依存にも`[ocr]`既定にも含めない。
- **視覚モデルのoptional-dependencies**: `doc2md[vision]`として`httpx`等(Ollama呼び出し用)を分離する(要件1.8)。
- 起動時に機能フラグ(`--ocr`, `--vision`)が指定され、対応パッケージが未インストールの場合は`ImportError`を捕捉し、不足パッケージ名および次に実行すべき導入コマンド1つ(例: `pip install "doc2md[ocr]"`)を含む日本語メッセージをstderrに出し、変換を開始せず終了コード1で終了する(要件1.9)。

### pyproject.toml 依存構成(抜粋)

```toml
[project]
name = "doc2md"
requires-python = ">=3.10"
dependencies = [
    "python-docx>=1.1",
    "openpyxl>=3.1",
    "pdfplumber>=0.11",
    "pypdf>=4.0",
    "Pillow>=10.0",
    "PyYAML>=6.0",
]

[project.optional-dependencies]
ocr = ["rapidocr-onnxruntime>=1.3", "onnxruntime>=1.17"]
ocr-tesseract = ["pytesseract>=0.3"]  # 任意の代替エンジン。OS側にTesseract本体が必要
vision = ["httpx>=0.27"]

[project.scripts]
doc2md = "doc2md.cli:main"
```

- `[ocr]`には`rapidocr-onnxruntime`と`onnxruntime`のみを含め、OSバイナリへの依存を持たない(要件1.8、1.13)。
- `[ocr-tesseract]`は任意選択であり、`--ocr-engine tesseract`指定時にのみ必要になる(要件1.14)。導入手順にはTesseract本体のOS別導入コマンド案内を含める。

## Components and Interfaces

### 1. CLI (`cli.py`)

```python
def main(argv: list[str] | None = None) -> int:
    """エントリポイント。戻り値は終了コード。サブコマンドにディスパッチする。"""
```

#### CLIサブコマンド構成

`doc2md`は3つのサブコマンドを持つ。サブコマンド省略時は`convert`が既定として扱われ、既存の引数仕様(位置引数+オプション)との後方互換を保つ(つまり`doc2md path/to/file.docx`は`doc2md convert path/to/file.docx`と等価)。

| サブコマンド | 役割 | ネットワーク | 関連要件 |
|---|---|---|---|
| `convert`(既定) | ファイル/ディレクトリの変換を実行 | ループバックのみ(Vision有効時) | 要件2〜15 |
| `doctor` | 変換に必要な環境を診断し、不足項目と導入コマンドを表示 | 視覚モデルのエンドポイントへの到達確認のみ(ループバック) | 要件1.19〜1.22 |
| `setup-ocr` | 既定OCR_Engine(RapidOCR)のモデルを取得・保存 | 外部ネットワーク(モデル配布元)への接続が発生する唯一のコマンド | 要件1.15〜1.18 |

- `convert`サブコマンドの引数は従来通り: 入力パス(位置引数)、`--output-dir`、`--recursive`、`--include-hidden-sheets`、`--grid-sheet-mode {auto,force,off}`、`--image-format {png,jpeg}`、`--ocr/--no-ocr`、`--ocr-engine {rapidocr,tesseract}`、`--ocr-lang`、`--vision`、`--vision-endpoint`、`--vision-model`、`--vision-timeout`、`--chunk-size`、`--chunk-unit {chars,tokens}`、`--overwrite`、`--jobs`、`--timeout`、`--config`、`--verbose`、`--version`、`--strict`、`--fidelity-confidence-threshold`(既定0.80)、`--ocr-exclude-threshold`(信頼度がこの値未満のOCR行を本文から除外する。0以上1以下、既定0.50、0で除外なし。`ocr-output-fixes`)、`--exclude-headers-footers`(ヘッダー・フッター除外オプション、既定で無効、要件6.10)。`--ocr-engine`、`--strict`、`--fidelity-confidence-threshold`、`--exclude-headers-footers`が新規追加分であり、既定値はそれぞれ`rapidocr`(要件1.13、1.14)、無効(要件16.10)、`0.80`(要件16.17)、無効(要件6.10)。
- `--help`/`--version`は`argparse`の標準動作でexit 0(要件1.2、13.7、13.8)。
- 引数解析後、`ConfigLoader.load(cli_args)`を呼び`Config`を得る。不正な値は`ConfigError`として捕捉し、stderrへ出力して終了コード1(要件13.3、13.5、13.6)。
- `convert`サブコマンドの実行経路では、OCRモデルの取得(ネットワークアクセス)を行う関数は一切呼び出さない。既定OCR_Engine(RapidOCR)がモデル未取得と判定した場合、`doc2md setup-ocr`の実行を案内する日本語警告をstderrへ出力するのみで、外部へ接続しない(要件1.15、1.18)。

#### `doctor`サブコマンド (`cli/doctor.py`)

```python
@dataclass
class DoctorCheckResult:
    name: str                  # 例: "Python バージョン", "OCR依存(rapidocr)", "OCRモデル", "視覚モデル接続"
    available: bool
    detail_ja: str             # 状態の説明(日本語)
    install_command: str | None  # 不足時の導入コマンド(例: "pip install \"doc2md[ocr]\"")

def run_doctor(config: Config) -> list[DoctorCheckResult]: ...
```

- 確認項目は以下の4点(要件1.19):
  1. **Pythonバージョン**: `sys.version_info >= (3, 10)`。
  2. **OCRのオプション依存**: 選択中の`--ocr-engine`に対応するパッケージ(`rapidocr-onnxruntime`または`pytesseract`)がインポート可能か。
  3. **OCRモデルの有無**: RapidOCR選択時はモデルキャッシュディレクトリにモデルファイルが存在するか(ネットワークアクセスなしで判定)。
  4. **視覚モデルのエンドポイントへの接続可否**: `--vision`関連設定のエンドポイント(既定`http://127.0.0.1:11434`)への到達確認。エンドポイントは`LoopbackGuard`を通過させたうえで接続を試みる。未導入(接続不可)の場合は、導入手順と「視覚モデルは任意機能であり既定で無効である」旨を日本語で表示する(要件1.22)。
- 各項目の状態(利用可能/不足)を日本語で標準出力に表示する(要件1.19)。
- 不足項目が1件以上ある場合、不足項目ごとに導入コマンドを表示し、終了コード1で終了する(要件1.20)。不足項目が0件の場合は終了コード0で終了する(要件1.21)。

#### `setup-ocr`サブコマンド (`cli/setup_ocr.py`)

```python
def run_setup_ocr(config: Config, downloader: ModelDownloader) -> int: ...

class ModelDownloader(Protocol):
    def fetch(self, engine: str) -> DownloadResult: ...
```

- 選択中(既定RapidOCR)のOCRモデルをネットワーク経由で取得し、ローカルのモデルキャッシュディレクトリへ保存する(要件1.16)。
- 取得の成功または失敗を日本語で標準出力/標準エラー出力に表示する。失敗時は終了コード1(要件1.16)。
- OCRモデルがパッケージへ同梱されている構成(将来的な同梱配布)の場合、`setup-ocr`を実行しなくてもOCRが動作する。この判定はモデルキャッシュ確認ロジック(`doctor`と共通)で行う(要件1.17)。
- `setup-ocr`はネットワーク接続を行う唯一のコマンドであり、ここで取得したモデルファイルはローカルのモデルキャッシュディレクトリに保存される。`convert`実行時はこのキャッシュを読むのみでネットワークへは接続しない(要件1.18)。

### 2. Config (`config.py`)

```python
@dataclass(frozen=True)
class Config:
    output_dir: Path = Path("output")
    recursive: bool = False
    include_hidden_sheets: bool = False
    grid_sheet_mode: Literal["auto", "force", "off"] = "auto"
    image_format: Literal["png", "jpeg"] = "png"
    ocr_enabled: bool = True
    ocr_engine: Literal["rapidocr", "tesseract"] = "rapidocr"
    ocr_lang: str = "jpn+eng"
    vision_enabled: bool = False
    vision_endpoint: str = "http://127.0.0.1:11434"
    vision_model: str = "qwen2.5-vl"
    vision_timeout_sec: int = 60
    chunk_size: int | None = None
    chunk_unit: Literal["chars", "tokens"] = "chars"
    overwrite: bool = False
    jobs: int = 1
    per_file_timeout_sec: int = 600
    verbose: bool = False
    exclude_headers_footers: bool = False
    strict: bool = False
    fidelity_confidence_threshold: float = 0.80
    ocr_exclude_threshold: float = 0.50   # この値未満のOCR行を本文から除外(0以上1以下、0で除外なし。ocr-output-fixes)

class ConfigLoader:
    def load(self, cli_args: argparse.Namespace) -> Config: ...
    def from_file(self, path: Path) -> dict: ...  # YAML/TOML設定ファイル
    def to_file_dict(self, config: Config) -> dict: ...  # ラウンドトリップ用
```

- 優先順位: CLI引数 > 設定ファイル > デフォルト値(要件13.4)。
- 設定ファイル形式はYAML(拡張子`.yml`/`.yaml`)またはTOML(`.toml`)を自動判定。
- `to_file_dict`と`from_file`の組み合わせでラウンドトリップ(要件13.9)を保証するため、`Config`の全フィールドをプリミティブ型(str/int/float/bool/None)のみで構成する。

### 3. FileWalker (`file_walker.py`)

```python
def collect_source_documents(
    input_path: Path, recursive: bool
) -> tuple[list[Path], list[SkippedFile]]:
    """対象拡張子(.xlsx/.docx/.pdf)のファイル一覧と、スキップしたファイル一覧を返す。"""
```

- 単一ファイル指定時は拡張子チェックのみ(要件2.1、2.10)。
- ディレクトリ指定時は直下のみ、`recursive=True`時は`os.walk`相当で全階層(要件2.2、2.3)。
- 存在しないパスは`FileNotFoundError`を上げ、CLI層でstderr出力とexit非ゼロに変換(要件2.8)。

### 4. ConversionOrchestrator (`orchestrator.py`)

```python
class ConversionOrchestrator:
    def run(self, documents: list[Path], config: Config) -> ConversionReport: ...
    def _convert_one(self, path: Path, config: Config) -> FileResult: ...
```

- `concurrent.futures.ProcessPoolExecutor(max_workers=config.jobs)`で並列化(要件15.1)。`jobs=1`なら逐次実行と同義。
- 各`_convert_one`呼び出しに`per_file_timeout_sec`を適用し、`TimeoutError`時は該当ファイルを失敗として記録し、生成中の中間ファイルを削除する(要件15.7)。
- 1ファイルの例外はすべて捕捉し、`FileResult(status="failed", error=...)`としてレポートに積み、処理を継続する(要件2.11、14.8)。
- 出力先が既存かつ`overwrite=False`の場合はスキップしてConfigの警告として記録(要件11.14)。

### 5. 中間表現 DocumentModel (`model.py`)

パーサ層の出力であり、Markdown生成・Figure処理・Chunk分割の入力となる共通データ構造。詳細は Data Models セクションに記載。

### 6. パーサ層

#### DocxParser (`parsers/docx_parser.py`)

- `python-docx`でXMLツリーを走査し、段落・見出し・リスト・表・ハイパーリンク・脚注・画像を出現順に`DocumentModel`の`Block`列へ変換する(要件3.1〜3.9)。
- 見出しスタイル名(`Heading 1`〜`Heading 9`)からレベルを取得し、7以上は6に飽和させる(要件3.2)。
- 表セルの結合は`python-docx`の`tc.grid_span`/`vMerge`から判定し、結合がMarkdown表の格子で表現できない場合（不規則な結合がある場合）はHTML`<table>`に`colspan`/`rowspan`を付与して出力する(要件3.6)。`DocxParser._table`は、`colspan > 1`または`rowspan > 1`のセルが1つでもあれば`is_html_required`を設定する(縦結合のみ、横結合のみ、2次元結合のいずれも対象)。結合継続セルは`is_merge_origin=False`とし、レンダラは変更しない。span のない表は従来どおりパイプ表で出力する。
- 壊れたファイル/暗号化ファイルは`python-docx`の例外(`PackageNotFoundError`等)を`DocumentParseError`に変換し、呼び出し元(Orchestrator)に伝播させ、部分出力を行わない(要件3.10)。

#### XlsxParser (`parsers/xlsx_parser.py`)

- `openpyxl`(`data_only=True`)でシートを読み、各セルの表示書式を`openpyxl`のnumber_format変換ロジックで文字列化する(要件4.6)。
- 非表示シート判定は`sheet_state in ("hidden", "veryHidden")`(要件4.2、4.3)。
- 数式セルで計算結果キャッシュが無い場合(`data_only=True`で値が`None`)は空文字を出力し、警告を`WarningCollector`へ積む(要件4.5)。
- 空行/空列除去、改行の`<br>`変換、`|`エスケープを表構築時に適用(要件4.7〜4.9)。
- コメント(`cell.comment`)をシート末尾の一覧として収集(要件4.10)。
- 矩形のデータ領域分割は後述`RegionDetector`で実施(要件4.11)。
- Grid_Sheet判定・結合セル処理は`GridSheetAnalyzer`に委譲(要件5章)。

#### GridSheetAnalyzer (`parsers/grid_sheet.py`)

```python
def is_grid_sheet(sheet: Worksheet, override: Literal["auto","force","off"]) -> bool: ...
def merge_label_value_pairs(sheet: Worksheet) -> list[LabelValuePair]: ...
```

- 列数5以上かつ80%以上の列の幅(`column_dimensions[col].width`、既定2.5文字幅相当の閾値)が2.5文字幅以下、という条件でGrid_Sheetを判定する(要件5.4)。`override`が`force`/`off`の場合は判定結果を上書きし、適用した旨をレポートに記録する(要件5.6)。
- 判定結果とその閾値を`Conversion_Report`に1エントリとして記録する(要件5.5)。
- 結合セルは左上セルの値を保持し、他セルは空として扱う。Grid_Sheet上で横並びに結合されたラベル/値ペアは「ラベル: 値」として連結する(要件5.3、5.7)。
- 構造化できないシートは平坦なテキスト(上から下、左から右)として出力し、警告を記録する(要件5.8)。
- 結合範囲は項目の境界とする。`_row_items`は、直前のセルまたは現在のセルが結合範囲の起点(`origins`)である場合、隣接していても連結せず新しい項目を始める。結合範囲を含まない隣接セル(1文字ずつ入る書式)は従来どおり連結する(要件5.3)。`merge_label_value_pairs`と`analyze_grid_sheet`は変更せず、1行に項目が1つしかないシートの警告は維持する(要件5.7、5.8)。

#### RegionDetector (`parsers/region_detector.py`)

- 完全空行・完全空列で分割される矩形領域を検出し、シート内の上→下、同じ高さなら左→右の順に領域リストを返す(要件4.11)。各領域は独立したMarkdown表として出力する。

#### PdfParser (`parsers/pdf_parser.py`)

- `pdfplumber`(内部で`pdfminer.six`)を用いてページ単位でテキスト・座標・フォントサイズ・表構造・画像を抽出する。
- テキストレイヤの有無はページ内`extract_text()`の文字数(1文字以上)で判定する(要件7.2)。
- 見出し推定: しおり(`PdfReader.outline`)が存在する場合はその階層(最大6段階)をそのまま見出しレベルに使う(要件6.7)。しおりが無い場合は、本文の最頻フォントサイズを基準に、それより大きいフォントサイズを大きい順に最大6段階へ量子化して見出しレベルを割り当てる(要件6.2)。
- 表検出は`pdfplumber`の`extract_tables()`(線分検出 + テキスト位置によるフォールバック)を用い、結合セルはセル内容が空かつ隣接セルと同一矩形内と判定されたものを対象セルとして空のまま出力し行列数を保持する(要件6.3、6.4)。
- 複数段組は、ページ内テキスト要素のx座標をクラスタリングして段を検出し、左の段から順に上から下に読む(要件6.5)。
- ページ区切りは各ページ本文の先頭にHTMLコメント形式のメタマーカー(例: `<!-- page: 3 -->`)として出力する(要件6.6)。
- ヘッダー/フッター除去: 全ページの80%以上(かつページ数3以上)で同一テキストが同一相対位置に出現する行を検出し、本文から除外する(要件6.9)。
- パスワード保護されたPDFは`pypdf`で復号を試み、失敗時は`DocumentParseError(reason="password_protected")`として変換失敗を扱う(要件6.8)。
- テキストレイヤの無いページはScanned_Pageとして`OcrEngine`に委譲する(要件6.10、要件7)。
- 段落の行連結: `parsers/pdf_layout.py`の純関数`join_paragraph_lines`が、読み順に並んだ本文行(`ParaLine`: text、x0、x1、top、bottom、size)を、(1)縦の間隔が0以上`PARA_GAP_RATIO * size`未満、(2)フォントサイズが同じ、(3)`x0`の差が`size`以内、(4)直前の行の`x1`が段の右端から`RIGHT_EDGE_TOLERANCE * size`以内、(5)どちらの行も箇条書き記号や番号で始まらない、の5条件で同じ段落へ連結する(要件6.1)。連結の文字列は、行末と行頭がともに日本語の文字なら空白なし、それ以外は半角空白1つとし、行の文字は変更しない。`Heading`、`Table`、`ImageRef`を出力する時点で保留中の本文行をフラッシュする。
- ラスター画像の取得: `_page_section`は`kind == "image"`の`ImageRef`について、`bbox`をページ境界(`page.bbox`)と交差させたうえで`page.crop(bbox).to_image(resolution=OCR_RENDER_DPI)`で描画し、PNGの`image_bytes`として保持する(要件8.5)。描画に失敗した場合は`image_bytes`を`None`のままにし、パース全体は失敗にしない。ベクター図(`kind == "vector"`)は従来どおりで、画像化の対象外である。

### 7. OcrEngine (`ocr/engine.py`)

```python
class OcrEngine(Protocol):
    def recognize(self, image: PILImage, lang: str) -> OcrResult: ...

class RapidOcrEngine:
    """既定のOCR_Engine。ONNX Runtimeベース(rapidocr-onnxruntime)。OSバイナリ不要。"""
    def recognize(self, image: PILImage, lang: str) -> OcrResult: ...

class TesseractOcrEngine:
    """任意の代替OCR_Engine。Tesseract本体のOS側導入が必要。"""
    def recognize(self, image: PILImage, lang: str) -> OcrResult: ...

def build_ocr_engine(config: Config) -> OcrEngine:
    """config.ocr_engine ("rapidocr" | "tesseract") に応じたインスタンスを生成する。"""
```

- 既定実装は`RapidOcrEngine`(`rapidocr-onnxruntime`、ONNX Runtimeベース、OSレベルのバイナリ導入不要)とする(要件1.13)。`config.ocr_engine="tesseract"`が明示的に指定された場合のみ`TesseractOcrEngine`(`pytesseract`、Tesseract本体が別途必要)を使用する(要件1.14)。`build_ocr_engine`は設定値とエンジン実装クラスを1対1に対応付ける。
- 言語コード`jpn`/`eng`/`jpn+eng`をサポートする(要件7.5)。日本語の認識精度そのものはエンジン・言語資源に依存するため自動テストでは保証せず、実機でのサンプル文書による検証を統合テストで行う(要件7.4、「Testing Strategy」内のリスクと検証方針を参照)。
- OCR出力の後処理(`ocr-output-fixes`):
  - ページ画像の可視リンク: `markdown_renderer._render_ocr` が、`ocr-text` コメントの直前の1行に `![page N](相対パス)` を出力する(要件16.16)。パスは `_url` で空白と括弧をエスケープする。図IDのメタデータは付けず、`ocr-text` コメントの内容は変えない。
  - 空白の正規化: 純関数 `normalize_ocr_line`(`ocr/text_normalize.py`)を `PdfOcrIntegration.hook` の `engine.recognize` の直後に1回だけ適用する(すべてのエンジンが対象。エンジンの出力と信頼度の値は変えない)。改行を除く空白の連続のうち、前後が(日本語, 日本語)、(日本語, ASCII英数字)、(ASCII英数字, 日本語)のものだけを取り除く。ASCII同士、ASCIIの記号との隣接、行頭・行末の空白は残す。冪等である。
  - 低信頼度行の除外: 空白の正規化の後、`confidence < ocr_exclude_threshold`(既定0.50)の行を `hook` が除外する。連続する除外行は、`ocr-excluded` コメント(`page`、`lines`、`reason`、`threshold`)と省略の注記(「(図内の文字は判読できないため省略しました。ページ画像を参照してください)」)に置き換える。除外行は `ocr-low-confidence` コメントに出さず、Conversion_Report には `excluded` として残し、ページごとに警告を1件出す。
- 指定言語が利用不可(選択中エンジンの対応言語一覧に無い)場合は`UnsupportedLanguageError`を上げ、CLI層でexit非ゼロ(要件7.6)。
- `--no-ocr`指定時はOCRをスキップし、ページ番号を含む警告を記録(要件7.7)。
- OCRライブラリ未インストール時は`ImportError`を捕捉し、不足パッケージ名と導入コマンド(`pip install "doc2md[ocr]"`等、選択中エンジンに応じて`doc2md[ocr]`または`doc2md[ocr-tesseract]`+OS導入手順)を含む日本語警告を表示し、該当ページを画像化してAssets_Directoryに保存して続行する(要件7.8)。
- 既定エンジン(RapidOCR)選択時、モデルキャッシュにモデルファイルが存在しない場合は、外部へ接続せずに`doc2md setup-ocr`の実行を案内する日本語警告を表示し、該当ページを画像として保存して続行する(要件1.15、1.18)。モデルの取得は`setup-ocr`サブコマンドの実行時のみ行われ、`convert`実行経路からモデルダウンローダは呼び出されない。
- 1ページ処理につき`ThreadPoolExecutor`でタイムアウト制御は行わず、例外発生時のみ該当ページを失敗として警告化し、画像として保存(要件7.10)。
- 成功時はOCR使用の事実と言語をページメタデータ(ページ区切りコメント内の属性、またはFront Matterの`ocr_pages`リスト)に記録する(要件7.9)。

### 8. FigureExtractor (`figures/extractor.py`)

```python
@dataclass
class ExtractedFigure:
    figure_id: str
    image_bytes: bytes
    width_px: int
    height_px: int
    caption: str | None
    position: FigurePosition  # ページ/シート + 順序

def extract_figures(model: DocumentModel, image_format: str) -> list[ExtractedFigure]: ...
```

- Word: `document.part.rels`中の画像パート、およびDrawingML図形(グラフィック)を抽出(要件8.3)。
- Excel: `worksheet._images`、図形(`openpyxl`の制約により一部`zipfile`直接解析が必要な場合はXML走査で補完)、グラフを抽出(要件8.4)。図形内のテキストとコネクタ・ブロック矢印の関係も同じ走査で読み取り、`ShapeText`・`ShapeRelation`として出力する(後述、要件9.6)。
- PDF: `page.images`と、ベクター描画のバウンディングボックスをレンダリングして画像化(`pdfplumber`の`to_image()`でクロップ)したものを抽出(要件8.5)。
- グループ化図形・同一キャプション配下の複数図形は、バウンディングボックスを統合した1枚として切り出す(要件8.6)。
- ファイル名規則: `{sheet|page}-{index:03d}.{ext}`(例: `p003-001.png`, `Sheet1-002.png`)とし、同一入力・同一設定で再現可能にする(要件8.7)。
- 画像データのSHA-256ハッシュで重複検出し、同一内容は1ファイルのみ保存して全出現箇所から参照する(要件8.10)。
- 切り出し失敗時は例外を捕捉し、位置情報・理由をレポートへ記録、Markdownには出力せず(`Placeholder`も失敗行も出さない)、レポートにだけ記録して処理継続(要件8.11)。
- 画像形式は`--image-format`(既定PNG)に従う(要件8.12、8.13)。
- 幅・高さ(px)を`Pillow`で計測しレポートに記録する(要件8.14)。

### 9. FigureContextExtractor (`figures/context.py`)

- Figure直前・直後の各1段落(最大500文字、切り捨て)を抽出(要件9.3、9.4)。
- キャプション検出: 直後ブロックが「図」「Figure」「Fig.」で始まる場合はそれをキャプションとして採用し、無ければ省略(要件9.1、9.2)。
- 採用した段落の除去: `apply_figure_context`は、`detect_caption`が採用した直後の`Paragraph`を`section.blocks`から削除し、キャプションが段落と`ImageRef.caption`の両方に現れて重複出力されることを防ぐ。採用しなかった場合は何も削除しない。パーサが`ImageRef.caption`を設定済みの場合は、直後の段落を再採用しない。図の切り出しに失敗した場合は、`ImageRef`を除去し、`Placeholder`も失敗行も出力せず、採用済みのキャプション段落も復元しない。そのキャプションは`exclusions`(`category="failed_figure_caption"`)に記録し、Fidelityの期待テキストから1か所だけ差し引く(要件8.11、16.12)。
- PDFラスター画像の取得: PDFの埋め込みラスター画像は、`PdfParser`がページ上の領域を描画して`image_bytes`を設定する(要件8.5)。図の切り出し失敗は`result.failures`にのみ報告し、`model.warnings`へは重ねて追加しない(失敗1件につき警告1件)。
- PDFの背景画像・下敷き画像の除外: 純関数`select_raster_figures(boxes, page_size, vector_boxes)`が、画像の幾何(位置・大きさ・描画順。本文の量は使わない)だけで、図から除外する画像と規則名(`background_on_page`、`background_coverage`、`underlay`)を返す。しきい値は`pdf_parser.py`のモジュール定数(`BACKGROUND_PAGE_COVERAGE=0.90`、`MIN_ON_PAGE_RATIO=0.50`、`CONTAINMENT_RATIO=0.90`、`MIN_INNER_AREA_RATIO=0.50`)で、設定・CLIには出さない。除外した画像ごとに警告を1件(位置は`page N`)追加し、描画しない。図IDは除外前の全候補で採番し詰め直さないため、除外した画像の番号は欠番になる。既知の制約: 残す画像はページ範囲の描画で切り出すため、重なる本文が写り込むことがある。
- ベクター図形内テキスト(PDFのdrawing内テキスト、Wordの図形内テキストボックス)は読み順(上→下、左→右)で抽出(要件9.6)。
  - Excelの図形・Wordのテキストボックスのテキストは`ShapeText(name, paragraphs, range)`ブロックとして出力する。1行目に位置コメント`<!-- shape: {"range": "A12:B21", "name": "..."} -->`(`range`はxlsxのみ)、続けて段落ごとに1行を出力する。
  - Excelのコネクタ(`stCxn`/`endCxn`)とブロック矢印(回転・反転を反映した向きの両側に、交差方向の重なりが50%以上の図形がちょうど1つある場合だけ)の関係は`ShapeRelation(source, target, direction)`ブロックとして出力する。形式は1行の引用`> [図形の関係: A → B]`で、`leftRightArrow`は`↔`とする。曖昧な矢印と片側しか解決できないコネクタは関係行を出力せず、`conversion_report.json`の警告に記録する(`不明`は出力しない。同じ関係は1回だけ出力する)。
  - Fidelity検証では、xlsxの図形テキストを期待値(独立抽出)に加える。位置コメントと関係行は記法として除去して比較する。
  - 詳細は`.kiro/specs/shape-text-and-connector-extraction/`を参照する。
- ラスター画像内テキストは`OcrEngine`が利用可能な場合のみOCRを実行し、30秒以内に完了しない場合は結果を省略して警告を出す(要件9.7、9.8)。タイムアウト制御は`concurrent.futures.ThreadPoolExecutor.submit().result(timeout=30)`で実装する。
- Figureごとに識別子・位置情報・Figure_Contextをメタデータブロックとして出力する(要件9.9)。

### 10. VisionDescriber (`vision/describer.py`)

```python
class VisionDescriber:
    def __init__(self, endpoint: str, model: str, timeout_sec: int, guard: LoopbackGuard): ...
    def describe(self, image_bytes: bytes) -> str: ...
```

- 既定で無効(要件10.1)。有効時、Figureごとに1回呼び出す(要件10.2)。
- 呼び出し前に`LoopbackGuard.check(endpoint)`を必ず通し、ループバック以外ならば`LoopbackViolationError`を上げて接続を一切行わない(要件10.8、1.5、1.6)。
- タイムアウトは1〜600秒の範囲でConfig検証(範囲外はVisionDescriberを無効化してエラー表示、要件10.9、10.11)。
- 接続失敗時は警告を1回表示し、レポートに記録、説明文なしで続行(要件10.7)。
- タイムアウト時は該当Figureの説明文を省略し、警告を記録して次へ進む(要件10.10)。
- 生成した説明文は「自動生成」であることを示すラベル付きの別ブロックとして出力し、使用モデル名をFront Matterへ記録する(要件10.3〜10.5)。

### 11. LoopbackGuard (`net_guard.py`)

```python
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1"}

def check(endpoint: str) -> None:
    """ホスト名がALLOWED_HOSTSでなければLoopbackViolationErrorを上げる。"""
```

- URLパースしてホスト部分のみを厳密一致で検証(ホスト名の大文字小文字は正規化)する。DNS解決は行わない(SSRF対策、かつ要件1.4〜1.6を満たす唯一の判定箇所)。
- `doctor`サブコマンドが視覚モデルのエンドポイント接続可否を確認する際も、必ず本ガードを通過させたうえで接続する。

#### NoNetworkDuringConvertGuard (`net_guard.py`)

```python
class NetworkDuringConvertError(Exception): ...

def forbid_network_during_convert(downloader_call: Callable[[], Any]) -> Any:
    """convertコマンドの実行コンテキスト内でのみ有効化される実行時ガード。
    OCRモデルダウンローダ等のネットワーク呼び出しをラップし、convert実行中であれば
    NetworkDuringConvertErrorを上げて呼び出しをブロックする。"""
```

- `setup-ocr`サブコマンドのみがモデルダウンローダを直接呼び出す経路を持ち、`convert`サブコマンドの実行コンテキストでは当該ガードが有効化され、モデルダウンローダの呼び出しをブロックする(要件1.18)。これにより「変換処理中は外部通信を行わない」という要件1.4の原則と、OCRモデル取得が`setup-ocr`実行時に限定されるという要件1.18の両方を、1箇所の実装・テストで保証する。

### 12. MarkdownRenderer (`render/markdown_renderer.py`)

```python
def render(model: DocumentModel, options: RenderOptions) -> str: ...
```

- `DocumentModel`の`Block`列を出現順に走査し、見出し/段落/リスト/表/画像参照/キャプション/Figure_Context/脚注をMarkdownへ変換する(要件3.7、6.1)。
- 位置情報(シート名/ページ番号)を各セクション先頭に付与する(要件11.9)。
- 決定的な出力(同一入力・同一設定で同一バイト列)を保証するため、辞書の反復順序や一時ID生成に依存しないロジックのみを用いる(要件2.15、要件1.7)。

### 13. FrontMatterBuilder (`render/front_matter.py`)

```python
def build(metadata: DocumentMetadata) -> str: ...
def parse(front_matter_text: str) -> DocumentMetadata: ...
```

- `PyYAML`の`safe_dump`/`safe_load`を用いてYAML 1.2互換の出力・解析を行う。特殊文字(`:`、`#`、改行、引用符)を含む文字列値は`PyYAML`が自動的に引用符処理するため、ラウンドトリップ一致を保証できる(要件11.11、11.12)。
- `build`→`parse`→`build`を比較するラウンドトリップテストを単体テストとして実装する。

### 14. Chunker (`chunk/chunker.py`)

```python
def chunk(markdown: str, model: DocumentModel, config: Config) -> list[ChunkFile]: ...
```

- 見出し境界優先 → 段落境界 → 文末(`。` `.` `!` `?`直後)の順でフォールバックしながら分割する(要件12.4〜12.6)。
- 表は行境界でのみ分割し、分割後の各断片にヘッダー行・区切り行を複製する(要件12.7、12.8)。
- 画像参照+キャプション+Figure_Contextは分割不可の1単位として扱い、単位自体が最大サイズを超える場合は警告のみ出して1 Chunkに収める(要件12.9、12.10)。
- 各ChunkのFront Matterに元ファイル名、通し番号、総Chunk数、位置情報(シート名/ページ範囲)を含める(要件12.11)。
- ファイル名は`{親Document_Output名}-{0埋め通し番号}.md`(要件12.14)。
- 書き込み失敗時は生成済みChunkファイルを削除してエラーを通知する(要件12.17)。

### 15. ConversionReportBuilder (`report.py`)

```python
@dataclass
class ConversionReport:
    results: list[FileResult]
    def to_json(self) -> str: ...
```

- `FileResult`はファイルごとの成否、警告一覧、エラー一覧、処理ページ/シート数、抽出Figure数を保持する(要件14.2)。
- `json.dumps(..., ensure_ascii=False)`でUTF-8 JSONとして出力する(要件14.5)。
- 書き込み失敗時はstderrにエラーを出し非ゼロ終了(要件14.9)。

### 16. Converter_Notationとエスケープ規則(`fidelity/notation.py`)

本機能全体を通して、Markdown記法(見出しの`#`、表の罫線、リストマーカー、画像参照、Front_Matter、ページ区切り、プレースホルダ、メタデータブロック)および`Reversible_Escape`は、すべてこの1箇所で定義される変換表を介して付与・除去される。これにより「本文の文字は一切変更しない」という要件16の制約を1箇所の実装・テストで保証する(要件16.3、16.4、16.5、16.7)。

```python
ESCAPE_RULES: list[tuple[str, str]] = [
    ("\\", "\\\\"),   # バックスラッシュは最初にエスケープする(他ルールとの衝突回避)
    ("|", "\\|"),      # 表セル内のパイプ
    ("\n", "<br>"),    # セル内改行(表セルコンテキストでのみ適用)
]

def escape_for_table_cell(text: str) -> str:
    """ESCAPE_RULESを順に適用する。strip/normalize等、文字を変える処理は一切呼び出さない。"""

def unescape_from_table_cell(escaped: str) -> str:
    """escape_for_table_cellの逆変換。ESCAPE_RULESを逆順に適用し、元の文字列を復元する。"""

def strip_converter_notation(markdown: str) -> str:
    """Markdown全文からConverter_Notation(見出し`#`、表の罫線記号、リストマーカー、
    画像参照構文、Front_Matterブロック、ページ区切りコメント、プレースホルダ、
    メタデータブロック)を除去し、unescape_from_table_cell等のReversible_Escape復元を適用した
    「復元テキスト」を返す。この関数がFidelityCheckerの入力となる。"""
```

- **可逆性の保証方法**: `ESCAPE_RULES`の各エントリは、原文に元から`\|`や`<br>`という文字列が含まれていた場合と、エスケープによって生成された場合を区別できるよう、バックスラッシュのエスケープを最初に適用する(`\` → `\\`を先に行うことで、後続の`|` → `\|`が生成した`\|`と原文由来の`\|`が復元時に異なる経路を辿らないようにする)。このルールと順序はエスケープ時・アンエスケープ時で対になっており、`unescape(escape(x)) == x`が任意の文字列`x`について成立する(要件16.5、Property 72)。
- **文字を変えない処理の担保**: `notation.py`およびパーサ層・レンダラ層のいずれにおいても、本文文字列に対して`str.strip()`、`str.lower()`/`str.upper()`、`unicodedata.normalize()`、全角/半角変換関数を呼び出すことをコーディング規約で禁止する(コードレビューおよびlintルール`forbidden-str-methods`で機械的に検出する)。この規約により要件16.3(Unicode正規化等を行わない)、16.4(空白・制御文字を保持する)を実装レベルで担保し、Property 71・72・76でテストにより確認する。
- 見出し行(`_HEADING_PREFIX`に一致した行)には、リストマーカーの除去(`_LIST_MARKER`)を適用しない。これにより「1. 概要」のような見出しテキスト先頭の採番が、Converter_Notationとして誤って除去されない。リスト行には従来どおり適用する(要件16.8)。
- 見出しレベル7以上のメタデータ記録(`<!-- original-heading-level: 7 -->`等)、PDF見出しの`#`付与、Grid_Sheetのラベル値連結(「ラベル: 値」の「: 」)はいずれもConverter_Notationの一種であり、`strip_converter_notation`が除去対象として認識する(要件3.2、5.7、6.2)。

### 17. IndependentTextExtractor(`fidelity/independent_extractor.py`)

```python
def extract_independent_text(source_path: Path, source_format: Literal["docx", "xlsx", "pdf"]) -> str:
    """DocumentModel(パーサの出力)を経由せず、Source_Documentから直接テキストを抽出する。
    本体のパーサと実装を共有しないことで、パーサのバグをFidelityCheckerが検出できるようにする。"""
```

- **Word(.docx)**: `zipfile`で`.docx`(ZIPアーカイブ)を直接開き、`word/document.xml`以下の`<w:t>`要素のテキストノードをXMLパーサ(`xml.etree.ElementTree`)で直接走査して連結する。`python-docx`のオブジェクトモデルは経由しない(要件16.8)。
- **Excel(.xlsx)**: `zipfile`で`.xlsx`を直接開き、`xl/sharedStrings.xml`と各`xl/worksheets/sheetN.xml`の`<c>`/`<v>`/`<is><t>`要素をXMLパーサで直接走査してセル値文字列を抽出する。`openpyxl`は経由しない。
- **PDF(.pdf)**: `pdfplumber`(本体パーサが使用)とは別の抽出経路として`pypdf`の`extract_text()`を用いる。本体パーサがテキスト抽出に`pdfplumber`、Fidelity_Checkが`pypdf`を使うことで、2つの独立したPDFテキスト抽出実装の間で交差検証を行う。
- 抽出された文字列は、記号除去や正規化を一切行わない「生の文字列」として返し、位置情報(シート名/ページ番号)と対応付けて保持する。
- OCR_Text(Scanned_Pageの認識結果)はテキストレイヤを持たないため独立抽出の対象外とし、要件16.11に従いFidelity_Checkの対象外として明示する。

### 18. FidelityChecker(`fidelity/checker.py`)

```python
@dataclass
class FidelityDiff:
    kind: Literal["missing", "extra", "mismatch"]  # 欠落/余剰/差異
    location: str                                   # シート名 or "page 3" 等
    expected_excerpt: str                            # 独立抽出テキスト側の該当箇所(抜粋)
    actual_excerpt: str                               # Markdown復元テキスト側の該当箇所(抜粋)

@dataclass
class FidelityResult:
    diffs: list[FidelityDiff]
    excluded_ranges: list[str]   # 検証対象外(OCR_Text等)の名称と範囲

def check(independent_text: str, rendered_markdown: str, excluded_ranges: list[str]) -> FidelityResult:
    """independent_textと、strip_converter_notation(rendered_markdown)の結果を比較し、
    差異を検出する。"""
```

- **アルゴリズム**: `strip_converter_notation`で記法除去・エスケープ復元を行った「復元テキスト」と、`IndependentTextExtractor`による「独立抽出テキスト」の双方を、位置情報(シート名/ページ番号)単位の文字列シーケンスとして保持する。各位置単位で`difflib.SequenceMatcher`等による文字単位の差分検出を行い、独立抽出テキストに存在し復元テキストに存在しない区間を`missing`(欠落)、復元テキストに存在し独立抽出テキストに存在しない区間を`extra`(余剰)、両方に存在するが内容が異なる区間を`mismatch`(差異)として分類する(要件16.9)。
- **検証対象外の扱い**: OCR_Textが出力された位置(ページ番号)は比較対象から除外し、`excluded_ranges`に名称(例: "OCR_Text")と範囲(ページ番号)を記録する(要件16.11)。
- **パイプライン上の位置**: `MarkdownRenderer.render`の実行直後、Document_Outputのファイル書き込み前に、ファイル単位(1 Source_Document = 1回)で実行する(上記Architectureダイアグラム参照)。
- **メモリ・性能への配慮**: Excelはシート単位、PDFはページ単位で独立抽出テキストと復元テキストを分割して保持・比較し、文書全体を同時にメモリ上に保持しない(Orchestratorのページ/シート単位逐次処理方針(要件15.4)と整合)。1ファイルあたりの比較はO(シート数×シートあたり文字数)または O(ページ数×ページあたり文字数)で、`difflib`の計算量が過大にならないよう、位置単位(シート/ページ)に分割してから差分検出を行う。
- **`--strict`での失敗扱い**: `FidelityResult.diffs`が1件以上の場合、`strict=True`であればそのSource_Documentの変換を失敗として扱い、Document_Output(Markdownファイル・Assets_Directory)をディスクに書き込まない(書き込み前に判定するため、不完全な出力を残すリスクがない)。`strict=False`の場合は、差異を警告としてConversion_Reportに記録しつつ変換は成功として扱う(要件16.10)。
- **比較の正規化**: `fidelity/checker.py`の`normalize_for_fidelity(text)`が、(1)行頭の自動採番マーカー(箇条書き記号`•・●○■◆`、および`\d{1,3}(\.\d{1,3})*\.`または`\d{1,3}(\.\d{1,3})+`の後に空白が続くもの。ドットを含まない数字は除かない)と、(2)`str.isspace()`が真のすべての文字、を除く。`_diff_texts`は、独立抽出テキストと復元テキストの両方にこの関数を適用してから`SequenceMatcher`に渡す。出力Markdownの文字列は変更しない。文字の欠落・追加は引き続き`missing`/`extra`として検出する。ドット付きの数字で始まる行頭は両側から除いて比較するため、その部分の欠落は検出できない(要件16.8、16.9)。
- 差異が1件も検出されない場合でも、`FidelityResult`(空の`diffs`、`excluded_ranges`)は常にConversion_Reportへ記録する(要件16.8、16.9)。

## Data Models

### DocumentModel(中間表現)

```python
@dataclass
class DocumentModel:
    source_path: Path
    source_format: Literal["docx", "xlsx", "pdf"]
    metadata: DocumentMetadata
    sections: list[Section]        # Excel:シート単位 / PDF:ページ単位 / Word:単一セクション
    figures: list[FigureRef]
    warnings: list[Warning]

@dataclass
class Section:
    position_label: str            # シート名 or "page 3"
    blocks: list[Block]

Block = Heading | Paragraph | ListItem | Table | ImageRef | Footnote | PageBreakMarker

@dataclass
class Heading:
    level: int                     # 1-6
    text: str

@dataclass
class Paragraph:
    runs: list[TextRun]            # bold/italic/hyperlink情報を保持

@dataclass
class TextRun:
    text: str
    bold: bool = False
    italic: bool = False
    link_url: str | None = None

@dataclass
class ListItem:
    level: int                     # 0-8 (最大9階層)
    ordered: bool
    runs: list[TextRun]

@dataclass
class Table:
    rows: list[list[Cell]]
    is_html_required: bool         # 不規則結合がある場合True

@dataclass
class Cell:
    text: str
    colspan: int = 1
    rowspan: int = 1
    is_merge_origin: bool = True   # 結合範囲の先頭以外はFalseで値は空文字

@dataclass
class ImageRef:
    figure_id: str
    alt_text: str
    relative_path: str             # assets/からの相対パス
    caption: str | None
    context_before: str | None
    context_after: str | None
    position: FigurePosition

@dataclass
class FigurePosition:
    container: str                 # シート名 or ページ番号の文字列表現
    order_in_container: int

@dataclass
class DocumentMetadata:
    source_filename: str
    source_format: str
    converted_at: datetime         # UTCオフセット付きISO 8601で出力
    tool_version: str
    sheet_names: list[str] | None = None       # Excelのみ
    total_pages: int | None = None             # PDFのみ
    title: str | None = None
    author: str | None = None
    modified_at: str | None = None
    ocr_used: bool = False
    ocr_languages: list[str] = field(default_factory=list)
    ocr_fidelity_disclaimer: bool = False      # ocr_used時はTrue。要件16.14
    vision_model: str | None = None

@dataclass
class OcrTextBlock:
    """OCR_Textをテキストレイヤ由来のテキストと区別するためのメタデータブロック(要件7.9、16.18)。"""
    page_number: int
    language: str
    text: str
    char_confidences: list[CharConfidence]     # 文字または行ごとのOCR_Confidence(要件16.15)
    source_page_image_relative_path: str       # 元ページ画像への相対パス(要件16.16)。レンダラーが ![page N](相対パス) として出力する
    excluded_runs: list[OcrExcludedRun] = field(default_factory=list)  # 除外した連続行の位置(ocr-output-fixes)。before_line_index は本文に残る行の先頭からの位置
    exclude_threshold: float | None = None     # 除外に使った閾値(ocr-output-fixes)。text は除外されなかった行だけを連結する

@dataclass
class OcrExcludedRun:
    before_line_index: int     # 本文に残る行の先頭からの位置
    line_count: int            # 連続して除外した行数

@dataclass
class CharConfidence:
    text_excerpt: str          # 対象の文字または行
    confidence: float          # 0.0以上1.0以下
    below_threshold: bool      # confidence < Config.fidelity_confidence_threshold の場合True(要件16.17)
    excluded: bool = False     # confidence < Config.ocr_exclude_threshold の場合True。本文とマーカーには出さず、レポートには残す(ocr-output-fixes)

@dataclass
class Placeholder:
    """原文のテキストまたはFigureを出力できない位置に出力するConverter_Notation(要件16.2)。Figureの切り出し失敗には使わない(要件8.11)。"""
    reason_category: Literal["figure_extraction_failed", "text_unrenderable", "other"]
    location: str               # シート名 or ページ番号
    description: str            # 出力できなかった内容の種別を示す説明文

@dataclass
class ExclusionRecord:
    """除外されたシート/行/列/ヘッダー/フッターの記録(要件4.2、6.9、16.12)。"""
    category: Literal["hidden_sheet", "empty_row", "empty_column", "header", "footer", "failed_figure_caption"]
    excerpt: str | None         # 除外した文字列(文字を含む場合のみ)。シート除外時はシート名
    location: str               # シート名、ページ番号、または行/列インデックス
```

### Conversion_Report モデル

```python
@dataclass
class FileResult:
    source_path: str
    status: Literal["success", "failed"]
    warnings: list[ReportEntry]
    errors: list[ReportEntry]
    pages_processed: int | None = None
    sheets_processed: int | None = None
    figures_extracted: int = 0
    fidelity: FidelityReportEntry | None = None   # 要件16.8、16.9、16.11
    exclusions: list[ExclusionRecord] = field(default_factory=list)  # 要件16.12

@dataclass
class ReportEntry:
    message: str
    sheet_name: str | None = None
    page_number: int | None = None

@dataclass
class FidelityReportEntry:
    diffs: list[FidelityDiff]              # 空リストなら差異なし(要件16.8、16.9)
    excluded_ranges: list[str]             # 検証対象外の名称・範囲(要件16.11)
    strict_mode_applied: bool              # strict指定時にTrue


### Config ファイル(YAML例)

```yaml
output_dir: output
recursive: false
grid_sheet_mode: auto
image_format: png
ocr:
  enabled: true
  engine: rapidocr   # rapidocr(既定) | tesseract
  lang: jpn+eng
vision:
  enabled: false
  endpoint: http://127.0.0.1:11434
  model: qwen2.5-vl
  timeout_sec: 60
chunk:
  size: null
  unit: chars
jobs: 1
timeout_sec: 600
exclude_headers_footers: false
strict: false
fidelity_confidence_threshold: 0.80
ocr_exclude_threshold: 0.50
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

本セクションのプロパティは、prework分析で「PROPERTY」と分類された受入基準を統合・重複排除したものである。各プロパティはユニットレベルの純粋関数またはモック化されたコンポーネントに対して実行する(実際のファイルI/O、OCR、外部プロセス呼び出しはプロパティテストの対象外とし、統合テストで扱う)。

### Property 1: LoopbackGuardはループバックのみを許可する

*For any* ホスト文字列(ループバック表記のバリエーション: `localhost`、`127.0.0.1`、`::1`、大文字小文字混在、ポート付き表記を含む)と非ループバックのホスト文字列、`LoopbackGuard.check`はループバック表記に対してのみ例外を上げず、それ以外の全てに対して`LoopbackViolationError`を上げる。

**Validates: Requirements 1.5, 1.6, 10.8**

### Property 2: FileWalkerの収集結果は再帰フラグと一致する

*For any* ディレクトリ木(対象拡張子・対象外拡張子のファイルを任意の深さに混在させたもの)、`recursive=False`では深さ1(直下)の対象拡張子ファイルのみが収集され、`recursive=True`では全階層の対象拡張子ファイルが収集され、いずれの場合も対象外拡張子ファイルは収集されずスキップ対象として報告される。

**Validates: Requirements 2.2, 2.3, 2.9, 2.10**

### Property 3: 1件の失敗は他件の処理と出力に影響しない

*For any* N件のSource_Document集合のうち、任意の1件(位置は任意)の変換が例外を発生させる場合、残りのN-1件は成功として処理が継続され、失敗した1件についてはConversion_Reportに記録されるが、そのSource_Documentに対応する不完全なDocument_OutputはOutput_Directory配下に残存しない。

**Validates: Requirements 2.11, 14.8, 15.6**

### Property 4: 終了コードは失敗件数の有無と一致する

*For any* (成功件数, 警告件数, 失敗件数)の非負整数の組、失敗件数が0であれば変換完了後の終了コードは0であり、失敗件数が1以上であれば終了コードは非ゼロである。

**Validates: Requirements 2.13, 2.14, 15.8**

### Property 5: 同一入力・同一Configはバイト同一の出力を生成する(決定性)

*For any* 単一のDocumentModelと変換設定(Config)、MarkdownRenderer.renderを2回実行した結果は、Front_Matter中の変換日時フィールドを除いてバイト単位で完全に一致する。

**Validates: Requirements 2.15, 11.15, 12.15**

### Property 6: 見出しレベルは最大6段階に飽和する

*For all* 1以上の整数の見出しレベル(Word見出しスタイル、PDFフォントサイズ量子化、PDFしおり階層のいずれであっても)、出力されるMarkdown見出しの`#`の数は`min(level, 6)`に等しい。見出しテキスト自体が変更されないことはProperty 83で検証する。

**Validates: Requirements 3.1, 3.2, 6.2, 6.7**

### Property 7: テキストランの装飾記法は常に正しく付与される

*For any* bold/italic/ハイパーリンクフラグの任意の組み合わせを持つTextRun、出力Markdown中には対応する記法(`**...**`、`_..._`、`[text](url)`)が常に、かつフラグに対応する組み合わせでのみ付与される。

**Validates: Requirements 3.3, 3.8**

### Property 8: リストのネスト深さは最大9階層に飽和する

*For all* 0以上の整数のネスト深さを持つリスト項目、出力されるインデント段数は`min(depth, 9)`に等しい。

**Validates: Requirements 3.4**

### Property 9: 表の行列位置はMarkdown変換後も保持される

*For any* R行C列の表(各セルに一意な値を持つ)、Markdown表へ変換した後に同じ行列位置から値を読み取ると、元のセル値と一致する。

**Validates: Requirements 3.5**

### Property 10: 結合セルの値は欠落も重複もしない

*For any* 矩形の結合範囲を1個以上含む表、各結合範囲の値は結合範囲内のどのセル位置からも読み取り可能であり(Markdown表ならすべてのセルに同一値、HTML表ならcolspan/rowspan付きの単一セル)、かつ値の出現回数は結合範囲ごとに1回である。

**Validates: Requirements 3.6, 5.1, 5.2, 5.9**

### Property 11: ブロックの出現順序は入力順序と一致する

*For any* 見出し・段落・リスト・表・キャプション・脚注を任意の順序で含むBlock列、レンダリング結果中でこれらの要素が出現する相対順序は、入力されたBlock列の順序と一致する。

**Validates: Requirements 3.7**

### Property 12: 脚注・キャプションのテキストは欠落しない

*For any* 脚注テキストまたはキャプションテキストの集合、出力Markdown中にはこれらの全テキストが(参照位置と対応付けられた形式で)文字単位の欠落なく含まれる。

**Validates: Requirements 3.9**

### Property 13: シート出力順序はワークブック内の順序と一致する

*For any* シート名の列(任意の順序)、出力されるMarkdownセクションの順序はワークブック内の元の順序と一致し、各セクションの先頭にはそのシート名を示す位置情報が付与される。

**Validates: Requirements 4.1, 11.9**

### Property 14: 非表示シートの包含・除外はオプションと一致する

*For any* 表示/非表示フラグ(通常非表示・very hidden含む)を任意に持つシート集合、`include_hidden_sheets=False`では非表示シートが変換対象から除外され、`True`では全シートが対象に含まれる。除外されたシート名のレポート記録はProperty 77で検証する。

**Validates: Requirements 4.2, 4.3**

### Property 15: 数式セルの出力値は計算結果キャッシュの有無と一致する

*For any* 計算結果キャッシュ値(存在またはNone)を持つセル集合、値が存在するセルはその値が出力され、値がNoneのセルは空文字が出力されかつシート名とセル位置を示す警告が1件発生する。

**Validates: Requirements 4.4, 4.5**

### Property 16: 完全空行・完全空列はMarkdown表から除外される

*For any* 行列グリッド(一部の行・列が完全に空であるもの)、出力されるMarkdown表の行数・列数は、完全空行・完全空列を除いた数と一致する。

**Validates: Requirements 4.7**

### Property 17: セル内改行は常に`<br>`へ置換される

*For any* 1個以上の改行文字を含むセル値、出力テキスト中に生の改行文字は含まれず、元の改行の個数と同数の`<br>`が挿入される。

**Validates: Requirements 4.8**

### Property 18: パイプ文字は常にエスケープされる

*For any* `|`文字を含むセル値、出力されるMarkdown表セル内の`|`はすべて`\|`としてエスケープされる。

**Validates: Requirements 4.9**

### Property 19: コメント一覧はセル位置と対応付けて欠落なく出力される

*For any* セル位置とコメント文字列の組の集合、シート末尾のコメント一覧には全件がセル位置と対応付けられた形で、文字の欠落なく出力される。

**Validates: Requirements 4.10**

### Property 20: データ領域検出は正しい個数・順序を返す

*For any* 完全空行・完全空列で区切られた矩形データ領域を複数個任意に配置したシート、検出される領域の個数は配置した個数と一致し、検出順序はシート内の上から下、同じ高さなら左から右の順と一致する。

**Validates: Requirements 4.11**

### Property 21: Grid_Sheet上の隣接セル連結とラベル値ペア抽出は仕様通りに動作する

*For any* 列幅の閾値以下の隣接する非空セル列(同一行内)、連結結果は左から右の順に区切り文字なしで結合された1つの項目となり、ラベルと値が横並びに結合されている場合は「ラベル: 値」形式の1組として抽出される。セル文字(先頭・末尾の空白を含む)が変更されないことはProperty 84で検証する。

**Validates: Requirements 5.3, 5.7**

### Property 22: Grid_Sheet判定は列数・列幅の閾値ルールと一致する

*For any* 列数(3〜10)と各列の幅の組み合わせ、`grid_sheet_mode="auto"`における判定結果は「列数5以上かつ80%以上の列の幅が2.5文字幅以下」のルールと一致し、判定が行われた場合は判定理由(シート名、判定結果、使用した閾値)を含む1件のエントリがConversion_Reportに記録される。

**Validates: Requirements 5.4, 5.5**

### Property 23: Grid_Sheet判定の上書きオプションは閾値ルールより優先される

*For any* 列幅パターンと上書きフラグ(`force`または`off`)の組み合わせ、上書きフラグが指定された場合、判定結果は列幅に基づく閾値ルールの結果にかかわらず指定された扱いとなり、上書きが適用された旨がConversion_Reportに記録される。

**Validates: Requirements 5.6**

### Property 24: PDFテキスト要素の読み順は座標に基づき一貫する

*For any* (x, y, text)で表現されるテキスト要素の集合(PDFページ内のテキストまたは図形内テキスト)、並べ替え後の順序は「上から下、同一行内では左から右」のルールと一致する。

**Validates: Requirements 6.1, 9.6**

### Property 25: PDF表の行列数は保持され結合セルは空セル化される

*For any* 結合セルを含むPDF表構造、出力表の行数・列数は元の構造と一致し、結合範囲内の先頭セル以外は空文字として出力される。

**Validates: Requirements 6.3, 6.4**

### Property 26: 複数段組の読み順は段優先で一貫する

*For any* 複数の段(各段内に任意個のテキスト要素を持つ)から構成されるページレイアウト、出力順序は左の段から右の段の順に、各段内では上から下の順で連結される。

**Validates: Requirements 6.5**

### Property 27: ページ区切りマーカーは1始まりの連番で一致する

*For any* 1以上のページ数を持つPDF、各ページ本文先頭に出力されるページ区切りマーカーの番号は、1始まりでページの出現順と一致する連番である。

**Validates: Requirements 6.6**

### Property 28: ヘッダー・フッター除去は80%閾値とページ数3以上の条件と一致する

*For any* ページ数(1以上)と、同一相対位置に出現するテキストの繰り返し率(0〜100%)の組み合わせ、オプション有効時にそのテキストが本文から除外されるのは「ページ数が3以上」かつ「繰り返し率が80%以上」の場合のみである。オプションの有効/無効による分岐はProperty 78で、除外文字列のレポート記録はProperty 77で検証する。

**Validates: Requirements 6.9**

### Property 29: ページ種別に応じたテキスト抽出方式の割り当てと出力順序が保持される

*For any* テキストレイヤ有/Scanned_Pageを任意に混在させたページ構成、テキストレイヤを持つページには直接抽出、Scanned_Pageには(モック化された)OCRが適用され、出力は元のページ順を保持する。OCR適用ページのメタデータ(言語、信頼度、ページ画像参照)の詳細はProperty 79で検証する。

**Validates: Requirements 7.1, 7.2, 7.3**

### Property 30: 1ページのOCR失敗は他ページの処理を妨げない

*For any* N ページ中の任意の1ページでOCR処理が例外を発生させる場合、そのページのみ警告が記録されて画像として保存され、残りのN-1ページの処理は継続される。

**Validates: Requirements 7.10**

### Property 31: すべてのFigureは1対1でAssets_Directoryへの参照に対応する

*For any* 任意個・任意位置のFigure集合、各Figureに対して1個の画像ファイルがAssets_Directoryに保存され(内容が重複しない限り)、Markdown内の対応する出現位置には保存された画像ファイルへの相対パス参照が1件出力される。

**Validates: Requirements 8.1, 8.2, 9.9**

### Property 32: Figureのファイル名生成は決定的である

*For any* 位置情報(コンテナ名、コンテナ内順序)を持つFigure集合、同一の入力に対してファイル名生成を複数回実行した結果は常に完全一致する。

**Validates: Requirements 8.7**

### Property 33: 画像参照の代替テキストはキャプションの有無で一貫する

*For any* キャプション文字列(存在または不在)を持つFigure、alt属性はキャプションが存在する場合はそのキャプション、存在しない場合は位置情報に基づく識別子が設定される。

**Validates: Requirements 8.8, 8.9**

### Property 34: 同一内容の画像は重複排除され全参照が同一ファイルを指す

*For any* 一部が重複する画像バイト列の集合、Assets_Directory内に保存される一意なファイル数は、内容(SHA-256ハッシュ)で見た一意な画像の数と一致し、重複元のすべての出現位置からの参照は同一のファイルを指す。

**Validates: Requirements 8.10**

### Property 35: Figure切り出し失敗時はMarkdownに何も出力されず、レポートにのみ記録され処理が継続する

*For any* N個のFigure中の任意の1個の切り出しが例外を発生させる場合、そのFigureはMarkdownに出力されず(プレースホルダも失敗行もない)、理由がConversion_Reportの警告にだけ記録され、残りのN-1個のFigureと本文の処理は継続される。

**Validates: Requirements 8.11**

### Property 36: 画像サイズの記録は実測値と一致する

*For any* 任意の幅・高さ(ピクセル)を持つ画像、Conversion_Reportに記録される幅・高さは画像の実際のピクセルサイズと一致する。

**Validates: Requirements 8.14**

### Property 37: キャプション検出は接頭辞ルールと一貫する

*For any* Figure直後に位置するブロックの先頭文字列、それが「図」「Figure」「Fig.」のいずれかで始まる場合はそのブロックがキャプションとして採用され、それ以外の場合はキャプションの出力が省略される。キャプションとして採用されたブロックは、元の段落として重複出力されず、画像参照の直後に1回だけ出力される。

**Validates: Requirements 3.9, 9.1, 9.2**

### Property 38: Figure_Contextの抽出は500文字制限と端欠落ルールに従う

*For any* Figure前後の段落(長さ任意、Figureがブロック列の先頭または末尾にある場合を含む)、抽出されるFigure_Contextは各側最大500文字(超過分は切り捨て)であり、存在しない側は空として扱われる。

**Validates: Requirements 9.3, 9.4, 9.5**

### Property 39: OCRタイムアウトは30秒閾値と一貫する

*For any* (モック化された)OCR処理時間、処理時間が30秒を超える場合はそのFigureのOCR結果の出力が省略され警告が記録され、30秒以内の場合は結果が出力される。

**Validates: Requirements 9.7, 9.8**

### Property 40: Vision_Describerの呼び出し回数はFigure数と一致する

*For any* 任意個のFigureを持つDocumentModel(Vision_Describer有効時)、(モック化された)Vision_Describerの呼び出し回数はFigure数と一致する。

**Validates: Requirements 10.2**

### Property 41: Vision説明文には常に自動生成ラベルが付与される

*For any* Vision_Describerが生成した説明文テキストの集合、出力されるすべての説明文ブロックに自動生成であることを示すラベルが付与される。

**Validates: Requirements 10.3, 10.4**

### Property 42: Visionタイムアウト値の妥当性判定は範囲ルールと一致する

*For any* 数値または非数値のタイムアウト設定値、1〜600の整数の範囲内であれば有効として採用され、範囲外または数値以外であれば無効と判定されVision_Describerの実行が拒否される。未指定時は既定値60が採用される。

**Validates: Requirements 10.9, 10.11**

### Property 43: Visionタイムアウト発生時は説明文が省略され警告が記録される

*For any* (モック化された)Vision_Describer呼び出し遅延とConfigで指定されたタイムアウト値、遅延がタイムアウト値を超える場合、そのFigureの説明文は省略され識別子とタイムアウトを示す警告がConversion_Reportに記録され、処理は次のFigureへ継続する。

**Validates: Requirements 10.10**

### Property 44: Markdownファイル名はベース名変換規則と一致する

*For any* 拡張子・特殊文字を含む任意のSource_Documentファイル名、生成されるMarkdownファイル名は「拡張子を除いたベース名 + `.md`」と一致する。

**Validates: Requirements 11.2**

### Property 45: 同名ファイルの出力パスは入力ディレクトリ構造の再現により一意となる

*For any* 複数の異なるディレクトリに存在する同名のSource_Documentの集合、出力先ディレクトリ配下に再現される相対パス構造により、すべての出力パスは互いに重複しない。

**Validates: Requirements 11.3**

### Property 46: Front_Matterは常に`---`で開始・終了しUTF-8(BOMなし)である

*For any* 任意のDocumentMetadata、生成されるMarkdownの1行目は`---`であり、Front_Matterは`---`の行で終端し、ファイル全体はBOMを含まないUTF-8バイト列としてエンコードされる。

**Validates: Requirements 11.4, 11.10**

### Property 47: Front_Matterの必須/条件付きフィールドの包含ルールが一貫する

*For any* 各フィールド(文書プロパティ、シート名一覧、総ページ数等)の有無を任意に変化させたDocumentMetadata、必須フィールド(元ファイル名、元ファイル形式、変換日時、ツールバージョン)は常に出力され、条件付きフィールド(シート名一覧はExcelのみ、総ページ数はPDFのみ、文書プロパティは値が存在する場合のみ)は条件を満たす場合にのみ出力される。

**Validates: Requirements 11.5, 11.6, 11.7, 11.8**

### Property 48: Front_Matterはビルドと解析のラウンドトリップで等価性を保つ

*For any* `:`、`#`、改行、引用符などの特殊文字を含む文字列フィールドを持つDocumentMetadata、`parse(build(metadata))`の結果は元のmetadataと全フィールドにおいて等価である。

**Validates: Requirements 11.11, 11.12**

### Property 49: 書き込み失敗時に不完全なDocument_Outputは残存しない

*For any* Document_Output書き込み処理中の任意のタイミングで発生する書き込み例外、処理中断後にそのSource_Documentに対応するMarkdownファイルおよびAssets_Directoryは出力先に残存しない。

**Validates: Requirements 11.15, 15.7**

### Property 50: Chunkサイズ指定の妥当性判定は整数ルールと一致する

*For any* 数値・非数値・負数・小数を含む任意のchunk_size指定値、1以上の整数である場合にのみ有効として採用され、それ以外の場合は分割が行われず、不正であることを示すエラーが通知されて出力ファイルが1つも生成されない。

**Validates: Requirements 12.2, 12.3**

### Property 51: 分割境界は見出し→段落→文の優先順位ルールに従う

*For any* 見出しセクション・段落・文の長さを任意に持つMarkdown文書と最大サイズ、各Chunkのサイズは最大サイズ以下であり、見出しセクション全体が最大サイズ以下に収まる場合はそのセクション内で分割されず、収まらない場合は段落境界、さらに段落単体が収まらない場合は文末境界で分割される。

**Validates: Requirements 12.4, 12.5, 12.6**

### Property 52: 表は行境界でのみ分割されヘッダー行が複製される

*For any* 任意の行数・列数を持つ表(単体で最大サイズを超えるものを含む)、分割後の各断片は完全な行のみを含み(行の途中で分割されない)、2つ目以降の断片の先頭にはヘッダー行と区切り行が複製される。

**Validates: Requirements 12.7, 12.8**

### Property 53: 画像参照・キャプション・Figure_Contextの組は分割不可能な単位である

*For any* 画像参照・キャプション・Figure_Contextの組(合計サイズが最大サイズを超える場合を含む)、これらは常に単一のChunk内に収められ、最大サイズを超える場合は警告が通知される。

**Validates: Requirements 12.9, 12.10**

### Property 54: 各ChunkのFront_Matterの通し番号と総数は一貫する

*For any* 分割によって生成されたChunk列、各ChunkのFront_Matterに記録される通し番号は1から始まる連番であり、総Chunk数はすべてのChunkで同一の値(生成されたChunkの総数)である。

**Validates: Requirements 12.11**

### Property 55: Front_Matterを除くChunk本文の連結は分割前の本文と一致する

*For any* 空白、改行、記号を任意の位置・個数含むMarkdown文書を分割した結果、Front_Matterを除いた全Chunkを通し番号順に連結した本文は、表のヘッダー行・区切り行の複製部分を除いて分割前の本文と(空白・改行・記号を含めて)完全に一致する。

**Validates: Requirements 12.12**

### Property 56: Chunkファイル名の0埋め桁数は総Chunk数の桁数と一致する

*For any* 1以上のChunk総数、各Chunkファイル名に含まれる通し番号の0埋め桁数は、Chunk総数の10進表記の桁数と一致する。

**Validates: Requirements 12.14**

### Property 57: Chunk内の画像参照パスはすべて解決可能である

*For any* 任意数のChunkとFigure参照の組み合わせ、各Chunkファイルの出力位置からAssets_Directoryへの相対パスにより、参照先の画像ファイルが常に解決可能である。

**Validates: Requirements 12.16**

### Property 58: Chunk書き込み失敗時に生成済みChunkはすべて削除される

*For any* Chunk書き込み処理中の任意のタイミングで発生する書き込み例外、エラー通知後、その実行で生成済みの全Chunkファイルが削除される。

**Validates: Requirements 12.17**

### Property 59: CLI引数は設定ファイルより優先してConfigに反映される

*For any* 同一オプションに対する異なる値を持つCLI引数と設定ファイルの組み合わせ、最終的なConfigの値は常にCLI引数の値と一致する。

**Validates: Requirements 13.1, 13.4**

### Property 60: Configはファイル出力と再読み込みのラウンドトリップで等価性を保つ

*For any* 有効な値を持つConfig、`from_file(to_file_dict(config))`の結果は元のConfigと全フィールドの値において等価である。

**Validates: Requirements 13.9**

### Property 61: Conversion_Reportは必須項目を常に含む

*For any* 成功/失敗/警告を任意に混在させたFileResultの集合、出力されるJSON形式のConversion_Reportには、各Source_Documentについて成否・警告件数と内容・エラー件数と内容・処理ページ/シート数・抽出Figure数が常に含まれ、標準的なJSONパーサで解析可能なUTF-8として出力される。

**Validates: Requirements 14.1, 14.2, 14.5**

### Property 62: 警告のシート名・ページ番号の対応付けが正しい

*For any* シート名またはページ番号を持つ警告の集合、Conversion_Report内の各警告エントリに記録されるシート名/ページ番号は、警告発生元のシート名/ページ番号と一致する。

**Validates: Requirements 14.3, 14.4**

### Property 63: 並列実行数の妥当性判定は1〜32の範囲ルールと一致する

*For any* 整数・非整数の並列実行数指定値、1〜32の整数である場合にのみ有効として採用され、それ以外の場合は変換が開始されずエラーが通知される。

**Validates: Requirements 15.2**

### Property 64: オプション依存未導入時のエラーメッセージは常に不足パッケージ名と導入コマンドを含む

*For any* 要求された機能(OCRまたは視覚モデル)とそれに対応するオプション依存の未インストール状態、変換は開始されず、終了コードは非ゼロであり、出力されるエラーメッセージには不足しているオプション依存の名称と、次に実行すべき導入コマンドが1つ含まれる。

**Validates: Requirements 1.9**

### Property 65: OCRエンジン選択設定は対応する実装クラスに一意に対応する

*For all* `ocr_engine`設定値(`"rapidocr"`または`"tesseract"`)、`build_ocr_engine`が返すインスタンスの型は設定値と1対1に対応し、`"rapidocr"`は`RapidOcrEngine`、`"tesseract"`は`TesseractOcrEngine`に一致する。

**Validates: Requirements 1.13, 1.14**

### Property 66: OCRモデル未取得時は外部接続なしでsetup-ocr案内の警告が出る

*For any* (モック化された)OCRモデルキャッシュの有無、モデルが未取得と判定された場合、ネットワーク接続は一切発生せず、`doc2md setup-ocr`の実行を案内する日本語警告が表示され、変換処理(該当ページのフォールバック処理)は継続する。

**Validates: Requirements 1.15**

### Property 67: convert実行コンテキストではモデルダウンローダが呼び出されない

*For any* OCR有効/無効、OCRモデル取得済み/未取得の任意の組み合わせを持つconvert実行、実行中にモデルダウンローダ(ネットワーク取得関数)が呼び出された回数は常に0である。

**Validates: Requirements 1.18**

### Property 68: Doctorの各確認項目は状態と表示内容が一貫する

*For any* 4つの確認項目(Pythonバージョン、OCRのオプション依存、OCRモデルの有無、視覚モデルへの接続可否)それぞれについて任意に設定した利用可能/不足の状態、各項目の表示内容(利用可能または不足を示す日本語の文言)は実際の状態と一致し、視覚モデルが不足と判定された場合は導入手順と「任意機能・既定無効」である旨が表示に含まれる。

**Validates: Requirements 1.19, 1.22**

### Property 69: Doctorの終了コードは不足項目数の有無と一致する

*For any* 4つの確認項目のうち不足している項目の個数(0〜4)、不足項目ごとに導入コマンドが表示され、不足項目数が1以上であれば終了コードは非ゼロ、0であれば終了コードは0である。

**Validates: Requirements 1.20, 1.21**

### Property 70: OCR_Engine未インストール時はページ単位でフォールバックし処理が継続する

*For any* N ページ中のScanned_Pageの任意の部分集合、選択中のOCR_Engineが未インストールと判定された場合、各該当ページについて導入コマンドを含む日本語警告が表示され、そのページは画像としてAssets_Directoryに保存されてMarkdownから参照され、OCR非対象ページおよび他のページの変換処理は継続する。

**Validates: Requirements 7.8**

### Property 71: 本文文字列処理はUnicode正規化・空白変更を行わない恒等関数である

*For any* Unicode正規化(NFC/NFD/NFKC/NFKD)で結果が変化する文字列、全角/半角が混在する文字列、先頭・末尾・内部に空白(半角空白、全角空白、タブ)または制御文字を含む文字列を本文として与えた場合、Reversible_Escapeの対象文字(`\`、`|`、改行)を除く全ての文字について、パーサ出力からMarkdown出力までの処理を通過した後も文字列は変更されない(削除・置換・正規化・大小文字変換・全角半角変換のいずれも行われない)。

**Validates: Requirements 16.3, 16.4**

### Property 72: Reversible_Escapeはエスケープとアンエスケープでラウンドトリップする

*For any* バックスラッシュ、パイプ文字、改行を任意個・任意の位置に含む文字列、`unescape_from_table_cell(escape_for_table_cell(x))`の結果は元の文字列`x`と完全に一致する。

**Validates: Requirements 16.5**

### Property 73: Fidelity_Checkは差異なしの入力に対して空の差異リストを返す

*For any* 独立抽出テキストと、それに対応する記法除去済みMarkdown復元テキストが文字単位で一致する入力、`FidelityChecker.check`が返す`diffs`は空リストである。

**Validates: Requirements 16.8**

### Property 74: Fidelity_Checkは注入された欠落・余剰・差異を検出する

*For any* 独立抽出テキストに対して、ランダムな位置への部分文字列の削除(欠落)、挿入(余剰)、置換(差異)のいずれか1種類を注入して生成した復元テキスト、`FidelityChecker.check`は注入した種別(`missing`/`extra`/`mismatch`)と一致する`kind`を持つ差異を1件以上の`diffs`として返す。

**Validates: Requirements 16.9**

### Property 75: Strict_Modeの成否判定は検出差異件数と一致する

*For any* `FidelityResult.diffs`の件数(0件または1件以上)と`strict`フラグ(真偽)の組み合わせ、`strict=True`かつ差異が1件以上であれば当該Source_Documentの変換結果は失敗として扱われ、それ以外の組み合わせでは失敗として扱われない。

**Validates: Requirements 16.10**

### Property 76: 検証対象外範囲はConversion_Reportに名称と範囲が1対1で記録される

*For any* 任意個(0個以上)のOCR_Text出力位置(ページ番号)の集合、`FidelityResult.excluded_ranges`に記録される要素数はOCR_Text出力位置の個数と一致し、各要素には対応する範囲(ページ番号)が含まれる。

**Validates: Requirements 16.11**

### Property 77: 除外処理は種別ごとにConversion_Reportへ文字列と位置が記録される

*For any* 非表示シート、空行、空列、ヘッダー、フッター、失敗した図のキャプション(`failed_figure_caption`)のうち文字を含む除外対象の任意の組み合わせ、`FileResult.exclusions`に記録される各`ExclusionRecord`の`category`は除外種別と一致し、`excerpt`は除外された文字列と一致し、`location`は除外が発生した位置(シート名/ページ番号/行列インデックス)と一致する。

**Validates: Requirements 4.2, 6.9, 16.12**

### Property 78: ヘッダー・フッター除外はオプション有効時のみ発生する

*For any* 同一位置テキストの繰り返し率(0〜100%)とページ数(1以上)の組み合わせ、ヘッダー・フッター除外オプションが無効である場合はそのテキストが常に本文に残り、オプションが有効である場合にのみ「ページ数が3以上かつ繰り返し率が80%以上」の条件でそのテキストが本文から除外される。

**Validates: Requirements 6.9, 6.10**

### Property 79: OCR由来メタデータは言語・信頼度・ページ画像参照を一貫して保持する

*For any* OCR実行結果(ページ番号、言語、文字/行ごとの信頼度の集合)、出力される`OcrTextBlock`はテキストレイヤ由来のブロックとは区別可能な形式であり、OCRに使用した言語を含み、元のページ画像へのAssets_Directory内相対パス参照を含み、かつConversion_Reportには当該OCR実行がFidelity_Checkの対象外であることが記録される。

**Validates: Requirements 7.9, 16.14, 16.16, 16.18**

### Property 80: OCR信頼度の閾値判定はConfigの既定値0.80と一致する

*For any* OCR_Confidence値(0.0以上1.0以下の実数)と閾値設定値(未指定時は0.80)、信頼度が閾値未満である場合にのみ`below_threshold`が真となり、該当する文字または行にマーカーが付与されページ番号と該当箇所を示す警告がConversion_Reportに記録される。

**Validates: Requirements 16.17**

### Property 81: 変換結果とFidelity_Check結果はともに決定的である

*For any* 単一のSource_Documentと変換設定(Config)、同一入力に対して変換を2回実行した結果は、変換日時を除いてMarkdownがバイト単位で完全に一致し、かつ`FidelityResult`(diffs、excluded_ranges)も完全に一致する。

**Validates: Requirements 16.19**

### Property 82: Markdown復元テキストは記法除去とエスケープ復元により元文書のテキストに一致する

*For any* 見出し・段落・リスト・表・画像参照・Reversible_Escape対象文字を任意に含むBlock列(OCR_Textを含まない)、`strip_converter_notation(render(blocks))`の結果は、同じBlock列から記法を一切介さずに抽出した素のテキスト連結と一致する。

**Validates: Requirements 16.1, 16.7, 16.20**

### Property 83: 見出しテキストの文字は見出しレベルの量子化によって変更されない

*For any* 任意の見出しテキスト(特殊文字、前後の空白を含む)と1以上の整数の見出しレベル(Word見出しスタイル、PDFフォントサイズ量子化、PDFしおり階層のいずれであっても)、出力されるMarkdown見出し行から先頭の`#`列と直後の1つの空白を除いた残りの文字列は、元の見出しテキストと完全に一致する。レベルが7以上の場合、元のレベル値を記録するHTMLコメントが見出し行に付随する。

**Validates: Requirements 3.2, 6.2**

### Property 84: Grid_Sheetの隣接セル連結とラベル値ペアはセル文字を変更しない

*For any* 先頭または末尾に空白を含む隣接セル文字列の列、および横並びに配置されたラベル文字列と値文字列の組、連結結果および「ラベル: 値」形式の出力から連結記法(区切り文字なし、または「: 」)を除去して復元した各セルの文字列は、元のセル文字列(先頭・末尾の空白を含む)と完全に一致する。

**Validates: Requirements 5.3, 5.7**

## Property Reflection(重複排除の記録)

prework分析で洗い出したプロパティのうち、以下を統合・除去した。

- 5.2(結合セルのHTML化)は3.6と同一ロジックのため Property 10 に統合。
- 5.5(Grid_Sheet判定のレポート記録)は5.4と同一のテストで検証可能なため Property 22 に統合。
- 7.2(テキストレイヤ有無判定)、7.9(OCRメタデータ記録)は7.1/7.3のテストに包含されるため Property 29 に統合。
- 9.5(Figure_Context出力形式)は9.3の抽出ロジックの出力形式検証であるため Property 38 に統合。
- 9.9(Figureメタデータ出力)は8.1および9.3のテストに包含されるため Property 31、38 に統合。
- 10.8(Vision_DescriberのLoopback制約)は1.5/1.6と同一ロジックのため Property 1 に統合。
- 11.9(セクション先頭の位置情報)は4.1/6.6と同一ロジックのため Property 13、27 に統合。
- 11.15と15.7(書き込み失敗時の不完全出力防止)は同種の「中断時のクリーンアップ」ロジックであり Property 49 として統合(ファイル単位)。Chunker版は Property 58 として個別実装(対象ファイル群が異なるため)。
- 12.15(Chunkの決定性)は2.15と同一の決定性ロジックであり Property 5 に統合。
- 14.8、15.6(予期しない例外・破損ファイルでの継続)は2.11と同一の分離ロジックであり Property 3 に統合。
- 15.8(失敗件数に応じた終了コード)は2.12〜2.14と同一ロジックであり Property 4 に統合。
- 1.21(不足項目なし時に終了コード0)は1.20と「不足項目数→終了コード」の同一ロジックであるため Property 69 に統合。
- 1.22(視覚モデル未導入時のdoctor表示)は1.19のDoctor表示ロジックに包含されるため Property 68 に統合。
- 7.4(日本語OCR精度)はテスト不能(実機検証対象と要件文に明記)なためプロパティ化せず、Testing Strategyの統合テストでリスクとして扱う。
- 16.1(本文文字の非欠落)および16.7(構造推定時に記法付与のみ行う)は、記法除去後の復元テキストが元文書のテキストと一致するというラウンドトリップ(Property 82)に包含されるため、個別プロパティ化しない。
- 16.13(空行列除外・画像重複統合が文字を失わない処理であることの確認)は既存の Property 16、34 で既にカバーされているため新規プロパティを追加しない。
- 6.9(除外時のレポート記録)と6.10(オプション無効時の非除外)は「オプション有効時のみ除外が発生する」という条件分岐としてまとめ、判定ロジックを Property 78、記録内容を Property 77 に分離して実装する(判定と記録は別関心のため2プロパティに分割)。
- 7.9(OCRメタデータ記録)と16.18(OCR由来メタデータブロックの区別)は同一のOCRメタデータブロック要件であるため Property 79 に統合。
- 3.2と6.2の「見出しテキストの文字を変更しない」という明確化は、見出しレベル飽和(Property 6)とは別の関心(レベル量子化 vs テキスト不変)であるため Property 83 として独立させる。
- 5.3と5.7の「セル文字(空白を含む)を変更しない」という明確化は、連結ロジック自体(Property 21)とは別の関心であるため Property 84 として独立させる。

## Error Handling

### エラー分類と対応方針

| エラー種別 | 発生箇所 | 対応 | 関連要件 |
|---|---|---|---|
| `DocumentParseError`(破損/パスワード保護) | パーサ層 | 当該ファイルを失敗として記録、部分出力なし、他ファイル継続 | 3.10, 6.8 |
| `UnsupportedLanguageError` | OCR起動時 | 変換開始前にCLI層でexit非ゼロ | 7.6 |
| `MissingOptionalDependencyError` | 機能フラグ有効化時 | 変換開始前にCLI層でexit非ゼロ、不足パッケージ名と導入コマンドを表示 | 1.9 |
| `OcrModelNotFoundError` | 既定OCR_Engine(RapidOCR)実行時 | 外部接続せず`setup-ocr`実行を案内する警告表示、該当ページを画像保存して続行 | 1.15 |
| `NetworkDuringConvertError` | `convert`実行コンテキスト内でモデルダウンローダが呼ばれた場合 | 呼び出しをブロック(実装上到達しない防御的ガード) | 1.18 |
| `LoopbackViolationError` | VisionDescriber呼び出し前、doctorの視覚モデル確認時 | 接続を行わずエラー表示、Vision無効で続行(doctorでは不足項目として記録) | 1.5, 1.6, 10.8 |
| `VisionConnectionError` | VisionDescriber呼び出し中 | 警告1回表示、レポート記録、説明文省略で続行 | 10.7 |
| `VisionTimeoutError` | VisionDescriber呼び出し中 | 当該Figureのみ説明文省略、警告記録、次へ継続 | 10.10 |
| `FigureExtractionError` | FigureExtractor | Markdownには出力せず、レポートにだけ記録、他Figure継続 | 8.11 |
| `OcrEngineNotInstalledError` | OCR実行時 | 導入手順を含む警告表示、画像保存して続行 | 7.8 |
| `OcrPageError` | OCR実行時(1ページ) | 警告記録、画像保存、残りページ継続 | 7.10 |
| `ConfigValidationError` | Config読み込み/CLI解析 | stderr表示、exit 1、変換未開始 | 13.3, 13.5, 13.6 |
| `ChunkSizeInvalidError` | Chunker起動前 | エラー通知、分割未実行、出力ファイル0件 | 12.3 |
| `PerFileTimeoutError` | Orchestrator(1ファイル) | 中断・失敗記録、不完全出力削除、他ファイル継続 | 15.7 |
| `FidelityStrictModeError` | FidelityChecker(`--strict`指定時、差異1件以上) | 当該ファイルを失敗として記録、Document_Output未書き込み(書き込み前に判定するため削除処理は不要)、他ファイル継続 | 16.10 |
| `UnrenderableContentError` | レンダリング中、原文のテキスト/Figureを出力できない場合 | Placeholder出力、警告記録、処理継続 | 16.2 |
| 予期しない例外(その他全般) | 各処理層 | `_convert_one`内でキャッチし`FileResult(status="failed")`としてレポート化、他ファイル継続 | 14.8 |

### リトライとフェイルファストの区別

- **フェイルファスト(変換開始前にexit非ゼロ)**: Config不正、オプション依存不足、未対応OCR言語、Chunkサイズ不正、並列数不正。いずれも「実行しても意味のある結果を生成できない」設定エラーであり、1件でも検出した時点で全体を停止する。
- **ファイル単位の分離失敗**: 個別のSource_Document処理中の例外はすべて「失敗として記録し継続」する。これによりバッチ処理全体が1件の問題で止まることを防ぐ(要件2.11)。
- **Figure/ページ単位の最小粒度分離**: Figure切り出し失敗やOCRページ失敗は、そのFigure/ページのみを分離し(Figureは Markdown に出力せずレポートにだけ記録、OCRページは従来どおり)、同一ファイル内の他の処理を継続する。
- **ファイル単位の後判定失敗(Strict_Mode)**: `--strict`指定時のFidelity_Check差異は、他のエラーとは異なり「レンダリングは正常に完了したが、忠実性検証で不合格となった」ケースである。これもファイル単位の分離失敗として扱い、書き込み前に判定することで不完全な出力を残さず、他のSource_Documentの処理は継続する(要件16.10)。

## Testing Strategy

### 方針

- **単体テスト**: 各コンポーネント(パーサ、GridSheetAnalyzer、FigureExtractor、FrontMatterBuilder、Chunker、LoopbackGuard等)の具体的な入出力例、境界値(空ファイル、1セルのみのシート、1ページのPDF等)、エラー系を検証する。
- **プロパティテスト**: 上記「Correctness Properties」セクションの84個のプロパティそれぞれに対して、1つのプロパティベーステストを実装する。ライブラリは`Hypothesis`(Python向けPBTライブラリ)を使用し、`settings(max_examples=100)`以上で実行する(自作のランダム生成ロジックは実装しない)。
- **統合テスト**: 実際のファイルI/O、外部ライブラリ(`python-docx`、`openpyxl`、`pdfplumber`、`rapidocr-onnxruntime`、任意で`pytesseract`)との結合、`uv tool install`/`uvx`/`pip install`による導入、`doctor`/`setup-ocr`の実環境での動作、並列実行、タイムアウト、OS間決定性、パフォーマンスベンチマークなど、モックで代替できない/コストの高い検証を担当する。1〜3例の代表的なサンプルファイルを使用する。

### リスクと検証方針: 日本語OCR精度

- 要件7.4は「日本語の認識精度は実機での検証対象とする」と明記しており、自動化された正しさの保証(プロパティテスト)の対象ではない。これはRapidOCR/Tesseractいずれも、フォント・解像度・レイアウトに応じて認識精度が変動するため、ユニバーサルな性質として定式化できないことによる。
- リスク対応として、統合テストに日本語の設計書を想定した代表サンプル(日本語の見出し・表・方眼紙レイアウトを含むスキャン画像、英数字混在テキストを含むスキャン画像)を1〜3例含め、認識結果の目視レビューまたは既知の正解テキストとの文字一致率(閾値は固定の正解率を保証するものではなく、劣化検知の目安として記録する)を記録する。
- `doctor`サブコマンドでOCRのオプション依存・モデルの有無を事前確認できるようにすることで、精度問題と「そもそもOCRが動作していない」問題を区別しやすくする(要件1.19)。
- RapidOCRとTesseractの両エンジンで同一サンプルに対する認識結果を比較する統合テストを任意追加し、エンジン切り替え(要件1.14)が実際に異なる認識ロジックへ到達することを確認する。

### プロパティテストの実装規約

- 各テストには設計書のプロパティ番号を参照するコメントを付与する。タグ形式: `# Feature: document-to-markdown-converter, Property {番号}: {プロパティ本文の要約}`
- 例:

```python
from hypothesis import given, settings, strategies as st

# Feature: document-to-markdown-converter, Property 6: 見出しレベルは最大6段階に飽和する
@settings(max_examples=100)
@given(level=st.integers(min_value=1, max_value=20))
def test_heading_level_saturates_at_6(level):
    heading = Heading(level=level, text="t")
    rendered = render_heading(heading)
    assert rendered.count("#", 0, rendered.index(" ")) == min(level, 6)
```

- 外部I/O(ファイル書き込み、OCR実行、HTTPリクエスト)を伴うプロパティ(Property 29、30、39、40、43等)は、該当コンポーネントをモック/フェイクに置き換えてロジックのみを検証する。

### 統合テスト・スモークテストの対象

- `uv tool install doc2md`、`uvx doc2md --help`、`pip install doc2md`それぞれでの導入と`--help`/`--version`の動作確認(要件1.1, 1.2, 1.8, 1.10, 1.11, 13.7, 13.8)
- `doc2md doctor`の実環境での動作確認(OCR依存あり/なし、OCRモデルあり/なし、視覚モデル起動あり/なしの組み合わせ)(要件1.19〜1.22)
- `doc2md setup-ocr`の実際のモデル取得・保存の成功/失敗確認(要件1.16、1.17)
- `convert`実行中にネットワーク接続が発生しないことのソケットレベル検証(OCR有効時・Vision無効時を含む)(要件1.4、1.18)
- OS(Windows/macOS/Linux)間での変換結果ハッシュ比較。基本の変換機能がOSレベルのバイナリ(Tesseract/Poppler/Java/Ghostscript)なしで動作することの確認を含む(要件1.7、1.12)
- 各フォーマットの実ファイルからのFigure抽出(埋め込み画像、図形、グラフ、グループ化図形)(要件8.3〜8.6)
- OCR言語指定・未対応言語・OCR未インストール時の挙動(要件7.4〜7.8)
- 並列実行数の上限制御、ページ/シート単位のメモリ保持、100ページPDFの処理時間ベンチマーク(要件15.1, 15.4, 15.5)
- Config/設定ファイルの読み込みエラー系(要件13.2, 13.3, 13.5, 13.6)
- Conversion_Report出力失敗時の挙動(要件14.9)
- 実際の.docx/.xlsx/.pdfサンプルファイルに対する`IndependentTextExtractor`と本体パーサ(`python-docx`/`openpyxl`/`pdfplumber`)の抽出結果比較、および`FidelityChecker`が実ファイルで差異ゼロを報告することの確認(要件16.8)
- `--strict`指定時に意図的に文字欠落を起こすテストダブル(モック化したパーサ)を用いて、変換が失敗としてexit非ゼロになり、Document_Outputが出力先に残らないことの確認(要件16.10)
- OCRページに対する元ページ画像の保存・参照・信頼度閾値マーカーの実機確認(要件16.15〜16.17)

### カバレッジの考え方

- プロパティテストが「全入力に対する一般的な正しさ」を担保し、単体テストは「具体的な既知のシナリオ」と「外部ライブラリとの境界」を担保する。両者を重複させすぎないよう、1つの受入基準に対してはprework分析で決定した分類(PROPERTY/EXAMPLE/EDGE_CASE/INTEGRATION/SMOKE)に基づき、いずれか一方を主たるテスト手段として割り当てる。

### 変換品質の修正で追加する性質(`doc2md-conversion-quality-fixes`)

以下の性質は `.kiro/specs/doc2md-conversion-quality-fixes/` の修正で追加した。既存の最大番号(Property 84)の次から採番する。

### Property 85: 結合セルを含むWordの表はHTMLの表になる

*For any* Wordの表、`rowspan`または`colspan`が2以上のセルを1つでも含む場合は`rowspan`/`colspan`を持つHTMLの表として出力され、結合範囲の左上セルの文字は1回だけ現れる。結合を含まない場合は従来どおりパイプ表で出力される。

**Validates: Requirements 3.6**

### Property 86: PDFの折り返された段落行は文字を変えずに連結される

*For any* 本文行(`ParaLine`)の列、`join_paragraph_lines`による連結の前後で文字の欠落・重複がなく、箇条書きや番号で始まる行の前後、行間が大きい箇所、`x0`が離れた箇所、`top`が戻る箇所(段の切り替わり)ではグループが分かれる。

**Validates: Requirements 6.1**

### Property 87: 失敗した図の数と警告の件数が一致する

*For any* 図の列、切り出しに失敗した図の数と`FileResult.warnings`に記録される図の失敗警告の件数は一致する(失敗1件につき警告1件)。

**Validates: Requirements 8.5, 8.11**

### Property 88: Fidelity_Checkは空白・改行・自動採番マーカーの違いを無視し、文字の欠落・追加は検出する

*For any* 文字列`t`、空白・改行の挿入と行頭の採番マーカーの付加をした`t'`との比較では差異が0件になり、`t`から非空白の文字を1つ削除または追加した文字列との比較では差異が1件以上になる。

**Validates: Requirements 16.8, 16.9**

### Property 89: Merged_Cellの範囲はGrid_Sheetの項目の境界になる

*For any* 隣接する2つのMerged_Cellの範囲、両者は連結されず、ラベルと値の組(「ラベル: 値」)として出力され、各セルの文字は変わらない。結合範囲を含まない隣接セルだけの行は従来どおり1つの項目に連結される。

**Validates: Requirements 5.3, 5.7**
