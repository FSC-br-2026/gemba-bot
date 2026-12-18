#!/usr/bin/env python3
"""Gemba Games - Ofertas: publicador automático (Telegram + WhatsApp).

Lê os posts gerados pela rotina (posts/<data>[_tarde]/NN-*.png + .txt), põe numa fila
e publica um por vez, espaçados, dentro da janela de horário.

Uso:
  python3 -I bot.py enfileirar        # pega os posts novos da rotina
  python3 -I bot.py enviar            # publica o próximo da fila (rodar a cada 5 min via cron)
  python3 -I bot.py status            # mostra a fila
  python3 -I bot.py enviar 3          # publica até 3, com intervalo_min entre eles
  python3 -I bot.py ciclo 50          # por 50 min: publica 1 a cada pausa_min (5 a 8 min)
  python3 -I bot.py teste-telegram    # manda 1 mensagem de teste para os destinos do Telegram
  python3 -I bot.py descobrir-id      # lista os chats que falaram com o bot (para achar o id do canal)
Arquivos (na pasta do bot): config.json, fila.json, enviados.json
"""
import base64, glob, html, json, os, random, re, sys, time, urllib.request, uuid
from datetime import datetime, timedelta, timezone

BRT = timezone(timedelta(hours=-3))
PASTA = os.environ.get("BOT_DADOS") or os.path.dirname(os.path.abspath(__file__))


