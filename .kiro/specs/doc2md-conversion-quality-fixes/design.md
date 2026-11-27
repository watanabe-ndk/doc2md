# doc2md 変換品質の不具合修正 Bugfix Design

## Overview

サンプル(`report.docx`、`report.pdf`、`sales.xlsx`)の変換結果から、6件の不具合を確認した。原因はそれぞれ別の箇所にあり、修正範囲を最小に保つため、不具合ごとに局所的な修正を行う。

| # | 不具合 | 原因(コードで確認済み) | 修正の方針 |
|---|--------|--------------------------|------------|
| 1 | docx の結合セル表がパイプ表になる | `docx_parser._table` は `rowspan`/`colspan` を設定するが、2次元結合か行幅不揃いの場合しか `is_html_required` を立てない。`markdown_renderer._needs_html` も span を見ない | span を持つセルが1つでもあれば HTML 表にする |
| 2 | docx のキャプションが二重に出る | `figures/context.py` の `apply_figure_context` が直後段落からキャプションを採用するが、その段落を `section.blocks` に残す。レンダラは画像の後にキャプションを出力し、段落も出力する | 採用した段落をブロック列から取り除く |
| 3 | PDF のラスター画像を切り出せない | `pdf_parser._page_section` が `kind="image"` の `ImageRef` を `image_bytes=None` で作る。`extractor._open` が失敗する。失敗は `result.failures` と `model.warnings` の両方に追加され、報告に2件出る | パース時にバウンディングボックスを画像化して `image_bytes` を設定する。失敗時の警告は1経路にする |
| 4 | PDF の段落が視覚行ごとに分かれる | `_page_section` が `extract_text_lines` の1行を1つの `Paragraph` にする | 行の幾何情報から同じ段落の行を連結する純関数を `pdf_layout.py` に追加する |
| 5 | Fidelity が誤検出する | (a) `checker._diff_texts` が空白・改行を含めて文字単位で比較する。(b) `notation.strip_converter_notation` が見出し `#` を除いた後に、本文の「1. 」を番号付きリストのマーカーとして除去する。(c) PDF の番号付きリストや箇条書きの記号は原文にあるが、Markdown では記号が変わる | 比較前の正規化(空白除去、行頭の採番・箇条書きマーカー除去)を `checker` に追加し、(b) は `notation` 側でも直す |
| 6 | 方眼紙でラベルと値の組ができない | `grid_sheet._row_items` が、隣接する非空セルを区切りなしで連結する。結合セル B4:G4 と H4:AC4 は隣接するため1項目になり、組が作れない | 結合範囲の境界を項目の境界にする |

対象外は、PDF 見出し「1.1 手順」(レベル3)が見出しにならない件(フォントサイズ判定の調整が必要で、他文書への影響が大きいため別件)と、PDF のベクター図の画像化(要件に含まれない。現状どおり警告とプレースホルダ)である。

> 追補2での置き換え: 画像化に失敗した図は、Markdown にプレースホルダも失敗行も出力せず、警告にだけ記録する。以下のプレースホルダに関する記述のうち、失敗した図に関するものは、この追補で置き換えられている。元の修正の経緯は残す。

修正後は `README.md` と既存仕様 `.kiro/specs/document-to-markdown-converter/` の記載を同じ変更内で更新する(要件2.7)。更新箇所は「Fix Implementation」の末尾にまとめる。

## Glossary

- **Bug_Condition (C)**: 6件のいずれかの不具合を起こす入力。`isBugCondition` で定義する
- **Property (P)**: C を満たす入力に対する正しい出力の性質
- **Preservation**: C を満たさない入力で、修正前後の出力が同一であること
- **F / F'**: 修正前 / 修正後の変換処理
- **Cell / Table**: `model.py` の表モデル。`Cell.colspan`、`Cell.rowspan`、`Cell.is_merge_origin`、`Table.is_html_required`
- **ImageRef**: `model.py` の図モデル。`image_bytes`、`bbox`、`kind`("image" か "vector")、`caption`
- **apply_figure_context**: `figures/context.py` の関数。図の直後段落からキャプションを採用し、前後の文脈を設定する
- **extract_figures**: `figures/extractor.py` の関数。図を画像に符号化し、失敗した図を `Placeholder` に置換する
- **ParaLine**: 本設計で追加する、PDF の1視覚行(テキスト、x0、x1、top、bottom、size)を表す値
- **join_paragraph_lines**: 本設計で追加する、同じ段落に属する `ParaLine` を連結する `pdf_layout.py` の純関数
- **normalize_for_fidelity**: 本設計で追加する、Fidelity 比較用の正規化関数。比較にだけ使い、出力 Markdown は変えない
- **自動採番マーカー**: 行頭の「1. 」「1.1 」「• 」など、原文のテキストと変換結果で表記が変わりうる記号
- **Grid_Sheet / Merged_Cell / Converter_Notation / Fidelity_Check**: 既存仕様 `document-to-markdown-converter` の用語に従う

