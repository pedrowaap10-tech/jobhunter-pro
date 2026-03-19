# JobHunter Pro 🤖

Sistema autônomo de candidatura a vagas de emprego. Monitora plataformas 24/7, avalia vagas por compatibilidade com IA, e se candidata automaticamente como um humano real.

## Funcionalidades

- **Scraping automático** a cada 2h: LinkedIn, Gupy, Catho, Indeed BR
- **Scoring por IA**: similaridade semântica (sentence-transformers) + análise Claude
- **Candidatura automática** via Playwright (navegador headless com anti-detecção)
- **Notificações por email**: resumo diário + alertas de vagas ≥0.85
- **Dashboard Streamlit** com 5 páginas: visão geral, vagas, candidaturas, configurações, logs
- **API REST** (FastAPI) para controle programático

## Arquitetura

```
jobhunter-pro/
├── agents/          # Agentes de candidatura (LinkedIn, Gupy, Catho, Indeed)
├── ai/              # Claude client, embeddings, scoring
├── api/             # FastAPI REST API
├── config/          # Settings e perfil do candidato
├── dashboard/       # Streamlit (5 páginas)
├── db/              # SQLAlchemy models, session, migrations (Alembic)
├── notificacao/     # Email notifications
├── pdf/             # Geração de currículo PDF (WeasyPrint)
├── scheduler/       # APScheduler jobs
└── scrapers/        # Scrapers por plataforma
```

## Pré-requisitos

- Python 3.11+
- PostgreSQL 15 com extensão `pgvector`
- Docker + Docker Compose (recomendado)
- Conta Gmail com App Password habilitado

## Setup Rápido (Docker)

```bash
# 1. Clone e entre na pasta
git clone <repo> jobhunter-pro
cd jobhunter-pro

# 2. Configure variáveis de ambiente
cp .env.example .env
# Edite .env com suas credenciais

# 3. Suba os serviços
docker-compose up -d

# 4. A API estará em http://localhost:8000
#    O dashboard em http://localhost:8501
```

## Setup Manual

```bash
# 1. Crie e ative virtualenv
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# ou .venv\Scripts\activate  # Windows

# 2. Instale dependências
pip install -r requirements.txt
playwright install chromium

# 3. Configure o ambiente
cp .env.example .env
# Edite .env

# 4. Suba o PostgreSQL com pgvector
# Opção A: Docker apenas para o DB
docker run -d \
  --name jobhunter_db \
  -e POSTGRES_USER=jobhunter \
  -e POSTGRES_PASSWORD=jobhunter123 \
  -e POSTGRES_DB=jobhunter \
  -p 5432:5432 \
  pgvector/pgvector:pg15

# 5. Execute as migrations
alembic upgrade head

# 6. Inicie a API
uvicorn api.main:app --reload --port 8000

# 7. Inicie o scheduler (outro terminal)
python -m scheduler.main

# 8. Inicie o dashboard (outro terminal)
streamlit run dashboard/app.py
```

## Configuração

### Credenciais das Plataformas

No arquivo `.env`:

```env
LINKEDIN_EMAIL=seu@email.com
LINKEDIN_PASSWORD=sua_senha

GUPY_EMAIL=seu@email.com
GUPY_PASSWORD=sua_senha

CATHO_EMAIL=seu@email.com
CATHO_PASSWORD=sua_senha

INDEED_EMAIL=seu@email.com
INDEED_PASSWORD=sua_senha
```

### Gmail App Password

1. Acesse [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
2. Gere uma senha de app para "Mail"
3. Configure em `.env`:
   ```env
   SMTP_USER=seu@gmail.com
   SMTP_PASSWORD=xxxx xxxx xxxx xxxx
   EMAIL_DESTINO=seu@email.com
   ```

### Thresholds de Score

| Threshold | Valor padrão | Comportamento |
|-----------|-------------|---------------|
| `SCORE_AUTO_APPLY` | 0.72 | Candidatura automática |
| `SCORE_REVISAO` | 0.55 | Aguarda revisão manual |
| `SCORE_ALERTA_ALTA` | 0.85 | Envia alerta imediato |

### Perfil do Candidato

Edite `config/candidato.py` para personalizar o perfil (habilidades, experiências, formação, etc.).

## API Endpoints

| Método | Endpoint | Descrição |
|--------|----------|-----------|
| GET | `/` | Status da API |
| GET | `/health` | Health check (DB + versão) |
| POST | `/pipeline/executar` | Executa pipeline manualmente |
| GET | `/vagas/` | Lista vagas (filtros: status, plataforma, score_min) |
| GET | `/vagas/stats` | Estatísticas de vagas |
| PATCH | `/vagas/{id}/status` | Atualiza status manualmente |
| GET | `/candidaturas/` | Lista candidaturas |
| GET | `/candidaturas/stats` | Estatísticas de candidaturas |
| GET | `/perfil/` | Retorna perfil do candidato |

## Limites e Segurança

- Máximo 10 candidaturas/hora/plataforma (janela deslizante)
- Delays aleatórios entre ações (2–8s scraping, 5–15s candidatura)
- Detecção automática de CAPTCHA → pausa e notificação
- Injeção de script anti-detecção (esconde webdriver)
- Rotação de User-Agent
- Sessões salvas por plataforma (evita logins repetidos)

## Troubleshooting

**Erro de conexão com DB:**
```bash
docker-compose logs db
# Verifique DATABASE_URL no .env
```

**Playwright não encontra elementos:**
- Verifique se `HEADLESS=false` para debug visual
- As plataformas atualizam seus layouts com frequência

**Rate limit da API Anthropic:**
- O sistema tem retry automático com backoff exponencial
- Considere usar claude-haiku para reduzir custos/uso

**CAPTCHA detectado:**
- O sistema notifica por email e pula a plataforma
- Tente candidatar manualmente para "desbloquear" a sessão
