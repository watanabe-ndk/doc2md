# Requirements Document

## Introduction

本機能は、Excel(.xlsx)、Word(.docx)、PDF(.pdf)形式の設計書を、AIの参照資料およびドキュメント管理に適したMarkdown形式へ変換する、Pythonパッケージ兼CLIツールである。設計書には図(画像、フロー図、画面イメージ等)が多く含まれるため、図を画像として切り出して assets/ に保存し、Markdownから参照する。すべての処理はローカルで完結し、クラウドLLMおよびクラウドOCRは使用しない。スキャンPDFにはローカルOCRを適用し、図の説明文生成にはローカル視覚モデルをオプション(既定オフ)として提供する。方眼紙Excelや結合セルなど崩れやすい形式にも配慮する。

## Glossary

- **Converter**: 入力ファイルをMarkdownへ変換するツール全体(Pythonパッケージおよびその実装)
- **CLI**: Converterをコマンドラインから呼び出すインターフェース
- **Source_Document**: 変換対象のExcel、Word、PDFファイル
- **Output_Directory**: 変換結果を出力するディレクトリ
- **Document_Output**: 1つのSource_Documentから生成されるMarkdownファイルと assets/ ディレクトリの組
- **Assets_Directory**: Document_Output内の、切り出した画像を保存する assets/ ディレクトリ
- **Front_Matter**: Markdownファイル先頭のYAML形式メタデータブロック
- **Figure**: Source_Document内の画像、フロー図、画面イメージ、描画オブジェクトなどの図
- **Figure_Extractor**: FigureをSource_Documentから画像として切り出すコンポーネント
- **Figure_Context**: Figureの周辺テキストおよびキャプション
- **OCR_Engine**: ローカルで動作する文字認識エンジン(Tesseract、PaddleOCR等)
- **Scanned_Page**: 抽出可能なテキストレイヤを持たない、画像のみで構成されるPDFページ
- **Vision_Describer**: ローカル視覚モデル(Ollama + Qwen2.5-VL等)でFigureの説明文を生成するコンポーネント
- **Grid_Sheet**: 方眼紙形式(細い等幅セルを用いたレイアウト)のExcelシート
- **Merged_Cell**: 複数セルを結合したExcelのセル範囲
- **Chunker**: MarkdownをAIコンテキストに入れやすいサイズに分割するコンポーネント
- **Chunk**: Chunkerが生成する分割後のMarkdownファイル
- **Conversion_Report**: 変換結果(成功、警告、失敗)を記録したレポート
- **Config**: CLI引数または設定ファイルで指定される変換設定
- **Setup_Command**: 利用者が明示的に実行する、OCRモデルなどの変換に必要なデータを1回限りで取得するCLIサブコマンド(例: `doc2md setup-ocr`)
- **Doctor_Command**: 変換に必要な環境が揃っているかを診断し、不足している項目と導入コマンドを日本語で表示するCLIサブコマンド(例: `doc2md doctor`)
- **Fidelity_Check**: 元文書から変換処理とは独立に抽出したテキストと、出力Markdownから Converter が付与した記法を除いて復元したテキストを比較し、欠落、余剰、差異を検出する検証機能
- **Strict_Mode**: `--strict` オプションで有効化される、Fidelity_Check で差異が検出された場合にSource_Documentの変換を失敗として扱う動作モード
- **Converter_Notation**: Converter が出力に付与する記法(Markdownの見出しの `#`、表の罫線、リストマーカー、画像参照、可逆エスケープ(`\|`、`<br>`等)、Front_Matter、ページ区切り、プレースホルダ、メタデータブロック)。原文の文字には含まれない
- **Reversible_Escape**: Markdownの構文衝突を避けるために付与するエスケープで、復元操作により元の文字列へ完全に戻せるもの
- **Placeholder**: 原文のテキストまたはFigureを出力できない位置に、出力できなかった旨を示す目印として出力する Converter_Notation。ただし、Figureの切り出しに失敗した場合は対象外であり、Markdownには何も出力せずConversion_Reportにだけ記録する(要件8.11)。Scanned_Pageなどの用途は変わらない
- **OCR_Text**: OCR_Engineの認識により得られたテキスト。原文のテキストレイヤに由来するテキストと区別して扱う
- **OCR_Confidence**: OCR_Engineが文字または行ごとに返す認識の信頼度(0以上1以下の実数)
- **uv**: Python本体およびPythonパッケージを導入できるパッケージ管理ツール

## Requirements

### Requirement 1: ローカル完結とインストール

**User Story:** As a 開発者, I want セットアップするだけで誰でも使えるローカル完結のツール, so that 機密性の高い設計書を外部送信せずに変換できる。

#### Acceptance Criteria

