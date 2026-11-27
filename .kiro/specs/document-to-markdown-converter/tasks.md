# Implementation Plan: document-to-markdown-converter

## Overview

Excel(.xlsx)、Word(.docx)、PDF(.pdf)をMarkdownへ変換する、ローカル完結のPythonパッケージ兼CLI(`doc2md`、pip/uv配布)を実装する。実装言語はPython 3.10以上、プロパティベーステストには Hypothesis を使用する。

実装は次の順に積み上げる。

1. 共通基盤(中間表現、Config、ネットワークガード)
2. 記法とエスケープ、Front Matter
3. Markdownレンダラ
4. フォーマット別パーサ(Word、Excel、PDF)
5. OCR
6. 図の切り出し
7. 視覚モデル
8. 忠実性検証
9. Chunker
10. レポートとオーケストレータ
11. CLI

各テスト用サブタスクは、対象プロパティごとに独立したテストファイル(`tests/property/test_pNN_*.py`)に実装する。ファイル名の `NN` はプロパティ番号とする。各テストの先頭には `# Feature: document-to-markdown-converter, Property N: ...` のコメントを付け、`@settings(max_examples=100)` 以上で実行する。外部I/O(OCR、HTTP、ファイル書き込み)を伴うプロパティは、対象コンポーネントをフェイクまたはモックに置き換えて検証する。

実装時の共通規約は次のとおり。

- 本文文字列に対して `strip()`、`lower()`、`upper()`、`unicodedata.normalize()`、全角半角変換を呼ばない(要件16.3、16.4)。
- 構文衝突の回避には `fidelity/notation.py` の Reversible_Escape のみを使う(要件16.5)。
- ユーザー向けメッセージは日本語で出力する(要件14.10)。

## Tasks

- [x] 1. プロジェクト基盤の構築
  - [x] 1.1 パッケージ骨格、例外、中間表現を作成する
    - `pyproject.toml` を作成する。`requires-python>=3.10`、必須依存(python-docx、openpyxl、pdfplumber、pypdf、Pillow、PyYAML)、optional-dependencies(`ocr`、`ocr-tesseract`、`vision`)、`[project.scripts] doc2md = "doc2md.cli:main"` を定義する。テスト用の dev 依存に pytest と hypothesis を含める。
    - `src/doc2md/__init__.py`(バージョン定義)、`errors.py`(`DocumentParseError`、`UnsupportedLanguageError`、`MissingOptionalDependencyError`、`OcrModelNotFoundError`、`NetworkDuringConvertError`、`LoopbackViolationError`、`VisionConnectionError`、`VisionTimeoutError`、`FigureExtractionError`、`OcrEngineNotInstalledError`、`OcrPageError`、`ConfigValidationError`、`ChunkSizeInvalidError`、`PerFileTimeoutError`、`FidelityStrictModeError`、`UnrenderableContentError`)を作成する。
    - `model.py` に設計書 Data Models の dataclass 群を実装する(`DocumentModel`、`Section`、`Block` 各種、`TextRun`、`Table`、`Cell`、`ImageRef`、`FigurePosition`、`DocumentMetadata`、`OcrTextBlock`、`CharConfidence`、`Placeholder`、`ExclusionRecord`、`FileResult`、`ReportEntry`、`FidelityReportEntry`)。
    - OSレベルのバイナリを要求する依存を必須依存に含めない。
    - _Requirements: 1.1, 1.8, 1.12, 1.13, 1.14_

  - [x] 1.2 Config と ConfigLoader を実装する
    - `config.py` に凍結 dataclass `Config` を実装する。フィールドは設計書どおりとし、全フィールドをプリミティブ型で構成する。
    - `ConfigLoader.load`、`from_file`(YAML/TOML自動判定)、`to_file_dict` を実装する。優先順位は CLI引数 > 設定ファイル > 既定値とする。
    - 検証を実装する。`jobs` は1〜32、`per_file_timeout_sec` は1〜86400、`vision_timeout_sec` は1〜600、`chunk_size` は1以上の整数、`fidelity_confidence_threshold` は0以上1以下とする。
    - 設定ファイルの欠如、読み取り不可、形式不正(行番号とキー名を含む)は `ConfigValidationError` で通知する。
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.9, 15.2, 15.3, 10.9, 10.11_

  - [ ]* 1.3 Property 59 のプロパティテストを書く
    - **Property 59: CLI引数は設定ファイルより優先してConfigに反映される**
    - **Validates: Requirements 13.1, 13.4**

  - [ ]* 1.4 Property 60 のプロパティテストを書く
    - **Property 60: Configはファイル出力と再読み込みのラウンドトリップで等価性を保つ**
    - **Validates: Requirements 13.9**

  - [x] 1.5 ネットワークガードを実装する
    - `net_guard.py` に `LoopbackGuard.check`(許可ホストは `localhost`、`127.0.0.1`、`::1`。ホスト部のみ大文字小文字を正規化して厳密一致、DNS解決はしない)を実装する。
    - `forbid_network_during_convert` と `NetworkDuringConvertError` を実装する。convert 実行中にモデルダウンローダが呼ばれた場合にブロックする。
    - _Requirements: 1.4, 1.5, 1.6, 1.18, 10.8_

  - [ ]* 1.6 Property 1 のプロパティテストを書く
    - **Property 1: LoopbackGuardはループバックのみを許可する**
    - **Validates: Requirements 1.5, 1.6, 10.8**

