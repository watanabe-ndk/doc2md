# Bugfix Requirements Document

## Introduction

サンプルファイル(`report.docx`、`report.pdf`、`sales.xlsx`)を doc2md で変換した結果、既存仕様(`document-to-markdown-converter`)で定めた挙動を満たしていない6件の不具合が見つかった。対象は次のとおり。

- Word の結合セル表が HTML 表にならない(要件3.6)
- Word の図キャプションが二重に出力される(要件3.9、9.1)
- PDF に埋め込まれたラスター画像を切り出せない(図の切り出し要件)
- PDF の段落が視覚上の行ごとに分割される(要件6.1)
- Fidelity 検証が、空白・改行の差異と自動採番マーカーを欠落として誤検出する。`--strict` では正しく変換されたファイルまで失敗になる
- 方眼紙 Excel でラベルと値の組が構成されない(要件5.7)

以下の修正が、既存の挙動を変えないことも要件とする。

- 修正で挙動の記載が変わる、または明確になる場合は、`README.md` と既存仕様(`.kiro/specs/document-to-markdown-converter/` の `requirements.md`、`design.md`、`tasks.md`)の該当箇所にも反映する。
- 対象外: PDF の見出し「1.1 手順」(レベル3)が見出しとして検出されない件。フォントサイズに基づく見出し判定の調整が必要で、他の文書の見出し判定へ影響しやすいため、本修正では扱わず別件とする。

バグ条件と性質(擬似コード)は次のとおり。F は修正前、F' は修正後の変換処理を指す。

```pascal
FUNCTION isBugCondition(X)
  INPUT: X of type SourceDocument
  OUTPUT: boolean

  RETURN hasDocxMergedCellTable(X)
      OR hasDocxCaptionParagraphWithFigure(X)
      OR hasPdfEmbeddedRasterImage(X)
      OR hasPdfMultiLineParagraph(X)
      OR hasFidelityWhitespaceOrAutoNumberDifference(X)
      OR hasGridSheetLabelValueOnSameRow(X)
END FUNCTION
```

```pascal
// Property: Fix Checking
FOR ALL X WHERE isBugCondition(X) DO
  result ← convert'(X)
  ASSERT docxMergedCellsAreHtmlTable(result)
     AND captionAppearsOnce(result)
     AND pdfRasterImagesExtracted(result) AND NOT duplicateWarnings(result)
     AND pdfParagraphLinesJoined(result)
     AND noFalsePositiveFidelityDiff(result) AND realTextLossStillDetected(result)
     AND gridLabelValuePaired(result)
END FOR
```

```pascal
// Property: Preservation Checking
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT convert(X) = convert'(X)
END FOR
```

## Bug Analysis

### Current Behavior (Defect)

1.1 WHEN .docx の表に縦結合または横結合のセルが含まれる(例: 「地域」が2行、「売上(百万円)」が3列にまたがる) THEN the system 結合を表現せず、空セルを含むパイプ表(Markdown の表)として出力する

1.2 WHEN .docx の図の直後に、スタイルが「Caption」であるキャプション段落がある THEN the system 同じキャプション(例: 「図1 四半期別売上推移」)を図のキャプションと通常の段落の両方として2回出力し、Fidelity 検証でも「余分」な差異として報告する

1.3 WHEN .pdf のページにラスター画像が埋め込まれている THEN the system 「Figure抽出失敗 ... 画像データがありません」という警告を同じ図について重複して出力し、画像を `assets/` に保存せず、`figures_extracted` を 0 とする

1.4 WHEN .pdf の1つの段落が複数の視覚上の行に折り返されている(2段組みの本文を含む) THEN the system 行ごとに別々の Markdown 段落として出力する(例: 「…参照して」と「ください。」が別段落になる)

1.5 WHEN 正しく変換された文書の Fidelity 検証で、原文と変換結果の間に空白や改行の違い、または見出しやリストの自動採番マーカー(「1. 」「2. 」など)の違いがある THEN the system それらを欠落・余分として差異に計上する(PDF で46件、docx で5件)。`--strict` 指定時は、正しく変換されたファイルも失敗になる

1.6 WHEN 方眼紙 Excel の同じ行に、ラベル(例: 結合セル B4:G4 の「申請者」)とその右隣の値(例: 結合セル H4:AC4 の「山田 太郎」)がある THEN the system 「ラベルと値の組を構成できませんでした」という警告を出し、ラベルと値を別々の行のテキストとして出力する

### Expected Behavior (Correct)

