import io
import json
import random
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from decimal_cell_view import audit, inspect_cell


TEXTS = ["0","0.000","12345.670","20.00","-0.003","-.0070","+42","123456789012345678901234567890.0100"]
EXPECTED = [*TEXTS[:5],"-0.0070",*TEXTS[6:]]
ROOT = Path(__file__).parent


class CellTests(unittest.TestCase):
    def test_eight_plain_text_values(self):
        for text,want in zip(TEXTS,EXPECTED):
            with self.subTest(text=text):
                row=inspect_cell({"id":"one","encoding":"text","data":text,"observed":want})
                self.assertEqual((row["status"],row["value"],row["comparison"]),("value",want,"match"))

    def test_compatibility_and_five_binary_controls_plus_null(self):
        lines=(ROOT/"examples"/"fourteen.jsonl").read_text(encoding="utf8")
        strict=audit(io.StringIO(lines))
        compat=audit(io.StringIO(lines),text_fallback=True)
        self.assertEqual(strict["summary"]["statuses"],{"invalid":8,"value":5,"sql_null":1})
        self.assertEqual(compat["summary"]["statuses"],{"value":13,"sql_null":1})
        self.assertEqual(compat["summary"]["comparisons"],{"value_displayed_as_null":8,"match":6})
        self.assertEqual([r["value"] for r in compat["rows"][:8]],EXPECTED)
        for row in strict["rows"][:8]:
            self.assertNotIn("value",row)
        self.assertEqual(strict["rows"][8:],compat["rows"][8:])
        self.assertEqual([r["value"] for r in compat["rows"][8:]],["12345.670","20.00","-0.003","0.000",TEXTS[-1],None])

    def test_independent_binary_decimal_reference(self):
        rng=random.Random(16150)
        for _ in range(150):
            count=rng.randint(1,6)
            groups=[rng.randrange(10000) for _ in range(count)]
            weight=rng.randint(-3,count+2)
            scale=4*max(0,count-1-weight)
            neg=bool(rng.getrandbits(1))
            raw=struct.pack(">HhHH",count,weight,0x4000 if neg else 0,scale)+struct.pack(f">{count}H",*groups)
            coefficient=sum(d*10000**(count-i-1) for i,d in enumerate(groups))*10000**max(0,weight-count+1)
            digits=str(coefficient).zfill(scale+1)
            number=(digits[:-scale]+"."+digits[-scale:]) if scale else digits
            expected=("-" if neg and coefficient else "")+number
            row=inspect_cell({"id":"val","encoding":"numeric_hex","data":raw.hex()})
            self.assertEqual(row["value"],expected)

    def test_statuses_and_unobserved(self):
        def inspect(encoding,data):
            return inspect_cell({"id":"one","encoding":encoding,"data":data})
        self.assertEqual(inspect("text","1e3")["status"],"unsupported")
        self.assertEqual(inspect("text","n/a")["status"],"invalid")
        self.assertEqual(inspect("text","NaN")["status"],"unsupported")
        self.assertEqual(inspect("text","0")["comparison"],"unobserved")
        r=inspect_cell({"id":"one","encoding":"text","data":"20.00","observed":"20"})
        self.assertEqual(r["comparison"],"display_text_mismatch")
        r=inspect_cell({"id":"one","encoding":"null","observed":"NULL"})
        self.assertEqual(r["comparison"],"null_displayed_as_value")

    def test_limits_and_named_ids(self):
        for row,expected in [({"encoding":"text","data":"1"*4097},"unsupported"),
                             ({"encoding":"text","data":"0."+"0"*4095},"value"),
                             ({"encoding":"null","data":"0"},"invalid"),
                             ({"encoding":"custom","data":"0"},"unsupported")]:
            self.assertEqual(inspect_cell({"id":"cell",**row})["status"],expected)
        with self.assertRaises(ValueError):
            audit(io.StringIO('{"id":"same","encoding":"null"}\n'*2))

    def test_stdin_cli_and_exit_codes(self):
        cmd=[sys.executable,"-B",str(ROOT/"decimal_cell_view.py")]
        data=(ROOT/"examples"/"fourteen.jsonl").read_bytes()
        def run(flags,payload):
            return subprocess.run([*cmd,*flags],input=payload,capture_output=True)
        r=run(["--text-fallback"],data)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(len(json.loads(r.stdout)["rows"]),14)
        self.assertEqual(run(["--strict","--text-fallback"],data).returncode,3)
        single=json.dumps({"id":"示例","encoding":"text","data":"0","observed":"0"},ensure_ascii=False).encode("utf-8-sig")
        self.assertEqual(run(["--strict"],single).returncode,0)
        self.assertEqual(run([],b"{}\n").returncode,2)


if __name__=="__main__":
    unittest.main()
