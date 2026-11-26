# Radar de Tendência — coleta automática de notícias

## Execução

Requer Python 3.9+ com `zoneinfo` (recomendado Python 3.11+). Extraia o ZIP e execute na pasta `radar_app`:

```bash
python server.py
```

Abra `http://localhost:8000`. A coleta começa automaticamente ao iniciar o servidor e se repete **a cada 3 horas enquanto ele estiver rodando**. Não é necessário cadastrar notícias manualmente. A primeira coleta pode demorar até cerca de 2 minutos, dependendo das fontes. É necessário acesso à internet. O servidor precisa continuar ligado; um host que suspenda processos não executará coletas durante a suspensão.

Para executar uma coleta avulsa, sem iniciar o site:

```bash
python collector.py
```

Para desativar a coleta dentro do servidor (útil ao agendar externamente), defina `RADAR_AUTO_COLLECT=0` e execute `collector.py` a cada 3 horas por um agendador. Evite executar dois coletores simultâneos.

## Dados

- Google News RSS (Brasil, entretenimento, esportes e tecnologia) e GDELT DOC 2.0. As fontes podem limitar ou recusar consultas.
- Artigos são guardados em `news_articles`, com URL única normalizada, título, origem e data de publicação.
- Assuntos são agrupados por similaridade de manchetes; só entram no ranking grupos com pelo menos **duas notícias**. A qualidade do agrupamento ainda precisa ser avaliada com dados reais.
- A métrica `mentions` representa **quantidade de artigos encontrados**, não posts sociais nem volume total de menções.
- O `Radar Score` atual representa apenas **volume jornalístico relativo**. Crescimento aparece indisponível se não houver base comparável. Não são inventados dados de engajamento.
- Os rankings anteriores ao dia corrente são finalizados e não são reescritos pela coleta. Os rankings do dia são atualizados. Referências manuais continuam disponíveis.
- Se todas as fontes falharem, a coleta registra os erros e não altera o ranking.
- Consulte `/api/collection-status` para conferir a última coleta e falhas por fonte.

## Acesso e segurança

A identificação por nome/e-mail não autentica a identidade. Visitantes podem adicionar referências, mas não alterar rankings pela API HTTP. **Não exponha este servidor diretamente na internet**: utilize proxy HTTPS, controle de acesso externo para a equipe, backups e armazenamento persistente. O servidor escuta em `127.0.0.1` por padrão. Não há integração com Instagram ou X.

## Testes

```bash
python -m unittest discover -s tests -v
```
