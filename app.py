import functools
import os
import re
import sqlite3
import time
from collections import defaultdict

from flask import Flask, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for
from PyPDF2 import PdfReader
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from crypto_utils import encrypt_value
from database import (
    add_bookmark,
    add_user,
    authenticate_user,
    consume_reset_token,
    create_password_reset_token,
    delete_user_account,
    get_bookmarks,
    get_dashboard_stats,
    get_or_create_share_token,
    get_peer_average,
    get_questions_for_role,
    get_result_answers,
    get_result_by_share_token,
    get_results_for_user,
    get_resume_uploads,
    get_score_trend,
    get_user_by_email,
    get_user_by_id,
    get_user_settings,
    get_weekly_progress,
    init_db,
    is_email_taken,
    is_username_taken,
    record_practice_and_get_streak,
    remove_bookmark,
    save_result,
    save_result_answers,
    save_resume_upload,
    update_password,
    update_user_settings,
    verify_reset_token,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.]{3,20}$")
PHONE_RE = re.compile(r"^\+?[0-9]{7,15}$")


def validate_registration(name, email, username, phone, password, confirm_password, agree_terms):
    """Server-side validation mirrored from the client-side checks. Returns dict of field -> error."""
    errors = {}

    if not name or len(name.strip()) < 2:
        errors["name"] = "Please enter your full name."

    if not email or not EMAIL_RE.match(email):
        errors["email"] = "Please enter a valid email address."
    elif is_email_taken(email):
        errors["email"] = "This email is already registered."

    if not username or not USERNAME_RE.match(username):
        errors["username"] = "Username must be 3-20 characters (letters, numbers, . or _)."
    elif is_username_taken(username):
        errors["username"] = "This username is already taken."

    if phone and not PHONE_RE.match(phone):
        errors["phone"] = "Please enter a valid phone number."

    if not password or len(password) < 8:
        errors["password"] = "Password must be at least 8 characters."

    if password != confirm_password:
        errors["confirm_password"] = "Passwords do not match."

    if not agree_terms:
        errors["terms"] = "You must agree to the Terms & Conditions."

    return errors
from model import (
    analyze_skill_gap,
    default_expected_answer,
    evaluate_answer,
    explain_mistake,
    explain_simple,
    extract_skills,
    generate_coding_questions,
    generate_company_questions,
    generate_follow_up_question,
    generate_learning_resources,
    generate_mcq_questions,
    generate_questions_from_skills,
    get_achievements,
    pick_next_difficulty,
    recommend_roles,
    score_resume,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32).hex()
app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "uploads")
app.config["REPORTS_FOLDER"] = os.path.join(app.root_path, "reports")

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
os.makedirs(app.config["REPORTS_FOLDER"], exist_ok=True)

init_db()


# ---------------------------------------------------------------------------
# Simple in-memory rate limiting for form-submitting / upload endpoints.
# Not distributed (fine for a single-process app) — protects against basic
# spamming of the start-interview form, login, register, and resume upload.
# ---------------------------------------------------------------------------
_rate_buckets = defaultdict(list)


def rate_limit(max_requests=8, window_seconds=60):
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if request.method == "POST":
                key = f"{request.endpoint}:{request.remote_addr}"
                now = time.time()
                bucket = [t for t in _rate_buckets[key] if now - t < window_seconds]
                if len(bucket) >= max_requests:
                    flash("You're doing that a bit too fast. Please wait a moment and try again.", "warning")
                    bucket.append(now)
                    _rate_buckets[key] = bucket
                    return redirect(request.referrer or url_for("index"))
                bucket.append(now)
                _rate_buckets[key] = bucket
            return view(*args, **kwargs)
        return wrapped
    return decorator


@app.before_request
def load_user():
    if "user_id" in session:
        g.user = get_user_by_id(session["user_id"])
    else:
        g.user = None


@app.context_processor
def inject_user():
    settings = get_user_settings(g.user["id"]) if g.user else {"theme": "ocean", "dark_mode": 0, "questions_per_round": 4}
    return {"user": g.user, "user_settings": settings}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/check-availability")
def check_availability():
    """Live duplicate-check used by the registration form while typing."""
    field = request.args.get("field", "")
    value = request.args.get("value", "").strip()

    if field == "email":
        value = value.lower()
        if not value or not EMAIL_RE.match(value):
            return jsonify({"valid": False, "available": False, "message": "Enter a valid email address."})
        taken = is_email_taken(value)
        return jsonify({
            "valid": True,
            "available": not taken,
            "message": "This email is already registered." if taken else "Email looks good.",
        })

    if field == "username":
        if not value or not USERNAME_RE.match(value):
            return jsonify({"valid": False, "available": False, "message": "3-20 chars: letters, numbers, . or _"})
        taken = is_username_taken(value)
        return jsonify({
            "valid": True,
            "available": not taken,
            "message": "This username is already taken." if taken else "Username is available.",
        })

    return jsonify({"valid": False, "available": False, "message": "Unknown field."}), 400


