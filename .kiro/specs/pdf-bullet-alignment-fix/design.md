# PDF Bullet Alignment Fix Bugfix Design

## Overview

PDF の変換で、箇条書きのマーカー(「•」など)だけの行と、その本文の行が別ブロックになる。マーカーはフォントサイズが大きいと `## •` の見出しになり、本文は独立した段落になる。結果として、Markdown のリストにならず、マーカーと本文の対応も失われる。

修正方針は、`PdfParser._page_section` で本文行をブロックにする前に、次の2点を行うことである。

1. マーカーだけの行を見出し判定から除外する。
2. マーカー行と、縦位置がほぼ等しく右側にある本文行を1つの `ListItem` にまとめる。対応する本文がないマーカーは、見出しにせず、段落として残し、変換警告を1件出す。

変更は `src/doc2md/parsers/pdf_layout.py` の純粋関数と、`src/doc2md/parsers/pdf_parser.py` の組み立てに限定する。表・図・OCR・ヘッダー/フッター除外・しおりの処理は変えない。

同じ分離が Word(`docx_parser.py`)と Excel(`grid_sheet.py`)でも起きる場合は、あわせて修正する。マーカー記号の集合と「マーカーだけか」の判定は、新しい小さなモジュール `src/doc2md/parsers/bullet_markers.py` に置き、3つのパーサーで共有する。Word と Excel の修正は、探索テストで再現を確認できたケースだけに適用する。再現しないケースは記録して挙動を変えない。

調査時点の見立ては次のとおり。

- **Word**: 本物のリスト(`numPr`、List Bullet 系スタイル)は `ListItem` になるため、分離しにくい。可能性があるのは、手入力の記号の段落(記号だけの段落と次の本文の段落、または `•<tab>本文`)である。
- **Excel**: `_row_items` は隣り合う非空セルを連結し、離れた項目を `merge_label_value_pairs` が(ラベル, 値)の二つ組にする。記号だけのセルと隣の本文セルは `• | 本文` の組になる可能性がある。記号セルと本文セルの間に空きセルがあれば別項目になり、隣り合っていれば `•本文` に連結されて `- ` にならない可能性もある。どちらになるかは探索テストで確認する。

## Glossary

- **Bug_Condition (C)**: マーカーだけの行が、見出しになる、または同じ行の本文と別ブロックになる条件
- **Property (P)**: マーカーが見出しにならず、対応する本文と1つの `- 本文` になる。対応できないマーカーには警告が出る
- **Preservation**: マーカー以外の見出し・段落・表・図・`assets/<stem>/` の配置・OCR・ヘッダー/フッター除外・しおり処理の出力が変わらないこと
- **Marker_Line**: 空白を除くと、箇条書き記号1文字だけの本文行(例: `•` `・` `●` `○` `■` `◆` `–` `-`)
- **Paired_Marker**: 縦位置がほぼ等しく、右側にある本文行と対応づけられた Marker_Line
- **`bullet_markers`**: マーカー記号の集合と判定(`is_marker_only`、`split_leading_marker`)を持つ共有モジュール `src/doc2md/parsers/bullet_markers.py`。PDF・Word・Excel の各パーサーが使う
- **Typed_Marker**: Word で、リスト書式ではなく文字として入力された記号(段落の先頭、または記号だけの段落)
- **Marker_Cell**: Excel で、値が Marker_Line と同じ条件(記号1文字だけ)のセル
- **`_row_items` / `merge_label_value_pairs`**: `grid_sheet.py` で、行内の隣り合うセルを項目にまとめ、(ラベル, 値)の組にする関数
- **`_page_section`**: `pdf_parser.py` で1ページ分の `Section` を組み立てる関数
- **`sort_with_columns`**: `pdf_layout.py` の読み順関数。x 座標で段を検出し、段ごとに上から下へ並べる
- **`heading_level_for`**: フォントサイズから見出しレベルを返す関数

## Bug Details

