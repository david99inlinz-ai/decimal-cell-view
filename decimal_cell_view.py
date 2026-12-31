import argparse
import io
import json
import re
import struct
import sys
from collections import Counter

MAX_DIGITS = 4096
MAX_BYTES = 8192
PLAIN = re.compile(r"([+-]?)([0-9]+(?:\.[0-9]+)?|\.[0-9]+)")
EXPONENT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)[Ee][+-]?[0-9]+")


class CellIssue(ValueError):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def text_value(token):
    match = PLAIN.fullmatch(token)
    if not match:
        if token in {"NaN","Infinity","+Infinity","-Infinity"} or EXPONENT.fullmatch(token):
            raise CellIssue("unsupported","nonfinite_or_exponent_text")
        raise CellIssue("invalid","expected_plain_decimal")
    sign, digits = match.groups()
    if len(digits.replace(".","")) > MAX_DIGITS:
        raise CellIssue("unsupported","display_digit_limit")
    return sign + ("0" if digits.startswith(".") else "") + digits


def binary_value(data):
    if len(data) < 8:
        raise CellIssue("invalid","numeric_header_or_length")
    count,weight,sign,scale = struct.unpack_from(">HhHH",data)
    if len(data) != 8 + 2*count:
        raise CellIssue("invalid","numeric_header_or_length")
    if sign in (0xC000,0xD000,0xF000):
        raise CellIssue("unsupported","nonfinite_numeric")
    if sign not in (0,0x4000):
        raise CellIssue("invalid","numeric_sign")
    groups = {}
    for i,(value,) in enumerate(struct.iter_unpack(">H",data[8:])):
        if value >= 10000:
            raise CellIssue("invalid","numeric_digit_group")
        if value:
            groups[weight-i] = value
    top = max([k for k in groups if k>=0],default=0)
    integer_digits = len(str(groups.get(top,0))) + 4*top
    if integer_digits + scale > MAX_DIGITS:
        raise CellIssue("unsupported","display_digit_limit")
    whole = str(groups.get(top,0)) + "".join(f"{groups.get(k,0):04d}" for k in range(top-1,-1,-1))
    fractional_groups = (scale+3)//4
    if any(k < -fractional_groups for k in groups):
        raise CellIssue("invalid","nonzero_digits_beyond_scale")
    fraction = "".join(f"{groups.get(-k,0):04d}" for k in range(1,fractional_groups+1))
    if fraction[scale:].strip("0"):
        raise CellIssue("invalid","nonzero_digits_beyond_scale")
    prefix = "-" if sign==0x4000 and groups else ""
    return prefix + whole + ("."+fraction[:scale] if scale else "")


def convert(encoding, data, text_fallback):
    if encoding=="null":
        if data is not None:
            raise CellIssue("invalid","null_cell_has_data")
        return None,"explicit_null"
    if encoding not in ("text","numeric_hex"):
        raise CellIssue("unsupported","unsupported_encoding")
    if not isinstance(data,str):
        raise CellIssue("invalid","expected_string_data")
    if encoding=="text":
        return text_value(data),"decimal_text"
    if len(data)>2*MAX_BYTES:
        raise CellIssue("unsupported","cell_byte_limit")
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2})+",data):
        raise CellIssue("invalid","expected_hex_byte_pairs")
    raw = bytes.fromhex(data)
    try:
        return binary_value(raw),"numeric_binary"
    except CellIssue as error:
        if text_fallback and error.status=="invalid" and raw.isascii():
            candidate = raw.decode("ascii")
            if PLAIN.fullmatch(candidate):
                return text_value(candidate),"decimal_text_fallback"
        raise


def inspect_cell(row, *, text_fallback=False):
    if not isinstance(row,dict) or not {"id","encoding"}<=row.keys()<= {"id","encoding","data","observed"}:
        raise ValueError("expected id, encoding, optional data and observed")
    if not isinstance(row["id"],str) or not row["id"].strip() or not isinstance(row["encoding"],str):
        raise ValueError("supply a nonblank string ID and a string encoding")
    if "observed" in row and row["observed"] is not None and not isinstance(row["observed"],str):
        raise ValueError("observed must be display text or JSON null")
    result: dict[str, str | None] = {"id":row["id"],"input_encoding":row["encoding"]}
    try:
        value,method = convert(row["encoding"],row.get("data"),text_fallback)
    except CellIssue as error:
        result.update(status=error.status,reason=error.reason,comparison="not_comparable")
    else:
        result.update(status="sql_null" if value is None else "value",value=value,decoded_as=method)
        if "observed" not in row:
            comparison = "unobserved"
        elif row["observed"]==value:
            comparison = "match"
        elif row["observed"] is None:
            comparison = "value_displayed_as_null"
        elif value is None:
            comparison = "null_displayed_as_value"
        else:
            comparison = "display_text_mismatch"
        result["comparison"] = comparison
    if "observed" in row:
        result["observed"] = row["observed"]
    return result


def unique_keys(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def audit(stream, *, text_fallback=False):
    seen,rows = set(),[]
    statuses,comparisons = Counter(),Counter()
    for lineno,line in enumerate(stream,1):
        if not line.strip():
            continue
        try:
            row = inspect_cell(json.loads(line,object_pairs_hook=unique_keys),text_fallback=text_fallback)
            if row["id"] in seen:
                raise ValueError("duplicate row ID")
        except ValueError as error:
            raise ValueError(f"line {lineno}: {error}") from error
        seen.add(row["id"])
        rows.append(row)
        statuses[row["status"]] += 1
        comparisons[row["comparison"]] += 1
    return {"format":"decimal-cell-view/v1","rows":rows,"summary":{
        "total":len(rows),"statuses":dict(statuses),"comparisons":dict(comparisons)}}


def main(argv=None):
    parser=argparse.ArgumentParser(description="Read explicit decimal scalar cells as JSON Lines on stdin; report exact display values.")
    parser.add_argument("--text-fallback",action="store_true",help="also accept complete decimal text inside a numeric_hex cell")
    parser.add_argument("--strict",action="store_true",help="exit 3 on invalid/unsupported cells or observed mismatches")
    args=parser.parse_args(argv)
    try:
        if isinstance(sys.stdin,io.TextIOWrapper):
            sys.stdin.reconfigure(encoding="utf-8-sig",newline="")
        report=audit(sys.stdin,text_fallback=args.text_fallback)
    except (ValueError,OSError,RecursionError) as error:
        print(f"error: {error}",file=sys.stderr)
        return 2
    print(json.dumps(report,indent=2,ensure_ascii=True))
    findings=any(row["status"] in ("invalid","unsupported") or row["comparison"] not in ("match","unobserved")
                 for row in report["rows"])
    return 3 if args.strict and findings else 0


if __name__=="__main__":
    sys.exit(main())
