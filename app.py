import streamlit as st
import pandas as pd
import requests
from datetime import datetime
from pathlib import Path

st.set_page_config(
    page_title="GeoHazards WC 2026 Sweepstake",
    page_icon="⚽",
    layout="wide",
)

# ── Name normalization (ESPN names → CSV names) ────────────────────────────────
ALIASES = {
    "Bosnia-Herzegovina": "Bosnia and Herzegovina",
    "Congo DR":           "DR Congo",
    "Turkey":             "Türkiye",
    "Czech Republic":     "Czechia",
    "Korea Republic":     "South Korea",
    "Republic of Korea":  "South Korea",
    "USA":                "United States",
    "Côte d'Ivoire":      "Ivory Coast",
    "Cote d'Ivoire":      "Ivory Coast",
    "Cape Verde Islands": "Cape Verde",
    "Curacao":            "Curaçao",
}

def norm(name: str) -> str:
    name = name.strip()
    return ALIASES.get(name, name)

# ── Country flags (flagcdn.com — actual images, works on Windows) ──────────────
# ISO 3166-1 alpha-2 codes; GB subdivisions use gb-sct / gb-eng format
FLAG_CODES: dict[str, str] = {
    # Group A
    "Mexico":       "mx", "Czechia":     "cz",
    "South Korea":  "kr", "South Africa": "za",
    # Group B
    "Canada":                  "ca", "Bosnia and Herzegovina": "ba",
    "Switzerland":             "ch", "Qatar":                  "qa",
    # Group C
    "Brazil":  "br", "Scotland": "gb-sct",
    "Haiti":   "ht", "Morocco":  "ma",
    # Group D
    "Paraguay":      "py", "Türkiye":       "tr",
    "Australia":     "au", "United States": "us",
    # Group E
    "Ecuador":     "ec", "Germany":     "de",
    "Ivory Coast": "ci", "Curaçao":     "cw",
    # Group F
    "Netherlands": "nl", "Sweden": "se",
    "Japan":       "jp", "Tunisia": "tn",
    # Group G
    "Belgium":     "be", "Iran":        "ir",
    "Egypt":       "eg", "New Zealand": "nz",
    # Group H
    "Spain":        "es", "Uruguay":      "uy",
    "Saudi Arabia": "sa", "Cape Verde":   "cv",
    # Group I
    "Norway":  "no", "France":  "fr",
    "Senegal": "sn", "Iraq":    "iq",
    # Group J
    "Argentina": "ar", "Austria": "at",
    "Algeria":   "dz", "Jordan":  "jo",
    # Group K
    "Colombia":  "co", "Portugal":   "pt",
    "Uzbekistan":"uz", "DR Congo":   "cd",
    # Group L
    "England": "gb-eng", "Croatia": "hr",
    "Panama":  "pa",     "Ghana":   "gh",
}

def flag_img(team: str, height: int = 18) -> str:
    code = FLAG_CODES.get(team)
    if not code:
        return ""
    url = f"https://flagcdn.com/w40/{code}.png"
    return (
        f'<img src="{url}" height="{height}" '
        f'style="vertical-align:middle;border-radius:2px;margin-right:5px;">'
    )

# ── ESPN API endpoints ─────────────────────────────────────────────────────────
_STANDINGS_URL  = "https://site.api.espn.com/apis/v2/sports/soccer/fifa.world/standings"
_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/scoreboard"

@st.cache_data(ttl=60)
def fetch_standings():
    try:
        r = requests.get(_STANDINGS_URL, timeout=10)
        r.raise_for_status()
        return r.json(), None
    except Exception as e:
        return {}, str(e)

@st.cache_data(ttl=30)
def fetch_scoreboard():
    try:
        r = requests.get(_SCOREBOARD_URL, timeout=10)
        r.raise_for_status()
        return r.json(), None
    except Exception as e:
        return {}, str(e)

