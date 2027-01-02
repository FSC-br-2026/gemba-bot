#!/usr/bin/env python3
"""Decide quais ofertas valem a pena ir para o grupo (usado por ofertas.py e bot.py).

O desconto que conta é o real: preço final (com cupom) comparado ao preço normal do produto, que é a
mediana dos últimos dias no nosso histórico. O "De" da loja só vale para produto ainda sem histórico.
Ajustes em config/ofertas.json, chave "selecao".
"""
import re, statistics, unicodedata
from datetime import datetime, timedelta

PADRAO = {
    "desconto_real_pct": {"Jogos": 15, "Controles": 15, "Consoles": 8, "Gift": 5},
    "historico_dias": 30,          # janela usada para calcular o preço normal
    "historico_min_dias": 5,       # menos dias que isso = produto sem histórico
    "sem_historico_pct": 30,       # desconto da loja exigido de produto sem histórico
    "sem_historico_vendedores": ["kabum"],  # só confia no "De" destes vendedores
    "acima_do_minimo_pct": 5,      # precisa estar no máximo 5% acima do menor preço da janela
    "queda_para_repetir_pct": 5,   # já postada só volta se ficar pelo menos 5% mais barata...
    "dias_para_repetir": 7,        # ...ou se subiu e caiu de novo, depois de 7 dias
    "repetir_parado_min": 240,     # canal parado há tantos minutos e nada novo: posta uma oferta já conhecida (0 = nunca)
    "repetir_apos_horas": 168,     # ...que não tenha aparecido no canal nesse tempo (7 dias)
    "reserva_desconto_pct": 20,    # ...ou um produto vendido pela KaBuM com esse desconto na loja (0 = desliga)
    "mercado_pct": 15,             # ...ou um jogo com preço pelo menos 15% menor que o de todos os outros vendedores (0 = desliga)
    "mercado_controles_pct": 10,   # o mesmo para controles oficiais, que variam menos de preço
    "mercado_max_vezes": 1.5,      # rival parceiro acima de 1,5x o preço da oferta é preço inflado: sozinho não serve de comparação
    "candidatas_min": 180,         # oferta de reserva vista há até tantos minutos ainda pode ser postada
    "excluir_palavras": ["carregador", "charging", "dock", "câmera", "camera"],
}


def config(cfg):
    return {**PADRAO, **(cfg.get("selecao") or {})}


def minimo_do_grupo(it, c):
    return next((v for k, v in c["desconto_real_pct"].items() if it["grupo"].startswith(k)), 15)


def excluido(it, c):
    nome = it["nome"].lower()
    return any(re.search(r"\b" + re.escape(p) + r"\b", nome) for p in c["excluir_palavras"])


def precos_da_janela(precos, hoje, c):
    inicio = (datetime.strptime(hoje, "%Y-%m-%d") - timedelta(days=c["historico_dias"])).strftime("%Y-%m-%d")
    return [v for d, v in precos.items() if inicio <= d < hoje]


def avaliar(it, precos, hoje, cfg):
    """Nota da oferta (% de desconto real) ou None se não vale postar. precos: {dia: preço} do histórico."""
    c = config(cfg)
    if excluido(it, c):
        return None
    antes = precos_da_janela(precos, hoje, c)
    if len(antes) >= c["historico_min_dias"]:
        normal, exigido = statistics.median(antes), minimo_do_grupo(it, c)
        if it["preco"] > min(antes) * (1 + c["acima_do_minimo_pct"] / 100):
            return None
    else:
        vendedor = (it.get("vendedor") or "").strip().lower()
        if it["loja"] == "Shopee" or not any(vendedor.startswith(v) for v in c["sem_historico_vendedores"]):
            return None
        normal, exigido = it["de"], c["sem_historico_pct"]
    if normal <= 0:
        return None
    nota = round(100 * (1 - it["preco"] / normal), 1)
    return nota if nota >= exigido else None


def avaliar_reserva(it, precos, hoje, cfg):
    """Nota (% de desconto da loja) da oferta que só serve para variar o canal quando não há nada novo, ou None.

    São preços bons que não mudaram há dias, por isso não passam em avaliar(). Exige vendedor de confiança
    (o "De" de parceiro não é confiável) e o menor preço que o bot já viu na janela.
    """
    c = config(cfg)
    vendedor = (it.get("vendedor") or "").strip().lower()
    if (not c["reserva_desconto_pct"] or excluido(it, c)
            or not any(vendedor.startswith(v) for v in c["sem_historico_vendedores"])):
        return None
    antes = precos_da_janela(precos, hoje, c)
    preco_loja = (it.get("cupom") or {}).get("preco_sem_cupom") or it["preco"]  # o histórico não inclui cupom
    if len(antes) < c["historico_min_dias"] or preco_loja > min(antes) or it["de"] <= 0:
        return None
    nota = round(100 * (1 - it["preco"] / it["de"]), 1)
    return nota if nota >= c["reserva_desconto_pct"] else None


# ---------------- Comparação entre vendedores ----------------
_GENERICAS = set("""jogo jogos game games para de do da dos das e em com o a no na the of midia fisica novo lacrado original
sony nintendo playstation switch ps4 ps5 standard standart edition edicao padrao br eur pt portugues dublado legendado
legendas uae us usa eua lancamento envio imediato pronta entrega versao nacional
xbox one series x s""".split())
# cores de fábrica do controle oficial do Xbox (nem todo anúncio escreve "Microsoft")
_XBOX_OFICIAL = re.compile(r"microsoft|velocity green|carbon black|robot white|shock blue|pulse red|electric volt|"
                           r"deep pink|astral purple|sky cipher|ghost cipher|heart breaker|ice breaker|storm breaker")


