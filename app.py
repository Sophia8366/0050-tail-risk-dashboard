import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(
    page_title="0050 尾端風險監控 Dashboard",
    page_icon="📊",
    layout="wide",
)

# ── 1. 讀取資料（若 CSV 空白或不存在則使用 Demo 資料） ──
@st.cache_data
def load_data():
    csv_path = "data/latest_results.csv"
    try:
        df = pd.read_csv(csv_path)
        if not df.empty and {"Date", "Risk_Score"}.issubset(df.columns):
            df["Date"] = pd.to_datetime(df["Date"])
            if "Horizon" not in df.columns:
                df["Horizon"] = 1
            return df.sort_values("Date"), False
    except Exception:
        pass

    # 產生 Demo 模擬資料（對齊第四版欄位與期間）
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2024-12-09", "2026-12-09")
    n = len(dates)
    daily_ret = rng.normal(0.0008, 0.015, n)
    close_0050 = 100 * np.cumprod(1 + daily_ret)
    actual = (daily_ret <= -0.0144).astype(int)

    rows = []
    for model, noise_scale, boost in [
        ("0050 Only", 0.18, 0.08),
        ("Original OI", 0.16, 0.11),
        ("Z-score OI", 0.14, 0.14),
    ]:
        scores = np.clip(0.32 + boost * actual + rng.normal(0, noise_scale, n), 0.05, 0.95)
        for i in range(n):
            rows.append({
                "Date": dates[i],
                "Close_0050": round(close_0050[i], 2),
                "Trade_Return": daily_ret[i],
                "Model": model,
                "Risk_Score": round(float(scores[i]), 4),
                "Actual": int(actual[i]),
                "Horizon": 1,
            })
    return pd.DataFrame(rows), True


df_all, is_demo = load_data()

# ── 2. 側邊欄：參數調整區 ──
st.sidebar.header("⚙️ 參數與模型設定")
model_list = sorted(df_all["Model"].unique().tolist())
default_idx = model_list.index("Z-score OI") if "Z-score OI" in model_list else 0
selected_model = st.sidebar.selectbox("選擇模型", model_list, index=default_idx)

horizon = st.sidebar.slider("預測視窗（未來天數）", min_value=1, max_value=30, value=1, step=1)
threshold = st.sidebar.slider("警示門檻 (Alert Threshold)", min_value=0.20, max_value=0.70, value=0.40, step=0.01)
cost_pct = st.sidebar.number_input("單次完整換倉成本 (%)", min_value=0.0, max_value=1.0, value=0.15, step=0.05) / 100

st.sidebar.markdown("---")
st.sidebar.subheader("特徵因子（第五版擴充預留）")
selected_features = st.sidebar.multiselect(
    "勾選納入顯示的因子",
    ["外資 OI 契約金額", "外資 OI 變化量", "VIX 波動率", "融資維持率", "匯率 (USD/TWD)", "升降息", "技術指標"],
    default=["外資 OI 契約金額", "外資 OI 變化量", "VIX 波動率"],
)

# ── 3. 資料篩選與回測計算（隨預測天期連動） ──
df_model = df_all[df_all["Model"] == selected_model].copy()

if not is_demo and horizon in df_model["Horizon"].unique():
    df = df_model[df_model["Horizon"] == horizon].sort_values("Date").reset_index(drop=True)
else:
    # 在 Demo 模式下，依預測天數對風險分數進行平滑模擬：
    # 天期越長，雜訊越少（滾動平滑）、對外資中期訊號更穩定
    df = df_model[df_model["Horizon"] == df_model["Horizon"].min()].sort_values("Date").reset_index(drop=True)
    if horizon > 1:
        smooth_window = min(horizon, 15)
        df["Risk_Score"] = (
            df["Risk_Score"]
            .rolling(window=smooth_window, min_periods=1)
            .mean()
            .clip(0.05, 0.95)
            .round(4)
        )

df["Alert"] = (df["Risk_Score"] >= threshold).astype(int)

# 策略計算：Buy & Hold / Binary OI / Dynamic OI
df["Pos_Binary"] = (1 - df["Alert"]).astype(float)
df["Pos_Dynamic"] = np.select(
    [df["Risk_Score"] < 0.25, df["Risk_Score"] < threshold, df["Risk_Score"] < threshold + 0.15],
    [1.0, 0.75, 0.50],
    default=0.25,
)

for col_pos, col_ret in [("Pos_Binary", "Ret_Binary"), ("Pos_Dynamic", "Ret_Dynamic")]:
    turnover = df[col_pos].diff().abs().fillna(df[col_pos].iloc[0])
    df[col_ret] = df[col_pos] * df["Trade_Return"] - cost_pct * turnover

df["NAV_BH"] = (1 + df["Trade_Return"]).cumprod()
df["NAV_Binary"] = (1 + df["Ret_Binary"]).cumprod()
df["NAV_Dynamic"] = (1 + df["Ret_Dynamic"]).cumprod()

# ── 4. 主畫面標題與分頁 ──
st.title("📊 0050 尾端風險監控與動態避險 Dashboard")
if is_demo:
    st.info(
        f"目前顯示為 **Demo 模擬資料**（已開啟預測視窗 **{horizon} 天** 動態平滑示意）。"
        "待每天 15:00 後更新 `data/latest_results.csv`，系統將自動切換為最新實證結果。"
    )

tab1, tab2 = st.tabs(["📈 風險儀表板", "💹 模擬交易介面"])