- [x] 2. 記法・エスケープとFront Matter
  - [x] 2.1 Converter_Notation とエスケープ規則を実装する
    - `fidelity/notation.py` に `ESCAPE_RULES`(バックスラッシュを最初に処理)、`escape_for_table_cell`、`unescape_from_table_cell`、`strip_converter_notation` を実装する。
    - `strip_converter_notation` が除去する記法は、見出し `#`、表の罫線、リストマーカー、画像参照、Front_Matter、ページ区切りコメント、プレースホルダ、メタデータブロック、見出しレベル記録コメント、Grid_Sheet の「: 」とする。
    - 文字を変える処理は呼ばない。
    - _Requirements: 16.3, 16.4, 16.5, 16.7, 16.20_

  - [ ]* 2.2 Property 72 のプロパティテストを書く
    - **Property 72: Reversible_Escapeはエスケープとアンエスケープでラウンドトリップする**
    - **Validates: Requirements 16.5**

  - [x] 2.3 FrontMatterBuilder を実装する
    - `render/front_matter.py` に `build` と `parse` を実装する(PyYAML の `safe_dump`/`safe_load`、`allow_unicode=True`、キー順固定)。
    - 必須項目は元ファイル名、形式、変換日時(UTCオフセット付きISO 8601)、ツールバージョンとする。
    - 条件付き項目は、Excel のシート名一覧、PDF の総ページ数、値が存在する文書プロパティ、OCR使用の事実と言語、`ocr_fidelity_disclaimer`、Vision のモデル名とする。
    - 先頭と末尾を `---` で囲み、UTF-8(BOMなし)で扱う。
    - _Requirements: 11.4, 11.5, 11.6, 11.7, 11.8, 11.10, 11.11, 11.12, 10.5, 7.9, 16.14, 16.18_

  - [ ]* 2.4 Property 46 のプロパティテストを書く
    - **Property 46: Front_Matterは常に`---`で開始・終了しUTF-8(BOMなし)である**
    - **Validates: Requirements 11.4, 11.10**

  - [ ]* 2.5 Property 47 のプロパティテストを書く
    - **Property 47: Front_Matterの必須/条件付きフィールドの包含ルールが一貫する**
    - **Validates: Requirements 11.5, 11.6, 11.7, 11.8**

  - [ ]* 2.6 Property 48 のプロパティテストを書く
    - **Property 48: Front_Matterはビルドと解析のラウンドトリップで等価性を保つ**
    - **Validates: Requirements 11.11, 11.12**

