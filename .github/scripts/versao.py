"""Lê a versão do checkcel.py e, com --notas, imprime a seção dessa versão do NOVIDADES.md."""
import re
import sys

src = open("checkcel.py", encoding="utf-8").read()
ver = re.search(r'^VERSION = "([^"]+)"', src, re.M).group(1)
if "--notas" not in sys.argv:
    print(ver)
    sys.exit()
try:
    txt = open("NOVIDADES.md", encoding="utf-8").read()
except OSError:
    txt = ""
m = re.search(r"^## " + re.escape(ver) + r"\b.*?\n(.*?)(?=^## |\Z)", txt, re.M | re.S)
sys.stdout.reconfigure(encoding="utf-8")
print(m.group(1).strip() if m else f"CheckCel {ver}")
