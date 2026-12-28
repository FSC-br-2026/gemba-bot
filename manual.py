#!/usr/bin/env python3
"""Ofertas enviadas na mão pelo Clayton (Amazon enquanto não há API, ou qualquer loja).

Como mandar: no Telegram, abra a conversa com o bot e envie (de preferência com a foto/print do produto,
e o texto na legenda da foto):

    https://link.amazon/xxxxxx
    Controle DualSense Midnight Black
    de 499 por 379,90
    10x de 37,99           (opcional)
    Cupom GAMER10          (opcional, código em maiúsculas: ganha destaque na arte e na legenda)
    Frete grátis           (opcional: até 2 linhas extras viram tópicos)

O bot lê as mensagens, monta arte + legenda no padrão do grupo e põe a oferta no começo da fila.
Só aceita mensagens do id em TELEGRAM_ADMIN_ID. Sem esse segredo, responde dizendo qual é o seu id.

Uso:  python3 manual.py <pasta_dados>     (usa TELEGRAM_TOKEN, TELEGRAM_ADMIN_ID e config.json da pasta)
"""
import json, os, re, subprocess, sys, urllib.parse, urllib.request
from datetime import datetime

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import ofertas as O  # noqa: E402  (mesmas regras de legenda, selo e histórico da coleta automática)

PASTA = O.PASTA
TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
ADMIN = os.environ.get("TELEGRAM_ADMIN_ID", "").strip()
API = f"https://api.telegram.org/bot{TOKEN}"

AJUDA = ("Mande a oferta assim (com a foto do produto, e o texto na legenda):\n\n"
         "https://link.amazon/xxxxxx\nNome do produto\nde 499 por 379,90\n10x de 37,99 (opcional)\n"
         "Cupom GAMER10 (opcional)\nObservação (opcional, até 2 linhas)\n\n"
         "Use o link curto do SiteStripe (link.amazon ou amzn.to), que já leva a sua tag.")