1. THE Converter SHALL Python 3.10以上に対応し、pip または uv のいずれかのコマンドで、インターネット接続のある環境から追加の手動ビルド手順なしにインストール可能なPythonパッケージとして提供される
2. WHEN インストールが正常終了した場合、THE Converter SHALL 新しいシェルセッションで `--help` を付けて実行したときに、終了コード0で使用方法を標準出力に表示する `CLI` のコマンドを提供する
3. THE Converter SHALL 入力ファイルの読み込み、解析、変換、出力ファイルの書き込みのすべてをローカルマシン上で実行する
4. WHILE 変換処理が実行されている間、THE Converter SHALL ループバックアドレス(localhost、127.0.0.1、::1)以外の宛先へのネットワーク接続を開始しない
5. WHERE Vision_Describer が有効化された場合、THE Converter SHALL 接続先がループバックアドレス(localhost、127.0.0.1、::1)のエンドポイントである場合にのみ視覚モデルへ接続する
6. IF Vision_Describer が有効化され、かつ設定された視覚モデルのエンドポイントがループバックアドレス以外である場合、THEN THE Converter SHALL そのエンドポイントへの接続を行わず、接続先がローカルホストではないことを示すエラーメッセージを標準エラー出力に出力し、Vision_Describer なしで変換を継続する(要件10.8と同一の挙動)
7. THE Converter SHALL Windows、macOS、Linuxの各OS上で、同一の入力ファイルに対して同一の変換結果(変換日時などFront_Matterの実行ごとに変化する値を除く)を出力する
8. THE Converter SHALL 必須依存のみのインストールで、OCRおよび視覚モデル用のライブラリを含まない状態で基本の変換機能(Word変換、Excel変換、テキストレイヤ付きPDF変換、図の切り出し)を動作させ、OCRおよび視覚モデル用の依存はそれぞれ独立したオプション依存として提供する
9. IF OCRまたは視覚モデルの機能が要求され、かつ対応するオプション依存がインストールされていない場合、THEN THE Converter SHALL 変換を開始せずに、非ゼロの終了コードと、不足しているオプション依存の名称および次に実行すべき導入コマンド1つを示す日本語のエラーメッセージを標準エラー出力に出力する
10. THE Converter SHALL uv を用いた1コマンド(`uv tool install doc2md` または `uvx doc2md` による直接実行)で導入および実行できる推奨の導入方法を提供する
11. WHEN uv で導入する場合、THE Converter SHALL 利用者がPythonを事前にインストールしていなくても、uv が取得したPython 3.10以上の環境で動作する
12. THE Converter SHALL 基本の変換機能の動作に、Pythonパッケージ以外のOSレベルのソフトウェア(Tesseract、Poppler、Java、Ghostscriptなど)の導入を要求しない
13. WHERE OCR機能を有効化する場合、THE Converter SHALL `pip install "doc2md[ocr]"` または同等のuvコマンドによるオプション依存の導入のみで、OSレベルのバイナリを導入せずに使用できる、ONNX Runtimeベースの RapidOCR を既定のOCR_Engineとして提供する
14. WHERE 利用者がTesseractをOCR_Engineとして選択した場合、THE Converter SHALL Tesseractを任意の代替OCR_Engineとして使用する
15. IF 既定のOCR_Engineが変換処理中にOCRモデルを必要とし、かつOCRモデルが取得されていない場合、THEN THE Converter SHALL 外部へ接続せずに、`doc2md setup-ocr` の実行を案内する日本語の警告を表示する
16. WHEN 利用者がSetup_Commandを実行した場合、THE Setup_Command SHALL OCRモデルを取得して保存し、完了または失敗を日本語で表示する
17. WHERE OCRモデルがパッケージに同梱されている場合、THE Converter SHALL Setup_Commandの実行なしでOCRを実行する
18. THE Converter SHALL OCRモデルのネットワークからの取得を、Setup_Commandの実行時に限定し、変換処理中には行わない
19. WHEN 利用者がDoctor_Commandを実行した場合、THE Doctor_Command SHALL Pythonのバージョン、OCRのオプション依存とOCRモデルの有無、視覚モデルのエンドポイントへの接続可否を確認し、各項目の状態(利用可能または不足)を日本語で標準出力に表示する
20. IF Doctor_Commandが不足している項目を検出した場合、THEN THE Doctor_Command SHALL 不足している項目ごとに導入コマンドを日本語で表示し、非ゼロの終了コードで終了する
21. WHEN Doctor_Commandが不足している項目を検出しない場合、THE Doctor_Command SHALL 終了コード0で終了する
22. WHERE 視覚モデルのDoctor_Commandによる確認が要求された場合、THE Doctor_Command SHALL Ollamaなどのローカル視覚モデル実行環境が未導入のときに、導入手順と、視覚モデルが任意機能であり既定で無効である旨を日本語で表示する

### Requirement 2: CLIによる変換実行

**User Story:** As a 利用者, I want コマンド1つでファイルやフォルダを変換したい, so that 多数の設計書を効率的に処理できる。

#### Acceptance Criteria

1. WHEN 拡張子が .xlsx、.docx、.pdf のいずれかである単一のSource_Documentのパスが指定された場合、THE CLI SHALL そのSource_Documentを変換してDocument_Outputを生成し、成功件数を1として計上する
2. WHEN ディレクトリのパスが指定された場合、THE CLI SHALL そのディレクトリ直下にある拡張子が .xlsx、.docx、.pdf のいずれかであるSource_Documentをすべて変換する(サブディレクトリは対象外とする)
3. WHERE 再帰オプションが指定された場合、THE CLI SHALL 指定ディレクトリ配下の全階層のサブディレクトリにある拡張子が .xlsx、.docx、.pdf のいずれかであるSource_Documentも変換対象に含める
4. WHERE Output_Directory が指定された場合、THE CLI SHALL Document_Output を指定されたOutput_Directory配下に出力する
5. WHEN Output_Directory が指定されない場合、THE CLI SHALL カレントディレクトリ直下の `output` ディレクトリにDocument_Outputを出力する
6. IF 指定された出力先ディレクトリが存在しない場合、THEN THE CLI SHALL そのディレクトリを作成して出力を継続する
7. IF 出力先ディレクトリを作成できない、または書き込めない場合、THEN THE CLI SHALL 原因を示すエラーメッセージを標準エラー出力に表示し、変換を開始せずに非ゼロの終了コードで終了する
8. IF 指定されたパスが存在しない場合、THEN THE CLI SHALL 指定されたパスを含むエラーメッセージを標準エラー出力に表示し、Document_Outputを1件も生成せずに非ゼロの終了コードで終了する
9. IF ディレクトリ走査中に拡張子が .xlsx、.docx、.pdf のいずれでもないファイルが見つかった場合、THEN THE CLI SHALL そのファイルをスキップし、ファイルパスを含む警告をConversion_Reportに記録し、警告件数に1を加算する
10. IF 単一のSource_Documentとして指定されたファイルの拡張子が .xlsx、.docx、.pdf のいずれでもない場合、THEN THE CLI SHALL そのファイルをスキップし、ファイルパスを含む警告をConversion_Reportに記録し、警告件数に1を加算する
11. IF 1つのSource_Documentの変換が失敗した場合、THEN THE CLI SHALL そのSource_Documentのパスと失敗理由をConversion_Reportに記録し、失敗したSource_Documentの不完全なDocument_Outputを残さず、残りのSource_Documentの変換を継続する
12. WHEN すべての変換処理が完了した場合、THE CLI SHALL 成功件数、警告件数、失敗件数を標準出力に表示する
13. WHEN すべての変換処理が完了し、失敗件数が0件である場合、THE CLI SHALL 終了コード0で終了する
14. IF 1件以上の変換が失敗した場合、THEN THE CLI SHALL すべての変換処理の完了後に非ゼロの終了コードで終了する
15. THE CLI SHALL 同一Source_Documentを同一Configで再変換した場合に、変換日時(Front_Matter)を除き、バイト単位で同一内容のDocument_Outputを生成する

### Requirement 3: Word文書の変換

**User Story:** As a 利用者, I want Word設計書の構造を保ったままMarkdownに変換したい, so that 見出しや表の構成をAIが理解できる。

#### Acceptance Criteria

