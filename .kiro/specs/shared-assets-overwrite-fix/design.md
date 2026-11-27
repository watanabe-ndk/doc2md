# shared-assets-overwrite-fix Bugfix Design

## Overview

同じ出力先フォルダに複数の Source_Document を変換すると、`write_document_output()` (`src/doc2md/output_writer.py`) が書き込みのたびに `<出力先>/assets/` ディレクトリ全体を退避し、今回の文書の画像だけで置き換える。さらに画像ファイル名 (`p001-001.png`、`p001-scan.png`) が文書をまたいで重複するため、先に書いた Markdown の `assets/<name>` が、画像を失うか別文書の画像を指す。エラーも警告も出ない。

修正方針は、文書ごとに画像サブディレクトリ `assets/<文書の stem>/` を持たせることである。

- 画像パスを生成する 2 箇所 (`extract_figures`、`PdfOcrIntegration._save_page_image`) が `assets/<stem>/<name>` を返す。
- `write_document_output()` は `assets/` 全体ではなく、`assets/<stem>/` だけを退避、置換、復元する。
- 画像ファイル名の生成規則、Markdown の出力先、スキップ規則、アトミック書き込みとロールバックは変更しない。
- README「既知の制約」の assets 共有に関する記述を、新しい仕様に合わせて更新する。

変更は画像パスの接頭辞と書き込み先ディレクトリに限る。レンダラ、チャンク分割、Fidelity 検証は画像パスの文字列を加工しないため、コード変更は不要である (確認結果は「Fix Implementation」に記載)。

## Glossary

- **Bug_Condition (C)**: 同じ target_dir に stem の異なる 2 件以上の文書を書き出し、後続の書き込みが先行文書の画像を削除または置換する、画像名が重複する、または `--overwrite` が `assets/` 全体を置換する状態。
- **Property (P)**: 各文書の Markdown が `assets/<stem>/<name>` を参照し、参照先に自文書の画像が存在し、他文書の `assets/<stem>/` が変更されないこと。
- **Preservation**: 単一文書の変換、`.md` の命名とディレクトリ構造、`--overwrite` なしのスキップ、書き込み失敗時のロールバック、UTF-8 (BOM なし) 出力、不正な画像名の拒否、画像名の生成規則。
- **Document_Assets_Dir**: `<出力先>/<相対ディレクトリ>/assets/<文書の stem>/`。その文書だけが所有する画像ディレクトリ。
- **stem**: `markdown_path.stem`。入力ファイルの拡張子を除いた名前で、`.md` の名前と一致する。
- **write_document_output**: `src/doc2md/output_writer.py` の関数。Markdown と画像をアトミックに書き込む。
- **extract_figures**: `src/doc2md/figures/extractor.py` の関数。図を画像化し、`ImageRef.relative_path` を設定する。
- **PdfOcrIntegration._save_page_image**: `src/doc2md/ocr/pdf_integration.py` のメソッド。スキャンページ画像を保存し、`assets/pNNN-scan.png` を返す。
- **_url**: `src/doc2md/render/markdown_renderer.py` の関数。空白と括弧を URL エンコードする。

## Bug Details

### Bug Condition

バグは、同じ target_dir への 2 件目以降の書き込みで発生する。原因は次の 2 点である。

1. `write_document_output()` が `assets_dir = target_dir / "assets"` 全体を `backup/assets` へ移し (`replace_assets = bool(assets) or assets_dir.exists()`)、`new/assets` で置き換える。画像を持たない文書でも、`assets/` が存在すれば退避して削除する。
2. 画像ファイル名が文書ごとに一意ではなく、Markdown の参照先 (`assets/<name>`) が文書を区別しない。

**Formal Specification:**
```
FUNCTION isBugCondition(X)
  INPUT: X of type WriteSequence  // 同じ出力先フォルダへの Source_Document の書き込み列
  OUTPUT: boolean

  RETURN count(DISTINCT stem(d) FOR d IN X.documents WITH same target_dir) >= 2
         AND (
              EXISTS later, earlier IN X.documents:
                  later が書かれた後に earlier の画像ファイルが存在しない、または内容が変わった
              OR EXISTS d1, d2 IN X.documents: imageNames(d1) ∩ imageNames(d2) ≠ ∅
              OR EXISTS d IN X.documents: d が --overwrite で再変換され、
                  他文書の画像を含む assets/ 全体が置換された
         )
END FUNCTION
```

