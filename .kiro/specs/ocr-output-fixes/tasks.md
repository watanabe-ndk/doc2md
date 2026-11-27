# Implementation Plan

- [x] 1. バグ条件の探索テストを書く
  - **Property 1: Bug Condition** - OCR ページ画像の可視リンクと日本語の空白除去
  - **重要**: 修正を実装する前に、このプロパティベーステストを書く
  - **重要**: このテストは修正前のコードで必ず失敗する。失敗は不具合の存在を示す
  - **テストまたはコードを修正して通そうとしてはならない**
  - **目的**: 不具合を示す反例を出し、設計書の原因仮説(`_render_ocr` が画像構文を出力しない、`hook` が空白を正規化しない)を確認する
  - **絞り込み方針**: 決定的な不具合は、失敗する具体的な入力に絞る。OCR エンジンは、`tests/test_pdf_ocr_integration.py` の `_Engine` と同様の偽のエンジンにする(Tesseract と RapidOCR の実体は使わない)。PDF は、`tests/test_pdf_duplicate_image_exploration.py` の `_pdf_images` と同じ作り方で、テスト内で生成する。スキャンページにするため、本文を持たない(テキストレイヤのない)1ページの PDF にする
  - テストは `tests/test_ocr_output_fixes_exploration.py` に置く。`PdfParser(scanned_page_hook=integ.hook).parse(path)`、`integ.finalize(model)`、`render` を通した Markdown を調べる。設計書の `isBugCondition` と期待挙動を表明する。以下を含める
    - 可視の画像リンク: OCR 成功のページの Markdown で、`<!-- ocr-text: ... -->` の直前の行が `![page 1](assets/<文書名>/p001-scan.png)` であること。画像リンクが1つだけで、コメントの JSON の `source_page_image` が変わっていないこと
    - 日本語の文字の間の空白: 偽のエンジンが「な ぜ AI の 仕組 み を」を返すとき、本文が「なぜAIの仕組みを」になること。信頼度が閾値未満の行を含め、`ocr-low-confidence` のコメントの `text` が本文と同じ文字列であること
    - 例: 「セク ショ ン 2 : Al を 理解 する」が「セクション2 : Alを理解する」、「使え る 二 使い こなす」が「使える二使いこなす」になること
    - 信頼度の値が、入力の `OcrLine.confidence` と同じであること
    - チャンク出力: チャンク分割(`tests/test_chunker.py` と同じ呼び方)で、OCR_Text を含むチャンクに画像リンクがあること
    - エンジンに依存しないこと: 同じ偽のエンジンの出力が、エンジンの名前に関係なく、同じ画像リンクと正規化を受けること
    - 低信頼度行の除外(不具合3): 偽のエンジンが、信頼度 0.3(ゴミの文字列、連続2行)、0.6、0.9 の行を返すとき、次を表明する。(a) 0.3 の行の文字列が、本文にも `ocr-low-confidence` のコメントにも、Markdown のどこにもない。(b) その位置に `<!-- ocr-excluded: {"page": 1, "lines": 2, "reason": "low_confidence", "threshold": 0.5} -->` が1つだけあり、直後の行が `(図内の文字は判読できないため省略しました。ページ画像を参照してください)` である。(c) 0.6 の行が本文に残り、`ocr-low-confidence` のマーカーを持つ。(d) 0.9 の行が本文に残り、マーカーを持たない。(e) 変換レポート(`OcrReportRecord`)に、除外行と信頼度が残り、除外としてマークされ、ページごとの除外の警告が1件ある。(f) 順序が元のままである
    - 全行が除外されるページ: すべての行が 0.3 のとき、画像リンク、`ocr-text` コメント、`ocr-excluded` コメント、注記、`ocr-text-end` が出る(画像リンクは残る)
    - 空白の正規化の後に適用すること: 「な ぜ AI の 仕組 み を」(信頼度 0.9)が正規化され、除外対象の行は、正規化後の文字列でも本文にないこと
    - 閾値の設定: `Config().ocr_exclude_threshold` が 0.50 であること。設定ファイル(YAML、TOML)の `ocr_exclude_threshold` と CLI の `--ocr-exclude-threshold` で変えられ、優先順位が CLI > 設定ファイル > 既定であること。-0.01、1.01、NaN、bool、文字列が `fidelity_confidence_threshold` と同じ種類のエラー(`ConfigValidationError`)になること(`tests/test_config.py` の同様のテストの作りに合わせる)
    - チャンク出力: 除外のコメントと注記が、OCR_Text のチャンクにあること
  - 修正前のコードでテストを実行する
  - **期待される結果**: テストが失敗する(不具合の存在を示す正しい結果)
  - 反例を記録する。例: 「Markdown に `![page 1](...)` の行がない」「本文と `ocr-low-confidence` に『な ぜ AI の 仕組 み を』の空白が残る」「信頼度 0.3 の行が本文に出て、`ocr-excluded` コメントがない」「`Config` に `ocr_exclude_threshold` がない」
  - テストを書き、実行し、失敗を記録できたらタスクを完了とする
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

