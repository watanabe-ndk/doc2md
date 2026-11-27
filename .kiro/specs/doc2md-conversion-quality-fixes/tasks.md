# Implementation Plan

- [x] 1. バグ条件の探索テストを書く
  - **Property 1: Bug Condition** - 変換品質の6件の不具合
  - **重要**: 修正を実装する前に、このプロパティベーステストを書く
  - **重要**: このテストは修正前のコードで必ず失敗する。失敗は不具合の存在を示す
  - **テストまたはコードを修正して通そうとしてはならない**
  - **目的**: 不具合を示す反例を出し、設計書の原因仮説を確認する
  - **絞り込み方針**: 決定的な不具合は、失敗する具体的な入力に絞る。サンプルは `..\pdftool-compare\make_samples.py` と同等のものをテスト内で生成する。PDF のフィクスチャの作り方は既存の `tests/test_pdf_parser.py` に合わせる
  - テストは `tests/test_quality_fixes_exploration.py` に置く。期待挙動(設計書の `expectedBehavior`)を表明する。以下の6項目を含める
    - docx: 縦結合と横結合を含む表を `parse_docx` とレンダリングに通し、`<table>`、`rowspan`、`colspan` が出力され、各セルの文字が欠落しないこと(`isBugCondition` 1)
    - docx: 図と直後の「図1 …」段落(Caption スタイル)で、キャプション文字列が出力にちょうど1回だけ現れ、Fidelity が「余分」を報告しないこと(`isBugCondition` 2)
    - PDF: PNG を埋め込んだページを変換し、`assets/` に画像が保存され、`figures_extracted == 1` で、警告が0件であること。失敗する図1つにつき警告が1件であること(`isBugCondition` 3)
    - PDF: 折り返された日本語段落が1つの `Paragraph` になり、日本語の文字どうしの間に空白がないこと(`isBugCondition` 4)
    - Fidelity: 見出し「1. 概要」を含む docx と、複数行の PDF の差異が0件であること。空白・改行・行頭の採番マーカーだけが異なる文字列の組で差異が0件であること(`isBugCondition` 5)
    - 方眼紙: 結合セル B4:G4「申請者」と H4:AC4「山田 太郎」の行が「申請者: 山田 太郎」と出力され、「ラベルと値の組を構成できませんでした」の警告が出ないこと(`isBugCondition` 6)
  - 修正前のコードでテストを実行する
  - **期待される結果**: テストが失敗する(不具合の存在を示す正しい結果)
  - 反例を記録する。例: 結合セルの docx 表がパイプ表になる、キャプションが2回出る、PDF の警告が2件で `figures_extracted` が 0、方眼紙の警告が出る
  - テストを書き、実行し、失敗を記録できたらタスクを完了とする
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

- [x] 2. 保存のプロパティテストを書く(修正の実装前)
  - **Property 2: Preservation** - 不具合条件に当たらない入力の出力
  - **重要**: 観察優先の手順に従う
  - 修正前のコードで、`isBugCondition` が偽の入力の出力を観察して記録する
    - span のない docx 表がパイプ表になる
    - キャプションのない図、または図に隣接しない Caption 段落の出力
    - PDF の1行段落、箇条書き、番号付きリスト、見出し、表、空行や大きな行間で分かれた段落、ページ区切り
    - 文字を1つ欠落させた、または追加した変換結果で、Fidelity が `missing` または `extra` を報告する
    - 結合範囲を含まない方眼紙の行(1文字ずつ入る書式)が、従来どおり連結される
    - 通常の xlsx の表、結合セルの HTML 表、コメント、非表示シート、数式、構造化できない方眼紙の行順テキストと警告
    - 同じ入力を2回変換した出力が、変換日時を除いてバイト単位で同一である
  - 観察した出力を表明するプロパティベーステストを `tests/test_quality_fixes_preservation.py` に書く。参照実装として、修正前の関数(`_row_items` など)の振る舞いをテスト内に保持して比較する
    - 性質: span のない任意の表で、パイプ表になる(要件3.2)
    - 性質: キャプション接頭辞に一致しない段落を含む任意のブロック列で、`apply_figure_context` の後も段落が変化しない(要件3.3)
    - 性質: 結合範囲を含まない任意の方眼紙の行で、修正前の連結結果と一致する(要件3.9、3.10)
    - 性質: 任意の文字列から非空白文字を1つ削除または追加した組で、Fidelity が差異を1件以上報告する(要件3.7)
    - 性質: リスト行、見出し行、間隔の大きい行を含む PDF の行列が、連結されない(要件3.5、3.6)
  - hypothesis の `settings`(`max_examples`、`deadline`)は既存の `tests/` に合わせる
  - 修正前のコードでテストを実行する
  - **期待される結果**: テストが成功する(保存すべき基準の挙動を確認できる)
  - テストを書き、実行し、修正前のコードで成功したらタスクを完了とする
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11_

