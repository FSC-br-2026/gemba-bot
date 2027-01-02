import json, time, shopee
def t(nome, q):
    for i in range(4):
        try:
            print("##", nome, json.dumps(shopee.chamar(q), ensure_ascii=False)); return
        except Exception as e:
            print("##", nome, "ERRO", e); time.sleep(3)
            if "10000" not in str(e): return
t("consultas", "{__schema{queryType{fields{name args{name}}}}}")
for tipo in ("ShopeeOfferV2", "ShopOfferV2", "ProductOfferV2"):
    t(tipo, '{__type(name:"%s"){fields{name}}}' % tipo)
C = "nodes{offerName offerType originalLink periodStartTime periodEndTime} pageInfo{hasNextPage}"
for p in (1, 2, 3):
    t(f"campanhas {p}", "{shopeeOfferV2(sortType:1,page:%d,limit:50){%s}}" % (p, C))
for k in ("cupom", "voucher", "games"):
    t("campanhas " + k, '{shopeeOfferV2(keyword:"%s",sortType:1,page:1,limit:20){%s}}' % (k, C))
