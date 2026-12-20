"""Rule triage (src/watch/triage.py): base level 1-5 from velocity, government
keywords/actors, named officials + money. No LLM here."""
from src.watch.events import Event
from src.watch.triage import assign_level

RULES = {
    "velocity_min": 3,
    "gov_keywords": ["tariff", "tariffs", "sanctions", "executive order", "indictment", "recall", "FDA"],
    "gov_actors": ["White House", "President", "Senate", "Senator", "Secretary", "Department of", "Commission"],
    "official_patterns": [r"\bSen(ator|\.)\s+[A-Z][a-z]+", r"\bSecretary\s+[A-Z][a-z]+"],
    "money_patterns": [r"\$\s?\d", r"\bcontract\b", r"\bdonation", r"\bstake\b"],
}


def ev(title, tickers=(), text=None, level=None):
    return Event("rss:x", "article", title, text=text, tickers=list(tickers), level=level)


def test_base_level_one():
    assert assign_level(ev("Stocks drift ahead of earnings"), 0, RULES) == 1


def test_velocity_alone_is_two():
    assert assign_level(ev("Stocks drift ahead of earnings"), 3, RULES) == 2
    assert assign_level(ev("Stocks drift ahead of earnings"), 2, RULES) == 1


def test_gov_keyword_is_three():
    assert assign_level(ev("New tariffs announced on steel"), 0, RULES) == 3
    assert assign_level(ev("Executive Order signed on chips"), 0, RULES) == 3   # phrase, case-insensitive
    assert assign_level(ev("fda approves"), 0, RULES) == 3                       # 'FDA' whole word


def test_company_plus_gov_actor_is_four():
    assert assign_level(ev("White House weighs tariffs on Nvidia", tickers=["NVDA"]), 0, RULES) == 4
    # gov actor without a keyword: not 4 (needs the keyword rung)
    assert assign_level(ev("White House praises Nvidia", tickers=["NVDA"]), 0, RULES) == 1
    # keyword + company but no actor: stays 3
    assert assign_level(ev("Nvidia faces tariffs", tickers=["NVDA"]), 0, RULES) == 3


def test_official_money_company_is_five():
    e = ev("Sen. Smith pushes $2B contract for Nvidia amid tariffs", tickers=["NVDA"])
    assert assign_level(e, 0, RULES) == 5
    # official + money but no company: 3 (keyword) — five needs a ticker
    assert assign_level(ev("Sen. Smith pushes $2B contract amid tariffs"), 0, RULES) == 3
    # text counts as well as title
    e2 = ev("Hearing today", tickers=["NVDA"], text="Secretary Jones said the $500M tariff award goes to Nvidia")
    assert assign_level(e2, 0, RULES) == 5


def test_preset_level_never_lowered():
    assert assign_level(ev("data landed", level=2), 0, RULES) == 2
    assert assign_level(ev("tariffs", level=2), 0, RULES) == 3


def test_word_boundaries():
    assert assign_level(ev("Recalling the 90s"), 0, RULES) == 1     # 'recall' not a whole word
    assert assign_level(ev("Product recall issued"), 0, RULES) == 3
