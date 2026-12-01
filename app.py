import json
import time

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from bs4 import BeautifulSoup
from google import genai
from google.genai import types

PREFERRED_MODEL = "gemini-3.8-flash"  # tried first; the app finds fallbacks on its own
SEC_HEADERS = {"User-Agent": "Health Startup Brief aanya.sharma2506@gmail.com"}
TEAL, DARK = "#0F766E", "#0B1F2A"

EXAMPLES = {
    "Hims & Hers": {
        "ticker": "HIMS",
        "desc": "A direct-to-consumer telehealth company that connects patients with licensed providers and sells prescription and wellness products online, covering hair loss, sexual health, dermatology, mental health and weight management.",
    },
    "Teladoc Health": {
        "ticker": "TDOC",
        "desc": "A virtual care company that provides telehealth visits, chronic condition management and mental health services to employers, health plans and individual patients.",
    },
    "Oscar Health": {
        "ticker": "OSCR",
        "desc": "A technology-driven health insurance company that sells individual and family plans with a digital-first member experience, telemedicine and care navigation.",
    },
}


# ---------- helpers ----------
@st.cache_resource(ttl=3600)
def available_models():
    """Ask Google which models this key can use, preferred model first."""
    client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
    names = []
    try:
        for m in client.models.list():
            actions = m.supported_actions or []
            n = m.name.replace("models/", "")
            if "generateContent" in actions and "flash" in n and "image" not in n and "tts" not in n:
                names.append(n)
    except Exception:
        pass
    names = sorted(set(names), reverse=True)[:4]
    return [PREFERRED_MODEL] + [n for n in names if n != PREFERRED_MODEL]


def ask_gemini(prompt, as_json=False):
    client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
    config = types.GenerateContentConfig(response_mime_type="application/json") if as_json else None
    errors = []
    for model in available_models():  # fall back to the next model if one is busy or retired
        for attempt in range(2):
            try:
                return client.models.generate_content(model=model, contents=prompt, config=config).text
            except Exception as e:
                errors.append(f"{model}: {type(e).__name__} {str(e)[:90]}")
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(" | ".join(errors[-4:]))


def read_website(url):
    if not url.startswith("http"):
        url = "https://" + url
    page = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    page.raise_for_status()
    soup = BeautifulSoup(page.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(" ").split())[:3000]