### Bug Condition

マーカー行は、本文行と別の `extract_text_lines` の行として抽出される。マーカーのフォントサイズが本文より大きいと、`heading_level_for` が見出しレベルを返し、`## •` になる。また、マーカーの x 範囲は本文の x 範囲と離れているため、`sort_with_columns` がマーカー列と本文列を別の段として検出する。段ごとに読むので、マーカー6個が先に並び、その後に本文6行が並ぶ。

**Formal Specification:**
```
FUNCTION isBugCondition(page)
  INPUT: page of type PdfPage (text layer present)
  OUTPUT: boolean

  RETURN EXISTS m IN textLines(page) :
           isMarkerOnly(m.text)
           AND ( headingLevel(m) != NULL
                 OR EXISTS t IN textLines(page) :
                      t != m AND NOT isMarkerOnly(t.text)
                      AND abs(centerY(m) - centerY(t)) <= 0.5 * min(height(m), height(t))
                      AND t.x0 >= m.x1 )
END FUNCTION
```

### Examples

- `01_01_コースへようこそ.pdf` の2ページ目: 現状は `## •` が6行続き、その後に6つの段落が出る。期待は `- AI関連の教育、研究開発に従事` から `- 著書に「はじめてのディープラーニング」など` までの6行。
- 小さいフォントの「・」と本文: 見出しにはならないが、「・」だけの段落と本文の段落に分かれる。期待は `- 本文`。
- 対応する本文がない「•」(本文が画像など): 現状は `## •`。期待は見出しにならず、段落 `•` として残り、ページ位置つきの警告が1件出る。
- 境界: `• 本文` が1行として抽出される場合は、従来どおり(`_starts_list` により段落連結されない)。変更しない。
- Word(再現を確認できた場合): 段落「•」の次に段落「本文」がある、または1つの段落が `•<tab>本文` である。現状は段落として出る。期待は `- 本文`。
- Excel(再現を確認できた場合): A列が `•`、B列が `本文` の行。現状は `• | 本文` の組(または `•本文` の連結)になる。期待は `- 本文`。
- Word の本物のリスト(List Bullet スタイル)と、Excel の `項目 | 値` のグリッド: 従来どおり。変更しない。

**Word / Excel の条件(再現を確認できたケースだけに適用):**
```
FUNCTION isBugConditionWord(paragraphs)
  RETURN EXISTS i :
           NOT isRealList(paragraphs[i])
           AND ( isMarkerOnly(text(paragraphs[i]))
                 OR text(paragraphs[i]) MATCHES marker + (tab | spaces) + body )

FUNCTION isBugConditionExcel(row)
  RETURN EXISTS cell c IN row :
           isMarkerOnly(c.text)
           AND EXISTS d IN row : d is the next non-empty cell to the right of c
                                 AND NOT isMarkerOnly(d.text)
```

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- マーカー以外の行の見出し判定(フォントサイズ、しおり)とレベル
- 段落の行連結(`join_paragraph_lines`)、番号付きリストの扱い、段組の読み順
- 表の検出と、表内テキストの本文からの除外
- 図(ラスター・ベクター)の検出、図 ID、`assets/<stem>/` の配置
- テキストレイヤのないページの OCR とプレースホルダー
- ヘッダー・フッター除外と、しおりの警告

**Scope:**
マーカーだけの行を含まないページは、出力が完全に同一であること。マーカーを含むページでも、マーカーと対応する本文以外のブロックは変わらないこと。

**Word / Excel で変えないもの:**
- Word: 本物のリスト項目(`numPr`、List Bullet / List Number 系スタイル)、見出し、表、テキストボックス、図の出力
- Excel: 記号のセルを含まないシートのラベル/値の組、結合セルの扱い、表・グリッドの判定、フォールバックのテキスト
- 探索テストで再現しなかったケースの出力