## Bug Details

### Bug Condition

不具合は、次の6種類の入力で起きる。

1. docx の表に、縦結合または横結合のセルがある。`Table` は span を持つが `is_html_required` が偽のまま、パイプ表として出力される。
2. docx で図の直後に、「図」「Figure」「Fig.」で始まる段落(Caption スタイルを含む)がある。キャプションと段落の両方が出力される。
3. PDF のページに埋め込みラスター画像がある。`image_bytes` が空のため、抽出に失敗する。
4. PDF の1段落が複数の視覚行に折り返されている。
5. 原文と変換結果に、空白・改行の違い、または自動採番マーカーの違いがある。
6. 方眼紙 Excel の同じ行に、結合セルのラベルと、その右隣の結合セルの値がある。

**Formal Specification:**
```
FUNCTION isBugCondition(X)
  INPUT: X of type SourceDocument
  OUTPUT: boolean

  RETURN hasDocxMergedCellTable(X)              // 1: 任意の Cell で colspan > 1 または rowspan > 1
      OR hasDocxCaptionParagraphWithFigure(X)   // 2: ImageRef の直後に detect_caption が採用する Paragraph がある
      OR hasPdfEmbeddedRasterImage(X)           // 3: pdfplumber の page.images が1件以上ある
      OR hasPdfMultiLineParagraph(X)            // 4: 同じ段落に属する視覚行が2行以上ある
      OR hasFidelityWhitespaceOrAutoNumberDifference(X)
                                                // 5: 原文と復元文を、空白除去・採番マーカー除去で正規化すると一致するが、未正規化では一致しない
      OR hasGridSheetLabelValueOnSameRow(X)     // 6: Grid_Sheet の同一行に、隣接する2つ以上の結合範囲(または結合範囲と単独セル)がある
END FUNCTION
```

### Examples

- docx の表で「地域」が2行、「売上(百万円)」が3列にまたがる。現状は `| 地域 | 売上(百万円) |  |  |` のパイプ表で、結合が失われる。期待は `<th rowspan="2">地域</th><th colspan="3">売上(百万円)</th>` を含む HTML 表。
- docx で図1の直後に Caption スタイルの「図1 四半期別売上推移」がある。現状は画像の下に2回出る。期待は1回。Fidelity も「余分」を報告しない。
- PDF のページ1に PNG 画像がある。現状は警告が2件出て、`figures_extracted` は 0。期待は `assets/p001-001.png` を保存し、`figures_extracted` が 1、警告は0件。
- PDF の本文「…社内ポータルを参照して」と「ください。」が別段落になる。期待は「…参照してください。」の1段落(日本語の文字どうしの間に空白を入れない)。
- Fidelity で docx の見出し「1. 概要」を比較すると、変換結果側から「1. 」が消え、4件が `missing` になる。PDF では空白で42件と4件が出る。期待は、正しく変換されたファイルで差異0件。
- 方眼紙の B4:G4「申請者」と H4:AC4「山田 太郎」が、1項目「申請者山田 太郎」になる。期待は「申請者: 山田 太郎」。
- 境界: 実際に1文字が欠落した変換結果は、修正後も `missing` として検出する(性質1と性質2で確認する)。

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- docx の見出し、段落、リスト、太字、斜体、ハイパーリンクの出力(3.1)
- docx の結合セルを含まない表のパイプ表(3.2)
- 図にキャプションがない、または Caption 段落が図に隣接しない場合の出力(3.3)
- PDF の表、見出し、ページ区切り、OCR の出力(3.4)
- PDF の箇条書き、番号付きリスト、見出し、表が別要素のまま出力されること(3.5)
- PDF の空行や大きな行間による段落の分離(3.6)
- 実際の文字の欠落・追加を Fidelity が差異として報告し、`--strict` で失敗にすること(3.7)
- 差異なしの判定と `conversion_report.json` の既存の項目と形式(3.8)
- xlsx の通常の表、結合セルの HTML 表、コメント、非表示シート、数式(3.9)
- 構造化できない方眼紙の行順テキストと警告(3.10)
- 変換日時を除くバイト単位の再現性(3.11)
- 既存テストの成功。ただし修正前の誤った挙動を前提とするテストは更新する(3.12)

