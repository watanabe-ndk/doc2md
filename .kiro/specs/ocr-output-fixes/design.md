# OCR 出力の不具合修正 バグ修正設計

## Overview

スキャンページの OCR 出力に、3つの不具合がある(不具合1と2は承認済み。不具合3は承認後に追加した)。以下の番号は、1と2が画像リンクと空白、3が低信頼度行の除外である。

1. OCR したページの画像への参照が HTML コメントの中にしかなく、Markdown のプレビューに画像が出ない。要件 16.16 は、OCR_Text の直前または直後に、ページ画像への相対パスによる参照を出力するよう定めている
2. Tesseract の出力で、日本語の文字の間に空白が入る。`TesseractOcrEngine.recognize` が、同じ行の単語を `" ".join(...)` で連結していることが原因である

修正方針は次のとおり。

- 不具合1は、`markdown_renderer._render_ocr` で、`ocr-text` コメントの直前に `![page N](<相対パス>)` の1行を出力する。モデル(`OcrTextBlock`)、パーサ、`PdfOcrIntegration.hook` の戻り値は変えない。図 ID のメタデータは付けない(理由は「画像リンクの方式の判断」に記す)
- 不具合2は、OCR の1行ごとのテキストを正規化する純粋関数 `normalize_ocr_line` を新しいモジュール `src/doc2md/ocr/text_normalize.py` に置き、`PdfOcrIntegration.hook` で、認識の直後、信頼度の記録を作る前に1回だけ適用する。エンジンの出力(`OcrLine.text`)は変えない。信頼度の値は変えない

3. 不具合3(承認後に追加)は、信頼度が `OCR_EXCLUDE_THRESHOLD`(既定 0.50)未満の行を本文から取り除く。変換した Markdown は、Claude Code や GitHub Copilot などの AI ツールが読む。Copilot は主にテキストだけを読み、リンクされた画像を開けないため、図の中を OCR したゴミの文字列が事実として扱われる。除外は `PdfOcrIntegration.hook` で、空白の正規化の直後に1回だけ決める。連続する除外行は、レンダラーが1つの `ocr-excluded` コメントと、目に見える短い日本語の注記に置き換える。除外した行と信頼度は、変換レポートに残す

OCR できなかったページ(`_fallback`)の出力は変えない。

## Glossary

- **Bug_Condition (C)**: OCR_Text を出力するスキャンページで、目に見える画像リンクがない、または1行のテキストに取り除くべき空白がある条件
- **Property (P)**: OCR_Text の直前に画像リンクが1つ出て、行のテキストから日本語に隣り合う空白が取り除かれ、信頼度が変わらないこと
- **Preservation**: バグ条件に当てはまらない入力(OCR できなかったページ、テキストレイヤの PDF、ASCII の語の間の空白など)の出力が、修正前と同一であること
- **OCR_Text / Scanned_Page / OCR_Confidence**: 要件定義書の用語集(`.kiro/specs/document-to-markdown-converter/requirements.md`)のとおり
- **OcrTextBlock**: `src/doc2md/model.py` のデータクラス。`page_number`、`language`、`text`、`char_confidences`、`source_page_image_relative_path` を持つ
- **_render_ocr**: `src/doc2md/render/markdown_renderer.py` の関数。`OcrTextBlock` を Markdown の行に変換する
- **PdfOcrIntegration.hook**: `src/doc2md/ocr/pdf_integration.py` のメソッド。スキャンページを OCR し、`OcrTextBlock` を返す。失敗時は `_fallback` で `ImageRef` を返す
- **TesseractOcrEngine.recognize**: `src/doc2md/ocr/engine.py` のメソッド。`image_to_data` の単語を、(block, paragraph, line) の組で行にまとめ、`" ".join` で連結する
- **OCR_EXCLUDE_THRESHOLD**: 設定 `ocr_exclude_threshold`(CLI は `--ocr-exclude-threshold`)。信頼度がこの値未満の OCR 行を本文から除外する。0 以上 1 以下、既定 0.50。0 は除外を無効にする
- **除外行**: 信頼度が `OCR_EXCLUDE_THRESHOLD` 未満の OCR 行(空白の正規化の後で判定する)
- **除外の連続(run)**: 本文の中で連続する除外行の最大の並び。1つの `ocr-excluded` コメントと注記に置き換える
- **省略の注記**: `(図内の文字は判読できないため省略しました。ページ画像を参照してください)`。`ocr-excluded` コメントの直後の1行
- **日本語の文字**: ひらがな(U+3040-309F)、カタカナ(U+30A0-30FF。長音符 `ー` U+30FC と中点 `・` U+30FB を含む)、半角カタカナ(U+FF66-FF9F)、CJK 統合漢字とその拡張・互換漢字(U+3400-4DBF、U+4E00-9FFF、U+F900-FAFF、U+20000-2FA1F)、々(U+3005)、CJK の記号と句読点(U+3001-303F。`、。「」『』【】〈〉` など。全角空白 U+3000 は含めない)、全角形(U+FF01-FF60、U+FFE0-FFE6。`（）：！？` など)
- **ASCII の英数字**: `A-Z`、`a-z`、`0-9`
- **空白の連続**: 改行(`\r`、`\n`)を除く空白文字(半角空白、タブ、全角空白 U+3000 など)の1文字以上の連続

## Bug Details

### Bug Condition

不具合1は、`_render_ocr` が `ocr-text` コメントの1行と、本文のテキストしか出力しないために起きる。ページ画像の相対パスは、コメントの JSON の `source_page_image` に入るだけで、Markdown の画像構文では出力されない。HTML コメントはプレビューで表示されないため、画像が見えない。この動作は、`OcrTextBlock` が出力されるすべてのページ(RapidOCR、Tesseract、チャンク出力を問わない)で同じである。

