"""KB-backed ticker matcher (src/watch/tickers.py): cashtags, bare tickers
behind a stoplist, and company-name phrases with word boundaries. Precision
over recall — the research ladder does real entity resolution later."""
import sqlite3

from src.watch.tickers import TickerMatcher

M = TickerMatcher({"NVDA", "AAPL", "JPM", "IT", "A", "GO", "TGT", "FDA", "XOM"},
                  {"nvidia": "NVDA", "apple": "AAPL", "jpmorgan chase": "JPM",
                   "target": "TGT", "exxon mobil": "XOM"})


def test_cashtags_and_bare_tickers():
    assert M.match("$NVDA rips as AAPL lags") == ["AAPL", "NVDA"]
    assert M.match("$nvda lowercase cashtag") == ["NVDA"]


def test_stoplist_blocks_english_words_and_acronyms():
    assert M.match("IT is time to GO for A walk") == []
    assert M.match("FDA approves drug") == []          # acronym in stoplist even if a ticker exists


def test_company_names_word_boundaries():
    assert M.match("Nvidia and JPMorgan Chase announce a pact") == ["JPM", "NVDA"]
    assert M.match("pineapple season") == []            # 'apple' not a whole word
    assert M.match("Apple unveils") == ["AAPL"]
    assert M.match("the target is unclear") == []       # generic single word blocked
    assert M.match("Target Corp misses") == ["TGT"]     # '<generic> corp' form allowed
    assert M.match("Exxon Mobil expands") == ["XOM"]


def test_clean_name():
    cn = TickerMatcher.clean_name
    assert cn("NVIDIA CORP") == "nvidia"
    assert cn("Apple Inc.") == "apple"
    assert cn("JPMORGAN CHASE & CO") == "jpmorgan chase"
    assert cn("EXXON MOBIL CORP") == "exxon mobil"
    assert cn("The Coca-Cola Company") == "coca-cola"
    assert cn("Alphabet Inc. Class A") == "alphabet"
    assert cn("The") is None
    assert cn("") is None and cn(None) is None
    assert cn("AT&T Inc.") == "at&t"


def test_from_kb(tmp_path):
    db = tmp_path / "ref.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE securities (ticker TEXT, name TEXT)")
    con.executemany("INSERT INTO securities VALUES (?,?)",
                    [("NVDA", "NVIDIA CORP"), ("X", "United States Steel"), ("GO", "Grocery Outlet"),
                     ("AAPL", None)])
    con.commit(); con.close()
    m = TickerMatcher.from_kb(db)
    assert m.match("Nvidia beats") == ["NVDA"]
    assert m.match("X marks the spot; GO now") == []     # 1-2 letter tickers never bare-match
    assert m.match("$X squeeze") == ["X"]                 # ...unless cashtagged
    assert m.match("United States Steel rallies") == ["X"]
    assert m.match("Grocery Outlet earnings") == ["GO"]


def test_from_kb_missing_db(tmp_path):
    m = TickerMatcher.from_kb(tmp_path / "nope.sqlite")
    assert m.match("$NVDA") == []          # empty matcher, no crash
