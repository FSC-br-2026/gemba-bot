#!/usr/bin/env python3
"""Coleta ofertas de games, atualiza o histórico de preços e gera a mensagem do grupo.

Uso:  python3 -I ofertas.py [pasta]   (padrão: a pasta deste arquivo)
Saídas na pasta: historico.json, ofertas_hoje.json, mensagem_AAAA-MM-DD.txt
Lojas: KaBuM (página de busca), Shopee (API de afiliados, shopee.py) e Mercado Livre (API oficial,
mercadolivre.py). Amazon: ofertas manuais (manual.py).
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

import headsets, selecao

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
def kabum_busca(termo, paginas=2, departamento=False, inicio=1):
    """Produtos de uma busca ou, com departamento=True, de uma página de departamento (ex.: "gamer/playstation")."""
    itens = []
    caminho = termo if departamento else "busca/" + urllib.parse.quote(termo.replace(" ", "-"))
    for pg in range(inicio, inicio + paginas):
        url = f"https://www.kabum.com.br/{caminho}?page_number={pg}&page_size=100"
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


def kabum_paginas_extras(dep, cfg):
    """Páginas do departamento depois das 2 primeiras, algumas por coleta, em rodízio (kabum_rodizio.json)."""
    n = cfg.get("paginas_extras_kabum", 0)
    if not n:
        return []
    rodizio = ler_json("kabum_rodizio.json", {})
    inicio = max(3, rodizio.get(dep, 3))
    itens = kabum_busca(dep, paginas=n, departamento=True, inicio=inicio)
    rodizio[dep] = inicio + n if len(itens) >= 100 * n else 3  # chegou ao fim: volta ao começo
    salvar_json("kabum_rodizio.json", rodizio)
    return itens


def grupo_da_categoria(categoria):
    """Grupo de buscas_kabum correspondente à categoria da KaBuM, ou None (acessórios e afins)."""
    c = categoria.lower()
    if c.startswith("gift card"):
        return "Gift Cards"
    marca = "PlayStation" if "games/playstation" in c else "Nintendo" if "games/nintendo" in c else "Xbox" if "games/xbox" in c else ""
    if marca and "/jogos " in c:
        return "Jogos Xbox" if marca == "Xbox" else "Jogos Nintendo Switch" if marca == "Nintendo" else "Jogos PS4" if "playstation 4" in c else "Jogos PS5"
    if marca and "/consoles " in c:
        return f"Consoles {marca}"
    if marca and "/controles " in c:
        return f"Controles {marca}"
    return None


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
        "cupom": kabum_cupom_do_selo(p.get("stamps")),
    }


# ---------------- Cupons (KaBuM) ----------------
# A KaBuM marca na busca os produtos com cupom por um selo "CUPOM XYZ". O valor do cupom
# (ex.: "ganhe 45% OFF neste item") só aparece na página do produto, então ela é lida uma vez
# e guardada em cupons_kabum.json (no estado) por algumas horas.
def kabum_cupom_do_selo(stamps):
    t = ((stamps or {}).get("title") or "").strip()
    m = re.match(r"(?i)cupom\s*:?\s*([A-Z0-9_-]{3,30})$", t)
    return {"codigo": m.group(1).upper()} if m else None


def valor_do_cupom(texto):
    """Lê "45% OFF" / "R$ 50 OFF" / "R$ 50 de desconto" do texto do selo. Devolve ("pct"|"reais", valor) ou None."""
    m = re.search(r"(\d{1,2}(?:[.,]\d+)?)\s*%\s*(?:OFF|de desconto)", texto, re.I)
    if m:
        return "pct", float(m.group(1).replace(",", "."))
    m = re.search(r"R\$\s*([\d.]+(?:,\d{2})?)\s*(?:OFF|de desconto)", texto, re.I)
    if m:
        return "reais", float(m.group(1).replace(".", "").replace(",", "."))
    return None


def kabum_detalhe_cupom(code):
    url = f"https://www.kabum.com.br/produto/{code}"
    html = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                                  timeout=30).read().decode("utf-8", "replace")
    m = re.search(r'"stamps":(\{[^{}]*"title":"[^"]*"[^{}]*\})', html)
    return json.loads(m.group(1)) if m else {}


def aplicar_cupons(itens, cfg):
    """Para cada item com selo de cupom: descobre o valor e calcula o preço final com o cupom."""
    cc = cfg.get("cupons") or {}
    if cc.get("ativo", True) is False:
        for it in itens:
            it["cupom"] = None
        return
    try:
        import awin
        liberados = awin.cupons(cfg, sys.modules[__name__])
    except Exception as e:  # noqa
        print(f"[awin] falhou: {e}", file=sys.stderr)
        liberados = None
    fora = sorted({it["cupom"]["codigo"] for it in itens if it.get("cupom")} - set(liberados or {}))
    if liberados is not None and fora:
        print(f"[awin] cupons no site da KaBuM que não estão na lista da Awin: {', '.join(fora)}")
    if cc.get("so_autorizados", True):  # sem a lista da Awin, nenhum cupom é usado: vale o preço normal
        for it in itens:
            if it.get("cupom") and it["cupom"]["codigo"] not in (liberados or {}):
                it["cupom"] = None
    cache = ler_json("cupons_kabum.json", {})
    agora = int(time.time())
    validade = cc.get("cache_horas", 6) * 3600
    buscas, max_buscas = 0, cc.get("max_paginas_por_coleta", 15)
    for it in itens:
        cup = it.get("cupom")
        if not cup or not it["id"].startswith("kabum:"):
            continue
        code = it["id"].split(":", 1)[1]
        c = cache.get(code)
        if not c or c.get("codigo") != cup["codigo"] or agora - c.get("quando", 0) > validade:
            if buscas >= max_buscas:
                continue  # sem o valor ainda: na próxima coleta ele é lido
            buscas += 1
            try:
                st = kabum_detalhe_cupom(code)
            except Exception as e:  # noqa
                print(f"[cupom] {it['id']}: {e}", file=sys.stderr)
                continue
            c = {"codigo": cup["codigo"], "texto": (st.get("description") or "").strip(), "quando": agora}
            cache[code] = c
            time.sleep(1)
        v = valor_do_cupom(c.get("texto", ""))
        if not v:
            continue  # cupom sem valor conhecido: posta com o preço normal e só avisa do cupom
        tipo, val = v
        final = it["preco"] * (1 - val / 100) if tipo == "pct" else it["preco"] - val
        if 0 < final < it["preco"]:
            cup.update({"tipo": tipo, "valor": val, "preco_sem_cupom": it["preco"]})
            it["preco"] = round(final, 2)
    # esquece cupons antigos para o arquivo não crescer sem fim
    cache = {k: v for k, v in cache.items() if agora - v.get("quando", 0) <= 7 * 86400}
    salvar_json("cupons_kabum.json", cache)


def link_afiliado(item, cfg):
    if item.get("link_afiliado"):  # Shopee: a API já devolve o link de afiliado
        return item["link_afiliado"]
    if item["loja"].startswith("KaBuM") and cfg.get("awin_affid"):
        return ("https://www.awin1.com/cread.php?awinmid=" + cfg["awin_kabum_mid"]
                + "&awinaffid=" + cfg["awin_affid"] + "&ued=" + urllib.parse.quote(item["url"], safe=""))
    return item["url"]


def valido(item, cfg):
    nome = item["nome"].lower()
    if any(w in nome for w in cfg["excluir_palavras"]):
        return False
    if not item["disponivel"] or item["preco"] <= 0:
        return False
    if "xbox" in nome and "xbox" not in item["categoria"].lower():  # genérico "para PS4/Xbox/PC"
        return False
    return any(c.lower() in item["categoria"].lower() for c in cfg["categorias_validas"])


# ---------------- Histórico ----------------
def atualizar_historico(hist, item):
    h = hist.setdefault(item["id"], {
        "nome": item["nome"], "loja": item["loja"], "url": item["url"],
        "primeiro_visto": HOJE, "min_preco": item["preco"], "min_data": HOJE, "precos": {},
    })
    anterior_min, anterior_data = h["min_preco"], h["min_data"]
    anteriores = {d: v for d, v in h["precos"].items() if d != HOJE}
    h["nome"], h["url"] = item["nome"], item["url"]
    h["vendedor"], h["grupo"] = item.get("vendedor", ""), item.get("grupo", "")  # para comparar vendedores
    h["precos"][HOJE] = min(item["preco"], h["precos"].get(HOJE, 1e12))
    if item["preco"] < h["min_preco"]:
        h["min_preco"], h["min_data"] = item["preco"], HOJE
    dias = len(h["precos"])
    item["hist_dias"] = dias
    item["hist_desde"] = h["primeiro_visto"]
    item["hist_min_anterior"] = anterior_min if dias > 1 else None
    item["hist_min_data_anterior"] = anterior_data if dias > 1 else None
    item["no_menor_preco"] = dias > 1 and item["preco"] <= anterior_min
    item["hist_max_anterior"] = max(anteriores.values()) if anteriores else None
    # último preço diferente do atual (para "Estava R$ X até dd/mm")
    ultimo = next(((d, v) for d, v in sorted(anteriores.items(), reverse=True) if abs(v - item["preco"]) > 0.01), None)
    item["hist_ultimo_diferente"] = ultimo
    item["hist_monitorado_dias"] = (datetime.strptime(HOJE, "%Y-%m-%d") - datetime.strptime(h["primeiro_visto"], "%Y-%m-%d")).days
    return item


SELOS = {"Jogos": "[Mídia Física]", "Consoles": "[Console]", "Controles": "[Controle]", "Gift": "[Gift Card]", "Headsets": "[Headset]"}


def selo_formato(it):
    """Pelo nome do produto (a categoria da KaBuM às vezes vem errada), com o grupo da busca como reserva."""
    n = it["nome"].lower()
    if it["grupo"] == headsets.GRUPO:
        return "[Headset]"
    if "gift card" in n or "cartão presente" in n or "gift" in it["categoria"].lower():
        return "[Gift Card]"
    if n.startswith("controle") or "joy-con" in n or "dualsense" in n and not n.startswith("console"):
        return "[Controle]"
    if n.startswith("console") or n.startswith("playstation 5") or n.startswith("nintendo switch 2 "):
        return "[Console]"
    if n.startswith(("jogo", "game")):
        return "[Mídia Física]"
    return next((v for k, v in SELOS.items() if it["grupo"].startswith(k)), "[Mídia Física]")


# Só chamamos de "MENOR PREÇO HISTÓRICO" quando dá para afirmar isso com honestidade:
# o histórico é só o que o próprio bot viu (começou em 09/12/2026), então exige
# - um tempo mínimo de acompanhamento (HIST_MIN_DIAS, config "historico_min_dias"), e
# - que o preço tenha variado: um produto que sempre custou o mesmo não está "no menor preço",
#   está no preço de sempre (era o caso do Wolverine a R$ 319,99 parado há 9 dias).
# Antes disso, se o preço caiu de verdade, o selo é "BAIXOU DE PREÇO" (fato que dá para provar).
HIST_MIN_DIAS = 60
VARIACAO_MIN = 0.05   # o preço precisa ter estado pelo menos 5% acima do atual em algum dia
QUEDA_MIN = 0.03      # "baixou" só se caiu pelo menos 3% em relação ao último preço diferente


def configurar_historico(cfg):
    global HIST_MIN_DIAS
    HIST_MIN_DIAS = int(cfg.get("historico_min_dias", HIST_MIN_DIAS))


def situacao_historico(it):
    """'minimo', 'perto' (até 5% acima), 'baixou' (caiu desde a última vez que vimos) ou None."""
    m, preco = it.get("hist_min_anterior"), it["preco"]
    if not m:
        return None
    mx = it.get("hist_max_anterior") or 0
    variou = mx >= preco * (1 + VARIACAO_MIN)
    if variou and it.get("hist_monitorado_dias", 0) >= HIST_MIN_DIAS:
        if preco <= m:
            return "minimo"
        if preco <= m * 1.05:
            return "perto"
    ult = it.get("hist_ultimo_diferente")
    if ult and preco <= ult[1] * (1 - QUEDA_MIN) and preco <= m:
        return "baixou"
    return None


def dia_mes(data):
    d = datetime.strptime(data, "%Y-%m-%d")
    return f"{d.day:02d}/{MESES[d.month - 1]}"


def nome_curto(nome):
    n = re.sub(r"\s+-\s+[A-Z0-9-]{6,}$", "", nome)          # remove código do fim
    n = re.sub(r"^(Jogo|Game)\s+", "", n, flags=re.I)
    return n[:80]


def bullets(it):
    if it.get("bullets"):  # ofertas manuais: tópicos escritos pelo Clayton
        return it["bullets"][:2]
    b = []
    # a KaBuM usa datas a mais de um ano como "sem prazo": nesse caso não mostra
    if it.get("oferta_ate") and it["oferta_ate"] - time.time() < 60 * 86400:
        b.append("Oferta da loja até " + datetime.fromtimestamp(it["oferta_ate"], BRT).strftime("%d/%m às %Hh"))
    vend = (it.get("vendedor") or "").strip()
    if vend.lower().startswith("kabum"):
        b.append("Vendido e entregue pelo KaBuM!")
    elif vend:
        b.append(f"Vendido por {vend} (parceiro): confira a reputação")
    return b[:2]


def texto_do_cupom(cup):
    """"45% OFF" / "R$ 50 OFF" (vazio quando o valor do cupom não é conhecido)."""
    if not cup.get("valor"):
        return ""
    return f"{cup['valor']:g}% OFF".replace(".", ",") if cup["tipo"] == "pct" else f"{brl(cup['valor'])} OFF"


def montar_post(it, cfg, hora):
    sit = situacao_historico(it)
    cl = it.get("cupom_loja")  # cupom público da Shopee: o preço em destaque já é o final, com ele
    de, por = it["de"], cl["preco"] if cl else it["preco"]
    pct = round(100 * (1 - por / de)) if it["de"] > it["preco"] * 1.01 else 0
    pix = " no Pix" if it.get("parcelas") and it.get("pix", True) else ""
    cup = it.get("cupom") or {}
    if cup.get("preco_sem_cupom"):
        pix += " com cupom"
    if cl:
        pix += " com cupom"
    linha_preco = f"De ~{brl(de)}~ por *{brl(por)}*{pix} ({pct}% OFF)" if pct else f"Por *{brl(por)}*{pix}"
    b = bullets(it)
    L = []
    if cup:  # o cupom é o atrativo do canal: abre a legenda
        L.append(f"🎟️ *CUPOM {cup['codigo']}" + (f": {texto_do_cupom(cup)}*" if texto_do_cupom(cup) else "*"))
    if sit == "minimo":
        L += ["🏆 *MENOR PREÇO HISTÓRICO*", f"{selo_formato(it)} *{nome_curto(it['nome'])}* via {it['loja']}"]
    elif sit == "perto":
        L += ["📉 _PERTO DO MÍNIMO_", f"{selo_formato(it)} *{nome_curto(it['nome'])}* via {it['loja']}"]
    elif sit == "baixou":
        L += ["📉 *BAIXOU DE PREÇO*", f"{selo_formato(it)} *{nome_curto(it['nome'])}* via {it['loja']}"]
    else:
        emoji = "💳" if "Gift" in selo_formato(it) else "🎮"
        L += [f"{selo_formato(it)} *{nome_curto(it['nome'])}* via {it['loja']} {emoji}"]
    L += ["", linha_preco]
    if cl:  # não dá para confirmar pela API se o cupom ainda tem unidades: por isso o "se"
        L.append(f"🎟️ Cupom de *{brl(cl['reais'])} OFF* em compras a partir de {brl(cl['minimo'])}, se ele ainda estiver disponível")
        L.append(f"Sem cupom: {brl(it['preco'])}")
    if it.get("link_cupons"):
        L.append(f"👉 {'Resgate o cupom antes de comprar' if cl else 'Cupons do dia da Shopee'}: {it['link_cupons']}")
    if cup:
        L.append(f"👉 Toque para copiar o cupom: `{cup['codigo']}`")
    if cup.get("preco_sem_cupom"):
        L.append(f"Sem cupom: {brl(cup['preco_sem_cupom'])}{' no Pix' if it.get('parcelas') else ''}")
    elif it.get("parcelas"):
        L.append(f"ou {it['parcelas']} sem juros")
    if sit == "minimo":
        if it["preco"] < it["hist_min_anterior"]:
            L.append(f"📉 O menor preço até hoje era {brl(it['hist_min_anterior'])} em {mes_ano(it['hist_min_data_anterior'])}.")
        else:
            L.append(f"📉 Empata com o menor preço já registrado ({mes_ano(it['hist_min_data_anterior'])}).")
    elif sit == "perto":
        L.append(f"Menor preço registrado: {brl(it['hist_min_anterior'])} em {mes_ano(it['hist_min_data_anterior'])}.")
    elif sit == "baixou":
        d_ult, v_ult = it["hist_ultimo_diferente"]
        L.append(f"📉 Estava {brl(v_ult)} em {dia_mes(d_ult)}.")
    if it.get("preco_outros"):
        modelo = " (mesmo modelo, qualquer cor)" if it["grupo"].startswith("Controles") else ""
        L.append(f"💰 No outro vendedor mais barato que achamos{modelo}: {brl(it['preco_outros'])}.")
    L += [f"- {x}" for x in b]
    if cup:  # texto exigido pelas regras do programa de afiliados da KaBuM (Awin)
        L.append("_Sujeito a disponibilidade do lote de cupons_")
    L += ["", f"🛒 {it.get('link_curto') or link_afiliado(it, cfg)}"]
    if cfg.get("convite"):
        L += ["", f"Chama a galera: {cfg['convite']}"]
    return "\n".join(L)


def montar_mensagem(ofertas, cfg):
    hora = datetime.now(BRT).strftime("%Hh%M")
    sep = "\n\n────────── próximo post ──────────\n\n"
    return sep.join(montar_post(it, cfg, hora) for it in ofertas)


def encurtar(url):
    if re.match(r"https://(s\.shopee\.com\.br|shope\.ee)/", url):
        return url  # link de afiliado da Shopee já é curto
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
        cup = it.get("cupom") or {}
        dados = {
            "foto": foto, "selo": selo_formato(it).strip("[]").upper(),
            "preco_de": brl(de) if pct else "", "preco_por": brl(por),
            "desconto": f"{pct}%" if pct else "",
            "condicao": "à vista no Pix" if it.get("parcelas") else "",
            "parcelas": f"ou {it['parcelas']} sem juros" if it.get("parcelas") else "",
            "loja": it["loja"], "historico": {"minimo": "menor", "perto": "perto", "baixou": "baixou"}.get(sit, ""),
            "preco_loja": por,  # sem o cupom da Shopee: é com ele que o bot sabe se o produto baixou de novo
            "nota": it["nota"],  # o bot.py publica as maiores notas primeiro
        }
        if cup:
            dados["cupom"] = cup["codigo"]
            dados["cupom_valor"] = texto_do_cupom(cup)
        if cup.get("preco_sem_cupom"):
            dados["condicao"] = ("no Pix " if it.get("parcelas") else "") + "com cupom"
            dados["parcelas"] = "sem cupom " + brl(cup["preco_sem_cupom"])
        cl = it.get("cupom_loja")
        if cl:  # o preço grande é o final, com o cupom; a faixa laranja e a linha de baixo dizem que depende dele
            dados["preco_por"] = brl(cl["preco"])
            dados["desconto"] = f"{round(100 * (1 - cl['preco'] / de))}%" if pct else ""
            dados["cupom_valor"], dados["cupom_texto"] = f"{brl(cl['reais'])} OFF", "RESGATE NO LINK"
            dados["condicao"], dados["parcelas"] = "com cupom, se disponível", "sem cupom " + brl(it["preco"])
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


def tirar_repetidas(boas, hist, cfg):
    """Tira o que já está na fila ou já foi postado (inclusive em outra cor ou loja nas últimas 24h)."""
    agora = datetime.now(BRT)
    enviados = ler_json("enviados.json", {})
    na_fila = {i.get("chave") for i in ler_json("fila.json", [])}
    familias = {selecao.familia(k): None for k in na_fila if k}
    for k, v in enviados.items():
        if agora - datetime.fromisoformat(v["quando"]) < timedelta(hours=24):
            f, p = selecao.familia(k), v.get("preco")
            if f not in familias or (familias[f] is not None and p is not None and p < familias[f]):
                familias[f] = p
    novas = []
    for it in boas:
        k = chave_post(montar_post(it, cfg, ""))
        if k in na_fila:
            continue
        if k in enviados and not selecao.promocao_nova(it, hist[it["id"]]["precos"], enviados[k], agora, cfg):
            continue
        f = selecao.familia(k)
        if f in familias and not selecao.ficou_mais_barata(it["preco"], familias[f], cfg):
            continue
        familias[f] = it["preco"]
        novas.append(it)
    return novas


def cupons_shopee(itens, cfg):
    """Põe nos produtos da Shopee o cupom público que serve para o preço e o link da página de resgate."""
    da_shopee = [it for it in itens if it["loja"] == "Shopee"]
    if not da_shopee:
        return
    import shopee
    guardado, agora = ler_json("link_cupons_shopee.json", {}), int(time.time())
    if agora - guardado.get("quando", 0) > 7 * 86400 or not guardado.get("link"):
        link = shopee.link_dos_cupons(cfg)
        if link:
            guardado = {"link": link, "quando": agora}
            salvar_json("link_cupons_shopee.json", guardado)
    if not guardado.get("link"):
        return  # sem onde resgatar, o cupom não é anunciado
    cupons = shopee.cupons_do_dia(cfg)
    for it in da_shopee:
        it["link_cupons"] = guardado["link"]
        it["cupom_loja"] = shopee.melhor_cupom(it, cupons)


def juntar_candidatas(reserva, lidos, cfg):
    """Reserva desta coleta mais a das últimas coletas (o rodízio não lê todos os produtos toda vez).

    Um produto lido agora vale só pelo que mostrou agora: se subiu de preço ou acabou, sai da lista.
    Também sai o da Shopee guardado com um cupom que mudou ou acabou: volta quando for lido de novo.
    """
    agora = int(time.time())
    guardadas = [it for it in ler_json("candidatas.json", [])
                 if it["id"] not in lidos and agora - it["visto"] <= selecao.config(cfg)["candidatas_min"] * 60]
    if any(it["loja"] == "Shopee" for it in guardadas):
        import shopee
        cupons = shopee.cupons_do_dia(cfg)
        guardadas = [it for it in guardadas if it["loja"] != "Shopee"
                     or it.get("cupom_loja") == shopee.melhor_cupom(it, cupons)]
    todas = [dict(it, visto=agora) for it in reserva] + guardadas
    todas.sort(key=lambda it: (bool(it.get("cupom")), it["nota"]), reverse=True)
    salvar_json("candidatas.json", todas)
    return todas


def escolher_repeticao(boas, reserva, cfg):
    """Canal parado e sem oferta nova: devolve [uma oferta que não apareceu no canal há dias] ou [].

    Tenta primeiro as boas e depois a reserva, de preferência de um tipo diferente do último post
    (para não sair um controle atrás do outro).
    """
    c = selecao.config(cfg)
    if not c["repetir_parado_min"] or ler_json("fila.json", []):
        return []
    agora = datetime.now(BRT)
    # headset tem lugar próprio no canal: não atrasa a vez dos jogos
    enviados = {k: v for k, v in ler_json("enviados.json", {}).items() if not headsets.eh_headset(k)}
    ultimo = max((datetime.fromisoformat(v["quando"]) for v in enviados.values()), default=None)
    if ultimo and agora - ultimo < timedelta(minutes=c["repetir_parado_min"]):
        return []
    limite = timedelta(hours=c["repetir_apos_horas"])
    # a mesma oferta em outra cor ou loja também conta como postada há pouco
    recentes = {selecao.familia(k) for k, v in enviados.items() if agora - datetime.fromisoformat(v["quando"]) < limite}
    ultima = max(enviados, key=lambda k: datetime.fromisoformat(enviados[k]["quando"]), default="")
    livres = []
    for it in boas + reserva:  # cada lista já vem na ordem de prioridade
        k = chave_post(montar_post(it, cfg, ""))
        if selecao.familia(k) not in recentes:
            # alterna a loja e, dentro dela, o tipo de produto
            mesma_loja = k.rsplit("-via-", 1)[-1] == ultima.rsplit("-via-", 1)[-1]
            livres.append(((mesma_loja, tipo_do_post(k) == tipo_do_post(ultima)), it))
    return [min(livres, key=lambda x: x[0])[1]] if livres else []


def tipo_do_post(chave):
    """Categoria no começo da chave do post (controle, console, mídia-física, gift-card)."""
    return next((t for t in ("controle", "console", "gift-card") if chave.startswith(t)), "jogo")


def main():
    cfg = ler_json("config.json", {})
    configurar_historico(cfg)
    hist = ler_json("historico.json", {})
    agora = int(time.time())
    vistos, lidos = {}, set()
    for grupo, termo in cfg["buscas_kabum"].items():
        for p in kabum_busca(termo):
            it = kabum_normalizar(p, agora)
            lidos.add(it["id"])
            it["grupo"] = grupo
            if valido(it, cfg) and it["id"] not in vistos:
                vistos[it["id"]] = it
        time.sleep(2)
    # departamentos: trazem produtos (e cupons) que as buscas acima não mostram
    for dep in cfg.get("departamentos_kabum", []):
        for p in kabum_busca(dep, departamento=True) + kabum_paginas_extras(dep, cfg):
            it = kabum_normalizar(p, agora)
            lidos.add(it["id"])
            it["grupo"] = grupo_da_categoria(it["categoria"])
            if it["grupo"] and valido(it, cfg):
                vistos.setdefault(it["id"], it)
        time.sleep(2)
    if headsets.config(cfg)["ativo"]:
        for p in kabum_busca(headsets.config(cfg)["departamento"], departamento=True):
            it = kabum_normalizar(p, agora)
            if headsets.valido(it):
                it["grupo"], it["bullets"] = headsets.GRUPO, [headsets.compatibilidade(it["nome"]), "Vendido e entregue pelo KaBuM!"]
                it["nome"] = headsets.nome_do_post(it["nome"])
                vistos.setdefault(it["id"], it)
    # páginas dos cupons liberados pela Awin: só entram os produtos com o selo de um desses cupons
    try:
        import awin
        liberados = awin.cupons(cfg, sys.modules[__name__]) or {}
        for pag in awin.paginas(liberados, sys.modules[__name__]):
            for p in kabum_busca(pag, departamento=True):
                it = kabum_normalizar(p, agora)
                it["grupo"] = grupo_da_categoria(it["categoria"])
                if it["grupo"] and (it["cupom"] or {}).get("codigo") in liberados and valido(it, cfg):
                    vistos.setdefault(it["id"], it)
            time.sleep(1)
    except Exception as e:  # noqa
        print(f"[awin] páginas dos cupons falharam: {e}", file=sys.stderr)
    try:
        import shopee  # API de afiliados da Shopee (pula sozinha sem os segredos)
        for it in shopee.coletar(cfg, PASTA):
            vistos.setdefault(it["id"], it)
    except Exception as e:  # noqa
        print(f"[shopee] coleta falhou: {e}", file=sys.stderr)
    ml_cfg = dict(cfg.get("mercadolivre") or {}, excluir_palavras=cfg.get("excluir_palavras", []))
    try:
        import mercadolivre  # API oficial do Mercado Livre (pula sozinha sem os segredos)
        for it in mercadolivre.coletar(ml_cfg, sys.modules[__name__]):
            vistos.setdefault(it["id"], it)
    except Exception as e:  # noqa
        print(f"[ml] coleta falhou: {e}", file=sys.stderr)
    itens = [atualizar_historico(hist, it) for it in vistos.values()]
    cupons_shopee(itens, cfg)  # depois do histórico, que guarda o preço sem cupom
    salvar_json("historico.json", hist)
    # cupom depois do histórico: o histórico guarda o preço normal da loja (cupom acaba rápido)
    try:
        aplicar_cupons(itens, cfg)
    except Exception as e:  # noqa
        print(f"[cupom] falhou: {e}", file=sys.stderr)

    fones = [it for it in itens if it["grupo"] == headsets.GRUPO]
    itens = [it for it in itens if it["grupo"] != headsets.GRUPO]
    for it in fones:
        it["nota"] = headsets.avaliar(it, hist[it["id"]]["precos"], HOJE, cfg)
    fones = [it for it in fones if it["nota"] is not None]
    for it in itens:
        it["situacao"] = situacao_historico(it)
        it["nota"] = selecao.avaliar(it, hist[it["id"]]["precos"], HOJE, cfg)
    boas = [it for it in itens if it["nota"] is not None]
    # sem o link de afiliado (matt_word/matt_tool), o Mercado Livre só alimenta o histórico de preços
    boas = [it for it in boas if it["loja"] != "Mercado Livre" or it.get("link_afiliado")]
    boas.sort(key=lambda it: (bool(it.get("cupom")), it["nota"]), reverse=True)  # com cupom primeiro
    n_boas = len(boas)
    reserva, n_mercado = [], 0
    mercado = selecao.precos_do_mercado(hist, HOJE)
    for it in itens:
        if it["nota"] is None:
            precos = hist[it["id"]]["precos"]
            nota = selecao.avaliar_reserva(it, precos, HOJE, cfg)
            comparado = selecao.avaliar_mercado(it, precos, mercado, HOJE, cfg)
            if comparado:
                n_mercado += 1
                it["preco_outros"] = comparado[1]
                nota = max(nota or 0, comparado[0])
            if nota is not None:
                reserva.append(dict(it, nota=nota))
    reserva = juntar_candidatas(reserva, lidos | set(vistos), cfg)
    novas = tirar_repetidas(boas, hist, cfg)
    n_novas = len(novas)
    boas = novas or escolher_repeticao(boas, reserva, cfg)
    if boas and not n_novas:
        print(f"[repetição] canal parado e sem oferta nova: posta {boas[0]['nome']}")
    if not boas:
        boas = headsets.escolher(fones, ler_json("enviados.json", {}), ler_json("fila.json", []), datetime.now(BRT), cfg,
                                 lambda it: chave_post(montar_post(it, cfg, "")))
        if boas:
            print(f"[headset] posta {boas[0]['nome']}")
    # no máximo max_por_grupo por categoria, para variar
    # (cada loja tem as suas vagas, para a Shopee não tomar o lugar da KaBuM e vice-versa)
    # e o teto de ofertas por coleta também é por loja (a KaBuM sozinha enchia as 40 vagas)
    por_grupo, por_loja, final = {}, {}, []
    for it in boas:
        g = (it["loja"], it["grupo"])
        loja_cfg = cfg.get({"Shopee": "shopee", "Mercado Livre": "mercadolivre"}.get(it["loja"], ""))
        maximo = loja_cfg.get("max_por_grupo", 4) if loja_cfg else cfg.get("max_por_grupo", 3)
        teto = loja_cfg.get("max_ofertas", 12) if loja_cfg else cfg["max_ofertas_mensagem"]
        if por_grupo.get(g, 0) < maximo and por_loja.get(it["loja"], 0) < teto:
            final.append(it)
            por_grupo[g] = por_grupo.get(g, 0) + 1
            por_loja[it["loja"]] = por_loja.get(it["loja"], 0) + 1
    pasta_posts = gerar_posts(final, cfg) if cfg.get("gerar_artes", True) else ""
    salvar_json("ofertas_hoje.json", final)
    msg = montar_mensagem(final, cfg)
    with open(f"{PASTA}/mensagem_{HOJE}.txt", "w", encoding="utf-8") as f:
        f.write(msg)
    n_min = sum(1 for it in itens if it["situacao"] == "minimo")
    print(f"{len(itens)} produtos monitorados, {n_boas} valem a pena ({n_novas} ainda não postadas), {len(reserva)} de reserva ({n_mercado} mais baratas que nos outros vendedores), {len(fones)} headsets em oferta, {n_min} no menor preço histórico, "
          f"{len(final)} na mensagem. Artes e legendas em: {pasta_posts}")
    print(msg)


if __name__ == "__main__":
    main()