def get_sec_revenue(ticker):
    tickers = requests.get("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS, timeout=10).json()
    match = next((c for c in tickers.values() if c["ticker"].upper() == ticker.upper()), None)
    if not match:
        return None, None
    cik = str(match["cik_str"]).zfill(10)
    facts = requests.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", headers=SEC_HEADERS, timeout=15).json()
    gaap = facts.get("facts", {}).get("us-gaap", {})
    for tag in ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"]:
        if tag in gaap:
            latest = {}
            for row in gaap[tag]["units"]["USD"]:
                if row.get("form") == "10-K" and row.get("fp") == "FY":
                    if row["end"] not in latest or row["filed"] > latest[row["end"]]["filed"]:
                        latest[row["end"]] = row
            rows = sorted(latest.values(), key=lambda r: r["end"])[-5:]
            if rows:
                df = pd.DataFrame({"Year": [r["end"][:4] for r in rows], "Revenue ($M)": [round(r["val"] / 1e6, 1) for r in rows]}).set_index("Year")
                return match["title"], df
    return match["title"], None


def load_example(key):
    ex = EXAMPLES[key]
    st.session_state.update(name=key, mode="Paste a description", desc=ex["desc"], want_score=True, want_sec=True, ticker=ex["ticker"])


# ---------- page + style ----------
st.set_page_config(page_title="Health Startup Brief", page_icon="🩺", layout="wide")
st.markdown(
    f"""
<style>
#MainMenu, footer {{visibility: hidden;}}
.block-container {{padding-top: 1.5rem; max-width: 1100px;}}
.hero {{background: linear-gradient(135deg, {TEAL} 0%, #14B8A6 100%); color: white; padding: 2.2rem 2.4rem; border-radius: 20px; margin-bottom: 1.4rem;}}
.hero h1 {{color: white; margin: 0 0 .4rem 0; font-size: 2.4rem;}}
.hero p {{margin: 0; font-size: 1.1rem; opacity: .92;}}
.pill {{display: inline-block; background: rgba(255,255,255,.2); border-radius: 999px; padding: .2rem .8rem; margin: .8rem .4rem 0 0; font-size: .85rem;}}
.stButton > button {{border-radius: 10px; font-weight: 600;}}
div[data-testid="stMetric"] {{background: #fff; border: 1px solid #D5E5E3; border-radius: 14px; padding: .8rem 1rem;}}
</style>
<div class="hero">
  <h1>🩺 Health Startup Brief</h1>
  <p>Turn any health company into a consultant-style brief, a risk scorecard, and real SEC financials.</p>
  <span class="pill">AI analysis</span><span class="pill">Live website reading</span><span class="pill">SEC EDGAR data</span>
</div>
""",
    unsafe_allow_html=True,
)

# ---------- inputs ----------
left, right = st.columns([3, 2], gap="large")
with left:
    with st.container(border=True):
        st.subheader("1. Tell me about the company")
        name = st.text_input("Startup name", key="name", placeholder="e.g. Hims & Hers")
        mode = st.radio("How should I learn about it?", ["Paste a description", "Use their website"], key="mode", horizontal=True)
        if mode == "Paste a description":
            description = st.text_area("What does the company do?", key="desc", height=120, max_chars=2000)
            url = ""
        else:
            url = st.text_input("Company website", key="url", placeholder="e.g. hims.com")
            description = ""
with right:
    with st.container(border=True):
        st.subheader("2. Pick your extras")
        want_score = st.toggle("🎯 Risk and strength scorecard", key="want_score")
        want_sec = st.toggle("💵 Real financials (public companies)", key="want_sec")
        ticker = st.text_input("Stock ticker", key="ticker", placeholder="e.g. HIMS") if want_sec else ""
    st.caption("No ideas? Load an example:")
    cols = st.columns(len(EXAMPLES))
    for col, key in zip(cols, EXAMPLES):
        col.button(key, on_click=load_example, args=(key,), use_container_width=True)

go_clicked = st.button("✨ Generate brief", type="primary", use_container_width=True)

# ---------- prompts ----------
BRIEF_PROMPT = """You are a healthcare strategy consultant. Write a concise one-page brief on this startup.
Use only the information given plus widely known general industry knowledge.
If you are unsure about something, say so instead of guessing.
Write in plain, simple English, like a smart student explaining to a friend. Use short sentences.
Avoid jargon and buzzwords (no "moat", "unit economics", "LTV", "CAC", "DTC", "cash-pay", "vertical", "commoditization", "scaling"). If you must use a term, explain it in a few words.
{facts}
Startup: {name}
Description: {description}

Format the brief with these headings:
1. Who they serve
2. How they likely make money
3. Three likely competitors or alternatives
4. Three key risks
5. One question I would ask the founders (ONE short sentence, under 20 words, one single idea, no acronyms, no compliments, the way a person would actually say it out loud)
"""
SCORE_PROMPT = """Rate this health startup from 1 (weak) to 5 (strong) on each dimension.
Return only JSON with exactly these keys and integer values:
"Market demand", "Competitive moat", "Regulatory safety", "Customer retention", "Unit economics".

Startup: {name}
Description: {description}
"""

# ---------- run ----------
if go_clicked:
    if not name.strip() or not (description.strip() or url.strip()):
        st.warning("Please fill in the name and a description or website.")
    elif want_sec and not ticker.strip():
        st.warning("Please enter a stock ticker, or turn off the financials option.")
    else:
        try:
            with st.status("Building your brief...", expanded=True) as status:
                if url.strip():
                    st.write("Reading the company website...")
                    description = read_website(url.strip())
                facts, rev_df, company = "", None, None
                if want_sec:
                    st.write("Pulling financials from SEC filings...")
                    company, rev_df = get_sec_revenue(ticker.strip())
                    if rev_df is not None:
                        facts = "\nAnnual revenue from the company's SEC filings, in $M (treat as fact; when you use it, say 'according to SEC filings'; never say 'dataset' or 'provided data'):\n" + rev_df.to_string() + "\n"
                st.write("Writing the brief...")
                brief = ask_gemini(BRIEF_PROMPT.format(name=name, description=description, facts=facts))
                scores = None
                if want_score:
                    st.write("Scoring risks and strengths...")
                    raw = json.loads(ask_gemini(SCORE_PROMPT.format(name=name, description=description), as_json=True))
                    scores = {k: max(1, min(5, int(v))) for k, v in raw.items()}
                status.update(label="Done!", state="complete", expanded=False)
            st.session_state["result"] = dict(name=name, brief=brief, scores=scores, rev_df=rev_df, company=company, sec=want_sec)
        except Exception as e:
            st.error("Something went wrong. Please try again in a minute.")
            with st.expander("Technical details"):
                st.code(f"{type(e).__name__}: {str(e)[:500]}")

# ---------- results ----------
res = st.session_state.get("result")
if res:
    st.divider()
    st.header(res["name"])
    labels = ["📄 Brief"] + (["🎯 Scorecard"] if res["scores"] else []) + (["💵 Financials"] if res["sec"] else [])
    tabs = st.tabs(labels)
    with tabs[0]:
        with st.container(border=True):
            st.markdown(res["brief"].replace("$", "\\$"))
        st.download_button("⬇️ Download brief", res["brief"], file_name=f"{res['name']}_brief.md")
    i = 1
    if res["scores"]:
        with tabs[i]:
            s = res["scores"]
            c1, c2 = st.columns([2, 1])
            keys, vals = list(s), list(s.values())
            fig = go.Figure(go.Scatterpolar(r=vals + vals[:1], theta=keys + keys[:1], fill="toself", line_color=TEAL))
            fig.update_layout(polar=dict(radialaxis=dict(range=[0, 5], tickvals=[1, 2, 3, 4, 5])), showlegend=False, margin=dict(t=30, b=30), height=380)
            c1.plotly_chart(fig, use_container_width=True)
            c2.metric("Overall score", f"{sum(vals) / len(vals):.1f} / 5")
            c2.metric("Strongest", max(s, key=s.get))
            c2.metric("Weakest", min(s, key=s.get))
            st.caption("Scores are AI-generated judgments, not facts.")
        i += 1
    if res["sec"]:
        with tabs[i]:
            df = res["rev_df"]
            if df is not None:
                latest = df["Revenue ($M)"].iloc[-1]
                m1, m2 = st.columns(2)
                m1.metric(f"Revenue {df.index[-1]}", f"${latest:,.0f}M")
                if len(df) > 1:
                    prev = df["Revenue ($M)"].iloc[-2]
                    m2.metric("Year-over-year", f"{(latest / prev - 1) * 100:+.1f}%")
                fig = go.Figure(go.Bar(x=df.index, y=df["Revenue ($M)"], marker_color=TEAL))
                fig.update_layout(yaxis_title="Revenue ($M)", margin=dict(t=20), height=360)
                st.plotly_chart(fig, use_container_width=True)
                st.caption(f"{res['company']}. Source: SEC EDGAR annual 10-K reports.")
            else:
                st.info("No SEC revenue data found for that ticker. The company may be private or use a different filing format.")

st.caption("Built with Streamlit, Google Gemini and SEC EDGAR data. AI-generated text can contain errors, so verify facts before relying on them.")
