"""Run the Android Java editor against the same golden cases as desktop."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
cases = json.loads((root / "tests/fixtures/appraisal_style_v020.json").read_text(encoding="utf-8"))
java_home = Path(os.environ["JAVA_HOME"])
literal = lambda value: json.dumps(value, ensure_ascii=False)
statements = []
for case in cases:
    statements.append(
        f'if (!AppraisalStyle.clean({literal(case["input"])}).equals({literal(case["expected"])})) '
        f'throw new AssertionError({literal(case["name"])} + ": " + AppraisalStyle.clean({literal(case["input"])}));'
    )
source = 'package cn.zhigeng.brief; public final class StyleCases { public static void main(String[] args) {' + "\n".join(statements) + '} }'
with tempfile.TemporaryDirectory(prefix="ZhiGeng-style-") as folder:
    path = Path(folder)
    (path / "StyleCases.java").write_text(source, encoding="utf-8")
    subprocess.run([str(java_home / "bin/javac.exe"), "-encoding", "UTF-8", "-d", folder,
                    str(root / "android/src/cn/zhigeng/brief/AppraisalStyle.java"), str(path / "StyleCases.java")], check=True)
    subprocess.run([str(java_home / "bin/java.exe"), "-cp", folder, "cn.zhigeng.brief.StyleCases"], check=True)
print(f"Android appraisal style: {len(cases)} shared golden cases passed.")
