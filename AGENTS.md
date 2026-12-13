# Card Wallet development

- Use uv for all Python work: `uv venv`, `uv sync`, `uv add`, and `uv run`.
  If pip-style installation is needed, use `uv pip`, never bare pip.
- Keep dependencies in `pyproject.toml` and commit the matching `uv.lock`.
- This is a private, multi-user financial app. Require authentication by default
  and scope every financial query and mutation to the authenticated owner.
- Never commit real financial records, statement files, databases, or secrets.
- Store monetary amounts as decimals, not floating-point numbers.
- Keep the initial setup small. Do not introduce bank connections or external
  AI processing of statements without a requested implementation step.
- Run Django checks, relevant tests, and migration-drift checks for model changes.