**対象外(別件):** マーカーが画像やベクター図形で描かれている場合。マーカーがテキスト抽出に現れないため、本文は従来どおり段落になる。`page.images` / `page.rects` / `page.curves` から小さな図形を検出して本文行と対応づける案は、図の検出(`vector_figure_boxes`、`MIN_FIGURE_SIZE`)と衝突しやすいため、本修正では扱わない。

## Hypothesized Root Cause

調査したコードに基づく原因は次のとおり。1と2は出力から確認できる。3は探索テストで確認する。

1. **マーカー行が見出し判定を通る**: `_page_section` は行ごとに `heading_level_for(size, levels)` を呼ぶ。マーカー行は本文より大きいフォントのことがあり、レベルが返る(`levels` はしおりがない場合のみ使われる)。マーカーだけの行を除外する条件がない。

2. **マーカー列と本文列が別の段になる**: `sort_with_columns` は x 区間の空き(12pt 以上)で段を検出する。マーカーと本文の間に空きがあると、別の段になり、段ごとに出力される。マーカーが先、本文が後になる。

3. **マーカーと本文が別の行として抽出される**: `page.extract_text_lines` の行まとめは縦位置の近さによる。マーカーのフォントが大きいと top/bottom がずれ、別の行になる可能性がある。本文との対応づけを行う処理が存在しない。

4. **`_starts_list` は同一行内の記号にしか効かない**: `pdf_layout._starts_list` は、行頭に記号がある行を段落連結から外すだけで、別ブロックのマーカーと本文は結びつけない。

5. **Word: 手入力の記号を文字のまま段落にしている**: `_paragraph_blocks` は `list_info` が `None` の段落を `Paragraph` にする。記号だけの段落や `•<tab>本文` の段落をリスト項目にする処理がない。段落内のタブが `TextRun` にどう入るかは探索テストで確認する。
6. **Excel: 記号セルが項目の境界で本文と別になる、または連結される**: `_row_items` は隣り合うセルを区切りなしで連結し、離れたセルを別項目にする。別項目の場合は `merge_label_value_pairs` が記号をラベル、本文を値にする。記号を判定する処理がない。

## Correctness Properties

Property 1: Bug Condition - マーカー行が見出しにならず、本文と1つのリスト項目になる

_For any_ ページで、バグ条件(isBugCondition が真)が成り立つ場合、修正後の変換は、マーカーだけの行を見出しにせず、縦位置がほぼ等しく右側にある本文行と対応づけて `- 本文` の1項目として出力し、独立したマーカーのブロックを残さない。対応づけられないマーカーは、見出しにせず、ページ位置つきの警告をマーカー1つにつき1件出す。Word の手入力の記号(記号だけの段落と次の本文の段落、または記号とタブと本文の段落)と、Excel の記号セルと隣の本文セルは、探索テストで再現を確認したケースについて、`- 本文` の1項目として出力し、記号だけのブロックや(記号, 本文)のラベル/値の組を残さない。対応する本文がない記号は、そのまま残し、警告を1件出す。

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6**

Property 2: Preservation - マーカー以外の内容の出力が変わらない

_For any_ ページで、バグ条件が成り立たない場合(マーカーだけの行を含まない)、修正後の変換は修正前と同じブロック列と同じ警告を出力する。マーカーを含むページでも、マーカーと対応する本文以外のブロック(見出し、段落、表、図、`assets/<stem>/` の配置、OCR、ヘッダー/フッター除外、しおり処理)は変わらない。

Word の本物のリスト・見出し・表、Excel のラベル/値のグリッド・結合セル・表の判定、および再現しなかった Word / Excel のケースの出力も、修正前と同じである。

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12**

## Fix Implementation

### Changes Required

**File**: `src/doc2md/parsers/pdf_layout.py`

