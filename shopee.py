#!/usr/bin/env python3
"""Shopee pela API oficial de afiliados (open-api.affiliate.shopee.com.br).

Credenciais nos segredos do GitHub: SHOPEE_APP_ID e SHOPEE_SECRET (sem elas, a Shopee é pulada).
Buscas e filtros em config/ofertas.json, chave "shopee".

Teste rápido:  SHOPEE_APP_ID=... SHOPEE_SECRET=... python3 -I shopee.py [pasta_config] ["termo"]
"""
import hashlib, json, os, re, sys, time, urllib.request
from datetime import date, datetime, timedelta, timezone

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
    "lojas_inteiras": [],        # [{"id": 123, "nome": "..."}]: lojas oficiais lidas por completo
    "paginas_loja_por_coleta": 3,
    # cupons públicos de resgate: [{"reais": 35, "minimo": 259, "oficial": true, "ate": "2027-01-31"}]
    # oficial = só vale em loja oficial (Shopee Mall); ate = último dia de validade, obrigatório
    "cupons": [],
    "cupons_url": "",            # lista mais nova, lida a cada coleta; se não abrir, vale a de cima
    "pagina_cupons": "https://shopee.com.br/m/cupom-de-desconto",  # página oficial (citada no blog da Shopee)
    # cada grupo só aceita anúncio cujo nome tenha uma destas palavras
    "exigir": {
        "PS5": ["ps5", "playstation 5"], "PS4": ["ps4", "playstation 4"],
        "Nintendo": ["switch", "nintendo"], "Xbox": ["xbox"], "PlayStation": ["ps5", "playstation", "dualsense"],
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


def buscar_loja(loja, pagina):
    """(produtos, tem_mais) de uma página da loja, dos mais vendidos para os menos."""
    # números direto na consulta: como variável, a API recusa o id ("wrong type")
    q = (f"{{productOfferV2(shopId:{int(loja)},sortType:2,page:{int(pagina)},limit:50)"
         "{nodes{" + " ".join(CAMPOS.split()) + "} pageInfo{hasNextPage}}}")
    r = chamar(q)["productOfferV2"]
    return r["nodes"] or [], bool((r.get("pageInfo") or {}).get("hasNextPage"))


def grupo_pelo_nome(nome):
    """Grupo do produto quando ele vem da loja inteira, sem termo de busca. None = fora do foco."""
    n = nome.lower()
    ps5, ps4 = re.search(r"ps ?5|playstation ?5", n), re.search(r"ps ?4|playstation ?4", n)
    nintendo = "switch" in n
    if "xbox" in n:
        if ps5 or ps4 or nintendo:
            return None  # acessório genérico para vários aparelhos
        return ("Consoles Xbox" if re.match(r"(console|xbox series)\b", n) else "Controles Xbox" if "controle" in n
                else "Jogos Xbox" if re.search(r"m[ií]dia f[ií]sica|\bjogo\b", n) else None)
    if re.match(r"(console|bundle|playstation 5 slim|nintendo switch)\b", n):
        return "Consoles Nintendo" if nintendo else "Consoles PlayStation" if ps5 else None
    if re.search(r"\b(controle|dualsense|dualshock|joy-?con)\b", n):
        return "Controles Nintendo" if nintendo else "Controles PlayStation" if ps5 or ps4 or "dualsense" in n else None
    if not re.search(r"m[ií]dia f[ií]sica|\bjogo\b", n):
        return None
    return "Jogos Nintendo Switch" if nintendo else "Jogos PS5" if ps5 else "Jogos PS4" if ps4 else None


def link_dos_cupons(cfg):
    """Link de afiliado da página oficial de cupons da Shopee, ou "" se a API falhar."""
    for _ in range(3):
        try:
            r = chamar("mutation($u:String!){generateShortLink(input:{originUrl:$u}){shortLink}}", {"u": _cfg(cfg)["pagina_cupons"]})
            return r["generateShortLink"]["shortLink"] or ""
        except Exception as e:  # noqa
            erro = e
            time.sleep(3)
    print(f"[shopee] link dos cupons falhou: {erro}", file=sys.stderr)
    return ""


def cupom_valido(c, hoje):
    """Cupom com valor e mínimo coerentes e ainda na validade (sem data, não vale: evita anunciar cupom vencido)."""
    try:
        return 0 < float(c["reais"]) <= float(c["minimo"]) / 2 and date.fromisoformat(c["ate"]) >= hoje
    except (KeyError, TypeError, ValueError):
        return False


def cupons_do_dia(cfg):
    """Cupons públicos que valem hoje: os de "cupons_url" ou, se ela não abrir, os da configuração."""
    c = _cfg(cfg)
    lista = c["cupons"]
    if c["cupons_url"]:
        try:
            nova = json.loads(urllib.request.urlopen(c["cupons_url"], timeout=20).read().decode())
            if not isinstance(nova, list):
                raise ValueError("a lista de cupons não é uma lista")
            lista = nova
        except Exception as e:  # noqa
            print(f"[shopee] lista de cupons não abriu, uso a da configuração: {e}", file=sys.stderr)
    hoje = datetime.now(timezone(timedelta(hours=-3))).date()
    return [x for x in lista if cupom_valido(x, hoje)]


def melhor_cupom(it, cupons):
    """{"reais", "minimo", "preco"} do cupom que mais baixa o preço deste produto, ou None."""
    servem = [c for c in cupons if it["preco"] >= c["minimo"] and (it.get("oficial") or not c.get("oficial"))]
    c = max(servem, key=lambda c: c["reais"], default=None)
    return dict(c, preco=round(it["preco"] - c["reais"], 2)) if c else None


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
        "oficial": oficial,
        "vendedor": p.get("shopName", ""),
        "parcelas": "",
        "bullets": b,
        "_preco_max": float(p.get("priceMax") or preco),
        "_tipos": tipos, "_nota": nota, "_vendas": vendas,
    }


