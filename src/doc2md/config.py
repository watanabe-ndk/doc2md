"""Configuration model and loader.

Precedence: CLI arguments > configuration file > defaults (requirement 13.4).
"""

from __future__ import annotations

import argparse
import dataclasses
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Mapping

from doc2md.errors import ConfigValidationError


@dataclass(frozen=True)
class Config:
    output_dir: Path = Path("output")
    recursive: bool = False
    include_hidden_sheets: bool = False
    grid_sheet_mode: Literal["auto", "force", "off"] = "auto"
    image_format: Literal["png", "jpeg"] = "png"
    ocr_enabled: bool = True
    ocr_engine: Literal["rapidocr", "tesseract"] = "rapidocr"
    ocr_lang: str = "jpn+eng"
    vision_enabled: bool = False
    vision_endpoint: str = "http://127.0.0.1:11434"
    vision_model: str = "qwen2.5-vl"
    vision_timeout_sec: int = 60
    chunk_size: int | None = None
    chunk_unit: Literal["chars", "tokens"] = "chars"
    overwrite: bool = False
    jobs: int = 1
    per_file_timeout_sec: int = 600
    verbose: bool = False
    exclude_headers_footers: bool = False
    strict: bool = False
    fidelity_confidence_threshold: float = 0.80
    ocr_exclude_threshold: float = 0.50


_FIELD_NAMES = tuple(f.name for f in dataclasses.fields(Config))

# Nested configuration-file sections -> flat Config field names.
_NESTED_SECTIONS: dict[str, dict[str, str]] = {
    "ocr": {
        "enabled": "ocr_enabled",
        "engine": "ocr_engine",
        "lang": "ocr_lang",
        "exclude_threshold": "ocr_exclude_threshold",
    },
    "vision": {
        "enabled": "vision_enabled",
        "endpoint": "vision_endpoint",
        "model": "vision_model",
        "timeout_sec": "vision_timeout_sec",
    },
    "chunk": {"size": "chunk_size", "unit": "chunk_unit"},
}
# Top-level aliases accepted in configuration files.
_FILE_ALIASES = {"timeout_sec": "per_file_timeout_sec"}

# CLI attribute names (argparse dest) that differ from Config field names.
_CLI_ALIASES = {
    "ocr": "ocr_enabled",
    "vision": "vision_enabled",
    "vision_timeout": "vision_timeout_sec",
    "timeout": "per_file_timeout_sec",
}

_LITERALS: dict[str, tuple[str, ...]] = {
    "grid_sheet_mode": ("auto", "force", "off"),
    "image_format": ("png", "jpeg"),
    "ocr_engine": ("rapidocr", "tesseract"),
    "chunk_unit": ("chars", "tokens"),
}
_BOOLS = (
    "recursive",
    "include_hidden_sheets",
    "ocr_enabled",
    "vision_enabled",
    "overwrite",
    "verbose",
    "exclude_headers_footers",
    "strict",
)
_INT_RANGES: dict[str, tuple[int, int | None]] = {
    "jobs": (1, 32),
    "per_file_timeout_sec": (1, 86400),
    "vision_timeout_sec": (1, 600),
}
_STRS = ("ocr_lang", "vision_endpoint", "vision_model")


