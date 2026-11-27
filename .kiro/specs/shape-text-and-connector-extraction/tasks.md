# Implementation Plan

- [x] 1. バグ条件の探索テストを書く
  - **Property 1: Bug Condition** - 図形テキストとコネクタ・矢印の関係の欠落
  - **重要**: 修正を実装する前に、このプロパティベーステストを書く
  - **重要**: このテストは修正前のコードで必ず失敗する。失敗は不具合の存在を示す
  - **テストまたはコードを修正して通そうとしてはならない**
  - **目的**: 不具合を示す反例を出し、設計書の原因仮説を確認する
  - **絞り込み方針**: 決定的な不具合は、失敗する具体的な入力に絞る。openpyxl は図形を書けないので、`..\pdftool-compare\samples\tests.xlsx` と同じ構造の描画(`xl/drawings/drawing1.xml`)を持つ最小の xlsx を、テスト内で zip から組み立てる。docx も `document.xml` をテスト内で組み立てる
  - テストは `tests/test_shape_text_exploration.py` に置く。期待挙動(設計書の `expectedBehavior`)を表明する。以下の項目を含める
    - xlsx: 「AA」「BB」の四角形を持つ描画を変換し、位置コメント(`A12:B21`、`E11:E20`)付きで「AA」「BB」が出力されること(`hasShapeWithText`)
    - xlsx: AA と BB の間の `rightArrow` で、「> [図形の関係: AA → BB]」が出力されること(`hasBlockArrowShape`)
    - xlsx: `stCxn` / `endCxn` を持つ `cxnSp` で、「開始 → 終了」の関係が出力されること。`endCxn` だけの場合は「不明 → 終了」になること(`hasConnectorWithEndpoints`)
    - xlsx: グループ図形の子のテキストと、2段落のテキストが、順序と区切りを保って出力されること
    - xlsx: Fidelity の期待テキストに「AA」「BB」が含まれ、出力から図形テキストを欠落させると差異が報告されること。関係の矢印記号は期待テキストに含まれないこと
    - xlsx: 既存の「Figure抽出失敗」の警告が、同じ件数と形式で残ること
    - docx: wps(`mc:AlternateContent`)、DrawingML、VML のテキストボックスのテキストが、アンカー段落の直後に出力されること
    - docx: 独立抽出でテキストボックスの文字が1回だけ期待値に現れること(二重計上がないこと)
    - docx: アンカー位置を特定できないテキストボックスで、警告が1件記録され、テキストは出力されず、Fidelity が欠落を報告すること
  - 修正前のコードでテストを実行する
  - **期待される結果**: テストが失敗する(不具合の存在を示す正しい結果)
  - 反例を記録する。例: 出力に「Figure抽出失敗」の3行しかなく「AA」「BB」も関係行もない、Fidelity の差異が0件、docx の期待値にテキストボックスの文字が2〜3回入る
  - テストを書き、実行し、失敗を記録できたらタスクを完了とする
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

- [x] 2. 保存のプロパティテストを書く(修正の実装前)
  - **Property 2: Preservation** - 図形を含まない入力の出力
  - **重要**: 観察優先の手順に従う
  - 修正前のコードで、`isBugCondition` が偽の入力の出力(Markdown と `conversion_report.json`)を観察して記録する
    - 図形がない xlsx、および `xdr:pic` と `xdr:graphicFrame` だけの描画を持つ xlsx(`figures` と出力)
    - 通常の表、結合セルの HTML 表、コメント一覧、非表示シート、数式の結果、方眼紙のラベルと値の組
    - テキストなし・接続なし・矢印でない図形(例: テキストなしの四角形)は、図形テキストも関係も出さず、「Figure抽出失敗」だけが出る
    - テキストボックスのない docx(見出し、段落、リスト、表、図、キャプション、ハイパーリンク)の Markdown と、独立抽出の結果
    - PDF の変換結果
    - 文字を1つ欠落させた、または追加した変換結果で、Fidelity が `missing` または `extra` を報告する
    - 同じ入力を2回変換した出力が、変換日時を除いてバイト単位で同一である
  - 観察した出力を表明するプロパティベーステストを `tests/test_shape_text_preservation.py` に書く
    - 性質: 図形を持たない、または画像・グラフだけの描画を持つ任意の xlsx で、出力と `figures` が修正前と一致する(要件3.1、3.2)
    - 性質: テキストなし・接続なし・矢印でない任意の図形で、図形テキストと関係が出力されず、`ImageRef` の個数と `figure_id`(`xlsx-s{sheet:02d}-{n:03d}`)が変わらない(要件3.3、3.4)
    - 性質: テキストボックスを持たない任意の docx で、Markdown と独立抽出の結果が修正前と一致する(要件3.5)
    - 性質: 任意の文字列から非空白文字を1つ削除または追加した組で、Fidelity が差異を1件以上報告する(要件3.7)
  - hypothesis の `settings`(`max_examples`、`deadline`)は既存の `tests/` に合わせる
  - 修正前のコードでテストを実行する
  - **期待される結果**: テストが成功する(保存すべき基準の挙動を確認できる)
  - テストを書き、実行し、修正前のコードで成功したらタスクを完了とする
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8_

