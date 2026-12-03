"""Explicit scalar conversion for collection mapping; no expressions/eval.

Strict mode retains the existing target projection contract. Coercion is an
operator choice and never rounds decimals, invents timezone or truncates text.
"""
import math
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation


def convert_scalar(value, kind):
    if kind == 'text':
        if isinstance(value, str):
            return value
        if isinstance(value, bool):
            return 'true' if value else 'false'
        if type(value) is int or isinstance(value, Decimal) and value.is_finite() or type(value) is float and math.isfinite(value):
            return str(value)
        raise ValueError()
    if kind == 'integer':
        if type(value) is int:
            return value
        if isinstance(value, str) and re.fullmatch(r'[+-]?[0-9]+', value) and len(value) <= 21:
            return int(value)
        raise ValueError()
    if kind == 'boolean':
        if type(value) is bool:
            return value
        if type(value) is int and value in (0, 1):
            return bool(value)
        if isinstance(value, str) and value.casefold() in {'true', 'false', '1', '0'}:
            return value.casefold() in {'true', '1'}
        raise ValueError()
    # Decimal and timezone-aware ISO timestamp already have explicit parsing in
    # the legacy target validator; conversion does not broaden those contracts.
    return value


def project_scalar(column, value):
    if value is None and column.default_enabled:
        value = column.default_value
    if value is None:
        if not column.nullable:
            raise ValueError('采集记录缺少非空目标字段，未写入本批数据。')
        return None
    try:
        if column.conversion == 'coerce':
            value = convert_scalar(value, column.type)
        if column.type == 'text':
            if not isinstance(value, str) or '\x00' in value or len(value.encode('utf-16-le')) // 2 > column.max_length:
                raise ValueError()
        elif column.type == 'integer':
            if type(value) is not int or not -(2**63) <= value < 2**63:
                raise ValueError()
        elif column.type == 'boolean':
            if type(value) is not bool:
                raise ValueError()
            value = int(value)
        elif column.type == 'decimal':
            if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
                raise ValueError()
            number = Decimal(str(value))
            if not number.is_finite() or abs(number) >= Decimal('1e20'):
                raise ValueError()
            quantized = number.quantize(Decimal('0.00000001'))
            if quantized != number:
                raise ValueError()
            value = format(quantized, 'f')
        elif column.type == 'timestamp':
            if not isinstance(value, str):
                raise ValueError()
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError()
            value = parsed.astimezone(UTC).isoformat(timespec='microseconds')
    except (ValueError, TypeError, InvalidOperation, OverflowError, UnicodeError):
        raise ValueError('采集字段类型、长度或精度不符合目标契约；不会截断、舍入或猜测时区，请核对显式转换和默认值。') from None
    return value