### Examples

- `セクション1` の PDF 3 件 (01_01、01_02、01_03) を OCR 未導入のまま `--output-dir out` に変換する。期待: `out/assets/01_01/`、`out/assets/01_02/`、`out/assets/01_03/` にそれぞれのページ画像が残る。実際: `out/assets` に 01_03 の `p001..p008-scan.png` だけが残り、`01_01.md` の `assets/p002-001.png` は存在せず、`01_01.md` と `01_02.md` の `assets/p001-scan.png` は 01_03 のページ画像を指す。
- 画像を持たない `b.docx` を、画像のある `a.pdf` の後に同じフォルダへ書く。期待: `assets/a/` は変更されない。実際: `assets/` 全体が削除される。
- `a.pdf` を `--overwrite` で再変換する。期待: `assets/a/` だけが置換され、`assets/b/` は残る。実際: `assets/` 全体が `a` の画像だけに置換される。
- 再変換後の `a.pdf` が画像を持たない。期待: `assets/a/` を削除し、他のサブディレクトリは残す。
- 文書ごとに別の `--output-dir` を指定する。期待と実際は一致し、参照切れは 0 件のままである。

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- 単一文書の変換で Markdown と画像を出力し、すべての画像参照が解決できる (参照パスの形式は `assets/<stem>/<name>` に変わる)。
- Markdown のファイル名は拡張子を除いた名前に `.md` を付けたものとし、入力ディレクトリの相対構造を出力先に再現する (`markdown_filename`、`output_markdown_path`)。
- `--overwrite` なしで同名の `.md` が存在する場合は、何も変更せずスキップして警告を出す。`assets/<stem>/` も変更しない。`a.docx`、`a.xlsx`、`a.pdf` の 2 件目以降も同様である。
- 書き込み中の失敗では、Markdown と自文書の `assets/<stem>/` を書き込み前の状態に戻し、一時ディレクトリを削除する (Req 11.15、15.7)。
- Markdown は UTF-8 (BOM なし) で書き、改行を変換しない (Req 11.10)。
- パス区切りを含む画像ファイル名は `OutputWriteError` で拒否する。
- 画像ファイル名の生成規則 (`p001-001.png`、`p001-scan.png`) は変更しない。

**Scope:**
次の入力は、画像パスの接頭辞を除いて修正の影響を受けない。
- 画像を持たない単一文書の変換
- `--overwrite` なしのスキップ
- チャンク分割の分割位置と本文 (画像参照行の文字列だけが新しい形式になる)
- Conversion_Report のスキーマ (画像パスは含まれない)

## Hypothesized Root Cause

調査したコードから、原因は次のとおり特定できる。

1. **書き込み単位が `assets/` 全体である**: `output_writer.write_document_output()` が `assets_dir = target_dir / ASSETS_DIR_NAME` を文書の所有物として扱う。`replace_assets` が真なら既存の `assets/` を `backup/assets` に移し、`new/assets` で置き換える。他文書の画像がここで失われる (要件 1.1、1.3、1.5)。
2. **画像参照に文書の識別子がない**: `figures/extractor.py` の `rep.relative_path = f"{ASSETS_DIR_NAME}/{name}"` と、`ocr/pdf_integration.py` の `return f"{ASSETS_DIR_NAME}/{name}"` が文書を区別しない。ファイル名は `p{page:03d}-{seq:03d}` と `p{page:03d}-scan` で、文書間で衝突する (要件 1.2、1.4)。
3. **警告の欠如**: 書き込みは例外を出さず `status="written"` を返し、`fidelity` は画像ファイルの存在を検証しない。そのため結果は成功として報告される (要件 1.6)。修正後は 1 と 2 が解消されるため、新たな検出機構は追加しない。
4. **ドキュメントの記述**: README「既知の制約」と `output_writer.py` のモジュール docstring が、共有 `assets/` を前提としている。

仮説の確認は「Exploratory Bug Condition Checking」の再現テストで行う。

## Correctness Properties