**Scope:**
次の入力は修正の影響を受けない。
- span を持たない docx の表。PDF の表(`normalize_table_rows` は span を設定しない)
- キャプションが検出されない図
- 1行だけの PDF 段落、表・見出し・リスト・図の行、ページをまたぐ行
- 結合範囲を含まない方眼紙の行(個々の文字が1セルずつ入る形式は従来どおり連結する)
- Fidelity で文字そのものが異なる箇所

## Hypothesized Root Cause

ソースの確認結果から、次の原因が確定または有力である。

1. **HTML 表の判定に span を使っていない(不具合1、確定)**: `docx_parser._table` の `irregular` は、行幅不揃い、`gridBefore`/`gridAfter`、入れ子表、2次元結合、結合継続セルの非空値の場合だけ真になる。単純な縦結合や横結合は、`rowspan`/`colspan` が付いても `is_html_required=False`。結合継続セルは空セルで埋まり、全行の幅がそろうため、`_needs_html` も偽になる。xlsx は `has_span` で `is_html_required` を設定しているので、docx だけ漏れている。

2. **キャプション段落を消さない(不具合2、確定)**: `apply_figure_context` は `detect_caption` で採用した段落を `ImageRef.caption` に写すだけで、`section.blocks` から削除しない。`_render_image` は画像参照の後にキャプションを出力し、続けて元の段落も出力する。同じ処理が PDF にも効く。不具合3を直すと PDF の図が成功し、PDF でもキャプションが二重になるので、修正は docx 限定にしない。

3. **ラスター画像のデータを取り出していない(不具合3、確定)**: `_page_section` は `bbox` と `kind` だけ設定する。`model.py` は「図パイプラインが切り出す」と記すが、パイプラインにページ描画の経路はない。`extractor.extract_figures` の失敗は `result.failures`(`apply_figure_result` が `FileResult.warnings` へ)と `model.warnings`(`flush_model_warnings` が `FileResult.warnings` へ)の2経路で報告に入り、1つの図に2件の警告が出る。

4. **段落の連結処理がない(不具合4、確定)**: `_page_section` は `extract_text_lines` の1行を1つの `Paragraph` にする。視覚行を段落にまとめる処理が存在しない。

5. **Fidelity の比較が厳密すぎる(不具合5、確定)**: `checker._diff_texts` は `pypdf` の抽出文と復元文を、空白・改行を含めて文字単位で比べる。`pypdf` と `pdfplumber` で行分割と空白が異なるため、PDF で大量の差異が出る。docx では、`strip_converter_notation` が見出しの `# ` を除いた後に `_LIST_MARKER` を同じ行へ適用するため、本文「1. 概要」の「1. 」が消える。

6. **隣接セルを無条件に連結する(不具合6、確定)**: `grid_sheet._row_items` は、`next_col == cell.column` なら連結する。結合範囲 B4:G4 の `next_col` は 8 で、H4 の結合範囲の列と一致するため、ラベルと値が1項目になる。1行に1項目しかないシートは `has_pair` が偽になり、警告とフォールバックに進む。

仮説が外れた場合の再検討先: 不具合1は `_table` の span の設定漏れ、不具合3は pdfplumber の `page.crop().to_image()` の描画失敗(pypdfium2 の有無)、不具合6は `_merge_spans` が返す `origins` の範囲指定。探索テストで確認する。

## Correctness Properties

Property 1: Bug Condition - 結合セル表の HTML 出力

_For any_ docx の表で、`colspan > 1` または `rowspan > 1` のセルが1つ以上あるもの、修正後の変換処理 SHALL その表を `<table>` として出力し、結合範囲の左上セルに `colspan`/`rowspan` を付け、各セルの文字を欠落させず、結合に覆われるセルを出力しない。

**Validates: Requirements 2.1**

Property 2: Bug Condition - キャプションの1回出力

_For any_ ブロック列で、`ImageRef` の直後の `Paragraph` が「図」「Figure」「Fig.」で始まるもの、修正後の変換処理 SHALL そのキャプション文字列を出力 Markdown にちょうど1回だけ含め、Fidelity 検証で「余分」の差異を報告しない。

**Validates: Requirements 2.2**

Property 3: Bug Condition - PDF ラスター画像の切り出し

_For any_ 埋め込みラスター画像を持つ PDF ページ、修正後の変換処理 SHALL 画像を `assets/` に保存し、Markdown から参照し、`figures_extracted` に計上する。画像化に失敗した図について、`conversion_report.json` の警告は1つの図につき1件だけである。

**Validates: Requirements 2.3**

Property 4: Bug Condition - PDF 段落行の連結

_For any_ PDF の同一段落に属する連続した視覚行(行間が小さく、同じ段、同じフォントサイズで、直前の行が段の右端近くまで続くもの)、修正後の変換処理 SHALL それらを1つの `Paragraph` に連結し、日本語の文字どうしの間に空白を挿入せず、段をまたいで連結しない。

