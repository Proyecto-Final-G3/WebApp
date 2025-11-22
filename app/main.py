import io
from flask import Flask, render_template, request, redirect, url_for, session, send_file
import os, psycopg2, requests
from werkzeug.security import generate_password_hash, check_password_hash
from fpdf import FPDF


def get_db_conn():
    return psycopg2.connect(
        host=os.environ.get('DB_HOST','db_web'),
        dbname=os.environ.get('DB_NAME','webdb'),
        user=os.environ.get('DB_USER','webuser'),
        password=os.environ.get('DB_PASS','webpass')
    )

app = Flask(__name__, template_folder='templates')
app.secret_key = os.environ.get('SECRET_KEY','dev-secret')
API_URL = os.environ.get('API_URL','http://api:8000')


# ------------------------------
# INDEX
# ------------------------------
@app.route('/')
def index():
    if 'user' in session:
        return redirect(url_for('dashboard'))
    return render_template('index.html')


# ------------------------------
# REGISTER
# ------------------------------
@app.route('/register', methods=['GET','POST'])
def register():
    error = None

    if request.method=='POST':
        username = request.form['username']
        password = request.form['password']
        ph = generate_password_hash(password)

        conn = get_db_conn(); cur = conn.cursor()
        try:
            cur.execute('INSERT INTO users (username, password) VALUES (%s,%s)', (username, ph))
            conn.commit()
        except Exception:
            conn.rollback()
            error = "No se pudo crear el usuario (posiblemente ya existe)."
            cur.close(); conn.close()
            return render_template('register.html', error=error)

        cur.close(); conn.close()
        return redirect(url_for('login'))

    return render_template('register.html', error=error)


# ------------------------------
# LOGIN
# ------------------------------
@app.route('/login', methods=['GET','POST'])
def login():
    error = None

    if request.method=='POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_db_conn(); cur = conn.cursor()
        cur.execute('SELECT password FROM users WHERE username=%s', (username,))
        row = cur.fetchone()
        cur.close(); conn.close()

        if not row or not check_password_hash(row[0], password):
            error = "Credenciales inválidas"
            return render_template('login.html', error=error)

        session['user']=username
        return redirect(url_for('dashboard'))

    return render_template('login.html', error=error)


# ------------------------------
# LOGOUT
# ------------------------------
@app.route('/logout')
def logout():
    session.pop('user', None)
    return redirect(url_for('index'))


# ------------------------------
# DASHBOARD
# ------------------------------
@app.route('/dashboard')
def dashboard():
    if 'user' not in session:
        return redirect(url_for('login'))

    try:
        r_summary = requests.get(f'{API_URL}/summary?user={session["user"]}').json()
        r_tx = requests.get(f'{API_URL}/transactions?user={session["user"]}').json()
    except Exception:
        r_summary = {'income_total':0,'expense_total':0,'by_category':[]}
        r_tx = []

    return render_template(
        'dashboard.html',
        summary=r_summary,
        transactions=r_tx,
        user=session['user']
    )


# ------------------------------
# CATEGORIES
# ------------------------------
@app.route('/categories', methods=['GET','POST'])
def categories():
    if 'user' not in session:
        return redirect(url_for('login'))

    conn = get_db_conn(); cur = conn.cursor()

    if request.method=='POST':
        name = request.form['name']
        cur.execute(
            'INSERT INTO categories (username, name) VALUES (%s,%s)',
            (session['user'], name)
        )
        conn.commit()

    cur.execute('SELECT id, name FROM categories WHERE username=%s', (session['user'],))
    cats = cur.fetchall()
    cur.close(); conn.close()

    return render_template('categories.html', categories=cats)


# ------------------------------
# BUDGETS
# ------------------------------
@app.route('/budgets', methods=['GET','POST'])
def budgets():
    if 'user' not in session:
        return redirect(url_for('login'))

    conn = get_db_conn(); cur = conn.cursor()

    if request.method == 'POST':
        category_id = request.form['category']
        amount = request.form['amount']

        cur.execute(
            "SELECT id FROM budgets WHERE username=%s AND category_id=%s",
            (session['user'], category_id)
        )
        exists = cur.fetchone()

        if not exists:
            cur.execute(
                "INSERT INTO budgets (username, category_id, amount) VALUES (%s,%s,%s)",
                (session['user'], category_id, amount)
            )
            conn.commit()

    cur.execute("SELECT id, name FROM categories WHERE username=%s", (session['user'],))
    categories = cur.fetchall()

    cur.execute("""
        SELECT b.id, c.name, b.amount
        FROM budgets b
        JOIN categories c ON b.category_id = c.id
        WHERE b.username=%s
    """, (session['user'],))
    budgets = cur.fetchall()

    cur.close(); conn.close()

    return render_template("budgets.html", categories=categories, budgets=budgets)


