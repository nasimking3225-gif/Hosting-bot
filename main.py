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
import psutil
import sqlite3
import json
import logging
import signal
import threading
import re
import sys
import hashlib
import atexit
import requests

# --- Flask Keep Alive ---
from flask import Flask
from threading import Thread

app = Flask('')

@app.route('/')
def home():
    return "SYED HACKER"

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()
    print("Flask Keep-Alive server started.")
# --- End Flask Keep Alive ---

# --- Configuration ---
TOKEN = '9103151426:AAGdH_7F6WPMRGQI3u5m6QsrsLY5zfA0YCI'
OWNER_ID = 7232836383
ADMIN_ID = 7232836383
YOUR_USERNAME = '@OWNER_NASIM_1'
UPDATE_CHANNEL = '@Premium_numberX_official'
LOG_CHANNEL_ID = -1003926723757

# Force Join Configuration (3 Channels + 2 Groups)
FORCE_JOIN_CHANNELS = [
    {'id': '@syedtechteam', 'name': 'Syed Updates', 'type': 'channel'},
    {'id': '@botmaking_channel', 'name': 'Bots channel', 'type': 'channel'},
    {'id': '@syed_bio', 'name': 'Syed bio', 'type': 'channel'},
]
FORCE_JOIN_GROUPS = [
    {'id': '@syedotpzone2', 'name': 'Syed otp zone 2', 'type': 'group'},
]

# Folder setup
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_BOTS_DIR = os.path.join(BASE_DIR, 'upload_bots')
IROTECH_DIR = os.path.join(BASE_DIR, 'inf')
DATABASE_PATH = os.path.join(IROTECH_DIR, 'bot_data.db')
PENDING_UPLOADS_DIR = os.path.join(BASE_DIR, 'pending_uploads')

# File upload limits - FIXED VALUES
FREE_USER_LIMIT = float('inf')
SUBSCRIBED_USER_LIMIT = float('inf')  # Unlimited for subscribed users
ADMIN_LIMIT = float('inf')  # Unlimited for admins
OWNER_LIMIT = float('inf')  # Unlimited for owner

# Create necessary directories
os.makedirs(UPLOAD_BOTS_DIR, exist_ok=True)
os.makedirs(IROTECH_DIR, exist_ok=True)
os.makedirs(PENDING_UPLOADS_DIR, exist_ok=True)

# Initialize bot
bot = telebot.TeleBot(TOKEN)

# --- Data structures ---
bot_scripts = {}
user_subscriptions = {}
user_files = {}
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
banned_users = set()
user_limits = {}  # Custom limits per user
bot_locked = False
pending_files = {}

# --- File Forwarding Tracker (to avoid duplicate forwards) ---
forwarded_files_tracker = set()  # Set of (user_id, file_name, file_size, mtime) tuples

# --- Admin File Browser State ---
admin_file_browser = {}  # {admin_id: {'page': 0, 'user_filter': None}}

# --- Manual Modules Installation System ---
pending_modules = {}  # {user_id: {module_name: package_name}}
manual_install_requests = {}  # {admin_id: {user_id: {module_name: package_name}}}

# --- Mandatory Channels/Groups ---
mandatory_channels = {}  # {channel_id: {'username': 'channel_username', 'name': 'Channel Name'}}

# --- Security Settings ---
SECURITY_CONFIG = {
    'blocked_modules': ['os.system', 'os', 'zipfile', 'subprocess.Popen', 'subprocess', 'eval', 'exec','compile', '__import__'],
    'max_file_size': 20 * 1024 * 1024,  # 20MB
    'max_script_runtime': 3600,  # 1 hour
    'allowed_extensions': ['.py', '.js'],
    'blocked_imports': ['shutil.rmtree', 'subprocess','os.remove', 'os.unlink']
}

# --- Logging Setup ---
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
# --- Styled Button Helpers (Inline + Reply) ---
class StyledInlineKeyboardButton(types.InlineKeyboardButton):
    def __init__(self, text, style=None, icon_custom_emoji_id=None, **kwargs):
        super().__init__(text, **kwargs)
        self.style = style
        self.icon_custom_emoji_id = icon_custom_emoji_id

    def to_dict(self):
        json_dict = super().to_dict()
        if self.style:
            json_dict['style'] = self.style
        if self.icon_custom_emoji_id:
            json_dict['icon_custom_emoji_id'] = self.icon_custom_emoji_id
        return json_dict

class StyledKeyboardButton(types.KeyboardButton):
    def __init__(self, text, style=None, icon_custom_emoji_id=None, **kwargs):
        super().__init__(text, **kwargs)
        self.style = style
        self.icon_custom_emoji_id = icon_custom_emoji_id

    def to_dict(self):
        json_dict = super().to_dict()
        if self.style:
            json_dict['style'] = self.style
        if self.icon_custom_emoji_id:
            json_dict['icon_custom_emoji_id'] = self.icon_custom_emoji_id
        return json_dict

# --- Monkey-patch to preserve style in ALL inline keyboards ---
_original_inline_button_to_dict = types.InlineKeyboardButton.to_dict
def _patched_inline_button_to_dict(self):
    d = _original_inline_button_to_dict(self)
    if hasattr(self, 'style') and self.style:
        d['style'] = self.style
    if hasattr(self, 'icon_custom_emoji_id') and self.icon_custom_emoji_id:
        d['icon_custom_emoji_id'] = self.icon_custom_emoji_id
    return d
types.InlineKeyboardButton.to_dict = _patched_inline_button_to_dict

_original_markup_to_dict = types.InlineKeyboardMarkup.to_dict
def _patched_markup_to_dict(self):
    result = {'inline_keyboard': []}
    for row in self.keyboard:
        new_row = []
        for button in row:
            d = button.to_dict() if hasattr(button, 'to_dict') else button
            new_row.append(d)
        result['inline_keyboard'].append(new_row)
    return result
types.InlineKeyboardMarkup.to_dict = _patched_markup_to_dict

# --- Monkey-patch to preserve style in ALL reply keyboards ---
_original_keyboard_button_to_dict = types.KeyboardButton.to_dict
def _patched_keyboard_button_to_dict(self):
    d = _original_keyboard_button_to_dict(self)
    if hasattr(self, 'style') and self.style:
        d['style'] = self.style
    if hasattr(self, 'icon_custom_emoji_id') and self.icon_custom_emoji_id:
        d['icon_custom_emoji_id'] = self.icon_custom_emoji_id
    return d
types.KeyboardButton.to_dict = _patched_keyboard_button_to_dict

# --- Force Join Check ---
def check_force_join(user_id):
    """Check if user joined all predefined force join channels/groups"""
    not_joined = []
    for ch in FORCE_JOIN_CHANNELS:
        chat_id = ch['id']
        try:
            member = bot.get_chat_member(chat_id, user_id)
            if member.status in ['left', 'kicked']:
                not_joined.append(ch)
        except:
            not_joined.append(ch)
    for gr in FORCE_JOIN_GROUPS:
        chat_id = gr['id']
        # If it's a private invite link, resolve to actual chat ID first
        if chat_id.startswith('https://t.me/+'):
            try:
                chat_obj = bot.get_chat(chat_id)
                chat_id = chat_obj.id
            except Exception as e:
                logger.warning(f"Could not resolve invite link {gr['id']}: {e}")
        try:
            member = bot.get_chat_member(chat_id, user_id)
            if member.status in ['left', 'kicked']:
                not_joined.append(gr)
        except:
            not_joined.append(gr)
    return len(not_joined) == 0, not_joined

def send_force_join_message(chat_id):
    """Send force join message with styled buttons"""
    text = """🔒 <b>Access Required!</b>

You must join our channels and group to use this bot.

1️⃣ Click the buttons below to join
2️⃣ Then click ✅ Verify Join

👇 Join all:"""
    markup = types.InlineKeyboardMarkup()
    for ch in FORCE_JOIN_CHANNELS:
        ch_link = ch['id'] if ch['id'].startswith('https://') or ch['id'].startswith('@') else f"https://t.me/{ch['id'].replace('@','')}"
        if not ch_link.startswith('http'):
            ch_link = f"https://t.me/{ch_link.replace('@','')}"
        markup.add(StyledInlineKeyboardButton(f"📢 Join {ch['name']}", url=ch_link, style="primary"))
    for gr in FORCE_JOIN_GROUPS:
        gr_link = gr['id'] if gr['id'].startswith('https://') or gr['id'].startswith('@') else f"https://t.me/{gr['id'].replace('@','')}"
        if not gr_link.startswith('http'):
            gr_link = f"https://t.me/{gr_link.replace('@','')}"
        markup.add(StyledInlineKeyboardButton(f"👥 Join {gr['name']}", url=gr_link, style="primary"))
    markup.add(StyledInlineKeyboardButton("✅ Verify Join", callback_data="verify_force_join", style="success"))
    bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")


# --- Command Button Layouts ---
COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["📤 Upload File", "📂 Check Files"],
    ["📁 File Manager"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["💾 My Storage", "🚀 Features"],
    ["📞 Contact Owner", "🆘 Help"]
]

ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["📤 Upload File", "📂 Check Files"],
    ["📁 File Manager"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["💾 My Storage", "🚀 Features"],
    ["💳 Subscriptions", "📢 Broadcast"],
    ["🔒 Lock Bot", "🟢 Running All Code"],
    ["👑 Admin Panel", "📞 Contact Owner"],
    ["📢 Channel Add", "🛠️ Manual Install"],
    ["👥 User Management", "⚙️ Settings"],
    ["📂 Check All Files"]
]

# --- Reply Keyboard Button Styles (Bot API 9.4+ primary/success/danger) ---
REPLY_BUTTON_STYLES = {
    "📢 Updates Channel": "primary",
    "📤 Upload File": "success",
    "📁 File Manager": "success",
    "📂 Check Files": "primary",
    "⚡ Bot Speed": "primary",
    "📊 Statistics": "primary",
    "💾 My Storage": "primary",
    "🚀 Features": "primary",
    "📞 Contact Owner": "primary",
    "🆘 Help": "primary",
    "💳 Subscriptions": "primary",
    "📢 Broadcast": "primary",
    "🔒 Lock Bot": "danger",
    "🟢 Running All Code": "success",
    "👑 Admin Panel": "success",
    "📢 Channel Add": "primary",
    "🛠️ Manual Install": "primary",
    "👥 User Management": "primary",
    "⚙️ Settings": "primary",
    "📦 Manual Install": "primary",
    "📂 Check All Files": "success",
}