不具合2は、Tesseract が日本語を細かい単語に分けて返し、`TesseractOcrEngine.recognize` が `" ".join(w for w, _ in words)` で連結するために起きる。連結結果の `OcrLine.text` が、`PdfOcrIntegration.hook` で、そのまま `OcrTextBlock.text` と `CharConfidence.text_excerpt` になる。RapidOCR は行単位の文字列を返すため、通常は空白が入らない。

**Formal Specification:**
```
FUNCTION isBugCondition(input)
  INPUT: input of type OcrPageOutput
  OUTPUT: boolean

  RETURN ( input.ocrTextBlockEmitted
           AND NOT containsLine(input.markdown,
                                "![page " + input.page + "](" + input.pageImagePath + ")") )
         OR EXISTS line IN input.lines : hasRemovableSpace(line.text)
         OR EXISTS line IN input.lines :
              input.excludeThreshold > 0 AND line.confidence < input.excludeThreshold
END FUNCTION

FUNCTION hasRemovableSpace(text)
  RETURN EXISTS whitespace run w IN text (excluding line breaks) :
           ( isJapanese(charBefore(w)) AND isJapanese(charAfter(w)) )
        OR ( isJapanese(charBefore(w)) AND isAsciiAlnum(charAfter(w)) )
        OR ( isAsciiAlnum(charBefore(w)) AND isJapanese(charAfter(w)) )
END FUNCTION
```

### Examples