- [x] 3. Markdownレンダラ
  - [x] 3.1 MarkdownRenderer を実装する
    - `render/markdown_renderer.py` に `render(model, options) -> str` を実装する。決定的な出力とし、dict 反復順や一時IDに依存しない。
    - 対象要素は、見出し(レベル6に飽和し、7以上は元レベルを HTML コメントで記録)、段落、太字・斜体・リンク、リスト(最大9階層)、表、画像参照、キャプション、Figure_Context、脚注、位置情報ラベルとする。
    - 表は、結合セルが格子で表現できない場合に colspan/rowspan 付き HTML 表へ切り替える。
    - セル内の `|`、`\`、改行は `escape_for_table_cell` で処理する。
    - 画像参照の alt はキャプション、なければ位置情報ベースの識別子とする。
    - Figure ごとに、識別子、位置情報、直前・直後の Figure_Context(各最大500文字)を区別できるメタデータブロックを出力する。
    - Placeholder、OCR_Text のメタデータブロック(OCR由来であることと言語、元ページ画像への相対パス、信頼度閾値未満マーカー)、Vision 説明文(自動生成ラベル付きの別ブロック)を出力する。
    - ブロックは入力順に出力し、各セクション先頭に位置情報(シート名またはページ番号)を付与する。ページ区切りは `<!-- page: N -->` とする。
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 6.6, 8.2, 8.8, 8.9, 9.1, 9.2, 9.5, 9.9, 10.3, 10.4, 11.9, 16.2, 16.7, 16.16, 16.17, 16.18, 2.15_

  - [ ]* 3.2 Property 5 のプロパティテストを書く
    - **Property 5: 同一入力・同一Configはバイト同一の出力を生成する(決定性)**
    - **Validates: Requirements 2.15, 11.15, 12.15**

  - [ ]* 3.3 Property 6 のプロパティテストを書く
    - **Property 6: 見出しレベルは最大6段階に飽和する**
    - **Validates: Requirements 3.1, 3.2, 6.2, 6.7**

  - [ ]* 3.4 Property 83 のプロパティテストを書く
    - **Property 83: 見出しテキストの文字は見出しレベルの量子化によって変更されない**
    - **Validates: Requirements 3.2, 6.2**

  - [ ]* 3.5 Property 7 のプロパティテストを書く
    - **Property 7: テキストランの装飾記法は常に正しく付与される**
    - **Validates: Requirements 3.3, 3.8**

  - [ ]* 3.6 Property 8 のプロパティテストを書く
    - **Property 8: リストのネスト深さは最大9階層に飽和する**
    - **Validates: Requirements 3.4**

  - [ ]* 3.7 Property 9 のプロパティテストを書く
    - **Property 9: 表の行列位置はMarkdown変換後も保持される**
    - **Validates: Requirements 3.5**

  - [ ]* 3.8 Property 10 のプロパティテストを書く
    - **Property 10: 結合セルの値は欠落も重複もしない**
    - **Validates: Requirements 3.6, 5.1, 5.2, 5.9**

  - [ ]* 3.9 Property 11 のプロパティテストを書く
    - **Property 11: ブロックの出現順序は入力順序と一致する**
    - **Validates: Requirements 3.7**

  - [ ]* 3.10 Property 12 のプロパティテストを書く
    - **Property 12: 脚注・キャプションのテキストは欠落しない**
    - **Validates: Requirements 3.9**

  - [ ]* 3.11 Property 71 のプロパティテストを書く
    - **Property 71: 本文文字列処理はUnicode正規化・空白変更を行わない恒等関数である**
    - **Validates: Requirements 16.3, 16.4**

  - [ ]* 3.12 Property 82 のプロパティテストを書く
    - **Property 82: Markdown復元テキストは記法除去とエスケープ復元により元文書のテキストに一致する**
    - **Validates: Requirements 16.1, 16.7, 16.20**

  - [ ]* 3.13 Property 33 のプロパティテストを書く
    - **Property 33: 画像参照の代替テキストはキャプションの有無で一貫する**
    - **Validates: Requirements 8.8, 8.9**

- [x] 4. チェックポイント - 基盤とレンダラの確認
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Word(.docx)パーサ
  - [x] 5.1 DocxParser を実装する
    - `parsers/docx_parser.py` に python-docx で段落、見出し、リスト、表、ハイパーリンク、脚注、キャプション、画像を出現順に `DocumentModel` へ変換する処理を実装する。
    - 見出し7以上は6に飽和させ、元レベルをメタデータに記録する。
    - 表の結合セル(gridSpan/vMerge)を判定し、不規則な結合は `is_html_required=True` とする。
    - 関連: 結合セルを含む表を HTML 表にする修正は、`.kiro/specs/doc2md-conversion-quality-fixes/tasks.md` の 3.1 を参照(要件3.6)。
    - 画像とグラフィックは生バイト列と位置を持つ `FigureRef` として収集する。実際の保存は図パイプライン(10.3)が担う。
    - 文書プロパティ(タイトル、作成者、更新日)は値がある場合のみメタデータへ設定する。
    - 破損またはパスワード保護の場合は `DocumentParseError` を送出し、部分出力はしない。
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 8.3, 11.8_

  - [ ]* 5.2 DocxParser の単体テストを書く
    - 小さな .docx をテスト内で生成して検証する(見出し1〜9、ネストリスト、結合セル表、リンク、脚注)。
    - 破損ファイルで `DocumentParseError` となり、出力が生成されないことを確認する。
    - _Requirements: 3.2, 3.6, 3.9, 3.10_

- [x] 6. Excel(.xlsx)パーサ
  - [x] 6.1 RegionDetector を実装する
    - `parsers/region_detector.py` に、完全空行・完全空列で区切られた矩形データ領域を検出する処理を実装する。順序は上から下、同じ高さなら左から右とする。
    - 完全空行・完全空列の除外記録(`ExclusionRecord`)を返す。
    - _Requirements: 4.7, 4.11, 16.12, 16.13_

  - [x] 6.2 GridSheetAnalyzer を実装する
    - `parsers/grid_sheet.py` に `is_grid_sheet` を実装する。判定は列数5以上かつ80%以上の列幅が2.5文字幅以下とし、`force` と `off` で上書きでき、判定結果と閾値を返す。
    - `merge_label_value_pairs` を実装し、隣接する非空セルを区切りなしで連結する。ラベルと値は「ラベル: 値」の形式にする。セル文字は先頭・末尾の空白を含めて変更しない。
    - 構造化できないシートは、行順テキストと警告を返すフォールバックにする。
    - 関連: 結合範囲を項目の境界とする修正は、`.kiro/specs/doc2md-conversion-quality-fixes/tasks.md` の 3.6 を参照(要件5.3、5.7)。
    - _Requirements: 5.3, 5.4, 5.5, 5.6, 5.7, 5.8_

  - [x] 6.3 XlsxParser を実装する
    - `parsers/xlsx_parser.py` に openpyxl(`data_only=True`)でシートをブック順に読み、シート名を見出し(レベル2)とするセクションを生成する処理を実装する。
    - 非表示シート(hidden、veryHidden)は `include_hidden_sheets` に従って除外し、除外を記録する。
    - 数式セルは保存済みの計算結果を出力し、値が無ければ空文字と警告(シート名とセル位置)を出す。
    - 数値、日付、文字列は書式適用後の表示文字列にする。丸めや型変換はしない。
    - 空行・空列を除外し、改行は `<br>`、`|` は `\|` で出力する。コメントとメモはシート末尾にセル位置付きで列挙する。
    - 領域を複数に分割した場合は別表として出力し、データが無いシートは見出しのみとする。
    - 結合セルは範囲ごとに左上の値を1回のみ出力し、必要なら HTML 表にする。
    - Grid_Sheet は 6.2 に委譲する。
    - 埋め込み画像、図形、グラフは `FigureRef` として収集する。図形内のテキストは `ShapeText`、コネクタとブロック矢印の関係は、曖昧でない場合だけ `ShapeRelation` として出力し、曖昧な場合は警告に記録する(`.kiro/specs/shape-text-and-connector-extraction/tasks.md` を参照)。
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 4.12, 5.1, 5.2, 5.5, 5.8, 5.9, 8.4, 11.6_

  - [ ]* 6.4 Property 13 のプロパティテストを書く
    - **Property 13: シート出力順序はワークブック内の順序と一致する**
    - **Validates: Requirements 4.1, 11.9**

  - [ ]* 6.5 Property 14 のプロパティテストを書く
    - **Property 14: 非表示シートの包含・除外はオプションと一致する**
    - **Validates: Requirements 4.2, 4.3**

  - [ ]* 6.6 Property 15 のプロパティテストを書く
    - **Property 15: 数式セルの出力値は計算結果キャッシュの有無と一致する**
    - **Validates: Requirements 4.4, 4.5**

  - [ ]* 6.7 Property 16 のプロパティテストを書く
    - **Property 16: 完全空行・完全空列はMarkdown表から除外される**
    - **Validates: Requirements 4.7**

  - [ ]* 6.8 Property 17 のプロパティテストを書く
    - **Property 17: セル内改行は常に`<br>`へ置換される**
    - **Validates: Requirements 4.8**

  - [ ]* 6.9 Property 18 のプロパティテストを書く
    - **Property 18: パイプ文字は常にエスケープされる**
    - **Validates: Requirements 4.9**

  - [ ]* 6.10 Property 19 のプロパティテストを書く
    - **Property 19: コメント一覧はセル位置と対応付けて欠落なく出力される**
    - **Validates: Requirements 4.10**

  - [ ]* 6.11 Property 20 のプロパティテストを書く
    - **Property 20: データ領域検出は正しい個数・順序を返す**
    - **Validates: Requirements 4.11**

  - [ ]* 6.12 Property 21 のプロパティテストを書く
    - **Property 21: Grid_Sheet上の隣接セル連結とラベル値ペア抽出は仕様通りに動作する**
    - **Validates: Requirements 5.3, 5.7**

  - [ ]* 6.13 Property 22 のプロパティテストを書く
    - **Property 22: Grid_Sheet判定は列数・列幅の閾値ルールと一致する**
    - **Validates: Requirements 5.4, 5.5**

  - [ ]* 6.14 Property 23 のプロパティテストを書く
    - **Property 23: Grid_Sheet判定の上書きオプションは閾値ルールより優先される**
    - **Validates: Requirements 5.6**

  - [ ]* 6.15 Property 84 のプロパティテストを書く
    - **Property 84: Grid_Sheetの隣接セル連結とラベル値ペアはセル文字を変更しない**
    - **Validates: Requirements 5.3, 5.7**

  - [ ]* 6.16 XlsxParser の単体テストを書く
    - 日付・数値書式、結合セル(HTML表化)、構造化不能シートのフォールバック、空シート、very hidden シートを検証する。
    - _Requirements: 4.6, 4.12, 5.2, 5.8_

- [x] 7. PDFパーサ
  - [x] 7.1 PDFレイアウト補助関数を実装する
    - `parsers/pdf_layout.py` に次を実装する。
    - 読み順ソート(上から下、同一行は左から右)
    - x座標クラスタリングによる段組検出(左の段から順に出力)
    - 最頻フォントサイズを基準とした最大6段階の見出し量子化
    - 全ページの80%以上かつ3ページ以上で繰り返されるヘッダー・フッター検出
    - 表の結合セル処理(先頭セル以外を空にして行列数を保持)
    - 文字列は一切変更しない。
    - 関連: PDF の段落行の連結(`join_paragraph_lines`)は、`.kiro/specs/doc2md-conversion-quality-fixes/tasks.md` の 3.4 を参照(要件6.1)。
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.9, 9.6_

  - [x] 7.2 PdfParser を実装する
    - `parsers/pdf_parser.py` に pdfplumber でページ単位に逐次処理し、同時に保持するページを1件以下にする処理を実装する。
    - テキストレイヤの有無はページ単位で判定する(1文字以上で「有」)。
    - しおりがあればその階層(最大6)を見出しレベルに使い、無ければ見出し量子化を使う。
    - 表を Markdown 表(ヘッダー行と区切り行付き)にする。
    - ページ区切り `<!-- page: N -->` を1始まりで各ページ先頭に出力し、総ページ数をメタデータへ設定する。
    - 関連: PDF のラスター画像の切り出しと段落行の連結は、`.kiro/specs/doc2md-conversion-quality-fixes/tasks.md` の 3.3、3.4 を参照(要件6.1、8.5)。
    - 関連: 記号だけの行(「•」など)は見出しにせず、縦位置が重なる右側の本文行と対応づけて `ListItem` にする(`pdf_layout.pair_bullet_markers`)。対応する本文がない記号は段落として残し、ページ位置つきの警告を1件出す。画像・図形で描かれた記号は対象外(`.kiro/specs/pdf-bullet-alignment-fix/` を参照)。
    - ヘッダー・フッター除外は `exclude_headers_footers` が有効なときのみ行い、除外した文字列、ページ番号、位置を記録する。
    - パスワード保護は pypdf で復号を試み、失敗時は `DocumentParseError(reason="password_protected")` とする。
    - Scanned_Page は OCR 統合(9.2)へ渡せるフックを用意する。全ページにテキストレイヤが無い場合は全ページを Scanned_Page とする。
    - 埋め込み画像とベクター描画は `FigureRef` として収集する。
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10, 6.11, 7.2, 8.5, 11.7, 15.4_

  - [ ]* 7.3 Property 24 のプロパティテストを書く
    - **Property 24: PDFテキスト要素の読み順は座標に基づき一貫する**
    - **Validates: Requirements 6.1, 9.6**

  - [ ]* 7.4 Property 25 のプロパティテストを書く
    - **Property 25: PDF表の行列数は保持され結合セルは空セル化される**
    - **Validates: Requirements 6.3, 6.4**

  - [ ]* 7.5 Property 26 のプロパティテストを書く
    - **Property 26: 複数段組の読み順は段優先で一貫する**
    - **Validates: Requirements 6.5**

  - [ ]* 7.6 Property 27 のプロパティテストを書く
    - **Property 27: ページ区切りマーカーは1始まりの連番で一致する**
    - **Validates: Requirements 6.6**

  - [ ]* 7.7 Property 28 のプロパティテストを書く
    - **Property 28: ヘッダー・フッター除去は80%閾値とページ数3以上の条件と一致する**
    - **Validates: Requirements 6.9**

  - [ ]* 7.8 Property 78 のプロパティテストを書く
    - **Property 78: ヘッダー・フッター除外はオプション有効時のみ発生する**
    - **Validates: Requirements 6.9, 6.10**

  - [ ]* 7.9 PdfParser の単体テストを書く
    - reportlab 等でテスト用PDFを生成して検証する。対象は、テキスト抽出、しおり見出し、パスワード保護PDFでの失敗、全ページ画像のみのPDFで全ページが Scanned_Page と判定されること。
    - _Requirements: 6.7, 6.8, 6.11_

- [x] 8. チェックポイント - 各パーサの確認
  - Ensure all tests pass, ask the user if questions arise.

- [x] 9. ローカルOCR
  - [x] 9.1 OcrEngine とモデルキャッシュを実装する
    - `ocr/engine.py` に `OcrEngine` Protocol、`RapidOcrEngine`(既定、rapidocr-onnxruntime)、`TesseractOcrEngine`(任意)、`build_ocr_engine` を実装する。
    - 言語 `jpn`、`eng`、`jpn+eng` に対応する。利用不可の言語は `UnsupportedLanguageError` とする。
    - 文字または行ごとの `OCR_Confidence` を返す。
    - `ocr/model_cache.py` に、ネットワークを使わずにモデルの有無を判定する処理(同梱モデルがあれば有とみなす)と、`ModelDownloader` Protocol を実装する。ダウンローダを呼べるのは `setup-ocr` 経路のみとする。
    - オプション依存が未導入なら `MissingOptionalDependencyError` または `OcrEngineNotInstalledError` とし、不足パッケージ名と導入コマンド1つを含める。
    - _Requirements: 1.9, 1.13, 1.14, 1.15, 1.17, 1.18, 7.4, 7.5, 7.6, 7.8, 16.15_

  - [x] 9.2 PDFへOCRを統合する
    - `parsers/pdf_parser.py` の Scanned_Page フックにOCRを接続し、`OcrTextBlock` を生成する。内容は言語、信頼度、元ページ画像(Assets 保存)への相対パスとする。
    - 信頼度が閾値(既定0.80)未満の行にマーカーを付与し、警告を記録する。
    - `--no-ocr` では OCR せず、ページ番号付きの警告を記録する。
    - OCR未導入、モデル未取得(`setup-ocr` を案内する警告)、ページ単位のOCR失敗では、ページを画像として保存・参照して処理を継続する。
    - OCR で `ocr_used` と言語をメタデータに記録し、OCR出力位置を Fidelity の検証対象外範囲として渡す。
    - 関連: ページ画像の可視リンク、日本語の空白の正規化、信頼度0.50未満の行の除外は、`.kiro/specs/ocr-output-fixes/` を参照(要件16.16、16.17)。
    - _Requirements: 7.1, 7.3, 7.7, 7.8, 7.9, 7.10, 1.15, 16.11, 16.14, 16.15, 16.16, 16.17, 16.18_

  - [ ]* 9.3 Property 65 のプロパティテストを書く
    - **Property 65: OCRエンジン選択設定は対応する実装クラスに一意に対応する**
    - **Validates: Requirements 1.13, 1.14**

  - [ ]* 9.4 Property 66 のプロパティテストを書く
    - **Property 66: OCRモデル未取得時は外部接続なしでsetup-ocr案内の警告が出る**
    - **Validates: Requirements 1.15**

  - [ ]* 9.5 Property 29 のプロパティテストを書く
    - **Property 29: ページ種別に応じたテキスト抽出方式の割り当てと出力順序が保持される**
    - **Validates: Requirements 7.1, 7.2, 7.3**

  - [ ]* 9.6 Property 30 のプロパティテストを書く
    - **Property 30: 1ページのOCR失敗は他ページの処理を妨げない**
    - **Validates: Requirements 7.10**

  - [ ]* 9.7 Property 70 のプロパティテストを書く
    - **Property 70: OCR_Engine未インストール時はページ単位でフォールバックし処理が継続する**
    - **Validates: Requirements 7.8**

  - [ ]* 9.8 Property 79 のプロパティテストを書く
    - **Property 79: OCR由来メタデータは言語・信頼度・ページ画像参照を一貫して保持する**
    - **Validates: Requirements 7.9, 16.14, 16.16, 16.18**

  - [ ]* 9.9 Property 80 のプロパティテストを書く
    - **Property 80: OCR信頼度の閾値判定はConfigの既定値0.80と一致する**
    - **Validates: Requirements 16.17**

- [x] 10. 図の切り出し・キャプション・周辺テキスト
  - [x] 10.1 FigureExtractor を実装する
    - `figures/extractor.py` に、各 `FigureRef` を画像(PNG 既定、JPEG 指定可)として切り出す処理を実装する。
    - グループ化された図形と同一キャプション配下の図形は、1枚に統合して切り出す。
    - ファイル名は `{sheet|page}-{index:03d}.{ext}` とし、決定的に生成する。
    - SHA-256 で重複を排除し、同一内容は1ファイルを複数箇所から参照する。
    - Pillow で幅と高さを計測する。
    - 失敗は `FigureExtractionError` を捕捉し、位置と理由を記録し、Markdown には Placeholder も失敗行も出力せず(追補2、要件8.11)、処理を継続する。
    - 関連: 失敗した図の警告を1件にする修正と、キャプション段落の復元は、`.kiro/specs/doc2md-conversion-quality-fixes/tasks.md` の 3.2、3.3 を参照(要件8.5、8.11)。キャプション段落の復元は追補2で廃止し、失敗した図のキャプションは Markdown に出力せず `exclusions`(`category` が `failed_figure_caption`)に記録する(`.kiro/specs/shape-text-and-connector-extraction/` を参照)。
    - _Requirements: 8.1, 8.2, 8.5, 8.6, 8.7, 8.10, 8.11, 8.12, 8.13, 8.14_

  - [x] 10.2 FigureContextExtractor を実装する
    - `figures/context.py` にキャプション検出(直後ブロックが「図」「Figure」「Fig.」で始まる場合に採用し、無ければ省略)と、直前・直後の段落抽出(各最大500文字、端は空)を実装する。
    - 図形内テキストは読み順(上から下、左から右)で抽出する。
    - 関連: 採用したキャプション段落の重複除去は、`.kiro/specs/doc2md-conversion-quality-fixes/tasks.md` の 3.2 を参照(要件9.1)。
    - ラスター画像内テキストは、OCR が利用可能な場合のみ `ThreadPoolExecutor` で実行し、30秒を超えたら結果を省略して警告する。
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.6, 9.7, 9.8_

  - [x] 10.3 図パイプラインを実装する
    - `figures/pipeline.py` に、`DocumentModel` の `FigureRef` に対して 10.1 と 10.2 を実行し、`ImageRef`(alt、相対パス `assets/...`、キャプション、Figure_Context、位置情報)を埋め込む処理を実装する。
    - 抽出済み画像をレポート用に集計する(Figure数、幅と高さ)。
    - _Requirements: 8.1, 8.2, 8.8, 8.9, 8.14, 9.5, 9.9_

  - [ ]* 10.4 Property 31 のプロパティテストを書く
    - **Property 31: すべてのFigureは1対1でAssets_Directoryへの参照に対応する**
    - **Validates: Requirements 8.1, 8.2, 9.9**

  - [ ]* 10.5 Property 32 のプロパティテストを書く
    - **Property 32: Figureのファイル名生成は決定的である**
    - **Validates: Requirements 8.7**

  - [ ]* 10.6 Property 34 のプロパティテストを書く
    - **Property 34: 同一内容の画像は重複排除され全参照が同一ファイルを指す**
    - **Validates: Requirements 8.10**

  - [ ]* 10.7 Property 35 のプロパティテストを書く
    - **Property 35: Figure切り出し失敗時はMarkdownに何も出力されず、レポートにのみ記録され処理が継続する**
    - **Validates: Requirements 8.11**

  - [ ]* 10.8 Property 36 のプロパティテストを書く
    - **Property 36: 画像サイズの記録は実測値と一致する**
    - **Validates: Requirements 8.14**

  - [ ]* 10.9 Property 37 のプロパティテストを書く
    - **Property 37: キャプション検出は接頭辞ルールと一貫する**
    - **Validates: Requirements 9.1, 9.2**

  - [ ]* 10.10 Property 38 のプロパティテストを書く
    - **Property 38: Figure_Contextの抽出は500文字制限と端欠落ルールに従う**
    - **Validates: Requirements 9.3, 9.4, 9.5**

  - [ ]* 10.11 Property 39 のプロパティテストを書く
    - **Property 39: OCRタイムアウトは30秒閾値と一貫する**
    - **Validates: Requirements 9.7, 9.8**

- [x] 11. ローカル視覚モデル(任意機能)
  - [x] 11.1 VisionDescriber を実装する
    - `vision/describer.py` に、既定無効の `VisionDescriber`(Ollama 互換API、httpx)を実装する。
    - 呼び出し前に必ず `LoopbackGuard.check` を通し、違反時は接続せずエラー表示して Vision なしで継続する。
    - Figure ごとに1回呼び出す。タイムアウトは Config 値(1〜600秒、既定60秒)とし、不正値は拒否する。
    - 接続失敗は警告1回とレポート記録で継続する。タイムアウトは当該Figureの説明文を省略し、識別子付きの警告を記録する。
    - 使用モデル名をメタデータに記録する。説明文は自動生成ラベル付きの別ブロックにする。
    - httpx 未導入時は `MissingOptionalDependencyError`(`pip install "doc2md[vision]"` を案内)とする。
    - _Requirements: 1.5, 1.6, 1.9, 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7, 10.8, 10.9, 10.10, 10.11_

  - [ ]* 11.2 Property 42 のプロパティテストを書く
    - **Property 42: Visionタイムアウト値の妥当性判定は範囲ルールと一致する**
    - **Validates: Requirements 10.9, 10.11**

  - [ ]* 11.3 Property 40 のプロパティテストを書く
    - **Property 40: Vision_Describerの呼び出し回数はFigure数と一致する**
    - **Validates: Requirements 10.2**

  - [ ]* 11.4 Property 41 のプロパティテストを書く
    - **Property 41: Vision説明文には常に自動生成ラベルが付与される**
    - **Validates: Requirements 10.3, 10.4**

  - [ ]* 11.5 Property 43 のプロパティテストを書く
    - **Property 43: Visionタイムアウト発生時は説明文が省略され警告が記録される**
    - **Validates: Requirements 10.10**

- [x] 12. 文字の忠実性検証
  - [x] 12.1 IndependentTextExtractor を実装する
    - `fidelity/independent_extractor.py` に、パーサ出力に依存しないテキスト抽出を実装する。
    - .docx は zipfile と ElementTree で `<w:t>` を走査する。
    - .xlsx は sharedStrings と各シートXMLの `<c>/<v>/<is><t>` を走査する(openpyxl は使わない)。
    - .pdf は pypdf の `extract_text()` を使う。
    - 位置(シート名またはページ番号)単位で保持し、文字列は変更しない。
    - _Requirements: 16.8, 16.11_

  - [x] 12.2 FidelityChecker を実装する
    - `fidelity/checker.py` に、`strip_converter_notation` で復元したテキストと独立抽出テキストを、位置単位で `difflib.SequenceMatcher` により比較する処理を実装する。結果は `missing`、`extra`、`mismatch` に分類して `FidelityResult` に格納する。
    - OCR_Text の位置は検証対象外とし、名称と範囲を `excluded_ranges` に記録する。
    - 差異が0件でも結果を常に返す。
    - 関連: 空白・改行・自動採番マーカーを無視する比較の正規化は、`.kiro/specs/doc2md-conversion-quality-fixes/tasks.md` の 3.5 を参照(要件16.8)。
    - strict 判定用に、差異が1件以上かつ `strict` なら失敗とみなす関数を提供する。
    - _Requirements: 16.8, 16.9, 16.10, 16.11, 16.19_

  - [ ]* 12.3 Property 73 のプロパティテストを書く
    - **Property 73: Fidelity_Checkは差異なしの入力に対して空の差異リストを返す**
    - **Validates: Requirements 16.8**

  - [ ]* 12.4 Property 74 のプロパティテストを書く
    - **Property 74: Fidelity_Checkは注入された欠落・余剰・差異を検出する**
    - **Validates: Requirements 16.9**

  - [ ]* 12.5 Property 75 のプロパティテストを書く
    - **Property 75: Strict_Modeの成否判定は検出差異件数と一致する**
    - **Validates: Requirements 16.10**

  - [ ]* 12.6 Property 76 のプロパティテストを書く
    - **Property 76: 検証対象外範囲はConversion_Reportに名称と範囲が1対1で記録される**
    - **Validates: Requirements 16.11**

- [x] 13. Chunker
  - [x] 13.1 Chunker を実装する
    - `chunk/chunker.py` に、見出し境界、段落境界、文末(`。` `.` `!` `?` の直後)、最大サイズ以下の位置、の優先順で分割する処理を実装する。サイズは文字数またはトークン数で指定する。
    - 最大サイズは1以上の整数のみ有効とし、不正値は `ChunkSizeInvalidError` で通知して出力を生成しない。
    - 表は行境界のみで分割し、分割後の各断片の先頭にヘッダー行と区切り行を複製する。
    - 画像参照、キャプション、Figure_Context は不可分の単位とし、最大サイズ超過時は警告して1つの Chunk に収める。
    - 各 Chunk の Front_Matter に、元ファイル名、通し番号(1始まり)、総数、位置情報を含める。
    - ファイル名は `{親名}-{0埋め通し番号}.md`(桁数は総数に合わせる)とする。
    - 画像参照パスは各 Chunk の位置から解決できる相対パスにする。
    - 書き込み失敗時は生成済み Chunk を削除してエラーを通知する。
    - 分割しない設定では1ファイルのまま出力する。出力は決定的にする。
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.10, 12.11, 12.12, 12.13, 12.14, 12.15, 12.16, 12.17_

  - [ ]* 13.2 Property 50 のプロパティテストを書く
    - **Property 50: Chunkサイズ指定の妥当性判定は整数ルールと一致する**
    - **Validates: Requirements 12.2, 12.3**

  - [ ]* 13.3 Property 51 のプロパティテストを書く
    - **Property 51: 分割境界は見出し→段落→文の優先順位ルールに従う**
    - **Validates: Requirements 12.4, 12.5, 12.6**

  - [ ]* 13.4 Property 52 のプロパティテストを書く
    - **Property 52: 表は行境界でのみ分割されヘッダー行が複製される**
    - **Validates: Requirements 12.7, 12.8**

  - [ ]* 13.5 Property 53 のプロパティテストを書く
    - **Property 53: 画像参照・キャプション・Figure_Contextの組は分割不可能な単位である**
    - **Validates: Requirements 12.9, 12.10**

  - [ ]* 13.6 Property 54 のプロパティテストを書く
    - **Property 54: 各ChunkのFront_Matterの通し番号と総数は一貫する**
    - **Validates: Requirements 12.11**

  - [ ]* 13.7 Property 55 のプロパティテストを書く
    - **Property 55: Front_Matterを除くChunk本文の連結は分割前の本文と一致する**
    - **Validates: Requirements 12.12**

  - [ ]* 13.8 Property 56 のプロパティテストを書く
    - **Property 56: Chunkファイル名の0埋め桁数は総Chunk数の桁数と一致する**
    - **Validates: Requirements 12.14**

  - [ ]* 13.9 Property 57 のプロパティテストを書く
    - **Property 57: Chunk内の画像参照パスはすべて解決可能である**
    - **Validates: Requirements 12.16**

  - [ ]* 13.10 Property 58 のプロパティテストを書く
    - **Property 58: Chunk書き込み失敗時に生成済みChunkはすべて削除される**
    - **Validates: Requirements 12.17**

- [x] 14. レポート、ファイル走査、出力、オーケストレータ
  - [x] 14.1 ConversionReportBuilder を実装する
    - `report.py` に `ConversionReport` と `to_json`(`ensure_ascii=False`、UTF-8)を実装する。
    - ファイルごとに、成否、警告と内容、エラーと内容、処理ページ数またはシート数、Figure数、Figure の幅と高さ、Fidelity 結果、除外記録(`ExclusionRecord`)、Grid_Sheet 判定記録、OCR の信頼度、検証対象外範囲を保持する。
    - 警告にはシート名またはページ番号を対応付ける。
    - 書き込み失敗時は原因を stderr に出力し、非ゼロ終了にするための例外を送出する。
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.9, 16.9, 16.11, 16.12, 16.14, 16.15, 5.5, 8.14_

  - [ ]* 14.2 Property 61 のプロパティテストを書く
    - **Property 61: Conversion_Reportは必須項目を常に含む**
    - **Validates: Requirements 14.1, 14.2, 14.5**

  - [ ]* 14.3 Property 62 のプロパティテストを書く
    - **Property 62: 警告のシート名・ページ番号の対応付けが正しい**
    - **Validates: Requirements 14.3, 14.4**

  - [ ]* 14.4 Property 77 のプロパティテストを書く
    - **Property 77: 除外処理は種別ごとにConversion_Reportへ文字列と位置が記録される**
    - **Validates: Requirements 4.2, 6.9, 16.12**

  - [x] 14.5 FileWalker を実装する
    - `file_walker.py` に `collect_source_documents(input_path, recursive)` を実装する。
    - 単一ファイル、ディレクトリ直下、再帰に対応する。
    - 対象外拡張子はスキップ対象として返し、警告化する。
    - 存在しないパスは `FileNotFoundError` とする。
    - _Requirements: 2.1, 2.2, 2.3, 2.8, 2.9, 2.10_

  - [ ]* 14.6 Property 2 のプロパティテストを書く
    - **Property 2: FileWalkerの収集結果は再帰フラグと一致する**
    - **Validates: Requirements 2.2, 2.3, 2.9, 2.10**

  - [x] 14.7 OutputWriter を実装する
    - `output_writer.py` に次を実装する。
    - ファイル名規則(ベース名 + `.md`)
    - 入力ディレクトリからの相対パス構造の再現
    - UTF-8(BOMなし)での書き込み
    - 一時ディレクトリに書いてから置換するアトミックな出力(失敗時は不完全な出力を残さない)
    - `overwrite` の判定(既存かつ未指定ならスキップして警告)
    - 出力先ディレクトリの作成(失敗時は開始前にエラー)
    - Assets_Directory への画像書き込み
    - _Requirements: 2.4, 2.5, 2.6, 2.7, 11.1, 11.2, 11.3, 11.10, 11.13, 11.14, 11.15, 15.7_

  - [ ]* 14.8 Property 44 のプロパティテストを書く
    - **Property 44: Markdownファイル名はベース名変換規則と一致する**
    - **Validates: Requirements 11.2**

  - [ ]* 14.9 Property 45 のプロパティテストを書く
    - **Property 45: 同名ファイルの出力パスは入力ディレクトリ構造の再現により一意となる**
    - **Validates: Requirements 11.3**

  - [ ]* 14.10 Property 49 のプロパティテストを書く
    - **Property 49: 書き込み失敗時に不完全なDocument_Outputは残存しない**
    - **Validates: Requirements 11.15, 15.7**

  - [x] 14.11 ConversionOrchestrator を実装する
    - `orchestrator.py` に、拡張子ごとのパイプラインを実装する。流れは、パーサ、図パイプライン、(有効時)Vision、レンダリング、FidelityChecker、(strict 時の判定)、書き込み、(指定時)Chunker とする。
    - Fidelity はレンダリング後、書き込み前に実行し、`strict` で差異があれば失敗として何も書き込まない。
    - `ProcessPoolExecutor(max_workers=jobs)` で並列化し、各ファイルに `per_file_timeout_sec` を適用する。タイムアウト時は失敗として記録し、不完全な出力を削除する。
    - すべての例外を `FileResult(status="failed")` に変換し、残りのファイルを継続する。例外の種類、メッセージ、対象ファイルを記録する。
    - 進捗(処理中のファイル名と処理済み件数/全体件数)を通知し、成功・警告・失敗件数を集計する。
    - 変換中にモデルダウンローダを呼ばないよう、`forbid_network_during_convert` を有効化する。
    - 同一入力・同一Configで、変換日時を除いてバイト同一かつ同一の Fidelity 結果を出力する。
    - _Requirements: 2.11, 2.12, 2.15, 14.7, 14.8, 15.1, 15.4, 15.6, 15.7, 16.8, 16.9, 16.10, 16.19, 1.18_

  - [ ]* 14.12 Property 3 のプロパティテストを書く
    - **Property 3: 1件の失敗は他件の処理と出力に影響しない**
    - **Validates: Requirements 2.11, 14.8, 15.6**

  - [ ]* 14.13 Property 4 のプロパティテストを書く
    - **Property 4: 終了コードは失敗件数の有無と一致する**
    - **Validates: Requirements 2.13, 2.14, 15.8**

  - [ ]* 14.14 Property 81 のプロパティテストを書く
    - **Property 81: 変換結果とFidelity_Check結果はともに決定的である**
    - **Validates: Requirements 16.19**

- [x] 15. CLI(convert、doctor、setup-ocr)
  - [x] 15.1 convert コマンドと CLI エントリポイントを実装する
    - `cli/__init__.py` と `cli/main.py` に、`main(argv) -> int` を実装する。サブコマンドは `convert`(省略時の既定)、`doctor`、`setup-ocr` とする。
    - `convert` のオプションは設計書に従う(`--output-dir`、`--recursive`、`--include-hidden-sheets`、`--grid-sheet-mode`、`--image-format`、`--ocr/--no-ocr`、`--ocr-engine`、`--ocr-lang`、`--vision`、`--vision-endpoint`、`--vision-model`、`--vision-timeout`、`--chunk-size`、`--chunk-unit`、`--overwrite`、`--jobs`、`--timeout`、`--config`、`--verbose`、`--version`、`--strict`、`--fidelity-confidence-threshold`、`--exclude-headers-footers`)。
    - ヘルプは全オプションの名前、説明、既定値を日本語で表示する。
    - 要求機能(OCR、Vision)の依存が不足する場合は、変換前に日本語メッセージ(不足名と導入コマンド1つ)を stderr に出力し、終了コード1で終了する。
    - 不正なオプション、設定ファイル、並列数は、終了コード1またはエラーで開始前に終了する。
    - 完了時に成功・警告・失敗件数を stdout に表示し、失敗が1件以上なら非ゼロで終了する。
    - Conversion_Report を出力し、失敗時は非ゼロで終了する。`--verbose` では詳細を stderr に表示する。
    - OCR言語の不正は非ゼロ終了にする。
    - _Requirements: 1.2, 1.9, 2.1, 2.12, 2.13, 2.14, 7.6, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 14.6, 14.7, 14.9, 14.10, 15.2, 15.8_

  - [x] 15.2 doctor サブコマンドを実装する
    - `cli/doctor.py` に `run_doctor` を実装する。確認項目は、Python バージョン(3.10以上)、OCR のオプション依存、OCR モデルの有無(ネットワーク不使用)、視覚モデルのエンドポイント接続(`LoopbackGuard` 経由)とする。
    - 各項目の状態(利用可能/不足)を日本語で stdout に表示する。
    - 不足項目には導入コマンドを表示し、不足が1件以上なら非ゼロ、0件なら終了コード0とする。
    - 視覚モデル環境が未導入なら、導入手順と「任意機能で既定無効」である旨を表示する。
    - _Requirements: 1.19, 1.20, 1.21, 1.22_

  - [x] 15.3 setup-ocr サブコマンドを実装する
    - `cli/setup_ocr.py` に `run_setup_ocr(config, downloader)` を実装する。モデルを取得してローカルキャッシュに保存し、成功または失敗を日本語で表示する(失敗時は終了コード1)。
    - ネットワークに接続する唯一の経路とし、`convert` からは呼ばれない。
    - _Requirements: 1.15, 1.16, 1.17, 1.18_

  - [ ]* 15.4 Property 64 のプロパティテストを書く
    - **Property 64: オプション依存未導入時のエラーメッセージは常に不足パッケージ名と導入コマンドを含む**
    - **Validates: Requirements 1.9**

  - [ ]* 15.5 Property 67 のプロパティテストを書く
    - **Property 67: convert実行コンテキストではモデルダウンローダが呼び出されない**
    - **Validates: Requirements 1.18**

  - [ ]* 15.6 Property 68 のプロパティテストを書く
    - **Property 68: Doctorの各確認項目は状態と表示内容が一貫する**
    - **Validates: Requirements 1.19, 1.22**

  - [ ]* 15.7 Property 69 のプロパティテストを書く
    - **Property 69: Doctorの終了コードは不足項目数の有無と一致する**
    - **Validates: Requirements 1.20, 1.21**

  - [ ]* 15.8 Property 63 のプロパティテストを書く
    - **Property 63: 並列実行数の妥当性判定は1〜32の範囲ルールと一致する**
    - **Validates: Requirements 15.2**

  - [ ]* 15.9 統合テストを書く
    - テスト内で生成した小さな .docx、.xlsx、.pdf を `main()` で変換するエンドツーエンドのテストを書く。出力構造(Markdown、assets/、レポート JSON)と Fidelity 差異ゼロを確認する。
    - `--strict` でパーサ出力を意図的に欠落させるテストダブルを使い、変換が失敗し Document_Output が残らず、終了コードが非ゼロになることを確認する。
    - 破損ファイルを混在させても残りが変換されること、`--help`、`--version`、`doctor` の終了コードを確認する。
    - 変換中にループバック以外のソケット接続が発生しないことを検証する。
    - 日本語OCRの精度は自動保証の対象外とし、手動検証用のサンプルと手順を `tests/integration/README.md` に記載する。
    - _Requirements: 1.2, 1.4, 2.11, 13.7, 13.8, 14.8, 16.8, 16.10_

- [x] 16. 最終チェックポイント
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- `*` 付きのサブタスクは任意(テスト関連)で、MVP を優先する場合はスキップできる。
- 各タスクは要件番号を参照しており、追跡できる。
- プロパティテストは設計書の Correctness Properties(Property 1〜84)をそれぞれ独立したサブタスクとして割り当てている。
- 単体テストと統合テストは、具体例、境界値、外部ライブラリとの境界を担当する。
- 図の保存と切り出しの実処理は `figures/pipeline.py`(10.3)に集約し、パーサは `FigureRef` の収集のみを行う。
- OCR統合(9.2)は 7.2 で作成した `pdf_parser.py` を拡張する。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.5", "2.1", "2.3"] },
    { "id": 2, "tasks": ["1.3", "1.4", "1.6", "2.2", "2.4", "2.5", "2.6", "3.1", "5.1", "6.1", "6.2", "7.1", "9.1", "12.1", "14.1", "14.5"] },
    { "id": 3, "tasks": ["3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9", "3.10", "3.11", "3.12", "3.13", "5.2", "6.3", "7.2", "9.3", "9.4", "10.1", "10.2", "11.1", "12.2", "13.1", "14.2", "14.3", "14.4", "14.6", "14.7", "15.2", "15.3"] },
    { "id": 4, "tasks": ["6.4", "6.5", "6.6", "6.7", "6.8", "6.9", "6.10", "6.11", "6.12", "6.13", "6.14", "6.15", "6.16", "7.3", "7.4", "7.5", "7.6", "7.7", "7.8", "7.9", "9.2", "10.3", "11.2", "11.3", "11.4", "11.5", "12.3", "12.4", "12.5", "12.6", "13.2", "13.3", "13.4", "13.5", "13.6", "13.7", "13.8", "13.9", "13.10", "14.8", "14.9", "14.10"] },
    { "id": 5, "tasks": ["9.5", "9.6", "9.7", "9.8", "9.9", "10.4", "10.5", "10.6", "10.7", "10.8", "10.9", "10.10", "10.11", "14.11"] },
    { "id": 6, "tasks": ["14.12", "14.13", "14.14", "15.1"] },
    { "id": 7, "tasks": ["15.4", "15.5", "15.6", "15.7", "15.8", "15.9"] }
  ]
}
```
