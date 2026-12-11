# Contributing

Thanks for helping improve HR CV Screener! Bug reports, translations (Arabic and Kurdish Sorani especially),
OCR improvements and new AI providers are all welcome.

## Ground rules

* **Never commit real CVs or personal data.** Use the fake files in `samples/` or generate new fake ones.
* **Never commit secrets.** `.env` is git-ignored; only `.env.example` (with empty values) belongs in the repo.
* Fairness is a hard requirement: no feature, prompt or rule may use age, gender, marital status, religion,
  ethnicity, nationality, photo/appearance or disability (and the detected CV language is not a ranking feature).

## Development setup

```bash
git clone https://github.com/MrKanhan/hr-cv-screener.git
cd hr-cv-screener
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py init
python run.py
```

Run the tests before opening a pull request:

```bash
python -m pytest -q
python tools/build_i18n.py --check     # translation key sets must be identical
```

## Translations

UI strings live in `app/static/i18n/src/<namespace>.<lang>.json` (`en`, `ar`, `ckb`). Edit the sources, then run
`python tools/build_i18n.py` to rebuild `app/static/i18n/{en,ar,ckb}.json`. Every key must exist in all three
languages. Kurdish means Central Kurdish (Sorani) in Arabic script – please use the proper letters ڕ ڵ ۆ ێ ە.

## Code style

* Python 3.11+, type hints where they help, small functions, no new hard-coded UI strings.
* Frontend: jQuery + Bootstrap 5.3; use the shared `window.App` helpers (`app/static/js/app.js`) and logical CSS
  properties (`margin-inline-start` …) so right-to-left layouts mirror automatically.
* Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`,
  `refactor:`, `test:`, `chore:`).

## Pull requests

1. Fork and create a feature branch.
2. Add or update tests for your change.
3. Make sure `pytest` passes and the i18n check is clean.
4. Describe what changed and how you tested it (screenshots for UI changes, ideally in LTR and RTL).
