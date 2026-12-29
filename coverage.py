import csv
import re

V = "calls|invokes|depends on|uses|injects|extends|inherits|implements|routes to|imports|references"
N = r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
P = re.compile(rf"({N})\s+({V})\s+({N})", re.I)

with open("evaluation_frozen/blind_annotation_sheet.csv", encoding="utf-8-sig") as f:
    rows = list(csv.DictReader(f))

texts = [r["claim_text"] for r in rows]
print("total", len(texts))
print("as written", sum(bool(P.search(t)) for t in texts))
print("without backticks", sum(bool(P.search(t.replace("`", ""))) for t in texts))
print("missing source_file_shown", sum(not r.get("source_file_shown", "").strip() for r in rows))
