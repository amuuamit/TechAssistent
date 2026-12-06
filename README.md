# TechSolve AI

AI-powered technical troubleshooting platform: **Python 3.11+ · Streamlit · MySQL (SQLAlchemy) · OpenAI LLM · ReportLab PDFs**.

## Features
Secure register/login (bcrypt, rate limiting) · dark SaaS dashboard · AI troubleshooting with a fixed 10-section answer format ·
ChatGPT-style chats (rename, delete, regenerate, retry, copy) · history search/date filter/pagination · PDF solution reports ·
profile & password change · strict per-user data isolation ·
**admin panel** (users, visits, solved / not solved, token usage, CSV + Excel exports).

## Quick start
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env   -> then edit .env
streamlit run app.py
```

## MySQL setup
```sql
CREATE DATABASE techsolve_ai CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'techsolve_user'@'localhost' IDENTIFIED BY 'YourStrongPassword!';
GRANT ALL PRIVILEGES ON techsolve_ai.* TO 'techsolve_user'@'localhost';
FLUSH PRIVILEGES;
```
Put the same values in `.env` (`DB_USER`, `DB_PASSWORD`, `DB_NAME`). Tables are created automatically on first run;
`database/schema.sql` has the equivalent DDL (regenerate with `python scripts/export_schema.py`).

## OpenAI API key
Create a key at https://platform.openai.com/api-keys, then set `OPENAI_API_KEY=...` in `.env`.
If a model is retired, change `LLM_MODEL` (see OpenAI's model list). The provider is pluggable: add a class in
`services/ai_service.py` and register it in `PROVIDERS`.

## Admin panel
Admins get an extra **🛡️ Admin Panel** entry in the sidebar. There is deliberately no sign-up path to admin: promote an
existing account from the server (same `.env` / `DATABASE_URL` as the app):
```bash
python scripts/make_admin.py you@example.com            # grant
python scripts/make_admin.py you@example.com --revoke   # remove
```
Rights are checked against the database on every page load and every query, so a revoke applies immediately.

What it shows (all filterable by period: last 7/30/90 days, this month/year, all time or a custom range; times use `APP_TIMEZONE`):
| Metric | Meaning |
|---|---|
| Visits | successful sign-ins (one row per login in `login_events`) |
| Question | one troubleshooting conversation |
| Solved / Not solved | the user's own answer to "Did this solve your problem?" under each AI reply; no answer = *Pending*. A follow-up message re-opens the question |
| Tokens | prompt + completion tokens reported by the LLM API for each call (`token_usage`), including regenerations |

Exports (Export tab): users report (CSV), questions report filtered by Solved / Not solved / Pending (CSV), token usage over
time (CSV) and a full multi-sheet Excel workbook. Cells that start with `= + - @` are neutralised to prevent spreadsheet
formula injection. Admins see question *titles* only, never private chat contents.

**Upgrading an existing database:** just start the app. New tables are created and the new `users.role` and
`conversations.status` columns are added automatically (existing rows default to `user` / `open`). Token usage and visits are
recorded from the moment you deploy; earlier history can't be reconstructed.

## Tests
```bash
pytest -q          # uses a temporary SQLite DB; no MySQL or API key needed
```

## Project layout
`app.py` router · `config/` settings · `database/` models, pooled connection, user-scoped repository · `services/` auth, AI, chat, PDF, admin analytics, exports ·
`views/` pages (incl. `admin.py`) (named `views`, NOT `pages`, because Streamlit auto-creates routes from a `pages/` folder) · `components/` UI pieces · `utils/` validators, security, logging, session · `assets/styles.css`.

## Deployment
- **Streamlit Community Cloud**: push to GitHub, create the app with `app.py`, add the `.env` values as app *Secrets*
  (top-level keys are exposed as env vars). Use a hosted MySQL (e.g. Aiven, Railway) and set `DATABASE_URL`.
- **VPS**: run behind Nginx with HTTPS; `streamlit run app.py --server.port 8501` under systemd.
- **Production notes**: HTTPS only, secrets in a secret manager, MySQL backups, move PDFs to access-controlled object storage
  (local disk is ephemeral on most hosts), use Redis for rate limiting if you run multiple instances.

## Known limitations
- Login lasts for the browser tab session (refresh = sign in again). Cookie-based persistent sessions are a Version 2 item.
- Login rate limiting is in-memory (per process).
- PDFs use built-in fonts: emoji and non-Latin text (e.g. Hindi) are omitted from PDFs. Register a Unicode TTF in `services/pdf_service.py` to fix.
- Text-only troubleshooting; screenshot/log upload, voice and Hindi responses are Version 2.