def tg(metodo, **params):
    req = urllib.request.Request(f"{API}/{metodo}", data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


def responder(chat, texto):
    try:
        tg("sendMessage", chat_id=chat, text=texto, disable_web_page_preview=True)
    except Exception as e:  # noqa
        print("[manual] falha ao responder:", e, file=sys.stderr)


def numero(txt):
    """'1.299,90' / 'R$ 379,9' / '379.90' / '499' -> float"""
    t = re.sub(r"[^\d.,]", "", txt)
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.search(r"\.\d{3}$", t):
        t = t.replace(".", "")
    return float(t)


NUM = r"(?:R\$\s*)?(\d[\d.]*(?:,\d{1,2})?)"


def loja_do_link(url):
    h = urllib.parse.urlparse(url).netloc.lower()
    if "amzn." in h or "amazon" in h or "amzlinks." in h or h == "a.co":
        return "Amazon"
    if "kabum" in h:
        return "KaBuM!"
    if "shopee" in h or "shp.ee" in h:
        return "Shopee"
    if "mercadolivre" in h or "mercadolibre" in h:
        return "Mercado Livre"
    return h.replace("www.", "").split(".")[0].capitalize()


CURTOS_AMAZON = ("amzn.to", "link.amazon", "amzlinks.in", "a.co")  # links curtos do SiteStripe: já levam a tag


def link_curto_amazon(url):
    h = urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")
    return h in CURTOS_AMAZON


def ajustar_link(url, cfg):
    """Amazon: mantém o link curto do SiteStripe e põe a tag em links longos. Nada de encurtador de terceiros."""
    p = urllib.parse.urlparse(url)
    if "amazon." in p.netloc and not link_curto_amazon(url):
        q = dict(urllib.parse.parse_qsl(p.query))
        if cfg.get("amazon_tag") and not q.get("tag"):
            q["tag"] = cfg["amazon_tag"]
        m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", p.path)
        caminho = f"/dp/{m.group(1)}" if m else p.path
        return urllib.parse.urlunparse(("https", p.netloc, caminho, "", urllib.parse.urlencode(q), ""))
    return url


def interpretar(texto):
    linhas = [l.strip() for l in (texto or "").splitlines() if l.strip()]
    url = nome = parcelas = None
    de = por = None
    loja = cupom = None
    extras = []
    for l in linhas:
        m = re.search(r"https?://\S+", l)
        if m and not url:
            url = m.group(0)
            continue
        low = l.lower()
        if low.startswith("loja:"):
            loja = l.split(":", 1)[1].strip()
            continue
        # "Cupom GAMER10": o código precisa estar em maiúsculas ("cupom na página" continua sendo observação)
        mc = re.match(r"(?i:(?:use o )?cupom)\s*:?\s*([A-Z0-9_-]{3,30})$", l)
        if mc and cupom is None:
            cupom = mc.group(1)
            continue
        mp = re.search(r"\bpor\s+" + NUM, l, re.I)
        if mp and por is None:
            por = numero(mp.group(1))
            md = re.search(r"\bde\s+" + NUM, l, re.I)
            if md:
                de = numero(md.group(1))
            continue
        mx = re.search(r"(\d{1,2})\s*x\s*(?:de\s*)?" + NUM, l, re.I)
        if mx and parcelas is None:
            parcelas = f"{mx.group(1)}x de {O.brl(numero(mx.group(2)))}"
            continue
        if por is None and re.fullmatch(NUM, l):
            por = numero(l)
            continue
        if nome is None:
            nome = l
        else:
            extras.append(l.lstrip("-•* ").strip())
    return {"url": url, "nome": nome, "de": de, "por": por, "parcelas": parcelas, "loja": loja,
            "cupom": cupom, "extras": extras[:2]}


def baixar_foto(msg, destino):
    fotos = msg.get("photo") or []
    doc = msg.get("document") or {}
    fid = fotos[-1]["file_id"] if fotos else (doc.get("file_id") if doc.get("mime_type", "").startswith("image/") else None)
    if not fid:
        return None
    caminho = tg("getFile", file_id=fid)["result"]["file_path"]
    with open(destino, "wb") as f:
        f.write(urllib.request.urlopen(f"https://api.telegram.org/file/bot{TOKEN}/{caminho}", timeout=60).read())
    return destino


def criar_post(msg, d, cfg, hist):
    quando = datetime.fromtimestamp(msg["date"], O.BRT)
    loja = d["loja"] or loja_do_link(d["url"])
    link = ajustar_link(d["url"], cfg)
    if loja != "Amazon":  # Amazon exige link que deixe claro que vai para a Amazon (amzn.to ou amazon.com.br)
        link = O.encurtar(link)
    de = d["de"] if d["de"] and d["de"] > d["por"] else d["por"]
    it = {
        "id": f"manual:{loja.lower()}:{O.slug(O.nome_curto(d['nome']))}",
        "loja": loja, "nome": d["nome"], "categoria": "", "grupo": "Jogos",
        "preco": round(d["por"], 2), "de": round(de, 2), "url": link, "link_curto": link,
        "parcelas": d["parcelas"] or "", "pix": loja != "Amazon", "bullets": d["extras"],
        "cupom": {"codigo": d["cupom"]} if d["cupom"] else None,
        "oferta_ate": None, "vendedor": "", "disponivel": True, "imagem": "",
    }
    O.atualizar_historico(hist, it)
    sit = O.situacao_historico(it)

    pasta = os.path.join(cfg.get("pasta_posts") or os.path.join(PASTA, "posts"), f"{O.HOJE}_manual")
    os.makedirs(pasta, exist_ok=True)
    n = len([f for f in os.listdir(pasta) if f.endswith(".txt")]) + 1
    base = os.path.join(pasta, f"{n:02d}-{O.slug(O.nome_curto(d['nome']))}")
    foto = baixar_foto(msg, base + ".jpg") or os.path.join(AQUI, "assets", "logo_gemba.png")

    pct = round(100 * (1 - it["preco"] / it["de"])) if it["de"] > it["preco"] * 1.01 else 0
    arte = {
        "foto": foto, "selo": O.selo_formato(it).strip("[]").upper(),
        "preco_de": O.brl(it["de"]) if pct else "", "preco_por": O.brl(it["preco"]),
        "desconto": f"{pct}%" if pct else "",
        "condicao": "à vista no Pix" if it["parcelas"] and it["pix"] else "",
        "parcelas": f"ou {it['parcelas']} sem juros" if it["parcelas"] else "",
        "loja": loja, "historico": {"minimo": "menor", "perto": "perto", "baixou": "baixou"}.get(sit, ""),
        "cupom": d["cupom"] or "",
    }
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(arte, f, ensure_ascii=False)
    with open(base + ".txt", "w", encoding="utf-8") as f:
        f.write(O.montar_post(it, cfg, quando.strftime("%Hh%M")))
    r = subprocess.run([sys.executable, os.path.join(AQUI, "gerar_arte.py"), base + ".json", base + ".png"],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("arte: " + r.stderr[-300:])
    return it, sit, foto.endswith(".jpg")


def main():
    if not TOKEN:
        print("[manual] sem TELEGRAM_TOKEN, nada a fazer."); return
    cfg = O.ler_json("config.json", {})
    O.configurar_historico(cfg)
    estado = O.ler_json("estado.json", {})
    hist = O.ler_json("historico.json", {})
    offset = estado.get("tg_offset", 0)
    r = tg("getUpdates", offset=offset, timeout=0, allowed_updates=["message"])
    novas, ja_avisados = 0, set()
    for u in r.get("result", []):
        offset = max(offset, u["update_id"] + 1)
        msg = u.get("message")
        if not msg or msg.get("chat", {}).get("type") != "private":
            continue
        uid, chat = str(msg["from"]["id"]), msg["chat"]["id"]
        if not ADMIN:
            if uid in ja_avisados:
                continue
            ja_avisados.add(uid)
            responder(chat, f"Seu id do Telegram é {uid}. Cadastre esse número no segredo TELEGRAM_ADMIN_ID do GitHub "
                            "para o bot aceitar suas ofertas.")
            continue
        if uid != ADMIN:
            continue
        texto = msg.get("caption") or msg.get("text") or ""
        if texto.strip().lower() in ("/start", "/ajuda", "ajuda"):
            responder(chat, AJUDA); continue
        d = interpretar(texto)
        if not d["url"]:  # "oi", perguntas etc.: manda o modelo uma vez só
            if uid not in ja_avisados:
                ja_avisados.add(uid)
                responder(chat, f"Oi! Seu id é {uid}.\n\n" + AJUDA)
            continue
        falta = [n for n, v in (("o link", d["url"]), ("o nome do produto numa linha", d["nome"]),
                                 ("o preço (ex.: de 499 por 379,90)", d["por"])) if not v]
        if falta:
            dica = ("\n(A prévia do link que o Telegram mostra eu não consigo ler, então escreva o nome.)"
                    if not d["nome"] else "")
            responder(chat, "Quase! Faltou " + " e ".join(falta) + "." + dica + "\n\n" + AJUDA); continue
        if (loja_do_link(d["url"]) == "Amazon" and not link_curto_amazon(d["url"]) and "tag=" not in d["url"]
                and not cfg.get("amazon_tag")):
            responder(chat, "Esse link da Amazon está sem a sua tag de associado. Mande o link do SiteStripe (botão 'Obter link')."); continue
        try:
            it, sit, com_foto = criar_post(msg, d, cfg, hist)
        except Exception as e:  # noqa
            print("[manual] erro:", e, file=sys.stderr)
            responder(chat, f"Deu erro ao montar o post: {e}"); continue
        novas += 1
        extra = {"minimo": " 🏆 Menor preço já registrado!", "perto": " 📉 Perto do menor já registrado.",
                 "baixou": " 📉 Baixou desde a última vez."}.get(sit, "")
        responder(chat, f"✅ Recebido: {O.nome_curto(it['nome'])} por {O.brl(it['preco'])} ({it['loja']}).{extra}\n"
                        "Vai para o início da fila e sai nos próximos minutos (das 8h às 22h30)."
                        + ("" if com_foto else "\nDica: mande junto a foto ou print do produto para a arte ficar completa."))
    estado = O.ler_json("estado.json", {})  # relê: o bot.py pode ter gravado no meio tempo
    estado["tg_offset"] = offset
    O.salvar_json("estado.json", estado)
    O.salvar_json("historico.json", hist)
    print(f"[manual] {novas} oferta(s) manual(is) recebida(s).")


if __name__ == "__main__":
    main()