def valido(it, c, loja_conhecida=False):
    nome = it["nome"].lower()
    if it["preco"] <= 0 or not it["link_afiliado"]:
        return False
    if it["_preco_max"] > it["preco"] * 1.05:   # anúncio com vários produtos/preços ("escolha o jogo")
        return False
    if any(re.search(r"\b" + re.escape(w) + r"\b", nome) for w in c["excluir_palavras"]):
        return False
    if "xbox" in nome and "Xbox" not in it["grupo"]:  # genérico "para PS4/Xbox/PC"
        return False
    if not set(it["_tipos"]) & set(c["lojas"]):
        return False
    if loja_conhecida:  # a loja já é de confiança: produto com poucas vendas ainda não tem nota
        if it["_vendas"] >= c["vendas_minimas"] and it["_nota"] < c["nota_minima"]:
            return False
    elif it["_nota"] < c["nota_minima"] or it["_vendas"] < c["vendas_minimas"]:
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
    lojas = c["lojas_inteiras"]
    arq_rodizio = os.path.join(pasta, "shopee_rodizio.json") if pasta else None
    try:
        rodizio = {}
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
    # lojas oficiais inteiras: a busca por palavra só mostra uma parte do que elas vendem
    paginas = rodizio.get("lojas", {})
    for loja in lojas:
        pagina, lidos, aprovados = paginas.get(str(loja["id"]), 1), 0, 0
        for _ in range(int(c["paginas_loja_por_coleta"])):
            nodes = None
            for tentativa in range(3):
                try:
                    nodes, tem_mais = buscar_loja(loja["id"], pagina)
                    break
                except Exception as e:  # noqa
                    erro = e
                    time.sleep(4)
            if nodes is None:
                print(f"[shopee] falha na loja {loja['nome']} p{pagina}: {erro}", file=sys.stderr)
                break  # tenta a mesma página na próxima coleta
            lidos += len(nodes)
            for p in nodes:
                grupo = grupo_pelo_nome(p.get("productName", ""))
                it = normalizar(p, grupo or "")
                if grupo and valido(it, c, loja_conhecida=True):
                    aprovados += it["id"] not in vistos
                    vistos.setdefault(it["id"], it)
            pagina = pagina + 1 if tem_mais else 1
            if pagina == 1:
                break
            time.sleep(1)
        paginas[str(loja["id"])] = pagina
        print(f"[shopee] loja {loja['nome']}: {lidos} anúncios, {aprovados} novos aprovados, próxima página {pagina}.", file=sys.stderr)
    if arq_rodizio:
        with open(arq_rodizio, "w") as f:
            json.dump({"proxima": (inicio + max(0, feitas - n_extras)) % len(tarefas),
                       "lojas": paginas,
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
