"""Congress.gov + congress-legislators data layer.

Two distinct jobs, both feeding the new legislative signals:

1. COMMITTEE ROSTERS (who sits on what) — used to enrich the existing
   congress-trading signal. The Congress.gov API does not reliably expose
   committee membership, so we use the free, no-key, community-maintained
   `unitedstates/congress-legislators` dataset, which is keyed by the same
   BioGuide IDs that Quiver already stamps on each congressional trade. That
   shared key means trades join to committees with NO fuzzy name matching.

2. RECENT BILL ACTIVITY (what's moving + its policy area) — used by the
   legislation signal. This comes from the Congress.gov REST API (needs a free
   API key). Only House roll-call votes exist in that API; for the tilt we just
   need recently-advanced bills and their policyArea, which the bill endpoint
   provides.

Same discipline as `quiver.py`: daily parquet cache, defensive parsing, and the
shared STATUS_* vocabulary so a missing key / throttle degrades to "no signal",
never a crash. Pure transform functions (`build_committee_map`, `bills_to_events`)
are split out so they unit-test on fixtures with no network.
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
import yaml

from src.data.quiver import STATUS_GATED, STATUS_OK, _canon, _classify, _empty

log = logging.getLogger("agent.congress_gov")

# Community dataset (no key). These are the canonical public URLs.
_LEGIS_BASE = "https://unitedstates.github.io/congress-legislators"
COMMITTEES_URL = f"{_LEGIS_BASE}/committees-current.yaml"
MEMBERSHIP_URL = f"{_LEGIS_BASE}/committee-membership-current.yaml"
# Current legislators + their social handles (no key); reference-dataset loaders
# read these for the members anchor. Same BioGuide keying as everything else.
LEGISLATORS_URL = f"{_LEGIS_BASE}/legislators-current.yaml"
SOCIAL_MEDIA_URL = f"{_LEGIS_BASE}/legislators-social-media.yaml"

CONGRESS_API = "https://api.congress.gov/v3"

# latestAction text that indicates a bill actually advanced (vs just introduced).
_PASSAGE_KEYWORDS = ("passed", "agreed to", "became public law", "became private law",
                     "signed by president", "presented to president")


# --------------------------------------------------------------------------- #
# pure transforms (network-free, unit-tested on fixtures)
# --------------------------------------------------------------------------- #
def build_committee_map(membership: dict, committees: list) -> dict[str, set[str]]:
    """{bioguide_id -> set(committee full names)} from the two YAML payloads.

    `committees` (committees-current) gives thomas_id -> full name (incl.
    subcommittees). `membership` (committee-membership-current) is keyed by
    thomas_id with a list of member dicts carrying `bioguide`. We invert it to a
    per-member set of committee names; unknown codes fall back to a 4-char parent
    prefix, then to the raw code so nothing is silently dropped.
    """
    code_name: dict[str, str] = {}
    for c in committees or []:
        tid = c.get("thomas_id")
        if tid and c.get("name"):
            code_name[tid] = c["name"]
        for sub in c.get("subcommittees", []) or []:
            stid = (tid or "") + str(sub.get("thomas_id", ""))
            if sub.get("name"):
                code_name[stid] = f"{c.get('name', '')} — {sub['name']}".strip(" —")

    out: dict[str, set[str]] = {}
    for code, members in (membership or {}).items():
        name = code_name.get(code) or code_name.get(code[:4]) or code
        for m in members or []:
            bio = (m or {}).get("bioguide")
            if bio:
                out.setdefault(str(bio), set()).add(name)
    return out


def bills_to_events(bills: list) -> pd.DataFrame:
    """Recent bill list -> DataFrame[date, policy_area] of ADVANCED bills only.

    Reads each bill's latestAction (date + text) and policyArea defensively.
    Keeps only bills whose latest action looks like real movement (passage /
    enactment), since an introduced-but-stalled bill carries no market signal.
    """
    rows = []
    for b in bills or []:
        if not isinstance(b, dict):
            continue
        action = b.get("latestAction") or {}
        text = str(action.get("text", "")).lower()
        if not any(k in text for k in _PASSAGE_KEYWORDS):
            continue
        when = action.get("actionDate") or b.get("updateDate") or b.get("introducedDate")
        pa = b.get("policyArea") or {}
        area = pa.get("name") if isinstance(pa, dict) else (pa or None)
        if when and area:
            rows.append({"date": when, "policy_area": area})
    df = pd.DataFrame(rows, columns=["date", "policy_area"])
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["date"])
    return df


def legislation_canonical(events: pd.DataFrame, policy_sectors: dict,
                          ticker_sectors: dict) -> pd.DataFrame:
    """Bill events -> canonical {ticker, date, value} sector tilt.

    Each advanced bill in a known policy area tilts every ticker in the matching
    sector(s) by a small signed value. `policy_sectors` maps a policyArea name to
    {sectors: [keywords], sign: +/-1}; `ticker_sectors` maps ticker -> sector
    string (from RH fundamentals). A ticker is in-sector when its sector string
    contains one of the keywords. Empty inputs -> empty frame (signal sits out).
    """
    if events is None or events.empty or not ticker_sectors or not policy_sectors:
        return _empty()
    tsec = {t: str(s).lower() for t, s in ticker_sectors.items()}
    tickers, dates, values = [], [], []
    for _, row in events.iterrows():
        spec = policy_sectors.get(row["policy_area"])
        if not spec:
            continue
        kws = [str(k).lower() for k in (spec.get("sectors") or [])]
        sign = float(spec.get("sign", 1))
        if not kws:
            continue
        for t, sec in tsec.items():
            if sec and any(kw in sec for kw in kws):
                tickers.append(t)
                dates.append(row["date"])
                values.append(sign)
    return _canon(pd.Series(tickers), pd.Series(dates), pd.Series(values))


# Half-life (days) for the meeting-proximity weight: a hearing this week counts
# far more than one a month out/back. Forward AND recent meetings both register.
_MEETING_TAU = 10.0


def meetings_to_sector_scores(meetings: pd.DataFrame, committee_sectors: dict,
                              policy_sectors: dict | None = None,
                              asof: datetime | date | None = None) -> pd.Series:
    """Committee-meeting calendar -> per-SECTOR attention score (Stage 1 of the
    funnel: which slice of the economy government is about to touch).

    Each meeting tilts the sectors in its committee's jurisdiction
    (`committee_sectors`: committee-name fragment -> [sector keywords]); if the
    meeting carries a known policyArea, that area's sectors/sign
    (`policy_sectors`) are added too. Contributions are proximity-weighted
    (exp decay by |days from asof|, so soon/recent meetings dominate) and summed
    per sector keyword, then squashed to [-1, 1]. Government attention is treated
    as a positive *research* tilt by default; the later funnel stages
    (news/social/sentiment) decide direction on specific names.

    Pure + network-free for unit testing. Empty/garbage inputs -> empty Series.
    """
    if meetings is None or meetings.empty or not committee_sectors:
        return pd.Series(dtype=float)
    asof_ts = pd.Timestamp(asof) if asof is not None else pd.Timestamp.utcnow().tz_localize(None)
    # normalize committee-name fragments -> sector keyword lists (lowercased)
    csec = {str(k).lower(): [str(s).lower() for s in (v or [])]
            for k, v in committee_sectors.items()}
    psec = {str(k): v for k, v in (policy_sectors or {}).items()}

    scores: dict[str, float] = {}
    for _, m in meetings.iterrows():
        when = pd.to_datetime(m.get("date"), errors="coerce")
        if pd.isna(when):
            continue
        age = abs((asof_ts - when).total_seconds()) / 86400.0
        w = math.exp(-age / _MEETING_TAU)
        cname = str(m.get("committee_name", "")).lower()
        # committee jurisdiction -> sectors
        for frag, kws in csec.items():
            if frag and frag in cname:
                for kw in kws:
                    scores[kw] = scores.get(kw, 0.0) + w
        # policyArea (if the meeting resolved one) -> sectors + sign
        area = m.get("policy_area")
        spec = psec.get(area) if area else None
        if spec:
            sign = float(spec.get("sign", 1))
            for kw in (str(s).lower() for s in (spec.get("sectors") or [])):
                scores[kw] = scores.get(kw, 0.0) + sign * w
    if not scores:
        return pd.Series(dtype=float)
    s = pd.Series(scores, dtype=float)
    # squash to [-1,1]: scale by the largest |attention| so the hottest sector ~1
    peak = s.abs().max()
    return (s / peak).clip(-1, 1) if peak > 0 else s


def gov_calendar_canonical(sector_scores: pd.Series, ticker_sectors: dict,
                           asof: datetime | date | None = None) -> pd.DataFrame:
    """Per-sector attention scores -> canonical {ticker,date,value} (Stage-1
    funnel output as a scorer input). Every ticker whose sector string contains a
    scored sector keyword inherits that keyword's score (largest |score| wins on
    multiple matches). Empty inputs -> empty frame. Mirrors legislation_canonical.
    """
    if sector_scores is None or sector_scores.empty or not ticker_sectors:
        return _empty()
    when = pd.Timestamp(asof) if asof is not None else pd.Timestamp.utcnow().tz_localize(None)
    kw_scores = {str(k).lower(): float(v) for k, v in sector_scores.items()}
    tickers, dates, values = [], [], []
    for t, sec in ticker_sectors.items():
        if not sec:
            continue
        sec_l = str(sec).lower()
        best = None
        for kw, sc in kw_scores.items():
            if kw and kw in sec_l and (best is None or abs(sc) > abs(best)):
                best = sc
        if best is not None:
            tickers.append(t)
            dates.append(when)
            values.append(best)
    return _canon(pd.Series(tickers), pd.Series(dates), pd.Series(values))


def meetings_frame(committee_meetings: list) -> pd.DataFrame:
    """Congress.gov /committee-meeting (+ /hearing) list -> tidy DataFrame
    [date, committee_name, title, policy_area]. Defensive: shapes vary and many
    fields are optional, so anything unparseable is skipped, never fatal."""
    rows = []
    for m in committee_meetings or []:
        if not isinstance(m, dict):
            continue
        when = m.get("date") or m.get("eventDate") or m.get("updateDate")
        committees = m.get("committees") or []
        cname = ""
        if isinstance(committees, list) and committees:
            first = committees[0]
            cname = (first.get("name") if isinstance(first, dict) else str(first)) or ""
        elif isinstance(committees, dict):
            cname = committees.get("name", "")
        title = m.get("title") or m.get("name") or ""
        pa = m.get("policyArea") or {}
        area = pa.get("name") if isinstance(pa, dict) else (pa or None)
        if when:
            rows.append({"date": when, "committee_name": str(cname),
                         "title": str(title), "policy_area": area})
    df = pd.DataFrame(rows, columns=["date", "committee_name", "title", "policy_area"])
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["date"])
    return df


# --------------------------------------------------------------------------- #
# client
# --------------------------------------------------------------------------- #
class CongressGovClient:
    """Fetches committee rosters (no key) + recent bills (Congress.gov API key)."""

    def __init__(self, api_key: str = "", cache_dir: str | Path = "data/cache",
                 lookback_days: int = 90, user_agent: str | None = None):
        self.api_key = api_key
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.lookback_days = lookback_days
        self.headers = {"User-Agent": user_agent or "stockMarket-agent/1.0"}

    def _cache_path(self, name: str) -> Path:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return self.cache_dir / f"{name}_{day}.parquet"

    def _get_yaml(self, url: str):
        r = requests.get(url, headers=self.headers, timeout=30)
        r.raise_for_status()
        return yaml.safe_load(r.content)

    def committee_map(self) -> dict[str, set[str]]:
        """{bioguide -> set(committee names)}, daily-cached to parquet.

        Cached as flat (bioguide, committee) pairs so a cache hit rebuilds the
        map without re-downloading. Any failure returns {} (committee-tagging
        then becomes a no-op, never an error).
        """
        path = self._cache_path("committee_membership")
        if path.exists():
            pairs = pd.read_parquet(path)
            out: dict[str, set[str]] = {}
            for bio, name in zip(pairs["bioguide"], pairs["committee"]):
                out.setdefault(str(bio), set()).add(str(name))
            return out
        try:
            committees = self._get_yaml(COMMITTEES_URL)
            membership = self._get_yaml(MEMBERSHIP_URL)
        except Exception as e:
            log.warning("congress-legislators fetch failed: %s — committee tagging off", e)
            return {}
        mapping = build_committee_map(membership, committees)
        if mapping:
            flat = [(bio, name) for bio, names in mapping.items() for name in names]
            try:
                pd.DataFrame(flat, columns=["bioguide", "committee"]).to_parquet(path, index=False)
            except Exception:
                pass
        return mapping

    def recent_bills(self) -> pd.DataFrame:
        """DataFrame[date, policy_area] of recently-advanced bills.

        Empty frame tagged with a STATUS so run.log_data_availability can warn
        when the legislation signal is enabled but the API key is missing/gated.
        """
        if not self.api_key:
            df = pd.DataFrame(columns=["date", "policy_area"])
            df.attrs["status"] = STATUS_GATED
            log.warning("CONGRESS_GOV_API_KEY missing — legislation signal gated")
            return df
        path = self._cache_path("congress_bills")
        if path.exists():
            df = pd.read_parquet(path)
            df.attrs["status"] = STATUS_OK
            return df
        url = (f"{CONGRESS_API}/bill?format=json&limit=250&sort=updateDate+desc"
               f"&api_key={self.api_key}")
        status = None
        bills = []
        try:
            r = requests.get(url, headers=self.headers, timeout=30)
            status = r.status_code
            if r.status_code == 200:
                bills = (r.json() or {}).get("bills", [])
        except Exception as e:
            log.warning("Congress.gov bills fetch failed: %s", e)
        # The /bill LIST endpoint omits policyArea (it's on the bill DETAIL), so
        # pre-filter to advanced bills and fetch each one's detail to attach it.
        df = bills_to_events(self._attach_policy_areas(bills))
        df.attrs["status"] = _classify(status, df.empty)
        if not df.empty:
            try:
                df.to_parquet(path, index=False)
            except Exception:
                pass
        return df

    def _attach_policy_areas(self, bills: list, max_fetches: int = 50) -> list:
        """For advanced bills only, fetch the detail endpoint to add policyArea.

        Bounded by max_fetches (Congress.gov allows 5,000/hr, so this is ample).
        Each list item carries a `url` to its detail record; we append the key.
        """
        out = []
        fetched = 0
        for b in bills or []:
            la = b.get("latestAction") or {}
            if not any(k in str(la.get("text", "")).lower() for k in _PASSAGE_KEYWORDS):
                continue
            detail_url = b.get("url")
            if detail_url and fetched < max_fetches:
                sep = "&" if "?" in detail_url else "?"
                try:
                    rr = requests.get(f"{detail_url}{sep}format=json&api_key={self.api_key}",
                                      headers=self.headers, timeout=30)
                    fetched += 1
                    if rr.status_code == 200:
                        b = {**b, "policyArea": (rr.json() or {}).get("bill", {}).get("policyArea")}
                except Exception:
                    pass  # leave policyArea absent -> bill is skipped, not fatal
            out.append(b)
        return out

    def upcoming_meetings(self) -> pd.DataFrame:
        """DataFrame[date, committee_name, title, policy_area] of committee
        meetings + hearings (the forward legislative calendar — Stage 1 of the
        funnel). Daily-cached + STATUS-tagged like recent_bills; a missing key or
        a throttle degrades to an empty, flagged frame (never a crash)."""
        if not self.api_key:
            df = pd.DataFrame(columns=["date", "committee_name", "title", "policy_area"])
            df.attrs["status"] = STATUS_GATED
            log.warning("CONGRESS_GOV_API_KEY missing — gov-calendar signal gated")
            return df
        path = self._cache_path("congress_meetings")
        if path.exists():
            df = pd.read_parquet(path)
            df.attrs["status"] = STATUS_OK
            return df
        items, status = [], None
        for kind in ("committee-meeting", "hearing"):
            url = (f"{CONGRESS_API}/{kind}?format=json&limit=250&sort=updateDate+desc"
                   f"&api_key={self.api_key}")
            try:
                r = requests.get(url, headers=self.headers, timeout=30)
                status = r.status_code if status in (None, 200) else status
                if r.status_code == 200:
                    body = r.json() or {}
                    # the list key varies by endpoint (committeeMeetings / hearings)
                    items += next((v for k, v in body.items() if isinstance(v, list)), [])
            except Exception as e:
                log.warning("Congress.gov %s fetch failed: %s", kind, e)
        df = meetings_frame(items)
        df.attrs["status"] = _classify(status, df.empty)
        if not df.empty:
            try:
                df.to_parquet(path, index=False)
            except Exception:
                pass
        return df