def parse_team_stats(data: dict) -> dict:
    """Returns {team_name: {pts, W, D, L, gp, gf, ga, gd, group}}"""
    out = {}
    for grp in data.get("children", []):
        grp_name = grp.get("name", "")
        for entry in grp.get("standings", {}).get("entries", []):
            raw = entry.get("team", {}).get("displayName", "")
            name = norm(raw)
            s = {x["name"]: x.get("value", 0) for x in entry.get("stats", []) if "name" in x}
            out[name] = {
                "group": grp_name,
                "pts":   int(s.get("points", 0)),
                "W":     int(s.get("wins", 0)),
                "D":     int(s.get("ties", 0)),
                "L":     int(s.get("losses", 0)),
                "gp":    int(s.get("gamesPlayed", 0)),
                "gf":    int(s.get("pointsFor", 0)),
                "ga":    int(s.get("pointsAgainst", 0)),
                "gd":    int(s.get("pointDifferential", 0)),
            }
    return out

def parse_matches(data: dict) -> list:
    """Returns today's match list from ESPN scoreboard."""
    out = []
    for ev in data.get("events", []):
        comps = ev.get("competitions", [])
        if not comps:
            continue
        comp = comps[0]
        teams = comp.get("competitors", [])
        if len(teams) < 2:
            continue
        home = next((t for t in teams if t.get("homeAway") == "home"), teams[0])
        away = next((t for t in teams if t.get("homeAway") == "away"), teams[1])
        status = ev.get("status", {})
        stype = status.get("type", {})
        out.append({
            "home":    norm(home.get("team", {}).get("displayName", "")),
            "away":    norm(away.get("team", {}).get("displayName", "")),
            "h_score": home.get("score", ""),
            "a_score": away.get("score", ""),
            "state":   stype.get("state", "pre"),   # pre / in / post
            "status":  stype.get("description", ""),
            "clock":   status.get("displayClock", ""),
            "venue":   comp.get("venue", {}).get("fullName", ""),
            "group":   comp.get("altGameNote", "").replace("FIFA World Cup, ", ""),
        })
    return out

# ── Participant data ───────────────────────────────────────────────────────────
@st.cache_data
def load_draw():
    df = pd.read_csv("geohazards-sweepstake-worldcup2026.csv", encoding="utf-8-sig")
    p_to_teams: dict[str, list[str]] = {}
    team_to_p: dict[str, str] = {}
    for _, row in df.iterrows():
        p = str(row["Participant"]).strip()
        teams = []
        for col in df.columns[1:]:
            v = row[col]
            if pd.notna(v) and str(v).strip():
                t = str(v).strip()
                teams.append(t)
                team_to_p[t] = p
        p_to_teams[p] = teams
    return p_to_teams, team_to_p

def get_live_pts(matches: list) -> dict[str, int]:
    """Tentative pts from in-progress matches based on current score."""
    live: dict[str, int] = {}
    for m in matches:
        if m["state"] != "in":
            continue
        try:
            hs, as_ = int(m["h_score"]), int(m["a_score"])
        except (ValueError, TypeError):
            continue
        if hs > as_:
            live[m["home"]], live[m["away"]] = 3, 0
        elif as_ > hs:
            live[m["home"]], live[m["away"]] = 0, 3
        else:
            live[m["home"]] = live[m["away"]] = 1
    return live

def compute_rankings(p_to_teams, team_stats, live_pts):
    _empty = {"pts": 0, "W": 0, "D": 0, "L": 0, "gp": 0, "gf": 0, "ga": 0, "gd": 0, "group": "—"}
    result = {}
    for p, teams in p_to_teams.items():
        total = 0
        breakdown = []
        for t in teams:
            ts = dict(team_stats.get(t, _empty))
            ts["pts"] = ts.get("pts", 0) + live_pts.get(t, 0)
            ts["live_bonus"] = live_pts.get(t, 0)
            ts["is_live"] = t in live_pts
            breakdown.append({"team": t, **ts})
            total += ts["pts"]
        breakdown.sort(key=lambda x: (-x["pts"], x.get("gp", 0) + (1 if x.get("is_live") else 0)))
        result[p] = {"total": total, "breakdown": breakdown}
    return sorted(result.items(), key=lambda x: x[1]["total"], reverse=True)