**Specific Changes**:
1. **マーカー判定**: `is_marker_only(text) -> bool` を追加する。空白を除いた文字列が、箇条書き記号1文字(`•・●○■◆▪◦‣–—-−`)のときに真。`_LIST_START` と記号の集合をそろえる。文字列は変更しない。
2. **対応づけ**: `pair_bullet_markers(items: Sequence[TextItem]) -> tuple[list[tuple[int, int]], list[int]]` を追加する。入力は Marker_Line と本文行を含む `TextItem` 列。
   - 本文行の候補条件: マーカーでない、`t.x0 >= m.x1 - 1`、縦の中心差が `0.5 * min(高さ)` 以下
   - 候補が複数ある場合は、水平距離が最小のものを選ぶ。1つの本文行には1つのマーカーだけを対応づける(一対一)
   - 戻り値は、(マーカー添字, 本文添字)の組と、対応づけられなかったマーカー添字

**File**: `src/doc2md/parsers/pdf_parser.py`

**Function**: `PdfParser._page_section`

**Specific Changes**:
3. **対応づけの組み込み**: 表内の行と除外行を取り除いた後、`add(...)` の前に `pair_bullet_markers` を呼ぶ。対応づけた組は、マーカーの x0 から本文の x1、2行の top/bottom の包含範囲を持つ1つの `TextItem` にまとめ、ペイロードを `("bullet", ln)` とする。本文の文字列とフォントサイズは本文行のものを使い、マーカーの文字は含めない。これにより、`sort_with_columns` は1つの行として扱い、マーカー列と本文列が別の段にならない。
4. **見出し判定からの除外**: 対応づけられなかったマーカー行は `heading_level_for` と `_bookmark_level` を通さず、本文行(`body`)に追加する。マーカーはそのまま段落として残り、内容は失われない。
5. **リスト項目の出力**: 組み立てループに `"bullet"` の分岐を追加する。`flush_body()` の後、`ListItem(level=0, ordered=False, runs=[TextRun(text=本文)])` を追加する。`markdown_renderer._render_list_item` が `- 本文` を出力する(変更なし)。
6. **警告**: 対応づけられなかったマーカーごとに `Warning("箇条書きの記号に対応する本文が見つかりません: 「•」", label)` を追加する。
7. **変更しないもの**: 表・図・OCR・ヘッダー/フッター除外・しおりの処理、`join_paragraph_lines`、`sort_with_columns` の本体。マーカーを含まないページは、新しい分岐に入らない。

**File**: `README.md`、`.kiro/specs/document-to-markdown-converter/`

8. **ドキュメント**: PDF の箇条書きマーカーの扱い(リスト項目化、対応づけできない場合の警告)を、該当箇所に追記する。画像・図形のマーカーが対象外であることも記す。Word / Excel を修正した場合は、その扱いも追記する。

**File**: `src/doc2md/parsers/bullet_markers.py`(新規。共有ヘルパー)

**Specific Changes**:
9. **共有ヘルパー**: マーカー記号の集合 `MARKER_CHARS`(`•・●○■◆▪◦‣–—-−`)と、純粋関数 `is_marker_only(text) -> bool`、`split_leading_marker(text) -> tuple[str, str] | None` を置く。`split_leading_marker` は、先頭が記号で、その後にタブまたは空白が1つ以上続き、本文が空でないときに(記号, 本文)を返す。それ以外は `None`。`-` や `–` は、後ろに空白がない `-5` や `–` で始まる語を誤判定しないよう、空白またはタブの区切りを必須とする。`pdf_layout.is_marker_only` はこのモジュールの関数を使い、`_LIST_START` と記号の集合を共有する。このモジュールは他のモジュールに依存しない。

**File**: `src/doc2md/parsers/docx_parser.py`(再現を確認できた場合のみ)

**Function**: `DocxParser._paragraph_blocks` と、本文の走査(`_walk_body`)