**Validates: Requirements 2.4**

Property 5: Bug Condition - Fidelity の空白・採番マーカーの無視

_For any_ 原文テキストと復元テキストの組で、空白・改行・行頭の自動採番マーカーを除くと同一であるもの、修正後の Fidelity 検証 SHALL 差異を0件と判定する。空白・改行・マーカー以外の文字が欠落または追加された組では、1件以上の差異を報告する。

**Validates: Requirements 2.5**

Property 6: Bug Condition - 方眼紙のラベルと値の組

_For any_ Grid_Sheet の行で、隣接する結合範囲(または結合範囲と単独セル)の左がラベル、右が値であるもの、修正後の変換処理 SHALL 「ラベル: 値」の組を出力し、ラベルと値の文字を変更せず、「ラベルと値の組を構成できませんでした」の警告を出力しない。

**Validates: Requirements 2.6**

Property 7: Preservation - 不具合条件に当たらない入力の出力

_For any_ 入力で `isBugCondition` が偽のもの(span なしの docx 表、キャプションのない図、1行段落・リスト・見出し・表を含む PDF、結合範囲なしの方眼紙行、文字が実際に異なる Fidelity の組、通常の xlsx)、修正後の変換処理 SHALL 修正前と同一の出力を生成する(変換日時を除きバイト単位)。

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12**

Property 8: Documentation - 文書の同期

_For any_ 本修正で変わる、または明確になる挙動、`README.md` と既存仕様の該当箇所 SHALL 同じ変更内で更新され、解消した既知の制約は削除される。

**Validates: Requirements 2.7**

## Fix Implementation

### Changes Required

**1. docx の結合セルを HTML 表にする(不具合1)**

**File**: `src/doc2md/parsers/docx_parser.py`
**Function**: `DocxParser._table`

- 末尾の `irregular` 判定に、`any(c.colspan > 1 or c.rowspan > 1 for r in rows for c in r)` を追加する。既存の `colspan > 1 and rowspan > 1` の判定は、この条件に含まれるので置き換える。
- 判定を parser に置く理由: xlsx(`has_span`)と同じ責務の分担で、レンダラは `is_html_required` と行幅だけを見る既存の契約を保てる。PDF の表は span を持たないので影響を受けない。
- 結合継続セルは `is_merge_origin=False` のまま。`_render_html_table` が出力しない。

**2. キャプション段落の重複を除く(不具合2)**

**File**: `src/doc2md/figures/context.py`
**Function**: `apply_figure_context`、`extract_figure_context`

- `apply_figure_context` を、添字のループにして、`detect_caption` が採用した直後の `Paragraph` を `section.blocks` から削除する。採用しなかった場合は何も削除しない。
- パーサが `ImageRef.caption` を設定済みの場合(現状は該当なし)は、直後の段落をキャプションとして再採用せず、「直後の段落」は直後のブロックにする。
- `extract_figure_context` の戻り値と `after` の扱いは変えない(キャプションを採用したとき、`after` はキャプションの次のブロック)。
- 削除した段落のテキストは、`ImageRef.caption` として画像参照の下に1回だけ出る。`apply_figure_context` は `process_figures` で、画像の抽出とレンダリングより前に呼ばれるので、順序は変わらない。
- 図が抽出に失敗して `Placeholder` に置換された場合も、キャプション段落は削除済みなので、キャプションが失われる。これを避けるため、`extract_figures` が `Placeholder` に置換するとき、`rep.caption` があれば、`Placeholder` の直後に元の `Paragraph` を戻す(`replacements` の値を、ブロックのリストにする)。この挙動を単体テストで固定する。(追補2で置き換え: 失敗時はキャプション段落を復元せず、`Placeholder` も出力せず、キャプションを `exclusions`(`category` が `failed_figure_caption`)に記録する。`.kiro/specs/shape-text-and-connector-extraction/` を参照)
- 設計判断: Caption スタイルかどうかは見ない。既存の接頭辞規則(要件9.1)で採用された段落は、スタイルにかかわらず重複するため、同じ方法で直す。接頭辞に一致しない Caption スタイルの段落(例: 「表1 ...」)は、採用されず、重複もしないので、現状どおり段落として出力する。

**3. PDF のラスター画像を切り出す(不具合3)**

**File**: `src/doc2md/parsers/pdf_parser.py`
**Function**: `PdfParser._page_section`

