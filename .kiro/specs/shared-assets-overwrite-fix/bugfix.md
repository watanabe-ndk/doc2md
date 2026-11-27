# Bugfix Requirements Document

## Introduction

複数の Source_Document を同じ出力先フォルダに変換すると、先に書き出した文書の画像が失われるか、別の文書の画像を指す状態になる。原因は 2 つある。

- `write_document_output()` (`src/doc2md/output_writer.py`) が、書き込みのたびに出力先の `assets/` ディレクトリ全体を退避して、今回の文書の画像だけで置き換える。
- 画像ファイル名 (`p001-001.png`、`p001-scan.png` など) が文書ごとに一意ではなく、Markdown は `assets/<name>` を参照する。

再現例として、`セクション1` フォルダの PDF 3 件 (01_01、01_02、01_03) を OCR 未導入のまま `--output-dir out` に変換すると、`out/assets` には最後に書いた 01_03 の `p001..p008-scan.png` だけが残る。結果は次のとおり。

- `01_01.md` の `assets/p002-001.png` などは存在しない。
- `01_01.md` と `01_02.md` の `assets/p001-scan.png` などは存在するが、01_03 のページ画像である。エラーも警告も出ず、誤った画像が表示される。

`--overwrite` を付けなくても発生する。回避策として PDF ごとに別の `--output-dir` を指定すると、参照切れは 0 件になる。

修正方針は、文書ごとに専用の画像サブディレクトリ `assets/<文書の stem>/` を持たせ、Markdown の参照を `assets/<stem>/<画像名>` にする。書き込みと上書きは、その文書自身のサブディレクトリだけを置き換える。

## Bug Analysis

### Current Behavior (Defect)

1.1 WHEN 同じ出力先フォルダに複数の Source_Document を順に書き出し、2 件目以降に画像がある THEN the system は既存の `<出力先>/assets` ディレクトリ全体を退避して削除し、今回の文書の画像だけを含む `assets` に置き換えるため、先に書き出した文書の画像が消える

1.2 WHEN 同じ出力先フォルダに複数の Source_Document を書き出し、画像ファイル名が重複する (例: スキャンページ画像 `p001-scan.png`) THEN the system は先に書いた文書の Markdown が参照する `assets/p001-scan.png` を、後に書いた文書の画像で置き換え、警告なしに別文書の画像を表示させる

1.3 WHEN 同じ出力先フォルダに既に `assets/` があり、画像を 1 件も持たない Source_Document を `--overwrite` なしで書き出す THEN the system は既存の `assets/` を退避して削除し、他の文書の画像を失わせる

1.4 WHEN Markdown が画像を参照する THEN the system は `assets/<画像名>` の形式で出力し、参照先が文書ごとに区別できない

1.5 WHEN `--overwrite` で Source_Document を再変換する THEN the system はその文書だけでなく、同じ出力先フォルダの `assets/` 全体を置き換え、同じフォルダの他の文書の画像を失わせる

1.6 WHEN 画像が失われたり別文書の画像に置き換わったりする THEN the system はエラーも警告も出さず、変換を成功として扱う

### Expected Behavior (Correct)

2.1 WHEN 同じ出力先フォルダに複数の Source_Document を書き出す THEN the system SHALL 各文書の画像を `<出力先>/<相対ディレクトリ>/assets/<文書の stem>/` 配下に保存し、先に書き出した文書の画像を保持する

2.2 WHEN 複数の Source_Document が同じ画像ファイル名を持つ THEN the system SHALL 文書ごとのサブディレクトリで区別し、各 Markdown が自文書の画像だけを参照する

2.3 WHEN 画像を持たない Source_Document を書き出す THEN the system SHALL 他の文書の `assets/<stem>/` を変更も削除もしない

2.4 WHEN Markdown が画像を参照する THEN the system SHALL `assets/<文書の stem>/<画像名>` の形式で出力し、既存の URL エンコード (`_url`) を維持して、Markdown ファイルからの相対パスとして解決できるようにする

2.5 WHEN `--overwrite` で Source_Document を再変換する THEN the system SHALL その文書自身の `assets/<stem>/` だけを置き換え、同じ `assets/` 内の他の文書のサブディレクトリを変更しない。再変換後の文書が画像を持たない場合は、その文書の古い `assets/<stem>/` を削除する

