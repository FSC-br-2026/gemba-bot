#!/usr/bin/env python3
"""Shopee pela API oficial de afiliados (open-api.affiliate.shopee.com.br).

Credenciais nos segredos do GitHub: SHOPEE_APP_ID e SHOPEE_SECRET (sem elas, a Shopee é pulada).
Buscas e filtros em config/ofertas.json, chave "shopee".

Teste rápido:  SHOPEE_APP_ID=... SHOPEE_SECRET=... python3 -I shopee.py [pasta_config] ["termo"]
"""
import hashlib, json, os, re, sys, time, urllib.request

URL = "https://open-api.affiliate.shopee.com.br/graphql"

CAMPOS = """itemId productName priceMin priceMax priceDiscountRate imageUrl productLink offerLink
shopName shopType sales ratingStar commissionRate periodEndTime"""

PADRAO = {
    "ativo": True,
    "buscas": {
        "Jogos PS5": "jogo ps5 midia fisica",
        "Jogos PS4": "jogo ps4 midia fisica",
        "Jogos Nintendo Switch": "jogo nintendo switch midia fisica",
        "Consoles PlayStation": "console playstation 5",
        "Consoles Nintendo": "console nintendo switch",
        "Controles PlayStation": "controle dualsense",
        "Controles Nintendo": "controle nintendo switch joy-con pro controller",
    },
    "buscas_extras": {},         # grupo: [termos], poucas por coleta, para achar mais jogos
    "extras_por_coleta": 2,
    # cada grupo só aceita anúncio cujo nome tenha uma destas palavras
    "exigir": {
        "PS5": ["ps5", "playstation 5"], "PS4": ["ps4", "playstation 4"],
        "Nintendo": ["switch", "nintendo"], "PlayStation": ["ps5", "playstation", "dualsense"],
    },
    "excluir_palavras": ["midia digital", "mídia digital", "jogo digital", "versao digital", "versão digital", "codigo", "código", "key", "conta", "aluguel", "primaria", "primária",
                         "secundaria", "secundária", "psn", "envio imediato via", "download", "pendrive",
                         "desbloqueado", "destravado", "replica", "réplica", "paralelo", "similar",
                         "compativel", "compatível", "kit 2", "kit com", "escolha", "lote", "carregador",
                         "dock", "base de", "chaveiro", "camiseta", "regata", "poster", "impressao 3d", "impressão 3d", "portal", "ps2", "playstation 2", "ps3", "playstation 3", "ps1", "retro", "usado", "suporte", "case", "capa", "pelicula", "película", "grip", "cabo"],
    "lojas": [1, 2, 4],          # tipo de loja: 1 = Shopee Mall (oficial), 2 = Indicado, 4 = Indicado+
    "nota_minima": 4.6,
    "vendas_minimas": 5,
    "max_por_grupo": 4,
    "buscas_por_coleta": 6,
    "tempo_max_seg": 180,
}


def _cfg(cfg):
    c = dict(PADRAO)
    c.update(cfg.get("shopee") or {})
    return c


def chamar(query, variaveis=None):
    app, segredo = os.environ.get("SHOPEE_APP_ID", ""), os.environ.get("SHOPEE_SECRET", "")
    corpo = json.dumps({"query": query, "variables": variaveis or {}}, separators=(",", ":"))
    ts = str(int(time.time()))
    assinatura = hashlib.sha256((app + ts + corpo + segredo).encode()).hexdigest()
    req = urllib.request.Request(URL, data=corpo.encode(), method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": f"SHA256 Credential={app}, Timestamp={ts}, Signature={assinatura}",
    })
    r = json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
    if r.get("errors"):
        raise RuntimeError("; ".join(e.get("message", "?") for e in r["errors"]))
    return r["data"]


def buscar(termo, ordem=2, limite=50):
    """ordem: 1 = relevância, 2 = mais vendidos."""
    q = ("query($k:String,$s:Int,$l:Int){productOfferV2(keyword:$k,sortType:$s,page:1,limit:$l)"
         "{nodes{" + " ".join(CAMPOS.split()) + "}}}")
    return chamar(q, {"k": termo, "s": ordem, "l": limite})["productOfferV2"]["nodes"] or []


def normalizar(p, grupo):
    preco = float(p.get("priceMin") or 0)
    pct = float(p.get("priceDiscountRate") or 0)
    de = round(preco / (1 - pct / 100), 2) if 0 < pct < 90 else preco
    tipos = p.get("shopType") or []
    oficial = 1 in tipos
    b = ["Loja oficial (Shopee Mall)" if oficial else f"Vendido por {p.get('shopName', '').strip()} (loja Indicada)"]
    nota, vendas = float(p.get("ratingStar") or 0), int(p.get("sales") or 0)
    if nota and vendas:
        b.append(f"Nota {nota:.1f} e {vendas:,} vendidos na Shopee".replace(",", "#").replace(".", ",").replace("#", "."))
    return {
        "id": f"shopee:{p['itemId']}",
        "loja": "Shopee",
        "nome": re.sub(r"\s+", " ", p.get("productName", "")).strip(),
        "categoria": grupo,
        "grupo": grupo,
        "preco": round(preco, 2),
        "de": de,
        "url": p.get("productLink", ""),
        "link_afiliado": p.get("offerLink") or p.get("productLink", ""),
        "imagem": p.get("imageUrl", ""),
        "oferta_ate": None,
        "disponivel": True,
        "vendedor": p.get("shopName", ""),
        "parcelas": "",
        "bullets": b,
        "_preco_max": float(p.get("priceMax") or preco),
        "_tipos": tipos, "_nota": nota, "_vendas": vendas,
    }


