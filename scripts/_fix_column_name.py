from pathlib import Path
import re

pat = re.compile(
    r'\{row\["COLUMN_NAME"\] for row in db\.execute\(\s*'
    r'"SELECT COLUMN_NAME FROM INFORMATION_SCHEMA\.COLUMNS WHERE TABLE_NAME=\'(\w+)\'"\s*'
    r'\)\.fetchall\(\)\}',
    re.S,
)
pat2 = re.compile(
    r"\{row\['COLUMN_NAME'\] for row in db\.execute\(\s*"
    r"'SELECT COLUMN_NAME FROM INFORMATION_SCHEMA\.COLUMNS WHERE TABLE_NAME=\"?\'?(\w+)\'?\"?'\s*"
    r"\)\.fetchall\(\)\}",
    re.S,
)

for path in Path("app/api/v1").glob("*.py"):
    text = path.read_text(encoding="utf-8")
    matches = list(pat.finditer(text)) + list(pat2.finditer(text))
    if not matches and "COLUMN_NAME" in text:
        # show nearby snippets for manual review
        for i, line in enumerate(text.splitlines()):
            if "COLUMN_NAME" in line and "for row" in line:
                print(f"UNMATCHED {path}:{i+1}: {line.strip()[:100]}")
        continue
    if not matches:
        continue
    new_text = pat.sub(r"table_columns(db, '\1')", text)
    new_text = pat2.sub(r"table_columns(db, '\1')", new_text)
    if "from app.core.org_scope import table_columns" not in new_text and "table_columns(" in new_text:
        if "from app.core.org_scope import" in new_text:
            new_text = new_text.replace(
                "from app.core.org_scope import ",
                "from app.core.org_scope import table_columns, ",
                1,
            )
        else:
            lines = new_text.splitlines(True)
            out = []
            inserted = False
            for line in lines:
                out.append(line)
                if not inserted and (line.startswith("from app.") or line.startswith("import ")):
                    # wait until end of import block
                    continue
            # simpler: insert after last import
            out = []
            last_import = -1
            for i, line in enumerate(lines):
                if line.startswith("from ") or line.startswith("import "):
                    last_import = i
            for i, line in enumerate(lines):
                out.append(line)
                if i == last_import:
                    out.append("from app.core.org_scope import table_columns\n")
            new_text = "".join(out)
    path.write_text(new_text, encoding="utf-8")
    print(f"{path}: {len(matches)} fixed")
