# PDF 画像の重複抽出 バグ修正設計

## Overview

PDF の変換で、背景として敷かれた巨大な画像や、写真の下敷き(枠)になっている画像が、独立した図として抽出される。さらに、画像の抽出は「画像のピクセルを取り出す」処理ではなく、「ページ上の画像の範囲を描画し直す」処理である。このため、背景画像や下敷き画像の出力には、その範囲に重なる本文や他の画像が写り込み、同じ写真が複数回出力される。

修正方針は、画像の位置・大きさ・描画順(幾何)だけを根拠に、背景画像と下敷き画像を図の候補から除外することである。本文の量は使わない。除外した画像ごとに警告を1件、変換レポートへ記録する。残す画像の切り出し方法(ページ範囲の描画)、ベクター図形の検出、スキャンページの扱いは変えない。残す画像の図 ID は変えない(除外した画像の番号は欠番にする)。

## Glossary

- **Bug_Condition (C)**: 背景画像または下敷き画像が、図として抽出される条件
- **Property (P)**: 背景画像と下敷き画像が図から除外され、除外ごとに警告が1件出て、残りの図が変わらないこと
- **Preservation**: バグ条件に当てはまらない画像・ページの出力が、修正前と同一であること
- **背景画像**: ページ面積の90%以上を覆う(ページに切り詰めた範囲)画像、またはその面積の50%未満しかページ上にない画像
- **下敷き画像(枠)**: 別の画像 Y の面積の90%以上を覆い、Y より先に(下に)描かれる画像 X
- **_page_section**: `src/doc2md/parsers/pdf_parser.py` の関数。テキストのあるページを `Section` に変換し、画像と図形の図 ID を採番する
- **_render_region**: 同ファイルの関数。画像の範囲をページに切り詰めて 200 dpi で描画し、PNG のバイト列を返す
- **vector_figure_boxes**: 同ファイルの関数。ベクター描画から図の範囲を検出する
- **page.images**: pdfplumber のラスター画像の一覧。内容ストリームの描画順に並ぶ(先に描かれたものが先頭に来る)
- **figure_id**: `p<ページ3桁>-<順序3桁>`。順序はページ内の図(画像とベクター図形)の上から下、左から右の並び

## Bug Details

### Bug Condition

テキストレイヤのあるページ(`_page_section` の通常経路)で、`page.images` の全画像を無条件に図として採用している。`_render_region` は `page.crop(範囲).to_image()` を使うため、画像より上に描かれた本文、他の画像、図形がすべて描画結果に含まれる。したがって、他の画像を覆う画像や、ページ全体を覆う画像は、ページの内容そのものの描画になる。

**Formal Specification:**
```
FUNCTION isBugCondition(page)
  INPUT: page of type PdfPage (text layer present)
  OUTPUT: boolean

  RETURN EXISTS i IN rasterImages(page) :
           isBackground(i, page) OR isUnderlay(i, page)
END FUNCTION

FUNCTION isBackground(i, page)
  RETURN onPageRatio(i, page) < MIN_ON_PAGE_RATIO
         OR ( coverage(i, page) >= BACKGROUND_PAGE_COVERAGE
              AND hasOtherContent(i, page) )
END FUNCTION

FUNCTION isUnderlay(x, page)
  RETURN EXISTS y IN rasterImages(page) :
           y != x
           AND area(x.bbox ∩ y.bbox) / area(y.bbox) >= CONTAINMENT_RATIO
           AND area(y.bbox) / area(x.bbox) >= MIN_INNER_AREA_RATIO
           AND z(x) < z(y)
END FUNCTION
```

- `onPageRatio(i, page)` = `area(i.bbox ∩ page.bbox) / area(i.bbox)`
- `coverage(i, page)` = `area(i.bbox ∩ page.bbox) / area(page.bbox)`
- `hasOtherContent(i, page)`: ページに、`i` 以外のラスター画像(`coverage` が `BACKGROUND_PAGE_COVERAGE` 未満のもの)またはベクター図形(`vector_figure_boxes` の結果)が1つ以上ある
- `z(i)`: `page.images` 内の位置(小さいほど下)

### 定数

`pdf_parser.py` のモジュール定数とする。既存の `PAGE_COVER_RATIO`、`MIN_FIGURE_SIZE` と同じ扱いである。設定ファイルと CLI オプションには出さない(`config.py` に、PDF のしきい値を扱う既存の項目がないため)。