def valido(it, c):
    nome = it["nome"].lower()
    if it["preco"] <= 0 or not it["link_afiliado"]:
        return False
    if it["_preco_max"] > it["preco"] * 1.05:   # anúncio com vários produtos/preços ("escolha o jogo")
        return False
    if any(re.search(r"\b" + re.escape(w) + r"\b", nome) for w in c["excluir_palavras"]):
        return False
    if not set(it["_tipos"]) & set(c["lojas"]):
        return False
    if it["_nota"] < c["nota_minima"] or it["_vendas"] < c["vendas_minimas"]:
        return False
    for chave, palavras in c["exigir"].items():
        if chave.lower() in it["grupo"].lower() and not any(p in nome for p in palavras):
            return False
    return True


def coletar(cfg, pasta=None):
    """Lista de ofertas no mesmo formato da KaBuM (ofertas.py). Vazia se não houver credenciais.

    A API responde "System Error" (10000) com frequência quando é chamada em sequência, e cada
    falha pede uma espera. Para a coleta (a cada 10 min) não demorar, cada coleta faz só
    "buscas_por_coleta" buscas, em rodízio (posição guardada em shopee_rodizio.json na pasta de dados),
    e para de tentar quando passa de "tempo_max_seg".
    """
    c = _cfg(cfg)
    if not c["ativo"] or not os.environ.get("SHOPEE_APP_ID") or not os.environ.get("SHOPEE_SECRET"):
        print("[shopee] sem credenciais (segredos SHOPEE_APP_ID e SHOPEE_SECRET): pulando.", file=sys.stderr)
        return []
    c["excluir_palavras"] = list(c["excluir_palavras"]) + list(cfg.get("excluir_palavras", []))
    tarefas = [(g, t, o) for g, t in c["buscas"].items() for o in (2, 1)]
    extras = [(g, t, 1) for g, termos in c["buscas_extras"].items() for t in termos]
    n_extras = min(len(extras), int(c["extras_por_coleta"]))
    n = min(len(tarefas), max(1, int(c.get("buscas_por_coleta", 6)) - n_extras))
    arq_rodizio = os.path.join(pasta, "shopee_rodizio.json") if pasta else None
    try:
        rodizio = json.load(open(arq_rodizio)) if arq_rodizio else {}
        inicio = rodizio.get("proxima", 0) % len(tarefas)
        inicio_extra = rodizio.get("proxima_extra", 0) % max(1, len(extras))
    except Exception:  # noqa
        inicio = inicio_extra = 0
    # as buscas extras primeiro: se o tempo acabar, as principais voltam logo na próxima coleta
    lista = ([extras[(inicio_extra + k) % len(extras)] for k in range(n_extras)]
             + [tarefas[(inicio + k) % len(tarefas)] for k in range(n)])
    limite = time.time() + float(c.get("tempo_max_seg", 180))
    vistos, brutos, ok, feitas = {}, 0, 0, 0
    for grupo, termo, ordem in lista:
        if time.time() > limite:
            break
        feitas += 1
        nodes, erro = None, None
        for tentativa in range(3):
            try:
                nodes = buscar(termo, ordem)
                break
            except Exception as e:  # noqa
                erro = e
                if time.time() + 8 * (tentativa + 1) > limite:
                    break
                time.sleep(8 * (tentativa + 1))
        if nodes is None:
            print(f"[shopee] falha em {termo!r} (ordem {ordem}): {erro}", file=sys.stderr)
        else:
            ok += 1
            brutos += len(nodes)
            for p in nodes:
                it = normalizar(p, grupo)
                if it["id"] not in vistos and valido(it, c):
                    vistos[it["id"]] = it
        time.sleep(3)
    if arq_rodizio:
        with open(arq_rodizio, "w") as f:
            json.dump({"proxima": (inicio + max(0, feitas - n_extras)) % len(tarefas),
                       "proxima_extra": (inicio_extra + min(feitas, n_extras)) % max(1, len(extras))}, f)
    for it in vistos.values():
        for k in [k for k in it if k.startswith("_")]:
            del it[k]
    print(f"[shopee] {ok}/{feitas} buscas ok, {brutos} anúncios vistos, {len(vistos)} aprovados nos filtros.", file=sys.stderr)
    return list(vistos.values())


if __name__ == "__main__":
    pasta = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "config")
    arq = os.path.join(pasta, "ofertas.json") if os.path.isdir(pasta) else pasta
    cfg = json.load(open(arq, encoding="utf-8")) if os.path.exists(arq) else {}
    if len(sys.argv) > 2:
        cfg.setdefault("shopee", {})["buscas"] = {"Teste": sys.argv[2]}
    for it in coletar(cfg):
        print(f"{it['preco']:>9.2f} (de {it['de']:.2f})  {it['nome'][:70]}  {it['link_afiliado']}")
