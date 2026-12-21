# -*- coding: utf-8 -*-
import telebot
import subprocess
import os
import zipfile
import tempfile
import shutil
from telebot import types
import time
from datetime import datetime, timedelta
import logging
import psutil
import sqlite3
import threading
import re
import sys
import atexit
import requests

# --- Flask Keep Alive ---
import socket as _socket
from flask import Flask
from threading import Thread

app = Flask('')

# Silence Werkzeug's startup/request logs
import logging as _logging
_logging.getLogger('werkzeug').setLevel(_logging.ERROR)

@app.route('/')
def home():
    return "I'm TG Bot Hoster"

def _is_port_free(port):
    """Return True if the port is available to bind."""
    with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as s:
        s.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
        try:
            s.bind(('0.0.0.0', port))
            return True
        except OSError:
            return False

def run_flask():
    base_port = int(os.environ.get("PORT", 8080))
    candidates = [base_port] + [p for p in range(8081, 8096) if p != base_port]
    for port in candidates:
        if _is_port_free(port):
            try:
                logger.info(f"Flask Keep-Alive starting on port {port}")
                app.run(host='0.0.0.0', port=port, use_reloader=False)
                break
            except Exception as e:
                logger.warning(f"Flask: failed on port {port}: {e}")
        else:
            logger.warning(f"Flask: port {port} in use, skipping...")
    else:
        logger.warning("Flask Keep-Alive: no free port found. Bot will run without keep-alive.")

def keep_alive():
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()
    logger.info("Flask Keep-Alive server started.")
# --- End Flask Keep Alive ---

# --- Configuration ---
TOKEN = os.environ.get('BOT_TOKEN', '9103151426:AAGdH_7F6WPMRGQI3u5m6QsrsLY5zfA0YCI')
OWNER_ID = int(os.environ.get('OWNER_ID', '7232836383'))
ADMIN_ID = int(os.environ.get('ADMIN_ID', '7232836383'))
YOUR_USERNAME = os.environ.get('YOUR_USERNAME', '@OWNER_NASIM_1')
UPDATES_CHANNEL = os.environ.get('UPDATES_CHANNEL', '@Premium_numberX_official')

# Folder setup
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
IROTECH_DIR = os.path.join(BASE_DIR, 'inf')
UPLOAD_BOTS_DIR = os.path.join(IROTECH_DIR, 'upload_bots')
DATABASE_PATH = os.path.join(IROTECH_DIR, 'bot_data.db')
PENDING_ZIPS_DIR = os.path.join(IROTECH_DIR, 'pending_zips')  # persisted zip files awaiting approval

# File upload limits
FREE_USER_LIMIT = 3
SUBSCRIBED_USER_LIMIT = 15
ADMIN_LIMIT = 999
OWNER_LIMIT = float('inf')


os.makedirs(UPLOAD_BOTS_DIR, exist_ok=True)
os.makedirs(IROTECH_DIR, exist_ok=True)
os.makedirs(PENDING_ZIPS_DIR, exist_ok=True)

bot = telebot.TeleBot(TOKEN)
BOT_START_TIME = time.time()

# --- Data structures ---
bot_scripts = {}
user_subscriptions = {}
user_files = {}
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
banned_users = set()
user_limits = {}
pending_zip_files = {}
pending_script_files = {}  # {user_id: {file_name: {'path', 'type', 'is_safe', 'security_msg', 'chat_id'}}}
pending_modules = {}         # {user_id: {module_name: package_name}}
# Holds in-progress upload state while asking user for project name / main file
# {user_id: {'file_content': bytes, 'file_name': str, 'file_ext': str, 'project_name': str|None}}
pending_file_uploads = {}
bot_locked = False
force_join_channels = []  # list of channels users must join before using the bot

# --- Logging Setup ---
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# --- Command Button Layouts ---
COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["📤 Upload File", "📂 Check Files"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["📦 Manual Install", "👤 My Info"],
    ["📞 Contact Owner"]
]
ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["📤 Upload File", "📂 Check Files"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["💳 Subscriptions", "📢 Broadcast"],
    ["🔒 Lock Bot", "🟢 Run All Code"],
    ["👥 User Management", "📋 Pending Files"],
    ["👑 Admin Panel", "🛠️ Manual Install"],
    ["📢 Channel Add", "👤 My Info"],
    ["📞 Contact Owner"]
]

# ============================================================
# --- Database Setup ---
# ============================================================
def init_db():
    logger.info(f"Initializing database at: {DATABASE_PATH}")
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS subscriptions
                     (user_id INTEGER PRIMARY KEY, expiry TEXT)''')
        # New schema: project_name is the unique key per user, main_file is the entry point
        c.execute('''CREATE TABLE IF NOT EXISTS user_files
                     (user_id INTEGER, project_name TEXT, main_file TEXT, file_type TEXT,
                      PRIMARY KEY (user_id, project_name))''')
        # Migrate old schema: if main_file column is missing, add it and rename file_name → project_name
        try:
            c.execute('SELECT main_file FROM user_files LIMIT 1')
        except Exception:
            try:
                c.execute('ALTER TABLE user_files ADD COLUMN main_file TEXT')
                c.execute('UPDATE user_files SET main_file = file_name WHERE main_file IS NULL')
                conn.commit()
            except Exception as mig_e:
                logger.warning(f"Migration attempt: {mig_e}")
        c.execute('''CREATE TABLE IF NOT EXISTS active_users
                     (user_id INTEGER PRIMARY KEY, join_date TEXT, last_seen TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS admins
                     (user_id INTEGER PRIMARY KEY)''')
        c.execute('''CREATE TABLE IF NOT EXISTS banned_users
                     (user_id INTEGER PRIMARY KEY, reason TEXT, banned_by INTEGER, ban_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS user_limits
                     (user_id INTEGER PRIMARY KEY, file_limit INTEGER, set_by INTEGER, set_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS install_logs
                     (id INTEGER PRIMARY KEY AUTOINCREMENT,
                      user_id INTEGER,
                      module_name TEXT,
                      package_name TEXT,
                      status TEXT,
                      log TEXT,
                      install_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS settings
                     (key TEXT PRIMARY KEY, value TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS force_join_channels
                     (channel TEXT PRIMARY KEY, title TEXT, invite_link TEXT, added_by INTEGER, added_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS pending_scripts
                     (user_id INTEGER, project_name TEXT, file_path TEXT, file_type TEXT,
                      is_safe INTEGER, security_msg TEXT, chat_id INTEGER, main_file TEXT,
                      queued_at TEXT,
                      PRIMARY KEY (user_id, project_name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS pending_zips
                     (user_id INTEGER, project_name TEXT, zip_path TEXT, file_name_zip TEXT,
                      main_file TEXT, patterns TEXT, queued_at TEXT,
                      PRIMARY KEY (user_id, project_name))''')
        c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (OWNER_ID,))
        if ADMIN_ID != OWNER_ID:
            c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (ADMIN_ID,))
        conn.commit()
        conn.close()
        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.error(f"❌ Database initialization error: {e}", exc_info=True)

def load_data():
    logger.info("Loading data from database...")
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('SELECT user_id, expiry FROM subscriptions')
        for user_id, expiry in c.fetchall():
            try:
                user_subscriptions[user_id] = {'expiry': datetime.fromisoformat(expiry)}
            except ValueError:
                logger.warning(f"⚠️ Invalid expiry for user {user_id}: {expiry}. Skipping.")
        c.execute('SELECT user_id, project_name, main_file, file_type FROM user_files')
        for user_id, project_name, main_file, file_type in c.fetchall():
            if user_id not in user_files:
                user_files[user_id] = []
            user_files[user_id].append((project_name, main_file or project_name, file_type))
        c.execute('SELECT user_id FROM active_users')
        active_users.update(user_id for (user_id,) in c.fetchall())
        c.execute('SELECT user_id FROM admins')
        admin_ids.update(user_id for (user_id,) in c.fetchall())
        # Load banned users
        try:
            c.execute('SELECT user_id FROM banned_users')
            banned_users.update(user_id for (user_id,) in c.fetchall())
        except Exception: pass
        # Load user limits
        try:
            c.execute('SELECT user_id, file_limit FROM user_limits')
            for user_id, file_limit in c.fetchall():
                user_limits[user_id] = file_limit
        except Exception: pass
        # Load force join channels list
        try:
            global force_join_channels
            c.execute("SELECT channel, title, invite_link FROM force_join_channels")
            force_join_channels = [
                {'channel': row[0], 'title': row[1] or row[0], 'invite_link': row[2]}
                for row in c.fetchall()
            ]
            logger.info(f"Loaded {len(force_join_channels)} force-join channel(s).")
        except Exception: pass
        # Load pending script files
        try:
            import json as _json
            c.execute('SELECT user_id, project_name, file_path, file_type, is_safe, security_msg, chat_id, main_file FROM pending_scripts')
            for uid, pname, fpath, ftype, is_safe, sec_msg, chat_id, main_file in c.fetchall():
                if not os.path.exists(fpath):
                    logger.warning(f"Pending script file missing on disk, skipping: {fpath}")
                    continue
                if uid not in pending_script_files:
                    pending_script_files[uid] = {}
                pending_script_files[uid][pname] = {
                    'path': fpath, 'type': ftype, 'is_safe': bool(is_safe),
                    'security_msg': sec_msg or '', 'chat_id': chat_id,
                    'project_name': pname, 'main_file': main_file or pname,
                }
            logger.info(f"Loaded {sum(len(v) for v in pending_script_files.values())} pending script(s) from DB.")
        except Exception as e:
            logger.warning(f"Could not load pending_scripts: {e}")
        # Load pending zip files
        try:
            c.execute('SELECT user_id, project_name, zip_path, file_name_zip, main_file, patterns FROM pending_zips')
            for uid, pname, zip_path, fname_zip, main_file, patterns_json in c.fetchall():
                if not os.path.exists(zip_path):
                    logger.warning(f"Pending zip file missing on disk, skipping: {zip_path}")
                    continue
                with open(zip_path, 'rb') as zf:
                    file_content = zf.read()
                patterns = _json.loads(patterns_json) if patterns_json else []
                if uid not in pending_zip_files:
                    pending_zip_files[uid] = {}
                pending_zip_files[uid][pname] = {
                    'content': file_content, 'patterns': patterns,
                    'file_name_zip': fname_zip or f"{pname}.zip",
                    'project_name': pname, 'main_file': main_file,
                }
            logger.info(f"Loaded {sum(len(v) for v in pending_zip_files.values())} pending zip(s) from DB.")
        except Exception as e:
            logger.warning(f"Could not load pending_zips: {e}")
        conn.close()
        logger.info(f"Data loaded: {len(active_users)} users, {len(user_subscriptions)} subs, {len(admin_ids)} admins, {len(banned_users)} banned.")
    except Exception as e:
        logger.error(f"❌ Error loading data: {e}", exc_info=True)

# ============================================================
# --- Helper Functions ---
# ============================================================
def md_escape(text):
    """Escape special Markdown v1 characters in dynamic text before sending."""
    for ch in ['\\', '`', '*', '_', '[', ']', '(', ')', '~', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']:
        text = str(text).replace(ch, f'\\{ch}')
    return text

def get_user_folder(user_id, project_name=None):
    if project_name:
        user_folder = os.path.join(UPLOAD_BOTS_DIR, str(user_id), str(project_name))
    else:
        user_folder = os.path.join(UPLOAD_BOTS_DIR, str(user_id))
    os.makedirs(user_folder, exist_ok=True)
    return user_folder

def get_user_file_limit(user_id):
    if user_id == OWNER_ID: return OWNER_LIMIT
    if user_id in admin_ids: return ADMIN_LIMIT
    if user_id in user_limits: return user_limits[user_id]
    if user_id in user_subscriptions and user_subscriptions[user_id]['expiry'] > datetime.now():
        return SUBSCRIBED_USER_LIMIT
    return FREE_USER_LIMIT

def get_user_file_count(user_id):
    return len(user_files.get(user_id, []))

def is_user_banned(user_id):
    return user_id in banned_users

# ============================================================
# --- Force Join Channel Helpers ---
# ============================================================
def add_force_join_channel_db(channel, title, invite_link, added_by):
    """Add a channel to the mandatory join list."""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.execute(
                "INSERT OR IGNORE INTO force_join_channels (channel, title, invite_link, added_by, added_at) VALUES (?, ?, ?, ?, ?)",
                (channel, title, invite_link, added_by, datetime.now().isoformat())
            )
            conn.commit()
        except Exception as e:
            logger.error(f"Error adding force_join channel {channel}: {e}")
        finally:
            conn.close()

def remove_force_join_channel_db(channel):
    """Remove a specific channel from the mandatory join list."""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.execute("DELETE FROM force_join_channels WHERE channel = ?", (channel,))
            conn.commit()
        except Exception as e:
            logger.error(f"Error removing force_join channel {channel}: {e}")
        finally:
            conn.close()

def is_user_in_channel(user_id, channel):
    """Return True if user has joined the given channel."""
    try:
        member = bot.get_chat_member(channel, user_id)
        return member.status in ('member', 'administrator', 'creator')
    except Exception:
        return False

def check_force_join(message):
    """
    Check that the user has joined ALL mandatory channels.
    If any are missing, sends one message listing all unjoined channels with join buttons.
    Returns False if the user fails the check, True otherwise.
    Admins are always exempt.
    """
    if not force_join_channels:
        return True
    user_id = message.from_user.id
    if user_id == OWNER_ID:
        return True  # Only Owner is exempt; Admins must also join

    unjoined = [e for e in force_join_channels if not is_user_in_channel(user_id, e['channel'])]
    if not unjoined:
        return True

    markup = types.InlineKeyboardMarkup(row_width=1)
    for e in unjoined:
        url = e.get('invite_link') or (f"https://t.me/{e['channel'].lstrip('@')}" if e['channel'].startswith('@') else None)
        if url:
            markup.add(types.InlineKeyboardButton(f"📢 Join {e['title']}", url=url))
        else:
            markup.add(types.InlineKeyboardButton(f"📢 {e['title']} (contact admin for link)", callback_data='noop'))
    markup.add(types.InlineKeyboardButton("✅ I've Joined All", callback_data="check_joined"))

    if len(unjoined) == 1:
        text = (f"⚠️ *Access Restricted!*\n\n"
                f"You must join this channel to use this bot:\n"
                f"› *{unjoined[0]['title']}*\n\n"
                f"👇 Join and press *I've Joined All*:")
    else:
        ch_list = '\n'.join(f"› *{e['title']}*" for e in unjoined)
        text = (f"⚠️ *Access Restricted!*\n\n"
                f"You must join *all* of these channels to use this bot:\n\n"
                f"{ch_list}\n\n"
                f"👇 Join all and press *I've Joined All*:")

    bot.send_message(message.chat.id, text, parse_mode='Markdown', reply_markup=markup)
    return False

def is_bot_running(script_owner_id, project_name):
    script_key = f"{script_owner_id}_{project_name}"
    script_info = bot_scripts.get(script_key)
    if script_info and script_info.get('process'):
        try:
            proc = psutil.Process(script_info['process'].pid)
            is_running = proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
            if not is_running:
                if 'log_file' in script_info and hasattr(script_info['log_file'], 'close') and not script_info['log_file'].closed:
                    try: script_info['log_file'].close()
                    except Exception: pass
                if script_key in bot_scripts: del bot_scripts[script_key]
            return is_running
        except psutil.NoSuchProcess:
            if 'log_file' in script_info and hasattr(script_info['log_file'], 'close') and not script_info['log_file'].closed:
                try: script_info['log_file'].close()
                except Exception: pass
            if script_key in bot_scripts: del bot_scripts[script_key]
            return False
        except Exception as e:
            logger.error(f"Error checking process status for {script_key}: {e}")
            return False
    return False

def kill_process_tree(process_info):
    pid = None
    script_key = process_info.get('script_key', 'N/A')
    try:
        if 'log_file' in process_info and hasattr(process_info['log_file'], 'close') and not process_info['log_file'].closed:
            try: process_info['log_file'].close()
            except Exception as log_e: logger.error(f"Error closing log file for {script_key}: {log_e}")
        process = process_info.get('process')
        if process and hasattr(process, 'pid'):
            pid = process.pid
            if pid:
                try:
                    parent = psutil.Process(pid)
                    children = parent.children(recursive=True)
                    for child in children:
                        try: child.terminate()
                        except psutil.NoSuchProcess: pass
                        except Exception:
                            try: child.kill()
                            except Exception: pass
                    gone, alive = psutil.wait_procs(children, timeout=1)
                    for p in alive:
                        try: p.kill()
                        except Exception: pass
                    try:
                        parent.terminate()
                        try: parent.wait(timeout=1)
                        except psutil.TimeoutExpired: parent.kill()
                    except psutil.NoSuchProcess: pass
                    except Exception:
                        try: parent.kill()
                        except Exception: pass
                except psutil.NoSuchProcess: pass
    except Exception as e:
        logger.error(f"❌ Unexpected error killing process tree for PID {pid} ({script_key}): {e}", exc_info=True)

# ============================================================
# --- Security / Dangerous Pattern Detection ---
# ============================================================
# Each entry is (regex, score, label).
# A file gets flagged when its total score hits SECURITY_SCORE_THRESHOLD.
# Using a score system avoids false alarms from common harmless patterns.

SECURITY_SCORE_THRESHOLD = 10

# --- Critical: any single match auto-flags the file (score 10) ---
CRITICAL_PATTERNS = [
    (r'\bos\.system\s*\(',                              10, "os.system() shell execution"),
    (r'\bsubprocess\.(Popen|call|run|check_output|getoutput|getstatusoutput)\s*\(', 10, "subprocess shell execution"),
    (r'\beval\s*\(',                                    10, "eval() code execution"),
    (r'\bexec\s*\(',                                    10, "exec() code execution"),
    (r'\b__import__\s*\(',                              10, "dynamic __import__()"),
    (r'rm\s+-rf\s+[/~\.\*]',                            10, "destructive rm -rf"),
    (r'/bin/(sh|bash|zsh|dash)',                        10, "shell binary reference"),
    (r'nc\s+-[elp]',                                    10, "netcat flag (reverse shell)"),
    (r'\bnetcat\b',                                     10, "netcat usage"),
    (r'\bshellcode\b',                                  10, "shellcode reference"),
    (r'\bmetasploit\b',                                 10, "metasploit framework"),
    (r'\brootkit\b',                                    10, "rootkit reference"),
    (r'\bbackdoor\b',                                   10, "backdoor reference"),
    (r'/etc/shadow',                                    10, "shadow password file"),
    (r'/etc/passwd',                                    10, "passwd file access"),
    (r'\bid_rsa\b',                                     10, "SSH private key"),
    (r'\bauthorized_keys\b',                            10, "SSH authorized_keys"),
    (r'\bdd\s+(if=/dev/(zero|random)|of=/dev/sda)',     10, "disk destruction"),
    (r'wget\s+.*\|\s*(bash|sh)',                        10, "remote code exec via wget"),
    (r'curl\s+.*\|\s*(bash|sh)',                        10, "remote code exec via curl"),
    (r'\bos\.(remove|unlink)\s*\(',                     10, "file deletion via os"),
    (r'\bos\.(popen|fork|execv|execvp|spawnl)\s*\(',    10, "os process spawning"),
    (r'shutil\.rmtree\s*\(',                            10, "recursive directory removal"),
    (r'\bwin32api\b|\bwin32com\b|\bwin32process\b',     10, "Windows API abuse"),
    (r'\bGetAsyncKeyState\b|\bSetWindowsHookEx\b',      10, "Windows keystroke hook"),
]

# --- Obfuscation: techniques used to hide malicious code (score 8) ---
OBFUSCATION_PATTERNS = [
    (r'base64\.b64decode',   8, "base64 decode (obfuscation)"),
    (r'(?<!re\.)(?<!pattern\.)(?<!\.)(?<![a-zA-Z_]re)\bcompile\s*\(', 8, "dynamic compile() call"),
    (r'marshal\.loads',      8, "marshal deserialization"),
    (r'zlib\.decompress',    8, "zlib decompression (obfuscation)"),
]

# --- High-risk: dangerous libraries or techniques (score 5) ---
HIGH_RISK_PATTERNS = [
    (r'\bparamiko\b',                   5, "SSH/SFTP library"),
    (r'\bnmap\b',                       5, "network scanner"),
    (r'\bscapy\b',                      5, "packet manipulation"),
    (r'\bpynput\b',                     5, "keylogger library"),
    (r'\bpyautogui\b',                  5, "screen automation/capture"),
    (r'\bpyscreenshot\b|\bImageGrab\b', 5, "screen capture"),
    (r'\bptrace\b',                     5, "process tracing (anti-debug)"),
    (r'\bmmap\b',                       5, "memory mapping"),
    (r'VirtualAlloc|VirtualProtect|HeapAlloc', 5, "memory manipulation"),
    (r'\bimportlib\b',                  5, "dynamic module loading"),
    (r'\bpickle\.loads\b',              5, "unsafe pickle deserialization"),
    (r'\bcPickle\b',                    5, "unsafe cPickle"),
    (r'\bftplib\b',                     5, "FTP library"),
    (r'nc\s+.*\s+-[0-9]',              5, "netcat connection"),
    (r'\bschtasks\b|\btaskkill\b',      5, "Windows task manipulation"),
    (r'\bchattr\b',                     5, "file attribute manipulation"),
]

# --- Medium-risk: can appear in legit bots too, depends on context (score 2) ---
MEDIUM_RISK_PATTERNS = [
    (r'\bsocket\.socket\s*\(',  2, "raw socket creation"),
    (r'\bos\.environ\b',        2, "environment variable access"),
    (r'\.ssh/',                 2, "SSH directory reference"),
    (r'\bgetpass\b',            2, "password input"),
    (r'\bcrontab\b',            2, "crontab manipulation"),
    (r'\bsystemctl\b',          2, "systemctl service control"),
    (r'chmod\s+777|chmod\s+\+x',2, "permissive chmod"),
    (r'\bwhoami\b',             2, "system identity query"),
    (r'/proc/',                 2, "procfs access"),
    (r'\bsudo\b',               2, "sudo privilege escalation"),
    (r'\busermod\b|\badduser\b|\bdeluser\b', 2, "user account manipulation"),
]

# Flat list of all patterns for ZIP scan backward compatibility
DANGEROUS_PATTERNS = (
    [p for p, _, _ in CRITICAL_PATTERNS] +
    [p for p, _, _ in OBFUSCATION_PATTERNS] +
    [p for p, _, _ in HIGH_RISK_PATTERNS] +
    [p for p, _, _ in MEDIUM_RISK_PATTERNS]
)


# All pattern tiers merged for scored scanning
_ALL_SCORED_PATTERNS = CRITICAL_PATTERNS + OBFUSCATION_PATTERNS + HIGH_RISK_PATTERNS + MEDIUM_RISK_PATTERNS

def scan_code_security(content):
    """
    Scored security scan on raw code content.
    Returns (matched_labels: list[str], total_score: int).
    A score >= SECURITY_SCORE_THRESHOLD means the file is dangerous.
    Using scores prevents common-but-harmless patterns (open, requests, threading)
    from causing false positives, while critical patterns auto-trigger on their own.
    """
    matched_labels = []
    total_score = 0
    seen_patterns = set()
    for pattern, score, label in _ALL_SCORED_PATTERNS:
        if pattern in seen_patterns:
            continue
        if re.search(pattern, content, re.IGNORECASE):
            seen_patterns.add(pattern)
            matched_labels.append(label)
            total_score += score
    return matched_labels, total_score

def check_code_security(file_path, file_type='py'):
    """
    Scan a script file for dangerous patterns using scored detection.
    Returns (is_safe: bool, message: str).
    """
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        labels, score = scan_code_security(content)
        if score >= SECURITY_SCORE_THRESHOLD:
            logger.warning(f"🚨 Security score {score} in {file_path}: {labels[:5]}")
            return False, f"⚠️ Risk score: {score}/10 — Detected: {', '.join(labels[:3])}"
        return True, "✅ Code passed security scan"
    except Exception as e:
        logger.error(f"Error in security check: {e}")
        return False, f"Security check error: {str(e)}"

def scan_zip_file(zip_path):
    """
    Deep scan all .py/.js files inside a ZIP for dangerous patterns.
    Returns list of (filename, matched_labels, score) for any risky files.
    """
    findings = []
    try:
        with zipfile.ZipFile(zip_path, 'r') as z:
            for file in z.namelist():
                if file.endswith(('.py', '.js')):
                    try:
                        content = z.read(file).decode('utf-8', errors='ignore')
                    except Exception:
                        continue
                    labels, score = scan_code_security(content)
                    if score >= SECURITY_SCORE_THRESHOLD:
                        findings.append((file, labels, score))
    except Exception as e:
        logger.error(f"Error in ZIP deep scan: {e}")
    return findings

def scan_zip_security(zip_path):
    """
    Scan ZIP contents using the scored security system.
    Returns (is_safe: bool, message: str).
    """
    try:
        findings = scan_zip_file(zip_path)
        if findings:
            first_file, labels, score = findings[0]
            return False, (f"⚠️ '{first_file}' — Risk score: {score} — "
                           f"Detected: {', '.join(labels[:3])}")
        return True, "✅ Archive passed security scan"
    except Exception as e:
        return False, f"Error scanning archive: {str(e)}"

# ============================================================
# --- Sandboxed Environment for User Scripts ---
# ============================================================
# User scripts run in a clean, isolated environment.
# get_clean_env() returns a minimal env with no host secrets passed through.

def get_clean_env():
    env = os.environ.copy()
    env["HOME"] = os.environ.get("HOME", "/data/data/com.termux/files/home")
    env["LANG"] = "en_US.UTF-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env

# ============================================================
# --- Manual Module Installation System ---
# ============================================================
TELEGRAM_MODULES = {
    # Main Bot Frameworks (verified on PyPI)
    'telebot': 'pyTelegramBotAPI',
    'telegram': 'python-telegram-bot',
    'python_telegram_bot': 'python-telegram-bot',
    'aiogram': 'aiogram',
    'pyrogram': 'pyrogram',
    'telethon': 'telethon',
    'telethon.sync': 'telethon',
    'from telethon.sync import telegramclient': 'telethon',

    # Additional verified libraries
    'telepot': 'telepot',
    'tgcrypto': 'tgcrypto',
    'telegram_upload': 'telegram-upload',
    'telegram_send': 'telegram-send',

    # MTProto & Low-Level
    'tl': 'telethon',

    # Common non-telegram packages (verified on PyPI)
    'bs4': 'beautifulsoup4',
    'requests': 'requests',
    'pillow': 'Pillow',
    'PIL': 'Pillow',
    'cv2': 'opencv-python',
    'yaml': 'PyYAML',
    'dotenv': 'python-dotenv',
    'dateutil': 'python-dateutil',
    'pandas': 'pandas',
    'numpy': 'numpy',
    'flask': 'Flask',
    'django': 'Django',
    'sqlalchemy': 'SQLAlchemy',
    'aiohttp': 'aiohttp',
    'httpx': 'httpx',
    'psutil': 'psutil',
    'pymongo': 'pymongo',
    'redis': 'redis',
    'celery': 'celery',
    'pydantic': 'pydantic',
    'fastapi': 'fastapi',
    'uvicorn': 'uvicorn',
    'cryptography': 'cryptography',
    'paramiko': 'paramiko',
    'qrcode': 'qrcode',
    'barcode': 'python-barcode',
    'schedule': 'schedule',
    'apscheduler': 'APScheduler',
    'pytz': 'pytz',
    'motor': 'motor',
    'aiosqlite': 'aiosqlite',

    # Core modules — skip installation
    'asyncio': None,
    'json': None,
    'datetime': None,
    'os': None,
    'sys': None,
    're': None,
    'time': None,
    'math': None,
    'random': None,
    'logging': None,
    'threading': None,
    'subprocess': None,
    'zipfile': None,
    'tempfile': None,
    'shutil': None,
    'sqlite3': None,
    'atexit': None,
    'pathlib': None,
    'collections': None,
    'itertools': None,
    'functools': None,
    'typing': None,
    'abc': None,
    'copy': None,
    'io': None,
    'struct': None,
    'hashlib': None,
    'hmac': None,
    'base64': None,
    'urllib': None,
    'http': None,
    'socket': None,
    'ssl': None,
    'uuid': None,
    'enum': None,
    'dataclasses': None,
    'contextlib': None,
    'traceback': None,
    'inspect': None,
    'gc': None,
    'weakref': None,
    'signal': None,
    'platform': None,
    'glob': None,
    'fnmatch': None,
    'stat': None,
    'pickle': None,
    'csv': None,
    'configparser': None,
    'argparse': None,
    'string': None,
    'textwrap': None,
    'unicodedata': None,
    'html': None,
    'xml': None,
}

def save_install_log(user_id, module_name, package_name, status, log):
    """Save installation log to database."""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            install_date = datetime.now().isoformat()
            c.execute('INSERT INTO install_logs (user_id, module_name, package_name, status, log, install_date) VALUES (?, ?, ?, ?, ?, ?)',
                      (user_id, module_name, package_name, status, log, install_date))
            conn.commit()
        except Exception as e:
            logger.error(f"❌ Error saving install log: {e}")
        finally:
            conn.close()

def attempt_install_pip(module_name, message, manual_request=False):
    """Install a Python package via pip."""
    package_name = TELEGRAM_MODULES.get(module_name.lower(), module_name)
    if package_name is None:
        bot.reply_to(message, f"ℹ️ `{module_name}` is a core Python module — no installation needed.", parse_mode='Markdown')
        return False, "Core module"
    try:
        prefix = "🔄 Manual install" if manual_request else "🐍 Auto-installing"
        bot.reply_to(message, f"{prefix}: `{module_name}` → `{package_name}`...", parse_mode='Markdown')
        result = subprocess.run([sys.executable, '-m', 'pip', 'install', package_name],
                                capture_output=True, text=True, check=False, encoding='utf-8', errors='ignore')
        if result.returncode == 0:
            log_msg = f"Installed {package_name}.\n{result.stdout}"
            bot.reply_to(message, f"✅ `{package_name}` installed successfully!", parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, package_name, "success", log_msg)
            return True, log_msg
        else:
            err = (result.stderr or result.stdout)[:3000]
            error_msg = f"❌ Failed to install `{package_name}`.\n```\n{err}\n```"
            bot.reply_to(message, error_msg, parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, package_name, "failed", error_msg)
            return False, error_msg
    except Exception as e:
        error_msg = f"❌ Error: {str(e)}"
        bot.reply_to(message, error_msg)
        save_install_log(message.from_user.id, module_name, package_name, "error", error_msg)
        return False, error_msg

def attempt_install_npm(module_name, user_folder, message, manual_request=False):
    """Install a Node.js package via npm."""
    try:
        prefix = "🔄 Manual install" if manual_request else "🟠 Auto-installing"
        bot.reply_to(message, f"{prefix} Node package: `{module_name}`...", parse_mode='Markdown')
        result = subprocess.run(['npm', 'install', module_name], capture_output=True, text=True,
                                check=False, cwd=user_folder, encoding='utf-8', errors='ignore')
        if result.returncode == 0:
            log_msg = f"Installed {module_name}.\n{result.stdout}"
            bot.reply_to(message, f"✅ Node package `{module_name}` installed!", parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, module_name, "success", log_msg)
            return True, log_msg
        else:
            err = (result.stderr or result.stdout)[:3000]
            error_msg = f"❌ Failed to install `{module_name}`.\n```\n{err}\n```"
            bot.reply_to(message, error_msg, parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, module_name, "failed", error_msg)
            return False, error_msg
    except FileNotFoundError:
        error_msg = "❌ `npm` not found. Make sure Node.js is installed."
        bot.reply_to(message, error_msg, parse_mode='Markdown')
        save_install_log(message.from_user.id, module_name, module_name, "error", error_msg)
        return False, error_msg
    except Exception as e:
        error_msg = f"❌ Error: {str(e)}"
        bot.reply_to(message, error_msg)
        save_install_log(message.from_user.id, module_name, module_name, "error", error_msg)
        return False, error_msg

# ============================================================
# --- Dependency Auto-Install Helpers ---
# ============================================================

# ── Dependency-install helpers ────────────────────────────────────────────────

def _dep_file_hash(file_path):
    """SHA-256 hex digest of a file."""
    import hashlib
    h = hashlib.sha256()
    with open(file_path, 'rb') as f:
        h.update(f.read())
    return h.hexdigest()
def _dep_marker_path(user_folder, marker_name):
    """
    Return a path for a hash-marker file stored under the project folder.
    """
    import hashlib

    folder_key = hashlib.sha256(user_folder.encode()).hexdigest()[:16]
    marker_dir = os.path.join(user_folder, ".deps_cache", folder_key)
    os.makedirs(marker_dir, exist_ok=True)

    return os.path.join(marker_dir, marker_name)

def _dep_read_marker(marker_path):
    try:
        with open(marker_path, 'r') as f:
            return f.read().strip()
    except Exception:
        return None

def _dep_write_marker(marker_path, hash_value):
    try:
        with open(marker_path, 'w') as f:
            f.write(hash_value)
    except Exception as e:
        logger.warning(f"Could not write dep marker {marker_path}: {e}")

# ──────────────────────────────────────────────────────────────────────────────

def install_requirements_if_present(user_folder, user_id, message_obj):
    """
    Install packages from requirements.txt if present.

    Skips installation when requirements.txt is unchanged since the last
    successful install in this server session (hash stored in /tmp).
    On server restart /tmp is wiped, so deps are always installed fresh once.
    Returns True on success or when no requirements.txt exists, False on error.
    """
    req_path = os.path.join(user_folder, 'requirements.txt')
    if not os.path.exists(req_path):
        return True

    current_hash = _dep_file_hash(req_path)
    marker_path  = _dep_marker_path(user_folder, 'pip_deps_hash')
    if _dep_read_marker(marker_path) == current_hash:
        logger.info(f"pip deps unchanged for user {user_id} – skipping install.")
        return True

    try:
        bot.reply_to(message_obj,
            "🔄 Installing dependencies from `requirements.txt`...",
            parse_mode='Markdown')
        result = subprocess.run(
            [sys.executable, '-m', 'pip', 'install', '-r', req_path],
            capture_output=True, text=True, check=False,
            encoding='utf-8', errors='ignore', env=get_clean_env()
        )
        if result.returncode == 0:
            _dep_write_marker(marker_path, current_hash)
            bot.reply_to(message_obj,
                "✅ Dependencies from `requirements.txt` installed successfully.",
                parse_mode='Markdown')
            return True
        else:
            err = (result.stderr or result.stdout)[:1500]
            bot.reply_to(message_obj,
                f"❌ Failed to install `requirements.txt` dependencies:\n```\n{err}\n```",
                parse_mode='Markdown')
            return False
    except Exception as e:
        logger.error(f"install_requirements_if_present error for {user_id}: {e}")
        bot.reply_to(message_obj,
            f"❌ Error installing `requirements.txt` dependencies: {e}",
            parse_mode='Markdown')
        return False


def install_package_json_if_present(user_folder, user_id, message_obj):
    """
    Run npm install if package.json is present.

    Skips installation when package.json is unchanged since the last
    successful install in this server session (hash stored in /tmp).
    On server restart /tmp is wiped, so deps are always installed fresh once.
    Returns True on success or when no package.json exists, False on error.
    """
    pkg_path = os.path.join(user_folder, 'package.json')
    if not os.path.exists(pkg_path):
        return True

    current_hash = _dep_file_hash(pkg_path)
    marker_path  = _dep_marker_path(user_folder, 'npm_deps_hash')
    if _dep_read_marker(marker_path) == current_hash:
        logger.info(f"npm deps unchanged for user {user_id} – skipping install.")
        return True

    try:
        bot.reply_to(message_obj,
            "🔄 Installing Node.js dependencies from `package.json`...",
            parse_mode='Markdown')
        result = subprocess.run(
            ['npm', 'install'],
            capture_output=True, text=True, check=False,
            cwd=user_folder, encoding='utf-8', errors='ignore', env=get_clean_env()
        )
        if result.returncode == 0:
            _dep_write_marker(marker_path, current_hash)
            bot.reply_to(message_obj,
                "✅ Node.js dependencies installed successfully.",
                parse_mode='Markdown')
            return True
        else:
            err = (result.stderr or result.stdout)[:1500]
            bot.reply_to(message_obj,
                f"❌ Failed to install Node.js dependencies:\n```\n{err}\n```",
                parse_mode='Markdown')
            return False
    except FileNotFoundError:
        bot.reply_to(message_obj,
            "❌ `npm` not found. Install Node.js on the server.", parse_mode='Markdown')
        return False
    except Exception as e:
        logger.error(f"install_package_json_if_present error for {user_id}: {e}")
        bot.reply_to(message_obj,
            f"❌ Error installing Node.js dependencies: {e}", parse_mode='Markdown')
        return False


def auto_install_py_imports(script_path, user_folder, user_id, message_obj):
    """
    Scan a single .py file for top-level import statements and proactively install
    any third-party packages that are not yet importable.
    Also writes a requirements.txt with ALL detected third-party packages so that
    deps are automatically reinstalled on server restart (via install_requirements_if_present).
    """
    try:
        with open(script_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception:
        return

    import_names = set()
    for m in re.finditer(r'^\s*import\s+([\w\.]+)', content, re.MULTILINE):
        import_names.add(m.group(1).split('.')[0])
    for m in re.finditer(r'^\s*from\s+([\w\.]+)\s+import', content, re.MULTILINE):
        name = m.group(1).split('.')[0]
        if name not in ('__future__',):
            import_names.add(name)

    all_packages = []  # all detected packages for requirements.txt
    to_install = []    # only packages not yet installed
    for mod in import_names:
        # TELEGRAM_MODULES maps module name to package; None means it's stdlib
        if mod in TELEGRAM_MODULES:
            if TELEGRAM_MODULES[mod] is None:
                continue  # stdlib, skip
            pkg = TELEGRAM_MODULES[mod]
        else:
            pkg = mod  # best-effort: use the import name as package name
        if not pkg:
            continue
        if pkg not in all_packages:
            all_packages.append(pkg)
        # Try importing — only add to install queue if it fails
        try:
            __import__(mod)
        except ImportError:
            if pkg not in to_install:
                to_install.append(pkg)
        except Exception:
            pass  # not an ImportError (e.g. SyntaxError inside module) — skip

    # --- Persist requirements.txt so dependencies reinstall automatically ---
    # We write ALL detected third-party packages (not just missing ones), because on a
    # fresh deployment even "already installed" packages won't be present.
    if all_packages:
        req_path = os.path.join(user_folder, 'requirements.txt')
        try:
            existing = set()
            if os.path.exists(req_path):
                with open(req_path, 'r', encoding='utf-8') as f:
                    existing = {line.strip() for line in f if line.strip()}
            merged = sorted(existing | set(all_packages))
            with open(req_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(merged) + '\n')
            logger.info(f"requirements.txt written for user {user_id} in {user_folder}: {merged}")
        except Exception as e:
            logger.warning(f"Could not write requirements.txt for user {user_id}: {e}")

    if not to_install:
        return

    bot.reply_to(message_obj,
        f"📦 *Auto-installing missing packages:* `{', '.join(to_install)}`...",
        parse_mode='Markdown')
    try:
        result = subprocess.run(
            [sys.executable, '-m', 'pip', 'install'] + to_install,
            capture_output=True, text=True, check=False,
            encoding='utf-8', errors='ignore', env=get_clean_env()
        )
        if result.returncode == 0:
            bot.reply_to(message_obj,
                f"✅ Auto-installed: `{', '.join(to_install)}`",
                parse_mode='Markdown')
        else:
            err = (result.stderr or result.stdout)[:1000]
            bot.reply_to(message_obj,
                f"⚠️ Some packages may not have installed:\n```\n{err}\n```",
                parse_mode='Markdown')
    except Exception as e:
        logger.error(f"auto_install_py_imports error for {user_id}: {e}")


def auto_install_js_requires(script_path, user_folder, user_id, message_obj):
    """
    Scan a single .js file for require() calls and install any missing npm packages.
    Used when a user uploads a single .js file (no package.json present).
    Also writes/updates a package.json with ALL detected packages BEFORE running
    npm install, so that deps are automatically reinstalled on server restart
    (via install_package_json_if_present).
    Skips built-in Node.js core modules and relative paths.
    """
    import json as _json

    # Node.js built-in core modules — no npm install needed
    NODE_BUILTINS = {
        # Filesystem & I/O
        'fs': None,
        'path': None,
        'readline': None,
        'stream': None,
        'string_decoder': None,
        'tty': None,
        'buffer': None,

        # Networking
        'http': None,
        'http2': None,
        'https': None,
        'net': None,
        'dgram': None,
        'dns': None,
        'tls': None,
        'url': None,
        'querystring': None,
        'punycode': None,

        # Process & System
        'process': None,
        'os': None,
        'child_process': None,
        'cluster': None,
        'worker_threads': None,
        'timers': None,
        'perf_hooks': None,
        'trace_events': None,
        'sys': None,
        'signal': None,

        # Crypto & Security
        'crypto': None,

        # Utilities
        'util': None,
        'assert': None,
        'events': None,
        'module': None,
        'repl': None,
        'vm': None,
        'v8': None,
        'domain': None,
        'console': None,
        'constants': None,
        'zlib': None,
    }
    try:
        with open(script_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception:
        return

    requires = set()
    for m in re.finditer(r'''require\s*\(\s*['"](@?[^'"./][^'"]*)['"]\s*\)''', content):
        raw = m.group(1)
        # Scoped packages: @scope/name → keep as-is; others: take first path segment
        if raw.startswith('@'):
            parts = raw.split('/')
            pkg = '/'.join(parts[:2]) if len(parts) >= 2 else parts[0]
        else:
            pkg = raw.split('/')[0]
        if pkg not in NODE_BUILTINS:
            requires.add(pkg)

    if not requires:
        return

    # --- Persist package.json with ALL detected packages BEFORE npm install ---
    # This ensures install_package_json_if_present can reinstall on server restart,
    # even for single-file projects that didn't originally have a package.json.
    pkg_json_path = os.path.join(user_folder, 'package.json')
    try:
        if os.path.exists(pkg_json_path):
            with open(pkg_json_path, 'r', encoding='utf-8') as f:
                pkg_data = _json.load(f)
        else:
            pkg_data = {
                "name": re.sub(r'[^\w\-]', '_', os.path.basename(user_folder))[:40],
                "version": "1.0.0",
                "description": "Auto-generated by TG Bot Hoster",
                "dependencies": {}
            }
        deps = pkg_data.setdefault('dependencies', {})
        for pkg in requires:
            if pkg not in deps:
                deps[pkg] = "*"
        with open(pkg_json_path, 'w', encoding='utf-8') as f:
            _json.dump(pkg_data, f, indent=2)
        logger.info(f"package.json written for user {user_id} in {user_folder}: {list(requires)}")
    except Exception as e:
        logger.warning(f"Could not write package.json for user {user_id}: {e}")

    # Only attempt to install packages that are not already resolvable
    to_install = []
    for pkg in requires:
        check = subprocess.run(
            ['node', '-e', f'require("{pkg}")'],
            capture_output=True, cwd=user_folder, env=get_clean_env()
        )
        if check.returncode != 0:
            to_install.append(pkg)

    if not to_install:
        return

    bot.reply_to(message_obj,
        f"📦 *Auto-installing npm packages:* `{', '.join(to_install)}`...",
        parse_mode='Markdown')
    try:
        result = subprocess.run(
            ['npm', 'install'] + to_install,
            capture_output=True, text=True, check=False,
            cwd=user_folder, encoding='utf-8', errors='ignore', env=get_clean_env()
        )
        if result.returncode == 0:
            bot.reply_to(message_obj,
                f"✅ Auto-installed npm: `{', '.join(to_install)}`",
                parse_mode='Markdown')
        else:
            err = (result.stderr or result.stdout)[:1000]
            bot.reply_to(message_obj,
                f"⚠️ Some npm packages may not have installed:\n```\n{err}\n```",
                parse_mode='Markdown')
    except FileNotFoundError:
        bot.reply_to(message_obj,
            "❌ `npm` not found. Install Node.js on the server.", parse_mode='Markdown')
    except Exception as e:
        logger.error(f"auto_install_js_requires error for {user_id}: {e}")


def manual_install_module_init(message):
    """Entry point for the 📦 Manual Install feature."""
    user_id = message.from_user.id
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot."); return
    if bot_locked and user_id not in admin_ids:
        bot.reply_to(message, "⚠️ Bot is locked by admin. Try again later."); return
    msg = bot.reply_to(message,
        "📦 *Manual Module Installer*\n"
        "──────────────────────\n\n"
        "Enter the name of the module to install:\n\n"
        "🐍 *Python:* `requests`, `pillow`, `numpy`…\n"
        "🟨 *Node.js:* `npm:express`, `npm:axios`…\n\n"
        "Type /cancel to abort.",
        parse_mode='Markdown')
    bot.register_next_step_handler(msg, process_manual_install_module)

def process_manual_install_module(message):
    """Process the module name sent by user and run installation."""
    user_id = message.from_user.id
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned."); return
    if message.text and message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Installation cancelled."); return
    module_name = (message.text or '').strip()
    if not module_name:
        bot.reply_to(message, "⚠️ Please send a valid module name."); return
    if module_name.lower().startswith('npm:'):
        module_name = module_name[4:].strip()
        user_folder = get_user_folder(user_id)
        attempt_install_npm(module_name, user_folder, message, manual_request=True)
    else:
        attempt_install_pip(module_name, message, manual_request=True)

def _logic_manual_install(message):
    """Logic handler for 📦 Manual Install button."""
    manual_install_module_init(message)

# ============================================================
# --- Database Operations ---
# ============================================================
DB_LOCK = threading.Lock()

def save_user_file(user_id, project_name, main_file, file_type='py'):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('INSERT OR REPLACE INTO user_files (user_id, project_name, main_file, file_type) VALUES (?, ?, ?, ?)',
                      (user_id, project_name, main_file, file_type))
            conn.commit()
            if user_id not in user_files: user_files[user_id] = []
            user_files[user_id] = [(pn, mf, ft) for pn, mf, ft in user_files[user_id] if pn != project_name]
            user_files[user_id].append((project_name, main_file, file_type))
        except Exception as e: logger.error(f"❌ Error saving file for {user_id}: {e}")
        finally: conn.close()

def remove_user_file_db(user_id, project_name):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM user_files WHERE user_id = ? AND project_name = ?', (user_id, project_name))
            conn.commit()
            if user_id in user_files:
                user_files[user_id] = [f for f in user_files[user_id] if f[0] != project_name]
                if not user_files[user_id]: del user_files[user_id]
        except Exception as e: logger.error(f"❌ Error removing file for {user_id}: {e}")
        finally: conn.close()

def update_main_file_db(user_id, project_name, new_main_file):
    """Update the main file for an existing project."""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('UPDATE user_files SET main_file = ? WHERE user_id = ? AND project_name = ?',
                      (new_main_file, user_id, project_name))
            conn.commit()
            if user_id in user_files:
                user_files[user_id] = [
                    (pn, new_main_file if pn == project_name else mf, ft)
                    for pn, mf, ft in user_files[user_id]
                ]
            return True
        except Exception as e:
            logger.error(f"❌ Error updating main file for {user_id}/{project_name}: {e}")
            return False
        finally:
            conn.close()

def add_active_user(user_id):
    active_users.add(user_id)
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            join_date = datetime.now().isoformat()
            c.execute('INSERT OR REPLACE INTO active_users (user_id, join_date, last_seen) VALUES (?, ?, ?)',
                      (user_id, join_date, join_date))
            conn.commit()
        except Exception as e: logger.error(f"❌ Error adding active user {user_id}: {e}")
        finally: conn.close()

def save_subscription(user_id, expiry):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            expiry_str = expiry.isoformat()
            c.execute('INSERT OR REPLACE INTO subscriptions (user_id, expiry) VALUES (?, ?)', (user_id, expiry_str))
            conn.commit()
            user_subscriptions[user_id] = {'expiry': expiry}
        except Exception as e: logger.error(f"❌ Error saving sub for {user_id}: {e}")
        finally: conn.close()

def remove_subscription_db(user_id):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM subscriptions WHERE user_id = ?', (user_id,))
            conn.commit()
            if user_id in user_subscriptions: del user_subscriptions[user_id]
        except Exception as e: logger.error(f"❌ Error removing sub for {user_id}: {e}")
        finally: conn.close()

def add_admin_db(admin_id):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (admin_id,))
            conn.commit()
            admin_ids.add(admin_id)
        except Exception as e: logger.error(f"❌ Error adding admin {admin_id}: {e}")
        finally: conn.close()
    return True

def remove_admin_db(admin_id):
    if admin_id == OWNER_ID:
        logger.warning("Attempted to remove OWNER_ID from admins.")
        return False
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        removed = False
        try:
            c.execute('SELECT 1 FROM admins WHERE user_id = ?', (admin_id,))
            if c.fetchone():
                c.execute('DELETE FROM admins WHERE user_id = ?', (admin_id,))
                conn.commit()
                removed = c.rowcount > 0
                if removed: admin_ids.discard(admin_id)
            else:
                admin_ids.discard(admin_id)
            return removed
        except Exception as e: logger.error(f"❌ Error removing admin {admin_id}: {e}"); return False
        finally: conn.close()

def ban_user_db(user_id, reason, banned_by):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            ban_date = datetime.now().isoformat()
            c.execute('INSERT OR REPLACE INTO banned_users (user_id, reason, banned_by, ban_date) VALUES (?, ?, ?, ?)',
                      (user_id, reason, banned_by, ban_date))
            conn.commit()
            banned_users.add(user_id)
            logger.info(f"Banned user {user_id} by {banned_by}. Reason: {reason}")
            return True
        except Exception as e: logger.error(f"❌ Error banning user {user_id}: {e}"); return False
        finally: conn.close()

def unban_user_db(user_id):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM banned_users WHERE user_id = ?', (user_id,))
            conn.commit()
            banned_users.discard(user_id)
            logger.info(f"Unbanned user {user_id}")
            return True
        except Exception as e: logger.error(f"❌ Error unbanning user {user_id}: {e}"); return False
        finally: conn.close()

def set_user_limit_db(user_id, file_limit, set_by):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            set_date = datetime.now().isoformat()
            c.execute('INSERT OR REPLACE INTO user_limits (user_id, file_limit, set_by, set_date) VALUES (?, ?, ?, ?)',
                      (user_id, file_limit, set_by, set_date))
            conn.commit()
            user_limits[user_id] = file_limit
            return True
        except Exception as e: logger.error(f"❌ Error setting limit for {user_id}: {e}"); return False
        finally: conn.close()

def remove_user_limit_db(user_id):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM user_limits WHERE user_id = ?', (user_id,))
            conn.commit()
            user_limits.pop(user_id, None)
            return True
        except Exception as e: logger.error(f"❌ Error removing limit for {user_id}: {e}"); return False
        finally: conn.close()

# ============================================================
# --- Pending Files DB Helpers ---
# ============================================================
def save_pending_script_db(user_id, project_name, entry):
    """Persist a pending script entry to DB so it survives restarts."""
    import json as _json
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.execute(
                '''INSERT OR REPLACE INTO pending_scripts
                   (user_id, project_name, file_path, file_type, is_safe, security_msg, chat_id, main_file, queued_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (user_id, project_name, entry['path'], entry['type'],
                 1 if entry.get('is_safe') else 0, entry.get('security_msg', ''),
                 entry.get('chat_id', 0), entry.get('main_file', project_name),
                 datetime.now().isoformat())
            )
            conn.commit()
        except Exception as e:
            logger.error(f"❌ Error saving pending script for {user_id}/{project_name}: {e}")
        finally:
            conn.close()

def remove_pending_script_db(user_id, project_name):
    """Remove a pending script entry from DB after approval/rejection."""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.execute('DELETE FROM pending_scripts WHERE user_id = ? AND project_name = ?',
                         (user_id, project_name))
            conn.commit()
        except Exception as e:
            logger.error(f"❌ Error removing pending script for {user_id}/{project_name}: {e}")
        finally:
            conn.close()

def save_pending_zip_db(user_id, project_name, entry):
    """
    Persist a pending zip entry to DB.
    Saves the raw zip bytes to PENDING_ZIPS_DIR so they survive restarts.
    """
    import json as _json
    zip_filename = f"{user_id}_{project_name}.zip"
    zip_disk_path = os.path.join(PENDING_ZIPS_DIR, zip_filename)
    try:
        with open(zip_disk_path, 'wb') as f:
            f.write(entry['content'])
    except Exception as e:
        logger.error(f"❌ Could not save pending zip to disk for {user_id}/{project_name}: {e}")
        return
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.execute(
                '''INSERT OR REPLACE INTO pending_zips
                   (user_id, project_name, zip_path, file_name_zip, main_file, patterns, queued_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)''',
                (user_id, project_name, zip_disk_path,
                 entry.get('file_name_zip', f"{project_name}.zip"),
                 entry.get('main_file'), _json.dumps(entry.get('patterns', [])),
                 datetime.now().isoformat())
            )
            conn.commit()
        except Exception as e:
            logger.error(f"❌ Error saving pending zip for {user_id}/{project_name}: {e}")
        finally:
            conn.close()

def remove_pending_zip_db(user_id, project_name):
    """Remove a pending zip entry from DB and delete the saved zip file."""
    zip_filename = f"{user_id}_{project_name}.zip"
    zip_disk_path = os.path.join(PENDING_ZIPS_DIR, zip_filename)
    try:
        if os.path.exists(zip_disk_path):
            os.remove(zip_disk_path)
    except Exception as e:
        logger.warning(f"Could not delete pending zip file {zip_disk_path}: {e}")
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.execute('DELETE FROM pending_zips WHERE user_id = ? AND project_name = ?',
                         (user_id, project_name))
            conn.commit()
        except Exception as e:
            logger.error(f"❌ Error removing pending zip for {user_id}/{project_name}: {e}")
        finally:
            conn.close()
def create_main_menu_inline(user_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    buttons = [
        types.InlineKeyboardButton('📢 Updates Channel', url=f'https://t.me/{UPDATES_CHANNEL.replace("@", "")}'),
        types.InlineKeyboardButton('📤 Upload File', callback_data='upload'),
        types.InlineKeyboardButton('📂 Check Files', callback_data='check_files'),
        types.InlineKeyboardButton('⚡ Bot Speed', callback_data='speed'),
        types.InlineKeyboardButton('📊 Statistics', callback_data='stats'),
        types.InlineKeyboardButton('📦 Manual Install', callback_data='manual_install'),
        types.InlineKeyboardButton('👤 My Info', callback_data='my_info'),
        types.InlineKeyboardButton('📞 Contact Owner', url=f'https://t.me/{YOUR_USERNAME.replace("@", "")}')
    ]
    if user_id in admin_ids:
        admin_buttons = [
            types.InlineKeyboardButton('💳 Subscriptions', callback_data='subscription'),        # 0
            types.InlineKeyboardButton('🔒 Lock Bot' if not bot_locked else '🔓 Unlock Bot',
                                       callback_data='lock_bot' if not bot_locked else 'unlock_bot'),  # 1
            types.InlineKeyboardButton('📢 Broadcast', callback_data='broadcast'),               # 2
            types.InlineKeyboardButton('👑 Admin Panel', callback_data='admin_panel'),           # 3
            types.InlineKeyboardButton('🟢 Run All Scripts', callback_data='run_all_scripts'),   # 4
            types.InlineKeyboardButton('👥 User Management', callback_data='user_management'),   # 5
            types.InlineKeyboardButton('📋 Pending Files', callback_data='pending_files'),       # 6
            types.InlineKeyboardButton('📢 Channel Add', callback_data='channel_add'),           # 7
        ]
        # Admin layout:
        # ["📢 Updates Channel"]
        # ["📤 Upload File",      "📂 Check Files"]
        # ["⚡ Bot Speed",        "📊 Statistics"]
        # ["💳 Subscriptions",   "📢 Broadcast"]
        # ["🔒 Lock Bot",        "🟢 Run All Scripts"]
        # ["👥 User Management", "📋 Pending Files"]
        # ["👑 Admin Panel",     "📦 Manual Install"]
        # ["📢 Channel Add",     "👤 My Info"]
        # ["📞 Contact Owner"]
        markup.add(buttons[0])
        markup.add(buttons[1], buttons[2])
        markup.add(buttons[3], buttons[4])
        markup.add(admin_buttons[0], admin_buttons[2])
        markup.add(admin_buttons[1], admin_buttons[4])
        markup.add(admin_buttons[5], admin_buttons[6])
        markup.add(admin_buttons[3], buttons[5])
        markup.add(admin_buttons[7], buttons[6])
        markup.add(buttons[7])
    else:
        # User layout:
        # ["📢 Updates Channel"]
        # ["📤 Upload File",     "📂 Check Files"]
        # ["⚡ Bot Speed",       "📊 Statistics"]
        # ["📦 Manual Install",  "👤 My Info"]
        # ["📞 Contact Owner"]
        markup.add(buttons[0])
        markup.add(buttons[1], buttons[2])
        markup.add(buttons[3], buttons[4])
        markup.add(buttons[5], buttons[6])
        markup.add(buttons[7])
    return markup

def create_reply_keyboard_main_menu(user_id):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    if user_id in admin_ids:
        for row_buttons_text in ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC:
            # Dynamically swap the lock/unlock label based on current bot_locked state
            resolved = []
            for text in row_buttons_text:
                if text == "🔒 Lock Bot":
                    resolved.append("🔓 Unlock Bot" if bot_locked else "🔒 Lock Bot")
                else:
                    resolved.append(text)
            markup.add(*[types.KeyboardButton(t) for t in resolved])
    else:
        for row_buttons_text in COMMAND_BUTTONS_LAYOUT_USER_SPEC:
            markup.add(*[types.KeyboardButton(text) for text in row_buttons_text])
    return markup

def create_control_buttons(script_owner_id, project_name, is_running=True, back_callback='check_files'):
    markup = types.InlineKeyboardMarkup(row_width=2)
    if is_running:
        markup.row(
            types.InlineKeyboardButton("🔴 Stop", callback_data=f'stop_{script_owner_id}_{project_name}'),
            types.InlineKeyboardButton("🔄 Restart", callback_data=f'restart_{script_owner_id}_{project_name}')
        )
        markup.row(
            types.InlineKeyboardButton("🗑️ Delete", callback_data=f'delete_{script_owner_id}_{project_name}'),
            types.InlineKeyboardButton("📜 Logs", callback_data=f'logs_{script_owner_id}_{project_name}')
        )
    else:
        markup.row(
            types.InlineKeyboardButton("🟢 Start", callback_data=f'start_{script_owner_id}_{project_name}'),
            types.InlineKeyboardButton("🗑️ Delete", callback_data=f'delete_{script_owner_id}_{project_name}')
        )
        markup.row(
            types.InlineKeyboardButton("📜 View Logs", callback_data=f'logs_{script_owner_id}_{project_name}')
        )
    markup.row(
        types.InlineKeyboardButton("✏️ Change Main File", callback_data=f'changemain_{script_owner_id}_{project_name}')
    )
    back_label = "🔙 Back to Projects" if back_callback == 'check_files' else "🔙 Back to User's Projects"
    markup.add(types.InlineKeyboardButton(back_label, callback_data=back_callback))
    return markup

def _extract_back_callback(call):
    """Read the back button's callback_data from the current message's inline keyboard.
    This preserves the entry-point context (Check Files vs User Management) through
    all subsequent actions (start, stop, restart) without any extra state.
    Falls back to 'check_files' if the keyboard cannot be read.
    """
    try:
        keyboard = call.message.reply_markup
        if keyboard:
            for row in keyboard.keyboard:
                for btn in row:
                    if btn.callback_data and btn.callback_data.startswith('admin_user_files_'):
                        return btn.callback_data
    except Exception:
        pass
    return 'check_files'

def create_admin_panel():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        types.InlineKeyboardButton('➕ Add Admin', callback_data='add_admin'),
        types.InlineKeyboardButton('➖ Remove Admin', callback_data='remove_admin')
    )
    markup.row(types.InlineKeyboardButton('📋 List Admins', callback_data='list_admins'))
    markup.row(types.InlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

def create_subscription_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        types.InlineKeyboardButton('➕ Add Subscription', callback_data='add_subscription'),
        types.InlineKeyboardButton('➖ Remove Subscription', callback_data='remove_subscription')
    )
    markup.row(types.InlineKeyboardButton('🔍 Check Subscription', callback_data='check_subscription'))
    markup.row(types.InlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

def create_user_management_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        types.InlineKeyboardButton('🚫 Ban User', callback_data='ban_user'),
        types.InlineKeyboardButton('✅ Unban User', callback_data='unban_user')
    )
    markup.row(
        types.InlineKeyboardButton('👤 User Info', callback_data='user_info'),
        types.InlineKeyboardButton('👥 All Users', callback_data='all_users')
    )
    markup.row(
        types.InlineKeyboardButton('🔧 Set User Limit', callback_data='set_user_limit'),
        types.InlineKeyboardButton('🗑️ Remove User Limit', callback_data='remove_user_limit')
    )
    markup.row(types.InlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main'))
    return markup

# ============================================================
# --- Package Installation ---
# ============================================================
# TELEGRAM_MODULES, attempt_install_pip, attempt_install_npm are defined
# above in the Manual Module Installation System section.


# ============================================================
# --- Script Running ---
# ============================================================
def run_script(script_path, script_owner_id, user_folder, project_name, message_obj_for_reply, attempt=1, skip_deps_install=False):
    max_attempts = 2
    if attempt > max_attempts:
        bot.reply_to(message_obj_for_reply, f"❌ Failed to run project `{project_name}` after {max_attempts} attempts.", parse_mode='Markdown')
        return
    script_key = f"{script_owner_id}_{project_name}"
    logger.info(f"Attempt {attempt} to run: {script_path} (Key: {script_key})")
    try:
        if not os.path.exists(script_path):
            bot.reply_to(message_obj_for_reply, f"❌ Script for `{project_name}` not found!", parse_mode='Markdown')
            remove_user_file_db(script_owner_id, project_name)
            return
        if attempt == 1:
            # Install requirements.txt if present and not already handled by caller
            if not skip_deps_install:
                if not install_requirements_if_present(user_folder, script_owner_id, message_obj_for_reply):
                    return  # Abort if deps failed to install
            check_proc = None
            try:
                check_proc = subprocess.Popen([sys.executable, script_path], cwd=user_folder,
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                              text=True, encoding='utf-8', errors='ignore',
                                              env=get_clean_env())
                stdout, stderr = check_proc.communicate(timeout=5)
                rc = check_proc.returncode
                if rc != 0 and stderr:
                    match = re.search(r"ModuleNotFoundError: No module named '(.+?)'", stderr)
                    if match:
                        module_name = match.group(1).strip()
                        if attempt_install_pip(module_name, message_obj_for_reply):
                            bot.reply_to(message_obj_for_reply, f"🔄 Package installed. Retrying `{project_name}`...", parse_mode='Markdown')
                            time.sleep(2)
                            threading.Thread(target=run_script,
                                             args=(script_path, script_owner_id, user_folder, project_name,
                                                   message_obj_for_reply, attempt + 1, True)).start()
                            return
                        else:
                            bot.reply_to(message_obj_for_reply, f"❌ Package install failed for `{project_name}`.", parse_mode='Markdown')
                            return
                    err_summary = stderr[:500]
                    bot.reply_to(message_obj_for_reply, f"❌ Error in `{project_name}`:\n```\n{err_summary}\n```", parse_mode='Markdown')
                    return
            except subprocess.TimeoutExpired:
                logger.info("Python pre-check timed out. Proceeding to long run.")
                if check_proc and check_proc.poll() is None: check_proc.kill(); check_proc.communicate()
            except FileNotFoundError:
                bot.reply_to(message_obj_for_reply, "❌ Python interpreter not found!")
                return
            except Exception as e:
                bot.reply_to(message_obj_for_reply, f"❌ Pre-check error: {e}")
                return
            finally:
                if check_proc and check_proc.poll() is None:
                    check_proc.kill(); check_proc.communicate()

        log_file_path = os.path.join(user_folder, f"{project_name}.log")
        log_file = None
        try:
            log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
        except Exception as e:
            bot.reply_to(message_obj_for_reply, f"❌ Failed to open log file: {e}")
            return
        try:
            startupinfo = None; creationflags = 0
            if os.name == 'nt':
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = subprocess.SW_HIDE
            process = subprocess.Popen(
                [sys.executable, script_path], cwd=user_folder,
                stdout=log_file, stderr=log_file, stdin=subprocess.PIPE,
                startupinfo=startupinfo, creationflags=creationflags,
                encoding='utf-8', errors='ignore',
                env=get_clean_env()
            )
            bot_scripts[script_key] = {
                'process': process, 'log_file': log_file, 'project_name': project_name,
                'chat_id': message_obj_for_reply.chat.id, 'script_owner_id': script_owner_id,
                'start_time': datetime.now(), 'user_folder': user_folder,
                'type': 'py', 'script_key': script_key
            }
            bot.reply_to(message_obj_for_reply, f"✅ Project `{project_name}` started! (PID: {process.pid})", parse_mode='Markdown')
        except Exception as e:
            if log_file and not log_file.closed: log_file.close()
            bot.reply_to(message_obj_for_reply, f"❌ Error starting `{project_name}`: {md_escape(e)}", parse_mode='Markdown')
            if script_key in bot_scripts: del bot_scripts[script_key]
    except Exception as e:
        bot.reply_to(message_obj_for_reply, f"❌ Unexpected error running `{project_name}`: {md_escape(e)}", parse_mode='Markdown')
        if script_key in bot_scripts:
            kill_process_tree(bot_scripts[script_key])
            del bot_scripts[script_key]

def run_js_script(script_path, script_owner_id, user_folder, project_name, message_obj_for_reply, attempt=1, skip_deps_install=False):
    max_attempts = 2
    if attempt > max_attempts:
        bot.reply_to(message_obj_for_reply, f"❌ Failed to run `{project_name}` after {max_attempts} attempts.", parse_mode='Markdown')
        return
    script_key = f"{script_owner_id}_{project_name}"
    logger.info(f"Attempt {attempt} to run JS: {script_path} (Key: {script_key})")
    try:
        if not os.path.exists(script_path):
            bot.reply_to(message_obj_for_reply, f"❌ Script `{project_name}` not found!", parse_mode='Markdown')
            remove_user_file_db(script_owner_id, project_name)
            return
        if attempt == 1:
            # Install package.json deps if present and not already handled by caller
            if not skip_deps_install:
                if not install_package_json_if_present(user_folder, script_owner_id, message_obj_for_reply):
                    return  # Abort if deps failed to install
            check_proc = None
            try:
                check_proc = subprocess.Popen(['node', script_path], cwd=user_folder,
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                              text=True, encoding='utf-8', errors='ignore',
                                              env=get_clean_env())
                stdout, stderr = check_proc.communicate(timeout=5)
                rc = check_proc.returncode
                if rc != 0 and stderr:
                    match_js = re.search(r"Cannot find module '(.+?)'", stderr)
                    if match_js:
                        module_name = match_js.group(1).strip().strip("'\"")
                        if not module_name.startswith('.') and not module_name.startswith('/'):
                            if attempt_install_npm(module_name, user_folder, message_obj_for_reply):
                                bot.reply_to(message_obj_for_reply, f"🔄 NPM Install OK. Retrying `{project_name}`...", parse_mode='Markdown')
                                time.sleep(2)
                                threading.Thread(target=run_js_script,
                                                 args=(script_path, script_owner_id, user_folder, project_name,
                                                       message_obj_for_reply, attempt + 1, True)).start()
                                return
                            else:
                                bot.reply_to(message_obj_for_reply, f"❌ NPM Install failed for `{project_name}`.", parse_mode='Markdown')
                                return
                    err_summary = stderr[:500]
                    bot.reply_to(message_obj_for_reply, f"❌ JS error in `{project_name}`:\n```\n{err_summary}\n```", parse_mode='Markdown')
                    return
            except subprocess.TimeoutExpired:
                if check_proc and check_proc.poll() is None: check_proc.kill(); check_proc.communicate()
            except FileNotFoundError:
                bot.reply_to(message_obj_for_reply, "❌ `node` not found. Install Node.js.", parse_mode='Markdown')
                return
            except Exception as e:
                bot.reply_to(message_obj_for_reply, f"❌ JS pre-check error: {e}")
                return
            finally:
                if check_proc and check_proc.poll() is None: check_proc.kill(); check_proc.communicate()

        log_file_path = os.path.join(user_folder, f"{project_name}.log")
        log_file = None
        try:
            log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
        except Exception as e:
            bot.reply_to(message_obj_for_reply, f"❌ Failed to open log file: {e}")
            return
        try:
            startupinfo = None; creationflags = 0
            if os.name == 'nt':
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = subprocess.SW_HIDE
            process = subprocess.Popen(
                ['node', script_path], cwd=user_folder,
                stdout=log_file, stderr=log_file, stdin=subprocess.PIPE,
                startupinfo=startupinfo, creationflags=creationflags,
                encoding='utf-8', errors='ignore',
                env=get_clean_env()
            )
            bot_scripts[script_key] = {
                'process': process, 'log_file': log_file, 'project_name': project_name,
                'chat_id': message_obj_for_reply.chat.id, 'script_owner_id': script_owner_id,
                'start_time': datetime.now(), 'user_folder': user_folder,
                'type': 'js', 'script_key': script_key
            }
            bot.reply_to(message_obj_for_reply, f"✅ JS project `{project_name}` started! (PID: {process.pid})", parse_mode='Markdown')
        except FileNotFoundError:
            if log_file and not log_file.closed: log_file.close()
            bot.reply_to(message_obj_for_reply, "❌ `node` not found for long run.", parse_mode='Markdown')
            if script_key in bot_scripts: del bot_scripts[script_key]
        except Exception as e:
            if log_file and not log_file.closed: log_file.close()
            bot.reply_to(message_obj_for_reply, f"❌ Error starting `{project_name}`: {md_escape(e)}", parse_mode='Markdown')
            if script_key in bot_scripts: del bot_scripts[script_key]
    except Exception as e:
        bot.reply_to(message_obj_for_reply, f"❌ Unexpected error running `{project_name}`: {md_escape(e)}", parse_mode='Markdown')
        if script_key in bot_scripts:
            kill_process_tree(bot_scripts[script_key])
            del bot_scripts[script_key]

# ============================================================
# --- File Handling ---
# ============================================================
def process_zip_file(file_content, file_name_zip, user_id, user_folder, message, project_name=None, main_file_override=None):
    """Extract and run a pre-approved ZIP. Called after admin approval — no security scan."""
    temp_dir = None
    try:
        temp_dir = tempfile.mkdtemp(prefix=f"user_{user_id}_zip_run_")
        zip_path = os.path.join(temp_dir, file_name_zip)
        with open(zip_path, 'wb') as f: f.write(file_content)

        # Safe extraction
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            for member in zip_ref.infolist():
                member_path = os.path.abspath(os.path.join(temp_dir, member.filename))
                if not member_path.startswith(os.path.abspath(temp_dir)):
                    raise zipfile.BadZipFile(f"Unsafe path: {member.filename}")
            zip_ref.extractall(temp_dir)

        extracted_items = [f for f in os.listdir(temp_dir) if f != file_name_zip]
        py_files = [f for f in extracted_items if f.endswith('.py')]
        js_files = [f for f in extracted_items if f.endswith('.js')]
        req_file = 'requirements.txt' if 'requirements.txt' in extracted_items else None
        pkg_json = 'package.json' if 'package.json' in extracted_items else None

        if req_file:
            req_path = os.path.join(temp_dir, req_file)
            bot.send_message(user_id, f"🔄 Installing Python deps from `{req_file}`...", parse_mode='Markdown')
            try:
                subprocess.run([sys.executable, '-m', 'pip', 'install', '-r', req_path],
                               capture_output=True, text=True, check=True, encoding='utf-8',
                               env=get_clean_env())
                bot.send_message(user_id, f"✅ Python deps from `{req_file}` installed.", parse_mode='Markdown')
            except subprocess.CalledProcessError as e:
                bot.send_message(user_id, f"❌ Failed to install Python deps.\n```\n{(e.stderr or e.stdout)[:2000]}\n```", parse_mode='Markdown'); return
            except Exception as e:
                bot.send_message(user_id, f"❌ Error installing Python deps: {e}"); return

        if pkg_json:
            bot.send_message(user_id, f"🔄 Installing Node deps from `{pkg_json}`...", parse_mode='Markdown')
            try:
                subprocess.run(['npm', 'install'], capture_output=True, text=True,
                               check=True, cwd=temp_dir, encoding='utf-8',
                               env=get_clean_env())
                bot.send_message(user_id, f"✅ Node deps from `{pkg_json}` installed.", parse_mode='Markdown')
            except FileNotFoundError:
                bot.send_message(user_id, "❌ `npm` not found.", parse_mode='Markdown'); return
            except subprocess.CalledProcessError as e:
                bot.send_message(user_id, f"❌ Failed Node deps.\n```\n{(e.stderr or e.stdout)[:2000]}\n```", parse_mode='Markdown'); return
            except Exception as e:
                bot.send_message(user_id, f"❌ Error installing Node deps: {e}"); return

        # Determine main script
        if main_file_override:
            main_script_name = main_file_override
            file_type = 'py' if main_script_name.endswith('.py') else 'js'
        else:
            main_script_name = None; file_type = None
            preferred_py = ['main.py', 'bot.py', 'app.py']
            preferred_js = ['index.js', 'main.js', 'bot.js', 'app.js']
            for p in preferred_py:
                if p in py_files: main_script_name = p; file_type = 'py'; break
            if not main_script_name:
                for p in preferred_js:
                    if p in js_files: main_script_name = p; file_type = 'js'; break
            if not main_script_name:
                if py_files: main_script_name = py_files[0]; file_type = 'py'
                elif js_files: main_script_name = js_files[0]; file_type = 'js'
        if not main_script_name:
            bot.send_message(user_id, "❌ No `.py` or `.js` script found in archive!", parse_mode='Markdown'); return

        # Use project_name as folder, fallback to zip stem
        if not project_name:
            project_name = os.path.splitext(file_name_zip)[0]
        project_folder = get_user_folder(user_id, project_name)

        for item_name in extracted_items:
            src = os.path.join(temp_dir, item_name)
            dst = os.path.join(project_folder, item_name)
            if os.path.isdir(dst): shutil.rmtree(dst)
            elif os.path.exists(dst): os.remove(dst)
            shutil.move(src, dst)

        save_user_file(user_id, project_name, main_script_name, file_type)
        main_script_path = os.path.join(project_folder, main_script_name)
        bot.send_message(user_id, f"✅ Project `{project_name}` extracted. Starting `{main_script_name}`...", parse_mode='Markdown')
        if file_type == 'py':
            threading.Thread(target=run_script, args=(main_script_path, user_id, project_folder, project_name, message)).start()
        elif file_type == 'js':
            threading.Thread(target=run_js_script, args=(main_script_path, user_id, project_folder, project_name, message)).start()

    except zipfile.BadZipFile as e:
        bot.send_message(user_id, f"❌ Invalid/corrupted ZIP: {e}")
    except Exception as e:
        logger.error(f"❌ Error processing approved zip for {user_id}: {e}", exc_info=True)
        bot.send_message(user_id, f"❌ Error processing zip: {str(e)}")
    finally:
        if temp_dir and os.path.exists(temp_dir):
            try: shutil.rmtree(temp_dir)
            except Exception: pass


def handle_js_file(file_path, script_owner_id, user_folder, file_name, message, project_name=None):
    if not project_name:
        project_name = os.path.splitext(file_name)[0]
    try:
        save_user_file(script_owner_id, project_name, file_name, 'js')
        # Single-file project: no package.json, so scan require() calls and auto-install
        auto_install_js_requires(file_path, user_folder, script_owner_id, message)
        # skip_deps_install=True because we just handled it above
        threading.Thread(target=run_js_script, args=(file_path, script_owner_id, user_folder, project_name, message, 1, True)).start()
    except Exception as e:
        bot.reply_to(message, f"❌ Error processing JS file: {e}")

def handle_py_file(file_path, script_owner_id, user_folder, file_name, message, project_name=None):
    if not project_name:
        project_name = os.path.splitext(file_name)[0]
    try:
        save_user_file(script_owner_id, project_name, file_name, 'py')
        # Single-file project: no requirements.txt, so scan imports and auto-install
        auto_install_py_imports(file_path, user_folder, script_owner_id, message)
        # skip_deps_install=True because we just handled it above
        threading.Thread(target=run_script, args=(file_path, script_owner_id, user_folder, project_name, message, 1, True)).start()
    except Exception as e:
        bot.reply_to(message, f"❌ Error processing Python file: {e}")

# ============================================================
# --- Logic Functions ---
# ============================================================
def _logic_send_welcome(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    user_name = message.from_user.first_name
    user_username = message.from_user.username
    photo_file_id = None

    if is_user_banned(user_id):
        bot.send_message(chat_id, "🚫 You are banned from using this bot.")
        return

    if not check_force_join(message):
        return

    if bot_locked and user_id not in admin_ids:
        bot.send_message(chat_id, "🔒 *Bot Temporarily Locked*\n\nThe admin has disabled the bot. Please try again later.", parse_mode='Markdown')
        return

    # Re-register users who exist in DB (have files) but not in active_users in memory
    # This happens when the bot is restarted without persistent state in memory
    if user_id not in active_users:
        add_active_user(user_id)
        # Only notify owner about brand-new users (not re-registrations)
        if user_id not in user_files:
            user_bio = "No bio"
            photo_file_id = None
            try: user_bio = bot.get_chat(user_id).bio or "No bio"
            except Exception: pass
            try:
                photos = bot.get_user_profile_photos(user_id, limit=1)
                if photos.photos: photo_file_id = photos.photos[0][-1].file_id
            except Exception: pass
            try:
                def _md_escape(text):
                    for ch in ['\\', '_', '*', '`', '[']:
                        text = text.replace(ch, '\\' + ch)
                    return text
                safe_name = _md_escape(str(user_name))
                safe_username = _md_escape(str(user_username)) if user_username else 'N/A'
                safe_bio = _md_escape(str(user_bio))
                notif = (
                    f"🎉 *New User Joined!*\n"
                    f"──────────────────────\n\n"
                    f"👤 *Name:* {safe_name}\n"
                    f"✳️ *Username:* @{safe_username}\n"
                    f"🆔 *ID:* `{user_id}`\n"
                    f"📝 *Bio:* {safe_bio}\n"
                    f"──────────────────────")
                bot.send_message(OWNER_ID, notif, parse_mode='Markdown')
                if photo_file_id: bot.send_photo(OWNER_ID, photo_file_id, caption=f"New user {user_id}")
            except Exception as e: logger.error(f"Failed to notify owner: {e}")

    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    expiry_info = ""
    if user_id == OWNER_ID: user_status = "👑 Owner"
    elif user_id in admin_ids: user_status = "🛡️ Admin"
    elif user_id in user_subscriptions:
        expiry_date = user_subscriptions[user_id].get('expiry')
        if expiry_date and expiry_date > datetime.now():
            user_status = "⭐ Premium"
            days_left = (expiry_date - datetime.now()).days
            expiry_info = f"\n⏳ Subscription expires in: *{days_left} days*"
        else:
            user_status = "🆓 Free User"
            remove_subscription_db(user_id)
    else: user_status = "🆓 Free User"

    welcome_msg = (
        f"╔═════════════════════╗\n"
        f"      🚀 *TG Bot Hoster*\n"
        f"╚═════════════════════╝\n"
        f"👋 Hey *{user_name}*, welcome back!\n\n"
        f"──────────────────────\n"
        f"🆔 *ID:* `{user_id}`\n"
        f"✳️ *Username:* `@{user_username or 'Not set'}`\n"
        f"🏖️ *Rank:* {user_status}{expiry_info}\n"
        f"📁 *Projects:* `{current_files}` / `{limit_str}`\n"
        f"──────────────────────\n\n"
        f"⚡ *What can I do for you?*\n"
        f"› Upload `.py` / `.js` scripts or `.zip` archives\n"
        f"› Run & manage your bots 24/7\n"
        f"› Auto-install missing packages\n\n"
        f"👇 *Tap a button below to get started!*"
    )
    main_reply_markup = create_reply_keyboard_main_menu(user_id)
    try:
        if photo_file_id:
            bot.send_photo(chat_id, photo_file_id, caption=welcome_msg,
                           reply_markup=main_reply_markup, parse_mode='Markdown')
        else:
            bot.send_message(chat_id, welcome_msg, reply_markup=main_reply_markup, parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error sending welcome to {user_id}: {e}")
        try: bot.send_message(chat_id, welcome_msg, reply_markup=main_reply_markup, parse_mode='Markdown')
        except Exception as fe: logger.error(f"Fallback send_message failed: {fe}")

def _logic_updates_channel(message):
    bot.reply_to(
        message,
        "📣 *Stay in the loop!*\n\n"
        "Get notified about:\n"
        "› 🆕 New features & updates\n"
        "› 🐛 Bug fixes & patches\n"
        "› 📢 Important announcements\n\n"
        "👇 Hit the button to join now!",
        parse_mode='Markdown',
        reply_markup=types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("🚀 Join Updates Channel", url=f'https://t.me/{UPDATES_CHANNEL.replace("@", "")}')
        )
    )

def _logic_upload_file(message):
    user_id = message.from_user.id
    if is_user_banned(user_id):
        bot.reply_to(message, "🚫 You are banned from using this bot.")
        return
    if bot_locked and user_id not in admin_ids:
        bot.reply_to(message, "🔒 *Bot Temporarily Locked*\n\nFile uploads are disabled. Please try again later.", parse_mode='Markdown')
        return
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    if current_files >= file_limit:
        limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
        bot.reply_to(message, f"⚠️ File limit reached (`{current_files}/{limit_str}`). Delete files first.", parse_mode='Markdown')
        return
    bot.reply_to(message,
        "📤 *Upload Your Project*\n\n"
        "Send one of the following:\n"
        "🐍 `.py` — Python script\n"
        "🟨 `.js` — Node.js script\n"
        "🗜️ `.zip` — Full project archive\n\n"
        "💡 _All projects support_ `requirements.txt` _&_ `package.json` _— deps auto-reinstall on restart._",
        parse_mode='Markdown')

def _logic_check_files(message):
    user_id = message.from_user.id
    user_files_list = user_files.get(user_id, [])
    if not user_files_list:
        bot.reply_to(message, "📂 *Your Projects*\n\n_You have no projects yet._\n\nUse 📤 *Upload File* to add your first script!", parse_mode='Markdown')
        return
    markup = types.InlineKeyboardMarkup(row_width=1)
    for project_name, main_file, file_type in sorted(user_files_list):
        is_running = is_bot_running(user_id, project_name)
        status_icon = "🟢" if is_running else "🔴"
        markup.add(types.InlineKeyboardButton(f"{status_icon} {project_name}", callback_data=f'file_{user_id}_{project_name}'))
    bot.reply_to(message, "📂 *Your projects:*\nTap to manage.", reply_markup=markup, parse_mode='Markdown')

def _logic_bot_speed(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    start_time_ping = time.time()
    wait_msg = bot.reply_to(message, "🏃 Testing speed...")
    try:
        bot.send_chat_action(chat_id, 'typing')
        response_time = round((time.time() - start_time_ping) * 1000, 2)
        status = "🔓 Unlocked" if not bot_locked else "🔒 Locked"
        if user_id == OWNER_ID: user_level = "👑 Owner"
        elif user_id in admin_ids: user_level = "🛡️ Admin"
        elif user_id in user_subscriptions and user_subscriptions[user_id].get('expiry', datetime.min) > datetime.now():
            user_level = "⭐ Premium"
        else: user_level = "🆓 Free User"
        rating = "✅ Excellent" if response_time < 300 else ("⚠️ Moderate" if response_time < 800 else "🔴 Slow")
        speed_msg = (
            f"⚡ *Bot Speed & Status*\n"
            f"──────────────────────\n\n"
            f"🏓 *API Response:* `{response_time} ms` {rating}\n"
            f"🚦 *Bot Status:* {status}\n"
            f"🏖️ *Your Rank:* {user_level}\n"
            f"──────────────────────")
        bot.edit_message_text(speed_msg, chat_id, wait_msg.message_id, parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error during speed test: {e}")
        bot.edit_message_text("❌ Error during speed test.", chat_id, wait_msg.message_id)

def _logic_contact_owner(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton('💬 Chat with Owner', url=f'https://t.me/{YOUR_USERNAME.replace("@", "")}'))
    bot.reply_to(message,
        "📞 *Contact the Owner*\n\n"
        "Have a question, issue, or suggestion?\n"
        "The owner is ready to help you! 👇",
        reply_markup=markup, parse_mode='Markdown')

def _logic_my_info(message):
    user_id = message.from_user.id
    user_name = message.from_user.first_name or "User"
    user_username = message.from_user.username
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    expiry_info = ""
    if user_id == OWNER_ID:
        user_status = "👑 Owner"
    elif user_id in admin_ids:
        user_status = "🛡️ Admin"
    elif user_id in user_subscriptions:
        expiry_date = user_subscriptions[user_id].get('expiry')
        if expiry_date and expiry_date > datetime.now():
            user_status = "⭐ Premium"
            days_left = (expiry_date - datetime.now()).days
            hours_left = int(((expiry_date - datetime.now()).seconds) / 3600)
            expiry_info = f"\n⏳ *Subscription Expiry:* {expiry_date.strftime('%Y-%m-%d %H:%M')} UTC\n📅 *Days Remaining:* `{days_left}d {hours_left}h`"
        else:
            user_status = "🆓 Free User"
            remove_subscription_db(user_id)
    else:
        user_status = "🆓 Free User"
    running_count = sum(
        1 for sk in list(bot_scripts.keys())
        if sk.startswith(f"{user_id}_") and is_bot_running(user_id, sk.split('_', 1)[1])
    )
    is_banned = "🚫 Yes" if is_user_banned(user_id) else "✅ No"
    info_msg = (
        f"👤 *My Profile*\n"
        f"──────────────────────\n\n"
        f"🆔 *User ID:* `{user_id}`\n"
        f"📛 *Name:* {user_name}\n"
        f"✳️ *Username:* `@{user_username or 'Not set'}`\n"
        f"🏖️ *Rank:* {user_status}{expiry_info}\n"
        f"🚫 *Banned:* {is_banned}\n\n"
        f"──────────────────────\n"
        f"📁 *Projects:* `{current_files} / {limit_str}`\n"
        f"🟢 *Running Scripts:* `{running_count}`\n"
        f"──────────────────────"
    )
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🔙 Back to Main", callback_data='back_to_main'))
    bot.reply_to(message, info_msg, reply_markup=markup, parse_mode='Markdown')

def _logic_subscriptions_panel(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "💳 *Subscription Management*", reply_markup=create_subscription_menu(), parse_mode='Markdown')

def _format_uptime(seconds: float) -> str:
    """Formats a duration in seconds to  Xd Xh Xm Xs."""
    total = int(seconds)
    d, rem  = divmod(total, 86400)
    h, rem  = divmod(rem,   3600)
    m, s    = divmod(rem,   60)
    parts = []
    if d: parts.append(f"{d}d")
    if h: parts.append(f"{h}h")
    if m: parts.append(f"{m}m")
    parts.append(f"{s}s")
    return " ".join(parts)

def _logic_statistics(message):
    user_id = message.from_user.id
    total_users = len(active_users)
    total_files = sum(len(f) for f in user_files.values())
    running_count = 0
    user_running = 0
    for sk, si in list(bot_scripts.items()):
        owner_id_str = sk.split('_', 1)[0]
        if is_bot_running(int(owner_id_str), si['project_name']):
            running_count += 1
            if int(owner_id_str) == user_id: user_running += 1

    uptime_str = _format_uptime(time.time() - BOT_START_TIME)

    stats_msg = (
        f"📊 *Bot Statistics*\n"
        f"──────────────────────\n\n"
        f"👥 *Total Users:* `{total_users}`\n"
        f"🚫 *Banned Users:* `{len(banned_users)}`\n\n"
        f"📂 *Total Projects:* `{total_files}`\n"
        f"🟢 *Running Bots:* `{running_count}`\n"
        f"🤖 *Your Running Bots:* `{user_running}`\n\n"
        f"⏱️ *Uptime:* `{uptime_str}`\n"
        f"🔒 *Status:* {'🔴 Locked' if bot_locked else '🟢 Unlocked'}\n"
        f"──────────────────────")
    try:
        bot.reply_to(message, stats_msg, parse_mode='Markdown')
    except Exception:
        # Strip Markdown and retry as plain text on connection/parse errors
        plain = stats_msg.replace('*', '').replace('`', '').replace('_', '')
        try: bot.reply_to(message, plain)
        except Exception as e: logger.error(f"Stats send failed: {e}")

def _logic_broadcast_init(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    msg = bot.reply_to(message, "📢 Send message to broadcast to all active users.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_broadcast_message)

def _logic_toggle_lock_bot(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    global bot_locked
    bot_locked = not bot_locked
    status = "locked 🔒" if bot_locked else "unlocked 🔓"
    logger.warning(f"Bot {status} by Admin {message.from_user.id}")
    bot.reply_to(message, f"Bot has been *{status}*.", parse_mode='Markdown',
                 reply_markup=create_reply_keyboard_main_menu(message.from_user.id))

def _logic_admin_panel(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "👑 *Admin Panel*\nManage admins.", reply_markup=create_admin_panel(), parse_mode='Markdown')

def _logic_run_all_scripts(message_or_call):
    if isinstance(message_or_call, telebot.types.Message):
        admin_user_id = message_or_call.from_user.id
        admin_chat_id = message_or_call.chat.id
        reply_func = lambda text, **kw: bot.reply_to(message_or_call, text, **kw)
        admin_msg_obj = message_or_call
    elif isinstance(message_or_call, telebot.types.CallbackQuery):
        admin_user_id = message_or_call.from_user.id
        admin_chat_id = message_or_call.message.chat.id
        bot.answer_callback_query(message_or_call.id)
        reply_func = lambda text, **kw: bot.send_message(admin_chat_id, text, **kw)
        admin_msg_obj = message_or_call.message
    else: return

    if admin_user_id not in admin_ids:
        reply_func("⚠️ Admin permissions required.")
        return

    reply_func("⏳ Starting all user scripts... (installing deps where needed)")
    started_count = 0; skipped_files = 0

    def _start_one(target_user_id, project_name, main_file, file_type, user_folder, file_path):
        """Run in a thread: install deps then start the project."""
        try:
            if file_type == 'py':
                if not install_requirements_if_present(user_folder, target_user_id, admin_msg_obj):
                    return
                run_script(file_path, target_user_id, user_folder, project_name, admin_msg_obj,
                           attempt=1, skip_deps_install=True)
            elif file_type == 'js':
                if not install_package_json_if_present(user_folder, target_user_id, admin_msg_obj):
                    return
                run_js_script(file_path, target_user_id, user_folder, project_name, admin_msg_obj,
                              attempt=1, skip_deps_install=True)
        except Exception as e:
            logger.error(f"Error starting {project_name} for {target_user_id}: {e}")

    all_user_files_snapshot = dict(user_files)
    for target_user_id, files_for_user in all_user_files_snapshot.items():
        if not files_for_user: continue
        for project_name, main_file, file_type in files_for_user:
            if not is_bot_running(target_user_id, project_name):
                user_folder = get_user_folder(target_user_id, project_name)
                file_path = os.path.join(user_folder, main_file)
                if os.path.exists(file_path):
                    try:
                        threading.Thread(
                            target=_start_one,
                            args=(target_user_id, project_name, main_file, file_type, user_folder, file_path)
                        ).start()
                        started_count += 1
                        time.sleep(0.5)
                    except Exception as e:
                        skipped_files += 1
                        logger.error(f"Error starting {project_name} for {target_user_id}: {e}")
                else:
                    skipped_files += 1

    reply_func(f"✅ Run All Scripts Complete!\n▶️ Started: `{started_count}`\n⚠️ Skipped: `{skipped_files}`", parse_mode='Markdown')

def _logic_user_management(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "👥 *User Management*\nSelect an action:", reply_markup=create_user_management_menu(), parse_mode='Markdown')

def _logic_pending_files(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    _show_pending_files(message.chat.id, message_id=None)

def _logic_view_user_files(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    msg = bot.reply_to(message, "🔍 Enter the User ID to view their files:\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_view_user_files_id)

def process_view_user_files_id(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Not authorized.")
        return
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Cancelled.")
        return
    try:
        target_user_id = int(message.text.strip())
        if target_user_id <= 0: raise ValueError("ID must be positive")
        _show_user_files_admin(message, target_user_id)
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Must be a number.")
    except Exception as e:
        bot.reply_to(message, f"❌ Error: {e}")

def _show_user_files_admin(message_or_call, target_user_id):
    """Show files of any user to admin (send as new message)."""
    chat_id = message_or_call.chat.id if hasattr(message_or_call, 'chat') else message_or_call.message.chat.id
    files_list = user_files.get(target_user_id, [])
    if not files_list:
        bot.send_message(chat_id, f"📂 User `{target_user_id}` has no projects.", parse_mode='Markdown')
        return
    markup = types.InlineKeyboardMarkup(row_width=1)
    for project_name, main_file, file_type in sorted(files_list):
        is_running = is_bot_running(target_user_id, project_name)
        status_icon = "🟢" if is_running else "🔴"
        btn_text = f"{status_icon} {project_name}"
        markup.add(types.InlineKeyboardButton(btn_text, callback_data=f'umfile_{target_user_id}_{project_name}'))
    bot.send_message(chat_id, f"📂 *Projects for User* `{target_user_id}`:\nTap to manage.", reply_markup=markup, parse_mode='Markdown')

# ============================================================
# --- Broadcast ---
# ============================================================
def process_broadcast_message(message):
    user_id = message.from_user.id
    if user_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text and message.text.lower() == '/cancel': bot.reply_to(message, "❌ Broadcast cancelled."); return
    broadcast_content = message.text
    if not broadcast_content and not (message.photo or message.video or message.document):
        bot.reply_to(message, "⚠️ Cannot broadcast empty message. Or /cancel.")
        msg = bot.send_message(message.chat.id, "📢 Send broadcast message or /cancel.")
        bot.register_next_step_handler(msg, process_broadcast_message)
        return
    target_count = len(active_users)
    markup = types.InlineKeyboardMarkup()
    markup.row(types.InlineKeyboardButton("✅ Confirm & Send", callback_data=f"confirm_broadcast_{message.message_id}"),
               types.InlineKeyboardButton("❌ Cancel", callback_data="cancel_broadcast"))
    preview_text = broadcast_content[:1000].strip() if broadcast_content else "(Media message)"
    bot.reply_to(message, f"⚠️ *Confirm Broadcast*\n\n```\n{preview_text}\n```\nTo *{target_count}* users. Sure?",
                 reply_markup=markup, parse_mode='Markdown')

def handle_confirm_broadcast(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    if user_id not in admin_ids: bot.answer_callback_query(call.id, "⚠️ Admin only.", show_alert=True); return
    try:
        original_message = call.message.reply_to_message
        if not original_message: raise ValueError("Could not retrieve original message.")
        broadcast_text = None; broadcast_photo_id = None; broadcast_video_id = None
        if original_message.text: broadcast_text = original_message.text
        elif original_message.photo: broadcast_photo_id = original_message.photo[-1].file_id
        elif original_message.video: broadcast_video_id = original_message.video.file_id
        else: raise ValueError("No supported content for broadcast.")
        bot.answer_callback_query(call.id, "🚀 Starting broadcast...")
        bot.edit_message_text(f"📢 Broadcasting to {len(active_users)} users...", chat_id, call.message.message_id)
        threading.Thread(target=execute_broadcast,
                         args=(broadcast_text, broadcast_photo_id, broadcast_video_id,
                               original_message.caption if (broadcast_photo_id or broadcast_video_id) else None,
                               chat_id)).start()
    except ValueError as ve:
        bot.edit_message_text(f"❌ Broadcast error: {ve}", chat_id, call.message.message_id)
    except Exception as e:
        logger.error(f"Error in handle_confirm_broadcast: {e}", exc_info=True)
        bot.edit_message_text("❌ Unexpected error during broadcast.", chat_id, call.message.message_id)

def handle_cancel_broadcast(call):
    bot.answer_callback_query(call.id, "❌ Broadcast cancelled.")
    bot.delete_message(call.message.chat.id, call.message.message_id)
    if call.message.reply_to_message:
        try: bot.delete_message(call.message.chat.id, call.message.reply_to_message.message_id)
        except Exception: pass

def execute_broadcast(broadcast_text, photo_id, video_id, caption, admin_chat_id):
    sent_count = 0; failed_count = 0; blocked_count = 0
    start_time = time.time()
    users_to_broadcast = list(active_users)
    total = len(users_to_broadcast)
    batch_size = 25; delay_batches = 1.5
    for i, uid in enumerate(users_to_broadcast):
        try:
            if broadcast_text: bot.send_message(uid, broadcast_text, parse_mode='Markdown')
            elif photo_id: bot.send_photo(uid, photo_id, caption=caption, parse_mode='Markdown' if caption else None)
            elif video_id: bot.send_video(uid, video_id, caption=caption, parse_mode='Markdown' if caption else None)
            sent_count += 1
        except telebot.apihelper.ApiTelegramException as e:
            err = str(e).lower()
            if any(s in err for s in ["bot was blocked", "user is deactivated", "chat not found"]): blocked_count += 1
            elif "flood control" in err or "too many requests" in err:
                retry_after = 5
                match = re.search(r"retry after (\d+)", err)
                if match: retry_after = int(match.group(1)) + 1
                time.sleep(retry_after)
                try:
                    if broadcast_text: bot.send_message(uid, broadcast_text, parse_mode='Markdown')
                    elif photo_id: bot.send_photo(uid, photo_id, caption=caption)
                    sent_count += 1
                except Exception: failed_count += 1
            else: failed_count += 1
        except Exception: failed_count += 1
        if (i + 1) % batch_size == 0 and i < total - 1: time.sleep(delay_batches)
        elif i % 5 == 0: time.sleep(0.2)
    duration = round(time.time() - start_time, 2)
    result = (f"📢 *Broadcast Complete!*\n\n✅ Sent: `{sent_count}`\n❌ Failed: `{failed_count}`\n"
              f"🚫 Blocked/Inactive: `{blocked_count}`\n👥 Targets: `{total}`\n⏱️ Duration: `{duration}s`")
    try: bot.send_message(admin_chat_id, result, parse_mode='Markdown')
    except Exception as e: logger.error(f"Failed to send broadcast result: {e}")

# ============================================================
# --- Command Handlers ---
# ============================================================
@bot.message_handler(commands=['start'])
def command_send_welcome(message): _logic_send_welcome(message)

@bot.message_handler(commands=['help'])
def command_help(message): _logic_help(message)

@bot.message_handler(commands=['status'])
def command_show_status(message): _logic_statistics(message)

@bot.message_handler(commands=['ping'])
def ping(message):
    start_ping_time = time.time()
    msg = bot.reply_to(message, "Pong!")
    latency = round((time.time() - start_ping_time) * 1000, 2)
    bot.edit_message_text(f"🏓 Pong! Latency: `{latency} ms`", message.chat.id, msg.message_id, parse_mode='Markdown')

def _logic_help(message):
    help_msg = (
        "       📖 Help & Guide\n"
        "──────────────────────\n"
        "🤖 *TG Bot Hoster* runs your Telegram bots 24/7 — just upload and go!\n\n"
        "──────────────────────\n"
        "⚡ *Quick Commands*\n\n"
        "📤 `/uploadfile` — Upload a script\n"
        "📂 `/checkfiles` — Manage your bots\n"
        "📦 `/manualinstall` — Install a package\n"
        "👤 `/myinfo` — Your profile & usage\n"
        "🏓 `/ping` — Check response speed\n\n"
        "──────────────────────\n"
        "📁 *Supported Formats*\n\n"
        "🐍 `.py` — Python scripts\n"
        "🟨 `.js` — Node.js scripts\n"
        "📦 `.zip` — Full projects with multiple files"
    )
    bot.reply_to(message, help_msg, parse_mode='Markdown')

def _logic_channel_add(message, override_user_id=None):
    """Admin-only: manage mandatory join channels."""
    check_id = override_user_id if override_user_id is not None else message.from_user.id
    if check_id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    markup = types.InlineKeyboardMarkup(row_width=1)
    if force_join_channels:
        for e in force_join_channels:
            markup.add(types.InlineKeyboardButton(
                f"🔴 Remove {e['title']}",
                callback_data=f"remove_force_join_{e['channel']}"))
    markup.add(types.InlineKeyboardButton("➕ Add Channel", callback_data="set_force_join"))
    if force_join_channels:
        ch_list = '\n'.join(f"  {i+1}. *{e['title']}*" for i, e in enumerate(force_join_channels))
        status = (
            f"🔒 *Access restricted — {len(force_join_channels)} channel(s) active.*\n"
            f"Users must join all channels before using this bot.\n\n"
            f"──────────────────────\n"
            f"📋 *Required Channels:*\n{ch_list}\n\n"
            f"──────────────────────\n"
            f"👇 Manage channels below:"
        )
    else:
        status = (
            "🔕 *No channels active.*\n"
            "Users can access the bot freely.\n\n"
            "──────────────────────\n"
            "👇 Add a channel to restrict access:"
        )
    bot.reply_to(
        message,
        f"   📢 Force Join Channels\n"
        f"──────────────────────\n"
        f"{status}",
        parse_mode='Markdown',
        reply_markup=markup
    )

BUTTON_TEXT_TO_LOGIC = {
    "📢 Updates Channel": _logic_updates_channel,
    "📤 Upload File": _logic_upload_file,
    "📂 Check Files": _logic_check_files,
    "⚡ Bot Speed": _logic_bot_speed,
    "📞 Contact Owner": _logic_contact_owner,
    "📊 Statistics": _logic_statistics,
    "💳 Subscriptions": _logic_subscriptions_panel,
    "📢 Broadcast": _logic_broadcast_init,
    "🔒 Lock Bot": _logic_toggle_lock_bot,
    "🔓 Unlock Bot": _logic_toggle_lock_bot,
    "🟢 Run All Code": _logic_run_all_scripts,
    "👑 Admin Panel": _logic_admin_panel,
    "👥 User Management": _logic_user_management,
    "📋 Pending Files": _logic_pending_files,
    "📦 Manual Install": _logic_manual_install,
    "🛠️ Manual Install": _logic_manual_install,
    "👤 My Info": _logic_my_info,
    "📢 Channel Add": _logic_channel_add,
}

def setup_command_menu():
    """Register the bot's slash-command menu with Telegram.

    • Regular users see a concise set of everyday commands.
    • Each admin/owner gets an extended menu that includes all
      admin-only commands, set via per-chat scope so it never
      leaks to normal users.
    """
    # ------------------------------------------------------------------
    # Commands shown to every user (default scope)
    # ------------------------------------------------------------------
    user_commands = [
        types.BotCommand('start',          '🏠 Start / show main menu'),
        types.BotCommand('help',           '❓ Show help & main menu'),
        types.BotCommand('uploadfile',     '📤 Upload a .py / .js / .zip file'),
        types.BotCommand('checkfiles',     '📂 List & manage your files'),
        types.BotCommand('statistics',     '📊 View bot statistics'),
        types.BotCommand('botspeed',       '⚡ Test bot response speed'),
        types.BotCommand('updateschannel', '📢 Join the updates channel'),
        types.BotCommand('contactowner',   '📞 Contact the bot owner'),
        types.BotCommand('ping',           '🏓 Ping the bot'),
        types.BotCommand('manualinstall',  '📦 Install a Python / Node.js module'),
        types.BotCommand('myinfo',         '👤 View your profile, status & file usage'),
    ]

    # ------------------------------------------------------------------
    # Extra commands shown only to admins/owner (per-chat scope)
    # ------------------------------------------------------------------
    admin_extra_commands = [
        types.BotCommand('subscriptions',   '💳 Manage user subscriptions'),
        types.BotCommand('broadcast',       '📢 Broadcast a message to all users'),
        types.BotCommand('lockbot',         '🔒 Toggle bot lock on/off'),
        types.BotCommand('runallcode',  '🟢 Start all uploaded scripts'),
        types.BotCommand('adminpanel',      '👑 Open the admin panel'),
        types.BotCommand('usermanagement',  '👥 Ban / unban / inspect users'),
        types.BotCommand('channeladd',      '📢 Set / remove mandatory join channel'),
    ]

    try:
        # Set default scope for all users
        bot.set_my_commands(user_commands, scope=types.BotCommandScopeDefault())
        logger.info("✅ Command menu set for all users.")
    except Exception as e:
        logger.error(f"❌ Failed to set default command menu: {e}")

    # Set extended menu for each admin individually
    for admin_id in admin_ids:
        try:
            bot.set_my_commands(
                user_commands + admin_extra_commands,
                scope=types.BotCommandScopeChat(chat_id=admin_id)
            )
            logger.info(f"✅ Extended command menu set for admin {admin_id}.")
        except Exception as e:
            logger.error(f"❌ Failed to set admin command menu for {admin_id}: {e}")


@bot.message_handler(func=lambda message: message.text in BUTTON_TEXT_TO_LOGIC)
def handle_button_text(message):
    if is_user_banned(message.from_user.id):
        bot.reply_to(message, "🚫 You are banned from using this bot.")
        return
    # Allow these buttons without force-join check
    _no_join_check = {"📢 Updates Channel", "📞 Contact Owner", "📢 Channel Add"}
    if message.text not in _no_join_check and not check_force_join(message):
        return
    logic_func = BUTTON_TEXT_TO_LOGIC.get(message.text)
    if logic_func: logic_func(message)

@bot.message_handler(commands=['updateschannel'])
def cmd_updates_channel(message): _logic_updates_channel(message)
@bot.message_handler(commands=['uploadfile'])
def cmd_upload_file(message): _logic_upload_file(message)
@bot.message_handler(commands=['checkfiles'])
def cmd_check_files(message): _logic_check_files(message)
@bot.message_handler(commands=['botspeed'])
def cmd_bot_speed(message): _logic_bot_speed(message)
@bot.message_handler(commands=['contactowner'])
def cmd_contact_owner(message): _logic_contact_owner(message)
@bot.message_handler(commands=['subscriptions'])
def cmd_subscriptions(message): _logic_subscriptions_panel(message)
@bot.message_handler(commands=['statistics'])
def cmd_statistics(message): _logic_statistics(message)
@bot.message_handler(commands=['broadcast'])
def cmd_broadcast(message): _logic_broadcast_init(message)
@bot.message_handler(commands=['lockbot'])
def cmd_lock_bot(message): _logic_toggle_lock_bot(message)
@bot.message_handler(commands=['adminpanel'])
def cmd_admin_panel(message): _logic_admin_panel(message)
@bot.message_handler(commands=['runallcode'])
def cmd_run_all(message): _logic_run_all_scripts(message)
@bot.message_handler(commands=['usermanagement'])
def cmd_user_management(message): _logic_user_management(message)
@bot.message_handler(commands=['manualinstall'])
def cmd_manual_install(message): _logic_manual_install(message)
@bot.message_handler(commands=['myinfo'])
def cmd_my_info(message): _logic_my_info(message)
@bot.message_handler(commands=['channeladd'])
def cmd_channel_add(message): _logic_channel_add(message)

# ============================================================
# --- Document Handler ---
# ============================================================
@bot.message_handler(content_types=['document'])
def handle_file_upload_doc(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    doc = message.document
    logger.info(f"Doc from {user_id}: {doc.file_name} ({doc.mime_type}), Size: {doc.file_size}")

    if is_user_banned(user_id):
        bot.reply_to(message, "🚫 You are banned from using this bot.")
        return
    if not check_force_join(message):
        return
    if bot_locked and user_id not in admin_ids:
        bot.reply_to(message, "⚠️ Bot locked, cannot accept files.")
        return
    # Redirect users who haven't done /start yet
    if user_id not in active_users:
        bot.reply_to(message, "👋 Please run /start first to register, then upload your file.")
        return

    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    if current_files >= file_limit:
        limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
        bot.reply_to(message, f"⚠️ File limit (`{current_files}/{limit_str}`) reached. Delete files first.", parse_mode='Markdown')
        return

    file_name = doc.file_name
    if not file_name: bot.reply_to(message, "⚠️ No file name."); return
    file_ext = os.path.splitext(file_name)[1].lower()
    if file_ext not in ['.py', '.js', '.zip']:
        bot.reply_to(message, "⚠️ Unsupported type! Only `.py`, `.js`, `.zip` allowed.", parse_mode='Markdown')
        return
    max_file_size = 20 * 1024 * 1024
    if doc.file_size > max_file_size:
        bot.reply_to(message, f"⚠️ File too large (Max: 20 MB)."); return

    try:
        try:
            bot.forward_message(OWNER_ID, chat_id, message.message_id)
            bot.send_message(OWNER_ID, f"⬆️ File `{file_name}` from `{user_id}`", parse_mode='Markdown')
        except Exception as e: logger.error(f"Failed to forward to OWNER: {e}")

        download_wait_msg = bot.reply_to(message, f"⏳ Downloading `{file_name}`...", parse_mode='Markdown')
        file_info_tg = bot.get_file(doc.file_id)
        downloaded_file_content = bot.download_file(file_info_tg.file_path)
        bot.edit_message_text(f"✅ Downloaded `{file_name}`. Now let's set up the project...", chat_id, download_wait_msg.message_id, parse_mode='Markdown')

        # Store state and ask for project name
        pending_file_uploads[user_id] = {
            'file_content': downloaded_file_content,
            'file_name': file_name,
            'file_ext': file_ext,
            'project_name': None,
        }
        ask_msg = bot.send_message(
            chat_id,
            "📁 *New Upload — Project Name*\n\n"
            "Give this upload a project name:\n"
            "• It will appear in your control panel\n"
            "• Example: `MyBot` or `NotificationBot`\n\n"
            "/cancel to abort.",
            parse_mode='Markdown'
        )
        bot.register_next_step_handler(ask_msg, process_upload_project_name)

    except telebot.apihelper.ApiTelegramException as e:
        logger.error(f"Telegram API Error for {user_id}: {e}")
        if "file is too big" in str(e).lower():
            bot.reply_to(message, "❌ File too large to download (~20MB limit).")
        else:
            bot.reply_to(message, f"❌ Telegram API Error: {str(e)}.")
    except Exception as e:
        logger.error(f"❌ General error for {user_id}: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Unexpected error: {str(e)}")


def process_upload_project_name(message):
    """Step 1: User provides the project name."""
    user_id = message.from_user.id
    if message.text and message.text.strip().lower() == '/cancel':
        pending_file_uploads.pop(user_id, None)
        bot.reply_to(message, "❌ Upload cancelled.")
        return
    if user_id not in pending_file_uploads:
        bot.reply_to(message, "⚠️ No pending upload found. Please send your file again.")
        return

    raw_name = (message.text or '').strip()
    # Sanitise: keep only alphanumeric, dash, underscore
    project_name = re.sub(r'[^\w\-]', '_', raw_name)[:40]
    if not project_name:
        msg = bot.reply_to(message, "⚠️ Invalid name. Use letters, numbers, dashes, or underscores.\nTry again or /cancel.")
        bot.register_next_step_handler(msg, process_upload_project_name)
        return

    # Check duplicate project name for this user
    existing_projects = [pn for pn, _, _ in user_files.get(user_id, [])]
    if project_name in existing_projects:
        msg = bot.reply_to(message, f"⚠️ You already have a project named `{project_name}`.\nChoose a different name or /cancel.", parse_mode='Markdown')
        bot.register_next_step_handler(msg, process_upload_project_name)
        return

    pending_file_uploads[user_id]['project_name'] = project_name
    file_ext = pending_file_uploads[user_id]['file_ext']

    if file_ext == '.zip':
        # For ZIPs, also ask for main file
        msg = bot.send_message(
            message.chat.id,
            f"✅ Project name set to `{project_name}`.\n\n"
            "📁 *Step 2 of 2 — Main File*\n\n"
            "Send the main script filename to run:\n"
            "• Python: `bot.py`, `main.py`, `app.py`…\n"
            "• Node.js: `index.js`, `bot.js`…\n\n"
            "Type /skip to auto-detect, or /cancel to abort.",
            parse_mode='Markdown'
        )
        bot.register_next_step_handler(msg, process_upload_main_file)
    else:
        # For .py/.js: the uploaded file itself is the main file; skip step 2
        pending_file_uploads[user_id]['main_file'] = pending_file_uploads[user_id]['file_name']
        _finalize_upload(message, user_id)


def process_upload_main_file(message):
    """Step 2: User provides the main file name (ZIP uploads only)."""
    user_id = message.from_user.id
    text = (message.text or '').strip()
    if text.lower() == '/cancel':
        pending_file_uploads.pop(user_id, None)
        bot.reply_to(message, "❌ Upload cancelled.")
        return
    if user_id not in pending_file_uploads:
        bot.reply_to(message, "⚠️ No pending upload found. Please send your file again.")
        return

    if text.lower() == '/skip':
        pending_file_uploads[user_id]['main_file'] = None  # will auto-detect
        bot.reply_to(message, "⏭️ Skipped — main file will be auto-detected from the archive.")
    else:
        main_file = text
        if not (main_file.endswith('.py') or main_file.endswith('.js')):
            msg = bot.reply_to(message, "⚠️ Main file must end in `.py` or `.js`.\nTry again, /skip to auto-detect, or /cancel.", parse_mode='Markdown')
            bot.register_next_step_handler(msg, process_upload_main_file)
            return
        pending_file_uploads[user_id]['main_file'] = main_file
        bot.reply_to(message, f"✅ Main file set to `{main_file}`.", parse_mode='Markdown')

    _finalize_upload(message, user_id)


def _finalize_upload(message, user_id):
    """Process the saved file now that we have project_name and main_file."""
    chat_id = message.chat.id
    if user_id not in pending_file_uploads:
        bot.send_message(chat_id, "⚠️ Upload state lost. Please send the file again.")
        return

    state = pending_file_uploads.pop(user_id)
    file_content = state['file_content']
    file_name = state['file_name']
    file_ext = state['file_ext']
    project_name = state['project_name']
    main_file = state.get('main_file')

    project_folder = get_user_folder(user_id, project_name)

    if file_ext == '.zip':
        # Pass project_name and optional main_file into zip processing
        threading.Thread(
            target=_queue_zip_for_approval,
            args=(file_content, file_name, user_id, project_name, main_file, message)
        ).start()
    else:
        # Single script file
        file_path = os.path.join(project_folder, file_name)
        with open(file_path, 'wb') as f: f.write(file_content)
        is_safe, security_msg = check_code_security(file_path, file_ext.lstrip('.'))

        if user_id not in pending_script_files: pending_script_files[user_id] = {}
        pending_script_files[user_id][project_name] = {
            'path': file_path, 'type': file_ext.lstrip('.'),
            'is_safe': is_safe, 'security_msg': security_msg,
            'chat_id': chat_id, 'project_name': project_name,
            'main_file': file_name,
        }
        save_pending_script_db(user_id, project_name, pending_script_files[user_id][project_name])
        markup = types.InlineKeyboardMarkup()
        markup.row(
            types.InlineKeyboardButton("✅ Approve", callback_data=f"approve_file_{user_id}_{project_name}"),
            types.InlineKeyboardButton("❌ Reject", callback_data=f"reject_file_{user_id}_{project_name}")
        )
        markup.row(types.InlineKeyboardButton("📋 View in Pending Files", callback_data=f"pending_user_{user_id}"))
        if not is_safe:
            try:
                with open(file_path, 'r', encoding='utf-8', errors='ignore') as _fscan:
                    _content = _fscan.read()
                found_patterns = [p for p in DANGEROUS_PATTERNS if re.search(p, _content, re.IGNORECASE)]
                pattern_lines = '\n'.join(f"  ⚠️ `{p}`" for p in found_patterns[:10])
                if len(found_patterns) > 10:
                    pattern_lines += f"\n  ... and `{len(found_patterns) - 10}` more"
                danger_detail = f"🚨 *Dangerous Patterns Found:* `{len(found_patterns)}`\n{pattern_lines}"
            except Exception:
                danger_detail = f"🚨 *Security Issue:* `{security_msg}`"
        else:
            danger_detail = "✅ *Security:* No dangerous patterns detected"
        warning = (f"🔔 *New File Upload — Review Required*\n\n"
                   f"👤 User: `{user_id}`\n"
                   f"📦 Project: `{project_name}`\n"
                   f"📁 File: `{file_name}` (`.{file_ext.lstrip('.')}`)\n\n"
                   f"{danger_detail}")
        for aid in admin_ids:
            try: bot.send_message(aid, warning, reply_markup=markup, parse_mode='Markdown')
            except Exception: pass
        bot.send_message(chat_id,
            f"✅ Project `{project_name}` queued for review. You'll be notified upon approval.",
            parse_mode='Markdown')


def _queue_zip_for_approval(file_content, file_name_zip, user_id, project_name, main_file, message):
    """Scan and queue a ZIP upload for admin approval, now with project_name attached."""
    temp_dir = None
    try:
        temp_dir = tempfile.mkdtemp(prefix=f"user_{user_id}_zip_")
        zip_path = os.path.join(temp_dir, file_name_zip)
        with open(zip_path, 'wb') as f: f.write(file_content)

        is_safe, security_msg = scan_zip_security(zip_path)

        all_found = []
        try:
            with zipfile.ZipFile(zip_path, 'r') as _zref:
                for _fi in _zref.infolist():
                    if _fi.filename.endswith(('.py', '.js', '.zip', '.txt', '.sh', '.bat', '.cmd')):
                        with _zref.open(_fi.filename) as _f:
                            try:
                                _content = _f.read().decode('utf-8', errors='ignore')
                            except Exception:
                                continue
                            for _p in DANGEROUS_PATTERNS:
                                if _p not in all_found and re.search(_p, _content, re.IGNORECASE):
                                    all_found.append(_p)
        except Exception:
            pass

        if user_id not in pending_zip_files: pending_zip_files[user_id] = {}
        pending_zip_files[user_id][project_name] = {
            'content': file_content,
            'patterns': all_found,
            'file_name_zip': file_name_zip,
            'project_name': project_name,
            'main_file': main_file,
        }
        save_pending_zip_db(user_id, project_name, pending_zip_files[user_id][project_name])

        markup_approval = types.InlineKeyboardMarkup()
        markup_approval.row(
            types.InlineKeyboardButton("✅ Approve", callback_data=f"approve_zip_{user_id}_{project_name}"),
            types.InlineKeyboardButton("❌ Reject", callback_data=f"reject_zip_{user_id}_{project_name}")
        )
        markup_approval.row(types.InlineKeyboardButton("📋 View in Pending Files", callback_data=f"pending_user_{user_id}"))

        if all_found:
            pattern_lines = '\n'.join(f"  ⚠️ `{p}`" for p in all_found[:10])
            if len(all_found) > 10:
                pattern_lines += f"\n  ... and `{len(all_found) - 10}` more"
            danger_detail = f"🚨 *Dangerous Patterns Found:* `{len(all_found)}`\n{pattern_lines}"
        else:
            danger_detail = "✅ *Security:* No dangerous patterns detected"

        warning = (f"🔔 *New ZIP Upload — Review Required*\n\n"
                   f"👤 User: `{user_id}`\n"
                   f"📦 Project: `{project_name}`\n"
                   f"📁 File: `{file_name_zip}`\n\n"
                   f"{danger_detail}")
        for aid in admin_ids:
            try: bot.send_message(aid, warning, reply_markup=markup_approval, parse_mode='Markdown')
            except Exception: pass
        bot.send_message(message.chat.id,
            f"✅ Project `{project_name}` is under review. You'll be notified upon approval.",
            parse_mode='Markdown')

    except zipfile.BadZipFile as e:
        bot.send_message(message.chat.id, f"❌ Invalid/corrupted ZIP: {e}")
    except Exception as e:
        logger.error(f"❌ Error queuing zip for {user_id}: {e}", exc_info=True)
        bot.send_message(message.chat.id, f"❌ Error processing zip: {str(e)}")
    finally:
        if temp_dir and os.path.exists(temp_dir):
            try: shutil.rmtree(temp_dir)
            except Exception: pass

# ============================================================
# --- Callback Query Handler ---
# ============================================================
@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    user_id = call.from_user.id
    data = call.data
    logger.info(f"Callback: User={user_id}, Data='{data}'")

    if is_user_banned(user_id) and data not in ['back_to_main']:
        bot.answer_callback_query(call.id, "🚫 You are banned from using this bot.", show_alert=True)
        return

    if bot_locked and user_id not in admin_ids and data not in ['back_to_main', 'speed', 'stats', 'my_info']:
        bot.answer_callback_query(call.id, "⚠️ Bot locked by admin.", show_alert=True)
        return

    try:
        if data == 'upload': upload_callback(call)
        elif data == 'check_files': check_files_callback(call)
        elif data.startswith('file_'): file_control_callback(call)
        elif data.startswith('umfile_'): um_file_control_callback(call)
        elif data.startswith('changemain_'): change_main_file_callback(call)
        elif data.startswith('start_'): start_bot_callback(call)
        elif data.startswith('stop_'): stop_bot_callback(call)
        elif data.startswith('restart_'): restart_bot_callback(call)
        elif data.startswith('delete_'): delete_bot_callback(call)
        elif data.startswith('logs_'): logs_bot_callback(call)
        elif data == 'speed': speed_callback(call)
        elif data == 'my_info': my_info_callback(call)
        elif data == 'back_to_main': back_to_main_callback(call)
        elif data.startswith('confirm_broadcast_'): handle_confirm_broadcast(call)
        elif data == 'cancel_broadcast': handle_cancel_broadcast(call)
        elif data == 'noop': bot.answer_callback_query(call.id)
        elif data == 'manual_install':
            bot.answer_callback_query(call.id)
            manual_install_module_init(call.message)
        # Admin callbacks
        elif data == 'subscription': admin_required_callback(call, subscription_management_callback)
        elif data == 'stats': stats_callback(call)
        elif data == 'lock_bot': admin_required_callback(call, lock_bot_callback)
        elif data == 'unlock_bot': admin_required_callback(call, unlock_bot_callback)
        elif data == 'run_all_scripts': admin_required_callback(call, run_all_scripts_callback)
        elif data == 'broadcast': admin_required_callback(call, broadcast_init_callback)
        elif data == 'admin_panel': admin_required_callback(call, admin_panel_callback)
        elif data == 'add_admin': owner_required_callback(call, add_admin_init_callback)
        elif data == 'remove_admin': owner_required_callback(call, remove_admin_init_callback)
        elif data == 'list_admins': admin_required_callback(call, list_admins_callback)
        elif data == 'add_subscription': admin_required_callback(call, add_subscription_init_callback)
        elif data == 'remove_subscription': admin_required_callback(call, remove_subscription_init_callback)
        elif data == 'check_subscription': admin_required_callback(call, check_subscription_init_callback)
        # User Management callbacks
        elif data == 'user_management': admin_required_callback(call, user_management_callback)
        elif data == 'ban_user': admin_required_callback(call, ban_user_callback)
        elif data == 'unban_user': admin_required_callback(call, unban_user_callback)
        elif data == 'user_info': admin_required_callback(call, user_info_callback)
        elif data == 'all_users': admin_required_callback(call, all_users_callback)
        elif data == 'set_user_limit': admin_required_callback(call, set_user_limit_callback)
        elif data == 'remove_user_limit': admin_required_callback(call, remove_user_limit_callback)
        elif data.startswith('users_page_'): admin_required_callback(call, handle_users_page)
        elif data == 'view_user_files': admin_required_callback(call, view_user_files_callback)
        elif data == 'pending_files': admin_required_callback(call, pending_files_callback)
        elif data.startswith('pending_user_'): admin_required_callback(call, pending_user_callback)
        elif data.startswith('chat_user_'): admin_required_callback(call, chat_user_callback)
        elif data.startswith('admin_user_files_'): admin_required_callback(call, admin_user_files_callback)
        # File Approval callbacks
        elif data.startswith('approve_file_'): admin_required_callback(call, process_approve_file)
        elif data.startswith('reject_file_'): admin_required_callback(call, process_reject_file)
        elif data.startswith('approve_zip_'): admin_required_callback(call, process_approve_zip)
        elif data.startswith('reject_zip_'): admin_required_callback(call, process_reject_zip)
        # Force Join Channel callbacks
        elif data == 'channel_add': admin_required_callback(call, lambda c: _logic_channel_add(c.message, override_user_id=c.from_user.id))
        elif data == 'set_force_join': admin_required_callback(call, set_force_join_callback)
        elif data.startswith('remove_force_join_'): admin_required_callback(call, remove_force_join_callback)
        elif data == 'check_joined': check_joined_callback(call)
        else:
            bot.answer_callback_query(call.id, "Unknown action.")
            logger.warning(f"Unhandled callback: {data} from {user_id}")
    except Exception as e:
        logger.error(f"Error handling callback '{data}' for {user_id}: {e}", exc_info=True)
        try: bot.answer_callback_query(call.id, "Error processing request.", show_alert=True)
        except Exception: pass

def admin_required_callback(call, func_to_run):
    if call.from_user.id not in admin_ids:
        bot.answer_callback_query(call.id, "⚠️ Admin permissions required.", show_alert=True)
        return
    func_to_run(call)

def owner_required_callback(call, func_to_run):
    if call.from_user.id != OWNER_ID:
        bot.answer_callback_query(call.id, "⚠️ Owner permissions required.", show_alert=True)
        return
    func_to_run(call)

# ============================================================
# --- User Callbacks ---
# ============================================================
def change_main_file_callback(call):
    """Let the user change the main file of an existing project."""
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
        user_files_list = user_files.get(script_owner_id, [])
        if not any(f[0] == project_name for f in user_files_list):
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True); return
        bot.answer_callback_query(call.id)
        msg = bot.send_message(
            call.message.chat.id,
            f"📁 *Change Main File — {project_name}*\n\n"
            f"Send the new main script filename to run:\n"
            f"• Python: `bot.py`, `main.py`, `app.py`…\n"
            f"• Node.js: `index.js`, `bot.js`…\n\n"
            f"The file must already exist inside the project folder.\n\n"
            f"/cancel to abort.",
            parse_mode='Markdown'
        )
        bot.register_next_step_handler(msg, process_change_main_file, script_owner_id, project_name, call.message)
    except Exception as e:
        logger.error(f"Error in change_main_file_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error.", show_alert=True)

def process_change_main_file(message, script_owner_id, project_name, original_msg):
    """Process the new main file name provided by the user."""
    if message.text and message.text.strip().lower() == '/cancel':
        bot.reply_to(message, "❌ Change cancelled.")
        return
    new_main_file = (message.text or '').strip()
    if not (new_main_file.endswith('.py') or new_main_file.endswith('.js')):
        msg = bot.reply_to(message, "⚠️ File must end in `.py` or `.js`. Try again or /cancel.", parse_mode='Markdown')
        bot.register_next_step_handler(msg, process_change_main_file, script_owner_id, project_name, original_msg)
        return
    project_folder = get_user_folder(script_owner_id, project_name)
    new_file_path = os.path.join(project_folder, new_main_file)
    if not os.path.exists(new_file_path):
        msg = bot.reply_to(message,
            f"⚠️ `{new_main_file}` not found inside project `{project_name}`.\n"
            f"Make sure the file was uploaded as part of the project. Try again or /cancel.",
            parse_mode='Markdown')
        bot.register_next_step_handler(msg, process_change_main_file, script_owner_id, project_name, original_msg)
        return
    if update_main_file_db(script_owner_id, project_name, new_main_file):
        bot.reply_to(message, f"✅ Main file for project `{project_name}` updated to `{new_main_file}`.\nRestart the project to apply the change.", parse_mode='Markdown')
    else:
        bot.reply_to(message, "❌ Failed to update main file. Please try again.")

def upload_callback(call):
    user_id = call.from_user.id
    if is_user_banned(user_id):
        bot.answer_callback_query(call.id, "🚫 You are banned.", show_alert=True); return
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    if current_files >= file_limit:
        limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
        bot.answer_callback_query(call.id, f"⚠️ File limit ({current_files}/{limit_str}) reached.", show_alert=True)
        return
    bot.answer_callback_query(call.id)
    bot.send_message(call.message.chat.id,
        "📤 *Upload Your Project*\n\n"
        "Send one of the following:\n"
        "🐍 `.py` — Python script\n"
        "🟨 `.js` — Node.js script\n"
        "🗜️ `.zip` — Full project archive\n\n"
        "💡 _All projects support_ `requirements.txt` _&_ `package.json` _— deps auto-reinstall on restart._",
        parse_mode='Markdown')

def check_files_callback(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    user_files_list = user_files.get(user_id, [])
    if not user_files_list:
        bot.answer_callback_query(call.id, "⚠️ No projects uploaded.", show_alert=True)
        try:
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("🔙 Back to Main", callback_data='back_to_main'))
            bot.edit_message_text("📂 *Your projects:*\n\n_(No projects uploaded yet)_", chat_id,
                                  call.message.message_id, reply_markup=markup, parse_mode='Markdown')
        except Exception: pass
        return
    bot.answer_callback_query(call.id)
    markup = types.InlineKeyboardMarkup(row_width=1)
    for project_name, main_file, file_type in sorted(user_files_list):
        is_running = is_bot_running(user_id, project_name)
        status_icon = "🟢" if is_running else "🔴"
        markup.add(types.InlineKeyboardButton(f"{status_icon} {project_name}", callback_data=f'file_{user_id}_{project_name}'))
    markup.add(types.InlineKeyboardButton("🔙 Back to Main", callback_data='back_to_main'))
    try:
        bot.edit_message_text("📂 *Your projects:*\nTap to manage.", chat_id, call.message.message_id,
                              reply_markup=markup, parse_mode='Markdown')
    except telebot.apihelper.ApiTelegramException as e:
        if "message is not modified" not in str(e): logger.error(f"Error editing file list: {e}")

def file_control_callback(call):
    """File control panel opened from Check Files — back button returns to own file list."""
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ You can only manage your own projects.", show_alert=True)
            check_files_callback(call); return
        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == project_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True)
            check_files_callback(call); return
        bot.answer_callback_query(call.id)
        _, main_file, file_type = file_info
        is_running = is_bot_running(script_owner_id, project_name)
        status_text = '🟢 Running' if is_running else '🔴 Stopped'
        try:
            bot.edit_message_text(
                f"⚙️ *Project:* `{project_name}`\n"
                f"📄 *Main File:* `{main_file}` `({file_type})`\n"
                f"👤 Owner: `{script_owner_id}`\n"
                f"📊 Status: {status_text}",
                call.message.chat.id, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, project_name, is_running, 'check_files'),
                parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
            if "message is not modified" not in str(e): raise
    except (ValueError, IndexError) as ve:
        logger.error(f"Error parsing file control: {ve}")
        bot.answer_callback_query(call.id, "Error: Invalid action data.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in file_control_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "An error occurred.", show_alert=True)

def um_file_control_callback(call):
    """File control panel opened from User Management — back button returns to that user's file panel."""
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        if requesting_user_id not in admin_ids:
            bot.answer_callback_query(call.id, "⚠️ Admin only.", show_alert=True); return
        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == project_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True)
            _show_user_files_admin_inline(call.message.chat.id, call.message.message_id, script_owner_id); return
        bot.answer_callback_query(call.id)
        _, main_file, file_type = file_info
        is_running = is_bot_running(script_owner_id, project_name)
        status_text = '🟢 Running' if is_running else '🔴 Stopped'
        try:
            bot.edit_message_text(
                f"⚙️ *Project:* `{project_name}`\n"
                f"📄 *Main File:* `{main_file}` `({file_type})`\n"
                f"👤 Owner: `{script_owner_id}`\n"
                f"📊 Status: {status_text}",
                call.message.chat.id, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, project_name, is_running, f'admin_user_files_{script_owner_id}'),
                parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
            if "message is not modified" not in str(e): raise
    except (ValueError, IndexError) as ve:
        logger.error(f"Error parsing um file control: {ve}")
        bot.answer_callback_query(call.id, "Error: Invalid action data.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in um_file_control_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "An error occurred.", show_alert=True)

def start_bot_callback(call):
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == project_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True); check_files_callback(call); return
        _, main_file, file_type = file_info
        user_folder = get_user_folder(script_owner_id, project_name)
        file_path = os.path.join(user_folder, main_file)
        if not os.path.exists(file_path):
            bot.answer_callback_query(call.id, f"⚠️ Main file `{main_file}` missing! Re-upload.", show_alert=True)
            remove_user_file_db(script_owner_id, project_name); check_files_callback(call); return
        if is_bot_running(script_owner_id, project_name):
            bot.answer_callback_query(call.id, f"⚠️ Project already running.", show_alert=True)
            try: bot.edit_message_reply_markup(chat_id_for_reply, call.message.message_id,
                                               reply_markup=create_control_buttons(script_owner_id, project_name, True, _extract_back_callback(call)))
            except Exception: pass
            return
        bot.answer_callback_query(call.id, f"⏳ Starting {project_name}...")

        def _start_with_deps():
            if file_type == 'py':
                if not install_requirements_if_present(user_folder, script_owner_id, call.message):
                    return
                run_script(file_path, script_owner_id, user_folder, project_name, call.message,
                           attempt=1, skip_deps_install=True)
            elif file_type == 'js':
                if not install_package_json_if_present(user_folder, script_owner_id, call.message):
                    return
                run_js_script(file_path, script_owner_id, user_folder, project_name, call.message,
                              attempt=1, skip_deps_install=True)
            else:
                bot.send_message(chat_id_for_reply, f"❌ Unknown file type `{file_type}`.", parse_mode='Markdown')

        threading.Thread(target=_start_with_deps).start()
        time.sleep(1.5)
        is_now_running = is_bot_running(script_owner_id, project_name)
        status_text = '🟢 Running' if is_now_running else '🟡 Starting...'
        try:
            bot.edit_message_text(
                f"⚙️ *Project:* `{project_name}`\n📄 *Main File:* `{main_file}` `({file_type})`\n👤 Owner: `{script_owner_id}`\nStatus: {status_text}",
                chat_id_for_reply, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, project_name, is_now_running, _extract_back_callback(call)), parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
            if "message is not modified" not in str(e): raise
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing start callback: {e}")
        bot.answer_callback_query(call.id, "Error: Invalid start command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in start_bot_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error starting project.", show_alert=True)

def stop_bot_callback(call):
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == project_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True); return
        _, main_file, file_type = file_info
        script_key = f"{script_owner_id}_{project_name}"
        if not is_bot_running(script_owner_id, project_name):
            bot.answer_callback_query(call.id, f"⚠️ Project already stopped.", show_alert=True)
            try:
                bot.edit_message_text(
                    f"⚙️ *Project:* `{project_name}`\n📄 *Main File:* `{main_file}` `({file_type})`\n👤 Owner: `{script_owner_id}`\nStatus: 🔴 Stopped",
                    chat_id_for_reply, call.message.message_id,
                    reply_markup=create_control_buttons(script_owner_id, project_name, False, _extract_back_callback(call)), parse_mode='Markdown')
            except Exception: pass
            return
        bot.answer_callback_query(call.id, f"⏳ Stopping {project_name}...")
        process_info = bot_scripts.get(script_key)
        if process_info:
            kill_process_tree(process_info)
            if script_key in bot_scripts: del bot_scripts[script_key]
        try:
            bot.edit_message_text(
                f"⚙️ *Project:* `{project_name}`\n📄 *Main File:* `{main_file}` `({file_type})`\n👤 Owner: `{script_owner_id}`\nStatus: 🔴 Stopped",
                chat_id_for_reply, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, project_name, False, _extract_back_callback(call)), parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
            if "message is not modified" not in str(e): raise
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing stop callback: {e}")
        bot.answer_callback_query(call.id, "Error: Invalid stop command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in stop_bot_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error stopping project.", show_alert=True)

def restart_bot_callback(call):
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == project_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True); check_files_callback(call); return
        _, main_file, file_type = file_info
        user_folder = get_user_folder(script_owner_id, project_name)
        file_path = os.path.join(user_folder, main_file)
        script_key = f"{script_owner_id}_{project_name}"
        if not os.path.exists(file_path):
            bot.answer_callback_query(call.id, f"⚠️ Main file `{main_file}` missing! Re-upload.", show_alert=True)
            remove_user_file_db(script_owner_id, project_name)
            if script_key in bot_scripts: del bot_scripts[script_key]
            check_files_callback(call); return
        bot.answer_callback_query(call.id, f"⏳ Restarting {project_name}...")
        if is_bot_running(script_owner_id, project_name):
            process_info = bot_scripts.get(script_key)
            if process_info: kill_process_tree(process_info)
            if script_key in bot_scripts: del bot_scripts[script_key]
            time.sleep(1.5)
        if file_type == 'py':
            threading.Thread(target=run_script, args=(file_path, script_owner_id, user_folder, project_name, call.message)).start()
        elif file_type == 'js':
            threading.Thread(target=run_js_script, args=(file_path, script_owner_id, user_folder, project_name, call.message)).start()
        else:
            bot.send_message(chat_id_for_reply, f"❌ Unknown type `{file_type}`.", parse_mode='Markdown'); return
        time.sleep(1.5)
        is_now_running = is_bot_running(script_owner_id, project_name)
        status_text = '🟢 Running' if is_now_running else '🟡 Starting...'
        try:
            bot.edit_message_text(
                f"⚙️ *Project:* `{project_name}`\n📄 *Main File:* `{main_file}` `({file_type})`\n👤 Owner: `{script_owner_id}`\nStatus: {status_text}",
                chat_id_for_reply, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, project_name, is_now_running, _extract_back_callback(call)), parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
            if "message is not modified" not in str(e): raise
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing restart callback: {e}")
        bot.answer_callback_query(call.id, "Error: Invalid restart command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in restart_bot_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error restarting.", show_alert=True)

def delete_bot_callback(call):
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
        user_files_list = user_files.get(script_owner_id, [])
        if not any(f[0] == project_name for f in user_files_list):
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True); check_files_callback(call); return
        bot.answer_callback_query(call.id, f"🗑️ Deleting {project_name}...")
        script_key = f"{script_owner_id}_{project_name}"
        if is_bot_running(script_owner_id, project_name):
            process_info = bot_scripts.get(script_key)
            if process_info: kill_process_tree(process_info)
            if script_key in bot_scripts: del bot_scripts[script_key]
            time.sleep(0.5)
        # Delete entire project folder
        project_folder = get_user_folder(script_owner_id, project_name)
        if os.path.exists(project_folder):
            try: shutil.rmtree(project_folder)
            except OSError as e: logger.error(f"Error deleting project folder {project_folder}: {e}")
        remove_user_file_db(script_owner_id, project_name)
        try:
            bot.edit_message_text(
                f"🗑️ Project `{project_name}` (User `{script_owner_id}`) deleted.",
                chat_id_for_reply, call.message.message_id, reply_markup=None, parse_mode='Markdown'
            )
        except Exception as e:
            logger.error(f"Error editing msg after delete: {e}")
            bot.send_message(chat_id_for_reply, f"🗑️ Project `{project_name}` deleted.", parse_mode='Markdown')
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing delete callback: {e}")
        bot.answer_callback_query(call.id, "Error: Invalid delete command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in delete_bot_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error deleting.", show_alert=True)

def logs_bot_callback(call):
    try:
        _, script_owner_id_str, project_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return
        user_files_list = user_files.get(script_owner_id, [])
        if not any(f[0] == project_name for f in user_files_list):
            bot.answer_callback_query(call.id, "⚠️ Project not found.", show_alert=True); check_files_callback(call); return
        user_folder = get_user_folder(script_owner_id, project_name)
        log_path = os.path.join(user_folder, f"{project_name}.log")
        if not os.path.exists(log_path):
            bot.answer_callback_query(call.id, f"⚠️ No logs for '{project_name}'.", show_alert=True); return
        bot.answer_callback_query(call.id)
        try:
            log_content = ""
            file_size = os.path.getsize(log_path)
            max_log_kb = 100; max_tg_msg = 4000
            if file_size == 0:
                log_content = "(Log is empty)"
            elif file_size > max_log_kb * 1024:
                with open(log_path, 'rb') as f:
                    f.seek(-max_log_kb * 1024, os.SEEK_END)
                    log_bytes = f.read()
                log_content = f"(Last {max_log_kb}KB)\n...\n" + log_bytes.decode('utf-8', errors='ignore')
            else:
                with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                    log_content = f.read()
            if len(log_content) > max_tg_msg:
                log_content = log_content[-max_tg_msg:]
                first_nl = log_content.find('\n')
                if first_nl != -1: log_content = "...\n" + log_content[first_nl+1:]
                else: log_content = "...\n" + log_content
            if not log_content.strip(): log_content = "(No visible content)"
            bot.send_message(chat_id_for_reply,
                             f"📜 *Logs for project* `{project_name}` *(User* `{script_owner_id}`*):\n*\n```\n{log_content}\n```",
                             parse_mode='Markdown')
        except Exception as e:
            logger.error(f"Error reading/sending log: {e}")
            bot.send_message(chat_id_for_reply, f"❌ Error reading log for `{project_name}`.", parse_mode='Markdown')
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing logs callback: {e}")
        bot.answer_callback_query(call.id, "Error: Invalid logs command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in logs_bot_callback: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error fetching logs.", show_alert=True)

def speed_callback(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    start_cb_ping_time = time.time()
    try:
        bot.edit_message_text("🏃 Testing speed...", chat_id, call.message.message_id)
        bot.send_chat_action(chat_id, 'typing')
        response_time = round((time.time() - start_cb_ping_time) * 1000, 2)
        status = "🔓 Unlocked" if not bot_locked else "🔒 Locked"
        if user_id == OWNER_ID: user_level = "👑 Owner"
        elif user_id in admin_ids: user_level = "🛡️ Admin"
        elif user_id in user_subscriptions and user_subscriptions[user_id].get('expiry', datetime.min) > datetime.now():
            user_level = "⭐ Premium"
        else: user_level = "🆓 Free User"
        rating = "✅ Excellent" if response_time < 300 else ("⚠️ Moderate" if response_time < 800 else "🔴 Slow")
        speed_msg = (
            f"⚡ *Bot Speed & Status*\n"
            f"──────────────────────\n\n"
            f"🏓 *API Response:* `{response_time} ms` {rating}\n"
            f"🚦 *Bot Status:* {status}\n"
            f"🏖️ *Your Rank:* {user_level}\n"
            f"──────────────────────")
        bot.answer_callback_query(call.id)
        bot.edit_message_text(speed_msg, chat_id, call.message.message_id,
                              reply_markup=create_main_menu_inline(user_id), parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error during speed test (cb): {e}")
        bot.answer_callback_query(call.id, "Error in speed test.", show_alert=True)
        try: bot.edit_message_text("〽️ Main Menu", chat_id, call.message.message_id,
                                   reply_markup=create_main_menu_inline(user_id))
        except Exception: pass

def my_info_callback(call):
    user_id = call.from_user.id
    user_name = call.from_user.first_name or "User"
    user_username = call.from_user.username
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    expiry_info = ""
    if user_id == OWNER_ID:
        user_status = "👑 Owner"
    elif user_id in admin_ids:
        user_status = "🛡️ Admin"
    elif user_id in user_subscriptions:
        expiry_date = user_subscriptions[user_id].get('expiry')
        if expiry_date and expiry_date > datetime.now():
            user_status = "⭐ Premium"
            days_left = (expiry_date - datetime.now()).days
            hours_left = int(((expiry_date - datetime.now()).seconds) / 3600)
            expiry_info = f"\n⏳ *Subscription Expiry:* {expiry_date.strftime('%Y-%m-%d %H:%M')} UTC\n📅 *Days Remaining:* `{days_left}d {hours_left}h`"
        else:
            user_status = "🆓 Free User"
            remove_subscription_db(user_id)
    else:
        user_status = "🆓 Free User"
    running_count = sum(
        1 for sk in list(bot_scripts.keys())
        if sk.startswith(f"{user_id}_") and is_bot_running(user_id, sk.split('_', 1)[1])
    )
    is_banned = "🚫 Yes" if is_user_banned(user_id) else "✅ No"
    info_msg = (
        f"👤 *My Profile*\n"
        f"──────────────────────\n\n"
        f"🆔 *User ID:* `{user_id}`\n"
        f"📛 *Name:* {user_name}\n"
        f"✳️ *Username:* `@{user_username or 'Not set'}`\n"
        f"🏖️ *Rank:* {user_status}{expiry_info}\n"
        f"🚫 *Banned:* {is_banned}\n\n"
        f"──────────────────────\n"
        f"📁 *Projects:* `{current_files} / {limit_str}`\n"
        f"🟢 *Running Scripts:* `{running_count}`\n"
        f"──────────────────────"
    )
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🔙 Back to Main", callback_data='back_to_main'))
    try:
        bot.answer_callback_query(call.id)
        bot.edit_message_text(info_msg, call.message.chat.id, call.message.message_id,
                              reply_markup=markup, parse_mode='Markdown')
    except telebot.apihelper.ApiTelegramException as e:
        if "message is not modified" not in str(e): logger.error(f"Error showing my_info: {e}")
    except Exception as e:
        logger.error(f"Error in my_info_callback: {e}")

def back_to_main_callback(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    if is_user_banned(user_id):
        bot.answer_callback_query(call.id, "🚫 You are banned.", show_alert=True); return
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    expiry_info = ""
    if user_id == OWNER_ID: user_status = "👑 Owner"
    elif user_id in admin_ids: user_status = "🛡️ Admin"
    elif user_id in user_subscriptions:
        expiry_date = user_subscriptions[user_id].get('expiry')
        if expiry_date and expiry_date > datetime.now():
            user_status = "⭐ Premium"
            days_left = (expiry_date - datetime.now()).days
            expiry_info = f"\n⏳ Subscription expires in: *{days_left} days*"
        else: user_status = "🆓 Free User"
    else: user_status = "🆓 Free User"
    main_menu_text = (f"〽️ *Welcome back, {call.from_user.first_name}!*\n\n"
                      f"🆔 ID: `{user_id}`\n"
                      f"🔰 Status: {user_status}{expiry_info}\n"
                      f"📁 Files: *{current_files} / {limit_str}*\n\n"
                      f"👇 Use buttons or type commands.")
    try:
        bot.answer_callback_query(call.id)
        bot.edit_message_text(main_menu_text, chat_id, call.message.message_id,
                              reply_markup=create_main_menu_inline(user_id), parse_mode='Markdown')
    except telebot.apihelper.ApiTelegramException as e:
        if "message is not modified" not in str(e): logger.error(f"API error on back_to_main: {e}")
    except Exception as e: logger.error(f"Error handling back_to_main: {e}")

# ============================================================
# --- Admin Callbacks ---
# ============================================================
def subscription_management_callback(call):
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text("💳 *Subscription Management*\nSelect action:",
                              call.message.chat.id, call.message.message_id,
                              reply_markup=create_subscription_menu(), parse_mode='Markdown')
    except Exception as e: logger.error(f"Error showing sub menu: {e}")

def stats_callback(call):
    bot.answer_callback_query(call.id)
    _logic_statistics(call.message)
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id,
                                      reply_markup=create_main_menu_inline(call.from_user.id))
    except Exception: pass

def lock_bot_callback(call):
    global bot_locked; bot_locked = True
    user_id = call.from_user.id
    logger.warning(f"Bot locked by Admin {user_id}")
    bot.answer_callback_query(call.id, "🔒 Bot is now Locked.")
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    menu_text = (f"〽️ *Main Menu*\n\n"
                 f"🆔 ID: `{user_id}`\n"
                 f"🔰 Status: 🛡️ Admin\n"
                 f"📁 Files: *{current_files} / {limit_str}*\n\n"
                 f"🔒 *Bot has been Locked.*\n"
                 f"👇 Use buttons or type commands.")
    try:
        bot.edit_message_text(menu_text, call.message.chat.id, call.message.message_id,
                              reply_markup=create_main_menu_inline(user_id), parse_mode='Markdown')
    except telebot.apihelper.ApiTelegramException as e:
        if "message is not modified" not in str(e):
            logger.error(f"Error updating inline keyboard after lock: {e}")
    except Exception as e:
        logger.error(f"Error in lock_bot_callback: {e}")
    # Refresh reply keyboard so it shows 🔓 Unlock Bot
    try:
        bot.send_message(call.message.chat.id, "🔒 Bot locked. Reply keyboard updated.",
                         reply_markup=create_reply_keyboard_main_menu(user_id))
    except Exception as e:
        logger.error(f"Error refreshing reply keyboard after lock: {e}")

def unlock_bot_callback(call):
    global bot_locked; bot_locked = False
    user_id = call.from_user.id
    logger.warning(f"Bot unlocked by Admin {user_id}")
    bot.answer_callback_query(call.id, "🔓 Bot is now Unlocked.")
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    menu_text = (f"〽️ *Main Menu*\n\n"
                 f"🆔 ID: `{user_id}`\n"
                 f"🔰 Status: 🛡️ Admin\n"
                 f"📁 Files: *{current_files} / {limit_str}*\n\n"
                 f"🔓 *Bot has been Unlocked.*\n"
                 f"👇 Use buttons or type commands.")
    try:
        bot.edit_message_text(menu_text, call.message.chat.id, call.message.message_id,
                              reply_markup=create_main_menu_inline(user_id), parse_mode='Markdown')
    except telebot.apihelper.ApiTelegramException as e:
        if "message is not modified" not in str(e):
            logger.error(f"Error updating inline keyboard after unlock: {e}")
    except Exception as e:
        logger.error(f"Error in unlock_bot_callback: {e}")
    # Refresh reply keyboard so it shows 🔒 Lock Bot
    try:
        bot.send_message(call.message.chat.id, "🔓 Bot unlocked. Reply keyboard updated.",
                         reply_markup=create_reply_keyboard_main_menu(user_id))
    except Exception as e:
        logger.error(f"Error refreshing reply keyboard after unlock: {e}")

def run_all_scripts_callback(call):
    _logic_run_all_scripts(call)

def broadcast_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "📢 Send message to broadcast.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_broadcast_message)

def admin_panel_callback(call):
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text("👑 *Admin Panel*\nManage admins.",
                              call.message.chat.id, call.message.message_id,
                              reply_markup=create_admin_panel(), parse_mode='Markdown')
    except Exception as e: logger.error(f"Error showing admin panel: {e}")

def add_admin_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "👑 Enter User ID to promote to Admin.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_add_admin_id)

def process_add_admin_id(message):
    if message.from_user.id != OWNER_ID: bot.reply_to(message, "⚠️ Owner only."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Admin promotion cancelled."); return
    try:
        new_admin_id = int(message.text.strip())
        if new_admin_id <= 0: raise ValueError("ID must be positive")
        if new_admin_id == OWNER_ID: bot.reply_to(message, "⚠️ Owner is already Owner."); return
        if new_admin_id in admin_ids: bot.reply_to(message, f"⚠️ User `{new_admin_id}` is already an Admin.", parse_mode='Markdown'); return
        add_admin_db(new_admin_id)
        bot.reply_to(message, f"✅ User `{new_admin_id}` promoted to Admin.", parse_mode='Markdown')
        try: bot.send_message(new_admin_id, "🎉 Congrats! You are now an Admin.")
        except Exception: pass
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "👑 Enter User ID to promote or /cancel.")
        bot.register_next_step_handler(msg, process_add_admin_id)
    except Exception as e: logger.error(f"Error adding admin: {e}"); bot.reply_to(message, "❌ Error.")

def remove_admin_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "👑 Enter User ID of Admin to remove.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_remove_admin_id)

def process_remove_admin_id(message):
    if message.from_user.id != OWNER_ID: bot.reply_to(message, "⚠️ Owner only."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Admin removal cancelled."); return
    try:
        admin_id_remove = int(message.text.strip())
        if admin_id_remove <= 0: raise ValueError("ID must be positive")
        if admin_id_remove == OWNER_ID: bot.reply_to(message, "⚠️ Cannot remove Owner."); return
        if admin_id_remove not in admin_ids: bot.reply_to(message, f"⚠️ User `{admin_id_remove}` is not an Admin.", parse_mode='Markdown'); return
        if remove_admin_db(admin_id_remove):
            bot.reply_to(message, f"✅ Admin `{admin_id_remove}` removed.", parse_mode='Markdown')
            try: bot.send_message(admin_id_remove, "ℹ️ You are no longer an Admin.")
            except Exception: pass
        else: bot.reply_to(message, f"❌ Failed to remove admin `{admin_id_remove}`.", parse_mode='Markdown')
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "👑 Enter Admin ID to remove or /cancel.")
        bot.register_next_step_handler(msg, process_remove_admin_id)
    except Exception as e: logger.error(f"Error removing admin: {e}"); bot.reply_to(message, "❌ Error.")

def list_admins_callback(call):
    bot.answer_callback_query(call.id)
    try:
        admin_list_str = "\n".join(
            f"• `{aid}` {'👑 Owner' if aid == OWNER_ID else '🛡️ Admin'}"
            for aid in sorted(list(admin_ids))
        )
        if not admin_list_str: admin_list_str = "(No admins configured)"
        bot.edit_message_text(f"👑 *Current Admins:*\n\n{admin_list_str}",
                              call.message.chat.id, call.message.message_id,
                              reply_markup=create_admin_panel(), parse_mode='Markdown')
    except Exception as e: logger.error(f"Error listing admins: {e}")

def add_subscription_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "💳 Enter User ID & days (e.g., `12345678 30`).\n/cancel to abort.", parse_mode='Markdown')
    bot.register_next_step_handler(msg, process_add_subscription_details)

def process_add_subscription_details(message):
    if message.from_user.id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Sub add cancelled."); return
    try:
        parts = message.text.split()
        if len(parts) != 2: raise ValueError("Incorrect format")
        sub_user_id = int(parts[0].strip()); days = int(parts[1].strip())
        if sub_user_id <= 0 or days <= 0: raise ValueError("User ID/days must be positive")
        current_expiry = user_subscriptions.get(sub_user_id, {}).get('expiry')
        start_date = datetime.now()
        if current_expiry and current_expiry > start_date: start_date = current_expiry
        new_expiry = start_date + timedelta(days=days)
        save_subscription(sub_user_id, new_expiry)
        bot.reply_to(message, f"✅ Sub for `{sub_user_id}` extended by `{days}` days.\nNew expiry: `{new_expiry:%Y-%m-%d}`", parse_mode='Markdown')
        try: bot.send_message(sub_user_id, f"🎉 Sub activated/extended by {days} days! Expires: `{new_expiry:%Y-%m-%d}`.", parse_mode='Markdown')
        except Exception: pass
    except ValueError as e:
        bot.reply_to(message, f"⚠️ Invalid: {md_escape(e)}. Format: `ID days` or /cancel.", parse_mode='Markdown')
        msg = bot.send_message(message.chat.id, "💳 Enter User ID & days, or /cancel.")
        bot.register_next_step_handler(msg, process_add_subscription_details)
    except Exception as e: logger.error(f"Error adding sub: {e}"); bot.reply_to(message, "❌ Error.")

def remove_subscription_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "💳 Enter User ID to remove sub.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_remove_subscription_id)

def process_remove_subscription_id(message):
    if message.from_user.id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Sub removal cancelled."); return
    try:
        sub_user_id = int(message.text.strip())
        if sub_user_id not in user_subscriptions: bot.reply_to(message, f"⚠️ User `{sub_user_id}` has no active sub.", parse_mode='Markdown'); return
        remove_subscription_db(sub_user_id)
        bot.reply_to(message, f"✅ Sub for `{sub_user_id}` removed.", parse_mode='Markdown')
        try: bot.send_message(sub_user_id, "ℹ️ Your subscription was removed by admin.")
        except Exception: pass
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "💳 Enter User ID to remove sub, or /cancel.")
        bot.register_next_step_handler(msg, process_remove_subscription_id)
    except Exception as e: logger.error(f"Error removing sub: {e}"); bot.reply_to(message, "❌ Error.")

def check_subscription_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "💳 Enter User ID to check sub.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_check_subscription_id)

def process_check_subscription_id(message):
    if message.from_user.id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Sub check cancelled."); return
    try:
        sub_user_id = int(message.text.strip())
        if sub_user_id in user_subscriptions:
            expiry_dt = user_subscriptions[sub_user_id].get('expiry')
            if expiry_dt:
                if expiry_dt > datetime.now():
                    days_left = (expiry_dt - datetime.now()).days
                    bot.reply_to(message, f"✅ User `{sub_user_id}` has active sub.\nExpires: `{expiry_dt:%Y-%m-%d %H:%M}` (`{days_left}` days left).", parse_mode='Markdown')
                else:
                    bot.reply_to(message, f"⚠️ User `{sub_user_id}` sub expired on `{expiry_dt:%Y-%m-%d}`.", parse_mode='Markdown')
                    remove_subscription_db(sub_user_id)
            else: bot.reply_to(message, f"⚠️ User `{sub_user_id}` in sub list but expiry missing.", parse_mode='Markdown')
        else: bot.reply_to(message, f"ℹ️ User `{sub_user_id}` has no subscription.", parse_mode='Markdown')
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "💳 Enter User ID to check, or /cancel.")
        bot.register_next_step_handler(msg, process_check_subscription_id)
    except Exception as e: logger.error(f"Error checking sub: {e}"); bot.reply_to(message, "❌ Error.")

# ============================================================
# --- User Management Callbacks ---
# ============================================================
def user_management_callback(call):
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text(
            "👥 *User Management*\nSelect an action:",
            call.message.chat.id, call.message.message_id,
            reply_markup=create_user_management_menu(), parse_mode='Markdown'
        )
    except Exception as e: logger.error(f"Error showing user management: {e}")

def view_user_files_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "🔍 Enter User ID to view their files:\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_view_user_files_id)

def ban_user_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id,
                           "🚫 Enter User ID and reason to ban.\n"
                           "Format: `user_id reason`\nExample: `12345678 Spamming`\n/cancel to abort.",
                           parse_mode='Markdown')
    bot.register_next_step_handler(msg, process_ban_user)

def process_ban_user(message):
    admin_id = message.from_user.id
    if admin_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Ban cancelled."); return
    try:
        parts = message.text.strip().split(None, 1)
        if len(parts) < 2:
            bot.reply_to(message, "⚠️ Format: `user_id reason`\nExample: `12345678 Spamming`", parse_mode='Markdown')
            return
        user_id = int(parts[0])
        reason = parts[1]
        if user_id <= 0: raise ValueError("ID must be positive")
        if user_id == OWNER_ID: bot.reply_to(message, "⚠️ Cannot ban the Owner."); return
        if user_id in admin_ids: bot.reply_to(message, "⚠️ Cannot ban an Admin."); return
        if ban_user_db(user_id, reason, admin_id):
            bot.reply_to(message, f"✅ User `{user_id}` banned.\n📝 Reason: {reason}", parse_mode='Markdown')
            # Stop all scripts for banned user
            for project_name, _, _ in user_files.get(user_id, []):
                script_key = f"{user_id}_{project_name}"
                if script_key in bot_scripts:
                    kill_process_tree(bot_scripts[script_key])
                    del bot_scripts[script_key]
            try: bot.send_message(user_id, f"🚫 You have been banned from this bot.\nReason: {reason}")
            except Exception: pass
        else:
            bot.reply_to(message, "❌ Failed to ban user.")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error banning user: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error: {str(e)}")

def unban_user_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "✅ Enter User ID to unban.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_unban_user)

def process_unban_user(message):
    admin_id = message.from_user.id
    if admin_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Unban cancelled."); return
    try:
        user_id = int(message.text.strip())
        if user_id not in banned_users:
            bot.reply_to(message, f"ℹ️ User `{user_id}` is not banned.", parse_mode='Markdown'); return
        if unban_user_db(user_id):
            bot.reply_to(message, f"✅ User `{user_id}` has been unbanned.", parse_mode='Markdown')
            try: bot.send_message(user_id, "✅ Your ban has been lifted. You can use the bot again.")
            except Exception: pass
        else:
            bot.reply_to(message, "❌ Failed to unban user.")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error unbanning user: {e}"); bot.reply_to(message, f"❌ Error: {str(e)}")

def user_info_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "👤 Enter User ID to get info.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_user_info)

def process_user_info(message):
    if message.from_user.id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Info request cancelled."); return
    try:
        user_id = int(message.text.strip())
        if user_id <= 0: raise ValueError("ID must be positive")
        parts = [f"👤 *User ID:* `{user_id}`"]
        if user_id == OWNER_ID: parts.append("👑 *Status:* Owner")
        elif user_id in admin_ids: parts.append("🛡️ *Status:* Admin")
        elif user_id in banned_users: parts.append("🚫 *Status:* Banned")
        elif user_id in user_subscriptions:
            expiry = user_subscriptions[user_id].get('expiry')
            if expiry and expiry > datetime.now():
                days_left = (expiry - datetime.now()).days
                parts.append(f"⭐ *Status:* Premium (Expires in `{days_left}` days)")
            else: parts.append("🆓 *Status:* Free User (Expired sub)")
        else: parts.append("🆓 *Status:* Free User")
        file_count = get_user_file_count(user_id)
        file_limit = get_user_file_limit(user_id)
        limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
        parts.append(f"📁 *Files:* `{file_count}/{limit_str}`")
        if user_id in user_limits: parts.append(f"⚙️ *Custom Limit:* `{user_limits[user_id]}`")
        running = sum(1 for pn, _, _ in user_files.get(user_id, []) if is_bot_running(user_id, pn))
        parts.append(f"🤖 *Running Scripts:* `{running}`")
        if user_id in active_users: parts.append("🟢 *Activity:* Active user")
        bot.reply_to(message, "\n".join(parts), parse_mode='Markdown')
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error getting user info: {e}"); bot.reply_to(message, f"❌ Error: {str(e)}")

def all_users_callback(call):
    bot.answer_callback_query(call.id)
    try:
        if not active_users:
            bot.edit_message_text("👥 *No active users yet.*", call.message.chat.id,
                                  call.message.message_id, parse_mode='Markdown')
            return
        users_list = list(active_users)
        chunk_size = 20
        total_pages = (len(users_list) + chunk_size - 1) // chunk_size
        display_users_list(call.message.chat.id, call.message.message_id, users_list, 0, total_pages, chunk_size)
    except Exception as e:
        logger.error(f"Error displaying all users: {e}")
        bot.answer_callback_query(call.id, "Error displaying users.", show_alert=True)

def display_users_list(chat_id, message_id, users_list, page, total_pages, chunk_size):
    start_idx = page * chunk_size
    end_idx = min(start_idx + chunk_size, len(users_list))
    user_chunk = users_list[start_idx:end_idx]
    msg_text = f"👥 *Active Users* (Page `{page + 1}/{total_pages}`)\n"
    msg_text += f"📊 Total: `{len(users_list)}` | 🚫 Banned: `{len(banned_users)}`\n\n"
    msg_text += "👇 Tap any user to open their file control panel:"
    markup = types.InlineKeyboardMarkup(row_width=1)
    for uid in user_chunk:
        if uid == OWNER_ID: s = "👑"
        elif uid in admin_ids: s = "🛡️"
        elif uid in banned_users: s = "🚫"
        elif uid in user_subscriptions and user_subscriptions[uid].get('expiry', datetime.min) > datetime.now(): s = "⭐"
        else: s = "🆓"
        file_count = get_user_file_count(uid)
        running = sum(1 for pn, _, _ in user_files.get(uid, []) if is_bot_running(uid, pn))
        markup.add(types.InlineKeyboardButton(
            f"{s} {uid}  |  📁 {file_count}  |  🟢 {running}",
            callback_data=f"admin_user_files_{uid}"
        ))
    if total_pages > 1:
        page_buttons = []
        if page > 0:
            page_buttons.append(types.InlineKeyboardButton("⬅️", callback_data=f"users_page_{page-1}"))
        page_buttons.append(types.InlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            page_buttons.append(types.InlineKeyboardButton("➡️", callback_data=f"users_page_{page+1}"))
        markup.row(*page_buttons)
    markup.row(types.InlineKeyboardButton("🔙 Back to User Mgmt", callback_data='user_management'))
    try:
        bot.edit_message_text(msg_text, chat_id, message_id, reply_markup=markup, parse_mode='Markdown')
    except Exception as e: logger.error(f"Error editing users list: {e}")

def admin_user_files_callback(call):
    """Open full file control panel for a user clicked from All Users list."""
    bot.answer_callback_query(call.id)
    try:
        target_user_id = int(call.data.split('_')[3])
        _show_user_files_admin_inline(call.message.chat.id, call.message.message_id, target_user_id)
    except Exception as e:
        logger.error(f"Error in admin_user_files_callback: {e}")
        bot.answer_callback_query(call.id, "Error opening user panel.", show_alert=True)

def _show_user_files_admin_inline(chat_id, message_id, target_user_id):
    """Show full file control panel for a user (edits current message)."""
    files_list = user_files.get(target_user_id, [])
    if target_user_id == OWNER_ID: s = "👑 Owner"
    elif target_user_id in admin_ids: s = "🛡️ Admin"
    elif target_user_id in banned_users: s = "🚫 Banned"
    elif target_user_id in user_subscriptions and user_subscriptions[target_user_id].get('expiry', datetime.min) > datetime.now(): s = "⭐ Premium"
    else: s = "🆓 Free User"
    running_count = sum(1 for pn, _, _ in files_list if is_bot_running(target_user_id, pn))
    file_limit = get_user_file_limit(target_user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "∞"
    text = (f"👤 *User Project Control Panel*\n\n"
            f"🆔 ID: `{target_user_id}`\n"
            f"🔰 Status: {s}\n"
            f"📁 Projects: `{len(files_list)}/{limit_str}` | 🟢 Running: `{running_count}`\n\n")
    markup = types.InlineKeyboardMarkup(row_width=1)
    if not files_list:
        text += "_(No projects uploaded yet)_"
    else:
        text += "Tap a project to manage:"
        for project_name, main_file, file_type in sorted(files_list):
            is_running = is_bot_running(target_user_id, project_name)
            status_icon = "🟢" if is_running else "🔴"
            markup.add(types.InlineKeyboardButton(
                f"{status_icon} {project_name}",
                callback_data=f"umfile_{target_user_id}_{project_name}"
            ))
    markup.row(types.InlineKeyboardButton("🔙 Back to All Users", callback_data='all_users'))
    try:
        bot.edit_message_text(text, chat_id, message_id, reply_markup=markup, parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error showing user files admin inline: {e}")
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode='Markdown')

def handle_users_page(call):
    try:
        page = int(call.data.split('_')[2])
        users_list = list(active_users)
        chunk_size = 20
        total_pages = (len(users_list) + chunk_size - 1) // chunk_size
        if 0 <= page < total_pages:
            bot.answer_callback_query(call.id)
            display_users_list(call.message.chat.id, call.message.message_id, users_list, page, total_pages, chunk_size)
    except Exception as e:
        logger.error(f"Error handling users page: {e}")
        bot.answer_callback_query(call.id, "Error.", show_alert=True)

def set_user_limit_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id,
                           "🔧 Enter User ID and new limit.\nFormat: `user_id limit`\n/cancel to abort.",
                           parse_mode='Markdown')
    bot.register_next_step_handler(msg, process_set_user_limit)

def pending_files_callback(call):
    bot.answer_callback_query(call.id)
    _show_pending_files(call.message.chat.id, call.message.message_id)

def _show_pending_files(chat_id, message_id=None):
    """Show users who have pending files awaiting admin approval."""
    users_with_pending = set()
    for uid, files in pending_script_files.items():
        if files: users_with_pending.add(uid)
    for uid, files in pending_zip_files.items():
        if files: users_with_pending.add(uid)

    back_markup = types.InlineKeyboardMarkup()
    back_markup.row(types.InlineKeyboardButton("🔙 Back to Main", callback_data='back_to_main'))

    if not users_with_pending:
        text = "📋 *Pending Files*\n\n✅ No files awaiting approval."
        if message_id:
            try: bot.edit_message_text(text, chat_id, message_id, reply_markup=back_markup, parse_mode='Markdown')
            except Exception: bot.send_message(chat_id, text, reply_markup=back_markup, parse_mode='Markdown')
        else:
            bot.send_message(chat_id, text, reply_markup=back_markup, parse_mode='Markdown')
        return

    total_files = sum(
        len(pending_script_files.get(uid, {})) + len(pending_zip_files.get(uid, {}))
        for uid in users_with_pending
    )
    text = (f"📋 *Pending Files*\n\n"
            f"📊 `{total_files}` file(s) from `{len(users_with_pending)}` user(s) awaiting review\n\n"
            f"👇 Tap a user to review their files:")

    markup = types.InlineKeyboardMarkup(row_width=1)
    for uid in sorted(users_with_pending):
        script_count = len(pending_script_files.get(uid, {}))
        zip_count = len(pending_zip_files.get(uid, {}))
        total = script_count + zip_count
        has_danger = (
            any(not info.get('is_safe', True) for info in pending_script_files.get(uid, {}).values())
            or any(
                bool(entry.get('patterns')) if isinstance(entry, dict) else False
                for entry in pending_zip_files.get(uid, {}).values()
            )
        )
        danger_icon = "🚨 " if has_danger else "📁 "
        markup.add(types.InlineKeyboardButton(
            f"{danger_icon}User {uid} — {total} file(s)" + (" [DANGER]" if has_danger else ""),
            callback_data=f"pending_user_{uid}"
        ))
    markup.row(types.InlineKeyboardButton("🔙 Back to Main", callback_data='back_to_main'))

    if message_id:
        try: bot.edit_message_text(text, chat_id, message_id, reply_markup=markup, parse_mode='Markdown')
        except Exception: bot.send_message(chat_id, text, reply_markup=markup, parse_mode='Markdown')
    else:
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode='Markdown')

def _show_pending_user_files(chat_id, message_id, target_user_id):
    """Show all pending files for a specific user with full security details, approve/reject, and chat."""
    script_files = dict(pending_script_files.get(target_user_id, {}))
    zip_files_dict = dict(pending_zip_files.get(target_user_id, {}))

    back_markup = types.InlineKeyboardMarkup()
    back_markup.row(types.InlineKeyboardButton("🔙 Back to Pending", callback_data='pending_files'))

    if not script_files and not zip_files_dict:
        try: bot.edit_message_text(f"✅ No pending projects for User `{target_user_id}`.", chat_id, message_id, reply_markup=back_markup, parse_mode='Markdown')
        except Exception: bot.send_message(chat_id, f"✅ No pending projects for User `{target_user_id}`.", reply_markup=back_markup, parse_mode='Markdown')
        return

    text = f"📋 *Pending Projects — User* `{target_user_id}`\n\n"
    markup = types.InlineKeyboardMarkup(row_width=2)

    for project_name, info in script_files.items():
        ftype = info.get('type', '?')
        main_file = info.get('main_file', project_name)
        is_safe = info.get('is_safe', True)
        security_msg_raw = info.get('security_msg', '')

        if is_safe:
            safety_line = "🛡️ Security: ✅ *Safe*"
        else:
            file_path = info.get('path', '')
            found_patterns = []
            if file_path and os.path.exists(file_path):
                try:
                    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                        content = f.read()
                    found_patterns = [p for p in DANGEROUS_PATTERNS if re.search(p, content, re.IGNORECASE)]
                except Exception:
                    pass
            if found_patterns:
                pattern_lines = '\n'.join(f"  ⚠️ `{p}`" for p in found_patterns[:15])
                if len(found_patterns) > 15:
                    pattern_lines += f"\n  ... and `{len(found_patterns) - 15}` more"
                safety_line = f"🚨 *DANGEROUS* — `{len(found_patterns)}` pattern(s):\n{pattern_lines}"
            else:
                safety_line = f"🚨 *DANGEROUS*\n  ⚠️ `{security_msg_raw}`"

        text += f"📦 *Project:* `{project_name}`\n📄 *Main File:* `{main_file}` (`{ftype}`)\n{safety_line}\n\n"
        danger_label = "🚨 " if not is_safe else ""
        markup.add(types.InlineKeyboardButton(f"📦 {danger_label}{project_name}", callback_data='noop'))
        markup.row(
            types.InlineKeyboardButton("✅ Approve", callback_data=f"approve_file_{target_user_id}_{project_name}"),
            types.InlineKeyboardButton("❌ Reject", callback_data=f"reject_file_{target_user_id}_{project_name}")
        )

    for project_name, zip_entry in zip_files_dict.items():
        zip_found_patterns = zip_entry.get('patterns', []) if isinstance(zip_entry, dict) else []
        main_file = zip_entry.get('main_file', '(auto-detect)') if isinstance(zip_entry, dict) else '(auto-detect)'
        file_name_zip = zip_entry.get('file_name_zip', f"{project_name}.zip") if isinstance(zip_entry, dict) else f"{project_name}.zip"

        if zip_found_patterns:
            zip_pattern_lines = '\n'.join(f"  ⚠️ `{p}`" for p in zip_found_patterns[:15])
            if len(zip_found_patterns) > 15:
                zip_pattern_lines += f"\n  ... and `{len(zip_found_patterns) - 15}` more"
            zip_safety_line = f"🚨 *DANGEROUS* — `{len(zip_found_patterns)}` pattern(s):\n{zip_pattern_lines}"
            zip_danger_label = "🚨 "
        else:
            zip_safety_line = "🛡️ Security: ✅ *Safe*"
            zip_danger_label = ""

        text += f"📦 *Project:* `{project_name}`\n📁 *Archive:* `{file_name_zip}`\n📄 *Main File:* `{main_file or '(auto-detect)'}`\n{zip_safety_line}\n\n"
        markup.add(types.InlineKeyboardButton(f"📦 {zip_danger_label}{project_name}", callback_data='noop'))
        markup.row(
            types.InlineKeyboardButton("✅ Approve", callback_data=f"approve_zip_{target_user_id}_{project_name}"),
            types.InlineKeyboardButton("❌ Reject", callback_data=f"reject_zip_{target_user_id}_{project_name}")
        )

    markup.row(types.InlineKeyboardButton(f"💬 Chat with User {target_user_id}", callback_data=f"chat_user_{target_user_id}"))
    markup.row(types.InlineKeyboardButton("🔙 Back to Pending Users", callback_data='pending_files'))

    try: bot.edit_message_text(text, chat_id, message_id, reply_markup=markup, parse_mode='Markdown')
    except Exception: bot.send_message(chat_id, text, reply_markup=markup, parse_mode='Markdown')

def pending_user_callback(call):
    """Handle click on a user in the pending files list."""
    try: bot.answer_callback_query(call.id)
    except Exception: pass  # may already be expired if queue was busy
    try:
        target_user_id = int(call.data.split('_')[2])
        # Run in a thread so the telebot worker is never blocked by rendering
        threading.Thread(
            target=_show_pending_user_files,
            args=(call.message.chat.id, call.message.message_id, target_user_id),
            daemon=True
        ).start()
    except Exception as e:
        logger.error(f"Error in pending_user_callback: {e}")

def chat_user_callback(call):
    """Allow admin to send a chat message to a user."""
    bot.answer_callback_query(call.id)
    try:
        target_user_id = int(call.data.split('_')[2])
        msg = bot.send_message(
            call.message.chat.id,
            f"💬 *Send message to User* `{target_user_id}`\n\nType your message below, or /cancel to abort.",
            parse_mode='Markdown'
        )
        bot.register_next_step_handler(msg, lambda m: process_admin_chat_user(m, target_user_id))
    except Exception as e:
        logger.error(f"Error in chat_user_callback: {e}")

def process_admin_chat_user(message, target_user_id):
    """Process and send admin's message to a user."""
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text and message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Message cancelled."); return
    try:
        bot.send_message(target_user_id,
                         f"📨 *Message from Admin:*\n\n{message.text or '(Media message)'}",
                         parse_mode='Markdown')
        bot.reply_to(message, f"✅ Message sent to User `{target_user_id}` successfully.", parse_mode='Markdown')
    except Exception as e:
        bot.reply_to(message, f"❌ Failed to deliver message: `{md_escape(e)}`", parse_mode='Markdown')

def process_set_user_limit(message):
    if message.from_user.id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Cancelled."); return
    try:
        parts = message.text.split()
        if len(parts) != 2: raise ValueError("Format: user_id limit")
        user_id = int(parts[0]); limit = int(parts[1])
        if user_id <= 0 or limit <= 0: raise ValueError("ID and limit must be positive")
        if set_user_limit_db(user_id, limit, message.from_user.id):
            bot.reply_to(message, f"✅ File limit set to `{limit}` for user `{user_id}`.", parse_mode='Markdown')
            try: bot.send_message(user_id, f"⚙️ Your file limit has been set to `{limit}`.", parse_mode='Markdown')
            except Exception: pass
        else: bot.reply_to(message, "❌ Failed to set limit.")
    except ValueError as e:
        bot.reply_to(message, f"⚠️ Invalid input: {md_escape(e)}\nFormat: `user_id limit`", parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error setting limit: {e}"); bot.reply_to(message, f"❌ Error: {str(e)}")

def remove_user_limit_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "🗑️ Enter User ID to remove custom limit.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_remove_user_limit)

def process_remove_user_limit(message):
    if message.from_user.id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "❌ Cancelled."); return
    try:
        user_id = int(message.text.strip())
        if user_id not in user_limits:
            bot.reply_to(message, f"ℹ️ User `{user_id}` has no custom limit.", parse_mode='Markdown'); return
        if remove_user_limit_db(user_id):
            bot.reply_to(message, f"✅ Custom limit removed for user `{user_id}`.", parse_mode='Markdown')
            try: bot.send_message(user_id, "⚙️ Your custom file limit has been removed.")
            except Exception: pass
        else: bot.reply_to(message, "❌ Failed to remove limit.")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error removing limit: {e}"); bot.reply_to(message, f"❌ Error: {str(e)}")

# ============================================================
# --- File Approval Callbacks ---
# ============================================================
def process_approve_file(call):
    """Approve a pending .py or .js file."""
    data_parts = call.data.split('_', 3)
    if len(data_parts) < 4:
        bot.answer_callback_query(call.id, "❌ Invalid data.", show_alert=True); return
    user_id = int(data_parts[2])
    project_name = data_parts[3]
    if user_id not in pending_script_files or project_name not in pending_script_files[user_id]:
        bot.answer_callback_query(call.id, "❌ Pending entry not found.", show_alert=True); return
    entry = pending_script_files[user_id][project_name]
    file_path = entry['path']
    file_type = entry['type']
    main_file = entry.get('main_file', os.path.basename(file_path))
    project_folder = os.path.dirname(file_path)
    if not os.path.exists(file_path):
        bot.answer_callback_query(call.id, "❌ File not found.", show_alert=True); return
    try:
        if file_type == 'js': handle_js_file(file_path, user_id, project_folder, main_file, call.message, project_name)
        elif file_type == 'py': handle_py_file(file_path, user_id, project_folder, main_file, call.message, project_name)
        # Clean up from pending
        del pending_script_files[user_id][project_name]
        if not pending_script_files[user_id]: del pending_script_files[user_id]
        remove_pending_script_db(user_id, project_name)
        bot.answer_callback_query(call.id, "✅ Project approved!")
        bot.edit_message_text(f"✅ Project `{project_name}` approved for user `{user_id}`.",
                              call.message.chat.id, call.message.message_id, parse_mode='Markdown')
        try: bot.send_message(user_id, f"✅ Your project `{project_name}` has been approved and started!", parse_mode='Markdown')
        except Exception: pass
        remaining = len(pending_script_files.get(user_id, {})) + len(pending_zip_files.get(user_id, {}))
        if remaining > 0:
            try: _show_pending_user_files(call.message.chat.id, call.message.message_id, user_id)
            except Exception: pass
    except Exception as e:
        logger.error(f"Error processing approved file: {e}")
        bot.answer_callback_query(call.id, "❌ Error processing file.", show_alert=True)

def process_reject_file(call):
    """Reject a pending .py or .js file."""
    data_parts = call.data.split('_', 3)
    if len(data_parts) < 4:
        bot.answer_callback_query(call.id, "❌ Invalid data.", show_alert=True); return
    user_id = int(data_parts[2])
    project_name = data_parts[3]
    if user_id in pending_script_files and project_name in pending_script_files[user_id]:
        entry = pending_script_files[user_id][project_name]
        file_path = entry.get('path', '')
        if file_path and os.path.exists(file_path):
            try: os.remove(file_path)
            except Exception as e: logger.error(f"Error deleting rejected file: {e}")
        del pending_script_files[user_id][project_name]
        if not pending_script_files[user_id]: del pending_script_files[user_id]
        remove_pending_script_db(user_id, project_name)
    bot.answer_callback_query(call.id, "❌ Project rejected!")
    bot.edit_message_text(f"❌ Project `{project_name}` rejected for user `{user_id}`.",
                          call.message.chat.id, call.message.message_id, parse_mode='Markdown')
    try: bot.send_message(user_id, f"❌ Your project `{project_name}` was rejected for security reasons.", parse_mode='Markdown')
    except Exception: pass
    remaining = len(pending_script_files.get(user_id, {})) + len(pending_zip_files.get(user_id, {}))
    if remaining > 0:
        try: _show_pending_user_files(call.message.chat.id, call.message.message_id, user_id)
        except Exception: pass

def process_approve_zip(call):
    """Approve a pending ZIP file."""
    data_parts = call.data.split('_', 3)
    if len(data_parts) < 4:
        bot.answer_callback_query(call.id, "❌ Invalid data.", show_alert=True); return
    user_id = int(data_parts[2])
    project_name = data_parts[3]
    if user_id in pending_zip_files and project_name in pending_zip_files[user_id]:
        zip_entry = pending_zip_files[user_id][project_name]
        file_content = zip_entry['content'] if isinstance(zip_entry, dict) else zip_entry
        file_name_zip = zip_entry.get('file_name_zip', f"{project_name}.zip") if isinstance(zip_entry, dict) else f"{project_name}.zip"
        main_file = zip_entry.get('main_file') if isinstance(zip_entry, dict) else None
        user_folder = get_user_folder(user_id)
        try:
            del pending_zip_files[user_id][project_name]
            if not pending_zip_files[user_id]: del pending_zip_files[user_id]
            remove_pending_zip_db(user_id, project_name)
            bot.answer_callback_query(call.id, "✅ Archive approved!")
            bot.edit_message_text(f"✅ Archive for project `{project_name}` approved for user `{user_id}`.",
                                  call.message.chat.id, call.message.message_id, parse_mode='Markdown')
            try: bot.send_message(user_id, f"✅ Your project `{project_name}` archive has been approved and is being processed...", parse_mode='Markdown')
            except Exception: pass
            threading.Thread(target=process_zip_file, args=(file_content, file_name_zip, user_id, user_folder, call.message, project_name, main_file)).start()
        except Exception as e:
            logger.error(f"Error processing approved zip: {e}", exc_info=True)
            bot.answer_callback_query(call.id, "❌ Error processing archive.", show_alert=True)
    else:
        bot.answer_callback_query(call.id, "❌ File content not found. Ask user to re-upload.", show_alert=True)

def process_reject_zip(call):
    """Reject a pending ZIP file."""
    data_parts = call.data.split('_', 3)
    if len(data_parts) < 4:
        bot.answer_callback_query(call.id, "❌ Invalid data.", show_alert=True); return
    user_id = int(data_parts[2])
    project_name = data_parts[3]
    if user_id in pending_zip_files and project_name in pending_zip_files[user_id]:
        del pending_zip_files[user_id][project_name]
        if not pending_zip_files[user_id]: del pending_zip_files[user_id]
        remove_pending_zip_db(user_id, project_name)
    bot.answer_callback_query(call.id, "❌ Archive rejected!")
    bot.edit_message_text(f"❌ Archive for project `{project_name}` rejected for user `{user_id}`.",
                          call.message.chat.id, call.message.message_id, parse_mode='Markdown')
    try: bot.send_message(user_id, f"❌ Your project `{project_name}` archive was rejected for security reasons.", parse_mode='Markdown')
    except Exception: pass

# ============================================================
# --- Force Join Channel Callbacks ---
# ============================================================
def set_force_join_callback(call):
    """Admin: prompt to add a mandatory join channel via username, chat ID, or forwarded message."""
    bot.answer_callback_query(call.id)
    msg = bot.send_message(
        call.message.chat.id,
        "📢 *Add Force Channel*\n"
        "──────────────────────\n"
        "Send the channel in any of these ways:\n\n"
        "🔗 *Username*  →  `@mychannel`\n"
        "🆔 *Chat ID*   →  `-1001234567890`\n"
        "📨 *Forward*   →  Forward any message from the channel\n\n"
        "──────────────────────\n"
        "⚠️ Make sure this bot is an *admin* in that channel first.\n\n"
        "❌ /cancel to abort.",
        parse_mode='Markdown'
    )
    bot.register_next_step_handler(msg, process_set_force_join)

def process_set_force_join(message):
    global force_join_channels
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text and message.text.strip().lower() == '/cancel':
        bot.reply_to(message, "❌ Cancelled."); return

    channel = None

    # Method 1: Forwarded message from a channel
    if message.forward_from_chat and message.forward_from_chat.type == 'channel':
        channel = message.forward_from_chat.username
        if channel:
            channel = f"@{channel}"
        else:
            channel = str(message.forward_from_chat.id)

    # Method 2: Text input — username or chat ID
    elif message.text:
        raw = message.text.strip()
        if raw.lstrip('-').isdigit():
            channel = raw
        else:
            channel = raw if raw.startswith('@') else f"@{raw}"
    else:
        bot.reply_to(message,
            "⚠️ Could not detect channel.\n"
            "Send a `@username`, a chat ID like `-1001234567890`, or forward a message from the channel.",
            parse_mode='Markdown')
        return

    # Verify bot can access the channel
    try:
        chat_info = bot.get_chat(channel)
        channel = f"@{chat_info.username}" if chat_info.username else str(chat_info.id)
        title = chat_info.title or channel
    except Exception:
        bot.reply_to(message,
            f"❌ *Could not access* `{channel}`\n"
            "──────────────────────\n"
            "Please check that:\n\n"
            "› Channel *exists*\n"
            "› This bot is an *admin* in the channel\n"
            "› The username/ID is *correct*",
            parse_mode='Markdown')
        return

    # Generate invite link — works for both public and private channels
    try:
        invite_link = bot.export_chat_invite_link(channel)
    except Exception:
        # Fallback for public channels if export fails
        invite_link = f"https://t.me/{channel.lstrip('@')}" if channel.startswith('@') else None

    if any(e['channel'] == channel for e in force_join_channels):
        bot.reply_to(message, f"ℹ️ *{title}* is already in the mandatory join list.", parse_mode='Markdown')
        return

    force_join_channels.append({'channel': channel, 'title': title, 'invite_link': invite_link})
    add_force_join_channel_db(channel, title, invite_link, message.from_user.id)
    bot.reply_to(message,
        f"✅ *{title}* added to mandatory join list.\n"
        f"📋 Total channels: *{len(force_join_channels)}*",
        parse_mode='Markdown')
    logger.info(f"Force join channel added: {title} ({channel}) by {message.from_user.id}")

def remove_force_join_callback(call):
    """Admin: remove a specific channel from the mandatory join list."""
    global force_join_channels
    channel = call.data[len('remove_force_join_'):]
    entry = next((e for e in force_join_channels if e['channel'] == channel), None)
    if not entry:
        bot.answer_callback_query(call.id, "ℹ️ Channel not in list.", show_alert=True); return
    force_join_channels.remove(entry)
    remove_force_join_channel_db(channel)
    bot.answer_callback_query(call.id, f"✅ {entry['title']} removed!")
    logger.info(f"Force join channel removed: {entry['title']} ({channel}) by {call.from_user.id}")
    # Refresh panel inline
    markup = types.InlineKeyboardMarkup(row_width=1)
    if force_join_channels:
        for e in force_join_channels:
            markup.add(types.InlineKeyboardButton(
                f"🔴 Remove {e['title']}", callback_data=f"remove_force_join_{e['channel']}"))
    markup.add(types.InlineKeyboardButton("➕ Add Channel", callback_data="set_force_join"))
    if force_join_channels:
        ch_list = '\n'.join(f"  {i+1}. *{e['title']}*" for i, e in enumerate(force_join_channels))
        status = (
            f"🔒 *Access restricted — {len(force_join_channels)} channel(s) active.*\n"
            f"Users must join all channels before using this bot.\n\n"
            f"──────────────────────\n"
            f"📋 *Required Channels:*\n{ch_list}\n\n"
            f"──────────────────────\n"
            f"👇 Manage channels below:"
        )
    else:
        status = (
            "🔕 *No channels active.*\n"
            "Users can access the bot freely.\n\n"
            "──────────────────────\n"
            "👇 Add a channel to restrict access:"
        )
    try:
        bot.edit_message_text(
            f"   📢 Force Join Channels\n"
            f"──────────────────────\n"
            f"{status}",
            call.message.chat.id, call.message.message_id,
            parse_mode='Markdown', reply_markup=markup)
    except Exception: pass

def check_joined_callback(call):
    """User presses 'I've Joined All' — re-check membership for all channels."""
    user_id = call.from_user.id
    if not force_join_channels:
        bot.answer_callback_query(call.id, "✅ No restriction active.")
        return
    unjoined = [e for e in force_join_channels if not is_user_in_channel(user_id, e['channel'])]
    if not unjoined:
        bot.answer_callback_query(call.id, "✅ Verified! Welcome.", show_alert=True)
        try: bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception: pass
        bot.send_message(call.message.chat.id, "✅ Access granted! Use /start to continue.")
    else:
        titles = ', '.join(e['title'] for e in unjoined)
        bot.answer_callback_query(
            call.id,
            f"❌ Still not joined: {titles}",
            show_alert=True)

# ============================================================
# --- Cleanup ---
# ============================================================
def cleanup():
    logger.warning("Shutdown. Cleaning up processes...")
    script_keys_to_stop = list(bot_scripts.keys())
    if not script_keys_to_stop: logger.info("No scripts running."); return
    for key in script_keys_to_stop:
        if key in bot_scripts:
            logger.info(f"Stopping: {key}")
            kill_process_tree(bot_scripts[key])
    logger.warning("Cleanup finished.")
atexit.register(cleanup)

# ============================================================
# --- Main Execution ---
# ============================================================

# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v2.0 — PART 1 : CORE HELPERS                             ║
# ║  Shared database / settings / audit / handler / prompt utilities.        ║
# ║  Everything here is prefixed `fx_` / `FX_` so it never collides with     ║
# ║  the original code.                                                      ║
# ╚══════════════════════════════════════════════════════════════════════════╝
import html as _fx_html
import csv as _fx_csv
import io as _fx_io
import secrets as _fx_secrets
import string as _fx_string
import platform as _fx_platform
import collections as _fx_collections
import json as _fx_json

FX_VERSION = "2.0"
FX_PREFIX = "fx:"

_FX_CACHE_LOCK = threading.RLock()
_FX_SETTINGS = {}            # settings cache  {key: str}
_FX_BTN = {}                 # button customisation cache {canon_key: {text,color,hidden}}
_FX_REFS = {}                # long callback-data references {n: tuple(parts)}
_FX_REF_N = [0]
FX_STOPPED = set()           # script_keys that were stopped on purpose
FX_EXIT_SEEN = set()         # (script_key, pid) pairs already reported
FX_LAST_START = {}           # script_key -> datetime of last (re)start
FX_RESTART_LOG = _fx_collections.defaultdict(list)   # script_key -> [timestamps]
_FX_TL = threading.local()   # thread-local: current (owner, project) being started


# ───────────────────────────── small utils ──────────────────────────────────
def h(value):
    """HTML-escape any value (we use parse_mode='HTML' in all new code)."""
    return _fx_html.escape(str(value), quote=False)


def fx_now():
    return datetime.now()


def fx_iso():
    return datetime.now().isoformat(timespec='seconds')


def fx_fmt_bytes(n):
    try:
        n = float(n)
    except Exception:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


def fx_fmt_dur(seconds):
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    hh, rem = divmod(rem, 3600)
    mm, ss = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if hh:
        parts.append(f"{hh}h")
    if mm:
        parts.append(f"{mm}m")
    if not parts:
        parts.append(f"{ss}s")
    return " ".join(parts)


def fx_trunc(text, n=3500):
    text = str(text)
    return text if len(text) <= n else text[: n - 15] + "\n…(truncated)"


def fx_dir_size(path, limit_files=20000):
    total = 0
    count = 0
    try:
        for root, dirs, files in os.walk(path):
            for f in files:
                count += 1
                if count > limit_files:
                    return total
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
    except Exception:
        pass
    return total


def fx_safe_join(base, rel):
    """Join and make sure the result is still inside `base` (path-traversal guard)."""
    base_real = os.path.realpath(base)
    target = os.path.realpath(os.path.join(base_real, rel))
    if target != base_real and not target.startswith(base_real + os.sep):
        return None
    return target


def fx_clean_filename(name):
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = re.sub(r'[^\w\-. ]', '_', name).strip(" .")
    return name[:80]


# ───────────────────────────── database layer ───────────────────────────────
def fx_exec(sql, params=(), fetch=None, many=False):
    """Run one statement under the global DB lock. fetch: None | 'one' | 'all'."""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            c = conn.cursor()
            if many:
                c.executemany(sql, params)
            else:
                c.execute(sql, params)
            result = None
            if fetch == 'all':
                result = c.fetchall()
            elif fetch == 'one':
                result = c.fetchone()
            conn.commit()
            return result
        except Exception as e:
            logger.error(f"fx_exec error: {e} | SQL: {sql[:120]}")
            return [] if fetch == 'all' else None
        finally:
            conn.close()


FX_SCHEMA = [
    '''CREATE TABLE IF NOT EXISTS fx_settings (key TEXT PRIMARY KEY, value TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_buttons (
           canon TEXT PRIMARY KEY, text TEXT, color TEXT, hidden INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS fx_audit (
           id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor INTEGER,
           action TEXT, target TEXT, detail TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_profiles (
           user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT,
           first_seen TEXT, last_seen TEXT, msg_count INTEGER DEFAULT 0, lang TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_env (
           user_id INTEGER, project TEXT, key TEXT, value TEXT,
           PRIMARY KEY (user_id, project, key))''',
    '''CREATE TABLE IF NOT EXISTS fx_flags (
           user_id INTEGER, project TEXT, key TEXT, value TEXT,
           PRIMARY KEY (user_id, project, key))''',
    '''CREATE TABLE IF NOT EXISTS fx_tickets (
           id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, subject TEXT,
           status TEXT DEFAULT 'open', created TEXT, updated TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_ticket_msgs (
           id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER, sender TEXT,
           sender_id INTEGER, text TEXT, ts TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_codes (
           code TEXT PRIMARY KEY, kind TEXT, amount INTEGER, max_uses INTEGER,
           used INTEGER DEFAULT 0, created_by INTEGER, created_at TEXT, expires_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_code_uses (
           code TEXT, user_id INTEGER, ts TEXT, PRIMARY KEY (code, user_id))''',
    '''CREATE TABLE IF NOT EXISTS fx_bonus (user_id INTEGER PRIMARY KEY, slots INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS fx_referrals (
           referred_id INTEGER PRIMARY KEY, referrer_id INTEGER, ts TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_trials (user_id INTEGER PRIMARY KEY, ts TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_notes (
           id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, admin_id INTEGER,
           note TEXT, ts TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_patterns (
           id INTEGER PRIMARY KEY AUTOINCREMENT, pattern TEXT UNIQUE, score INTEGER,
           label TEXT, added_by INTEGER, ts TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_plans (
           name TEXT PRIMARY KEY, days INTEGER, slots INTEGER, price TEXT, description TEXT)''',
    '''CREATE TABLE IF NOT EXISTS fx_notified (
           user_id INTEGER, tag TEXT, ts TEXT, PRIMARY KEY (user_id, tag))''',
    '''CREATE TABLE IF NOT EXISTS fx_run_history (
           id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, project TEXT,
           event TEXT, detail TEXT, ts TEXT)''',
]


def fx_init_tables():
    for stmt in FX_SCHEMA:
        fx_exec(stmt)
    logger.info("🧩 Extension tables ready.")


# ───────────────────────────── settings (KV) ────────────────────────────────
FX_SETTING_DEFAULTS = {
    'ui_theme': 'none',            # none | semantic | ocean | forest | sunset | mono
    'ui_color_mode': 'native',     # native (Bot API style) | emoji (prefix circles) | both
    'ui_welcome_text': '',
    'rules_text': ("📜 <b>Rules</b>\n\n1️⃣ No spam / abuse.\n2️⃣ No malicious scripts.\n"
                   "3️⃣ Respect server resources.\n4️⃣ Admins may stop projects at any time."),
    'antiflood_on': '1',
    'antiflood_limit': '15',       # updates ...
    'antiflood_window': '10',      # ... per N seconds
    'antiflood_mute': '60',        # seconds
    'registrations_open': '1',
    'crash_notify': '1',
    'crash_tail_lines': '15',
    'limit_mem_mb': '0',           # 0 = off (per project, applies to non-admins)
    'autoreset_max_per_hour': '6',
    'backup_hours': '0',           # 0 = off  (DB backup → owner)
    'daily_report': '0',           # 0/1
    'daily_report_hour': '9',
    'expiry_reminders': '1',
    'ref_slots_per': '1',
    'ref_max_bonus': '10',
    'ref_days_every': '0',
    'ref_days': '3',
    'trial_days': '0',             # 0 = trial disabled
    'support_enabled': '1',
    'support_cooldown': '30',
    'max_env_vars': '25',
    'max_upload_mb': '10',
    'welcome_photo': 'profile',    # profile | none
}


def fx_load_settings():
    rows = fx_exec("SELECT key, value FROM fx_settings", fetch='all') or []
    with _FX_CACHE_LOCK:
        _FX_SETTINGS.clear()
        for k, v in rows:
            _FX_SETTINGS[k] = v


def fx_get(key, default=None):
    """stored value  >  built-in default table  >  caller's default  >  ''."""
    with _FX_CACHE_LOCK:
        if key in _FX_SETTINGS:
            return _FX_SETTINGS[key]
    if key in FX_SETTING_DEFAULTS:
        return FX_SETTING_DEFAULTS[key]
    return default if default is not None else ''


def fx_get_int(key, default=0):
    try:
        return int(float(fx_get(key, str(default))))
    except (TypeError, ValueError):
        return default


def fx_get_bool(key, default=False):
    return str(fx_get(key, '1' if default else '0')).strip().lower() in ('1', 'true', 'yes', 'on')


def fx_set(key, value):
    value = str(value)
    with _FX_CACHE_LOCK:
        _FX_SETTINGS[key] = value
    fx_exec("INSERT OR REPLACE INTO fx_settings (key, value) VALUES (?, ?)", (key, value))


def fx_toggle(key, default=False):
    new = '0' if fx_get_bool(key, default) else '1'
    fx_set(key, new)
    return new == '1'


# ───────────────────────────── audit trail ──────────────────────────────────
def fx_log(actor, action, target='', detail=''):
    try:
        fx_exec("INSERT INTO fx_audit (ts, actor, action, target, detail) VALUES (?,?,?,?,?)",
                (fx_iso(), int(actor or 0), str(action)[:60], str(target)[:80], str(detail)[:300]))
    except Exception as e:
        logger.warning(f"audit log failed: {e}")


def fx_history(user_id, project, event, detail=''):
    """Per-project run history (start / stop / crash / restart ...)."""
    fx_exec("INSERT INTO fx_run_history (user_id, project, event, detail, ts) VALUES (?,?,?,?,?)",
            (user_id, project, event, str(detail)[:200], fx_iso()))
    fx_exec("DELETE FROM fx_run_history WHERE id IN (SELECT id FROM fx_run_history "
            "WHERE user_id=? AND project=? ORDER BY id DESC LIMIT -1 OFFSET 60)", (user_id, project))


# ───────────────────────────── per-project flags / env ──────────────────────
def fx_flag_get(uid, project, key, default=None):
    row = fx_exec("SELECT value FROM fx_flags WHERE user_id=? AND project=? AND key=?",
                  (uid, project, key), fetch='one')
    return row[0] if row else default


def fx_flag_set(uid, project, key, value):
    fx_exec("INSERT OR REPLACE INTO fx_flags (user_id, project, key, value) VALUES (?,?,?,?)",
            (uid, project, key, str(value)))


def fx_flag_del(uid, project, key):
    fx_exec("DELETE FROM fx_flags WHERE user_id=? AND project=? AND key=?", (uid, project, key))


def fx_flag_all_with(key, value='1'):
    return fx_exec("SELECT user_id, project FROM fx_flags WHERE key=? AND value=?",
                   (key, str(value)), fetch='all') or []


def fx_env_all(uid, project):
    rows = fx_exec("SELECT key, value FROM fx_env WHERE user_id=? AND project=? ORDER BY key",
                   (uid, project), fetch='all') or []
    return {k: v for k, v in rows}


# ───────────────────────────── identity helpers ─────────────────────────────
def fx_is_admin(uid):
    return uid in admin_ids


def fx_is_owner(uid):
    return uid == OWNER_ID


def fx_can_manage(actor, owner):
    return actor == owner or actor in admin_ids


def fx_project_info(uid, pname):
    return next((f for f in user_files.get(uid, []) if f[0] == pname), None)


def fx_script_key(uid, pname):
    return f"{uid}_{pname}"


def fx_user_rank(uid):
    """Returns (rank_label, expiry_text)."""
    if uid == OWNER_ID:
        return "👑 Owner", ""
    if uid in admin_ids:
        return "🛡️ Admin", ""
    sub = user_subscriptions.get(uid)
    if sub and sub.get('expiry') and sub['expiry'] > datetime.now():
        left = sub['expiry'] - datetime.now()
        return "⭐ Premium", f"{left.days}d {left.seconds // 3600}h"
    return "🆓 Free User", ""


def fx_bonus_slots(uid):
    row = fx_exec("SELECT slots FROM fx_bonus WHERE user_id=?", (uid,), fetch='one')
    return int(row[0]) if row and row[0] else 0


def fx_add_bonus_slots(uid, n):
    fx_exec("INSERT INTO fx_bonus (user_id, slots) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET slots = slots + ?", (uid, n, n))


_FX_BOT_USERNAME = [None]


def fx_bot_username():
    if _FX_BOT_USERNAME[0] is None:
        try:
            _FX_BOT_USERNAME[0] = bot.get_me().username
        except Exception:
            return None
    return _FX_BOT_USERNAME[0]


# ───────────────────────────── callback-data helpers ────────────────────────
def fx_cb(action, *parts):
    """Build compact callback_data (<=64 bytes). Falls back to a reference id."""
    parts = tuple(str(p) for p in parts)
    data = FX_PREFIX + ':'.join((action,) + parts)
    if len(data.encode('utf-8')) <= 64:
        return data
    with _FX_CACHE_LOCK:
        _FX_REF_N[0] += 1
        n = _FX_REF_N[0]
        _FX_REFS[n] = parts
        if len(_FX_REFS) > 3000:
            for old in sorted(_FX_REFS)[:1000]:
                _FX_REFS.pop(old, None)
    return f"{FX_PREFIX}{action}:~{n}"


def fx_parse(data):
    """'fx:act:a:b' -> ('act', ['a','b'])  (resolves '~n' references)."""
    body = data[len(FX_PREFIX):]
    action, _, rest = body.partition(':')
    if rest.startswith('~'):
        try:
            return action, list(_FX_REFS.get(int(rest[1:]), ()))
        except ValueError:
            return action, []
    return action, (rest.split(':') if rest else [])


def fx_arg_int(parts, idx, default=0):
    try:
        return int(parts[idx])
    except (IndexError, ValueError, TypeError):
        return default


# ───────────────────────────── handler registration ─────────────────────────
def fx_message_handler(**filters):
    """Register a message handler at the FRONT of the queue (so it beats the
    original catch-all handlers). Falls back to normal registration."""
    def deco(fn):
        try:
            hd = bot._build_handler_dict(fn, **filters)
            bot.message_handlers.insert(0, hd)
        except Exception:
            bot.message_handler(**filters)(fn)
        return fn
    return deco


def fx_callback_handler(prefix=FX_PREFIX):
    def deco(fn):
        func = lambda c, p=prefix: bool(getattr(c, 'data', None)) and c.data.startswith(p)
        try:
            hd = bot._build_handler_dict(fn, func=func)
            bot.callback_query_handlers.insert(0, hd)
        except Exception:
            bot.callback_query_handler(func=func)(fn)
        return fn
    return deco


def fx_guard_call(call, admin_only=False):
    """Common checks for callbacks: ban / lock / admin. True = allowed."""
    uid = call.from_user.id
    if is_user_banned(uid):
        bot.answer_callback_query(call.id, "🚫 You are banned.", show_alert=True)
        return False
    if bot_locked and uid not in admin_ids:
        bot.answer_callback_query(call.id, "🔒 Bot is locked by admin.", show_alert=True)
        return False
    if admin_only and uid not in admin_ids:
        bot.answer_callback_query(call.id, "⚠️ Admin permissions required.", show_alert=True)
        return False
    return True


def fx_guard_msg(message, admin_only=False, need_join=True):
    uid = message.from_user.id
    if is_user_banned(uid):
        bot.reply_to(message, "🚫 You are banned from using this bot.")
        return False
    if bot_locked and uid not in admin_ids:
        bot.reply_to(message, "🔒 Bot is locked by admin. Try again later.")
        return False
    if admin_only and uid not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return False
    if need_join and not check_force_join(message):
        return False
    return True


# ───────────────────────────── messaging helpers ────────────────────────────
def fx_edit(call_or_msg, text, markup=None, parse_mode='HTML'):
    """Edit the message of a callback; send a new one if editing fails."""
    msg = call_or_msg.message if hasattr(call_or_msg, 'message') else call_or_msg
    try:
        bot.edit_message_text(text, msg.chat.id, msg.message_id, reply_markup=markup,
                              parse_mode=parse_mode, disable_web_page_preview=True)
    except telebot.apihelper.ApiTelegramException as e:
        if "message is not modified" in str(e):
            return
        try:
            bot.send_message(msg.chat.id, text, reply_markup=markup, parse_mode=parse_mode,
                             disable_web_page_preview=True)
        except Exception as e2:
            logger.error(f"fx_edit failed: {e2}")
    except Exception as e:
        logger.error(f"fx_edit failed: {e}")


def fx_answer(call, text=None, alert=False):
    try:
        bot.answer_callback_query(call.id, text, show_alert=alert)
    except Exception:
        pass


def fx_notify_admins(text, markup=None, parse_mode='HTML'):
    for aid in list(admin_ids):
        try:
            bot.send_message(aid, text, reply_markup=markup, parse_mode=parse_mode)
        except Exception:
            pass


def fx_pages(items, page, per=8):
    total = max(1, (len(items) + per - 1) // per)
    page = max(0, min(page, total - 1))
    return items[page * per:(page + 1) * per], page, total


def fx_nav_row(action, page, total, *extra):
    """Pagination row: ⬅️ 2/5 ➡️ using callback fx:<action>:<page>:<extra...>"""
    row = []
    if page > 0:
        row.append(types.InlineKeyboardButton("⬅️", callback_data=fx_cb(action, page - 1, *extra)))
    row.append(types.InlineKeyboardButton(f"{page + 1}/{total}", callback_data='noop'))
    if page < total - 1:
        row.append(types.InlineKeyboardButton("➡️", callback_data=fx_cb(action, page + 1, *extra)))
    return row


# ───────────────────────────── prompt (ask-then-handle) ─────────────────────
def fx_prompt(chat_id, text, callback, *args, hint=True):
    """Ask the user for input; `callback(message, *args)` gets the next message.
    /cancel aborts; any other /command aborts and is re-dispatched normally."""
    msg = bot.send_message(chat_id, text + ("\n\n<i>/cancel to abort.</i>" if hint else ""),
                           parse_mode='HTML', disable_web_page_preview=True)
    bot.register_next_step_handler(msg, _fx_prompt_step, callback, args)
    return msg


def _fx_prompt_step(message, callback, args):
    txt = (message.text or '').strip()
    if txt.lower() == '/cancel':
        bot.reply_to(message, "❌ Cancelled.")
        return
    if txt.startswith('/') and txt.lower() not in ('/skip',):
        try:
            bot.process_new_messages([message])   # let the real command run
        except Exception:
            pass
        return
    try:
        callback(message, *args)
    except Exception as e:
        logger.error(f"prompt callback error: {e}", exc_info=True)
        try:
            bot.reply_to(message, f"❌ Error: {h(e)}", parse_mode='HTML')
        except Exception:
            pass


# ───────────────────────────── background loops ─────────────────────────────
_FX_LOOPS = {}


def fx_spawn_loop(name, interval, fn, first_delay=5):
    """Run fn() every `interval` seconds in a daemon thread (errors are logged)."""
    if name in _FX_LOOPS and _FX_LOOPS[name].is_alive():
        return

    def _runner():
        time.sleep(first_delay)
        while True:
            try:
                fn()
            except Exception as e:
                logger.error(f"loop '{name}' error: {e}", exc_info=True)
            time.sleep(interval)

    t = threading.Thread(target=_runner, name=f"fx-{name}", daemon=True)
    t.start()
    _FX_LOOPS[name] = t


# ───────────────────────────── profile tracking ─────────────────────────────
def fx_track_user(user):
    """Insert/update a user's profile row (username/full name/last seen)."""
    if not user or getattr(user, 'is_bot', False):
        return
    full = " ".join(x for x in (user.first_name, user.last_name) if x)
    now = fx_iso()
    fx_exec(
        "INSERT INTO fx_profiles (user_id, username, full_name, first_seen, last_seen, msg_count, lang) "
        "VALUES (?,?,?,?,?,1,?) ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, "
        "full_name=excluded.full_name, last_seen=excluded.last_seen, msg_count=msg_count+1, lang=excluded.lang",
        (user.id, user.username or '', full, now, now, getattr(user, 'language_code', '') or ''))


def fx_find_users(query, limit=25):
    """Search profiles by numeric id, @username fragment or name fragment."""
    q = str(query).strip()
    if not q:
        return []
    if q.lstrip('-').isdigit():
        rows = fx_exec("SELECT user_id, username, full_name FROM fx_profiles WHERE user_id=?",
                       (int(q),), fetch='all') or []
        if rows:
            return rows
        return [(int(q), '', '(not in profile table)')]
    like = f"%{q.lstrip('@')}%"
    return fx_exec("SELECT user_id, username, full_name FROM fx_profiles "
                   "WHERE username LIKE ? OR full_name LIKE ? ORDER BY last_seen DESC LIMIT ?",
                   (like, like, limit), fetch='all') or []


def fx_user_label(uid):
    row = fx_exec("SELECT username, full_name FROM fx_profiles WHERE user_id=?", (uid,), fetch='one')
    if row:
        uname, full = row
        base = f"@{uname}" if uname else (full or str(uid))
        return f"{base} ({uid})"
    return str(uid)


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v2.0 — PART 2 : UI CUSTOMISATION                         ║
# ║  Button names, button colours, themes, label packs, hide/show buttons,   ║
# ║  custom welcome text, rules text, keyboard push, extra menu entries.     ║
# ╚══════════════════════════════════════════════════════════════════════════╝

# ───────────────────────── registry of customisable buttons ─────────────────
# (canonical key, default label, group)
FX_UI_ITEMS = [
    # ---- main menu (reply keyboard texts / inline callback names) ----
    ('📢 Updates Channel', '📢 Updates Channel', 'main'),
    ('📤 Upload File', '📤 Upload File', 'main'),
    ('📂 Check Files', '📂 Check Files', 'main'),
    ('⚡ Bot Speed', '⚡ Bot Speed', 'main'),
    ('📊 Statistics', '📊 Statistics', 'main'),
    ('📦 Manual Install', '📦 Manual Install', 'main'),
    ('fx:n:start', '✍️ Create New File', 'main'),
    ('💻 Only Bot Coding', '💻 Only Bot Coding', 'main'),
    ('👤 My Info', '👤 My Info', 'main'),
    ('📞 Contact Owner', '📞 Contact Owner', 'main'),
    # ---- new user features ----
    ('🎁 Redeem Code', '🎁 Redeem Code', 'extra'),
    ('🎉 Free Trial', '🎉 Free Trial', 'extra'),
    ('🔗 Referral', '🔗 Referral', 'extra'),
    ('💎 Plans', '💎 Plans', 'extra'),
    ('🆘 Support', '🆘 Support', 'extra'),
    ('📜 Rules', '📜 Rules', 'extra'),
    # ---- admin ----
    ('💳 Subscriptions', '💳 Subscriptions', 'admin'),
    ('📢 Broadcast', '📢 Broadcast', 'admin'),
    ('🔒 Lock Bot', '🔒 Lock Bot', 'admin'),
    ('🔓 Unlock Bot', '🔓 Unlock Bot', 'admin'),
    ('🟢 Run All Code', '🟢 Run All Code', 'admin'),
    ('👥 User Management', '👥 User Management', 'admin'),
    ('📋 Pending Files', '📋 Pending Files', 'admin'),
    ('👑 Admin Panel', '👑 Admin Panel', 'admin'),
    ('📢 Channel Add', '📢 Channel Add', 'admin'),
    ('🎨 Customize UI', '🎨 Customize UI', 'admin'),
    ('⚙️ Bot Settings', '⚙️ Bot Settings', 'admin'),
    ('🖥️ System Info', '🖥️ System Info', 'admin'),
    ('🧾 Audit Log', '🧾 Audit Log', 'admin'),
    ('🔎 Find User', '🔎 Find User', 'admin'),
    ('🎟️ Codes', '🎟️ Codes', 'admin'),
    ('🎫 Tickets', '🎫 Tickets', 'admin'),
    ('🧪 Security Rules', '🧪 Security Rules', 'admin'),
    ('💠 Manage Plans', '💠 Manage Plans', 'admin'),
    ('🧰 Admin Tools', '🧰 Admin Tools', 'admin'),
    # ---- project control buttons (inline) ----
    ('ctl:start', '🟢 Start', 'proj'),
    ('ctl:stop', '🔴 Stop', 'proj'),
    ('ctl:restart', '🔄 Restart', 'proj'),
    ('ctl:delete', '🗑️ Delete', 'proj'),
    ('ctl:logs', '📜 Logs', 'proj'),
    ('ctl:changemain', '✏️ Change Main File', 'proj'),
    ('ctl:approve', '✅ Approve', 'proj'),
    ('ctl:reject', '❌ Reject', 'proj'),
    ('ctl:tools', '🧰 More Tools', 'proj'),
    ('back_to_main', '🔙 Back to Main', 'main'),
]
FX_UI_INDEX = {k: i for i, (k, _, _) in enumerate(FX_UI_ITEMS)}
FX_UI_DEFAULT = {k: d for k, d, _ in FX_UI_ITEMS}
FX_UI_GROUP = {k: g for k, _, g in FX_UI_ITEMS}

# inline callback_data  ->  canonical key
FX_ALIASES = {
    'upload': '📤 Upload File', 'check_files': '📂 Check Files', 'speed': '⚡ Bot Speed',
    'stats': '📊 Statistics', 'manual_install': '📦 Manual Install', 'my_info': '👤 My Info',
    'subscription': '💳 Subscriptions', 'broadcast': '📢 Broadcast', 'lock_bot': '🔒 Lock Bot',
    'unlock_bot': '🔓 Unlock Bot', 'admin_panel': '👑 Admin Panel',
    'run_all_scripts': '🟢 Run All Code', 'user_management': '👥 User Management',
    'pending_files': '📋 Pending Files', 'channel_add': '📢 Channel Add',
}
FX_TEXT_ALIASES = {'🛠️ Manual Install': '📦 Manual Install', '🟢 Run All Scripts': '🟢 Run All Code'}
FX_PREFIX_KEYS = [
    ('restart_', 'ctl:restart'), ('start_', 'ctl:start'), ('stop_', 'ctl:stop'),
    ('delete_', 'ctl:delete'), ('logs_', 'ctl:logs'), ('changemain_', 'ctl:changemain'),
    ('approve_file_', 'ctl:approve'), ('approve_zip_', 'ctl:approve'),
    ('reject_file_', 'ctl:reject'), ('reject_zip_', 'ctl:reject'),
    ('fx:pm:', 'ctl:tools'),
]

FX_SEMANTIC = {
    'ctl:start': 'success', 'ctl:approve': 'success', 'ctl:stop': 'danger',
    'ctl:delete': 'danger', 'ctl:reject': 'danger', 'ctl:restart': 'primary',
    'ctl:logs': 'primary', 'ctl:tools': 'primary', 'fx:n:start': 'success', '💻 Only Bot Coding': 'success', '🔒 Lock Bot': 'danger',
    '🔓 Unlock Bot': 'success', '📤 Upload File': 'success', '🟢 Run All Code': 'success',
    'back_to_main': 'primary', '📂 Check Files': 'primary',
}
FX_THEMES = {
    'none': {},
    'semantic': {},   # handled by FX_SEMANTIC
    'ocean': {'main': 'primary', 'admin': 'primary', 'extra': 'primary', 'proj': 'primary'},
    'forest': {'main': 'success', 'admin': 'success', 'extra': 'success', 'proj': 'success'},
    'sunset': {'main': 'danger', 'admin': 'primary', 'extra': 'success', 'proj': 'danger'},
    'contrast': {'main': 'primary', 'admin': 'danger', 'extra': 'success', 'proj': 'primary'},
}
FX_THEME_NAMES = {'none': '⚪ None', 'semantic': '🚦 Semantic (green/red)', 'ocean': '🔵 Ocean',
                  'forest': '🟢 Forest', 'sunset': '🌇 Sunset', 'contrast': '🎯 Contrast'}
FX_COLOR_EMOJI = {'primary': '🔵', 'success': '🟢', 'danger': '🔴'}
FX_COLOR_NAMES = {'primary': '🟦 Blue', 'success': '🟩 Green', 'danger': '🟥 Red'}

FX_PACK_BENGALI = {
    '📢 Updates Channel': '📢 আপডেট চ্যানেল', '📤 Upload File': '📤 ফাইল আপলোড',
    '📂 Check Files': '📂 আমার ফাইল', '⚡ Bot Speed': '⚡ বট স্পিড', '📊 Statistics': '📊 পরিসংখ্যান',
    '📦 Manual Install': '📦 মডিউল ইনস্টল', '👤 My Info': '👤 আমার তথ্য',
    '📞 Contact Owner': '📞 ওনারের সাথে যোগাযোগ', '🎁 Redeem Code': '🎁 রিডিম কোড',
    '🎉 Free Trial': '🎉 ফ্রি ট্রায়াল', '🔗 Referral': '🔗 রেফারেল', '💎 Plans': '💎 প্ল্যান',
    '🆘 Support': '🆘 সাপোর্ট', '📜 Rules': '📜 নিয়মাবলী', '💳 Subscriptions': '💳 সাবস্ক্রিপশন',
    '📢 Broadcast': '📢 ব্রডকাস্ট', '🔒 Lock Bot': '🔒 বট লক', '🔓 Unlock Bot': '🔓 বট আনলক',
    '🟢 Run All Code': '🟢 সব কোড চালু', '👥 User Management': '👥 ইউজার ম্যানেজমেন্ট',
    '📋 Pending Files': '📋 পেন্ডিং ফাইল', '👑 Admin Panel': '👑 অ্যাডমিন প্যানেল',
    '📢 Channel Add': '📢 চ্যানেল অ্যাড', '🎨 Customize UI': '🎨 UI কাস্টমাইজ',
    '⚙️ Bot Settings': '⚙️ বট সেটিংস', '🖥️ System Info': '🖥️ সিস্টেম ইনফো',
    '🧾 Audit Log': '🧾 অডিট লগ', '🔎 Find User': '🔎 ইউজার খুঁজুন', '🎟️ Codes': '🎟️ কোড',
    '🎫 Tickets': '🎫 টিকিট', '🧪 Security Rules': '🧪 সিকিউরিটি রুল', '💠 Manage Plans': '💠 প্ল্যান ম্যানেজ', '🧰 Admin Tools': '🧰 অ্যাডমিন টুলস',
    'ctl:start': '🟢 চালু', 'ctl:stop': '🔴 বন্ধ', 'ctl:restart': '🔄 রিস্টার্ট',
    'ctl:delete': '🗑️ ডিলিট', 'ctl:logs': '📜 লগ', 'ctl:changemain': '✏️ মেইন ফাইল বদল',
    'ctl:approve': '✅ অনুমোদন', 'ctl:reject': '❌ বাতিল', 'ctl:tools': '🧰 আরও টুলস',
    'fx:n:start': '✍️ নতুন ফাইল বানান', '💻 Only Bot Coding': '💻 শুধু বট কোডিং',
    'back_to_main': '🔙 মেইন মেনু',
}

_FX_CUSTOM_TEXT_KEYS = set()


# ───────────────────────── persistence + cache ──────────────────────────────
def fx_load_buttons():
    rows = fx_exec("SELECT canon, text, color, hidden FROM fx_buttons", fetch='all') or []
    with _FX_CACHE_LOCK:
        _FX_BTN.clear()
        for canon, text, color, hidden in rows:
            _FX_BTN[canon] = {'text': text or None, 'color': color or None, 'hidden': bool(hidden)}
    fx_sync_reply_logic()


def fx_btn_save(canon):
    rec = _FX_BTN.get(canon)
    if rec is None or not (rec.get('text') or rec.get('color') or rec.get('hidden')):
        _FX_BTN.pop(canon, None)
        fx_exec("DELETE FROM fx_buttons WHERE canon=?", (canon,))
    else:
        fx_exec("INSERT OR REPLACE INTO fx_buttons (canon, text, color, hidden) VALUES (?,?,?,?)",
                (canon, rec.get('text'), rec.get('color'), 1 if rec.get('hidden') else 0))
    fx_sync_reply_logic()


def fx_btn_rec(canon):
    return _FX_BTN.setdefault(canon, {'text': None, 'color': None, 'hidden': False})


def fx_sync_reply_logic():
    """Make customised reply-keyboard labels trigger the same handlers."""
    try:
        for t in list(_FX_CUSTOM_TEXT_KEYS):
            BUTTON_TEXT_TO_LOGIC.pop(t, None)
        _FX_CUSTOM_TEXT_KEYS.clear()
        for canon, rec in list(_FX_BTN.items()):
            t = rec.get('text')
            if t and canon in BUTTON_TEXT_TO_LOGIC and t not in BUTTON_TEXT_TO_LOGIC:
                BUTTON_TEXT_TO_LOGIC[t] = BUTTON_TEXT_TO_LOGIC[canon]
                _FX_CUSTOM_TEXT_KEYS.add(t)
    except Exception as e:
        logger.error(f"fx_sync_reply_logic: {e}")


def fx_canon(cb, text):
    if cb:
        if cb in FX_ALIASES:
            return FX_ALIASES[cb]
        for pre, canon in FX_PREFIX_KEYS:
            if cb.startswith(pre):
                return canon
        return cb
    return FX_TEXT_ALIASES.get(text, text)


def fx_resolve_style(canon, hint=None):
    rec = _FX_BTN.get(canon)
    if rec and rec.get('color'):
        return rec['color']
    theme = fx_get('ui_theme', 'none')
    if theme == 'none':
        return None
    if theme == 'semantic':
        return hint or FX_SEMANTIC.get(canon)
    if hint == 'danger':
        return 'danger'
    return FX_THEMES.get(theme, {}).get(FX_UI_GROUP.get(canon, 'main'))


def fx_decorate_dict(d, canon, hint=None):
    """Apply custom text / colour to a serialised button dict (in place)."""
    try:
        rec = _FX_BTN.get(canon)
        if rec and rec.get('text'):
            d['text'] = rec['text']
        color = fx_resolve_style(canon, hint)
        if color:
            mode = fx_get('ui_color_mode', 'native')
            if mode in ('native', 'both'):
                d['style'] = color
            if mode in ('emoji', 'both'):
                d['text'] = f"{FX_COLOR_EMOJI[color]} {d.get('text', '')}"
    except Exception as e:
        logger.error(f"fx_decorate_dict: {e}")
    return d


# ───────────────────────── monkey-patch serialisation ───────────────────────
if not getattr(types.InlineKeyboardButton, '_fx_patched', False):
    _fx_orig_ikb_to_dict = types.InlineKeyboardButton.to_dict

    def _fx_ikb_to_dict(self):
        d = _fx_orig_ikb_to_dict(self)
        canon = fx_canon(d.get('callback_data'), d.get('text'))
        return fx_decorate_dict(d, canon, getattr(self, '_fx_hint', None))

    types.InlineKeyboardButton.to_dict = _fx_ikb_to_dict
    types.InlineKeyboardButton._fx_patched = True

if not getattr(types.KeyboardButton, '_fx_patched', False):
    _fx_orig_kb_to_dict = types.KeyboardButton.to_dict

    def _fx_kb_to_dict(self):
        d = _fx_orig_kb_to_dict(self)
        canon = fx_canon(None, d.get('text'))
        return fx_decorate_dict(d, canon, None)

    types.KeyboardButton.to_dict = _fx_kb_to_dict
    types.KeyboardButton._fx_patched = True


def fx_btn(text, cb=None, url=None, hint=None):
    """Create an InlineKeyboardButton, optionally with a semantic colour hint."""
    if url:
        b = types.InlineKeyboardButton(text, url=url)
    else:
        b = types.InlineKeyboardButton(text, callback_data=cb)
    if hint:
        b._fx_hint = hint
    return b


def fx_show(ctx, text, markup=None):
    """ctx = CallbackQuery (edit in place) or chat_id (send new)."""
    if hasattr(ctx, 'message'):
        fx_edit(ctx, text, markup)
    else:
        try:
            bot.send_message(ctx, text, reply_markup=markup, parse_mode='HTML',
                             disable_web_page_preview=True)
        except Exception as e:
            logger.error(f"fx_show: {e}")


# ───────────────────────── keyboards (override originals) ───────────────────
FX_EXTRA_USER_ROWS = [
    ["🎁 Redeem Code", "🎉 Free Trial"],
    ["🔗 Referral", "💎 Plans"],
    ["🆘 Support", "📜 Rules"],
]
FX_EXTRA_ADMIN_ROWS = [
    ["🎨 Customize UI", "⚙️ Bot Settings"],
    ["🖥️ System Info", "🧾 Audit Log"],
    ["🔎 Find User", "🎟️ Codes"],
    ["🎫 Tickets", "🧪 Security Rules"],
    ["🧰 Admin Tools", "💠 Manage Plans"],
]


def _fx_is_hidden(canon):
    rec = _FX_BTN.get(canon)
    return bool(rec and rec.get('hidden'))


def create_reply_keyboard_main_menu(user_id):          # noqa: F811  (override)
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    if user_id in admin_ids:
        layout = ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC + FX_EXTRA_USER_ROWS + FX_EXTRA_ADMIN_ROWS
    else:
        layout = COMMAND_BUTTONS_LAYOUT_USER_SPEC + FX_EXTRA_USER_ROWS
    for row in layout:
        row_btns = []
        for text in row:
            if text == "🔒 Lock Bot" and bot_locked:
                text = "🔓 Unlock Bot"
            if text == "🎉 Free Trial" and fx_get_int('trial_days', 0) <= 0:
                continue
            if _fx_is_hidden(fx_canon(None, text)):
                continue
            row_btns.append(types.KeyboardButton(text))
        if row_btns:
            markup.add(*row_btns)
    return markup


_fx_orig_create_main_menu_inline = create_main_menu_inline


def create_main_menu_inline(user_id):                  # noqa: F811  (override)
    markup = _fx_orig_create_main_menu_inline(user_id)
    try:
        last_row = markup.keyboard.pop() if markup.keyboard else None
        # remove hidden buttons
        new_rows = []
        for row in markup.keyboard:
            kept = [b for b in row if not _fx_is_hidden(
                fx_canon(getattr(b, 'callback_data', None), getattr(b, 'text', '')))]
            if kept:
                new_rows.append(kept)
        markup.keyboard = new_rows
        rows = [
            [fx_btn("🔗 Referral", cb=fx_cb('m', 'ref')), fx_btn("💎 Plans", cb=fx_cb('m', 'plans'))],
            [fx_btn("🆘 Support", cb=fx_cb('m', 'support')), fx_btn("📜 Rules", cb=fx_cb('m', 'rules'))],
            [fx_btn("🎁 Redeem Code", cb=fx_cb('m', 'redeem'))],
        ]
        if fx_get_int('trial_days', 0) > 0:
            rows[2].append(fx_btn("🎉 Free Trial", cb=fx_cb('m', 'trial')))
        if user_id in admin_ids:
            rows += [
                [fx_btn("🎨 Customize UI", cb=fx_cb('m', 'ui')), fx_btn("⚙️ Bot Settings", cb=fx_cb('m', 'settings'))],
                [fx_btn("🖥️ System Info", cb=fx_cb('m', 'sys')), fx_btn("🧾 Audit Log", cb=fx_cb('m', 'audit'))],
                [fx_btn("🔎 Find User", cb=fx_cb('m', 'find')), fx_btn("🎟️ Codes", cb=fx_cb('m', 'codes'))],
                [fx_btn("🎫 Tickets", cb=fx_cb('m', 'tickets')), fx_btn("🧪 Security Rules", cb=fx_cb('m', 'secrules'))],
                [fx_btn("🧰 Admin Tools", cb=fx_cb('m', 'tools')), fx_btn("💠 Manage Plans", cb=fx_cb('m', 'mplans'))],
            ]
        for r in rows:
            r = [b for b in r if not _fx_is_hidden(fx_canon(b.callback_data, b.text))]
            if r:
                markup.keyboard.append(r)
        if last_row:
            markup.keyboard.append(last_row)
    except Exception as e:
        logger.error(f"create_main_menu_inline extension failed: {e}", exc_info=True)
    return markup


# ───────────────────────── menu dispatch (reply + inline) ───────────────────
# Each entry takes (chat_id, user_id). Functions are defined in later parts and
# resolved lazily, so order of definition does not matter.
def _fx_lazy(name):
    def _call(chat_id, uid):
        fn = globals().get(name)
        if fn is None:
            bot.send_message(chat_id, "⚠️ Feature not available.")
            return
        return fn(chat_id, uid)
    return _call


FX_MENU_ACTIONS = {
    'ref': ('🔗 Referral', 'fx_show_referral', False),
    'plans': ('💎 Plans', 'fx_show_plans', False),
    'support': ('🆘 Support', 'fx_support_start', False),
    'rules': ('📜 Rules', 'fx_show_rules', False),
    'redeem': ('🎁 Redeem Code', 'fx_redeem_start', False),
    'trial': ('🎉 Free Trial', 'fx_trial_claim', False),
    'ui': ('🎨 Customize UI', 'fx_ui_home', True),
    'settings': ('⚙️ Bot Settings', 'fx_settings_home', True),
    'sys': ('🖥️ System Info', 'fx_sysinfo_show', True),
    'audit': ('🧾 Audit Log', 'fx_audit_show', True),
    'find': ('🔎 Find User', 'fx_find_start', True),
    'codes': ('🎟️ Codes', 'fx_codes_home', True),
    'tickets': ('🎫 Tickets', 'fx_tickets_admin_home', True),
    'secrules': ('🧪 Security Rules', 'fx_secrules_home', True),
    'mplans': ('💠 Manage Plans', 'fx_plans_admin_home', True),
    'tools': ('🧰 Admin Tools', 'fx_tools_home', True),
}


def _fx_register_menu_buttons():
    for key, (label, fname, admin_only) in FX_MENU_ACTIONS.items():
        def _mk(fname=fname, admin_only=admin_only):
            def _logic(message):
                uid = message.from_user.id
                if admin_only and uid not in admin_ids:
                    bot.reply_to(message, "⚠️ Admin permissions required.")
                    return
                fn = globals().get(fname)
                if fn:
                    fn(message.chat.id, uid)
            return _logic
        BUTTON_TEXT_TO_LOGIC[label] = _mk()


_fx_register_menu_buttons()


@fx_callback_handler('fx:m:')
def fx_cb_menu(call):
    if not fx_guard_call(call):
        return
    action, parts = fx_parse(call.data)
    entry = FX_MENU_ACTIONS.get(parts[0] if parts else '')
    if not entry:
        fx_answer(call, "Unknown action.")
        return
    label, fname, admin_only = entry
    uid = call.from_user.id
    if admin_only and uid not in admin_ids:
        fx_answer(call, "⚠️ Admin permissions required.", True)
        return
    fx_answer(call)
    fn = globals().get(fname)
    if fn:
        fn(call.message.chat.id, uid)


# ───────────────────────── /start override + welcome ────────────────────────
def fx_render_welcome(template, user):
    uid = user.id
    rank, expiry = fx_user_rank(uid)
    limit = get_user_file_limit(uid)
    limit_s = "∞" if limit == float('inf') else str(limit)
    values = {
        '{name}': h(user.first_name or 'User'), '{id}': str(uid),
        '{username}': h('@' + user.username) if user.username else 'N/A',
        '{rank}': rank, '{expiry}': expiry or '—',
        '{projects}': str(get_user_file_count(uid)), '{limit}': limit_s,
        '{bot}': h(fx_bot_username() or ''), '{uptime}': fx_fmt_dur(time.time() - BOT_START_TIME),
    }
    out = template
    for k, v in values.items():
        out = out.replace(k, v)
    return out


@fx_message_handler(commands=['start'])
def fx_cmd_start(message):
    uid = message.from_user.id
    chat_id = message.chat.id
    parts = (message.text or '').split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ''
    is_new = uid not in active_users

    if is_user_banned(uid):
        bot.send_message(chat_id, "🚫 You are banned from using this bot.")
        return
    if is_new and uid not in admin_ids and not fx_get_bool('registrations_open', True):
        bot.send_message(chat_id, "🚧 New registrations are currently closed. Please try again later.")
        return
    if is_new and payload.startswith('ref_'):
        fn = globals().get('fx_referral_try')
        if fn:
            try:
                fn(uid, payload, message.from_user)
            except Exception as e:
                logger.error(f"referral error: {e}", exc_info=True)

    template = (fx_get('ui_welcome_text', '') or '').strip()
    if not template:
        return _logic_send_welcome(message)

    # ---- custom welcome ----
    if not check_force_join(message):
        return
    if bot_locked and uid not in admin_ids:
        bot.send_message(chat_id, "🔒 <b>Bot Temporarily Locked</b>\n\nPlease try again later.", parse_mode='HTML')
        return
    if uid not in active_users:
        add_active_user(uid)
        if uid not in user_files:
            try:
                u = message.from_user
                bot.send_message(OWNER_ID,
                                 f"🎉 <b>New user</b>\n👤 {h(u.first_name or '')}\n"
                                 f"✳️ @{h(u.username or 'N/A')}\n🆔 <code>{uid}</code>", parse_mode='HTML')
            except Exception:
                pass
    text = fx_render_welcome(template, message.from_user)
    markup = create_reply_keyboard_main_menu(uid)
    photo_id = None
    if fx_get('welcome_photo', 'profile') == 'profile':
        try:
            photos = bot.get_user_profile_photos(uid, limit=1)
            if photos.photos:
                photo_id = photos.photos[0][-1].file_id
        except Exception:
            pass
    try:
        if photo_id and len(text) <= 1000:
            bot.send_photo(chat_id, photo_id, caption=text, reply_markup=markup, parse_mode='HTML')
        else:
            bot.send_message(chat_id, text, reply_markup=markup, parse_mode='HTML',
                             disable_web_page_preview=True)
    except Exception as e:
        logger.warning(f"custom welcome HTML failed ({e}); sending plain")
        bot.send_message(chat_id, re.sub(r'<[^>]+>', '', text), reply_markup=markup)


@fx_message_handler(commands=['rules'])
def fx_cmd_rules(message):
    if fx_guard_msg(message):
        fx_show_rules(message.chat.id, message.from_user.id)


def fx_show_rules(chat_id, uid=None):
    text = fx_get('rules_text', '') or "No rules have been set."
    try:
        bot.send_message(chat_id, text, parse_mode='HTML', disable_web_page_preview=True)
    except Exception:
        bot.send_message(chat_id, re.sub(r'<[^>]+>', '', text))


# ───────────────────────── customise-UI panel ───────────────────────────────
def fx_ui_home(ctx, uid=None):
    customised = sum(1 for r in _FX_BTN.values() if r.get('text'))
    colored = sum(1 for r in _FX_BTN.values() if r.get('color'))
    hidden = sum(1 for r in _FX_BTN.values() if r.get('hidden'))
    theme = fx_get('ui_theme', 'none')
    mode = fx_get('ui_color_mode', 'native')
    text = ("🎨 <b>UI Customization</b>\n──────────────────────\n"
            f"🎭 Theme: <b>{h(FX_THEME_NAMES.get(theme, theme))}</b>\n"
            f"🎚️ Colour mode: <b>{h(mode)}</b>\n"
            f"✏️ Renamed buttons: <b>{customised}</b> · 🎨 Coloured: <b>{colored}</b> · 👁 Hidden: <b>{hidden}</b>\n"
            f"🖼️ Welcome text: <b>{'custom' if fx_get('ui_welcome_text') else 'default'}</b>\n\n"
            "<i>Colour mode:</i> <b>native</b> = Telegram's own button colours (needs a recent "
            "Bot API / client), <b>emoji</b> = coloured circle in front of the label (works everywhere), "
            "<b>both</b> = both.")
    m = types.InlineKeyboardMarkup(row_width=2)
    m.row(fx_btn("🔘 Buttons (name / colour)", cb=fx_cb('ub', 0)))
    m.row(fx_btn("🎭 Theme", cb=fx_cb('ut')), fx_btn("🌐 Label Pack", cb=fx_cb('ul')))
    m.row(fx_btn("🖼️ Welcome Text", cb=fx_cb('uw')), fx_btn("📜 Rules Text", cb=fx_cb('uR')))
    m.row(fx_btn("🎚️ Colour Mode", cb=fx_cb('um')), fx_btn("👁 Preview", cb=fx_cb('up')))
    m.row(fx_btn("📣 Push Keyboard To All", cb=fx_cb('uP')))
    m.row(fx_btn("🧹 Reset Everything", cb=fx_cb('uA'), hint='danger'))
    m.row(fx_btn("🔙 Back to Main", cb='back_to_main'))
    fx_show(ctx, text, m)


def fx_ui_buttons_page(call, page):
    items = [(k, FX_UI_DEFAULT[k]) for k, _, _ in FX_UI_ITEMS]
    chunk, page, total = fx_pages(items, page, 8)
    m = types.InlineKeyboardMarkup(row_width=1)
    for canon, default in chunk:
        rec = _FX_BTN.get(canon, {})
        label = rec.get('text') or default
        flags = ""
        if rec.get('color'):
            flags += FX_COLOR_EMOJI[rec['color']]
        if rec.get('hidden'):
            flags += "🙈"
        m.add(fx_btn(f"{flags} {label}".strip(), cb=fx_cb('ud', FX_UI_INDEX[canon], page)))
    m.row(*fx_nav_row('ub', page, total))
    m.row(fx_btn("🔙 UI Menu", cb=fx_cb('uh')))
    fx_edit(call, f"🔘 <b>Buttons</b> (page {page + 1}/{total})\nTap a button to rename / recolour / hide it.", m)


def fx_ui_detail(call, idx, page=0):
    if idx < 0 or idx >= len(FX_UI_ITEMS):
        fx_answer(call, "Not found.", True)
        return
    canon, default, group = FX_UI_ITEMS[idx]
    rec = _FX_BTN.get(canon, {})
    cur_color = rec.get('color')
    text = (f"🔘 <b>{h(default)}</b>\n──────────────────────\n"
            f"Current label: <b>{h(rec.get('text') or default)}</b>\n"
            f"Colour: <b>{h(FX_COLOR_NAMES.get(cur_color, '⬜ default / theme'))}</b>\n"
            f"Visible: <b>{'no 🙈' if rec.get('hidden') else 'yes'}</b>\n"
            f"Group: <code>{group}</code>")
    m = types.InlineKeyboardMarkup(row_width=3)
    m.row(fx_btn("✏️ Rename", cb=fx_cb('ur', idx)))
    m.row(
        fx_btn(("• " if not cur_color else "") + "⬜ Default", cb=fx_cb('uc', idx, 'none')),
        fx_btn(("• " if cur_color == 'primary' else "") + "🟦 Blue", cb=fx_cb('uc', idx, 'primary')),
    )
    m.row(
        fx_btn(("• " if cur_color == 'success' else "") + "🟩 Green", cb=fx_cb('uc', idx, 'success')),
        fx_btn(("• " if cur_color == 'danger' else "") + "🟥 Red", cb=fx_cb('uc', idx, 'danger')),
    )
    m.row(fx_btn("🙈 Hide" if not rec.get('hidden') else "👁 Show", cb=fx_cb('ux', idx)),
          fx_btn("♻️ Reset", cb=fx_cb('uz', idx)))
    m.row(fx_btn("🔙 Buttons", cb=fx_cb('ub', page)))
    fx_edit(call, text, m)


def fx_ui_do_rename(message, idx, call_msg=None):
    canon, default, _ = FX_UI_ITEMS[idx]
    new = (message.text or '').strip()
    if not new:
        bot.reply_to(message, "⚠️ Empty text. Cancelled.")
        return
    if new.lower() == '/reset':
        fx_btn_rec(canon)['text'] = None
    else:
        if len(new) > 40:
            bot.reply_to(message, "⚠️ Max 40 characters. Cancelled.")
            return
        taken = {r.get('text') for c, r in _FX_BTN.items() if c != canon and r.get('text')}
        if new in taken or (new in FX_UI_DEFAULT.values() and new != default):
            bot.reply_to(message, "⚠️ Another button already uses that label. Cancelled.")
            return
        fx_btn_rec(canon)['text'] = new
    fx_btn_save(canon)
    fx_log(message.from_user.id, 'ui_rename', canon, new)
    bot.send_message(message.chat.id,
                     f"✅ <b>{h(default)}</b> → <b>{h(new if new.lower() != '/reset' else default)}</b>\n"
                     "Keyboard refreshed below. 👇",
                     parse_mode='HTML', reply_markup=create_reply_keyboard_main_menu(message.from_user.id))


def fx_ui_apply_pack(pack):
    count = 0
    for canon, default, _ in FX_UI_ITEMS:
        rec = fx_btn_rec(canon)
        if pack == 'default':
            rec['text'] = None
        elif pack == 'bengali':
            rec['text'] = FX_PACK_BENGALI.get(canon)
        elif pack == 'minimal':
            stripped = re.sub(r'^[^\w]+', '', default).strip()
            rec['text'] = stripped or None
        else:
            continue
        fx_btn_save(canon)
        count += 1
    return count


@fx_callback_handler('fx:u')
def fx_cb_ui(call):
    if not fx_guard_call(call, admin_only=True):
        return
    action, p = fx_parse(call.data)
    uid = call.from_user.id
    fx_answer(call)

    if action == 'uh':
        fx_ui_home(call)
    elif action == 'ub':
        fx_ui_buttons_page(call, fx_arg_int(p, 0))
    elif action == 'ud':
        fx_ui_detail(call, fx_arg_int(p, 0, -1), fx_arg_int(p, 1))
    elif action == 'ur':
        idx = fx_arg_int(p, 0, -1)
        if 0 <= idx < len(FX_UI_ITEMS):
            fx_prompt(call.message.chat.id,
                      f"✏️ Send the new label for <b>{h(FX_UI_ITEMS[idx][1])}</b>\n"
                      "(emoji allowed, max 40 chars). Send /reset to restore the default.",
                      fx_ui_do_rename, idx)
    elif action == 'uc':
        idx = fx_arg_int(p, 0, -1)
        color = p[1] if len(p) > 1 else 'none'
        if 0 <= idx < len(FX_UI_ITEMS):
            canon = FX_UI_ITEMS[idx][0]
            fx_btn_rec(canon)['color'] = None if color == 'none' else color
            fx_btn_save(canon)
            fx_log(uid, 'ui_color', canon, color)
            fx_ui_detail(call, idx)
    elif action == 'ux':
        idx = fx_arg_int(p, 0, -1)
        if 0 <= idx < len(FX_UI_ITEMS):
            canon = FX_UI_ITEMS[idx][0]
            rec = fx_btn_rec(canon)
            rec['hidden'] = not rec.get('hidden')
            fx_btn_save(canon)
            fx_ui_detail(call, idx)
    elif action == 'uz':
        idx = fx_arg_int(p, 0, -1)
        if 0 <= idx < len(FX_UI_ITEMS):
            canon = FX_UI_ITEMS[idx][0]
            _FX_BTN[canon] = {'text': None, 'color': None, 'hidden': False}
            fx_btn_save(canon)
            fx_ui_detail(call, idx)
    elif action == 'ut':
        m = types.InlineKeyboardMarkup(row_width=2)
        cur = fx_get('ui_theme', 'none')
        for key, label in FX_THEME_NAMES.items():
            m.add(fx_btn(("✅ " if key == cur else "") + label, cb=fx_cb('uts', key)))
        m.add(fx_btn("🔙 UI Menu", cb=fx_cb('uh')))
        fx_edit(call, "🎭 <b>Theme</b>\nPick a colour scheme for all buttons. Individual colours you set "
                      "on a button always win over the theme.", m)
    elif action == 'uts':
        key = p[0] if p else 'none'
        if key in FX_THEME_NAMES:
            fx_set('ui_theme', key)
            fx_log(uid, 'ui_theme', key)
        fx_ui_home(call)
    elif action == 'ul':
        m = types.InlineKeyboardMarkup(row_width=1)
        m.add(fx_btn("🇬🇧 Default (English)", cb=fx_cb('uls', 'default')),
              fx_btn("🇧🇩 বাংলা (Bengali)", cb=fx_cb('uls', 'bengali')),
              fx_btn("▫️ Minimal (no emoji)", cb=fx_cb('uls', 'minimal')),
              fx_btn("🔙 UI Menu", cb=fx_cb('uh')))
        fx_edit(call, "🌐 <b>Label Pack</b>\nApplies a full set of button names at once "
                      "(overwrites custom names). You can still edit single buttons afterwards.", m)
    elif action == 'uls':
        pack = p[0] if p else 'default'
        n = fx_ui_apply_pack(pack)
        fx_log(uid, 'ui_pack', pack)
        bot.send_message(call.message.chat.id, f"✅ Label pack <b>{h(pack)}</b> applied to {n} buttons.",
                         parse_mode='HTML', reply_markup=create_reply_keyboard_main_menu(uid))
        fx_ui_home(call)
    elif action == 'um':
        order = ['native', 'emoji', 'both']
        cur = fx_get('ui_color_mode', 'native')
        fx_set('ui_color_mode', order[(order.index(cur) + 1) % 3] if cur in order else 'native')
        fx_ui_home(call)
    elif action == 'up':
        bot.send_message(call.message.chat.id, "👁 <b>Inline menu preview</b>", parse_mode='HTML',
                         reply_markup=create_main_menu_inline(uid))
        bot.send_message(call.message.chat.id, "👁 Reply keyboard preview ↓",
                         reply_markup=create_reply_keyboard_main_menu(uid))
    elif action == 'uP':
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("✅ Yes, push", cb=fx_cb('uP2'), hint='success'),
              fx_btn("❌ No", cb=fx_cb('uh')))
        fx_edit(call, f"📣 Send a silent “menu updated” message with the new keyboard to "
                      f"<b>{len(active_users)}</b> users?", m)
    elif action == 'uP2':
        threading.Thread(target=fx_push_keyboard, args=(call.message.chat.id,), daemon=True).start()
        fx_edit(call, "📣 Pushing keyboard in background… you'll get a report.")
    elif action == 'uw':
        has = bool(fx_get('ui_welcome_text'))
        m = types.InlineKeyboardMarkup(row_width=2)
        m.row(fx_btn("✏️ Set Text", cb=fx_cb('uws')), fx_btn("👁 Preview", cb=fx_cb('uwp')))
        m.row(fx_btn("🖼️ Photo: " + fx_get('welcome_photo', 'profile'), cb=fx_cb('uwm')),
              fx_btn("♻️ Reset", cb=fx_cb('uwr')))
        m.row(fx_btn("🔙 UI Menu", cb=fx_cb('uh')))
        fx_edit(call, "🖼️ <b>Welcome message</b>\nStatus: <b>" + ("custom" if has else "built-in") + "</b>\n\n"
                "Placeholders: <code>{name} {id} {username} {rank} {expiry} {projects} {limit} {bot} {uptime}</code>\n"
                "HTML tags (<code>&lt;b&gt; &lt;i&gt; &lt;code&gt;</code>) are allowed.", m)
    elif action == 'uws':
        fx_prompt(call.message.chat.id, "✏️ Send the new <b>welcome text</b>.", fx_ui_set_welcome)
    elif action == 'uwp':
        tpl = fx_get('ui_welcome_text') or "(built-in welcome is used)"
        out = fx_render_welcome(tpl, call.from_user)
        try:
            bot.send_message(call.message.chat.id, out, parse_mode='HTML')
        except Exception as e:
            bot.send_message(call.message.chat.id, f"❌ HTML error: {e}")
    elif action == 'uwm':
        fx_set('welcome_photo', 'none' if fx_get('welcome_photo', 'profile') == 'profile' else 'profile')
        call.data = fx_cb('uw')
        fx_cb_ui(call)
    elif action == 'uwr':
        fx_set('ui_welcome_text', '')
        fx_log(uid, 'ui_welcome_reset')
        fx_ui_home(call)
    elif action == 'uR':
        fx_prompt(call.message.chat.id,
                  "📜 Send the new <b>rules text</b> (HTML allowed). Current rules:\n\n" + fx_get('rules_text', ''),
                  fx_ui_set_rules)
    elif action == 'uA':
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("⚠️ Yes, reset all", cb=fx_cb('uA2'), hint='danger'), fx_btn("❌ No", cb=fx_cb('uh')))
        fx_edit(call, "🧹 Reset <b>all</b> button names / colours / hidden flags, theme and welcome text?", m)
    elif action == 'uA2':
        fx_exec("DELETE FROM fx_buttons")
        _FX_BTN.clear()
        fx_sync_reply_logic()
        for k in ('ui_theme', 'ui_color_mode', 'ui_welcome_text'):
            fx_set(k, FX_SETTING_DEFAULTS[k])
        fx_log(uid, 'ui_reset_all')
        bot.send_message(call.message.chat.id, "✅ UI reset to defaults.",
                         reply_markup=create_reply_keyboard_main_menu(uid))
        fx_ui_home(call)


def fx_ui_set_welcome(message):
    text = (message.text or '').strip()
    if not text:
        bot.reply_to(message, "⚠️ Empty text. Cancelled.")
        return
    try:
        bot.send_message(message.chat.id, fx_render_welcome(text, message.from_user), parse_mode='HTML')
    except Exception as e:
        bot.reply_to(message, f"❌ Invalid HTML, not saved: {h(e)}", parse_mode='HTML')
        return
    fx_set('ui_welcome_text', text)
    fx_log(message.from_user.id, 'ui_welcome_set')
    bot.reply_to(message, "✅ Welcome text saved (preview above).")


def fx_ui_set_rules(message):
    text = (message.text or '').strip()
    if not text:
        bot.reply_to(message, "⚠️ Empty text. Cancelled.")
        return
    try:
        bot.send_message(message.chat.id, text, parse_mode='HTML')
    except Exception as e:
        bot.reply_to(message, f"❌ Invalid HTML, not saved: {h(e)}", parse_mode='HTML')
        return
    fx_set('rules_text', text)
    fx_log(message.from_user.id, 'rules_set')
    bot.reply_to(message, "✅ Rules saved.")


def fx_push_keyboard(admin_chat):
    ok = fail = 0
    for i, uid in enumerate(list(active_users)):
        try:
            bot.send_message(uid, "🔄 Menu updated.", reply_markup=create_reply_keyboard_main_menu(uid),
                             disable_notification=True)
            ok += 1
        except Exception:
            fail += 1
        if (i + 1) % 20 == 0:
            time.sleep(1.2)
    try:
        bot.send_message(admin_chat, f"📣 Keyboard push done. ✅ {ok} · ❌ {fail}")
    except Exception:
        pass


@fx_message_handler(commands=['customize'])
def fx_cmd_customize(message):
    if fx_guard_msg(message, admin_only=True):
        fx_ui_home(message.chat.id)


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v2.0 — PART 3 : PROJECT MANAGEMENT                       ║
# ║  Tools panel on every project: resources, full/searchable logs, stdin,   ║
# ║  env vars, file manager, backup ZIP, clone, rename, auto-restart,        ║
# ║  scheduled restart, crash alerts, memory limit watchdog, run history.    ║
# ╚══════════════════════════════════════════════════════════════════════════╝

FX_KILL_REASON = {}
FX_STARTING = {}
FX_FM_CACHE = {}
FX_PAUSED_NOTIFIED = set()

FX_ENV_BLOCK_EXACT = {
    'PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'TMPDIR', 'TEMP', 'TMP', 'BROWSER', 'EDITOR',
    'VISUAL', 'PS1', 'IFS', 'LANG', 'LC_ALL', 'BOT_TOKEN', 'OWNER_ID', 'ADMIN_ID',
}
FX_ENV_BLOCK_PREFIX = ('PYTHON', 'PIP_', 'NPM_', 'NODE_', 'LD_', 'DYLD_', 'SSL_', 'REQUESTS_',
                       'CURL_', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'ALL_PROXY', 'XDG_',
                       'GIT_', 'npm_', 'PYENV', 'VIRTUAL_ENV')
FX_HOST_SECRETS = ('BOT_TOKEN', 'OWNER_ID', 'ADMIN_ID', 'YOUR_USERNAME', 'UPDATES_CHANNEL')

FX_SAFE_UPLOAD_EXT = {
    '.txt', '.json', '.csv', '.ini', '.cfg', '.conf', '.yaml', '.yml', '.toml', '.md', '.db',
    '.sqlite', '.sqlite3', '.session', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.mp3', '.mp4',
    '.ogg', '.pdf', '.xml', '.html', '.css', '.dat', '.log', '.env',
}
FX_BLOCKED_NAMES = {'requirements.txt', 'package.json', 'package-lock.json', 'pipfile', 'pipfile.lock',
                    'setup.py', 'setup.cfg', 'pyproject.toml', 'sitecustomize.py', 'usercustomize.py'}
FX_TEXT_EXT = {'.py', '.js', '.txt', '.json', '.md', '.csv', '.ini', '.cfg', '.conf', '.yaml', '.yml',
               '.toml', '.env', '.log', '.html', '.css', '.xml', '.sh', '.bat', '.sql', '.ts', '.cjs', '.mjs'}
FX_FM_SKIP_DIRS = {'.deps_cache', 'node_modules', '__pycache__', '.git', '.venv', 'venv'}


# ───────────────────────── env-var injection + secret stripping ─────────────
_fx_orig_get_clean_env = get_clean_env


def get_clean_env():                                         # noqa: F811 (override)
    env = _fx_orig_get_clean_env()
    for k in FX_HOST_SECRETS:                 # never leak the host bot's secrets to user scripts
        env.pop(k, None)
    ctx = getattr(_FX_TL, 'ctx', None)
    if ctx:
        try:
            env.update(fx_env_all(*ctx))
        except Exception as e:
            logger.error(f"env injection failed: {e}")
    return env


def fx_env_key_ok(key):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', key):
        return False, "invalid name (letters, digits, underscore; max 64)"
    up = key.upper()
    if up in FX_ENV_BLOCK_EXACT or key.startswith(FX_ENV_BLOCK_PREFIX) or up.startswith(FX_ENV_BLOCK_PREFIX):
        return False, "reserved name"
    return True, ""


# ───────────────────────── wrappers around the originals ────────────────────
_fx_orig_run_script = run_script
_fx_orig_run_js_script = run_js_script
_fx_orig_is_bot_running = is_bot_running
_fx_orig_kill_process_tree = kill_process_tree
_fx_orig_create_control_buttons = create_control_buttons


def _fx_after_start(owner, pname):
    key = fx_script_key(owner, pname)
    info = bot_scripts.get(key)
    try:
        if info and info['process'].poll() is None:
            FX_STOPPED.discard(key)
            FX_LAST_START[key] = datetime.now()
            fx_history(owner, pname, 'start', f"pid={info['process'].pid}")
    except Exception:
        pass


def run_script(script_path, script_owner_id, user_folder, project_name, *a, **kw):   # noqa: F811
    _FX_TL.ctx = (script_owner_id, project_name)
    try:
        return _fx_orig_run_script(script_path, script_owner_id, user_folder, project_name, *a, **kw)
    finally:
        _FX_TL.ctx = None
        _fx_after_start(script_owner_id, project_name)


def run_js_script(script_path, script_owner_id, user_folder, project_name, *a, **kw):  # noqa: F811
    _FX_TL.ctx = (script_owner_id, project_name)
    try:
        return _fx_orig_run_js_script(script_path, script_owner_id, user_folder, project_name, *a, **kw)
    finally:
        _FX_TL.ctx = None
        _fx_after_start(script_owner_id, project_name)


def kill_process_tree(process_info):                          # noqa: F811
    try:
        k = process_info.get('script_key')
        if k:
            FX_STOPPED.add(k)
    except Exception:
        pass
    return _fx_orig_kill_process_tree(process_info)


def is_bot_running(script_owner_id, project_name):            # noqa: F811
    key = fx_script_key(script_owner_id, project_name)
    info = bot_scripts.get(key)
    if info and info.get('process') is not None:
        try:
            if info['process'].poll() is not None:
                fx_handle_exit(key, info)
        except Exception:
            pass
    return _fx_orig_is_bot_running(script_owner_id, project_name)


def create_control_buttons(script_owner_id, project_name, is_running=True, back_callback='check_files'):  # noqa: F811
    markup = _fx_orig_create_control_buttons(script_owner_id, project_name, is_running, back_callback)
    try:
        back = markup.keyboard.pop()
        markup.keyboard.append([fx_btn("🧰 More Tools", cb=fx_cb('pm', script_owner_id, project_name), hint='primary')])
        markup.keyboard.append(back)
    except Exception as e:
        logger.error(f"control buttons extension failed: {e}")
    return markup


# ───────────────────────── process helpers ──────────────────────────────────
def fx_proc_stats(info, with_cpu=False):
    """Aggregate RSS / threads / (cpu%) over the project's whole process tree."""
    out = {'rss': 0, 'threads': 0, 'cpu': 0.0, 'procs': 0, 'pid': None}
    try:
        proc = info['process']
        out['pid'] = proc.pid
        parent = psutil.Process(proc.pid)
        procs = [parent] + parent.children(recursive=True)
        if with_cpu:
            for p in procs:
                try:
                    p.cpu_percent(interval=None)
                except Exception:
                    pass
            time.sleep(0.35)
        for p in procs:
            try:
                out['rss'] += p.memory_info().rss
                out['threads'] += p.num_threads()
                if with_cpu:
                    out['cpu'] += p.cpu_percent(interval=None)
                out['procs'] += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except Exception:
        pass
    return out


def fx_log_path(owner, pname):
    return os.path.join(get_user_folder(owner, pname), f"{pname}.log")


def fx_log_tail(owner, pname, lines=15, max_bytes=60000):
    path = fx_log_path(owner, pname)
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as f:
            if size > max_bytes:
                f.seek(-max_bytes, os.SEEK_END)
            data = f.read().decode('utf-8', errors='ignore')
        return "\n".join(data.splitlines()[-lines:])
    except Exception:
        return ""


def fx_handle_exit(key, info):
    """Called once per finished process: history entry + crash notification."""
    try:
        proc = info.get('process')
        pid = getattr(proc, 'pid', None)
        mark = (key, pid)
        if mark in FX_EXIT_SEEN:
            return
        FX_EXIT_SEEN.add(mark)
        if len(FX_EXIT_SEEN) > 2000:
            FX_EXIT_SEEN.clear()
        code = getattr(proc, 'returncode', None)
        owner = info.get('script_owner_id')
        pname = info.get('project_name')
        reason = FX_KILL_REASON.pop(key, None)
        if key in FX_STOPPED and not reason:
            fx_history(owner, pname, 'stop', f"code={code}")
            return
        fx_history(owner, pname, 'killed' if reason else 'exit', f"code={code} {reason or ''}".strip())
        if not fx_get_bool('crash_notify', True) or is_user_banned(owner):
            return
        tail = fx_log_tail(owner, pname, fx_get_int('crash_tail_lines', 15))
        if reason:
            head = f"🛑 Project <b>{h(pname)}</b> was stopped: <b>{h(reason)}</b>."
        elif code == 0:
            head = f"ℹ️ Project <b>{h(pname)}</b> finished (exit code 0)."
        else:
            head = f"⚠️ Project <b>{h(pname)}</b> stopped unexpectedly (exit code <code>{code}</code>)."
        if fx_flag_get(owner, pname, 'autorestart') == '1' and not reason:
            head += "\n♻️ Auto-restart is ON — restarting shortly."
        body = f"\n\n<pre>{h(fx_trunc(tail, 2500))}</pre>" if tail else ""
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("🟢 Start", cb=f"start_{owner}_{pname}", hint='success'),
              fx_btn("📜 Logs", cb=f"logs_{owner}_{pname}"))
        bot.send_message(owner, head + body, parse_mode='HTML', reply_markup=m)
    except Exception as e:
        logger.error(f"fx_handle_exit error: {e}", exc_info=True)


def fx_start_project(owner, pname, chat_id=None):
    info = fx_project_info(owner, pname)
    if not info:
        return False, "Project not found."
    _, main_file, ftype = info
    folder = get_user_folder(owner, pname)
    path = os.path.join(folder, main_file)
    if not os.path.exists(path):
        return False, f"Main file {main_file} is missing."
    if is_bot_running(owner, pname):
        return False, "Already running."
    try:
        m = bot.send_message(chat_id or owner, f"▶️ Starting <b>{h(pname)}</b>…", parse_mode='HTML')
    except Exception as e:
        return False, f"Cannot message the owner: {e}"
    key = fx_script_key(owner, pname)
    FX_STARTING[key] = time.time()

    def _go():
        try:
            if ftype == 'py':
                if install_requirements_if_present(folder, owner, m):
                    run_script(path, owner, folder, pname, m, 1, True)
            elif ftype == 'js':
                if install_package_json_if_present(folder, owner, m):
                    run_js_script(path, owner, folder, pname, m, 1, True)
        except Exception as e:
            logger.error(f"fx_start_project thread error: {e}", exc_info=True)

    threading.Thread(target=_go, daemon=True).start()
    return True, "starting"


def fx_stop_project(owner, pname, reason=None):
    key = fx_script_key(owner, pname)
    info = bot_scripts.get(key)
    FX_STOPPED.add(key)
    if reason:
        FX_KILL_REASON[key] = reason
    if info:
        kill_process_tree(info)
        bot_scripts.pop(key, None)
    return bool(info)


def fx_restart_project(owner, pname, chat_id=None):
    fx_stop_project(owner, pname)
    time.sleep(1.5)
    FX_STOPPED.discard(fx_script_key(owner, pname))
    return fx_start_project(owner, pname, chat_id)


# ───────────────────────── watchdog loop ────────────────────────────────────
def fx_watchdog_tick():
    now = datetime.now()
    mem_limit = fx_get_int('limit_mem_mb', 0) * 1024 * 1024
    # 1) detect exits + enforce memory limit
    for key, info in list(bot_scripts.items()):
        try:
            if info['process'].poll() is not None:
                fx_handle_exit(key, info)
                _fx_orig_is_bot_running(info['script_owner_id'], info['project_name'])
                continue
            owner = info['script_owner_id']
            if mem_limit and owner not in admin_ids:
                st = fx_proc_stats(info)
                if st['rss'] > mem_limit:
                    pname = info['project_name']
                    logger.warning(f"Memory limit hit by {key}: {fx_fmt_bytes(st['rss'])}")
                    fx_stop_project(owner, pname, reason=f"memory limit {fx_get_int('limit_mem_mb')} MB exceeded")
        except Exception as e:
            logger.error(f"watchdog scan error for {key}: {e}")

    # 2) scheduled restarts
    rows =fx_exec("SELECT user_id, project, value FROM fx_flags WHERE key='restart_every_h'", fetch='all') or []
    for uid, pname, val in rows:
        try:
            hours = int(val)
        except ValueError:
            continue
        key = fx_script_key(uid, pname)
        info = bot_scripts.get(key)
        if hours > 0 and info and fx_project_info(uid, pname):
            started = FX_LAST_START.get(key) or info.get('start_time') or now
            if (now - started).total_seconds() >= hours * 3600:
                logger.info(f"Scheduled restart of {key} (every {hours}h)")
                fx_history(uid, pname, 'sched-restart', f"every {hours}h")
                threading.Thread(target=fx_restart_project, args=(uid, pname), daemon=True).start()

    # 3) auto-restart
    cap = fx_get_int('autoreset_max_per_hour', 6)
    for uid, pname in fx_flag_all_with('autorestart', '1'):
        key = fx_script_key(uid, pname)
        if is_user_banned(uid) or not fx_project_info(uid, pname) or key in FX_STOPPED:
            continue
        if time.time() - FX_STARTING.get(key, 0) < 45 or _fx_orig_is_bot_running(uid, pname):
            continue
        FX_RESTART_LOG[key] = [t for t in FX_RESTART_LOG[key] if time.time() - t < 3600]
        if len(FX_RESTART_LOG[key]) >= cap:
            if key not in FX_PAUSED_NOTIFIED:
                FX_PAUSED_NOTIFIED.add(key)
                FX_STOPPED.add(key)
                fx_history(uid, pname, 'autorestart-paused', f">{cap}/h")
                try:
                    bot.send_message(uid, f"⏸️ <b>{h(pname)}</b> keeps crashing ({cap} restarts in 1h). "
                                          "Auto-restart paused — fix the problem and press Start.", parse_mode='HTML')
                except Exception:
                    pass
            continue
        FX_RESTART_LOG[key].append(time.time())
        ok, msg = fx_start_project(uid, pname)
        fx_history(uid, pname, 'autorestart', msg)


# ───────────────────────── tools panel ──────────────────────────────────────
def fx_tools_text(owner, pname):
    info = fx_project_info(owner, pname)
    key = fx_script_key(owner, pname)
    running = _fx_orig_is_bot_running(owner, pname)
    _, main_file, ftype = info
    folder = get_user_folder(owner, pname)
    lines = [f"🧰 <b>Project Tools — {h(pname)}</b>", "──────────────────────",
             f"📊 Status: {'🟢 Running' if running else '🔴 Stopped'}"]
    sinfo = bot_scripts.get(key)
    if running and sinfo:
        started = FX_LAST_START.get(key) or sinfo.get('start_time')
        lines.append(f"🆔 PID: <code>{sinfo['process'].pid}</code> · ⏱ Uptime: {fx_fmt_dur((datetime.now() - started).total_seconds())}")
    lines.append(f"📄 Main: <code>{h(main_file)}</code> ({ftype})")
    lines.append(f"💾 Disk: {fx_fmt_bytes(fx_dir_size(folder))} · 📜 Log: "
                 f"{fx_fmt_bytes(os.path.getsize(fx_log_path(owner, pname))) if os.path.exists(fx_log_path(owner, pname)) else '—'}")
    ar = fx_flag_get(owner, pname, 'autorestart') == '1'
    every = fx_flag_get(owner, pname, 'restart_every_h', '0')
    lines.append(f"♻️ Auto-restart: <b>{'ON' if ar else 'OFF'}</b> · ⏰ Scheduled restart: "
                 f"<b>{'every ' + every + 'h' if every not in ('0', '', None) else 'off'}</b>")
    lines.append(f"🔐 Env vars: <b>{len(fx_env_all(owner, pname))}</b>")
    hist = fx_exec("SELECT ts, event, detail FROM fx_run_history WHERE user_id=? AND project=? "
                   "ORDER BY id DESC LIMIT 3", (owner, pname), fetch='all') or []
    if hist:
        lines.append("\n🕘 <b>Recent events</b>")
        for ts, ev, det in hist:
            lines.append(f"  • {h(ts[5:16])} — {h(ev)} {h(det)}")
    return "\n".join(lines)


def fx_tools_markup(actor, owner, pname):
    ar = fx_flag_get(owner, pname, 'autorestart') == '1'
    back = f"file_{owner}_{pname}" if actor == owner else f"umfile_{owner}_{pname}"
    m = types.InlineKeyboardMarkup(row_width=2)
    m.row(fx_btn("📈 Resources", cb=fx_cb('pr', owner, pname)), fx_btn("📜 Full Log ⬇️", cb=fx_cb('pl', owner, pname)))
    m.row(fx_btn("🔎 Search Logs", cb=fx_cb('ps', owner, pname)), fx_btn("🧹 Clear Log", cb=fx_cb('pc', owner, pname)))
    m.row(fx_btn("⌨️ Send Input", cb=fx_cb('pi', owner, pname)), fx_btn("📁 File Manager", cb=fx_cb('ff', owner, pname, 0)))
    m.row(fx_btn("🔐 Env Vars", cb=fx_cb('pe', owner, pname)),
          fx_btn(f"♻️ Auto-Restart: {'ON' if ar else 'OFF'}", cb=fx_cb('pa', owner, pname),
                 hint='success' if ar else None))
    m.row(fx_btn("⏰ Schedule", cb=fx_cb('pk', owner, pname)), fx_btn("💾 Backup ZIP", cb=fx_cb('pb', owner, pname)))
    m.row(fx_btn("🧬 Clone", cb=fx_cb('pn', owner, pname)), fx_btn("✏️ Rename", cb=fx_cb('pv', owner, pname)))
    m.row(fx_btn("🕘 History", cb=fx_cb('ph', owner, pname)), fx_btn("🔄 Refresh", cb=fx_cb('pm', owner, pname)))
    m.row(fx_btn("🔙 Back to Project", cb=back))
    return m


def fx_show_tools(call, owner, pname):
    fx_edit(call, fx_tools_text(owner, pname), fx_tools_markup(call.from_user.id, owner, pname))


def _fx_proj_ctx(call, parts):
    owner = fx_arg_int(parts, 0, -1)
    pname = parts[1] if len(parts) > 1 else ''
    if not fx_can_manage(call.from_user.id, owner):
        fx_answer(call, "⚠️ Permission denied.", True)
        return None
    info = fx_project_info(owner, pname)
    if not info:
        fx_answer(call, "⚠️ Project not found.", True)
        return None
    return owner, pname, info


def fx_resources_text(owner, pname):
    key = fx_script_key(owner, pname)
    info = bot_scripts.get(key)
    folder = get_user_folder(owner, pname)
    lines = [f"📈 <b>Resources — {h(pname)}</b>", "──────────────────────"]
    if info and _fx_orig_is_bot_running(owner, pname):
        st = fx_proc_stats(info, with_cpu=True)
        started = FX_LAST_START.get(key) or info.get('start_time')
        lines += [f"🟢 Running — PID <code>{st['pid']}</code>",
                  f"🧠 Memory: <b>{fx_fmt_bytes(st['rss'])}</b>",
                  f"⚙️ CPU: <b>{st['cpu']:.1f}%</b> (all cores summed)",
                  f"🧵 Threads: {st['threads']} · Processes: {st['procs']}",
                  f"⏱ Uptime: {fx_fmt_dur((datetime.now() - started).total_seconds())}"]
        limit = fx_get_int('limit_mem_mb', 0)
        if limit and owner not in admin_ids:
            lines.append(f"🚧 Memory limit: {limit} MB ({st['rss'] / 1048576 / limit * 100:.0f}% used)")
    else:
        lines.append("🔴 Not running.")
    lines.append(f"💾 Project size: {fx_fmt_bytes(fx_dir_size(folder))}")
    try:
        du = shutil.disk_usage(folder)
        lines.append(f"🗄 Server disk free: {fx_fmt_bytes(du.free)} of {fx_fmt_bytes(du.total)}")
    except Exception:
        pass
    return "\n".join(lines)


def fx_do_search_logs(message, owner, pname):
    term = (message.text or '').strip()
    if not term:
        bot.reply_to(message, "⚠️ Empty search. Cancelled.")
        return
    path = fx_log_path(owner, pname)
    if not os.path.exists(path):
        bot.reply_to(message, "ℹ️ No log file yet.")
        return
    hits = []
    needle = term.lower()
    with open(path, 'r', encoding='utf-8', errors='ignore') as f:
        for n, line in enumerate(f, 1):
            if needle in line.lower():
                hits.append(f"{n}: {line.rstrip()[:220]}")
    if not hits:
        bot.reply_to(message, f"🔎 No lines containing “{h(term)}”.", parse_mode='HTML')
        return
    shown = "\n".join(hits[-35:])
    bot.reply_to(message, f"🔎 <b>{len(hits)}</b> match(es) for “{h(term)}” (showing last {min(35, len(hits))}):\n\n"
                          f"<pre>{h(fx_trunc(shown, 3400))}</pre>", parse_mode='HTML')


def fx_do_send_input(message, owner, pname):
    text = message.text or ''
    info = bot_scripts.get(fx_script_key(owner, pname))
    if not info or not _fx_orig_is_bot_running(owner, pname):
        bot.reply_to(message, "⚠️ Project is not running.")
        return
    try:
        info['process'].stdin.write(text + "\n")
        info['process'].stdin.flush()
        bot.reply_to(message, f"⌨️ Sent {len(text)} chars to <b>{h(pname)}</b>'s stdin.", parse_mode='HTML')
    except Exception as e:
        bot.reply_to(message, f"❌ Could not write to stdin: {h(e)}", parse_mode='HTML')


# ───────────────────────── env vars ─────────────────────────────────────────
def fx_env_panel(call, owner, pname):
    env = fx_env_all(owner, pname)
    lines = [f"🔐 <b>Environment variables — {h(pname)}</b>", "──────────────────────"]
    if env:
        for k, v in env.items():
            masked = (v[:2] + '•' * min(8, max(1, len(v) - 2))) if len(v) > 4 else '••••'
            lines.append(f"<code>{h(k)}</code> = <code>{h(masked)}</code> ({len(v)} chars)")
    else:
        lines.append("<i>No variables set.</i>")
    lines.append("\nThey are injected when the project starts — restart to apply changes. "
                 "Read them in code with <code>os.environ['NAME']</code> / <code>process.env.NAME</code>.")
    m = types.InlineKeyboardMarkup(row_width=2)
    m.row(fx_btn("➕ Add / Update", cb=fx_cb('pea', owner, pname)), fx_btn("➖ Remove", cb=fx_cb('per', owner, pname)))
    m.row(fx_btn("🗑 Clear All", cb=fx_cb('pec', owner, pname), hint='danger'))
    m.row(fx_btn("🔙 Tools", cb=fx_cb('pm', owner, pname)))
    fx_edit(call, "\n".join(lines), m)


def fx_env_do_add(message, owner, pname):
    text = message.text or ''
    try:
        bot.delete_message(message.chat.id, message.message_id)   # remove secrets from the chat
    except Exception:
        pass
    existing = fx_env_all(owner, pname)
    max_vars = fx_get_int('max_env_vars', 25)
    added, errors = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.lower().startswith('export '):
            line = line[7:].strip()
        if '=' not in line:
            errors.append(f"{line[:20]}… (no '=')")
            continue
        k, v = line.split('=', 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
            v = v[1:-1]
        ok, why = fx_env_key_ok(k)
        if not ok:
            errors.append(f"{k[:30]}: {why}")
            continue
        if len(v) > 2000 or '\x00' in v:
            errors.append(f"{k}: value too long / invalid")
            continue
        if k not in existing and len(existing) + len([a for a in added if a not in existing]) >= max_vars:
            errors.append(f"{k}: limit of {max_vars} variables reached")
            continue
        fx_exec("INSERT OR REPLACE INTO fx_env (user_id, project, key, value) VALUES (?,?,?,?)",
                (owner, pname, k, v))
        added.append(k)
    msg = f"✅ Saved {len(added)} variable(s): " + ", ".join(f"<code>{h(k)}</code>" for k in added) if added else "ℹ️ Nothing saved."
    if errors:
        msg += "\n⚠️ Skipped:\n" + "\n".join("• " + h(e) for e in errors[:10])
    if added:
        msg += "\n\n🔄 Restart the project to apply. (Your message with the values was deleted.)"
        fx_log(message.from_user.id, 'env_set', f"{owner}/{pname}", ",".join(added))
    bot.send_message(message.chat.id, msg, parse_mode='HTML')


def fx_env_do_remove(message, owner, pname):
    keys = re.split(r'[\s,]+', (message.text or '').strip())
    n = 0
    for k in keys:
        if k:
            fx_exec("DELETE FROM fx_env WHERE user_id=? AND project=? AND key=?", (owner, pname, k))
            n += 1
    bot.reply_to(message, f"🗑 Removed {n} key(s) (if they existed). Restart to apply.")


# ───────────────────────── file manager ─────────────────────────────────────
def fx_fm_list(owner, pname):
    base = get_user_folder(owner, pname)
    out = []
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in FX_FM_SKIP_DIRS)
        for f in sorted(files):
            full = os.path.join(root, f)
            rel = os.path.relpath(full, base)
            try:
                out.append((rel, os.path.getsize(full)))
            except OSError:
                pass
        if len(out) > 500:
            break
    out.sort(key=lambda t: t[0].lower())
    return out


def fx_fm_page(call, owner, pname, page):
    files = fx_fm_list(owner, pname)
    FX_FM_CACHE[(call.from_user.id, owner, pname)] = [r for r, _ in files]
    chunk, page, total = fx_pages(files, page, 8)
    m = types.InlineKeyboardMarkup(row_width=1)
    start = page * 8
    for i, (rel, size) in enumerate(chunk):
        m.add(fx_btn(f"📄 {rel[-34:]}  ({fx_fmt_bytes(size)})", cb=fx_cb('fo', owner, pname, start + i)))
    m.row(fx_btn("⬆️ Upload File", cb=fx_cb('fu', owner, pname)), fx_btn("🔄 Refresh", cb=fx_cb('ff', owner, pname, page)))
    if total > 1:
        m.row(*_fx_fm_nav(owner, pname, page, total))
    m.row(fx_btn("🔙 Tools", cb=fx_cb('pm', owner, pname)))
    fx_edit(call, f"📁 <b>Files — {h(pname)}</b>\n{len(files)} file(s) · {fx_fmt_bytes(sum(s for _, s in files))}\n"
                  "<i>Tap a file to view / download / delete.</i>", m)


def _fx_fm_nav(owner, pname, page, total):
    row = []
    if page > 0:
        row.append(types.InlineKeyboardButton("⬅️", callback_data=fx_cb('ff', owner, pname, page - 1)))
    row.append(types.InlineKeyboardButton(f"{page + 1}/{total}", callback_data='noop'))
    if page < total - 1:
        row.append(types.InlineKeyboardButton("➡️", callback_data=fx_cb('ff', owner, pname, page + 1)))
    return row


def fx_fm_rel(call, owner, pname, idx):
    cache = FX_FM_CACHE.get((call.from_user.id, owner, pname))
    if not cache:
        cache = [r for r, _ in fx_fm_list(owner, pname)]
        FX_FM_CACHE[(call.from_user.id, owner, pname)] = cache
    if 0 <= idx < len(cache):
        return cache[idx]
    return None


def fx_fm_open(call, owner, pname, idx):
    rel = fx_fm_rel(call, owner, pname, idx)
    base = get_user_folder(owner, pname)
    path = fx_safe_join(base, rel) if rel else None
    if not path or not os.path.isfile(path):
        fx_answer(call, "File no longer exists. Refresh the list.", True)
        return
    st = os.stat(path)
    ext = os.path.splitext(rel)[1].lower()
    main = fx_project_info(owner, pname)[1]
    m = types.InlineKeyboardMarkup(row_width=2)
    row1 = [fx_btn("⬇️ Download", cb=fx_cb('fd', owner, pname, idx))]
    if ext in FX_TEXT_EXT or ext == '':
        row1.insert(0, fx_btn("👁 View", cb=fx_cb('fv', owner, pname, idx)))
    m.row(*row1)
    row2 = []
    if ext in ('.py', '.js') and rel != main:
        row2.append(fx_btn("🏠 Set as Main", cb=fx_cb('fm', owner, pname, idx)))
    row2.append(fx_btn("♻️ Replace", cb=fx_cb('fr', owner, pname, idx)))
    m.row(*row2)
    m.row(fx_btn("🗑 Delete", cb=fx_cb('fk', owner, pname, idx), hint='danger'))
    m.row(fx_btn("🔙 Files", cb=fx_cb('ff', owner, pname, idx // 8)))
    fx_edit(call, f"📄 <b>{h(rel)}</b>\nSize: {fx_fmt_bytes(st.st_size)}\n"
                  f"Modified: {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}\n"
                  f"{'⭐ This is the main file.' if rel == main else ''}", m)


def fx_fm_view(call, owner, pname, idx):
    rel = fx_fm_rel(call, owner, pname, idx)
    path = fx_safe_join(get_user_folder(owner, pname), rel) if rel else None
    if not path or not os.path.isfile(path):
        fx_answer(call, "File not found.", True)
        return
    with open(path, 'rb') as f:
        raw = f.read(20000)
    if b'\x00' in raw[:2048]:
        fx_answer(call, "Binary file — use Download.", True)
        return
    text = raw.decode('utf-8', errors='ignore')
    shown = fx_trunc(text, 3300)
    bot.send_message(call.message.chat.id, f"👁 <b>{h(rel)}</b>\n<pre>{h(shown)}</pre>", parse_mode='HTML')


def fx_fm_do_upload(message, owner, pname, replace_rel=None):
    actor = message.from_user.id
    doc = message.document
    if not doc:
        bot.reply_to(message, "⚠️ Please send a file (as a document). Cancelled.")
        return
    if doc.file_size and doc.file_size > fx_get_int('max_upload_mb', 10) * 1024 * 1024:
        bot.reply_to(message, f"⚠️ Max {fx_get_int('max_upload_mb', 10)} MB.")
        return
    base = get_user_folder(owner, pname)
    name = replace_rel if replace_rel else fx_clean_filename(doc.file_name)
    if not name:
        bot.reply_to(message, "⚠️ Invalid file name.")
        return
    lower = os.path.basename(name).lower()
    ext = os.path.splitext(lower)[1]
    if lower == '.env':
        ext = '.env'
    if actor not in admin_ids:
        if lower in FX_BLOCKED_NAMES or ext not in FX_SAFE_UPLOAD_EXT:
            bot.reply_to(message,
                         "🚫 This file type can't be added here. Code files and dependency lists must go "
                         "through the normal <b>Upload</b> flow so an admin can review them.\n"
                         f"Allowed: {', '.join(sorted(FX_SAFE_UPLOAD_EXT))}", parse_mode='HTML')
            return
    target = fx_safe_join(base, name)
    if not target:
        bot.reply_to(message, "⚠️ Invalid path.")
        return
    if replace_rel and not os.path.isfile(target):
        bot.reply_to(message, "⚠️ The file to replace no longer exists.")
        return
    os.makedirs(os.path.dirname(target), exist_ok=True)
    data = bot.download_file(bot.get_file(doc.file_id).file_path)
    with open(target, 'wb') as f:
        f.write(data)
    fx_log(actor, 'file_upload' if not replace_rel else 'file_replace', f"{owner}/{pname}", name)
    if actor not in admin_ids:
        try:
            bot.send_message(OWNER_ID, f"📎 User <code>{actor}</code> added <code>{h(name)}</code> "
                                       f"({fx_fmt_bytes(len(data))}) to project <b>{h(pname)}</b>.", parse_mode='HTML')
        except Exception:
            pass
    bot.reply_to(message, f"✅ Saved <code>{h(name)}</code> ({fx_fmt_bytes(len(data))}). Restart the project to use it.",
                 parse_mode='HTML')


# ───────────────────────── backup / clone / rename ──────────────────────────
def fx_make_backup(owner, pname):
    base = get_user_folder(owner, pname)
    buf = _fx_io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in FX_FM_SKIP_DIRS]
            for f in files:
                full = os.path.join(root, f)
                try:
                    z.write(full, os.path.relpath(full, base))
                except OSError:
                    pass
    buf.seek(0)
    buf.name = f"{pname}_{datetime.now():%Y%m%d_%H%M}.zip"
    return buf


def _fx_valid_project_name(raw):
    name = re.sub(r'[^\w\-]', '_', (raw or '').strip())[:40]
    return name


def fx_do_clone(message, owner, pname):
    actor = message.from_user.id
    new = _fx_valid_project_name(message.text)
    if not new:
        bot.reply_to(message, "⚠️ Invalid name. Cancelled.")
        return
    if any(pn == new for pn, _, _ in user_files.get(owner, [])):
        bot.reply_to(message, "⚠️ You already have a project with that name.")
        return
    if get_user_file_count(owner) >= get_user_file_limit(owner):
        bot.reply_to(message, "⚠️ Project limit reached.")
        return
    info = fx_project_info(owner, pname)
    if not info:
        bot.reply_to(message, "⚠️ Source project vanished.")
        return
    src = get_user_folder(owner, pname)
    dst = os.path.join(UPLOAD_BOTS_DIR, str(owner), new)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('.deps_cache', '__pycache__', '*.log', 'node_modules'),
                    dirs_exist_ok=True)
    save_user_file(owner, new, info[1], info[2])
    for k, v in fx_env_all(owner, pname).items():
        fx_exec("INSERT OR REPLACE INTO fx_env (user_id, project, key, value) VALUES (?,?,?,?)", (owner, new, k, v))
    fx_log(actor, 'project_clone', f"{owner}/{pname}", new)
    bot.reply_to(message, f"🧬 Cloned to <b>{h(new)}</b>. Dependencies reinstall on first start.", parse_mode='HTML')


def fx_do_rename(message, owner, pname):
    actor = message.from_user.id
    new = _fx_valid_project_name(message.text)
    if not new:
        bot.reply_to(message, "⚠️ Invalid name. Cancelled.")
        return
    if new == pname:
        bot.reply_to(message, "ℹ️ Same name.")
        return
    if any(pn == new for pn, _, _ in user_files.get(owner, [])):
        bot.reply_to(message, "⚠️ You already have a project with that name.")
        return
    info = fx_project_info(owner, pname)
    if not info:
        bot.reply_to(message, "⚠️ Project vanished.")
        return
    fx_stop_project(owner, pname)
    time.sleep(1.0)
    old_dir = os.path.join(UPLOAD_BOTS_DIR, str(owner), pname)
    new_dir = os.path.join(UPLOAD_BOTS_DIR, str(owner), new)
    if os.path.exists(new_dir):
        bot.reply_to(message, "⚠️ A folder with that name already exists on disk.")
        return
    os.rename(old_dir, new_dir)
    old_log = os.path.join(new_dir, f"{pname}.log")
    if os.path.exists(old_log):
        try:
            os.rename(old_log, os.path.join(new_dir, f"{new}.log"))
        except OSError:
            pass
    remove_user_file_db(owner, pname)
    save_user_file(owner, new, info[1], info[2])
    for tbl in ('fx_env', 'fx_flags', 'fx_run_history'):
        fx_exec(f"UPDATE {tbl} SET project=? WHERE user_id=? AND project=?", (new, owner, pname))
    FX_STOPPED.discard(fx_script_key(owner, pname))
    fx_log(actor, 'project_rename', f"{owner}/{pname}", new)
    bot.reply_to(message, f"✏️ Renamed <b>{h(pname)}</b> → <b>{h(new)}</b>. Start it again from Check Files.",
                 parse_mode='HTML')


# ───────────────────────── callback dispatchers ─────────────────────────────
@fx_callback_handler('fx:p')
def fx_cb_project(call):
    if not fx_guard_call(call):
        return
    action, p = fx_parse(call.data)
    ctx = _fx_proj_ctx(call, p)
    if not ctx:
        return
    owner, pname, info = ctx
    actor = call.from_user.id
    chat_id = call.message.chat.id
    fx_answer(call)

    if action == 'pm':
        fx_show_tools(call, owner, pname)
    elif action == 'pr':
        txt = fx_resources_text(owner, pname)
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("🔄 Refresh", cb=fx_cb('pr', owner, pname)), fx_btn("🔙 Tools", cb=fx_cb('pm', owner, pname)))
        fx_edit(call, txt, m)
    elif action == 'pl':
        path = fx_log_path(owner, pname)
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            fx_answer(call, "No log yet.", True)
            return
        size = os.path.getsize(path)
        with open(path, 'rb') as f:
            if size > 5 * 1024 * 1024:
                f.seek(-5 * 1024 * 1024, os.SEEK_END)
            data = f.read()
        buf = _fx_io.BytesIO(data)
        buf.name = f"{pname}{'_last5MB' if size > 5 * 1024 * 1024 else ''}.log"
        bot.send_document(chat_id, buf, caption=f"📜 Log of {pname} ({fx_fmt_bytes(size)})")
    elif action == 'ps':
        fx_prompt(chat_id, "🔎 Send the word / text to search for in the log (case-insensitive).",
                  fx_do_search_logs, owner, pname)
    elif action == 'pc':
        if _fx_orig_is_bot_running(owner, pname):
            fx_answer(call, "Stop the project first (the running process holds the log file).", True)
            return
        try:
            open(fx_log_path(owner, pname), 'w').close()
            fx_answer(call, "🧹 Log cleared.", True)
        except Exception as e:
            fx_answer(call, f"Error: {e}", True)
    elif action == 'pi':
        if not _fx_orig_is_bot_running(owner, pname):
            fx_answer(call, "Project is not running.", True)
            return
        fx_prompt(chat_id, "⌨️ Send the text to type into the program's <b>stdin</b> (a newline is added).",
                  fx_do_send_input, owner, pname)
    elif action == 'pa':
        new = '0' if fx_flag_get(owner, pname, 'autorestart') == '1' else '1'
        fx_flag_set(owner, pname, 'autorestart', new)
        key = fx_script_key(owner, pname)
        FX_PAUSED_NOTIFIED.discard(key)
        if new == '1' and _fx_orig_is_bot_running(owner, pname):
            FX_STOPPED.discard(key)
        fx_log(actor, 'autorestart', f"{owner}/{pname}", new)
        fx_show_tools(call, owner, pname)
    elif action == 'pk':
        cur = fx_flag_get(owner, pname, 'restart_every_h', '0')
        m = types.InlineKeyboardMarkup(row_width=3)
        opts = [('Off', '0'), ('6h', '6'), ('12h', '12'), ('24h', '24'), ('48h', '48'), ('72h', '72')]
        m.row(*[fx_btn(("✅ " if cur == v else "") + lbl, cb=fx_cb('pks', owner, pname, v)) for lbl, v in opts[:3]])
        m.row(*[fx_btn(("✅ " if cur == v else "") + lbl, cb=fx_cb('pks', owner, pname, v)) for lbl, v in opts[3:]])
        m.row(fx_btn("🔙 Tools", cb=fx_cb('pm', owner, pname)))
        fx_edit(call, f"⏰ <b>Scheduled restart — {h(pname)}</b>\nRestart the project automatically every N hours "
                      "(useful for scripts that leak memory).", m)
    elif action == 'pks':
        val = p[2] if len(p) > 2 else '0'
        if val.isdigit():
            fx_flag_set(owner, pname, 'restart_every_h', val)
            fx_log(actor, 'sched_restart', f"{owner}/{pname}", val)
        fx_show_tools(call, owner, pname)
    elif action == 'pb':
        fx_answer(call, "📦 Creating backup…")
        buf = fx_make_backup(owner, pname)
        if buf.getbuffer().nbytes > 49 * 1024 * 1024:
            bot.send_message(chat_id, "⚠️ Backup is larger than Telegram's 50 MB bot limit.")
            return
        bot.send_document(chat_id, buf, caption=f"💾 Backup of <b>{h(pname)}</b> ({fx_fmt_bytes(buf.getbuffer().nbytes)})",
                          parse_mode='HTML')
        fx_log(actor, 'backup', f"{owner}/{pname}")
    elif action == 'pn':
        fx_prompt(chat_id, f"🧬 Send a name for the clone of <b>{h(pname)}</b>.", fx_do_clone, owner, pname)
    elif action == 'pv':
        fx_prompt(chat_id, f"✏️ Send the new name for <b>{h(pname)}</b> (letters, digits, - and _). "
                           "The project will be stopped.", fx_do_rename, owner, pname)
    elif action == 'ph':
        rows = fx_exec("SELECT ts, event, detail FROM fx_run_history WHERE user_id=? AND project=? "
                       "ORDER BY id DESC LIMIT 20", (owner, pname), fetch='all') or []
        body = "\n".join(f"{ts[5:16]}  {ev:<14} {det}" for ts, ev, det in rows) or "No events yet."
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("🔙 Tools", cb=fx_cb('pm', owner, pname)))
        fx_edit(call, f"🕘 <b>History — {h(pname)}</b>\n<pre>{h(body)}</pre>", m)
    elif action == 'pe':
        fx_env_panel(call, owner, pname)
    elif action == 'pea':
        fx_prompt(chat_id, "🔐 Send variables, one per line:\n<code>KEY=value\nOTHER=value2</code>\n"
                           "Your message will be deleted right after saving.", fx_env_do_add, owner, pname)
    elif action == 'per':
        fx_prompt(chat_id, "➖ Send the variable name(s) to remove (space or comma separated).",
                  fx_env_do_remove, owner, pname)
    elif action == 'pec':
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("⚠️ Yes, delete all", cb=fx_cb('pec2', owner, pname), hint='danger'),
              fx_btn("❌ No", cb=fx_cb('pe', owner, pname)))
        fx_edit(call, "Delete <b>all</b> environment variables of this project?", m)
    elif action == 'pec2':
        fx_exec("DELETE FROM fx_env WHERE user_id=? AND project=?", (owner, pname))
        fx_log(actor, 'env_clear', f"{owner}/{pname}")
        fx_env_panel(call, owner, pname)


@fx_callback_handler('fx:f')
def fx_cb_filemgr(call):
    if not fx_guard_call(call):
        return
    action, p = fx_parse(call.data)
    ctx = _fx_proj_ctx(call, p)
    if not ctx:
        return
    owner, pname, info = ctx
    actor = call.from_user.id
    chat_id = call.message.chat.id
    idx = fx_arg_int(p, 2, 0)
    fx_answer(call)

    if action == 'ff':
        fx_fm_page(call, owner, pname, idx)
    elif action == 'fo':
        fx_fm_open(call, owner, pname, idx)
    elif action == 'fv':
        fx_fm_view(call, owner, pname, idx)
    elif action == 'fd':
        rel = fx_fm_rel(call, owner, pname, idx)
        path = fx_safe_join(get_user_folder(owner, pname), rel) if rel else None
        if not path or not os.path.isfile(path):
            fx_answer(call, "File not found.", True)
            return
        if os.path.getsize(path) > 49 * 1024 * 1024:
            fx_answer(call, "File is larger than 50 MB.", True)
            return
        with open(path, 'rb') as f:
            bot.send_document(chat_id, f, caption=f"📄 {rel}")
    elif action == 'fm':
        rel = fx_fm_rel(call, owner, pname, idx)
        if not rel or os.path.splitext(rel)[1].lower() not in ('.py', '.js'):
            fx_answer(call, "Only .py / .js files can be main.", True)
            return
        if update_main_file_db(owner, pname, rel):
            fx_log(actor, 'set_main', f"{owner}/{pname}", rel)
            fx_answer(call, f"✅ Main file → {rel}. Restart to apply.", True)
            fx_fm_open(call, owner, pname, idx)
    elif action == 'fr':
        rel = fx_fm_rel(call, owner, pname, idx)
        if rel:
            fx_prompt(chat_id, f"♻️ Send the new content of <code>{h(rel)}</code> as a <b>file</b>.",
                      fx_fm_do_upload, owner, pname, rel)
    elif action == 'fu':
        fx_prompt(chat_id, "⬆️ Send the file to add to the project (as a document).\n"
                           + ("" if actor in admin_ids else "Only data/config files are allowed; code goes through <b>Upload</b>."),
                  fx_fm_do_upload, owner, pname)
    elif action == 'fk':
        rel = fx_fm_rel(call, owner, pname, idx)
        if not rel:
            return
        if rel == info[1]:
            fx_answer(call, "You can't delete the main file.", True)
            return
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("⚠️ Delete", cb=fx_cb('fk2', owner, pname, idx), hint='danger'),
              fx_btn("❌ Cancel", cb=fx_cb('fo', owner, pname, idx)))
        fx_edit(call, f"Delete <code>{h(rel)}</code>?", m)
    elif action == 'fk2':
        rel = fx_fm_rel(call, owner, pname, idx)
        path = fx_safe_join(get_user_folder(owner, pname), rel) if rel else None
        if path and os.path.isfile(path) and rel != info[1]:
            os.remove(path)
            fx_log(actor, 'file_delete', f"{owner}/{pname}", rel)
            FX_FM_CACHE.pop((actor, owner, pname), None)
        fx_fm_page(call, owner, pname, 0)


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v2.0 — PART 4 : ADMIN TOOLKIT                            ║
# ║  Anti-flood, profile tracking, audit trail, system dashboard, user       ║
# ║  directory + control panel, targeted broadcast, bot settings, custom     ║
# ║  security rules, DB auto-backup, daily report, expiry reminders, CSV.    ║
# ╚══════════════════════════════════════════════════════════════════════════╝

FX_FLOOD = _fx_collections.defaultdict(lambda: _fx_collections.deque(maxlen=200))
FX_MUTED = {}
FX_FLOOD_WARNED = set()
FX_TRACKED_AT = {}
FX_BC_PENDING = {}


# ───────────────────────── update interceptor (tracking + anti-flood) ───────
def fx_flood_check(user_id):
    """True = drop this update (user is muted / just exceeded the limit)."""
    if user_id in admin_ids or not fx_get_bool('antiflood_on', True):
        return False
    if user_id in globals().get('FX_CREATE', ()):      # pasting long code = many messages, never mute
        return False
    now = time.time()
    until = FX_MUTED.get(user_id, 0)
    if until > now:
        return True
    if until:
        FX_MUTED.pop(user_id, None)
        FX_FLOOD_WARNED.discard(user_id)
    dq = FX_FLOOD[user_id]
    dq.append(now)
    window = fx_get_int('antiflood_window', 10)
    limit = fx_get_int('antiflood_limit', 15)
    recent = sum(1 for t in dq if now - t <= window)
    if recent > limit:
        mute = fx_get_int('antiflood_mute', 60)
        FX_MUTED[user_id] = now + mute
        if user_id not in FX_FLOOD_WARNED:
            FX_FLOOD_WARNED.add(user_id)
            fx_log(0, 'antiflood_mute', user_id, f"{recent} updates/{window}s → {mute}s")
            threading.Thread(target=_fx_flood_notice, args=(user_id, mute), daemon=True).start()
        return True
    return False


def _fx_flood_notice(user_id, mute):
    try:
        bot.send_message(user_id, f"🐢 <b>Slow down!</b> You're sending too many requests. "
                                  f"You're muted for {mute}s.", parse_mode='HTML')
    except Exception:
        pass


_fx_orig_process_new_updates = bot.process_new_updates


def fx_process_new_updates(updates):
    keep = []
    for u in updates:
        try:
            src = getattr(u, 'message', None) or getattr(u, 'callback_query', None) \
                or getattr(u, 'edited_message', None)
            user = getattr(src, 'from_user', None) if src else None
            if user and not getattr(user, 'is_bot', False):
                if fx_flood_check(user.id):
                    cq = getattr(u, 'callback_query', None)
                    if cq:
                        threading.Thread(target=fx_answer, args=(cq, "⏳ Slow down…"), daemon=True).start()
                    continue
                if time.time() - FX_TRACKED_AT.get(user.id, 0) > 30:
                    FX_TRACKED_AT[user.id] = time.time()
                    threading.Thread(target=fx_track_user, args=(user,), daemon=True).start()
        except Exception as e:
            logger.error(f"update interceptor error: {e}")
        keep.append(u)
    if keep:
        return _fx_orig_process_new_updates(keep)


bot.process_new_updates = fx_process_new_updates


# ───────────────────────── audit wrappers around original admin actions ─────
def _fx_wrap_db_audit(fn_name, action, actor_idx=None):
    orig = globals().get(fn_name)
    if orig is None:
        return

    def wrapper(*a, **kw):
        result = orig(*a, **kw)
        try:
            actor = a[actor_idx] if actor_idx is not None and len(a) > actor_idx else 0
            target = a[0] if a else ''
            detail = ", ".join(str(x) for x in a[1:])[:200]
            fx_log(actor, action, target, detail)
        except Exception:
            pass
        return result
    wrapper.__name__ = fn_name
    globals()[fn_name] = wrapper


for _n, _a, _i in (('ban_user_db', 'ban', 2), ('unban_user_db', 'unban', None),
                   ('add_admin_db', 'admin_add', None), ('remove_admin_db', 'admin_remove', None),
                   ('save_subscription', 'sub_set', None), ('remove_subscription_db', 'sub_remove', None),
                   ('set_user_limit_db', 'limit_set', 2), ('remove_user_limit_db', 'limit_remove', None)):
    _fx_wrap_db_audit(_n, _a, _i)


def _fx_wrap_call_audit(fn_name, action):
    orig = globals().get(fn_name)
    if orig is None:
        return

    def wrapper(call, *a, **kw):
        try:
            fx_log(call.from_user.id, action, call.data[-60:])
        except Exception:
            pass
        return orig(call, *a, **kw)
    wrapper.__name__ = fn_name
    globals()[fn_name] = wrapper


for _n, _a in (('process_approve_file', 'approve_file'), ('process_reject_file', 'reject_file'),
               ('process_approve_zip', 'approve_zip'), ('process_reject_zip', 'reject_zip'),
               ('lock_bot_callback', 'lock'), ('unlock_bot_callback', 'unlock')):
    _fx_wrap_call_audit(_n, _a)


# ───────────────────────── helpers used by several features ─────────────────
def fx_grant_days(uid, days, note=None, notify=True):
    """Extend (or start) a premium subscription by `days`."""
    cur = user_subscriptions.get(uid, {}).get('expiry')
    start = datetime.now()
    if cur and cur > start:
        start = cur
    new_expiry = start + timedelta(days=days)
    save_subscription(uid, new_expiry)
    if notify:
        try:
            bot.send_message(uid, f"🎉 <b>Premium {'extended' if cur else 'activated'}!</b> +{days} day(s)"
                                  f"{' — ' + h(note) if note else ''}\nExpires: <code>{new_expiry:%Y-%m-%d}</code>",
                             parse_mode='HTML')
        except Exception:
            pass
    return new_expiry


def fx_segment_users(seg):
    now = datetime.now()
    users = [u for u in active_users if u not in banned_users]
    if seg == 'all':
        return users
    if seg == 'premium':
        return [u for u in users if user_subscriptions.get(u, {}).get('expiry', datetime.min) > now]
    if seg == 'free':
        return [u for u in users if user_subscriptions.get(u, {}).get('expiry', datetime.min) <= now
                and u not in admin_ids]
    if seg == 'admins':
        return [u for u in users if u in admin_ids]
    if seg == 'running':
        return [u for u in users if any(is_bot_running(u, pn) for pn, _, _ in user_files.get(u, []))]
    if seg == 'noprojects':
        return [u for u in users if not user_files.get(u)]
    if seg in ('new7', 'inactive30'):
        days = 7 if seg == 'new7' else 30
        cutoff = (now - timedelta(days=days)).isoformat()
        col = 'first_seen' if seg == 'new7' else 'last_seen'
        op = '>=' if seg == 'new7' else '<'
        rows = fx_exec(f"SELECT user_id FROM fx_profiles WHERE {col} {op} ?", (cutoff,), fetch='all') or []
        ids = {r[0] for r in rows}
        return [u for u in users if u in ids]
    return users


FX_SEGMENTS = [('all', '👥 Everyone'), ('premium', '⭐ Premium'), ('free', '🆓 Free'),
               ('running', '🟢 With running bots'), ('noprojects', '📭 No projects'),
               ('new7', '🆕 Joined last 7d'), ('inactive30', '💤 Inactive 30d+'), ('admins', '🛡️ Admins')]


# ───────────────────────── system dashboard ─────────────────────────────────
def fx_sysinfo_text():
    cpu = psutil.cpu_percent(interval=0.4)
    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    try:
        disk = psutil.disk_usage(BASE_DIR)
    except Exception:
        disk = None
    try:
        load = os.getloadavg()
        load_s = f"{load[0]:.2f} / {load[1]:.2f} / {load[2]:.2f}"
    except (AttributeError, OSError):
        load_s = "n/a"
    me = psutil.Process(os.getpid())
    try:
        up = fx_fmt_dur(time.time() - psutil.boot_time())
    except Exception:
        up = "n/a"
    rows = []
    running = 0
    for key, info in list(bot_scripts.items()):
        try:
            if info['process'].poll() is None:
                running += 1
                st = fx_proc_stats(info)
                rows.append((st['rss'], info['script_owner_id'], info['project_name']))
        except Exception:
            pass
    rows.sort(reverse=True)
    total_projects = sum(len(v) for v in user_files.values())
    active_subs = sum(1 for s in user_subscriptions.values() if s['expiry'] > datetime.now())
    pending = sum(len(v) for v in pending_script_files.values()) + sum(len(v) for v in pending_zip_files.values())
    db_size = os.path.getsize(DATABASE_PATH) if os.path.exists(DATABASE_PATH) else 0
    lines = ["🖥️ <b>System Dashboard</b>", "──────────────────────",
             f"⚙️ CPU: <b>{cpu:.0f}%</b> ({psutil.cpu_count()} cores) · load {load_s}",
             f"🧠 RAM: <b>{vm.percent:.0f}%</b> — {fx_fmt_bytes(vm.used)} / {fx_fmt_bytes(vm.total)}"
             + (f" · swap {sw.percent:.0f}%" if sw.total else ""),
             (f"💽 Disk: <b>{disk.percent:.0f}%</b> — {fx_fmt_bytes(disk.free)} free of {fx_fmt_bytes(disk.total)}"
              if disk else "💽 Disk: n/a"),
             f"🐍 Python {sys.version.split()[0]} · {h(_fx_platform.system())} {h(_fx_platform.release()[:20])}",
             f"⏱ Server up: {up} · Bot up: {fx_fmt_dur(time.time() - BOT_START_TIME)}",
             f"🤖 Host process: {fx_fmt_bytes(me.memory_info().rss)} · {me.num_threads()} threads",
             "──────────────────────",
             f"👥 Users: <b>{len(active_users)}</b> · 🚫 Banned: {len(banned_users)} · ⭐ Premium: {active_subs}",
             f"📂 Projects: <b>{total_projects}</b> · 🟢 Running: <b>{running}</b> · 📋 Pending: {pending}",
             f"🗄 Database: {fx_fmt_bytes(db_size)} · 🧩 Extensions v{FX_VERSION}"]
    if rows:
        lines.append("\n🏆 <b>Top memory users</b>")
        for rss, owner, pname in rows[:5]:
            lines.append(f"  • <code>{owner}</code>/{h(pname)} — {fx_fmt_bytes(rss)}")
    return "\n".join(lines)


def fx_sysinfo_show(ctx, uid=None):
    m = types.InlineKeyboardMarkup(row_width=2)
    m.row(fx_btn("🔄 Refresh", cb=fx_cb('as')), fx_btn("📤 Export Users CSV", cb=fx_cb('aeu')))
    m.row(fx_btn("💾 DB Backup Now", cb=fx_cb('abk')), fx_btn("🟢 Running Projects", cb=fx_cb('arp', 0)))
    m.row(fx_btn("🔙 Back to Main", cb='back_to_main'))
    fx_show(ctx, fx_sysinfo_text(), m)


def fx_running_projects_page(call, page):
    items = []
    for key, info in list(bot_scripts.items()):
        try:
            if info['process'].poll() is None:
                items.append((info['script_owner_id'], info['project_name'], fx_proc_stats(info)['rss']))
        except Exception:
            pass
    items.sort(key=lambda t: -t[2])
    chunk, page, total = fx_pages(items, page, 8)
    m = types.InlineKeyboardMarkup(row_width=1)
    for owner, pname, rss in chunk:
        m.add(fx_btn(f"🟢 {owner}/{pname} — {fx_fmt_bytes(rss)}", cb=f"umfile_{owner}_{pname}"))
    if total > 1:
        m.row(*fx_nav_row('arp', page, total))
    m.row(fx_btn("🔙 Dashboard", cb=fx_cb('as')))
    fx_edit(call, f"🟢 <b>Running projects</b> ({len(items)}) — sorted by memory.", m)


# ───────────────────────── audit viewer ─────────────────────────────────────
def fx_audit_show(ctx, uid=None, page=0):
    rows = fx_exec("SELECT ts, actor, action, target, detail FROM fx_audit ORDER BY id DESC LIMIT 400",
                   fetch='all') or []
    chunk, page, total = fx_pages(rows, page, 10)
    lines = [f"🧾 <b>Audit log</b> (page {page + 1}/{total}, newest first)", "──────────────────────"]
    if not chunk:
        lines.append("<i>No entries yet.</i>")
    for ts, actor, action, target, detail in chunk:
        who = 'system' if not actor else str(actor)
        lines.append(f"<code>{h(ts[5:16])}</code> <b>{h(action)}</b> · {h(who)}"
                     + (f" → {h(target)}" if target else "") + (f"\n   <i>{h(detail[:90])}</i>" if detail else ""))
    m = types.InlineKeyboardMarkup(row_width=3)
    if total > 1:
        m.row(*fx_nav_row('ao', page, total))
    m.row(fx_btn("📤 Export CSV", cb=fx_cb('ae')), fx_btn("🔙 Back", cb='back_to_main'))
    fx_show(ctx, "\n".join(lines), m)


def fx_send_csv(chat_id, filename, header, rows, caption=''):
    sio = _fx_io.StringIO()
    w = _fx_csv.writer(sio)
    w.writerow(header)
    w.writerows(rows)
    data = _fx_io.BytesIO(sio.getvalue().encode('utf-8-sig'))
    data.name = filename
    bot.send_document(chat_id, data, caption=caption or filename)


# ───────────────────────── user directory / control panel ───────────────────
def fx_find_start(chat_id, uid=None):
    fx_prompt(chat_id, "🔎 <b>Find user</b>\nSend a numeric ID, @username or part of a name.\n"
                       "Send <code>/recent</code> for the latest users.", fx_find_do)


def fx_find_do(message):
    q = (message.text or '').strip()
    if q.lower() == '/recent':
        fx_users_page(message.chat.id, 0)
        return
    rows = fx_find_users(q)
    if not rows:
        bot.reply_to(message, "🔍 No matching users.")
        return
    if len(rows) == 1:
        fx_user_panel(message.chat.id, rows[0][0])
        return
    m = types.InlineKeyboardMarkup(row_width=1)
    for uid, uname, full in rows[:20]:
        m.add(fx_btn(f"{'@' + uname if uname else full or uid} · {uid}", cb=fx_cb('ap', uid)))
    bot.send_message(message.chat.id, f"🔍 {len(rows)} match(es):", reply_markup=m)


def fx_users_page(ctx, page):
    rows = fx_exec("SELECT user_id, username, full_name, last_seen FROM fx_profiles "
                   "ORDER BY last_seen DESC LIMIT 400", fetch='all') or []
    chunk, page, total = fx_pages(rows, page, 10)
    m = types.InlineKeyboardMarkup(row_width=1)
    for uid, uname, full, last in chunk:
        rank, _ = fx_user_rank(uid)
        m.add(fx_btn(f"{rank.split()[0]} {'@' + uname if uname else (full or uid)} · {uid}", cb=fx_cb('ap', uid)))
    if total > 1:
        m.row(*fx_nav_row('ag', page, total))
    m.row(fx_btn("🔎 Search", cb=fx_cb('af')), fx_btn("🔙 User Mgmt", cb='user_management'))
    fx_show(ctx, f"👥 <b>Recent users</b> (page {page + 1}/{total})", m)


def fx_user_panel(ctx, target):
    rank, expiry = fx_user_rank(target)
    prof = fx_exec("SELECT username, full_name, first_seen, last_seen, msg_count FROM fx_profiles WHERE user_id=?",
                   (target,), fetch='one')
    ban = fx_exec("SELECT reason, ban_date FROM banned_users WHERE user_id=?", (target,), fetch='one')
    limit = get_user_file_limit(target)
    running = sum(1 for pn, _, _ in user_files.get(target, []) if is_bot_running(target, pn))
    refs = (fx_exec("SELECT COUNT(*) FROM fx_referrals WHERE referrer_id=?", (target,), fetch='one') or [0])[0]
    notes = (fx_exec("SELECT COUNT(*) FROM fx_notes WHERE user_id=?", (target,), fetch='one') or [0])[0]
    tickets = (fx_exec("SELECT COUNT(*) FROM fx_tickets WHERE user_id=? AND status='open'", (target,), fetch='one') or [0])[0]
    lines = [f"👤 <b>User panel</b> — <code>{target}</code>", "──────────────────────"]
    if prof:
        uname, full, first, last, cnt = prof
        lines.append(f"📛 {h(full or '—')} · {'@' + h(uname) if uname else 'no username'}")
        lines.append(f"🕒 First seen {h(first[:16])} · last {h(last[:16])} · {cnt} msgs")
    lines += [f"🏖 Rank: {rank}" + (f" (⏳ {expiry})" if expiry else ""),
              f"📁 Projects: {get_user_file_count(target)}/{'∞' if limit == float('inf') else limit}"
              f" · 🟢 running {running}" + (f" · 🎁 bonus slots {fx_bonus_slots(target)}" if fx_bonus_slots(target) else ""),
              f"🔗 Invited: {refs} · 📝 Notes: {notes} · 🎫 Open tickets: {tickets}"]
    if ban:
        lines.append(f"🚫 <b>BANNED</b> — {h(ban[0])} ({h(str(ban[1])[:10])})")
    m = types.InlineKeyboardMarkup(row_width=3)
    if target in banned_users:
        m.row(fx_btn("✅ Unban", cb=fx_cb('aub', target), hint='success'))
    elif target not in admin_ids:
        m.row(fx_btn("🚫 Ban", cb=fx_cb('abn', target), hint='danger'))
    m.row(fx_btn("+7d", cb=fx_cb('asd', target, 7)), fx_btn("+30d", cb=fx_cb('asd', target, 30)),
          fx_btn("+90d", cb=fx_cb('asd', target, 90)))
    m.row(fx_btn("➖ Remove Sub", cb=fx_cb('asr', target)), fx_btn("💎 Grant Plan", cb=fx_cb('apq', target)))
    m.row(fx_btn("🔧 Set Limit", cb=fx_cb('alm', target)), fx_btn("♻️ Reset Limit", cb=fx_cb('alr', target)))
    m.row(fx_btn("💬 Message", cb=f"chat_user_{target}"), fx_btn("📝 Add Note", cb=fx_cb('ant', target)),
          fx_btn("📖 Notes", cb=fx_cb('anl', target)))
    m.row(fx_btn("📂 Projects", cb=f"admin_user_files_{target}"),
          fx_btn("⏹ Stop All", cb=fx_cb('asa', target), hint='danger'))
    m.row(fx_btn("🔙 Users", cb=fx_cb('ag', 0)))
    fx_show(ctx, "\n".join(lines), m)


def fx_do_ban(message, target):
    reason = (message.text or 'No reason').strip()[:200]
    admin = message.from_user.id
    if target == OWNER_ID or target in admin_ids:
        bot.reply_to(message, "⚠️ Cannot ban an admin / owner.")
        return
    if ban_user_db(target, reason, admin):
        for pn, _, _ in list(user_files.get(target, [])):
            fx_stop_project(target, pn)
        try:
            bot.send_message(target, f"🚫 You have been banned.\nReason: {h(reason)}", parse_mode='HTML')
        except Exception:
            pass
        bot.reply_to(message, f"✅ User <code>{target}</code> banned.", parse_mode='HTML')
        fx_user_panel(message.chat.id, target)


def fx_do_set_limit(message, target):
    try:
        n = int((message.text or '').strip())
        if n < 0 or n > 10000:
            raise ValueError
    except ValueError:
        bot.reply_to(message, "⚠️ Send a whole number between 0 and 10000. Cancelled.")
        return
    set_user_limit_db(target, n, message.from_user.id)
    bot.reply_to(message, f"✅ Limit for <code>{target}</code> = {n}", parse_mode='HTML')
    try:
        bot.send_message(target, f"⚙️ Your project limit is now <b>{n}</b>.", parse_mode='HTML')
    except Exception:
        pass


def fx_do_add_note(message, target):
    note = (message.text or '').strip()[:500]
    if not note:
        return
    fx_exec("INSERT INTO fx_notes (user_id, admin_id, note, ts) VALUES (?,?,?,?)",
            (target, message.from_user.id, note, fx_iso()))
    bot.reply_to(message, "📝 Note saved (only admins can see it).")


# ───────────────────────── targeted broadcast ───────────────────────────────
def fx_broadcast_menu(ctx, uid=None):
    m = types.InlineKeyboardMarkup(row_width=2)
    btns = [fx_btn(f"{label} ({len(fx_segment_users(seg))})", cb=fx_cb('abs', seg)) for seg, label in FX_SEGMENTS]
    for i in range(0, len(btns), 2):
        m.row(*btns[i:i + 2])
    m.row(fx_btn("🔙 Back", cb='back_to_main'))
    fx_show(ctx, "📣 <b>Targeted broadcast</b>\nChoose who should receive the message. Any message type "
                 "(text, photo, video, document, poll…) is copied as-is.", m)


def fx_bc_receive(message, seg):
    admin = message.from_user.id
    users = fx_segment_users(seg)
    FX_BC_PENDING[admin] = {'seg': seg, 'chat': message.chat.id, 'mid': message.message_id, 'users': users}
    m = types.InlineKeyboardMarkup()
    m.row(fx_btn(f"✅ Send to {len(users)} users", cb=fx_cb('abg'), hint='success'),
          fx_btn("❌ Cancel", cb=fx_cb('abx')))
    bot.reply_to(message, f"⚠️ Confirm: send this message to <b>{len(users)}</b> user(s) "
                          f"(segment: {h(seg)})?", parse_mode='HTML', reply_markup=m)


def fx_bc_run(admin, pend):
    ok = blocked = failed = 0
    users = pend['users']
    for i, uid in enumerate(users):
        try:
            bot.copy_message(uid, pend['chat'], pend['mid'])
            ok += 1
        except telebot.apihelper.ApiTelegramException as e:
            s = str(e).lower()
            if 'retry after' in s:
                m_ = re.search(r'retry after (\d+)', s)
                time.sleep(int(m_.group(1)) + 1 if m_ else 5)
                try:
                    bot.copy_message(uid, pend['chat'], pend['mid'])
                    ok += 1
                except Exception:
                    failed += 1
            elif any(x in s for x in ('blocked', 'deactivated', 'chat not found')):
                blocked += 1
            else:
                failed += 1
        except Exception:
            failed += 1
        if (i + 1) % 25 == 0:
            time.sleep(1.2)
    fx_log(admin, 'broadcast', pend['seg'], f"ok={ok} blocked={blocked} failed={failed}")
    try:
        bot.send_message(admin, f"📣 <b>Broadcast finished</b>\n✅ Sent: {ok}\n🚫 Blocked/inactive: {blocked}\n"
                                f"❌ Failed: {failed}\n👥 Targets: {len(users)}", parse_mode='HTML')
    except Exception:
        pass


# ───────────────────────── bot settings panel ───────────────────────────────
FX_SETTINGS_SPEC = [
    ('🛡 Anti-flood', 'antiflood_on', 'bool'),
    ('   ↳ Max updates', 'antiflood_limit', 'int', 5, 60, 5),
    ('   ↳ Window (s)', 'antiflood_window', 'int', 5, 60, 5),
    ('   ↳ Mute (s)', 'antiflood_mute', 'int', 30, 900, 30),
    ('🚪 Open registrations', 'registrations_open', 'bool'),
    ('⚠️ Crash alerts', 'crash_notify', 'bool'),
    ('🧠 RAM limit MB (0=off)', 'limit_mem_mb', 'int', 0, 4096, 64),
    ('♻️ Max auto-restarts/h', 'autoreset_max_per_hour', 'int', 1, 30, 1),
    ('💾 DB backup every h (0=off)', 'backup_hours', 'int', 0, 168, 6),
    ('📰 Daily report', 'daily_report', 'bool'),
    ('   ↳ Report hour', 'daily_report_hour', 'int', 0, 23, 1),
    ('⏳ Expiry reminders', 'expiry_reminders', 'bool'),
    ('🔗 Referral: slots/invite', 'ref_slots_per', 'int', 0, 10, 1),
    ('   ↳ Max bonus slots', 'ref_max_bonus', 'int', 0, 100, 5),
    ('   ↳ Bonus days every N', 'ref_days_every', 'int', 0, 50, 1),
    ('   ↳ Bonus days', 'ref_days', 'int', 1, 90, 1),
    ('🎉 Free trial days (0=off)', 'trial_days', 'int', 0, 60, 1),
    ('🆘 Support tickets', 'support_enabled', 'bool'),
    ('🔐 Max env vars', 'max_env_vars', 'int', 5, 100, 5),
    ('⬆️ Max upload MB', 'max_upload_mb', 'int', 1, 20, 1),
]


def fx_settings_home(ctx, uid=None, page=0):
    chunk, page, total = fx_pages(FX_SETTINGS_SPEC, page, 7)
    base = page * 7
    m = types.InlineKeyboardMarkup(row_width=3)
    for i, spec in enumerate(chunk):
        label, key, kind = spec[0], spec[1], spec[2]
        idx = base + i
        if kind == 'bool':
            on = fx_get_bool(key, FX_SETTING_DEFAULTS.get(key) == '1')
            m.row(fx_btn(f"{'✅' if on else '❌'} {label.strip()}", cb=fx_cb('atg', idx, page),
                         hint='success' if on else 'danger'))
        else:
            m.row(fx_btn("➖", cb=fx_cb('ani', idx, -1, page)),
                  fx_btn(f"{label.strip()}: {fx_get(key)}", cb='noop'),
                  fx_btn("➕", cb=fx_cb('ani', idx, 1, page)))
    if total > 1:
        m.row(*fx_nav_row('ast', page, total))
    m.row(fx_btn("🔙 Back to Main", cb='back_to_main'))
    fx_show(ctx, f"⚙️ <b>Bot Settings</b> (page {page + 1}/{total})\nChanges apply immediately and are "
                 "stored in the database.", m)


# ───────────────────────── custom security patterns ─────────────────────────
_FX_APPLIED_PATTERNS = set()


def fx_apply_custom_patterns():
    rows = fx_exec("SELECT pattern, score, label FROM fx_patterns", fetch='all') or []
    wanted = {r[0] for r in rows}
    # remove deleted ones
    for pat in list(_FX_APPLIED_PATTERNS - wanted):
        _ALL_SCORED_PATTERNS[:] = [t for t in _ALL_SCORED_PATTERNS if t[0] != pat]
        DANGEROUS_PATTERNS[:] = [p for p in DANGEROUS_PATTERNS if p != pat]
        _FX_APPLIED_PATTERNS.discard(pat)
    for pat, score, label in rows:
        if pat in _FX_APPLIED_PATTERNS:
            continue
        try:
            re.compile(pat)
        except re.error:
            continue
        _ALL_SCORED_PATTERNS.append((pat, int(score), label or 'custom rule'))
        DANGEROUS_PATTERNS.append(pat)
        _FX_APPLIED_PATTERNS.add(pat)


def fx_secrules_home(ctx, uid=None, page=0):
    rows = fx_exec("SELECT id, pattern, score, label FROM fx_patterns ORDER BY id DESC", fetch='all') or []
    chunk, page, total = fx_pages(rows, page, 6)
    lines = ["🧪 <b>Security rules</b>", "──────────────────────",
             f"Built-in rules: <b>{len(_ALL_SCORED_PATTERNS) - len(_FX_APPLIED_PATTERNS)}</b> · custom: <b>{len(rows)}</b>",
             f"A file is flagged at a total score ≥ <b>{SECURITY_SCORE_THRESHOLD}</b>.\n"]
    m = types.InlineKeyboardMarkup(row_width=2)
    for pid, pat, score, label in chunk:
        lines.append(f"#{pid} <code>{h(pat[:60])}</code> — {score}pt · {h(label)}")
        m.add(fx_btn(f"🗑 Delete #{pid}", cb=fx_cb('asrd', pid), hint='danger'))
    if total > 1:
        m.row(*fx_nav_row('asrp', page, total))
    m.row(fx_btn("➕ Add Rule", cb=fx_cb('asra')), fx_btn("🧪 Test Code", cb=fx_cb('asrt')))
    m.row(fx_btn("🔙 Back to Main", cb='back_to_main'))
    fx_show(ctx, "\n".join(lines), m)


def fx_secrule_add(message):
    parts = [x.strip() for x in (message.text or '').split('|', 2)]
    if len(parts) < 2 or not parts[0].isdigit():
        bot.reply_to(message, "⚠️ Format: <code>score|regex|label</code>. Cancelled.", parse_mode='HTML')
        return
    score = int(parts[0])
    pat = parts[1]
    label = parts[2] if len(parts) > 2 else 'custom rule'
    if not 1 <= score <= 20 or not pat:
        bot.reply_to(message, "⚠️ Score must be 1–20. Cancelled.")
        return
    try:
        re.compile(pat)
    except re.error as e:
        bot.reply_to(message, f"❌ Invalid regex: {h(e)}", parse_mode='HTML')
        return
    fx_exec("INSERT OR IGNORE INTO fx_patterns (pattern, score, label, added_by, ts) VALUES (?,?,?,?,?)",
            (pat, score, label[:60], message.from_user.id, fx_iso()))
    fx_apply_custom_patterns()
    fx_log(message.from_user.id, 'secrule_add', pat[:60], f"score={score}")
    bot.reply_to(message, f"✅ Rule added ({score} pts).")


def fx_secrule_test(message):
    code = message.text or ''
    if message.document:
        try:
            code = bot.download_file(bot.get_file(message.document.file_id).file_path).decode('utf-8', 'ignore')
        except Exception as e:
            bot.reply_to(message, f"❌ {h(e)}", parse_mode='HTML')
            return
    labels, score = scan_code_security(code)
    verdict = "🚨 <b>FLAGGED</b>" if score >= SECURITY_SCORE_THRESHOLD else "✅ <b>passes</b>"
    bot.reply_to(message, f"{verdict} — score {score}/{SECURITY_SCORE_THRESHOLD}\n"
                          + ("\n".join("• " + h(x) for x in labels[:15]) or "No patterns matched."), parse_mode='HTML')


# ───────────────────────── backups / report / reminders ─────────────────────
def fx_db_backup_file():
    tmp = os.path.join(tempfile.gettempdir(), f"bot_data_{datetime.now():%Y%m%d_%H%M%S}.db")
    with DB_LOCK:
        src = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    return tmp


def fx_send_db_backup(chat_id, reason="manual"):
    path = fx_db_backup_file()
    try:
        with open(path, 'rb') as f:
            bot.send_document(chat_id, f, caption=f"💾 Database backup ({reason}) · {datetime.now():%Y-%m-%d %H:%M}"
                                                  f" · {fx_fmt_bytes(os.path.getsize(path))}")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def fx_backup_tick():
    hours = fx_get_int('backup_hours', 0)
    if hours <= 0:
        return
    last = float(fx_get('last_backup_ts', '0') or 0)
    if time.time() - last >= hours * 3600:
        fx_send_db_backup(OWNER_ID, f"auto every {hours}h")
        fx_set('last_backup_ts', str(time.time()))


def fx_report_text():
    since = (datetime.now() - timedelta(hours=24)).isoformat()
    new_users = (fx_exec("SELECT COUNT(*) FROM fx_profiles WHERE first_seen>=?", (since,), fetch='one') or [0])[0]
    active = (fx_exec("SELECT COUNT(*) FROM fx_profiles WHERE last_seen>=?", (since,), fetch='one') or [0])[0]
    running = sum(1 for k, i in list(bot_scripts.items()) if i['process'].poll() is None)
    crashes = (fx_exec("SELECT COUNT(*) FROM fx_run_history WHERE event IN ('exit','killed') AND ts>=?",
                       (since,), fetch='one') or [0])[0]
    tickets = (fx_exec("SELECT COUNT(*) FROM fx_tickets WHERE status='open'", fetch='one') or [0])[0]
    pending = sum(len(v) for v in pending_script_files.values()) + sum(len(v) for v in pending_zip_files.values())
    return (f"📰 <b>Daily report</b> — {datetime.now():%Y-%m-%d}\n──────────────────────\n"
            f"🆕 New users (24h): <b>{new_users}</b>\n👥 Active users (24h): <b>{active}</b>\n"
            f"📊 Total users: {len(active_users)}\n🟢 Running projects: <b>{running}</b>\n"
            f"💥 Crashes/kills (24h): {crashes}\n📋 Pending approvals: {pending}\n🎫 Open tickets: {tickets}")


def fx_report_tick():
    if not fx_get_bool('daily_report', False):
        return
    now = datetime.now()
    if now.hour != fx_get_int('daily_report_hour', 9):
        return
    today = now.strftime('%Y-%m-%d')
    if fx_get('last_report_date', '') == today:
        return
    fx_set('last_report_date', today)
    fx_notify_admins(fx_report_text())


def fx_expiry_tick():
    if not fx_get_bool('expiry_reminders', True):
        return
    now = datetime.now()
    for uid, sub in list(user_subscriptions.items()):
        exp = sub.get('expiry')
        if not exp:
            continue
        left = exp - now
        tag = None
        if timedelta(0) < left <= timedelta(days=1):
            tag, msg = f"exp1_{exp:%Y%m%d}", f"⏳ Your premium expires in <b>{max(1, left.seconds // 3600)}h</b>. Contact the owner to renew."
        elif timedelta(days=1) < left <= timedelta(days=3):
            tag, msg = f"exp3_{exp:%Y%m%d}", f"⏳ Your premium expires in <b>{left.days + 1} days</b> ({exp:%Y-%m-%d})."
        elif timedelta(days=-1) < left <= timedelta(0):
            tag, msg = f"exp0_{exp:%Y%m%d}", "⌛ Your premium has <b>expired</b>. Free limits apply now."
        if tag and not fx_exec("SELECT 1 FROM fx_notified WHERE user_id=? AND tag=?", (uid, tag), fetch='one'):
            fx_exec("INSERT OR IGNORE INTO fx_notified (user_id, tag, ts) VALUES (?,?,?)", (uid, tag, fx_iso()))
            try:
                bot.send_message(uid, msg, parse_mode='HTML')
            except Exception:
                pass


# ───────────────────────── callback dispatcher (prefix fx:a) ────────────────
@fx_callback_handler('fx:a')
def fx_cb_admin(call):
    if not fx_guard_call(call, admin_only=True):
        return
    action, p = fx_parse(call.data)
    admin = call.from_user.id
    chat_id = call.message.chat.id
    target = fx_arg_int(p, 0, 0)
    fx_answer(call)

    if action == 'as':
        fx_sysinfo_show(call)
    elif action == 'arp':
        fx_running_projects_page(call, fx_arg_int(p, 0))
    elif action == 'aeu':
        rows = []
        for uid in sorted(active_users):
            prof = fx_exec("SELECT username, full_name, first_seen, last_seen FROM fx_profiles WHERE user_id=?",
                           (uid,), fetch='one') or ('', '', '', '')
            rows.append([uid, prof[0], prof[1], fx_user_rank(uid)[0], get_user_file_count(uid),
                         'yes' if uid in banned_users else 'no', prof[2], prof[3]])
        fx_send_csv(chat_id, f"users_{datetime.now():%Y%m%d}.csv",
                    ['user_id', 'username', 'name', 'rank', 'projects', 'banned', 'first_seen', 'last_seen'], rows)
        fx_log(admin, 'export_users')
    elif action == 'abk':
        fx_send_db_backup(chat_id, "manual")
        fx_log(admin, 'db_backup')
    elif action == 'ao':
        fx_audit_show(call, page=fx_arg_int(p, 0))
    elif action == 'ae':
        rows = fx_exec("SELECT ts, actor, action, target, detail FROM fx_audit ORDER BY id DESC", fetch='all') or []
        fx_send_csv(chat_id, f"audit_{datetime.now():%Y%m%d}.csv", ['time', 'actor', 'action', 'target', 'detail'], rows)
    elif action == 'af':
        fx_find_start(chat_id)
    elif action == 'ag':
        fx_users_page(call, fx_arg_int(p, 0))
    elif action == 'ap':
        fx_user_panel(call, target)
    elif action == 'abn':
        fx_prompt(chat_id, f"🚫 Send the ban <b>reason</b> for <code>{target}</code>.", fx_do_ban, target)
    elif action == 'aub':
        if unban_user_db(target):
            try:
                bot.send_message(target, "✅ Your ban has been lifted.")
            except Exception:
                pass
        fx_user_panel(call, target)
    elif action == 'asd':
        days = fx_arg_int(p, 1, 0)
        if days > 0:
            fx_grant_days(target, days, note="granted by admin")
        fx_user_panel(call, target)
    elif action == 'asr':
        if target in user_subscriptions:
            remove_subscription_db(target)
        fx_user_panel(call, target)
    elif action == 'apq':
        plans = fx_exec("SELECT name, days, slots FROM fx_plans ORDER BY days", fetch='all') or []
        m = types.InlineKeyboardMarkup(row_width=1)
        for name, days, slots in plans:
            m.add(fx_btn(f"💎 {name} — {days}d" + (f" +{slots} slots" if slots else ""), cb=fx_cb('apl', target, name)))
        m.add(fx_btn("🔙 User", cb=fx_cb('ap', target)))
        fx_edit(call, "💎 Pick a plan to grant:" if plans else "No plans defined yet (💠 Manage Plans).", m)
    elif action == 'apl':
        name = p[1] if len(p) > 1 else ''
        row = fx_exec("SELECT days, slots FROM fx_plans WHERE name=?", (name,), fetch='one')
        if row:
            if row[0]:
                fx_grant_days(target, row[0], note=f"plan {name}")
            if row[1]:
                fx_add_bonus_slots(target, row[1])
            fx_log(admin, 'plan_grant', target, name)
        fx_user_panel(call, target)
    elif action == 'alm':
        fx_prompt(chat_id, f"🔧 Send the new project limit for <code>{target}</code>.", fx_do_set_limit, target)
    elif action == 'alr':
        remove_user_limit_db(target)
        fx_user_panel(call, target)
    elif action == 'ant':
        fx_prompt(chat_id, f"📝 Send a private admin note for <code>{target}</code>.", fx_do_add_note, target)
    elif action == 'anl':
        rows = fx_exec("SELECT ts, admin_id, note FROM fx_notes WHERE user_id=? ORDER BY id DESC LIMIT 10",
                       (target,), fetch='all') or []
        body = "\n\n".join(f"<i>{h(ts[:16])} · {a}</i>\n{h(n)}" for ts, a, n in rows) or "No notes."
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("🔙 User", cb=fx_cb('ap', target)))
        fx_edit(call, f"📖 <b>Notes — {target}</b>\n\n{body}", m)
    elif action == 'asa':
        n = 0
        for pn, _, _ in list(user_files.get(target, [])):
            if fx_stop_project(target, pn):
                n += 1
        fx_log(admin, 'stop_all', target, f"{n} stopped")
        fx_answer(call, f"⏹ Stopped {n} project(s).", True)
    # ---- broadcast ----
    elif action == 'abc':
        fx_broadcast_menu(call)
    elif action == 'abs':
        seg = p[0] if p else 'all'
        fx_prompt(chat_id, f"📣 Send the message to broadcast to <b>{h(seg)}</b> "
                           f"({len(fx_segment_users(seg))} users). Any content type works.", fx_bc_receive, seg)
    elif action == 'abg':
        pend = FX_BC_PENDING.pop(admin, None)
        if not pend:
            fx_answer(call, "Nothing pending.", True)
            return
        fx_edit(call, f"🚀 Broadcasting to {len(pend['users'])} user(s)…")
        threading.Thread(target=fx_bc_run, args=(admin, pend), daemon=True).start()
    elif action == 'abx':
        FX_BC_PENDING.pop(admin, None)
        fx_edit(call, "❌ Broadcast cancelled.")
    # ---- settings ----
    elif action == 'ast':
        fx_settings_home(call, page=fx_arg_int(p, 0))
    elif action == 'atg':
        idx, page = fx_arg_int(p, 0, -1), fx_arg_int(p, 1)
        if 0 <= idx < len(FX_SETTINGS_SPEC):
            key = FX_SETTINGS_SPEC[idx][1]
            new = fx_toggle(key, FX_SETTING_DEFAULTS.get(key) == '1')
            fx_log(admin, 'setting', key, str(new))
        fx_settings_home(call, page=page)
    elif action == 'ani':
        idx, direction, page = fx_arg_int(p, 0, -1), fx_arg_int(p, 1), fx_arg_int(p, 2)
        if 0 <= idx < len(FX_SETTINGS_SPEC):
            _, key, _, lo, hi, step = FX_SETTINGS_SPEC[idx]
            val = max(lo, min(hi, fx_get_int(key, int(FX_SETTING_DEFAULTS.get(key, 0) or 0)) + direction * step))
            fx_set(key, val)
            fx_log(admin, 'setting', key, str(val))
        fx_settings_home(call, page=page)
    # ---- security rules ----
    elif action == 'asrp':
        fx_secrules_home(call, page=fx_arg_int(p, 0))
    elif action == 'asra':
        fx_prompt(chat_id, "🧪 Send the rule as <code>score|regex|label</code>\nExample:\n"
                           "<code>10|\\bsocket\\.connect\\s*\\(|raw socket connect</code>\n"
                           "(score 1–20; a file is flagged at ≥10 total).", fx_secrule_add)
    elif action == 'asrd':
        fx_exec("DELETE FROM fx_patterns WHERE id=?", (target,))
        fx_apply_custom_patterns()
        fx_log(admin, 'secrule_del', target)
        fx_secrules_home(call)
    elif action == 'asrt':
        fx_prompt(chat_id, "🧪 Paste code (or send a .py/.js file) to test it against all rules.", fx_secrule_test)


# ───────────────────────── commands ─────────────────────────────────────────
@fx_message_handler(commands=['sysinfo'])
def fx_cmd_sysinfo(message):
    if fx_guard_msg(message, admin_only=True):
        fx_sysinfo_show(message.chat.id)


@fx_message_handler(commands=['audit'])
def fx_cmd_audit(message):
    if fx_guard_msg(message, admin_only=True):
        fx_audit_show(message.chat.id)


@fx_message_handler(commands=['finduser'])
def fx_cmd_finduser(message):
    if fx_guard_msg(message, admin_only=True):
        fx_find_start(message.chat.id)


@fx_message_handler(commands=['users'])
def fx_cmd_users(message):
    if fx_guard_msg(message, admin_only=True):
        fx_users_page(message.chat.id, 0)


@fx_message_handler(commands=['settings'])
def fx_cmd_settings(message):
    if fx_guard_msg(message, admin_only=True):
        fx_settings_home(message.chat.id)


@fx_message_handler(commands=['segbroadcast'])
def fx_cmd_segbroadcast(message):
    if fx_guard_msg(message, admin_only=True):
        fx_broadcast_menu(message.chat.id)


@fx_message_handler(commands=['dbbackup'])
def fx_cmd_dbbackup(message):
    if fx_guard_msg(message, admin_only=True):
        fx_send_db_backup(message.chat.id, "manual")


@fx_message_handler(commands=['report'])
def fx_cmd_report(message):
    if fx_guard_msg(message, admin_only=True):
        bot.send_message(message.chat.id, fx_report_text(), parse_mode='HTML')


@fx_message_handler(commands=['msg'])
def fx_cmd_msg(message):
    """/msg <user_id> <text> — quick direct message to a user."""
    if not fx_guard_msg(message, admin_only=True):
        return
    parts = (message.text or '').split(maxsplit=2)
    if len(parts) < 3 or not parts[1].lstrip('-').isdigit():
        bot.reply_to(message, "Usage: <code>/msg user_id text</code>", parse_mode='HTML')
        return
    try:
        bot.send_message(int(parts[1]), f"📨 <b>Message from Admin:</b>\n\n{h(parts[2])}", parse_mode='HTML')
        bot.reply_to(message, "✅ Sent.")
        fx_log(message.from_user.id, 'direct_msg', parts[1])
    except Exception as e:
        bot.reply_to(message, f"❌ {h(e)}", parse_mode='HTML')


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v2.0 — PART 5 : USER FEATURES + ADMIN DAILY TOOLS        ║
# ║  Redeem codes, referrals, free trial, plans, support tickets, and the    ║
# ║  "🧰 Admin Tools" panel (give / remove files, slots, premium, cleanup…). ║
# ║  Also contains fx_startup() which boots every extension component.       ║
# ╚══════════════════════════════════════════════════════════════════════════╝

# ───────────────────── project slots: add bonus slots to the limit ──────────
_fx_orig_get_user_file_limit = get_user_file_limit


def get_user_file_limit(user_id):                         # noqa: F811 (override)
    lim = _fx_orig_get_user_file_limit(user_id)
    if lim == float('inf'):
        return lim
    try:
        return lim + fx_bonus_slots(user_id)
    except Exception:
        return lim


def fx_delete_project(owner, pname, reason=None):
    fx_stop_project(owner, pname)
    time.sleep(0.8)
    folder = os.path.join(UPLOAD_BOTS_DIR, str(owner), pname)
    shutil.rmtree(folder, ignore_errors=True)
    remove_user_file_db(owner, pname)
    for tbl in ('fx_env', 'fx_flags', 'fx_run_history'):
        fx_exec(f"DELETE FROM {tbl} WHERE user_id=? AND project=?", (owner, pname))
    if reason:
        try:
            bot.send_message(owner, f"🗑 Your project <b>{h(pname)}</b> was removed by an admin."
                                    f"\nReason: {h(reason)}", parse_mode='HTML')
        except Exception:
            pass


def fx_parse_ints(text, n):
    parts = re.split(r'[\s,|]+', (text or '').strip())
    try:
        return [int(x) for x in parts[:n]] if len(parts) >= n else None
    except ValueError:
        return None


# ───────────────────────── redeem codes ─────────────────────────────────────
def fx_redeem_start(chat_id, uid):
    fx_prompt(chat_id, "🎁 Send your <b>redeem code</b>:", fx_redeem_do)


def fx_redeem_do(message):
    uid = message.from_user.id
    code = (message.text or '').strip().upper()
    row = fx_exec("SELECT kind, amount, max_uses, used, expires_at FROM fx_codes WHERE code=?", (code,), fetch='one')
    if not row:
        bot.reply_to(message, "❌ Invalid code.")
        return
    kind, amount, max_uses, used, exp = row
    if exp and exp < fx_iso():
        bot.reply_to(message, "⌛ This code has expired.")
        return
    if max_uses and used >= max_uses:
        bot.reply_to(message, "😕 This code has been used up.")
        return
    if fx_exec("SELECT 1 FROM fx_code_uses WHERE code=? AND user_id=?", (code, uid), fetch='one'):
        bot.reply_to(message, "ℹ️ You already used this code.")
        return
    fx_exec("INSERT INTO fx_code_uses (code, user_id, ts) VALUES (?,?,?)", (code, uid, fx_iso()))
    fx_exec("UPDATE fx_codes SET used=used+1 WHERE code=?", (code,))
    if kind == 'days':
        fx_grant_days(uid, amount, note=f"code {code}")
    else:
        fx_add_bonus_slots(uid, amount)
        bot.reply_to(message, f"🎉 +{amount} project slot(s) added! Your limit is now {get_user_file_limit(uid)}.")
    fx_log(uid, 'redeem', code, f"{kind}={amount}")


def fx_codes_home(ctx, uid=None, page=0):
    rows = fx_exec("SELECT code, kind, amount, max_uses, used, expires_at FROM fx_codes ORDER BY rowid DESC",
                   fetch='all') or []
    chunk, page, total = fx_pages(rows, page, 8)
    m = types.InlineKeyboardMarkup(row_width=2)
    for code, kind, amount, mx, used, exp in chunk:
        m.add(fx_btn(f"🗑 {code} · {amount}{'d' if kind == 'days' else ' slots'} · {used}/{mx or '∞'}",
                     cb=fx_cb('gd', code)))
    if total > 1:
        m.row(*fx_nav_row('gp', page, total))
    m.row(fx_btn("➕ New Code", cb=fx_cb('gn')), fx_btn("🔙 Back", cb='back_to_main'))
    fx_show(ctx, f"🎟️ <b>Redeem codes</b> ({len(rows)})\nTap a code to delete it.", m)


def fx_code_create(message):
    # format: kind amount [max_uses] [valid_days]   e.g.  days 7 10 30
    p = (message.text or '').split()
    if len(p) < 2 or p[0].lower() not in ('days', 'slots') or not p[1].isdigit():
        bot.reply_to(message, "⚠️ Format: <code>days|slots amount [max_uses] [valid_days]</code>. Cancelled.",
                     parse_mode='HTML')
        return
    kind, amount = p[0].lower(), int(p[1])
    max_uses = int(p[2]) if len(p) > 2 and p[2].isdigit() else 1
    valid = int(p[3]) if len(p) > 3 and p[3].isdigit() else 0
    code = ''.join(_fx_secrets.choice(_fx_string.ascii_uppercase + _fx_string.digits) for _ in range(8))
    exp = (datetime.now() + timedelta(days=valid)).isoformat(timespec='seconds') if valid else None
    fx_exec("INSERT INTO fx_codes (code, kind, amount, max_uses, created_by, created_at, expires_at) "
            "VALUES (?,?,?,?,?,?,?)", (code, kind, amount, max_uses, message.from_user.id, fx_iso(), exp))
    fx_log(message.from_user.id, 'code_create', code, f"{kind}={amount} x{max_uses}")
    bot.reply_to(message, f"✅ Code created:\n<code>{code}</code>\n{amount} {kind} · {max_uses} use(s)"
                          + (f" · valid {valid}d" if valid else ""), parse_mode='HTML')


@fx_callback_handler('fx:g')
def fx_cb_codes(call):
    if not fx_guard_call(call, admin_only=True):
        return
    action, p = fx_parse(call.data)
    fx_answer(call)
    if action == 'gp':
        fx_codes_home(call, page=fx_arg_int(p, 0))
    elif action == 'gn':
        fx_prompt(call.message.chat.id, "🎟️ Send: <code>days|slots amount [max_uses] [valid_days]</code>\n"
                                        "Example: <code>days 7 10 30</code> = 7 premium days, 10 uses, expires in 30 days.",
                  fx_code_create)
    elif action == 'gd':
        fx_exec("DELETE FROM fx_codes WHERE code=?", (p[0] if p else '',))
        fx_codes_home(call)


# ───────────────────────── referral + trial ─────────────────────────────────
def fx_referral_try(uid, payload, user):
    try:
        ref = int(payload[4:])
    except ValueError:
        return
    if ref == uid or ref not in active_users or is_user_banned(ref):
        return
    if fx_exec("SELECT 1 FROM fx_referrals WHERE referred_id=?", (uid,), fetch='one'):
        return
    fx_exec("INSERT INTO fx_referrals (referred_id, referrer_id, ts) VALUES (?,?,?)", (uid, ref, fx_iso()))
    count = (fx_exec("SELECT COUNT(*) FROM fx_referrals WHERE referrer_id=?", (ref,), fetch='one') or [0])[0]
    gift = []
    per, cap = fx_get_int('ref_slots_per', 1), fx_get_int('ref_max_bonus', 10)
    if per and fx_bonus_slots(ref) < cap:
        fx_add_bonus_slots(ref, per)
        gift.append(f"+{per} project slot")
    every, days = fx_get_int('ref_days_every', 0), fx_get_int('ref_days', 3)
    if every and count % every == 0:
        fx_grant_days(ref, days, note="referral reward", notify=False)
        gift.append(f"+{days} premium days")
    try:
        bot.send_message(ref, f"🎉 <b>{h(user.first_name or 'Someone')}</b> joined with your link! "
                              f"Total invited: {count}" + (f"\n🎁 Reward: {', '.join(gift)}" if gift else ""),
                         parse_mode='HTML')
    except Exception:
        pass


def fx_show_referral(chat_id, uid):
    uname = fx_bot_username()
    link = f"https://t.me/{uname}?start=ref_{uid}" if uname else "(unavailable)"
    count = (fx_exec("SELECT COUNT(*) FROM fx_referrals WHERE referrer_id=?", (uid,), fetch='one') or [0])[0]
    text = (f"🔗 <b>Your referral link</b>\n<code>{h(link)}</code>\n\n👥 Invited: <b>{count}</b>\n"
            f"🎁 Bonus slots: <b>{fx_bonus_slots(uid)}</b> (max {fx_get_int('ref_max_bonus', 10)})\n\n"
            f"Each new user who joins with your link gives you <b>+{fx_get_int('ref_slots_per', 1)}</b> project slot"
            + (f" and every {fx_get_int('ref_days_every')} invites <b>+{fx_get_int('ref_days', 3)}</b> premium days."
               if fx_get_int('ref_days_every', 0) else "."))
    bot.send_message(chat_id, text, parse_mode='HTML', disable_web_page_preview=True)


def fx_trial_claim(chat_id, uid):
    days = fx_get_int('trial_days', 0)
    if days <= 0:
        bot.send_message(chat_id, "ℹ️ Free trial is not available right now.")
        return
    if fx_exec("SELECT 1 FROM fx_trials WHERE user_id=?", (uid,), fetch='one'):
        bot.send_message(chat_id, "ℹ️ You already used your free trial.")
        return
    if fx_user_rank(uid)[0].startswith(("⭐", "🛡", "👑")):
        bot.send_message(chat_id, "ℹ️ You already have a premium plan.")
        return
    fx_exec("INSERT INTO fx_trials (user_id, ts) VALUES (?,?)", (uid, fx_iso()))
    fx_grant_days(uid, days, note="free trial")
    fx_log(uid, 'trial', uid, f"{days}d")


# ───────────────────────── plans ────────────────────────────────────────────
def fx_show_plans(chat_id, uid):
    plans = fx_exec("SELECT name, days, slots, price, description FROM fx_plans ORDER BY days", fetch='all') or []
    if not plans:
        bot.send_message(chat_id, f"💎 No plans published yet.\nContact the owner: {h(YOUR_USERNAME)}", parse_mode='HTML')
        return
    lines = ["💎 <b>Premium plans</b>", "──────────────────────"]
    for name, days, slots, price, desc in plans:
        lines.append(f"<b>{h(name)}</b> — {h(price)}\n⏳ {days} days" + (f" · 🎁 +{slots} slots" if slots else "")
                     + (f"\n<i>{h(desc)}</i>" if desc else ""))
    lines.append(f"\n📞 To buy, contact {h(YOUR_USERNAME)}")
    bot.send_message(chat_id, "\n\n".join(lines), parse_mode='HTML')


def fx_plans_admin_home(ctx, uid=None):
    plans = fx_exec("SELECT name, days, slots, price FROM fx_plans ORDER BY days", fetch='all') or []
    m = types.InlineKeyboardMarkup(row_width=1)
    for name, days, slots, price in plans:
        m.add(fx_btn(f"🗑 {name} · {days}d · {price}", cb=fx_cb('yd', name)))
    m.row(fx_btn("➕ Add Plan", cb=fx_cb('ya')), fx_btn("🔙 Back", cb='back_to_main'))
    fx_show(ctx, "💠 <b>Plans</b>\nShown to users under 💎 Plans and used by “Grant Plan” in the user panel.", m)


def fx_plan_add(message):
    p = [x.strip() for x in (message.text or '').split('|')]
    if len(p) < 4 or not p[1].isdigit() or not p[2].isdigit():
        bot.reply_to(message, "⚠️ Format: <code>name|days|slots|price|description</code>. Cancelled.", parse_mode='HTML')
        return
    fx_exec("INSERT OR REPLACE INTO fx_plans (name, days, slots, price, description) VALUES (?,?,?,?,?)",
            (p[0][:30], int(p[1]), int(p[2]), p[3][:30], (p[4] if len(p) > 4 else '')[:200]))
    bot.reply_to(message, "✅ Plan saved.")


@fx_callback_handler('fx:y')
def fx_cb_plans(call):
    if not fx_guard_call(call, admin_only=True):
        return
    action, p = fx_parse(call.data)
    fx_answer(call)
    if action == 'ya':
        fx_prompt(call.message.chat.id, "💠 Send: <code>name|days|slots|price|description</code>\n"
                                        "Example: <code>Gold|30|5|$3|30 days + 5 slots</code>", fx_plan_add)
    elif action == 'yd':
        fx_exec("DELETE FROM fx_plans WHERE name=?", (p[0] if p else '',))
        fx_plans_admin_home(call)


# ───────────────────────── support tickets ──────────────────────────────────
def fx_support_start(chat_id, uid):
    if not fx_get_bool('support_enabled', True):
        bot.send_message(chat_id, "ℹ️ Support is currently disabled.")
        return
    last = fx_exec("SELECT created FROM fx_tickets WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid,), fetch='one')
    cool = fx_get_int('support_cooldown', 30)
    if last and (datetime.now() - datetime.fromisoformat(last[0])).total_seconds() < cool and uid not in admin_ids:
        bot.send_message(chat_id, f"⏳ Please wait {cool}s between tickets.")
        return
    fx_prompt(chat_id, "🆘 <b>Support</b>\nDescribe your problem in one message.", fx_ticket_create)


def fx_ticket_create(message):
    uid = message.from_user.id
    text = (message.text or message.caption or '').strip()
    if not text:
        bot.reply_to(message, "⚠️ Please send text. Cancelled.")
        return
    cur = fx_exec("INSERT INTO fx_tickets (user_id, subject, created, updated) VALUES (?,?,?,?)",
                  (uid, text[:60], fx_iso(), fx_iso()))
    tid = (fx_exec("SELECT MAX(id) FROM fx_tickets WHERE user_id=?", (uid,), fetch='one') or [0])[0]
    fx_exec("INSERT INTO fx_ticket_msgs (ticket_id, sender, sender_id, text, ts) VALUES (?,?,?,?,?)",
            (tid, 'user', uid, text[:2000], fx_iso()))
    bot.reply_to(message, f"✅ Ticket <b>#{tid}</b> created. We'll reply here.", parse_mode='HTML')
    m = types.InlineKeyboardMarkup()
    m.row(fx_btn("💬 Open", cb=fx_cb('kv', tid)))
    fx_notify_admins(f"🎫 <b>New ticket #{tid}</b> from {h(fx_user_label(uid))}\n\n{h(text[:500])}", m)


def fx_tickets_admin_home(ctx, uid=None, page=0):
    rows = fx_exec("SELECT id, user_id, subject, status FROM fx_tickets ORDER BY (status='open') DESC, id DESC LIMIT 100",
                   fetch='all') or []
    chunk, page, total = fx_pages(rows, page, 8)
    m = types.InlineKeyboardMarkup(row_width=1)
    for tid, u, subj, st in chunk:
        m.add(fx_btn(f"{'🟢' if st == 'open' else '⚪'} #{tid} · {u} · {subj[:28]}", cb=fx_cb('kv', tid)))
    if total > 1:
        m.row(*fx_nav_row('kl', page, total))
    m.row(fx_btn("🔙 Back", cb='back_to_main'))
    fx_show(ctx, f"🎫 <b>Tickets</b> — {sum(1 for r in rows if r[3] == 'open')} open", m)


def fx_ticket_view(call, tid):
    t = fx_exec("SELECT user_id, subject, status FROM fx_tickets WHERE id=?", (tid,), fetch='one')
    if not t:
        fx_answer(call, "Ticket not found.", True)
        return
    msgs = fx_exec("SELECT sender, text, ts FROM fx_ticket_msgs WHERE ticket_id=? ORDER BY id DESC LIMIT 6",
                   (tid,), fetch='all') or []
    body = "\n\n".join(f"{'👤' if s == 'user' else '🛡'} <i>{h(ts[5:16])}</i>\n{h(tx[:600])}" for s, tx, ts in reversed(msgs))
    m = types.InlineKeyboardMarkup(row_width=2)
    m.row(fx_btn("💬 Reply", cb=fx_cb('kr', tid)), fx_btn("✅ Close", cb=fx_cb('kc', tid)))
    m.row(fx_btn("👤 User panel", cb=fx_cb('ap', t[0])), fx_btn("🔙 Tickets", cb=fx_cb('kl', 0)))
    fx_edit(call, f"🎫 <b>Ticket #{tid}</b> — {h(fx_user_label(t[0]))} — {t[2]}\n\n{body}", m)


def fx_ticket_reply(message, tid, as_admin):
    text = (message.text or message.caption or '').strip()
    t = fx_exec("SELECT user_id, status FROM fx_tickets WHERE id=?", (tid,), fetch='one')
    if not text or not t:
        bot.reply_to(message, "⚠️ Cancelled.")
        return
    sender = 'admin' if as_admin else 'user'
    fx_exec("INSERT INTO fx_ticket_msgs (ticket_id, sender, sender_id, text, ts) VALUES (?,?,?,?,?)",
            (tid, sender, message.from_user.id, text[:2000], fx_iso()))
    fx_exec("UPDATE fx_tickets SET updated=?, status='open' WHERE id=?", (fx_iso(), tid))
    if as_admin:
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("↩️ Reply", cb=fx_cb('kur', tid)))
        try:
            bot.send_message(t[0], f"🛡 <b>Support reply (ticket #{tid})</b>\n\n{h(text)}", parse_mode='HTML', reply_markup=m)
            bot.reply_to(message, "✅ Reply sent.")
        except Exception as e:
            bot.reply_to(message, f"⚠️ Saved, but could not deliver: {h(e)}", parse_mode='HTML')
    else:
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn("💬 Open", cb=fx_cb('kv', tid)))
        fx_notify_admins(f"🎫 <b>Ticket #{tid}</b> — new message from {h(fx_user_label(message.from_user.id))}\n\n{h(text[:500])}", m)
        bot.reply_to(message, "✅ Sent.")


@fx_callback_handler('fx:k')
def fx_cb_support(call):
    if not fx_guard_call(call):
        return
    action, p = fx_parse(call.data)
    tid = fx_arg_int(p, 0)
    uid = call.from_user.id
    fx_answer(call)
    if action == 'kur':                                  # user replying to their own ticket
        t = fx_exec("SELECT user_id FROM fx_tickets WHERE id=?", (tid,), fetch='one')
        if t and t[0] == uid:
            fx_prompt(call.message.chat.id, f"↩️ Send your reply for ticket #{tid}.", fx_ticket_reply, tid, False)
        return
    if uid not in admin_ids:
        fx_answer(call, "⚠️ Admin permissions required.", True)
        return
    if action == 'kl':
        fx_tickets_admin_home(call, page=tid)
    elif action == 'kv':
        fx_ticket_view(call, tid)
    elif action == 'kr':
        fx_prompt(call.message.chat.id, f"💬 Send your reply for ticket #{tid}.", fx_ticket_reply, tid, True)
    elif action == 'kc':
        fx_exec("UPDATE fx_tickets SET status='closed', updated=? WHERE id=?", (fx_iso(), tid))
        t = fx_exec("SELECT user_id FROM fx_tickets WHERE id=?", (tid,), fetch='one')
        if t:
            try:
                bot.send_message(t[0], f"✅ Your ticket #{tid} was closed.")
            except Exception:
                pass
        fx_tickets_admin_home(call)


# ───────────────────────── 🧰 ADMIN TOOLS panel ─────────────────────────────
def fx_tools_home(ctx, uid=None):
    locked = bot_locked
    m = types.InlineKeyboardMarkup(row_width=2)
    m.row(fx_btn("📤 Give File to User", cb=fx_cb('zg')), fx_btn("🗑 Remove User Project", cb=fx_cb('zr')))
    m.row(fx_btn("➕ Give Slots", cb=fx_cb('zs', 1)), fx_btn("➖ Take Slots", cb=fx_cb('zs', -1)))
    m.row(fx_btn("⭐ Grant Premium Days", cb=fx_cb('zp')), fx_btn("❌ Remove Premium", cb=fx_cb('zx')))
    m.row(fx_btn("🔎 Find User", cb=fx_cb('af')), fx_btn("👥 Recent Users", cb=fx_cb('ag', 0)))
    m.row(fx_btn("⏹ Stop ALL Projects", cb=fx_cb('za'), hint='danger'), fx_btn("▶️ Start Auto-Restart Ones", cb=fx_cb('zb'), hint='success'))
    m.row(fx_btn("⏳ Expiring Premium", cb=fx_cb('ze')), fx_btn("🚫 Banned List", cb=fx_cb('zn')))
    m.row(fx_btn("💤 Inactive Users", cb=fx_cb('zi')), fx_btn("💽 Top Disk Users", cb=fx_cb('zk')))
    m.row(fx_btn("🧹 Trim Big Logs", cb=fx_cb('zl')), fx_btn("🧹 Orphan Folders", cb=fx_cb('zo')))
    m.row(fx_btn("📣 Segment Broadcast", cb=fx_cb('abc')), fx_btn("🛡 Admins List", cb=fx_cb('zq')))
    m.row(fx_btn("🔓 Disable Maintenance" if locked else "🔒 Enable Maintenance", cb=fx_cb('zm'),
                 hint='success' if locked else 'danger'),
          fx_btn("💾 DB Backup", cb=fx_cb('abk')))
    m.row(fx_btn("🖥️ System", cb=fx_cb('as')), fx_btn("📰 Report", cb=fx_cb('zr2')))
    m.row(fx_btn("🔙 Back to Main", cb='back_to_main'))
    fx_show(ctx, "🧰 <b>Admin Tools</b>\n──────────────────────\nDaily management shortcuts. Everything here "
                 "is written to the 🧾 Audit Log.", m)


def fx_zt_give_file_uid(message):
    ids = fx_parse_ints(message.text, 1)
    if not ids:
        bot.reply_to(message, "⚠️ Send a numeric user ID. Cancelled.")
        return
    fx_prompt(message.chat.id, f"📤 Now send the file / message to deliver to <code>{ids[0]}</code> "
                               "(any type: document, photo, video, text…).", fx_zt_give_file_send, ids[0])


def fx_zt_give_file_send(message, target):
    try:
        bot.copy_message(target, message.chat.id, message.message_id,
                         caption=((message.caption or '') + "\n\n📎 Sent by admin").strip() if message.content_type != 'text' else None)
        if message.content_type == 'text':
            bot.send_message(target, "📎 <i>Sent by admin</i>", parse_mode='HTML')
        bot.reply_to(message, f"✅ Delivered to <code>{target}</code>.", parse_mode='HTML')
        fx_log(message.from_user.id, 'give_file', target, message.content_type)
    except Exception as e:
        bot.reply_to(message, f"❌ Could not deliver: {h(e)}", parse_mode='HTML')


def fx_zt_remove_uid(message):
    ids = fx_parse_ints(message.text, 1)
    if not ids:
        bot.reply_to(message, "⚠️ Send a numeric user ID. Cancelled.")
        return
    fx_zt_projects_list(message.chat.id, ids[0])


def fx_zt_projects_list(ctx, target):
    projs = user_files.get(target, [])
    m = types.InlineKeyboardMarkup(row_width=1)
    for i, (pn, main, ft) in enumerate(projs):
        run = "🟢" if is_bot_running(target, pn) else "🔴"
        m.add(fx_btn(f"{run} {pn}  ({main})", cb=fx_cb('zd', target, i)))
    m.add(fx_btn("🔙 Admin Tools", cb=fx_cb('zh')))
    fx_show(ctx, f"🗑 <b>Projects of {h(fx_user_label(target))}</b>\n"
                 + ("Tap one to delete it." if projs else "<i>No projects.</i>"), m)


def fx_zt_slots_do(message, sign):
    nums = fx_parse_ints(message.text, 2)
    if not nums or nums[1] <= 0:
        bot.reply_to(message, "⚠️ Format: <code>user_id amount</code>. Cancelled.", parse_mode='HTML')
        return
    uid, n = nums[0], nums[1] * sign
    if sign < 0:
        n = -min(nums[1], fx_bonus_slots(uid))
    if n:
        fx_add_bonus_slots(uid, n)
    fx_log(message.from_user.id, 'slots', uid, str(n))
    bot.reply_to(message, f"✅ Bonus slots of <code>{uid}</code> now {fx_bonus_slots(uid)} "
                          f"(limit {get_user_file_limit(uid)}).", parse_mode='HTML')


def fx_zt_days_do(message):
    nums = fx_parse_ints(message.text, 2)
    if not nums or not 1 <= nums[1] <= 3650:
        bot.reply_to(message, "⚠️ Format: <code>user_id days</code>. Cancelled.", parse_mode='HTML')
        return
    exp = fx_grant_days(nums[0], nums[1], note="granted by admin")
    fx_log(message.from_user.id, 'grant_days', nums[0], str(nums[1]))
    bot.reply_to(message, f"✅ <code>{nums[0]}</code> premium until {exp:%Y-%m-%d}.", parse_mode='HTML')


def fx_zt_unprem_do(message):
    ids = fx_parse_ints(message.text, 1)
    if not ids:
        bot.reply_to(message, "⚠️ Send a numeric user ID. Cancelled.")
        return
    if ids[0] in user_subscriptions:
        remove_subscription_db(ids[0])
        bot.reply_to(message, "✅ Premium removed.")
    else:
        bot.reply_to(message, "ℹ️ That user has no subscription.")


def fx_zt_list(call, title, rows, back='zh', per_row=None):
    m = types.InlineKeyboardMarkup(row_width=1)
    for label, cb in rows[:25]:
        m.add(fx_btn(label, cb=cb))
    m.add(fx_btn("🔙 Admin Tools", cb=fx_cb(back)))
    fx_edit(call, title + ("" if rows else "\n<i>Nothing found.</i>"), m)


@fx_callback_handler('fx:z')
def fx_cb_tools(call):
    if not fx_guard_call(call, admin_only=True):
        return
    action, p = fx_parse(call.data)
    admin = call.from_user.id
    chat_id = call.message.chat.id
    fx_answer(call)

    if action == 'zh':
        fx_tools_home(call)
    elif action == 'zg':
        fx_prompt(chat_id, "📤 Send the <b>user ID</b> who should receive a file.", fx_zt_give_file_uid)
    elif action == 'zr':
        fx_prompt(chat_id, "🗑 Send the <b>user ID</b> whose project you want to remove.", fx_zt_remove_uid)
    elif action == 'zd':
        target, idx = fx_arg_int(p, 0), fx_arg_int(p, 1, -1)
        projs = user_files.get(target, [])
        if 0 <= idx < len(projs):
            pn = projs[idx][0]
            m = types.InlineKeyboardMarkup()
            m.row(fx_btn("⚠️ Delete + notify", cb=fx_cb('zd2', target, idx, 1), hint='danger'),
                  fx_btn("Delete silently", cb=fx_cb('zd2', target, idx, 0), hint='danger'))
            m.row(fx_btn("❌ Cancel", cb=fx_cb('zr3', target)))
            fx_edit(call, f"Delete project <b>{h(pn)}</b> of <code>{target}</code>? Files and settings are erased.", m)
    elif action == 'zd2':
        target, idx, notify = fx_arg_int(p, 0), fx_arg_int(p, 1, -1), fx_arg_int(p, 2)
        projs = user_files.get(target, [])
        if 0 <= idx < len(projs):
            pn = projs[idx][0]
            fx_delete_project(target, pn, reason="removed by admin" if notify else None)
            fx_log(admin, 'project_delete', target, pn)
        fx_zt_projects_list(call, target)
    elif action == 'zr3':
        fx_zt_projects_list(call, fx_arg_int(p, 0))
    elif action == 'zs':
        sign = 1 if fx_arg_int(p, 0, 1) > 0 else -1
        fx_prompt(chat_id, f"{'➕' if sign > 0 else '➖'} Send: <code>user_id amount</code>", fx_zt_slots_do, sign)
    elif action == 'zp':
        fx_prompt(chat_id, "⭐ Send: <code>user_id days</code>", fx_zt_days_do)
    elif action == 'zx':
        fx_prompt(chat_id, "❌ Send the <b>user ID</b> to remove premium from.", fx_zt_unprem_do)
    elif action == 'za':
        n = sum(1 for k, i in list(bot_scripts.items()) if i['process'].poll() is None)
        m = types.InlineKeyboardMarkup()
        m.row(fx_btn(f"⚠️ Stop {n} projects", cb=fx_cb('za2'), hint='danger'), fx_btn("❌ Cancel", cb=fx_cb('zh')))
        fx_edit(call, f"Stop <b>all {n}</b> running projects (admins' included)? Auto-restart ones stay stopped until started.", m)
    elif action == 'za2':
        n = 0
        for key, info in list(bot_scripts.items()):
            if fx_stop_project(info['script_owner_id'], info['project_name'], reason="stopped by admin (stop-all)"):
                n += 1
        fx_log(admin, 'stop_all_projects', '', str(n))
        fx_edit(call, f"⏹ Stopped {n} project(s).")
        fx_tools_home(chat_id)
    elif action == 'zb':
        n = 0
        for uid_, pname in fx_flag_all_with('autorestart', '1'):
            key = fx_script_key(uid_, pname)
            FX_STOPPED.discard(key)
            FX_PAUSED_NOTIFIED.discard(key)
            if fx_project_info(uid_, pname) and not is_bot_running(uid_, pname):
                ok, _ = fx_start_project(uid_, pname)
                n += 1 if ok else 0
        fx_log(admin, 'start_autorestart', '', str(n))
        fx_answer(call, f"▶️ Starting {n} project(s).", True)
    elif action == 'ze':
        now = datetime.now()
        soon = sorted([(s['expiry'], u) for u, s in user_subscriptions.items()
                       if now < s['expiry'] <= now + timedelta(days=7)])
        fx_zt_list(call, f"⏳ <b>Premium expiring within 7 days</b> ({len(soon)})",
                   [(f"{u} · {e:%m-%d %H:%M}", fx_cb('ap', u)) for e, u in soon])
    elif action == 'zn':
        rows = fx_exec("SELECT user_id, reason FROM banned_users ORDER BY ban_date DESC LIMIT 25", fetch='all') or []
        fx_zt_list(call, f"🚫 <b>Banned users</b> ({len(banned_users)})",
                   [(f"{u} · {str(r)[:25]}", fx_cb('ap', u)) for u, r in rows])
    elif action == 'zi':
        cutoff = (datetime.now() - timedelta(days=30)).isoformat()
        rows = fx_exec("SELECT user_id, username, last_seen FROM fx_profiles WHERE last_seen<? ORDER BY last_seen "
                       "LIMIT 25", (cutoff,), fetch='all') or []
        fx_zt_list(call, "💤 <b>Inactive 30+ days</b> (oldest first)",
                   [(f"{'@' + un if un else u} · {ls[:10]}", fx_cb('ap', u)) for u, un, ls in rows])
    elif action == 'zk':
        sizes = []
        for uid_ in list(user_files.keys()):
            sizes.append((fx_dir_size(os.path.join(UPLOAD_BOTS_DIR, str(uid_))), uid_))
        sizes.sort(reverse=True)
        fx_zt_list(call, "💽 <b>Top disk users</b>",
                   [(f"{fx_user_label(u)} — {fx_fmt_bytes(s)}", fx_cb('ap', u)) for s, u in sizes[:15]])
    elif action == 'zl':
        freed = n = 0
        for uid_, projs in list(user_files.items()):
            for pn, _, _ in projs:
                path = fx_log_path(uid_, pn)
                try:
                    if os.path.exists(path) and os.path.getsize(path) > 1024 * 1024 and not is_bot_running(uid_, pn):
                        sz = os.path.getsize(path)
                        tail = fx_log_tail(uid_, pn, 200)
                        with open(path, 'w', encoding='utf-8') as f:
                            f.write(tail + "\n")
                        freed += sz
                        n += 1
                except Exception:
                    pass
        fx_log(admin, 'trim_logs', '', f"{n} files, {fx_fmt_bytes(freed)}")
        fx_answer(call, f"🧹 Trimmed {n} log(s), freed {fx_fmt_bytes(freed)}.", True)
    elif action == 'zo':
        orphans = []
        known = {(str(u), pn) for u, ps in user_files.items() for pn, _, _ in ps}
        try:
            for ud in os.listdir(UPLOAD_BOTS_DIR):
                up = os.path.join(UPLOAD_BOTS_DIR, ud)
                if os.path.isdir(up):
                    for pd in os.listdir(up):
                        if os.path.isdir(os.path.join(up, pd)) and (ud, pd) not in known:
                            orphans.append(os.path.join(up, pd))
        except Exception:
            pass
        size = sum(fx_dir_size(o) for o in orphans)
        m = types.InlineKeyboardMarkup()
        if orphans:
            m.row(fx_btn(f"🗑 Delete {len(orphans)} folders", cb=fx_cb('zo2'), hint='danger'))
        m.row(fx_btn("🔙 Admin Tools", cb=fx_cb('zh')))
        fx_edit(call, f"🧹 <b>Orphan folders</b>: {len(orphans)} ({fx_fmt_bytes(size)}) not linked to any project.", m)
    elif action == 'zo2':
        known = {(str(u), pn) for u, ps in user_files.items() for pn, _, _ in ps}
        n = 0
        for ud in os.listdir(UPLOAD_BOTS_DIR):
            up = os.path.join(UPLOAD_BOTS_DIR, ud)
            if os.path.isdir(up):
                for pd in os.listdir(up):
                    full = os.path.join(up, pd)
                    if os.path.isdir(full) and (ud, pd) not in known:
                        shutil.rmtree(full, ignore_errors=True)
                        n += 1
        fx_log(admin, 'orphan_cleanup', '', str(n))
        fx_edit(call, f"🧹 Removed {n} orphan folder(s).")
        fx_tools_home(chat_id)
    elif action == 'zq':
        fx_zt_list(call, f"🛡 <b>Admins</b> ({len(admin_ids)})",
                   [(f"{'👑' if a == OWNER_ID else '🛡'} {fx_user_label(a)}", fx_cb('ap', a)) for a in sorted(admin_ids)])
    elif action == 'zm':
        global bot_locked
        bot_locked = not bot_locked
        fx_log(admin, 'maintenance', '', 'on' if bot_locked else 'off')
        fx_tools_home(call)
    elif action == 'zr2':
        bot.send_message(chat_id, fx_report_text(), parse_mode='HTML')


@fx_message_handler(commands=['admintools'])
def fx_cmd_admintools(message):
    if fx_guard_msg(message, admin_only=True):
        fx_tools_home(message.chat.id)


@fx_message_handler(commands=['redeem'])
def fx_cmd_redeem(message):
    if fx_guard_msg(message):
        parts = (message.text or '').split(maxsplit=1)
        if len(parts) > 1:
            message.text = parts[1]
            fx_redeem_do(message)
        else:
            fx_redeem_start(message.chat.id, message.from_user.id)


@fx_message_handler(commands=['support'])
def fx_cmd_support(message):
    if fx_guard_msg(message):
        fx_support_start(message.chat.id, message.from_user.id)


@fx_message_handler(commands=['referral'])
def fx_cmd_referral(message):
    if fx_guard_msg(message):
        fx_show_referral(message.chat.id, message.from_user.id)


# ───────────────────────── boot ─────────────────────────────────────────────
def fx_startup():
    """Call once after init_db()/load_data(). Safe to call more than once."""
    fx_init_tables()
    fx_load_settings()
    fx_load_buttons()
    fx_apply_custom_patterns()
    now = fx_iso()
    fx_exec("INSERT OR IGNORE INTO fx_profiles (user_id, username, full_name, first_seen, last_seen, msg_count) "
            "VALUES (?,?,?,?,?,0)", [(u, '', '', now, now) for u in list(active_users)], many=True)
    fx_spawn_loop('watchdog', 15, fx_watchdog_tick, 20)
    fx_spawn_loop('housekeeping', 300, lambda: (fx_backup_tick(), fx_report_tick(), fx_expiry_tick(), fx_create_gc()), 60)
    logger.info(f"🧩 Extension pack v{FX_VERSION} loaded.")


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v2.1 — PART 6 : ✍️ CREATE NEW FILE (paste-to-host)       ║
# ║  Upload File → "✍️ Create New File": send a file name, paste the code    ║
# ║  (long code that Telegram splits into several messages is joined back    ║
# ║  in order), review, and the file continues through the normal upload     ║
# ║  pipeline (project name → security scan → admin approval → run).         ║
# ╚══════════════════════════════════════════════════════════════════════════╝

FX_CREATE = {}                       # user_id -> state dict
FX_CREATE_LOCK = threading.RLock()
FX_CREATE_TTL = 20 * 60              # abandon a half-finished creation after 20 min
FX_CREATE_MAX_BYTES = 800 * 1024
FX_CREATE_EXT = ('.py', '.js')
FX_CREATE_QUIET = 5.0                # seconds of silence before the review card appears
FX_CREATE_SETTLE = 3.0               # 'Create' waits until no new part arrived for this long

FX_UPLOAD_PROMPT = (
    "📤 *Upload Your Project*\n\n"
    "Send one of the following:\n"
    "🐍 `.py` — Python script\n"
    "🟨 `.js` — Node.js script\n"
    "🗜️ `.zip` — Full project archive\n\n"
    "💻 *No file?* Tap *Only Bot Coding* — an editor opens inside the bot: file name on top, your code below.\n\n"
    "💡 _All projects support_ `requirements.txt` _&_ `package.json` _— deps auto-reinstall on restart._")


def fx_upload_markup():
    """-> (markup, app_ok). 💻 Only Bot Coding = Telegram Mini App; falls back to the chat paste flow."""
    m = types.InlineKeyboardMarkup()
    base = fx_public_url()
    app_ok = bool(base.startswith('https://') and fx_web_reachable(base))
    if app_ok:
        m.row(types.InlineKeyboardButton("💻 Only Bot Coding", web_app=types.WebAppInfo(url=f"{base}/fxapp")))
    else:
        m.row(fx_btn("✍️ Create New File", cb=fx_cb('n', 'start'), hint='success'))
    return m, app_ok


def fx_send_upload_prompt(chat_id, user_id):
    m, app_ok = fx_upload_markup()
    text = FX_UPLOAD_PROMPT
    if not app_ok and user_id in admin_ids:
        text += ("\n\n🛠 _Admin:_ the *Only Bot Coding* editor needs your bot's public https address. "
                 "Send `/seturl https://your-app-address` once.")
    bot.send_message(chat_id, text, parse_mode='Markdown', reply_markup=m)


def fx_upload_precheck(user_id):
    """Returns an error string, or None when the user may start an upload."""
    if is_user_banned(user_id):
        return "🚫 You are banned from using this bot."
    if bot_locked and user_id not in admin_ids:
        return "🔒 Bot is locked — uploads are disabled right now."
    limit = get_user_file_limit(user_id)
    if get_user_file_count(user_id) >= limit:
        return f"⚠️ File limit ({get_user_file_count(user_id)}/{limit if limit != float('inf') else '∞'}) reached. Delete a project first."
    return None


# ───────────────────────── override the two upload entry points ─────────────
def upload_callback(call):                                   # noqa: F811 (override)
    user_id = call.from_user.id
    err = fx_upload_precheck(user_id)
    if err:
        bot.answer_callback_query(call.id, err, show_alert=True)
        return
    bot.answer_callback_query(call.id)
    fx_send_upload_prompt(call.message.chat.id, user_id)


def _fx_logic_upload_file(message):
    err = fx_upload_precheck(message.from_user.id)
    if err:
        bot.reply_to(message, err)
        return
    fx_send_upload_prompt(message.chat.id, message.from_user.id)


BUTTON_TEXT_TO_LOGIC["📤 Upload File"] = _fx_logic_upload_file


# ───────────────────────── helpers ──────────────────────────────────────────
def fx_create_clean(text):
    """Undo the usual copy/paste damage."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    for ch in ('\u200b', '\u200c', '\u200d', '\ufeff', '\u2060'):
        text = text.replace(ch, '')
    return text.replace('\u00a0', ' ')


def _fx_err_line(code):
    """1-based line of the first Python syntax error, or None when the code compiles."""
    try:
        compile(code, 'file', 'exec')
        return None
    except SyntaxError as e:
        return e.lineno or 1
    except Exception:
        return 1


def _fx_indent_candidates(lines, b):
    """Plausible indents for line b (whose leading spaces Telegram removed), best guess first."""
    prev = [len(l) - len(l.lstrip()) for l in reversed(lines[max(0, b - 80):b]) if l.strip()]
    diffs = [abs(x - y) for x, y in zip(prev, prev[1:]) if x != y]
    unit = max(set(diffs), key=diffs.count) if diffs else 4
    unit = unit if 1 <= unit <= 8 else 4
    cands = []
    if prev:
        before = next((l for l in reversed(lines[:b]) if l.strip()), '')
        if before.rstrip().endswith(':'):
            cands.append(prev[0] + unit)
        cands.append(prev[0])
    cands += prev + [0] + [x + unit for x in prev[:4]]
    seen, out = set(), []
    for c in cands:
        if c not in seen and c >= 0:
            seen.add(c)
            out.append(c)
    return out[:12]


def fx_fix_boundary_indents(code, bounds, budget=8.0):
    """Telegram strips the leading spaces of the first line of every split message.
    Put them back: try plausible indents at the part starts and keep the one that lets
    Python parse furthest. Returns (code, lines_fixed, uncertain) where `uncertain` counts the
    spots where more than one indent gave a valid program (a guess was made)."""
    if not bounds or len(code) > 300_000:
        return code, 0, 0
    lines = code.split('\n')
    deadline = time.time() + budget
    fixed = uncertain = 0
    tried = set()
    while time.time() < deadline:
        err = _fx_err_line(code)
        if err is None:
            break
        e0 = err - 1                                              # 0-based
        k = max([i for i, b in enumerate(bounds) if b <= e0] or [-1])
        order = ([k] if k >= 0 else []) + ([k - 1] if k >= 1 else [])
        progress = False
        for bi in order:
            b = bounds[bi]
            if b in tried or b >= len(lines) or not lines[b].strip():
                continue
            tried.add(b)
            stripped = lines[b].lstrip()
            base = len(lines[b]) - len(stripped)
            scores = {}
            for ind in [base] + [c for c in _fx_indent_candidates(lines, b) if c != base]:
                lines[b] = ' ' * ind + stripped
                e = _fx_err_line("\n".join(lines))
                scores[ind] = 10 ** 9 if e is None else e
            best = max(scores.values())
            winners = [ind for ind, sc in scores.items() if sc == best]   # insertion order = preference order
            lines[b] = ' ' * winners[0] + stripped
            code = "\n".join(lines)
            if best > e0 + 1:
                fixed += 1
                uncertain += 1 if len(winners) > 1 else 0
                progress = True
                break
        if not progress:
            break
    return "\n".join(lines), fixed, uncertain


def fx_create_repair(code, name, bounds=None):
    """Fix damage caused by copy/paste. Returns (code, [notes])."""
    notes = []
    if not name.lower().endswith('.py'):
        return code, notes
    fixed = re.sub(r'(?m)^([ \t]*)if[ \t]+name[ \t]*==[ \t]*(["\'])main\2[ \t]*:',
                   r'\1if __name__ == \2__main__\2:', code)
    if fixed != code:
        notes.append("<code>if name == \"main\"</code> → <code>if __name__ == \"__main__\"</code> (underscores were lost while copying)")
        code = fixed
    fixed = re.sub(r'(?m)^([ \t]*)def[ \t]+init\(self', r'\1def __init__(self', code)
    fixed = re.sub(r'\bsuper\(\)\.init\(', 'super().__init__(', fixed)
    if fixed != code:
        notes.append("<code>init</code> → <code>__init__</code>")
        code = fixed
    err = _fx_err_line(code)
    if err is not None and any(c in code for c in '\u201c\u201d\u2018\u2019'):
        fixed = code.replace('\u201c', '"').replace('\u201d', '"').replace('\u2018', "'").replace('\u2019', "'")
        e2 = _fx_err_line(fixed)
        if e2 is None or e2 > err:
            notes.append("curly “smart quotes” → straight quotes")
            code = fixed
    if bounds and _fx_err_line(code) is not None:
        code, n, unsure = fx_fix_boundary_indents(code, bounds)
        if n:
            notes.append(f"restored the indentation Telegram removed at {n} split point(s)"
                         + (f" — <b>{unsure} of them are best guesses</b>, please check with 👁 Preview" if unsure else ""))
    return code, notes


def fx_create_name_ok(raw):
    """-> (clean_name | None, error | None)"""
    name = fx_clean_filename(re.sub(r'\s+', '_', (raw or '').strip()))
    if not name:
        return None, "That name has no usable characters."
    ext = os.path.splitext(name)[1].lower()
    if ext not in FX_CREATE_EXT:
        return None, "The name must end with <code>.py</code> or <code>.js</code> — e.g. <code>bot.py</code> or <code>index.js</code>."
    if len(os.path.splitext(name)[0]) < 1:
        return None, "Name is too short."
    return name, None


def fx_create_join(st):
    """Parts in message order -> (joined text, 0-based line numbers where each later part starts)."""
    parts = sorted(st['parts'], key=lambda t: t[0])           # restore message order
    texts = [fx_create_clean(p[1]) for p in parts]
    bounds, n = [], 0
    for i, t in enumerate(texts):
        if i:
            bounds.append(n)
        n += t.count('\n') + 1
    return "\n".join(texts), bounds


def fx_create_text(st):
    return fx_create_join(st)[0]


def fx_create_final(st):
    """Joined + cleaned + repaired code and the list of repairs made."""
    text, bounds = fx_create_join(st)
    return fx_create_repair(text, st['name'], bounds)


def fx_create_expired(st):
    return time.time() - st['ts'] > FX_CREATE_TTL


def fx_create_cancel(user_id):
    with FX_CREATE_LOCK:
        st = FX_CREATE.pop(user_id, None)
    if st and st.get('timer'):
        st['timer'].cancel()


def fx_python_syntax_error(code):
    try:
        compile(code, 'file', 'exec')
        return None
    except SyntaxError as e:
        return f"line {e.lineno}: {e.msg}"
    except ValueError as e:
        return str(e)


# ───────────────────────── step 1 : start / name ────────────────────────────
@fx_message_handler(commands=['newfile'])
def fx_cmd_newfile(message):
    if fx_guard_msg(message):
        fx_create_begin(message.chat.id, message.from_user.id)


def fx_create_begin(chat_id, user_id):
    err = fx_upload_precheck(user_id)
    if err:
        bot.send_message(chat_id, err)
        return
    if user_id not in active_users:
        bot.send_message(chat_id, "👋 Please run /start first to register.")
        return
    fx_create_cancel(user_id)
    with FX_CREATE_LOCK:
        FX_CREATE[user_id] = {'stage': 'name', 'chat': chat_id, 'name': None, 'parts': [], 'ts': time.time(),
                              'timer': None, 'card': None, 'force': False}
    m = types.InlineKeyboardMarkup()
    m.row(fx_btn("❌ Cancel", cb=fx_cb('n', 'cancel'), hint='danger'))
    bot.send_message(chat_id,
                     "✍️ <b>Create New File — Step 1 of 2</b>\n\nSend the <b>file name</b> including the extension.\n"
                     "Examples: <code>bot.py</code> · <code>main.py</code> · <code>index.js</code>",
                     parse_mode='HTML', reply_markup=m)


# ───────────────────────── step 2 : receive code (any number of messages) ───
def _fx_create_active(message):
    try:
        st = FX_CREATE.get(message.from_user.id)
        if not st or message.chat.type != 'private' or not message.text:
            return False
        if message.text.startswith('/') or message.text in BUTTON_TEXT_TO_LOGIC:
            return False
        if fx_create_expired(st):
            FX_CREATE.pop(message.from_user.id, None)
            return False
        return True
    except Exception:
        return False


@fx_message_handler(func=_fx_create_active, content_types=['text'])
def fx_create_receive(message):
    uid = message.from_user.id
    with FX_CREATE_LOCK:
        st = FX_CREATE.get(uid)
        if not st:
            return
        st['ts'] = time.time()
        stage = st['stage']
    if stage == 'name':
        name, err = fx_create_name_ok(message.text)
        if err:
            bot.reply_to(message, f"⚠️ {err}\nSend another name, or tap Cancel.", parse_mode='HTML')
            return
        with FX_CREATE_LOCK:
            st['name'], st['stage'] = name, 'code'
        m = types.InlineKeyboardMarkup()
        link = fx_web_link(uid, message.chat.id, name)
        if link:
            m.row(types.InlineKeyboardButton("🌐 Open Web Editor (best for long code)", url=link))
        m.row(fx_btn("❌ Cancel", cb=fx_cb('n', 'cancel'), hint='danger'))
        note = ""
        if not link and uid in admin_ids:
            note = "\n🛠 <i>Admin: set the bot's public URL with <code>/seturl https://your-app.example</code> to enable the web editor.</i>"
        bot.reply_to(message,
                     f"✅ File name: <code>{h(name)}</code>\n\n✍️ <b>Step 2 of 2</b> — now <b>paste your code</b>."
                     + note + "\n"
                     "• Long code is fine: Telegram splits anything over 4096 characters into several messages and I join them in order — but on a slow connection that can take a while.\n"
                     "• 📎 You can also just send a <code>.py</code> / <code>.js</code> / <code>.txt</code> file here.\n"
                     "• When you stop sending, I'll show a review card — tap <b>Create</b> only after all parts arrived.",
                     parse_mode='HTML', reply_markup=m)
        return
    # stage == 'code'
    with FX_CREATE_LOCK:
        size = sum(len(p[1].encode('utf-8')) for p in st['parts']) + len(message.text.encode('utf-8'))
        if size > FX_CREATE_MAX_BYTES:
            too_big = True
        else:
            too_big = False
            if all(p[0] != message.message_id for p in st['parts']):
                st['parts'].append((message.message_id, message.text))
            st['last_part'] = time.time()
            st['force'] = False
            if st.get('timer'):
                st['timer'].cancel()
            t = threading.Timer(FX_CREATE_QUIET, fx_create_review, args=(uid,))
            t.daemon = True
            st['timer'] = t
            t.start()
    if too_big:
        bot.reply_to(message, f"⚠️ Code is larger than {FX_CREATE_MAX_BYTES // 1024} KB. Please upload it as a file instead.")


def fx_create_review(uid, syntax_note=None):
    """Show (or refresh) the review card with line / size stats."""
    with FX_CREATE_LOCK:
        st = FX_CREATE.get(uid)
        if not st or not st['parts']:
            return
        code, repairs = fx_create_final(st)
        chat, old_card, name = st['chat'], st.get('card'), st['name']
    lines = code.count('\n') + 1
    is_py = name.lower().endswith('.py')
    err = fx_python_syntax_error(code) if is_py else None
    text = (f"📄 <b>{h(name)}</b> — review\n──────────────────────\n"
            f"📏 {lines} lines · {fx_fmt_bytes(len(code.encode('utf-8')))} · {len(st['parts'])} message(s)\n"
            f"🔤 Starts with: <code>{h(code.strip()[:60].splitlines()[0] if code.strip() else '')}</code>\n"
            f"🔚 Ends with: <code>{h(code.strip()[-60:].splitlines()[-1] if code.strip() else '')}</code>\n")
    for note in repairs:
        text += f"🔧 Auto-fixed: {note}\n"
    link = None
    if err:
        err_line = _fx_err_line(code) or 0
        link = fx_web_link(uid, chat, name, code=code, jump=err_line, msg=f"Python found a problem — {err}")
        text += (f"\n⚠️ <b>This code will not run</b> — {h(err)}\n"
                 "<i>Why: Telegram cuts the spaces at the start of some lines when a long code is pasted. "
                 "Don't host it like this.</i>\n"
                 + ("👉 Tap <b>Fix in Web Editor</b> — your code is already there and the problem line is selected."
                    if link else "👉 Send the code as a <code>.py</code> file instead."))
    elif is_py:
        text += "\n✅ Python syntax looks valid."
    m = types.InlineKeyboardMarkup(row_width=2)
    if link:
        m.row(types.InlineKeyboardButton("🌐 Fix in Web Editor", url=link))
    m.row(fx_btn("⚠️ Create Anyway" if err else "✅ Create & Host", cb=fx_cb('n', 'go'), hint='danger' if err else 'success'))
    m.row(fx_btn("➕ Send More", cb=fx_cb('n', 'more')), fx_btn("🗑 Clear Code", cb=fx_cb('n', 'clear')))
    m.row(fx_btn("👁 Preview", cb=fx_cb('n', 'view')), fx_btn("❌ Cancel", cb=fx_cb('n', 'cancel'), hint='danger'))
    if old_card:
        try:
            bot.delete_message(chat, old_card)
        except Exception:
            pass
    try:
        sent = bot.send_message(chat, text, parse_mode='HTML', reply_markup=m)
        with FX_CREATE_LOCK:
            if uid in FX_CREATE:
                FX_CREATE[uid]['card'] = sent.message_id
    except Exception as e:
        logger.error(f"create-file review card failed: {e}")


# ───────────────────────── step 3 : buttons ─────────────────────────────────
@fx_callback_handler('fx:n:')
def fx_cb_create(call):
    if not fx_guard_call(call):
        return
    uid = call.from_user.id
    chat = call.message.chat.id
    action, p = fx_parse(call.data)
    act = p[0] if p else ''
    if act == 'start':
        fx_answer(call)
        fx_create_begin(chat, uid)
        return
    with FX_CREATE_LOCK:
        st = FX_CREATE.get(uid)
    if not st:
        fx_answer(call, "This session expired. Tap Upload File → Create New File again.", True)
        return
    if act == 'cancel':
        fx_create_cancel(uid)
        fx_answer(call, "Cancelled.")
        fx_edit(call, "❌ File creation cancelled.")
    elif act == 'more':
        fx_answer(call, "Send the next part of your code…")
    elif act == 'clear':
        with FX_CREATE_LOCK:
            st['parts'].clear()
        fx_answer(call, "Cleared. Paste the code again.")
        fx_edit(call, f"🗑 Code cleared. Paste the code for <code>{h(st['name'])}</code> again.")
    elif act == 'view':
        fx_answer(call)
        code = fx_create_final(st)[0]
        shown = code if len(code) <= 3300 else code[:1600] + "\n\n… ✂️ …\n\n" + code[-1600:]
        bot.send_message(chat, f"👁 <b>{h(st['name'])}</b>\n<pre>{h(shown)}</pre>", parse_mode='HTML')
    elif act == 'go':
        fx_answer(call)
        fx_create_finish(call, uid, st)


def fx_create_finish(call, uid, st):
    chat = call.message.chat.id
    waited = 0.0
    while time.time() - st.get('last_part', 0) < FX_CREATE_SETTLE and waited < 25:   # parts still arriving
        if waited == 0:
            fx_answer(call, "⏳ Still receiving the last parts…")
        time.sleep(0.5)
        waited += 0.5
    code = fx_create_final(st)[0].strip('\n')
    if not code.strip():
        fx_answer(call, "No code received yet.", True)
        return
    name = st['name']
    fx_create_cancel(uid)
    try:
        fx_edit(call, f"✅ <b>{h(name)}</b> created ({fx_fmt_bytes(len(code.encode('utf-8')))}).")
    except Exception:
        pass
    fx_create_submit(uid, chat, name, (code + "\n").encode('utf-8'))


def fx_create_submit(uid, chat, name, content):
    """Common exit for chat-paste, file-in-flow and web-editor: hand over to the ORIGINAL upload pipeline."""
    err = fx_upload_precheck(uid)
    if err:
        bot.send_message(chat, err)
        return False
    if uid != OWNER_ID:                                   # tell the owner, like a normal upload does
        try:
            buf = _fx_io.BytesIO(content)
            buf.name = name
            bot.send_document(OWNER_ID, buf, caption=f"✍️ Pasted file `{name}` from `{uid}`", parse_mode='Markdown')
        except Exception as e:
            logger.error(f"owner notify (create file) failed: {e}")
    pending_file_uploads[uid] = {'file_content': content, 'file_name': name,
                                 'file_ext': os.path.splitext(name)[1].lower(), 'project_name': None}
    fx_log(uid, 'create_file', name, f"{len(content)} bytes")
    ask = bot.send_message(
        chat,
        f"✅ `{name}` received ({fx_fmt_bytes(len(content))}).\n\n"
        "📁 *New Upload — Project Name*\n\n"
        "Give this upload a project name:\n"
        "• It will appear in your control panel\n"
        f"• Example: `{os.path.splitext(name)[0][:30]}`\n\n"
        "/cancel to abort.", parse_mode='Markdown')
    bot.register_next_step_handler(ask, process_upload_project_name)
    return True


# ───────────────────────── a file sent while in the flow = the code ─────────
def _fx_create_doc_active(message):
    try:
        st = FX_CREATE.get(message.from_user.id)
        return bool(st and message.chat.type == 'private' and message.document and not fx_create_expired(st))
    except Exception:
        return False


@fx_message_handler(func=_fx_create_doc_active, content_types=['document'])
def fx_create_receive_doc(message):
    uid = message.from_user.id
    doc = message.document
    ext = os.path.splitext(doc.file_name or '')[1].lower()
    st = FX_CREATE.get(uid)
    if ext not in ('.py', '.js', '.txt'):
        bot.reply_to(message, "⚠️ Send a <code>.py</code>, <code>.js</code> or <code>.txt</code> file, or paste the code.", parse_mode='HTML')
        return
    if doc.file_size and doc.file_size > FX_CREATE_MAX_BYTES:
        bot.reply_to(message, "⚠️ File is larger than 800 KB — use the normal Upload for big files.")
        return
    try:
        text = bot.download_file(bot.get_file(doc.file_id).file_path).decode('utf-8', errors='replace')
    except Exception as e:
        bot.reply_to(message, f"❌ Could not read the file: {h(e)}", parse_mode='HTML')
        return
    with FX_CREATE_LOCK:
        if st['stage'] == 'name':
            name, err = fx_create_name_ok(doc.file_name if ext != '.txt' else 'main.py')
            st['name'], st['stage'] = name or 'main.py', 'code'
        st['parts'] = [(message.message_id, text)]
        st['last_part'] = 0
        if st.get('timer'):
            st['timer'].cancel()
    fx_create_review(uid)


# ───────────────────────── housekeeping ─────────────────────────────────────
def fx_create_gc():
    for t, v in list(globals().get('FX_WEB', {}).items()):
        if v['exp'] < time.time():
            FX_WEB.pop(t, None)
    for uid, st in list(FX_CREATE.items()):
        if fx_create_expired(st):
            fx_create_cancel(uid)


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v2.2 — PART 7 : 🌐 WEB EDITOR (no message splitting)      ║
# ║  The bot's own Flask server serves a one-time editor page. The user      ║
# ║  pastes any amount of code, presses Submit, and the file enters the      ║
# ║  normal upload pipeline. Needs the bot's public URL (auto-detected from  ║
# ║  common hosts, or set with /seturl).                                     ║
# ╚══════════════════════════════════════════════════════════════════════════╝
from flask import request as _fx_request, Response as _fx_Response

FX_WEB = {}                       # token -> {uid, chat, name, exp}
FX_WEB_TTL = 30 * 60
app.config['MAX_CONTENT_LENGTH'] = 3 * 1024 * 1024
_FX_URL_ENVS = ('PUBLIC_URL', 'APP_URL', 'RENDER_EXTERNAL_URL', 'KOYEB_PUBLIC_DOMAIN', 'RAILWAY_PUBLIC_DOMAIN',
                'RAILWAY_STATIC_URL', 'REPLIT_DEV_DOMAIN', 'SPACE_HOST', 'CODESPACE_URL')


def fx_public_url():
    """Saved /seturl value first, then whatever the hosting platform exposes."""
    url = (fx_get('public_url', '') or '').strip()
    if not url:
        for env in _FX_URL_ENVS:
            if os.environ.get(env):
                url = os.environ[env].strip()
                break
    if not url and os.environ.get('FLY_APP_NAME'):
        url = f"{os.environ['FLY_APP_NAME']}.fly.dev"
    if not url and os.environ.get('HEROKU_APP_NAME'):
        url = f"{os.environ['HEROKU_APP_NAME']}.herokuapp.com"
    if not url:
        return ''
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    return url.rstrip('/')


_FX_REACH = {}


def fx_web_reachable(base):
    """Ask our own public address for /fxping. The button is only shown when this works."""
    ts, ok = _FX_REACH.get(base, (0, False))
    if time.time() - ts < (600 if ok else 90):
        return ok
    try:
        r = requests.get(base + '/fxping', timeout=6)
        ok = r.status_code == 200 and 'fx-ok' in r.text
    except Exception as e:
        logger.warning(f"web editor URL {base} not reachable: {e}")
        ok = False
    _FX_REACH[base] = (time.time(), ok)
    return ok


def fx_web_link(uid, chat, name, code='', jump=0, msg=''):
    base = fx_public_url()
    if not base or not fx_web_reachable(base):
        return None
    for t, v in list(FX_WEB.items()):                      # one live link per user
        if v['uid'] == uid or v['exp'] < time.time():
            FX_WEB.pop(t, None)
    token = _fx_secrets.token_urlsafe(24)
    FX_WEB[token] = {'uid': uid, 'chat': chat, 'name': name, 'exp': time.time() + FX_WEB_TTL,
                     'code': code, 'jump': jump, 'msg': msg}
    return f"{base}/fxedit/{token}"


@app.route('/fxping')
def fx_ping():
    return 'fx-ok'



_FX_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Create file</title><style>
:root{color-scheme:dark;--bg:#0f1419;--card:#18202a;--line:#2a3644;--fg:#e6edf3;--mut:#8b98a5;--ok:#2ea043;--bad:#f85149;--acc:#2f81f7}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;padding:14px 16px 90px}
.wrap{max-width:900px;margin:0 auto}h1{font-size:19px;margin:6px 0 2px}p.s{color:var(--mut);margin:0 0 14px;font-size:13px}
label{display:block;font-size:12px;color:var(--mut);margin:12px 0 5px;text-transform:uppercase;letter-spacing:.04em}
input[type=text]{width:100%;background:var(--card);border:1px solid var(--line);border-radius:10px;color:var(--fg);padding:12px;font:16px ui-monospace,monospace}
textarea{width:100%;min-height:58vh;background:var(--card);border:1px solid var(--line);border-radius:10px;color:var(--fg);padding:12px;
font:13px/1.5 ui-monospace,Menlo,Consolas,monospace;white-space:pre;overflow:auto;tab-size:4;resize:vertical}
input:focus,textarea:focus{outline:2px solid var(--acc);border-color:transparent}
.bar{position:fixed;left:0;right:0;bottom:0;background:#0f1419ee;border-top:1px solid var(--line);padding:10px 16px calc(10px + env(safe-area-inset-bottom));
display:flex;gap:10px;align-items:center;justify-content:space-between}
.bar .st{color:var(--mut);font-size:12px}button{border:0;border-radius:10px;padding:13px 20px;font:600 15px system-ui;color:#fff;background:var(--ok)}
button.w{background:#9e6a03}.err{background:#3a1d1d;border:1px solid var(--bad);color:#ffb4ae;padding:10px 12px;border-radius:10px;margin:10px 0;font-size:14px}
.ok{text-align:center;margin-top:18vh}.ok h1{font-size:24px}
</style></head><body><div class="wrap">%BODY%</div></body></html>"""


def _fx_form(token, name, code, error=None, jump=0):
    err = ""
    force = ""
    if error:
        err = f'<div class="err">⚠️ {_fx_html.escape(error)}</div>'
        force = '<button class="w" name="force" value="1">Create anyway</button>'
    body = f"""<h1>✍️ Create new file</h1><p class="s">Paste your whole code once — no message splitting. Indentation is kept exactly.</p>{err}
<form method="post" action="/fxedit/{_fx_html.escape(token)}" id="f">
<label>File name</label><input type="text" name="name" value="{_fx_html.escape(name)}" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false">
<label>Code</label><textarea name="code" id="c" wrap="off" placeholder="Paste your code here…" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false">{_fx_html.escape(code)}</textarea>
<div class="bar"><span class="st" id="n">0 lines</span><span>{force} <button type="submit" name="force" value="0">Create &amp; Host</button></span></div></form>
<script>var c=document.getElementById('c'),n=document.getElementById('n');
function u(){{var t=c.value;n.textContent=(t?t.split('\\n').length:0)+' lines · '+t.length+' chars'}}
c.addEventListener('input',u);u();
c.addEventListener('keydown',function(e){{if(e.key==='Tab'){{e.preventDefault();var s=c.selectionStart;c.value=c.value.slice(0,s)+'    '+c.value.slice(c.selectionEnd);c.selectionStart=c.selectionEnd=s+4;u()}}}});
var J={int(jump)};if(J>0){{var L=c.value.split('\n'),a=0;for(var i=0;i<J-1&&i<L.length;i++)a+=L[i].length+1;
var e=a+(L[J-1]||'').length;setTimeout(function(){{c.focus();c.setSelectionRange(a,e);c.scrollTop=Math.max(0,(J-4)*19.5)}},300)}}
document.getElementById('f').addEventListener('submit',function(){{var b=this.querySelectorAll('button');for(var i=0;i<b.length;i++)b[i].style.opacity=.5}});</script>"""
    return _FX_PAGE.replace('%BODY%', body)


def _fx_msg_page(title, text):
    return _FX_PAGE.replace('%BODY%', f'<div class="ok"><h1>{title}</h1><p class="s">{text}</p></div>')


def _fx_resp(html_text, code=200):
    return _fx_Response(html_text, status=code, mimetype='text/html', headers={'Cache-Control': 'no-store',
                                                                               'X-Robots-Tag': 'noindex'})


@app.route('/fxedit/<token>', methods=['GET', 'POST'])
def fx_web_editor(token):
    info = FX_WEB.get(token)
    if not info or info['exp'] < time.time():
        FX_WEB.pop(token, None)
        return _fx_resp(_fx_msg_page("🔒 Link expired", "Go back to Telegram and start <b>Create New File</b> again."), 410)
    if _fx_request.method == 'GET':
        return _fx_resp(_fx_form(token, info['name'], info.get('code', ''), info.get('msg') or None, info.get('jump', 0)))
    name_raw = (_fx_request.form.get('name') or info['name']).strip()
    code = _fx_request.form.get('code') or ''
    force = _fx_request.form.get('force') == '1'
    name, nerr = fx_create_name_ok(name_raw)
    if nerr:
        return _fx_resp(_fx_form(token, name_raw, code, re.sub(r'<[^>]+>', '', nerr)))
    code = fx_create_clean(code)
    if not code.strip():
        return _fx_resp(_fx_form(token, name, code, "The code box is empty."))
    if len(code.encode('utf-8')) > 2 * 1024 * 1024:
        return _fx_resp(_fx_form(token, name, '', "Code is larger than 2 MB — upload it as a file in Telegram instead."))
    code, repairs = fx_create_repair(code, name)
    if name.lower().endswith('.py') and not force:
        err = fx_python_syntax_error(code)
        if err:
            return _fx_resp(_fx_form(token, name, code, f"Python found a problem — {err}. Fix it, or press “Create anyway”.",
                                     _fx_err_line(code) or 0))
    FX_WEB.pop(token, None)                                   # one-time use
    fx_create_cancel(info['uid'])                             # drop any half-finished chat paste
    content = (code.strip('\n') + "\n").encode('utf-8')
    threading.Thread(target=fx_create_submit, args=(info['uid'], info['chat'], name, content), daemon=True).start()
    return _fx_resp(_fx_msg_page("✅ Sent to the bot", "Go back to <b>Telegram</b> and send the project name."))


# ───────────────────────── /seturl ──────────────────────────────────────────
@fx_message_handler(commands=['seturl'])
def fx_cmd_seturl(message):
    if not fx_guard_msg(message, admin_only=True):
        return
    parts = (message.text or '').split(maxsplit=1)
    if len(parts) > 1:
        val = parts[1].strip()
        if val.lower() in ('off', 'none', 'reset'):
            fx_set('public_url', '')
        elif re.fullmatch(r'(https?://)?[\w.\-]+(:\d+)?(/[\w\-./]*)?', val):
            fx_set('public_url', val)
        else:
            bot.reply_to(message, "⚠️ That doesn't look like a URL. Example: <code>/seturl https://mybot.onrender.com</code>",
                         parse_mode='HTML')
            return
        fx_log(message.from_user.id, 'seturl', val[:60])
    cur = fx_public_url()
    bot.reply_to(message,
                 f"🌐 <b>Web editor URL</b>: {('<code>' + h(cur) + '</code>') if cur else '<i>not set</i>'}\n\n"
                 "Use the address where <b>this bot's server</b> is reachable from the internet (https).\n"
                 "<code>/seturl https://your-app.example</code> · <code>/seturl off</code> to reset.",
                 parse_mode='HTML')


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  EXTENSION PACK v3.0 — PART 8 : 💻 "ONLY BOT CODING" MINI APP             ║
# ║  Upload File → 💻 Only Bot Coding opens a Telegram Mini App inside the   ║
# ║  bot: file name on top, code editor below (GitHub "new file" style).     ║
# ║  Submit goes straight to the normal upload pipeline. The user is         ║
# ║  identified by Telegram's signed initData, so no tokens / links needed.  ║
# ╚══════════════════════════════════════════════════════════════════════════╝
import hmac as _fx_hmac
import hashlib as _fx_hashlib
from urllib.parse import parse_qsl as _fx_parse_qsl


def fx_verify_init_data(init_data, max_age=24 * 3600):
    """Validate Telegram WebApp initData (HMAC-SHA256 with the bot token). -> user dict or None."""
    try:
        pairs = dict(_fx_parse_qsl(init_data or '', keep_blank_values=True))
        got = pairs.pop('hash', None)
        if not got:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = _fx_hmac.new(b"WebAppData", TOKEN.encode(), _fx_hashlib.sha256).digest()
        calc = _fx_hmac.new(secret, check.encode(), _fx_hashlib.sha256).hexdigest()
        if not _fx_hmac.compare_digest(calc, got):
            return None
        if time.time() - int(pairs.get('auth_date', '0')) > max_age:
            return None
        return _fx_json.loads(pairs['user'])
    except Exception:
        return None


def _fx_json_resp(obj, code=200):
    return _fx_Response(_fx_json.dumps(obj), status=code, mimetype='application/json',
                        headers={'Cache-Control': 'no-store'})


_FX_APP_PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<title>Only Bot Coding</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{color-scheme:light dark;--bg:#fff;--fg:#1f2328;--mut:#636c76;--line:#d0d7de;--card:#f6f8fa;--ok:#1f883d;--okh:#1a7f37;--bad:#cf222e;--acc:#0969da;--gut:#8c959f}
@media(prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--mut:#8d96a0;--line:#30363d;--card:#161b22;--ok:#238636;--okh:#2ea043;--bad:#f85149;--acc:#4493f8;--gut:#6e7681}}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 -apple-system,Segoe UI,Roboto,sans-serif;display:flex;flex-direction:column;padding:10px 12px calc(10px + env(safe-area-inset-bottom))}
.top{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px}
.repo{color:var(--acc);font-weight:600;font-size:17px}.sl{color:var(--mut);font-size:20px}
#name{flex:1;min-width:150px;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:8px 10px;font:16px ui-monospace,Menlo,monospace}
#name:focus,#code:focus{outline:2px solid var(--acc);outline-offset:-1px}
.in{color:var(--mut);font-size:14px}.in b{background:#ddf4ff;color:#0969da;border-radius:6px;padding:2px 7px;font:13px ui-monospace,monospace}
@media(prefers-color-scheme:dark){.in b{background:#388bfd22;color:#58a6ff}}
.btns{display:flex;gap:8px;margin-bottom:10px}
button{font:600 14px inherit;font-family:inherit;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:6px;padding:9px 14px}
button.pri{background:var(--ok);border-color:transparent;color:#fff}button.pri:active{background:var(--okh)}button:disabled{opacity:.45}
.card{flex:1;min-height:0;display:flex;flex-direction:column;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.bar{display:flex;gap:8px;align-items:center;background:var(--card);border-bottom:1px solid var(--line);padding:8px;flex-wrap:wrap}
.tab{border:1px solid var(--line);background:var(--bg);border-radius:6px;padding:6px 14px;font-weight:600}
select{background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:6px 8px;font-size:13px}
.st{margin-left:auto;color:var(--mut);font-size:12px}
.msg{display:none;margin:0;padding:9px 12px;font-size:13px;border-bottom:1px solid var(--line)}
.msg.err{display:block;background:#ffebe9;color:#a40e26}.msg.okk{display:block;background:#dafbe1;color:#116329}
@media(prefers-color-scheme:dark){.msg.err{background:#da363333;color:#ffa198}.msg.okk{background:#2ea04333;color:#7ee787}}
.ed{flex:1;min-height:0;display:flex;position:relative}
#ln{margin:0;padding:10px 8px 10px 6px;min-width:44px;text-align:right;color:var(--gut);background:var(--card);border-right:1px solid var(--line);font:13px/20px ui-monospace,Menlo,monospace;overflow:hidden;user-select:none;white-space:pre}
#code{flex:1;border:0;resize:none;background:var(--bg);color:var(--fg);padding:10px;font:13px/20px ui-monospace,Menlo,Consolas,monospace;white-space:pre;overflow:auto;tab-size:4;width:100%;min-width:0}
</style></head><body>
<div class="top"><span class="repo">Bot Coding</span><span class="sl">/</span>
<input id="name" type="text" placeholder="Name your file... (bot.py)" value="__NAME__" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false">
<span class="in">in <b>new project</b></span></div>
<div class="btns"><button id="cancel">Cancel changes</button><button id="go" class="pri" disabled>Create &amp; Host</button></div>
<div class="card"><div class="bar"><span class="tab">Edit</span><button id="chk" style="padding:6px 12px">Check</button>
<select id="ind"><option value="4">Spaces: 4</option><option value="2">Spaces: 2</option></select>
<select id="wrap"><option value="off">No wrap</option><option value="soft">Soft wrap</option></select><span class="st" id="st">0 lines</span></div>
<div class="msg" id="msg"></div>
<div class="ed"><pre id="ln">1</pre><textarea id="code" placeholder="Enter file contents here" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" wrap="off"></textarea></div></div>
<script>
var tg=window.Telegram&&Telegram.WebApp,$=function(i){return document.getElementById(i)};
var c=$('code'),ln=$('ln'),nm=$('name'),go=$('go'),msg=$('msg'),force=false,busy=false,KEY='fxdraft';
if(tg){try{tg.ready();tg.expand();tg.enableClosingConfirmation&&tg.enableClosingConfirmation();tg.disableVerticalSwipes&&tg.disableVerticalSwipes()}catch(e){}}
function say(t,k){msg.className='msg '+(k||'');msg.textContent=t||''}
function upd(){var t=c.value,n=t?t.split('\n').length:1,s='';if($('wrap').value==='off'){for(var i=1;i<=n;i++)s+=i+'\n';ln.textContent=s;ln.style.display=''}else ln.style.display='none';
$('st').textContent=n+' lines · '+t.length+' chars';go.disabled=busy||!t.trim()||!nm.value.trim();
try{localStorage.setItem(KEY,JSON.stringify({n:nm.value,c:t}))}catch(e){}}
c.addEventListener('input',function(){force=false;say('');upd()});nm.addEventListener('input',upd);
c.addEventListener('scroll',function(){ln.scrollTop=c.scrollTop});
c.addEventListener('keydown',function(e){if(e.key==='Tab'){e.preventDefault();var s=c.selectionStart,p=' '.repeat(+$('ind').value);c.value=c.value.slice(0,s)+p+c.value.slice(c.selectionEnd);c.selectionStart=c.selectionEnd=s+p.length;upd()}});
$('wrap').onchange=function(){c.wrap=this.value==='off'?'off':'soft';c.style.whiteSpace=this.value==='off'?'pre':'pre-wrap';upd()};
try{var d=JSON.parse(localStorage.getItem(KEY)||'null');if(d&&d.c){c.value=d.c;if(!nm.value&&d.n)nm.value=d.n}}catch(e){}
function jump(L){var a=c.value.split('\n'),p=0;for(var i=0;i<L-1&&i<a.length;i++)p+=a[i].length+1;c.focus();c.setSelectionRange(p,p+(a[L-1]||'').length);c.scrollTop=Math.max(0,(L-4)*20)}
function post(check){if(busy)return;busy=true;upd();go.textContent=check?go.textContent:'Sending…';
fetch('/fxapp/submit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({initData:tg?tg.initData:'',name:nm.value,code:c.value,force:force,check:!!check})})
.then(function(r){return r.json()}).then(function(j){busy=false;go.textContent='Create & Host';upd();
 if(j.ok&&check){say(j.msg||'Looks good ✓','okk');return}
 if(j.ok){say('✅ Sent! Go back to the chat and send the project name.','okk');go.disabled=true;try{localStorage.removeItem(KEY)}catch(e){}
   tg&&tg.disableClosingConfirmation&&tg.disableClosingConfirmation();setTimeout(function(){tg&&tg.close()},900);return}
 say(j.error||'Something went wrong','err');if(j.line)jump(j.line);if(j.can_force){go.textContent='Create anyway';force=true}})
.catch(function(){busy=false;go.textContent='Create & Host';upd();say('No connection to the bot server. Try again.','err')})}
$('go').onclick=function(){post(false)};$('chk').onclick=function(){post(true)};
$('cancel').onclick=function(){try{localStorage.removeItem(KEY)}catch(e){}tg&&tg.disableClosingConfirmation&&tg.disableClosingConfirmation();tg?tg.close():history.back()};
upd();
</script></body></html>"""


@app.route('/fxapp')
def fx_app_page():
    name = _fx_html.escape(_fx_request.args.get('name', ''), quote=True)[:60]
    return _fx_resp(_FX_APP_PAGE.replace('__NAME__', name))


@app.route('/fxapp/submit', methods=['POST'])
def fx_app_submit():
    data = _fx_request.get_json(silent=True) or {}
    user = fx_verify_init_data(data.get('initData', ''))
    if not user:
        return _fx_json_resp({'ok': False, 'error': "Open this editor from the bot's 💻 Only Bot Coding button."}, 403)
    uid = int(user['id'])
    name, nerr = fx_create_name_ok(str(data.get('name') or ''))
    if nerr:
        return _fx_json_resp({'ok': False, 'error': re.sub(r'<[^>]+>', '', nerr)})
    code = fx_create_clean(str(data.get('code') or ''))
    if not code.strip():
        return _fx_json_resp({'ok': False, 'error': 'The code box is empty.'})
    if len(code.encode('utf-8')) > 2 * 1024 * 1024:
        return _fx_json_resp({'ok': False, 'error': 'Code is larger than 2 MB — upload it as a file instead.'})
    code, _ = fx_create_repair(code, name)
    err_line = _fx_err_line(code) if name.lower().endswith('.py') else None
    if err_line is not None:
        msg = fx_python_syntax_error(code) or 'syntax error'
        if data.get('check'):
            return _fx_json_resp({'ok': False, 'error': f"Python found a problem — {msg}", 'line': err_line})
        if not data.get('force'):
            return _fx_json_resp({'ok': False, 'error': f"Python found a problem — {msg}. Fix it, or press “Create anyway”.",
                                  'line': err_line, 'can_force': True})
    if data.get('check'):
        return _fx_json_resp({'ok': True, 'msg': f"Looks good ✓ — {code.count(chr(10)) + 1} lines"})
    pre = fx_upload_precheck(uid)
    if pre:
        return _fx_json_resp({'ok': False, 'error': pre})
    if uid not in active_users:
        return _fx_json_resp({'ok': False, 'error': 'Send /start to the bot first.'})
    fx_create_cancel(uid)
    content = (code.strip('\n') + "\n").encode('utf-8')
    threading.Thread(target=fx_create_submit, args=(uid, uid, name, content), daemon=True).start()
    return _fx_json_resp({'ok': True})


if __name__ == '__main__':
    def startup():
        """Initialize DB and load persisted data. Called once at startup."""
        init_db()
        load_data()
        fx_startup()   # extension pack

    logger.info("="*50 + "\n🤖 TG Bot Hoster Starting...\n" +
                f"🐍 Python: {sys.version.split()[0]}\n"
                f"🔧 Base Dir: {BASE_DIR}\n📁 Upload Dir: {UPLOAD_BOTS_DIR}\n"
                f"📊 Data Dir: {IROTECH_DIR}\n🔑 Owner ID: {OWNER_ID}\n"
                f"🛡️ Admins: {len(admin_ids)} | 🚫 Banned: {len(banned_users)}\n" + "="*50)
    startup()
    keep_alive()
    setup_command_menu()
    logger.info("🚀 Starting polling...")
    while True:
        try:
            bot.infinity_polling(logger_level=logging.INFO, timeout=60, long_polling_timeout=30)
        except requests.exceptions.ReadTimeout:
            logger.warning("Polling ReadTimeout. Restarting in 5s...")
            time.sleep(5)
        except requests.exceptions.ConnectionError as ce:
            logger.error(f"Polling ConnectionError: {ce}. Retrying in 15s...")
            time.sleep(15)
        except Exception as e:
            logger.critical(f"💥 Unrecoverable polling error: {e}", exc_info=True)
            logger.info("Restarting polling in 30s...")
            time.sleep(30)
        finally:
            logger.warning("Polling attempt finished. Will restart if in loop.")
            time.sleep(1)
