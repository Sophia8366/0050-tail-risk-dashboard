import streamlit as st
import pandas as pd
from datetime import datetime

# 頁面設定

st.title("💹 0050 模擬交易系統")
st.caption("純模擬下單與部位管理介面（無實盤交易風險）")

# 初始化 Session State（紀錄資金、持股、成本、委託紀錄）
if "cash" not in st.session_state:
    st.session_state.cash = 1_000_000.0  # 預設初始資金 100 萬
if "shares" not in st.session_state:
    st.session_state.shares = 0          # 持有股數
if "avg_cost" not in st.session_state:
    st.session_state.avg_cost = 0.0      # 平均買進成本
if "orders" not in st.session_state:
    st.session_state.orders = []         # 交易紀錄

# === 讀取同學主程式同步過來的 0050 股價（含防呆機制） ===
synced_price = st.session_state.get("latest_0050_price", None)
if synced_price is not None:
    try:
        default_price = float(synced_price)
        is_synced = True
    except (ValueError, TypeError):
        default_price = 195.0
        is_synced = False
else:
    default_price = 195.0
    is_synced = False

# === 側邊欄：模擬市價設定與帳戶重置 ===
with st.sidebar:
    st.header("⚙️ 交易環境設定")

    if is_synced:
        st.success(f"🔗 已同步主程式 0050 股價：`{default_price:.2f}` 元")
    else:
        st.info("ℹ️ 尚未偵測到主程式股價，目前使用預設值（可手動調整）")

    current_price = st.number_input(
        "當前 0050 市價 (元)",
        min_value=1.0,
        max_value=500.0,
        value=default_price,
        step=0.5,
        help="若同學主程式有設定 st.session_state['latest_0050_price']，此處會自動帶入最新市價；亦可手動微調進行情境測試。"
    )
    fee_rate = st.number_input("券商手續費率 (%)", min_value=0.0, max_value=1.0, value=0.1425, step=0.01) / 100
    tax_rate = st.number_input("證交稅率 (ETF 為 0.1%)", min_value=0.0, max_value=1.0, value=0.1, step=0.01) / 100

    st.divider()
    if st.button("🔄 重置模擬帳戶 (恢復 100 萬)", use_container_width=True):
        st.session_state.cash = 1_000_000.0
        st.session_state.shares = 0
        st.session_state.avg_cost = 0.0
        st.session_state.orders = []
        st.rerun()

# === 資產總覽 KPI ===
stock_value = st.session_state.shares * current_price
total_assets = st.session_state.cash + stock_value
unrealized_pnl = (current_price - st.session_state.avg_cost) * st.session_state.shares if st.session_state.shares > 0 else 0.0
total_pnl = total_assets - 1_000_000.0
total_return_pct = (total_pnl / 1_000_000.0) * 100

col1, col2, col3, col4 = st.columns(4)
col1.metric("總資產 (元)", f"{total_assets:,.0f}", f"{total_return_pct:+.2f}%")
col2.metric("可用現金 (元)", f"{st.session_state.cash:,.0f}")
col3.metric("持有股數 (股)", f"{st.session_state.shares:,}", f"均價 {st.session_state.avg_cost:.2f}" if st.session_state.shares > 0 else "無持股")
col4.metric("未實現損益 (元)", f"{unrealized_pnl:+,.0f}")

st.divider()

# === 下單操作區 ===
left_col, right_col = st.columns([1, 1.4])

with left_col:
    st.subheader("📝 委託下單")
    action = st.radio("買賣方向", ["買進 (Buy)", "賣出 (Sell)"], horizontal=True)
    order_price = st.number_input("委託價格 (元)", min_value=1.0, max_value=500.0, value=current_price, step=0.5)
    order_shares = st.number_input("委託股數 (1張 = 1,000股)", min_value=1, max_value=100_000, value=1000, step=100)

    # 金額試算
    gross_amount = order_price * order_shares
    fee = max(1, round(gross_amount * fee_rate)) if gross_amount > 0 else 0
    tax = round(gross_amount * tax_rate) if action.startswith("賣出") else 0
    net_amount = gross_amount + fee if action.startswith("買進") else gross_amount - fee - tax

    st.info(
        f"**試算明細**\n\n"
        f"- 成交價金：`{gross_amount:,.0f}` 元\n"
        f"- 預估手續費：`{fee:,.0f}` 元\n"
        f"- 預估證交稅：`{tax:,.0f}` 元\n"
        f"- **{'應付總額' if action.startswith('買進') else '實收金額'}：`{net_amount:,.0f}` 元**"
    )

    if st.button("✅ 送出模擬委託", type="primary", use_container_width=True):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if action.startswith("買進"):
            if net_amount > st.session_state.cash:
                st.error(f"現金不足！需要 {net_amount:,.0f} 元，但目前僅有 {st.session_state.cash:,.0f} 元。")
            else:
                old_total_cost = st.session_state.avg_cost * st.session_state.shares
                new_shares = st.session_state.shares + order_shares
                st.session_state.avg_cost = (old_total_cost + net_amount) / new_shares
                st.session_state.shares = new_shares
                st.session_state.cash -= net_amount
                st.session_state.orders.insert(0, {
                    "時間": timestamp,
                    "方向": "買進",
                    "委託價": order_price,
                    "股數": order_shares,
                    "手續費": fee,
                    "證交稅": 0,
                    "收付金額": -net_amount,
                })
                st.success(f"買進成功！{order_shares:,} 股 @ {order_price:.2f} 元")
                st.rerun()
        else:
            if order_shares > st.session_state.shares:
                st.error(f"持股不足！想賣出 {order_shares:,} 股，但目前僅持有 {st.session_state.shares:,} 股。")
            else:
                st.session_state.shares -= order_shares
                st.session_state.cash += net_amount
                if st.session_state.shares == 0:
                    st.session_state.avg_cost = 0.0
                st.session_state.orders.insert(0, {
                    "時間": timestamp,
                    "方向": "賣出",
                    "委託價": order_price,
                    "股數": order_shares,
                    "手續費": fee,
                    "證交稅": tax,
                    "收付金額": net_amount,
                })
                st.success(f"賣出成功！{order_shares:,} 股 @ {order_price:.2f} 元")
                st.rerun()

# === 委託紀錄區 ===
with right_col:
    st.subheader("📋 歷史成交紀錄")
    if st.session_state.orders:
        df_orders = pd.DataFrame(st.session_state.orders)
        st.dataframe(df_orders, use_container_width=True, hide_index=True)

        csv = df_orders.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 下載交易紀錄 (CSV)",
            data=csv,
            file_name="0050_simulated_trades.csv",
            mime="text/csv",
        )
    else:
        st.caption("目前尚無任何成交紀錄，請從左側送出第一筆模擬委託。")