| 定数 | 既定値 | 意味 |
|---|---|---|
| `BACKGROUND_PAGE_COVERAGE` | 0.90 | ページに切り詰めた範囲がページ面積のこの割合以上なら背景の候補 |
| `MIN_ON_PAGE_RATIO` | 0.50 | 画像自身の面積のうち、ページ上にある割合がこれ未満なら背景 |
| `CONTAINMENT_RATIO` | 0.90 | X が Y の面積のこの割合以上を覆うなら X は Y の下敷きの候補 |
| `MIN_INNER_AREA_RATIO` | 0.50 | Y の面積が X の面積のこの割合以上でなければ、下敷きとはみなさない(大きな図に含まれる小さなロゴを守る) |

### Examples

サンプル `01_01_コースへようこそ.pdf` の2ページ目(ページ 1280x800 pt = 1,024,000 pt²)。

- 画像A(x -1880.1..3239.9、y -1135.4..1708.4): 面積は約 14,560,000 pt²、ページ上の部分は 1,024,000 pt² なので `onPageRatio` は約 7%。`MIN_ON_PAGE_RATIO` 未満のため背景として除外する。期待: 図にならず、警告が1件出る。実際: `p002-001.png`(3556x2223)が出る
- 画像B(x -37.6..556.0、y 252.6..648.4): 画像Cの面積(約 169,500 pt²)の約96%を覆い、Cの面積は B の約72%。Bは Cより先に描かれているため、下敷きとして除外する。期待: 図にならず、警告が1件出る。実際: `p002-003.png`(1544x1099)が出る
- 画像C(x 41.2..453.9、y 246.6..657.4): どのルールにも当てはまらない。期待: `p002-002.png` として残る。実際: 同じ
- 欠番: 修正前の図 ID は上から下の順で A=001、C=002、B=003 だった。修正後は A と B を除外するが、C の ID は `p002-002` のまま変わらない(`p002-001`、`p002-003` は欠番)
- 大きな図に含まれる小さなロゴ: 大きな図の画像 X の中に小さな画像 Y がある。Y の面積は X の50%未満なので、下敷きとはみなさない。期待: 両方残る
- 1ページ全面の画像だけのページ: 他の画像もベクター図形もない。期待: 背景とみなさず、残る
- 少しだけページ外にはみ出した画像: ページ上の割合が50%以上で、ページ面積の90%未満。期待: ページ範囲に切り詰めて残る(現状と同じ)

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- 背景にも下敷きにも当たらない画像は、同じ図 ID、同じ描画データで出力される
- ベクター図形の検出規則と、ラスター画像の範囲内の描画を図形として扱わない規則は変わらない。そのため、除外した画像の範囲も、従来どおり `vector_figure_boxes` の除外範囲に渡す
- テキストレイヤのないページは、従来どおり OCR(またはプレースホルダーと警告)に渡す。`_page_section` の `_scanned_blocks` 経路には手を入れない
- 図の符号化、de-duplication、`assets/<stem>/` の配置(`figures/extractor.py`)は変えない。図 ID は、ファイル名の番号に使われているため、欠番があってもそのまま使える
- 残す画像の切り出し(`_render_region`)は変えない

**Scope:**
次の入力は、本修正の影響を受けない。
- 背景にも下敷きにも当たらない画像だけを持つページ
- ラスター画像を持たないページ(本文、表、ベクター図形だけのページ)
- Scanned_Page
- Word、Excel

## Hypothesized Root Cause

調査の結果、次の原因が確認できた(コードの読解による。探索テストで裏づける)。

1. **画像の選別がない**: `_page_section` が `page.images` の全件を `image_boxes` にし、そのまま図として採番している。大きさ、ページとの関係、他の画像との関係を見る処理がない
   - 影響: ページより巨大な背景画像、ページ全面の画像、下敷きの画像が、写真と同じ扱いで図になる

2. **画像のピクセルではなくページ範囲の描画を取り出している**: `_render_region` は `page.crop(範囲).to_image(resolution=200)` で、範囲内のすべての描画物を描画する
   - 画像Aの出力 3556x2223 は、ページ(1280x800 pt)全体を 200 dpi で描画した大きさ(1280×200/72 ≈ 3556、800×200/72 ≈ 2222)と一致する
   - 画像Bの出力 1544x1099 は、`x0=0..556`(ページ内に切り詰め)の幅 556×200/72 ≈ 1544 と一致する
   - 画像Cの出力 1146x1140 は、画像Cの範囲そのものの大きさと一致する。Cだけが「正しい」のは、C の上に他の描画物がないためである
   - 仮説(画像によって描画の方式が違う)は、棄却する。すべての画像が同じ描画方式であり、写り込みの有無は範囲に何が重なるかだけで決まる