def find_photo(name: str):
    base = Path("photos") / name.lower()
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        p = base.with_suffix(ext)
        if p.exists():
            return p
    return None

# ── App ────────────────────────────────────────────────────────────────────────
st.title("⚽ GeoHazards WC 2026 Sweepstake")
st.caption("UBC Geohazards Research Group · FIFA World Cup 2026")

p_to_teams, team_to_p = load_draw()
standings_data, s_err = fetch_standings()
scoreboard_data, sb_err = fetch_scoreboard()

team_stats = parse_team_stats(standings_data)
matches = parse_matches(scoreboard_data)
live_pts = get_live_pts(matches)
ranked = compute_rankings(p_to_teams, team_stats, live_pts)

live_teams = {m["home"] for m in matches if m["state"] == "in"} | \
             {m["away"] for m in matches if m["state"] == "in"}

# Status bar and refresh button
col_status, col_btn = st.columns([6, 1])
with col_btn:
    if st.button("🔄 Refresh", width="stretch"):
        st.cache_data.clear()
        st.rerun()
with col_status:
    live_now = [m for m in matches if m["state"] == "in"]
    if live_now:
        names = " · ".join(f"{m['home']} vs {m['away']}" for m in live_now)
        st.success(f"🔴 Live: {names}")
    if s_err:
        st.warning(f"Standings unavailable: {s_err}")

st.caption(f"Standings updated: {datetime.now().strftime('%H:%M:%S')} · auto-refreshes every 60 s · click Refresh for latest")
st.divider()

# ── Tabs ───────────────────────────────────────────────────────────────────────
tab1, tab2, tab3 = st.tabs(["🏆 Leaderboard", "🔴 Today's Matches", "👥 Team Details"])

# ── Leaderboard ────────────────────────────────────────────────────────────────
with tab1:
    all_pts = sum(d["total"] for _, d in ranked) or 1
    top_pts = max((d["total"] for _, d in ranked), default=1) or 1
    medals  = {1: "🥇", 2: "🥈", 3: "🥉"}

    for rank, (person, data) in enumerate(ranked, 1):
        total = data["total"]
        prob  = total / all_pts * 100
        medal = medals.get(rank, f"#{rank}")
        photo = find_photo(person)

        col_photo, col_info, col_pts = st.columns([1, 8, 1])
        with col_photo:
            if photo:
                st.image(str(photo), width=90)
            else:
                st.markdown(
                    "<div style='font-size:64px;line-height:90px;text-align:center'>👤</div>",
                    unsafe_allow_html=True,
                )
        with col_info:
            st.markdown(f"### {medal} {person}")
            st.progress(
                total / top_pts,
                text=f"{total} sweepstake pts · win probability {prob:.1f}%",
            )
            chips = []
            for bd in data["breakdown"]:
                t   = bd["team"]
                pts = bd["pts"]
                w, d2, l = bd["W"], bd["D"], bd["L"]
                flag = flag_img(t, 16)
                if t in live_teams:
                    lm = next((m for m in matches if m["state"] == "in"
                               and (m["home"] == t or m["away"] == t)), None)
                    score_txt = f"{lm['h_score']}-{lm['a_score']}" if lm else "live"
                    if lm:
                        try:
                            hs, as_ = int(lm["h_score"]), int(lm["a_score"])
                            ts = hs if lm["home"] == t else as_
                            os_ = as_ if lm["home"] == t else hs
                            lw = w + (1 if ts > os_ else 0)
                            ld = d2 + (1 if ts == os_ else 0)
                            ll = l + (1 if ts < os_ else 0)
                        except (ValueError, TypeError):
                            lw, ld, ll = w, d2, l
                    else:
                        lw, ld, ll = w, d2, l
                    max_pts = (bd.get("gp", 0) + 1) * 3
                    chips.append(f'{flag}<b>{t}</b> {pts}p/{max_pts}p ({lw}W-{ld}D-{ll}L) &nbsp;🔴 {score_txt}')
                else:
                    max_pts = bd.get("gp", 0) * 3
                    chips.append(f'{flag}<b>{t}</b> {pts}p/{max_pts}p ({w}W-{d2}D-{l}L)')
            st.markdown("  &nbsp;·&nbsp;  ".join(chips), unsafe_allow_html=True)
        with col_pts:
            st.metric("Pts", total)
        st.markdown("---")

    with st.expander("ℹ️ Scoring system"):
        st.markdown("""
| Phase | Points |
|---|---|
| Win (group stage) | 3 |
| Draw (group stage) | 1 |
| Loss | 0 |
| Reach Round of 32 | +5 bonus |
| Reach Round of 16 | +10 bonus |
| Quarterfinal | +20 bonus |
| Semifinal | +30 bonus |
| Runner-up | +40 bonus |
| Champion 🏆 | +50 bonus |

_Win probability = your current pts ÷ total pts in pool. Knockout bonuses applied as tournament progresses._
        """)

