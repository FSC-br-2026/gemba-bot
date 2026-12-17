import sys, time
sys.path.insert(0, ".")
import shopee
for termo in ["jogo ps5 midia fisica", "jogo ps5", "jogo nintendo switch", "jogo nintendo switch midia fisica"]:
    for ordem in (1, 2):
        for lim in (20, 50):
            t = time.time()
            try:
                n = len(shopee.buscar(termo, ordem, lim)); r = f"ok {n}"
            except Exception as e:
                r = f"ERRO {e}"
            print(f"{termo!r} ordem={ordem} limit={lim}: {r} ({time.time()-t:.1f}s)", flush=True)
            time.sleep(2)
