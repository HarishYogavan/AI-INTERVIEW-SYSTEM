import datetime
import os
import secrets
import sqlite3
from pathlib import Path

import pandas as pd

DB_PATH = os.path.join(os.path.dirname(__file__), "interview.db")
DATASET_PATH = os.path.join(os.path.dirname(__file__), "dataset", "interview_questions.csv")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            username TEXT UNIQUE NOT NULL,
            phone TEXT,
            password TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            category TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            question TEXT NOT NULL,
            expected_answer TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            role TEXT,
            category TEXT,
            difficulty TEXT,
            question TEXT,
            score REAL,
            feedback TEXT,
            date TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_settings (
            user_id INTEGER PRIMARY KEY,
            questions_per_round INTEGER DEFAULT 4,
            theme TEXT DEFAULT 'ocean',
            dark_mode INTEGER DEFAULT 0,
            api_key TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS result_answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            result_id INTEGER NOT NULL,
            question TEXT,
            user_answer TEXT,
            expected_answer TEXT,
            score REAL,
            feedback TEXT,
            FOREIGN KEY(result_id) REFERENCES results(id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS password_resets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token TEXT UNIQUE NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER DEFAULT 0,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS resume_uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            filename TEXT,
            skills TEXT,
            resume_score REAL,
            uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bookmarks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            question TEXT,
            expected_answer TEXT,
            role TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
        """
    )
    conn.commit()

    # Lightweight migrations for columns added after initial release.
    def ensure_column(table, column, ddl):
        cols = [row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")

    ensure_column("results", "share_token", "share_token TEXT")
    ensure_column("results", "duration_seconds", "duration_seconds INTEGER")
    ensure_column("result_answers", "is_correct", "is_correct INTEGER")
    ensure_column("result_answers", "options", "options TEXT")
    ensure_column("user_settings", "weekly_goal", "weekly_goal INTEGER DEFAULT 5")
    ensure_column("user_settings", "timer_seconds", "timer_seconds INTEGER DEFAULT 0")
    ensure_column("user_settings", "current_streak", "current_streak INTEGER DEFAULT 0")
    ensure_column("user_settings", "longest_streak", "longest_streak INTEGER DEFAULT 0")
    ensure_column("user_settings", "last_practice_date", "last_practice_date TEXT")
    conn.commit()

    count = conn.execute("SELECT COUNT(*) as count FROM questions").fetchone()["count"]
    if count == 0:
        import_dataset(conn)
    conn.close()


def import_dataset(conn):
    if not os.path.exists(DATASET_PATH):
        sample_rows = [
            ("Python Developer", "OOP", "Beginner", "Explain Python OOP concepts.", "Python uses classes and objects and supports inheritance, polymorphism, and encapsulation."),
            ("Python Developer", "Data Structures", "Intermediate", "What is a dictionary in Python?", "A dictionary stores key-value pairs and allows fast lookup by key."),
            ("Data Analyst", "SQL", "Beginner", "What is SQL used for?", "SQL is used to query and manage data in relational databases."),
            ("Data Analyst", "Visualization", "Intermediate", "Why is data visualization important?", "Visualization helps communicate trends and insights clearly to stakeholders."),
            ("Data Scientist", "Machine Learning", "Intermediate", "What is overfitting?", "Overfitting occurs when a model learns noise and fails to generalize to new data."),
            ("Web Developer", "Frontend", "Beginner", "What is the purpose of CSS?", "CSS styles the structure and visuals of a web page."),
            ("Machine Learning Engineer", "Model Deployment", "Advanced", "What is model deployment?", "Model deployment means making a trained model available for real-world predictions."),
        ]
        for row in sample_rows:
            conn.execute(
                "INSERT INTO questions (role, category, difficulty, question, expected_answer) VALUES (?, ?, ?, ?, ?)",
                row,
            )
        conn.commit()
        return

    df = pd.read_csv(DATASET_PATH)
    for _, row in df.iterrows():
        role = str(row.get("role", "") or "").strip()
        category = str(row.get("category", "") or "").strip()
        difficulty = str(row.get("difficulty", "") or "").strip()
        question = str(row.get("question", "") or "").strip()
        expected_answer = str(row.get("expected_answer", "") or "").strip()

        if not role or not question or not expected_answer:
            continue

        conn.execute(
            "INSERT INTO questions (role, category, difficulty, question, expected_answer) VALUES (?, ?, ?, ?, ?)",
            (role, category, difficulty, question, expected_answer),
        )
    conn.commit()


def add_user(name, email, password, username=None, phone=None):
    conn = get_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO users (name, email, username, phone, password) VALUES (?, ?, ?, ?, ?)",
            (name, email, username, phone, password),
        )
        conn.commit()
        user_id = cursor.lastrowid
        conn.close()
        return user_id
    except sqlite3.IntegrityError:
        conn.close()
        return None


def is_email_taken(email):
    conn = get_connection()
    row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()
    return row is not None


def is_username_taken(username):
    conn = get_connection()
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return row is not None


def authenticate_user(email, password):
    from werkzeug.security import check_password_hash

    conn = get_connection()
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()
    if user and check_password_hash(user["password"], password):
        return dict(user)
    return None


def get_user_by_id(user_id):
    conn = get_connection()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return dict(user) if user else None


def get_questions_for_role(role, difficulty, limit=5):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM questions WHERE role = ? AND difficulty = ? ORDER BY RANDOM() LIMIT ?",
        (role, difficulty, limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def save_result(user_id, role, category, difficulty, question, score, feedback):
    conn = get_connection()
    cursor = conn.execute(
        "INSERT INTO results (user_id, role, category, difficulty, question, score, feedback) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, role, category, difficulty, question, score, feedback),
    )
    conn.commit()
    result_id = cursor.lastrowid
    conn.close()
    return result_id


def get_results_for_user(user_id, limit=10):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM results WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_dashboard_stats(user_id):
    conn = get_connection()
    total = conn.execute("SELECT COUNT(*) as count FROM results WHERE user_id = ?", (user_id,)).fetchone()["count"]
    average = conn.execute("SELECT AVG(score) as avg FROM results WHERE user_id = ?", (user_id,)).fetchone()["avg"] or 0
    recent = conn.execute(
        "SELECT role, score FROM results WHERE user_id = ? ORDER BY id DESC LIMIT 10",
        (user_id,),
    ).fetchall()
    conn.close()

    strong_topics = []
    weak_topics = []
    if recent:
        for row in recent:
            if row["score"] >= 70:
                strong_topics.append(row["role"])
            else:
                weak_topics.append(row["role"])

    return {
        "total_interviews": total,
        "average_score": round(float(average), 2),
        "strong_topics": strong_topics[:5],
        "weak_topics": weak_topics[:5],
    }


def get_user_settings(user_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM user_settings WHERE user_id=?", (user_id,)).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO user_settings (user_id, questions_per_round, theme, dark_mode, api_key) "
            "VALUES (?, 4, 'ocean', 0, NULL)",
            (user_id,),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM user_settings WHERE user_id=?", (user_id,)).fetchone()
    conn.close()
    return dict(row)


def update_user_settings(
    user_id,
    questions_per_round=None,
    theme=None,
    dark_mode=None,
    api_key=None,
    weekly_goal=None,
    timer_seconds=None,
):
    get_user_settings(user_id)
    conn = get_connection()
    fields, values = [], []
    if questions_per_round is not None:
        fields.append("questions_per_round=?")
        values.append(questions_per_round)
    if theme is not None:
        fields.append("theme=?")
        values.append(theme)
    if dark_mode is not None:
        fields.append("dark_mode=?")
        values.append(1 if dark_mode else 0)
    if api_key is not None:
        fields.append("api_key=?")
        values.append(api_key)
    if weekly_goal is not None:
        fields.append("weekly_goal=?")
        values.append(weekly_goal)
    if timer_seconds is not None:
        fields.append("timer_seconds=?")
        values.append(timer_seconds)
    if fields:
        values.append(user_id)
        conn.execute(f"UPDATE user_settings SET {', '.join(fields)} WHERE user_id=?", values)
        conn.commit()
    conn.close()


def save_result_answers(result_id, answers):
    conn = get_connection()
    for item in answers:
        is_correct = item.get("is_correct")
        conn.execute(
            "INSERT INTO result_answers (result_id, question, user_answer, expected_answer, score, feedback, is_correct) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                result_id,
                item.get("question"),
                item.get("answer"),
                item.get("expected_answer"),
                item.get("score"),
                item.get("feedback"),
                None if is_correct is None else (1 if is_correct else 0),
            ),
        )
    conn.commit()
    conn.close()


def get_result_answers(result_id):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM result_answers WHERE result_id=? ORDER BY id ASC", (result_id,)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Account management: password change, reset flow, delete account
# ---------------------------------------------------------------------------

def update_password(user_id, hashed_password):
    conn = get_connection()
    conn.execute("UPDATE users SET password=? WHERE id=?", (hashed_password, user_id))
    conn.commit()
    conn.close()


def get_user_by_email(email):
    conn = get_connection()
    row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    conn.close()
    return dict(row) if row else None


def create_password_reset_token(user_id, ttl_minutes=30):
    token = secrets.token_urlsafe(32)
    expires_at = (datetime.datetime.utcnow() + datetime.timedelta(minutes=ttl_minutes)).isoformat()
    conn = get_connection()
    conn.execute(
        "INSERT INTO password_resets (user_id, token, expires_at) VALUES (?, ?, ?)",
        (user_id, token, expires_at),
    )
    conn.commit()
    conn.close()
    return token


def verify_reset_token(token):
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM password_resets WHERE token=? AND used=0", (token,)
    ).fetchone()
    conn.close()
    if not row:
        return None
    if datetime.datetime.fromisoformat(row["expires_at"]) < datetime.datetime.utcnow():
        return None
    return row["user_id"]


def consume_reset_token(token):
    conn = get_connection()
    conn.execute("UPDATE password_resets SET used=1 WHERE token=?", (token,))
    conn.commit()
    conn.close()


def delete_user_account(user_id):
    conn = get_connection()
    result_ids = [r["id"] for r in conn.execute("SELECT id FROM results WHERE user_id=?", (user_id,)).fetchall()]
    for rid in result_ids:
        conn.execute("DELETE FROM result_answers WHERE result_id=?", (rid,))
    conn.execute("DELETE FROM results WHERE user_id=?", (user_id,))
    conn.execute("DELETE FROM user_settings WHERE user_id=?", (user_id,))
    conn.execute("DELETE FROM resume_uploads WHERE user_id=?", (user_id,))
    conn.execute("DELETE FROM bookmarks WHERE user_id=?", (user_id,))
    conn.execute("DELETE FROM password_resets WHERE user_id=?", (user_id,))
    conn.execute("DELETE FROM users WHERE id=?", (user_id,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Resume version history (keep last 3)
# ---------------------------------------------------------------------------

def save_resume_upload(user_id, filename, skills, resume_score):
    conn = get_connection()
    conn.execute(
        "INSERT INTO resume_uploads (user_id, filename, skills, resume_score) VALUES (?, ?, ?, ?)",
        (user_id, filename, ",".join(skills or []), resume_score),
    )
    conn.commit()
    old_ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM resume_uploads WHERE user_id=? ORDER BY id DESC", (user_id,)
        ).fetchall()
    ][3:]
    if old_ids:
        conn.executemany("DELETE FROM resume_uploads WHERE id=?", [(i,) for i in old_ids])
        conn.commit()
    conn.close()


def get_resume_uploads(user_id):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM resume_uploads WHERE user_id=? ORDER BY id DESC LIMIT 3", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Bookmarks
# ---------------------------------------------------------------------------

def add_bookmark(user_id, question, expected_answer, role):
    conn = get_connection()
    exists = conn.execute(
        "SELECT id FROM bookmarks WHERE user_id=? AND question=?", (user_id, question)
    ).fetchone()
    if not exists:
        conn.execute(
            "INSERT INTO bookmarks (user_id, question, expected_answer, role) VALUES (?, ?, ?, ?)",
            (user_id, question, expected_answer, role),
        )
        conn.commit()
    conn.close()


def remove_bookmark(user_id, bookmark_id):
    conn = get_connection()
    conn.execute("DELETE FROM bookmarks WHERE id=? AND user_id=?", (bookmark_id, user_id))
    conn.commit()
    conn.close()


def get_bookmarks(user_id):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM bookmarks WHERE user_id=? ORDER BY id DESC", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Streaks & weekly goals
# ---------------------------------------------------------------------------

def record_practice_and_get_streak(user_id):
    """Call once per completed interview session. Updates the daily streak."""
    today = datetime.date.today().isoformat()
    settings = get_user_settings(user_id)
    last = settings.get("last_practice_date")
    current = settings.get("current_streak") or 0
    longest = settings.get("longest_streak") or 0

    if last == today:
        pass  # already counted today
    elif last == (datetime.date.today() - datetime.timedelta(days=1)).isoformat():
        current += 1
    else:
        current = 1
    longest = max(longest, current)

    conn = get_connection()
    conn.execute(
        "UPDATE user_settings SET current_streak=?, longest_streak=?, last_practice_date=? WHERE user_id=?",
        (current, longest, today, user_id),
    )
    conn.commit()
    conn.close()
    return {"current_streak": current, "longest_streak": longest}


def get_weekly_progress(user_id):
    conn = get_connection()
    week_start = (datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())).isoformat()
    count = conn.execute(
        "SELECT COUNT(*) as c FROM results WHERE user_id=? AND date(date) >= date(?)",
        (user_id, week_start),
    ).fetchone()["c"]
    conn.close()
    return count


# ---------------------------------------------------------------------------
# Shareable results & peer comparison
# ---------------------------------------------------------------------------

def get_or_create_share_token(result_id, user_id):
    conn = get_connection()
    row = conn.execute(
        "SELECT share_token FROM results WHERE id=? AND user_id=?", (result_id, user_id)
    ).fetchone()
    if not row:
        conn.close()
        return None
    if row["share_token"]:
        token = row["share_token"]
    else:
        token = secrets.token_urlsafe(16)
        conn.execute("UPDATE results SET share_token=? WHERE id=?", (token, result_id))
        conn.commit()
    conn.close()
    return token


def get_result_by_share_token(token):
    conn = get_connection()
    row = conn.execute("SELECT * FROM results WHERE share_token=?", (token,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_peer_average(role):
    conn = get_connection()
    row = conn.execute(
        "SELECT AVG(score) as avg, COUNT(*) as c FROM results WHERE role=?", (role,)
    ).fetchone()
    conn.close()
    return {"average": round(row["avg"], 1) if row["avg"] is not None else None, "count": row["c"]}


def get_score_trend(user_id, limit=30):
    conn = get_connection()
    rows = conn.execute(
        "SELECT role, score, date FROM results WHERE user_id=? ORDER BY id ASC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]
