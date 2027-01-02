# Gemba Games - Ofertas (bot)

Roda sozinho no GitHub Actions (repositório público = minutos ilimitados):
- De hora em hora, das 6h às 23h30 (Brasília): coleta ofertas na KaBuM, na Shopee (API de afiliados) e no Mercado Livre (API oficial), atualiza o histórico de preços, gera as artes e põe na fila.
- Em seguida, por ~50 min, publica 1 oferta a cada 3 min no canal do Telegram (das 6h às 23h30; pausa noturna das 23h30 às 6h).

Segredos (Settings > Secrets and variables > Actions):
- TELEGRAM_TOKEN: token do @BotFather
- TELEGRAM_CHAT_ID: id do canal (ex.: -100...)
- SHOPEE_APP_ID e SHOPEE_SECRET: AppID e senha da API de afiliados da Shopee (painel de afiliados > Open API). Sem eles, a Shopee é pulada.
- ML_CLIENT_ID e ML_CLIENT_SECRET: do app criado em developers.mercadolivre.com.br. Sem eles, o Mercado Livre é pulado.

## O que vai para o grupo (selecao.py)
Só é postada a oferta que está bem abaixo do preço normal do produto (mediana dos últimos 30 dias no nosso histórico, já contando cupom), e não a que só tem um "De" alto na loja:
- jogos e controles: 15% ou mais; consoles: 8% ou mais; gift cards: 5% ou mais; e no máximo 5% acima do menor preço visto no período;
- produto com menos de 5 dias de histórico: só se for vendido pela própria KaBuM e com 30% ou mais de desconto na loja;
- oferta já postada não repete: volta só se cair mais 5%, ou se o preço subiu e caiu de novo depois de 7 dias. A mesma oferta em outra cor ou loja conta como repetida por 24h.
- canal parado há 2h e nenhuma oferta nova: sai uma oferta que não apareceu no canal nos últimos 7 dias. Pode ser uma que ainda vale a pena ou, na falta dela, um produto vendido pela KaBuM com 20% ou mais de desconto da loja e no menor preço dos últimos 30 dias, ou um jogo 15% (controle oficial: 10%) ou mais barato que em todos os outros vendedores da KaBuM e da Shopee (a legenda mostra o preço do vendedor seguinte; um parceiro com preço inflado, acima de 1,5x, não serve de comparação sozinho). Se não houver nenhuma, o canal fica quieto.
- headsets (headsets.py): só os vendidos pela KaBuM, com PlayStation, Xbox, Switch ou conexão P3 no nome e 30% ou mais de desconto da loja. No máximo 3 por dia, com 5h entre eles, e sem repetir o mesmo modelo por 7 dias (outra cor conta como o mesmo). Não mudam o ritmo dos jogos.
As que têm cupom saem primeiro e, em cada grupo, as de maior desconto real. Ofertas manuais não passam por esse filtro. Ajuste os números em config/ofertas.json, chave `selecao`.

## Cupons
- Os cupons vêm do selo "CUPOM XYZ" dos produtos da KaBuM. O preço postado já é o final, com o cupom.
- A KaBuM cancela a comissão de venda com cupom que não foi enviado pela Awin. Por isso o bot só usa cupom que está na lista da Awin e na validade; o resto é avaliado pelo preço sem cupom.
- A lista vem da API da Awin, com o segredo AWIN_TOKEN (Awin > Configurações do usuário > API credentials > Personal Access Token). Sem o segredo, nenhum cupom da KaBuM é usado.
- O log de cada coleta mostra os cupons liberados e os que estão no site mas fora da lista.
- Se o token vencer, o bot avisa no Telegram do Clayton (TELEGRAM_ADMIN_ID), 1 vez por dia, e segue sem cupom da KaBuM.

## Cupons da Shopee
A API da Shopee não informa cupons. O bot usa os cupons públicos da página oficial de resgate, anotados na branch `cupons` (cupons_shopee.json), que a verificação das 9h17 e 18h17 atualiza sem precisar de merge. Se essa lista não abrir, vale `shopee.cupons` (config/ofertas.json). Todo cupom tem data final, então um cupom vencido some sozinho, e o de loja oficial só entra em produto de loja oficial. O bot conta o cupom na comparação com os outros vendedores e mostra na legenda o preço com ele, o valor mínimo e o link de afiliado da página oficial de resgate. O preço em destaque é sempre o sem cupom, que é o confirmado pela API.

## Mercado Livre
O site do Mercado Livre bloqueia robôs, então o bot usa a API oficial: lista os mais vendidos de Games (só PlayStation e Nintendo) e pega o preço do catálogo.
- App: em developers.mercadolivre.com.br > Criar aplicação (qualquer URL de retorno serve, ex.: https://github.com). Copie o "Client ID" e a "Client Secret" para os segredos acima.
- Afiliado: no painel de afiliados do Mercado Livre, gere um link de qualquer produto, abra e copie da URL final os valores de `matt_word` e `matt_tool` para `mercadolivre.matt_word` e `mercadolivre.matt_tool` em config/ofertas.json. Enquanto estiverem vazios, o Mercado Livre só alimenta o histórico de preços e nada é postado dele.

Ajustes: config/ofertas.json (buscas, seleção, afiliado) e config/bot.json (intervalo, janela de horário).
Os dados (histórico, fila, artes) ficam na branch `estado`, que é sobrescrita a cada rodada.
Para rodar na mão: aba Actions > Bot de ofertas > Run workflow .

## Ofertas manuais (Amazon sem API, ou qualquer loja)
Mande a oferta numa conversa privada com o bot no Telegram, de preferência com a foto/print do produto e o texto na legenda:

```
https://link.amazon/xxxxxx
Controle DualSense Midnight Black
de 499 por 379,90
10x de 37,99            (opcional)
Cupom GAMER10           (opcional, código em maiúsculas: ganha destaque na arte e na legenda)
Frete grátis            (opcional, até 2 linhas viram tópicos)
```

Enquanto o workflow está rodando (7h às 23h), o bot confere a conversa a cada minuto, monta arte + legenda e põe a oferta no início da fila.
Ele responde confirmando. Só aceita mensagens do id no segredo `TELEGRAM_ADMIN_ID` (sem o segredo, ele responde dizendo qual é o seu id).
Para Amazon, use o link curto do SiteStripe (`link.amazon` ou `amzn.to`, já tem sua tag). O nome do produto precisa estar escrito: a prévia do link o bot não consegue ler. Links da Amazon não passam pelo is.gd, porque o programa de associados exige que o link deixe claro que vai para a Amazon.