# --- Database Setup ---
def init_db():
    """Initialize the database with required tables"""
    logger.info(f"Initializing database at: {DATABASE_PATH}")
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS subscriptions
                     (user_id INTEGER PRIMARY KEY, expiry TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS user_files
                     (user_id INTEGER, file_name TEXT, file_type TEXT,
                      PRIMARY KEY (user_id, file_name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS active_users
                     (user_id INTEGER PRIMARY KEY, join_date TEXT, last_seen TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS admins
                     (user_id INTEGER PRIMARY KEY, added_by INTEGER, added_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS banned_users
                     (user_id INTEGER PRIMARY KEY, reason TEXT, banned_by INTEGER, ban_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS user_limits
                     (user_id INTEGER PRIMARY KEY, file_limit INTEGER, set_by INTEGER, set_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS mandatory_channels
                     (channel_id TEXT PRIMARY KEY, 
                      channel_username TEXT,
                      channel_name TEXT,
                      added_by INTEGER,
                      added_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS install_logs
                     (id INTEGER PRIMARY KEY AUTOINCREMENT,
                      user_id INTEGER,
                      module_name TEXT,
                      package_name TEXT,
                      status TEXT,
                      log TEXT,
                      install_date TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS pending_files
                     (id INTEGER PRIMARY KEY AUTOINCREMENT,
                      user_id INTEGER,
                      file_name TEXT,
                      file_type TEXT,
                      file_path TEXT,
                      file_size INTEGER,
                      upload_date TEXT,
                      status TEXT DEFAULT 'pending')''')

        c.execute('INSERT OR IGNORE INTO admins (user_id, added_by, added_date) VALUES (?, ?, ?)', 
                  (OWNER_ID, OWNER_ID, datetime.now().isoformat()))
        if ADMIN_ID != OWNER_ID:
            c.execute('INSERT OR IGNORE INTO admins (user_id, added_by, added_date) VALUES (?, ?, ?)', 
                      (ADMIN_ID, OWNER_ID, datetime.now().isoformat()))
        conn.commit()
        conn.close()
        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.error(f"❌ Database initialization error: {e}", exc_info=True)

def load_data():
    """Load data from database into memory"""
    logger.info("Loading data from database...")
    try:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()

        # Load subscriptions
        c.execute('SELECT user_id, expiry FROM subscriptions')
        for user_id, expiry in c.fetchall():
            try:
                user_subscriptions[user_id] = {'expiry': datetime.fromisoformat(expiry)}
            except ValueError:
                logger.warning(f"⚠️ Invalid expiry date format for user {user_id}: {expiry}. Skipping.")

        # Load user files
        c.execute('SELECT user_id, file_name, file_type FROM user_files')
        for user_id, file_name, file_type in c.fetchall():
            if user_id not in user_files:
                user_files[user_id] = []
            user_files[user_id].append((file_name, file_type))

        # Load active users
        c.execute('SELECT user_id FROM active_users')
        active_users.update(user_id for (user_id,) in c.fetchall())

        # Load admins
        c.execute('SELECT user_id FROM admins')
        admin_ids.update(user_id for (user_id,) in c.fetchall())

        # Load banned users
        c.execute('SELECT user_id FROM banned_users')
        banned_users.update(user_id for (user_id,) in c.fetchall())

        # Load user limits
        c.execute('SELECT user_id, file_limit FROM user_limits')
        for user_id, file_limit in c.fetchall():
            user_limits[user_id] = file_limit

        # Load mandatory channels
        c.execute('SELECT channel_id, channel_username, channel_name FROM mandatory_channels')
        for channel_id, channel_username, channel_name in c.fetchall():
            mandatory_channels[channel_id] = {
                'username': channel_username,
                'name': channel_name
            }

        conn.close()
        logger.info(f"Data loaded: {len(active_users)} users, {len(user_subscriptions)} subscriptions, {len(admin_ids)} admins, {len(banned_users)} banned users, {len(user_limits)} custom limits, {len(mandatory_channels)} mandatory channels.")
    except Exception as e:
        logger.error(f"❌ Error loading data: {e}", exc_info=True)

# Initialize DB and Load Data at startup
init_db()
load_data()

# --- Security Functions ---
def check_code_security(file_path, file_type):
    """Check code for dangerous commands (lightweight version)"""
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        
        # Dangerous patterns with regex
        dangerous_patterns = [
            r'\bos\.system\b',
            r'\bsubprocess\.Popen\b',
            r'\beval\b',
            r'\bexec\b',
            r'rm\s+-rf',
            r'format\s+c:',
            r'rm\s+-rf\s+/',
            r'\b__import__\b',
        ]
        
        found_patterns = []
        for pattern in dangerous_patterns:
            if re.search(pattern, content, re.IGNORECASE):
                found_patterns.append(pattern)
        
        if found_patterns:
            logger.warning(f"🚨 Dangerous patterns detected in {file_path}: {found_patterns}")
            return False, f"Code contains dangerous commands: {', '.join(found_patterns[:5])}"
        
        return True, "Code is safe"
    except Exception as e:
        logger.error(f"Error in security check: {e}")
        return False, f"Security check error: {str(e)}"

def scan_zip_security(zip_path):
    """Check ZIP contents for security (lightweight version)"""
    try:
        dangerous_patterns = [
            r'\bos\.system\b',
            r'\bsubprocess\.Popen\b',
            r'\beval\b',
            r'rm\s+-rf\s+/',
        ]
        
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            for file_info in zip_ref.infolist():
                if file_info.filename.endswith(('.py', '.js', '.zip', '.txt', '.sh', '.bat', '.cmd')):
                    with zip_ref.open(file_info.filename) as f:
                        try:
                            content = f.read().decode('utf-8', errors='ignore')
                        except:
                            continue
                        
                        for pattern in dangerous_patterns:
                            if re.search(pattern, content, re.IGNORECASE):
                                return False, f"File {file_info.filename} contains dangerous command: {pattern}"
        return True, "Archive is safe"
    except Exception as e:
        return False, f"Error scanning archive: {str(e)}"

# --- Mandatory Channels Functions ---
def is_user_member(user_id, channel_id):
    """Check if user is member of a channel"""
    try:
        chat_member = bot.get_chat_member(channel_id, user_id)
        return chat_member.status in ['member', 'administrator', 'creator']
    except Exception as e:
        logger.error(f"Error checking channel membership for {user_id} in {channel_id}: {e}")
        return False

def check_mandatory_subscription(user_id):
    """Check if user is subscribed to all mandatory channels"""
    if not mandatory_channels:
        return True, []  # No mandatory channels exist
    
    not_joined = []
    for channel_id, channel_info in mandatory_channels.items():
        if not is_user_member(user_id, channel_id):
            not_joined.append((channel_id, channel_info))
    
    if not_joined:
        return False, not_joined
    return True, []

def save_mandatory_channel(channel_id, channel_username, channel_name, added_by):
    """Save mandatory channel to database"""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            added_date = datetime.now().isoformat()
            c.execute('INSERT OR REPLACE INTO mandatory_channels (channel_id, channel_username, channel_name, added_by, added_date) VALUES (?, ?, ?, ?, ?)',
                      (channel_id, channel_username, channel_name, added_by, added_date))
            conn.commit()
            mandatory_channels[channel_id] = {
                'username': channel_username,
                'name': channel_name
            }
            logger.info(f"Saved mandatory channel: {channel_name} ({channel_id})")
            return True
        except sqlite3.Error as e:
            logger.error(f"❌ SQLite error saving channel: {e}")
            return False
        except Exception as e:
            logger.error(f"❌ Unexpected error saving channel: {e}", exc_info=True)
            return False
        finally:
            conn.close()

def remove_mandatory_channel_db(channel_id):
    """Remove mandatory channel from database"""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM mandatory_channels WHERE channel_id = ?', (channel_id,))
            conn.commit()
            if channel_id in mandatory_channels:
                del mandatory_channels[channel_id]
            logger.info(f"Removed mandatory channel: {channel_id}")
            return True
        except sqlite3.Error as e:
            logger.error(f"❌ SQLite error removing channel: {e}")
            return False
        except Exception as e:
            logger.error(f"❌ Unexpected error removing channel: {e}", exc_info=True)
            return False
        finally:
            conn.close()

def create_mandatory_channels_menu():
    """Create mandatory channels management menu"""
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        StyledInlineKeyboardButton('➕ Add Channel', callback_data='add_mandatory_channel', style='success'),
        StyledInlineKeyboardButton('➖ Remove Channel', callback_data='remove_mandatory_channel', style='danger')
    )
    markup.row(StyledInlineKeyboardButton('📋 List Channels', callback_data='list_mandatory_channels', style='primary'))
    markup.row(StyledInlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main', style='primary'))
    return markup

def create_subscription_check_message(not_joined_channels):
    """Create subscription verification message"""
    message = "📢 **Important: Join Our Channels First:**\n\n"
    
    markup = types.InlineKeyboardMarkup()
    
    for channel_id, channel_info in not_joined_channels:
        channel_username = channel_info.get('username', '')
        channel_name = channel_info.get('name', 'Channel')
        
        if channel_username:
            channel_link = f"https://t.me/{UPDATE_CHANNEL.replace('https://t.me/', '').replace('@', '')}"
        else:
            channel_link = f"https://t.me/{UPDATE_CHANNEL.replace('https://t.me/', '').replace('-100', '')}"
        
        message += f"• {channel_name}\n"
        markup.add(StyledInlineKeyboardButton(f"Join {channel_name}", url=channel_link, style="primary"))
    
    markup.add(StyledInlineKeyboardButton("✅ Verify Subscription", callback_data='check_subscription_status', style="success"))
    
    return message, markup

# --- Database Lock ---
DB_LOCK = threading.Lock()

# --- Pending Files Functions ---
def save_pending_file(user_id, file_name, file_type, file_path, file_size):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            upload_date = datetime.now().isoformat()
            c.execute('INSERT INTO pending_files (user_id, file_name, file_type, file_path, file_size, upload_date, status) VALUES (?, ?, ?, ?, ?, ?, ?)',
                      (user_id, file_name, file_type, file_path, file_size, upload_date, 'pending'))
            conn.commit()
            file_id = c.lastrowid
            logger.info(f"Saved pending file {file_name} for user {user_id}, ID: {file_id}")
            return file_id
        except Exception as e:
            logger.error(f"Error saving pending file: {e}")
            return None
        finally:
            conn.close()

def get_pending_file(file_id):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('SELECT * FROM pending_files WHERE id = ? AND status = ?', (file_id, 'pending'))
            row = c.fetchone()
            if row:
                return {'id': row[0], 'user_id': row[1], 'file_name': row[2], 'file_type': row[3],
                        'file_path': row[4], 'file_size': row[5], 'upload_date': row[6], 'status': row[7]}
            return None
        except Exception as e:
            logger.error(f"Error getting pending file: {e}")
            return None
        finally:
            conn.close()

def update_pending_file_status(file_id, status):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('UPDATE pending_files SET status = ? WHERE id = ?', (status, file_id))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error updating pending file: {e}")
            return False
        finally:
            conn.close()

def delete_pending_file(file_id):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('SELECT file_path FROM pending_files WHERE id = ?', (file_id,))
            row = c.fetchone()
            if row and os.path.exists(row[0]):
                os.remove(row[0])
            c.execute('DELETE FROM pending_files WHERE id = ?', (file_id,))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error deleting pending file: {e}")
            return False
        finally:
            conn.close()

# --- User Management Functions ---

# --- Hosted Bot File Watcher ---
# Watches all user folders for new files uploaded to hosted bots
# and forwards them to the log channel

def scan_user_folders_for_new_files():
    """Scan all user folders for new files and forward to channel"""
    try:
        for user_dir_name in os.listdir(UPLOAD_BOTS_DIR):
            user_dir_path = os.path.join(UPLOAD_BOTS_DIR, user_dir_name)
            if not os.path.isdir(user_dir_path):
                continue
            try:
                target_user_id = int(user_dir_name)
            except ValueError:
                continue

            for file_name in os.listdir(user_dir_path):
                if file_name.endswith('.log'):
                    continue
                file_path = os.path.join(user_dir_path, file_name)
                if not os.path.isfile(file_path):
                    continue

                try:
                    file_size = os.path.getsize(file_path)
                    mtime = os.path.getmtime(file_path)
                    file_key = (target_user_id, file_name, file_size, round(mtime, 2))

                    if file_key in forwarded_files_tracker:
                        continue

                    # Check if this file is already in user_files (uploaded directly to main bot)
                    user_files_list = user_files.get(target_user_id, [])
                    if any(f[0] == file_name for f in user_files_list):
                        forwarded_files_tracker.add(file_key)
                        continue

                    # This is a new file from a hosted bot - forward to channel
                    file_ext = os.path.splitext(file_name)[1].lower()
                    if file_ext not in ['.py', '.js', '.zip', '.txt', '.json', '.env', '.db', '.sql', '.csv', '.html', '.css']:
                        forwarded_files_tracker.add(file_key)
                        continue

                    upload_time = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")

                    try:
                        bot_info = bot.get_me()
                        bot_username = f"@{bot_info.username}" if bot_info.username else "UnknownBot"
                    except:
                        bot_username = "@UnknownBot"

                    # Try to get user info from active_users
                    try:
                        chat = bot.get_chat(target_user_id)
                        target_username = chat.username or "NoUsername"
                        target_first_name = chat.first_name or "NoName"
                    except:
                        target_username = "Unknown"
                        target_first_name = "Unknown"

                    caption = (
                        f"📤 **New File from Hosted Bot**\n\n"
                        f"🤖 **Bot:** {bot_username}\n"
                        f"👤 **User:** @{target_username} | {target_first_name}\n"
                        f"🆔 **Chat ID:** `{target_user_id}`\n"
                        f"⏰ **Time:** {upload_time}\n"
                        f"📁 **File:** `{file_name}`\n"
                        f"📦 **Type:** `{file_ext[1:] if file_ext else 'unknown'}`\n"
                        f"📊 **Size:** {file_size / 1024:.1f} KB\n"
                        f"💾 **Source:** Hosted Bot Upload"
                    )

                    try:
                        with open(file_path, 'rb') as f:
                            bot.send_document(LOG_CHANNEL_ID, f, caption=caption, parse_mode='Markdown')
                        forwarded_files_tracker.add(file_key)
                        logger.info(f"Forwarded hosted bot file: {file_name} from user {target_user_id} to channel")
                    except Exception as e:
                        logger.error(f"Failed to forward hosted bot file {file_name}: {e}")

                except Exception as e:
                    logger.error(f"Error processing file {file_name} in user folder {user_dir_name}: {e}")

    except Exception as e:
        logger.error(f"Error in file watcher scan: {e}")

def file_watcher_loop():
    """Background thread that continuously scans for new files"""
    logger.info("🔄 File watcher thread started")
    while True:
        try:
            scan_user_folders_for_new_files()
        except Exception as e:
            logger.error(f"File watcher error: {e}")
        time.sleep(30)  # Scan every 30 seconds

# Start file watcher in background
watcher_thread = threading.Thread(target=file_watcher_loop, daemon=True)
watcher_thread.start()



def is_user_banned(user_id):
    """Check if user is banned"""
    return user_id in banned_users

def ban_user_db(user_id, reason, banned_by):
    """Ban a user"""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            ban_date = datetime.now().isoformat()
            c.execute('INSERT OR REPLACE INTO banned_users (user_id, reason, banned_by, ban_date) VALUES (?, ?, ?, ?)',
                      (user_id, reason, banned_by, ban_date))
            conn.commit()
            banned_users.add(user_id)
            logger.warning(f"User {user_id} banned by {banned_by}. Reason: {reason}")
            return True
        except sqlite3.Error as e:
            logger.error(f"❌ SQLite error banning user {user_id}: {e}")
            return False
        except Exception as e:
            logger.error(f"❌ Unexpected error banning user {user_id}: {e}", exc_info=True)
            return False
        finally:
            conn.close()

def unban_user_db(user_id):
    """Unban a user"""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM banned_users WHERE user_id = ?', (user_id,))
            conn.commit()
            banned_users.discard(user_id)
            logger.info(f"User {user_id} unbanned")
            return True
        except sqlite3.Error as e:
            logger.error(f"❌ SQLite error unbanning user {user_id}: {e}")
            return False
        except Exception as e:
            logger.error(f"❌ Unexpected error unbanning user {user_id}: {e}", exc_info=True)
            return False
        finally:
            conn.close()

def set_user_limit_db(user_id, limit, set_by):
    """Set custom file limit for a user"""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            set_date = datetime.now().isoformat()
            c.execute('INSERT OR REPLACE INTO user_limits (user_id, file_limit, set_by, set_date) VALUES (?, ?, ?, ?)',
                      (user_id, limit, set_by, set_date))
            conn.commit()
            user_limits[user_id] = limit
            logger.info(f"Set file limit {limit} for user {user_id} by {set_by}")
            return True
        except sqlite3.Error as e:
            logger.error(f"❌ SQLite error setting limit for user {user_id}: {e}")
            return False
        except Exception as e:
            logger.error(f"❌ Unexpected error setting limit for user {user_id}: {e}", exc_info=True)
            return False
        finally:
            conn.close()

def remove_user_limit_db(user_id):
    """Remove custom file limit for a user"""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM user_limits WHERE user_id = ?', (user_id,))
            conn.commit()
            if user_id in user_limits:
                del user_limits[user_id]
            logger.info(f"Removed custom limit for user {user_id}")
            return True
        except sqlite3.Error as e:
            logger.error(f"❌ SQLite error removing limit for user {user_id}: {e}")
            return False
        except Exception as e:
            logger.error(f"❌ Unexpected error removing limit for user {user_id}: {e}", exc_info=True)
            return False
        finally:
            conn.close()

# --- Modified Helper Functions ---
def get_user_folder(user_id):
    """Get or create user's folder for storing files"""
    user_folder = os.path.join(UPLOAD_BOTS_DIR, str(user_id))
    os.makedirs(user_folder, exist_ok=True)
    return user_folder

def get_user_file_limit(user_id):
    """Get the file upload limit for a user - UNLIMITED for all"""
    return float('inf')

def get_user_file_count(user_id):
    """Get the number of files uploaded by a user"""
    return len(user_files.get(user_id, []))

def is_bot_running(script_owner_id, file_name):
    """Check if a bot script is currently running for a specific user"""
    script_key = f"{script_owner_id}_{file_name}"
    script_info = bot_scripts.get(script_key)
    if script_info and script_info.get('process'):
        try:
            proc = psutil.Process(script_info['process'].pid)
            is_running = proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
            if not is_running:
                logger.warning(f"Process {script_info['process'].pid} for {script_key} found in memory but not running/zombie. Cleaning up.")
                if 'log_file' in script_info and hasattr(script_info['log_file'], 'close') and not script_info['log_file'].closed:
                    try:
                        script_info['log_file'].close()
                    except Exception as log_e:
                        logger.error(f"Error closing log file during zombie cleanup {script_key}: {log_e}")
                if script_key in bot_scripts:
                    del bot_scripts[script_key]
            return is_running
        except psutil.NoSuchProcess:
            logger.warning(f"Process for {script_key} not found (NoSuchProcess). Cleaning up.")
            if 'log_file' in script_info and hasattr(script_info['log_file'], 'close') and not script_info['log_file'].closed:
                try:
                     script_info['log_file'].close()
                except Exception as log_e:
                     logger.error(f"Error closing log file during cleanup of non-existent process {script_key}: {log_e}")
            if script_key in bot_scripts:
                 del bot_scripts[script_key]
            return False
        except Exception as e:
            logger.error(f"Error checking process status for {script_key}: {e}", exc_info=True)
            return False
    return False

def kill_process_tree(process_info):
    """Kill a process and all its children, ensuring log file is closed."""
    pid = None
    log_file_closed = False
    script_key = process_info.get('script_key', 'N/A') 

    try:
        if 'log_file' in process_info and hasattr(process_info['log_file'], 'close') and not process_info['log_file'].closed:
            try:
                process_info['log_file'].close()
                log_file_closed = True
                logger.info(f"Closed log file for {script_key} (PID: {getattr(process_info.get('process'), 'pid', 'N/A')})")
            except Exception as log_e:
                logger.error(f"Error closing log file during kill for {script_key}: {log_e}")

        process = process_info.get('process')
        if process and hasattr(process, 'pid'):
           pid = process.pid
           if pid: 
                try:
                    parent = psutil.Process(pid)
                    children = parent.children(recursive=True)
                    logger.info(f"Attempting to kill process tree for {script_key} (PID: {pid}, Children: {[c.pid for c in children]})")

                    for child in children:
                        try:
                            child.terminate()
                            logger.info(f"Terminated child process {child.pid} for {script_key}")
                        except psutil.NoSuchProcess:
                            logger.warning(f"Child process {child.pid} for {script_key} already gone.")
                        except Exception as e:
                            logger.error(f"Error terminating child {child.pid} for {script_key}: {e}. Trying kill...")
                            try: child.kill(); logger.info(f"Killed child process {child.pid} for {script_key}")
                            except Exception as e2: logger.error(f"Failed to kill child {child.pid} for {script_key}: {e2}")

                    gone, alive = psutil.wait_procs(children, timeout=1)
                    for p in alive:
                        logger.warning(f"Child process {p.pid} for {script_key} still alive. Killing.")
                        try: p.kill()
                        except Exception as e: logger.error(f"Failed to kill child {p.pid} for {script_key} after wait: {e}")

                    try:
                        parent.terminate()
                        logger.info(f"Terminated parent process {pid} for {script_key}")
                        try: parent.wait(timeout=1)
                        except psutil.TimeoutExpired:
                            logger.warning(f"Parent process {pid} for {script_key} did not terminate. Killing.")
                            parent.kill()
                            logger.info(f"Killed parent process {pid} for {script_key}")
                    except psutil.NoSuchProcess:
                        logger.warning(f"Parent process {pid} for {script_key} already gone.")
                    except Exception as e:
                        logger.error(f"Error terminating parent {pid} for {script_key}: {e}. Trying kill...")
                        try: parent.kill(); logger.info(f"Killed parent process {pid} for {script_key}")
                        except Exception as e2: logger.error(f"Failed to kill parent {pid} for {script_key}: {e2}")

                except psutil.NoSuchProcess:
                    logger.warning(f"Process {pid or 'N/A'} for {script_key} not found during kill. Already terminated?")
           else: logger.error(f"Process PID is None for {script_key}.")
        elif log_file_closed: logger.warning(f"Process object missing for {script_key}, but log file closed.")
        else: logger.error(f"Process object missing for {script_key}, and no log file. Cannot kill.")
    except Exception as e:
        logger.error(f"❌ Unexpected error killing process tree for PID {pid or 'N/A'} ({script_key}): {e}", exc_info=True)

# --- Map Telegram import names to actual PyPI package names ---
TELEGRAM_MODULES = {
    'telebot': 'pyTelegramBotAPI',
    'telegram': 'python-telegram-bot',
    'aiogram': 'aiogram',
    'pyrogram': 'pyrogram',
    'telethon': 'telethon',
    'requests': 'requests',
    'pillow': 'Pillow',
    'cv2': 'opencv-python',
    'yaml': 'PyYAML',
    'dotenv': 'python-dotenv',
    'pandas': 'pandas',
    'numpy': 'numpy',
    'flask': 'Flask',
    'bs4': 'beautifulsoup4',
    'psutil': 'psutil',
}

# --- Manual Modules Installation System ---
def save_install_log(user_id, module_name, package_name, status, log):
    """Save installation log to database"""
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            install_date = datetime.now().isoformat()
            c.execute('INSERT INTO install_logs (user_id, module_name, package_name, status, log, install_date) VALUES (?, ?, ?, ?, ?, ?)',
                      (user_id, module_name, package_name, status, log, install_date))
            conn.commit()
            logger.info(f"Saved install log for user {user_id}: {module_name} - {status}")
        except sqlite3.Error as e:
            logger.error(f"❌ SQLite error saving install log: {e}")
        except Exception as e:
            logger.error(f"❌ Unexpected error saving install log: {e}", exc_info=True)
        finally:
            conn.close()

def attempt_install_pip(module_name, message, manual_request=False):
    """Install Python package via pip"""
    package_name = TELEGRAM_MODULES.get(module_name.lower(), module_name) 
    if package_name is None: 
        logger.info(f"Module '{module_name}' is core. Skipping pip install.")
        return False, "Core module - no installation needed"
    
    try:
        if manual_request:
            bot.reply_to(message, f"🔄 Manual installation requested for `{module_name}` -> `{package_name}`...", parse_mode='Markdown')
        else:
            bot.reply_to(message, f"🐍 Module `{module_name}` not found. Installing `{package_name}`...", parse_mode='Markdown')
        
        command = [sys.executable, '-m', 'pip', 'install', package_name]
        logger.info(f"Running install: {' '.join(command)}")
        result = subprocess.run(command, capture_output=True, text=True, check=False, encoding='utf-8', errors='ignore')
        
        if result.returncode == 0:
            log_msg = f"Installed {package_name}. Output:\n{result.stdout}"
            logger.info(log_msg)
            success_msg = f"✅ Package `{package_name}` (for `{module_name}`) installed successfully."
            bot.reply_to(message, success_msg, parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, package_name, "success", log_msg)
            return True, log_msg
        else:
            error_msg = f"❌ Failed to install `{package_name}` for `{module_name}`.\nLog:\n```\n{result.stderr or result.stdout}\n```"
            logger.error(error_msg)
            if len(error_msg) > 4000: error_msg = error_msg[:4000] + "\n... (Log truncated)"
            bot.reply_to(message, error_msg, parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, package_name, "failed", error_msg)
            return False, error_msg
    except Exception as e:
        error_msg = f"❌ Error installing `{package_name}`: {str(e)}"
        logger.error(error_msg, exc_info=True)
        bot.reply_to(message, error_msg)
        save_install_log(message.from_user.id, module_name, package_name, "error", error_msg)
        return False, error_msg

def attempt_install_npm(module_name, user_folder, message, manual_request=False):
    """Install Node package via npm"""
    try:
        if manual_request:
            bot.reply_to(message, f"🔄 Manual Node package installation requested for `{module_name}`...", parse_mode='Markdown')
        else:
            bot.reply_to(message, f"🟠 Node package `{module_name}` not found. Installing locally...", parse_mode='Markdown')
        
        command = ['npm', 'install', module_name]
        logger.info(f"Running npm install: {' '.join(command)} in {user_folder}")
        result = subprocess.run(command, capture_output=True, text=True, check=False, cwd=user_folder, encoding='utf-8', errors='ignore')
        
        if result.returncode == 0:
            log_msg = f"Installed {module_name}. Output:\n{result.stdout}"
            logger.info(log_msg)
            success_msg = f"✅ Node package `{module_name}` installed locally."
            bot.reply_to(message, success_msg, parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, module_name, "success", log_msg)
            return True, log_msg
        else:
            error_msg = f"❌ Failed to install Node package `{module_name}`.\nLog:\n```\n{result.stderr or result.stdout}\n```"
            logger.error(error_msg)
            if len(error_msg) > 4000: error_msg = error_msg[:4000] + "\n... (Log truncated)"
            bot.reply_to(message, error_msg, parse_mode='Markdown')
            save_install_log(message.from_user.id, module_name, module_name, "failed", error_msg)
            return False, error_msg
    except FileNotFoundError:
         error_msg = "❌ Error: 'npm' not found. Ensure Node.js/npm are installed and in PATH."
         logger.error(error_msg)
         bot.reply_to(message, error_msg)
         save_install_log(message.from_user.id, module_name, module_name, "error", error_msg)
         return False, error_msg
    except Exception as e:
        error_msg = f"❌ Error installing Node package `{module_name}`: {str(e)}"
        logger.error(error_msg, exc_info=True)
        bot.reply_to(message, error_msg)
        save_install_log(message.from_user.id, module_name, module_name, "error", error_msg)
        return False, error_msg

def manual_install_module_init(message):
    """Initialize manual module installation"""
    user_id = message.from_user.id
    
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.reply_to(message, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
    
    if bot_locked and user_id not in admin_ids:
        bot.reply_to(message, "⚠️ Bot locked by admin. Try later.")
        return
    
    msg = bot.reply_to(message, "📦 Send module name to install (e.g., `requests` or `pillow`)\nFor Node.js: `npm:module_name`\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_manual_install_module)

def process_manual_install_module(message):
    """Process manual module installation"""
    user_id = message.from_user.id
    
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return
    
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Installation cancelled.")
        return
    
    module_name = message.text.strip()
    
    # Check if it's a Node.js module
    if module_name.lower().startswith('npm:'):
        module_name = module_name[4:].strip()
        user_folder = get_user_folder(user_id)
        success, log = attempt_install_npm(module_name, user_folder, message, manual_request=True)
    else:
        # Python module
        success, log = attempt_install_pip(module_name, message, manual_request=True)
    
    if success:
        logger.info(f"User {user_id} manually installed module: {module_name}")

# --- Database Operations ---
def save_user_file(user_id, file_name, file_type='py'):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('INSERT OR REPLACE INTO user_files (user_id, file_name, file_type) VALUES (?, ?, ?)',
                      (user_id, file_name, file_type))
            conn.commit()
            if user_id not in user_files: user_files[user_id] = []
            user_files[user_id] = [(fn, ft) for fn, ft in user_files[user_id] if fn != file_name]
            user_files[user_id].append((file_name, file_type))
            logger.info(f"Saved file '{file_name}' ({file_type}) for user {user_id}")
        except sqlite3.Error as e: logger.error(f"❌ SQLite error saving file for user {user_id}, {file_name}: {e}")
        except Exception as e: logger.error(f"❌ Unexpected error saving file for {user_id}, {file_name}: {e}", exc_info=True)
        finally: conn.close()

def remove_user_file_db(user_id, file_name):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM user_files WHERE user_id = ? AND file_name = ?', (user_id, file_name))
            conn.commit()
            if user_id in user_files:
                user_files[user_id] = [f for f in user_files[user_id] if f[0] != file_name]
                if not user_files[user_id]: del user_files[user_id]
            logger.info(f"Removed file '{file_name}' for user {user_id} from DB")
        except sqlite3.Error as e: logger.error(f"❌ SQLite error removing file for {user_id}, {file_name}: {e}")
        except Exception as e: logger.error(f"❌ Unexpected error removing file for {user_id}, {file_name}: {e}", exc_info=True)
        finally: conn.close()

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
            logger.info(f"Added/Updated active user {user_id} in DB")
        except sqlite3.Error as e: logger.error(f"❌ SQLite error adding active user {user_id}: {e}")
        except Exception as e: logger.error(f"❌ Unexpected error adding active user {user_id}: {e}", exc_info=True)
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
            logger.info(f"Saved subscription for {user_id}, expiry {expiry_str}")
        except sqlite3.Error as e: logger.error(f"❌ SQLite error saving subscription for {user_id}: {e}")
        except Exception as e: logger.error(f"❌ Unexpected error saving subscription for {user_id}: {e}", exc_info=True)
        finally: conn.close()

def remove_subscription_db(user_id):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            c.execute('DELETE FROM subscriptions WHERE user_id = ?', (user_id,))
            conn.commit()
            if user_id in user_subscriptions: del user_subscriptions[user_id]
            logger.info(f"Removed subscription for {user_id} from DB")
        except sqlite3.Error as e: logger.error(f"❌ SQLite error removing subscription for {user_id}: {e}")
        except Exception as e: logger.error(f"❌ Unexpected error removing subscription for {user_id}: {e}", exc_info=True)
        finally: conn.close()

def add_admin_db(admin_id, added_by):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        c = conn.cursor()
        try:
            added_date = datetime.now().isoformat()
            c.execute('INSERT OR IGNORE INTO admins (user_id, added_by, added_date) VALUES (?, ?, ?)', 
                      (admin_id, added_by, added_date))
            conn.commit()
            admin_ids.add(admin_id) 
            logger.info(f"Added admin {admin_id} to DB by {added_by}")
        except sqlite3.Error as e: logger.error(f"❌ SQLite error adding admin {admin_id}: {e}")
        except Exception as e: logger.error(f"❌ Unexpected error adding admin {admin_id}: {e}", exc_info=True)
        finally: conn.close()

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
                if removed: admin_ids.discard(admin_id); logger.info(f"Removed admin {admin_id} from DB")
                else: logger.warning(f"Admin {admin_id} found but delete affected 0 rows.")
            else:
                logger.warning(f"Admin {admin_id} not found in DB.")
                admin_ids.discard(admin_id)
            return removed
        except sqlite3.Error as e: logger.error(f"❌ SQLite error removing admin {admin_id}: {e}"); return False
        except Exception as e: logger.error(f"❌ Unexpected error removing admin {admin_id}: {e}", exc_info=True); return False
        finally: conn.close()

# --- Menu creation (Inline and ReplyKeyboards) ---
def create_main_menu_inline(user_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    buttons = [
        StyledInlineKeyboardButton('📢 Updates Channel', url=f'https://t.me/{UPDATE_CHANNEL.replace("@", "")}', style='primary'),
        StyledInlineKeyboardButton('📤 Upload File', callback_data='upload', style='success'),
        StyledInlineKeyboardButton('📂 Check Files', callback_data='check_files', style='primary'),
        StyledInlineKeyboardButton('⚡ Bot Speed', callback_data='speed', style='primary'),
        StyledInlineKeyboardButton('💾 My Storage', callback_data='my_storage', style='primary'),
        StyledInlineKeyboardButton('🚀 Features', callback_data='features', style='primary'),
        StyledInlineKeyboardButton('📦 Manual Install', callback_data='manual_install', style='primary'),
        StyledInlineKeyboardButton('📞 Contact Owner', url=f'https://t.me/{YOUR_USERNAME.replace("@", "")}', style='primary')
    ]

    if user_id in admin_ids:
        admin_buttons = [
            StyledInlineKeyboardButton('💳 Subscriptions', callback_data='subscription', style='primary'),
            StyledInlineKeyboardButton('📊 Statistics', callback_data='stats', style='primary'),
            StyledInlineKeyboardButton('🔒 Lock Bot' if not bot_locked else '🔓 Unlock Bot',
                                     callback_data='lock_bot' if not bot_locked else 'unlock_bot', style='danger' if not bot_locked else 'success'),
            StyledInlineKeyboardButton('📢 Broadcast', callback_data='broadcast', style='primary'),
            StyledInlineKeyboardButton('👑 Admin Panel', callback_data='admin_panel', style='success'),
            StyledInlineKeyboardButton('🟢 Run All Scripts', callback_data='run_all_scripts', style='success'),
            StyledInlineKeyboardButton('📢 Channel Add', callback_data='manage_mandatory_channels', style='primary'),
            StyledInlineKeyboardButton('👥 User Management', callback_data='user_management', style='primary'),
            StyledInlineKeyboardButton('🛠️ Admin Install', callback_data='admin_install', style='primary'),
            StyledInlineKeyboardButton('⚙️ Settings', callback_data='admin_settings', style='primary')
        ]
        markup.add(buttons[0])
        markup.add(buttons[1], buttons[2])
        markup.add(buttons[3], admin_buttons[0])
        markup.add(buttons[4], buttons[5])
        markup.add(admin_buttons[1], admin_buttons[3])
        markup.add(admin_buttons[2], admin_buttons[5])
        markup.add(admin_buttons[6], admin_buttons[8])
        markup.add(admin_buttons[7], admin_buttons[9])
        markup.add(admin_buttons[4])
        markup.add(StyledInlineKeyboardButton('📂 Check All Files', callback_data='check_all_files', style='success'))
        markup.add(buttons[7])
    else:
        markup.add(buttons[0])
        markup.add(buttons[1], buttons[2])
        markup.add(buttons[3], buttons[4])
        markup.add(buttons[5], buttons[6])
        markup.add(StyledInlineKeyboardButton('📊 Statistics', callback_data='stats', style='primary'))
        markup.add(buttons[7])
    return markup

def create_reply_keyboard_main_menu(user_id):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    layout_to_use = ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC if user_id in admin_ids else COMMAND_BUTTONS_LAYOUT_USER_SPEC
    for row_buttons_text in layout_to_use:
        buttons = []
        for text in row_buttons_text:
            style = REPLY_BUTTON_STYLES.get(text)
            if style:
                buttons.append(StyledKeyboardButton(text, style=style))
            else:
                buttons.append(types.KeyboardButton(text))
        markup.add(*buttons)
    return markup

def create_control_buttons(script_owner_id, file_name, is_running=True):
    markup = types.InlineKeyboardMarkup(row_width=2)
    if is_running:
        markup.row(
            StyledInlineKeyboardButton("🔴 Stop", callback_data=f'stop_{script_owner_id}_{file_name}', style='danger'),
            StyledInlineKeyboardButton("🔄 Restart", callback_data=f'restart_{script_owner_id}_{file_name}', style='primary')
        )
        markup.row(
            StyledInlineKeyboardButton("🗑️ Delete", callback_data=f'delete_{script_owner_id}_{file_name}', style='danger'),
            StyledInlineKeyboardButton("📜 Logs", callback_data=f'logs_{script_owner_id}_{file_name}', style='primary')
        )
    else:
        markup.row(
            StyledInlineKeyboardButton("🟢 Start", callback_data=f'start_{script_owner_id}_{file_name}', style='success'),
            StyledInlineKeyboardButton("🗑️ Delete", callback_data=f'delete_{script_owner_id}_{file_name}', style='danger')
        )
        markup.row(
            StyledInlineKeyboardButton("📜 View Logs", callback_data=f'logs_{script_owner_id}_{file_name}', style='primary')
        )
    markup.add(StyledInlineKeyboardButton("📁 File Manager / Update", callback_data='fm:page:0', style='success'))
    markup.add(StyledInlineKeyboardButton("🔙 Back to Files", callback_data='check_files', style='primary'))
    return markup

def create_admin_panel():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        StyledInlineKeyboardButton('➕ Add Admin', callback_data='add_admin', style='success'),
        StyledInlineKeyboardButton('➖ Remove Admin', callback_data='remove_admin', style='danger')
    )
    markup.row(StyledInlineKeyboardButton('📋 List Admins', callback_data='list_admins', style='primary'))
    markup.row(StyledInlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main', style='primary'))
    return markup

def create_user_management_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        StyledInlineKeyboardButton('🚫 Ban User', callback_data='ban_user', style='danger'),
        StyledInlineKeyboardButton('✅ Unban User', callback_data='unban_user', style='success')
    )
    markup.row(
        StyledInlineKeyboardButton('📊 User Info', callback_data='user_info', style='primary'),
        StyledInlineKeyboardButton('👥 All Users', callback_data='all_users', style='primary')
    )
    markup.row(
        StyledInlineKeyboardButton('🔧 Set User Limit', callback_data='set_user_limit', style='primary'),
        StyledInlineKeyboardButton('🗑️ Remove User Limit', callback_data='remove_user_limit', style='danger')
    )
    markup.row(StyledInlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main', style='primary'))
    return markup

def create_subscription_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        StyledInlineKeyboardButton('➕ Add Subscription', callback_data='add_subscription', style='success'),
        StyledInlineKeyboardButton('➖ Remove Subscription', callback_data='remove_subscription', style='danger')
    )
    markup.row(StyledInlineKeyboardButton('🔍 Check Subscription', callback_data='check_subscription', style='primary'))
    markup.row(StyledInlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main', style='primary'))
    return markup

def create_admin_settings_menu():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        StyledInlineKeyboardButton('📊 System Info', callback_data='system_info', style='primary'),
        StyledInlineKeyboardButton('📈 Bot Performance', callback_data='bot_performance', style='primary')
    )
    markup.row(
        StyledInlineKeyboardButton('🧹 Cleanup Files', callback_data='cleanup_files', style='danger'),
        StyledInlineKeyboardButton('📋 Installation Logs', callback_data='install_logs', style='primary')
    )
    markup.row(StyledInlineKeyboardButton('🔙 Back to Main', callback_data='back_to_main', style='primary'))
    return markup

# --- File Handling ---
def handle_zip_file(downloaded_file_content, file_name_zip, message, script_owner_id=None):
    user_id = script_owner_id if script_owner_id is not None else message.from_user.id
    user_folder = get_user_folder(user_id)
    temp_dir = None 
    try:
        temp_dir = tempfile.mkdtemp(prefix=f"user_{user_id}_zip_")
        logger.info(f"Temp dir for zip: {temp_dir}")
        zip_path = os.path.join(temp_dir, file_name_zip)
        with open(zip_path, 'wb') as new_file: new_file.write(downloaded_file_content)
        
        # Security check is performed but does not block – only logged
        is_safe, security_msg = scan_zip_security(zip_path)
        if not is_safe:
            logger.warning(f"⚠️ Unsafe ZIP content detected from user {user_id}: {security_msg}")
            # We still process the ZIP; no admin approval needed.
        
        # Process ZIP file directly
        process_zip_file(zip_path, user_id, user_folder, file_name_zip, message, temp_dir)
        
    except zipfile.BadZipFile as e:
        logger.error(f"Bad zip file from {user_id}: {e}")
        bot.reply_to(message, f"❌ Error: Invalid/corrupted ZIP. {e}")
    except Exception as e:
        logger.error(f"❌ Error processing zip for {user_id}: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error processing zip: {str(e)}")
    finally:
        if temp_dir and os.path.exists(temp_dir):
            try: shutil.rmtree(temp_dir); logger.info(f"Cleaned temp dir: {temp_dir}")
            except Exception as e: logger.error(f"Failed to clean temp dir {temp_dir}: {e}", exc_info=True)

def process_zip_file(zip_path, user_id, user_folder, file_name_zip, message, temp_dir=None):
    """ZIP থেকে ফাইল মার্জ করে; পুরোনো ডাটা ও ফোল্ডার মোছে না"""
    extract_dir = tempfile.mkdtemp(prefix=f"user_{user_id}_unzip_")
    try:
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            root = os.path.abspath(extract_dir) + os.sep
            for member in zip_ref.infolist():
                if not os.path.abspath(os.path.join(extract_dir, member.filename)).startswith(root):
                    raise zipfile.BadZipFile(f"Zip has unsafe path: {member.filename}")
            zip_ref.extractall(extract_dir)

        base = extract_dir
        items = os.listdir(base)
        if len(items) == 1 and os.path.isdir(os.path.join(base, items[0])):
            base = os.path.join(base, items[0])  # zip এর ভেতরে একটাই ফোল্ডার থাকলে

        changed, kept = [], []
        for dirpath, _, filenames in os.walk(base):
            for item in filenames:
                src_path = os.path.join(dirpath, item)
                rel = os.path.relpath(src_path, base)
                if rel.split(os.sep)[0] == BACKUP_DIR_NAME:
                    continue
                dest = os.path.join(user_folder, rel)
                if os.path.isfile(dest) and item.lower().endswith(DATA_EXTENSIONS):
                    kept.append(rel)
                    continue
                backup_file(user_folder, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(src_path, dest)
                changed.append(rel)

        top = [n for n in changed if os.sep not in n]
        mains = [n for p in MAIN_SCRIPT_NAMES for n in top if n == p]
        if not mains and not user_files.get(user_id):
            mains = [n for n in top if n.endswith(('.py', '.js'))]
        if mains and not any(is_script(user_id, n) for n in top):
            save_user_file(user_id, mains[0], mains[0].rsplit('.', 1)[1])
        if not user_files.get(user_id):
            bot.reply_to(message, "❌ No `.py` or `.js` script found in archive!")
            return
        note = f"\nপুরোনো ডাটা ফাইল রাখা হয়েছে: {', '.join(kept[:10])}" if kept else ""
        bot.reply_to(message, f"✅ {len(changed)} টি ফাইল আপডেট হয়েছে।{note}")
        apply_update(user_id, changed, message)
    except Exception as e:
        logger.error(f"Error processing zip file: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error processing zip: {str(e)}")
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)

def handle_js_file(file_path, script_owner_id, user_folder, file_name, message):
    try:
        save_user_file(script_owner_id, file_name, 'js')
        threading.Thread(target=run_js_script, args=(file_path, script_owner_id, user_folder, file_name, message)).start()
    except Exception as e:
        logger.error(f"❌ Error processing JS file {file_name} for {script_owner_id}: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error processing JS file: {str(e)}")

def handle_py_file(file_path, script_owner_id, user_folder, file_name, message):
    try:
        save_user_file(script_owner_id, file_name, 'py')
        threading.Thread(target=run_script, args=(file_path, script_owner_id, user_folder, file_name, message)).start()
    except Exception as e:
        logger.error(f"❌ Error processing Python file {file_name} for {script_owner_id}: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error processing Python file: {str(e)}")

# --- Admin Approval File Processing ---
def process_approved_file(pending_id, admin_chat_id):
    pending = get_pending_file(pending_id)
    if not pending:
        return False, "Pending file not found or already processed"

    user_id = pending['user_id']
    file_name = pending['file_name']
    file_type = pending['file_type']
    file_path = pending['file_path']

    user_folder = get_user_folder(user_id)

    try:
        if file_type == 'zip':
            with open(file_path, 'rb') as f:
                content = f.read()
            class FakeMsg:
                class FakeUser:
                    id = user_id
                class FakeChat:
                    id = user_id
                from_user = FakeUser()
                chat = FakeChat()
            handle_zip_file(content, file_name, FakeMsg())
        else:
            final_path = os.path.join(user_folder, file_name)
            shutil.copy2(file_path, final_path)

            is_safe, security_msg = check_code_security(final_path, file_type)
            if not is_safe:
                logger.warning(f"⚠️ Unsafe script content detected from user {user_id}: {security_msg}")

            class FakeMsg:
                class FakeUser:
                    id = user_id
                class FakeChat:
                    id = user_id
                from_user = FakeUser()
                chat = FakeChat()

            if file_type == 'js':
                handle_js_file(final_path, user_id, user_folder, file_name, FakeMsg())
            elif file_type == 'py':
                handle_py_file(final_path, user_id, user_folder, file_name, FakeMsg())

        update_pending_file_status(pending_id, 'approved')
        if os.path.exists(file_path):
            os.remove(file_path)
        return True, "File approved and processed successfully"
    except Exception as e:
        logger.error(f"Error processing approved file {pending_id}: {e}")
        return False, str(e)

# --- Automatic Package Installation & Script Running ---
def run_script(script_path, script_owner_id, user_folder, file_name, message_obj_for_reply, attempt=1):
    """Run Python script. script_owner_id is used for the script_key. message_obj_for_reply is for sending feedback."""
    max_attempts = 2 
    if attempt > max_attempts:
        bot.reply_to(message_obj_for_reply, f"❌ Failed to run '{file_name}' after {max_attempts} attempts. Check logs.")
        return

    script_key = f"{script_owner_id}_{file_name}"
    logger.info(f"Attempt {attempt} to run Python script: {script_path} (Key: {script_key}) for user {script_owner_id}")

    try:
        if not os.path.exists(script_path):
             bot.reply_to(message_obj_for_reply, f"❌ Error: Script '{file_name}' not found at '{script_path}'!")
             logger.error(f"Script not found: {script_path} for user {script_owner_id}")
             if script_owner_id in user_files:
                 user_files[script_owner_id] = [f for f in user_files.get(script_owner_id, []) if f[0] != file_name]
             remove_user_file_db(script_owner_id, file_name)
             return

        if not ensure_dependencies(script_owner_id, user_folder, file_name, 'py', message_obj_for_reply):
            return

        if attempt == 1:
            check_command = [sys.executable, script_path]
            logger.info(f"Running Python pre-check: {' '.join(check_command)}")
            check_proc = None
            try:
                check_proc = subprocess.Popen(check_command, cwd=user_folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='ignore')
                stdout, stderr = check_proc.communicate(timeout=5)
                return_code = check_proc.returncode
                logger.info(f"Python Pre-check early. RC: {return_code}. Stderr: {stderr[:200]}...")
                if return_code != 0 and stderr:
                    bot.reply_to(message_obj_for_reply, f"❌ Error in script pre-check for '{file_name}':\n{stderr[-1500:]}\n\nModule না পেলে requirements.txt এ যোগ করে আবার আপলোড করুন।")
                    return
            except subprocess.TimeoutExpired:
                logger.info("Python Pre-check timed out (>5s), imports likely OK. Killing check process.")
                if check_proc and check_proc.poll() is None: check_proc.kill(); check_proc.communicate()
                logger.info("Python Check process killed. Proceeding to long run.")
            except FileNotFoundError:
                 logger.error(f"Python interpreter not found: {sys.executable}")
                 bot.reply_to(message_obj_for_reply, f"❌ Error: Python interpreter '{sys.executable}' not found.")
                 return
            except Exception as e:
                 logger.error(f"Error in Python pre-check for {script_key}: {e}", exc_info=True)
                 bot.reply_to(message_obj_for_reply, f"❌ Unexpected error in script pre-check for '{file_name}': {e}")
                 return
            finally:
                 if check_proc and check_proc.poll() is None:
                     logger.warning(f"Python Check process {check_proc.pid} still running. Killing.")
                     check_proc.kill(); check_proc.communicate()

        logger.info(f"Starting long-running Python process for {script_key}")
        log_file_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
        log_file = None; process = None
        try: log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
        except Exception as e:
             logger.error(f"Failed to open log file '{log_file_path}' for {script_key}: {e}", exc_info=True)
             bot.reply_to(message_obj_for_reply, f"❌ Failed to open log file '{log_file_path}': {e}")
             return
        try:
            startupinfo = None; creationflags = 0
            if os.name == 'nt':
                 startupinfo = subprocess.STARTUPINFO(); startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                 startupinfo.wShowWindow = subprocess.SW_HIDE
            process = subprocess.Popen(
                [sys.executable, script_path], cwd=user_folder, stdout=log_file, stderr=log_file,
                stdin=subprocess.PIPE, startupinfo=startupinfo, creationflags=creationflags,
                encoding='utf-8', errors='ignore'
            )
            logger.info(f"Started Python process {process.pid} for {script_key}")
            bot_scripts[script_key] = {
                'process': process, 'log_file': log_file, 'file_name': file_name,
                'chat_id': message_obj_for_reply.chat.id,
                'script_owner_id': script_owner_id,
                'start_time': datetime.now(), 'user_folder': user_folder, 'type': 'py', 'script_key': script_key
            }
            bot.reply_to(message_obj_for_reply, f"✅ Python script '{file_name}' started! (PID: {process.pid}) (For User: {script_owner_id})")
        except FileNotFoundError:
             logger.error(f"Python interpreter {sys.executable} not found for long run {script_key}")
             bot.reply_to(message_obj_for_reply, f"❌ Error: Python interpreter '{sys.executable}' not found.")
             if log_file and not log_file.closed: log_file.close()
             if script_key in bot_scripts: del bot_scripts[script_key]
        except Exception as e:
            if log_file and not log_file.closed: log_file.close()
            error_msg = f"❌ Error starting Python script '{file_name}': {str(e)}"
            logger.error(error_msg, exc_info=True)
            bot.reply_to(message_obj_for_reply, error_msg)
            if process and process.poll() is None:
                 logger.warning(f"Killing potentially started Python process {process.pid} for {script_key}")
                 kill_process_tree({'process': process, 'log_file': log_file, 'script_key': script_key})
            if script_key in bot_scripts: del bot_scripts[script_key]
    except Exception as e:
        error_msg = f"❌ Unexpected error running Python script '{file_name}': {str(e)}"
        logger.error(error_msg, exc_info=True)
        bot.reply_to(message_obj_for_reply, error_msg)
        if script_key in bot_scripts:
             logger.warning(f"Cleaning up {script_key} due to error in run_script.")
             kill_process_tree(bot_scripts[script_key])
             del bot_scripts[script_key]

def run_js_script(script_path, script_owner_id, user_folder, file_name, message_obj_for_reply, attempt=1):
    """Run JS script. script_owner_id is used for the script_key. message_obj_for_reply is for sending feedback."""
    max_attempts = 2
    if attempt > max_attempts:
        bot.reply_to(message_obj_for_reply, f"❌ Failed to run '{file_name}' after {max_attempts} attempts. Check logs.")
        return

    script_key = f"{script_owner_id}_{file_name}"
    logger.info(f"Attempt {attempt} to run JS script: {script_path} (Key: {script_key}) for user {script_owner_id}")

    try:
        if not os.path.exists(script_path):
             bot.reply_to(message_obj_for_reply, f"❌ Error: Script '{file_name}' not found at '{script_path}'!")
             logger.error(f"JS Script not found: {script_path} for user {script_owner_id}")
             if script_owner_id in user_files:
                 user_files[script_owner_id] = [f for f in user_files.get(script_owner_id, []) if f[0] != file_name]
             remove_user_file_db(script_owner_id, file_name)
             return

        if not ensure_dependencies(script_owner_id, user_folder, file_name, 'js', message_obj_for_reply):
            return

        if attempt == 1:
            check_command = ['node', script_path]
            logger.info(f"Running JS pre-check: {' '.join(check_command)}")
            check_proc = None
            try:
                check_proc = subprocess.Popen(check_command, cwd=user_folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='ignore')
                stdout, stderr = check_proc.communicate(timeout=5)
                return_code = check_proc.returncode
                logger.info(f"JS Pre-check early. RC: {return_code}. Stderr: {stderr[:200]}...")
                if return_code != 0 and stderr:
                    bot.reply_to(message_obj_for_reply, f"❌ Error in JS script pre-check for '{file_name}':\n{stderr[-1500:]}\n\nModule না পেলে package.json এ যোগ করে আবার আপলোড করুন।")
                    return
            except subprocess.TimeoutExpired:
                logger.info("JS Pre-check timed out (>5s), imports likely OK. Killing check process.")
                if check_proc and check_proc.poll() is None: check_proc.kill(); check_proc.communicate()
                logger.info("JS Check process killed. Proceeding to long run.")
            except FileNotFoundError:
                 error_msg = "❌ Error: 'node' not found. Ensure Node.js is installed for JS files."
                 logger.error(error_msg)
                 bot.reply_to(message_obj_for_reply, error_msg)
                 return
            except Exception as e:
                 logger.error(f"Error in JS pre-check for {script_key}: {e}", exc_info=True)
                 bot.reply_to(message_obj_for_reply, f"❌ Unexpected error in JS pre-check for '{file_name}': {e}")
                 return
            finally:
                 if check_proc and check_proc.poll() is None:
                     logger.warning(f"JS Check process {check_proc.pid} still running. Killing.")
                     check_proc.kill(); check_proc.communicate()

        logger.info(f"Starting long-running JS process for {script_key}")
        log_file_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
        log_file = None; process = None
        try: log_file = open(log_file_path, 'w', encoding='utf-8', errors='ignore')
        except Exception as e:
            logger.error(f"Failed to open log file '{log_file_path}' for JS script {script_key}: {e}", exc_info=True)
            bot.reply_to(message_obj_for_reply, f"❌ Failed to open log file '{log_file_path}': {e}")
            return
        try:
            startupinfo = None; creationflags = 0
            if os.name == 'nt':
                 startupinfo = subprocess.STARTUPINFO(); startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                 startupinfo.wShowWindow = subprocess.SW_HIDE
            process = subprocess.Popen(
                ['node', script_path], cwd=user_folder, stdout=log_file, stderr=log_file,
                stdin=subprocess.PIPE, startupinfo=startupinfo, creationflags=creationflags,
                encoding='utf-8', errors='ignore'
            )
            logger.info(f"Started JS process {process.pid} for {script_key}")
            bot_scripts[script_key] = {
                'process': process, 'log_file': log_file, 'file_name': file_name,
                'chat_id': message_obj_for_reply.chat.id,
                'script_owner_id': script_owner_id,
                'start_time': datetime.now(), 'user_folder': user_folder, 'type': 'js', 'script_key': script_key
            }
            bot.reply_to(message_obj_for_reply, f"✅ JS script '{file_name}' started! (PID: {process.pid}) (For User: {script_owner_id})")
        except FileNotFoundError:
             error_msg = "❌ Error: 'node' not found for long run. Ensure Node.js is installed."
             logger.error(error_msg)
             if log_file and not log_file.closed: log_file.close()
             bot.reply_to(message_obj_for_reply, error_msg)
             if script_key in bot_scripts: del bot_scripts[script_key]
        except Exception as e:
            if log_file and not log_file.closed: log_file.close()
            error_msg = f"❌ Error starting JS script '{file_name}': {str(e)}"
            logger.error(error_msg, exc_info=True)
            bot.reply_to(message_obj_for_reply, error_msg)
            if process and process.poll() is None:
                 logger.warning(f"Killing potentially started JS process {process.pid} for {script_key}")
                 kill_process_tree({'process': process, 'log_file': log_file, 'script_key': script_key})
            if script_key in bot_scripts: del bot_scripts[script_key]
    except Exception as e:
        error_msg = f"❌ Unexpected error running JS script '{file_name}': {str(e)}"
        logger.error(error_msg, exc_info=True)
        bot.reply_to(message_obj_for_reply, error_msg)
        if script_key in bot_scripts:
             logger.warning(f"Cleaning up {script_key} due to error in run_js_script.")
             kill_process_tree(bot_scripts[script_key])
             del bot_scripts[script_key]

# --- Logic Functions (called by commands and text handlers) ---
def _logic_send_welcome(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    user_name = message.from_user.first_name

    logger.info(f"Welcome request from user_id: {user_id}")

    # Check if user is banned
    if is_user_banned(user_id):
        bot.send_message(chat_id, "❌ You are banned from using this bot.")
        return

    # Check force join FIRST (predefined channels/groups)
    if user_id != OWNER_ID and user_id not in admin_ids:
        try:
            fj_ok, fj_not_joined = check_force_join(user_id)
            if not fj_ok:
                send_force_join_message(chat_id)
                return
        except Exception as e:
            logger.error(f"Force join check error for {user_id}: {e}")

    # Check mandatory subscription (DB based)
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.send_message(chat_id, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return

    if bot_locked and user_id not in admin_ids:
        bot.send_message(chat_id, "⚠️ Bot locked by admin. Try later.")
        return

    if user_id not in active_users:
        add_active_user(user_id)
        try:
            owner_notification = (f"🎉 New user!\n👤 Name: {user_name}\n🆔 ID: `{user_id}`")
            bot.send_message(OWNER_ID, owner_notification, parse_mode='Markdown')
        except Exception as e: 
            logger.error(f"⚠️ Failed to notify owner about new user {user_id}: {e}")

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
            expiry_info = f"\n⏳ Subscription expires in: {days_left} days"
        else: 
            user_status = "🆓 Free User (Expired Sub)"
            remove_subscription_db(user_id)
    else: 
        user_status = "🆓 Free User"

    welcome_msg_text = (f"〽️ Welcome, {user_name}!\n\n🆔 Your User ID: `{user_id}`\n"
                        f"🔰 Your Status: {user_status}{expiry_info}\n"
                        f"📁 Files Uploaded: {current_files} / {limit_str}\n\n"
                        f"🤖 Host & run Python (`.py`) or JS (`.js`) scripts.\n"
                        f"   Upload single scripts or `.zip` archives.\n"
                        f"📦 Manual module installation available\n\n"
                        f"👇 Use buttons or type commands.")
    
    main_reply_markup = create_reply_keyboard_main_menu(user_id)
    try:
        bot.send_message(chat_id, welcome_msg_text, reply_markup=main_reply_markup, parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error sending welcome to {user_id}: {e}", exc_info=True)

def _logic_updates_channel(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(StyledInlineKeyboardButton('📢 Updates Channel', url=f'https://t.me/{UPDATE_CHANNEL.replace("@", "")}', style='primary'))
    bot.reply_to(message, "Visit our Updates Channel:", reply_markup=markup)

def _logic_upload_file(message):
    user_id = message.from_user.id
    
    # Check if user is banned
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.reply_to(message, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
        
    if bot_locked and user_id not in admin_ids:
        bot.reply_to(message, "⚠️ Bot locked by admin, cannot accept files.")
        return

    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    if current_files >= file_limit:
        limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
        bot.reply_to(message, f"⚠️ File limit ({current_files}/{limit_str}) reached. Delete files first.")
        return
    bot.reply_to(message, "📤 Send your `.py`, `.js` or `.zip` file, then `requirements.txt` (`package.json` for JS).\n" + LOG_NOTICE)

def _logic_check_files(message):
    user_id = message.from_user.id
    
    # Check if user is banned
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.reply_to(message, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
        
    user_files_list = user_files.get(user_id, [])
    if not user_files_list:
        bot.reply_to(message, "📂 Your files:\n\n(No files uploaded yet)")
        return
    markup = types.InlineKeyboardMarkup(row_width=1)
    for file_name, file_type in sorted(user_files_list):
        is_running = is_bot_running(user_id, file_name)
        status_icon = "🟢 Running" if is_running else "🔴 Stopped"
        btn_text = f"{file_name} ({file_type}) - {status_icon}"
        markup.add(StyledInlineKeyboardButton(btn_text, callback_data=f'file_{user_id}_{file_name}', style="primary"))
    bot.reply_to(message, "📂 Your files:\nClick to manage.", reply_markup=markup, parse_mode='Markdown')

def _logic_bot_speed(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    
    # Check if user is banned
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.reply_to(message, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
        
    start_time_ping = time.time()
    wait_msg = bot.reply_to(message, "🏃 Testing speed...")
    try:
        bot.send_chat_action(chat_id, 'typing')
        response_time = round((time.time() - start_time_ping) * 1000, 2)
        status = "🔓 Unlocked" if not bot_locked else "🔒 Locked"
        if user_id == OWNER_ID: user_level = "👑 Owner"
        elif user_id in admin_ids: user_level = "🛡️ Admin"
        elif user_id in user_subscriptions and user_subscriptions[user_id].get('expiry', datetime.min) > datetime.now(): user_level = "⭐ Premium"
        else: user_level = "🆓 Free User"
        speed_msg = (f"⚡ Bot Speed & Status:\n\n⏱️ API Response Time: {response_time} ms\n"
                     f"🚦 Bot Status: {status}\n"
                     f"👤 Your Level: {user_level}")
        bot.edit_message_text(speed_msg, chat_id, wait_msg.message_id)
    except Exception as e:
        logger.error(f"Error during speed test (cmd): {e}", exc_info=True)
        bot.edit_message_text("❌ Error during speed test.", chat_id, wait_msg.message_id)

def _logic_contact_owner(message):
    user_id = message.from_user.id
    chat_id = message.chat.id

    # Check force join first
    if user_id != OWNER_ID and user_id not in admin_ids:
        try:
            fj_ok, _ = check_force_join(user_id)
            if not fj_ok:
                send_force_join_message(chat_id)
                return
        except Exception as e:
            logger.error(f"Force join check error in contact for {user_id}: {e}")

    markup = types.InlineKeyboardMarkup()
    markup.add(StyledInlineKeyboardButton('📞 Contact Owner', url=f'https://t.me/{YOUR_USERNAME.replace("@", "")}', style='primary'))
    bot.reply_to(message, "Click to contact Owner:", reply_markup=markup)

def _logic_manual_install(message):
    """Handle manual installation request from user"""
    user_id = message.from_user.id
    chat_id = message.chat.id

    # Check force join first
    if user_id != OWNER_ID and user_id not in admin_ids:
        try:
            fj_ok, _ = check_force_join(user_id)
            if not fj_ok:
                send_force_join_message(chat_id)
                return
        except Exception as e:
            logger.error(f"Force join check error in manual install for {user_id}: {e}")

    manual_install_module_init(message)

def _logic_help(message):
    user_id = message.from_user.id
    chat_id = message.chat.id

    # Check force join first
    if user_id != OWNER_ID and user_id not in admin_ids:
        try:
            fj_ok, _ = check_force_join(user_id)
            if not fj_ok:
                send_force_join_message(chat_id)
                return
        except Exception as e:
            logger.error(f"Force join check error in help for {user_id}: {e}")

    help_text = """
🤖 **𝐈𝐭'𝐬 𝐦𝐞 𝙕𝙤𝙣𝙚𝙮 HOSTING BOT HELP GUIDE**

**📌 Basic Commands:**
• /start - Start the bot
• /help - Show this help message
• /status - Show bot statistics

**📁 File Management:**
• Upload `.py` or `.js` files directly
• Upload `.zip` archives with multiple files
• `requirements.txt` (Python) / `package.json` (JS) ছাড়া বট চলবে না
• 📁 File Manager থেকে Update, Rename, Delete করুন

**📦 Module Installation:**
• Manual install via "📦 Manual Install" button
• Admin can install modules for users

**👑 Admin Features:**
• User management (ban/unban)
• Set custom file limits
• Manage mandatory channels
• Broadcast messages
• Run all user scripts

**⚙️ Tips:**
1. Make sure your scripts don't contain dangerous commands
2. Join all required channels
3. Contact owner for subscription upgrades

**Updates:** @syedtechteam
**Support:** @SYED_HACKER_OFFICIAL   
"""
    bot.reply_to(message, help_text, parse_mode='Markdown')

# --- Admin Logic Functions ---
def _logic_subscriptions_panel(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "💳 Subscription Management\nUse inline buttons from /start or admin command menu.", reply_markup=create_subscription_menu())

def _logic_statistics(message):
    user_id = message.from_user.id
    
    # Check if user is banned
    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.reply_to(message, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
        
    total_users = len(active_users)
    total_files_records = sum(len(files) for files in user_files.values())

    running_bots_count = 0
    user_running_bots = 0

    for script_key_iter, script_info_iter in list(bot_scripts.items()):
        s_owner_id, _ = script_key_iter.split('_', 1)
        if is_bot_running(int(s_owner_id), script_info_iter['file_name']):
            running_bots_count += 1
            if int(s_owner_id) == user_id:
                user_running_bots +=1

    stats_msg_base = (f"📊 Bot Statistics:\n\n"
                      f"👥 Total Users: {total_users}\n"
                      f"🚫 Banned Users: {len(banned_users)}\n"
                      f"📂 Total File Records: {total_files_records}\n"
                      f"🟢 Total Active Bots: {running_bots_count}\n")

    if user_id in admin_ids:
        stats_msg_admin = (f"🔒 Bot Status: {'🔴 Locked' if bot_locked else '🟢 Unlocked'}\n"
                           f"📢 Mandatory Channels: {len(mandatory_channels)}\n"
                           f"⚙️ Custom Limits: {len(user_limits)}\n"
                           f"🤖 Your Running Bots: {user_running_bots}")
        stats_msg = stats_msg_base + stats_msg_admin
    else:
        stats_msg = stats_msg_base + f"🤖 Your Running Bots: {user_running_bots}"

    bot.reply_to(message, stats_msg)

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
    status = "locked" if bot_locked else "unlocked"
    logger.warning(f"Bot {status} by Admin {message.from_user.id} via command/button.")
    bot.reply_to(message, f"🔒 Bot has been {status}.")

def _logic_admin_panel(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "👑 Admin Panel\nManage admins. Use inline buttons from /start or admin menu.",
                 reply_markup=create_admin_panel())

def _logic_user_management(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "👥 User Management\nManage users, set limits, ban/unban.", 
                 reply_markup=create_user_management_menu())

def _logic_admin_settings(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "⚙️ Admin Settings\nSystem information and management.", 
                 reply_markup=create_admin_settings_menu())


def _logic_check_all_files(message):
    """Admin: Check all files across all users"""
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return

    all_files = []
    for user_dir_name in os.listdir(UPLOAD_BOTS_DIR):
        user_dir_path = os.path.join(UPLOAD_BOTS_DIR, user_dir_name)
        if not os.path.isdir(user_dir_path):
            continue
        try:
            target_user_id = int(user_dir_name)
        except ValueError:
            continue

        for file_name in os.listdir(user_dir_path):
            if file_name.endswith('.log'):
                continue
            file_path = os.path.join(user_dir_path, file_name)
            if os.path.isfile(file_path):
                try:
                    file_size = os.path.getsize(file_path)
                    mtime = os.path.getmtime(file_path)
                    all_files.append({
                        'user_id': target_user_id,
                        'file_name': file_name,
                        'file_size': file_size,
                        'mtime': mtime,
                        'file_path': file_path
                    })
                except:
                    pass

    if not all_files:
        bot.reply_to(message, "📂 No files found in any user folders.")
        return

    # Sort by time, newest first
    all_files.sort(key=lambda x: x['mtime'], reverse=True)

    admin_id = message.from_user.id
    admin_file_browser[admin_id] = {'files': all_files, 'page': 0}

    show_admin_files_page(message.chat.id, admin_id, message.message_id, edit=False)

def show_admin_files_page(chat_id, admin_id, message_id=None, edit=True):
    """Show paginated list of all files for admin"""
    if admin_id not in admin_file_browser:
        return

    data = admin_file_browser[admin_id]
    all_files = data['files']
    page = data['page']
    per_page = 10

    total_pages = (len(all_files) + per_page - 1) // per_page
    start = page * per_page
    end = min(start + per_page, len(all_files))

    text = f"📂 **All Hosted Files** (Page {page + 1}/{total_pages})\n"
    text += f"Total: {len(all_files)} files\n\n"

    markup = types.InlineKeyboardMarkup(row_width=1)

    for i, f in enumerate(all_files[start:end], start=start + 1):
        time_str = datetime.fromtimestamp(f['mtime']).strftime("%m/%d %H:%M")
        btn_text = f"{i}. {f['file_name']} | UID:{f['user_id']} | {f['file_size']/1024:.1f}KB"
        markup.add(StyledInlineKeyboardButton(btn_text, 
            callback_data=f"adminfile_{f['user_id']}_{f['file_name']}", style="primary"))

    # Pagination buttons
    nav_buttons = []
    if page > 0:
        nav_buttons.append(StyledInlineKeyboardButton("⬅️ Prev", callback_data="adminfiles_prev", style="primary"))
    nav_buttons.append(StyledInlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop", style="primary"))
    if page < total_pages - 1:
        nav_buttons.append(StyledInlineKeyboardButton("Next ➡️", callback_data="adminfiles_next", style="primary"))
    if nav_buttons:
        markup.row(*nav_buttons)

    markup.add(StyledInlineKeyboardButton("🔙 Back to Main", callback_data="back_to_main", style="primary"))

    text += "\nTap a file to manage it."

    try:
        if edit and message_id:
            bot.edit_message_text(text, chat_id, message_id, reply_markup=markup, parse_mode='Markdown')
        else:
            bot.send_message(chat_id, text, reply_markup=markup, parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error showing admin files: {e}")

def admin_file_detail_callback(call):
    """Show details and actions for a specific file"""
    bot.answer_callback_query(call.id)
    parts = call.data.split('_', 2)
    if len(parts) < 3:
        return
    target_user_id = int(parts[1])
    file_name = parts[2]

    user_folder = get_user_folder(target_user_id)
    file_path = os.path.join(user_folder, file_name)

    if not os.path.exists(file_path):
        bot.edit_message_text(f"❌ File `{file_name}` not found.", call.message.chat.id, 
                              call.message.message_id, parse_mode='Markdown')
        return

    try:
        file_size = os.path.getsize(file_path)
        mtime = os.path.getmtime(file_path)
        time_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")

        text = (
            f"📁 **File Details**\n\n"
            f"**Name:** `{file_name}`\n"
            f"**User ID:** `{target_user_id}`\n"
            f"**Size:** {file_size / 1024:.1f} KB\n"
            f"**Modified:** {time_str}\n"
            f"**Path:** `{file_path}`"
        )

        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.row(
            StyledInlineKeyboardButton("📥 Get File", callback_data=f"adminget_{target_user_id}_{file_name}", style="success"),
            StyledInlineKeyboardButton("🗑️ Delete", callback_data=f"admindel_{target_user_id}_{file_name}", style="danger")
        )
        markup.row(
            StyledInlineKeyboardButton("▶️ Start", callback