- [x] 2. 保存のプロパティテストを書く(修正の実装前)
  - **Property 2: Preservation** - バグ条件に当てはまらない入力の出力
  - **重要**: 観察優先の手順に従う
  - 修正前のコードで、`isBugCondition` が偽の入力の出力を観察して記録する
    - OCR できなかったページ(OCR 未導入、モデル未取得、ページ単位の失敗、`--no-ocr`)の出力: `![page N-001](assets/<文書名>/pNNN-scan.png)`、`<!-- figure-id: "pNNN-scan" -->`、警告。画像リンクが2回出ないこと
    - テキストレイヤのある PDF のページの出力(画像リンクも空白の正規化もない)
    - ASCII のみの OCR 行(「Operation Only」「(Optimization & Troubleshooting)」)と、行頭・行末の空白、日本語と ASCII の記号の間の空白が、そのまま出力されること
    - 複数行の OCR_Text で、行の数と順序が変わらないこと
    - 信頼度の値、`below_threshold`、低信頼度の警告の件数、`ocr-text` コメントの JSON、`ocr-text-end`、Front_Matter、`ocr_used`、OCR 言語、OCR ページの Fidelity_Check からの除外
    - 同じ入力を2回変換した出力が、変換日時を除いて同一
    - 除外に関わらない出力(修正前のコードにはまだ除外がないので、全行が保持される): 信頼度 0.5 以上のすべての行の列(0.5 以上 0.8 未満の行は `ocr-low-confidence` のマーカーと警告あり、0.8 以上の行はマーカーなし)の本文、マーカー、警告の件数、レポートの記録。`fidelity_confidence_threshold` の既定値 0.80、検証、`--fidelity-confidence-threshold` の動作
  - 観察した出力を表明するプロパティベーステストを `tests/test_ocr_output_fixes_preservation.py` に書く
    - 性質: OCR できなかったページの出力が、修正前の観察結果と一致し、`![page N](` で始まる画像リンクを含まない(要件3.1、3.2)
    - 性質: テキストレイヤのある PDF の出力が変わらない(要件3.3)
    - 性質: 任意の ASCII 文字列(空白を含む)の OCR 行が、そのまま出力される(要件3.5)
    - 性質: 空白を含まない行、または取り除く対象でない空白だけを持つ行(行頭・行末、日本語と ASCII の記号の間)が、そのまま出力される(要件3.6)
    - 性質: 任意の行の列で、行の数、順序、信頼度、`below_threshold` が変わらない(要件3.7、3.8)
    - 性質: メタデータ、Front_Matter、Fidelity_Check の除外が変わらない(要件3.9、3.10)
    - 性質: 同じ入力の2回の変換が、変換日時を除いて同一(要件3.11)
    - 性質(閾値 0): `PdfOcrIntegration` に `exclude_threshold=0` を渡す(修正前のコードには引数がないため、テストは引数の有無を `inspect.signature` で判定し、ない場合は引数なしで呼ぶ。「修正前の動作 = 閾値 0 の動作」を基準にする)と、任意の信頼度(0〜1)の行の列で、すべての行が本文に元の順序で残り、`ocr-excluded` コメントも省略の注記も、除外の警告もない。基準は、修正前の出力(画像リンクの有無と空白の正規化を除く)に等しいこと(要件3.12)
    - 性質(全行が閾値以上): 全行の信頼度が 0.50 以上のページの出力が、不具合1と2だけを直した出力(閾値 0 の出力)と同一(要件3.13)
    - 性質(0.50 以上の行): 0.50 以上 0.80 未満の行は `ocr-low-confidence` のマーカーと警告(件数)を持ち、0.80 以上の行はマーカーを持たず、順序が変わらない(要件3.8、3.14)
    - 性質(既存の閾値): `fidelity_confidence_threshold` の既定値、検証、`--fidelity-confidence-threshold` の動作が変わらない(要件3.15)
    - テキストレイヤの PDF では、除外が適用されない(要件3.16)
  - Word と Excel は、既存のテスト(`tests/test_docx_parser.py`、`tests/test_xlsx_parser.py`)が引き続き成功することで確認する(要件3.4)
  - hypothesis の `settings`(`max_examples`、`deadline`)は既存の `tests/` に合わせる
  - 修正前のコードでテストを実行する
  - **期待される結果**: テストが成功する(保存すべき基準の挙動を確認できる)
  - テストを書き、実行し、修正前のコードで成功したらタスクを完了とする
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12, 3.13, 3.14, 3.15, 3.16_