- [x] 3. 図形テキストとコネクタ・矢印の関係の抽出を実装する

  - [x] 3.1 モデルに新しいブロック型を追加する
    - `src/doc2md/model.py` に `ShapeText(name: str, paragraphs: list[str], range: str | None = None)` を追加する
    - `ShapeRelation(source: str | None, target: str | None, direction: Literal["→", "↔"])` を追加する。`None` は不明を表す
    - `Block` の共用体に両方を加える
    - `tests/test_model.py` に、両ブロックの生成と既定値の単体テストを追加する
    - _Bug_Condition: isBugCondition(X) from design_
    - _Expected_Behavior: expectedBehavior(result) from design_
    - _Preservation: 既存の `Block` 型の振る舞いは変えない(3.5)_
    - _Requirements: 2.1, 2.3, 2.4, 3.5_

  - [x] 3.2 xlsx パーサで描画の図形を読み取り、テキストとアンカー範囲を出力する
    - `src/doc2md/parsers/xlsx_parser.py` に `_parse_drawing(root) -> DrawingContent` を追加する。`DrawingContent` は `figures: list[tuple[str, str]]`(現在の `_drawing_shapes` と同じ内容)と `shapes: list[LeafShape]` を持つ。`_drawing_shapes` はこれを返す薄いラッパとして残す
    - `LeafShape` は `id`、`name`、`kind`(`shape` / `connector`)、`prst`、`paragraphs`、`anchor`(`from` / `to` の列・行・オフセット、またはなし)、`st_id`、`end_id` を持つ
    - `xdr:grpSp` は子の `xdr:sp`、`xdr:cxnSp`、入れ子の `xdr:grpSp` を文書順に展開し、子の位置はグループのアンカーを使う。`xdr:pic` と `xdr:graphicFrame` は読み飛ばす
    - アンカー内の `mc:AlternateContent` は `mc:Choice` を読み、`mc:Fallback` は読まない。この経路の図形は `shapes` にだけ加え、`figures` には加えない(Figure の個数を変えない)
    - テキストは `xdr:txBody` の `a:p` ごとに `a:r/a:t` と `a:fld/a:t` を連結し、`a:br` は `"\n"` にする。文字は変更しない(strip・正規化なし)。空の段落は `paragraphs` に入れない
    - `_shape_anchors` の戻り値を `dict[str, DrawingContent]` にする。同じシートに複数の描画があれば `figures` と `shapes` をそれぞれ連結する
    - `_anchor_range(frm, to)` を追加し、設計書の決定 (1) の規則(`to` のオフセットが0なら1つ前の列・行、終了が開始より前なら開始に揃える、同一セルは1セル表記、`oneCellAnchor` は開始セルのみ、`absoluteAnchor` は範囲なし)を実装する。`a1` は `openpyxl.utils.get_column_letter(col + 1) + str(row + 1)` とする
    - `_figures` は `DrawingContent.figures` を使い、現在と同じ `ImageRef`(1アンカーにつき1件、`figure_id` の規則も同じ)を作る
    - `_sheet` が、`_figures` の後(コメント一覧の前)に、描画内の出現順で、テキストを持つ図形の `ShapeText` を `blocks` に加える
    - `tests/test_xlsx_parser.py` に、`_anchor_range` のサンプル3図形(`A12:B21`、`C14:D18`、`E11:E20`)、`to` のオフセット0(`B3:C5`)、1セル、終了が開始より前、`oneCellAnchor`、`absoluteAnchor` の単体テストを追加する
    - 同ファイルに、複数段落、`a:br`、`a:fld`、空の段落、グループの入れ子、`mc:Choice` / `mc:Fallback` の単体テストを追加する
    - 任意のアンカー(`from` / `to` の列・行・オフセット)で、`_anchor_range` の結果が有効な A1 範囲になり、開始セルが終了セル以前であることを確認するプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasShapeWithText(X)_
    - _Expected_Behavior: shapeTextEmittedWithPosition(result)_
    - _Preservation: `figures` の個数と `figure_id`、画像・グラフだけの描画、テキストのない図形の出力は変わらない(3.1、3.3、3.4)_
    - _Requirements: 2.1, 2.2, 2.5, 3.1, 3.3, 3.4, 3.8_

  - [x] 3.3 xlsx パーサでコネクタとブロック矢印の関係を解決して出力する
    - `src/doc2md/parsers/xlsx_parser.py` に `_resolve_relations(shapes) -> list[ShapeRelation | None]` を追加する(図形ごとに1件、出現順)
    - 表示名は、図形にテキストがあれば段落を空白で連結し改行を空白にした文字列、なければ図形名とする
    - コネクタ(`cxnSp`)は、`st_id` と `end_id` を同じ描画内の `id` で引く。両方が `None` なら何も出力しない。片方だけ解決できた場合、他方は `None`(不明)にする。向きは常に `→` とし、矢じり(`headEnd` / `tailEnd`)は解釈しない
    - ブロック矢印は、設計書の近似(`x = col + colOff / 609600`、`y = row + rowOff / 190500`)で、`rightArrow` / `leftArrow` / `downArrow` / `upArrow` / `leftRightArrow`(向きは `↔`)ごとに、反対側と先の側で最も近い図形を探す。候補はブロック矢印とコネクタ以外のすべての図形である。縦(横)方向の範囲が重なる候補に限り、距離が等しい場合は出現順の早いものを選び、一致する候補がない側は `None` にする。同じグループ内の兄弟は候補にしない
    - 両側とも `None` のブロック矢印は、何も出力しない
    - `_sheet` が、図形ごとに、テキストがあれば `ShapeText`、コネクタか矢印であれば `ShapeRelation` の順で `blocks` に加える(タスク 3.2 の出力と合わせて、順序は描画内の出現順で固定する)
    - `tests/test_xlsx_parser.py` に、コネクタ(両端、片端、存在しない ID)、5種類のブロック矢印(向き、最も近い図形、距離が等しい場合、該当なし、両側不明)、テキストなしの図形名による表記の単体テストを追加する
    - 任意の図形の配置で、ブロック矢印の始点と終点が、矢印の向きの側にある図形から選ばれる(反対側の図形を選ばない)ことを確認するプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasConnectorWithEndpoints(X) OR hasBlockArrowShape(X)_
    - _Expected_Behavior: connectorRelationsEmitted(result) AND blockArrowDirectionInferred(result)_
    - _Preservation: テキストなし・接続なし・矢印でない図形は何も出力しない(3.4)。出力順は出現順で固定(3.8)_
    - _Requirements: 2.3, 2.4, 3.4, 3.8_

  - [x] 3.4 レンダラに `ShapeText` と `ShapeRelation` の出力を追加する
    - `src/doc2md/render/markdown_renderer.py` の `_render_block` に、`ShapeText` と `ShapeRelation` を追加する
    - `ShapeText`: 1行目に `_comment("shape", {"range": "A12:B21", "name": "..."})` を出力する。`range` が `None` ならキーを省き、`name` も空ならコメントを省く。続けて段落ごとに1行を、そのまま出力する(強調・リンクの記号化はしない)
    - `ShapeRelation`: `> [図形の関係: A → B]` の1行引用とする。不明な側は `不明`。表示名の改行は `_one_line` で空白にする
    - `tests/test_markdown_renderer.py` に、両ブロックの出力形式、`range` なし、`name` なし、不明な側、`↔` の単体テストを追加する
    - _Bug_Condition: isBugCondition(X) from design_
    - _Expected_Behavior: shapeTextEmittedWithPosition(result) AND connectorRelationsEmitted(result)_
    - _Preservation: 既存ブロックの出力は変わらない(3.1、3.2、3.5)_
    - _Requirements: 2.1, 2.3, 2.4, 3.2, 3.5_

  - [x] 3.5 記法除去で関係行を Converter_Notation として扱う
    - `src/doc2md/fidelity/notation.py` の `strip_converter_notation` で、`_PLACEHOLDER_LINE` の正規表現に `図形の関係` を加え、関係行を全体として除去する
    - `strip_grid_label_separator=True` のとき、`<!-- shape: ... -->` コメントの次の行から次の空行までを図形テキストとして扱い、最初の「: 」の除去を適用しない
    - 位置コメント(`<!-- shape: ... -->`)が既存の `<!-- ... -->` の除去対象であることを確認し、対象でなければ加える
    - `tests/test_notation.py` に、関係行の除去(矢印記号と図形名が復元テキストに残らない)、位置コメントの除去、方眼紙シートで図形テキストの「: 」が保持されることの単体テストを追加する
    - _Bug_Condition: isBugCondition(X) where hasConnectorWithEndpoints(X) OR hasBlockArrowShape(X)_
    - _Expected_Behavior: shapeTextIncludedInFidelityExpected(result)(矢印記号は期待テキストに含めない)_
    - _Preservation: 既存の Converter_Notation の除去と方眼紙の区切り除去は変わらない(3.2、3.7)_
    - _Requirements: 2.6, 3.2, 3.7_

  - [x] 3.6 独立抽出に xlsx の図形テキストを加え、docx の二重計上を直す
    - `src/doc2md/fidelity/independent_extractor.py` に `_sheet_shape_texts(zf, sheet_path)` を追加する。シートの `.rels` の `/drawing` 関係から描画 XML を読み、パーサの関数は呼ばない。`mc:Fallback` 配下を除く全 `xdr:sp/xdr:txBody` について、`a:p` ごとに `a:t` を連結し(`a:br` は `"\n"`)、空でない段落を文書順に並べる
    - `extract_xlsx_segments` は、各シートの値の列の後ろに、この段落の列を加える
    - `extract_docx_segments` は、各 `w:p` の本文を、その段落自身の `w:t` だけにする。`w:txbxContent` の子孫と `mc:Fallback` 配下は外側の段落の本文に含めず、`mc:Fallback` 配下の段落は読み飛ばす。内側の段落は `root.iter(w:p)` が別の段落として拾う
    - `tests/test_independent_extractor.py` に、xlsx の図形テキスト(複数段落、グループ、`mc:Fallback` の除外、非表示シートの除外)、docx の二重計上の解消、テキストボックスを持たない docx で結果が変わらないことの単体テストを追加する
    - 任意のテキストの図形で、変換結果の復元テキストと独立抽出の期待値が一致し、Fidelity の差異が0件になることを確認するプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasShapeWithText(X)_
    - _Expected_Behavior: shapeTextIncludedInFidelityExpected(result)_
    - _Preservation: 図形のない xlsx、テキストボックスのない docx の期待値は変わらない。実際の欠落と余分な文字は引き続き差異になる(3.1、3.5、3.7)_
    - _Requirements: 2.6, 3.1, 3.5, 3.7_

  - [x] 3.7 docx パーサでテキストボックスのテキストを出力する
    - `src/doc2md/parsers/docx_parser.py` の `_run` で、`w:drawing`、`mc:AlternateContent` の `mc:Choice` 直下の `w:drawing`、`mc:Fallback` 外の `w:pict` から、最も外側の `w:txbxContent` を集める。`mc:Fallback` 配下は読まない。画像の扱い(`_drawing`、`_pict`)は変えず、`AlternateContent` から新しい `ImageRef` を作らない
    - 各 `w:txbxContent` について、`iter(w:p)` の順に `w:t`・`w:tab`・`w:br` を段落自身の分だけ連結し、空でない段落を `paragraphs` に入れる。図形名は `wp:docPr/@name` か `v:shape/@id`、なければ空とする
    - 取り出した `w:txbxContent` を、出力済みの集合(要素の `id()`)に記録する
    - `inline_items` の戻り値に `ShapeText` を含め、`_paragraph` は、その段落のブロックを出した直後に `ShapeText` を `out` へ追加する(段落を分割しない)。表のセル内のテキストボックスは、そのセルの段落の直後に、段落を行として加える
    - `_parse` で本文の走査後に、`document.xml` 内の全 `w:txbxContent`(`mc:Fallback` 配下と入れ子の内側を除く)のうち、出力済みの集合にないものについて、`Warning(message="テキストボックス内のテキストを出力できません: 本文中のアンカー位置を特定できませんでした(先頭: ...)", location="document")` を `ctx.warnings` に1件ずつ加える。先頭は最大30文字で、テキストは出力しない
    - ヘッダーとフッターのテキストボックスは対象外とする
    - `tests/test_docx_parser.py` に、wps / DrawingML / VML のテキストボックス、複数段落、入れ子、表のセル内、`mc:Fallback` の重複排除、アンカーを特定できないテキストボックスの警告と非出力、`mc:AlternateContent` から `ImageRef` が増えないことの単体テストを追加する
    - _Bug_Condition: isBugCondition(X) where hasShapeWithText(X)(docx の `w:txbxContent`)_
    - _Expected_Behavior: shapeTextEmittedWithPosition(result)(docx はアンカー段落の直後。特定できなければ警告)_
    - _Preservation: 見出し、段落、リスト、表、図、キャプション、ハイパーリンクの出力は変わらない(3.5)_
    - _Requirements: 2.7, 3.5_

  - [x] 3.8 README.md を更新する
    - `README.md` を UTF-8 で読み、現在の記載を確認してから編集する
    - 「特長」: xlsx の図形テキストと関係(コネクタ、ブロック矢印)、docx のテキストボックスを出力することを追記する
    - 「既知の制約」: 図形と矢印は画像化しないこと、ブロック矢印の関係は位置からの推定で見つからない側は「不明」と出力すること、コネクタの矢じりの向きは解釈せず常に「始点 → 終点」とすること、docx のテキストボックスで本文中のアンカーを特定できないものは出力せず警告することを追記する
    - 現在の `README.md` に図形に関する制約の記載がなければ、解消した記載の削除は不要であることを確認する
    - _Requirements: 2.18_

  - [x] 3.9 既存仕様 `document-to-markdown-converter` を更新する
    - **文字コードの注意**: 次の3ファイルは UTF-8 である。読むときも書くときも UTF-8 を指定する(PowerShell では `Get-Content -Encoding utf8` を使う)。BOM の有無と改行コードは元のまま保つ
    - 編集の前に、UTF-8 で読み、該当する要件番号と行を確認する。確認済みの位置は設計書の記述による目安であり、行番号がずれていれば実際の位置を探す
    - `.kiro/specs/document-to-markdown-converter/requirements.md`: 要件9.6(図形内テキスト)に、xlsx の図形とコネクタ(関係の出力)を加える
    - `.kiro/specs/document-to-markdown-converter/design.md`: 335〜336 行付近の Figure 抽出の記述と、351 行付近の図形内テキストの記述に、`ShapeText`・`ShapeRelation` と出力形式、Fidelity 期待値への図形テキストの追加を加える
    - `.kiro/specs/document-to-markdown-converter/tasks.md`: 194 行付近の「図形は `FigureRef` として収集する」に、図形テキストと関係の出力を加え、本修正の `shape-text-and-connector-extraction` の `tasks.md` への参照を注記する。完了済みタスクの `[x]` の状態は変えない
    - 更新後に、3ファイルを UTF-8 で読み直し、文字化けがなく、番号の参照が正しいことを確認する
    - _Requirements: 2.18_

  - [x] 3.10 バグ条件の探索テストが成功することを確認する
    - **Property 1: Expected Behavior** - 図形テキストとコネクタ・矢印の関係の出力
    - **重要**: タスク1と同じテストを再実行する。新しいテストは書かない
    - タスク1のテストは期待挙動を表明している。成功すれば、期待挙動が満たされたことを確認できる
    - タスク1の探索テストを実行する
    - **期待される結果**: テストが成功する(不具合が修正されたことの確認)
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7_

  - [x] 3.11 保存のテストが引き続き成功することを確認する
    - **Property 2: Preservation** - 図形を含まない入力の出力
    - **重要**: タスク2と同じテストを再実行する。新しいテストは書かない
    - タスク2の保存のプロパティテストを実行する
    - **期待される結果**: テストが成功する(回帰がないことの確認)
    - 修正後もすべてのテストが成功することを確認する