def _fail(key: str, message: str, source: str | None = None, line: int | None = None) -> ConfigValidationError:
    where = ""
    if source:
        where += f"{source}: "
    if line is not None:
        where += f"{line}行目: "
    return ConfigValidationError(f"{where}設定項目 '{key}' が不正です: {message}")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_value(key: str, value: Any, source: str | None = None, line: int | None = None) -> Any:
    """Validate and normalize one Config field value. Returns the normalized value."""
    if key == "output_dir":
        if isinstance(value, Path):
            return value
        if isinstance(value, str) and value != "":
            return Path(value)
        raise _fail(key, "空でない文字列(パス)を指定してください", source, line)
    if key in _BOOLS:
        if not isinstance(value, bool):
            raise _fail(key, f"真偽値(true/false)を指定してください(指定値: {value!r})", source, line)
        return value
    if key in _LITERALS:
        if value not in _LITERALS[key]:
            choices = ", ".join(_LITERALS[key])
            raise _fail(key, f"次のいずれかを指定してください: {choices}(指定値: {value!r})", source, line)
        return value
    if key in _STRS:
        if not isinstance(value, str) or value == "":
            raise _fail(key, f"空でない文字列を指定してください(指定値: {value!r})", source, line)
        return value
    if key in _INT_RANGES:
        lo, hi = _INT_RANGES[key]
        if not _is_int(value) or value < lo or (hi is not None and value > hi):
            raise _fail(key, f"{lo}以上{hi}以下の整数を指定してください(指定値: {value!r})", source, line)
        return value
    if key == "chunk_size":
        if value is None:
            return None
        if not _is_int(value) or value < 1:
            raise _fail(key, f"1以上の整数を指定してください(指定値: {value!r})", source, line)
        return value
    if key in ("fidelity_confidence_threshold", "ocr_exclude_threshold"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _fail(key, f"0以上1以下の数値を指定してください(指定値: {value!r})", source, line)
        number = float(value)
        if math.isnan(number) or number < 0.0 or number > 1.0:
            raise _fail(key, f"0以上1以下の数値を指定してください(指定値: {value!r})", source, line)
        return number
    raise _fail(key, "未知の設定項目です", source, line)


def _find_line(text: str, fmt: str, path: tuple[str, ...]) -> int | None:
    """Best-effort 1-based line lookup of a key path in YAML/TOML text."""
    try:
        if fmt == "yaml":
            import yaml

            node = yaml.compose(text)
            for part in path:
                if not isinstance(node, yaml.MappingNode):
                    return None
                for k, v in node.value:
                    if getattr(k, "value", None) == part:
                        key_node, node = k, v
                        break
                else:
                    return None
            return key_node.start_mark.line + 1
        leaf = re.escape(path[-1])
        pattern = re.compile(rf"^\s*{leaf}\s*=")
        for i, raw in enumerate(text.splitlines(), start=1):
            if pattern.match(raw):
                return i
    except Exception:
        return None
    return None


class ConfigLoader:
    """Builds a Config from CLI arguments, an optional config file, and defaults."""

    def load(self, cli_args: argparse.Namespace | Mapping[str, Any] | None) -> Config:
        """Merge CLI arguments (highest), config file, and defaults.

        A CLI attribute whose value is ``None`` is treated as "not specified".
        Both Config field names and CLI dest names (``ocr``, ``vision``,
        ``vision_timeout``, ``timeout``) are accepted. The config file path is
        read from the ``config`` attribute.
        """
        args = dict(vars(cli_args)) if isinstance(cli_args, argparse.Namespace) else dict(cli_args or {})

        values: dict[str, Any] = {}
        config_path = args.get("config")
        if config_path is not None:
            values.update(self.from_file(Path(config_path)))

        for name, raw in args.items():
            if raw is None or name == "config":
                continue
            key = name if name in _FIELD_NAMES else _CLI_ALIASES.get(name)
            if key is None:
                continue  # non-config argument (input path, subcommand, ...)
            values[key] = _validate_value(key, raw, source="コマンドライン引数")

        return Config(**values)

    def from_file(self, path: Path) -> dict:
        """Read a YAML (.yml/.yaml) or TOML (.toml) file into a flat dict of Config fields.

        Raises ConfigValidationError for a missing/unreadable file, malformed
        content (with line number and key name when identifiable), unknown keys,
        or invalid values.
        """
        path = Path(path)
        src = str(path)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise ConfigValidationError(f"設定ファイルが存在しません: {src}") from None
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigValidationError(f"設定ファイルを読み取れません: {src} ({exc})") from exc

        suffix = path.suffix.lower()
        if suffix in (".yml", ".yaml"):
            fmt = "yaml"
        elif suffix == ".toml":
            fmt = "toml"
        else:
            raise ConfigValidationError(
                f"設定ファイルの拡張子が未対応です(.yml/.yaml/.toml のみ): {src}"
            )

        data = self._parse(text, fmt, src)
        return self._flatten(data, text, fmt, src)

    def to_file_dict(self, config: Config) -> dict:
        """Return a nested, primitive-only dict suitable for dumping to YAML/TOML.

        ``chunk.size`` is omitted for TOML-compatibility only by the caller; it is
        emitted as ``None`` here so the round trip is exact for YAML.
        """
        return {
            "output_dir": str(config.output_dir),
            "recursive": config.recursive,
            "include_hidden_sheets": config.include_hidden_sheets,
            "grid_sheet_mode": config.grid_sheet_mode,
            "image_format": config.image_format,
            "ocr": {
                "enabled": config.ocr_enabled,
                "engine": config.ocr_engine,
                "lang": config.ocr_lang,
                "exclude_threshold": config.ocr_exclude_threshold,
            },
            "vision": {
                "enabled": config.vision_enabled,
                "endpoint": config.vision_endpoint,
                "model": config.vision_model,
                "timeout_sec": config.vision_timeout_sec,
            },
            "chunk": {"size": config.chunk_size, "unit": config.chunk_unit},
            "overwrite": config.overwrite,
            "jobs": config.jobs,
            "timeout_sec": config.per_file_timeout_sec,
            "verbose": config.verbose,
            "exclude_headers_footers": config.exclude_headers_footers,
            "strict": config.strict,
            "fidelity_confidence_threshold": config.fidelity_confidence_threshold,
        }

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _parse(text: str, fmt: str, src: str) -> Any:
        if fmt == "yaml":
            import yaml

            try:
                return yaml.safe_load(text)
            except yaml.YAMLError as exc:
                mark = getattr(exc, "problem_mark", None)
                problem = getattr(exc, "problem", None) or str(exc)
                loc = f"{mark.line + 1}行目: " if mark is not None else ""
                raise ConfigValidationError(
                    f"設定ファイルの形式が不正です: {src}: {loc}{problem}"
                ) from exc
        try:
            import tomllib
        except ModuleNotFoundError:  # Python 3.10
            try:
                import tomli as tomllib  # type: ignore[no-redef]
            except ModuleNotFoundError:
                raise ConfigValidationError(
                    f"TOML設定ファイルの読み込みには tomli が必要です: {src} "
                    '(pip install tomli を実行してください)'
                ) from None
        try:
            return tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            # The message already contains "(at line N, column M)".
            raise ConfigValidationError(f"設定ファイルの形式が不正です: {src}: {exc}") from exc

    @staticmethod
    def _flatten(data: Any, text: str, fmt: str, src: str) -> dict:
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ConfigValidationError(
                f"設定ファイルの形式が不正です: {src}: トップレベルはキーと値の対応である必要があります"
            )
        flat: dict[str, Any] = {}

        def put(key: str, value: Any, path: tuple[str, ...]) -> None:
            line = _find_line(text, fmt, path)
            flat[key] = _validate_value(key, value, source=src, line=line)

        for top, value in data.items():
            if not isinstance(top, str):
                raise ConfigValidationError(f"{src}: キー {top!r} は文字列である必要があります")
            if top in _NESTED_SECTIONS:
                if not isinstance(value, dict):
                    line = _find_line(text, fmt, (top,))
                    raise _fail(top, "キーと値の対応(セクション)を指定してください", src, line)
                mapping = _NESTED_SECTIONS[top]
                for sub, subval in value.items():
                    if sub not in mapping:
                        line = _find_line(text, fmt, (top, str(sub)))
                        raise _fail(f"{top}.{sub}", "未知の設定項目です", src, line)
                    put(mapping[sub], subval, (top, sub))
            elif top in _FILE_ALIASES:
                put(_FILE_ALIASES[top], value, (top,))
            elif top in _FIELD_NAMES:
                put(top, value, (top,))
            else:
                line = _find_line(text, fmt, (top,))
                raise _fail(top, "未知の設定項目です", src, line)
        return flat
