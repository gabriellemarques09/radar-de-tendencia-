# Radar de Tendência — publicação Render + Supabase

Esta versão mantém as quatro telas do Radar e usa **PostgreSQL (Supabase)** quando `DATABASE_URL` está configurada. Sem essa variável, usa SQLite somente para testes locais.

## Atualizar o GitHub

Envie para a raiz do repositório: `server.py`, `collector.py`, `db.py`, `index.html`, `requirements.txt`, `.gitignore` e este `README.md`. **Não envie** bancos `.sqlite3`, arquivos `.env`, senhas ou URLs de conexão.

## Render — Web Service

- Plano: Free (se disponível).
- Language: Python 3.
- Branch: `main`.
- Root Directory: em branco.
- Build Command: `pip install -r requirements.txt`
- Start Command: `python server.py`
- Environment Variables: crie `DATABASE_URL` com a string de conexão **Session pooler** do Supabase, substituindo o marcador de senha pela senha real (caracteres especiais na senha precisam estar codificados na URL).
- O Render define `PORT` automaticamente. O servidor escuta em `0.0.0.0` quando a variável `PORT` existe.

**Nunca cole a DATABASE_URL em GitHub, HTML, capturas de tela ou mensagens.**

## Supabase

- O backend cria as tabelas na primeira inicialização com credenciais válidas de PostgreSQL.
- Todas as sete tabelas criadas têm RLS habilitado, sem políticas públicas. O servidor utiliza a conexão privada de banco, não a API pública do Supabase.
- Mantenha `DATABASE_URL` somente nas variáveis privadas do Render.
- Não é necessário conectar o GitHub ao Supabase para esta versão.

## Coleta e limitações

- O servidor tenta coletar notícias ao iniciar e depois a cada três horas **enquanto estiver acordado**.
- **Atenção:** instâncias gratuitas do Render podem adormecer; portanto, esta versão não garante coleta pontual 24/7. Para garantir o agendamento será necessário um serviço externo de cron ou plano com execução contínua.
- Notícias de Google News/RSS e GDELT podem falhar ou estar indisponíveis; o histórico permanece no banco.
- `mentions` representa **artigos jornalísticos únicos observados**, não menções em Instagram/X.
- A coleta ainda precisa ser validada com respostas reais dessas fontes no ambiente hospedado.
- O acesso por nome/e-mail **não comprova identidade**. Qualquer pessoa que conheça o link pode se identificar com dados de terceiros e incluir referências. Não há editor de ranking para visitantes.

## Desenvolvimento local

`python -m pip install -r requirements.txt`

`python server.py`

Abra http://localhost:8000

Teste: `python -m unittest discover -s tests -v`
