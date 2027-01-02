"""Gera a arte 1080x1080 de uma oferta no padrão Gemba Games - Ofertas.

Uso:
  python3 gerar_arte.py dados.json saida.png

dados.json:
{
  "foto": "caminho/produto.jpg",
  "selo": "CONTROLE",            # MÍDIA FÍSICA, GIFT CARD, CONSOLE, CONTROLE...
  "preco_de": "R$ 499",
  "preco_por": "R$ 371,07",
  "desconto": "26%",
  "condicao": "à vista no Pix",   # opcional
  "parcelas": "ou 10x de R$ 39,90 sem juros",  # opcional
  "loja": "KaBuM!",               # vira a logo de assets/lojas/ (nome sem acento/espaço)
  "historico": "menor",          # "menor", "perto", "baixou" ou vazio
  "cupom": "TIOLOGAN",           # opcional: faixa de cupom na base do cartão
  "cupom_valor": "45% OFF",      # opcional: valor do cupom, na mesma faixa
  "cupom_texto": "RESGATE NO LINK",  # opcional: no lugar do código, para cupom sem código
  "recorte": [0.23, 0, 1, 1]      # opcional: corta a foto (frações)
}
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

AQUI = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(AQUI, "assets", "logo_gemba.png")
LOGOS_LOJAS = os.path.join(AQUI, "assets", "lojas")
FONTES = os.path.join(AQUI, "assets", "fonts") if os.path.isdir(os.path.join(AQUI, "assets", "fonts")) else "/usr/share/fonts/opentype/inter/"

W = H = 1080
FUNDO = (11, 13, 36)
ROXO = (155, 27, 255)
ROSA = (255, 31, 180)
LARANJA = (255, 162, 31)
BRANCO = (255, 255, 255)
CINZA = (169, 163, 191)


def fonte(nome, tam):
    return ImageFont.truetype(os.path.join(FONTES, nome), tam)


def degrade(w, h):
    """Degradê horizontal roxo -> rosa -> laranja."""
    img = Image.new("RGB", (w, h))
    px = img.load()
    for x in range(w):
        t = x / max(w - 1, 1)
        if t < 0.5:
            a, b, k = ROXO, ROSA, t / 0.5
        else:
            a, b, k = ROSA, LARANJA, (t - 0.5) / 0.5
        cor = tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))
        for y in range(h):
            px[x, y] = cor
    return img


def caixa_arredondada(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    return m


def logo_recortado():
    im = Image.open(LOGO).convert("RGBA")
    alfa = im.split()[3].point(lambda v: 255 if v > 200 else 0)
    return im.crop(alfa.getbbox())


def logo_da_loja(loja):
    """Logo da loja em assets/lojas/ (kabum.png, amazon.png, shopee.png, mercadolivre.png) ou None."""
    chave = "".join(c for c in (loja or "").lower() if c.isalnum())
    for nome in os.listdir(LOGOS_LOJAS) if os.path.isdir(LOGOS_LOJAS) else []:
        base = os.path.splitext(nome)[0]
        if base and chave.startswith(base):
            return Image.open(os.path.join(LOGOS_LOJAS, nome)).convert("RGBA")
    return None


def selo_da_loja(img, loja, x1, y0):
    """Cartão branco com a logo da loja, alinhado à direita em x1. Sem logo, escreve o nome."""
    dr = ImageDraw.Draw(img)
    logo = logo_da_loja(loja)
    if logo is None:
        dr.text((x1, y0 + 8), (loja or "").upper(), font=fonte("Inter-Black.otf", 34), fill=LARANJA, anchor="ra")
        return
    max_w, max_h = 210, 50
    k = min(max_w / logo.width, max_h / logo.height)
    logo = logo.resize((round(logo.width * k), round(logo.height * k)), Image.LANCZOS)
    px, py = 22, 12
    w, h = logo.width + 2 * px, max_h + 2 * py
    x0 = x1 - w
    dr.rounded_rectangle((x0, y0, x1, y0 + h), 14, fill=BRANCO)
    img.paste(logo, (x0 + px, y0 + (h - logo.height) // 2), logo)


def gerar(d, saida):
    img = Image.new("RGB", (W, H), FUNDO)
    dr = ImageDraw.Draw(img)

    # Cartão do produto com borda em degradê
    cx0, cy0, cx1, cy1 = 48, 150, W - 48, 760
    cw, ch = cx1 - cx0, cy1 - cy0
    borda = 8
    glow = Image.new("RGB", (W, H), FUNDO)
    glow.paste(degrade(cw, ch), (cx0, cy0), caixa_arredondada(cw, ch, 36))
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    img = Image.blend(img, glow, 0.55)
    dr = ImageDraw.Draw(img)
    img.paste(degrade(cw, ch), (cx0, cy0), caixa_arredondada(cw, ch, 36))
    iw, ih = cw - 2 * borda, ch - 2 * borda
    img.paste((255, 255, 255), (cx0 + borda, cy0 + borda), caixa_arredondada(iw, ih, 30))

    foto = Image.open(d["foto"]).convert("RGBA")
    fundo_branco = Image.new("RGBA", foto.size, (255, 255, 255, 255))
    foto = Image.alpha_composite(fundo_branco, foto).convert("RGB")  # png transparente fica sobre branco
    if d.get("recorte"):  # [esq, topo, dir, baixo] em fração da foto
        e, t, r, b = d["recorte"]
        foto = foto.crop((int(e * foto.width), int(t * foto.height), int(r * foto.width), int(b * foto.height)))
    texto_cupom = d.get("cupom") or d.get("cupom_texto")
    faixa_cupom = 116 if texto_cupom else 0  # a faixa do cupom ocupa a base do cartão
    lado = min(iw - 80, ih - 40 - faixa_cupom)
    foto.thumbnail((lado, lado), Image.LANCZOS)
    if foto.width < lado and foto.height < lado:
        k = lado / max(foto.size)
        foto = foto.resize((int(foto.width * k), int(foto.height * k)), Image.LANCZOS)
    fx = cx0 + (cw - foto.width) // 2
    fy = cy0 + (ch - faixa_cupom - foto.height) // 2
    img.paste(foto, (fx, fy))
    dr = ImageDraw.Draw(img)

    # Selo de formato (canto superior esquerdo do cartão)
    f_selo = fonte("Inter-Black.otf", 28)
    selo = d.get("selo", "").upper()
    if selo:
        tw = dr.textlength(selo, font=f_selo)
        x0, y0 = cx0 + 28, cy0 + 28
        dr.rounded_rectangle((x0, y0, x0 + tw + 40, y0 + 52), 12, fill=FUNDO)
        dr.text((x0 + 20, y0 + 26), selo, font=f_selo, fill=BRANCO, anchor="lm")

    # Selo de histórico (canto superior direito do cartão)
    hist = d.get("historico", "")
    if hist in ("menor", "perto", "baixou"):
        txt = {"menor": "MENOR PREÇO HISTÓRICO", "perto": "PERTO DO MÍNIMO", "baixou": "BAIXOU DE PREÇO"}[hist]
        f_h = fonte("Inter-Black.otf", 28)
        tw = dr.textlength(txt, font=f_h)
        x1, y0 = cx1 - 28, cy0 + 28
        x0 = x1 - tw - 44
        cor = LARANJA if hist == "menor" else ROXO
        dr.rounded_rectangle((x0, y0, x1, y0 + 52), 12, fill=cor)
        dr.text(((x0 + x1) / 2, y0 + 26), txt, font=f_h, fill=FUNDO if hist == "menor" else BRANCO, anchor="mm")

    # Cupom: faixa em toda a base do cartão, estilo tíquete ("CUPOM 45% OFF | TIOLOGAN")
    if texto_cupom:
        x0, x1, y1 = cx0 + 24, cx1 - 24, cy1 - 24
        y0 = y1 - 100
        dr.rounded_rectangle((x0, y0, x1, y1), 18, fill=LARANJA)
        meio = (y0 + y1) / 2
        valor = d.get("cupom_valor", "")
        f_v = fonte("Inter-Black.otf", 46)
        if valor:
            dr.text((x0 + 30, meio - 24), "CUPOM", font=fonte("Inter-Bold.otf", 24), fill=FUNDO, anchor="lm")
            dr.text((x0 + 30, meio + 17), valor, font=f_v, fill=FUNDO, anchor="lm")
            xs = x0 + 30 + dr.textlength(valor, font=f_v) + 30
        else:
            t = "USE O CUPOM"
            f_t = fonte("Inter-Black.otf", 34)
            dr.text((x0 + 30, meio), t, font=f_t, fill=FUNDO, anchor="lm")
            xs = x0 + 30 + dr.textlength(t, font=f_t) + 30
        for r in (y0, y1):  # recortes do tíquete
            dr.ellipse((xs - 13, r - 13, xs + 13, r + 13), fill=BRANCO)
        for yy in range(int(y0) + 20, int(y1) - 18, 14):  # picote
            dr.line((xs, yy, xs, yy + 7), fill=FUNDO, width=3)
        codigo, tam = texto_cupom.upper(), 64
        while tam > 24 and dr.textlength(codigo, font=fonte("Inter-Black.otf", tam)) > x1 - xs - 50:
            tam -= 2
        dr.text(((xs + x1) / 2, meio), codigo, font=fonte("Inter-Black.otf", tam), fill=FUNDO, anchor="mm")

    # Faixa de preço
    base = 790
    f_de = fonte("Inter-SemiBold.otf", 38)
    if d.get("preco_de"):
        de = "De " + d["preco_de"]
        dr.text((56, base + 8), de, font=f_de, fill=CINZA)
        dw = dr.textlength(de, font=f_de)
        dr.line((56 + 50, base + 31, 56 + dw, base + 31), fill=CINZA, width=4)

    f_por = fonte("Inter-BlackItalic.otf", 118)
    dr.text((50, base + 52), d["preco_por"], font=f_por, fill=BRANCO)
    pw = dr.textlength(d["preco_por"], font=f_por)

    # Etiqueta de desconto
    if d.get("desconto"):
        f_off = fonte("Inter-Black.otf", 40)
        off = d["desconto"] + " OFF"
        ow = dr.textlength(off, font=f_off)
        ox0 = min(50 + pw + 30, W - 48 - ow - 40)
        dr.rounded_rectangle((ox0, base + 92, ox0 + ow + 40, base + 152), 14, fill=ROSA)
        dr.text((ox0 + 20 + ow / 2, base + 122), off, font=f_off, fill=BRANCO, anchor="mm")

    # Linha de condição + parcelas + loja
    f_inf = fonte("Inter-Medium.otf", 30)
    partes = [p for p in (d.get("condicao"), d.get("parcelas")) if p]
    if partes:
        dr.text((56, base + 200), "  ·  ".join(partes), font=f_inf, fill=CINZA)
    selo_da_loja(img, d.get("loja", ""), W - 48, base)

    # Faixa do topo: logo + convite
    logo = logo_recortado()
    lh = 92
    logo = logo.resize((int(logo.width * lh / logo.height), lh), Image.LANCZOS)
    img.paste(logo, (48, 26), logo)
    f_conv = fonte("Inter-Bold.otf", 26)
    f_conv2 = fonte("Inter-Black.otf", 30)
    dr.text((W - 48, 44), "OFERTAS DE GAMES", font=f_conv, fill=CINZA, anchor="ra")
    dr.text((W - 48, 80), "PREÇO BOM DE VERDADE", font=f_conv2, fill=BRANCO, anchor="ra")

    # Barra de degradê no rodapé
    img.paste(degrade(W, 10), (0, H - 10))
    img.save(saida, quality=92)


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        dados = json.load(f)
    gerar(dados, sys.argv[2])
    print("ok", sys.argv[2])