- **画像リンクがない(不具合1)**: `セクション2` の1ページ目を Tesseract で変換する。期待: `![page 1](assets/<文書名>/p001-scan.png)` の行が `<!-- ocr-text: {...} -->` の直前にある。実際: 画像リンクがない(コメントの JSON の中にだけパスがある)
- **日本語の文字の間の空白(不具合2)**: 「な ぜ AI の 仕組 み を」。期待: 「なぜAIの仕組みを」。実際: 空白が残る
- **漢字・カタカナの間(不具合2)**: 「セク ショ ン 2 : Al を 理解 する」。期待: 「セクション2 : Alを理解する」(「ン 2」の空白と「Al を」の空白が取り除かれる。「2 :」は ASCII 同士なので残る)。実際: 空白が残る
- **動詞の活用(不具合2)**: 「使え る 二 使い こなす」。期待: 「使える二使いこなす」。実際: 空白が残る
- **ASCII の語の間(保存)**: 「(Operation Only) (Optimization & Troubleshooting)」。期待: 変わらない。「Operation Only」と「Optimization & Troubleshooting」の空白は ASCII 同士のトークンの間にあるため、取り除かない
- **日本語と ASCII の記号(保存)**: 「を (Operation」の空白は、片側が ASCII の記号(`(`)なので、取り除かない
- **極端に低い信頼度の行(不具合3)**: 偽のエンジンが、信頼度 0.3、0.3、0.6、0.9 の4行(2行目までがゴミ)を返す。期待: 0.3 の2行は本文から消え、その位置に `<!-- ocr-excluded: {"page": 1, "lines": 2, "reason": "low_confidence", "threshold": 0.5} -->` と省略の注記が1組だけ出る。0.6 の行は残り、`ocr-low-confidence` マーカーが付く。0.9 の行は残り、マーカーは付かない。実際: 4行とも本文に出る
- **しきい値 0(保存)**: 同じ入力で `ocr_exclude_threshold` が 0 のとき、4行とも本文に残り、`ocr-excluded` は出ない
- **全行を除外(境界)**: すべての行が 0.50 未満のページは、画像リンク、`ocr-text` コメント、`ocr-excluded` コメント、注記、`ocr-text-end` だけになる
- **OCR できなかったページ(保存)**: `![page 3-001](assets/<文書名>/p003-scan.png)` と `<!-- figure-id: "p003-scan" -->` の既存出力が変わらない。画像リンクは2回出ない

### 画像リンクの方式の判断

- **出力する場所**: レンダラー(`_render_ocr`)で出力する。`PdfOcrIntegration.hook` から `[ImageRef, OcrTextBlock]` を返す方式は採らない。理由は次のとおり。`ImageRef` は `model.figures` の図として扱われる経路(`figures/pipeline.py`、`orchestrator.py` の視覚モデル連携)に入る可能性があり、ページ画像を図として2重に処理する危険がある。`OcrTextBlock` は、すでに `source_page_image_relative_path` を持つので、レンダラーだけで足りる
- **図 ID のメタデータ**: 付けない。`<!-- figure-id: ... -->` と `figure-position` は、`model.figures` に登録された図に対応するメタデータである。OCR ページの画像は図として登録されていない(`PdfOcrIntegration.assets` にだけある)。付けると、存在しない図の ID を出力することになる。要件 16.16 が求めるのは、相対パスによる参照だけである。最小の方式として、画像の1行だけを出力する
- **alt**: `page N`(`N` はページ番号)。フォールバックの画像の alt(`page N-001`)と区別でき、かつ、位置情報の記法(`page N`)と一致する
- **パス**: `_url`(空白と括弧のエスケープ)を通す。これは `_render_image` と同じである。文書名に空白や括弧があっても、リンクが壊れない
- **位置**: `ocr-text` コメントの直前の1行。空行を挟まない。理由は、チャンク分割(`chunk/chunker.py`)が、空行までを1つの段落として扱うためである。画像と OCR_Text が同じ段落に残り、チャンクの境界で画像と OCR_Text が離れにくい。CommonMark では、`<!--` で始まる HTML ブロックが段落を中断できるため、画像の直後にコメントが続いても、画像は描画される
- **コメントのメタデータ**: 変えない(`ocr-text` の JSON の内容、キーの順序、`source_page_image` を維持する)
- **チャンク出力**: チャンク分割はレンダリング後のテキストを処理する。画像行は `_IMAGE_RE` に一致する通常の行なので、チャンクのコードを変えずに、画像リンクが OCR_Text のチャンクに残る。相対パスは、すべてのチャンクで同じである(`chunker.py` の既存の方針)
- **2重出力の防止**: `OcrTextBlock` を出すのは OCR に成功したページだけで、`_fallback` は `ImageRef` だけを返す。2つの経路は同じページで同時に使われない。したがって、レンダラーの変更で画像が2回出ることはない

### 空白の除去規則の判断

- **日本語と日本語**: 常に取り除く。日本語の文章は、文字の間に空白を置かない
- **日本語と ASCII の英数字**: 取り除く。日本語の文章では「AIの仕組み」「2ページ」のように、ASCII の英数字と日本語の間に空白を置かないことが多い。OCR の単語の分割で入った空白は、誤りである確率が高い。欧文の語を含む文書(例: 「Windows 11 を使う」)では、「Windows 11を使う」になるが、ASCII 同士の「Windows 11」の空白は残る。OCR_Text は、文字の忠実性が保証されない出力であり(要件 16.14)、空白のずれは許容する
- **ASCII の英数字と ASCII の英数字(や記号)**: 取り除かない。「Operation Only」の空白は、語の区切りである
- **日本語と ASCII の記号**: 取り除かない(`(`、`&`、`:` など)。記号の前後の空白は、欧文の体裁(「A & B」)か、日本語文の体裁かを、文字だけでは判断できない。保守的に、残す
- **行の先頭と末尾**: 行頭と行末の空白は、隣が日本語でないため触れない。行どうしは結合しない(`OcrResult.text` は、行を `\n` で連結する)
- **空白の種類**: 改行を除く空白文字の連続(半角空白、タブ、全角空白 U+3000)。1つの連続を、すべて取り除く
- **適用するエンジン**: すべての OCR エンジン(RapidOCR を含む)に適用する。RapidOCR の出力に日本語の文字の間の空白があれば、同じ規則が当てはまり、無害である。エンジンごとの分岐を作らないため、実装が単純になる。偽のエンジン(テスト用)を使う試験も、同じ経路を通る
- **適用する場所**: `PdfOcrIntegration.hook` の、`engine.recognize` の直後、`CharConfidence` を作る前の1か所。`TesseractOcrEngine.recognize` は変えない(エンジンの責務は、認識結果をそのまま返すことである)。`OcrLine.confidence` は、そのまま使う
- **適用しない範囲**: テキストレイヤの PDF、Word、Excel は `hook` を通らない。本文の文字は変えない(`markdown_renderer.py` の「本文は変えない」の方針を維持する)

### 低信頼度行の除外の判断(不具合3)

- **目的**: Markdown を読む AI ツールが、図の中の OCR のゴミを事実として扱わないようにする。実測(`セクション2-tesseract`、本文 451 行)では、0.80 未満が 82 行、0.50 未満が 28 行で、0.50 未満はほぼすべてゴミだった。0.50 以上 0.70 未満は意味のある行とゴミの混在、0.70 以上 0.80 未満は誤字を含む意味のある行が多かった。そのため、既定値を 0.50 にし、0.50 以上は既存の `ocr-low-confidence` マーカーのままにする
- **判定の場所**: `PdfOcrIntegration.hook`。空白の正規化の直後に、`line.confidence < ocr_exclude_threshold` で行ごとに決める。閾値が 0 のときは、信頼度が 0 未満の行がないので、何も除外されない(特別な分岐は不要)。信頼度の値は変えない
- **設定**: 既存の `fidelity_confidence_threshold` と同じ方法にする。`Config`(`src/doc2md/config.py`)に `ocr_exclude_threshold: float = 0.50` を加え、`fidelity_confidence_threshold` と同じ検証(数値、bool 不可、0 以上 1 以下、NaN 不可)、設定ファイルのキー、`to_file_dict` の出力、優先順位(CLI > 設定ファイル > 既定)を使う。既存の閾値に CLI オプション `--fidelity-confidence-threshold` があるため(`src/doc2md/cli/main.py`)、`--ocr-exclude-threshold`(metavar「値」、`type=_float`、既定は `None`、ヘルプは日本語)を同じ形で加える。`PdfOcrIntegration.__init__` は、`threshold` 引数と同様に `exclude_threshold: float | None = None` を受け取り、未指定なら `getattr(config, "ocr_exclude_threshold", 0.50)` を使う(定数 `DEFAULT_OCR_EXCLUDE_THRESHOLD = 0.50`)。テスト用の偽の設定でも動く
- **除外行と 0.80 未満の判定の関係**: 除外行は、`ocr-low-confidence` マーカーを持たない(コメントに除外したゴミの文字が漏れるのを防ぐ)。既存の警告「信頼度が閾値 0.80 未満の行が N 件」の N は、本文に残る行(0.50 以上 0.80 未満)だけを数える。除外行は、別の警告で数える。`ocr_exclude_threshold` を `fidelity_confidence_threshold` より大きくした場合も、除外が優先する
- **モデルの変更(後方互換)**: `CharConfidence` に `excluded: bool = False` を加える。除外行は `excluded=True`、`below_threshold` は信頼度が `fidelity_confidence_threshold` 未満かどうかの値を変えずに持つ。`OcrTextBlock` には、除外の連続の位置を表す `excluded_runs: list[OcrExcludedRun] = []`(`OcrExcludedRun`: `before_line_index: int`(本文に残る行の先頭からの位置)、`line_count: int`)と、`exclude_threshold: float | None = None` を加える。新しいフィールドは既定値を持つので、既存のコードとテストの呼び出しは変わらない。`OcrTextBlock.text` は、本文に残る行だけを `\n` で連結した文字列とする
- **レンダラー**: `_render_ocr` が、`ocr-text` コメントの後に、`excluded=True` でない行の `ocr-low-confidence` コメントを出し、本文を行ごとに出力しながら、`excluded_runs` の位置に `<!-- ocr-excluded: {"page": N, "lines": K, "reason": "low_confidence", "threshold": T} -->` と省略の注記の2行を差し込む。コメントは既存の `_comment` を使い、キーの順序は page、lines、reason、threshold とする。`threshold` は `0.5` のように JSON の数値で出す。本文と `ocr-text-end` の位置は、`excluded_runs` が空のとき、これまでと完全に同じである
- **省略の注記を出す理由**: 出力する。HTML コメントは、プレビューや、テキストだけを読む AI の文脈で、見落とされやすい。短い日本語の1行があれば、内容が欠けているのではなく、省略したことが分かる。注記は固定の文言とし、行数や信頼度などの値を含めない(値はコメントにある)。注記は、`ocr-text` と `ocr-text-end` の間の本文の一部である
- **チャンク出力**: 除外の連続は、通常の本文の行(コメント1行と注記1行)なので、チャンク分割のコードは変えない
- **変換レポート**: `report.py` の OCR の記録(`text_excerpt`、`confidence`、`below_threshold`)に、`excluded` を加える。除外した行と信頼度は、これまでどおり記録する。警告は、ページごとに1件「ページ N のOCR結果に信頼度が閾値 0.50 未満の行が K 件あり、本文から除外しました」(日本語。K は除外行の合計)を、`label`(`page N`)付きで出す。K が 0 なら出さない
- **ページ画像のリンクとの関係**: 全行を除外しても、画像リンク(不具合1)と `ocr-text` コメントは出力する。`result.lines` が空のときの既存の警告「文字を認識できませんでした」は、除外とは別で、認識された行が 0 の場合だけ出す
- **範囲外**: 信頼度が 0.50 以上の行の除外、行の内容に基づくゴミ判定、利用者のプロジェクトへの `CLAUDE.md` の自動作成は行わない

### AI ツール向けの README の方針(ドキュメントのみ)

- `README.md` に、「変換した Markdown を AI ツールに安全に読ませる」節を設ける(「出力」の節の後、「既知の制約」の前)。コードは変更しない
- 節の内容: 目的(OCR 由来の Markdown は誤字やゴミを含みうる。Copilot は主にテキストだけを読み、リンクされた画像を開けない)、`ocr-excluded` コメントと省略の注記の意味、`ocr_exclude_threshold` と `--ocr-exclude-threshold` の説明(既定 0.50、0 で無効)
- 雛形は、利用者の**自分のプロジェクトのリポジトリ**に置くもので、doc2md のリポジトリには置かない。Claude Code 用は `CLAUDE.md`、GitHub Copilot 用は `.github/copilot-instructions.md`。同じ日本語の内容をコピーして使えるコードブロックで載せる
- 雛形の内容(日本語):
  - `ocr_used: true` の Markdown は OCR 由来で、誤字を含む可能性がある
  - 図やグラフの内容は、各ページの `![page N](assets/...)` の画像で確認する
  - `ocr-excluded` の箇所は、判読できない文字を省略している。内容を推測で補わず、ページ画像を確認する
  - 画像を確認できない場合は、図の内容を推測で補わない
- 補足: Claude Code は、パスを指定して画像ファイルを開ける。VS Code の Copilot は、一般に、画像をチャットに添付する必要がある。そのため、Markdown のテキスト自体が、利用者を誤解させてはならない(ゴミの除外と注記は、この理由による)

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- OCR できなかったページの出力(`![page N-001](...)`、`figure-id` が `pNNN-scan`、警告)は変わらない
- ページ画像の保存(`assets/<文書名>/pNNN-scan.png`、1ページ1回)は変わらない
- `ocr-text` コメントの JSON、`ocr-low-confidence` コメントの `confidence` の値と判定、`ocr-text-end` は変わらない
- テキストレイヤの PDF、Word、Excel の出力は変わらない
- Front_Matter、ページ区切り、OCR ページの Fidelity_Check の除外、`ocr_used`、OCR 言語の記録は変わらない
- ASCII のトークン同士の空白、行の区切り、行の順序は変わらない
- `ocr_exclude_threshold` が 0 のとき、または全行の信頼度が閾値以上のページは、不具合1と2だけを直した出力と同一である
- 0.50 以上 0.80 未満の行の `ocr-low-confidence` マーカー、0.80 以上の行の出力は変わらない
- `fidelity_confidence_threshold` と `--fidelity-confidence-threshold` の意味と検証は変わらない

**Scope:**
次の入力は、本修正の影響を受けない。
- OCR を実行しない/できないスキャンページ(`--no-ocr`、OCR 未導入、モデル未取得、ページ単位の失敗)
- テキストレイヤを持つ PDF のページ
- Word、Excel
- ASCII のみの OCR 行(空白は変わらない)

## Hypothesized Root Cause

コードの読解により、次の原因を確認した。探索テストで裏づける。

1. **画像参照がコメントにしかない(不具合1)**: `_render_ocr` は `_comment("ocr-text", {..., "source_page_image": ...})` の1行と本文だけを返す。Markdown の画像構文を出力するコードがない。`_render_image`(図用)を通らない `OcrTextBlock` は、図として扱われない
   - 影響: プレビューで画像が見えない。グラフやスライドの図が視覚的に失われる

2. **単語を空白で連結している(不具合2)**: `TesseractOcrEngine.recognize` は、`image_to_data` の単語(日本語では、数文字ごとの断片)を (block, paragraph, line) でまとめ、`" ".join(...)` で連結する。英語では単語の区切りに空白が必要だが、日本語では不要である
   - 影響: 日本語の文字の間に空白が入る

3. **空白の後処理がない**: `PdfOcrIntegration.hook` は `result.lines` の `text` をそのまま `CharConfidence.text_excerpt` と `OcrTextBlock.text` にする。正規化がないため、エンジンの空白が出力まで残る。信頼度は行の単語の平均値で、空白とは無関係である

5. **信頼度の下限がない(不具合3)**: `hook` は、信頼度が 0.80 未満かどうか(`below_threshold`)だけを判定し、行を本文から外す閾値を持たない。`_render_ocr` は `block.text` をそのまま出力し、0.80 未満の行にコメントを付けるだけである。コメントは、テキストだけを読む AI の判断材料にならない。さらに、`ocr-low-confidence` コメントは、ゴミの文字をもう一度出力する
   - 影響: 図の中のゴミが事実として扱われる。省略したことが読み手に伝わらない

4. **(棄却した仮説)RapidOCR も同じ問題を持つ**: RapidOCR は行ごとの文字列を返し、単語の連結をしない。空白の問題は Tesseract に固有である。ただし、正規化は全エンジンに適用する(上記の判断)

## Correctness Properties

Property 1: Bug Condition - OCR ページ画像の可視リンクと日本語の空白除去

_For any_ OCR page output where the bug condition holds (isBugCondition returns true), the fixed function SHALL output exactly one visible image link `![page N](<page image path>)` on the line immediately before the `ocr-text` comment, SHALL keep the `ocr-text` comment metadata unchanged, SHALL remove every whitespace run in each OCR line that has a Japanese character on both sides or a Japanese character and an ASCII letter or digit on its two sides, SHALL apply the same normalized text to the body and to the `ocr-low-confidence` comments, and SHALL keep every confidence value unchanged. Further, after the whitespace normalization, the fixed function SHALL remove every OCR line whose confidence is below `ocr_exclude_threshold` from the body and from all comments, SHALL replace each maximal run of consecutive excluded lines with exactly one `ocr-excluded` comment (page, lines, reason, threshold) followed by the visible omission note, SHALL record the excluded lines and their confidences in the conversion report with one warning per page, SHALL keep the lines at or above the threshold in the original order (with the `ocr-low-confidence` marker only when below the existing 0.80 threshold), and SHALL still output the page image link when every line of the page is excluded.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11, 2.12**

Property 2: Preservation - バグ条件に当てはまらない入力の出力

_For any_ input where the bug condition does NOT hold (isBugCondition returns false), the fixed function SHALL produce the same result as the original function, preserving the fallback page-image output for pages that could not be OCRed (with no second image link), text-layer PDF output, ASCII-only OCR lines and spaces between ASCII tokens, line separation, low-confidence markers and confidence records, front matter, chunk output, and Word and Excel output. In particular, with `ocr_exclude_threshold` = 0, or for pages whose lines are all at or above the threshold, the output SHALL equal the output with fixes 1 and 2 only, and the lines from the threshold up to 0.80 and the lines at or above 0.80 SHALL keep their existing behavior.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12, 3.13, 3.14, 3.15, 3.16**

## Fix Implementation

### Changes Required

**File 1**: `src/doc2md/ocr/text_normalize.py`(新規)

**Function**: `normalize_ocr_line(text: str) -> str`

**Specific Changes**:
1. **文字種の判定**: `_is_japanese(ch)` を、「日本語の文字」の範囲(用語集)で実装する。`_is_ascii_alnum(ch)` を、`A-Za-z0-9` で実装する
2. **空白の除去**: 改行を除く空白の連続のうち、前後の文字の組が (日本語, 日本語)、(日本語, ASCII 英数字)、(ASCII 英数字, 日本語) のものを取り除く。正規表現(`(?<=J)[^\S\r\n]+(?=J|A)` と `(?<=A)[^\S\r\n]+(?=J)`。`J`、`A` は文字クラス)か、1回の走査で実装する。純粋関数で、冪等(2回適用しても同じ結果)とする
3. **他の文字**: 空白以外の文字は、一切変えない(削除、置換、全角半角の変換をしない)

**File 2**: `src/doc2md/ocr/pdf_integration.py`

**Function**: `PdfOcrIntegration.hook`

**Specific Changes**:
1. **正規化の組み込み**: `engine.recognize` の直後に、`result.lines` の各行を `OcrLine(normalize_ocr_line(line.text), line.confidence)` に置き換える。`OcrResult.text` が正規化後の行を連結するようになる。`CharConfidence` の作成、低信頼度の警告、`OcrReportRecord` は、正規化後の `result` から作る(`text_excerpt` が本文と一致する)
2. **範囲外の変更をしない**: `_fallback`、`_save_page_image`、`finalize` は変えない。エンジンの例外処理は変えない

**File 3**: `src/doc2md/render/markdown_renderer.py`

**Function**: `_render_ocr`

**Specific Changes**:
1. **画像リンクの追加**: 戻り値の先頭に `f"![page {block.page_number}]({_url(block.source_page_image_relative_path)})"` の1行を追加する。以降(`ocr-text` コメント、`ocr-low-confidence`、本文、`ocr-text-end`)は変えない
2. **本文は変えない**: `block.text` はそのまま出力する(レンダラーは空白を正規化しない)

**File 3b(不具合3)**: `src/doc2md/config.py`、`src/doc2md/cli/main.py`、`src/doc2md/model.py`、`src/doc2md/ocr/pdf_integration.py`、`src/doc2md/render/markdown_renderer.py`、`src/doc2md/report.py`

**Specific Changes**:
1. **設定**: `Config.ocr_exclude_threshold: float = 0.50` を加える。`fidelity_confidence_threshold` の検証(`_validate` の該当分岐)、設定ファイルの許可キー、`to_file_dict` に同じ形で加える。CLI に `--ocr-exclude-threshold`(`type=_float`、既定 `None`、ヘルプ「OCR信頼度がこの値未満の行を本文から除外します。0以上1以下、0で無効(既定: 0.50)」)を加え、`ConfigLoader` の CLI 上書きの対象に加える
2. **モデル**: `CharConfidence.excluded: bool = False`、`OcrExcludedRun`(`before_line_index`、`line_count`)、`OcrTextBlock.excluded_runs`、`OcrTextBlock.exclude_threshold` を、既定値つきで加える
3. **`PdfOcrIntegration.hook`**: 空白の正規化の後で、行ごとに `excluded = line.confidence < self.exclude_threshold` を決める。`CharConfidence` を、全行について作る(`excluded` を設定。`below_threshold` の計算は変えない)。本文に残る行だけを連結して `OcrTextBlock.text` を作り、連続する除外行から `excluded_runs` を作る。既存の警告の件数は、`excluded` でない行の `below_threshold` だけを数える。除外行が1件以上ある場合、ページごとに1件の警告を出す。`OcrReportRecord.confidences` には、除外行を含む全行を入れる
4. **`_render_ocr`**: `excluded` の行の `ocr-low-confidence` コメントを出さない。`excluded_runs` の位置に、`ocr-excluded` コメントと省略の注記を差し込む。注記の文言は、モジュールの定数にする
5. **`report.py`**: OCR の記録の各行に `excluded` を加える(既存のキーは変えない)
6. 設計の非対象: `TesseractOcrEngine`、`RapidOCR` のコード、チャンク分割のコード、`_fallback`

**File 4**: `README.md`

**Specific Changes**:
0. (不具合3と AI ツール向けの案内)次のとおり更新する。「主なオプション」の表に `--ocr-exclude-threshold`(既定 0.50、0 で無効)を加え、設定ファイルのキー `ocr_exclude_threshold` を説明する。「変換した Markdown を AI ツールに安全に読ませる」節を設け、`CLAUDE.md` と `.github/copilot-instructions.md` の雛形(利用者のプロジェクトのリポジトリに置く)、Claude Code と Copilot の画像の扱いの違いを説明する(「AI ツール向けの README の方針」のとおり)。「既知の制約」に、信頼度が 0.50 未満の行が除外されること、除外の目印が `ocr-excluded` であることを追記する。このファイルのコードは変更しない
1. 「Tesseract で困ったとき」の表の「日本語の単語の間に空白が入る」の行を、現在の動作(日本語の文字の間と、日本語と ASCII の英数字の間の空白を自動で取り除く。ASCII の語の間の空白は残す)に更新する
2. 「既知の制約」または OCR の説明に、OCR ページの画像リンク(`![page N](...)`)が出力されること、グラフや図の領域だけの切り出しはしないことを追記する

**File 5**: `.kiro/specs/document-to-markdown-converter/`

**Specific Changes**:
1. `requirements.md` の 16.16 に、「画像参照は Markdown の画像リンクとして、プレビューで表示できる形で出力する」旨を追記する。16.17 の後に、注記(本仕様 `ocr-output-fixes` による追加)として、「信頼度が `ocr_exclude_threshold`(0以上1以下、既定0.50)を下回る行は、本文から除外し、連続する除外行を `ocr-excluded` コメントと省略の注記に置き換える。除外した行と信頼度は Conversion_Report に記録する。0.50以上0.80未満の行は16.17のマーカーの扱いのままとする」旨を追記する。16.17 の既存の文言(閾値0.80、マーカー、警告)は変えない。`design.md` の `Config`(`fidelity_confidence_threshold` の箇所)、CLI オプションの一覧、`CharConfidence`、設定ファイルの例にも、`ocr_exclude_threshold` と `--ocr-exclude-threshold` を追記する
2. `design.md` の `OcrTextBlock` と OCR の節に、画像リンクの出力と、OCR 行の空白の正規化(`normalize_ocr_line`、適用の場所と規則)を追記する
3. `tasks.md` の OCR の項目(9.2 など)の注記に、本仕様(`ocr-output-fixes`)への参照を追記する

### 既存テストへの影響

`tests/test_markdown_renderer.py::test_pdf_page_marker_and_placeholder_ocr_vision` は、`assets/p002.png` を含むことと `ocr-low-confidence` を表明しているだけで、新しい画像リンクの行があっても成功する。ただし、画像リンクの追加を表明する検査をこのテストか新しいテストに加える。`tests/test_pdf_ocr_integration.py` の表明(`高`、`低`、`x`)は、日本語と ASCII の間の空白を含まないため、変わらない。

## Testing Strategy

### Validation Approach

まず修正前のコードで、画像リンクがなく、日本語の文字の間の空白が残ることを示す反例を出す。そのあと、修正後に反例が解消され、それ以外の出力が変わらないことを確認する。OCR エンジンは、`tests/test_pdf_ocr_integration.py` の `_Engine` と同様の偽のエンジン(`recognize` が固定の `OcrResult` を返す)を使う。PDF は、`tests/test_pdf_duplicate_image_exploration.py` の `_pdf_images` と同様に、テスト内で生成する。ただし、スキャンページにするため、本文を持たない(テキストレイヤのない)小さな PDF とする(例: 本文なしで、2x2 の画像だけを置く1ページ)。`PdfParser(scanned_page_hook=integ.hook).parse(path)` で `DocumentModel` を作り、`integ.finalize(model)` のあと、`render` で Markdown にする。Tesseract や RapidOCR の実体は、テストで使わない(OS のバイナリとモデルが不要)。

### Exploratory Bug Condition Checking

**Goal**: 修正前のコードで、画像リンクがないことと、日本語の文字の間の空白が残ることを示す。原因の仮説(コメントにしか参照がない、空白の後処理がない)を確かめる。反証された場合は、仮説を立て直す。

**Test Plan**: `tests/test_ocr_output_fixes_exploration.py` に、上記の方法で、偽のエンジンが日本語の断片(Tesseract の出力を模した「な ぜ AI の 仕組 み を」など)を返す1ページの PDF を変換するテストを書く。生成した Markdown を調べる。修正前のコードで実行し、失敗を観察する。

**Test Cases**:
1. **可視の画像リンク**: OCR 成功のページの Markdown に、`ocr-text` コメントの直前の行として `![page 1](assets/p001-scan.png)` がある(`assets_subdir` を指定する場合は、`assets/<文書名>/p001-scan.png`)。画像リンクが1つだけで、コメントの JSON の `source_page_image` は変わらない(修正前は失敗)
2. **日本語の文字の間の空白**: 偽のエンジンが「な ぜ AI の 仕組 み を」を返すとき、本文に「なぜAIの仕組みを」が出る。`ocr-low-confidence` のコメントの `text` も同じ文字列である(信頼度が閾値未満の行を含める)(修正前は失敗)
3. **カタカナ・記号・数字**: 「セク ショ ン 2 : Al を 理解 する」が「セクション2 : Alを理解する」になる。「使え る 二 使い こなす」が「使える二使いこなす」になる(修正前は失敗)
4. **チャンク出力**: チャンク分割を指定して変換した出力のうち、OCR_Text を含むチャンクに、画像リンクがある(修正前は失敗)
5. **RapidOCR 相当**: 偽のエンジンの名前や出力形式にかかわらず、同じ経路で画像リンクが出る(エンジンに依存しないことの確認。修正前は失敗)

6. **低信頼度行の除外**: 偽のエンジンが信頼度 0.3、0.6、0.9 の行(およびゴミの文字列を持つ 0.3 の連続2行)を返すとき、0.3 の行の文字列が Markdown のどこにもなく(本文にも `ocr-low-confidence` のコメントにも)、その位置に `ocr-excluded` コメント(`page`、`lines`、`reason`、`threshold` が 0.5)と省略の注記が1組あること。0.6 の行が残りマーカーを持つこと。0.9 の行が残りマーカーを持たないこと。変換レポートに除外行と信頼度があり、ページごとに警告が1件あること(修正前は失敗)
7. **全行が除外されるページ**: すべての行が 0.3 のとき、画像リンク、`ocr-text`、`ocr-excluded`、注記、`ocr-text-end` だけが出ること(修正前は失敗)
8. **閾値の設定**: `ocr_exclude_threshold` の既定値が 0.50 であること、設定ファイルと `--ocr-exclude-threshold` で変えられること、範囲外(-0.01、1.01、NaN、bool、文字列)が `fidelity_confidence_threshold` と同じ種類のエラーになること(修正前は失敗)

**Expected Counterexamples**:
- 0.3 の行が本文と `ocr-low-confidence` のコメントに出る。`ocr-excluded` コメントも注記もない
- Markdown に、`![page 1](...)` の行がなく、パスはコメントの JSON の中にしかない
- 本文と `ocr-low-confidence` のコメントに、日本語の文字の間の空白が残る
- 原因の候補: `_render_ocr` が画像構文を出力しない、`hook` が正規化をしない

### Fix Checking

**Goal**: バグ条件に当てはまるすべての入力で、修正後の関数が期待どおりに動くことを確認する。

**Pseudocode:**
```
FOR ALL input WHERE isBugCondition(input) DO
  result := convert_fixed(input)
  ASSERT imageLinkCount(result, input.pageImagePath) = 1
         AND imageLinkLine(result) immediately precedes the "ocr-text" comment
         AND ocrCommentMetadata(result) = ocrCommentMetadata(convert_original(input))
  ASSERT FOR ALL line IN input.lines :
           ocrLineText(result, line) = removeJapaneseSpaces(line.text)
           AND ocrLineConfidence(result, line) = line.confidence
  ASSERT FOR ALL line IN input.lines WHERE line.confidence < input.excludeThreshold :
           removeJapaneseSpaces(line.text) NOT IN bodyAndComments(result)
           AND reportRecords(result) contains (line.text, line.confidence)
  ASSERT FOR EACH maximal run R of excluded lines :
           exactly one ocr-excluded comment with lines = |R| AND the omission note follows it
  ASSERT FOR ALL line IN input.lines WHERE line.confidence >= input.excludeThreshold :
           line is kept in the original order
           AND hasLowConfidenceMarker(result, line) = (line.confidence < input.threshold)
END FOR
```

### Preservation Checking

**Goal**: バグ条件に当てはまらないすべての入力で、修正後の関数の結果が元の関数と同じであることを確認する。

**Pseudocode:**
```
FOR ALL input WHERE NOT isBugCondition(input) DO
  ASSERT convert_original(input) = convert_fixed(input)
END FOR
```

**Testing Approach**: 保存の確認には、プロパティベーステストを使う。理由は次のとおり。
- 入力の範囲(文字の組み合わせ、空白の位置、行数)全体にわたって、多くのケースを自動で作れる
- 手書きの単体テストが見落とす境界(行頭・行末の空白、全角空白、ASCII の記号との隣接)を拾える
- バグ条件に当てはまらないすべての入力で、挙動が変わらないという強い保証になる

**Test Plan**: まず修正前のコードで、バグ条件に当てはまらない入力(OCR できなかったページ、テキストレイヤの PDF、ASCII のみの OCR 行、取り除く対象でない空白を持つ行)の出力を観察して記録する。そのあと、その出力を表明するプロパティベーステストを書く。

**Test Cases**:
1. **OCR できなかったページ**: OCR 未導入、モデル未取得、ページ単位の失敗、`--no-ocr` のページが、修正前と同じ出力(`![page N-001](...)`、`figure-id` が `pNNN-scan`、警告)になり、`![page N](...)` が追加されない
2. **テキストレイヤの PDF**: 本文のあるページの出力が、修正前と同一である。空白の正規化も画像リンクも適用されない
3. **ASCII のみの行**: 「Operation Only」「(Optimization & Troubleshooting)」など、ASCII のみの OCR 行が、そのまま出力される。任意の ASCII 文字列(空白を含む)で、`normalize_ocr_line(s) == s` である
4. **対象外の空白**: 行頭・行末の空白、日本語と ASCII の記号の間の空白が、そのまま残る。複数行の OCR_Text で、行の数と順序が変わらない
5. **信頼度と低信頼度の判定**: 信頼度の値、`below_threshold`、低信頼度の警告の件数が、修正前と同じである。`text_excerpt` だけが正規化後のテキストに変わる
6. **メタデータと Front_Matter**: `ocr-text` コメントの JSON、`ocr_used`、OCR 言語、Front_Matter、OCR ページの Fidelity_Check からの除外が変わらない
7. **Word・Excel**: 既存のテスト(`tests/test_docx_parser.py`、`tests/test_xlsx_parser.py`)が変わらず成功する
8. **2回変換した出力の同一性**: 変換日時を除いて同一
9. **閾値 0**: `ocr_exclude_threshold` = 0 のとき、任意の信頼度の行の列で、出力が不具合1と2だけを直した出力と同一である(`ocr-excluded` も注記も警告もない)。比較の基準は、`PdfOcrIntegration` に `exclude_threshold=0` を渡した出力と、任意の行の列から独立に計算した期待値とする
10. **すべての行が閾値以上のページ**: 全行の信頼度が 0.50 以上のページで、出力が、不具合1と2だけを直した出力と同一である
11. **0.50 以上の行の動作**: 0.50 以上 0.80 未満の行は `ocr-low-confidence` のマーカーと警告を持ち、0.80 以上の行はマーカーを持たない。順序は変わらない
12. **既存の閾値**: `fidelity_confidence_threshold` と `--fidelity-confidence-threshold` の既定値、検証、動作が変わらない

### Unit Tests

- `normalize_ocr_line` の各規則(日本語どうし、日本語と ASCII の英数字、ASCII どうし、ASCII の記号との隣接、行頭・行末、全角空白とタブ、空文字列)
- 文字種の境界(`ー`、`・`、`、`、`。`、`「」`、`（）`、`：`、半角カタカナ、拡張漢字)
- `_render_ocr` が、画像リンクを `ocr-text` コメントの直前に1行出力し、パスの空白と括弧をエスケープすること
- `PdfOcrIntegration.hook` が、正規化後のテキストから `CharConfidence` と `OcrTextBlock.text` を作り、信頼度を変えないこと

### Property-Based Tests

- 任意の文字列で、`normalize_ocr_line` が冪等であること、空白以外の文字の並びを変えないこと(空白を除いた文字列が等しい)
- 任意の ASCII 文字列で、`normalize_ocr_line(s) == s` であること
- 任意の日本語の文字の列に、任意の空白を挟んだ行で、結果に空白がないこと
- 任意の行の列で、行の数、順序、信頼度が変わらないこと(閾値 0 のとき)
- 任意の信頼度の列と任意の閾値(0 以上 1 以下)で、本文に残る行が、信頼度が閾値以上の行だけであり、元の順序を保つこと。除外の連続の数と行数の合計が、除外行の数と一致すること。連続する除外行が、1つのコメントにまとまること。全行(除外行を含む)が変換レポートに記録され、信頼度の値が変わらないこと
- 任意の閾値で、除外した行の文字列が、本文と `ocr-low-confidence` のコメントに出ないこと

### Integration Tests

- 本文のない小さな PDF と偽のエンジンで、`PdfParser`、`PdfOcrIntegration`、`render` を通した Markdown に、画像リンク1つ、コメントのメタデータ、正規化後の本文、`ocr-low-confidence` のコメントが出ること
- 同じ PDF のチャンク出力に、画像リンクが OCR_Text のチャンクにあること
- OCR できなかったページと OCR できたページが混在する PDF で、それぞれの画像出力が1回ずつであること
- 信頼度 0.3、0.6、0.9 の行を返す偽のエンジンで、`PdfParser`、`PdfOcrIntegration`、`render` を通した Markdown に、除外のコメントと注記、0.6 の行のマーカー、0.9 の行が正しく出ること。チャンク出力でも同じコメントと注記があること
- CLI と設定ファイルから `ocr_exclude_threshold` が `PdfOcrIntegration` まで届くこと(`--ocr-exclude-threshold 0` で除外されない)
- サンプル(`pdftool-compare\samples\セクション2`)の変換は、Tesseract が必要なため、手動の確認項目とする(タスクのチェックポイントに記す)。確認する内容: ゴミの行(「Se) | EE em SoD GREE Tc AE TT a |」「~ oes A Sittvs—att - BRO RE」「RAEMS」「+e IIb」)が消え、空白を正規化した「【 注 意 点 】…」の形式の行が残ること
