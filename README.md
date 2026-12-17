# JEE Battle
Challenge a friend: you both solve the same 10 questions in 30 minutes (not at the same time). Higher score wins, same score -> faster time wins. Winner gains Elo rating, wins build a streak. No money involved.

## Run (Mac)
    cd jee_battle
    pip3 install flask
    python3 app.py       -> http://127.0.0.1:5001
Challenge links only open for friends if the site is reachable: use the same WiFi (http://YOUR-IP:5001), or
`cloudflared tunnel --url http://localhost:5001` for a public link, or host it on PythonAnywhere.
The secret key is created automatically on first run (.secret_key), so nothing to edit.

## Add questions
Put rows in questions.csv (chapter,question,a,b,c,d,correct,level,solution) or add lines in data.py, then restart. Duplicates are skipped.
A chapter needs 10+ questions to be playable; 30+ is better so battles don't repeat.

## Files
app.py (all logic) | data.py (chapters + starter questions) | questions.csv (extra questions) | templates/ | static/style.css | battle.db (auto-created)

## Viva Q&A
- Tables? users (rating, wins, streak), chapters, questions, battles (code, both players, 10 question ids, status), attempts (score, seconds).
- How is it fair? Both players get the same 10 questions in the same order, saved in the battle row.
- Why not real-time? Asynchronous: a friend has 24h, so nobody waits for an opponent to be online.
- How is the winner decided? resolve(): higher score, then less time, else draw.
- What is Elo? expected = 1/(1+10^((opp-me)/400)); change = K*(result-expected). Beating a stronger player gives more points. K=32.
- How is the timer secured? started_at is stored on the server; late submissions score 0. JS only displays the countdown.
- What does the challenge link do? /b/<code> opens the battle; the friend logs in, accepts and plays. After login the user is sent back to the link (session["next"]).
- Why hide the opponent's result and answers? So the second player can't copy; shown only when the battle is done.
- Passwords? Hashed with pbkdf2:sha256. Usernames are handles, not real names.
- Expiry? Open battles older than 24h become 'expired' with no rating change.

## Subjects, chapters and time
Challenge a friend -> Physics / Chemistry / Maths -> chapter list -> Challenge.
Physics and Chemistry: 10 questions, 30 minutes. Maths: 10 questions, 45 minutes.
All JEE Main chapters are in data.py. A chapter shows up in the list as soon as it has 10+ questions, so there is never a "coming soon" label.
Run `python3 question_count.py` to see which chapters still need questions.

## Question bank note
Questions here are original JEE-style practice questions. Old JEE papers belong to NTA and coaching websites, so do not copy-paste papers from Google
into a public site. Type your own questions in questions.csv (chapter,question,a,b,c,d,correct,level,solution) or ask for more batches.

## Difficulty mix and solutions
Each question has a level (easy / medium / hard) and a solution. A battle picks a shuffled mix: up to 4 easy, 4 medium and 2 hard questions.
Solutions are shown only after BOTH players have finished, so nobody can pass answers to the second player.
In questions.csv, `level` and `solution` are optional columns.

## Auto-generated questions (generator.py)
Most chapters get their questions from generator.py. It makes JEE-style questions with random numbers, and the answer is COMPUTED by the code,
so it is always correct. Fact-based chapters (organic, inorganic, practical) use fact lists written in the same file.
A chapter shows about 30 questions, and each battle picks a different shuffled 10 (mostly easy and medium).
To add more: add a template function in generator.py, or add rows to questions.csv.
