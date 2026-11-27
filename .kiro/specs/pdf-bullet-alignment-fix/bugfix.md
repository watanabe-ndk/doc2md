# Bugfix Requirements Document

## Introduction

PDF の変換で、箇条書きのマーカー(「•」など)と本文が別々のブロックとして出力され、リストの対応が崩れる。

再現例として、`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\セクション1\01_01_コースへようこそ.pdf` の2ページ目(講師紹介スライド)を変換すると、出力 `C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\out\セクション1\01_01_コースへようこそ.md` に次の状態で現れる。

- 「•」6個が、見出し `## •` として6行連続で出力される(フォントサイズが大きく、見出し判定されている可能性が高い)
- その後に、本文6行が独立した段落として出力される: 「AI関連の教育、研究開発に従事」「博士（理学）」「法政大学デザイン工学部兼任講師」「Udemyで20万人以上を指導」「有名企業でAI研修を担当」「著書に「はじめてのディープラーニング」など」

PDF 上では、各マーカーは対応する本文と同じ行の左側にある。期待する出力は `- AI関連の教育、研究開発に従事` のような箇条書き6行である。

同じ分離(マーカーと本文が離れる)が Word(.docx)と Excel(.xlsx)でも起きる場合は、あわせて修正する。ただし、再現を確認できたケースだけを対象とする。再現しないケースは、結果を記録して挙動を変えない。調査時点の見立ては次のとおり。

- Word: `docx_parser.py` は実際のリスト情報(`numPr`、List Bullet 系スタイル)から `ListItem` を作るため、本物のリストは分離しにくい。可能性があるのは、記号を文字として手入力した段落(段落が `•` や `・` で始まる)、記号と本文がタブで区切られた段落、記号だけの段落とその次の本文の段落、テキストボックス(`ShapeText`)内の同様の段落である。
- Excel: `grid_sheet.py` の `_row_items` と `merge_label_value_pairs` は、行内の隣り合う項目を「ラベル/値」の組にする。記号だけのセル(`•`)と隣の本文セルは、`• | 本文` の組や、誤ったラベル/値の行になる可能性がある。

