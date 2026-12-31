"""Temporário: mede quantos anúncios cada busca nova da Shopee traria. Só lê, não publica."""
import json, re, time
import shopee
cfg = json.load(open("config/ofertas.json", encoding="utf-8"))
c = shopee._cfg(cfg)
c["excluir_palavras"] = list(c["excluir_palavras"]) + cfg["excluir_palavras"]
F = ["god of war", "spider-man", "resident evil", "final fantasy", "assassins creed", "elden ring", "ea sports fc", "call of duty",
     "mortal kombat", "dragon ball", "naruto", "gran turismo", "lego", "sonic", "horizon", "the last of us", "red dead", "gta",
     "hogwarts legacy", "cyberpunk"]
S = ["mario", "zelda", "pokemon", "kirby", "donkey kong", "metroid", "mario kart", "splatoon", "animal crossing", "xenoblade"]
T = [("Jogos PS5", f"{x} ps5") for x in F] + [("Jogos PS4", f"{x} ps4") for x in F[:10]] + [("Jogos Nintendo Switch", f"jogo {x} nintendo switch") for x in S]
T += [("Controles PlayStation", "dualsense ps5 original sony"), ("Controles Nintendo", "pro controller nintendo switch 2")]
ini, falhas, vis = time.time(), 0, {}
for g, t in T:
    nodes = None
    for k in range(3):
        try:
            nodes = shopee.buscar(t, 1); break
        except Exception:
            falhas += 1; time.sleep(5)
    ok = 0
    for p in nodes or []:
        it = shopee.normalizar(p, g)
        if shopee.valido(it, c):
            ok += 1
            vis[it["id"]] = [it["id"], it["grupo"], it["nome"][:90], it["preco"], it["de"], it["vendedor"], it["_tipos"], it["_nota"], it["_vendas"]]
    print("BUSCA", t, None if nodes is None else len(nodes), ok, flush=True)
    time.sleep(2)
    if time.time() - ini > 480: print("TEMPO"); break
print("falhas", falhas, "unicos", len(vis), "seg", int(time.time() - ini))
for v in vis.values(): print("ITEM", json.dumps(v, ensure_ascii=False))