3. **ページ外の範囲の扱い**: 画像の範囲がページ外に出ている場合も、描画はページ内に切り詰められる。ページよりはるかに大きい画像は、切り詰めた結果がページ全体になる

4. **欠番の影響の確認**: 図 ID は `order_in_container` で採番され、`extractor.py` はファイル名を `p<ページ>-<order>` で作る。ID が連番でなくても動くことは、探索テストと保存テストで確認する

### 切り出し方法についての判断

画像の元ピクセルを直接取り出す方法(`page.images` の `stream` を復号する)は採用しない。理由は次のとおり。

- フィルタ(DCT、JPX、CCITT など)、色空間、マスク、`SMask`、変換行列(回転・反転)の扱いを自前で実装する必要があり、範囲が大きい
- 残す画像の出力サイズと見た目が変わり、`3.8` の保存の対象(同じ描画データ)を満たせなくなる
- 本件の症状は、背景画像と下敷き画像を除外すれば解消する(サンプルでは、残る画像 C の範囲に重なる他の画像と本文がない)

したがって、`_render_region` は、現状のまま(画像の範囲とページの共通部分を描画する)にする。残す画像の上に本文が重なる場合の写り込みは、既知の制約として残す(`bugfix.md` の範囲外)。

### hasOtherContent の判断

依頼では、ページ全面の画像の除外は「ページにほかの内容(本文または他の画像)がある場合」に限るとしていた。ただし、このコードの経路(`_page_section` の通常経路)は、テキストレイヤのあるページ専用である。検索可能な PDF(スキャン画像に不可視のテキストレイヤを重ねたもの)では、ページ全面の画像と本文が同居する。本文の有無を条件にすると、その画像が背景として除外され、ページ内容が失われる。そこで、「他の内容」は、他のラスター画像とベクター図形に限る(本文は数えない)。サンプルでは、画像Aは `MIN_ON_PAGE_RATIO` で除外されるため、この判断の影響を受けない。

## Correctness Properties

Property 1: Bug Condition - 背景画像と下敷き画像が図から除外される

_For any_ page where the bug condition holds (isBugCondition returns true), the fixed function SHALL exclude every raster image that satisfies `isBackground` or `isUnderlay` from the figures, SHALL emit exactly one warning per excluded image naming the page, the figure ID, and the rule, SHALL NOT use text amount as a criterion, and SHALL keep every other raster image as a figure with the same figure ID as before; for the sample page 2, images A and B are excluded and image C remains as `p002-002.png`.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6**

Property 2: Preservation - バグ条件に当てはまらない入力の出力

_For any_ page where the bug condition does NOT hold (isBugCondition returns false), the fixed function SHALL produce the same figures, figure IDs, rendered image data, blocks, and warnings as the original function, preserving diagram images that contain small icons, side-by-side images, single full-page pictures, slightly off-page images, vector figures, scanned pages, and Word/Excel output.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11**

## Fix Implementation

### Changes Required

**File**: `src/doc2md/parsers/pdf_parser.py`

**Function**: `_page_section`(画像の採番部分)と、新しい純粋関数 `select_raster_figures`

**Specific Changes**:
1. **定数の追加**: `BACKGROUND_PAGE_COVERAGE`、`MIN_ON_PAGE_RATIO`、`CONTAINMENT_RATIO`、`MIN_INNER_AREA_RATIO` を、`PAGE_COVER_RATIO` の近くに追加する

2. **純粋関数の追加**: `select_raster_figures(boxes, page_size, vector_boxes) -> list[ImageExclusion]` を `vector_figure_boxes` の近くに追加する。`boxes` は `page.images` の順(描画順)の範囲、`page_size` はページの幅と高さ(原点は 0,0)、`vector_boxes` は同ページのベクター図形の範囲。戻り値は、除外する画像の添字とルール名(`"background_on_page"`、`"background_coverage"`、`"underlay"`)の組
   - 手順1: 各画像の `onPageRatio` が `MIN_ON_PAGE_RATIO` 未満なら、`background_on_page` として除外する
   - 手順2: 残りの画像のうち `coverage` が `BACKGROUND_PAGE_COVERAGE` 以上のものを、`hasOtherContent`(coverage が未満の他の画像、またはベクター図形)があれば `background_coverage` として除外する
   - 手順3: 手順1と2で除外されなかった画像の間で、`isUnderlay` を判定する。X が複数の Y の下敷きになる場合も、除外と警告は1件
   - 面積0の画像と、ページ面積0は、除外せずに素通しにする(ゼロ除算を避ける)

