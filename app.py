# JEE Battle - challenge a friend on the same 10 questions. Flask + SQLite. No money involved.
import os, csv, random, secrets, sqlite3
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash
from data import CHAPTERS, QUESTIONS
from generator import all_questions

app = Flask(__name__)
BASE = os.path.dirname(os.path.abspath(__file__))
# Secret key: created once on first run and saved in a private file (not uploaded to GitHub)
_kf = os.path.join(BASE, ".secret_key")
if not os.path.exists(_kf):
    with open(_kf, "w") as f:
        f.write(secrets.token_hex(32))
app.secret_key = open(_kf).read().strip()
DB = os.path.join(BASE, "battle.db")
FMT = "%Y-%m-%d %H:%M:%S"
NUM_Q, GRACE_SECONDS = 10, 20                       # 10 questions per battle
SUBJECT_MINUTES = {"Physics": 30, "Chemistry": 30, "Maths": 45}   # time limit per subject
EXPIRE_HOURS, K, START_RATING = 24, 32, 1200        # friend has 24h; Elo K-factor


def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def now():
    return datetime.now().strftime(FMT)


def parse(s):
    return datetime.strptime(s, FMT)


def add_question(c, chapter, text, a, b, cc, d, correct, level="medium", solution=""):
    """Adds a question unless the same text already exists in that chapter (then it just refreshes level/solution)."""
    ch = c.execute("SELECT id FROM chapters WHERE name=?", (chapter,)).fetchone()
    if not ch:
        return
    level = (level or "medium").strip().lower()
    if level not in ("easy", "medium", "hard"):
        level = "medium"
    if c.execute("SELECT 1 FROM questions WHERE chapter_id=? AND text=?", (ch["id"], text)).fetchone():
        c.execute("UPDATE questions SET level=?, solution=? WHERE chapter_id=? AND text=?", (level, solution or "", ch["id"], text))
        return
    c.execute("INSERT INTO questions(chapter_id,text,a,b,c,d,correct,level,solution) VALUES (?,?,?,?,?,?,?,?,?)",
              (ch["id"], text, a, b, cc, d, correct, level, solution or ""))


def pick_questions(rows):
    """A shuffled mix for one battle: mostly easy and medium, at most 2 hard."""
    rows = list(rows); random.shuffle(rows)
    chosen = []
    for level, n in (("easy", 4), ("medium", 4), ("hard", 2)):
        chosen += [r["id"] for r in rows if (r["level"] or "medium") == level][:n]
    chosen += [r["id"] for r in rows if r["id"] not in chosen][:NUM_Q - len(chosen)]
    random.shuffle(chosen)
    return chosen[:NUM_Q]


