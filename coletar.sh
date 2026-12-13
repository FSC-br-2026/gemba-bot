#!/bin/bash
# Uma coleta: busca ofertas, gera artes só das novas e limpa posts com mais de 1 dia.
cd "$(dirname "$0")"
cp config/ofertas.json dados/config.json
python3 ofertas.py dados || echo "coleta falhou, seguindo com a fila atual"
python3 - <<'PY'
import os, shutil, datetime
lim = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
base = "dados/posts"
for d in (os.listdir(base) if os.path.isdir(base) else []):
    if d[:10] < lim:
        shutil.rmtree(os.path.join(base, d))
PY
rm -f dados/mensagem_*.txt