**Specific Changes**:
10. **Word: 手入力の記号**: `list_info` が `None` で、見出しでもない段落について、(a) `split_leading_marker` が一致する段落は、記号を除いた本文で `ListItem(level=0, ordered=False)` にする。(b) `is_marker_only` の段落は、直後の本文の段落(画像のみの段落でない)と結合して1つの `ListItem` にする。直後に本文の段落がなければ、段落のまま残し、警告を1件出す。(c) 本物のリスト、見出し、表、テキストボックスの処理は変えない。段落内のタブが `TextRun` に入る場合は、判定のためにテキストを連結して確認し、書式(太字・斜体・リンク)は本文側の `TextRun` を保つ。

**File**: `src/doc2md/parsers/grid_sheet.py`(再現を確認できた場合のみ)

**Function**: `_row_items`、`merge_label_value_pairs`、`flatten_sheet_text`

**Specific Changes**:
11. **Excel: 記号セル**: `_row_items` で、`is_marker_only` を満たすセルを、連結の対象にせず、次の非空セル(結合セルを含む)と対応づける。対応づけた組は、本文だけを持つ項目として、箇条書きの印をつけて返す(例: `LabelValuePair` に `bullet: bool` を追加する、または項目の種類を持たせる)。`merge_label_value_pairs` と、結果を描画する側(`xlsx_parser.py`)で、箇条書きの項目を `ListItem(level=0, ordered=False)` として出力する。記号セルだけで、隣に本文がない場合は、従来どおりの出力とし、警告を1件出す。記号セルを含まない行、結合セルの境界、`flatten_sheet_text` の出力は変えない。

## Testing Strategy

### Validation Approach

まず修正前のコードで反例を出して原因仮説を確認し、その後、修正後に性質が成り立つこと、既存の出力が変わらないことを確認する。PDF のフィクスチャは `tests/test_pdf_parser.py` の作り方に合わせる。マーカー(大きなフォントの `•`)と本文(小さなフォント)を同じ行の左右に置いたページを、テスト内で生成する。

### Exploratory Bug Condition Checking

**Goal**: 修正前のコードで不具合を示す反例を出し、原因仮説(見出し判定、段の分離、対応づけの欠如)を確認する。反証された場合は仮説を立て直す。

**Test Plan**: マーカーと本文のペアを含むページを生成して `parse_pdf` に通し、ブロック列とレンダリング結果を検査する。修正前のコードで実行し、失敗を観察する。

**Test Cases**:
1. **大きなマーカーと本文6組**: 2ページ目相当のページ。`Heading` にマーカーが含まれず、`- 本文` が6行出ること(修正前は失敗)
2. **本文と同じ大きさのマーカー**: 見出しにならなくても、マーカーが独立ブロックにならず `- 本文` になること(修正前は失敗)
3. **マーカー記号の種類**: `•` `・` `●` `■` `–` それぞれで `- 本文` になること(修正前は失敗)
4. **対応のないマーカー**: 本文のないマーカーが見出しにならず、警告が1件出ること(修正前は失敗)
5. **Word: 記号だけの段落と本文の段落**: テスト内で生成した .docx で、`•` の段落と本文の段落が `- 本文` になること(再現するか確認する)
6. **Word: タブ区切りの記号**: `•<tab>本文` の段落が `- 本文` になること(再現するか確認する)
7. **Excel: 記号セルと本文セル**: A列 `•`、B列 `本文` の行(隣り合うセルと、間に空きがあるセルの両方)が `- 本文` になること(再現するか確認する)
8. **Word / Excel の対応のない記号**: 本文のない記号の段落とセルで、内容が失われず、警告が1件出ること(再現するか確認する)

Word / Excel のテスト(5〜8)は、修正前のコードで実際に失敗するかを記録する。失敗しないケースは、再現しないものとして記録し、修正の対象から外す。

**Expected Counterexamples**:
- `## •` の見出しが出る、マーカーが本文より先にまとめて出る
- 原因候補: 見出し判定の除外条件がない、段組の読み順がマーカー列を分離する、対応づけの処理がない

### Fix Checking

**Goal**: バグ条件が成り立つすべての入力で、期待どおりの出力になることを確認する。