- [x] 3. OCR 出力の不具合(ページ画像の可視リンク、日本語の空白、低信頼度行の除外)の修正

  - [x] 3.1 修正を実装する
    - `src/doc2md/ocr/text_normalize.py` を新規に作り、純粋関数 `normalize_ocr_line(text: str) -> str` を実装する。改行を除く空白の連続のうち、前後の文字が (日本語, 日本語)、(日本語, ASCII 英数字)、(ASCII 英数字, 日本語) のものだけを取り除く。日本語の文字は、ひらがな、カタカナ(`ー`、`・` を含む)、半角カタカナ、CJK 漢字(拡張・互換を含む)、々、CJK の記号と句読点(全角空白 U+3000 を除く)、全角形とする。ASCII の英数字は `A-Za-z0-9` とする。空白以外の文字は変えない。冪等にする
    - `src/doc2md/ocr/pdf_integration.py` の `PdfOcrIntegration.hook` で、`engine.recognize` の直後、`CharConfidence` を作る前に、各行を `OcrLine(normalize_ocr_line(line.text), line.confidence)` に置き換える。信頼度の値は変えない。`CharConfidence.text_excerpt`、`OcrTextBlock.text`、低信頼度の警告は、正規化後の結果から作る。すべての OCR エンジンに適用する
    - `src/doc2md/render/markdown_renderer.py` の `_render_ocr` で、戻り値の先頭に `![page {N}]({_url(source_page_image_relative_path)})` の1行を、`ocr-text` コメントの直前に空行を挟まずに追加する。コメントの JSON と、以降の行は変えない。図 ID のメタデータは付けない
    - `TesseractOcrEngine.recognize`、`_fallback`、`_save_page_image`、`finalize`、チャンク分割のコード、モデル(`OcrTextBlock`)は変更しない
    - `normalize_ocr_line` の単体テストを `tests/test_ocr_text_normalize.py` に書く(各規則、文字種の境界、ASCII 同士、ASCII の記号との隣接、行頭・行末、全角空白とタブ、空文字列、冪等性)
    - `tests/test_markdown_renderer.py` に、`_render_ocr` が画像リンクをコメントの直前に1行出力し、パスの空白と括弧をエスケープする検査を追加する
    - `README.md` を更新する。「Tesseract で困ったとき」の表の「日本語の単語の間に空白が入る」の行(現在の対処は「現時点では既知の制約です」)を、日本語の文字の間と、日本語と ASCII の英数字の間の空白を自動で取り除くこと、ASCII の語の間の空白は残ることを説明する内容に更新する。「既知の制約」または OCR の説明に、OCR ページの画像リンク(`![page N](...)`)が出ること、グラフや図の領域だけの切り出しはしないことを追記する
    - `.kiro/specs/document-to-markdown-converter/` を更新する。`requirements.md` の 16.16 に、参照が Markdown の画像リンクとして出力され、プレビューで表示できることを追記する。`design.md` の `OcrTextBlock` と OCR の節に、画像リンクの出力と、OCR 行の空白の正規化(`normalize_ocr_line`、適用の場所と規則)を追記する。`tasks.md` の OCR の項目(9.2 など)の注記に、本仕様 `ocr-output-fixes` への参照を追記する
    - _Bug_Condition: isBugCondition(input) from design_
    - _Expected_Behavior: Property 1 (expectedBehavior) from design_
    - _Preservation: Preservation Requirements from design_
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11_

  - [x] 3.2 低信頼度行の除外の設定項目を実装する(不具合3: 設定と CLI)
    - `src/doc2md/config.py` の `Config` に `ocr_exclude_threshold: float = 0.50` を加える。`fidelity_confidence_threshold` と同じ検証(数値、bool 不可、0 以上 1 以下、NaN 不可。エラー文は同じ形式)、設定ファイルの許可キー、`to_file_dict` の出力を加える
    - `src/doc2md/cli/main.py` に `--ocr-exclude-threshold`(`metavar="値"`、`type=_float`、`default=None`、日本語のヘルプ)を、`--fidelity-confidence-threshold` の隣に加える。CLI の値が設定ファイルと既定値より優先されるよう、`ConfigLoader` の CLI 上書きに加える
    - `tests/test_config.py` の既存の `fidelity_confidence_threshold` のテストに倣って、`ocr_exclude_threshold` の既定値、範囲、設定ファイルの往復、優先順位のテストを加える。CLI のヘルプのテストが既存にあれば、新しいオプションを含める
    - `PdfOcrIntegration`、レンダラー、モデルはこのタスクでは変更しない(3.3 で行う)
    - _Bug_Condition: isBugCondition(input) where input.excludeThreshold > 0 from design_
    - _Preservation: `fidelity_confidence_threshold` と `--fidelity-confidence-threshold` の動作が変わらない_
    - _Requirements: 2.11, 3.15_

  - [x] 3.3 低信頼度行の除外を実装する(不具合3: モデル、`hook`、レンダラー、レポート)
    - `src/doc2md/model.py` に、既定値つきで、`CharConfidence.excluded: bool = False`、`OcrExcludedRun`(`before_line_index: int`、`line_count: int`)、`OcrTextBlock.excluded_runs: list[OcrExcludedRun]`、`OcrTextBlock.exclude_threshold: float | None` を加える。既存の呼び出しが変わらないようにする
    - `src/doc2md/ocr/pdf_integration.py`: `DEFAULT_OCR_EXCLUDE_THRESHOLD = 0.50` と、`__init__` の `exclude_threshold: float | None = None`(未指定なら `getattr(config, "ocr_exclude_threshold", 0.50)`)を加える。`hook` で、タスク3.1 の空白の正規化の後に、`excluded = line.confidence < self.exclude_threshold` を決める。`CharConfidence` を全行について作り(`excluded` を設定、`below_threshold` の計算は変えない)、本文に残る行だけを連結して `OcrTextBlock.text` にし、連続する除外行から `excluded_runs` を作る。既存の低信頼度の警告の件数は、除外されない行の `below_threshold` だけを数える。除外行が1件以上ある場合、ページごとに1件の警告(「ページ N のOCR結果に信頼度が閾値 0.50 未満の行が K 件あり、本文から除外しました」。`label` は `page N`)を出す。`OcrReportRecord.confidences` には、除外行を含む全行を入れる。`result.lines` が空のときの既存の警告は、そのままにする
    - `src/doc2md/render/markdown_renderer.py` の `_render_ocr`: `excluded` の行の `ocr-low-confidence` コメントを出さない。`excluded_runs` の位置に、`_comment("ocr-excluded", {"page": N, "lines": K, "reason": "low_confidence", "threshold": T})` と省略の注記(定数 `(図内の文字は判読できないため省略しました。ページ画像を参照してください)`)の2行を差し込む。`excluded_runs` が空のときの出力は、これまでと同一にする。画像リンク(タスク3.1)は、全行を除外しても出力する
    - `src/doc2md/report.py`: OCR の記録の各行に `excluded` を加える。既存のキーは変えない
    - 本文の行(`OcrTextBlock.text`)を `\n` で分けて差し込む位置を決めるので、`excluded_runs` の位置の意味(本文に残る行の先頭からの位置)を、モジュールのコメントに1行で記す
    - 単体テスト: `tests/test_pdf_ocr_integration.py` と `tests/test_markdown_renderer.py` に、連続する除外行が1つのコメントにまとまること、離れた2つの連続が2つのコメントになること、行頭・行末の除外、全行の除外、閾値 0、境界(信頼度がちょうど閾値の行は残る)、除外行の文字列が `ocr-low-confidence` に出ないこと、警告の件数(除外されない `below_threshold` の行と、除外行が別)、レポートの記録を確認するテストを加える
    - `TesseractOcrEngine`、`RapidOCR` のコード、チャンク分割のコード、`_fallback` は変更しない
    - _Bug_Condition: isBugCondition(input) where input.excludeThreshold > 0 AND line.confidence < input.excludeThreshold from design_
    - _Expected_Behavior: Property 1 (expectedBehavior) from design_
    - _Preservation: Preservation Requirements from design_
    - _Requirements: 2.6, 2.7, 2.8, 2.9, 2.10, 3.8, 3.12, 3.13, 3.14, 3.16_

  - [x] 3.4 README と仕様書を更新する(不具合3 と AI ツール向けの案内。ドキュメントのみ、コードは変更しない)
    - `README.md`: 「主なオプション」の表に `--ocr-exclude-threshold`(既定 0.50、0 で無効)を加え、設定ファイルのキー `ocr_exclude_threshold` を説明する。「変換した Markdown を AI ツールに安全に読ませる」節を、「出力」の節の後、「既知の制約」の前に設ける。内容: (1) 目的(OCR 由来の Markdown は誤字やゴミを含みうる。Copilot は主にテキストだけを読み、リンクされた画像を開けない)。(2) `ocr-excluded` コメントと省略の注記の意味。(3) 利用者の**自分のプロジェクトのリポジトリ**に置く雛形(doc2md のリポジトリには置かない)を、Claude Code 用の `CLAUDE.md` と GitHub Copilot 用の `.github/copilot-instructions.md` として、同じ日本語の内容をコピーできるコードブロックで載せる。雛形の内容は、「`ocr_used: true` の Markdown は OCR 由来で、誤字を含む可能性がある」「図やグラフの内容は、各ページの `![page N](assets/...)` の画像で確認すること」「`ocr-excluded` の箇所は判読できない文字を省略している。内容を推測で補わず、ページ画像を確認すること」「画像を確認できない場合は、図の内容を推測で補わないこと」の4点。(4) Claude Code はパスを指定して画像ファイルを開けるが、VS Code の Copilot は一般に画像をチャットに添付する必要があるため、Markdown のテキスト自体が利用者を誤解させてはならない、という補足。「既知の制約」に、信頼度が 0.50 未満の行が本文から除外されること、除外の目印が `ocr-excluded` であることを追記する
    - `.kiro/specs/document-to-markdown-converter/requirements.md`: 要件 16.17 の後に、本仕様による追加であることを示す注記を書く。内容は、信頼度が `ocr_exclude_threshold`(0 以上 1 以下、既定 0.50)を下回る行は本文から除外し、連続する除外行を `ocr-excluded` コメントと省略の注記に置き換え、除外した行と信頼度を Conversion_Report に記録し、0.50 以上 0.80 未満の行は 16.17 のマーカーの扱いのままとする、というもの。16.17 の既存の文言は変えない
    - `.kiro/specs/document-to-markdown-converter/design.md`: `Config`(`fidelity_confidence_threshold` の箇所)、CLI オプションの一覧、`CharConfidence`、設定ファイルの例に、`ocr_exclude_threshold` と `--ocr-exclude-threshold` を追記する。`tasks.md` の OCR の項目の注記に、本仕様への参照を追記する(タスク3.1 の追記と重複しないようにする)
    - 実装(3.2、3.3)と文言(オプション名、既定値、コメントの形式、注記の文言)が一致することを確認する
    - _Requirements: 2.11, 2.12_

  - [x] 3.5 バグ条件の探索テストが成功することを確認する
    - **Property 1: Expected Behavior** - OCR ページ画像の可視リンク、日本語の空白除去、低信頼度行の除外
    - **重要**: タスク1と同じテストを再実行する。新しいテストを書かない
    - タスク1のテストは期待挙動を表明している。成功すれば期待挙動が満たされたことを示す
    - タスク1のテスト(`tests/test_ocr_output_fixes_exploration.py`)を実行する
    - **期待される結果**: テストが成功する(不具合が修正された)
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11_

  - [x] 3.6 保存のテストが引き続き成功することを確認する
    - **Property 2: Preservation** - バグ条件に当てはまらない入力の出力
    - **重要**: タスク2と同じテストを再実行する。新しいテストを書かない
    - タスク2のテスト(`tests/test_ocr_output_fixes_preservation.py`)を実行する
    - **期待される結果**: テストが成功する(回帰がない。閾値 0 と、全行が閾値以上のページで、出力が変わらない)
    - 修正後も全テストが成功することを確認する
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12, 3.13, 3.14, 3.15, 3.16_

