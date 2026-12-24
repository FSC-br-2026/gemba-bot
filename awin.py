#!/usr/bin/env python3
"""Cupons da KaBuM liberados para afiliados, pela API oficial da Awin (Minhas Ofertas).

A KaBuM só paga comissão de venda com cupom que a Awin enviou aos afiliados. Esta lista mostra quais são.
Credencial no segredo do GitHub: AWIN_TOKEN (sem ele, a consulta é pulada).
"""
import json, os, sys, time, urllib.request

URL = "https://api.awin.com/publisher/{}/promotions"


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
            dados = json.loads(r.read().decode()).get("data") or []
        for o in dados:
            v = o.get("voucher") or {}
            if v.get("code"):
                saida[v["code"].strip().upper()] = {"titulo": o.get("title", ""), "termos": o.get("terms", ""),
                                                    "fim": o.get("endDate", ""), "exclusivo": bool(v.get("exclusive"))}
        if len(dados) < 200:
            break
        pagina += 1
    return saida


def cupons(cfg, base):
    """Cupons liberados (guardados em cupons_awin.json por 1 hora) ou None se não der para saber."""
    token = os.environ.get("AWIN_TOKEN", "").strip()
    if not token or not cfg.get("awin_affid"):
        return None
    guardado = base.ler_json("cupons_awin.json", {})
    if time.time() - guardado.get("quando", 0) < 3600:
        return guardado["cupons"]
    try:
        achados = buscar(token, cfg["awin_affid"], cfg["awin_kabum_mid"])
    except Exception as e:  # noqa
        print(f"[awin] consulta falhou: {e}", file=sys.stderr)
        return guardado.get("cupons")
    base.salvar_json("cupons_awin.json", {"quando": int(time.time()), "cupons": achados})
    exclusivos = [c for c, v in achados.items() if v["exclusivo"]]
    print(f"[awin] {len(achados)} cupons da KaBuM liberados: {', '.join(achados) or 'nenhum'}"
          + (f" (exclusivos do canal: {', '.join(exclusivos)})" if exclusivos else ""))
    return achados