2.6 WHEN 変換と書き出しが成功する THEN the system SHALL 出力した全 Markdown の画像参照が、実在する自文書の画像ファイルを指すようにする

2.7 WHEN チャンク分割出力、Conversion_Report、Fidelity 検証が画像パスを扱う THEN the system SHALL 新しい `assets/<stem>/<画像名>` 形式のパスを一貫して使う

### Unchanged Behavior (Regression Prevention)

3.1 WHEN Source_Document を 1 件だけ変換する THEN the system SHALL CONTINUE TO Markdown と画像を出力し、すべての画像参照を解決できる

3.2 WHEN 出力 Markdown のファイル名を決める THEN the system SHALL CONTINUE TO 入力ファイルの拡張子を除いた名前に `.md` を付ける

3.3 WHEN 入力にディレクトリを指定する THEN the system SHALL CONTINUE TO 相対ディレクトリ構造を出力先に再現する

3.4 WHEN 出力先に同名の Markdown が既に存在し、`--overwrite` が指定されていない THEN the system SHALL CONTINUE TO 何も変更せずスキップして警告を出す。その文書の `assets/<stem>/` も変更しない

3.5 WHEN 同じフォルダの `a.docx`、`a.xlsx`、`a.pdf` がすべて `a.md` になる THEN the system SHALL CONTINUE TO 2 件目以降を `--overwrite` がない限りスキップし、`assets/a/` も同じ規則で扱う

3.6 WHEN 書き込み中に失敗する THEN the system SHALL CONTINUE TO Markdown と自文書の `assets/<stem>/` を書き込み前の状態に戻し、一時ディレクトリを削除して、不完全な Document_Output を残さない (Req 11.15、15.7)

3.7 WHEN Markdown を書き出す THEN the system SHALL CONTINUE TO UTF-8 (BOM なし) で書き、改行を変換しない (Req 11.10)

3.8 WHEN 不正な画像ファイル名 (パス区切りを含む名前) が渡される THEN the system SHALL CONTINUE TO `OutputWriteError` を送出して書き込みを中止する

3.9 WHEN 画像ファイル名自体を生成する (`p001-001.png`、`p001-scan.png`) THEN the system SHALL CONTINUE TO 同じ命名規則を使い、文書ごとのサブディレクトリで一意性を確保する

3.10 WHEN 文書ごとに別の `--output-dir` を指定する THEN the system SHALL CONTINUE TO 参照切れなく変換する

## Bug Condition

```pascal
FUNCTION isBugCondition(X)
  INPUT: X of type WriteSequence  // 同じ出力先フォルダへの Source_Document の書き込み列
  OUTPUT: boolean

  RETURN X.documents に、同じ target_dir に書き出される 2 件以上の文書 (stem が異なる) が含まれる
         AND (
              いずれかの後続の文書の書き込みが、先行する文書の画像ファイルを削除または置き換える
              OR 2 件の文書が同じ画像ファイル名を参照する
              OR --overwrite による再変換が、他の文書の画像を含む assets/ 全体を置き換える
         )
END FUNCTION
```

```pascal
// Property: Fix Checking - 文書ごとの画像の分離
FOR ALL X WHERE isBugCondition(X) DO
  result ← writeAll'(X)
  ASSERT FOR ALL d IN X.documents WHERE d は書き出された:
           FOR ALL ref IN imageRefs(result.markdown[d]):
             ref が "assets/" + stem(d) + "/" で始まる
             AND ref が指すファイルが存在する
             AND そのファイルの内容が d の画像データと一致する
         AND 画像を持たない文書の書き込みは、他の文書の assets/<stem>/ を変更しない
         AND --overwrite は対象文書の assets/<stem>/ だけを置き換える
END FOR
```

```pascal
// Property: Preservation Checking
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT F(X) = F'(X)   // 単一文書の変換、スキップ、ロールバック、ファイル名規則など
END FOR
```

ただし、単一文書でも画像参照のパスは `assets/<画像名>` から `assets/<stem>/<画像名>` に変わる。これは意図した変更であり、参照が解決できることを保存条件とする (3.1)。
