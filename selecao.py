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
    t = re.sub(r"^(midia-fisica|gift-card|console|controle)-", "", t)
    t = re.sub(r"playstation-([45])\b", r"ps\1", t)
    t = re.sub(r"\bps-([45])\b", r"ps\1", t)
    return " ".join(sorted({p for p in t.split("-") if p and p not in _IGNORAR}))