3. **採番と除外の組み込み**: `_page_section` で、`image_boxes` と `vector_boxes` から図の候補を作ったあと、候補全体(画像とベクター図形)の並びで従来どおり `order` を採番する。その採番のあとで、除外された画像を図として追加せず(`figures` にも `add(..., ("figure", ref))` にも入れない)、`order` は詰め直さない
   - `vector_figure_boxes` へ渡す除外範囲は、除外した画像も含めた従来どおりの `image_boxes` にする
   - 除外した画像には `_render_region` を呼ばない(描画の無駄を省く)

4. **警告の追加**: 除外した画像ごとに `Warning(f"背景または下敷きの画像を図から除外しました ({figure_id}, 規則: {規則名}, 範囲: x0..x1, top..bottom)", label)` を `warnings` に1件追加する。`label` は `page N`。変換レポートは `model.warnings` をすでに出力しているため、レポート側の変更は不要

5. **ドキュメント**: `README.md` と `.kiro/specs/document-to-markdown-converter/` の該当箇所に、背景画像と下敷き画像の除外、警告、図 ID の欠番、しきい値(モジュール定数であること)、既知の制約(残す画像への本文の写り込み)を追記する

### 既存テストへの影響

`tests/test_pdf_parser.py::test_raster_image_beyond_page_is_clipped` は、595x842 のページに 300x300 の画像を (500, 700) に描く(ページ上の部分は 95x142、画像の面積の約15%)。この入力は `MIN_ON_PAGE_RATIO` に当たり、修正後は除外される。依頼の規則に従うと、このテストの前提(はみ出しが大きい画像が残る)は変わる。実装時に、このテストの入力を「ページ外が50%未満の少しのはみ出し」(例: 幅 200 の画像を右端から 50 だけはみ出させる)に変え、切り詰めの確認は維持する。大きなはみ出しの画像が除外されることは、新しい探索テストで確認する。

## Testing Strategy

### Validation Approach

まず修正前のコードで、背景画像と下敷き画像が図になることを示す反例を出す。そのあと、修正後に反例が解消され、それ以外の出力が変わらないことを確認する。テストの PDF は、既存の `tests/test_pdf_parser.py` の `_pdf_with_image` と同じく、テスト内で生成する(複数画像を置ける形に一般化したヘルパーを新しいテストファイルに置く)。

### Exploratory Bug Condition Checking

**Goal**: 修正前のコードで、背景画像と下敷き画像が図になることを示す。原因の仮説(画像の選別がない、すべての画像がページ範囲の描画で取り出される)を確かめる。反証された場合は、仮説を立て直す。

**Test Plan**: `tests/test_pdf_duplicate_image_exploration.py` に、小さな PDF をテスト内で生成して `PdfParser().parse()` を呼び、`model.figures` と `model.warnings` を調べるテストを書く。修正前のコードで実行し、失敗を観察する。

**Test Cases**:
1. **巨大な背景画像**: ページ(例 600x400)より大きい画像(例 3000x2000、ページ上の部分は 20% 未満)と、その上に小さな画像1つと本文を置く。背景画像が図にならず、警告が1件出て、小さな画像の図 ID が変わらないこと(修正前は失敗)
2. **ページ全面を覆う背景画像**: ページの95%を覆う画像と、その上の小さな画像を置く。背景が除外され、警告が1件出ること(修正前は失敗)
3. **写真の下敷き**: 画像 X(例 600x400)の上に、X の面積の約70%・X の範囲に完全に含まれる画像 Y を後から描く。X が除外され、Y が残り、警告が1件出ること(修正前は失敗)
4. **サンプルの PDF**: サンプルの2ページ目を変換し、図が画像Cの1つだけで、図 ID が `p002-002`、画像A・Bの警告が2件あること。サンプルがなければスキップする(修正前は失敗)
5. **描画方式の確認**: 修正前のコードで、画像A相当の出力の大きさがページ全体の描画(幅 = ページ幅 × 200 / 72)と一致することを確認し、原因2の裏づけとして記録する(失敗ではなく観察の記録)

