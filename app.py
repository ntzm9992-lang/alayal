import os
import sqlite3
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "montada-alayal-secret-key-2026")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "alayal.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # حد أقصى للصورة 8 ميجابايت

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            content TEXT,
            image_path TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    cur.execute("""
        INSERT OR IGNORE INTO settings (key, value)
        VALUES ('chat_locked', '0')
    """)

    # إنشاء حساب الأدمن الافتراضي إذا لم يكن موجوداً
    cur.execute("SELECT id FROM users WHERE username = ?", ("admin",))
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 1, ?)",
            ("admin", generate_password_hash("1234"), datetime.now().strftime("%Y-%m-%d %H:%M")),
        )

    conn.commit()
    conn.close()


def get_setting(key, default="0"):
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_setting(key, value):
    conn = get_db()
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    conn.commit()
    conn.close()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            flash("سجل دخولك أولاً يا الغالي.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("is_admin"):
            flash("هذي الصفحة للأدمن فقط.", "danger")
            return redirect(url_for("chat"))
        return f(*args, **kwargs)
    return decorated_function


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("chat"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = bool(user["is_admin"])
            flash(f"أهلاً بك يا {user['username']} في منتدى العيال!", "success")
            return redirect(url_for("chat"))
        else:
            flash("اسم المستخدم أو كلمة المرور غير صحيحة.", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("تم تسجيل الخروج.", "info")
    return redirect(url_for("login"))


@app.route("/password", methods=["GET", "POST"])
@login_required
def password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(new_password) < 4:
            flash("كلمة المرور الجديدة لازم تكون 4 أحرف أو أرقام على الأقل.", "danger")
            return redirect(url_for("password"))

        if new_password != confirm_password:
            flash("تأكيد كلمة المرور غير مطابق.", "danger")
            return redirect(url_for("password"))

        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        if not user or not check_password_hash(user["password_hash"], current_password):
            conn.close()
            flash("كلمة المرور الحالية غير صحيحة.", "danger")
            return redirect(url_for("password"))

        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), session["user_id"]),
        )
        conn.commit()
        conn.close()
        flash("تم تحديث كلمة المرور بنجاح!", "success")
        return redirect(url_for("chat"))

    return render_template("password.html")


@app.route("/chat", methods=["GET", "POST"])
@login_required
def chat():
    chat_locked = get_setting("chat_locked", "0") == "1"

    if request.method == "POST":
        if chat_locked and not session.get("is_admin"):
            flash("الشات مقفل حالياً من الأدمن.", "warning")
            return redirect(url_for("chat"))

        content = request.form.get("content", "").strip()
        file = request.files.get("image")
        image_rel_path = None

        if file and file.filename:
            if not allowed_file(file.filename):
                flash("صيغة الصورة غير مدعومة (استخدم png, jpg, jpeg, gif, webp).", "danger")
                return redirect(url_for("chat"))

            clean_name = secure_filename(file.filename)
            unique_name = f"{int(datetime.now().timestamp())}_{clean_name}"
            save_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
            file.save(save_path)
            image_rel_path = f"uploads/{unique_name}"

        if not content and not image_rel_path:

                      flash("اكتب رسالة أو اختر صورة قبل الإرسال.", "warning")
            return redirect(url_for("chat"))

        conn = get_db()
        conn.execute(
            "INSERT INTO messages (user_id, username, content, image_path, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                session["user_id"],
                session["username"],
                content,
                image_rel_path,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )
        conn.commit()
        conn.close()
        return redirect(url_for("chat"))

    conn = get_db()
    messages = conn.execute("SELECT * FROM messages ORDER BY id ASC").fetchall()
    conn.close()

    return render_template("chat.html", messages=messages, chat_locked=chat_locked)


@app.route("/admin", methods=["GET", "POST"])
@login_required
@admin_required
def admin():
    conn = get_db()

    if request.method == "POST":
        action = request.form.get("action")

        if action == "add_user":
            username = request.form.get("username", "").strip()
            raw_password = request.form.get("password", "").strip()
            if not username or len(raw_password) < 4:
                flash("أدخل اسم مستخدم وكلمة مرور (4 أحرف/أرقام فأكثر).", "danger")
            else:
                try:
                    conn.execute(
                        "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 0, ?)",
                        (username, generate_password_hash(raw_password), datetime.now().strftime("%Y-%m-%d %H:%M")),
                    )
                    conn.commit()
                    flash(f"تمت إضافة العضو {username} بنجاح.", "success")
                except sqlite3.IntegrityError:
                    flash("اسم المستخدم موجود مسبقاً.", "danger")

        elif action == "delete_user":
            user_id = request.form.get("user_id")
            if str(user_id) == str(session["user_id"]):
                flash("ما تقدر تحذف حساب الأدمن حقك.", "warning")
            else:
                conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
                conn.commit()
                flash("تم حذف العضو.", "info")

        elif action == "reset_password":
            user_id = request.form.get("user_id")
            new_pw = request.form.get("new_pw", "").strip()
            if len(new_pw) >= 4:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_pw), user_id),
                )
                conn.commit()
                flash("تم تغيير كلمة مرور العضو.", "success")
            else:
                flash("كلمة المرور لازم تكون 4 أحرف أو أرقام على الأقل.", "danger")

        elif action == "delete_message":
            msg_id = request.form.get("msg_id")
            row = conn.execute("SELECT image_path FROM messages WHERE id = ?", (msg_id,)).fetchone()
            if row and row["image_path"]:
                img_full = os.path.join(BASE_DIR, "static", row["image_path"])
                if os.path.exists(img_full):
                    os.remove(img_full)
            conn.execute("DELETE FROM messages WHERE id = ?", (msg_id,))
            conn.commit()
            flash("تم حذف الرسالة.", "info")

        elif action == "clear_chat":
            imgs = conn.execute("SELECT image_path FROM messages WHERE image_path IS NOT NULL").fetchall()
            for r in imgs:
                img_full = os.path.join(BASE_DIR, "static", r["image_path"])
                if os.path.exists(img_full):
                    os.remove(img_full)
            conn.execute("DELETE FROM messages")
            conn.commit()
            flash("تم مسح جميع رسائل الشات.", "warning")

        elif action == "toggle_lock":
            current = get_setting("chat_locked", "0")
            new_val = "0" if current == "1" else "1"
            set_setting("chat_locked", new_val)
            flash("تم تحديث حالة قفل الشات.", "success")

        conn.close()
        return redirect(url_for("admin"))

    users = conn.execute("SELECT id, username, is_admin, created_at FROM users ORDER BY id ASC").fetchall()
    messages = conn.execute("SELECT * FROM messages ORDER BY id DESC").fetchall()
    conn.close()
    chat_locked = get_setting("chat_locked", "0") == "1"

    return render_template("admin.html", users=users, messages=messages, chat_locked=chat_locked)


init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
