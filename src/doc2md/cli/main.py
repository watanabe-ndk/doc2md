"""doc2md command-line entry point: ``convert`` (default), ``doctor`` and ``setup-ocr``.

All argparse options default to ``None`` meaning "not specified", so that
``ConfigLoader.load`` can apply the precedence CLI > config file > defaults
(requirement 13.4). The defaults shown in ``--help`` are written into the help
text by hand and mirror ``doc2md.config.Config``.

Exit codes: 0 on success, 1 for invalid options/config, missing dependencies,
an unusable output directory, a report write failure, or one or more failed
files. ``--help`` and ``--version`` exit with 0.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path
from typing import NoReturn, Sequence, TextIO

from doc2md import __version__
from doc2md.config import Config, ConfigLoader
from doc2md.errors import (
    ConfigValidationError,
    Doc2MdError,
    MissingOptionalDependencyError,
    OutputDirectoryError,
    ReportWriteError,
)

__all__ = ["main", "build_convert_parser", "REPORT_FILENAME"]

REPORT_FILENAME = "conversion_report.json"
SUBCOMMANDS = ("convert", "doctor", "setup-ocr")
_VISION_INSTALL = 'pip install "doc2md[vision]"'


class _JaParser(argparse.ArgumentParser):
    """ArgumentParser with Japanese headings and exit code 1 on usage errors."""

    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("add_help", False)
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)
        self._positionals.title = "位置引数"
        self._optionals.title = "オプション"
        self.add_argument(
            "-h", "--help", action="help", default=argparse.SUPPRESS,
            help="このヘルプを表示して終了します",
        )

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        print(f"エラー: {message}", file=sys.stderr)
        raise SystemExit(1)


# ---------------------------------------------------------------- argument types


def _int(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"整数を指定してください(指定値: {text!r})") from None


def _float(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"数値を指定してください(指定値: {text!r})") from None


def _flag(group, *names: str, help: str, dest: str | None = None) -> None:
    """Boolean flag whose absence is ``None`` (not specified)."""
    kwargs = {"dest": dest} if dest else {}
    group.add_argument(*names, action="store_const", const=True, default=None, help=help, **kwargs)


# ---------------------------------------------------------------- parsers


def _add_config_option(group) -> None:
    group.add_argument(
        "--config", metavar="ファイル", default=None,
        help="設定ファイル(YAML: .yml/.yaml、TOML: .toml)のパス。CLI引数が設定ファイルより優先されます(既定: なし)",
    )


def _add_ocr_engine_option(group) -> None:
    group.add_argument(
        "--ocr-engine", choices=["rapidocr", "tesseract"], default=None,
        help="OCRエンジン: rapidocr または tesseract(既定: rapidocr)",
    )


def _add_vision_endpoint_options(group) -> None:
    group.add_argument(
        "--vision-endpoint", metavar="URL", default=None,
        help="視覚モデルのエンドポイント。localhost/127.0.0.1/::1 のみ許可(既定: http://127.0.0.1:11434)",
    )
    group.add_argument(
        "--vision-model", metavar="名前", default=None,
        help="視覚モデル名(既定: qwen2.5-vl)",
    )


def build_convert_parser() -> argparse.ArgumentParser:
    p = _JaParser(
        prog="doc2md convert",
        usage="doc2md [convert] [オプション] 入力パス",
        description="Excel(.xlsx)、Word(.docx)、PDF(.pdf)をMarkdownへ変換します。"
        "すべての処理はローカルで実行されます。サブコマンドを省略すると convert として扱います。",
    )
    p.add_argument("input_path", metavar="入力パス", help="変換するファイルまたはディレクトリ")
    p.add_argument("--version", action="version", version=f"doc2md {__version__}",
                   help="バージョンを表示して終了します")

    out = p.add_argument_group("出力・走査")
    out.add_argument("--output-dir", metavar="ディレクトリ", default=None,
                     help="出力先ディレクトリ(既定: output)")
    _flag(out, "--recursive", help="ディレクトリを再帰的に走査します(既定: 無効)")
    _flag(out, "--overwrite", help="既存の出力ファイルを上書きします(既定: 無効。既存の場合はスキップして警告)")
    out.add_argument("--image-format", choices=["png", "jpeg"], default=None,
                     help="切り出し画像の形式: png または jpeg(既定: png)")

    xl = p.add_argument_group("Excel")
    _flag(xl, "--include-hidden-sheets", help="非表示シートも変換対象に含めます(既定: 無効)")
    xl.add_argument("--grid-sheet-mode", choices=["auto", "force", "off"], default=None,
                    help="方眼紙シートの扱い: auto(自動判定)、force(常に方眼紙)、off(常に通常の表)(既定: auto)")

    pdf = p.add_argument_group("PDF・OCR")
    pdf.add_argument("--ocr", dest="ocr", action="store_const", const=True, default=None,
                     help="スキャンページにOCRを実行します。OCR依存が不足していれば変換前にエラー終了します(既定: 有効)")
    pdf.add_argument("--no-ocr", dest="ocr", action="store_const", const=False,
                     help="OCRを実行しません(既定: OCRは有効)")
    _add_ocr_engine_option(pdf)
    pdf.add_argument("--ocr-lang", metavar="言語", default=None,
                     help="OCR言語: jpn、eng、jpn+eng のいずれか(既定: jpn+eng)")
    _flag(pdf, "--exclude-headers-footers",
          help="PDFの繰り返しヘッダー・フッターを本文から除外します(既定: 無効)")

    vis = p.add_argument_group("視覚モデル(任意)")
    _flag(vis, "--vision", help="図の自動説明文をローカルの視覚モデルで生成します(既定: 無効)")
    _add_vision_endpoint_options(vis)
    vis.add_argument("--vision-timeout", metavar="秒", type=_int, default=None,
                     help="図1件あたりの視覚モデル呼び出しタイムアウト。1〜600秒(既定: 60)")

    chk = p.add_argument_group("Chunk分割")
    chk.add_argument("--chunk-size", metavar="サイズ", type=_int, default=None,
                     help="Chunkの最大サイズ(1以上の整数)。指定時のみ分割します(既定: 分割しない)")
    chk.add_argument("--chunk-unit", choices=["chars", "tokens"], default=None,
                     help="Chunkサイズの単位: chars(文字数)または tokens(トークン数)(既定: chars)")

    run = p.add_argument_group("実行・検証")
    run.add_argument("--jobs", metavar="数", type=_int, default=None,
                     help="並列実行数。1〜32(既定: 1)")
    run.add_argument("--timeout", metavar="秒", type=_int, default=None,
                     help="1ファイルあたりの変換タイムアウト。1〜86400秒(既定: 600)")
    _flag(run, "--strict", help="Fidelity検証で差異が1件以上あれば、そのファイルを失敗として扱います(既定: 無効)")
    run.add_argument("--fidelity-confidence-threshold", metavar="値", type=_float, default=None,
                     help="OCR信頼度の閾値。0以上1以下(既定: 0.80)")
    run.add_argument("--ocr-exclude-threshold", metavar="値", type=_float, default=None,
                     help="この値未満の信頼度のOCR行を本文から除外します。0以上1以下(既定: 0.50、0で除外なし)")
    _add_config_option(run)
    _flag(run, "--verbose", help="処理状況、警告、エラーの詳細を標準エラー出力に表示します(既定: 無効)")
    return p


def _build_doctor_parser() -> argparse.ArgumentParser:
    p = _JaParser(prog="doc2md doctor", usage="doc2md doctor [オプション]",
                  description="変換に必要な環境を診断し、不足項目と導入コマンドを表示します。")
    g = p.add_argument_group("診断対象")
    _add_ocr_engine_option(g)
    _flag(g, "--vision", help="視覚モデルを使用する前提で診断します(既定: 無効)")
    _add_vision_endpoint_options(g)
    _add_config_option(g)
    return p


def _build_setup_parser() -> argparse.ArgumentParser:
    p = _JaParser(prog="doc2md setup-ocr", usage="doc2md setup-ocr [オプション]",
                  description="OCRモデルを取得してローカルキャッシュへ保存します。"
                  "外部ネットワークへ接続する唯一のコマンドです。")
    g = p.add_argument_group("取得対象")
    _add_ocr_engine_option(g)
    _add_config_option(g)
    return p


def _build_top_parser() -> argparse.ArgumentParser:
    p = _JaParser(
        prog="doc2md",
        usage="doc2md [サブコマンド] [オプション] ...",
        description="Excel/Word/PDF をMarkdownへ変換するローカルツール。",
        epilog="サブコマンド:\n"
        "  convert    ファイル/ディレクトリを変換します(省略時の既定)。詳細: doc2md convert --help\n"
        "  doctor     環境を診断します。詳細: doc2md doctor --help\n"
        "  setup-ocr  OCRモデルを取得します。詳細: doc2md setup-ocr --help",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"doc2md {__version__}",
                   help="バージョンを表示して終了します")
    return p


# ---------------------------------------------------------------- helpers


def _err(message: str, stream: TextIO | None = None) -> None:
    print(message, file=stream if stream is not None else sys.stderr)


def _load_config(ns: argparse.Namespace) -> Config | None:
    try:
        return ConfigLoader().load(ns)
    except ConfigValidationError as exc:
        _err(f"エラー: {exc}")
        return None


def _check_dependencies(config: Config, explicit_ocr: bool) -> bool:
    """Pre-flight checks before converting. Prints a Japanese message and returns False on failure."""
    if config.ocr_enabled:
        from doc2md.ocr.engine import SUPPORTED_LANGUAGES, build_ocr_engine

        if config.ocr_lang not in SUPPORTED_LANGUAGES:
            _err(
                f"エラー: OCR言語 {config.ocr_lang!r} は利用できません"
                f"(利用可能: {', '.join(SUPPORTED_LANGUAGES)})"
            )
            return False
        if explicit_ocr:  # 1.9: only an explicitly requested feature stops the run
            try:
                build_ocr_engine(config)
            except MissingOptionalDependencyError as exc:
                _err(f"エラー: {exc}")
                return False
    if config.vision_enabled:
        try:
            found = importlib.util.find_spec("httpx") is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            _err(
                "エラー: 視覚モデルに必要なパッケージ httpx がインストールされていません。"
                f"次のコマンドで導入してください: {_VISION_INSTALL}"
            )
            return False
    return True


# ---------------------------------------------------------------- subcommands


def _run_convert(argv: list[str]) -> int:
    ns = build_convert_parser().parse_args(argv)
    config = _load_config(ns)
    if config is None:
        return 1
    if not _check_dependencies(config, explicit_ocr=ns.ocr is True):
        return 1

    from doc2md.file_walker import collect_source_documents
    from doc2md.model import FileResult, ReportEntry
    from doc2md.orchestrator import ConversionOrchestrator, ProgressEvent
    from doc2md.output_writer import prepare_output_dir
    from doc2md.report import ConversionReport

    input_path = Path(ns.input_path)
    try:
        documents, skipped = collect_source_documents(input_path, config.recursive)
    except FileNotFoundError as exc:
        _err(f"エラー: {exc}")
        return 1
    try:
        prepare_output_dir(config.output_dir)
    except OutputDirectoryError as exc:
        _err(f"エラー: {exc}")
        return 1

    def progress(ev: ProgressEvent) -> None:
        if ev.kind == "start":
            print(f"[{ev.completed}/{ev.total}] 処理中: {ev.path}")
        else:
            label = "成功" if ev.status == "success" else "失敗"
            print(f"[{ev.completed}/{ev.total}] 完了({label}): {ev.path}")

    orchestrator = ConversionOrchestrator()
    try:
        report = orchestrator.run(documents, config, input_root=input_path, progress=progress)
    except OutputDirectoryError as exc:
        _err(f"エラー: {exc}")
        return 1

    skipped_results = []
    for s in skipped:
        r = FileResult(source_path=str(s.path), status="success")
        r.warnings.append(ReportEntry(message=s.warning_message))
        skipped_results.append(r)
    report = ConversionReport(results=list(report.results) + skipped_results)

    summary = orchestrator.summary
    warnings_total = summary.warning_count + len(skipped_results)
    for r in report.results:
        if r.status == "failed" or config.verbose:
            for e in r.errors:
                _err(f"エラー: {r.source_path}: {e.message}")
        if config.verbose:
            for w in r.warnings:
                _err(f"警告: {r.source_path}: {w.message}")

    print(
        f"変換が完了しました: 成功 {summary.succeeded} 件、"
        f"警告 {warnings_total} 件、失敗 {summary.failed} 件"
    )

    report_path = config.output_dir / REPORT_FILENAME
    try:
        report.write(report_path)
    except ReportWriteError:
        return 1  # the cause was already printed to stderr (14.9)
    print(f"Conversion_Report を出力しました: {report_path}")
    return 1 if summary.failed > 0 else 0


def _run_doctor(argv: list[str]) -> int:
    from doc2md.cli.doctor import doctor_main

    ns = _build_doctor_parser().parse_args(argv)
    config = _load_config(ns)
    if config is None:
        return 1
    return doctor_main(config)


def _run_setup_ocr(argv: list[str]) -> int:
    from doc2md.cli.setup_ocr import run_setup_ocr
    from doc2md.ocr.downloader import RapidOcrModelDownloader

    ns = _build_setup_parser().parse_args(argv)
    config = _load_config(ns)
    if config is None:
        return 1
    return run_setup_ocr(config, RapidOcrModelDownloader())


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args and args[0] in ("-h", "--help"):
            _build_top_parser().print_help()
            return 0
        if args and args[0] == "--version":
            print(f"doc2md {__version__}")
            return 0
        if args and args[0] == "doctor":
            return _run_doctor(args[1:])
        if args and args[0] == "setup-ocr":
            return _run_setup_ocr(args[1:])
        if args and args[0] == "convert":
            args = args[1:]
        return _run_convert(args)
    except SystemExit as exc:  # --help / --version (0) and usage errors (1)
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 1
    except KeyboardInterrupt:
        _err("中断されました")
        return 130
    except Doc2MdError as exc:
        _err(f"エラー: {exc}")
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
