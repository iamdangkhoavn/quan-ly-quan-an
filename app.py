"""Hệ thống quản lý quán ăn Việt Nam (Streamlit + SQLite).

chạy:  python -m streamlit run app.py
"""
import sqlite3
from contextlib import closing
from datetime import datetime

import pandas as pd
import streamlit as st

DB_FILE = "quan_an.db"
TYPES = {"Food": "🍜 Món ăn", "Drink": "🥤 Thức uống"}
TYPE_VN = {"Food": "Món ăn", "Drink": "Thức uống"}
TABLES = ["Mang về"] + [f"Bàn {i}" for i in range(1, 11)]

# Thực đơn mặc định: 5 món ăn + 5 thức uống, mỗi món một kiểu, không trùng nhau
# (loại, tên, giá VNĐ, tồn kho, thời gian làm - phút)
DEFAULT_PRODUCTS = [
    ("Food", "Phở bò", 55000, 40, 8),
    ("Food", "Cơm tấm sườn bì chả", 50000, 40, 10),
    ("Food", "Bánh mì thịt nướng", 25000, 60, 5),
    ("Food", "Bún chả Hà Nội", 55000, 30, 10),
    ("Food", "Gỏi cuốn tôm thịt", 30000, 50, 6),
    ("Drink", "Cà phê sữa đá", 29000, 100, 3),
    ("Drink", "Trà sữa trân châu", 45000, 80, 5),
    ("Drink", "Nước mía", 20000, 100, 2),
    ("Drink", "Sinh tố bơ", 40000, 60, 4),
    ("Drink", "Nước dừa tươi", 35000, 50, 2),
]


def vnd(x: float) -> str:
    """55000 -> '55.000 đ'"""
    return f"{round(x):,}".replace(",", ".") + " đ"


def clean_name(name: str) -> str:
    return " ".join(name.split())