Property 1: Bug Condition - 文書ごとの画像の分離

_For any_ 書き込み列 X で isBugCondition(X) が真のとき、修正後の `write_document_output` と画像パス生成は次を満たす。

- 書き出された文書 d の Markdown 中の画像参照は、すべて `assets/<stem(d)>/` で始まる。
- 参照先ファイルが Markdown からの相対パスとして存在し、内容が d の画像データと一致する。
- 画像を持たない文書の書き込みは、他文書の `assets/<stem>/` を変更も削除もしない。
- `--overwrite` による再変換は、対象文書の `assets/<stem>/` だけを置換する。再変換後に画像がなければ、その文書の `assets/<stem>/` を削除する。

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7**

Property 2: Preservation - 画像分離以外の動作

_For any_ 書き込み列 X で isBugCondition(X) が偽のとき (単一文書、スキップ、ロールバック、別々の出力先)、修正後のコードは元のコードと同じ結果を返す。ただし画像参照のパスは `assets/<name>` から `assets/<stem>/<name>` に変わる。次の動作を保つ。

- `.md` の命名と相対ディレクトリ構造
- `--overwrite` なしのスキップと警告
- 失敗時のロールバック (Markdown と自文書の `assets/<stem>/` を元に戻し、一時ディレクトリを残さない)
- UTF-8 (BOM なし) と改行の保持
- 不正な画像名の拒否
- 画像ファイル名の生成規則

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10**

## Fix Implementation

### Changes Required

画像サブディレクトリ名は `markdown_path.stem` を単一の情報源とする。パス生成側には、`_Job` が `self.path.stem` を渡す。`output_markdown_path` は `Path(source).stem + ".md"` を返すため、両者は常に一致する。

**File**: `src/doc2md/figures/extractor.py`

**Function**: `extract_figures`、`write_assets` (docstring)

1. **サブディレクトリ引数の追加**: `extract_figures(model, image_format="png", assets_subdir: str | None = None)` とする。`assets_subdir` が与えられたら `rep.relative_path = f"{ASSETS_DIR_NAME}/{assets_subdir}/{name}"`、`None` なら従来の `assets/<name>` とする。既存の単体テストと呼び出しを壊さない。
2. **`files` のキー**: `result.files` のキーは引き続きファイル名 (`name`) のみとする。サブディレクトリへの配置は書き込み側が行う。`vision()` の `Path(block.relative_path).name` による `files` の引き当ては、そのまま動く。

**File**: `src/doc2md/figures/pipeline.py`

**Function**: `process_figures`

3. **引数の受け渡し**: `process_figures(model, image_format="png", assets_subdir=None)` を追加し、`extract_figures` へ渡す。docstring の `assets/...` を更新する。

**File**: `src/doc2md/ocr/pdf_integration.py`

**Function**: `PdfOcrIntegration.__init__`、`_save_page_image`

4. **OCR ページ画像の参照**: `__init__` に `assets_subdir: str | None = None` を追加する。`_save_page_image` は `self.assets[name]` をファイル名キーのまま保存し、戻り値を `assets/<subdir>/<name>` にする (`None` なら従来形式)。この値は `OcrTextBlock.source_page_image_relative_path` と、レンダラの ocr-text コメント内 JSON の `source_page_image` に入る。

**File**: `src/doc2md/orchestrator.py`

**Class/Function**: `_Job.parse`、`_Job.figures`、`convert_document`、`_remove_outputs_since`

5. **stem の受け渡し**: `PdfOcrIntegration(cfg, assets_subdir=self.path.stem)` と `process_figures(self.model, self.config.image_format, assets_subdir=self.path.stem)` に変更する。
6. **`write_document_output` 呼び出し**: 引数は変更しない。`files` はファイル名キーの辞書のままである。
7. **`_remove_outputs_since`**: ワーカー強制終了時の掃除で、docstring の「共有 `assets` は残す」を「他文書の `assets/<stem>/` は残す」に改める。一時ディレクトリ (`.doc2md-tmp-*`) の削除は従来どおりとする。文書専用の `assets/<stem>/` は、`since_wall` 以降に更新されていれば削除する。これにより、中断された文書の画像が単独で残らない (Req 15.7)。コミット中に強制終了された場合の `backup` の復元は従来から保証しておらず、今回も範囲外とする。

