import datetime as dt
import os
import numpy as np
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="AI 止損警報", page_icon="🛑", layout="wide")

TW = dt.timezone(dt.timedelta(hours=8))

st.title("🛑 AI 止損警報（Telegram → iPhone → Apple Watch）")
st.caption("結合「固定止損＋移動止損（取較嚴格者）」與「AI 尾端風險分數」，觸發時透過 Telegram 推播至手機與手錶。")

# ── 1. 讀取 Telegram 金鑰（優先讀 Streamlit Secrets）──
def get_secret(name):
    try:
        return st.secrets[name]
    except Exception:
        return os.environ.get(name, "")

tg_token = get_secret("TG_TOKEN")
tg_chat_id = get_secret("TG_CHAT_ID")

# ── 2. 先取得最新 0050 價格與 AI 風險分數（用於預設買進成本）──
def get_latest_from_csv():
    try:
        df = pd.read_csv("data/latest_results.csv")
        if not df.empty and {"Date", "Risk_Score"}.issubset(df.columns):
            df["Date"] = pd.to_datetime(df["Date"])
            latest_row = df.sort_values("Date").iloc[-1]
            price = float(latest_row["Close_0050"]) if "Close_0050" in df.columns else 88.85
            return float(latest_row["Risk_Score"]), price, latest_row["Date"].strftime("%Y-%m-%d"), False
    except Exception:
        pass
    return 0.4237, 88.85, "Demo 模擬資料", True

live_score, default_price, signal_date, is_demo = get_latest_from_csv()

def fetch_yf_price():
    try:
        import yfinance as yf
        daily = yf.download("0050.TW", period="5d", auto_adjust=False, progress=False)
        if isinstance(daily.columns, pd.MultiIndex):
            daily.columns = daily.columns.get_level_values(0)
        if not daily.empty:
            return float(daily["Close"].dropna().iloc[-1]), "Yahoo Finance 最近收盤價"
    except Exception:
        pass
    return default_price, "同步自 Dashboard 資料"

current_price, price_src = fetch_yf_price()

# ── 3. 側邊欄設定（預設自動帶入最新現價）──
with st.sidebar:
    st.header("⚙️ 止損警報設定")
    entry_price = st.number_input(
        "買進成本（元）",
        min_value=1.0,
        value=round(float(current_price), 2),
        step=0.5,
    )
    stop_pct = st.slider("固定止損 %", min_value=1.0, max_value=20.0, value=5.0, step=0.5) / 100
    trail_pct = st.slider("移動止損 %", min_value=1.0, max_value=25.0, value=8.0, step=0.5) / 100
    ai_med_th = st.slider("AI 中風險門檻", min_value=0.20, max_value=0.60, value=0.40, step=0.01)
    ai_high_th = st.slider("AI 高風險門檻", min_value=0.30, max_value=0.80, value=0.50, step=0.01)
    st.markdown("---")
    if tg_token and tg_chat_id:
        st.success("✅ 已偵測到 Telegram 金鑰")
    else:
        st.warning("⚠️ 尚未設定 `TG_TOKEN` / `TG_CHAT_ID`，目前為「預覽模式」（不會實際發送推播）。")

# 紀錄區間最高價（供移動止損計算）
if "peak_price" not in st.session_state or st.session_state.get("last_entry") != entry_price:
    st.session_state["peak_price"] = max(entry_price, current_price)
    st.session_state["last_entry"] = entry_price
else:
    st.session_state["peak_price"] = max(st.session_state["peak_price"], current_price)

peak_price = st.number_input(
    "持有期間最高價（用於移動止損）",
    min_value=1.0,
    value=float(st.session_state["peak_price"]),
    step=0.5,
)
st.session_state["peak_price"] = peak_price