1. WHEN .docx のSource_Documentが指定された場合、THE Converter SHALL Wordの見出しレベル1〜6をそれぞれMarkdownの見出し(`#`〜`######`)へ1対1で変換する
2. WHEN .docx のSource_Documentに見出しレベル7以上が含まれる場合、THE Converter SHALL そのレベルを`######`として出力し、見出しテキストの文字を変更せず、元の見出しレベルをメタデータ(HTMLコメント形式)に記録する
3. WHEN .docx のSource_Documentが指定された場合、THE Converter SHALL 段落、箇条書き、番号付きリスト、太字、斜体をそれぞれ対応するMarkdown記法へ変換する
4. WHEN .docx のSource_Documentにネストされたリストが含まれる場合、THE Converter SHALL ネストの深さを最大9階層までインデントで表現して出力する
5. WHEN .docx のSource_Documentに表が含まれる場合、THE Converter SHALL Wordの表の各セルの値を元の行と列の位置どおりにMarkdownの表へ変換する
6. WHEN Wordの表に結合セルが含まれる場合、THE Converter SHALL 結合範囲の値を結合範囲内のすべてのセルに保持し、Markdownの表またはHTMLの表として情報を欠落させずに出力する。ここで、結合範囲(`rowspan` または `colspan` が2以上)を1つでも含む表は、結合範囲の左上セルに `rowspan`/`colspan` を持つHTMLの表(`<table>`)として出力する
7. THE Converter SHALL 見出し、段落、リスト、表、キャプション、脚注を、Word文書内の出現順序と同じ順序でMarkdown上に出力する
8. WHEN .docx のSource_Documentにハイパーリンクが含まれる場合、THE Converter SHALL リンク表示テキストとリンク先URLを`[表示テキスト](URL)`形式のMarkdownリンクへ変換する
9. WHEN .docx のSource_Documentに脚注または図表キャプションが含まれる場合、THE Converter SHALL そのテキストを欠落させずにMarkdownへ出力し、脚注は参照位置と対応づけられる形式で出力する。ただし、図のキャプションとして採用した段落(要件9.1)は、画像参照の直後に1回だけ出力し、元の段落として重複して出力しない
10. IF .docx のSource_Documentが破損している、またはパスワードで保護されているために読み取れない場合、THEN THE Converter SHALL 変換を中止し、読み取れない理由を示すエラーを呼び出し元へ通知し、部分的なMarkdownファイルを出力しない

### Requirement 4: Excel文書の変換

**User Story:** As a 利用者, I want Excel設計書をシート単位でMarkdownに変換したい, so that 表形式の仕様をAIが参照できる。

#### Acceptance Criteria

1. WHEN .xlsx のSource_Documentが指定された場合、THE Converter SHALL 各シートを、シート名を見出し(レベル2)とするMarkdownセクションとして、ブック内のシート順に出力する
2. WHILE 非表示シートを含めるオプションが指定されていない場合、THE Converter SHALL 非表示状態(通常の非表示および very hidden)のシートを変換対象から除外し、除外したシート名をConversion_Reportに記録する
3. WHERE 非表示シートを含めるオプションが指定された場合、THE Converter SHALL 非表示状態のシートも変換対象に含め、ブック内のシート順に出力する
4. WHEN 数式セルを変換する場合、THE Converter SHALL 数式文字列ではなく、.xlsx ファイルに保存されている計算結果の値を出力する
5. IF 数式セルに計算結果の値が保存されていない場合、THEN THE Converter SHALL そのセルを空文字として出力し、当該セルのシート名とセル位置を示す警告を出力する
6. WHEN 日付、数値、文字列のセルを変換する場合、THE Converter SHALL Excelのセルに設定された表示形式(書式)を適用した、画面表示と同一の文字列で出力する
7. WHEN シート内に全セルが空の行または列が存在する場合、THE Converter SHALL その行または列をMarkdownの表から除外する
8. WHEN セルの値に改行が含まれる場合、THE Converter SHALL 各改行を `<br>` に置換し、1つの表行を1行のMarkdownテキストとして出力する
9. WHEN セルの値にパイプ文字(`|`)が含まれる場合、THE Converter SHALL そのパイプ文字を `\|` にエスケープして出力する
10. WHEN セルにコメントまたはメモが設定されている場合、THE Converter SHALL その内容を、該当シートのセクション末尾に、セル位置と対応付けた一覧として出力する
11. WHEN 1つのシート内に、1行以上の完全な空行または1列以上の完全な空列で区切られた複数のデータ領域が存在する場合、THE Converter SHALL 各領域を別々のMarkdownの表として、シート内の上から下、同じ高さなら左から右の順に出力する
12. IF 変換対象のシートにデータを持つセルが1つも存在しない場合、THEN THE Converter SHALL そのシートの見出しのみを出力し、表は出力しない

### Requirement 5: 結合セルと方眼紙Excelへの対応

**User Story:** As a 利用者, I want 方眼紙Excelや結合セルを含むシートでも内容が崩れずに変換されたい, so that 日本の設計書特有の形式でも利用できる。

#### Acceptance Criteria

1. WHEN シートにMerged_Cellが含まれる場合、THE Converter SHALL 各結合範囲の左上セルの値を、値の文字を1文字も欠落させず、結合範囲ごとに1回のみ出力する
2. IF Merged_Cellを含む表がMarkdownの表(結合なしの格子)で表現できない場合、THEN THE Converter SHALL 結合範囲の左上セルに対応するセルへ、結合範囲の列数を colspan、行数を rowspan として持つHTMLの表として出力する
3. WHEN シートがGrid_Sheetであると判定された場合、THE Converter SHALL 同一行内で幅が列幅の閾値以下の列によって分割された隣接する非空セルの値を、各セルの文字(先頭および末尾の空白を含む)を変更せずに、左から右の順に区切り文字なしで連結した1つの項目として出力する。ただし、Merged_Cellの範囲は1つの項目として扱い、隣接する別の項目(別のMerged_Cellまたは単独のセル)とは、隣接していても連結しない
4. WHEN シートの変換が開始される場合、THE Converter SHALL 列数が5列以上かつ全列の80%以上の列幅が2.5文字幅以下であるシートをGrid_Sheetと判定し、それ以外のシートを通常の表と判定する
5. WHEN シートがGrid_Sheetであると判定された場合、THE Converter SHALL シート名、Grid_Sheetと判定した旨、および判定に用いた列幅の閾値を含む1件のエントリをConversion_Reportに記録する
6. WHERE Grid_Sheetの判定を上書きするオプションが指定された場合、THE Converter SHALL 列幅に基づく判定結果にかかわらず、指定された扱い(方眼紙として扱う、または通常の表として扱う)でシートを変換し、上書きが適用された旨をConversion_Reportに記録する
7. WHEN Grid_Sheet上のセル結合により見出し、ラベル、値が横並びに配置されている場合、THE Converter SHALL 各ラベルと、同一行内でそのラベルの右隣に位置する値を、1つのラベルと値の組(「ラベル: 値」の形式)として出力する。ここで区切りの「: 」はConverter_Notationであり、ラベルと値の文字は変更しない。ラベルと値が別々の結合範囲である場合も、要件5.3に従い、隣接する別の項目として扱って組を構成する
8. IF シートの変換結果が表として構造化できない場合、THEN THE Converter SHALL 空でないセルの値を上から下、左から右の行順にテキストとして出力し、シート名と構造化できなかった旨を含む警告を1件以上Conversion_Reportに記録し、変換処理を継続する
9. WHEN 結合範囲の左上以外のセルが空である場合、THE Converter SHALL その結合範囲の値を重複して出力せず、結合範囲ごとに値の出現数を1回とする