# ── Today's Matches ────────────────────────────────────────────────────────────
with tab2:
    if sb_err:
        st.error(f"Could not load match data: {sb_err}")
    elif not matches:
        st.info("No matches today, or data is temporarily unavailable.")
    else:
        def render_match(m: dict):
            h_owner = team_to_p.get(m["home"])
            a_owner = team_to_p.get(m["away"])
            h_flag  = flag_img(m["home"], 24)
            a_flag  = flag_img(m["away"], 24)

            c1, c2, c3 = st.columns([4, 3, 4])
            with c1:
                st.markdown(f'{h_flag}<b>{m["home"]}</b>', unsafe_allow_html=True)
                if h_owner:
                    st.caption(h_owner)
            with c2:
                if m["state"] == "pre":
                    st.markdown("**vs**")
                else:
                    st.markdown(f"### {m['h_score']} – {m['a_score']}")
                    if m["state"] == "in":
                        st.caption(f"🔴 {m['clock'] or m['status']}")
                    else:
                        st.caption("Full time")
                if m.get("group"):
                    st.caption(m["group"])
            with c3:
                st.markdown(f'{a_flag}<b>{m["away"]}</b>', unsafe_allow_html=True)
                if a_owner:
                    st.caption(a_owner)
            if m.get("venue"):
                st.caption(f"📍 {m['venue']}")
            st.markdown("---")

        live_m = [m for m in matches if m["state"] == "in"]
        done_m = [m for m in matches if m["state"] == "post"]
        pre_m  = [m for m in matches if m["state"] == "pre"]

        if live_m:
            st.subheader("🔴 Live now")
            for m in live_m:
                render_match(m)
        if done_m:
            st.subheader("✅ Completed today")
            for m in done_m:
                render_match(m)
        if pre_m:
            st.subheader("🕐 Upcoming today")
            for m in pre_m:
                render_match(m)

# ── Team Details ───────────────────────────────────────────────────────────────
with tab3:
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for rank, (person, data) in enumerate(ranked, 1):
        medal = medals.get(rank, f"#{rank}")
        with st.expander(f"{medal} {person} — {data['total']} pts"):
            rows = []
            for bd in data["breakdown"]:
                t = bd["team"]
                live_mark = "🔴 " if t in live_teams else ""
                flag_url = (
                    f"https://flagcdn.com/w40/{FLAG_CODES[t]}.png"
                    if t in FLAG_CODES else None
                )
                rows.append({
                    "Flag":  flag_url,
                    "Team":  live_mark + t,
                    "Group": bd.get("group", "—"),
                    "GP":    bd.get("gp", 0),
                    "W":     bd.get("W", 0),
                    "D":     bd.get("D", 0),
                    "L":     bd.get("L", 0),
                    "GF":    bd.get("gf", 0),
                    "GA":    bd.get("ga", 0),
                    "GD":    bd.get("gd", 0),
                    "Pts":   bd.get("pts", 0),
                })
            st.dataframe(
                pd.DataFrame(rows),
                column_config={
                    "Flag": st.column_config.ImageColumn("", width="small"),
                },
                hide_index=True,
                width="stretch",
            )