調査用のサンプル(`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\` の `report.docx`、`sales.xlsx`、`tests3.xlsx`)に箇条書きが含まれているかは未確認である。再現の確認は、テスト内で生成する小さな .docx / .xlsx で行う。

次の点は本修正の範囲に含めない。

- マーカーが文字ではなく画像や図形(ベクター描画)で描かれている PDF。この場合、マーカーはテキスト抽出に現れないため、本修正では対応せず別件として扱う。ただし、本文だけが段落として出力される現状の挙動は変えない。
- 見出しの判定規則そのもの(フォントサイズによる量子化)の見直し。
- Word の本物のリスト(`numPr`、List Bullet 系スタイル)と、Excel の通常のラベル/値のグリッドと表の判定規則。これらは変えない。

修正で挙動の記載が変わる、または明確になる場合は、`README.md` と既存仕様(`.kiro/specs/document-to-markdown-converter/`)の該当箇所にも反映する。

バグ条件と性質(擬似コード)は次のとおり。F は修正前、F' は修正後の変換処理を指す。

```pascal
FUNCTION isBugCondition(X)
  INPUT: X of type PdfPage
  OUTPUT: boolean

  RETURN EXISTS m IN textLines(X) :
           isMarkerOnly(m.text)
           AND ( largeFont(m)                          // 見出しとして誤判定される
                 OR EXISTS t IN textLines(X) :
                      t != m AND NOT isMarkerOnly(t.text)
                      AND verticallyAligned(m, t)       // 同じ行(縦位置がほぼ等しい)
                      AND t.x0 >= m.x1 )                // マーカーが本文の左側
END FUNCTION
```

```pascal
// Property: Fix Checking
FOR ALL X WHERE isBugCondition(X) DO
  result ← convert'(X)
  ASSERT NOT containsHeadingWithMarkerOnlyText(result)
     AND FOR ALL (m, t) IN pairedMarkers(X) :
           result contains ListItem(text = t.text) rendered as "- " + t.text
           AND result contains no standalone block for m
     AND FOR ALL m IN unpairedMarkers(X) :
           result contains no heading for m
           AND warnings(result) contains one warning for m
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

1.1 WHEN a text line consists only of a bullet marker (•, ・, ●, ○, ■, ◆, –, -, etc.) and its font size maps to a heading level THEN the system emits it as a heading such as `## •`

1.2 WHEN a bullet marker line and its body text sit at nearly the same vertical position on the same page (marker to the left of the text) THEN the system emits the marker and the text as separate blocks, and all markers come out before all body texts

1.3 WHEN a list on a page has several marker/text pairs THEN the system emits the markers in a run followed by the body texts as independent paragraphs, so the correspondence between each marker and its text is lost and the list is not rendered as a Markdown list

1.4 WHEN a marker-only line has no body text at a corresponding vertical position THEN the system emits the marker as a heading or a paragraph without any warning

1.5 WHEN a Word paragraph consists of a manually typed marker character (•, ・, etc.) with its text separated from it (marker-only paragraph followed by a text paragraph, or marker and text separated by a tab) and the case is confirmed to reproduce THEN the system emits the marker and the text as plain paragraphs (or a paragraph such as `•<tab>text`) instead of one list item `- text`

1.6 WHEN an Excel row has a marker-only cell (•, ・, etc.) next to a text cell and the case is confirmed to reproduce THEN the system treats the marker as a label and the text as its value (a `• | text` pair), or builds a bogus label/value row, instead of one list item `- text`

### Expected Behavior (Correct)

2.1 WHEN a text line consists only of a bullet marker (•, ・, ●, ○, ■, ◆, –, -, etc.) THEN the system SHALL NOT treat it as a heading, regardless of its font size or whether bookmarks exist

2.2 WHEN a bullet marker line and a body text line are at nearly the same vertical position on the same page and the marker is to the left of the text THEN the system SHALL merge them into one list item and emit it as `- text` (marker character omitted from the text)

2.3 WHEN a page has several marker/text pairs THEN the system SHALL emit one list item per pair, in top-to-bottom order, with each marker paired with the body text on its own line and with no standalone marker block remaining

2.4 WHEN a marker-only line cannot be paired with any body text THEN the system SHALL NOT emit it as a heading, SHALL NOT drop the marker silently, and SHALL add one conversion warning for it that includes the page position (the marker itself is kept as plain text so that no content is lost)

2.5 WHEN a Word paragraph is a marker-only paragraph followed by a text paragraph, or a paragraph of a typed marker and text separated by a tab (cases confirmed in the exploration tests) THEN the system SHALL merge them into one list item and emit it as `- text` with the marker omitted; a marker-only paragraph with no following text paragraph SHALL be kept as plain text with one conversion warning

2.6 WHEN an Excel row has a marker-only cell next to a text cell (cases confirmed in the exploration tests) THEN the system SHALL merge them into one list item `- text` with the marker omitted instead of a label/value pair; a marker-only cell with no adjacent text cell SHALL be kept as plain text with one conversion warning

### Unchanged Behavior (Regression Prevention)

3.1 WHEN a line is a heading (including size-based headings and bookmark-matched headings) and is not marker-only THEN the system SHALL CONTINUE TO emit it as a heading with the same level

3.2 WHEN a line starts with a marker but also contains its body text in the same line (e.g. `• text` extracted as one line) THEN the system SHALL CONTINUE TO treat it as a list-like line and keep it from being joined into a paragraph (existing `_starts_list` behavior)

3.3 WHEN a page contains ordinary paragraphs, multi-line paragraphs, numbered lists, and column layouts THEN the system SHALL CONTINUE TO emit them with the same text, order, and paragraph joining

3.4 WHEN a page contains tables or figures (raster images and vector drawings) THEN the system SHALL CONTINUE TO detect them, exclude table-internal text from body text, and emit them in the same positions with the same `assets/<stem>/` layout and figure IDs

3.5 WHEN a page has no text layer THEN the system SHALL CONTINUE TO hand it to OCR (or emit the placeholder and warning) exactly as before

3.6 WHEN headers and footers are excluded (`--exclude-headers-footers`) THEN the system SHALL CONTINUE TO exclude the same lines, and the excluded-line records in the report SHALL remain the same

3.7 WHEN a page has bookmarks THEN the system SHALL CONTINUE TO use them for heading levels, and SHALL CONTINUE TO warn about bookmarks with no matching body line

3.8 WHEN the same input is converted twice THEN the system SHALL CONTINUE TO produce output that is identical except for the conversion date and time

3.9 WHEN markers are drawn as images or vector shapes rather than text THEN the system SHALL CONTINUE TO behave as before for those markers (out of scope; handled separately)

3.10 WHEN a Word paragraph is a real list item (`numPr` or a List Bullet / List Number style), a heading, a table, or a text box without a marker-only paragraph THEN the system SHALL CONTINUE TO emit the same blocks, levels, and ordered/unordered kinds as before

3.11 WHEN an Excel sheet is a label/value grid, a table, or a sheet without marker-only cells THEN the system SHALL CONTINUE TO produce the same label/value pairs, merged-cell handling, table judgment, and fallback text as before

3.12 WHEN a Word or Excel case does not reproduce in the exploration tests THEN the system SHALL CONTINUE TO behave as before for that case (the result is recorded and no change is made)