### Requirement 6: PDF文書の変換

**User Story:** As a 利用者, I want PDF設計書をMarkdownに変換したい, so that テキスト、表、見出しをAIが参照できる。

#### Acceptance Criteria

1. WHEN テキストレイヤを持つ .pdf のSource_Documentが指定された場合、THE Converter SHALL 各ページ内のテキストを、ページ上部から下部、同一行内では左から右の読み順でMarkdownへ変換し、テキストレイヤ上の文字を欠落させない。ここで、同一の段落が視覚行として折り返されている場合(縦の間隔、フォントサイズ、左端、右端が段落内の折り返しの条件を満たし、箇条書き記号や番号で始まらない行)は、それらの行を同じ段落に連結し、段をまたぐ行は連結しない。連結の際は、行末と行頭がともに日本語の文字であれば空白を挿入せず、それ以外は半角空白1つで連結する
2. WHEN PDFにしおり(アウトライン)が含まれない場合、THE Converter SHALL 本文の最頻フォントサイズより大きいフォントサイズのテキスト行を、フォントサイズの大きい順に最大6段階のMarkdown見出し(`#` から `######`)へ変換する。このとき、THE Converter SHALL 見出しの行頭への `#` の付与のみを行い、見出しテキストの文字を変更しない
3. WHEN PDF内に罫線または列位置で区切られた行列構造の表が存在する場合、THE Converter SHALL その表を、ヘッダー行と区切り行を持つMarkdownの表へ変換し、元の表の行数および列数を保持する
4. IF 表のセルが結合されている場合、THEN THE Converter SHALL 結合されたセルの内容を結合範囲の先頭セルに出力し、結合範囲内のその他のセルを空にして行数および列数を保持する
5. WHEN PDFが複数段組のレイアウトを持つ場合、THE Converter SHALL 左の段から右の段の順に、各段を上から下へ読み、段ごとにテキストを連続して出力する
6. WHEN PDFを変換する場合、THE Converter SHALL 各ページの本文の先頭に、元のページ番号(1始まり)を示すページ区切りを1つ出力する
7. WHEN PDFにしおり(アウトライン)が含まれる場合、THE Converter SHALL しおりの階層の深さ(最大6段階)を、対応するMarkdown見出しのレベルとして使用し、しおりのタイトルと一致するテキストを見出しへ変換する
8. IF PDFがパスワードで保護されている場合、THEN THE Converter SHALL そのSource_Documentの変換を失敗として扱い、パスワード保護が理由である旨をConversion_Reportに記録し、そのSource_Documentに対するMarkdownを出力せず、他のSource_Documentの変換を継続する
9. WHERE ヘッダー・フッター除外オプションが指定された場合、WHEN 同一位置のテキストがPDFの全ページの80%以上で繰り返されており、かつページ数が3以上であるとき、THE Converter SHALL そのテキストをヘッダーまたはフッターとして本文から除外し、除外した文字列、ページ番号、位置をConversion_Reportに記録する
10. WHILE ヘッダー・フッター除外オプションが指定されていない間、THE Converter SHALL ヘッダーおよびフッターのテキストを本文から除外せずに出力する
11. IF PDFのいずれのページにもテキストレイヤが存在しない場合、THEN THE Converter SHALL すべてのページをScanned_Pageとして要件7に従って処理する

### Requirement 7: スキャンPDFのローカルOCR

**User Story:** As a 利用者, I want スキャンされたPDFもテキスト化したい, so that 紙由来の設計書もAIが参照できる。

#### Acceptance Criteria

1. WHEN PDFのページがScanned_Pageであると判定された場合、THE Converter SHALL ローカルのOCR_Engineを用いてそのページの文字を認識し、認識結果のテキストをそのページに対応するMarkdown出力に含める
2. THE Converter SHALL 変換対象の各ページについて、抽出可能な文字を1文字以上含むテキストレイヤの有無を、ページ単位で判定する
3. WHEN テキストレイヤを持つページとScanned_Pageが混在する場合、THE Converter SHALL テキストレイヤを持つページにはテキストレイヤからの抽出を適用し、Scanned_PageにはOCR_Engineによる認識を適用して、元のページ順で出力する
4. THE Converter SHALL 日本語および英語の文字認識をサポートする(日本語の認識精度は実機での検証対象とする)
5. WHERE OCR言語が指定された場合、THE Converter SHALL 指定された言語でOCR_Engineを実行する
6. IF 指定されたOCR言語がOCR_Engineで利用できない場合、THEN THE Converter SHALL OCRを実行せず、利用できない言語名を示すエラーを表示し、非ゼロの終了ステータスで終了する
7. WHERE OCRを無効化するオプションが指定された場合、THE Converter SHALL Scanned_Pageに対してOCRを実行せず、該当ページ番号を含む警告をConversion_Reportに記録する
8. IF OCR_Engineがインストールされていない状態でScanned_Pageが検出された場合、THEN THE Converter SHALL 必要なOCR_Engineの導入コマンド(`pip install "doc2md[ocr]"` など)を含む日本語の警告を表示し、Scanned_Pageを画像として assets/ に保存してMarkdownから参照し、変換処理を継続する
9. WHEN OCRが実行された場合、THE Converter SHALL OCRで得られたテキストであることと、OCRに使用した言語を、Front_Matterまたはページ区切りのメタデータに記録する(OCR_Textの扱いの詳細は要件16に従う)
10. IF 1ページのOCR処理が失敗した場合、THEN THE Converter SHALL そのページ番号と失敗を示す警告をConversion_Reportに記録し、そのページを画像として assets/ に保存してMarkdownから参照し、残りのページの処理を継続する

### Requirement 8: 図の切り出しと参照

**User Story:** As a 利用者, I want 図を画像として保存してMarkdownから参照したい, so that テキスト化できない図情報も失わずに保持できる。

#### Acceptance Criteria