**Expected Counterexamples**:
- 背景画像が図として出力され、画像データにページの内容が写り込む
- 下敷きの画像と上の画像の両方が図になり、警告が出ない
- 原因の候補: 画像の選別がない、すべての画像がページ範囲の描画で取り出される

### Fix Checking

**Goal**: バグ条件に当てはまるすべての入力で、修正後の関数が期待どおりに動くことを確認する。

**Pseudocode:**
```
FOR ALL page WHERE isBugCondition(page) DO
  result := convert_fixed(page)
  ASSERT FOR ALL i WHERE isBackground(i, page) OR isUnderlay(i, page) :
           i NOT IN figures(result)
           AND count(warnings(result) naming i) = 1
  ASSERT FOR ALL i WHERE NOT (isBackground(i, page) OR isUnderlay(i, page)) :
           i IN figures(result) AND figureId(i) = figureId_original(i)
END FOR
```

### Preservation Checking

**Goal**: バグ条件に当てはまらないすべての入力で、修正後の関数の結果が元の関数と同じであることを確認する。

**Pseudocode:**
```
FOR ALL page WHERE NOT isBugCondition(page) DO
  ASSERT convert_original(page) = convert_fixed(page)
END FOR
```

**Testing Approach**: 保存の確認にはプロパティベーステストを使う。理由は次のとおり。
- 入力の範囲(画像の位置・大きさ・個数)全体にわたって、多くのケースを自動で作れる
- 手書きの単体テストが見落とす境界(しきい値ちょうどなど)を拾える
- バグ条件に当てはまらないすべての入力で、挙動が変わらないという強い保証になる

**Test Plan**: まず修正前のコードで、バグ条件に当てはまらない入力の出力(図の数、図 ID、範囲、画像データ、警告)を観察して記録する。そのあと、その出力を表明するプロパティベーステストを書く。

**Test Cases**:
1. **大きな図と小さなアイコン**: 大きな画像の中に、面積が50%未満の小さな画像がある。両方が同じ図 ID で残る
2. **隣り合う2つの画像**: 重ならない(または部分的にしか重ならない)2つの画像。両方が残る
3. **ページ全面の画像だけのページ**: 他の画像もベクター図形もない。残る
4. **少しページ外にはみ出した画像**: ページ上の割合が50%以上、ページ面積の90%未満。ページ範囲に切り詰めて残る
5. **しきい値の境界**: ページ上の割合が `MIN_ON_PAGE_RATIO` ちょうど、包含率が `CONTAINMENT_RATIO` 未満、内側の面積比が `MIN_INNER_AREA_RATIO` 未満の組。除外されない
6. **ベクター図形とラスター画像の併存**: ベクター図形の検出が変わらず、図 ID が変わらない
7. **Scanned_Page**: テキストレイヤのないページの OCR フック呼び出しとプレースホルダーが変わらない
8. **Word・Excel**: 既存のテスト(`tests/test_docx_parser.py`、`tests/test_xlsx_parser.py`)が変わらず成功する
9. **2回変換した出力の同一性**: 変換日時を除いて同一

### Unit Tests

- `select_raster_figures` の各規則(背景: ページ上の割合、背景: 被覆率とガード、下敷き: 包含率、面積比、描画順)と、境界値(しきい値ちょうど)
- 面積0の画像とページ面積0で、例外が出ないこと
- 除外した画像ごとに警告が1件で、画像と規則名が含まれること
- 除外しても、残る図の ID が詰め直されないこと

### Property-Based Tests

- 任意の画像の範囲の組(位置・大きさ・描画順)で、`select_raster_figures` の結果が、`isBackground` と `isUnderlay` の定義と一致すること
- バグ条件に当てはまらない任意の画像配置で、図の数・図 ID・範囲が修正前と同じであること
- 任意の除外の組み合わせで、残る図の ID が修正前の ID の部分集合で、順序が変わらないこと

### Integration Tests

- サンプルの PDF(2ページ目)を `convert` 全体で変換し、出力の Markdown に写真への参照が1つ、`assets/<stem>/` に `p002-002.png` だけが出て、レポートに警告が2件あること
- 画像が除外されたページと、そうでないページを含む PDF で、ページ間の図 ID と配置が変わらないこと
- 除外された画像がある PDF の変換を2回行い、出力が同一であること