**File**: `src/doc2md/output_writer.py`

**Function**: `write_document_output`、`WriteResult`、モジュール docstring

8. **所有ディレクトリの変更**: `assets_dir = target_dir / ASSETS_DIR_NAME / markdown_path.stem` とする。`WriteResult.assets_dir` はこのサブディレクトリを指す。
9. **一時領域**: `new_assets = tmp_root / "new" / "assets-doc"` のように、一時領域の直下に自文書の画像だけを書く。ファイル名の検証 (`Path(name).name != name` で `OutputWriteError`) は従来どおり、書き込み前に行う。
10. **コミット手順**: 次の順に行う。各移動を `moved` / `placed` に記録する点は現行と同じである。
    - 既存の `markdown_path` があれば `backup/<md名>` に移す。
    - 既存の `assets_dir` (自文書のサブディレクトリ) があり、かつ `assets` が非空か `overwrite` で置換対象なら `backup/assets-doc` に移す。画像なしの再書き込みでも、自文書の古い `assets/<stem>/` は移して削除する (要件 2.5)。親の `assets/` と兄弟のサブディレクトリには触れない。
    - `assets` が非空なら、親の `target_dir/assets` を `mkdir(parents=True, exist_ok=True)` で用意し、`new_assets` を `assets_dir` に移す。親を新規作成した場合は `created_dirs` に記録する。
    - 最後に `new_md` を `markdown_path` へ移す。
11. **ロールバック**: 既存の手順 (置いたものを削除し、`moved` を逆順に戻し、`tmp_root` を削除) に、`created_dirs` の削除 (空の場合のみ `rmdir`) を加える。失敗後も、他文書の `assets/<stem>/` は変更されない。
12. **成功後の後始末**: 親の `assets/` が空になった場合は `rmdir` で削除する (best effort)。レガシーのフラットなファイルが残っている場合は空にならないため削除しない。
13. **スキップ経路**: 変更しない。`WriteResult(status="skipped", assets_dir=<サブディレクトリ>)` を返す。
14. **docstring**: モジュール docstring のレイアウトを `<出力先>/<相対ディレクトリ>/assets/<stem>/<画像ファイル>` に更新し、`write_document_output` の説明に「自文書の `assets/<stem>/` だけを置換する」ことを追記する。

**変更しないモジュール (確認済み)**

- `render/markdown_renderer.py`: `ImageRef.relative_path` を `_url()` に通して `![alt](...)` にする。空白と括弧のエンコードは `assets/<stem>/<name>` にもそのまま効く。ocr-text コメントの `source_page_image` は、モデルの値をそのまま JSON に入れる。stem に空白、括弧、日本語を含む文書は、空白と括弧がエンコードされた参照になる。
- `chunk/chunker.py`: 画像参照を `_IMAGE_RE` で行単位に扱い、パスを加工しない。チャンク間で同じ相対パスを使う性質 (Req 12.16) は、サブディレクトリが増えても保たれる。チャンクファイルは親 Markdown と同じディレクトリに書くため、`assets/<stem>/...` の相対パスはそのまま解決される。
- `fidelity/notation.py`: `_IMAGE_REF` が `![...](...)` 全体を除去して比較するため、パス形式に依存しない。
- `report.py`: Conversion_Report に画像パスを持たない。変更なし。

**テストコードの更新**

既存テストのうち、単一文書で `assets/<name>` を直接検証するものは、新しい引数を渡さない呼び出し (従来形式) ならそのまま通る。`convert_document` を通る次のテストは、`assets/<stem>/<name>` に更新する。

- `tests/test_figure_failure_hidden_preservation.py` (`assets/document-001.png` の検証と `out/assets/document-001.png` の存在確認)
- `tests/test_quality_fixes_exploration.py` (`out.rglob("*.png")` は影響を受けない)
- `tests/test_orchestrator.py` で assets を検証している箇所 (実装時に確認する)

### README の更新

`README.md` の次の箇所を更新する。

