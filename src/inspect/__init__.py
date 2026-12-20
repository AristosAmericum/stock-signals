"""Read-only data-inspection CLI over the reference knowledge base.

`python -m src.inspect <cmd>` (alias `chk`) lets a human browse
`data/reference.sqlite` — the relational KB built by `src.dataset.build` — with a
global fuzzy spotlight, smart column filters, an optional fzf picker, and curated
member/ticker/sphere "cards" that join across the schema. Inspection only: the
SQLite connection is opened read-only, so nothing here can mutate the KB.

Modules:
    db       read-only connection + path resolution + query helpers
    queries  curated join SQL (member/ticker/sphere cards, flat table browse)
    fuzzy    global spotlight: candidate index + rapidfuzz ranking
    filters  parse --key value flags into a parameterized WHERE clause
    picker   interactive fzf shell-out (numbered-prompt / no-tty fallbacks)
    render   rich cards/tables + --json / --csv emitters
    alias    print/install the configurable shell alias (default `chk`)
"""