# ------------------------------
# EXPORT PDF
# ------------------------------
@app.route('/export')
def export():
    if 'user' not in session:
        return redirect(url_for('login'))

    try:
        r = requests.get(f'{API_URL}/transactions', params={'user': session['user']}, timeout=10)
        rows = r.json()
    except:
        rows = []

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Arial", size=14)
    pdf.cell(0, 10, f"Reporte - Usuario: {session['user']}", ln=True)
    pdf.ln(4)
    pdf.set_font("Arial", size=10)

    pdf.cell(30, 8, "Fecha", border=1)
    pdf.cell(30, 8, "Tipo", border=1)
    pdf.cell(60, 8, "Categoria", border=1)
    pdf.cell(30, 8, "Monto", border=1, align='R')
    pdf.cell(40, 8, "Descripcion", border=1)
    pdf.ln()

    for rtx in rows:
        pdf.cell(30, 8, (rtx.get('date','')[:10]), border=1)
        pdf.cell(30, 8, rtx.get('type',''), border=1)
        pdf.cell(60, 8, (rtx.get('category',''))[:50], border=1)
        pdf.cell(30, 8, f"{rtx.get('amount',0):.2f}", border=1, align='R')
        pdf.cell(40, 8, (rtx.get('description',''))[:60], border=1)
        pdf.ln()

    buf = io.BytesIO()
    pdf.output(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name=f"report_{session['user']}.pdf",
                     mimetype='application/pdf')


# ------------------------------
# TRANSACTIONS
# ------------------------------
@app.route('/transactions')
def transactions():
    if 'user' not in session:
        return redirect(url_for('login'))

    conn = get_db_conn(); cur = conn.cursor()
    cur.execute("SELECT id, name FROM categories WHERE username=%s", (session['user'],))
    categories = cur.fetchall()
    cur.close(); conn.close()

    try:
        r = requests.get(f'{API_URL}/transactions', params={'user': session['user']})
        txs = r.json()
    except:
        txs = []

    return render_template('transactions.html', transactions=txs, categories=categories)


@app.route('/add_transaction', methods=['POST'])
def add_transaction():
    if 'user' not in session:
        return redirect(url_for('login'))

    payload = {
        "user": session['user'],
        "date": request.form.get('date'),
        "type": request.form.get('type'),
        "category": request.form.get('category'),
        "amount": float(request.form.get('amount') or 0),
        "description": request.form.get('description') or ''
    }

    try:
        requests.post(f'{API_URL}/transactions', json=payload, timeout=5)
    except:
        pass

    return redirect(url_for('transactions'))


# ------------------------------
# RESET
# ------------------------------
@app.route('/reset')
def reset():
    if 'user' not in session:
        return redirect(url_for('login'))

    user = session['user']

    conn = get_db_conn(); cur = conn.cursor()
    cur.execute("DELETE FROM budgets WHERE username=%s", (user,))
    cur.execute("DELETE FROM categories WHERE username=%s", (user,))
    conn.commit()
    cur.close(); conn.close()

    try:
        requests.delete(f"{API_URL}/reset", params={"user": user})
    except:
        pass

    return redirect(url_for('dashboard'))


# ------------------------------
# EDIT TRANSACTION
# ------------------------------
@app.route('/edit_transaction/<int:id>')
def edit_transaction(id):
    if 'user' not in session:
        return redirect(url_for('login'))

    r = requests.get(f"{API_URL}/transactions", params={"user": session["user"]})
    data = r.json()
    tx = next((t for t in data if t["id"] == id), None)

    conn = get_db_conn(); cur = conn.cursor()
    cur.execute("SELECT name FROM categories WHERE username=%s", (session["user"],))
    categories = [c[0] for c in cur.fetchall()]
    cur.close(); conn.close()

    return render_template("edit_transaction.html", tx=tx, categories=categories)


@app.route('/update_transaction', methods=['POST'])
def update_transaction():
    id = request.form['id']
    payload = {
        "date": request.form["date"],
        "type": request.form["type"],
        "category": request.form["category"],
        "amount": float(request.form["amount"]),
        "description": request.form["description"]
    }

    requests.put(f"{API_URL}/transactions/{id}", json=payload)
    return redirect(url_for('transactions'))


# ------------------------------
# EDIT CATEGORY
# ------------------------------
@app.route('/edit_category/<int:id>')
def edit_category(id):
    if 'user' not in session:
        return redirect(url_for('login'))

    conn = get_db_conn(); cur = conn.cursor()
    cur.execute("SELECT id, name FROM categories WHERE id=%s AND username=%s", (id, session['user']))
    cat = cur.fetchone()
    cur.close(); conn.close()

    return render_template("edit_category.html", cat=cat)


@app.route('/update_category', methods=['POST'])
def update_category():
    id = request.form['id']
    name = request.form['name']

    conn = get_db_conn(); cur = conn.cursor()
    cur.execute("UPDATE categories SET name=%s WHERE id=%s", (name, id))
    conn.commit()
    cur.close(); conn.close()

    return redirect('/categories')


# ------------------------------
# EDIT BUDGET
# ------------------------------
@app.route('/edit_budget/<int:id>')
def edit_budget(id):
    if 'user' not in session:
        return redirect(url_for('login'))

    conn = get_db_conn(); cur = conn.cursor()
    cur.execute("""
        SELECT id, category_id, amount 
        FROM budgets 
        WHERE id=%s AND username=%s
    """, (id, session['user']))
    budget = cur.fetchone()

    cur.execute("SELECT id, name FROM categories WHERE username=%s", (session['user'],))
    categories = cur.fetchall()

    cur.close(); conn.close()

    return render_template("edit_budget.html", budget=budget, categories=categories)


@app.route('/update_budget', methods=['POST'])
def update_budget():
    id = request.form['id']
    category_id = request.form['category']
    amount = request.form['amount']

    conn = get_db_conn(); cur = conn.cursor()
    cur.execute("""
        UPDATE budgets
        SET category_id=%s, amount=%s
        WHERE id=%s AND username=%s
    """, (category_id, amount, id, session['user']))
    conn.commit()
    cur.close(); conn.close()

    return redirect('/budgets')
