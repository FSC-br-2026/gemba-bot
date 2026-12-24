#!/usr/bin/env python3
"""Cupons da KaBuM liberados para afiliados, pela API oficial da Awin (Minhas Ofertas).

A KaBuM só paga comissão de venda com cupom que a Awin enviou aos afiliados. Esta lista mostra quais são.
Credencial no segredo do GitHub: AWIN_TOKEN (sem ele, a consulta é pulada).
"""
import json, os, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://api.awin.com/publisher/{}/promotions"


FOLGA_MIN = 60  # um post pode esperar até 1 h na fila: cupom que vence antes disso fica de fora


def lista_de_ofertas(resposta):
    """Formato estranho vira erro, nunca "nenhum cupom"."""
    if isinstance(resposta, dict) and isinstance(resposta.get("data"), list):
        return resposta["data"]
    raise ValueError("resposta sem a lista de ofertas (campo data)")


def na_validade(cupom, agora=None):
    """As datas da Awin vêm em UTC (2026-12-31T23:59:00+00:00). Sem data de fim legível, não vale."""
    try:
        fim = datetime.strptime(cupom["fim"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return False
    return fim > (agora or datetime.now(timezone.utc)) + timedelta(minutes=FOLGA_MIN)


def buscar(token, publisher, anunciante):
    """{código: {titulo, termos, fim, exclusivo}} dos cupons ativos do anunciante."""
    saida, pagina = {}, 1
    while pagina <= 10:
        corpo = {"filters": {"advertiserIds": [int(anunciante)], "membership": "joined",
                             "status": "active", "type": "voucher"},
                 "pagination": {"page": pagina, "pageSize": 200}}
        req = urllib.request.Request(URL.format(publisher), data=json.dumps(corpo).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            dados = lista_de_ofertas(json.loads(r.read().decode()))
        for o in dados:
            v = o.get("voucher") or {}
            if v.get("code"):
                saida[v["code"].strip().upper()] = {"titulo": o.get("title", ""), "termos": o.get("terms", ""),
                                                    "fim": o.get("endDate", ""), "exclusivo": bool(v.get("exclusive")),
                                                    "url": o.get("url", "")}
        if len(dados) < 200:
            break
        pagina += 1
    return saida


def avisar_falha(erro, guardado, base):
    """Avisa o Clayton no Telegram (1 vez por dia) se o token venceu ou se a lista está sem atualizar há 6 horas."""
    recusado = getattr(erro, "code", None) in (401, 403)
    if not recusado and time.time() - guardado.get("quando", 0) < 6 * 3600:
        return
    bot, admin = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_ADMIN_ID")
    if not bot or not admin or time.time() - base.ler_json("aviso_awin.json", {}).get("quando", 0) < 86400:
        return
    motivo = "A Awin recusou o token: ele deve ter vencido." if recusado else f"A Awin não está respondendo ({erro})."
    texto = (f"⚠️ {motivo}\nSem a lista da Awin, as ofertas da KaBuM saem sem cupom."
             + ("\n\n1. Crie outro token (Personal Access Token): "
                "https://app.awin.com/pt/user/(home//drawer:settings/api-credentials)\n"
                "2. Troque o valor do segredo AWIN_TOKEN: "
                "https://github.com/FSC-br-2026/gemba-bot/settings/secrets/actions/AWIN_TOKEN" if recusado else ""))
    try:
        req = urllib.request.Request(f"https://api.telegram.org/bot{bot}/sendMessage",
                                     data=json.dumps({"chat_id": admin, "text": texto,
                                                      "disable_web_page_preview": True}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=20).close()
        base.salvar_json("aviso_awin.json", {"quando": int(time.time())})
    except Exception as e:  # noqa
        print(f"[awin] aviso no Telegram falhou: {type(e).__name__}", file=sys.stderr)


def paginas(liberados, base):
    """Páginas de produtos dos cupons liberados (ex.: promocao/PLAY150), no máximo 1 vez por hora."""
    if not liberados or time.time() - base.ler_json("awin_paginas.json", {}).get("quando", 0) < 3600:
        return []
    base.salvar_json("awin_paginas.json", {"quando": int(time.time())})
    urls = {v.get("url", "").split("?")[0] for v in liberados.values()}
    inicio = "https://www.kabum.com.br/"
    return sorted(u[len(inicio):] for u in urls if u.startswith(inicio + "promocao/"))


def cupons(cfg, base):
    """Cupons liberados e na validade (lista guardada em cupons_awin.json por 1 hora) ou None se não der para saber."""
    token = os.environ.get("AWIN_TOKEN", "").strip()
    if not token or not cfg.get("awin_affid"):
        return None
    guardado = base.ler_json("cupons_awin.json", {})
    if time.time() - guardado.get("quando", 0) < 3600:
        return {c: v for c, v in guardado["cupons"].items() if na_validade(v)}
    try:
        achados = buscar(token, cfg["awin_affid"], cfg["awin_kabum_mid"])
    except Exception as e:  # noqa
        print(f"[awin] consulta falhou: {e}", file=sys.stderr)
        avisar_falha(e, guardado, base)
        return {c: v for c, v in guardado["cupons"].items() if na_validade(v)} if "cupons" in guardado else None
    base.salvar_json("cupons_awin.json", {"quando": int(time.time()), "cupons": achados})
    exclusivos = [c for c, v in achados.items() if v["exclusivo"]]
    print(f"[awin] {len(achados)} cupons da KaBuM liberados: {', '.join(achados) or 'nenhum'}"
          + (f" (exclusivos do canal: {', '.join(exclusivos)})" if exclusivos else ""))
    return {c: v for c, v in achados.items() if na_validade(v)}