def chave_controle(t):
    """Só os controles oficiais padrão, sem separar por cor: DualSense a R$ 460 não é barato se há outro a R$ 370."""
    if re.search(r"\b(edge|elite|access|adaptive|usado|com fio|kit|para xbox)\b", t):
        return None
    if "dualsense" in t and re.search(r"sony|ps ?5|playstation ?5", t):
        return ("controle", "dualsense")
    if "xbox" in t and _XBOX_OFICIAL.search(t):
        return ("controle", "xbox sem fio")
    return None


def chave_produto(nome, grupo="Jogos"):
    """(plataforma, palavras do título) para reconhecer o mesmo jogo em vendedores diferentes, ou None.

    Palavras como Deluxe, Ultimate e Remake ficam na chave: edições diferentes não são comparadas.
    """
    t = unicodedata.normalize("NFKD", nome.replace("’", "'")).encode("ascii", "ignore").decode().lower().replace("'", "")
    if grupo.startswith("Controles"):
        return chave_controle(t)
    plataformas = set()
    for p, padrao in (("ps5", r"\bps ?5|playstation ?5"), ("ps4", r"\bps ?4|playstation ?4"),
                      ("sw2", r"switch ?2"), ("sw", r"switch(?! ?2)"), ("xbox", r"xbox")):
        if re.search(padrao, t):
            plataformas.add(p)
    if len(plataformas) != 1:
        return None
    t = re.sub(r"\s-\s+(?=[a-z0-9-]*\d{3})[a-z0-9-]{6,}$", "", t)  # código do fabricante no fim
    t = re.sub(r"playstation ?[45]|\bps ?[45]|switch ?2", " ", t)
    palavras = {p for p in re.findall(r"[a-z0-9]+", t) if p not in _GENERICAS}
    return (plataformas.pop(), " ".join(sorted(palavras))) if palavras else None


def _vendedor(nome):
    v = re.sub(r"[^a-z0-9]", "", (nome or "").lower())
    return "kabum" if v.startswith("kabum") else v  # a KaBuM também vende na Shopee


def precos_do_mercado(hist, hoje):
    """{chave do produto: {vendedor: menor preço}} dos jogos e controles vistos hoje ou ontem em qualquer loja."""
    ontem = (datetime.strptime(hoje, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    mercado = {}
    for h in hist.values():
        preco = h["precos"].get(hoje) or h["precos"].get(ontem)
        if not preco or not h.get("vendedor") or not (h.get("grupo") or "").startswith(("Jogos", "Controles")):
            continue
        k = chave_produto(h["nome"], h["grupo"])
        if k:
            v = _vendedor(h["vendedor"])
            vendedores = mercado.setdefault(k, {})
            vendedores[v] = min(preco, vendedores.get(v, preco))
    return mercado


def avaliar_mercado(it, precos, mercado, hoje, cfg):
    """(nota, menor preço dos outros vendedores) do jogo ou controle bem mais barato que em qualquer outro vendedor, ou None."""
    c = config(cfg)
    if not c["mercado_pct"] or not it["grupo"].startswith(("Jogos", "Controles")) or excluido(it, c):
        return None
    antes = precos_da_janela(precos, hoje, c)
    if antes and it["preco"] > min(antes) * (1 + c["acima_do_minimo_pct"] / 100):
        return None
    preco = (it.get("cupom_loja") or {}).get("preco") or it["preco"]  # com o cupom público da loja, se houver
    outros = {v: p for v, p in mercado.get(chave_produto(it["nome"], it["grupo"]), {}).items() if v != _vendedor(it.get("vendedor"))}
    if not outros:
        return None
    menor = min(outros.values())
    if "kabum" not in outros and menor > it["preco"] * c["mercado_max_vezes"]:
        return None
    nota = round(100 * (1 - preco / menor), 1)
    exigido = c["mercado_controles_pct"] if it["grupo"].startswith("Controles") else c["mercado_pct"]
    return (nota, menor) if nota >= exigido else None


def ficou_mais_barata(preco, anterior, cfg):
    return (preco is not None and anterior is not None
            and preco <= anterior * (1 - config(cfg)["queda_para_repetir_pct"] / 100))


def promocao_nova(it, precos, postado, agora, cfg):
    """A oferta já postada pode voltar? Só com queda de verdade ou se o preço subiu e caiu de novo."""
    if ficou_mais_barata(it["preco"], postado.get("preco"), cfg):
        return True
    c, quando = config(cfg), datetime.fromisoformat(postado["quando"])
    if agora - quando < timedelta(days=c["dias_para_repetir"]):
        return False
    dia = quando.strftime("%Y-%m-%d")
    return any(d > dia and v >= it["preco"] * 1.1 for d, v in precos.items() if d < agora.strftime("%Y-%m-%d"))


# Palavras que não mudam o produto: a mesma oferta em outra cor ou em outra loja conta como repetida.
_IGNORAR = set("""jogo game para de do da e com o a em no na midia fisica novo lacrado original sem fio bluetooth wireless
sony controle console branco preto azul rosa vermelho verde cinza roxo amarelo laranja dourado prata menta claro escuro
black white blue red pink gray grey green purple midnight cosmic starlight nova galactic sterling silver camouflage
volcanic cobalt chroma teal indigo pearl neon""".split())


def familia(chave):
    """Identifica o produto pela chave do post, sem loja, cor e palavras genéricas."""
    t = unicodedata.normalize("NFKD", chave).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"-via-[a-z0-9-]+$", "", t)
    t = re.sub(r"^(midia-fisica|gift-card|console|controle|headset)-", "", t)
    t = re.sub(r"playstation-([45])\b", r"ps\1", t)
    t = re.sub(r"\bps-([45])\b", r"ps\1", t)
    return " ".join(sorted({p for p in t.split("-") if p and p not in _IGNORAR}))
