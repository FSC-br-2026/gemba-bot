#!/usr/bin/env python3
"""Mercado Livre pela API oficial (api.mercadolibre.com).

O site e a busca pública bloqueiam robôs (403), então usamos o app do Clayton
(developers.mercadolivre.com.br): token de aplicativo (client_credentials) + "mais vendidos"
de Games por categoria (/highlights) + preço do catálogo (/products).
Credenciais nos segredos do GitHub: ML_CLIENT_ID e ML_CLIENT_SECRET (sem elas, o ML é pulado).
Afiliado e limites em config/ofertas.json, chave "mercadolivre": matt_word e matt_tool vêm da URL
de um link gerado no painel de afiliados. Sem eles, o ML só alimenta o histórico de preços.
"""
import json, os, re, sys, time, urllib.parse, urllib.request

# A busca pública e as páginas do site bloqueiam robôs (403), então usamos a API com o app do Clayton
# (developers.mercadolivre.com.br): token de aplicativo (client_credentials) + "mais vendidos" por categoria
# (/highlights) + catálogo (/products). Os endpoints de busca e de anúncio respondem 403 para token de app.
ML_API = "https://api.mercadolibre.com"
ML_GAMES = "MLB1144"  # categoria Games
_ml_token = None


def ml_get(caminho, token=None):
    req = urllib.request.Request(ML_API + caminho, headers={"Accept": "application/json", "User-Agent": "gemba-games-ofertas/1.0"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def ml_token():
    global _ml_token
    if _ml_token is None:
        cid, seg = os.environ.get("ML_CLIENT_ID", ""), os.environ.get("ML_CLIENT_SECRET", "")
        _ml_token = ""
        if cid and seg:
            corpo = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid, "client_secret": seg}).encode()
            req = urllib.request.Request(ML_API + "/oauth/token", data=corpo, headers={
                "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    _ml_token = json.loads(r.read().decode())["access_token"]
            except Exception as e:  # noqa
                print(f"[ml] não consegui o token do app: {e}", file=sys.stderr)
    return _ml_token


def ml_categorias(token, cfg, O):
    """Categoria Games e subcategorias (até 3 níveis), sem Xbox/PC. Guardado por dia em ml_categorias.json."""
    cache = O.ler_json("ml_categorias.json", {})
    if cache.get("dia") == O.HOJE and cache.get("ids"):
        return cache["ids"]
    pular = [w.lower() for w in cfg.get("pular_categorias", ["xbox", "pc", "retrô", "retro", "realidade virtual"])]
    ids, fila = [], [(cfg.get("categoria_raiz", ML_GAMES), 0)]
    while fila and len(ids) < cfg.get("max_categorias", 60):
        cid, nivel = fila.pop(0)
        try:
            c = ml_get(f"/categories/{cid}", token)
        except Exception as e:  # noqa
            print(f"[ml] categoria {cid}: {e}", file=sys.stderr)
            continue
        ids.append(cid)
        if nivel < 3:
            for f in c.get("children_categories") or []:
                if not any(re.search(r"\b" + re.escape(w) + r"\b", f["name"].lower()) for w in pular):
                    fila.append((f["id"], nivel + 1))
    if ids:
        O.salvar_json("ml_categorias.json", {"dia": O.HOJE, "ids": ids})
    return ids


ML_DIGITAL = re.compile(r"m[ií]dia digital|conta prim|conta secund|prim[áa]ria|secund[áa]ria|aluguel|\bkey\b|steam", re.I)


ML_ACESSORIO = re.compile(r"headset|fone|carregador|\bbase\b|dock|volante|c[âa]mera|mem[óo]ria|\bssd\b|\bhd\b|maleta|mouse|"
                          r"teclado|cadeira|amiibo|controle remoto|ventoinha|cooler|\bhub\b|estojo|protetor|kit acess", re.I)


def ml_grupo(nome):
    """Mesmos grupos das buscas da KaBuM, pelo nome do produto. None = fora do foco do canal."""
    n = nome.lower()
    if "xbox" in n or ML_ACESSORIO.search(n) or ML_DIGITAL.search(n) and "gift" not in n and "cartão" not in n:
        return None
    sony = re.search(r"ps5|ps4|playstation|dualsense|dualshock|psn", n)
    nin = re.search(r"nintendo|switch|joy-con|joycon|eshop", n)
    if not (sony or nin):
        return None
    if "gift card" in n or "cartão presente" in n or "cartao presente" in n or "cartão pré-pago" in n:
        return "Gift Cards"
    if n.startswith("controle") or "dualsense" in n or "joy-con" in n or "joycon" in n or "pro controller" in n:
        return "Controles PlayStation" if sony else "Controles Nintendo"
    if n.startswith("console") or (re.match(r"(sony )?playstation ?5|nintendo switch", n)
                                   and re.search(r"\b\d+ ?(gb|tb)\b", n) and not re.search(r"\bjogo\b", n)):
        return "Consoles PlayStation" if sony else "Consoles Nintendo"
    if re.search(r"ps5", n):
        return "Jogos PS5"
    if re.search(r"ps4", n):
        return "Jogos PS4"
    if nin:
        return "Jogos Nintendo Switch"
    return None


def coletar(cfg, O):
    """Mais vendidos de Games no Mercado Livre, já no formato dos itens da KaBuM."""
    token = ml_token()
    if not token:
        print("[ml] sem ML_CLIENT_ID/ML_CLIENT_SECRET: Mercado Livre fica de fora desta coleta.", file=sys.stderr)
        return []
    ids_vistos, alvos = set(), []
    for cat in ml_categorias(token, cfg, O):
        try:
            dest = ml_get(f"/highlights/MLB/category/{cat}", token)
        except Exception:  # categoria sem "mais vendidos"
            continue
        for c in dest.get("content") or []:
            if c.get("id") and c["id"] not in ids_vistos:
                ids_vistos.add(c["id"])
                alvos.append(c)
        time.sleep(0.2)
    excluir = [w.lower() for w in cfg.get("excluir_palavras", [])]
    sonda(token, alvos)
    itens, erros, seguidos = [], 0, 0
    for c in alvos[: cfg.get("max_produtos", 150)]:
        if seguidos >= 8 and not itens:
            print("[ml] 8 recusas seguidas e nenhum produto: parando o Mercado Livre nesta coleta.", file=sys.stderr)
            break
        try:
            it = ml_produto(c, token) if c.get("type") == "PRODUCT" else ml_anuncio(c["id"], token)
            seguidos = 0
        except Exception as e:  # noqa
            erros += 1
            seguidos += 1
            if erros <= 3:
                print(f"[ml] {c.get('type')} {c['id']}: {_erro(e)}", file=sys.stderr)
            it = None
        if it:
            it["grupo"] = ml_grupo(it["nome"])
            nome = it["nome"].lower()
            if it["grupo"] and it["disponivel"] and not any(w in nome for w in excluir):
                it["link_afiliado"] = link_afiliado(it["url"], cfg)
                itens.append(it)
        time.sleep(0.2)
    print(f"[ml] {len(alvos)} mais vendidos em Games, {len(itens)} no foco do canal (PS/Nintendo), {erros} sem resposta.",
          file=sys.stderr)
    return itens


def _erro(e):
    """Erro HTTP com o corpo da resposta (o ML explica ali o motivo da recusa)."""
    corpo = ""
    if hasattr(e, "read"):
        try:
            corpo = e.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa
            pass
    return f"{e} {corpo}".strip()


def sonda(token, alvos):
    """Uma linha por endpoint, para saber o que o token do app pode ler (o ML muda isso sem aviso)."""
    prod = next((c["id"] for c in alvos if c.get("type") == "PRODUCT"), None)
    item = next((c["id"] for c in alvos if c.get("type") == "ITEM"), None)
    tipos = sorted({c.get("type") for c in alvos})
    print(f"[ml] sonda: tipos nos mais vendidos = {tipos}", file=sys.stderr)
    caminhos = []
    if prod:
        caminhos += [f"/products/{prod}", f"/products/{prod}/items?limit=1"]
    if item:
        caminhos += [f"/items/{item}", f"/items?ids={item}", f"/items/bulk?ids={item}"]
    caminhos += ["/users/me", "/sites/MLB/search?category=MLB1144&limit=1"]
    for cam in caminhos:
        try:
            r = ml_get(cam, token)
            print(f"[ml] sonda {cam}: OK {json.dumps(r, ensure_ascii=False)[:120]}", file=sys.stderr)
            if cam.startswith("/products/") and isinstance(r, dict):
                precos = {k: v for k, v in r.items() if "price" in k or "buy_box" in k}
                print(f"[ml] sonda campos do produto: {sorted(r)} | preço: {json.dumps(precos, ensure_ascii=False)[:400]}",
                      file=sys.stderr)
        except Exception as e:  # noqa
            print(f"[ml] sonda {cam}: {_erro(e)}", file=sys.stderr)


def _ml_item(id_, nome, preco, de, url, imagem, frete_gratis, disponivel=True):
    if not preco:
        return None
    return {
        "id": f"ml:{id_}", "loja": "Mercado Livre", "nome": re.sub(r"\s+", " ", nome).strip(),
        "categoria": "", "preco": round(float(preco), 2), "de": round(float(max(de or 0, preco)), 2),
        "url": url, "imagem": (imagem or "").replace("http://", "https://"), "oferta_ate": None,
        "disponivel": disponivel, "vendedor": "", "parcelas": "",
        "bullets": ["Frete grátis"] if frete_gratis else [],
    }


def ml_produto(c, token):
    p = ml_get(f"/products/{c['id']}", token)
    # /products/{id}/items responde 403 para este app (22/12): o preço vem do vencedor da
    # buy box ou, sem ele, da faixa de preço do catálogo
    bb = p.get("buy_box_winner")
    if not bb:
        faixa = (p.get("buy_box_winner_price_range") or {}).get("min") or {}
        bb = {"price": faixa.get("price")} if faixa.get("price") else None
    if not bb:
        return None
    foto = (p.get("pictures") or [{}])[0].get("url", "")
    url = p.get("permalink") or f"https://www.mercadolivre.com.br/p/{p['id']}"
    return _ml_item(p["id"], p.get("name", ""), bb.get("price"), bb.get("original_price"), url, foto,
                    (bb.get("shipping") or {}).get("free_shipping"))


def ml_anuncio(id_, token):
    a = ml_get(f"/items/{id_}", token)
    foto = (a.get("pictures") or [{}])[0].get("secure_url") or a.get("thumbnail", "")
    return _ml_item(a["id"], a.get("title", ""), a.get("price"), a.get("original_price"), a.get("permalink", ""), foto,
                    (a.get("shipping") or {}).get("free_shipping"),
                    a.get("status") == "active" and a.get("condition", "new") == "new")


def afiliado_ok(cfg):
    return bool(cfg.get("matt_word") and cfg.get("matt_tool"))


def link_afiliado(url, cfg):
    if not afiliado_ok(cfg):
        return ""
    base = url.split("?")[0].split("#")[0]
    return base + "?" + urllib.parse.urlencode({"matt_word": cfg["matt_word"], "matt_tool": cfg["matt_tool"]})
