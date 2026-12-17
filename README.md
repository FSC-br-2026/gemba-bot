# Gemba Games - Ofertas (bot)

Roda sozinho no GitHub Actions (repositório público = minutos ilimitados):
- De hora em hora, das 6h às 23h30 (Brasília): coleta ofertas na KaBuM e na Shopee (API de afiliados), atualiza o histórico de preços, gera as artes e põe na fila.
- Em seguida, por ~50 min, publica 1 oferta a cada 1 a 2 min no canal do Telegram (das 6h às 23h30; pausa noturna das 23h30 às 6h).

Segredos (Settings > Secrets and variables > Actions):
- TELEGRAM_TOKEN: token do @BotFather
- TELEGRAM_CHAT_ID: id do canal (ex.: -100...)
- SHOPEE_APP_ID e SHOPEE_SECRET: AppID e senha da API de afiliados da Shopee (painel de afiliados > Open API). Sem eles, a Shopee é pulada.

Ajustes: config/ofertas.json (buscas, desconto mínimo, afiliado) e config/bot.json (intervalo, janela de horário).
Os dados (histórico, fila, artes) ficam na branch `estado`, que é sobrescrita a cada rodada.
Para rodar na mão: aba Actions > Bot de ofertas > Run workflow .

## Ofertas manuais (Amazon sem API, ou qualquer loja)
Mande a oferta numa conversa privada com o bot no Telegram, de preferência com a foto/print do produto e o texto na legenda:

```
https://link.amazon/xxxxxx
Controle DualSense Midnight Black
de 499 por 379,90
10x de 37,99            (opcional)
Cupom GAMER10           (opcional, até 2 linhas viram tópicos)
```

Enquanto o workflow está rodando (7h às 23h), o bot confere a conversa a cada minuto, monta arte + legenda e põe a oferta no início da fila.
Ele responde confirmando. Só aceita mensagens do id no segredo `TELEGRAM_ADMIN_ID` (sem o segredo, ele responde dizendo qual é o seu id).
Para Amazon, use o link curto do SiteStripe (`link.amazon` ou `amzn.to`, já tem sua tag). O nome do produto precisa estar escrito: a prévia do link o bot não consegue ler. Links da Amazon não passam pelo is.gd, porque o programa de associados exige que o link deixe claro que vai para a Amazon.
