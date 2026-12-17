# Run: python3 question_count.py   -> shows how many questions each chapter has (10+ = playable)
import sqlite3, os, app
app.init_db()
c = sqlite3.connect(app.DB)
for subject, name, n in c.execute("""SELECT ch.subject, ch.name, (SELECT COUNT(*) FROM questions q WHERE q.chapter_id=ch.id)
                                      FROM chapters ch ORDER BY ch.id"""):
    print(("OK   " if n >= 10 else "need ") + f"{n:3d}  {subject}: {name}")