# ===== DATABASE =====
def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(get_conn()) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT NOT NULL,
                name TEXT NOT NULL UNIQUE,
                price INTEGER NOT NULL,
                stock INTEGER NOT NULL,
                default_stock INTEGER NOT NULL,
                sold INTEGER NOT NULL DEFAULT 0,
                make_time INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                table_name TEXT NOT NULL,
                total INTEGER NOT NULL,
                wait_time INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id),
                product_name TEXT NOT NULL,
                qty INTEGER NOT NULL,
                money INTEGER NOT NULL
            );
            """
        )
        if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO products (type, name, price, stock, default_stock, make_time) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(t, n, pr, s, s, mt) for t, n, pr, s, mt in DEFAULT_PRODUCTS],
            )


def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    with closing(get_conn()) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def execute(sql: str, params: tuple = ()) -> None:
    with closing(get_conn()) as conn, conn:
        conn.execute(sql, params)


def checkout(cart: dict[int, int], table: str) -> tuple[bool, str, dict | None]:
    """Thanh toán trong một transaction: kiểm tra tồn kho, trừ kho, lưu đơn."""
    with closing(get_conn()) as conn, conn:
        items, total, wait = [], 0, 0
        for pid, qty in cart.items():
            p = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
            if p is None:
                return False, "Có sản phẩm không còn tồn tại.", None
            if qty > p["stock"]:
                return False, f"'{p['name']}' chỉ còn {p['stock']} phần.", None
            money = p["price"] * qty
            total += money
            wait += p["make_time"]
            items.append((p, qty, money))

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.execute(
            "INSERT INTO orders (created_at, table_name, total, wait_time) VALUES (?, ?, ?, ?)",
            (now, table, total, wait),
        )
        order_id = cur.lastrowid
        for p, qty, money in items:
            conn.execute(
                "INSERT INTO order_items (order_id, product_name, qty, money) "
                "VALUES (?, ?, ?, ?)",
                (order_id, p["name"], qty, money),
            )
            conn.execute(
                "UPDATE products SET stock = stock - ?, sold = sold + ? WHERE id = ?",
                (qty, qty, p["id"]),
            )
    receipt = {
        "id": order_id,
        "table": table,
        "total": total,
        "wait": wait,
        "items": [(p["name"], qty, money) for p, qty, money in items],
    }
    return True, "OK", receipt


# ===== TRANG: GỌI MÓN =====
def add_to_cart(cart: dict, pid: int, qty: int, stock: int, name: str) -> None:
    new_qty = cart.get(pid, 0) + qty
    if new_qty > stock:
        st.toast(f"Vượt quá tồn kho! {name} chỉ còn {stock}.", icon="⚠️")
        return
    cart[pid] = new_qty
    st.toast(f"Đã thêm {name} vào giỏ", icon="✅")


def page_order() -> None:
    st.header("🛒 Gọi món")
    cart: dict[int, int] = st.session_state.cart
    products = query("SELECT * FROM products ORDER BY id")

    receipt = st.session_state.pop("receipt", None)
    if receipt:
        st.success(f"Thanh toán thành công! Mã đơn #{receipt['id']} · {receipt['table']}")
        with st.expander("Hóa đơn", expanded=True):
            for name, qty, money in receipt["items"]:
                st.write(f"- {name} × {qty} — **{vnd(money)}**")
            st.markdown(f"**Tổng cộng: {vnd(receipt['total'])}**")
            st.caption(f"⏱ Thời gian chờ dự kiến: {receipt['wait']} phút")
        st.balloons()

    left, right = st.columns([3, 2], gap="large")

    with left:
        tabs = st.tabs(list(TYPES.values()))
        for tab, ptype in zip(tabs, TYPES):
            with tab:
                for p in products[products["type"] == ptype].itertuples():
                    c1, c2, c3, c4 = st.columns([3, 1.3, 1.3, 1.2], vertical_alignment="center")
                    c1.markdown(f"**{p.name}**  \n{vnd(p.price)} · ⏱ {p.make_time} phút")
                    if p.stock <= 0:
                        c2.error("Hết hàng")
                        continue
                    c2.caption(f"Còn {p.stock}")
                    qty = c3.number_input(
                        "Số lượng", 1, int(p.stock), 1,
                        key=f"qty_{p.id}", label_visibility="collapsed",
                    )
                    if c4.button("Thêm", key=f"add_{p.id}"):
                        add_to_cart(cart, int(p.id), int(qty), int(p.stock), p.name)

    with right:
        st.subheader("Giỏ hàng")
        if not cart:
            st.info("Giỏ hàng đang trống.")
            return

        total, wait = 0, 0
        for pid in list(cart):
            row = products[products["id"] == pid]
            if row.empty or row.iloc[0]["stock"] < 1:
                del cart[pid]
                continue
            p = row.iloc[0]
            c1, c2, c3 = st.columns([2.5, 1.8, 0.8], vertical_alignment="center")
            c1.write(f"**{p['name']}**  \n{vnd(p['price'])}")
            qty = c2.number_input(
                "Số lượng", 1, int(p["stock"]), min(cart[pid], int(p["stock"])),
                key=f"cart_{pid}", label_visibility="collapsed",
            )
            cart[pid] = int(qty)
            if c3.button("🗑", key=f"del_{pid}", help="Xóa khỏi giỏ"):
                del cart[pid]
                st.rerun()
            total += int(p["price"]) * int(qty)
            wait += int(p["make_time"])

        st.divider()
        table = st.selectbox("Bàn / hình thức", TABLES, key="table_choice")
        st.metric("Tổng cộng", vnd(total))
        st.caption(f"⏱ Thời gian chờ dự kiến: {wait} phút")
        b1, b2 = st.columns(2)
        if b1.button("💳 Thanh toán", type="primary", width="stretch", disabled=not cart):
            ok, msg, receipt = checkout(cart, table)
            if ok:
                st.session_state.receipt = receipt
                cart.clear()
                st.rerun()
            else:
                st.error(msg)
        if b2.button("Hủy đơn", width="stretch"):
            cart.clear()
            st.rerun()


# ===== TRANG: THỰC ĐƠN =====
def page_info() -> None:
    st.header("📋 Thực đơn")
    df = query("SELECT id, type, name, price, stock, make_time FROM products ORDER BY type DESC, id")
    df["type"] = df["type"].map(TYPE_VN)
    df["price"] = df["price"].map(vnd)
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_config={
            "id": "Mã",
            "type": "Loại",
            "name": "Tên món",
            "price": "Giá",
            "stock": "Còn lại",
            "make_time": "Thời gian làm (phút)",
        },
    )


# ===== TRANG: QUẢN LÝ THỰC ĐƠN =====
def page_manage() -> None:
    st.header("🛠 Quản lý thực đơn")
    products = query("SELECT * FROM products ORDER BY id")
    tab_add, tab_edit, tab_del, tab_reset = st.tabs(
        ["➕ Thêm", "✏️ Sửa", "🗑 Xóa", "♻️ Nhập lại kho"]
    )

    with tab_add:
        with st.form("add_form", clear_on_submit=True):
            ptype = st.radio("Loại", list(TYPES), format_func=TYPE_VN.get, horizontal=True)
            name = st.text_input("Tên món", max_chars=49)
            c1, c2, c3 = st.columns(3)
            price = c1.number_input("Giá (VNĐ)", 0, step=1000)
            stock = c2.number_input("Số lượng trong kho", 0, step=1)
            make_time = c3.number_input("Thời gian làm (phút)", 0, step=1)
            if st.form_submit_button("Thêm món", type="primary"):
                name = clean_name(name)
                existing = {n.casefold() for n in products["name"]}
                if not name:
                    st.error("Tên món không được để trống.")
                elif name.casefold() in existing:
                    st.error(f"Món '{name}' đã có trong thực đơn, không được trùng tên.")
                else:
                    execute(
                        "INSERT INTO products (type, name, price, stock, default_stock, make_time) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (ptype, name, int(price), int(stock), int(stock), int(make_time)),
                    )
                    st.success(f"Đã thêm '{name}'.")

    with tab_edit:
        if products.empty:
            st.info("Chưa có món nào.")
        else:
            by_id = products.set_index("id")
            pid = st.selectbox(
                "Chọn món", products["id"],
                format_func=lambda i: by_id.loc[i, "name"], key="edit_pid",
            )
            p = by_id.loc[pid]
            with st.form(f"edit_form_{pid}"):
                c1, c2, c3 = st.columns(3)
                price = c1.number_input("Giá (VNĐ)", 0, value=int(p["price"]), step=1000)
                stock = c2.number_input("Số lượng trong kho", 0, value=int(p["stock"]), step=1)
                make_time = c3.number_input("Thời gian làm (phút)", 0, value=int(p["make_time"]), step=1)
                if st.form_submit_button("Lưu thay đổi", type="primary"):
                    execute(
                        "UPDATE products SET price=?, stock=?, default_stock=?, make_time=? WHERE id=?",
                        (int(price), int(stock), int(stock), int(make_time), int(pid)),
                    )
                    st.success(f"Đã cập nhật '{p['name']}'.")
                    st.rerun()

    with tab_del:
        if products.empty:
            st.info("Chưa có món nào.")
        else:
            by_id = products.set_index("id")
            pid = st.selectbox(
                "Món cần xóa", products["id"],
                format_func=lambda i: by_id.loc[i, "name"], key="del_pid",
            )
            sure = st.checkbox("Tôi chắc chắn muốn xóa món này")
            if st.button("Xóa", disabled=not sure):
                execute("DELETE FROM products WHERE id = ?", (int(pid),))
                st.session_state.cart.pop(int(pid), None)
                st.success("Đã xóa món.")
                st.rerun()

    with tab_reset:
        st.write("Đưa số lượng kho của tất cả món về mức mặc định (đầu ngày).")
        if st.button("Nhập lại kho"):
            execute("UPDATE products SET stock = default_stock")
            st.success("Đã nhập lại kho.")


# ===== TRANG: LỊCH SỬ =====
def page_history() -> None:
    st.header("🧾 Lịch sử đơn hàng")
    df = query(
        """
        SELECT o.id AS order_id, o.created_at, o.table_name, i.product_name, i.qty, i.money
        FROM order_items i JOIN orders o ON o.id = i.order_id
        ORDER BY o.id DESC, i.id
        """
    )
    if df.empty:
        st.info("Chưa có đơn hàng nào.")
        return
    keyword = st.text_input("🔍 Tìm theo tên món")
    if keyword:
        df = df[df["product_name"].str.contains(keyword, case=False, na=False)]
    df["created_at"] = pd.to_datetime(df["created_at"]).dt.strftime("%d/%m/%Y %H:%M")
    df["money"] = df["money"].map(vnd)
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_config={
            "order_id": "Mã đơn",
            "created_at": "Thời gian",
            "table_name": "Bàn",
            "product_name": "Món",
            "qty": "SL",
            "money": "Thành tiền",
        },
    )


# ===== TRANG: DOANH THU =====
def page_sales() -> None:
    st.header("💰 Báo cáo doanh thu")
    df = query(
        "SELECT date(created_at) AS date, COUNT(*) AS orders, SUM(total) AS revenue "
        "FROM orders GROUP BY date(created_at) ORDER BY date"
    )
    if df.empty:
        st.info("Chưa có dữ liệu doanh thu.")
        return
    total_rev, total_orders = int(df["revenue"].sum()), int(df["orders"].sum())
    c1, c2, c3 = st.columns(3)
    c1.metric("Tổng doanh thu", vnd(total_rev))
    c2.metric("Số đơn hàng", total_orders)
    c3.metric("Trung bình / đơn", vnd(total_rev / total_orders))
    st.bar_chart(df, x="date", y="revenue", x_label="Ngày", y_label="Doanh thu (VNĐ)")
    table = df.copy()
    table["date"] = pd.to_datetime(table["date"]).dt.strftime("%d/%m/%Y")
    table["revenue"] = table["revenue"].map(vnd)
    st.dataframe(
        table, hide_index=True, width="stretch",
        column_config={"date": "Ngày", "orders": "Số đơn", "revenue": "Doanh thu"},
    )


# ===== TRANG: BÁN CHẠY =====
def page_best_seller() -> None:
    st.header("🏆 Món bán chạy")
    df = query("SELECT type, name, sold FROM products ORDER BY sold DESC")
    cols = st.columns(2)
    for col, ptype in zip(cols, TYPES):
        with col:
            st.subheader(TYPES[ptype])
            sub = df[df["type"] == ptype][["name", "sold"]].reset_index(drop=True)
            sub.index += 1
            st.bar_chart(sub, x="name", y="sold", x_label="Món", y_label="Đã bán")
            st.dataframe(
                sub.rename(columns={"name": "Món", "sold": "Đã bán"}), width="stretch"
            )


# ===== MAIN =====
PAGES = {
    "🛒 Gọi món": page_order,
    "📋 Thực đơn": page_info,
    "🛠 Quản lý thực đơn": page_manage,
    "🧾 Lịch sử đơn hàng": page_history,
    "💰 Doanh thu": page_sales,
    "🏆 Món bán chạy": page_best_seller,
}


def main() -> None:
    st.set_page_config(page_title="Quản lý quán ăn", page_icon="🍜", layout="wide")
    init_db()
    st.session_state.setdefault("cart", {})
    st.sidebar.title("🍜 Quán ăn")
    page = st.sidebar.radio("Chức năng", list(PAGES), label_visibility="collapsed")
    PAGES[page]()


main()