- `kind == "image"` の `ImageRef` について、`page.crop(bbox).to_image(resolution=OCR_RENDER_DPI).original` を PNG にして `image_bytes` に設定し、`source_ext="png"` にする。ページを解放する前(`_release` より前)に行う。
- `bbox` はページ境界に収めてから `crop` に渡す(`page.bbox` と交差させる。はみ出す画像で `crop` が例外になるのを避ける)。
- 描画に失敗した場合は `image_bytes` を `None` のままにする。既存の `extractor` の失敗経路(`Placeholder` と警告)に任せる。パース全体は失敗にしない。(追補2で置き換え: 失敗経路は、`Placeholder` を出力せず警告にだけ記録する)
- 採用しなかった案: pypdf の `page.images` による埋め込みストリームの直接取得。pdfplumber の画像と pypdf の画像の対応づけ(名前、順序)が文書により一致せず、JBIG2 や CCITT の復号可否も未確認のため、再現性を優先して描画方式にした。
- ベクター図(`kind == "vector"`)は現状のまま(要件の対象外)。

**File**: `src/doc2md/figures/extractor.py`
**Function**: `extract_figures`

- 失敗時の `model.warnings.append(Warning(...))` を削除し、`result.failures` だけに報告する。理由: `apply_figure_result` が `result.failures` を `FileResult.warnings` に追加し、`flush_model_warnings` が `model.warnings` を追加するため、同じ図が2件になる。`result.failures` のメッセージは図の位置を含み、`page_number` も持つため、こちらを残す。
- `test_figure_pipeline.py` の警告件数の検証(`len(fr.warnings) == 1`)は、そのまま成り立つ。

**4. PDF の段落行を連結する(不具合4)**

**File**: `src/doc2md/parsers/pdf_layout.py`(純関数)、`src/doc2md/parsers/pdf_parser.py`(呼び出し)

- `ParaLine`(text, x0, x1, top, bottom, size)と、`join_paragraph_lines(lines, ...)` を `pdf_layout.py` に追加する。入力は読み順にならんだ「見出しでも表でも図でもない本文の行」の連続列。出力は、連結する行の添字グループ。
- 連結の条件(すべて満たすとき、直前の行と次の行を連結する):
  1. 縦方向の間隔 `next.top - prev.bottom` が `0` 以上で、`PARA_GAP_RATIO * prev.size`(初期値 0.5)未満。負なら別の段への移動とみなして連結しない。
  2. フォントサイズが同じ(小数第1位で比較)。
  3. 水平位置の `x0` の差が `size` 以内(段をまたがない。段組みでは `sort_with_columns` の読み順で、段の移動時に `top` が戻るため、条件1でも切れる)。
  4. 直前の行の `x1` が、同じ段の本文の右端(その段の行の `x1` の最大値)から `RIGHT_EDGE_TOLERANCE * size`(初期値 1.5)以内。短い行は段落の終端とみなす。
  5. 直前の行も次の行も、行頭が箇条書き記号(`•・●○■◆-`)または番号(`\d{1,3}(\.\d{1,3})*[.)]?` の後に空白)で始まらない。リストや「1.1 手順」のような行は、そのまま別段落にする(3.5)。
- 連結の文字列: 直前の行末と次の行頭の両方が日本語の文字(ひらがな、カタカナ、漢字、全角記号)なら空白なし。それ以外(英数字を含む)は半角空白1つで連結する。行の文字は変更しない(strip しない)。
- 閾値は定数にして、サンプル PDF と、既存の `tests/test_pdf_layout.py` の値で調整する。
- `_page_section` では、`Heading`、`Table`、`ImageRef` を出力した時点で、保留中の本文行をフラッシュして、連続性を切る。
- 見出しの判定(`_bookmark_level`、`heading_level_for`)は行単位のまま。連結は、見出しに判定されなかった行にだけ行う。見出しの検出ロジックは変更しない(スコープ外)。

**5. Fidelity の比較を正規化する(不具合5)**

**File**: `src/doc2md/fidelity/notation.py`
**Function**: `strip_converter_notation`

- 見出し行(`_HEADING_PREFIX` に一致した行)には `_LIST_MARKER` を適用しない。見出し本文の「1. 」は原文の文字で、変換記法ではないため。リスト行には従来どおり適用する。この修正で、docx の見出し由来の4件は、正規化なしでも消える。
- 出力 Markdown の形式は変えない。

**File**: `src/doc2md/fidelity/checker.py`
**Function**: `_diff_texts`、`check_segments`、`check`

- `normalize_for_fidelity(text)` を追加する。処理:
  1. 行ごとに、行頭の自動採番マーカーを除く。対象は、箇条書き記号(`•・●○■◆`)と、`\d{1,3}(\.\d{1,3})*\.` または `\d{1,3}(\.\d{1,3})+` の後に空白が続くもの。ドットを含まない数字(「340 社」「2024 年度」)は除かない。実際の数字の欠落を見逃さないため。
  2. 残りの文字列から、すべての空白(`str.isspace()` が真の文字。改行、タブ、全角空白を含む)を除く。
