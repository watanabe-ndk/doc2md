# Bugfix Requirements Document

## Introduction

スキャンページ(テキストレイヤのない PDF のページ)を OCR した出力に、次の3つの不具合がある。3つは同じ OCR 出力経路(`src/doc2md/ocr/pdf_integration.py` と `src/doc2md/render/markdown_renderer.py`)にあり、1つの仕様で修正する。不具合1と2は承認済みである。不具合3は、承認後に追加した。

**不具合1: OCR したページの画像が Markdown のプレビューで見えない。** 要件 16.16(`.kiro/specs/document-to-markdown-converter/requirements.md`)は、OCR_Text を出力するとき、元のページ画像を Assets_Directory に保存し、OCR_Text の直前または直後にそのページ画像への相対パスによる参照を出力すると定めている。現状では、ページ画像は `assets/<文書名>/pNNN-scan.png` に保存されるが、参照は HTML コメント `<!-- ocr-text: {"origin": "ocr", "page": N, "language": "jpn+eng", "source_page_image": "assets/<文書名>/pNNN-scan.png"} -->` の中にしかない。Markdown のプレビューは HTML コメントを表示しないため、画像が見えない。グラフや図を含むスライドでは、図が視覚的に失われる。再現例は、`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\セクション2` を `--ocr-engine tesseract` で変換した出力 `C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\out\セクション2-tesseract\*.md` である。この不具合は、RapidOCR と Tesseract の両方、およびチャンク出力に影響する。

**不具合2: Tesseract の出力で、日本語の文字の間に空白が入る。** Tesseract の `image_to_data` は日本語を細かい「単語」に分けて返す。`TesseractOcrEngine.recognize` は、同じ行の単語を `" ".join(...)` で連結するため、単語の境界ごとに空白が入る。出力例は、「な ぜ AI の 仕組 み を」「セク ショ ン 2 : Al を 理解 する」「使え る 二 使い こなす」である。本来は「なぜAIの仕組みを」のように、日本語の文字の間に空白は入らない。一方、「(Operation Only) (Optimization & Troubleshooting)」のような英語の語の間の空白は正しい。

**不具合3: 信頼度が極端に低い OCR 行(図の中の文字を誤認識したゴミ)が、本文に事実として残る。** 変換した Markdown は、AI コーディングツール(Claude Code、GitHub Copilot)が読む。特に Copilot は、主にテキストだけを読み、リンクされた画像を開けない。図やグラフの中を OCR した、意味のない文字列が、事実として扱われる。`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\out\セクション2-tesseract`(Tesseract)の実測では、本文 451 行のうち 82 行が信頼度 0.80 未満だった。そのうち、0.50 未満の 28 行は、ほぼすべてがゴミだった(例: 「Se) | EE em SoD GREE Tc AE TT a |」「~ oes A Sittvs—att - BRO RE」「RAEMS」「+e IIb」)。0.50 以上 0.70 未満は、意味のある行とゴミが混在していた(例: 「今日 の 天気 は 。 _ 」」「⑳ chatGPT Claude Gemini」「ペン cn」)。0.70 以上 0.80 未満は、誤字を含むが、ほぼ意味のある行だった。現在は、信頼度に関係なく、すべての行が本文に出力され、0.80 未満の行にはコメントのマーカー(`ocr-low-confidence`)が付くだけである。テキストだけを読む AI には、このマーカーが見えても、ゴミと判断する手がかりにならない。

本修正は次のとおりとする。