1. WHEN Source_DocumentにFigureが含まれる場合、THE Figure_Extractor SHALL 各Figureを1つの画像ファイルとしてAssets_Directoryに保存する
2. WHEN Figureの画像ファイルがAssets_Directoryに保存された場合、THE Converter SHALL Markdown内のFigureの出現位置に、Markdownファイルからその画像ファイルへの相対パスによる画像参照を出力する
3. WHEN Word文書内に埋め込み画像またはグラフィックオブジェクトが含まれる場合、THE Figure_Extractor SHALL それぞれを切り出す
4. WHEN Excelシート内に埋め込み画像、図形、またはグラフが含まれる場合、THE Figure_Extractor SHALL それぞれを切り出す
5. WHEN PDF内に埋め込み画像、またはベクター描画で構成される図が含まれる場合、THE Figure_Extractor SHALL それぞれを切り出す。埋め込みのラスター画像は、そのページ上の領域(ページ境界との交差範囲)を描画して画像として取得し、Assets_Directoryに保存する。切り出しに失敗した図は、1つにつき1件の失敗として記録する
6. WHEN 複数の図形が1つの図として構成されている(グループ化されている、または同一のキャプションに属する)場合、THE Figure_Extractor SHALL それらを1つの画像として切り出す
7. THE Converter SHALL 切り出した画像のファイル名を、元ファイル内の位置(PDFおよびWordではページ番号と、そのページ内の出現順序、Excelではシート名と、そのシート内の出現順序)から生成し、同一のSource_Documentを同一設定で複数回変換した場合に同一のファイル名となるようにする
8. IF Figureにキャプションが存在する場合、THEN THE Converter SHALL 画像参照の代替テキストにそのキャプションを設定する
9. IF Figureにキャプションが存在しない場合、THEN THE Converter SHALL 画像参照の代替テキストに、ファイル名の生成に用いた位置情報に基づくFigureの識別子を設定する
10. WHEN 同一内容(バイト列が一致する画像データ)の画像が複数回出現する場合、THE Converter SHALL Assets_Directory内に保存するファイルを1つにし、すべての出現位置から同一ファイルを参照する
11. IF Figureの切り出しに失敗した場合、THEN THE Converter SHALL 失敗したFigureの位置情報と失敗理由を示す記述をConversion_Reportに記録し、Markdownには出力せず(Placeholderも失敗を示す行も出力しない)、採用済みのキャプションも Markdown に出力せず、Conversion_Report に記録し、残りのFigureと本文の変換を継続する
12. WHERE 画像形式が指定された場合、THE Converter SHALL 指定された形式(PNGまたはJPEG)ですべての切り出し画像を保存する
13. WHERE 画像形式が指定されていない場合、THE Converter SHALL PNG形式で切り出し画像を保存する
14. THE Converter SHALL 切り出した各画像の幅および高さをピクセル単位でConversion_Reportに記録する

### Requirement 9: 図の周辺テキストとキャプションの抽出

**User Story:** As a AI参照の利用者, I want 図の前後の説明文やキャプションも一緒に取得したい, so that 画像を直接読めないAIでも図の意味を推測できる。

#### Acceptance Criteria

1. WHEN Figureが出力される場合、THE Converter SHALL Figureの直下(Figureの下端から次の本文ブロックの間、または直上のブロックが「図」「Figure」「Fig.」で始まるテキストの場合はそのブロック)に位置するキャプションテキストを、画像参照の直後の行に出力する。キャプションとして採用した段落は、画像参照の直後に1回だけ出力し、元の段落として重複して出力しない
2. IF Figureに対応するキャプションが検出されない場合、THEN THE Converter SHALL キャプションの出力を省略し、Figureの画像参照と他の出力を維持して変換を継続する
3. WHEN Figureが出力される場合、THE Converter SHALL Figureの直前の段落1つと直後の段落1つ(各最大500文字、超過分は切り捨て)をFigure_Contextとして抽出する
4. IF Figureがページの先頭または末尾にあり直前または直後の段落が存在しない場合、THEN THE Converter SHALL 存在する側の段落のみをFigure_Contextとして抽出し、存在しない側は空として扱う
5. WHERE Figure_Contextを出力する設定が有効な場合、THE Converter SHALL Figure_Contextを当該Figureの画像参照と同じメタデータブロック内に、直前の段落と直後の段落を区別できる形式でMarkdownに出力する
6. WHEN Figureが図形(ベクターオブジェクト)内にテキストを含む場合(フロー図のラベル、画面イメージ内の文言等)、THE Converter SHALL 図形内のテキストを元の読み順(上から下、左から右)で抽出してMarkdownに出力する。Excelシートの図形(テキストを持つ図形)は、アンカー位置の範囲を示す位置コメントとともに出力し、図形同士を結ぶコネクタおよびブロック矢印は、「> [図形の関係: 始点 → 終点]」の1行として関係を出力する。ブロック矢印は、向きの両側に交差方向の重なりが50%以上の図形がちょうど1つある場合だけ関係を出力し、曖昧な矢印と片側しか解決できないコネクタは、関係行を出力せず警告に記録する(「不明」は出力しない。同じ関係は1回だけ出力する)(shape-text-and-connector-extraction 仕様の要件2.1〜2.10)
7. WHERE OCR_Engineが利用可能な場合、WHEN Figureがラスター画像でありテキストを含む、THE Converter SHALL OCRにより画像内のテキストを抽出して当該Figureに関連付けて出力する
8. IF OCR_Engineが利用不可、またはOCR処理が30秒以内に完了しない場合、THEN THE Converter SHALL 当該FigureのOCR結果の出力を省略し、警告をユーザーに通知して残りのFigureの処理を継続する
9. THE Converter SHALL 各Figureについて、図の識別子、元の位置情報(ページ番号と、ページ内の座標または順序)、Figure_ContextをMarkdown内のFigureごとのメタデータとして出力する

### Requirement 10: ローカル視覚モデルによる説明文生成(オプション)

**User Story:** As a 利用者, I want ローカルの視覚モデルで図の説明文を生成したい, so that 図の内容をテキストとしてAIに渡せる。

#### Acceptance Criteria