1. **「既知の制約」(247 行付近)**: 「`assets/` は同じ出力フォルダ内の文書で共有されます。画像名が重複するか、`--overwrite` で 2 つ目の文書を書くと、画像が失われることがあります。」を削除する。代わりに次の趣旨を書く。
   - 画像は文書ごとの `assets/<文書名>/` に保存し、同じ出力フォルダの文書同士で上書きしない。`--overwrite` は対象文書の `assets/<文書名>/` だけを置き換える。
   - 以前のバージョンが作った `assets/` 直下の画像ファイルは移動も削除もしない。古い出力と混在する場合は、手動で削除するか別の出力先を使う。
   - 同じフォルダの `a.docx` と `a.pdf` は、どちらも `a.md` と `assets/a/` になるため、2 つ目以降は `--overwrite` なしではスキップする。
2. **機能一覧 (10 行付近)**: 「`assets/` に画像として切り出し」を「`assets/<文書名>/` に画像として切り出し」に改める。PDF の埋め込みラスター画像の記述も同様に直す。
3. **出力構成図 (234〜238 行付近)**: `assets/` の下に `<文書名>/` を 1 段追加し、`p001-001.png` をその中に置く。

## Testing Strategy

### Validation Approach

修正前のコードで再現テストを実行して原因仮説を確認し、修正後のコードで Fix Checking と Preservation Checking を行う。テストは `pytest` と、既に `.hypothesis/` で利用している Hypothesis で書く。画像は小さな PNG のバイト列で用意し、文書ごとに内容が異なるようにする (内容の取り違えを検出するため)。

### Exploratory Bug Condition Checking

**Goal**: 修正前のコードでバグを再現し、原因が「`assets/` 全体の置換」と「画像名の重複」であることを確認する。反証された場合は仮説を立て直す。

**Test Plan**: `write_document_output` を直接呼ぶテストと、`convert_document` で PDF 3 件を同じ `output_dir` に順に変換するテストを書く。修正前のコードで実行し、失敗を観察する。新規ファイルは `tests/test_shared_assets_exploration.py` とする。

**Test Cases**:
1. **後続文書による画像消失**: `a` に画像 `p001-001.png`、次に `b` に画像 `p001-002.png` を書き、`a.md` の参照先が存在することを検査する (修正前は失敗)。
2. **同名画像の取り違え**: `a` と `b` が同名 `p001-scan.png` を異なる内容で持つとき、`a` の参照先の内容が `a` の画像であることを検査する (修正前は失敗)。
3. **画像なし文書による削除**: 画像のある `a` の後に画像のない `b` を書き、`a` の画像が残ることを検査する (修正前は失敗)。
4. **`--overwrite` の範囲**: `a`、`b` を書いた後に `a` を `overwrite=True` で再書き込みし、`b` の画像が残ることを検査する (修正前は失敗)。
5. **再現例**: 8 ページのスキャン PDF を 3 件、OCR 未導入 (`--no-ocr` 相当) で同じ出力先に変換し、全 `.md` の画像参照の存在と内容を検査する (修正前は失敗)。

**Expected Counterexamples**:
- 先行文書の参照先ファイルが存在しない、または後続文書の内容になっている。
- 原因の候補: `assets/` 全体の置換、画像名の重複、画像なし文書でも `replace_assets` が真になる条件。

### Fix Checking

**Goal**: isBugCondition が真のすべての入力で、期待される動作を満たすことを確認する。

**Pseudocode:**
```
FOR ALL X WHERE isBugCondition(X) DO
  result := writeAll'(X)
  FOR ALL d IN written(X) DO
    FOR ALL ref IN imageRefs(result.markdown[d]) DO
      ASSERT ref STARTS WITH "assets/" + stem(d) + "/"
      ASSERT fileExists(resolve(mdDir(d), decode(ref)))
      ASSERT fileBytes(resolve(mdDir(d), decode(ref))) = imageData(d, basename(ref))
    END FOR
  END FOR
  ASSERT FOR ALL d' NOT IN overwritten(X): assetsSubdir(d') は書き込み前後で同一
END FOR
```

### Preservation Checking

**Goal**: isBugCondition が偽のすべての入力で、修正前後の結果が一致することを確認する (画像参照の接頭辞の違いを除く)。

**Pseudocode:**
```
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT normalize(F(X)) = normalize(F'(X))
  // normalize: 画像参照の assets/<stem>/ を assets/ に正規化する
END FOR
```