def init_db():
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, password_hash TEXT,
        rating INTEGER DEFAULT 1200, wins INTEGER DEFAULT 0, losses INTEGER DEFAULT 0, draws INTEGER DEFAULT 0,
        streak INTEGER DEFAULT 0, best_streak INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS chapters(id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT, name TEXT);
    CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY AUTOINCREMENT, chapter_id INTEGER,
        text TEXT, a TEXT, b TEXT, c TEXT, d TEXT, correct TEXT, level TEXT DEFAULT 'medium', solution TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS battles(id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, chapter_id INTEGER,
        challenger_id INTEGER, opponent_id INTEGER, question_ids TEXT, created_at TEXT, expires_at TEXT,
        status TEXT DEFAULT 'open', winner_id INTEGER, c_delta INTEGER, o_delta INTEGER);   -- open / done / expired
    CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY AUTOINCREMENT, battle_id INTEGER, user_id INTEGER,
        started_at TEXT, finished_at TEXT, score INTEGER, seconds INTEGER, timed_out INTEGER DEFAULT 0);
    """)
    for col in ("level TEXT DEFAULT 'medium'", "solution TEXT DEFAULT ''"):      # upgrades an older battle.db
        try:
            c.execute("ALTER TABLE questions ADD COLUMN " + col)
        except sqlite3.OperationalError:
            pass
    for subject, names in CHAPTERS.items():
        for n in names:
            if not c.execute("SELECT 1 FROM chapters WHERE name=?", (n,)).fetchone():
                c.execute("INSERT INTO chapters(subject,name) VALUES (?,?)", (subject, n))
    for q in QUESTIONS:
        add_question(c, *q)
    for q in all_questions():                           # auto-generated questions (see generator.py)
        add_question(c, *q)
    path = os.path.join(BASE, "questions.csv")          # extra questions can be dropped into this CSV file
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                ans = (r.get("correct") or "").strip().upper()
                if len(ans) == 1 and ans in "ABCD":
                    add_question(c, r["chapter"].strip(), r["question"], r["a"], r["b"], r["c"], r["d"], ans, r.get("level"), r.get("solution"))
    c.commit(); c.close()


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" in session:
            c = db(); ok = c.execute("SELECT 1 FROM users WHERE id=?", (session["user_id"],)).fetchone(); c.close()
            if ok:
                return f(*args, **kwargs)
            session.clear()
        session["next"] = request.path          # after login, come back to the challenge link
        return redirect(url_for("login"))
    return wrapper


def expire_old(c):
    c.execute("UPDATE battles SET status='expired' WHERE status='open' AND expires_at < ?", (now(),))
    c.commit()


def resolve(c, bid):
    """When both players have finished: decide the winner and update Elo ratings."""
    b = c.execute("SELECT * FROM battles WHERE id=?", (bid,)).fetchone()
    if b["status"] != "open" or not b["opponent_id"]:
        return
    at = {r["user_id"]: r for r in c.execute("SELECT * FROM attempts WHERE battle_id=? AND finished_at IS NOT NULL", (bid,))}
    if len(at) < 2:
        return
    a, o = at[b["challenger_id"]], at[b["opponent_id"]]
    # higher score wins; same score -> less time wins; otherwise draw
    if a["score"] != o["score"]:
        res = 1 if a["score"] > o["score"] else 0
    elif a["seconds"] != o["seconds"]:
        res = 1 if a["seconds"] < o["seconds"] else 0
    else:
        res = 0.5
    uc = c.execute("SELECT * FROM users WHERE id=?", (b["challenger_id"],)).fetchone()
    uo = c.execute("SELECT * FROM users WHERE id=?", (b["opponent_id"],)).fetchone()
    exp = 1 / (1 + 10 ** ((uo["rating"] - uc["rating"]) / 400))     # Elo: expected result of the challenger
    dc = round(K * (res - exp)); do = -dc
    for u, delta, r in ((uc, dc, res), (uo, do, 1 - res)):
        w, l, d, s = u["wins"], u["losses"], u["draws"], u["streak"]
        if r == 1: w += 1; s += 1
        elif r == 0: l += 1; s = 0
        else: d += 1
        c.execute("UPDATE users SET rating=?, wins=?, losses=?, draws=?, streak=?, best_streak=? WHERE id=?",
                  (u["rating"] + delta, w, l, d, s, max(s, u["best_streak"]), u["id"]))
    winner = uc["id"] if res == 1 else uo["id"] if res == 0 else None
    c.execute("UPDATE battles SET status='done', winner_id=?, c_delta=?, o_delta=? WHERE id=?", (winner, dc, do, bid))
    c.commit()


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name, pw = request.form["username"].strip(), request.form["password"]
        if len(name) < 3 or len(pw) < 4 or not name.replace("_", "").isalnum():
            flash("Username: 3+ letters/numbers/underscore. Password: 4+ characters. Don't use your real name.")
        else:
            c = db()
            try:
                c.execute("INSERT INTO users(username,password_hash) VALUES (?,?)",
                          (name, generate_password_hash(pw, method="pbkdf2:sha256")))
                c.commit(); flash("Account created. Please login.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That username is taken.")
            finally:
                c.close()
    return render_template("auth.html", title="Register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        c = db(); u = c.execute("SELECT * FROM users WHERE username=?", (request.form["username"].strip(),)).fetchone(); c.close()
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session["user_id"] = u["id"]
            return redirect(session.pop("next", None) or url_for("home"))
        flash("Wrong username or password.")
    return render_template("auth.html", title="Login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def home():
    uid = session["user_id"]
    c = db(); expire_old(c)
    user = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    rows = c.execute("""SELECT b.*, ch.name AS chapter, uc.username AS cname, uo.username AS oname FROM battles b
        JOIN chapters ch ON ch.id=b.chapter_id JOIN users uc ON uc.id=b.challenger_id
        LEFT JOIN users uo ON uo.id=b.opponent_id WHERE b.challenger_id=? OR b.opponent_id=?
        ORDER BY b.id DESC LIMIT 15""", (uid, uid)).fetchall()
    c.close()
    battles = []
    for b in rows:
        other = (b["oname"] or "waiting for a friend") if b["challenger_id"] == uid else b["cname"]
        if b["status"] == "done":
            label = "Draw" if b["winner_id"] is None else "Won" if b["winner_id"] == uid else "Lost"
        else:
            label = "Expired" if b["status"] == "expired" else "In progress"
        battles.append({"code": b["code"], "chapter": b["chapter"], "other": other, "label": label})
    return render_template("home.html", user=user, battles=battles)


@app.route("/new")
@login_required
def new_battle():
    return render_template("subjects.html", subjects=SUBJECT_MINUTES)


@app.route("/new/<subject>", methods=["GET", "POST"])
@login_required
def new_subject(subject):
    if subject not in SUBJECT_MINUTES:
        abort(404)
    c = db()
    if request.method == "POST":
        cid = int(request.form["chapter_id"])
        rows = c.execute("""SELECT q.id, q.level FROM questions q JOIN chapters ch ON ch.id=q.chapter_id
                            WHERE q.chapter_id=? AND ch.subject=?""", (cid, subject)).fetchall()
        if len(rows) < NUM_Q:
            flash("That chapter doesn't have enough questions yet."); c.close()
            return redirect(url_for("new_subject", subject=subject))
        code = secrets.token_hex(3).upper()
        picked = pick_questions(rows)                    # shuffled mix; both players get exactly these 10, in this order
        exp = (datetime.now() + timedelta(hours=EXPIRE_HOURS)).strftime(FMT)
        c.execute("""INSERT INTO battles(code,chapter_id,challenger_id,question_ids,created_at,expires_at)
                     VALUES (?,?,?,?,?,?)""", (code, cid, session["user_id"], ",".join(map(str, picked)), now(), exp))
        c.commit(); c.close()
        return redirect(url_for("battle", code=code))
    rows = c.execute("""SELECT ch.*, (SELECT COUNT(*) FROM questions q WHERE q.chapter_id=ch.id) AS qcount
                        FROM chapters ch WHERE ch.subject=? ORDER BY ch.id""", (subject,)).fetchall()
    c.close()
    chapters = [ch for ch in rows if ch["qcount"] >= NUM_Q]      # only chapters with enough questions are listed
    return render_template("chapters.html", subject=subject, minutes=SUBJECT_MINUTES[subject], chapters=chapters, NUM_Q=NUM_Q)


def load_battle(c, code):
    b = c.execute("""SELECT b.*, ch.name AS chapter, ch.subject, uc.username AS cname, uo.username AS oname FROM battles b
        JOIN chapters ch ON ch.id=b.chapter_id JOIN users uc ON uc.id=b.challenger_id
        LEFT JOIN users uo ON uo.id=b.opponent_id WHERE b.code=?""", (code,)).fetchone()
    if not b:
        abort(404)
    return b


@app.route("/b/<code>")
@login_required
def battle(code):
    uid = session["user_id"]
    c = db(); expire_old(c)
    b = load_battle(c, code)
    role = "challenger" if uid == b["challenger_id"] else "opponent" if uid == b["opponent_id"] else "visitor"
    mine = c.execute("SELECT * FROM attempts WHERE battle_id=? AND user_id=?", (b["id"], uid)).fetchone()
    other_id = b["opponent_id"] if role == "challenger" else b["challenger_id"]
    theirs = c.execute("SELECT * FROM attempts WHERE battle_id=? AND user_id=?", (b["id"], other_id)).fetchone() if other_id else None
    review = []
    if b["status"] == "done":                            # answers are shown only after the battle ends
        review = [c.execute("SELECT * FROM questions WHERE id=?", (q,)).fetchone() for q in b["question_ids"].split(",")]
    c.close()
    my_done = bool(mine and mine["finished_at"])
    return render_template("battle.html", b=b, role=role, mine=mine, theirs=theirs, review=review, my_done=my_done,
                           their_done=bool(theirs and theirs["finished_at"]), link=request.host_url + "b/" + code,
                           my_delta=(b["c_delta"] if role == "challenger" else b["o_delta"]), NUM_Q=NUM_Q,
                           TEST_MINUTES=SUBJECT_MINUTES[b["subject"]], EXPIRE_HOURS=EXPIRE_HOURS)


@app.route("/b/<code>/accept", methods=["POST"])
@login_required
def accept(code):
    c = db(); b = load_battle(c, code)
    if b["status"] == "open" and not b["opponent_id"] and b["challenger_id"] != session["user_id"]:
        c.execute("UPDATE battles SET opponent_id=? WHERE id=?", (session["user_id"], b["id"]))
        c.commit(); flash("Challenge accepted! Play your side before the battle expires.")
    c.close()
    return redirect(url_for("battle", code=code))


@app.route("/b/<code>/play", methods=["POST"])
@login_required
def play(code):
    uid = session["user_id"]
    c = db(); b = load_battle(c, code)
    if b["status"] != "open" or uid not in (b["challenger_id"], b["opponent_id"]):
        c.close(); return redirect(url_for("battle", code=code))
    at = c.execute("SELECT id FROM attempts WHERE battle_id=? AND user_id=?", (b["id"], uid)).fetchone()
    if at:
        aid = at["id"]                                   # already started: resume, the timer keeps running
    else:
        aid = c.execute("INSERT INTO attempts(battle_id,user_id,started_at) VALUES (?,?,?)", (b["id"], uid, now())).lastrowid
        c.commit()
    c.close()
    return redirect(url_for("attempt", aid=aid))


@app.route("/attempt/<int:aid>", methods=["GET", "POST"])
@login_required
def attempt(aid):
    c = db()
    at = c.execute("SELECT * FROM attempts WHERE id=? AND user_id=?", (aid, session["user_id"])).fetchone()
    if not at:
        c.close(); return redirect(url_for("home"))
    b = c.execute("SELECT * FROM battles WHERE id=?", (at["battle_id"],)).fetchone()
    if at["finished_at"]:
        c.close(); return redirect(url_for("battle", code=b["code"]))
    qids = b["question_ids"].split(",")
    subject = c.execute("SELECT subject FROM chapters WHERE id=?", (b["chapter_id"],)).fetchone()["subject"]
    minutes = SUBJECT_MINUTES[subject]                   # Maths 45 min, Physics/Chemistry 30 min
    started = parse(at["started_at"])
    deadline = started + timedelta(minutes=minutes)
    if request.method == "POST":
        elapsed = int((datetime.now() - started).total_seconds())
        late = datetime.now() > deadline + timedelta(seconds=GRACE_SECONDS)      # the SERVER checks the time
        score = 0
        if not late:
            for q in qids:
                row = c.execute("SELECT correct FROM questions WHERE id=?", (q,)).fetchone()
                if request.form.get("q" + q) == row["correct"]:
                    score += 1
        seconds = minutes * 60 if late else min(elapsed, minutes * 60)
        c.execute("UPDATE attempts SET finished_at=?, score=?, seconds=?, timed_out=? WHERE id=?",
                  (now(), score, seconds, int(late), aid))
        c.commit()
        resolve(c, b["id"])
        c.close()
        return redirect(url_for("battle", code=b["code"]))
    questions = [c.execute("SELECT * FROM questions WHERE id=?", (q,)).fetchone() for q in qids]
    c.close()
    return render_template("test.html", questions=questions, remaining=max(0, int((deadline - datetime.now()).total_seconds())))


@app.route("/leaderboard")
@login_required
def leaderboard():
    c = db()
    users = c.execute("SELECT * FROM users WHERE wins+losses+draws > 0 ORDER BY rating DESC, wins DESC LIMIT 25").fetchall()
    c.close()
    return render_template("leaderboard.html", users=users)


@app.template_filter("mmss")
def mmss(s):
    return "%02d:%02d" % (s // 60, s % 60)


init_db()
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=False)