- [x] 3. doc2md 変換品質の6件の不具合を修正する

  - [x] 3.1 docx の結合セル表を HTML 表にする(不具合1)
    - `src/doc2md/parsers/docx_parser.py` の `DocxParser._table` で、`irregular` の判定に `any(c.colspan > 1 or c.rowspan > 1 for r in rows for c in r)` を追加する。既存の `colspan > 1 and rowspan > 1` の判定は、この条件に含まれるので置き換える
    - 結合継続セルは `is_merge_origin=False` のままにする。レンダラの変更は不要
    - `tests/test_docx_parser.py` に、縦結合、横結合、2次元結合、結合なしの表の `is_html_required` とレンダリング結果の単体テストを追加する
    - 結合の有無をランダムにした表の `Table` モデルで、span があれば `<table>`、なければパイプ表になるプロパティテストを追加する。結合範囲の左上セルの文字が1回だけ出ることを確認する
    - _Bug_Condition: isBugCondition(X) where hasDocxMergedCellTable(X)_
    - _Expected_Behavior: docxMergedCellsAreHtmlTable(result)_
    - _Preservation: span のない docx 表はパイプ表のまま(3.2)。PDF の表は span を持たないので影響を受けない_
    - _Requirements: 2.1, 3.1, 3.2_

  - [x] 3.2 採用したキャプション段落の重複を除く(不具合2)
    - `src/doc2md/figures/context.py` の `apply_figure_context` を添字のループにして、`detect_caption` が採用した直後の `Paragraph` を `section.blocks` から削除する。採用しなかったときは何も削除しない
    - パーサが `ImageRef.caption` を設定済みの場合は、直後の段落を再採用しない
    - `extract_figure_context` の戻り値と `after` の扱いは変えない
    - `src/doc2md/figures/extractor.py` の `extract_figures` で、図を `Placeholder` に置換するとき、`rep.caption` があれば `Placeholder` の直後に元の `Paragraph` を戻す(`replacements` の値をブロックのリストにする)(追補2で置き換え: 失敗時はキャプション段落を復元せず、`Placeholder` も出力せず、キャプションを `exclusions`(`category` が `failed_figure_caption`)に記録する。`.kiro/specs/shape-text-and-connector-extraction/` を参照)
    - Caption スタイルかどうかは見ない。既存の接頭辞規則(「図」「Figure」「Fig.」)で採用された段落だけを対象にする。接頭辞に一致しない段落は現状どおり段落として出力する
    - `tests/test_figure_context.py` に、採用した段落の削除、非採用時の保持、`after` の位置、失敗時のキャプション段落の復元の単体テストを追加する(追補2で置き換え: 失敗時はキャプション段落を復元せず、`Placeholder` も出力せず、キャプションを `exclusions`(`category` が `failed_figure_caption`)に記録する。`.kiro/specs/shape-text-and-connector-extraction/` を参照)
    - 任意のブロック列(段落、図、接頭辞の有無)で、採用されたキャプションが段落として残らず、`ImageRef.caption` に1回だけあることを確認するプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasDocxCaptionParagraphWithFigure(X)_
    - _Expected_Behavior: captionAppearsOnce(result)_
    - _Preservation: キャプションなし、または隣接しない段落の出力は変わらない(3.3)_
    - _Requirements: 2.2, 3.3_

  - [x] 3.3 PDF のラスター画像を切り出し、図の失敗警告を1件にする(不具合3)
    - `src/doc2md/parsers/pdf_parser.py` の `PdfParser._page_section` で、`kind == "image"` の `ImageRef` について、`bbox` を `page.bbox` と交差させてから `page.crop(bbox).to_image(resolution=OCR_RENDER_DPI).original` を PNG にし、`image_bytes` と `source_ext="png"` を設定する。ページを解放する(`_release`)前に行う
    - 描画に失敗したときは `image_bytes` を `None` のままにして、パース全体は失敗にしない。ベクター図(`kind == "vector"`)は現状のまま
    - `src/doc2md/figures/extractor.py` の `extract_figures` で、失敗時の `model.warnings.append(Warning(...))` を削除し、`result.failures` だけに報告する
    - `tests/test_pdf_parser.py` に、`image_bytes` の設定、描画失敗時に `None` のままで例外にならないこと、画像がページ境界をはみ出す場合の単体テストを追加する
    - `tests/test_figure_extractor.py` と `tests/test_figure_pipeline.py` に、失敗する図の数と `FileResult.warnings` の件数が一致するプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasPdfEmbeddedRasterImage(X)_
    - _Expected_Behavior: pdfRasterImagesExtracted(result) AND NOT duplicateWarnings(result)_
    - _Preservation: PDF の表、見出し、ページ区切り、OCR の出力は変わらない(3.4)_
    - _Requirements: 2.3, 3.4_

  - [x] 3.4 PDF の段落行を連結する(不具合4)
    - `src/doc2md/parsers/pdf_layout.py` に `ParaLine`(text、x0、x1、top、bottom、size)と、純関数 `join_paragraph_lines` を追加する。入力は読み順にならんだ本文行の列、出力は連結する行の添字グループ
    - 連結の条件は、設計書の5項目に従う。(1) 縦の間隔が 0 以上 `PARA_GAP_RATIO * size`(初期値 0.5)未満、(2) フォントサイズが同じ、(3) `x0` の差が `size` 以内、(4) 直前の行の `x1` が段の右端から `RIGHT_EDGE_TOLERANCE * size`(初期値 1.5)以内、(5) どちらの行も箇条書き記号や番号で始まらない
    - 連結の文字列は、行末と行頭の両方が日本語の文字なら空白なし、それ以外は半角空白1つにする。行の文字は変更しない(strip しない)
    - 閾値は定数にして、サンプル PDF と既存の `tests/test_pdf_layout.py` の値で調整する
    - `_page_section` で、`Heading`、`Table`、`ImageRef` を出力した時点で保留中の本文行をフラッシュする。見出しの判定ロジックは変更しない(スコープ外)
    - `tests/test_pdf_layout.py` に、間隔、サイズ、段、右端、リスト行の各条件と、日本語どうしは空白なし、英数字を含む場合は空白1つの単体テストを追加する
    - 任意の `ParaLine` の列で、連結後に文字が欠落・重複しないこと、リスト行の前後、行間が大きい箇所、`x0` が離れた箇所、`top` が戻る箇所でグループが分かれることを確認するプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasPdfMultiLineParagraph(X)_
    - _Expected_Behavior: pdfParagraphLinesJoined(result)_
    - _Preservation: 箇条書き、番号付きリスト、見出し、表、空行や大きな行間の段落分離は変わらない(3.5、3.6)_
    - _Requirements: 2.4, 3.5, 3.6_

  - [x] 3.5 Fidelity の比較を正規化する(不具合5)
    - `src/doc2md/fidelity/notation.py` の `strip_converter_notation` で、見出し行(`_HEADING_PREFIX` に一致した行)には `_LIST_MARKER` を適用しない。リスト行には従来どおり適用する。出力 Markdown の形式は変えない
    - `src/doc2md/fidelity/checker.py` に `normalize_for_fidelity(text)` を追加する。(1) 行頭の自動採番マーカー(箇条書き記号 `•・●○■◆`、`\d{1,3}(\.\d{1,3})*\.` または `\d{1,3}(\.\d{1,3})+` の後に空白が続くもの)を除く。ドットを含まない数字は除かない。(2) `str.isspace()` が真のすべての文字を除く
    - `_diff_texts` で、`expected` と `actual` の両方に `normalize_for_fidelity` を適用してから `SequenceMatcher` に渡す。`conversion_report.json` の項目と形式は変えない
    - `tests/test_notation.py` に、見出し行の「1. 」が残ること、リスト行は従来どおり除かれることのテストを追加する
    - Fidelity のテストに、`normalize_for_fidelity` の挙動と、文字の欠落・追加の検出を追加する
    - 任意の文字列 `t` に空白・改行の挿入と採番マーカーの付加をした `t'` で差異が0件、`t` から非空白の文字を1つ削除または追加した文字列で差異が1件以上になるプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasFidelityWhitespaceOrAutoNumberDifference(X)_
    - _Expected_Behavior: noFalsePositiveFidelityDiff(result) AND realTextLossStillDetected(result)_
    - _Preservation: 実際の文字の欠落・追加は報告し、`--strict` で失敗にする(3.7)。差異なしの判定とレポート形式は変わらない(3.8)_
    - _Requirements: 2.5, 3.7, 3.8_

  - [x] 3.6 方眼紙の結合範囲を項目の境界にする(不具合6)
    - `src/doc2md/parsers/grid_sheet.py` の `_row_items` で、直前のセルまたは現在のセルが結合範囲の起点(`origins`)の場合は、隣接していても連結せず、新しい項目を始める。結合範囲が他の連結セルの途中にある場合も、前後で項目を分ける
    - 結合範囲を含まない隣接セル(1文字ずつ入る書式)は、従来どおり連結する
    - `merge_label_value_pairs`、`analyze_grid_sheet` は変更しない。1行に項目が1つしかないシートの警告は維持する
    - `tests/test_grid_sheet.py` に、結合範囲どうし、結合範囲と単独セル、単独セルどうし(連結)の分離規則と、「申請者: 山田 太郎」の出力の単体テストを追加する
    - 結合範囲の幅と位置、ラベルと値の文字列をランダムにして、隣接する2つの結合範囲が「ラベル: 値」の組になり文字が変わらないこと、単独セルだけの隣接した行は従来どおり1項目に連結されることを確認するプロパティテストを追加する
    - _Bug_Condition: isBugCondition(X) where hasGridSheetLabelValueOnSameRow(X)_
    - _Expected_Behavior: gridLabelValuePaired(result)_
    - _Preservation: 結合範囲のない行の連結、構造化できない方眼紙の行順テキストと警告は変わらない(3.9、3.10)_
    - _Requirements: 2.6, 3.9, 3.10_

  - [x] 3.7 README.md を更新する
    - `README.md` を UTF-8 で読み、現在の記載を確認してから編集する
    - 「特長」: PDF の行の折り返しを段落に連結する旨と、PDF のラスター画像を `assets/` に切り出す旨を追記する。ベクター図は未対応と明記する
    - 「既知の制約」: 「PDF は、本体抽出(pdfplumber)と検証用抽出(pypdf)で行折り返しや読み順が異なると、Fidelity 差異として報告されます」を削除する。代わりに「Fidelity 検証は空白・改行・行頭の採番マーカーの違いを無視する。ドット付きの数字で始まる行頭は両側から除いて比較するため、その部分の欠落は検出できない」を書く
    - 「既知の制約」に、PDF のベクター図が画像化されないことと、PDF の見出し(本文と同じサイズの番号付き見出しなど)の検出が限定的であることを、事実の範囲で追記する(今回の対象外)
    - 解消した制約の記載が残っていないことを確認する
    - _Requirements: 2.7_

  - [x] 3.8 既存仕様 `document-to-markdown-converter` を更新する
    - **文字コードの注意**: 次の3ファイルは UTF-8 である。読むときも書くときも UTF-8 を指定する(PowerShell では `Get-Content -Encoding utf8` を使う。既定のエンコーディングで読むと文字化けして、番号の取り違えにつながる)。BOM の有無と改行コードは元のまま保つ
    - 編集の前に、UTF-8 で読み、該当する要件番号を確認する。確認済みの番号: 要件3.6(Word の結合セル)、3.9(キャプション)、5.3(方眼紙の連結)、5.7(ラベルと値の組)、6.1(PDF の読み順)、8.5(PDF の画像切り出し)、9.1(キャプションの出力)、16.8(Fidelity_Check)。設計書(`bugfix.md`/`design.md`)が「要件3.7」と書いている箇所は、実際の要件3.9を指す
    - `.kiro/specs/document-to-markdown-converter/requirements.md`:
      - 3.6: 結合セルを含む場合は、`rowspan`/`colspan` を持つ HTML の表で出力する旨に改める
      - 3.9、9.1: 採用したキャプションは画像参照の直後に1回だけ出力し、元の段落として重複出力しない旨を追記する
      - 5.3: Merged_Cell の範囲は1つの項目として扱い、隣接する別の項目と連結しない旨を追記する。5.7はこの解釈と整合させる
      - 6.1: 視覚行の折り返しは同じ段落に連結する旨と、段をまたいで連結しない旨を追記する
      - 8.5: PDF の埋め込みラスター画像を、ページの領域の描画で切り出す旨を明確にする
      - 16.8: 比較で空白・改行・自動採番マーカーを無視し、文字の欠落・追加は検出する旨を追記する
    - `.kiro/specs/document-to-markdown-converter/design.md`:
      - 図パイプライン(`FigureContextExtractor`、`figures/context.py` の節、342行付近): 採用した段落をブロック列から除くこと、PDF ラスター画像の描画による取得を追記する
      - docx パーサの表の節: span があれば `is_html_required` を設定する旨を追記する
      - PDF パーサの節(283行付近): `join_paragraph_lines` による行の連結を追記する
      - `GridSheetAnalyzer`(262〜271行付近): 結合範囲を項目の境界とする旨を追記する
      - Converter_Notation の節(436行付近)と `FidelityChecker` の節(478行付近): `normalize_for_fidelity` と、見出し行にリストマーカーの除去を適用しない旨を追記する
      - Property 37(897行付近)に「採用した段落は重複出力されない」を追記する。本修正の性質は、既存の最大番号の次から新しい番号で追加する。追加前に最大番号を UTF-8 で確認する
    - `.kiro/specs/document-to-markdown-converter/tasks.md`:
      - 本修正の `doc2md-conversion-quality-fixes` の `tasks.md` への参照を、関連する既存タスクの注記として追記する。対象は docx パーサ、PDF パーサ、図パイプライン(10.x)、Fidelity(12.2 など)、方眼紙(6.x)。完了済みタスクの `[x]` の状態は変えない
    - 更新後に、3ファイルを UTF-8 で読み直し、文字化けがなく、番号の参照が正しいことを確認する
    - _Requirements: 2.7_

  - [x] 3.9 バグ条件の探索テストが成功することを確認する
    - **Property 1: Expected Behavior** - 変換品質の6件の不具合
    - **重要**: タスク1と同じテストを再実行する。新しいテストは書かない
    - タスク1のテストは期待挙動を表明している。成功すれば、期待挙動が満たされたことを確認できる
    - タスク1の探索テストを実行する
    - **期待される結果**: テストが成功する(不具合が修正されたことの確認)
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [x] 3.10 保存のテストが引き続き成功することを確認する
    - **Property 2: Preservation** - 不具合条件に当たらない入力の出力
    - **重要**: タスク2と同じテストを再実行する。新しいテストは書かない
    - タスク2の保存のプロパティテストを実行する
    - **期待される結果**: テストが成功する(回帰がないことの確認)
    - 修正後もすべてのテストが成功することを確認する