with tab1:
    # KPI 卡片
    latest = df.iloc[-1]
    # 同步最新 0050 股價給左側分頁「模擬交易系統」
    st.session_state["latest_0050_price"] = float(latest["Close_0050"])
    alert_label = "🔴 高風險警示" if latest["Alert"] == 1 else "🟢 風險正常"
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("最新資料日期", latest["Date"].strftime("%Y-%m-%d"))
    c2.metric(f"尾端風險分數 ({selected_model})", f"{latest['Risk_Score']:.2%}")
    c3.metric("警示燈號", alert_label, f"門檻 {threshold:.0%}")
    c4.metric("Dynamic 建議 0050 持倉", f"{latest['Pos_Dynamic']:.0%}", f"預測視窗 {horizon} 天")

    st.markdown("---")

    # 圖表一：0050 股價 vs 風險分數
    st.subheader(f"1. 0050 走勢與尾端風險分數（預測未來 {horizon} 天）")
    fig_price = go.Figure()
    fig_price.add_trace(go.Scatter(x=df["Date"], y=df["Close_0050"], name="0050 收盤價", line=dict(color="#1f77b4")))
    alerts_df = df[df["Alert"] == 1]
    fig_price.add_trace(go.Scatter(
        x=alerts_df["Date"], y=alerts_df["Close_0050"],
        mode="markers", name="觸發警示日",
        marker=dict(color="red", size=5, opacity=0.7),
    ))
    fig_price.update_layout(height=360, hovermode="x unified", margin=dict(l=20, r=20, t=30, b=20))
    st.plotly_chart(fig_price, use_container_width=True)

    # 圖表二：累積報酬比較
    st.subheader("2. 多策略累積淨值比較（含換倉成本）")
    fig_nav = go.Figure()
    fig_nav.add_trace(go.Scatter(x=df["Date"], y=df["NAV_BH"], name="Buy & Hold", line=dict(color="gray", dash="dash")))
    fig_nav.add_trace(go.Scatter(x=df["Date"], y=df["NAV_Dynamic"], name="Dynamic OI", line=dict(color="#008080", width=2)))
    fig_nav.add_trace(go.Scatter(x=df["Date"], y=df["NAV_Binary"], name="Binary OI", line=dict(color="#ff7f0e")))
    fig_nav.update_layout(height=360, hovermode="x unified", yaxis_title="累積淨值", margin=dict(l=20, r=20, t=30, b=20))
    st.plotly_chart(fig_nav, use_container_width=True)

    # 統計指標比較表
    def calc_stats(ret_series, pos_series):
        nav = (1 + ret_series).cumprod()
        dd = nav / nav.cummax() - 1
        sharpe = (ret_series.mean() / ret_series.std() * np.sqrt(252)) if ret_series.std() > 0 else 0
        changes = int((pos_series.diff().abs().fillna(0) > 0).sum())
        return {
            "累積報酬": f"{nav.iloc[-1] - 1:.2%}",
            "年化波動率": f"{ret_series.std() * np.sqrt(252):.2%}",
            "最大回撤 (MDD)": f"{dd.min():.2%}",
            "Sharpe Ratio": f"{sharpe:.2f}",
            "換倉次數": f"{changes} 次",
        }

    stats_df = pd.DataFrame({
        "Buy & Hold": calc_stats(df["Trade_Return"], pd.Series(1.0, index=df.index)),
        "Dynamic OI": calc_stats(df["Ret_Dynamic"], df["Pos_Dynamic"]),
        "Binary OI": calc_stats(df["Ret_Binary"], df["Pos_Binary"]),
    }).T
    st.dataframe(stats_df, use_container_width=True)

    st.markdown("---")

    # 圖表三：Rolling Window 特徵重要性（隨 Refit 日期與天期變化）
    st.subheader("3. Rolling Window 特徵重要性（半個月 Refit 動態檢視）")
    refit_dates = pd.bdate_range(df["Date"].min(), df["Date"].max(), freq="2W").strftime("%Y-%m-%d").tolist()
    chosen_refit = st.selectbox("選擇 Refit 檢視日期", refit_dates[::-1])
    seed_val = abs(hash(f"{chosen_refit}_{horizon}")) % (2**32)
    imp_rng = np.random.default_rng(seed_val)
    if selected_features:
        raw_imp = imp_rng.uniform(0.05, 0.35, len(selected_features))
        # 示意：天期越長，中期籌碼類因子（外資 OI / 融資維持率 / 匯率）權重越高
        boosted = []
        for feat, val in zip(selected_features, raw_imp):
            if horizon >= 5 and any(k in feat for k in ["OI", "融資", "匯率", "升降息"]):
                val *= 1 + min(horizon, 20) * 0.04
            boosted.append(val)
        boosted = np.array(boosted)
        imp_vals = boosted / boosted.sum()
        imp_df = pd.DataFrame({"因子": selected_features, "重要性": imp_vals}).sort_values("重要性")
        fig_imp = px.bar(
            imp_df,
            x="重要性",
            y="因子",
            orientation="h",
            title=f"{chosen_refit}｜未來 {horizon} 天模型特徵權重（示意）",
        )
        fig_imp.update_layout(height=300, margin=dict(l=20, r=20, t=40, b=20))
        st.plotly_chart(fig_imp, use_container_width=True)
    else:
        st.warning("請在左側勾選至少一個特徵因子。")

with tab2:
    st.subheader("💹 模擬下單與止損警報整合區")
    st.info("👉 請點擊左側選單的 **「1 模擬交易系統」** 進入模擬下單介面（已自動同步最新 0050 收盤價）。")
    st.write("後續可於此分頁串接 **④ iPhone / Apple Watch 止損警報推播狀態**。")

with tab2:
    st.subheader("💹 模擬下單與止損警報整合區")
    st.write("此分頁預留給組員串接 **③ 模擬交易介面** 與 **④ iPhone / Apple Watch 止損警報推播狀態**。")