- [x] 4. チェックポイント - すべてのテストが成功することを確認する
  - `pytest tests -q` で `tests/` 全体を実行し、すべて成功することを確認する
  - Tesseract と `jpn` データがある環境では、`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\セクション2` を `--ocr-engine tesseract` で再変換し、出力の `.md` で、OCR ページごとに `![page N](assets/<文書名>/pNNN-scan.png)` が `ocr-text` コメントの直前に1つあり、プレビューで画像が見えること、「な ぜ AI の 仕組 み を」のような空白が取り除かれ、「Operation Only」のような ASCII の語の間の空白が残ることを確認する。環境がない場合は、その旨をユーザーに報告する
  - 同じ環境で、`--overwrite` を付けて、`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\out\セクション2-tesseract` に再変換する(例: `doc2md convert C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\セクション2 --ocr-engine tesseract --output-dir C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\out\セクション2-tesseract --overwrite`。実際のオプションは `doc2md convert --help` で確認する)。出力の `.md` で、次を確認する
    - ゴミの行(「Se) | EE em SoD GREE Tc AE TT a |」「~ oes A Sittvs—att - BRO RE」「RAEMS」「+e IIb」)が、本文にも `ocr-low-confidence` のコメントにも残っていないこと。その位置に `ocr-excluded` コメントと、省略の注記があること
    - 空白を正規化した「【 注 意 点 】…」の形式の行(例: 「【注意点】…」)が、残っていること
    - 信頼度 0.50 以上 0.80 未満の行(例: 「今日 の 天気 は 。 _ 」」の系統の行で 0.50 以上のもの)は、これまでどおり `ocr-low-confidence` のマーカー付きで残ること。0.50 未満の行数(実測は 28 行)と、`ocr-excluded` コメントの `lines` の合計が一致すること
    - 変換レポート(`conversion_report.json`)に、除外行と信頼度が記録され、ページごとの除外の警告があること
    - `--ocr-exclude-threshold 0` で再変換した出力に、`ocr-excluded` が出ず、全行が本文にあること(確認後、通常の設定で再変換して出力を戻す)
  - `README.md` と `.kiro/specs/document-to-markdown-converter/` の更新内容が、実装と一致していることを確認する。README の雛形(`CLAUDE.md` と `.github/copilot-instructions.md`)が、利用者のプロジェクト向けであること(doc2md のリポジトリに、これらのファイルを追加していないこと)も確認する
  - 疑問があればユーザーに確認する