1. THE Converter SHALL Vision_Describer を既定で無効にする
2. WHERE Vision_Describer を有効にするオプションが指定された場合、THE Converter SHALL 各Figureに対してローカル視覚モデルを1回ずつ呼び出して説明文を生成する
3. WHERE Vision_Describer が有効な場合、THE Converter SHALL 生成された説明文を、元のキャプションおよびFigure_Contextとは別のブロックとして、説明文の直前に自動生成であることを示すラベルを付けてMarkdownに出力する
4. WHERE Vision_Describer が有効な場合、THE Converter SHALL 説明文が自動生成されたものであることを示すラベルを、説明文を出力するすべてのFigureについてMarkdown内に出力する
5. WHERE Vision_Describer が有効な場合、THE Converter SHALL 使用したモデル名をFront_Matterに記録する
6. WHERE Vision_Describer が有効な場合、THE Converter SHALL 接続先のエンドポイントおよびモデル名をConfigで指定可能にする
7. IF Vision_Describer のエンドポイントに接続できない場合、THEN THE Converter SHALL 接続失敗を示す警告を1回表示し、Conversion_Report に警告を記録し、説明文なしで変換を継続して、Figure以外の出力を変更しない
8. IF Vision_Describer のエンドポイントがローカルホスト(localhost、127.0.0.1、または::1)以外を指している場合、THEN THE Converter SHALL エンドポイントが許可されないことを示すエラーを表示し、そのエンドポイントへの接続を一切行わずに Vision_Describer の実行を拒否し、Vision_Describer なしで変換を継続する
9. WHERE Vision_Describer が有効な場合、THE Converter SHALL 1つのFigureあたりの呼び出しタイムアウト時間を1〜600秒の範囲の秒数でConfigで指定可能にし、未指定の場合は60秒とする
10. IF 1つのFigureの説明文生成がConfigで指定されたタイムアウト時間(秒)を超えた場合、THEN THE Converter SHALL そのFigureの説明文を省略し、そのFigureの識別子とタイムアウトを示す警告を Conversion_Report に記録して、次のFigureの処理を継続する
11. IF Configで指定されたタイムアウト時間が1〜600秒の範囲外または数値でない場合、THEN THE Converter SHALL 設定値が不正であることを示すエラーを表示し、Vision_Describer の実行を拒否して Vision_Describer なしで変換を継続する

### Requirement 11: 出力構造とFront Matter

**User Story:** As a ドキュメント管理者, I want 元ファイルごとに整理された出力とメタデータを得たい, so that 変換結果を管理し元資料へ遡れる。

#### Acceptance Criteria

1. WHEN Source_Documentの変換が成功した場合、THE Converter SHALL 1つのSource_Documentにつき、Markdownファイル1つとAssets_Directory 1つからなるDocument_Outputを1つ生成する
2. WHEN Document_Outputを生成する場合、THE Converter SHALL Markdownファイル名を「元ファイルのベース名(拡張子を除く)+ `.md`」とする
3. WHEN 異なるディレクトリに同名のSource_Documentが存在する場合、THE Converter SHALL 入力ディレクトリからの相対パス構造を出力先ディレクトリ配下に再現し、2つのDocument_Outputの出力パスが一致しないようにする
4. WHEN Markdownファイルを生成する場合、THE Converter SHALL ファイルの1行目から YAML形式のFront_Matterを出力し、Front_Matterを `---` の行で開始および終了する
5. WHEN Front_Matterを出力する場合、THE Converter SHALL 元ファイル名(拡張子を含む)、元ファイル形式、変換日時(UTCオフセット付きISO 8601形式)、変換ツールのバージョンを含める
6. WHEN Source_DocumentがExcelの場合、THE Converter SHALL 変換したシート名をワークブック内の並び順で列挙した一覧をFront_Matterに含める
7. WHEN Source_DocumentがPDFの場合、THE Converter SHALL 1以上の整数で総ページ数をFront_Matterに含める
8. WHEN Source_DocumentがWordまたはPDFで文書プロパティ(タイトル、作成者、更新日)を持つ場合、THE Converter SHALL 値が存在するプロパティのみをFront_Matterに含める
9. WHEN Markdown内にセクションを出力する場合、THE Converter SHALL 各セクションの先頭に、元のシート名(Excel)またはページ番号(PDF、1始まり)を示す位置情報を付与する
10. WHEN Markdownファイルを書き出す場合、THE Converter SHALL 文字コードをUTF-8(BOMなし)とする
11. WHEN Front_Matterを出力する場合、THE Converter SHALL YAML 1.2として構文エラーなく解析できる内容で出力する。ここで、シート名や文書プロパティに `:`、`#`、改行、引用符が含まれる場合は、解析後に元の文字列と一致するようにエスケープまたは引用する
12. FOR ALL 変換により生成されたMarkdownファイル, THE Converter SHALL Front_Matterを解析して再出力した結果が元のFront_Matterと等価になる(ラウンドトリップ)ように出力する
13. WHEN 出力先に同名のDocument_Outputが既に存在し、上書きオプションが指定されている場合、THE Converter SHALL 既存のMarkdownファイルとAssets_Directoryを新しい出力で置き換える
14. IF 出力先に同名のDocument_Outputが既に存在し、上書きオプションが指定されていない場合、THEN THE Converter SHALL 既存ファイルを変更せずにそのSource_Documentの変換をスキップし、スキップしたSource_Documentのパスと理由を示す警告を表示する
15. IF Document_Outputの書き込みが失敗した場合(権限不足、ディスク容量不足など)、THEN THE Converter SHALL 失敗したSource_Documentのパスと原因を示すエラーを表示し、不完全なDocument_Outputを残さず、他のSource_Documentの処理を継続する

### Requirement 12: AIコンテキスト向けの分割

**User Story:** As a AI参照の利用者, I want 大きな文書をAIが扱いやすいサイズに分割したい, so that コンテキスト長の制限内で必要な部分だけ参照できる。

#### Acceptance Criteria

1. WHERE 分割オプションが指定されている場合、THE Chunker SHALL Markdownを、指定された最大サイズ以下のChunkに分割する
2. WHERE 分割オプションが指定されている場合、THE Chunker SHALL 最大サイズを文字数またはトークン数のいずれか一方で指定可能にする。指定できる値は1以上の整数とする
3. IF 最大サイズが指定されていない、または1未満、整数以外、もしくは数値以外の値である場合、THEN THE Chunker SHALL 分割を行わず、最大サイズの指定が不正であることを示すエラーを呼び出し元に通知し、出力ファイルを1つも生成しない
4. WHERE 分割オプションが指定されている場合、THE Chunker SHALL 見出しの境界を優先して分割位置を決定し、見出しセクション全体が最大サイズ以下に収まる場合は、そのセクションの途中で分割しない
5. WHEN 1つの見出しセクションが最大サイズを超える場合、THE Chunker SHALL そのセクションを段落の境界で分割する
6. IF 1つの段落が単独で最大サイズを超える場合、THEN THE Chunker SHALL その段落を文の終端(「。」「.」「!」「?」の直後)で分割し、文単独でも最大サイズを超える場合は最大サイズ以下になる位置で分割する
7. WHERE 分割オプションが指定されている場合、THE Chunker SHALL Markdownの表を行の途中で分割しない
8. IF 表単体が最大サイズを超える場合、THEN THE Chunker SHALL 表を行の境界で分割し、分割後の各Chunkの表の先頭にヘッダー行と区切り行を付与する
9. WHERE 分割オプションが指定されている場合、THE Chunker SHALL 画像参照、そのキャプション、およびFigure_Contextを同一のChunkに含める
10. IF 画像参照、キャプション、Figure_Contextの合計が最大サイズを超える場合、THEN THE Chunker SHALL これらを分割せず1つのChunkとして出力し、最大サイズを超過したことを示す警告を呼び出し元に通知する
11. WHERE 分割オプションが指定されている場合、THE Chunker SHALL 各ChunkのFront_Matterに、元ファイル名、1から始まるChunkの通し番号、総Chunk数、元の位置情報(シート名またはページ範囲)を含める
12. WHERE 分割オプションが指定されている場合、THE Chunker SHALL Front_Matterを除いた全Chunkを通し番号順に連結した本文が、分割前の本文と一致するようにする。ただし、第8項で付与する表のヘッダー行と区切り行は一致の判定対象から除く。これにより、分割の前後で本文の全文字(空白、改行、記号を含む)が保持される
13. WHEN 分割オプションが指定されていない場合、THE Converter SHALL 分割せずに1つのMarkdownファイルを出力する
14. WHERE 分割オプションが指定されている場合、THE Chunker SHALL 各Chunkのファイル名に、親のDocument_Outputの名前と、0埋めした通し番号(総Chunk数の桁数に合わせる)を含める
15. WHEN 同一の入力と同一のConfigが与えられた場合、THE Chunker SHALL 変換日時を除き、バイト単位で同一のChunk群(Chunkの数、境界位置、ファイル名、内容)を生成する
16. WHERE 分割オプションが指定されている場合、THE Chunker SHALL すべてのChunk内の画像参照を、Assets_Directoryを指す同一の相対パス規則で記述し、各Chunkのファイル位置から参照先の画像ファイルが解決できるようにする
17. IF Chunkの生成中にファイル書き込みが失敗した場合、THEN THE Chunker SHALL 書き込みに失敗したことを示すエラーを呼び出し元に通知し、今回の実行で生成済みのChunkファイルを削除する

