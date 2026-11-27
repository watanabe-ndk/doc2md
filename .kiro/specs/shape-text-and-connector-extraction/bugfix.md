# Bugfix Requirements Document

## Introduction

描画図形(四角形、テキストボックスなど)に書かれたテキストと、図形どうしをつなぐ関係(矢印、コネクタ)が、doc2md の変換結果に出力されない。図形の中身が失われたまま、Fidelity 検証も差異を報告しない。

再現例は `..\pdftool-compare\samples\tests.xlsx` のシート「売上」である。描画 `xl/drawings/drawing1.xml` に、`xdr:twoCellAnchor` 内の `xdr:sp` が3つある。

| 図形名 | 内容 | 位置(0始まりの列・行) |
|---|---|---|
| 正方形/長方形 1 | テキスト「AA」 | 列0・行11 から 列1・行20 |
| 矢印: 右 2 | `rightArrow`、テキストなし | 列2〜3、行13〜17(AA と BB の間) |
| 正方形/長方形 3 | テキスト「BB」 | 列4、行10〜19 |

現在の出力(`out-doc2md\tests\tests.md`)には、「> [Figure抽出失敗: 売上 #N / xlsx-s01-00N: 画像データがありません(...)]」という行が3つあるだけである。「AA」「BB」の文字と、AA から BB へ向かう矢印の関係は失われている。Fidelity 検証の差異は0件である。

原因は `src/doc2md/parsers/xlsx_parser.py` にある。`_shape_anchors` と `_drawing_shapes` は図形の名前と説明(descr)しか読まず、`xdr:txBody` を読まない。コネクタ(`xdr:cxnSp`)の接続先 ID(`stCxn`、`endCxn`)も読まない。ブロック矢印(`rightArrow` など)は接続先 ID を持たないため、向きを図形の種類と位置から推定する必要がある。`docx_parser.py` の図形処理(wps と DrawingML のテキストボックス)にも同種の欠落がある。

対象範囲は次のとおり。

- 対象: xlsx の描画図形、グループ図形、テキストボックス内のテキストの出力。コネクタとブロック矢印による関係の出力。Fidelity 検証の期待テキストへの図形テキストの追加。docx のテキストボックスと図形内テキスト(実現可能な範囲)。
- 対象外: 図形や図の画像への描画(レンダリング)。グラフ(chart)の抽出。既存の「Figure抽出失敗」警告の挙動変更。
- 対象外: xlsx の描画のうち、図形以外(画像、グラフ)の扱い。

### 追補(フォローアップ修正): 曖昧な関係の誤出力

初回の修正の後、`..\pdftool-compare\samples\tests3.xlsx`(出力 `out-doc2md\tests3\tests3.md`)で、誤った関係が出力されることが分かった。シート「売上」の描画は次のとおりである。コネクタ(`stCxn` / `endCxn`)はない。

| 図形名 | 内容 | 範囲(A1 形式) |
|---|---|---|
| AA(四角形) | テキスト「AA」 | A12:B21(列0・行11 から 列1・行20) |
| 矢印: 右 2 | `rightArrow`、テキストなし | 列2〜3、行13〜17 |
| BB(四角形) | テキスト「BB」 | E11:E20(列4、行10〜19) |
| 矢印: 右 4 | `rightArrow`、テキストなし | C20:D25(列2〜3、行19〜24) |
| CC(四角形) | テキスト「CC」 | C27:D36(列2〜3、行26〜35) |

現在の出力は「> [図形の関係: AA → BB]」を2回出す。1回目(矢印: 右 2)は正しい。2回目(矢印: 右 4)は誤りである。現在のブロック矢印の規則は、縦方向に少しでも重なる図形を候補にするため、「矢印: 右 4」が AA と BB に行1〜2つ分だけ重なっていても候補にする。「矢印: 右 4」は AA・BB の下、CC の上にあり、見た目から意図を決められない。

利用者の判断は次のとおりである。対象は医療分野の業務フロー図が中心で、再現率より精度を優先する。曖昧な関係は Markdown に出力しない。代わりに `conversion_report.json` の既存の警告(`warnings`)に記録し、変換は続ける。変換は失敗にしない。`--strict` 指定時も失敗にしない(関係行は記法であり、Fidelity の判定に影響しないため)。警告のための新しいログファイルは作らない。この方針に伴い、初回の修正で導入した「不明」の出力(片側が見つからない関係)は、すべて廃止する。

追補のバグ条件は、次の式を初回のバグ条件の「ブロック矢印の関係」に加える。F は追補前、F' は追補後の変換処理を指す。

```pascal
FUNCTION isAmbiguousRelation(X)
  INPUT: X of type Connector OR BlockArrow
  OUTPUT: boolean

  IF X is Connector THEN
    RETURN (X.stCxn is present OR X.endCxn is present)
       AND (X.stCxn does not resolve OR X.endCxn does not resolve)
  END IF
  // BlockArrow
  RETURN NOT (hasOrthogonalRotation(X)
          AND exactlyOneStrongCandidate(X, tailSide)    // 交差軸の重なりが矢印の交差軸の長さの 50% 以上
          AND exactlyOneStrongCandidate(X, headSide))
END FUNCTION

// Property: Fix Checking(追補)
FOR ALL X WHERE isAmbiguousRelation(X) DO
  result ← convert'(X)
  ASSERT noRelationLineFor(X, result)
     AND exactlyOneWarningFor(X, result)
     AND conversionSucceeded(result)
END FOR

// Property: Preservation Checking(追補)
FOR ALL X WHERE NOT isAmbiguousRelation(X) DO
  ASSERT relationLines(F(X)) = relationLines(F'(X)) 重複の除去を除く
END FOR
```

バグ条件と性質(擬似コード)は次のとおり。F は修正前、F' は修正後の変換処理を指す。

```pascal
FUNCTION isBugCondition(X)
  INPUT: X of type SourceDocument
  OUTPUT: boolean

  RETURN hasShapeWithText(X)          // sp / grpSp 内の txBody に文字がある(xlsx、docx)
      OR hasConnectorWithEndpoints(X) // cxnSp の stCxn / endCxn が図形を指す
      OR hasBlockArrowShape(X)        // rightArrow, leftArrow, upArrow, downArrow, leftRightArrow
END FUNCTION
```

```pascal
// Property: Fix Checking
FOR ALL X WHERE isBugCondition(X) DO
  result ← convert'(X)
  ASSERT shapeTextEmittedWithPosition(result)
     AND connectorRelationsEmitted(result)
     AND blockArrowDirectionInferred(result)
     AND shapeTextIncludedInFidelityExpected(result)
     AND figureFailureWarningKept(result)
END FOR
```

```pascal
// Property: Preservation Checking
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT convert(X) = convert'(X)
END FOR
```

### 追補2(フォローアップ修正): Figure抽出失敗の行を Markdown に出さない

利用者の追加の判断は次のとおりである。Markdown には確定した内容だけを出力する。図の抽出に失敗したときに出る「> [Figure抽出失敗: 売上 #1 / xlsx-s01-001: 画像データがありません(描画オブジェクトの画像化に未対応または失敗)]」のような行は、docx、pdf、xlsx のすべての形式で、図形、グラフ、実際の画像の失敗を問わず、最終の Markdown に出力しない。失敗は `conversion_report.json` の警告として、図1つにつき1件、現在と同じ件数と文言で記録し続ける。変換は続ける。`--strict` の挙動は変えない。

調査で確認した事実は次のとおりである。

- この行は `src/doc2md/figures/extractor.py` の `extract_figures` が、抽出に失敗した図(`ImageRef`)を `Placeholder(reason_category="figure_extraction_failed")` に置換することで生まれ、`render/markdown_renderer.py` の `_render_placeholder` が `> [Figure抽出失敗: {位置} / {説明}]` の1行にする。
- `Placeholder` は、`figure_extraction_failed` のほかに、`pdf_parser.py` の Scanned_Page(OCR 未適用、`reason_category="other"`、ラベル「出力不可」)と、`text_unrenderable`(ラベル「テキスト出力不可」)にも使われる。これらは図の失敗とは別の種類で、本追補の対象外とする。変えるのは、`figure_extraction_failed` の `Placeholder` を作る箇所(`extract_figures`)と、そこでのキャプションの扱い、およびキャプションを期待テキストから差し引く Fidelity の入力(`orchestrator.py` の `fidelity`)だけである。
- 図の位置コメント(`figure-id`、`figure-position`、`figure-context-before`、`figure-context-after`)は、`_render_image` が成功した `ImageRef` を描画するときにだけ出る。失敗した図は `ImageRef` ごと置換されるため、`Placeholder` をなくしても、孤立したコメントは残らない。
- 採用済みのキャプション段落は、`figures/context.py` の `apply_figure_context` が図の直後の段落から `ImageRef.caption` に写し、`section.blocks` から削除する。失敗時には、`extract_figures` が `doc2md-conversion-quality-fixes` のタスク 3.2 の修正で、`Placeholder` の直後へ段落として復元している。
- 独立抽出(`fidelity/independent_extractor.py`)は、原文のキャプション段落を原文テキストとして含む。失敗した図のキャプションを Markdown から取り除くと、期待テキストにだけキャプションが残り、Fidelity 検証が欠落として報告し、`--strict` がファイルを失敗にする。ヘッダー・フッターと非表示シートは、`ExclusionRecord` を `conversion_report.json` の `exclusions` に記録し、`orchestrator.py` の `fidelity` が期待テキストから差し引くことで同じ問題を避けている。キャプションも、この仕組みを再利用する。

#### 追補2の判断の更新(キャプション)

利用者は、失敗した図について、前項の「キャプション段落を残す」規則を、次の規則で置き換えた。

- 図の抽出に失敗したとき、その図の採用済みのキャプションも Markdown に出力しない(`Paragraph` として復元しない)。
- キャプションは `conversion_report.json` に記録する。
- 変換は続ける。キャプションを取り除いたことを理由に `--strict` でファイルを失敗にしない。

追補2のバグ条件と性質(擬似コード)は次のとおり。F は追補2の前、F' は追補2の後の変換処理を指す。

```pascal
FUNCTION isFigureFailure(X)
  INPUT: X of type Figure   // docx / pdf / xlsx の ImageRef(図形、グラフ、画像を含む)
  OUTPUT: boolean

  RETURN extractionFails(X)   // 画像データなし、画像として開けない、変換に失敗
END FUNCTION

// Property: Fix Checking(追補2)
FOR ALL X WHERE isFigureFailure(X) DO
  result ← convert'(X)
  ASSERT NOT containsLine(result.markdown, "> [Figure抽出失敗")
     AND NOT containsFigureComments(result.markdown, X.figure_id)   // 孤立コメントなし
     AND (X.caption IS NULL OR NOT containsCaption(result.markdown, X.caption))    // キャプションも出さない
     AND (X.caption IS NULL OR captionRecordedInExclusions(result.report, X))      // category = failed_figure_caption
     AND fidelityDiffsCausedBy(X.caption, result) = 0                              // 期待テキストから差し引く
     AND exactlyOneWarningFor(X, result.report)                     // 件数・文言は F と同じ
     AND conversionSucceeded(result)
END FOR

// Property: Preservation Checking(追補2)
FOR ALL X WHERE NOT isFigureFailure(X) DO
  ASSERT F(X) = F'(X)
END FOR
```

### 追補3(フォローアップ修正): Figure抽出失敗の警告を毎回同じ文言にする

図の抽出に失敗したときの警告に、実行のたびに変わるメモリアドレスが含まれる。例: 「Figure抽出失敗 (docx-001, 位置: document #1): 画像を読み込めません: cannot identify image file <_io.BytesIO object at 0x000001F2...>」。同じ入力を変換しても `conversion_report.json` の警告が一致せず、比較や確認が難しい。

原因は `src/doc2md/figures/extractor.py` の `_open` が `raise FigureExtractionError(f"画像を読み込めません: {exc}")` で例外の文言をそのまま使うことである。Pillow の `PIL.UnidentifiedImageError` の文言には、`BytesIO` の `repr`(アドレス入り)が入る。

方針は次のとおり。警告は図1つにつき1件のまま、先頭の「Figure抽出失敗 (図ID, 位置: ...)」も変えない。理由の部分だけを、実行ごとに変わらない文言にする。

- `PIL.UnidentifiedImageError` は個別に捕捉し、「画像を読み込めません: 画像形式を判別できません(データの破損または未対応の形式)」の固定文言にする。
- それ以外の例外は、詳細を残す。ただし `<... at 0x...>` 形式のオブジェクト表記(正規表現 `<[^<>]*\bat 0x[0-9A-Fa-f]+>`)を `<画像データ>` に置換し、例外のクラス名を前に付ける(例: 「画像を読み込めません: OSError: ...」)。

```pascal
FUNCTION isUnstableWarning(X)
  INPUT: X of type Figure   // 抽出に失敗する図
  OUTPUT: boolean

  RETURN extractionFails(X) AND openRaisesWithObjectRepr(X)   // 例外の文言に "at 0x" を含む
END FUNCTION

// Property: Fix Checking(追補3)
FOR ALL X WHERE isUnstableWarning(X) DO
  w ← warningFor(convert'(X), X)
  ASSERT NOT contains(w.message, "0x")
     AND w.message = deterministicMessage(X)   // 同じ入力なら実行ごとに同一
     AND exactlyOneWarningFor(X)
END FOR

// Property: Preservation Checking(追補3)
FOR ALL X WHERE NOT isUnstableWarning(X) DO
  ASSERT F(X) = F'(X)
END FOR
```

## Bug Analysis

### Current Behavior (Defect)

1.1 WHEN .xlsx の描画に、テキストを持つ図形(`xdr:sp` の `xdr:txBody`、例: 「AA」「BB」の四角形)がある THEN the system 図形の名前と説明しか読まず、図形内のテキストを出力しない

1.2 WHEN .xlsx の描画に、グループ図形(`xdr:grpSp`)があり、その子の図形がテキストを持つ、または1つの図形のテキストが複数の段落からなる THEN the system 子の図形のテキストも、複数段落のテキストも出力しない

1.3 WHEN .xlsx の描画に、コネクタ(`xdr:cxnSp`)があり、`stCxn` と `endCxn` が図形の ID を指している THEN the system 接続先の ID を読まず、図形どうしの関係を出力しない

1.4 WHEN .xlsx の描画に、ブロック矢印(`rightArrow`、`leftArrow`、`upArrow`、`downArrow`、`leftRightArrow`)があり、矢印が2つの図形の間に置かれている THEN the system 矢印の向きも、どの図形からどの図形への関係かも出力しない(例: AA から BB への矢印が失われる)

1.5 WHEN .xlsx の図形にテキストが含まれる THEN the system Fidelity 検証の期待テキストに図形のテキストを含めないため、出力にテキストがなくても差異を報告しない(差異0件)

1.6 WHEN .docx の本文に、テキストボックスまたは図形内のテキスト(wps、DrawingML、VML)がある THEN the system そのテキストを出力しない、または他の本文と区別できる形で出力しない

1.7 WHEN .xlsx の描画に、ブロック矢印があり、矢印の向きの一方または両方の側に、交差方向(右向きなら縦方向)の重なりが矢印の長さの半分に満たない図形しかない(例: tests3.xlsx の「矢印: 右 4」は AA・BB と行1〜2つ分しか重ならず、CC とは重ならない) THEN the system 重なりが少しでもあれば候補にして、「> [図形の関係: AA → BB]」を出力する。同じ関係が「矢印: 右 2」と合わせて2回出力される

1.8 WHEN .xlsx の描画に、接続先の一方だけが解決できるコネクタ、または、側ごとの候補が1つに決まらない・回転や反転で向きが決まらないブロック矢印がある THEN the system 解決できない側を「不明」と出力する、または最も近い図形を推測で割り当てる

1.9 WHEN .xlsx の同じシートに、始点・終点・向きが同じ関係が複数ある THEN the system 同じ関係行をその回数だけ出力する

1.10 WHEN 図(.docx の画像、.pdf の画像、.xlsx の図形・グラフ・画像)の抽出に失敗する THEN the system Markdown に「> [Figure抽出失敗: {位置} / {図ID}: {理由}]」の行を出力する。この行は確定した内容ではなく、図の位置に残る診断メッセージであり、Markdown の読み手(人間と LLM)に誤った内容として届く(例: tests3.xlsx では「売上 #1」から「売上 #5」の5行が出る)

1.11 WHEN 図の抽出に失敗し、その図に採用済みのキャプション段落がある(例: .docx の画像の直後の「図1 四半期別売上推移」) THEN the system そのキャプションを、図がなくなった位置に通常の段落として復元して出力する。画像のない位置にキャプションだけが残り、失敗した図の説明が Markdown の確定した内容として読み手に届く。レポートにキャプションの記録はない

1.12 WHEN 図の画像データが壊れているなどで `_open` が画像を開けず、例外の文言にオブジェクトの `repr`(`<_io.BytesIO object at 0x...>`)が含まれる THEN the system 現在は、その文言が `conversion_report.json` の警告「Figure抽出失敗 (...)」にそのまま入る。アドレスは実行ごとに変わるため、同じ入力でも警告が毎回異なる

### Expected Behavior (Correct)

2.1 WHEN .xlsx の描画に、テキストを持つ図形がある THEN the system SHALL 図形内のテキストを、変更せずに、位置(アンカーのセル範囲。例: 「A12:B21」)とともにテキストとして出力する。位置は、図形のアンカーの開始セルから終了セルまでを A1 形式で表す。テキストを持たない図形(矢印など)は、テキストとしては出力しない

2.2 WHEN .xlsx の描画に、グループ図形、または複数段落のテキストを持つ図形がある THEN the system SHALL グループ内のすべての子の図形のテキストを出力し、複数段落のテキストは段落の順序と区切りを保って出力する

2.3 WHEN .xlsx の描画に、`stCxn` と `endCxn` を持つコネクタがある THEN the system SHALL 接続先の図形を ID から特定し、「A → B」の形式(A は始点の図形、B は終点の図形)で関係を出力する。図形にテキストがあればテキストで、なければ図形名で A と B を表す。始点または終点の一方が解決できない場合は、曖昧な関係として扱い、2.9 に従う(追補により、一方だけを出力して「不明」と書く挙動は廃止する)

2.4 WHEN .xlsx の描画に、ブロック矢印(`rightArrow`、`leftArrow`、`upArrow`、`downArrow`、`leftRightArrow`)がある THEN the system SHALL 矢印の種類と回転・反転から向きを決め、2.8 の厳格な規則を満たす場合だけ、「A → B」の形式で関係を出力する(`leftRightArrow` は「A ↔ B」)。例として、`rightArrow` が「AA」と「BB」の間にあれば「AA → BB」とする。規則を満たさない場合は 2.9 に従う。推測で図形を割り当てず、「不明」は出力しない

2.5 WHEN .xlsx の図形のテキストまたは関係を出力する THEN the system SHALL 既存の「Figure抽出失敗」警告を、これまでと同じ条件と形式で出力し続ける(図形のテキストを出力しても、警告は消さない)

2.6 WHEN Fidelity 検証で .xlsx を比較する THEN the system SHALL 図形のテキストを期待テキストに含める。図形のテキストが出力から欠落した場合は、欠落として差異を報告する。関係の矢印記号(「→」「↔」)は期待テキストに含めない

2.7 WHEN .docx の本文に、テキストボックスまたは図形内のテキストがある THEN the system SHALL そのテキストを、出力される位置の本文の流れの中に、段落の順序を保って出力する。実現できない形式(例: 図形がアンカーされた位置を特定できないもの)があれば、その旨を警告として記録し、黙って欠落させない

2.8 WHEN .xlsx のブロック矢印の関係を決める THEN the system SHALL 次の条件をすべて満たす場合にだけ関係を出力する。(a) 矢印の向きに沿った両側(始点側と終点側)のそれぞれに、交差方向(右向き・左向きなら縦、上向き・下向きなら横)の重なりが矢印の交差方向の長さの 50% 以上ある候補の図形がある。(b) 各側で (a) を満たす候補がちょうど1つである(同等に条件を満たす候補が複数あれば曖昧とする)。(c) 向きを、図形の回転(`a:xfrm` の `rot`)と反転(`flipH`、`flipV`)を反映して決める。回転が90度の倍数でない場合は曖昧とする。始点と終点は、決めた向きの後ろ側と先の側とする

2.9 WHEN .xlsx のコネクタまたはブロック矢印の関係が曖昧である(コネクタの接続先の一方が解決できない、またはブロック矢印が 2.8 の条件を満たさない) THEN the system SHALL Markdown に関係行を出力せず、`conversion_report.json` の既存の警告(`warnings`)に、曖昧な矢印またはコネクタごとに1件を記録して、変換を続ける。警告の文言は「図形の関係を特定できません: 矢印: 右 4 (C20:D25)」の形式(図形名と、アンカー範囲があれば括弧内に範囲)とし、位置にシート名を持たせる。変換は失敗にせず、`--strict` 指定時も警告だけで失敗にしない。新しいログファイルは作らない。「不明」という出力はどこにも残さない

2.10 WHEN .xlsx の同じシートに、始点・終点・向きがすべて同じ関係が複数ある THEN the system SHALL その関係行を1回だけ出力する(最初の出現位置に出力する)。重複を除いても、曖昧な矢印・コネクタごとの警告の件数は変えない

2.11 WHEN `tests3.xlsx` を変換する THEN the system SHALL 「> [図形の関係: AA → BB]」を1行だけ出力し、「矢印: 右 4」の関係行を出力せず、「矢印: 右 4 (C20:D25)」についての警告を1件だけ記録する。AA、BB、CC の図形テキストと位置、および「Figure抽出失敗」の警告(5件)は変えない

2.12 WHEN 追補により、`README.md`(既知の制約など)または既存仕様(`.kiro/specs/document-to-markdown-converter/`)に、「不明」の出力、または緩い推定の記述がある THEN the system SHALL 厳格な規則(2.8)、曖昧な関係の警告(2.9)、重複の除去(2.10)、「不明」の廃止に合わせて、同じ変更内で更新する

2.13 WHEN 図(.docx、.pdf、.xlsx のいずれでも、図形、グラフ、実際の画像を問わない)の抽出に失敗する THEN the system SHALL 「> [Figure抽出失敗: ...]」の行を Markdown に出力しない。失敗した図の `ImageRef` は Markdown から取り除き、その図の `figure-id`、`figure-position`、`figure-context-before`、`figure-context-after` のコメントも出力しない(孤立したコメントを残さない)

2.14 WHEN 図の抽出に失敗し、その図に採用済みのキャプション段落がある THEN the system SHALL そのキャプションを Markdown に出力しない(段落として復元しない)。キャプションは `conversion_report.json` の既存の `exclusions` に、採用済みのキャプション1件につき1件、`category` を `failed_figure_caption`、`excerpt` をキャプション全文(例: 「図1 四半期別売上推移」)、`location` を位置(.docx は `document`、.pdf は `page N`、.xlsx はシート名)として記録する。警告の件数と文言(2.15)は変えず、警告にキャプションを重ねて書かない。変換は続ける

2.15 WHEN 図の抽出に失敗する THEN the system SHALL 失敗を `conversion_report.json` の警告として、失敗した図1つにつき1件、現在と同じ件数と文言(「Figure抽出失敗 ({図ID}, 位置: {位置}): {理由}」)で記録し、変換を続ける。失敗した図の `figures` と `figures_extracted` の扱いも、現在と同じにする。`--strict` の挙動は変えない(図の失敗だけを理由にファイルを失敗にしない)。例として、`tests3.xlsx` の Markdown には「Figure抽出失敗」の行が0行で、レポートには「Figure抽出失敗」の警告が5件、曖昧な関係の警告(「矢印: 右 4 (C20:D25)」)が1件ある

2.16 WHEN 追補2により、`README.md`、既存仕様(`.kiro/specs/document-to-markdown-converter/` の `requirements.md`、`design.md`、`tasks.md`)、または `doc2md-conversion-quality-fixes` の仕様に、「失敗した図の位置にプレースホルダを出力する」旨の記述がある THEN the system SHALL 「Markdown には出力せず、`conversion_report.json` の警告にだけ記録する」に、同じ変更内で更新する。失敗した図のキャプションを「`Placeholder` の直後に復元する」旨の記述(`doc2md-conversion-quality-fixes` のタスク 3.2、`document-to-markdown-converter` の `design.md` など)は、「Markdown には出力せず、`exclusions` に記録する」に更新する。`Placeholder` の定義は、Scanned_Page(OCR 未適用)と `text_unrenderable` のために残るため、削除しない

2.17 WHEN Fidelity 検証で、失敗した図のキャプション(2.14)が独立抽出の原文テキストに含まれる THEN the system SHALL そのキャプションを、`exclusions` の `failed_figure_caption` の記録に従って、ヘッダー・フッター(`header`、`footer`)と同じ方法で期待テキストから差し引き、キャプションが Markdown にないことを欠落として報告しない(差異0件)。差し引くのは、記録1件につき、同じ位置の期待テキストのうち、その図の位置に対応する1か所だけである(同じ文面の別の段落を、まとめて差し引かない)。キャプションに対応する箇所が期待テキストに見つからない場合は、何も差し引かず、差異をそのまま報告する。キャプション以外のテキストの欠落と余分な文字は、引き続き差異として報告する。キャプションを取り除いたことだけを理由に、`--strict` でファイルを失敗にしない

2.18 WHEN 上記の修正が `README.md`(特長、既知の制約など)または既存仕様(`.kiro/specs/document-to-markdown-converter/` の `requirements.md`、`design.md`、`tasks.md`)の記載を変える、または明確にする THEN the system SHALL 該当箇所を同じ変更内で更新し、既知の制約として記載していた事項が解消した場合はその記載を削除する

2.19 WHEN 図の画像を開けずに抽出が失敗する THEN the system SHALL 警告の理由に、メモリアドレス(`0x...`)など実行ごとに変わる値を含めない。`PIL.UnidentifiedImageError` は「画像を読み込めません: 画像形式を判別できません(データの破損または未対応の形式)」とし、それ以外の例外は、オブジェクト表記 `<... at 0x...>` を `<画像データ>` に置換し、例外のクラス名を前に付けて詳細を残す(例: 「画像を読み込めません: OSError: ...」)。警告は図1つにつき1件で、先頭の「Figure抽出失敗 (図ID, 位置: ...)」は変えない。同じ入力を2回変換すると、警告はバイト単位で同一になる

### Unchanged Behavior (Regression Prevention)

3.1 WHEN .xlsx に図形がない、または図形が画像(`xdr:pic`)とグラフ(`xdr:graphicFrame`)だけである THEN the system SHALL CONTINUE TO 現在と同じ内容を出力する

3.2 WHEN .xlsx の通常の表、結合セルの HTML 表、コメント一覧、非表示シートの除外、数式の計算結果、方眼紙のラベルと値の組を変換する THEN the system SHALL CONTINUE TO 現在と同じ内容を出力する

3.3 WHEN .xlsx の図形について画像データを取り出せない THEN the system SHALL CONTINUE TO 「Figure抽出失敗」の警告と、レポート上の `figures` の扱いを現在と同じにする。図形や図の画像への描画は行わない

3.4 WHEN .xlsx のテキストを持たず、接続先もなく、矢印でもない図形(例: テキストなしの四角形)がある THEN the system SHALL CONTINUE TO 図形のテキストも関係も出力しない

3.5 WHEN .docx の見出し、段落、リスト、表、図、キャプション、ハイパーリンクを変換する THEN the system SHALL CONTINUE TO 現在と同じ Markdown を出力する

3.6 WHEN .pdf を変換する THEN the system SHALL CONTINUE TO 現在と同じ内容を出力する

3.7 WHEN 文書から実際に文字が欠落している、または原文にない文字が追加されている THEN the system SHALL CONTINUE TO Fidelity 検証で差異として報告し、`--strict` 指定時はそのファイルを失敗にする。`conversion_report.json` の既存の項目と形式も維持する

3.8 WHEN 同一の入力と設定で再変換する THEN the system SHALL CONTINUE TO 変換日時(Front Matter)を除き、バイト単位で同一の出力を生成する。図形の出力順は、描画内の図形の出現順(グループは入れ子の順)で固定する

3.9 WHEN 既存のテスト(`tests/`)を実行する THEN the system SHALL CONTINUE TO すべて成功する。ただし、修正前の誤った挙動(図形のテキストと関係を出力しないこと)を前提としたテストは、2.1〜2.7 の期待挙動に合わせて更新する。追補では、「不明」の出力や緩い推定を前提としたテストを、2.8〜2.10 の期待挙動に合わせて更新する

3.10 WHEN .xlsx のコネクタの両端が解決でき、または、ブロック矢印が 2.8 の条件をすべて満たす(例: `tests.xlsx` の「矢印: 右 2」と、`tests3.xlsx` の「矢印: 右 2」) THEN the system SHALL CONTINUE TO 「> [図形の関係: A → B]」を出力する。`tests.xlsx` の出力は変わらず、「AA → BB」は1回である

3.11 WHEN 関係が曖昧で警告を記録する THEN the system SHALL CONTINUE TO 図形テキスト(`ShapeText`)、位置コメント、「Figure抽出失敗」の警告、Fidelity 検証の結果を変えない。関係行は記法であり、Fidelity の期待値と比較しない。警告の追加で、`conversion_report.json` の既存の項目と形式を変えず、変換を失敗にしない(`--strict` を含む)

3.12 WHEN 同一の入力と設定で再変換する(追補) THEN the system SHALL CONTINUE TO 変換日時を除き、バイト単位で同一の Markdown と、同一の警告の順序を生成する。図形テキスト以外の内容(表、コメント、docx、PDF)は変わらない

3.13 WHEN 図の抽出に成功する THEN the system SHALL CONTINUE TO 画像参照、`figure-id`・`figure-position`・文脈のコメント、キャプション、`assets/` のファイルを現在と同じに出力する。抽出失敗の警告の件数と文言、`figures`、`figures_extracted`、サイズの記録も変えない

3.14 WHEN Scanned_Page(OCR 未適用)の `Placeholder`(`reason_category="other"`、「出力不可」)、`text_unrenderable` の `Placeholder`、または OCR・Vision のブロックを出力する THEN the system SHALL CONTINUE TO 現在と同じ行を出力する。追補2が取り除くのは、`figure_extraction_failed` の `Placeholder` だけである

3.15 WHEN 記法除去(`strip_converter_notation`)が「> [Figure抽出失敗: ...]」の行を含む Markdown を受け取る THEN the system SHALL CONTINUE TO その行を Converter_Notation として除去する(以前に出力された Markdown との互換と、`Placeholder` の描画の単体テストのため)。新しい変換結果にはこの行が出ないが、除去の正規表現は変えない

3.16 WHEN 図の抽出に失敗する(追補2) THEN the system SHALL CONTINUE TO 変換を成功のまま続け、残りの図と本文を処理する。曖昧な関係の警告、図形テキスト、位置コメント、Fidelity の判定も変えない。Fidelity の期待テキストは、失敗した図のキャプションを差し引く(2.17)ほかは変わらない(失敗行は記法で、期待値に含まれない)

3.17 WHEN 図の抽出に成功し、キャプションが採用される THEN the system SHALL CONTINUE TO キャプションを画像参照の下に1回だけ出力し、`exclusions` に `failed_figure_caption` を記録せず、Fidelity の期待テキストからも差し引かない

3.18 WHEN 失敗した図のキャプションを差し引く(2.17)場合に、同じ位置に同じ文面の別の段落がある、または、キャプション以外のテキストが出力から欠落している THEN the system SHALL CONTINUE TO 差し引いた1か所以外の同じ文面の段落を期待テキストに残し、実際の欠落と余分な文字を差異として報告し、`--strict` 指定時はそのファイルを失敗にする

3.19 WHEN `conversion_report.json` を出力する THEN the system SHALL CONTINUE TO 既存の項目と形式を変えない。`exclusions` の各要素は、既存と同じ `category`、`excerpt`、`location` の3項目とし、`category` の値として `failed_figure_caption` を追加するだけにする。`hidden_sheet`、`empty_row`、`empty_column`、`header`、`footer` の記録と、Fidelity の `excluded_ranges` は変えない
3.20 WHEN 図の抽出が成功する、または抽出に失敗してもその理由にオブジェクトの `repr` が含まれない(画像データなし、描画オブジェクトの画像化に未対応など) THEN the system SHALL CONTINUE TO 現在と同じ警告の文言と件数、同じ Markdown と `conversion_report.json` を出力する。`figures`、`figures_extracted`、`--strict` の挙動も変えない
