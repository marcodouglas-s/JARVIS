"""Roda todos os testes:  .venv312\\Scripts\\python.exe testes\\rodar.py"""

import subprocess
import sys

from pathlib import Path

PASTA = Path(__file__).resolve().parent
falhas = 0

# Um processo para cada arquivo: os cenários trocam o microfone por um de teste
for arquivo in ("test_partes.py", "test_cenarios.py"):
    print(f"\n=== {arquivo}")
    falhas += subprocess.run(
        [sys.executable, "-m", "unittest", "-v", "-b", arquivo], cwd=PASTA
    ).returncode != 0

print("\nTudo certo." if not falhas else "\nHá falhas acima.")
sys.exit(falhas)