**Pseudocode:**
```
FOR ALL page WHERE isBugCondition(page) DO
  result := parse_pdf_fixed(page)
  ASSERT NOT exists Heading(text IS marker-only) IN result
     AND FOR ALL (m, t) IN pairedMarkers(page) :
           result contains ListItem(text = t.text)
           AND result contains no standalone block with text = m.text
     AND FOR ALL m IN unpairedMarkers(page) :
           count(warnings mentioning m) = 1
END FOR
```

### Preservation Checking

**Goal**: バグ条件が成り立たないすべての入力で、修正後の出力が修正前と同じであることを確認する。

**Pseudocode:**
```
FOR ALL page WHERE NOT isBugCondition(page) DO
  ASSERT parse_pdf_original(page) = parse_pdf_fixed(page)
END FOR
```

**Testing Approach**: 保存の確認にはプロパティベーステストを使う。入力空間全体で多数のケースを自動生成でき、手書きのテストが見落とす境界も拾えるため。

**Test Plan**: 修正前のコードで、マーカーを含まないページの出力を観察し、それを表明するプロパティテストを書く。

**Test Cases**:
1. **見出しと段落の保存**: 大きなフォントの見出しと複数行の段落が、同じレベル・同じ連結で出力される
2. **同一行内マーカーの保存**: `• 本文` が1行で抽出される場合に、従来どおり連結されず出力される
3. **表・図の保存**: 表、ラスター画像、ベクター図形を含むページで、ブロック列、図 ID、`assets/<stem>/` の配置が変わらない
4. **番号付きリスト・段組の保存**: `1. 項目` 形式の行と2段組の読み順が変わらない
5. **OCR・ヘッダー/フッター・しおりの保存**: テキストレイヤのないページ、除外行の記録、しおりの見出しが変わらない
6. **Word の保存**: 本物の箇条書き・番号付きリスト(List Bullet / `numPr`)、見出し、表、記号を含まない段落のブロック列が変わらない
7. **Excel の保存**: `項目 | 値` のグリッド、結合セル、記号を含まないシートのラベル/値の組、フォールバックのテキストが変わらない

### Unit Tests

- `is_marker_only`: 各記号、前後の空白、記号と文字の混在(偽)、空文字(偽)
- `bullet_markers.split_leading_marker`: 記号+タブ+本文、記号+空白+本文、記号だけ(`None`)、`-5` のように区切りがない語(`None`)、本文が空(`None`)
- `pair_bullet_markers`: 縦位置の許容差の境界、左側にない本文、複数候補で最近接を選ぶこと、一対一の対応
- Word / Excel の分岐(再現を確認できた場合): 手入力の記号の段落、記号セルと本文セルの対応づけ、対応のない記号の警告
- `_page_section` の分岐: 見出し除外、`ListItem` の生成、対応のないマーカーの警告とブロック

### Property-Based Tests

- 任意の個数(0〜10)のマーカーと本文の組で、`ListItem` が個数ぶん、上から下の順に出力される
- 任意のマーカーを含まないページ(見出し・段落・リストの組み合わせ)で、修正前後の出力が同一
- 任意の縦位置のずれで、許容差内なら対応づけられ、許容差を超えると警告になる

### Integration Tests

- `01_01_コースへようこそ.pdf` 相当のページを `doc2md` で変換し、Markdown に `## •` が含まれず、`- 本文` が6行出る
- 表・図を含むページとマーカーを含むページが混在する文書で、`assets/<stem>/` の配置と他ページの出力が変わらない
- 同じ入力を2回変換し、変換日時以外が同一
- Word / Excel(再現を確認できた場合): 生成した .docx / .xlsx を `doc2md` で変換し、Markdown に `- 本文` が出て、記号だけの行や `• | 本文` の組が残らない。サンプル(`pdftool-compare/samples/` の `report.docx`、`sales.xlsx`、`tests3.xlsx`)を変換し、出力が修正前と同一である