# ── 4. 判斷警報等級（沿用同學的 evaluate 與訊息格式）──
def evaluate(entry_p, curr_p, peak_p, s_pct, t_pct, score):
    fixed_stop = entry_p * (1 - s_pct)
    trail_stop = peak_p * (1 - t_pct)
    stop_line = max(fixed_stop, trail_stop)
    pnl = curr_p / entry_p - 1
    alerts = []
    if curr_p <= stop_line:
        which = "移動止損" if trail_stop >= fixed_stop else "固定止損"
        alerts.append(("STOP", f"🛑 觸發{which}：現價 {curr_p:.2f} ≤ 止損線 {stop_line:.2f}"))
    elif curr_p <= stop_line * 1.01:
        alerts.append(("NEAR", f"⚠️ 接近止損線（差距 {curr_p / stop_line - 1:.2%}）"))
    if score >= ai_high_th:
        alerts.append(("AI_HIGH", f"🔴 AI 尾端風險 HIGH（分數 {score:.3f}）"))
    elif score >= ai_med_th:
        alerts.append(("AI_MED", f"🟡 AI 尾端風險 MEDIUM（分數 {score:.3f}）"))
    return alerts, stop_line, pnl

ACTION = {
    "STOP": "建議：依紀律出場或大幅減碼",
    "AI_HIGH": "建議：減碼至 25%～50%，暫停加碼",
    "NEAR": "建議：準備出場，密切注意",
    "AI_MED": "建議：留意風險，可小幅減碼",
}
PRIORITY = ["STOP", "AI_HIGH", "NEAR", "AI_MED"]

def build_message(alerts, entry_p, curr_p, src, stop_line, pnl, score):
    top = min((a[0] for a in alerts), key=PRIORITY.index)
    lines = [f"📉 0050 止損警報｜{dt.datetime.now(TW):%Y/%m/%d %H:%M}"]
    lines += [a[1] for a in alerts]
    lines += [
        "",
        f"現價 {curr_p:.2f}（{src}）｜成本 {entry_p:.2f}｜損益 {pnl:+.2%}",
        f"止損線 {stop_line:.2f}｜AI 分數 {score:.3f}（訊號日：{signal_date}）",
        "",
        f"👉 {ACTION[top]}",
        "（研究原型，非投資建議）",
    ]
    return "\n".join(lines)

def send_telegram(text):
    if not tg_token or not tg_chat_id:
        st.info("ℹ️ 尚未設定 `TG_TOKEN` / `TG_CHAT_ID`，以下為推播預覽（未實際送出）：")
        st.code(text, language="text")
        return False
    r = requests.post(
        f"https://api.telegram.org/bot{tg_token}/sendMessage",
        json={"chat_id": tg_chat_id, "text": text},
        timeout=15,
    )
    ok = r.ok and r.json().get("ok", False)
    if ok:
        st.success("✅ 已成功推播到 Telegram（iPhone / Apple Watch 將同步震動）！")
    else:
        st.error(f"❌ 推播失敗：{r.text[:200]}")
    return ok

# ── 5. 主畫面 KPI 與推播預覽 ──
alerts, stop_line, pnl = evaluate(entry_price, current_price, peak_price, stop_pct, trail_pct, live_score)

c1, c2, c3, c4 = st.columns(4)
c1.metric("0050 目前價格", f"{current_price:.2f}", price_src)
c2.metric("目前損益", f"{pnl:+.2%}", f"成本 {entry_price:.2f}")
c3.metric("有效止損線", f"{stop_line:.2f}", f"最高 {peak_price:.2f}")
c4.metric("AI 尾端風險分數", f"{live_score:.3f}", signal_date)

st.markdown("---")

if not alerts:
    msg = f"🟢 0050 監測正常｜現價 {current_price:.2f}｜止損線 {stop_line:.2f}｜AI 分數 {live_score:.3f}"
    st.success("目前未觸發任何價格止損或 AI 尾端風險警報。")
else:
    msg = build_message(alerts, entry_price, current_price, price_src, stop_line, pnl, live_score)
    st.error("目前觸發以下警報：")
    for _, text in alerts:
        st.write(text)

st.subheader("📩 Telegram 推播訊息預覽")
st.code(msg, language="text")

if st.button("🔔 立即檢查並發送推播", type="primary"):
    send_telegram(msg)
