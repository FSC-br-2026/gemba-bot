#!/usr/bin/env python3
"""Coleta ofertas de games, atualiza o histórico de preços e gera a mensagem do grupo.

Uso:  python3 -I ofertas.py [pasta]   (padrão: a pasta deste arquivo)
Saídas na pasta: historico.json, ofertas_hoje.json, mensagem_AAAA-MM-DD.txt
Lojas: KaBuM (página de busca) e Mercado Livre (API oficial, precisa de ML_CLIENT_ID e ML_CLIENT_SECRET
no ambiente). Amazon entra pelas ofertas manuais (manual.py); Shopee quando a API de afiliados liberar.
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

BRT = timezone(timedelta(hours=-3))
PASTA = sys.argv[1] if len(sys.argv) > 1 else __file__.rsplit("/", 1)[0]
HOJE = datetime.now(BRT).strftime("%Y-%m-%d")


def ler_json(nome, padrao):
    try:
        with open(f"{PASTA}/{nome}", encoding="utf-8") as f:
            texto = f.read()
    except FileNotFoundError:
        return padrao
    try:
        return json.loads(texto)
    except json.JSONDecodeError as e:
        # arquivo com lixo depois do JSON (gravação interrompida ou sobreposta): aproveita o
        # primeiro objeto completo em vez de travar a coleta inteira
        try:
            dados, fim = json.JSONDecoder().raw_decode(texto)
            print(f"[aviso] {nome} estava corrompido ({e}); recuperado o conteúdo até o caractere {fim}.", file=sys.stderr)
            return dados
        except json.JSONDecodeError:
            print(f"[aviso] {nome} ilegível ({e}); começando do zero.", file=sys.stderr)
            return padrao


def salvar_json(nome, dados):
    # grava num arquivo temporário e troca de uma vez: nunca deixa o JSON pela metade
    tmp = f"{PASTA}/{nome}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, f"{PASTA}/{nome}")


def brl(v):
    t = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return "R$ " + (t[:-3] if t.endswith(",00") else t)


MESES = "jan fev mar abr mai jun jul ago set out nov dez".split()


def mes_ano(data):
    d = datetime.strptime(data, "%Y-%m-%d")
    return f"{MESES[d.month - 1]}/{d.year}"


# ---------------- KaBuM ----------------
def kabum_busca(termo, paginas=2):
    itens = []
    for pg in range(1, paginas + 1):
        url = ("https://www.kabum.com.br/busca/" + urllib.parse.quote(termo.replace(" ", "-"))
               + f"?page_number={pg}&page_size=100")
        try:
            html = urllib.request.urlopen(url, timeout=30).read().decode("utf-8", "replace")
        except Exception as e:  # noqa
            print(f"[kabum] falha em {termo!r} p{pg}: {e}", file=sys.stderr)
            break
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            break
        pp = json.loads(m.group(1))["props"]["pageProps"]["data"]
        if isinstance(pp, str):
            pp = json.loads(pp)
        dados = (pp.get("catalogServer") or {}).get("data") or []
        itens += dados
        if len(dados) < 100:
            break
        time.sleep(2)
    return itens


def kabum_normalizar(p, agora_ts):
    preco = p.get("priceWithDiscount") or p.get("price")
    oferta = p.get("offer") or {}
    fim = None
    if oferta and oferta.get("startsAt", 0) <= agora_ts <= oferta.get("endsAt", 0):
        preco = oferta.get("priceWithDiscount") or oferta.get("price") or preco
        fim = oferta.get("endsAt")
    de = max(p.get("price") or 0, p.get("oldPrice") or 0)
    return {
        "id": f"kabum:{p['code']}",
        "loja": "KaBuM!",
        "nome": re.sub(r"\s+", " ", p["name"]).strip(),
        "categoria": p.get("category", ""),
        "preco": round(float(preco), 2),
        "de": round(float(de), 2),
        "url": f"https://www.kabum.com.br/produto/{p['code']}/{p.get('friendlyName', '')}",
        "imagem": p.get("image", ""),
        "oferta_ate": fim,
        "disponivel": bool(p.get("available")),
        "vendedor": p.get("sellerName", ""),
        "parcelas": p.get("maxInstallment") or "",
    }


# ---------------- Mercado Livre (API oficial) ----------------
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


def ml_categorias(token, cfg):
    """Categoria Games e subcategorias (até 3 níveis), sem Xbox/PC. Guardado por dia em ml_categorias.json."""
    cache = ler_json("ml_categorias.json", {})
    if cache.get("dia") == HOJE and cache.get("ids"):
        return cache["ids"]
    pular = [w.lower() for w in cfg.get("ml_pular_categorias", ["xbox", "pc", "retrô", "retro", "realidade virtual"])]
    ids, fila = [], [(cfg.get("ml_categoria_raiz", ML_GAMES), 0)]
    while fila and len(ids) < cfg.get("ml_max_categorias", 60):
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
        salvar_json("ml_categorias.json", {"dia": HOJE, "ids": ids})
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


def ml_coletar(cfg):
    """Mais vendidos de Games no Mercado Livre, já no formato dos itens da KaBuM."""
    token = ml_token()
    if not token:
        print("[ml] sem ML_CLIENT_ID/ML_CLIENT_SECRET: Mercado Livre fica de fora desta coleta.", file=sys.stderr)
        return []
    ids_vistos, alvos = set(), []
    for cat in ml_categorias(token, cfg):
        try:
            dest = ml_get(f"/highlights/MLB/category/{cat}", token)
        except Exception:  # categoria sem "mais vendidos"
            continue
        for c in dest.get("content") or []:
            if c.get("id") and c["id"] not in ids_vistos:
                ids_vistos.add(c["id"])
                alvos.append(c)
        time.sleep(0.2)
    itens, erros = [], 0
    for c in alvos[: cfg.get("ml_max_produtos", 150)]:
        try:
            it = ml_produto(c, token) if c.get("type") == "PRODUCT" else ml_anuncio(c["id"], token)
        except Exception as e:  # noqa
            erros += 1
            if erros <= 3:
                print(f"[ml] {c.get('type')} {c['id']}: {e}", file=sys.stderr)
            it = None
        if it:
            it["grupo"] = ml_grupo(it["nome"])
            if it["grupo"]:
                itens.append(it)
        time.sleep(0.2)
    print(f"[ml] {len(alvos)} mais vendidos em Games, {len(itens)} no foco do canal (PS/Nintendo), {erros} sem resposta.",
          file=sys.stderr)
    return itens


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
    bb = p.get("buy_box_winner")
    if not bb:
        r = ml_get(f"/products/{c['id']}/items?limit=1", token).get("results") or []
        bb = r[0] if r else None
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


def link_afiliado(item, cfg):
    if item["loja"].startswith("KaBuM") and cfg.get("awin_affid"):
        return ("https://www.awin1.com/cread.php?awinmid=" + cfg["awin_kabum_mid"]
                + "&awinaffid=" + cfg["awin_affid"] + "&ued=" + urllib.parse.quote(item["url"], safe=""))
    if item["loja"] == "Mercado Livre" and ml_afiliado(cfg):
        base = item["url"].split("?")[0].split("#")[0]
        return base + "?" + urllib.parse.urlencode({"matt_word": cfg["ml_matt_word"], "matt_tool": cfg["ml_matt_tool"]})
    return item["url"]


def ml_afiliado(cfg):
    return bool(cfg.get("ml_matt_word") and cfg.get("ml_matt_tool"))


def valido(item, cfg):
    nome = item["nome"].lower()
    if any(w in nome for w in cfg["excluir_palavras"]):
        return False
    if not item["disponivel"] or item["preco"] <= 0:
        return False
    if item["loja"] == "Mercado Livre":  # já filtrado pelo nome em ml_grupo
        return True
    return any(c.lower() in item["categoria"].lower() for c in cfg["categorias_validas"])


# ---------------- Histórico ----------------
def atualizar_historico(hist, item):
    h = hist.setdefault(item["id"], {
        "nome": item["nome"], "loja": item["loja"], "url": item["url"],
        "primeiro_visto": HOJE, "min_preco": item["preco"], "min_data": HOJE, "precos": {},
    })
    anterior_min, anterior_data = h["min_preco"], h["min_data"]
    h["nome"], h["url"] = item["nome"], item["url"]
    h["precos"][HOJE] = min(item["preco"], h["precos"].get(HOJE, 1e12))
    if item["preco"] < h["min_preco"]:
        h["min_preco"], h["min_data"] = item["preco"], HOJE
    dias = len(h["precos"])
    item["hist_dias"] = dias
    item["hist_desde"] = h["primeiro_visto"]
    item["hist_min_anterior"] = anterior_min if dias > 1 else None
    item["hist_min_data_anterior"] = anterior_data if dias > 1 else None
    item["no_menor_preco"] = dias > 1 and item["preco"] <= anterior_min
    return item


SELOS = {"Jogos": "[Mídia Física]", "Consoles": "[Console]", "Controles": "[Controle]", "Gift": "[Gift Card]"}


def selo_formato(it):
    """Pelo nome do produto (a categoria da KaBuM às vezes vem errada), com o grupo da busca como reserva."""
    n = it["nome"].lower()
    if "gift card" in n or "cartão presente" in n or "gift" in it["categoria"].lower():
        return "[Gift Card]"
    if n.startswith("controle") or "joy-con" in n or "dualsense" in n and not n.startswith("console"):
        return "[Controle]"
    if n.startswith("console") or n.startswith("playstation 5") or n.startswith("nintendo switch 2 "):
        return "[Console]"
    if n.startswith(("jogo", "game")):
        return "[Mídia Física]"
    return next((v for k, v in SELOS.items() if it["grupo"].startswith(k)), "[Mídia Física]")


def situacao_historico(it):
    """'minimo', 'perto' (até 5% acima) ou None."""
    m = it["hist_min_anterior"]
    if not m:
        return None
    if it["preco"] <= m:
        return "minimo"
    if it["preco"] <= m * 1.05:
        return "perto"
    return None


def nome_curto(nome):
    n = re.sub(r"\s+-\s+[A-Z0-9-]{6,}$", "", nome)          # remove código do fim
    n = re.sub(r"^(Jogo|Game)\s+", "", n, flags=re.I)
    return n[:80]


def bullets(it):
    if it.get("bullets"):  # ofertas manuais: tópicos escritos pelo Clayton
        return it["bullets"][:2]
    b = []
    if it.get("oferta_ate"):
        b.append("Oferta da loja até " + datetime.fromtimestamp(it["oferta_ate"], BRT).strftime("%d/%m às %Hh"))
    vend = (it.get("vendedor") or "").strip()
    if vend.lower().startswith("kabum"):
        b.append("Vendido e entregue pelo KaBuM!")
    elif vend:
        b.append(f"Vendido por {vend} (parceiro): confira a reputação")
    return b[:2]


def montar_post(it, cfg, hora):
    sit = situacao_historico(it)
    de, por = it["de"], it["preco"]
    pct = round(100 * (1 - por / de)) if de > por * 1.01 else 0
    pix = " no Pix" if it.get("parcelas") and it.get("pix", True) else ""
    linha_preco = f"De ~{brl(de)}~ por *{brl(por)}*{pix} ({pct}% OFF)" if pct else f"Por *{brl(por)}*{pix}"
    b = bullets(it)
    L = []
    if sit == "minimo":
        L += ["🏆 *MENOR PREÇO HISTÓRICO*", f"{selo_formato(it)} *{nome_curto(it['nome'])}* via {it['loja']}"]
    elif sit == "perto":
        L += ["📉 _PERTO DO MÍNIMO_", f"{selo_formato(it)} *{nome_curto(it['nome'])}* via {it['loja']}"]
    else:
        emoji = "💳" if "Gift" in selo_formato(it) else "🎮"
        L += [f"{selo_formato(it)} *{nome_curto(it['nome'])}* via {it['loja']} {emoji}"]
    L += ["", linha_preco]
    if it.get("parcelas"):
        L.append(f"ou {it['parcelas']} sem juros")
    if sit == "minimo":
        if por < it["hist_min_anterior"]:
            L.append(f"📉 O menor preço até hoje era {brl(it['hist_min_anterior'])} em {mes_ano(it['hist_min_data_anterior'])}.")
        else:
            L.append(f"📉 Empata com o menor preço já registrado ({mes_ano(it['hist_min_data_anterior'])}).")
    elif sit == "perto":
        L.append(f"Menor preço registrado: {brl(it['hist_min_anterior'])} em {mes_ano(it['hist_min_data_anterior'])}.")
    L += [f"- {x}" for x in b]
    L += ["", f"🛒 {it.get('link_curto') or link_afiliado(it, cfg)}"]
    if cfg.get("convite"):
        L += ["", f"Chama a galera: {cfg['convite']}"]
    return "\n".join(L)


def montar_mensagem(ofertas, cfg):
    hora = datetime.now(BRT).strftime("%Hh%M")
    sep = "\n\n────────── próximo post ──────────\n\n"
    return sep.join(montar_post(it, cfg, hora) for it in ofertas)


def encurtar(url):
    cache = ler_json("links_curtos.json", {})
    if url in cache:
        return cache[url]
    curto = _encurtar(url)
    if curto != url:
        cache[url] = curto
        salvar_json("links_curtos.json", cache)
    return curto


def _encurtar(url):
    try:
        req = urllib.request.Request("https://is.gd/create.php?format=simple&url="
                                     + urllib.parse.quote(url, safe=""), headers={"User-Agent": "ofertas-games/1.0"})
        r = urllib.request.urlopen(req, timeout=20).read().decode().strip()
        time.sleep(1)
        return r if r.startswith("https://is.gd/") else url
    except Exception as e:  # noqa
        print(f"[is.gd] falhou: {e}", file=sys.stderr)
        return url


def chave_post(legenda):
    """Mesma chave do bot.py: a linha "[Categoria] *nome* via loja"."""
    linhas = [l for l in legenda.strip().splitlines() if l.strip()]
    linha = next((l for l in linhas if " via " in l), linhas[0])
    return re.sub(r"\W+", "-", linha.lower()).strip("-")


def slug(txt):
    import unicodedata
    t = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t[:40].rstrip("-")


def gerar_posts(final, cfg):
    """Para cada oferta: link curto, foto, arte (gerar_arte.py) e legenda em posts/<data>[_tarde]/."""
    import subprocess
    base = cfg.get("pasta_posts") or os.path.join(PASTA, "posts")
    pasta = f"{base}/{HOJE}_{datetime.now(BRT).strftime('%Hh%M')}"  # uma pasta por coleta
    os.makedirs(pasta, exist_ok=True)
    hora = datetime.now(BRT).strftime("%Hh%M")
    n = 0
    for it in final:
        n += 1
        it["link_curto"] = encurtar(link_afiliado(it, cfg))
        nome = f"{pasta}/{n:02d}-{slug(nome_curto(it['nome']))}"
        foto = nome + ".jpg"
        try:
            with open(foto, "wb") as f:
                f.write(urllib.request.urlopen(it["imagem"], timeout=30).read())
        except Exception as e:  # noqa
            print(f"[foto] {it['id']}: {e}", file=sys.stderr)
            foto = ""
        de, por = it["de"], it["preco"]
        pct = round(100 * (1 - por / de)) if de > por * 1.01 else 0
        sit = situacao_historico(it)
        dados = {
            "foto": foto, "selo": selo_formato(it).strip("[]").upper(),
            "preco_de": brl(de) if pct else "", "preco_por": brl(por),
            "desconto": f"{pct}%" if pct else "",
            "condicao": "à vista no Pix" if it.get("parcelas") else "",
            "parcelas": f"ou {it['parcelas']} sem juros" if it.get("parcelas") else "",
            "loja": it["loja"], "historico": {"minimo": "menor", "perto": "perto"}.get(sit, ""),
        }
        with open(nome + ".json", "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
        with open(nome + ".txt", "w", encoding="utf-8") as f:
            f.write(montar_post(it, cfg, hora))
        if foto:
            r = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "gerar_arte.py"), nome + ".json", nome + ".png"],
                               capture_output=True, text=True)
            if r.returncode:
                print(f"[arte] {it['id']}: {r.stderr[-300:]}", file=sys.stderr)
    return pasta


def main():
    cfg = ler_json("config.json", {})
    hist = ler_json("historico.json", {})
    agora = int(time.time())
    vistos = {}
    for grupo, termo in cfg["buscas_kabum"].items():
        for p in kabum_busca(termo):
            it = kabum_normalizar(p, agora)
            it["grupo"] = grupo
            if valido(it, cfg) and it["id"] not in vistos:
                vistos[it["id"]] = it
        time.sleep(2)
    try:
        for it in ml_coletar(cfg):
            if valido(it, cfg) and it["id"] not in vistos:
                vistos[it["id"]] = it
    except Exception as e:  # noqa  Mercado Livre fora do ar não pode travar a KaBuM
        print(f"[ml] coleta falhou: {e}", file=sys.stderr)
    itens = [atualizar_historico(hist, it) for it in vistos.values()]
    salvar_json("historico.json", hist)

    def desconto(it):
        return 100 * (1 - it["preco"] / it["de"]) if it["de"] > 0 else 0

    for it in itens:
        it["situacao"] = situacao_historico(it)
    boas = [it for it in itens if desconto(it) >= cfg["desconto_minimo_pct"] or it["situacao"] == "minimo"]
    if not ml_afiliado(cfg):  # sem o link de afiliado, Mercado Livre só alimenta o histórico de preços
        boas = [it for it in boas if it["loja"] != "Mercado Livre"]
    boas.sort(key=lambda it: (it["situacao"] == "minimo", it["situacao"] == "perto", desconto(it)), reverse=True)
    # tira antes da seleção o que já está na fila ou já foi postado sem baixar o preço,
    # senão as mesmas 40 melhores ocupam todas as vagas e o bot fica sem nada novo para postar
    fila = {i.get("chave") for i in ler_json("fila.json", [])}
    enviados = ler_json("enviados.json", {})
    limite = datetime.now(BRT) - timedelta(days=cfg.get("nao_repetir_dias", 1))
    hora = datetime.now(BRT).strftime("%Hh%M")

    def ja_postado(it):
        k = chave_post(montar_post(it, cfg, hora))
        ant = enviados.get(k)
        return k in fila or bool(ant and datetime.fromisoformat(ant["quando"]) > limite
                                 and ant.get("preco") is not None and it["preco"] >= ant["preco"])

    n_boas = len(boas)
    boas = [it for it in boas if not ja_postado(it)]
    # no máximo max_por_grupo por categoria, para variar
    por_grupo, final = {}, []
    for it in boas:
        if por_grupo.get(it["grupo"], 0) < cfg.get("max_por_grupo", 3):
            final.append(it)
            por_grupo[it["grupo"]] = por_grupo.get(it["grupo"], 0) + 1
        if len(final) >= cfg["max_ofertas_mensagem"]:
            break
    pasta_posts = gerar_posts(final, cfg) if cfg.get("gerar_artes", True) else ""
    salvar_json("ofertas_hoje.json", final)
    msg = montar_mensagem(final, cfg)
    with open(f"{PASTA}/mensagem_{HOJE}.txt", "w", encoding="utf-8") as f:
        f.write(msg)
    n_min = sum(1 for it in itens if it["situacao"] == "minimo")
    print(f"{len(itens)} produtos monitorados, {n_boas} boas ofertas ({len(boas)} ainda não postadas), {n_min} no menor preço histórico, "
          f"{len(final)} na mensagem. Artes e legendas em: {pasta_posts}")
    print(msg)


if __name__ == "__main__":
    main()