**Testing Approach**: 単一文書、スキップ、ロールバック、別々の出力先は入力の組み合わせが多いため、Property-based testing で網羅する。入力の生成元は、stem (ASCII、日本語、空白、括弧を含む名前)、画像の有無と個数、画像名、`overwrite` の真偽である。

**Test Plan**: 修正前のコードで、単一文書の出力 (Markdown の中身、`.md` のパス、画像ファイルの内容)、スキップ時の無変更、失敗時のロールバックを観察する。その結果を、修正後のコードの期待値として固定する。新規ファイルは `tests/test_shared_assets_preservation.py` とする。

**Test Cases**:
1. **単一文書の出力**: 画像参照の接頭辞を正規化すれば、Markdown と画像ファイルが修正前と一致する。
2. **スキップ**: `--overwrite` なしで同名の `.md` がある場合、`.md` と `assets/` 全体が書き込み前後でバイト単位に一致し、警告が返る。
3. **ロールバック**: コミット中の `os.replace` の失敗と、不正な画像名 (`../x.png`、`a/b.png`) の混入で、`.md` と `assets/` 全体が元の状態に戻り、`.doc2md-tmp-*` が残らず、`OutputWriteError` が出る。
4. **別々の出力先**: 文書ごとに別の `output_dir` を使うと、参照切れが 0 件になる。
5. **エンコーディング**: UTF-8 (BOM なし)、`\r\n` を保持する。

### Unit Tests

- `extract_figures(..., assets_subdir="doc")` が `assets/doc/<name>` を返す。引数なしでは `assets/<name>` を返す。`files` のキーはファイル名のみである。
- `PdfOcrIntegration(..., assets_subdir="doc")` の `source_page_image_relative_path` が `assets/doc/p002-scan.png` になる。`assets` 辞書のキーは `p002-scan.png` のままである。
- `write_document_output`: 2 文書の連続書き込み、画像なし文書の書き込み、`overwrite` による自文書だけの置換、再変換で画像がなくなったときの `assets/<stem>/` 削除、空の親 `assets/` の削除、レガシーのフラットなファイルの保持。
- stem に空白、括弧、日本語を含む場合、`_url` を通した参照が Markdown からの相対パスとして解決できる (URL デコード後にファイルが存在する)。
- 既存の `test_figure_failure_hidden_preservation.py` ほかの期待値を `assets/<stem>/<name>` に更新する。

### Property-Based Tests

- 任意の文書の列 (stem、画像名、画像の内容を生成) を同じ出力先へ書き、すべての Markdown の画像参照が自文書の画像を指す (Property 1)。画像名は意図的に衝突させる。
- 任意の書き込み順と `overwrite` の組み合わせで、対象外の文書の `assets/<stem>/` がバイト単位で不変である (Property 1)。
- 任意の失敗注入位置 (一時書き込み、各 `os.replace`) で、書き込み前の状態が完全に復元され、一時ディレクトリが残らない (Property 2)。
- 単一文書の入力で、画像参照の接頭辞を正規化した出力が修正前の実装と一致する (Property 2)。

### Integration Tests

- `convert_document` と `ConversionOrchestrator` で PDF 3 件 (スキャンページ画像あり) を同じ `output_dir` に変換し、全 `.md` の画像参照が存在し、自文書の内容と一致する。`--overwrite` で 1 件だけ再変換しても、他の 2 件の `assets/<stem>/` は変わらない。
- `chunk_size` を指定した変換で、チャンクファイルの画像参照が `assets/<stem>/<name>` で、チャンクと親 Markdown が同じディレクトリにあるため解決できる。
- `--vision` 有効 (モック) のとき、`files` のファイル名キーによる画像の引き当てが動く。
- 入力ディレクトリの相対構造 (`sub/x.pdf`) で、`out/sub/assets/x/` に画像が出力される。
- 同じフォルダの `a.docx` と `a.pdf` で、2 件目が `--overwrite` なしでスキップされ、`assets/a/` が 1 件目の内容のままである。
- 強制終了されたワーカーの掃除 (`_remove_outputs_since`) が、他文書の `assets/<stem>/` を削除しない。