2.1 WHEN .docx の表に縦結合または横結合のセルが含まれる THEN the system SHALL 結合範囲の左上セルに rowspan と colspan を設定した HTML 表として出力し、各セルの値を欠落させない(xlsx の結合セル表と同じ形式)

2.2 WHEN .docx の図の直後に、スタイルが「Caption」であるキャプション段落がある THEN the system SHALL そのキャプションを図のキャプションとして1回だけ出力し、通常の段落として重複して出力しない。また、Fidelity 検証でこのキャプションを「余分」な差異として報告しない

2.3 WHEN .pdf のページにラスター画像が埋め込まれている THEN the system SHALL 画像データを取り出して `assets/` に保存し、Markdown から参照し、`figures_extracted` に計上する。画像化に失敗した図についての警告は、1つの図につき1件だけ出力する

2.4 WHEN .pdf の1つの段落が複数の視覚上の行に折り返されている THEN the system SHALL 同じ段落に属する行を1つの Markdown 段落に連結する。連結のとき、日本語の文字どうしの間には空白を挿入しない。段組みの文書では、各段の読み順を保ち、段をまたいで連結しない

2.5 WHEN Fidelity 検証で原文と変換結果を比較する THEN the system SHALL 空白と改行の違い、および自動採番マーカーの違いを無視して比較する。同時に、文字が実際に欠落または追加された場合は、これまでどおり差異として検出する

2.6 WHEN 方眼紙 Excel の同じ行に、ラベルとその右隣の値がある THEN the system SHALL 要件5.7に従い、「ラベル: 値」(例: 「申請者: 山田 太郎」)の組として出力し、ラベルと値の文字を変更しない。組を構成できた場合は、「ラベルと値の組を構成できませんでした」という警告を出力しない

2.7 WHEN 上記の修正が `README.md`(特長、既知の制約など)または既存仕様(`.kiro/specs/document-to-markdown-converter/` の `requirements.md`、`design.md`、`tasks.md`)の記載を変える、または明確にする THEN the system SHALL 該当箇所を同じ変更内で更新し、既知の制約として記載していた事項が解消した場合はその記載を削除する

### Unchanged Behavior (Regression Prevention)

3.1 WHEN .docx の見出し、段落、リスト、太字、斜体、ハイパーリンクを変換する THEN the system SHALL CONTINUE TO 現在と同じ Markdown を出力する

3.2 WHEN .docx の結合セルを含まない表を変換する THEN the system SHALL CONTINUE TO パイプ表として出力する

3.3 WHEN .docx の図にキャプションがない、または Caption スタイルの段落が図に隣接していない THEN the system SHALL CONTINUE TO 図と段落を現在と同じ形式で出力する

3.4 WHEN .pdf の表、見出し、ページ区切り(`<!-- page: N -->`)、スキャンページの OCR を変換する THEN the system SHALL CONTINUE TO 現在と同じ内容を出力する

3.5 WHEN .pdf の箇条書き、番号付きリスト、見出し、表が別々の行や段落として出力されている THEN the system SHALL CONTINUE TO それらを別の要素として出力し、段落の連結によって1つに結合しない

3.6 WHEN .pdf の本文に、段落の区切りとなる空行や大きな行間がある THEN the system SHALL CONTINUE TO 別々の段落として出力する

3.7 WHEN 文書から実際に文字が欠落している、または原文にない文字が追加されている THEN the system SHALL CONTINUE TO Fidelity 検証で差異として報告し、`--strict` 指定時はそのファイルを失敗にする

3.8 WHEN 正しく変換された文書を Fidelity 検証にかける THEN the system SHALL CONTINUE TO 差異なしと判定し、`conversion_report.json` の既存の項目と形式を維持する

3.9 WHEN .xlsx の通常の表、結合セルの HTML 表、コメント一覧、非表示シートの除外、数式の計算結果を変換する THEN the system SHALL CONTINUE TO 現在と同じ内容を出力する

3.10 WHEN 方眼紙 Excel でラベルと値の組を構成できない(右隣に値がない、表として構造化できないなど) THEN the system SHALL CONTINUE TO 行順のテキストとして出力し、構造化できなかった旨の警告を記録する

3.11 WHEN 同一の入力と設定で再変換する THEN the system SHALL CONTINUE TO 変換日時(Front Matter)を除き、バイト単位で同一の出力を生成する

3.12 WHEN 既存のテスト(`tests/`)を実行する THEN the system SHALL CONTINUE TO すべて成功する。ただし、修正前の誤った挙動を前提としたテストは、2.1〜2.6 の期待挙動に合わせて更新する
