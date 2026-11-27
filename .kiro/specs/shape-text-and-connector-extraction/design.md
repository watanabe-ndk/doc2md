# 図形テキストとコネクタ抽出 Bugfix Design

## Overview

xlsx の描画図形(`xdr:sp`、`xdr:grpSp`)内のテキストと、図形どうしをつなぐ関係(コネクタ `xdr:cxnSp`、ブロック矢印)が、doc2md の変換結果に出力されない。docx のテキストボックス(wps、DrawingML、VML)内のテキストも出力されない。Fidelity 検証は xlsx では図形テキストを期待値に含めないため、欠落を差異として報告しない。

修正方針は次のとおり。

- xlsx パーサ(`src/doc2md/parsers/xlsx_parser.py`)で、図形のテキスト・ID・種類・アンカー位置・コネクタの接続先 ID を読み取り、新しいブロック `ShapeText` と `ShapeRelation` として出力する。
- ブロック矢印は、矢印の種類と回転・反転から向きを決め、アンカー位置から両側の候補の図形を探して関係にする。追補(本書末尾の「追補: 曖昧な関係の抑止」)により、両側とも交差方向の重なりが 50% 以上の候補がちょうど1つある場合だけ出力する。曖昧な場合は関係行を出さず、警告を記録する。「不明」は出力しない。
- レンダラ(`render/markdown_renderer.py`)と記法除去(`fidelity/notation.py`)で、位置コメントと関係行を Converter_Notation として扱う。関係行を除去できるので、関係の矢印記号は期待テキストに現れない。
- 独立抽出(`fidelity/independent_extractor.py`)で、xlsx は図形テキストを期待値に加える。docx はテキストボックスの二重計上を直す。
- docx パーサ(`src/doc2md/parsers/docx_parser.py`)で、テキストボックスのテキストをアンカー段落の直後に出力する。アンカー位置を特定できないものは出力せず、警告を記録する。
- 既存の「Figure抽出失敗」警告と `figures` の扱いは変えない。

### 未決事項の決定

bugfix.md の 2.1 と 2.7 に残っていた2点を、次のとおり決める。

**(1) アンカーのセル範囲の表記(2.1)**

`xdr:from` / `xdr:to` の `col`・`row` は0始まりのセル番号、`colOff`・`rowOff` はそのセル内の EMU オフセットである。範囲は A1 形式で表し、次の規則で決める。

- 開始セルは `from` の列と行をそのまま使う(オフセットは見ない)。
- 終了セルは `to` の列と行を使う。ただし `to` のオフセットが 0 で、`to` の位置が `from` より後ろにある場合は、図形が境界で終わっているので、1つ前の列(行)を終了セルにする。列と行は別々に判定する。
- 終了セルが開始セルより前になる場合は、開始セルに揃える。
- 開始セルと終了セルが同じ場合は、`A1` のように1セルだけを書く。それ以外は `A1:B2` と書く。
- `oneCellAnchor` は `from` しかなく、終了セルを列幅なしに決められない。開始セルだけを出力する。`absoluteAnchor` はセルを持たない。位置は付けず、範囲なしで出力する。
- グループ図形の子の位置は、グループのアンカーの範囲を使う。

サンプル `tests.xlsx` の値で確認する。

| 図形 | from(col, colOff, row, rowOff) | to(col, colOff, row, rowOff) | 範囲 |
|---|---|---|---|
| 正方形/長方形 1 | 0, 561975, 11, 0 | 1, 409575, 20, 19050 | `A12:B21` |
| 矢印: 右 2 | 2, 180975, 13, 142875 | 3, 447675, 17, 114300 | `C14:D18` |
| 正方形/長方形 3 | 4, 28575, 10, 123825 | 4, 561975, 19, 142875 | `E11:E20` |

`to` のオフセットが 0 の例: `from=(col 1, colOff 0, row 2, rowOff 0)`、`to=(col 3, colOff 0, row 5, rowOff 0)` の図形は、列 B から C、行 3 から 5 を占める。範囲は `B3:C5` になる。

**(2) docx でアンカー位置を特定できない場合(2.7)**

テキストを出力しない。出力しないことを `model.warnings` に1件ずつ記録する(位置は `document`)。警告には、そのテキストボックスの先頭の文字(最大30文字)を含める。独立抽出の期待値にはそのテキストが残るので、Fidelity 検証は欠落として差異を報告し、`--strict` ではファイルが失敗になる。黙って欠落させないための二重の記録であり、3.7(実際の欠落は差異として報告する)とも一致する。

「特定できない」の判定は、次の機械的な規則で行う。本文の走査(`_walk_body`)が到達して出力した `w:txbxContent` を記録しておき、走査後に `document.xml` 内の全 `w:txbxContent`(`mc:Fallback` 配下を除く)と照合する。走査が到達しなかったものを「特定できない」とする。

## Glossary

- **Bug_Condition (C)**: 図形内テキスト、コネクタの接続先、ブロック矢印のいずれかを持つ xlsx / docx を変換するとき。出力にそれらが現れない。
- **Property (P)**: 図形テキストを位置付きで出力し、関係を「A → B」で出力し、Fidelity の期待値に図形テキストを含める。
- **Preservation**: 図形を持たない文書、画像とグラフだけの描画、既存の表・コメント・Figure 警告・決定性が変わらないこと。
- **ShapeText**: 新しい `Block`。図形またはテキストボックス内の段落(`paragraphs: list[str]`)、図形名、アンカー範囲(xlsx のみ)を持つ。
- **ShapeRelation**: 新しい `Block`。始点と終点の表示名、向き(`→` または `↔`)を持つ。
- **Leaf shape**: 描画内の `xdr:sp` と `xdr:cxnSp`。グループは入れ子の順に展開した末端の図形を指す。
- **ブロック矢印**: `prstGeom` が `rightArrow`、`leftArrow`、`upArrow`、`downArrow`、`leftRightArrow` の `xdr:sp`。
- **アンカー**: 描画の直下にある `xdr:twoCellAnchor`、`xdr:oneCellAnchor`、`xdr:absoluteAnchor`。
- **`_shape_anchors` / `_drawing_shapes`**: `xlsx_parser.py` の関数。現在は図形名と説明(`descr`)しか返さない。
- **`extract_independent_segments`**: `independent_extractor.py` の関数。パーサに依存せず原文から期待テキストを抽出する。
- **`strip_converter_notation`**: `notation.py` の関数。出力 Markdown から Converter_Notation を除いて復元テキストを作る。

## Bug Details

### Bug Condition

xlsx では、`_shape_anchors` と `_drawing_shapes` がアンカー内の最初の `xdr:cNvPr` から名前と説明だけを読む。`xdr:txBody` も `stCxn` / `endCxn` も読まず、結果は `_figures` が「Figure抽出失敗」用の `ImageRef` を作るためだけに使われる。docx では、`_run` が `w:t` などの直下の子要素だけを処理し、`w:drawing` は画像の取得にしか使わない。`mc:AlternateContent` は走査しない。テキストボックスの `w:txbxContent` は読まれない。

**Formal Specification:**
```
FUNCTION isBugCondition(X)
  INPUT: X of type SourceDocument
  OUTPUT: boolean

  RETURN hasShapeWithText(X)          // xdr:sp / grpSp 内の xdr:txBody、または docx の w:txbxContent に文字がある
      OR hasConnectorWithEndpoints(X) // xdr:cxnSp の stCxn / endCxn が図形を指す
      OR hasBlockArrowShape(X)        // rightArrow, leftArrow, upArrow, downArrow, leftRightArrow
END FUNCTION
```

### Examples