@app.route("/register", methods=["GET", "POST"])
@rate_limit(max_requests=10, window_seconds=60)
def register():
    if request.method == "POST":
        wants_json = request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        username = request.form.get("username", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        agree_terms = request.form.get("agree_terms") == "on"

        errors = validate_registration(name, email, username, phone, password, confirm_password, agree_terms)

        if errors:
            if wants_json:
                return jsonify({"success": False, "errors": errors}), 400
            for message in errors.values():
                flash(message, "danger")
            return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)
        user_id = add_user(name, email, hashed_password, username=username, phone=phone or None)

        if user_id:
            session["user_id"] = user_id
            if wants_json:
                return jsonify({"success": True, "redirect": url_for("dashboard")})
            flash("Registration successful. Welcome aboard!", "success")
            return redirect(url_for("dashboard"))

        error_message = "This email or username is already registered."
        if wants_json:
            return jsonify({"success": False, "errors": {"email": error_message}}), 400
        flash(error_message, "warning")
        return redirect(url_for("register"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
@rate_limit(max_requests=10, window_seconds=60)
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = authenticate_user(email, password)
        if user:
            session["user_id"] = user["id"]
            flash("Login successful.", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/forgot-password", methods=["GET", "POST"])
@rate_limit(max_requests=5, window_seconds=60)
def forgot_password():
    reset_link = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = get_user_by_email(email)
        # Always show the same message whether or not the account exists,
        # to avoid leaking which emails are registered.
        flash("If that email is registered, a password reset link has been generated below.", "info")
        if user:
            token = create_password_reset_token(user["id"])
            reset_link = url_for("reset_password", token=token, _external=True)
    return render_template("forgot_password.html", reset_link=reset_link)


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user_id = verify_reset_token(token)
    if not user_id:
        flash("This reset link is invalid or has expired. Please request a new one.", "danger")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        if not password or len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
            return redirect(url_for("reset_password", token=token))
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("reset_password", token=token))

        update_password(user_id, generate_password_hash(password))
        consume_reset_token(token)
        flash("Your password has been reset. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html", token=token)


@app.route("/dashboard")
def dashboard():
    if not g.user:
        return redirect(url_for("login"))

    stats = get_dashboard_stats(g.user["id"])
    recent_results = get_results_for_user(g.user["id"], limit=5)
    resume_context = session.get("resume_context")
    user_settings = get_user_settings(g.user["id"])
    weekly_done = get_weekly_progress(g.user["id"])
    weekly_goal = user_settings.get("weekly_goal") or 5
    return render_template(
        "dashboard.html",
        stats=stats,
        recent_results=recent_results,
        resume_context=resume_context,
        current_streak=user_settings.get("current_streak") or 0,
        longest_streak=user_settings.get("longest_streak") or 0,
        weekly_done=weekly_done,
        weekly_goal=weekly_goal,
        weekly_pct=min(100, round((weekly_done / weekly_goal) * 100)) if weekly_goal else 0,
        milestone_reached=stats["total_interviews"] > 0 and stats["total_interviews"] % 10 == 0,
    )


@app.route("/profile")
def profile():
    if not g.user:
        return redirect(url_for("login"))
    stats = get_dashboard_stats(g.user["id"])
    recent_results = get_results_for_user(g.user["id"], limit=5)
    resume_context = session.get("resume_context")
    return render_template(
        "dashboard.html",
        stats=stats,
        recent_results=recent_results,
        profile_view=True,
        resume_context=resume_context,
        resume_versions=get_resume_uploads(g.user["id"]),
    )


def _adaptive_swap(interview_state):
    """If adaptive mode is on, swap the upcoming question for a harder/easier one
    based on the last two scores. Best-effort: the question bank isn't difficulty-
    tagged, so this reorders between the (easier) technical bank and the
    (harder) coding bank rather than true per-difficulty content."""
    if not interview_state.get("adaptive"):
        return
    idx = interview_state["index"]
    if idx >= len(interview_state["questions"]):
        return
    label = pick_next_difficulty(interview_state["scores"])
    role = interview_state["role"]
    if label == "harder":
        q = generate_coding_questions(1)[0]
        interview_state["questions"][idx] = {"question": q, "expected_answer": default_expected_answer(q), "difficulty_note": "harder"}
    elif label == "easier":
        q = generate_questions_from_skills([role], 1)[0]
        interview_state["questions"][idx] = {"question": q, "expected_answer": default_expected_answer(q), "difficulty_note": "easier"}


@app.route("/interview", methods=["GET", "POST"])
@rate_limit(max_requests=20, window_seconds=60)
def interview():
    if not g.user:
        return redirect(url_for("login"))

    if request.method == "POST":
        action = request.form.get("action")
        if action == "start":
            role = request.form.get("role", "Python Developer")
            difficulty = request.form.get("difficulty", "Beginner")
            company = request.form.get("company", "Product Companies")
            mode = request.form.get("mode", "conversation")
            use_resume = request.form.get("use_resume") == "on"
            question_type = request.form.get("question_type", "mixed")
            adaptive = request.form.get("adaptive") == "on"

            resume_context = session.get("resume_context", {}) if use_resume else {}
            skills = resume_context.get("skills", [])

            settings = get_user_settings(g.user["id"])
            q_count = max(1, min(100, int(request.form.get("question_count") or settings.get("questions_per_round", 4))))
            timer_seconds = int(request.form.get("timer_seconds") or settings.get("timer_seconds", 0) or 0)

            questions = []

            if question_type == "mcq":
                questions = [
                    {"question": m["question"], "expected_answer": m["answer"], "options": m["options"]}
                    for m in generate_mcq_questions(q_count)
                ]
            elif question_type == "coding":
                questions = [
                    {"question": q, "expected_answer": default_expected_answer(q)}
                    for q in generate_coding_questions(q_count)
                ]
            elif question_type == "technical":
                base_skills = skills if skills else [role]
                questions = [
                    {"question": q, "expected_answer": default_expected_answer(q)}
                    for q in generate_questions_from_skills(base_skills, q_count)
                ]
            else:  # mixed: technical + coding + mcq, resume-driven when available
                base_skills = skills if skills else [role]
                third = max(1, q_count // 3)
                tech_qs = generate_questions_from_skills(base_skills, third)
                coding_qs = generate_coding_questions(third)
                mcq_qs = generate_mcq_questions(q_count - 2 * third)

                questions = [{"question": q, "expected_answer": default_expected_answer(q)} for q in tech_qs]
                questions += [{"question": q, "expected_answer": default_expected_answer(q)} for q in coding_qs]
                questions += [{"question": m["question"], "expected_answer": m["answer"], "options": m["options"]} for m in mcq_qs]

                company_questions = [
                    {"question": q, "expected_answer": default_expected_answer(q)}
                    for q in generate_company_questions(role, company, difficulty, skills)
                ]
                questions = questions[: max(0, q_count - len(company_questions))] + company_questions

            questions = questions[:q_count]

            if not questions:
                flash("No questions are available for that combination yet.", "warning")
                return redirect(url_for("dashboard"))

            session["interview"] = {
                "role": role,
                "difficulty": difficulty,
                "company": company,
                "mode": mode,
                "question_type": question_type,
                "adaptive": adaptive,
                "timer_seconds": timer_seconds,
                "questions": questions,
                "index": 0,
                "answers": [],
                "scores": [],
                "history": [{"speaker": "assistant", "content": questions[0]["question"]}],
                "current_question": questions[0]["question"],
                "current_options": questions[0].get("options"),
            }
            return redirect(url_for("interview"))

        if "interview" in session:
            interview_state = session["interview"]
            answer = request.form.get("answer", "").strip()
            if not answer:
                flash("Please provide an answer before continuing.", "warning")
                return redirect(url_for("interview"))

            current_question_obj = interview_state["questions"][interview_state["index"]]
            current_question = interview_state.get("current_question", "")
            expected_answer = current_question_obj.get("expected_answer", "")
            is_mcq = bool(current_question_obj.get("options"))
            evaluation = evaluate_answer(current_question, answer, expected_answer)
            is_correct = None
            if is_mcq:
                is_correct = answer.strip().lower() == (expected_answer or "").strip().lower()
                evaluation["score"] = 100 if is_correct else 0
                evaluation["feedback"] = "Correct!" if is_correct else f"Not quite — the correct answer is '{expected_answer}'."

            interview_state["history"].append({"speaker": "user", "content": answer})
            interview_state["answers"].append(
                {
                    "question": current_question,
                    "answer": answer,
                    "score": evaluation["score"],
                    "feedback": evaluation["feedback"],
                    "missing_keywords": evaluation["missing_keywords"],
                    "expected_answer": expected_answer,
                    "is_correct": is_correct,
                    "is_mcq": is_mcq,
                }
            )
            interview_state["scores"].append(evaluation["score"])
            interview_state["index"] += 1
            interview_state["last_feedback"] = {
                "score": evaluation["score"],
                "feedback": evaluation["feedback"],
                "missing_keywords": evaluation["missing_keywords"],
            }
            _adaptive_swap(interview_state)
            session["interview"] = interview_state

            if interview_state["index"] >= len(interview_state["questions"]):
                average_score = round(sum(interview_state["scores"]) / len(interview_state["scores"]), 2)
                feedback_summary = " ".join(item["feedback"] for item in interview_state["answers"] if item["feedback"])
                result_id = save_result(
                    user_id=g.user["id"],
                    role=interview_state["role"],
                    category="Interview Session",
                    difficulty=interview_state["difficulty"],
                    question=interview_state["questions"][0]["question"],
                    score=average_score,
                    feedback=feedback_summary,
                )
                save_result_answers(result_id, interview_state["answers"])
                streak = record_practice_and_get_streak(g.user["id"])
                analysis = analyze_skill_gap(session.get("resume_context", {}).get("skills", []), interview_state["scores"], interview_state["role"])
                job_matches = recommend_roles(session.get("resume_context", {}).get("skills", []), average_score)
                session["last_analysis"] = analysis
                session["last_job_matches"] = job_matches
                session.pop("interview", None)
                total_now = get_dashboard_stats(g.user["id"])["total_interviews"]
                if total_now > 0 and total_now % 10 == 0:
                    flash(f"🎉 Milestone reached — {total_now} interviews completed! A shareable certificate is ready on your dashboard.", "success")
                return redirect(url_for("result", result_id=result_id))

            next_q_obj = interview_state["questions"][interview_state["index"]]
            # If adaptive swap replaced the upcoming question, use it directly;
            # otherwise generate a conversational follow-up as before.
            if next_q_obj.get("difficulty_note"):
                next_question = next_q_obj["question"]
            else:
                next_question = generate_follow_up_question(current_question, answer, interview_state["role"], interview_state["company"])
                interview_state["questions"][interview_state["index"]] = dict(next_q_obj)
                interview_state["questions"][interview_state["index"]]["question"] = next_question
            interview_state["history"].append({"speaker": "assistant", "content": next_question})
            interview_state["current_question"] = next_question
            interview_state["current_options"] = interview_state["questions"][interview_state["index"]].get("options")
            session["interview"] = interview_state
            return render_template(
                "interview.html",
                messages=interview_state["history"],
                current_question=next_question,
                current_options=interview_state["current_options"],
                role=interview_state["role"],
                difficulty=interview_state["difficulty"],
                company=interview_state["company"],
                mode=interview_state["mode"],
                timer_seconds=interview_state.get("timer_seconds", 0),
                progress=min(1.0, interview_state["index"] / len(interview_state["questions"])),
                feedback=interview_state["last_feedback"],
            )

    if "interview" in session:
        interview_state = session["interview"]
        return render_template(
            "interview.html",
            messages=interview_state["history"],
            current_question=interview_state["current_question"],
            current_options=interview_state.get("current_options"),
            role=interview_state["role"],
            difficulty=interview_state["difficulty"],
            company=interview_state.get("company", "Product Companies"),
            mode=interview_state.get("mode", "conversation"),
            timer_seconds=interview_state.get("timer_seconds", 0),
            progress=min(1.0, interview_state["index"] / len(interview_state["questions"])),
            feedback=interview_state.get("last_feedback"),
        )

    prefill_role = request.args.get("role")
    user_settings = get_user_settings(g.user["id"])
    return render_template("interview.html", prefill_role=prefill_role, user_settings=user_settings)


@app.route("/interview/retry/<int:result_id>", methods=["POST"])
def retry_weak_questions(result_id):
    if not g.user:
        return redirect(url_for("login"))

    answers = get_result_answers(result_id)
    threshold = 60
    weak = [a for a in answers if (a.get("score") or 0) < threshold]
    if not weak:
        flash("No weak-scoring questions from that session — nice work!", "info")
        return redirect(url_for("result", result_id=result_id))

    questions = [{"question": a["question"], "expected_answer": a.get("expected_answer", "")} for a in weak]
    conn = sqlite3.connect(os.path.join(app.root_path, "interview.db"))
    conn.row_factory = sqlite3.Row
    result_row = conn.execute("SELECT * FROM results WHERE id=? AND user_id=?", (result_id, g.user["id"])).fetchone()
    conn.close()
    role = result_row["role"] if result_row else "Practice"
    difficulty = result_row["difficulty"] if result_row else "Beginner"

    session["interview"] = {
        "role": role,
        "difficulty": difficulty,
        "company": "Product Companies",
        "mode": "conversation",
        "question_type": "retry",
        "adaptive": False,
        "timer_seconds": 0,
        "questions": questions,
        "index": 0,
        "answers": [],
        "scores": [],
        "history": [{"speaker": "assistant", "content": questions[0]["question"]}],
        "current_question": questions[0]["question"],
        "current_options": None,
    }
    flash(f"Retrying {len(questions)} weak-scoring question(s) from that session.", "info")
    return redirect(url_for("interview"))


@app.route("/bookmark", methods=["POST"])
def toggle_bookmark():
    if not g.user:
        return redirect(url_for("login"))
    question = request.form.get("question", "").strip()
    expected_answer = request.form.get("expected_answer", "").strip()
    role = request.form.get("role", "").strip()
    if question:
        add_bookmark(g.user["id"], question, expected_answer, role)
        flash("Question bookmarked for later review.", "success")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/bookmarks")
def bookmarks():
    if not g.user:
        return redirect(url_for("login"))
    items = get_bookmarks(g.user["id"])
    return render_template("bookmarks.html", items=items)


@app.route("/bookmarks/<int:bookmark_id>/remove", methods=["POST"])
def remove_bookmark_route(bookmark_id):
    if not g.user:
        return redirect(url_for("login"))
    remove_bookmark(g.user["id"], bookmark_id)
    flash("Bookmark removed.", "info")
    return redirect(url_for("bookmarks"))


@app.route("/result/<int:result_id>")
def result(result_id):
    if not g.user:
        return redirect(url_for("login"))

    conn = sqlite3.connect(os.path.join(app.root_path, "interview.db"))
    conn.row_factory = sqlite3.Row
    result_row = conn.execute(
        "SELECT * FROM results WHERE id = ? AND user_id = ?",
        (result_id, g.user["id"]),
    ).fetchone()
    conn.close()
    if not result_row:
        flash("Result not found.", "warning")
        return redirect(url_for("dashboard"))

    analysis = session.get("last_analysis") or analyze_skill_gap([], [], result_row["role"])
    job_matches = session.get("last_job_matches") or recommend_roles([], float(result_row["score"]))
    answer_breakdown = get_result_answers(result_id)

    simple_mode = request.args.get("simple") == "1"
    for item in answer_breakdown:
        item["mistake_explanation"] = explain_mistake(
            item.get("question", ""),
            item.get("user_answer", ""),
            item.get("expected_answer", ""),
            [],
            item.get("score") or 0,
        )
        if simple_mode:
            item["display_expected_answer"] = explain_simple(item.get("expected_answer", ""))
        else:
            item["display_expected_answer"] = item.get("expected_answer")

    weak_count = sum(1 for a in answer_breakdown if (a.get("score") or 0) < 60)
    peer = get_peer_average(result_row["role"])

    return render_template(
        "result.html",
        result=result_row,
        analysis=analysis,
        job_matches=job_matches,
        answer_breakdown=answer_breakdown,
        weak_count=weak_count,
        simple_mode=simple_mode,
        peer=peer,
    )


@app.route("/result/<int:result_id>/share", methods=["POST"])
def share_result(result_id):
    if not g.user:
        return redirect(url_for("login"))
    token = get_or_create_share_token(result_id, g.user["id"])
    if not token:
        flash("Result not found.", "warning")
        return redirect(url_for("dashboard"))
    flash("Shareable link ready — copy it from the box below.", "success")
    return redirect(url_for("result", result_id=result_id, share=token))


@app.route("/share/<token>")
def public_shared_result(token):
    result_row = get_result_by_share_token(token)
    if not result_row:
        flash("This shared result link is invalid.", "warning")
        return redirect(url_for("index"))
    answer_breakdown = get_result_answers(result_row["id"])
    return render_template("shared_result.html", result=result_row, answer_breakdown=answer_breakdown)


@app.route("/report/<int:result_id>")
def generate_report(result_id):
    if not g.user:
        return redirect(url_for("login"))

    conn = sqlite3.connect(os.path.join(app.root_path, "interview.db"))
    conn.row_factory = sqlite3.Row
    result_row = conn.execute(
        "SELECT * FROM results WHERE id = ? AND user_id = ?",
        (result_id, g.user["id"]),
    ).fetchone()
    conn.close()

    if not result_row:
        flash("Result not found.", "warning")
        return redirect(url_for("dashboard"))

    report_path = os.path.join(app.config["REPORTS_FOLDER"], f"report_{result_row['id']}.pdf")
    answer_breakdown = get_result_answers(result_row["id"])
    c = canvas.Canvas(report_path, pagesize=letter)
    c.setTitle(f"Interview Report - {g.user['name']}")
    c.setFont("Helvetica-Bold", 20)
    c.drawString(40, 760, "AI Interview Preparation Report")
    c.setFont("Helvetica", 12)
    c.drawString(40, 730, f"Candidate: {g.user['name']}")
    c.drawString(40, 710, f"Role: {result_row['role']}")
    c.drawString(40, 690, f"Difficulty: {result_row['difficulty']}")
    c.drawString(40, 670, f"Score: {result_row['score']}%")
    c.drawString(40, 650, f"Generated: {result_row['date']}")

    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, 620, "Feedback")
    c.setFont("Helvetica", 11)
    text = c.beginText(40, 600)
    text.textLines(str(result_row["feedback"] or "Good effort. Continue practicing.")[:1800])
    c.drawText(text)

    y = 540
    if answer_breakdown:
        c.showPage()
        y = 770
        c.setFont("Helvetica-Bold", 16)
        c.drawString(40, y, "Question-by-question transcript")
        y -= 30
        for i, item in enumerate(answer_breakdown, start=1):
            if y < 140:
                c.showPage()
                y = 770
            c.setFont("Helvetica-Bold", 11)
            c.drawString(40, y, f"Q{i}: {str(item.get('question') or '')[:95]}")
            y -= 16
            c.setFont("Helvetica", 10)
            c.drawString(50, y, f"Score: {item.get('score')}%")
            y -= 14

            c.setFont("Helvetica-Bold", 10)
            c.drawString(50, y, "Your answer:")
            y -= 13
            c.setFont("Helvetica", 9)
            your_text = c.beginText(50, y)
            your_text.textLines(str(item.get("user_answer") or "")[:400])
            c.drawText(your_text)
            y -= 13 * (str(item.get("user_answer") or "").count("\n") + 3)

            c.setFont("Helvetica-Bold", 10)
            c.drawString(50, y, "Ideal answer:")
            y -= 13
            c.setFont("Helvetica", 9)
            ideal_text = c.beginText(50, y)
            ideal_text.textLines(str(item.get("expected_answer") or "Not available")[:400])
            c.drawText(ideal_text)
            y -= 13 * (str(item.get("expected_answer") or "").count("\n") + 3)
            y -= 10

    c.save()

    return send_file(report_path, as_attachment=True, download_name=f"report_{result_row['id']}.pdf")


@app.route("/resume-analyzer", methods=["GET", "POST"])
@rate_limit(max_requests=10, window_seconds=60)
def resume_analyzer():
    if not g.user:
        return redirect(url_for("login"))

    if request.method == "POST":
        file = request.files.get("resume")
        if not file or file.filename == "":
            flash("Please upload a resume PDF.", "warning")
            return redirect(url_for("resume_analyzer"))
        if not file.filename.lower().endswith(".pdf"):
            flash("Please upload a PDF file.", "warning")
            return redirect(url_for("resume_analyzer"))

        filename = secure_filename(file.filename)
        file_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        file.save(file_path)

        reader = PdfReader(file_path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        skills = extract_skills(text)
        suggested_questions = generate_questions_from_skills(skills, 8)
        resume_score = score_resume(text, skills)
        session["resume_context"] = {
            "file": filename,
            "skills": skills,
            "questions": suggested_questions,
            "resume_text": text[:1200],
            "resume_score": resume_score,
        }
        save_resume_upload(g.user["id"], filename, skills, resume_score.get("score"))

        stats = get_dashboard_stats(g.user["id"])
        recent_results = get_results_for_user(g.user["id"], limit=5)
        return render_template(
            "dashboard.html",
            stats=stats,
            recent_results=recent_results,
            uploaded_resume=filename,
            resume_text=text[:1200],
            skills=skills,
            resume_score=resume_score,
            suggested_questions=suggested_questions,
            profile_view=True,
            resume_context=session.get("resume_context"),
            resume_versions=get_resume_uploads(g.user["id"]),
        )

    return redirect(url_for("dashboard"))


CODING_ROUND_TESTS = [([1, 2, 3], 6), ([5, 5], 10), ([10, -2], 8), ([], 0), ([100], 100)]


def _run_solution_sandboxed(code, tests, timeout_seconds=5):
    """Run the user's `solution` function against test cases in an isolated
    subprocess with a hard timeout, instead of exec()-ing in-process. This
    keeps a runaway or hostile submission (infinite loop, resource abuse)
    from affecting the main app process."""
    import json
    import subprocess
    import sys
    import tempfile

    harness = f'''
import json, sys

user_code = {code!r}
tests = {tests!r}

namespace = {{}}
try:
    exec(user_code, {{"__builtins__": __builtins__}}, namespace)
    if "solution" not in namespace:
        raise NameError("Please define a function named solution.")
    outputs = []
    passed = True
    for input_value, expected in tests:
        actual = namespace["solution"](input_value)
        outputs.append([input_value, actual, expected])
        if actual != expected:
            passed = False
    print(json.dumps({{"ok": True, "passed": passed, "outputs": outputs}}))
except Exception as exc:
    print(json.dumps({{"ok": False, "error": str(exc)}}))
'''
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(harness)
        script_path = f.name

    try:
        proc = subprocess.run(
            [sys.executable, script_path],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr or "The submission crashed.").strip()[:800]}
        try:
            return json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "error": "Could not parse the sandboxed run's output."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Execution timed out after {timeout_seconds}s (possible infinite loop)."}
    finally:
        try:
            os.remove(script_path)
        except OSError:
            pass


@app.route("/coding-round", methods=["GET", "POST"])
@rate_limit(max_requests=15, window_seconds=60)
def coding_round():
    if not g.user:
        return redirect(url_for("login"))

    result = None
    if request.method == "POST":
        code = request.form.get("code", "").strip()
        if not code:
            flash("Please provide Python code to run.", "warning")
            return redirect(url_for("coding_round"))
        if len(code) > 20000:
            flash("Submission is too long.", "warning")
            return redirect(url_for("coding_round"))

        outcome = _run_solution_sandboxed(code, CODING_ROUND_TESTS)
        if outcome.get("ok"):
            passed = outcome["passed"]
            result = {
                "passed": passed,
                "outputs": [tuple(row) for row in outcome["outputs"]],
                "feedback": "Great work. Your solution handled the test cases well." if passed else "Review the logic and test edge cases again.",
            }
        else:
            result = {
                "passed": False,
                "error": outcome.get("error", "Unknown error."),
                "feedback": "The code needs debugging. Check syntax or function structure.",
            }

    return render_template("coding_round.html", result=result)


@app.route("/learning-center")
def learning_center():
    if not g.user:
        return redirect(url_for("login"))

    stats = get_dashboard_stats(g.user["id"])
    improvements = [
        "Practice SQL joins and aggregations",
        "Improve structured storytelling in answers",
        "Review model evaluation and statistics basics",
    ]
    resources = generate_learning_resources(improvements)
    return render_template("learning_center.html", stats=stats, resources=resources, achievements=get_achievements(g.user["id"]))


@app.route("/analytics")
def analytics():
    if not g.user:
        return redirect(url_for("login"))

    stats = get_dashboard_stats(g.user["id"])
    recent_results = get_results_for_user(g.user["id"], limit=8)
    all_results = get_results_for_user(g.user["id"], limit=200)
    consistency = build_consistency_report(all_results)

    trend = get_score_trend(g.user["id"], limit=30)
    for row in consistency["by_role"]:
        row["peer_average"] = get_peer_average(row["key"]).get("average")

    return render_template(
        "analytics.html",
        stats=stats,
        recent_results=recent_results,
        consistency=consistency,
        trend=trend,
    )


def build_consistency_report(results):
    """Lightweight bias/consistency check: score spread by role and by difficulty."""
    import statistics

    by_role, by_difficulty = {}, {}
    for r in results:
        by_role.setdefault(r["role"], []).append(r["score"])
        by_difficulty.setdefault(r["difficulty"], []).append(r["score"])

    def summarize(groups):
        out = []
        for key, scores in groups.items():
            avg = round(sum(scores) / len(scores), 1)
            spread = round(statistics.pstdev(scores), 1) if len(scores) > 1 else 0.0
            out.append({"key": key, "count": len(scores), "average": avg, "spread": spread})
        return sorted(out, key=lambda x: -x["spread"])

    role_rows = summarize(by_role)
    difficulty_rows = summarize(by_difficulty)
    flagged = [row for row in role_rows if row["spread"] >= 20 and row["count"] >= 2]
    return {"by_role": role_rows, "by_difficulty": difficulty_rows, "flagged": flagged}


@app.route("/analytics/export.csv")
def export_analytics_csv():
    if not g.user:
        return redirect(url_for("login"))

    import csv
    import io

    results = get_results_for_user(g.user["id"], limit=1000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "role", "category", "difficulty", "score", "feedback", "date"])
    for r in results:
        writer.writerow([r["id"], r["role"], r.get("category", ""), r["difficulty"], r["score"], r.get("feedback", ""), r["date"]])

    output = buffer.getvalue().encode("utf-8")
    return app.response_class(
        output,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=interview_results_export.csv"},
    )


@app.route("/analytics/export.xlsx")
def export_analytics_xlsx():
    if not g.user:
        return redirect(url_for("login"))

    import io

    import pandas as pd

    results = get_results_for_user(g.user["id"], limit=1000)
    df = pd.DataFrame(
        [
            {
                "ID": r["id"],
                "Role": r["role"],
                "Category": r.get("category", ""),
                "Difficulty": r["difficulty"],
                "Score": r["score"],
                "Feedback": r.get("feedback", ""),
                "Date": r["date"],
            }
            for r in results
        ]
    )

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Results")
        if not df.empty:
            workbook = writer.book
            worksheet = writer.sheets["Results"]
            try:
                from openpyxl.chart import LineChart, Reference

                chart = LineChart()
                chart.title = "Score over time"
                chart.y_axis.title = "Score (%)"
                chart.x_axis.title = "Session"
                data = Reference(worksheet, min_col=5, min_row=1, max_row=len(df) + 1)
                chart.add_data(data, titles_from_data=True)
                worksheet.add_chart(chart, f"I2")
            except ImportError:
                pass

    buffer.seek(0)
    return send_file(
        buffer,
        as_attachment=True,
        download_name="interview_results_report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/certificate")
def certificate():
    if not g.user:
        return redirect(url_for("login"))

    stats = get_dashboard_stats(g.user["id"])
    if stats["total_interviews"] < 10:
        flash("Complete 10 interviews to unlock your progress certificate.", "info")
        return redirect(url_for("dashboard"))

    report_path = os.path.join(app.config["REPORTS_FOLDER"], f"certificate_{g.user['id']}.pdf")
    c = canvas.Canvas(report_path, pagesize=letter)
    c.setTitle(f"Certificate of Progress - {g.user['name']}")
    c.setFont("Helvetica-Bold", 26)
    c.drawCentredString(306, 680, "Certificate of Progress")
    c.setFont("Helvetica", 14)
    c.drawCentredString(306, 630, "AI Interview Preparation System")
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(306, 560, g.user["name"])
    c.setFont("Helvetica", 13)
    c.drawCentredString(306, 520, f"has completed {stats['total_interviews']} mock interview sessions")
    c.drawCentredString(306, 495, f"with an average score of {stats['average_score']}%")
    c.setFont("Helvetica-Oblique", 10)
    import datetime as _dt
    c.drawCentredString(306, 420, f"Generated {_dt.date.today().isoformat()}")
    c.save()

    return send_file(report_path, as_attachment=True, download_name="progress_certificate.pdf")


@app.route("/jobs")
def jobs():
    if not g.user:
        return redirect(url_for("login"))

    resume_skills = session.get("resume_context", {}).get("skills", [])
    stats = get_dashboard_stats(g.user["id"])
    job_matches = recommend_roles(resume_skills, stats.get("average_score", 0))
    listings = build_job_listings(job_matches)
    return render_template("jobs.html", listings=listings)


def build_job_listings(job_matches):
    """Build apply links to major job boards, pre-filtered by matched role."""
    import urllib.parse

    boards = [
        {"name": "LinkedIn", "url": "https://www.linkedin.com/jobs/search/?keywords={q}"},
        {"name": "Indeed", "url": "https://www.indeed.com/jobs?q={q}"},
        {"name": "Naukri", "url": "https://www.naukri.com/{q}-jobs"},
    ]
    listings = []
    for match in job_matches:
        role = match["role"]
        q_plus = urllib.parse.quote_plus(role)
        q_dash = role.lower().replace(" ", "-")
        apply_links = []
        for board in boards:
            url = board["url"].format(q=q_dash if board["name"] == "Naukri" else q_plus)
            apply_links.append({"name": board["name"], "url": url})
        listings.append({"role": role, "match": match["match"], "apply_links": apply_links})
    return listings


@app.route("/company-mode")
def company_mode():
    if not g.user:
        return redirect(url_for("login"))

    company_cards = [
        {"name": "Google", "focus": "Scalability and product sense"},
        {"name": "Microsoft", "focus": "System design and collaboration"},
        {"name": "Amazon", "focus": "Leadership principles and execution"},
        {"name": "TCS", "focus": "Delivery excellence and consulting"},
        {"name": "Infosys", "focus": "Client communication and ownership"},
        {"name": "Wipro", "focus": "Problem solving and teamwork"},
    ]
    return render_template("company_mode.html", company_cards=company_cards)


@app.route("/community")
def community():
    if not g.user:
        return redirect(url_for("login"))

    posts = [
        {"author": "Aisha", "topic": "How I prepared for data analyst rounds", "insight": "Focus on SQL, storytelling, and business context."},
        {"author": "Daniel", "topic": "My coding-round practice routine", "insight": "Write one problem a day and review edge cases."},
    ]
    return render_template("community.html", posts=posts)


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if not g.user:
        return redirect(url_for("login"))

    if request.method == "POST":
        action = request.form.get("action")
        if action == "preferences":
            q_count = request.form.get("questions_per_round", "4")
            try:
                q_count = max(1, min(100, int(q_count)))
            except ValueError:
                q_count = 4
            dark_mode = request.form.get("dark_mode") == "on"
            update_user_settings(g.user["id"], questions_per_round=q_count, theme="ocean", dark_mode=dark_mode)
            flash("Preferences updated.", "success")
        elif action == "api_key":
            api_key = request.form.get("api_key", "").strip()
            update_user_settings(g.user["id"], api_key=encrypt_value(api_key) if api_key else None)
            flash("API key saved.", "success")
        elif action == "goals":
            try:
                weekly_goal = max(1, min(50, int(request.form.get("weekly_goal", "5"))))
            except ValueError:
                weekly_goal = 5
            try:
                timer_seconds = max(0, min(1800, int(request.form.get("timer_seconds", "0") or 0)))
            except ValueError:
                timer_seconds = 0
            update_user_settings(g.user["id"], weekly_goal=weekly_goal, timer_seconds=timer_seconds)
            flash("Goals updated.", "success")
        elif action == "change_password":
            current_password = request.form.get("current_password", "")
            new_password = request.form.get("new_password", "")
            confirm_password = request.form.get("confirm_new_password", "")
            if not check_password_hash(g.user["password"], current_password):
                flash("Current password is incorrect.", "danger")
            elif not new_password or len(new_password) < 8:
                flash("New password must be at least 8 characters.", "danger")
            elif new_password != confirm_password:
                flash("New passwords do not match.", "danger")
            else:
                update_password(g.user["id"], generate_password_hash(new_password))
                flash("Password changed successfully.", "success")
        elif action == "delete_account":
            confirm_text = request.form.get("confirm_delete", "")
            if confirm_text != "DELETE":
                flash('Type "DELETE" to confirm account deletion.', "warning")
            else:
                delete_user_account(g.user["id"])
                session.clear()
                flash("Your account and all associated data have been deleted.", "info")
                return redirect(url_for("index"))
        return redirect(url_for("settings"))

    current_settings = get_user_settings(g.user["id"])
    return render_template("settings.html", current_settings=current_settings)




if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)
