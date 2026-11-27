# Implementation Plan

- [x] 1. バグ条件の探索テストを書く
  - **Property 1: Bug Condition** - 文書ごとの画像の分離
  - **CRITICAL**: このテストは修正前のコードで必ず失敗する。失敗がバグの存在を示す
  - **コードやテストを直して通そうとしない**
  - **NOTE**: このテストは期待される動作を表す。修正後に通れば修正の検証になる
  - **GOAL**: 同じ出力先への複数文書の書き込みで画像が失われる、または取り違えられる反例を得る
  - **Scoped PBT Approach**: 決定的なバグなので、具体的な失敗ケース (同一 target_dir への stem の異なる 2 文書以上の書き込み) に絞る
  - 新規ファイル `tests/test_shared_assets_exploration.py` に、`write_document_output` を直接呼ぶテストを書く。画像は内容が文書ごとに異なる小さな PNG バイト列にする
  - 各テストは、各 Markdown の画像参照が `assets/<stem>/` で始まり、参照先が存在し、内容が自文書の画像と一致することを検査する (design の Fix Checking に対応)
    - 後続文書による画像消失: `a` に `p001-001.png`、次に `b` に `p001-002.png` を書き、`a.md` の参照先の存在を検査する
    - 同名画像の取り違え: `a` と `b` が同名 `p001-scan.png` を異なる内容で持つとき、`a` の参照先の内容を検査する
    - 画像なし文書による削除: 画像のある `a` の後に画像のない `b` を書き、`a` の画像が残ることを検査する
    - `--overwrite` の範囲: `a`、`b` を書いた後に `a` を `overwrite=True` で再書き込みし、`b` の画像が残ることを検査する
    - 再現例: 8 ページのスキャン PDF 3 件を OCR 未導入で同じ出力先に `convert_document` で変換し、全 `.md` の画像参照の存在と内容を検査する
  - 修正前のコードで実行する
  - **EXPECTED OUTCOME**: テストが失敗する (これが正しい。バグの存在を示す)
  - 見つかった反例を記録する (例: 「`a.md` の `assets/p001-001.png` が存在しない」「`a.md` が `b` の `p001-scan.png` を指す」)
  - テストを書き、実行し、失敗を記録した時点でタスクを完了とする
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

- [x] 2. 保存プロパティテストを書く (修正の実装前)
  - **Property 2: Preservation** - 画像分離以外の動作
  - **IMPORTANT**: observation-first の手順に従う
  - 修正前のコードで、バグ条件に当たらない入力 (単一文書、スキップ、ロールバック、別々の出力先) の動作を観察して記録する
    - 単一文書の出力 (Markdown の中身、`.md` のパス、画像ファイルの内容)
    - `--overwrite` なしで同名 `.md` がある場合、`.md` と `assets/` 全体が無変更で、警告が返る
    - `os.replace` の失敗と不正な画像名 (`../x.png`、`a/b.png`) で、`.md` と `assets/` が元に戻り、`.doc2md-tmp-*` が残らず、`OutputWriteError` が出る
    - 文書ごとに別の出力先を使うと、参照切れが 0 件になる
    - UTF-8 (BOM なし) と `\r\n` の保持
  - 新規ファイル `tests/test_shared_assets_preservation.py` に Hypothesis でプロパティテストを書く。入力は stem (ASCII、日本語、空白、括弧)、画像の有無と個数、画像名、`overwrite` の真偽から生成する
  - 単一文書の出力は、画像参照の `assets/<stem>/` を `assets/` に正規化して、観察した修正前の結果と比較する
  - 修正前のコードで実行する
  - **EXPECTED OUTCOME**: テストが通る (保存すべき基準動作を確認できる)
  - テストを書き、実行し、修正前のコードで通った時点でタスクを完了とする
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10_