### Requirement 13: 設定とオプション管理

**User Story:** As a 利用者, I want 変換の挙動を設定で制御したい, so that プロジェクトごとの設計書に合わせて調整できる。

#### Acceptance Criteria

1. WHEN 利用者が変換オプションをコマンドライン引数で指定してCLIを実行した場合、THE CLI SHALL 指定された各オプション値をConfigに反映して変換を実行する
2. WHERE 設定ファイルのパスが指定された場合、THE CLI SHALL 指定されたパスの設定ファイルからConfigを読み込む
3. IF 指定されたパスの設定ファイルが存在しない、または読み取れない場合、THEN THE CLI SHALL 対象パスと原因を示すエラーメッセージを標準エラー出力に表示し、変換を開始せずに終了コード1で終了する
4. WHEN コマンドライン引数と設定ファイルで同一のオプションに異なる値が指定された場合、THE CLI SHALL コマンドライン引数の値をConfigに採用する
5. IF 設定ファイルの形式が不正な場合、THEN THE CLI SHALL 不正な箇所の行番号とキー名(特定できる場合)を含むエラーメッセージを標準エラー出力に表示し、変換を開始せずに終了コード1で終了する
6. IF 不明なオプションまたは不正な値が指定された場合、THEN THE CLI SHALL 該当するオプション名と使用方法を含むエラーメッセージを標準エラー出力に表示し、変換を開始せずに終了コード1で終了する
7. WHEN ヘルプ表示オプションが指定された場合、THE CLI SHALL 全オプションの名前、説明、既定値を標準出力に表示して終了コード0で終了する
8. WHEN バージョン表示オプションが指定された場合、THE CLI SHALL Converterのバージョン番号を標準出力に表示して終了コード0で終了する
9. FOR ALL 有効なConfig, THE Converter SHALL Configを設定ファイル形式へ出力し再度読み込んだ結果が元のConfigと全フィールドの値で等価になる(ラウンドトリップ)

### Requirement 14: 変換レポートとログ

**User Story:** As a 利用者, I want 変換の結果と問題点を確認したい, so that 変換漏れや崩れを把握し対処できる。

#### Acceptance Criteria

1. WHEN 変換の実行が完了した場合、THE Converter SHALL 1回の変換実行につき1つのConversion_Reportを生成する
2. THE Converter SHALL Conversion_Report に、Source_Documentごとに次の項目を含める: 成否(成功または失敗の2値)、警告の件数と内容、エラーの件数と内容、処理したページ数(PDFの場合)または処理したシート数(Excelの場合)、抽出したFigure数(0以上の整数)
3. WHEN Excelのシートで構造化に失敗または警告が発生した場合、THE Converter SHALL 対象のSource_Document名とシート名を含めてConversion_Reportに記録する
4. WHEN PDFのページでOCRまたは抽出に警告が発生した場合、THE Converter SHALL 対象のSource_Document名と1始まりのページ番号を含めてConversion_Reportに記録する
5. THE Converter SHALL Conversion_Report を、標準的なJSONパーサで解析可能なUTF-8のJSON形式で出力する6. WHERE 詳細ログオプションが指定された場合、THE CLI SHALL 処理中のファイル名、ページまたはシートの処理状況、警告およびエラーを標準エラー出力に表示する
7. WHEN 1つのSource_Documentの処理が開始または完了した場合、THE CLI SHALL 処理中のファイル名と、処理済み件数および全体件数を表示する
8. IF 変換中に予期しない例外が発生した場合、THEN THE Converter SHALL 例外の種類、メッセージ、対象Source_Documentを Conversion_Report に記録し、該当Source_Documentの成否を失敗とし、残りのSource_Documentの処理を継続する9. IF Conversion_Report の出力に失敗した場合、THEN THE CLI SHALL 出力失敗の原因を示すエラーメッセージを標準エラー出力に表示し、非ゼロの終了コードで終了する
10. THE Converter SHALL エラーメッセージおよびCLIの表示文言を日本語で出力する

### Requirement 15: パフォーマンスと大容量ファイルへの対応

**User Story:** As a 利用者, I want 大きな設計書も実用的な時間で変換したい, so that 大量の資料を現実的に処理できる。

#### Acceptance Criteria