- `tests.xlsx` のシート「売上」(`xl/drawings/drawing1.xml`)。現在の出力は「> [Figure抽出失敗: 売上 #N / xlsx-s01-00N: ...]」の3行だけである。期待する追加出力は次のとおり。(注記: Markdown の失敗行は追補2で廃止。追補2の後は、Markdown に「Figure抽出失敗」の行は0行で、同じ件数の警告が `conversion_report.json` にだけ記録される)
  ```
  <!-- shape: {"range": "A12:B21", "name": "正方形/長方形 1"} -->
  AA

  <!-- shape: {"range": "E11:E20", "name": "正方形/長方形 3"} -->
  BB

  > [図形の関係: AA → BB]
  ```
  矢印「矢印: 右 2」(`rightArrow`、`C14:D18`)は、左側で最も近い図形が AA、右側で最も近い図形が BB なので「AA → BB」になる。矢印自体にテキストがないため `ShapeText` は出力しない。
- コネクタ `cxnSp` の `stCxn id="2"`、`endCxn id="4"` で、図形 2 のテキストが「開始」、図形 4 のテキストが「終了」の場合は「開始 → 終了」。図形にテキストがなければ図形名で表す。
- コネクタの `endCxn` しかない場合、または `stCxn` の ID に該当する図形がない場合は、曖昧な関係として関係行を出力せず、警告を記録する(追補で「不明 → 終了」の出力を廃止した)。
- 矢印の片側に、50% 以上重なる候補がない `rightArrow` も、同様に関係行を出力せず、警告を記録する。図形を推測で割り当てない。
- 複数段落の図形テキスト(`a:p` が2つ)は、段落の順に2行で出力する。グループ内の図形のテキストは、入れ子の順にすべて出力する。
- docx のテキストボックス「注意事項」は、アンカーの段落の直後に出力する。アンカーの段落が走査されないテキストボックスは出力せず、警告を記録する。
- エッジケース: テキストを持たず、接続先もなく、矢印でもない四角形は、何も出力しない(3.4)。

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- 図形がない xlsx、または描画が画像(`xdr:pic`)とグラフ(`xdr:graphicFrame`)だけの xlsx の出力は変わらない(3.1)。
- xlsx の通常の表、結合セルの HTML 表、コメント一覧、非表示シートの除外、数式の計算結果、方眼紙のラベルと値の組の出力は変わらない(3.2)。
- 画像データを取り出せない図形についての「Figure抽出失敗」の警告と `figures` の扱いは変わらない。図形や図の画像への描画は行わない(3.3)。
- `_figures` が作る `ImageRef` の個数と `figure_id`(`xlsx-s{sheet:02d}-{n:03d}`)は変えない。1アンカーにつき1件とする規則も、`mc:AlternateContent` 配下の図形を数えない現状の挙動も維持する。
- docx の見出し、段落、リスト、表、図、キャプション、ハイパーリンクの出力は変わらない(3.5)。特に、テキストボックス抽出のために `mc:AlternateContent` 内の `w:drawing` から図(`ImageRef`)を新しく作ることはしない。
- PDF の変換は変わらない(3.6)。
- 実際の欠落と余分な文字は、Fidelity 検証で引き続き差異になる。`conversion_report.json` の既存項目と形式は変えない(3.7)。
- 同一入力と設定での再変換は、変換日時を除いてバイト単位で同一になる。図形の出力順は描画内の出現順(グループは入れ子の順)で固定する(3.8)。

**Scope:**
次の入力は、この修正の影響を受けない。

- 図形、コネクタ、矢印、テキストボックスのいずれも持たない xlsx / docx
- PDF
- 描画内の画像とグラフ
- テキストを持たず、接続先もなく、矢印でもない図形

## Hypothesized Root Cause

1. **xlsx パーサが図形の情報を捨てている**: `_drawing_shapes` は `(name, descr)` の組だけを返す。テキスト(`xdr:txBody` の `a:p`)、図形 ID(`cNvPr/@id`)、種類(`a:prstGeom/@prst`、`cxnSp`)、アンカーの `from` / `to`、`xdr:cNvCxnSpPr` の `a:stCxn` / `a:endCxn` を読んでいない。
   - 図形の種類による分岐がなく、矢印の向きを決められない。
2. **モデルとレンダラにテキストと関係を表す場所がない**: `Block` の共用体に図形用の型がない。図形は `ImageRef` としてしか表せず、画像データなしのため「Figure抽出失敗」になる。
3. **Fidelity の期待値が図形を含まない**: `extract_xlsx_segments` は `xl/worksheets/*.xml` のセルしか読まない。図形のテキストが出力から欠けても、期待値にないので差異にならない(1.5)。
4. **docx パーサが `w:txbxContent` と `mc:AlternateContent` を読まない**: `_run` は `w:drawing` を画像としてしか扱わない。wps のテキストボックスは通常 `mc:AlternateContent` の `mc:Choice` に入っているが、`_run` はその子を走査しない。VML(`w:pict`)の `v:textbox` も読まない。
5. **docx の独立抽出が二重計上する**: `extract_docx_segments` は全 `w:p` について `p.iter(w:t)` で子孫の `w:t` を連結する。外側の段落はテキストボックス内の文字を含み、内側の段落も別に出るので、同じ文字が2回期待値に入る。`mc:Fallback`(VML 版)も加わり、3回になりうる。修正前でも差異の件数が不正確になる。
6. **位置の記法がない**: アンカーを A1 形式の範囲にする処理がなく、オフセットの扱いも決まっていなかった(上記の決定 (1))。

## Correctness Properties

Property 1: Bug Condition - 図形テキストと関係の出力

_For any_ xlsx / docx で、バグ条件が成り立つ(isBugCondition が true)場合、修正後の変換 SHALL 次のすべてを満たす。(a) 図形内のテキストを変更せずに、xlsx ではアンカーの A1 形式の範囲とともに、出現順(グループは入れ子の順)で出力する。複数段落は順序と区切りを保つ。(b) `stCxn` / `endCxn` を持つコネクタは「始点 → 終点」で、ブロック矢印は厳格な規則(追補の Property 3)を満たすときだけ「A → B」(`leftRightArrow` は「A ↔ B」)で出力する。対応が決まらない関係は出力せず、警告を記録する。「不明」は出力しない。(c) xlsx の Fidelity 期待テキストに図形のテキストを含める。関係の矢印記号は含めない。出力から図形のテキストが欠けた場合は、欠落として差異を報告する。(d) 既存の「Figure抽出失敗」警告を同じ条件と形式で出力し続ける。(e) docx のテキストボックスは、アンカー段落の直後に段落の順で出力する。アンカー位置を特定できないものは出力せず、警告を記録する。

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7**

Property 2: Preservation - 図形を含まない入力の出力

_For any_ 入力で、バグ条件が成り立たない(isBugCondition が false)場合、修正後の変換 SHALL 修正前と同じ結果(変換日時を除きバイト単位で同一の Markdown と、同一の `conversion_report.json`)を出力する。xlsx の表・コメント・方眼紙・非表示シート、画像とグラフ、docx の本文と図、PDF の出力を保つ。Fidelity の差異の判定結果(実際の欠落と余分な文字の報告、`--strict` の挙動)も変わらない。

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9**

## Fix Implementation

### Changes Required

Assuming our root cause analysis is correct:

**File**: `src/doc2md/model.py`

1. **新しいブロック型を追加する**
   - `ShapeText(name: str, paragraphs: list[str], range: str | None = None)`。`range` は xlsx のアンカー範囲(A1 形式)、docx では `None`。
   - `ShapeRelation(source: str | None, target: str | None, direction: Literal["→", "↔"])`。`None` は旧仕様の「不明」を表す。追補後のパーサは `None` を持つ関係を作らないが、後方互換のため型は変えず、レンダラは `None` を従来どおり「不明」と出力できる状態を保つ。
   - `Block` の共用体に両方を加える。

**File**: `src/doc2md/parsers/xlsx_parser.py`

**Function**: `_shape_anchors`、`_drawing_shapes`、`_sheet`、`_figures`

1. **描画の読み取りを拡張する**
   - 新しい `_parse_drawing(root) -> DrawingContent` を追加する。`DrawingContent` は次の2つを持つ。
     - `figures: list[tuple[str, str]]`: 現在の `_drawing_shapes` と同じ内容(名前と説明)。`_drawing_shapes` はこれを返す薄いラッパとして残す。
     - `shapes: list[LeafShape]`: 末端図形を出現順に並べたもの。
   - `LeafShape` は `id`(`cNvPr/@id`)、`name`、`kind`(`shape` / `connector`)、`prst`、`paragraphs`、`anchor`(`from` と `to` の列・行・オフセット、またはなし)、`st_id`、`end_id` を持つ。
   - アンカーの子として `mc:AlternateContent` がある場合は `mc:Choice` を読み、`mc:Fallback` は読まない。この経路の図形はテキストと関係の抽出にだけ使い、`figures` には加えない(Figure の個数を変えないため)。
   - `xdr:grpSp` は子の `xdr:sp`、`xdr:cxnSp`、入れ子の `xdr:grpSp` を文書順に展開する。子の位置はグループのアンカーを使う。
   - `xdr:pic` と `xdr:graphicFrame` は読み飛ばす。

2. **テキストを取り出す**
   - `xdr:sp/xdr:txBody` の `a:p` ごとに、`a:r/a:t` と `a:fld/a:t` を連結し、`a:br` は `"\n"` にする。文字は変更しない(strip・正規化なし)。
   - 空の段落は `paragraphs` に入れない。したがってテキストのない図形は `paragraphs == []` で、`ShapeText` を出力しない。
   - `_shape_anchors` の戻り値を `dict[str, DrawingContent]` にする(シート名 → 描画)。同じシートに複数の描画があれば、`figures` と `shapes` をそれぞれ連結する。ID による接続先の解決は描画ごとに行う。

3. **範囲を A1 形式にする**
   - `_anchor_range(frm, to)` を追加する。上記の決定 (1) の規則を実装する。

   ```
   FUNCTION anchorRange(frm, to)
     INPUT: frm = (col, colOff, row, rowOff), to = (col, colOff, row, rowOff) または なし
     OUTPUT: string または なし

     IF frm が なし THEN RETURN なし                       // absoluteAnchor
     c0 ← frm.col ; r0 ← frm.row
     IF to が なし THEN RETURN a1(c0, r0)                  // oneCellAnchor
     c1 ← to.col ; r1 ← to.row
     IF to.colOff = 0 AND c1 > c0 THEN c1 ← c1 - 1
     IF to.rowOff = 0 AND r1 > r0 THEN r1 ← r1 - 1
     IF c1 < c0 THEN c1 ← c0
     IF r1 < r0 THEN r1 ← r0
     IF c0 = c1 AND r0 = r1 THEN RETURN a1(c0, r0)
     RETURN a1(c0, r0) + ":" + a1(c1, r1)
   END FUNCTION
   ```

   `a1(col, row)` は `openpyxl.utils.get_column_letter(col + 1) + str(row + 1)` とする。

4. **関係を解決する**(**追補により置き換え済み**: 以下の「最も近い図形」と「不明」の規則は廃止した。現行の規則は末尾の「追補: 曖昧な関係の抑止」を参照する)
   - `_resolve_relations(shapes) -> list[ShapeRelation | None]` を追加する(出現順に1件ずつ)。
   - 表示名は、図形にテキストがあれば段落を空白で連結し改行を空白にした文字列、なければ図形名とする(関係行内の表記であり、本文としての出力ではない)。
   - コネクタ(`cxnSp`)は、`st_id` と `end_id` を同じ描画内の `id` で引く。両方が `None` の場合は何も出力しない。片方だけが解決できた場合、他方は `None`(不明)にする。向きは常に `→`(始点 → 終点)とし、矢じり(`headEnd` / `tailEnd`)は解釈しない。
   - ブロック矢印は、次の規則で最も近い図形を探す。候補は、ブロック矢印とコネクタ以外のすべての図形である。
     - 位置を数値にする近似は、`x = col + colOff / 609600`(既定の列幅 64px の EMU)、`y = row + rowOff / 190500`(既定の行高 20px の EMU)とする。ID 参照のない矢印の推定にだけ使う概算であり、列幅と行高の実値は使わない。
     - `rightArrow`: 始点 A は、矢印より左(`cand.to_x <= arrow.to_x` かつ `cand.from_x < arrow.from_x`)にあり、縦方向の範囲が矢印と重なる候補のうち、`arrow.from_x - cand.to_x` が最小のもの。終点 B は、矢印より右(`cand.from_x >= arrow.from_x` かつ `cand.to_x > arrow.to_x`)にあり、縦方向が重なる候補のうち、`cand.from_x - arrow.to_x` が最小のもの。
     - `leftArrow`: 始点と終点を `rightArrow` の逆にする。
     - `downArrow`: 始点 A は上側、終点 B は下側で、横方向の範囲が重なるもの。`upArrow` は逆にする。
     - `leftRightArrow`: 左(上)を A、右(下)を B とし、向きは `↔`。
     - 距離が等しい候補は、出現順の早いものを選ぶ。一致する候補がない側は `None`(不明)にする。
   - グループ内の図形は、グループのアンカーを共有するため位置による区別がつかず、同じグループ内の兄弟は始点・終点の候補にならない(「不明」になる)。コネクタの ID による解決は影響を受けない。
   - 両側とも `None` のブロック矢印は、何も出力しない(関係が分からないため)。

5. **ブロックを出力する**
   - `_sheet` が `_figures` の後(コメント一覧の前)に、描画内の出現順で `ShapeText` と `ShapeRelation` を `blocks` に加える。図形ごとに、テキストがあれば `ShapeText`、コネクタか矢印であれば `ShapeRelation` の順とする。
   - `_figures` は `DrawingContent.figures` を使い、現在と同じ `ImageRef` を作る。

**File**: `src/doc2md/render/markdown_renderer.py`

**Function**: `_render_block`

1. **ShapeText の出力形式**
   - 1行目に位置コメントを出力する。`_comment("shape", {"range": "A12:B21", "name": "..."})`。`range` が `None` のときはキーを省き、`name` も空ならコメントを省く。
   - 続けて、段落ごとに1行(`a:br` による改行は行内の改行のまま)を、そのまま出力する。Markdown の強調・リンクの記号化は行わない。

2. **ShapeRelation の出力形式**
   - 1行の引用 `> [図形の関係: A → B]`。`None` の側は後方互換のため `不明` と出力する(追補後のパーサは `None` を渡さない)。`leftRightArrow` は `↔`。
   - 表示名に改行があれば空白にして1行にする(`_one_line`)。

**File**: `src/doc2md/fidelity/notation.py`

**Function**: `strip_converter_notation`

1. **関係行を除去する**
   - `_PLACEHOLDER_LINE` の正規表現に `図形の関係` を加える。関係行は復元テキストから全体が除かれるので、矢印記号も図形名の重複も期待値と比較されない。
2. **方眼紙の区切りから図形テキストを除外する**
   - `strip_grid_label_separator=True` のとき、各行の最初の「: 」を除去する。図形テキストの行は期待値側で同じ除去をしないため、この処理を避ける。`<!-- shape: ... -->` コメントの次の行から、次の空行までを図形テキストとして扱い、区切りの除去をしない。空の段落は出力しないので、図形テキスト内に空行はできない(`a:br` が連続した場合を除く。その場合は、この処理が空行以降で効くのが唯一の影響である)。

**File**: `src/doc2md/fidelity/independent_extractor.py`

1. **xlsx に図形テキストを加える**
   - 新しい `_sheet_shape_texts(zf, sheet_path)` を追加する。シートの `.rels` から `/drawing` の関係を辿り、描画 XML を読む。パーサの関数は呼ばない。
   - 描画内の全 `xdr:sp/xdr:txBody`(`mc:Fallback` 配下を除く)について、`a:p` ごとに `a:t` を連結し(`a:br` は `"\n"`)、空でない段落を文書順に並べる。
   - `extract_xlsx_segments` は、各シートの値の列の後ろに、この段落の列を加える。復元側もセルの表の後に図形テキストが並ぶので、順序が合う。
2. **docx の二重計上を直す**
   - `extract_docx_segments` は、各 `w:p` の本文を、その段落自身の `w:t` だけにする。`w:txbxContent` の子孫と `mc:Fallback` 配下は、外側の段落の本文に含めない。内側の段落は `root.iter(w:p)` が別の段落として拾う。`mc:Fallback` 配下の段落は読み飛ばす。
   - テキストボックスを持たない文書では、結果は修正前と同じである。

**File**: `src/doc2md/parsers/docx_parser.py`

**Function**: `_run`、`_paragraph`、`_table`、`_parse`

1. **テキストボックスを集める**
   - `_run` で、`w:drawing`、`mc:AlternateContent` の `mc:Choice` 直下の `w:drawing`、`mc:Fallback` 外の `w:pict` から、最も外側の `w:txbxContent` を集める。`mc:Fallback` 配下は読まない(VML の重複を避ける)。画像の扱い(`_drawing` と `_pict`)は変えない。`AlternateContent` から新しい `ImageRef` を作らない。
   - 各 `w:txbxContent` について、`txbxContent.iter(w:p)` の順に、`w:t`・`w:tab`・`w:br` を段落自身の分だけ連結し、空でない段落を `paragraphs` に入れる。入れ子のテキストボックスの段落も、この走査が文書順に拾う。
   - 図形名は、`wp:docPr/@name` か `v:shape/@id` から得る。なければ空。
   - 取り出した `w:txbxContent` を、出力済みの集合(要素の `id()`)に記録する。
2. **出力位置**
   - `inline_items` の戻り値に `ShapeText` を含める。`_paragraph` は、その段落のブロック(見出し、リスト項目、段落)を出した直後に、`ShapeText` を `out` へ追加する。画像のように段落を分割しない(独立抽出の順序と合わせるため)。
   - 表のセル内のテキストボックスは、セル本文(`"\n".join(texts)`)の、そのセルの段落の直後に、段落を行として加える。表の外へは出さない。
3. **特定できないテキストボックスの警告**
   - `_parse` で本文の走査後に、`document.xml` 内の全 `w:txbxContent`(`mc:Fallback` 配下を除く、入れ子を除く最も外側のもの)のうち、出力済みの集合にないものを求める。該当するものについて、`ctx.warnings` に `Warning(message="テキストボックス内のテキストを出力できません: 本文中のアンカー位置を特定できませんでした(先頭: ...)", location="document")` を加える。テキストは出力しない。
   - ヘッダーとフッターのテキストボックスは、`document.xml` の外にあり、期待値にも含まれないため、この修正の対象外である。

**File**: `README.md`、`.kiro/specs/document-to-markdown-converter/`(`requirements.md`、`design.md`、`tasks.md`)

1. **ドキュメントを同じ変更内で更新する(2.18)**
   - `README.md`: 特長に、xlsx の図形テキストと関係、docx のテキストボックスを出力することを書く。既知の制約には、次を追記する。図形と矢印は画像化しない。ブロック矢印の関係は位置からの推定で、厳格な規則(両側に重なり 50% 以上の候補がちょうど1つ)を満たすときだけ出力し、曖昧なものは出力せず `conversion_report.json` に警告する(「不明」は出力しない)。コネクタの矢じりの向きは解釈せず、常に「始点 → 終点」とする。docx のテキストボックスで本文中のアンカーを特定できないものは、出力せず警告する。既知の制約として記載済みで、解消した事項はない(現在の `README.md` に図形に関する制約の記載はない)。
   - `document-to-markdown-converter/requirements.md`: 要件9.6(図形内テキスト)に、xlsx の図形とコネクタを加える。
   - `document-to-markdown-converter/design.md`: 335〜336 行付近の Figure 抽出の記述と、351 行付近の図形内テキストの記述に、`ShapeText`・`ShapeRelation` と出力形式、Fidelity 期待値への追加を加える。
   - `document-to-markdown-converter/tasks.md`: 194 行付近の「図形は `FigureRef` として収集する」に、図形テキストと関係の出力を加える。

## Testing Strategy

### Validation Approach

The testing strategy follows a two-phase approach: first, surface counterexamples that demonstrate the bug on unfixed code, then verify the fix works correctly and preserves existing behavior.

### Exploratory Bug Condition Checking

**Goal**: Surface counterexamples that demonstrate the bug BEFORE implementing the fix. Confirm or refute the root cause analysis. If we refute, we will need to re-hypothesize.

**Test Plan**: 実サンプル `tests.xlsx`(`..\pdftool-compare\samples\tests.xlsx`)と同じ構造の描画を持つ最小の xlsx を、テストで zip から組み立てる(openpyxl は図形を書けない)。docx も同様に `document.xml` を組み立てる。これらを修正前のコードで変換し、出力と Fidelity の差異を確認する。

**Test Cases**:
1. **図形テキストの欠落(xlsx)**: 「AA」「BB」の四角形を持つ描画を変換し、出力に「AA」「BB」があることを確認する (will fail on unfixed code)
2. **ブロック矢印の関係(xlsx)**: `rightArrow` が AA と BB の間にある描画で、「AA → BB」があることを確認する (will fail on unfixed code)
3. **コネクタの接続先(xlsx)**: `stCxn` / `endCxn` を持つ `cxnSp` で、関係が出ることを確認する (will fail on unfixed code)
4. **Fidelity の見逃し(xlsx)**: 図形テキストが期待値に含まれ、欠落させると差異になることを確認する (will fail on unfixed code)
5. **テキストボックス(docx)**: wps(`mc:AlternateContent`)、DrawingML、VML のテキストボックスのテキストが出ることを確認する (will fail on unfixed code)
6. **二重計上(docx)**: 独立抽出でテキストボックスの文字が1回だけ現れることを確認する (will fail on unfixed code)
7. **グループ図形と複数段落**: 入れ子のグループと2段落のテキストを確認する (will fail on unfixed code)

**Expected Counterexamples**:
- 出力に図形テキストも関係行もなく、「Figure抽出失敗」の行だけが出る。Fidelity の差異は0件になる。
- 原因として、`_drawing_shapes` が `xdr:txBody` と `stCxn` / `endCxn` を読まないこと、`_run` が `w:txbxContent` を読まないこと、`extract_xlsx_segments` が描画を読まないことが考えられる。
- 仮説と異なる結果が出た場合は、`mc:AlternateContent` の `mc:Choice` に入った図形の読み取りと、`oneCellAnchor` / `absoluteAnchor` の扱いを再確認する。

### Fix Checking

**Goal**: Verify that for all inputs where the bug condition holds, the fixed function produces the expected behavior.

**Pseudocode:**
```
FOR ALL X WHERE isBugCondition(X) DO
  result := convert'(X)
  ASSERT shapeTextEmittedWithPosition(result)
     AND connectorRelationsEmitted(result)
     AND blockArrowDirectionInferred(result)
     AND shapeTextIncludedInFidelityExpected(result)
     AND figureFailureWarningKept(result)
END FOR
```

### Preservation Checking

**Goal**: Verify that for all inputs where the bug condition does NOT hold, the fixed function produces the same result as the original function.

**Pseudocode:**
```
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT convert(X) = convert'(X)
END FOR
```

**Testing Approach**: Property-based testing is recommended for preservation checking because:
- It generates many test cases automatically across the input domain
- It catches edge cases that manual unit tests might miss
- It provides strong guarantees that behavior is unchanged for all non-buggy inputs

**Test Plan**: 修正前のコードで、図形を持たない文書と、画像・グラフだけの描画を変換し、出力(変換日時を除く)と `conversion_report.json` を記録する。その後、修正後のコードの出力と一致することを確認するテストを書く。

**Test Cases**:
1. **表とコメントの保存**: 既存の `tests/test_xlsx_parser.py` の入力(通常の表、結合セル、コメント、非表示シート、方眼紙)で出力が変わらない
2. **画像とグラフだけの描画の保存**: `xdr:pic` と `xdr:graphicFrame` だけの描画で、`figures` と出力が変わらない
3. **テキストなし・接続なしの図形の保存**: テキストなしの四角形は何も出力せず、「Figure抽出失敗」は従来どおり出る
4. **docx の保存**: 見出し、リスト、表、図、ハイパーリンクを持つ docx(テキストボックスなし)で、Markdown と独立抽出の結果が変わらない
5. **決定性**: 同じ入力を2回変換し、変換日時を除いてバイト単位で一致する

### Unit Tests

- `_anchor_range`: サンプルの3図形(`A12:B21`、`C14:D18`、`E11:E20`)、`to` のオフセットが0の場合(`B3:C5`)、1セル(`A1` 形式)、終了が開始より前になる場合、`oneCellAnchor`、`absoluteAnchor`
- テキスト抽出: 複数段落、`a:br`、`a:fld`、空の段落、グループの入れ子、`mc:AlternateContent` の `mc:Choice` / `mc:Fallback`
- 関係の解決: コネクタ(両端、片端、存在しない ID)、5種類のブロック矢印(向き、最も近い図形、距離が等しい場合、該当なし)、テキストなしの図形名による表記
- レンダラ: `ShapeText` と `ShapeRelation` の出力形式、`range` なしの場合
- `strip_converter_notation`: 関係行の除去、方眼紙シートでの図形テキストの「: 」の保持
- 独立抽出: xlsx の図形テキスト、docx の二重計上の解消、`mc:Fallback` の除外
- docx: wps / DrawingML / VML のテキストボックス、表のセル内、アンカーを特定できないテキストボックスの警告と非出力

### Property-Based Tests

- 任意のアンカー(`from` / `to` の列・行・オフセット)で、`_anchor_range` の結果が有効な A1 範囲になり、開始セルが終了セル以前である
- 任意のテキストの図形(文字は変更しない)で、変換結果の復元テキストと独立抽出の期待値が一致し、Fidelity の差異が0件になる
- 任意の図形の配置で、ブロック矢印の始点と終点が、矢印の向きの側にある図形から選ばれる(反対側の図形を選ばない)
- 任意の図形を持たない文書で、修正前後の出力が一致する

### Integration Tests

- `tests.xlsx` 相当の描画を、CLI の変換から Fidelity 検証まで通す。期待する出力は、AA と BB の2つの `ShapeText`、「AA → BB」の1行、「Figure抽出失敗」の3行であり、Fidelity の差異は0件(注記: Markdown の失敗行は追補2で廃止。追補2の後は、Markdown に「Figure抽出失敗」の行は0行で、同じ件数の警告が `conversion_report.json` にだけ記録される)
- 図形テキストを出力から意図的に削除した場合に、Fidelity が欠落を報告し、`--strict` でファイルが失敗する
- 非表示シートの図形が出力にも期待値にも含まれない
- 図形とコメント、表が同じシートにある場合の出力順(表、Figure、図形、コメント)
- docx のテキストボックスを変換して Fidelity の差異が0件になる。アンカーを特定できないテキストボックスでは、警告が1件記録され、Fidelity が欠落を報告する

## 追補: 曖昧な関係の抑止

### 背景

`tests3.xlsx`(シート「売上」)で、初回の修正が誤った関係を出力した。図形は AA(`A12:B21`)、「矢印: 右 2」(列2〜3、行13〜17)、BB(`E11:E20`)、「矢印: 右 4」(`C20:D25`、列2〜3・行19〜24)、CC(`C27:D36`)で、コネクタはない。初回の規則は縦方向に少しでも重なる図形を候補にするため、「矢印: 右 4」(AA・BB と行1〜2つ分しか重ならない)から「AA → BB」を出力し、同じ行が2回出た。「矢印: 右 4」は AA・BB の下、CC の上にあり、意図が決められない。

利用者の判断は、精度を再現率より優先することである(医療分野の業務フロー図が中心)。曖昧な関係は Markdown に出力せず、`conversion_report.json` の既存の警告に記録して、変換を続ける。`--strict` でも失敗にしない。

### 設計判断

| 項目 | 決定 | 理由 |
|---|---|---|
| 曖昧な関係の扱い | 関係行を出力しない。警告を1件記録する | 誤った関係は、欠けた関係より業務フローの読み違いを起こしやすい |
| 警告の置き場所 | 既存の `ctx.warnings`(`Warning(message, location)`)。新しいログファイルは作らない | 既存の `conversion_report.json` の形式を変えない |
| `--strict` | 失敗にしない | 関係行は Converter_Notation で、Fidelity の期待値と比較しない。警告の追加は Fidelity の差異ではない |
| 「不明」の出力 | 廃止する | 曖昧な関係を出力しない方針と矛盾するため |
| 距離による選択 | 廃止する(最も近い図形を選ばない) | 候補が1つに決まらない場合は曖昧とする |

### 規則

**コネクタ(`cxnSp`)**

- `stCxn` と `endCxn` の ID が両方とも描画内の図形に解決できる場合は、従来どおり「始点 → 終点」を出力する。
- `stCxn` と `endCxn` のどちらもない場合は、関係ではない(装飾の線)として、出力も警告もしない。この判断は初回の仕様と同じである。
- `stCxn` または `endCxn` が1つでもあり、一方でも解決できない場合は、曖昧とする。関係行を出力せず、警告を1件記録する。

**ブロック矢印(`rightArrow`、`leftArrow`、`upArrow`、`downArrow`、`leftRightArrow`)**

1. **向きを決める**。`xdr:spPr/a:xfrm` の `rot`(60000分の1度)、`flipH`、`flipV` を `LeafShape` に読み込む。基本の向きは、`rightArrow` は右、`leftArrow` は左、`upArrow` は上、`downArrow` は下、`leftRightArrow` は左右の両方向とする。向きは、図形の枠の中で反転(`flipH` は左右、`flipV` は上下)を先に適用し、次に `rot` だけ時計回りに回転して決める。
   - `rot` を 21600000 で割った余りを正規化し、5400000(90度)の倍数でない場合は曖昧とする。
   - `leftRightArrow` は、軸(水平または垂直)だけを決める。反転しても向きは変わらない。軸の一方の端を始点側、もう一方を終点側とし、関係の向きは `↔` とする。始点と終点の順は、左(上)を A、右(下)を B とする。
   - 90度または270度の回転では、軸が水平と垂直で入れ替わる。
2. **矢印の見た目の範囲を決める**。アンカーの範囲(初回の設計の近似、`x = col + colOff / 609600`、`y = row + rowOff / 190500`)から、矢印の見た目の矩形を求める。90度または270度の回転では、中心を保ったまま幅と高さを入れ替える。候補の図形の矩形は、回転せずにアンカーの範囲をそのまま使う。
3. **候補を決める**。候補は、ブロック矢印とコネクタ以外のすべての図形である。向きの軸に沿った側ごとに、次を満たす図形を選ぶ。
   - 位置: 軸に沿って、矢印の外側にある。水平なら、右向きの矢印の始点側は `cand.to_x <= arrow.from_x`(候補の右端が矢印の左端以下)、終点側は `cand.from_x >= arrow.to_x`(候補の左端が矢印の右端以上)とする。垂直なら y について同様にする。
   - 重なり: 交差軸の重なりの長さが、矢印の交差軸の長さの 50% 以上である。水平な矢印の交差軸は縦で、`overlap_y = min(cand.to_y, arrow.to_y) - max(cand.from_y, arrow.from_y)`、`overlap_y >= 0.5 * (arrow.to_y - arrow.from_y)` を判定とする。矢印の交差軸の長さが 0 以下の場合は曖昧とする。
   - 同じグループ内の兄弟は候補にしない(初回と同じ)。
4. **一意性を判定する**。始点側、終点側のそれぞれで、候補がちょうど1つであれば採用する。0個または2個以上(重なりの大きさが同じかどうかを問わず、条件を満たす候補が複数ある)の場合は曖昧とする。距離で1つに絞らない。
5. **出力する**。両側が採用できた場合だけ、`ShapeRelation(source, target, direction)` を作る。それ以外は曖昧とし、関係行を出力せず、警告を記録する。

`tests3.xlsx` での確認:

| 矢印 | 縦の重なり | 始点側の候補 | 終点側の候補 | 結果 |
|---|---|---|---|---|
| 矢印: 右 2(行13〜17、約5行分) | AA(行11〜20)と BB(行10〜19)は矢印の行を覆う。重なり 100% | AA | BB | 「AA → BB」を出力する |
| 矢印: 右 4(行19〜24、約6行分) | AA と BB は行19〜20(約1〜2行分)で、50% 未満 | なし | なし | 曖昧。関係行なし、警告1件 |

CC(行26〜35)は「矢印: 右 4」と行が重ならず、矢印と同じ列の下にあるため、左右の候補ではない。

### 重複の除去

シートごとに、`(source, target, direction)` が同じ関係を2回目以降は出力しない。最初の出現位置に1回だけ出力する。表示名が同じ別々の図形(例: テキストが同じ2つの四角形)から成る関係も、表示名が同じなら重複として扱う(出力は表示名だけで決まるため)。重複の除去は、警告の件数に影響しない。曖昧な矢印・コネクタごとに、警告は1件である。

### 警告

- 文言: `図形の関係を特定できません: {表示名} ({範囲})`。例: 「図形の関係を特定できません: 矢印: 右 4 (C20:D25)」。範囲がない(`absoluteAnchor`)場合は、括弧と範囲を省く。表示名はコネクタと矢印の図形名を使う(テキストがあれば初回の表示名の規則に従う)。
- 位置(`location`): シート名。
- 数と順序: 曖昧な矢印・コネクタごとに1件。描画内の出現順で固定する(決定性)。
- 変換は続け、終了コードに影響しない。`--strict` でも失敗にしない。Fidelity の期待値と差異の判定は変えない。

### 変更箇所

**File**: `src/doc2md/parsers/xlsx_parser.py`

1. `LeafShape` に `rot`(整数、既定 0)、`flip_h`、`flip_v`(真偽値、既定 偽)を加える。`_parse_drawing` が `xdr:spPr/a:xfrm` の属性から読む(`xdr:grpSpPr` は読まない)。
2. `_arrow_relation(arrow, shapes)` を、上記の規則(向き、見た目の範囲、50% の重なり、各側で候補が1つ)に書き換える。戻り値は、成功なら `ShapeRelation`、曖昧なら `None` とする。距離による選択と、`None`(不明)の側を持つ `ShapeRelation` を作る処理は削除する。
3. `_resolve_relations` は、コネクタの片側不明も曖昧とし、曖昧な図形の一覧を警告の材料として返す(例: `tuple[list[ShapeRelation], list[LeafShape]]`)。重複する関係を除く。
4. `_sheet` は、曖昧な図形ごとに `Warning` を `ctx.warnings` に加える。位置はシート名。

**File**: `src/doc2md/render/markdown_renderer.py`

- 「不明」の出力は残す(後方互換のため)。パーサは `None` を持つ `ShapeRelation` を作らなくなるので、通常は使われない。既存のレンダラのテストは変えない。

**File**: `README.md`、`.kiro/specs/document-to-markdown-converter/`

- README の既知の制約から「見つからない側は『不明』と出力する」を削除し、厳格な規則と警告の記述に置き換える。既存仕様に「不明」の記述があれば、同様に更新する。

### 追補の正しさの性質

Property 3: Bug Condition(追補) - 曖昧な関係の抑止

_For any_ xlsx で、コネクタまたはブロック矢印の関係が曖昧である(isAmbiguousRelation が true)場合、変換 SHALL その関係の関係行を出力せず、`conversion_report.json` の `warnings` に、その矢印またはコネクタについての警告を1件だけ記録し、変換を成功させる(`--strict` でも失敗にしない)。「不明」を含む関係行を出力しない。`tests3.xlsx` では、「> [図形の関係: AA → BB]」が1行だけで、「矢印: 右 4」の警告が1件になる。

**Validates: Requirements 1.7, 1.8, 1.9, 2.8, 2.9, 2.10, 2.11**

Property 4: Preservation(追補) - 曖昧でない関係と周辺の出力

_For any_ 入力で、関係が曖昧でない(isAmbiguousRelation が false)場合、修正後の変換 SHALL 関係行を、重複の除去を除いて追補前と同じに出力する。図形テキスト、位置コメント、「Figure抽出失敗」の警告、表、コメント、docx、PDF の出力、および Fidelity の判定は変わらない。`tests.xlsx` の出力は変わらず、「AA → BB」は1回である。同一入力の再変換は、変換日時を除いてバイト単位で同一である。

**Validates: Requirements 3.10, 3.11, 3.12**

### 追補のテスト方針

- **探索テスト**(追補前のコードで失敗する): `tests3.xlsx` と同じ構造の描画(AA、右 2、BB、右 4、CC)を zip から組み立てて変換し、関係行が1行だけであること、「矢印: 右 4」の警告が1件あること、AA・BB・CC のテキストと「Figure抽出失敗」の件数が変わらないことを表明する。追補前のコードでは、関係行が2行になるため失敗する。
- **保存のテスト**(追補前のコードで成功する): `tests.xlsx` 相当の描画で、関係行が「AA → BB」の1回であること。矢印を持たない描画の出力と、決定性。
- **単体テスト**: 重なりが 50% ちょうど / 未満、候補が2つ(曖昧)、候補が0個、`rot` が 90 / 180 / 270 度と非直交(例: 45度)、`flipH` / `flipV`、`leftRightArrow` の `↔`、コネクタの片側不明(警告、出力なし)、重複の除去(警告の件数は変えない)、警告の文言と位置、`--strict` で失敗にならないこと。
- **プロパティテスト**: 任意の配置で、出力された関係の始点と終点は、各側でちょうど1つの 50% 以上の重なりを持つ図形である。曖昧な矢印の数と警告の数が一致する。出力の関係行に重複がなく、「不明」を含む行がない。

## 追補2: Figure抽出失敗の行を Markdown に出さない

### 背景と方針

初回の修正と追補では、画像データを取り出せない図形について、Markdown に「> [Figure抽出失敗: ...]」の行を残し、同じ内容を `conversion_report.json` の警告にも記録していた。利用者の判断により、Markdown には確定した内容だけを出力する。失敗行は docx、pdf、xlsx のすべてで(図形、グラフ、実際の画像の失敗を問わず)出力しない。失敗は警告にだけ記録する。この方針は、初回と追補の本書の記述のうち、Markdown に「Figure抽出失敗」の行が出るとしている部分(Overview の「既存の『Figure抽出失敗』警告」、Examples の出力例、Integration Tests の「『Figure抽出失敗』の3行」、追補の「Figure抽出失敗の警告(5件)」の Markdown 上の行)を置き換える。警告(レポート)の記述は有効のままである。

### 調査結果(コードの確認)

| 項目 | 確認した内容 | 決定 |
|---|---|---|
| 失敗行の生成元 | `figures/extractor.py` の `extract_figures` が、`_encode` の `FigureExtractionError` を捕捉し、`Placeholder(reason_category="figure_extraction_failed", location="{container} #{order}", description="{figure_id}: {reason}")` を作って `replacements[id(rep)]` に入れる。`render/markdown_renderer.py` の `_render_placeholder` が `> [Figure抽出失敗: {location} / {description}]` にする | `extract_figures` で `Placeholder` を作らない |
| 警告の生成元 | 同じ分岐で `result.failures` に `ReportEntry("Figure抽出失敗 ({figure_id}, 位置: {location}): {reason}")` を追加する(1つの失敗図につき1件。グループ化された図は代表1件) | 変えない |
| `Placeholder` の他の用途 | `pdf_parser.py` の Scanned_Page(OCR 未適用)が `reason_category="other"`(ラベル「出力不可」)で使う。`reason_category="text_unrenderable"`(ラベル「テキスト出力不可」)は `model.py` と `_PLACEHOLDER_LABELS` にある。`figure_extraction_failed` 以外は、図の失敗ではなく、本文のページやテキストを出力できない別の種類である | 対象外。`Placeholder` 型、`_render_placeholder`、`_PLACEHOLDER_LABELS` は削除しない。コードが示す範囲では、図の失敗とは別の種類であり、同列に扱わない |
| 記法除去 | `notation.py` の `_PLACEHOLDER_LINE` は `Figure抽出失敗|テキスト出力不可|出力不可|図形の関係` の行を除去する | 変えない(以前の出力との互換と、`Placeholder` の描画の単体テストのため) |
| 位置コメント | `figure-id`、`figure-position`、`figure-context-before`、`figure-context-after` のコメントは `_render_image` が `ImageRef` を描画するときにだけ出る。失敗した `ImageRef` は置換で取り除かれる | `Placeholder` を作らなければ孤立するコメントは出ない。取り除く対象は `ImageRef` だけで、コメントの個別処理は不要 |
| 失敗した図が残る場所 | `model.figures` は `kept`(成功した図)だけに更新される。Vision(`orchestrator.py` の `figure_ids`)とチャンク(`chunker.py` の `_captions`)は、成功した図と、セクション内の `ImageRef` を見る | 失敗した図は `ImageRef` が取り除かれるので、Vision の説明文も、チャンクのキャプション参照も作られない。変更不要 |
| キャプション | `apply_figure_context`(`figures/context.py`)が採用した直後の段落を `section.blocks` から取り除き `ImageRef.caption` に写す。失敗時は `extract_figures` が `Placeholder` の直後に `Paragraph([TextRun(rep.caption)])` を復元している(`doc2md-conversion-quality-fixes` のタスク 3.2) | 復元を削除する。採用時に段落が取り除かれているので、失敗した図のキャプションは Markdown から消える。消えたキャプションは `exclusions` に記録し、Fidelity の期待テキストから差し引く(下記「キャプションの記録と Fidelity」) |
| Fidelity の独立抽出 | `extract_docx_segments` は全 `w:p` の本文(キャプション段落を含む)を、`extract_pdf_segments` は pypdf の `extract_text()` を、位置(docx は `document`、pdf は `page N`)ごとに返す。キャプションは原文テキストとして期待側にある | 差し引かないと、キャプションが Markdown にないため `missing` になり、`--strict` が失敗する。差し引きが必要 |
| 既存の差し引きの仕組み | `orchestrator.py` の `fidelity` は、`model.exclusions` のうち `hidden_sheet` の位置の独立抽出を丸ごと除き(`excluded_ranges` に記録)、`header`・`footer` の `excerpt` を、同じ位置の独立抽出テキストから `text.replace(excerpt, "", 1)` で1か所だけ取り除く。`ExclusionRecord(category, excerpt, location)` は `report._exclusion` がそのまま `conversion_report.json` の `exclusions` にする | キャプションは `header`・`footer` と同じ形(文字列を1か所だけ取り除く)なので、新しいカテゴリ `failed_figure_caption` を同じ経路に載せる。新しい報告用の構造は作らない |

### 変更箇所

**File**: `src/doc2md/figures/extractor.py`

**Function**: `extract_figures`

1. 失敗の分岐から、`Placeholder` の生成と、キャプション段落の復元(`rep.caption` があれば `Paragraph([TextRun(rep.caption)])` を `replacements` に加える処理と、そのコメント)を削除する。`replacements[id(rep)]` は常に `[]`(ブロックを取り除くだけ)にする。後続のブロック置換のループは、空のリストを「取り除く」として扱える(`new_blocks.extend([])`)。グループの2番目以降のメンバーは、従来どおり `None`(取り除く)にする。
2. `Placeholder`、`Paragraph`、`TextRun` の `import` は、他で使われなければ削除する。モジュールの docstring の「replaced in their section by a `Placeholder`」を、「removed from their section (no placeholder, and the adopted caption paragraph is not restored); the failure and the caption are only recorded in the result」に直す。
3. 失敗した図のメンバー(`members`)のうち、`caption` を持つものごとに、`ExclusionRecord(category="failed_figure_caption", excerpt=m.caption, location=<Fidelity の位置>, occurrence=n)` を作り、`model.exclusions` と `result.exclusions`(`FigureExtractionResult` に追加する新しい項目)に加える。メンバーごとに1件とするのは、グループ化された図(同じキャプションで束ねられたもの)でも、`apply_figure_context` が取り除いた段落が、メンバーの数だけ原文にあるためである。
   - `<Fidelity の位置>` は、独立抽出の位置名に合わせる。`model.source_format` が docx なら `document`、pdf なら `page N`(`position.container` が `_PAGE_RE` に一致するとき、`f"page {int(N)}"`)、xlsx なら `position.container`(シート名)である。
   - `n`(`occurrence`)は、その位置で、この図より前にある、本文が `m.caption` と同じ `Paragraph` の個数である。ブロック置換のループで、位置ごとに「同じ文面の段落を何回見たか」を数えて求める(失敗したキャプションが取り除いた段落は、すでにブロックにないので数えない)。Fidelity で、同じ文面の別の段落ではなく、この図のキャプションに対応する1か所を選ぶために使う。
4. `result.failures` への記録(件数、文言、`ReportEntry` の `page_number` / `sheet_name`)は変えない。`figures_extracted`、`sizes`、`model.figures` の更新も変えない。警告にキャプションは加えない。

```
FUNCTION onFigureFailure(rep, members, reason)
  result.failures.append(ReportEntry("Figure抽出失敗 (...): " + reason))   // 変更なし
  replacements[rep] ← []                                                  // Placeholder もキャプション段落も出さない
  FOR other IN members[1..] DO replacements[other] ← None
  FOR m IN members WHERE m.caption DO
    rec ← ExclusionRecord("failed_figure_caption", m.caption, fidelityLocation(m), occurrence = countSamePrecedingParagraphs(m))
    model.exclusions.append(rec) ; result.exclusions.append(rec)
  END FOR
END FUNCTION
```

**File**: `src/doc2md/model.py`

1. `ExclusionRecord.category` の `Literal` に `"failed_figure_caption"` を加える。
2. `ExclusionRecord` に `occurrence: int = 0` を加える。Fidelity の内部でだけ使う項目で、`report._exclusion` は `category`、`excerpt`、`location` の3項目しか出力しないため、`conversion_report.json` の形式は変わらない。

**File**: `src/doc2md/figures/pipeline.py`

- `apply_figure_result` で、`file_result.exclusions.extend(result.exclusions)` を加える。`orchestrator.py` の `parse` は、図の処理より前に `model.exclusions` を `FileResult.exclusions` へ写しているため、図の処理で加えた記録は、ここで別に加える(二重にならない)。

**File**: `src/doc2md/orchestrator.py`

**Function**: `_Job.fidelity`、新しい `_subtract_caption`

1. `header`・`footer` の取り除き(`text.replace(excerpt, "", 1)`)の後で、同じ位置の `failed_figure_caption` の記録を、記録された順(文書順)に、`_subtract_caption(text, rec.excerpt, rec.occurrence)` で1件ずつ取り除く。その後に `_drop_empty_lines` を適用する(既存の順序)。
2. `_subtract_caption(text, caption, occurrence)` は、次の手順で、`caption` に対応する1か所だけを `text` から取り除く。
   - 照合は空白に依存しない。`caption` の空白以外の文字を `re.escape` し、文字の間に `\s*` を入れた正規表現を作る(PDF の折り返しと、docx のタブや連続空白の違いを吸収する。比較自体は `normalize_for_fidelity` が空白を無視するので、Fidelity の判定基準と一致する)。
   - まず、行全体に一致するものだけを候補にする(`(?m)^[^\S\n]*` と `[^\S\n]*$` で挟む)。これにより、キャプションを部分文字列として含む、より長い段落の一部を削らない。
   - 候補が1つ以上あれば、`occurrence` 番目(0始まり)を取り除く。候補の数が `occurrence` 以下なら、最後の候補を取り除く(どの場合も、取り除くのは1か所だけ)。
   - 行全体に一致する候補がなければ、行全体の制約なしで同じ手順を行う(PDF の `extract_text()` が、キャプションを前後のテキストと同じ行に連結する場合のため)。
   - それでも一致しなければ、何も取り除かない。キャプション以外に差異がなくても、欠落として報告される(原文のキャプションを見失ったことを黙って隠さない)。
3. 同じ位置に同じ文面の失敗したキャプションが複数ある場合は、記録の順に1件ずつ取り除く。前の記録で取り除いた後の期待テキストで、`occurrence` は「この図より前にある、残っている同じ文面の段落の数」を表す(取り除いた段落は `occurrence` の計算に含まれない)ので、順に適用してよい。
4. `hidden_sheet` の位置は、独立抽出ごと除かれているため、キャプションの取り除きは行わない(既存の `continue` のまま)。OCR で除外された位置は、`check_segments` が比較しないため、取り除きは無害である。
5. `excluded_ranges` には記録しない(`header`・`footer` と同じ)。キャプションの記録は `exclusions` に残る。

**キャプションの記録と Fidelity: 設計判断**

| 選択肢 | 内容 | 判断 |
|---|---|---|
| A. 警告の文言に追記 | 「Figure抽出失敗 (...): 理由 / キャプション: 図1 ...」にする | 採用しない。警告の文言が変わり(2.15、3.13 の「現在と同じ文言」に反する)、Fidelity の差し引きの材料としては、文字列を警告から切り出す必要がある |
| B. `exclusions` に記録 | `category="failed_figure_caption"`、`excerpt`=キャプション全文、`location`=位置 | **採用**。理由: (1) `ExclusionRecord` と `conversion_report.json` の `exclusions` は、すでに「除外した文字列と位置」を記録する仕組みで、`header`・`footer` が同じ用途(Markdown に出さない文字を期待値から差し引く)に使っている。(2) 構造化されているので、Fidelity の差し引きが `excerpt` を直接使える。(3) 警告の件数(図1つにつき1件)と文言を変えない。(4) 新しいモデルや新しいレポート項目を作らない |
| C. A と B の両方 | 重複して記録する | 採用しない。同じ情報が2か所にあり、文言の維持と矛盾する |

記録の例(`conversion_report.json` の `exclusions` の1要素)。

```json
{"category": "failed_figure_caption", "excerpt": "図1 四半期別売上推移", "location": "document"}
```

**同じ文面の別の段落を隠さない方法**

- 差し引くのは、記録1件につき1か所だけである。`str.replace(..., "")` のように全体を置換しない。
- 1か所の選択は、`occurrence`(この図より前にある同じ文面の段落の数)で、図のキャプションの位置に合わせる。これにより、原文に「図1 四半期別売上推移」が本文の段落としても1回ある場合でも、正しい1か所(図の直後のもの)を差し引く。
- 本文の同じ文面の段落が Markdown から欠落した場合は、期待テキストに1か所残るので、`missing` として検出する。
- 行全体に一致する候補を優先し、長い段落の一部を削らない。
- 残る制約: 同じ位置に、表のセルなど `Paragraph` ではないブロックで同じ文面があると、`occurrence` の数え方とずれて、別の1か所を選ぶことがある。その場合は、キャプション以外に差異がなくても、差異として報告される(隠す方向ではなく、報告する方向に誤る)。

**変更しない**: `render/markdown_renderer.py`(`Placeholder` を描画する処理は、Scanned_Page などのために残す)、`fidelity/notation.py`、`fidelity/checker.py`、`fidelity/independent_extractor.py`、`report.py`(`_exclusion` の3項目)、`figures/context.py`(`apply_figure_context` は、採用した段落を取り除く挙動のまま)、`xlsx_parser.py`、`docx_parser.py`、`pdf_parser.py`。

### 影響と例

- 位置が連続する失敗の図(例: xlsx のシートで図形5つがすべて失敗)は、Markdown では何も出ない。位置を示す手がかりは警告に残る(図 ID と位置)。
- `tests3.xlsx` の期待する出力: 「Figure抽出失敗」の行が0行。AA、BB、CC の図形テキストと位置コメント、「> [図形の関係: AA → BB]」の1行は変わらない。レポートの警告は「Figure抽出失敗」が5件、「図形の関係を特定できません: 矢印: 右 4 (C20:D25)」が1件である。
- docx で、キャプション付きの図(「図1 四半期別売上推移」)が失敗した場合は、図の位置に何も出ず、キャプションも Markdown にない。`conversion_report.json` の `exclusions` に `{"category": "failed_figure_caption", "excerpt": "図1 四半期別売上推移", "location": "document"}` が1件加わり、警告は「Figure抽出失敗 (...)」が1件のままである。Fidelity の差異は0件で、`--strict` でも失敗しない。
- pdf で、キャプション付きの図が失敗した場合も同様に、`location` は `page N` になる。
- `tests3.xlsx` にはキャプションがない(図形の直後は図形テキストまたは関係で、`Paragraph` ではない)ため、出力は変わらない。`exclusions` に `failed_figure_caption` は加わらない。
- Fidelity: 失敗行は記法として除去されるので、期待値との比較は変わらない。失敗した図のキャプションは、期待テキストから1か所だけ差し引く。失敗した図形のテキストは、`ShapeText` として別に出るため、欠落にならない。

### 更新が必要な既存のテスト

次のテストは、失敗行または `Placeholder` を前提としているため、更新する。

| ファイル | テスト | 現在の表明 | 更新後の表明 |
|---|---|---|---|
| `tests/test_figure_extractor.py` | `test_failure_gives_placeholder_and_continues`(104行付近) | `Placeholder` が2個ある | `Placeholder` が0個で、失敗した図の `ImageRef` がブロックにない。失敗2件、成功1件、`figures_extracted == 1` は維持する。テスト名を `test_failure_removes_figure_without_placeholder_and_continues` に変える |
| `tests/test_figure_context.py` | `test_failed_figure_restores_caption_paragraph`(97〜120行付近) | `blocks[0]` が `Placeholder`、`blocks[1]` がキャプション段落「図1 題」、長さ2 | `blocks == []`(`Placeholder` もキャプション段落もない)。`model.exclusions` に `ExclusionRecord("failed_figure_caption", "図1 題", <位置>)` が1件あることを表明する。テスト名を `test_failed_figure_drops_caption_and_records_exclusion` に変える。「採用した段落の削除、非採用時の保持、`after` の位置」のテストは変えない |
| `tests/test_figure_pipeline.py` | `test_pipeline_failed_figure_becomes_placeholder_and_warning`(78行付近) | `blocks[0]` が `Placeholder` | `blocks` に `Placeholder` も `ImageRef` もない。`failures` と警告が1件である表明は維持する。テスト名を `test_pipeline_failed_figure_is_removed_and_warning_kept` に変える。キャプションなしの図なので、`exclusions` は空であることも表明する |
| `tests/test_shape_text_exploration.py` | `test_xlsx_figure_failure_warning_kept_alongside_shape_text`(207行付近) | Markdown に「> [Figure抽出失敗:」の行が3つあり、書式に一致する | Markdown に「Figure抽出失敗」の行が0行。レポートの警告が3件で、文言の形式(「Figure抽出失敗 (xlsx-s01-00N, 位置: 売上 #N): ...」)が現在と同じ。図形テキスト「AA」「BB」が出る表明は維持する。テスト名を `test_xlsx_figure_failure_is_warning_only_not_in_markdown` に変える |
| `tests/test_shape_text_preservation.py` | `_figure_lines` を使う3か所(196、212、231〜236、302〜303、336行付近) | 失敗行の本数と図 ID が `_figure_lines(md)` に出る | `_figure_lines(md) == []` を表明し、図の本数と図 ID の確認は、レポートの `warnings`(`Figure抽出失敗 (xlsx-s01-00N, ...)`)に移す。231〜236 行の「図形の本数 = 失敗行の本数」は「警告の本数 = 図形の本数」にする。`_figure_lines` は、「Markdown に残っていない」ことの確認用として残す |

次のテストは、変更しない。

- `tests/test_markdown_renderer.py` の `test_pdf_page_marker_and_placeholder_ocr_vision`: `Placeholder("figure_extraction_failed", ...)` を直接描画する、レンダラの単体テストである。レンダラは変えないので成功する。ただし、「extract_figures はこの `Placeholder` を作らない」ことが分かりにくいので、コメントを加える。
- `tests/test_notation.py`(40行付近): 記法除去が失敗行を除去する単体テストで、互換のために変えない。
- `tests/test_pdf_parser.py`(110行付近): Scanned_Page の `Placeholder` で、対象外である。
- `tests/test_quality_fixes_preservation.py`、`tests/test_quality_fixes_exploration.py`: 失敗した図の `Placeholder` を表明する箇所はない(確認済み)。キャプションが1回だけ出る確認は、成功した図の経路である。実行して失敗が出た場合は、失敗行を前提にしていないか確認する。

追加するテスト:

- `tests/test_figure_extractor.py`: 失敗した図(キャプションあり、なし、グループ化された複数メンバー)で、`Placeholder` がなく、`ImageRef` が取り除かれ、キャプション段落が復元されない。キャプションありは、`model.exclusions` と `result.exclusions` に `failed_figure_caption` が、キャプションを持つメンバーごとに1件(`excerpt`、`location`、`occurrence` を含む)記録される。キャプションなしは記録されない。位置は、docx が `document`、pdf が `page N`(`Page 3` のような `container` から)、xlsx がシート名になる。画像の形式(png、jpeg)の別に関わらない。成功した図には記録されない。
- `tests/test_pipeline_report.py` または `tests/test_figure_pipeline.py`: `apply_figure_result` が `FileResult.exclusions` に `failed_figure_caption` を加え、`conversion_report.json` の `exclusions` の要素が `category`、`excerpt`、`location` の3項目だけであること(`occurrence` が出ないこと)。`parse` の時点の `exclusions` と二重にならないこと。
- Fidelity の単体テスト(`tests/test_orchestrator_fidelity.py` など): `_subtract_caption` について、(1) 行全体の一致を1か所だけ取り除く。(2) 同じ文面の段落が2つあり、`occurrence=0` で最初の段落、`occurrence=1` で2番目の段落を取り除く。(3) キャプションを部分文字列として含む長い段落は削らない。(4) PDF のように折り返しや空白が異なる(例: 「図1 四半期別\n売上推移」)場合に一致する。(5) 行全体の一致がなく、同じ行の中にある場合に、フォールバックで取り除く。(6) 一致しないときは何も取り除かない。(7) `occurrence` が候補の数以上のときは、最後の候補を取り除く。
- Fidelity の結合テスト(docx と pdf): 画像が失敗し、直後に「図1 四半期別売上推移」がある文書で、(a) Markdown にキャプションも失敗行もない。(b) `conversion_report.json` の `exclusions` にキャプションが1件ある。(c) Fidelity の差異が0件で、`--strict` でも成功する。(d) 同じ文面の段落が文書の別の位置にもある場合に、Markdown からその段落を欠落させると、`missing` が報告される(隠されない)。(e) キャプション以外の本文の1文字を欠落させると、差異が報告され、`--strict` が失敗する。
- 描画のテスト(`tests/test_markdown_renderer.py` かパイプラインの統合テスト): 失敗した図を含むモデルを `extract_figures` の後に描画し、出力に「Figure抽出失敗」、`figure-id`、`figure-position`、`figure-context-` が含まれない。成功した図には、これらが含まれる。
- docx、pdf、xlsx の3形式の結合テスト: 画像が壊れている docx、画像データがない pdf(または失敗を起こす入力)、図形の xlsx で、Markdown に失敗行がなく、`conversion_report.json` の警告が失敗した図の数と同じで、変換が成功する。`--strict` で、図の失敗だけではファイルが失敗にならない(Fidelity の差異がない場合)。
- 保存のテスト: 抽出に成功する図(docx の画像など)の出力が、変更前と同じである。

### README と既存仕様の更新

- `README.md`(117行付近): 「画像データを取り出せない図形には従来どおり『Figure抽出失敗』の警告が出ます」を、「画像データを取り出せない図は、Markdown には出力せず、`conversion_report.json` の警告にだけ記録します」に直す。画像化できなかった図形、グラフの扱い(Markdown に何も出ない)を、既知の制約として、必要なら1行加える。
- `.kiro/specs/document-to-markdown-converter/requirements.md`: 要件8.11(195行付近)の「プレースホルダを出力し」を、「Markdown には出力せず」に直す(位置情報と理由を Conversion_Report に記録し、残りの Figure と本文の変換を継続する)。用語集の `Placeholder`(34行付近)と要件16.2(333行付近、「原文のテキストまたはFigureを出力できない場合」)は、Figure の切り出し失敗を除く旨を明記し、Scanned_Page などに残る。`Converter_Notation` の定義(32行付近)の「プレースホルダ」は、Scanned_Page などの `Placeholder` と記法除去の互換のために残す。
- `.kiro/specs/document-to-markdown-converter/design.md`: 341行付近の「Markdown内に失敗プレースホルダ(`> [Figure抽出失敗: ...]`)を出力し処理継続」を「Markdown には出力せず、レポートにだけ記録して処理継続」に直す。349行付近の「`Placeholder`に置換する場合は、`Placeholder`の直後に元の`Paragraph`を戻す」を「図の切り出しに失敗した場合は、採用済みのキャプションも Markdown に出力せず(`Paragraph` を戻さない)、`ExclusionRecord`(`category="failed_figure_caption"`)として Conversion_Report の `exclusions` に記録し、Fidelity の期待テキストから1か所だけ差し引く」に直す。626〜630行付近の `ExclusionRecord` の定義(`category` の `Literal`)に `"failed_figure_caption"` を加え、`excerpt` の説明に「失敗した図のキャプション全文」を加える。Property 77(1150行付近)の除外種別にも、失敗した図のキャプションを加える。Property 35(896行付近)と、エラー処理の表(1235行付近、`FigureExtractionError` の行)と 1249 行付近の「プレースホルダ化」を、同様に直す。
- `.kiro/specs/document-to-markdown-converter/tasks.md`: 357行付近の「Placeholder を出力し、処理を継続する」と、386行付近の Property 35 の記述を直す。完了済みタスクの `[x]` は変えない。
- `.kiro/specs/document-to-markdown-converter/requirements.md` の要件16.12(除外の記録)と、`Conversion_Report` の `exclusions` の記述がある箇所に、「失敗した図のキャプション(`failed_figure_caption`)も記録する」を加える。要件8.11には、「採用済みのキャプションも Markdown に出力せず、Conversion_Report に記録する」を加える。
- `.kiro/specs/doc2md-conversion-quality-fixes/`: `design.md` の 16行(対象外の記述)、191行(キャプション段落の復元)、201行付近(`Placeholder` と警告)、`tasks.md` の 62行付近と `design.md` の 357行付近(テスト一覧の「失敗時のキャプション段落の復元」)を、「`Placeholder` もキャプション段落も出力せず、キャプションは `exclusions` に記録する」に合わせて注記する(元の修正の経緯は残し、追補2で置き換えたことを書く。完了済みの `[x]` は変えない)。`bugfix.md` の2.2はキャプションの重複を防ぐ要件で、変わらない。
- `README.md` には、キャプションの扱いも1文加える。「失敗した図のキャプションも Markdown には出力せず、`conversion_report.json` の `exclusions`(`category` が `failed_figure_caption`)に記録します。Fidelity 検証はこのキャプションを欠落として報告しません」
- `.kiro/specs/shape-text-and-connector-extraction/`: 本書の初回の Examples と Integration Tests、`tasks.md` のタスク4と6.8の確認項目(Markdown に「Figure抽出失敗」の行がある)を、追補2を参照する注記付きに直す。

文字コードは UTF-8 とし、BOM の有無と改行コードは元のまま保つ。

### 追補2の正しさの性質

Property 5: Bug Condition(追補2) - 失敗した図の行を Markdown に出さない

_For any_ docx / pdf / xlsx で、図の抽出に失敗する(isFigureFailure が true)場合、変換 SHALL Markdown に「> [Figure抽出失敗」で始まる行も、その図の `figure-id`・`figure-position`・文脈のコメントも出力せず、その図に採用済みのキャプション段落があっても、それを Markdown に出力せず(段落として復元しない)、キャプションを `conversion_report.json` の `exclusions` に(`category` が `failed_figure_caption`、`excerpt` がキャプション全文、`location` が位置)記録し、Fidelity の期待テキストから(同じ位置の1か所だけ)差し引いてキャプションを欠落として報告せず、`conversion_report.json` に失敗した図1つにつき警告を1件(現在と同じ文言)記録し、変換を成功させる(`--strict` でも図の失敗だけでは失敗にしない)。キャプション以外のテキストの欠落と余分な文字は、引き続き差異として報告する。

**Validates: Requirements 1.10, 1.11, 2.13, 2.14, 2.15, 2.16, 2.17, 3.18**

Property 6: Preservation(追補2) - 成功した図と他の Placeholder

_For any_ 入力で、図の抽出に失敗しない(isFigureFailure が false)場合、変換 SHALL 追補2の前と同じ出力(変換日時を除きバイト単位で同一の Markdown と、同一の `conversion_report.json`)を生成する。Scanned_Page などの `Placeholder` の出力、記法除去の挙動、成功した図の画像参照と位置コメント、警告の件数と文言、`figures`、`figures_extracted` も変わらない。成功した図のキャプションは、画像参照の下に1回だけ出力され、`exclusions` にも記録されない。`conversion_report.json` の `exclusions` の既存の `category` と、3項目の形式も変わらない。

**Validates: Requirements 3.13, 3.14, 3.15, 3.16, 3.17, 3.19**

## 追補3: Figure抽出失敗の警告を毎回同じ文言にする

### 背景と方針

`src/doc2md/figures/extractor.py` の `_open` が、画像を開けない例外を `FigureExtractionError(f"画像を読み込めません: {exc}")` に包む。`PIL.UnidentifiedImageError` の文言は `cannot identify image file <_io.BytesIO object at 0x...>` で、アドレスが実行ごとに変わる。そのため `conversion_report.json` の警告が再現せず、比較や確認がしにくい。警告の件数(図1つにつき1件)と先頭の「Figure抽出失敗 (図ID, 位置: ...)」は変えず、理由の部分だけを決まった文言にする。

### 変更箇所

`_open` だけを変える(コードの変更は実装タスクで行う)。

- `PIL.UnidentifiedImageError` を、他の例外より先に個別に捕捉し、`FigureExtractionError("画像を読み込めません: 画像形式を判別できません(データの破損または未対応の形式)")` を送出する。
- それ以外の例外は、`str(exc)` の中の `<[^<>]*\bat 0x[0-9A-Fa-f]+>` に一致する部分を `<画像データ>` に置換し、`画像を読み込めません: {例外のクラス名}: {置換後の文言}` とする(例: 「画像を読み込めません: OSError: ...」)。
- 上記以外のファイル(`orchestrator.py`、`report.py`、各パーサー)は変えない。

### 更新が必要な既存のテスト

- `tests/test_figure_failure_hidden_preservation.py` の決定性のテスト(155行付近)は、`re.sub(r"0x[0-9A-Fa-f]+", "0x", ...)` でアドレスを隠している。この回避策を削除し、警告の文言をそのまま比較する。
- 「cannot identify image file」を表明している既存のテストがあれば、固定文言に合わせて更新する(確認の時点では、`tests/` と `README.md` に該当の記述はない)。
- `README.md` は、この文言に触れている場合だけ更新する(確認の時点では該当なし)。

### 追加するテスト

- `tests/test_figure_extractor.py`: (1) 壊れたバイト列で、固定の文言になり、「0x」を含まない。(2) `<_io.BytesIO object at 0x...>` を含む一般の例外で、`<画像データ>` に置換され、クラス名が付く。(3) プロパティテスト: 同じ壊れた docx を2回変換した警告が、バイト単位で同一である。

### 追補3の正しさの性質

Property 7: Bug Condition(追補3) - 警告に実行ごとに変わる値を含めない

_For any_ 抽出に失敗し、例外の文言にオブジェクトの `repr`(`at 0x...`)が含まれる図(isUnstableWarning が true)で、変換 SHALL 警告を図1つにつき1件、「0x」を含まない決まった文言(先頭は「Figure抽出失敗 (図ID, 位置: ...)」)で記録し、同じ入力の2回の変換で警告をバイト単位で同一にする。

**Validates: Requirements 1.12, 2.19**

Property 8: Preservation(追補3) - 他の警告と出力

_For any_ 入力で、isUnstableWarning が false の場合、変換 SHALL 追補3の前と同じ出力(変換日時を除きバイト単位で同一の Markdown と、同一の `conversion_report.json`)を生成する。警告の件数と文言、`figures`、`figures_extracted`、`--strict` の挙動も変わらない。

**Validates: Requirements 3.20**
