# Bugfix Requirements Document

## Introduction

PDF の変換で、1つの写真が複数の画像ファイルとして重複して出力される。背景として敷かれた巨大な画像や、写真の下敷き(枠)になっている画像も、独立した図として抽出されるためである。抽出される画像は、画像そのもののピクセルではなく、ページ上の同じ範囲を描画し直したものである。そのため、その範囲に重なる本文や他の画像も一緒に写り込む。

再現例として、`C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\セクション1\01_01_コースへようこそ.pdf` の2ページ目(1280x800 pt、講師紹介スライド)を変換すると、出力 `C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\out\セクション1\01_01_コースへようこそ.md` に講師の写真が3回出力される。pdfplumber で調べると、このページにはページ全面の白い矩形(ベクター描画)が1つと、ラスター画像が3つある。座標は x0..x1 / top..bottom(pt、左上原点)で示す。

- 画像A: x -1880.1..3239.9、y -1135.4..1708.4。ページよりはるかに大きい背景画像。出力 `p002-001.png`(3556x2223)は、タイトル・写真・箇条書きを含むスライドのほぼ全体の描画になっている
- 画像B: x -37.6..556.0、y 252.6..648.4。写真の枠(下敷き)で、左端がページの外に少しはみ出している。出力 `p002-003.png`(1544x1099)には、写真に加えて箇条書きの点と、右隣の本文「SA」の一部が写っている
- 画像C: x 41.2..453.9、y 246.6..657.4。写真そのもの。出力 `p002-002.png`(1146x1140)は正しい

画像Bは画像Cの面積の約96%を覆い、画像Cの面積は画像Bの約72%である。

本修正では、画像の位置と大きさ(幾何)だけを根拠に、背景画像と下敷き画像を図の候補から除外する。本文の量は判定に使わない。図の中に文字が含まれる場合(図表、スクリーンショットなど)も、その図は残す必要があるためである。除外した画像ごとに、変換レポートへ警告を1件記録する。

次の点は本修正の範囲に含めない。

- 残した画像に重なる本文や他の画像が、描画結果に写り込むこと。残す画像の切り出し方法(ページ範囲の描画)は変えない。理由は設計書に記す
- ベクター図形の検出、スキャンページ(OCR)の扱い
- Word(.docx)と Excel(.xlsx)の画像の扱い
- CLI オプションや設定ファイル項目の追加

バグ条件と性質(擬似コード)は次のとおり。F は修正前、F' は修正後の変換処理を指す。`clip(b, page)` はページ範囲に切り詰めた矩形、`area` は面積、`z(i)` は描画順(小さいほど下)を表す。

```pascal
FUNCTION isBugCondition(X)
  INPUT: X of type PdfPage (text layer present)
  OUTPUT: boolean

  RETURN EXISTS i IN rasterImages(X) :
           isBackground(i, X) OR isUnderlay(i, X)
END FUNCTION

FUNCTION isBackground(i, X)
  RETURN area(i.bbox ∩ X.pageBox) / area(i.bbox) < MIN_ON_PAGE_RATIO                     // 0.50
         OR ( area(clip(i.bbox, X.pageBox)) / area(X.pageBox) >= BACKGROUND_PAGE_COVERAGE  // 0.90
              AND hasOtherContent(i, X) )
END FUNCTION

FUNCTION isUnderlay(x, X)
  RETURN EXISTS y IN rasterImages(X) :
           y != x
           AND area(x.bbox ∩ y.bbox) / area(y.bbox) >= CONTAINMENT_RATIO                  // 0.90
           AND area(y.bbox) / area(x.bbox) >= MIN_INNER_AREA_RATIO                        // 0.50
           AND z(x) < z(y)
END FUNCTION
```

