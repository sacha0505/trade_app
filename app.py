from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'users.db')

app = Flask(__name__)
app.secret_key = 'une_clé_secrète_très_longue_et_sécurisée'  # Obligatoire pour les sessions

# --- Initialisation de la base de données ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT,
        balance REAL DEFAULT 10000
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS positions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        asset TEXT,
        type TEXT,
        amount REAL,
        leverage INTEGER,
        entry_price REAL,
        stop_loss REAL,
        take_profit REAL,
        pnl REAL DEFAULT 0,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )''')
    conn.commit()
    conn.close()

def reset_db():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    init_db()

# --- Routes principales ---
@app.route('/')
def index():
    return render_template('index.html', message='')

@app.route('/register', methods=['POST'])
def register():
    username = request.form['username']
    password = request.form['password']
    hashed_pw = generate_password_hash(password)
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('INSERT INTO users (username, password) VALUES (?, ?)', (username, hashed_pw))
        conn.commit()
        return render_template('index.html', message='✅ Compte créé avec succès. Vous pouvez vous connecter.')
    except sqlite3.IntegrityError:
        return render_template('index.html', message='⚠️ Nom d’utilisateur déjà pris.')
    finally:
        conn.close()

@app.route('/login', methods=['POST'])
def login():
    username = request.form['username']
    password = request.form['password']
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('SELECT password FROM users WHERE username = ?', (username,))
    result = c.fetchone()
    conn.close()
    if result and check_password_hash(result[0], password):
        session['username'] = username
        return redirect(url_for('dashboard'))
    else:
        return render_template('index.html', message='❌ Identifiants incorrects.')

@app.route('/dashboard')
def dashboard():
    if 'username' not in session:
        return redirect(url_for('index'))
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('SELECT id, balance FROM users WHERE username = ?', (session['username'],))
    user = c.fetchone()
    if not user:
        return redirect(url_for('logout'))
    user_id, balance = user
    c.execute('SELECT asset, type, amount, leverage, entry_price, stop_loss, take_profit, pnl FROM positions WHERE user_id = ?', (user_id,))
    positions = c.fetchall()
    conn.close()
    return render_template('dashboard.html', username=session['username'], balance=balance, positions=positions)

@app.route('/logout')
def logout():
    session.pop('username', None)
    return redirect(url_for('index'))

# --- API Utilisateur et Positions ---
@app.route('/api/user')
def api_user():
    if 'username' not in session:
        return {'error': 'Unauthorized'}, 401
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('SELECT id, balance FROM users WHERE username = ?', (session['username'],))
    user = c.fetchone()
    if not user:
        return {'error': 'Utilisateur non trouvé'}, 404
    user_id, balance = user
    c.execute('SELECT id, asset, type, amount, leverage, entry_price, stop_loss, take_profit, pnl FROM positions WHERE user_id = ?', (user_id,))
    positions = [
        dict(zip(['id', 'asset', 'type', 'amount', 'leverage', 'entry_price', 'stop_loss', 'take_profit', 'pnl'], row))
        for row in c.fetchall()
    ]
    conn.close()
    return {
        'balance': balance,
        'positions': positions
    }

@app.route('/api/positions')
def get_positions():
    if 'username' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('SELECT id FROM users WHERE username = ?', (session['username'],))
    result = c.fetchone()
    if not result:
        conn.close()
        return jsonify({'error': 'Utilisateur non trouvé'}), 404
    user_id = result[0]
    c.execute('''
        SELECT id, asset, type, amount, leverage, entry_price, stop_loss, take_profit
        FROM positions WHERE user_id = ?
    ''', (user_id,))
    rows = c.fetchall()
    conn.close()
    positions = []
    for row in rows:
        positions.append({
            'id': row[0],
            'asset': row[1],
            'type': row[2],
            'amount': row[3],
            'leverage': row[4],
            'entryPrice': row[5],
            'stopLoss': row[6],
            'takeProfit': row[7]
        })
    return jsonify({"positions": positions})

# --- API Trade (uniquement actions cotées) ---
@app.route('/api/trade', methods=['POST'])
def api_trade():
    if 'username' not in session:
        return {'error': 'Unauthorized'}, 401
    data = request.json
    asset = data['asset']
    # Limiter aux actions cotées (exemple : AAPL, GOOGL, TSLA)
    allowed_assets = ['AAPL', 'GOOGL', 'TSLA', 'MSFT', 'AMZN', 'META', 'NFLX']
    if asset not in allowed_assets:
        return {'error': 'Actif non autorisé'}, 400
    type_ = data['type']
    amount = float(data['amount'])
    leverage = int(data['leverage'])
    entry_price = float(data['entry_price'])
    stop_loss = data.get('stop_loss')
    take_profit = data.get('take_profit')
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, balance FROM users WHERE username = ?", (session['username'],))
    user = c.fetchone()
    if not user:
        conn.close()
        return {'error': 'Utilisateur non trouvé'}, 404
    user_id, balance = user
    if amount > balance:
        conn.close()
        return {'error': 'Fonds insuffisants'}, 400
    # Enregistrer la position
    c.execute('''
        INSERT INTO positions (user_id, asset, type, amount, leverage, entry_price, stop_loss, take_profit)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (user_id, asset, type_, amount, leverage, entry_price, stop_loss, take_profit))
    # Déduire du solde
    c.execute('UPDATE users SET balance = balance - ? WHERE id = ?', (amount, user_id))
    conn.commit()
    conn.close()
    return {'message': 'Trade enregistré avec succès'}

# --- API Yahoo Finance (actions uniquement) ---
@app.route("/api/price/<symbol>")
def get_price(symbol):
    # Limiter aux actions cotées
    allowed_assets = ['AAPL', 'GOOGL', 'TSLA', 'MSFT', 'AMZN', 'META', 'NFLX']
    if symbol not in allowed_assets:
        return jsonify({"error": "Actif non autorisé"}), 400
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    res = requests.get(url)
    data = res.json()
    try:
        price = data["chart"]["result"][0]["meta"]["regularMarketPrice"]
        return jsonify({"price": price})
    except:
        return jsonify({"error": "Erreur récupération prix"}), 500

@app.route('/api/close_position', methods=['POST'])
def close_position():
    if 'username' not in session:
        return {'error': 'Unauthorized'}, 401
    data = request.json
    position_id = data.get('position_id')
    pnl = float(data.get('pnl', 0))
    if position_id is None:
        return {'error': 'ID de position manquant'}, 400
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # Vérifier que la position appartient bien à l'utilisateur
    c.execute('SELECT user_id, amount FROM positions WHERE id = ?', (position_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        return {'error': 'Position non trouvée'}, 404
    user_id, amount = row
    # Vérifier que l'utilisateur courant est bien le propriétaire
    c.execute('SELECT id FROM users WHERE username = ?', (session['username'],))
    user_row = c.fetchone()
    if not user_row or user_row[0] != user_id:
        conn.close()
        return {'error': 'Accès interdit'}, 403
    # Créditer le solde (montant initial + pnl)
    c.execute('UPDATE users SET balance = balance + ? WHERE id = ?', (amount + pnl, user_id))
    # Supprimer la position
    c.execute('DELETE FROM positions WHERE id = ?', (position_id,))
    conn.commit()
    conn.close()
    return {'message': 'Position clôturée avec succès'}

if __name__ == '__main__':
    init_db()
    app.run()