- [x] 4. サンプルと全テストで最終確認する
  - 修正前の誤った挙動(図形のテキストと関係を出力しないこと)を前提とした既存テストがあれば、2.1〜2.7 の期待挙動に合わせて更新する(要件3.9)
  - `..\pdftool-compare\samples\tests.xlsx` を、修正後の doc2md で再変換する(Fidelity あり、`--strict` を指定する)。出力先は `pdftool-compare\out-doc2md\` とする。コマンドは `make_samples.py` と既存の出力の作り方を確認して合わせる
  - `tests.xlsx` の出力に、位置コメント付きの「AA」(`A12:B21`)と「BB」(`E11:E20`)、「> [図形の関係: AA → BB]」の1行、「Figure抽出失敗」の3行があることを確認する。Fidelity 差異が0件で、終了コードが 0 であることを確認する(注記: Markdown の失敗行は追補2で廃止。追補2の後は、Markdown に「Figure抽出失敗」の行は0行で、同じ件数の警告が `conversion_report.json` にだけ記録される)
  - `sales.xlsx`、`report.docx`、`report.pdf` を再変換し、出力が修正前と変わらないことを確認する(要件3.1、3.2、3.5、3.6)
  - 同じ入力を2回変換し、変換日時を除いて出力が同一であることを確認する(要件3.8)
  - 図形テキストを出力から削除した変換結果で、Fidelity が欠落を報告し、`--strict` が失敗することを確認する(要件3.7)
  - `pdftool` のルートで全テスト(`python -m pytest tests`)を実行する。長時間のウォッチモードは使わない
  - 結果と、サンプルの出力で確認した内容を記録する
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.18, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9_

- [x] 5. チェックポイント - すべてのテストが成功することを確認する
  - すべてのテストが成功することを確認する。疑問があれば、ユーザーに確認する

- [x] 6. 追補: 曖昧な関係の抑止(`tests3.xlsx` の誤出力の修正)

  - [x] 6.1 追補のバグ条件の探索テストを書く(`tests3.xlsx` 相当の配置)
    - **Property 3: Bug Condition(追補)** - 曖昧な関係の誤出力
    - **重要**: 実装の前に書く。このテストは追補前のコードで必ず失敗する。テストまたはコードを修正して通そうとしてはならない
    - `tests/test_shape_relation_ambiguity_exploration.py` に置く。`tests3.xlsx` と同じ構造の描画を、テスト内で zip から組み立てる(AA = `A12:B21`、「矢印: 右 2」= 列2〜3・行13〜17、BB = `E11:E20`、「矢印: 右 4」= `C20:D25`、CC = `C27:D36`。コネクタなし)
    - 表明する内容: 「> [図形の関係: AA → BB]」がちょうど1行であること。「矢印: 右 4」の関係行がないこと。`warnings` に「図形の関係を特定できません: 矢印: 右 4 (C20:D25)」(位置はシート名)が1件だけあること。AA・BB・CC の図形テキストと位置コメント、「Figure抽出失敗」の警告(5件)が変わらないこと。出力に「不明」を含む関係行がないこと。変換が成功し、`--strict` でも失敗にならないこと
    - 追加の表明: 片側の `stCxn` / `endCxn` だけがあるコネクタで、関係行がなく警告が1件であること。同じ関係の `rightArrow` が2つあるとき、関係行が1回であること
    - 追補前のコードでテストを実行し、失敗(関係行が2行になる、警告がない)を反例として記録する
    - _Requirements: 1.7, 1.8, 1.9_

  - [x] 6.2 追補の保存のテストを書く(実装の前)
    - **Property 4: Preservation(追補)** - 曖昧でない関係と周辺の出力
    - 追補前のコードで、曖昧でない入力の出力を観察して記録する。`tests/test_shape_relation_preservation.py` に表明を書く
      - `tests.xlsx` 相当の描画で、「> [図形の関係: AA → BB]」が1回で、図形テキスト、位置コメント、「Figure抽出失敗」の3行が変わらないこと(3.10)
      - 両端が解決できるコネクタの「始点 → 終点」が変わらないこと(3.10)
      - 2つの図形の間にあって、交差方向が完全に重なる `rightArrow` / `leftArrow` / `upArrow` / `downArrow` / `leftRightArrow` の関係が変わらないこと(3.10)
      - 矢印・コネクタを持たない描画、図形のない xlsx、docx、PDF の出力が変わらないこと(3.11、3.12)
      - 同じ入力を2回変換した出力が、変換日時を除いてバイト単位で同一であること(3.12)
    - 追補前のコードでテストを実行する。**期待される結果**: すべて成功する
    - _Requirements: 3.10, 3.11, 3.12_

  - [x] 6.3 `xlsx_parser.py` で回転・反転を読み取り、関係を厳格に解決する
    - `LeafShape` に `rot`(既定 0)、`flip_h`、`flip_v`(既定 偽)を加え、`_parse_drawing` が `xdr:spPr/a:xfrm` の `rot`・`flipH`・`flipV` を読む
    - `_arrow_relation` を、設計書の追補の規則に書き換える。向きは、反転を先に、`rot` を後に適用して決める。`rot` が 90度の倍数でなければ曖昧とする。矢印の見た目の範囲は、90度・270度の回転で幅と高さを入れ替える。各側の候補は、交差方向の重なりが矢印の交差方向の長さの 50% 以上のものとし、各側でちょうど1つのときだけ採用する。距離による選択と、不明(`None`)の側を持つ関係を作る処理は削除する。矢印の交差方向の長さが 0 以下なら曖昧とする
    - `_resolve_relations` を、コネクタの片側不明も曖昧とするように変更する。`stCxn` も `endCxn` もないコネクタは、関係ではないので、出力も警告もしない。曖昧な図形の一覧を警告の材料として返す
    - 同じシート内で `(source, target, direction)` が同じ関係を1回だけ出力する(最初の出現位置)。警告の件数は重複の除去の影響を受けない
    - `_sheet` が、曖昧な図形ごとに、`Warning(message="図形の関係を特定できません: {表示名} ({範囲})", location=シート名)` を `ctx.warnings` に、描画内の出現順で加える。範囲がなければ括弧を省く。新しいログファイルは作らない
    - `tests/test_xlsx_parser.py` を更新する。初回の「不明」と「最も近い図形」を前提としたテストを、追補の規則に書き換える。重なりが 50% ちょうど / 未満、候補が2つ、候補が0個、`rot` が 90 / 180 / 270 度と 45度、`flipH` / `flipV`、`leftRightArrow` の `↔`、コネクタの片側不明、重複の除去、警告の文言と位置の単体テストを追加する
    - 任意の配置で、出力された関係の始点と終点が、各側でちょうど1つの 50% 以上の重なりを持つ図形であること、曖昧な矢印・コネクタの数と警告の数が一致すること、関係行に重複も「不明」もないことを確認するプロパティテストを追加する
    - _Bug_Condition: isAmbiguousRelation(X)_
    - _Expected_Behavior: noRelationLineFor(X) AND exactlyOneWarningFor(X) AND conversionSucceeded_
    - _Preservation: 曖昧でない関係、図形テキスト、`figures` の個数と `figure_id` は変えない(3.10、3.11)_
    - _Requirements: 1.7, 1.8, 1.9, 2.8, 2.9, 2.10, 3.10, 3.11, 3.12_

  - [x] 6.4 レンダラの後方互換と記法除去を確認する
    - `src/doc2md/render/markdown_renderer.py` の `ShapeRelation` で、`None` の側を「不明」と出力する既存の処理を残す(パーサは `None` を渡さなくなるが、後方互換のため削除しない)。既存のレンダラのテストが成功することを確認する
    - `src/doc2md/fidelity/notation.py` が、関係行を従来どおり除去することを確認する。警告の追加が Fidelity の期待値と差異に影響しないこと(3.11)を、テストで確認する
    - 変換が警告を持っていても、`--strict` で終了コードが 0 であること(曖昧な関係だけが警告の原因の場合)を、`tests/` の CLI のテストで確認する
    - _Requirements: 2.9, 3.11_

  - [x] 6.5 `README.md` と既存仕様を更新する
    - **文字コードの注意**: UTF-8 で読み書きする。BOM の有無と改行コードは元のまま保つ
    - `README.md`: 既知の制約の「見つからない側は『不明』と出力する」を、次の内容に置き換える。ブロック矢印の関係は、矢印の向きの両側に、交差方向の重なりが 50% 以上の図形がちょうど1つある場合だけ出力する。回転・反転を反映し、90度の倍数でない回転は曖昧とする。曖昧な矢印とコネクタは、関係行を出力せず `conversion_report.json` の警告に記録する(変換は失敗にしない。`--strict` も同じ)。「不明」は出力しない。同じ関係は1回だけ出力する
    - `.kiro/specs/document-to-markdown-converter/`(`requirements.md`、`design.md`、`tasks.md`)で、タスク 3.9 で加えた図形の関係の記述に「不明」や緩い推定があれば、同じ内容に更新する。完了済みタスクの `[x]` は変えない
    - `.kiro/specs/shape-text-and-connector-extraction/design.md` の初回の記述(「不明」)が、追補への参照つきになっていることを確認する
    - 更新後に UTF-8 で読み直し、文字化けがないことを確認する
    - _Requirements: 2.12_

  - [x] 6.6 追補の探索テストと保存のテストが成功することを確認する
    - **Property 3: Expected Behavior(追補)** - タスク 6.1 のテストを再実行する。新しいテストは書かない。**期待される結果**: 成功する
    - **Property 4: Preservation(追補)** - タスク 6.2 のテストを再実行する。**期待される結果**: 成功する
    - 初回のタスク 1 と 2 のテストも再実行し、成功することを確認する(「不明」を前提としたアサーションがあれば、追補の期待挙動に合わせて更新し、理由を記録する)
    - _Requirements: 2.8, 2.9, 2.10, 2.11, 3.10, 3.11, 3.12_

  - [x] 6.7 全テストを再実行する
    - `pdftool` のルートで `python -m pytest tests` を実行する(ウォッチモードは使わない)
    - 追補前に成功していたテストが、すべて成功することを確認する。更新したテストは、更新の理由を記録する
    - _Requirements: 3.9_

  - [x] 6.8 サンプルで確認する
    - `tests.xlsx` を再変換する(Fidelity あり、`--strict` 指定。コマンドは初回のタスク 4 と同じ。出力先は `pdftool-compare\out-doc2md\`)。「> [図形の関係: AA → BB]」が1回で、出力が追補前と変わらないこと、Fidelity の差異が0件で、終了コードが 0 であることを確認する(3.10)
    - `..\pdftool-compare\samples\tests3.xlsx` を再変換する(出力は `out-doc2md\tests3\tests3.md`)。次を確認する。(1)「> [図形の関係: AA → BB]」が1行だけである。(2)「矢印: 右 4」の関係行がない。(3)`conversion_report.json` の `warnings` に「図形の関係を特定できません: 矢印: 右 4 (C20:D25)」が1件ある。(4)AA、BB、CC の図形テキストと位置コメントが変わらない。(5)「Figure抽出失敗」の警告が5件のままである。(6)出力に「不明」がない。(7)`--strict` で終了コードが 0 である
    - `sales.xlsx`、`report.docx`、`report.pdf` の出力が変わらないことを確認する(3.11、3.12)
    - 同じ入力を2回変換し、変換日時を除いて出力と警告の順序が同一であることを確認する(3.12)
    - 結果を記録する
    - 注記: 「Figure抽出失敗」の行を Markdown に出す前提の確認(5件など)は、追補2(6.9〜6.14)で「Markdown に0行、警告に5件」に置き換わる。6.8 を追補2の前に実施する場合は警告の件数だけを確認する。Markdown の失敗行は追補2で廃止
    - _Requirements: 2.8, 2.9, 2.10, 2.11, 3.10, 3.11, 3.12_

  - [x] 6.9 追補2: Figure抽出失敗の行を Markdown に出さない(探索テスト)
    - **Property 5: Bug Condition(追補2)** - 失敗した図の行が Markdown に出る
    - **重要**: 実装(6.10)の前に書く。このテストは追補2の前のコードで必ず失敗する。テストまたはコードを修正して通そうとしてはならない
    - `tests/test_figure_failure_hidden_exploration.py` に置く。docx(壊れた画像、キャプション「図1 四半期別売上推移」付きの壊れた画像を含む)、pdf(画像データなしの図と、直後のキャプション段落)、xlsx(`tests3.xlsx` と同じ構造の図形5つ)を、テスト内で組み立てて変換する
    - 表明する内容: Markdown に「Figure抽出失敗」を含む行がない。失敗した図の `figure-id`、`figure-position`、`figure-context-` のコメントがない(孤立コメントなし)。キャプション付きの図(docx の「図1 四半期別売上推移」)が失敗したとき、キャプションが Markdown のどこにも出ない(段落としても、画像参照の下にも出ない)。`conversion_report.json` の `exclusions` に `{"category": "failed_figure_caption", "excerpt": "図1 四半期別売上推移", "location": "document"}` が1件ある(pdf は `location` が `page N`)。Fidelity の差異が0件で、`--strict` でも成功する。同じ文面の段落が別の位置にもある文書で、その段落を Markdown から欠落させると `missing` が報告される。キャプション以外の本文の1文字を欠落させると、差異が報告され、`--strict` が失敗する。`conversion_report.json` の警告が、失敗した図1つにつき1件で、文言が「Figure抽出失敗 ({図ID}, 位置: {位置}): {理由}」の形式のままであること。変換が成功し、`--strict` でも図の失敗だけでは失敗にならないこと。`tests3.xlsx` 相当では、Markdown の失敗行が0行、「Figure抽出失敗」の警告が5件、「図形の関係を特定できません」の警告が1件であること
    - 追補2の前のコードでテストを実行し、失敗(失敗行が出る)を反例として記録する
    - _Requirements: 1.10, 1.11_

  - [x] 6.10 追補2: `extractor.py` で失敗した図の `Placeholder` とキャプションの復元をやめ、キャプションを記録する
    - `src/doc2md/figures/extractor.py` の `extract_figures` の失敗の分岐から、`Placeholder` の生成と、`rep.caption` があるときの `Paragraph([TextRun(rep.caption)])` の復元(コメントを含む)を削除する。`replacements[id(rep)]` は常に `[]` にする。グループの2番目以降のメンバーは従来どおり `None` にする
    - `src/doc2md/model.py` の `ExclusionRecord.category` の `Literal` に `"failed_figure_caption"` を加え、`occurrence: int = 0` を加える(`report._exclusion` は3項目だけを出力するので、`conversion_report.json` の形式は変わらない)
    - 失敗した図のメンバー(`members`)のうち `caption` を持つものごとに、`ExclusionRecord("failed_figure_caption", m.caption, <Fidelity の位置>, occurrence=n)` を作り、`model.exclusions` と `FigureExtractionResult` の新しい項目 `exclusions` に加える。`<Fidelity の位置>` は、docx は `document`、pdf は `page N`(`position.container` が `_PAGE_RE` に一致するとき)、xlsx は `position.container`。`n` は、ブロック置換のループで、位置ごとに同じ文面の `Paragraph` を数えた、この図より前の個数
    - `src/doc2md/figures/pipeline.py` の `apply_figure_result` に、`file_result.exclusions.extend(result.exclusions)` を加える(`parse` の時点の `exclusions` と二重にならないことを確認する)
    - `result.failures` への記録(件数、文言、`page_number` / `sheet_name`。キャプションは加えない)、`figures_extracted`、`sizes`、`model.figures` の更新は変えない
    - 使われなくなった `Placeholder`、`Paragraph`、`TextRun` の `import` を削除し、モジュールの docstring(失敗した図は `Placeholder` に置換される旨)を、「セクションから取り除き(`Placeholder` もキャプション段落の復元もしない)、失敗とキャプションは結果にだけ記録する」に直す
    - `Placeholder` の型、`render/markdown_renderer.py` の `_render_placeholder` と `_PLACEHOLDER_LABELS`、`fidelity/notation.py` の `_PLACEHOLDER_LINE`、`pdf_parser.py` の Scanned_Page の `Placeholder` は変えない(`figure_extraction_failed` 以外の `Placeholder` は、図の失敗とは別の種類のため対象外)
    - 失敗した図の `ImageRef` が取り除かれるので、位置コメント(`figure-id`、`figure-position`、文脈)は出ない。Vision(`orchestrator.py`)とチャンク(`chunker.py`)は成功した図とセクション内の `ImageRef` だけを見るため、変更不要であることを確認する
    - `tests/test_figure_extractor.py` に、失敗した図(キャプションあり、なし、グループ化された複数メンバー、png / jpeg)で、`Placeholder` がなく、`ImageRef` が取り除かれ、キャプション段落が復元されず、キャプションありは `failed_figure_caption` の記録がキャプションを持つメンバーごとに1件(`excerpt`、`location`、`occurrence`)あり、キャプションなしと成功した図には記録がない単体テストを追加する。位置は docx が `document`、pdf が `page N`、xlsx がシート名であること
    - `tests/test_figure_pipeline.py` に、`apply_figure_result` が `FileResult.exclusions` に記録を加え、`conversion_report.json` の `exclusions` の要素が `category`、`excerpt`、`location` の3項目だけ(`occurrence` が出ない)で、`parse` の時点の記録と二重にならないことの単体テストを追加する
    - 描画のテスト(`tests/test_markdown_renderer.py` またはパイプラインの統合テスト)を追加する。失敗した図を含むモデルを `extract_figures` の後に描画し、出力に「Figure抽出失敗」、`figure-id`、`figure-position`、`figure-context-` が含まれないこと。成功した図には含まれること
    - _Bug_Condition: isFigureFailure(X)_
    - _Expected_Behavior: NOT containsLine("> [Figure抽出失敗") AND NOT containsFigureComments AND NOT containsCaption AND captionRecordedInExclusions AND exactlyOneWarningFor(X)_
    - _Preservation: 成功した図(キャプションの出力と、`exclusions` に記録しないこと)、Scanned_Page などの `Placeholder`、警告の件数と文言、`figures`、`figures_extracted`、`exclusions` の形式(3.13、3.14、3.16、3.17、3.19)_
    - _Requirements: 2.13, 2.14, 2.15, 3.13, 3.14, 3.16, 3.17, 3.19_

  - [x] 6.11 追補2: Fidelity の期待テキストから失敗した図のキャプションを1か所だけ差し引く
    - `src/doc2md/orchestrator.py` に `_subtract_caption(text, caption, occurrence)` を追加する。`caption` の空白以外の文字を `re.escape` し、文字の間に `\s*` を入れた正規表現で照合する(空白は `normalize_for_fidelity` が無視するので、判定基準と一致する)。まず行全体に一致する候補(`(?m)^[^\S\n]*` と `[^\S\n]*$` で挟む)だけを調べ、`occurrence` 番目(0始まり)を取り除く。候補が `occurrence` 以下なら最後の候補を取り除く。行全体の候補がなければ、行全体の制約なしで同じ手順を行う。それでも一致しなければ何も取り除かない。どの場合も、取り除くのは1か所だけである
    - `_Job.fidelity` で、`header`・`footer` の取り除き(`text.replace(excerpt, "", 1)`)の後、`_drop_empty_lines` の前に、同じ位置の `failed_figure_caption` の記録を、記録された順に `_subtract_caption` で1件ずつ取り除く。`hidden_sheet` の位置は既存の `continue` のまま取り除かない。`excluded_ranges` には記録しない
    - 新しい報告用の構造やログファイルは作らない。`fidelity/checker.py`、`fidelity/notation.py`、`fidelity/independent_extractor.py`、`report.py` は変えない
    - `tests/test_orchestrator_fidelity.py`(なければ `tests/test_fidelity_caption_exclusion.py`)に、`_subtract_caption` の単体テストを追加する。(1)行全体の一致を1か所だけ取り除く。(2)同じ文面の段落が2つあるとき、`occurrence=0` で最初、`occurrence=1` で2番目を取り除く。(3)キャプションを部分文字列として含む長い段落は削らない。(4)PDF のように折り返しと空白が異なる(例: 「図1 四半期別\n売上推移」)場合に一致する。(5)行全体の一致がなく、同じ行の中にある場合に、フォールバックで取り除く。(6)一致しないときは何も取り除かない。(7)`occurrence` が候補の数以上のとき、最後の候補を取り除く
    - 結合テスト(docx と pdf)を追加する。(a)失敗した図のキャプションが Markdown になく、Fidelity の差異が0件で、`--strict` でも成功する。(b)同じ文面の段落が別の位置にもあり、その段落を Markdown から欠落させると `missing` が報告される。(c)キャプション以外の本文の1文字を欠落させると、差異が報告され、`--strict` が失敗する
    - _Bug_Condition: isFigureFailure(X) where X.caption IS NOT NULL_
    - _Expected_Behavior: fidelityDiffsCausedBy(X.caption, result) = 0 AND 実際の欠落は引き続き差異として報告される_
    - _Preservation: キャプション以外の期待テキスト、`header`・`footer`・`hidden_sheet` の差し引き、`--strict` の判定(3.7、3.18)_
    - _Requirements: 2.17, 3.7, 3.18_

  - [x] 6.12 追補2: 失敗行とキャプション復元を前提とした既存テストを更新する
    - 次のテストを、設計書の「更新が必要な既存のテスト」の表のとおりに更新する。更新の理由(失敗した図の `Placeholder` と失敗行は Markdown に出さない)を、各テストのコメントまたはコミットメッセージに記録する
      - `tests/test_figure_extractor.py::test_failure_gives_placeholder_and_continues`: `Placeholder` が0個、失敗した図の `ImageRef` がブロックにない。失敗2件と `figures_extracted == 1` は維持する。名前を `test_failure_removes_figure_without_placeholder_and_continues` に変える
      - `tests/test_figure_context.py::test_failed_figure_restores_caption_paragraph`(97〜120行付近): `blocks == []`(`Placeholder` もキャプション段落もない)。`model.exclusions` に `ExclusionRecord("failed_figure_caption", "図1 題", <位置>)` が1件あることを表明する。名前を `test_failed_figure_drops_caption_and_records_exclusion` に変える。採用した段落の削除、非採用時の保持、`after` の位置のテストは変えない
      - `tests/test_figure_pipeline.py::test_pipeline_failed_figure_becomes_placeholder_and_warning`: `Placeholder` も `ImageRef` もない。`failures` と警告が1件の表明は維持する。名前を `test_pipeline_failed_figure_is_removed_and_warning_kept` に変える
      - `tests/test_shape_text_exploration.py::test_xlsx_figure_failure_warning_kept_alongside_shape_text`: Markdown に失敗行が0行、レポートの警告が3件で、文言が現在と同じ形式。「AA」「BB」の表明は維持する。名前を `test_xlsx_figure_failure_is_warning_only_not_in_markdown` に変える
      - `tests/test_shape_text_preservation.py`: `_figure_lines` を使う箇所(196、212、231〜236、302〜303、336行付近)で、`_figure_lines(md) == []` を表明し、図の本数と図 ID の確認をレポートの `warnings` に移す。`rep["figures_extracted"]` と `rep["fidelity"]["diffs"] == []` の表明は変えない
    - 次のテストは変えない(確認だけする)。`tests/test_markdown_renderer.py::test_pdf_page_marker_and_placeholder_ocr_vision`(レンダラの単体テスト。コメントを加えて、`extract_figures` がこの `Placeholder` を作らないことを注記する)、`tests/test_notation.py`(記法除去の互換)、`tests/test_pdf_parser.py`(Scanned_Page)、`tests/test_quality_fixes_preservation.py`、`tests/test_quality_fixes_exploration.py`
    - _Requirements: 2.14, 3.9, 3.13, 3.14, 3.15_

  - [x] 6.13 追補2: README と既存仕様を更新する
    - **文字コードの注意**: UTF-8 で読み書きする。BOM の有無と改行コードは元のまま保つ。編集の前に該当箇所を読み、行番号は目安として実際の位置を探す
    - `README.md`(117行付近): 「従来どおり『Figure抽出失敗』の警告が出ます」を、「画像データを取り出せない図は、Markdown には出力せず、`conversion_report.json` の警告にだけ記録します」に直す。必要なら、画像化できなかった図形・グラフは Markdown に何も出ないことを既知の制約に1行加える
    - `.kiro/specs/document-to-markdown-converter/requirements.md`: 要件8.11(195行付近)の「プレースホルダを出力し」を「Markdown には出力せず」に直す。用語集の `Placeholder`(34行付近)と要件16.2(333行付近)は、Figure の切り出し失敗を除く旨を明記し、Scanned_Page などの用途は残す
    - `.kiro/specs/document-to-markdown-converter/design.md`: 341行付近、349行付近(キャプション段落の復元)、Property 35(896行付近)、エラー処理の表(1235行付近)、1249行付近を、「Markdown には出力せず、レポートにだけ記録して処理継続」に合わせて直す
    - `.kiro/specs/document-to-markdown-converter/tasks.md`: 357行付近と386行付近(Property 35)を直す。完了済みタスクの `[x]` は変えない
    - `README.md`: 失敗した図のキャプションも Markdown には出力せず、`conversion_report.json` の `exclusions`(`category` が `failed_figure_caption`)に記録すること、Fidelity 検証がこのキャプションを欠落として報告しないことを、1文で加える
    - `.kiro/specs/document-to-markdown-converter/requirements.md`: 要件8.11に「採用済みのキャプションも Markdown に出力せず、Conversion_Report に記録する」を加える。要件16.12(除外の記録)に、失敗した図のキャプションも記録する旨を加える。`design.md` の `ExclusionRecord`(626〜630行付近)の `category` に `"failed_figure_caption"` を加え、349行付近のキャプション段落の復元を、「`exclusions` に記録して Fidelity の期待テキストから1か所差し引く」に直し、Property 77(1150行付近)の除外種別に加える
    - `.kiro/specs/doc2md-conversion-quality-fixes/design.md`(16、191、201、357行付近)と `tasks.md`(62、64行付近)に、「失敗時はキャプション段落を復元せず(`Placeholder` も出力せず)、`exclusions` に記録する」ことに追補2で置き換えた旨の注記を加える。元の修正の経緯と、完了済みの `[x]` は変えない
    - 本書(`shape-text-and-connector-extraction`)の `tasks.md` のタスク4と6.8の確認項目と、`design.md` の初回の Examples と Integration Tests に、「Markdown の失敗行は追補2で廃止」の注記を加える(完了済みの `[x]` は変えない)
    - 更新後に UTF-8 で読み直し、文字化けがないこと、要件番号の参照が正しいことを確認する
    - _Requirements: 2.16, 2.18_

  - [x] 6.14 追補2: 探索テストと保存のテストが成功することを確認し、サンプルで確かめる
    - **Property 5: Expected Behavior(追補2)** - タスク 6.9 のテストを再実行する。新しいテストは書かない。**期待される結果**: 成功する
    - **Property 6: Preservation(追補2)** - 成功した図の出力(画像参照、位置コメント、キャプションが画像参照の下に1回だけ出ること、`assets/`)、Scanned_Page の `Placeholder`、記法除去、警告の件数と文言、`exclusions` の既存の `category` と3項目の形式、決定性が変わらないことを確認する保存のテストを、`tests/test_figure_failure_hidden_preservation.py` に書き、追補2の前のコードで成功することを確認してから、修正後に再実行する。成功した図のキャプションが `exclusions` に記録されず、Fidelity の期待テキストから差し引かれないことも表明する
    - `pdftool` のルートで `python -m pytest tests` を実行する(ウォッチモードは使わない)。6.12 で更新した以外のテストが、すべて成功することを確認する
    - 失敗した図のキャプションの例(出力は `pdftool-compare\out-doc2md\` とは別の一時ディレクトリでよい): 画像データを壊した docx(直後に「図1 四半期別売上推移」)と、画像データを取り出せない pdf(直後にキャプション)を、テスト内で組み立てて変換する(Fidelity あり、`--strict` 指定)。(a)Markdown にキャプションも失敗行もない。(b)`conversion_report.json` の `exclusions` に `failed_figure_caption` が1件ある(docx は `location` が `document`、pdf は `page N`)。(c)`warnings` に「Figure抽出失敗」が1件ある。(d)Fidelity の差異が0件で、終了コードが 0 である
    - `..\pdftool-compare\samples\tests3.xlsx` を再変換する(出力は `out-doc2md\tests3\tests3.md`。コマンドは初回のタスク 4 と同じ)。次を確認する。(1)Markdown に「Figure抽出失敗」を含む行が0行である。(2)`figure-id` などの孤立したコメントがない。(3)「> [図形の関係: AA → BB]」が1行だけで、AA・BB・CC の図形テキストと位置コメントが変わらない。(4)`conversion_report.json` の `warnings` に「Figure抽出失敗」が5件(件数と文言は変更前と同じ)、「図形の関係を特定できません: 矢印: 右 4 (C20:D25)」が1件ある。(5)変換が成功し、`--strict` でも終了コードが 0 である
    - `tests.xlsx` を再変換し、失敗行が0行で、「> [図形の関係: AA → BB]」が1回、Fidelity の差異が0件であることを確認する。`report.docx`、`report.pdf`、`sales.xlsx` の出力で、失敗行が出ていないこと、成功した図の出力が変わらないことを確認する
    - `tests3.xlsx` と `tests.xlsx` はキャプションを持たないため、出力と `exclusions` が変わらない(`failed_figure_caption` が加わらない)ことも確認する
    - 同じ入力を2回変換し、変換日時を除いて出力、警告の順序、`exclusions` の順序が同一であることを確認する
    - 結果を記録する
    - _Requirements: 2.13, 2.14, 2.15, 2.17, 3.13, 3.14, 3.15, 3.16, 3.17, 3.18, 3.19_

  - [x] 6.15 チェックポイント - すべてのテストが成功することを確認する
    - すべてのテストが成功し、サンプルの確認が完了していることを確認する。疑問があれば、ユーザーに確認する
- [x] 7. 追補3: Figure抽出失敗の警告を毎回同じ文言にする

  - [x] 7.1 追補3のバグ条件の探索テストを書く(実装の前)
    - **Property 7: Bug Condition(追補3)** - 警告に実行ごとに変わる値を含めない
    - **重要**: 実装の前に書く。このテストは現在のコードで必ず失敗する。テストまたはコードを修正して通そうとしてはならない
    - `tests/test_figure_extractor.py` に置く。壊れたバイト列の画像で、警告が「画像を読み込めません: 画像形式を判別できません(データの破損または未対応の形式)」になり、「0x」を含まないことを表明する。同じ壊れた docx を2回変換した警告が、バイト単位で同一であることも表明する
    - 現在のコードでテストを実行し、失敗(警告に `<_io.BytesIO object at 0x...>` が入る)を反例として記録する
    - _Requirements: 1.12, 2.19_

  - [x] 7.2 `extractor.py` の `_open` を変更する
    - `PIL.UnidentifiedImageError` を個別に捕捉し、固定の文言「画像を読み込めません: 画像形式を判別できません(データの破損または未対応の形式)」で `FigureExtractionError` を送出する
    - それ以外の例外は、正規表現 `<[^<>]*\bat 0x[0-9A-Fa-f]+>` に一致する部分を `<画像データ>` に置換し、例外のクラス名を前に付ける(「画像を読み込めません: OSError: ...」)
    - 警告は図1つにつき1件のまま、先頭の「Figure抽出失敗 (図ID, 位置: ...)」は変えない
    - _Bug_Condition: isUnstableWarning(X)_
    - _Expected_Behavior: 警告に「0x」を含まず、同じ入力で同一の文言_
    - _Preservation: isUnstableWarning が false の入力の出力と警告は変わらない_
    - _Requirements: 2.19, 3.20_

  - [x] 7.3 テストを更新する(マスクの回避策を削除)
    - **Property 7: Expected Behavior(追補3)** - タスク 7.1 のテストを再実行して成功することを確認する。新しいテストは書かない
    - `tests/test_figure_extractor.py` に、一般の例外(`<_io.BytesIO object at 0x...>` を含む)が `<画像データ>` に置換されクラス名が付く単体テストを追加する
    - **Property 8: Preservation(追補3)** - `tests/test_figure_failure_hidden_preservation.py` の決定性のテストから、`re.sub` による「0x」のマスクを削除し、警告の文言をそのまま比較して成功することを確認する
    - 「cannot identify image file」を表明している既存のテストがあれば更新する。`README.md` は、この文言に触れている場合だけ更新する
    - _Requirements: 1.12, 2.19, 3.20_

  - [x] 7.4 チェックポイント - 全テストの実行
    - `pdftool` のルートで `python -m pytest tests` を実行する(ウォッチモードは使わない)。すべてのテストが成功することを確認する。疑問があれば、ユーザーに確認する
    - _Requirements: 2.19, 3.20_

## Notes

- タスク1と2は、修正前のコードで実行する。タスク1は失敗、タスク2は成功が正しい結果である。
- 3.2 と 3.3 は `xlsx_parser.py` を、3.1 は `model.py` を編集する。3.1 を先に行い、3.3 は 3.2 の後に行う。
- 3.8 と 3.9 の文書更新は、修正後の挙動を確定してから行う。
- `.kiro/specs/document-to-markdown-converter/` の3ファイルは UTF-8 である。読み書きのとき UTF-8 を指定する。
- 対象外: 図形や図の画像への描画、グラフ(chart)の抽出、ヘッダーとフッターのテキストボックス、コネクタの矢じりの向きの解釈。
- タスク6は追補である。6.1 は追補前のコードで失敗、6.2 は成功が正しい結果である。コードは 6.3 で変更する。



## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"] },
    { "id": 1, "tasks": ["3.1"] },
    { "id": 2, "tasks": ["3.2", "3.4", "3.5", "3.6", "3.7"] },
    { "id": 3, "tasks": ["3.3"] },
    { "id": 4, "tasks": ["3.8", "3.9", "3.10", "3.11"] },
    { "id": 5, "tasks": ["4"] },
    { "id": 6, "tasks": ["5"] },
    { "id": 7, "tasks": ["6.1", "6.2"] },
    { "id": 8, "tasks": ["6.3"] },
    { "id": 9, "tasks": ["6.4", "6.5", "6.6"] },
    { "id": 10, "tasks": ["6.7", "6.8", "6.9"] },
    { "id": 11, "tasks": ["6.10"] },
    { "id": 12, "tasks": ["6.11"] },
    { "id": 13, "tasks": ["6.12", "6.13", "6.14"] },
    { "id": 14, "tasks": ["6.15"] },
    { "id": 15, "tasks": ["7.1"] },
    { "id": 16, "tasks": ["7.2"] },
    { "id": 17, "tasks": ["7.3"] },
    { "id": 18, "tasks": ["7.4"] },
    { "id": 15, "tasks": ["7.1"] },
    { "id": 16, "tasks": ["7.2"] },
    { "id": 17, "tasks": ["7.3"] },
    { "id": 18, "tasks": ["7.4"] }
  ]
}
```
