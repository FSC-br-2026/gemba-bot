#!/usr/bin/env python3
"""Headsets da KaBuM que funcionam no PlayStation, no Xbox ou no Nintendo Switch (usado por ofertas.py).

Têm lugar próprio no canal, com limite por dia: não tomam a vez dos jogos nem enchem o grupo.
Ajustes em config/ofertas.json, chave "headsets".
"""
import re
from datetime import datetime, timedelta

import selecao

GRUPO = "Headsets"
PADRAO = {
    "ativo": True,
    "departamento": "perifericos/headset-gamer",
    "desconto_pct": 30,       # desconto mínimo da loja
    "max_por_dia": 3,
    "intervalo_min": 300,     # entre um headset e outro
    "folga_min": 60,          # depois de qualquer outro post
    "repetir_dias": 7,
}


def config(cfg):
    return {**PADRAO, **(cfg.get("headsets") or {})}


def compatibilidade(nome):
    """Texto da compatibilidade com PlayStation/Xbox/Nintendo escrita no nome do produto, ou None."""
    n = nome.lower()
    aparelhos = [a for a, p in (("PlayStation", r"playstation|\bps ?[45]?\b|\bps[45]"), ("Xbox", r"xbox"), ("Nintendo Switch", r"switch|nintendo"))
                 if re.search(p, n)]
    if aparelhos:
        return "Compatível com " + " e ".join(filter(None, [", ".join(aparelhos[:-1]), aparelhos[-1]]))
    if re.search(r"\bconsoles?\b", n):
        return "Compatível com consoles"
    if re.search(r"\bp3\b", n) or (re.search(r"3[.,]5 ?mm", n) and not re.search(r"\bp2\b", n)):
        return "Conexão P3 (3,5 mm), a mesma dos controles de PS4, PS5 e Xbox e do Switch"
    return None


def valido(it):
    n = it["nome"].lower()
    return (it["disponivel"] and it["preco"] > 0 and it["vendedor"].strip().lower().startswith("kabum")
            and "headset" in it["categoria"].lower() and n.startswith("headset")
            and not re.search(r"\b(kit|usado|recondicionado)\b", n) and compatibilidade(n) is not None)


def nome_do_post(nome):
    """Marca e modelo, sem a ficha técnica: cores diferentes do mesmo headset contam como o mesmo."""
    return re.split(r",|\s-\s|\s(?:para|for)\s", nome)[0].strip()


def avaliar(it, precos, hoje, cfg):
    """% de desconto da loja, ou None. Com histórico, exige também o menor preço dos últimos 30 dias."""
    if it["de"] <= 0:
        return None
    antes = selecao.precos_da_janela(precos, hoje, selecao.config(cfg))
    if antes and it["preco"] > min(antes):
        return None
    nota = round(100 * (1 - it["preco"] / it["de"]), 1)
    return nota if nota >= config(cfg)["desconto_pct"] else None


def eh_headset(chave):
    return chave.startswith("headset-")


def escolher(candidatos, enviados, fila, agora, cfg, chave_de):
    """[o melhor headset que pode sair agora] ou []. chave_de(it) devolve a chave do post."""
    c = config(cfg)
    if fila or not candidatos:
        return []
    quando = {k: datetime.fromisoformat(v["quando"]) for k, v in enviados.items()}
    meus = {k: q for k, q in quando.items() if eh_headset(k)}
    if quando and agora - max(quando.values()) < timedelta(minutes=c["folga_min"]):
        return []
    if meus and agora - max(meus.values()) < timedelta(minutes=c["intervalo_min"]):
        return []
    if sum(q.date() == agora.date() for q in meus.values()) >= c["max_por_dia"]:
        return []
    recentes = {selecao.familia(k) for k, q in meus.items() if agora - q < timedelta(days=c["repetir_dias"])}
    livres = [it for it in candidatos if selecao.familia(chave_de(it)) not in recentes]
    return [max(livres, key=lambda it: it["nota"])] if livres else []
