# Gemba Games - Ofertas (bot)

Roda sozinho no GitHub Actions (repositório público = minutos ilimitados):
- De hora em hora, das 7h às 22h (Brasília): coleta ofertas na KaBuM, atualiza o histórico de preços, gera as artes e põe na fila.
- Em seguida, por ~50 min, publica 1 oferta a cada 5 a 8 min no canal do Telegram (das 8h às 22h40).

Segredos (Settings > Secrets and variables > Actions):
- TELEGRAM_TOKEN: token do @BotFather
- TELEGRAM_CHAT_ID: id do canal (ex.: -100...)

Ajustes: config/ofertas.json (buscas, desconto mínimo, afiliado) e config/bot.json (intervalo, janela de horário).
Os dados (histórico, fila, artes) ficam na branch `estado`, que é sobrescrita a cada rodada.
Para rodar na mão: aba Actions > Bot de ofertas > Run workflow .
