# Decimal Cell View

Inspect decimal scalar values offline and compare them with a recorded display. Each input row declares whether its value is decimal text, a PostgreSQL NUMERIC scalar represented in hex, or SQL NULL. Conversion errors and unsupported values remain visible as distinct states. A valid number never becomes a null value merely because the selected conversion failed.

## Run

Python 3.10+ and the standard library are sufficient. The command reads UTF-8 JSON Lines from standard input and writes one JSON report to standard output. It accepts no database connection, path to an attachment, query, endpoint or credentials.

```sh
python decimal_cell_view.py < examples/fourteen.jsonl
python decimal_cell_view.py --text-fallback --strict < examples/fourteen.jsonl
python -m unittest -v test_decimal_cell_view
```

In PowerShell, `Get-Content -Raw examples/fourteen.jsonl | python decimal_cell_view.py --text-fallback` runs the same ASCII-only example.

The example models a previous display: eight text-bearing scalar cells were shown as NULL, five standard binary values displayed correctly, and one cell was genuinely absent. Without fallback the eight cells are reported as invalid binary values. With fallback the report contains **13 values and one SQL NULL**; all eight discrepancies are marked `value_displayed_as_null`. Strict mode exits 3 for those findings. The CLI does not open a database or infer anything about its contents.

## Input and output

```json
{"id":"price","encoding":"text","data":"12345.670","observed":null}
{"id":"scale","encoding":"numeric_hex","data":"00010000000000020014","observed":"20.00"}
{"id":"absent","encoding":"null","observed":null}
```

- `id` is a unique, nonblank string. Input order is retained. `observed` is optional: a string represents the recorded display text, JSON null represents a reported SQL NULL, and omission means no comparison is available. Blank lines are ignored.
- `text` accepts finite ordinary ASCII decimal strings, including a leading sign and a fractional form such as `-.0070`. That form displays as `-0.0070`; trailing zeros, large magnitudes and explicit signs in ordinary text are retained. Exponential notation and nonfinite values are outside the supported display domain.
- `numeric_hex` accepts one scalar's data only, encoded as unspaced hex byte pairs. It reads the finite base-10,000 digit groups, signed weight, sign and decimal scale. It fills implied groups with zeros and preserves the declared scale. No float conversion or rounding occurs. The scalar limit is 8192 bytes and the display limit is 4096 decimal digits.
- `--text-fallback` explicitly allows a hex cell rejected by the binary parser to be interpreted as complete plain ASCII decimal text. A successful result is labelled `decimal_text_fallback`. Valid binary takes precedence. Unsupported nonfinite binary values are not reinterpreted.
- `null` requires absent or null `data`. It produces `status: sql_null` and `value: null`. Invalid and unsupported cells instead carry a reason, omit the value field and are marked `not_comparable`.

The report includes ordered rows, status counts and comparison counts. Comparison is exact display-text equality: `20` and `20.00` differ. A quoted string `"NULL"` is also different from JSON null. Exit 0 means the report was produced, 2 means an invalid input record or CLI usage, and 3 means strict mode found a bad cell or display mismatch. Unobserved valid cells do not fail strict mode. The report is kept in memory and includes the supplied IDs and values. For Python callers, `inspect_cell(row, text_fallback=False)` handles one record and `audit(stream, text_fallback=False)` handles a text stream.

## Origin and verification

[zdxzqwz's dbx report #16150](https://github.com/t8y2/dbx/issues/16150) describes missing display values for `numeric(12,3)` in openGauss-lite 7.0.0-RC1. The [pinned dbx converter](https://github.com/t8y2/dbx/blob/ed632300ce3b756c744bec23570fd350c47206d9/crates/dbx-driver-postgres/src/postgres.rs#L413-L436) expects binary NUMERIC data; the [row display branch](https://github.com/t8y2/dbx/blob/ed632300ce3b756c744bec23570fd350c47206d9/crates/dbx-driver-postgres/src/postgres.rs#L1389-L1391) maps a conversion error to JSON null. [Evvvvvvvan's PR #18565](https://github.com/t8y2/dbx/pull/18565) adds a plain-decimal fallback at [75c7361f](https://github.com/t8y2/dbx/commit/75c7361fc73f308a36ddb271e627f440360bdde7).

In a separate local Rust 1.95.0 check, the original numeric conversion and display branches received eight ordinary text payloads. The pinned version produced null for all eight; the PR preserved all eight values. Five valid binary controls and one absent value agreed on both revisions. Row access and JSON values were represented by minimal stand-ins. The independent Python tests repeat those cases and check 150 generated binary scalars against a separate integer-coefficient reference.

The actual openGauss cell representation and the reporter's environment have not been observed here. These tests demonstrate a conditional display error; they do not establish physical data loss. This tool does not implement a client driver, query execution, array decoding or a universal database export format. The Python code was written separately and contains no dbx or PR code.

[Apache-2.0 license](LICENSE) · [dbx upstream license](https://github.com/t8y2/dbx/blob/ed632300ce3b756c744bec23570fd350c47206d9/LICENSE)