- `expected` と `actual` の両方に適用してから `SequenceMatcher` に渡す。両側に対称に適用するので、文字の欠落・追加は検出できる。
- 出力される `FidelityDiff` の抜粋は、正規化後の文字列になる(空白を含まない)。レポートの項目と形式は変えない(3.8)。
- 既存の検証用テキスト(`strip_converter_notation` の結果)は変更しない。正規化は比較専用で、`orchestrator` の呼び出しとレポート形式は同じ。
- 既知の限界: 行頭が3桁以下の数字+ドットで始まる実際の文字(例: 「3.5 倍に増えた」)の「3.5」が、片側だけ欠落しても検出できない。両側から除くため。実際の欠落の検出を優先する場合は、除去を「片側にだけ存在するマーカー」に限る案もあるが、PDF では原文側にだけマーカーがあるので、同じ結果になる。この限界は README の既知の制約に記載する。

**6. 方眼紙のラベルと値を組にする(不具合6)**

**File**: `src/doc2md/parsers/grid_sheet.py`
**Function**: `_row_items`

- 結合範囲(`origins` に含まれるセル)は、1つの完結した項目とする。直前のセルが結合範囲の起点、または現在のセルが結合範囲の起点の場合は、隣接していても連結せず、新しい項目を始める。
- 結合範囲を含まない隣接セル(1文字ずつ入る方眼紙の書式)は、従来どおり連結する(要件5.3)。
- 結合範囲が他の連結セルの途中にある場合も、結合範囲の前後で項目を分ける。
- `merge_label_value_pairs`、`analyze_grid_sheet` は変更しない。1行に項目が1つしかないシートで警告を出す動作は維持する(3.10)。

**7. 文書の更新(要件2.7)**

`README.md`:
- 「特長」: PDF の説明に、行の折り返しを段落に連結する旨を追記する。図の説明に、PDF のラスター画像を `assets/` に切り出す旨を追記する(ベクター図は未対応と明記する)。
- 「既知の制約」の「PDF は、本体抽出(pdfplumber)と検証用抽出(pypdf)で行折り返しや読み順が異なると、Fidelity 差異として報告されます」を削除し、代わりに「Fidelity 検証は空白・改行・行頭の採番マーカーの違いを無視する。ドット付きの数字で始まる行頭は両側から除いて比較するため、その部分の欠落は検出できない」を書く。
- 「既知の制約」に、PDF のベクター図は画像化されない旨と、PDF の見出し(本文と同じサイズの番号付き見出しなど)の検出が限定的である旨を、事実の範囲で追記する(今回の対象外)。

`.kiro/specs/document-to-markdown-converter/requirements.md`:
- 要件3.6(Word の結合セル): 「Markdown の表または HTML の表」を、「結合セルを含む場合は、`rowspan`/`colspan` を持つ HTML の表」に改める。
- 要件3.9、9.1(キャプション): 図の直後のキャプションは、画像参照の直後に1回だけ出力する旨を明確にする。
- 要件5.3(方眼紙): 「隣接する非空セルを連結する」に、「Merged_Cell の範囲は1つの項目として扱い、隣接する別の項目と連結しない」を追記する。要件5.7はこの解釈と整合させる。
- 要件6.1(PDF): 視覚行の折り返しは同じ段落に連結する旨と、段をまたいで連結しない旨を追記する。
- 要件8(図の切り出し): PDF の埋め込みラスター画像を、ページの領域の描画で切り出す旨を明確にする。
- 要件9.1: 採用したキャプションは元の段落として重複出力しない旨を追記する。
- 要件16(Fidelity_Check): 比較で空白・改行・自動採番マーカーを無視し、文字の欠落・追加は検出する旨を追記する。

`.kiro/specs/document-to-markdown-converter/design.md`:
- 図パイプライン(キャプション検出、`context.py` の節、335〜347行付近): 採用した段落をブロック列から除くこと、PDF ラスター画像の描画による取得を追記する。
- docx パーサの表の節: span があれば `is_html_required` を設定する旨を追記する。
- PDF パーサの節: `join_paragraph_lines` による行の連結を追記する。
- Excel 方眼紙の節: 結合範囲を項目の境界とする旨を追記する。
- Fidelity の節: `normalize_for_fidelity` と、見出し行にリストマーカーの除去を適用しない旨を追記する。
- プロパティ一覧(Property 37 など): Property 37 に「採用した段落は重複出力されない」を追記する。本修正の性質は、新しい番号で追加する。