def ler(nome, padrao):
    try:
        with open(os.path.join(PASTA, nome), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return padrao


def salvar(nome, dados):
    tmp = os.path.join(PASTA, nome + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(PASTA, nome))


def agora():
    return datetime.now(BRT)


def chave(legenda):
    """Identifica a oferta pela linha "[Categoria] *nome* via loja" (ignora selos como MENOR PREÇO HISTÓRICO)."""
    linhas = [l for l in legenda.strip().splitlines() if l.strip()]
    linha = next((l for l in linhas if " via " in l), linhas[0])
    return re.sub(r"\W+", "-", linha.lower()).strip("-")


def preco(legenda):
    m = re.search(r"por \*R\$ ([\d.,]+)\*", legenda)
    return float(m.group(1).replace(".", "").replace(",", ".")) if m else None


# ---------------- fila ----------------
def enfileirar(cfg):
    fila, enviados = ler("fila.json", []), ler("enviados.json", {})
    # limpa chaves antigas que não identificam um produto (ex.: só o selo "menor preço histórico")
    enviados = {k: v for k, v in enviados.items() if "-via-" in k}
    salvar("enviados.json", enviados)
    na_fila = {i["chave"] for i in fila}
    criados = ler("criados.json", {})
    reprise_lim = agora() - timedelta(hours=cfg.get("reprise_horas", 12))
    novos = 0
    for txt in sorted(glob.glob(os.path.join(cfg["pasta_posts"], "*", "[0-9][0-9]-*.txt"))):
        png = txt[:-4] + ".png"
        if not os.path.exists(png):
            continue
        rel = os.path.relpath(txt, PASTA)
        if rel not in criados:  # hora da coleta pelo nome da pasta (AAAA-MM-DD_HHhMM); senão, agora
            m = re.match(r"(\d{4}-\d{2}-\d{2})_(\d{2})h(\d{2})", os.path.basename(os.path.dirname(txt)))
            criados[rel] = (datetime.strptime(" ".join(m.groups()), "%Y-%m-%d %H %M").replace(tzinfo=BRT)
                            if m else agora()).isoformat()
        criado = datetime.fromisoformat(criados[rel])
        if agora() - criado > timedelta(minutes=cfg.get("validade_min", cfg.get("validade_horas", 1) * 60)):
            continue
        legenda = open(txt, encoding="utf-8").read().strip()
        k, p = chave(legenda), preco(legenda)
        if k in na_fila:
            continue
        ant = enviados.get(k)
        manual = os.path.basename(os.path.dirname(txt)).endswith("_manual")
        if manual and ant and datetime.fromisoformat(ant["quando"]) >= criado:
            continue  # essa oferta manual já foi postada
        repetida = not manual and ant and (p is None or ant["preco"] is None or p >= ant["preco"])
        if repetida and datetime.fromisoformat(ant["quando"]) > reprise_lim:
            continue  # já postado há pouco por preço igual ou menor
        item = {"chave": k, "preco": p, "legenda": legenda, "imagem": os.path.relpath(png, PASTA), "criado": criado.isoformat()}
        if repetida:  # reprise: só sai quando não há oferta nova (ver enviar)
            item["reprise"] = ant["quando"]
        if manual:  # oferta mandada pelo Clayton fura a fila (depois das outras manuais)
            item["manual"] = True
            fila.insert(sum(1 for i in fila if i.get("manual")), item)
        else:
            fila.append(item)
        na_fila.add(k)
        novos += 1
    # manuais primeiro; depois as mais recentes (oferta fresca sai antes)
    fila = [i for i in fila if i.get("manual")] + sorted([i for i in fila if not i.get("manual")],
                                                          key=lambda i: i["criado"], reverse=True)
    salvar("criados.json", {k: v for k, v in criados.items() if os.path.exists(os.path.join(PASTA, k))})
    salvar("fila.json", fila)
    print(f"{novos} oferta(s) nova(s) na fila. Total na fila: {len(fila)}.")


def na_janela(cfg):
    h = agora().strftime("%H:%M")
    return cfg["janela_inicio"] <= h <= cfg["janela_fim"]


def loja_item(item):
    m = re.search(r"-via-([a-z0-9]+)", item.get("chave", ""))
    return m.group(1) if m else ""


def proximo_indice(fila, estado, cfg=None):
    """Manual primeiro. Senão, revezamento entre lojas: a primeira oferta da loja que está há mais
    tempo sem post. Sem isso, a loja que põe mais ofertas no topo da fila a cada coleta (KaBuM)
    empurra as outras para baixo até elas vencerem sem nunca serem postadas."""
    if fila[0].get("manual"):
        return 0
    novas = [i for i, it in enumerate(fila) if not it.get("reprise")]
    if not novas:
        # só reprises: a postada há mais tempo, e no máximo 1 a cada reprise_intervalo_min
        ult = estado.get("ultima_reprise")
        if ult and agora() - datetime.fromisoformat(ult) < timedelta(minutes=(cfg or {}).get("reprise_intervalo_min", 15)):
            return None
        return min(range(len(fila)), key=lambda i: fila[i]["reprise"])
    vez = estado.get("lojas_ultimo_post", {})
    primeiro = {}
    for i in novas:
        primeiro.setdefault(loja_item(fila[i]), i)
    loja = min(primeiro, key=lambda l: (vez.get(l, ""), primeiro[l]))
    return primeiro[loja]


def enviar(cfg):
    fila, enviados, estado = ler("fila.json", []), ler("enviados.json", {}), ler("estado.json", {})
    validade = timedelta(minutes=cfg.get("validade_min", cfg.get("validade_horas", 1) * 60))
    vencidas = [i for i in fila if agora() - datetime.fromisoformat(i["criado"]) > validade]
    fila = [i for i in fila if i not in vencidas]
    if vencidas:
        print(f"{len(vencidas)} oferta(s) vencida(s) removida(s) sem postar.")
    if not fila:
        salvar("fila.json", fila); print("Fila vazia."); return
    if not na_janela(cfg):
        salvar("fila.json", fila); print("Fora da janela de horário."); return
    ult = estado.get("ultimo_envio")
    if ult and agora() - datetime.fromisoformat(ult) < timedelta(minutes=cfg["intervalo_min"]):
        salvar("fila.json", fila); print("Aguardando intervalo entre posts."); return

    idx = proximo_indice(fila, estado, cfg)
    if idx is None:  # só reprises e ainda não deu o intervalo delas
        salvar("fila.json", fila); return
    item = fila.pop(idx)
    ok = publicar(cfg, item)
    if ok:
        enviados[item["chave"]] = {"quando": agora().isoformat(), "preco": item["preco"]}
        if item.get("reprise"):
            estado["ultima_reprise"] = agora().isoformat()
        estado["ultimo_envio"] = agora().isoformat()
        estado.setdefault("lojas_ultimo_post", {})[loja_item(item)] = agora().isoformat()
    else:
        item["falhas"] = item.get("falhas", 0) + 1
        if item["falhas"] < 3:
            fila.insert(0, item)
    salvar("fila.json", fila); salvar("enviados.json", enviados); salvar("estado.json", estado)


def limpar_legenda(t):
    return re.sub(r"\n?_?Preço visto às [^\n]*", "", t).rstrip()


def publicar(cfg, item):
    item = dict(item, legenda=limpar_legenda(item["legenda"]))
    if cfg.get("modo_teste", True):
        print("[modo teste] enviaria:", item["imagem"]); print(item["legenda"]); return True
    ok = True
    if cfg["telegram"]["ativo"]:
        for d in cfg["telegram"]["destinos"]:
            ok &= tentar(lambda: telegram_foto(cfg, d, item), f"telegram {d}")
    if cfg["whatsapp"]["ativo"]:
        for n, d in enumerate(cfg["whatsapp"]["destinos"]):
            if n:
                time.sleep(random.uniform(*cfg["whatsapp"]["pausa_entre_grupos_seg"]))
            ok &= tentar(lambda: whatsapp_foto(cfg, d, item), f"whatsapp {d}")
    return ok


def tentar(fn, nome):
    try:
        fn(); print("ok:", nome); return True
    except Exception as e:  # noqa
        print("FALHA:", nome, e, file=sys.stderr); return False


# ---------------- Telegram (Bot API oficial) ----------------
def para_html(t):
    """Converte o *negrito* ~riscado~ _itálico_ do WhatsApp em HTML do Telegram."""
    t = html.escape(t, quote=False)
    t = re.sub(r"\*([^*\n]+)\*", r"<b>\1</b>", t)
    t = re.sub(r"~([^~\n]+)~", r"<s>\1</s>", t)
    t = re.sub(r"(?<![\w/])_([^_\n]+)_(?!\w)", r"<i>\1</i>", t)
    return t


def multipart(campos, arquivo):
    b = uuid.uuid4().hex
    partes = []
    for k, v in campos.items():
        partes.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    nome, dados, tipo = arquivo
    partes.append(f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="{nome}"\r\n'
                  f"Content-Type: {tipo}\r\n\r\n".encode() + dados + b"\r\n")
    partes.append(f"--{b}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={b}"


def http(url, corpo, tipo, headers=None):
    req = urllib.request.Request(url, data=corpo, headers={"Content-Type": tipo, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode() or "{}")


def telegram_foto(cfg, destino, item):
    img = os.path.join(PASTA, item["imagem"])
    corpo, tipo = multipart({"chat_id": destino, "caption": para_html(item["legenda"]), "parse_mode": "HTML"},
                            (os.path.basename(img), open(img, "rb").read(), "image/png"))
    r = http(f"https://api.telegram.org/bot{cfg['telegram']['token']}/sendPhoto", corpo, tipo)
    if not r.get("ok"):
        raise RuntimeError(r)


# ---------------- WhatsApp (Whapi ou Evolution, conexão por QR code) ----------------
def whatsapp_foto(cfg, destino, item):
    w = cfg["whatsapp"]
    b64 = "data:image/png;base64," + base64.b64encode(open(os.path.join(PASTA, item["imagem"]), "rb").read()).decode()
    if w["provedor"] == "whapi":
        corpo = json.dumps({"to": destino, "media": b64, "caption": item["legenda"]}).encode()
        http("https://gate.whapi.cloud/messages/image", corpo, "application/json",
             {"Authorization": f"Bearer {w['whapi_token']}"})
    else:
        corpo = json.dumps({"number": destino, "mediatype": "image", "mimetype": "image/png",
                            "media": b64, "caption": item["legenda"]}).encode()
        http(f"{w['evolution_url'].rstrip('/')}/message/sendMedia/{w['evolution_instancia']}",
             corpo, "application/json", {"apikey": w["evolution_apikey"]})


def carregar_config():
    caminho = os.environ.get("BOT_CONFIG")
    if caminho:
        with open(caminho, encoding="utf-8") as f:
            cfg = json.load(f)
    else:
        cfg = ler("config.json", None)
    cfg["pasta_posts"] = cfg.get("pasta_posts") or os.path.join(PASTA, "posts")
    if os.environ.get("TELEGRAM_TOKEN"):
        cfg["telegram"]["token"] = os.environ["TELEGRAM_TOKEN"]
    if os.environ.get("TELEGRAM_CHAT_ID"):
        cfg["telegram"]["destinos"] = [c.strip() for c in os.environ["TELEGRAM_CHAT_ID"].split(",") if c.strip()]
    return cfg


def main():
    cfg = carregar_config()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "enfileirar":
        enfileirar(cfg)
    elif cmd == "enviar":
        # enviar [N]: publica até N posts nesta execução, com pausa de intervalo_min entre eles
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 1
        for i in range(n):
            if i:
                if not ler("fila.json", []):
                    break
                time.sleep(cfg["intervalo_min"] * 60)
            enviar(cfg)
    elif cmd == "ciclo":
        # ciclo M: durante M minutos publica 1 oferta a cada pausa_min (sorteado) e, em paralelo,
        # roda BOT_COLETAR_CMD a cada coleta_min para a fila ter sempre ofertas frescas.
        import subprocess
        fim = time.time() + float(sys.argv[2] if len(sys.argv) > 2 else 50) * 60
        salvar_cmd = os.environ.get("BOT_SALVAR_CMD")
        receber_cmd = os.environ.get("BOT_RECEBER_CMD")    # ofertas manuais pelo Telegram (manual.py)
        coletar_cmd = os.environ.get("BOT_COLETAR_CMD")    # nova coleta de ofertas
        coleta_seg = cfg.get("coleta_min", 10) * 60
        prox_coleta, prox_receber, prox_post, proc = time.time() + coleta_seg, 0, 0, None
        while time.time() < fim:
            t = time.time()
            if proc and proc.poll() is not None:
                print(f"Coleta terminou (código {proc.returncode})."); proc = None
                enfileirar(cfg)
                if salvar_cmd:
                    os.system(salvar_cmd)
            if coletar_cmd and not proc and t >= prox_coleta and fim - t > 4 * 60:
                proc = subprocess.Popen(coletar_cmd, shell=True, start_new_session=True); prox_coleta = t + coleta_seg
            if receber_cmd and t >= prox_receber:
                os.system(receber_cmd); enfileirar(cfg); prox_receber = t + 60
            fila = ler("fila.json", [])
            if fila and (t >= prox_post or fila[0].get("manual")):
                antes = len(ler("enviados.json", {}))
                enviar(cfg)
                if len(ler("enviados.json", {})) != antes:
                    if salvar_cmd:
                        os.system(salvar_cmd)
                    prox_post = time.time() + random.uniform(*cfg.get("pausa_min", [5, 8])) * 60
            elif not fila and not (receber_cmd or coletar_cmd):
                print("Fila vazia, encerrando o ciclo."); break
            time.sleep(15)
        if proc:
            try:
                proc.wait(timeout=240)
                enfileirar(cfg)
            except subprocess.TimeoutExpired:
                # mata a coleta inteira (o shell e o python dentro dele), para ela não seguir
                # gravando arquivos enquanto os dados são salvos
                import signal
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
    elif cmd == "descobrir-id":
        r = http(f"https://api.telegram.org/bot{cfg['telegram']['token']}/getUpdates", b"{}", "application/json")
        for u in r.get("result", []):
            for v in u.values():
                if isinstance(v, dict) and "chat" in v:
                    print(v["chat"].get("id"), v["chat"].get("type"), v["chat"].get("title"))
    elif cmd == "teste-telegram":
        for d in cfg["telegram"]["destinos"]:
            r = http(f"https://api.telegram.org/bot{cfg['telegram']['token']}/sendMessage",
                     json.dumps({"chat_id": d, "text": "Teste do bot Gemba Games ✅"}).encode(), "application/json")
            print(d, r.get("ok"), r.get("description", ""))
    else:
        fila = ler("fila.json", [])
        print(f"{len(fila)} na fila. Último envio: {ler('estado.json', {}).get('ultimo_envio', 'nunca')}")
        for i in fila:
            print("-", i["chave"][:70], i["preco"])


if __name__ == "__main__":
    main()