1. WHEN 複数のSource_Documentが指定され、かつ並列実行数の指定オプションが1から32の整数で指定された場合、THE CLI SHALL 同時に実行中の変換処理の数を指定された値以下に保ちながら、複数のSource_Documentを並列に変換する
2. IF 並列実行数の指定オプションが1から32の整数以外の値で指定された場合、THEN THE CLI SHALL 変換を開始せず、指定可能な範囲(1から32)を示すエラーメッセージを標準エラー出力に表示し、非ゼロの終了コードで終了する
3. WHERE 並列実行数の指定オプションが省略された場合、THE CLI SHALL 並列実行数を1として変換する
4. WHILE 変換処理が実行中である場合, THE Converter SHALL ページまたはシート単位で逐次処理し、1つのSource_Documentについて同時にメモリへ保持するページまたはシートを1件以下にする
5. WHEN OCRを使用しないテキストレイヤ付き100ページのPDFが指定された場合、THE Converter SHALL 4コアCPU、16GBメモリのPC上で300秒以内に変換を完了する
6. IF 破損したSource_Documentが指定された場合、THEN THE Converter SHALL 該当ファイルの変換を失敗として記録し、失敗したファイル名と失敗理由を標準エラー出力に表示し、残りのSource_Documentの処理を継続する
7. IF 1つのSource_Documentの処理が指定されたタイムアウト時間(1から86400秒の整数、未指定時は600秒)を超えた場合、THEN THE Converter SHALL そのSource_Documentの変換を中断して失敗として記録し、タイムアウトしたファイル名と超過した旨を標準エラー出力に表示し、中断したSource_Documentの不完全な出力ファイルを残さず、残りのSource_Documentの処理を継続する
8. WHEN 複数のSource_Documentの処理が全て完了し、1件以上の失敗(破損またはタイムアウト)が記録されている場合、THE CLI SHALL 成功件数と失敗件数を標準出力に表示し、非ゼロの終了コードで終了する

### Requirement 16: 文字の忠実性(欠落・改変の防止)

**User Story:** As a 品質を重視する利用者, I want 原文の文字が欠落や改変なしにMarkdownへ変換されること, so that 変換結果を原本と同等の情報として信頼してAIの参照や文書管理に使用できる。

#### Acceptance Criteria

1. THE Converter SHALL Word本文、Wordの表、Excelのセル値、PDFのテキストレイヤ、図形内テキスト、コメント、メモ、脚注に含まれる文字を、出力Markdownから欠落させない
2. IF 原文のテキストまたはFigureをMarkdownとして出力できない場合、THEN THE Converter SHALL その位置にPlaceholderを出力し(ただし、Figureの切り出しに失敗した場合を除く。この場合は要件8.11に従い、Markdownには何も出力せず、警告をConversion_Reportにだけ記録する)、対象のSource_Document名、シート名またはページ番号、出力できなかった内容の種別を含む警告をConversion_Reportに記録する
3. THE Converter SHALL 原文の文字に対して、Unicode正規化(NFC、NFD、NFKC、NFKD)、全角と半角の統一、異体字および旧字体の変換、句読点および記号の置換を行わない
4. THE Converter SHALL 原文の文字に含まれる空白、全角空白、タブ、改行、制御文字を、削除または別の文字へ置換せずに保持する。ただし、Markdownの構文衝突を避けるためのReversible_Escapeによる表現はこの限りでない
5. WHERE 原文の文字がMarkdownの構文と衝突する場合、THE Converter SHALL Reversible_Escape(`\|`、`<br>`、バックスラッシュによるエスケープ、HTMLエンティティ等)のみを使用して表現し、復元操作により元の文字列と完全に一致する結果が得られるようにする
6. THE Converter SHALL 数値、日付、数式の計算結果を、Source_Documentの表示形式どおりの文字列で出力し、丸め、桁の変更、型変換、ロケール変換を行わない
7. WHEN 見出し、リスト、表などの構造を推定する場合、THE Converter SHALL Converter_Notationの付与のみを行い、本文の文字を変更しない
8. WHEN Source_Documentの変換が完了した場合、THE Converter SHALL Fidelity_Checkを実行し、元文書から変換処理とは独立に抽出したテキストと、出力MarkdownからConverter_Notationを除いて復元したテキストを文字列として比較する。この比較では、空白、改行、および行頭の自動採番マーカーの違いを無視し、文字の欠落および追加は検出する
9. IF Fidelity_Checkが欠落、余剰、または差異を検出した場合、THEN THE Converter SHALL Source_Document名、シート名またはページ番号、差異の種別(欠落、余剰、差異のいずれか)、差異の箇所をConversion_Reportに記録し、警告件数に加算する
10. WHERE Strict_Modeが指定された場合、IF Fidelity_Checkが1件以上の差異を検出したとき、THEN THE Converter SHALL そのSource_Documentの変換を失敗として扱い、不完全なDocument_Outputを残さず、すべての変換処理の完了後に非ゼロの終了コードで終了する
11. THE Converter SHALL Fidelity_Checkの検証対象外とした範囲(OCR_Textを含む)の名称と範囲をConversion_Reportに明示する
12. WHEN 除外オプションまたは既定の動作により、シート、行、列、ヘッダー、フッターが出力から除外される場合、THE Converter SHALL 文字を含むものについては、除外した文字列と位置をConversion_Reportに記録する。切り出しに失敗した図のキャプション(要件8.11)も、同様に記録する
13. THE Converter SHALL 全セルが空である行および列の除外(要件4.7)、およびバイト列が一致する画像の統合(要件8.10)を、原文の文字を失わない処理として維持する
14. WHEN OCR_Textを出力する場合、THE Converter SHALL OCR_Textの文字の忠実性が保証されないことを、Conversion_ReportとFront_Matterに記録する
15. WHEN OCR_Textを出力する場合、THE Converter SHALL 文字または行ごとのOCR_ConfidenceをConversion_Reportに記録する
16. WHEN OCR_Textを出力する場合、THE Converter SHALL 元のページ画像をAssets_Directoryに保存し、OCR_Textの直前または直後にそのページ画像への相対パスによる参照を出力する。この参照は、Markdownの画像リンク(`![page N](相対パス)`)として、プレビューで表示できる形で出力する(`ocr-output-fixes` による追記)
17. IF OCR_Textの文字または行のOCR_Confidenceが閾値(0以上1以下の実数、既定値0.80)を下回る場合、THEN THE Converter SHALL その文字または行にマーカーを付与し、ページ番号と該当箇所を示す警告をConversion_Reportに記録する
    - 注記(`ocr-output-fixes` による追加。17の既存の文言は変えない): OCR_Confidenceが `ocr_exclude_threshold`(0以上1以下の実数、既定値0.50、0は除外なし)を下回る行は、本文から除外する。連続する除外行は、`ocr-excluded` コメントと省略の注記に置き換える。除外した行とOCR_ConfidenceはConversion_Reportに記録する。0.50以上0.80未満の行は、17のマーカーの扱いのままとする
18. WHEN OCR_Textを出力する場合、THE Converter SHALL OCR_Textを、テキストレイヤ由来のテキストと区別できるメタデータブロック内に出力し、OCR由来である旨とOCR言語を示す
19. WHEN 同一のSource_Documentと同一のConfigが与えられた場合、THE Converter SHALL 変換日時を除き、バイト単位で同一のMarkdownとFidelity_Checkの結果を生成する
20. FOR ALL 変換により生成されたMarkdown(OCR_Textを除く)、THE Converter SHALL Reversible_Escapeの復元およびConverter_Notationの除去により、元文書から抽出したテキストと一致するテキストを復元できる(ラウンドトリップ)