- [x] 4. サンプルと全テストで最終確認する
  - 修正前の誤った挙動を前提とした既存テストがあれば、2.1〜2.6 の期待挙動に合わせて更新する(要件3.12)
  - `..\pdftool-compare\samples\` の `report.docx`、`report.pdf`、`sales.xlsx` を、修正後の doc2md で再変換する(Fidelity あり、`--strict` を指定する)。出力先は `pdftool-compare\out-doc2md\` とする。コマンドは `make_samples.py` と既存の出力の作り方を確認して合わせる
  - `report.docx`: 結合セルの表が `rowspan`/`colspan` を持つ HTML 表になる。キャプション「図1 四半期別売上推移」が1回だけ出る。Fidelity 差異が0件で、終了コードが 0 である
  - `report.pdf`: `assets/p001-001.png` が保存され、`figures_extracted` が 1 で、図の抽出失敗の警告が出ない。本文の折り返しが段落に連結されている。Fidelity 差異が0件である。見出し「1.1 手順」が見出しにならないのは対象外なので、現状どおりでよい
  - `sales.xlsx`: 「申請者: 山田 太郎」などの組が出力され、方眼紙の警告が出ない。「売上」シートの結合セル表、コメント、非表示シートの除外が変わらない
  - 同じ入力を2回変換し、変換日時を除いて出力が同一であることを確認する(要件3.11)
  - 文字を欠落させた変換結果で、`--strict` が失敗することを確認する(要件3.7)
  - `pdftool` のルートで全テスト(`python -m pytest tests`)を実行する。長時間のウォッチモードは使わない
  - 結果と、サンプルの出力で確認した内容を記録する
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12_

- [x] 5. チェックポイント - すべてのテストが成功することを確認する
  - すべてのテストが成功することを確認する。疑問があれば、ユーザーに確認する

## Notes

- タスク1と2は、修正前のコードで実行する。タスク1は失敗、タスク2は成功が正しい結果である。
- 3.2 と 3.3 は `figures/extractor.py` を、3.3 と 3.4 は `pdf_parser.py` を編集するため、同時に進めず、3.3 を後にする。
- 3.7 と 3.8 の文書更新は、修正後の挙動を確定してから行う。
- `.kiro/specs/document-to-markdown-converter/` の3ファイルは UTF-8 である。読み書きのとき UTF-8 を指定する。
- 対象外: PDF の見出し「1.1 手順」の検出、PDF のベクター図の画像化。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"] },
    { "id": 1, "tasks": ["3.1", "3.2", "3.4", "3.5", "3.6"] },
    { "id": 2, "tasks": ["3.3"] },
    { "id": 3, "tasks": ["3.7", "3.8", "3.9", "3.10"] },
    { "id": 4, "tasks": ["4"] },
    { "id": 5, "tasks": ["5"] }
  ]
}
```