`.kiro/specs/document-to-markdown-converter/tasks.md`:
- 本修正のタスク(`doc2md-conversion-quality-fixes` の `tasks.md`)への参照を、関連する既存タスク(docx パーサ、PDF パーサ、図パイプライン、Fidelity、方眼紙)の注記として追記する。完了済みタスクの `[x]` の状態は変えない。

## Testing Strategy

### Validation Approach

まず修正前のコードで、6件の不具合を再現するテストを書き、原因の仮説を確認する。次に、修正後に不具合条件の入力で期待挙動を満たすことと、それ以外の入力で出力が変わらないことを確認する。テストは pytest と hypothesis を使い、既存の `tests/` の形式に合わせる。

### Exploratory Bug Condition Checking

**Goal**: 修正前のコードで反例を出し、原因の仮説を確認する。外れた場合は仮説を立て直す。

**Test Plan**: `..\pdftool-compare\make_samples.py` と同等のサンプルを、テスト内で生成する(python-docx、openpyxl、PDF は reportlab 等を使わず、既存の `test_pdf_parser.py` のフィクスチャの作り方に従う)。修正前のコードで実行し、失敗を観察する。

**Test Cases**:
1. **docx 結合セル表**: 縦結合と横結合を含む表を `parse_docx` と `render` に通し、`<table>` と `rowspan`/`colspan` を検証する(修正前は失敗)
2. **docx キャプション**: 図と直後の Caption スタイル段落を変換し、キャプション文字列の出現が1回であることを検証する(修正前は2回)
3. **PDF ラスター画像**: PNG を埋め込んだ PDF を `convert` し、`assets/` のファイルと `figures_extracted == 1`、警告0件を検証する(修正前は失敗)
4. **PDF 段落**: 折り返された日本語段落を含む PDF を変換し、段落数を検証する(修正前は行数分に分かれる)
5. **Fidelity**: 「1. 概要」の見出しを含む docx と、複数行の PDF の Fidelity 差異が0件であることを検証する(修正前は 5 件、46 件)
6. **方眼紙**: 結合セルのラベルと値の行を変換し、「申請者: 山田 太郎」の出力と警告なしを検証する(修正前は警告)
7. **境界**: 文字を1つ削った復元文で `missing` を検出する(修正前後とも成功するべき)

**Expected Counterexamples**:
- 結合セルを含む docx 表がパイプ表になる。原因候補: `is_html_required` の設定漏れ
- キャプションが2回出る。原因候補: 採用した段落の削除漏れ
- 警告が2件出て `figures_extracted` が 0。原因候補: `image_bytes` の未設定と、警告の2経路
- 方眼紙で組が0件。原因候補: 結合範囲が隣接セルとして連結される

### Fix Checking

**Goal**: 不具合条件を満たすすべての入力で、修正後の変換処理が期待挙動を満たす。

**Pseudocode:**
```
FUNCTION expectedBehavior(result)
  RETURN docxMergedCellsAreHtmlTable(result)
     AND captionAppearsOnce(result)
     AND pdfRasterImagesExtracted(result) AND NOT duplicateWarnings(result)
     AND pdfParagraphLinesJoined(result)
     AND noFalsePositiveFidelityDiff(result) AND realTextLossStillDetected(result)
     AND gridLabelValuePaired(result)
END FUNCTION

FOR ALL X WHERE isBugCondition(X) DO
  result := convert'(X)
  ASSERT expectedBehavior(result)
END FOR
```

### Preservation Checking

**Goal**: 不具合条件を満たさないすべての入力で、修正後の出力が修正前と同一である。

**Pseudocode:**
```
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT convert(X) = convert'(X)
END FOR
```

**Testing Approach**: 保存の確認にはプロパティベーステストを使う。入力空間を広く自動生成でき、手書きの単体テストが見逃す境界を拾えるため。

**Test Plan**: 修正前のコードで、span なしの表、キャプションなしの図、1行の PDF 段落、箇条書き、結合なしの方眼紙、通常の xlsx の出力を観察し、同じ入力で修正後も同一であることを検証する。出力の比較は、変換日時(Front Matter の `converted_at`)を除く。

**Test Cases**:
1. **span なしの docx 表**: 修正後もパイプ表であること(3.2)
2. **キャプションなしの図 / 非隣接のキャプション**: 出力が変わらないこと(3.3)
3. **PDF のリスト・見出し・表・空行区切りの段落**: 別要素のまま、連結されないこと(3.5、3.6)
4. **実際の文字の欠落・追加**: Fidelity が差異を報告し、`--strict` で失敗すること(3.7)
5. **通常の xlsx / 結合セルの HTML 表 / 構造化できない方眼紙**: 出力と警告が変わらないこと(3.9、3.10)
6. **再変換**: 同じ入力から、変換日時を除いてバイト単位で同一の出力を得ること(3.11)

