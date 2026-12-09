#!/bin/bash
# Grava os dados na branch "estado" sem acumular histórico (um único commit, sobrescrito)
cd "$(dirname "$0")/dados" || exit 0
git add -A
if git rev-parse -q --verify HEAD >/dev/null; then git commit -q --amend -m "estado do bot"; else git commit -q -m "estado do bot"; fi
git push -q --force origin estado