## Notes

- タスク 1 と 2 は修正前のコードで実行する。タスク 1 は失敗、タスク 2 は成功が正しい結果である。
- 修正前のコードで実行する前に、探索テストと保存テストを書き終えること。修正の実装(タスク3.1)より前に、テストを修正前のコードで実行し、結果を記録する。
- 探索テストは、偽の OCR エンジンと、テスト内で生成する本文のない PDF を使う。Tesseract と RapidOCR の実体は、自動テストで使わない。
- 空白の正規化は、`PdfOcrIntegration.hook` の1か所で、すべての OCR エンジンに適用する。エンジンの出力と信頼度の値は変えない。
- 画像リンクは `_render_ocr` で出力し、図 ID のメタデータは付けない。OCR できなかったページの `ImageRef` の出力は変えない。
- 低信頼度行の除外(不具合3)は、`hook` で、空白の正規化の後に1回だけ決める。除外行は `ocr-low-confidence` のコメントに出さず、変換レポートには残す。閾値 0 は除外を無効にする。設定は `fidelity_confidence_threshold` と同じ方法(`ocr_exclude_threshold`、`--ocr-exclude-threshold`)とする。
- 範囲外: スキャンページからグラフや図の領域だけを切り出すこと、OCR の誤認識の修正、ASCII の記号と日本語の間の空白の除去、信頼度 0.50 以上の行の除外。
- タスクは実行しない。実行は、タスク一覧から1つずつ開始する。
- 最終確認のコマンドは `pytest tests -q` とする。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"] },
    { "id": 1, "tasks": ["3.1", "3.2"] },
    { "id": 2, "tasks": ["3.3"] },
    { "id": 3, "tasks": ["3.4"] },
    { "id": 4, "tasks": ["3.5", "3.6"] },
    { "id": 5, "tasks": ["4"] }
  ]
}
```
