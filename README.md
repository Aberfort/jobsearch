# Local Job Hunter & Auto-Responder

Локальний сервіс для пошуку релевантних вакансій, чесної адаптації резюме під кожну вакансію та напівавтоматичного відгуку з використанням локальних моделей через **Ollama**.

## Швидкий старт (macOS)

1. **Встановіть системні залежності (Homebrew):**
   ```bash
   brew install python@3.12 ollama pango
   ```

2. **Запустіть Ollama та завантажте моделі:**
   ```bash
   ollama serve &
   ollama pull qwen3:8b
   ollama pull bge-m3
   ```

3. **Налаштуйте Python-середовище:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```

4. **Заповніть свій реальний профіль:**
   Відредагуйте `data/master_profile.json` (незмінна історія роботи `immutable_history` та пул навичок `skill_pool`).

5. **Перевірте Фазу 1 (MVP Core):**
   ```bash
   # На macOS (Apple Silicon) для WeasyPrint вкажіть шлях до бібліотек Homebrew:
   export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib

   # Без запущеної/завантаженої Ollama (перевірка схем, guardrails та генерації PDF):
   python scripts/test_phase1.py --mock

   # Повний цикл із локальною Ollama (bge-m3 + qwen3:8b):
   python scripts/test_phase1.py
   ```

6. **Запустіть локальний веб-дашборд (Фаза 2 — FastAPI + HTMX + SQLite):**
   ```bash
   export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib
   uvicorn app.main:app --reload --port 8000
   ```
   Відкрийте у браузері `http://127.0.0.1:8000` — там можна завантажити демо-вакансії (**Seed Demo Jobs**), запустити скрапінг (**Work.ua / DOU / Djinni**), оцінити й адаптувати резюме (PDF + Cover Letter) та натиснути **Approve**.

7. **Авторизація та напівавтоматичний відгук (Фаза 3 — Playwright Persistent Profile):**
   ```bash
   # Встановіть Chromium для Playwright (одноразово):
   .venv/bin/playwright install chromium

   # Відкрийте persistent-браузер, щоб одноразово залогінитись на Djinni / DOU / Work.ua:
   .venv/bin/python scripts/login_browser.py
   ```
   Після цього у дашборді доступні кнопки **Assisted Apply (Dry-Run)** (заповнює форму, прикріплює `cv_<job_id>.pdf`, робить скріншот і зупиняється перед Submit → `ASSISTED_OPEN`) та **Auto-Submit Apply** (відправляє відгук → `APPLIED`).
