"""Excel cell display-string formatting (Req 4.6).

Applies the cell's number format to the stored value to reproduce the on-screen
text. Text values are never modified. Numbers are rounded only as the number
format itself requires (Decimal, round-half-up like Excel); under the General
format the value is written with its full precision.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any


class UnsupportedFormatError(Exception):
    """The number format uses a feature this module does not render (e.g. fractions)."""


_WEEKDAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_MONTHS_EN = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
_WEEKDAYS_JA = "月火水木金土日"
# (start date, full name, initial letter), newest first.
_ERAS = [
    (date(2019, 5, 1), "令和", "R"),
    (date(1989, 1, 8), "平成", "H"),
    (date(1926, 12, 25), "昭和", "S"),
    (date(1912, 7, 30), "大正", "T"),
    (date(1868, 1, 25), "明治", "M"),
]
_DATE_RE = re.compile(r"AM/PM|A/P|y+|m+|d+|h+|s+|e+|g+|a+|b+|\.0+|.", re.IGNORECASE)


def format_general(value: Any) -> str:
    """General format without rounding."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


# --- format string parsing ---------------------------------------------------


def _split_sections(fmt: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    i = 0
    n = len(fmt)
    in_quote = False
    while i < n:
        c = fmt[i]
        if in_quote:
            cur.append(c)
            if c == '"':
                in_quote = False
        elif c == '"':
            in_quote = True
            cur.append(c)
        elif c == "\\" and i + 1 < n:
            cur.append(c)
            cur.append(fmt[i + 1])
            i += 1
        elif c == "[":
            j = fmt.find("]", i)
            if j < 0:
                cur.append(c)
            else:
                cur.append(fmt[i : j + 1])
                i = j
        elif c == ";":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return parts


Token = tuple[str, str]  # (kind, text): kind in lit / ch / elapsed


def _tokenize(sec: str) -> list[Token]:
    out: list[Token] = []
    i = 0
    n = len(sec)
    while i < n:
        c = sec[i]
        if c == '"':
            j = sec.find('"', i + 1)
            j = n if j < 0 else j
            out.append(("lit", sec[i + 1 : j]))
            i = j + 1
        elif c == "\\" and i + 1 < n:
            out.append(("lit", sec[i + 1]))
            i += 2
        elif c == "_" and i + 1 < n:
            out.append(("lit", " "))
            i += 2
        elif c == "*" and i + 1 < n:
            i += 2  # repeat-fill character: no fixed width on screen here
        elif c == "[":
            j = sec.find("]", i)
            if j < 0:
                out.append(("ch", c))
                i += 1
                continue
            body = sec[i + 1 : j]
            i = j + 1
            low = body.lower()
            if body.startswith("$"):
                cur = body[1:].split("-", 1)[0]
                if cur:
                    out.append(("lit", cur))
            elif re.fullmatch(r"h+|m+|s+", low):
                out.append(("elapsed", low))
            # colors, conditions and other modifiers are ignored
        else:
            out.append(("ch", c))
            i += 1
    return out


def _is_general(tokens: list[Token]) -> bool:
    text = "".join(t for k, t in tokens if k == "ch").lower()
    return text == "general" or text == "標準" or not tokens


# --- date / time -------------------------------------------------------------


def _era(d: date) -> tuple[str, str, int]:
    for start, name, initial in _ERAS:
        if d >= start:
            return name, initial, d.year - start.year + 1
    return "", "", d.year


def _units(tokens: list[Token]) -> list[tuple[str, str]]:
    units: list[tuple[str, str]] = []
    run: list[str] = []

    def flush() -> None:
        if not run:
            return
        for m in _DATE_RE.finditer("".join(run)):
            s = m.group(0)
            low = s.lower()
            if low in ("am/pm", "a/p"):
                units.append((low, s))
            elif low[0] in "ymdhsegab" and not low.startswith("."):
                units.append((low[0], s))
            elif low.startswith(".0"):
                units.append(("frac", s))
            else:
                units.append(("lit", s))
        run.clear()

    for kind, text in tokens:
        if kind == "ch":
            run.append(text)
        else:
            flush()
            units.append(("lit", text) if kind == "lit" else ("elapsed", text))
    flush()
    return units


def _is_date_units(units: list[tuple[str, str]]) -> bool:
    return any(k in ("y", "d", "h", "s", "e", "g", "a", "elapsed", "am/pm", "a/p") or k == "m" for k, _ in units)


def _format_date(value: Any, tokens: list[Token]) -> str:
    units = _units(tokens)
    if not _is_date_units(units):
        raise UnsupportedFormatError("not a date format")

    if isinstance(value, timedelta):
        total = value.total_seconds()
        d = None
        hour = minute = second = 0
        micro = 0
    else:
        d = value if isinstance(value, date) and not isinstance(value, datetime) else None
        if isinstance(value, datetime):
            d = value.date()
        if isinstance(value, time):
            d = None
        hour = getattr(value, "hour", 0)
        minute = getattr(value, "minute", 0)
        second = getattr(value, "second", 0)
        micro = getattr(value, "microsecond", 0)
        total = hour * 3600 + minute * 60 + second

    sig = [i for i, (k, _) in enumerate(units) if k in "ymdhsegab" and len(k) == 1 or k == "elapsed"]
    minute_idx: set[int] = set()
    for pos, i in enumerate(sig):
        if units[i][0] != "m":
            continue
        prev_k = units[sig[pos - 1]][0] if pos > 0 else ""
        next_k = units[sig[pos + 1]][0] if pos + 1 < len(sig) else ""
        prev_elapsed_h = prev_k == "elapsed" and units[sig[pos - 1]][1].startswith("h")
        if prev_k == "h" or prev_elapsed_h or next_k == "s" or (
            next_k == "elapsed" and units[sig[pos + 1]][1].startswith("s")
        ):
            minute_idx.add(i)

    twelve = any(k in ("am/pm", "a/p") for k, _ in units)
    out: list[str] = []
    for i, (kind, text) in enumerate(units):
        n = len(text)
        if kind == "lit":
            out.append(text)
        elif kind == "elapsed":
            width = len(text)
            unit = text[0]
            if unit == "h":
                v = int(total // 3600)
            elif unit == "m":
                v = int(total // 60)
            else:
                v = int(total)
            out.append(str(v).zfill(width))
        elif d is None and (kind in ("y", "d", "e", "g") or (kind == "m" and i not in minute_idx)):
            out.append("")  # no date part (time-only value)
        elif kind == "y":
            out.append(f"{d.year % 100:02d}" if n <= 2 else f"{d.year:04d}")
        elif kind == "m":
            if i in minute_idx:
                out.append(str(minute).zfill(2 if n >= 2 else 1))
            elif n == 1:
                out.append(str(d.month))
            elif n == 2:
                out.append(f"{d.month:02d}")
            elif n == 3:
                out.append(_MONTHS_EN[d.month - 1][:3])
            elif n == 4:
                out.append(_MONTHS_EN[d.month - 1])
            else:
                out.append(_MONTHS_EN[d.month - 1][0])
        elif kind == "d":
            wd = d.weekday()
            if n == 1:
                out.append(str(d.day))
            elif n == 2:
                out.append(f"{d.day:02d}")
            elif n == 3:
                out.append(_WEEKDAYS_EN[wd][:3])
            else:
                out.append(_WEEKDAYS_EN[wd])
        elif kind == "a":
            wd = d.weekday() if d is not None else 0
            out.append(_WEEKDAYS_JA[wd] + ("曜日" if n >= 4 else ""))
        elif kind == "g":
            name, initial, _ = _era(d)
            out.append(initial if n == 1 else name[:1] if n == 2 else name)
        elif kind == "e":
            _, _, era_year = _era(d)
            out.append(str(era_year).zfill(2 if n >= 2 else 1))
        elif kind == "h":
            h = hour
            if twelve:
                h = h % 12 or 12
            out.append(str(h).zfill(2 if n >= 2 else 1))
        elif kind == "s":
            out.append(str(second).zfill(2 if n >= 2 else 1))
        elif kind == "frac":
            digits = n - 1
            out.append("." + f"{micro:06d}"[:digits].ljust(digits, "0"))
        elif kind in ("am/pm", "a/p"):
            pm = hour >= 12
            word = ("PM" if pm else "AM") if kind == "am/pm" else ("P" if pm else "A")
            out.append(word if text[0].isupper() else word.lower())
        else:  # b (Buddhist) and anything else: write as-is
            out.append(text)
    return "".join(out)


# --- numbers -------------------------------------------------------------------


def _number_items(tokens: list[Token]) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    seen_dot = False
    i = 0
    while i < len(tokens):
        kind, text = tokens[i]
        if kind == "lit":
            items.append(("lit", text))
        elif kind == "elapsed":
            raise UnsupportedFormatError("elapsed time on a number")
        elif text in "0#?":
            items.append(("ph", text))
        elif text == "." and not seen_dot:
            seen_dot = True
            items.append(("dot", "."))
        elif text == ",":
            items.append(("comma", ","))
        elif text == "%":
            items.append(("pct", "%"))
        elif text in "Ee" and i + 1 < len(tokens) and tokens[i + 1] in (("ch", "+"), ("ch", "-")):
            items.append(("exp", tokens[i + 1][1]))
            i += 1
        elif text == "/" and any(k == "ph" for k, _ in items):
            raise UnsupportedFormatError("fraction format")
        else:
            items.append(("lit", text))
        i += 1
    return items


def _format_number(value: Any, tokens: list[Token], force_minus: bool) -> str:
    items = _number_items(tokens)
    exp_pos = next((i for i, (k, _) in enumerate(items) if k == "exp"), None)
    mant = items if exp_pos is None else items[:exp_pos]
    exp_items = [] if exp_pos is None else items[exp_pos + 1 :]
    exp_sign = "" if exp_pos is None else items[exp_pos][1]

    dot_pos = next((i for i, (k, _) in enumerate(mant) if k == "dot"), None)
    int_items = mant if dot_pos is None else mant[:dot_pos]
    frac_items = [] if dot_pos is None else mant[dot_pos + 1 :]

    ph_positions = [i for i, (k, _) in enumerate(int_items) if k == "ph"]
    grouping = False
    scale = 0
    for i, (k, _) in enumerate(int_items):
        if k == "comma":
            if any(j > i for j in ph_positions):
                grouping = True
            else:
                scale += 1
    n_pct = sum(1 for k, _ in mant if k == "pct")
    n_frac = sum(1 for k, _ in frac_items if k == "ph")

    with localcontext() as ctx:
        ctx.prec = 80
        d = abs(Decimal(value)) if not isinstance(value, float) else abs(Decimal(repr(value)))
        if n_pct:
            d = d.scaleb(2 * n_pct)
        if scale:
            d = d.scaleb(-3 * scale)
        exp_val = 0
        quant = Decimal(1).scaleb(-n_frac)
        n_int_ph = max(len(ph_positions), 1)
        if exp_pos is not None:
            exp_val = 0 if d == 0 else d.adjusted() - (n_int_ph - 1)
            q = d.scaleb(-exp_val).quantize(quant, rounding=ROUND_HALF_UP)
            if q >= Decimal(10) ** n_int_ph:
                exp_val += 1
                q = d.scaleb(-exp_val).quantize(quant, rounding=ROUND_HALF_UP)
        else:
            q = d.quantize(quant, rounding=ROUND_HALF_UP)
        text = format(q, "f")
    int_str, _, frac_str = text.partition(".")
    digits = "" if int_str == "0" else int_str

    # integer part
    n_ph = len(ph_positions)
    overflow = ""
    if len(digits) > n_ph:
        overflow, digits = digits[: len(digits) - n_ph], digits[len(digits) - n_ph :]
    assigned: dict[int, str] = {}
    remaining = digits
    for pos in reversed(ph_positions):
        if remaining:
            assigned[pos] = remaining[-1]
            remaining = remaining[:-1]
        else:
            kind = int_items[pos][1]
            assigned[pos] = "0" if kind == "0" else (" " if kind == "?" else "")
    if n_ph == 0 and overflow:
        pass  # no integer placeholder: digits are shown before the point below

    pieces: list[str] = []
    if grouping:
        first = ph_positions[0]
        last = ph_positions[-1]
        for i, (k, t) in enumerate(int_items):
            if i < first:
                if k in ("lit", "pct"):
                    pieces.append(t)
            elif i == first:
                core = overflow + "".join(assigned[p] for p in ph_positions)
                grouped: list[str] = []
                count = 0
                for ch in reversed(core):
                    if count and count % 3 == 0 and ch.isdigit():
                        grouped.append(",")
                    grouped.append(ch)
                    if ch.isdigit():
                        count += 1
                pieces.append("".join(reversed(grouped)))
            elif i > last and k in ("lit", "pct"):
                pieces.append(t)
    else:
        first_ph = ph_positions[0] if ph_positions else None
        for i, (k, t) in enumerate(int_items):
            if k == "ph":
                pieces.append((overflow if i == first_ph else "") + assigned[i])
            elif k in ("lit", "pct"):
                pieces.append(t)
        if first_ph is None and overflow:
            pieces.insert(0, overflow)
    out = "".join(pieces)

    # fraction part
    if dot_pos is not None:
        out += "."
        frac_ph = [i for i, (k, _) in enumerate(frac_items) if k == "ph"]
        frac_assigned: dict[int, str] = {}
        trailing = True
        for idx in reversed(range(len(frac_ph))):
            pos = frac_ph[idx]
            kind = frac_items[pos][1]
            digit = frac_str[idx] if idx < len(frac_str) else "0"
            if trailing and digit == "0" and kind in "#?":
                frac_assigned[pos] = "" if kind == "#" else " "
            else:
                trailing = False
                frac_assigned[pos] = digit
        for i, (k, t) in enumerate(frac_items):
            if k == "ph":
                out += frac_assigned[i]
            elif k in ("lit", "pct"):
                out += t

    # exponent
    if exp_pos is not None:
        width = sum(1 for k, _ in exp_items if k == "ph")
        sign = "-" if exp_val < 0 else ("+" if exp_sign == "+" else "")
        out += "E" + sign + str(abs(exp_val)).zfill(max(width, 1))
        for k, t in exp_items:
            if k in ("lit", "pct"):
                out += t

    return ("-" + out) if force_minus else out


# --- entry point ---------------------------------------------------------------


def _apply_text_section(text: str, section: str) -> str:
    toks = _tokenize(section)
    if not any(k == "ch" and t == "@" for k, t in toks):
        return text
    out: list[str] = []
    for kind, t in toks:
        if kind == "lit":
            out.append(t)
        elif kind == "ch" and t == "@":
            out.append(text)
        elif kind == "ch":
            out.append(t)
    return "".join(out)


def format_value(value: Any, number_format: str | None) -> str:
    """Return the display string of ``value`` under ``number_format``.

    Raises UnsupportedFormatError when the format cannot be rendered; the caller
    falls back to General and reports a warning.
    """
    fmt = number_format or "General"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    sections = _split_sections(fmt)

    if isinstance(value, str):
        if len(sections) >= 4:
            return _apply_text_section(value, sections[3])
        for sec in sections:
            if "@" in sec:
                return _apply_text_section(value, sec)
        return value

    if isinstance(value, (datetime, date, time, timedelta)):
        tokens = _tokenize(sections[0])
        if _is_general(tokens):
            return str(value.isoformat()) if hasattr(value, "isoformat") else str(value)
        return _format_date(value, tokens)

    if isinstance(value, (int, float, Decimal)):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        negative = value < 0
        if len(sections) >= 2 and negative:
            tokens, minus = _tokenize(sections[1]), False
        elif len(sections) >= 3 and value == 0:
            tokens, minus = _tokenize(sections[2]), False
        else:
            tokens, minus = _tokenize(sections[0]), negative
        if any(k == "ch" and t == "@" for k, t in tokens) and not any(
            k == "ch" and t in "0#?" for k, t in tokens
        ):
            return format_general(value)
        shown = value if (minus or not negative) else abs(value)
        if _is_general(tokens):
            return format_general(shown)
        # "General" mixed with literals, e.g. General"件"
        joined = "".join(t for k, t in tokens if k == "ch").lower()
        if "general" in joined or "標準" in joined:
            out: list[str] = []
            buf = ""
            done = False
            for kind, t in tokens:
                if kind == "ch":
                    buf += t
                    if not done and (buf.lower().endswith("general") or buf.endswith("標準")):
                        out.append(format_general(shown))
                        done = True
                else:
                    out.append(t)
            return "".join(out)
        return _format_number(value, tokens, minus)

    return str(value)