- [x] 3. 共有 assets の上書きバグを修正する

  - [x] 3.1 画像パス生成側に `assets_subdir` を追加する
    - `src/doc2md/figures/extractor.py`: `extract_figures(model, image_format="png", assets_subdir: str | None = None)` とし、指定時は `rep.relative_path = f"{ASSETS_DIR_NAME}/{assets_subdir}/{name}"`、`None` なら従来の `assets/<name>` にする。`result.files` のキーはファイル名のままにする。`write_assets` の docstring を更新する
    - `src/doc2md/figures/pipeline.py`: `process_figures(model, image_format="png", assets_subdir=None)` を追加して `extract_figures` へ渡す。docstring を更新する
    - `src/doc2md/ocr/pdf_integration.py`: `PdfOcrIntegration.__init__` に `assets_subdir: str | None = None` を追加する。`_save_page_image` は `self.assets[name]` をファイル名キーで保存し、戻り値を `assets/<subdir>/<name>` にする (`None` なら従来形式)
    - _Bug_Condition: isBugCondition(X) where 画像名が文書をまたいで重複し、参照先が文書を区別しない_
    - _Expected_Behavior: 画像参照が `assets/<stem>/<name>` で始まる (design の Property 1)_
    - _Preservation: 画像ファイル名の生成規則 (`p001-001.png`、`p001-scan.png`) を変更しない。引数なしの呼び出しは従来形式のまま_
    - _Requirements: 2.2, 2.4, 2.7, 3.9_

  - [x] 3.2 orchestrator が stem を渡すようにする
    - `src/doc2md/orchestrator.py` の `_Job.parse` で `PdfOcrIntegration(cfg, assets_subdir=self.path.stem)` を使う
    - `_Job.figures` で `process_figures(self.model, self.config.image_format, assets_subdir=self.path.stem)` を使う
    - `convert_document` の `write_document_output` 呼び出しの引数は変えない (`files` はファイル名キーのまま)
    - `_remove_outputs_since`: docstring の「共有 `assets` は残す」を「他文書の `assets/<stem>/` は残す」に改める。`.doc2md-tmp-*` の削除は従来どおりとし、`since_wall` 以降に更新された文書専用の `assets/<stem>/` は削除する
    - _Bug_Condition: isBugCondition(X) where 参照先が文書を区別しない_
    - _Expected_Behavior: Markdown とチャンクの画像参照が `assets/<stem>/<name>` になる_
    - _Preservation: チャンク分割の位置と本文、Conversion_Report のスキーマ、`vision()` の `files` 引き当てを変更しない。他文書の `assets/<stem>/` を掃除で削除しない_
    - _Requirements: 2.4, 2.7, 3.6_

  - [x] 3.3 `write_document_output` を文書ごとのサブディレクトリ単位にする
    - `src/doc2md/output_writer.py`: `assets_dir = target_dir / ASSETS_DIR_NAME / markdown_path.stem` とし、`WriteResult.assets_dir` はこのサブディレクトリを指す
    - 一時領域 `tmp_root / "new" / "assets-doc"` の直下に自文書の画像だけを書く。画像名の検証 (`Path(name).name != name` で `OutputWriteError`) は書き込み前に従来どおり行う
    - コミット手順: 既存の `.md` を `backup/<md名>` へ移す。既存の自文書 `assets_dir` を `backup/assets-doc` へ移す (画像なしの再書き込みでも古い `assets/<stem>/` は移して削除する。親の `assets/` と兄弟のサブディレクトリには触れない)。画像が非空なら親 `assets/` を `mkdir(parents=True, exist_ok=True)` で用意し (新規作成分は `created_dirs` に記録)、`new_assets` を `assets_dir` へ移す。最後に `new_md` を `markdown_path` へ移す。各移動を `moved` / `placed` に記録する
    - ロールバック: 置いたものを削除し、`moved` を逆順に戻し、`created_dirs` を空の場合のみ `rmdir`、`tmp_root` を削除する
    - 成功後、親の `assets/` が空なら `rmdir` する (best effort)。レガシーのフラットなファイルが残っていれば削除しない
    - スキップ経路は変更しない (`WriteResult(status="skipped", assets_dir=<サブディレクトリ>)`)
    - モジュール docstring のレイアウトを `<出力先>/<相対ディレクトリ>/assets/<stem>/<画像ファイル>` に更新し、自文書の `assets/<stem>/` だけを置換する旨を追記する
    - _Bug_Condition: isBugCondition(X) where `assets/` 全体が退避、置換される_
    - _Expected_Behavior: expectedBehavior(result) from design (他文書の `assets/<stem>/` が不変、`--overwrite` は自文書のみ置換、画像なし再変換で自文書のサブディレクトリを削除)_
    - _Preservation: スキップ、ロールバック、UTF-8 (BOM なし)、不正画像名の拒否、`.md` の命名と構造を保つ_
    - _Requirements: 2.1, 2.3, 2.5, 2.6, 3.4, 3.5, 3.6, 3.7, 3.8_

  - [x] 3.4 `assets/<name>` を前提とする既存テストを更新する
    - `tests/test_figure_failure_hidden_preservation.py`: `assets/document-001.png` の検証と `out/assets/document-001.png` の存在確認を `assets/<stem>/document-001.png` に更新する
    - `tests/test_quality_fixes_exploration.py`: `out.rglob("*.png")` は影響を受けないことを確認する
    - `tests/test_orchestrator.py` ほか、`convert_document` を通して assets を検証している箇所を `grep` で洗い出し、`assets/<stem>/<name>` に更新する
    - 新しい引数を渡さない `extract_figures` や `PdfOcrIntegration` の単体テストは従来形式のまま通ることを確認する
    - design の Unit Tests と Integration Tests の項目 (`assets_subdir` 指定時の戻り値、2 文書の連続書き込み、画像なし文書、空の親 `assets/` の削除、レガシーのフラットなファイルの保持、stem に空白・括弧・日本語を含む参照の解決、チャンクの画像参照、`out/sub/assets/x/`、`a.docx` と `a.pdf` のスキップ、`_remove_outputs_since` が他文書を削除しないこと) のうち、タスク 1、2 で未カバーのものを追加する
    - _Requirements: 2.4, 2.6, 2.7, 3.1, 3.3, 3.5_

  - [x] 3.5 README を更新する
    - 「既知の制約」(247 行付近): assets 共有の記述を削除し、次を書く。画像は文書ごとの `assets/<文書名>/` に保存され、同じ出力フォルダの文書同士で上書きしない。`--overwrite` は対象文書の `assets/<文書名>/` だけを置き換える。以前のバージョンが作った `assets/` 直下の画像は移動も削除もしないので、混在する場合は手動で削除するか別の出力先を使う。同じフォルダの `a.docx` と `a.pdf` は、どちらも `a.md` と `assets/a/` になるため、2 件目以降は `--overwrite` なしではスキップする
    - 機能一覧 (10 行付近): 「`assets/` に画像として切り出し」を「`assets/<文書名>/` に画像として切り出し」に改める。PDF の埋め込みラスター画像の記述も同様に直す
    - 出力構成図 (234〜238 行付近): `assets/` の下に `<文書名>/` を 1 段追加し、`p001-001.png` をその中に置く
    - _Requirements: 2.1, 2.2, 2.5, 3.5_

  - [x] 3.6 バグ条件の探索テストが通ることを確認する
    - **Property 1: Expected Behavior** - 文書ごとの画像の分離
    - **IMPORTANT**: タスク 1 と同じテストを再実行する。新しいテストを書かない
    - タスク 1 のテストは期待される動作を表している。これが通れば期待される動作を満たしている
    - `tests/test_shared_assets_exploration.py` を実行する
    - **EXPECTED OUTCOME**: テストが通る (バグが修正されたことを確認できる)
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7_

  - [x] 3.7 保存テストが引き続き通ることを確認する
    - **Property 2: Preservation** - 画像分離以外の動作
    - **IMPORTANT**: タスク 2 と同じテストを再実行する。新しいテストを書かない
    - `tests/test_shared_assets_preservation.py` を実行する
    - **EXPECTED OUTCOME**: テストが通る (回帰がないことを確認できる)
    - 修正後も全テストが通ることを確認する

- [x] 4. チェックポイント - すべてのテストが通ることを確認する
  - `pytest tests -q` を実行し、すべてのテストが通ることを確認する
  - 疑問点があればユーザーに確認する

## Notes

- タスク 1 と 2 は修正前のコードで実行する。タスク 1 は失敗、タスク 2 は成功が正しい結果である。
- 3.2 は 3.1 で追加する `assets_subdir` 引数を使うため、3.1 の後に行う。
- 3.4 の既存テスト更新は、3.1 から 3.3 の実装後に行う。
- README の更新 (3.5) は、修正後の挙動を確定してから行う。
- `_remove_outputs_since` はコミット中に強制終了された場合の `backup` の復元を保証しない。これは従来どおり範囲外とする。
- 最終確認のコマンドは `pytest tests -q` とする。

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"] },
    { "id": 1, "tasks": ["3.1", "3.3"] },
    { "id": 2, "tasks": ["3.2"] },
    { "id": 3, "tasks": ["3.4", "3.5"] },
    { "id": 4, "tasks": ["3.6", "3.7"] },
    { "id": 5, "tasks": ["4"] }
  ]
}
```