- 不具合1: OCR_Text のブロックの直前に、目に見える Markdown 画像リンク `![page N](assets/<文書名>/pNNN-scan.png)` を出力する。既存のコメントのメタデータは変えない。ページ画像を2回出力しない。OCR できなかったページ(OCR 未導入、モデル未取得、ページ単位の失敗)の既存の画像出力は変えない
- 不具合2: OCR テキストの1行の中で、両側が日本語の文字である空白、または片側が日本語の文字でもう片側が ASCII の英数字である空白を取り除く。ASCII のトークン同士の間の空白は残す。行どうしは結合しない。この正規化は、OCR エンジンの認識後、信頼度マーカーと低信頼度コメントを作る前の1か所で、すべての OCR エンジンに適用する。信頼度の値は変えない。テキストレイヤの PDF、Word、Excel には適用しない
- 不具合3: 信頼度が `OCR_EXCLUDE_THRESHOLD`(既定 0.50)未満の OCR 行を、本文から取り除く。連続する除外行は、1つの HTML コメント `<!-- ocr-excluded: {"page": N, "lines": K, "reason": "low_confidence", "threshold": 0.5} -->` と、その直後の、目に見える短い日本語の注記(`(図内の文字は判読できないため省略しました。ページ画像を参照してください)`)に置き換える。注記は、テキストだけを読む AI に「内容が欠けているのではなく、省略した」ことを伝えるために出力する。除外した行と信頼度は、これまでどおり変換レポートに記録し、ページごとに件数をまとめた警告を1件出す。0.50 以上 0.80 未満の行は、既存の `ocr-low-confidence` マーカーの動作を変えない。0.80 以上の行は変えない。閾値 0 は除外を無効にする。除外は、不具合2の空白の正規化の後に適用する。ページのすべての行を除外しても、ページ画像の可視リンク(不具合1)は出力する。閾値は、既存の信頼度の閾値(`fidelity_confidence_threshold`、既定 0.80)と同じ方法(設定ファイルのキー、CLI オプション、0 以上 1 以下の検証)で設定できる。設定名は `ocr_exclude_threshold`、CLI オプションは `--ocr-exclude-threshold` とする(既存の閾値に CLI オプション `--fidelity-confidence-threshold` があるため)

次の点は本修正の範囲に含めない。

- スキャンページから、グラフや図の領域だけを切り出すこと
- OCR の認識精度の改善(誤認識「Al」(AI の誤り)など、空白以外の誤りの修正)
- ASCII の記号(`:`、`(`、`)` など)と日本語の文字の間の空白の除去
- 不具合3以外の、CLI オプションや設定ファイル項目の追加(追加するのは `ocr_exclude_threshold` と `--ocr-exclude-threshold` だけである)
- OCR の信頼度が 0.50 以上の行の除外や、行の内容に基づく(信頼度によらない)ゴミ判定
- 利用者のプロジェクトの `CLAUDE.md` や `.github/copilot-instructions.md` を、doc2md が自動で作ること(README に、コピーして使える雛形を載せるだけである)

バグ条件と性質(擬似コード)は次のとおり。F は修正前、F' は修正後の変換処理を指す。

```pascal
FUNCTION isBugCondition(X)
  INPUT: X of type OcrPageOutput  // OCR_Text を出力するスキャンページ(エンジンは問わない)
  OUTPUT: boolean

  RETURN missingVisibleImageLink(X)              // 不具合1
         OR EXISTS line IN X.lines :              // 不具合2
              hasRemovableSpace(line.text)
         OR EXISTS line IN X.lines :              // 不具合3
              X.excludeThreshold > 0 AND line.confidence < X.excludeThreshold
END FUNCTION

FUNCTION missingVisibleImageLink(X)
  RETURN X.ocrTextBlockEmitted
         AND NOT containsLine(X.markdown, "![page " + X.page + "](" + X.pageImagePath + ")")
END FUNCTION

FUNCTION hasRemovableSpace(text)
  RETURN EXISTS whitespace run w IN text (not a line break) :
           isJapanese(charBefore(w)) AND (isJapanese(charAfter(w)) OR isAsciiAlnum(charAfter(w)))
        OR isAsciiAlnum(charBefore(w)) AND isJapanese(charAfter(w))
END FUNCTION
```