### Unit Tests

- `tests/test_docx_parser.py`: 縦結合、横結合、2次元結合、結合なしの表の `is_html_required` と、レンダリング結果
- `tests/test_figure_context.py`: 採用した段落の削除、非採用時の保持、`after` の位置、失敗時のキャプション段落の復元(追補2で置き換え: 失敗時はキャプション段落を復元せず、`Placeholder` も出力せず、キャプションを `exclusions`(`category` が `failed_figure_caption`)に記録する。`.kiro/specs/shape-text-and-connector-extraction/` を参照)
- `tests/test_figure_extractor.py` と `tests/test_figure_pipeline.py`: 失敗時の警告が1件であること
- `tests/test_pdf_parser.py`: ラスター画像の `image_bytes` が設定されること、描画失敗時に `None` のままで例外にならないこと、画像がページ境界をはみ出す場合
- `tests/test_pdf_layout.py`: `join_paragraph_lines` の各条件(間隔、サイズ、段、右端、リスト行)、日本語どうしは空白なし、英数字を含む場合は空白1つ
- `tests/test_notation.py`: 見出し行の「1. 」が残ること、リスト行は従来どおり除かれること
- `tests/test_independent_extractor.py` と新規の Fidelity のテスト: `normalize_for_fidelity` の挙動、文字の欠落・追加の検出
- `tests/test_grid_sheet.py`: 結合範囲どうし、結合範囲と単独セル、単独セルどうし(連結)の分離規則、「申請者: 山田 太郎」の出力
- 修正前の誤った挙動を前提とした既存テストは、期待挙動に合わせて更新する(3.12)

### Property-Based Tests

- **性質1(docx 表)**: 任意の行数・列数と、ランダムな縦横の結合範囲を持つ表の `Table` モデルで、span があれば `<table>` で、各結合範囲の左上セルの文字が1回だけ出ること。span がなければパイプ表であること(性質7)
- **性質2(キャプション)**: 任意のブロック列(段落、図、キャプション接頭辞を持つ/持たない段落)で、`apply_figure_context` 後に、採用されたキャプション文字列が段落として残らず、`ImageRef.caption` に1回だけあること。キャプションの接頭辞に一致しない段落は変化しないこと
- **性質3(警告の重複)**: 任意の個数の失敗する図で、`FileResult.warnings` の件数が失敗した図の数と一致すること
- **性質4(段落の連結)**: 任意の `ParaLine` の列で、`join_paragraph_lines` の連結後の文字を連結すると、元の文字(日本語どうし以外では、挿入した空白1つを除く)と一致し、文字が欠落・重複しないこと。リスト行の前後、行間が大きい箇所、`x0` が離れた箇所、`top` が戻る箇所で、グループが分かれること
- **性質5(Fidelity)**: 任意の文字列 `t` と、空白・改行の挿入、行頭の採番マーカーの付加を行った `t'` で、差異が0件であること。`t` から非空白の文字を1つ削除または追加した文字列では、差異が1件以上あること
- **性質6(方眼紙)**: 任意の行で、結合範囲の幅と位置、ラベルと値の文字列(`: ` や空白を含む)をランダムにしたとき、隣接する2つの結合範囲が「ラベル: 値」の組になり、文字が変わらないこと。単独セルだけの隣接した行は、従来どおり1項目に連結されること
- **性質7(保存)**: 結合範囲なしの行、span なしの表、キャプションなしのブロック列で、修正前の実装(テスト内に参照実装として保持した関数)と、出力が一致すること

hypothesis の設定は、既存の `tests/` の `settings`(`max_examples`、`deadline`)に合わせる。

### Integration Tests

- `report.docx` を `convert`(Fidelity あり、`--strict`)して、HTML 表、キャプション1回、Fidelity 差異0件、終了コード 0 であること
- `report.pdf` を同様に変換して、`assets/p001-001.png` の保存、`figures_extracted == 1`、警告に Figure 抽出失敗が含まれないこと、本文の折り返しが段落に連結されていること、Fidelity 差異0件であること。見出し「1.1 手順」は、現状どおり見出しにならなくてよい(対象外)
- `sales.xlsx` を変換して、「申請者: 山田 太郎」などの組が出力され、方眼紙の警告が出ないこと。「売上」シートの結合セル表、コメント、非表示シートの除外が変わらないこと
- 文字を欠落させた変換結果で、`--strict` が失敗すること(3.7)
- 同じ入力を2回変換して、変換日時を除いて同一であること(3.11)
- 既存のテスト全体(`tests/`)が成功すること(3.12)
