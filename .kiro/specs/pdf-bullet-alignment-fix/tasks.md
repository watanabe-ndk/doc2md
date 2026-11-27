# Implementation Plan

- [x] 1. バグ条件の探索テストを書く
  - **Property 1: Bug Condition** - 箇条書きマーカーと本文の分離
  - **重要**: 修正を実装する前に、このプロパティベーステストを書く
  - **重要**: このテストは修正前のコードで必ず失敗する。失敗は不具合の存在を示す
  - **テストまたはコードを修正して通そうとしてはならない**
  - **目的**: 不具合を示す反例を出し、設計書の原因仮説(見出し判定、段の分離、対応づけの欠如)を確認する
  - **絞り込み方針**: 決定的な不具合は、失敗する具体的な入力に絞る。大きなフォントの `•` と小さなフォントの本文を同じ行の左右に置いたページを、テスト内で生成する。PDF のフィクスチャの作り方は既存の `tests/test_pdf_parser.py` に合わせる
  - テストは `tests/test_pdf_bullet_alignment_exploration.py` に置く。設計書の `isBugCondition` と期待挙動を表明する。以下を含める
    - 大きなマーカー6個と本文6行のページで、`Heading` にマーカーだけのテキストが含まれず、レンダリング結果に `- 本文` が6行、上から下の順で出ること
    - マーカーが本文と同じ大きさでも、独立したマーカーのブロックがなく `- 本文` になること
    - `•` `・` `●` `■` `–` の各記号で `- 本文` になること
    - 対応する本文がないマーカーが見出しにならず、警告がマーカー1つにつき1件出ること
  - Word と Excel の探索テストも、同じ方針で書く。テスト内で小さなフィクスチャを生成する(既存の `tests/test_docx_parser.py`、`tests/test_xlsx_parser.py`、`tests/test_grid_sheet.py` の作り方に合わせる。`python-docx` と `openpyxl` を使う)
    - `tests/test_docx_bullet_alignment_exploration.py`: (a) `•` だけの段落と次の本文の段落、(b) `•<tab>本文` の1段落、(c) `・` を先頭に手入力した段落(区切りは空白)、(d) 本文のない `•` の段落、(e) テキストボックス内の同様の段落。いずれも `- 本文` になること、(d) は内容が失われず警告が1件出ることを表明する
    - `tests/test_xlsx_bullet_alignment_exploration.py`: (a) A列 `•`・B列 `本文` の隣り合う行、(b) A列 `•`・C列 `本文` で間に空きセルがある行、(c) 記号セルが結合セルの隣にある行、(d) 本文のない `•` セル。いずれも `- 本文` になり `• | 本文` の組や `•本文` にならないこと、(d) は内容が失われず警告が1件出ることを表明する
    - サンプル(`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\` の `report.docx`、`sales.xlsx`、`tests3.xlsx`)を変換し、記号だけの段落・セルがあるかを確認して記録する(ファイルは変更しない)
  - 修正前のコードでテストを実行する
  - **期待される結果**: PDF のテストが失敗する(不具合の存在を示す正しい結果)。Word と Excel のテストは、再現するケースだけが失敗する
  - 反例を記録する。例: `## •` が6行出る、マーカーが本文より先にまとめて出る、警告が出ない
  - **Word / Excel の各ケースについて、再現した(失敗した)か、再現しなかった(成功した)かを一覧にして、このタスクの記録に残す**。再現しなかったケースは、タスク3.3、3.4 の対象から外し、挙動を変えない。再現しなかったケースのテストは、保存のテストとして残す
  - テストを書き、実行し、失敗(または再現しなかったこと)を記録できたらタスクを完了とする
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

- [x] 2. 保存のプロパティテストを書く(修正の実装前)
  - **Property 2: Preservation** - マーカー以外の内容の出力
  - **重要**: 観察優先の手順に従う
  - 修正前のコードで、`isBugCondition` が偽の入力(マーカーだけの行を含まないページ)の出力を観察して記録する
    - 見出しと複数行の段落のブロック列とレベル
    - `• 本文` が1行として抽出される行(段落連結されない)
    - 番号付きリスト、2段組の読み順
    - 表、ラスター画像、ベクター図形を含むページのブロック列、図 ID、`assets/<stem>/` の配置
    - テキストレイヤのないページの OCR フック呼び出しとプレースホルダー
    - `exclude_headers_footers` の除外記録、しおりの見出しと未対応しおりの警告
    - 同じ入力を2回変換した出力が、変換日時を除いて同一
  - Word と Excel についても、修正前のコードで次の出力を観察して記録する
    - Word: 本物の箇条書き(List Bullet、`numPr`)と番号付きリスト、見出し、表、記号を含まない段落のブロック列とレベル
    - Excel: `項目 | 値` のグリッド、結合セルを含むグリッド、記号セルを含まないシートのラベル/値の組、表のシート、フォールバックのテキスト
    - 探索テストで再現しなかった Word / Excel のケースの出力
  - 観察した出力を表明するプロパティベーステストを `tests/test_pdf_bullet_alignment_preservation.py` に書く
    - 性質: マーカーだけの行を含まない任意のページ(見出し・段落・リストの組み合わせ)で、ブロック列と警告が修正前の観察結果と一致する(要件3.1、3.2、3.3)
    - 性質: 表・図を含む任意のページで、図 ID と `assets/<stem>/` の配置が変わらない(要件3.4)
    - 性質: テキストレイヤのないページ、ヘッダー/フッター除外、しおりの結果が変わらない(要件3.5、3.6、3.7)
  - Word と Excel の保存のテストを `tests/test_docx_bullet_alignment_preservation.py` と `tests/test_xlsx_bullet_alignment_preservation.py` に書く
    - 性質: 任意の本物のリスト(種類・レベル・本文の組み合わせ)、見出し、表、記号を含まない段落からなる .docx で、ブロック列が修正前の観察結果と一致する(要件3.10)
    - 性質: 記号セルを含まない任意のラベル/値のグリッド(結合セルを含む)の .xlsx で、ラベル/値の組と描画結果が修正前の観察結果と一致する(要件3.11)
    - 性質: 探索テストで再現しなかったケースの出力が変わらない(要件3.12)
  - hypothesis の `settings`(`max_examples`、`deadline`)は既存の `tests/` に合わせる
  - 修正前のコードでテストを実行する
  - **期待される結果**: テストが成功する(保存すべき基準の挙動を確認できる)
  - テストを書き、実行し、修正前のコードで成功したらタスクを完了とする
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12_

- [x] 3. 箇条書きマーカーと本文の分離の修正(PDF、および再現を確認した Word / Excel)

  - [x] 3.1 共有ヘルパーを追加する
    - `src/doc2md/parsers/bullet_markers.py` を新規に作る。記号の集合 `MARKER_CHARS`、`is_marker_only(text)`、`split_leading_marker(text)` を置く(区切りのない `-5` などは対象にしない。他のモジュールに依存しない)
    - 単体テスト `tests/test_bullet_markers.py` を書く(各記号、前後の空白、記号と文字の混在、空文字、タブ・空白の区切り、本文が空)
    - _Bug_Condition: isMarkerOnly in isBugCondition (PDF / Word / Excel) from design_
    - _Requirements: 2.1, 2.5, 2.6_

  - [x] 3.2 PDF の修正を実装する
    - `src/doc2md/parsers/pdf_layout.py` の `is_marker_only` は、3.1 の共有ヘルパーを使う(箇条書き記号1文字だけの行。文字列は変更しない)
    - `pdf_layout.py` に `pair_bullet_markers` を追加する(縦の中心差が `0.5 * min(高さ)` 以下、本文の `x0` がマーカーの `x1 - 1` 以上、水平距離が最小の本文と一対一で対応づける)
    - `src/doc2md/parsers/pdf_parser.py` の `_page_section` で、対応づけた組を1つの `TextItem`(マーカーの x0 から本文の x1)にまとめ、ペイロード `("bullet", ln)` で追加する。これにより `sort_with_columns` がマーカー列を別の段にしない
    - 対応づけられなかったマーカー行は `heading_level_for` と `_bookmark_level` を通さず本文行に追加し、`Warning("箇条書きの記号に対応する本文が見つかりません: ...", label)` を1件追加する
    - 組み立てループに `"bullet"` の分岐を追加し、`flush_body()` の後に `ListItem(level=0, ordered=False, runs=[TextRun(text=本文)])` を追加する
    - 表・図・OCR・ヘッダー/フッター除外・しおり、`join_paragraph_lines`、`sort_with_columns` の本体は変更しない
    - 画像・図形で描かれたマーカーは対象外とし、別件として扱う(挙動は変えない)
    - `README.md` と `.kiro/specs/document-to-markdown-converter/` の該当箇所に、マーカーのリスト項目化、警告、対象外の範囲を追記する
    - _Bug_Condition: isBugCondition(page) from design_
    - _Expected_Behavior: Property 1 (expectedBehavior) from design_
    - _Preservation: Preservation Requirements from design_
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9_

  - [x] 3.3 Word の修正を実装する(タスク1で再現を確認したケースのみ)
    - **前提**: タスク1の記録で、Word のケースが再現(失敗)している場合だけ実装する。再現しなかったケースは、結果を記録して変更しない。再現したケースが1つもなければ、このタスクは「対象なし」と記録して完了とする
    - `src/doc2md/parsers/docx_parser.py` の `_paragraph_blocks` で、`list_info` が `None` で見出しでもない段落に、次の処理を追加する(再現したものだけ)
      - `split_leading_marker` が一致する段落(`•<tab>本文`、`・ 本文`)は、記号を除いた本文で `ListItem(level=0, ordered=False)` にする。書式(太字・斜体・リンク)は本文側の `TextRun` を保つ
      - `is_marker_only` の段落は、直後の本文の段落と結合して1つの `ListItem` にする。直後に本文の段落がなければ、段落のまま残し、警告を1件出す
    - 本物のリスト、見出し、表、図、テキストボックス(`ShapeText`)の既存の処理は変えない(テキストボックス内の段落は、再現した場合のみ対象にする)
    - _Bug_Condition: isBugConditionWord(paragraphs) from design_
    - _Expected_Behavior: Property 1 (expectedBehavior) from design_
    - _Preservation: Preservation Requirements (Word) from design_
    - _Requirements: 2.1, 2.5, 3.10, 3.12_

  - [x] 3.4 Excel の修正を実装する(タスク1で再現を確認したケースのみ)
    - **前提**: タスク1の記録で、Excel のケースが再現(失敗)している場合だけ実装する。再現しなかったケースは、結果を記録して変更しない。再現したケースが1つもなければ、このタスクは「対象なし」と記録して完了とする
    - `src/doc2md/parsers/grid_sheet.py` の `_row_items` で、`is_marker_only` を満たすセルを連結の対象にせず、次の非空セルと対応づける。対応づけた組は、本文だけの項目として、箇条書きの印をつけて返す
    - `merge_label_value_pairs` と、結果を描画する側(`xlsx_parser.py`)で、箇条書きの項目を `ListItem(level=0, ordered=False)` として出力する(`• | 本文` の組にしない)
    - 記号セルだけで隣に本文がない場合は、従来どおりの出力とし、警告を1件出す
    - 記号セルを含まない行、結合セルの境界、`flatten_sheet_text`、表・グリッドの判定は変えない
    - _Bug_Condition: isBugConditionExcel(row) from design_
    - _Expected_Behavior: Property 1 (expectedBehavior) from design_
    - _Preservation: Preservation Requirements (Excel) from design_
    - _Requirements: 2.1, 2.6, 3.11, 3.12_

  - [x] 3.5 バグ条件の探索テストが成功することを確認する
    - **Property 1: Expected Behavior** - 箇条書きマーカーと本文の分離
    - **重要**: タスク1と同じテストを再実行する。新しいテストを書かない
    - タスク1のテストは期待挙動を表明している。成功すれば期待挙動が満たされたことを示す
    - **期待される結果**: PDF のテストと、タスク1で再現を確認した Word / Excel のテストが成功する(不具合が修正された)。再現しなかったケースは、引き続き成功する(変更していない)
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [x] 3.6 保存のテストが引き続き成功することを確認する
    - **Property 2: Preservation** - マーカー以外の内容の出力
    - **重要**: タスク2と同じテストを再実行する。新しいテストを書かない
    - **期待される結果**: PDF・Word・Excel の保存のテストが成功する(回帰がない)
    - 修正後も全テストが成功することを確認する

- [x] 4. チェックポイント - すべてのテストが成功することを確認する
  - `pytest` で `tests/` 全体を実行し、すべて成功することを確認する
  - サンプル `01_01_コースへようこそ.pdf` を再変換し、2ページ目に `## •` がなく、`- 本文` が6行出ることを確認する
  - サンプル `report.docx`、`sales.xlsx`、`tests3.xlsx` を再変換し、出力が修正前と同一であることを確認する(箇条書きを含まない場合)
  - 疑問があればユーザーに確認する

## Notes

- タスク 1 と 2 は修正前のコードで実行する。タスク 1 は失敗、タスク 2 は成功が正しい結果である。
- 画像・図形で描かれたマーカーは対象外(別件)。
- Word / Excel の修正(3.3、3.4)は、タスク1で再現を確認したケースだけに適用する。再現しなかったケースは、結果を記録して変更しない。
- タスクは実行しない。実行は、タスク一覧から1つずつ開始する。
- 最終確認のコマンドは `pytest tests -q` とする。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"] },
    { "id": 1, "tasks": ["3.1"] },
    { "id": 2, "tasks": ["3.2", "3.3", "3.4"] },
    { "id": 3, "tasks": ["3.5", "3.6"] },
    { "id": 4, "tasks": ["4"] }
  ]
}
```