```pascal
// Property: Fix Checking
FOR ALL X WHERE isBugCondition(X) DO
  result ← convert'(X)
  ASSERT imageLinkCount(result, X.pageImagePath) = 1
         AND imageLinkLine(result) is immediately before the "ocr-text" comment of page X.page
         AND ocrCommentMetadata(result) = ocrCommentMetadata(convert(X))
         AND FOR ALL line IN X.lines :
               ocrLineText(result, line) = removeJapaneseSpaces(line.text)
               AND ocrLineConfidence(result, line) = line.confidence
         AND FOR ALL line IN X.lines WHERE X.excludeThreshold > 0 AND line.confidence < X.excludeThreshold :
               line.text NOT IN bodyAndComments(result)
               AND reportRecords(result) contains (line.text, line.confidence)
         AND FOR EACH maximal run R of consecutive excluded lines :
               R is replaced by one ocr-excluded comment {page, lines = |R|, reason, threshold}
               followed by the visible omission note
         AND FOR ALL line IN X.lines WHERE line.confidence >= X.excludeThreshold :
               line is kept in the original order, with the low-confidence marker iff line.confidence < X.threshold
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

1.1 WHEN a Scanned_Page is converted with OCR (RapidOCR or Tesseract) and an OCR_Text block is output THEN the system saves the page image to `assets/<文書名>/pNNN-scan.png` but references it only inside the `<!-- ocr-text: {...} -->` HTML comment, so no image is visible in a Markdown preview and the figures of the page are visually lost

1.2 WHEN OCR_Text is output in chunk output THEN the system carries only the HTML comment reference to the page image into the chunks, so no image is visible in the chunk files either

1.3 WHEN the Tesseract engine returns several words for one line of Japanese text THEN the system joins the words with a single space, so spaces appear between Japanese characters (for example "な ぜ AI の 仕組 み を" and "セク ショ ン 2 : Al を 理解 する")

1.4 WHEN a Tesseract line contains a space between a Japanese character and an ASCII letter or digit (for example "AI の 仕組") THEN the system keeps the space, so the OCR_Text and the low-confidence comments (`ocr-low-confidence`) contain the same unwanted spaces

1.5 WHEN an OCR line has an OCR_Confidence far below the usable range (for example below 0.50) THEN the system outputs the line text in the body (and, if below 0.80, repeats the text in an `ocr-low-confidence` comment), so garbage text recognized from inside a diagram (for example "Se) | EE em SoD GREE Tc AE TT a |" or "RAEMS") is read by a text-only AI tool as fact

1.6 WHEN OCR lines are output THEN the system has no setting for a confidence level below which lines are left out of the body, and gives the reader of the Markdown no way to tell omitted content from missing content

### Expected Behavior (Correct)

2.1 WHEN OCR_Text is output for a Scanned_Page (RapidOCR or Tesseract) THEN the system SHALL output the visible Markdown image link `![page N](assets/<文書名>/pNNN-scan.png)` on the line immediately before the `<!-- ocr-text: ... -->` comment, and SHALL keep the content of the `ocr-text` comment (including `source_page_image`) unchanged

2.2 WHEN OCR_Text is output in chunk output THEN the system SHALL include the same visible image link in the chunk that contains the OCR_Text block, with the same relative path as in the non-chunked output

2.3 WHEN the whitespace run in an OCR line has a Japanese character (hiragana, katakana including `ー`, CJK ideographs, or full-width punctuation and symbols such as `、。「」（）：・`) on both sides THEN the system SHALL remove the whitespace run

2.4 WHEN the whitespace run in an OCR line has a Japanese character on one side and an ASCII letter or digit on the other side THEN the system SHALL remove the whitespace run (for example "AI の 仕組" becomes "AIの仕組")

2.5 WHEN the OCR text is normalized THEN the system SHALL apply the normalization to the text of every OCR line once, after recognition and before the confidence records, low-confidence markers, and the `ocr-low-confidence` comments are built, for every OCR engine, so that the comment text matches the body text, and SHALL NOT change any confidence value

2.6 WHEN the OCR_Confidence of an OCR line is below `OCR_EXCLUDE_THRESHOLD` (default 0.50) THEN the system SHALL remove the line from the body, and SHALL NOT output its text in the body, in an `ocr-low-confidence` comment, or in any other place of the Markdown

2.7 WHEN consecutive OCR lines are excluded THEN the system SHALL replace them with exactly one HTML comment `<!-- ocr-excluded: {"page": N, "lines": K, "reason": "low_confidence", "threshold": T} -->` (K is the number of lines in the run, T is the threshold in use) immediately followed by the visible Japanese note `(図内の文字は判読できないため省略しました。ページ画像を参照してください)`, at the position of the excluded lines, between the `ocr-text` comment and the `ocr-text-end` comment

2.8 WHEN OCR lines are excluded THEN the system SHALL still record every excluded line and its confidence in the conversion report (marked as excluded), and SHALL record one warning per page that states the number of excluded lines

2.9 WHEN the exclusion is applied THEN the system SHALL apply it after the whitespace normalization of 2.5, SHALL decide it only by the OCR_Confidence value compared with the threshold, and SHALL NOT change any confidence value

2.10 WHEN all lines of a page are excluded THEN the system SHALL still output the visible page image link of 2.1 and the `ocr-text` metadata comment, followed by the `ocr-excluded` comment and the omission note

2.11 WHEN `OCR_EXCLUDE_THRESHOLD` is configured THEN the system SHALL accept it as the setting `ocr_exclude_threshold` in the configuration file and as the CLI option `--ocr-exclude-threshold`, SHALL use 0.50 as the default, SHALL prefer the CLI option over the configuration file over the default, and SHALL reject a value that is not a number from 0 to 1 inclusive with the same kind of error as for `fidelity_confidence_threshold`

2.12 WHEN the README is read THEN the system documentation SHALL explain how to make AI tools read the converted Markdown safely, with a copy-paste template (Japanese) for `CLAUDE.md` (Claude Code) and `.github/copilot-instructions.md` (GitHub Copilot) that the user puts in their own project repository; the template SHALL state that a Markdown with `ocr_used: true` comes from OCR and may contain typos, that diagrams and graphs must be checked in the page image `![page N](assets/...)`, that places marked `ocr-excluded` omit unreadable text and must be checked in the page image without guessing, and that diagram contents must not be guessed when the image cannot be opened; the README SHALL also note that Claude Code can open image files by path while Copilot in VS Code generally needs images attached to the chat, so the Markdown text itself must not mislead

### Unchanged Behavior (Regression Prevention)

3.1 WHEN OCR is not available (the engine is not installed or the model is missing), OCR fails for a page, or the page is converted with `--no-ocr` THEN the system SHALL CONTINUE TO emit the existing output (`![page N-001](assets/<文書名>/pNNN-scan.png)` with figure-id `pNNN-scan` for the fallback page image, and the existing warnings) without a second image link

3.2 WHEN the page image is output with the OCR_Text THEN the system SHALL CONTINUE TO output exactly one image link per OCR page, and SHALL CONTINUE TO save the page image once at `assets/<文書名>/pNNN-scan.png`

3.3 WHEN a PDF page has a text layer THEN the system SHALL CONTINUE TO output its text, tables, and figures exactly as before, with no OCR image link and no whitespace normalization

3.4 WHEN a Word or Excel file is converted THEN the system SHALL CONTINUE TO produce the same output as before

3.5 WHEN an OCR line has a space only between two ASCII tokens (for example "Operation Only" or "Optimization & Troubleshooting") THEN the system SHALL CONTINUE TO keep the space

3.6 WHEN an OCR line contains no space, or only spaces that the rules in 2.3 and 2.4 do not cover (for example an ASCII symbol next to a Japanese character) THEN the system SHALL CONTINUE TO output the line unchanged

3.7 WHEN the OCR_Text has several lines THEN the system SHALL CONTINUE TO keep each line separate and in the same order, and SHALL NOT join lines

3.8 WHEN the OCR_Confidence of a line is at least `OCR_EXCLUDE_THRESHOLD` and below the existing threshold (`fidelity_confidence_threshold`, default 0.80) THEN the system SHALL CONTINUE TO mark it with an `ocr-low-confidence` comment and a warning, with the same confidence value and the same threshold decision as before; only the text of the line and the excerpt in the comment are normalized. The warning count of this existing warning counts only the lines that are kept in the body

3.9 WHEN OCR_Text is output THEN the system SHALL CONTINUE TO record the OCR language, the OCR_Confidence, the fidelity disclaimer, `ocr_used`, and the exclusion of the OCR page from the Fidelity_Check as before

3.10 WHEN a document is output with Front_Matter THEN the system SHALL CONTINUE TO output the Front_Matter as before

3.11 WHEN the same input is converted twice THEN the system SHALL CONTINUE TO produce output that is identical except for the conversion date and time

3.12 WHEN `OCR_EXCLUDE_THRESHOLD` is 0 THEN the system SHALL CONTINUE TO keep every OCR line in the body, with no `ocr-excluded` comment, no omission note, and no exclusion warning, so that the output equals the output with fixes 1 and 2 only

3.13 WHEN every OCR line of a page has an OCR_Confidence of at least `OCR_EXCLUDE_THRESHOLD` THEN the system SHALL CONTINUE TO output the page identically to the output with fixes 1 and 2 only (no `ocr-excluded` comment, no omission note, no exclusion warning)

3.14 WHEN an OCR line has an OCR_Confidence of at least 0.80 THEN the system SHALL CONTINUE TO output it unchanged (apart from fix 2), in the original line order, without a marker

3.15 WHEN `fidelity_confidence_threshold` or its CLI option `--fidelity-confidence-threshold` is used THEN the system SHALL CONTINUE TO accept and validate it as before, and the default `OCR_EXCLUDE_THRESHOLD` of 0.50 SHALL NOT change the meaning of that threshold

3.16 WHEN a PDF page has a text layer, or a Word or Excel file is converted THEN the system SHALL CONTINUE TO produce the same output as before, with no exclusion