```pascal
// Property: Fix Checking
FOR ALL X WHERE isBugCondition(X) DO
  result ← convert'(X)
  ASSERT FOR ALL i IN rasterImages(X) WHERE isBackground(i, X) OR isUnderlay(i, X) :
           i is not in figures(result)
           AND warnings(result) contains exactly one warning for i (image and rule named)
     AND FOR ALL i IN rasterImages(X) WHERE NOT (isBackground(i, X) OR isUnderlay(i, X)) :
           i is in figures(result) with the same figure ID as in F(X)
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

1.1 WHEN a raster image's bounding box, clipped to the page, covers 90% or more of the page area and the page has other content on top of it (other images or vector figures) THEN the system emits the image as a figure; the figure is a rendering of the whole page region, so it contains the text and the other images of the page

1.2 WHEN less than 50% of a raster image's own area lies on the page (for example, a background image far larger than the page) THEN the system emits the image as a figure; the figure is a rendering of the visible part of the page, so it contains text and other images

1.3 WHEN a raster image X (underlay or frame) covers 90% or more of another raster image Y's area, Y's area is 50% or more of X's area, and X is drawn before (underneath) Y THEN the system emits both X and Y as figures, so the same photo is output twice, and X also contains the text and the shapes that lie beside Y

1.4 WHEN the system emits a figure for a background or underlay image THEN it does not record any warning, so the conversion report does not show that an extra image was output

### Expected Behavior (Correct)

2.1 WHEN a raster image's bounding box, clipped to the page, covers 90% or more of the page area (`BACKGROUND_PAGE_COVERAGE = 0.90`) and the page has other content on top of it THEN the system SHALL exclude the image from the figures

2.2 WHEN less than 50% of a raster image's own area lies on the page (`MIN_ON_PAGE_RATIO = 0.50`) THEN the system SHALL exclude the image from the figures

2.3 WHEN a raster image X covers 90% or more of another raster image Y's area (`CONTAINMENT_RATIO = 0.90`), Y's area is 50% or more of X's area (`MIN_INNER_AREA_RATIO = 0.50`), and X is drawn before Y THEN the system SHALL exclude X and keep Y

2.4 WHEN the system excludes a raster image by rule 2.1, 2.2, or 2.3 THEN the system SHALL add exactly one warning to the conversion report for that image; the warning SHALL name the image (page number and figure ID) and the rule that excluded it

2.5 WHEN the exclusion rules are applied THEN the system SHALL decide only from the image geometry and drawing order, and SHALL NOT use the amount of text on the page or the text inside the image as a criterion

2.6 WHEN the sample page (`01_01_コースへようこそ.pdf`, page 2) is converted THEN the system SHALL exclude images A and B, SHALL keep image C as `p002-002.png`, and SHALL output the instructor photo once

### Unchanged Behavior (Regression Prevention)

3.1 WHEN a large diagram image contains a small logo or icon image (the inner image's area is less than 50% of the outer image's area) THEN the system SHALL CONTINUE TO keep both images

3.2 WHEN a page has two or more raster images that do not overlap enough to satisfy the exclusion rules (for example, side by side) THEN the system SHALL CONTINUE TO keep all of them with the same figure IDs and rendered data

3.3 WHEN a page consists of one raster image that fills the page and has no other image or vector figure on the page THEN the system SHALL CONTINUE TO keep it as a figure

3.4 WHEN a raster image extends outside the page by a small amount (50% or more of its area is on the page and it covers less than 90% of the page area) THEN the system SHALL CONTINUE TO keep it, clipped to the page, as before

3.5 WHEN a raster image is kept THEN the system SHALL CONTINUE TO keep its figure ID (`p<page>-<order>`), and the system SHALL NOT renumber the remaining figures of the page because another image was excluded

3.6 WHEN a page contains vector figures THEN the system SHALL CONTINUE TO detect them with the same rules, including the rule that drawings inside a raster image's box are not treated as vector figures

3.7 WHEN a page has no text layer (Scanned_Page) THEN the system SHALL CONTINUE TO hand it to OCR (or emit the placeholder and warning, and the `p00N-scan.png` rendering) exactly as before

3.8 WHEN a figure is kept THEN the system SHALL CONTINUE TO extract it by rendering the page region clipped to the image box and the page, with the same `assets/<stem>/` layout and the same figure encoding and de-duplication

3.9 WHEN a PDF page has bullet markers, headings, tables, or ordinary paragraphs THEN the system SHALL CONTINUE TO emit them as before, including the bullet list fix of `pdf-bullet-alignment-fix`

3.10 WHEN a Word or Excel file is converted THEN the system SHALL CONTINUE TO produce the same output as before

3.11 WHEN the same input is converted twice THEN the system SHALL CONTINUE TO produce output that is identical except for the conversion date and time
