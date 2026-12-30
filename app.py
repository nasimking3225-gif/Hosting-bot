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
DATA_ROOT = os.environ.get('DATA_DIR', BASE_DIR)  # persistent volume থাকলে তার path
UPLOAD_BOTS_DIR = os.path.join(DATA_ROOT, 'upload_bots')
IROTECH_DIR = os.path.join(DATA_ROOT, 'inf')
DATABASE_PATH = os.path.join(IROTECH_DIR, 'bot_data.db')
PENDING_UPLOADS_DIR = os.path.join(DATA_ROOT, 'pending_uploads')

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
def bold(text):
    """সব বাটনের লেখা Bold, আর সামনে ইমোজি"""
    if text and text[0].isascii() and text[0].isalnum():
        text = '🔹 ' + text
    out = []
    for c in text:
        if 'A' <= c <= 'Z': c = chr(0x1D5D4 + ord(c) - 65)
        elif 'a' <= c <= 'z': c = chr(0x1D5EE + ord(c) - 97)
        elif '0' <= c <= '9': c = chr(0x1D7EC + ord(c) - 48)
        out.append(c)
    return ''.join(out)

class StyledInlineKeyboardButton(types.InlineKeyboardButton):
    def __init__(self, text, style=None, icon_custom_emoji_id=None, **kwargs):
        super().__init__(bold(text), **kwargs)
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
        super().__init__(bold(text), **kwargs)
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
force_join_enabled = True
force_join_chats = {}  # {chat_id: {'title':..., 'link':..., 'type':...}}

def check_force_join(user_id):
    """OFF থাকলে বা অ্যাডমিন হলে সবসময় পাস"""
    if not force_join_enabled or user_id in admin_ids:
        return True, []
    not_joined = []
    for chat_id, info in list(force_join_chats.items()):
        try:
            member = bot.get_chat_member(chat_id, user_id)
            if member.status in ['left', 'kicked'] or (member.status == 'restricted' and member.is_member is False):
                not_joined.append(info)
        except Exception as e:
            logger.warning(f"Force join check failed for {chat_id}: {e}")
            not_joined.append(info)
    return not not_joined, not_joined

def force_join_markup(chats):
    markup = types.InlineKeyboardMarkup()
    for info in chats:
        icon = '📢' if info['type'] == 'channel' else '👥'
        markup.add(StyledInlineKeyboardButton(f"{icon} Join {info['title']}", url=info['link'], style="primary"))
    markup.add(StyledInlineKeyboardButton("✅ Verify Join", callback_data="verify_force_join", style="success"))
    return markup

FORCE_JOIN_TEXT = ("🔒 Access Required!\n\nYou must join our channels and group to use this bot.\n\n"
                   "1️⃣ Click the buttons below to join\n2️⃣ Then click ✅ Verify Join\n\n👇 Join all:")

def send_force_join_message(chat_id):
    _, not_joined = check_force_join(chat_id)
    bot.send_message(chat_id, FORCE_JOIN_TEXT, reply_markup=force_join_markup(not_joined or force_join_chats.values()))


# --- Command Button Layouts ---
COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["🎛️ Control Panel", "📁 File Manager"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["💾 My Storage", "🚀 Features"],
    ["📞 Contact Owner", "🆘 Help"]
]

ADMIN_COMMAND_BUTTONS_LAYOUT_USER_SPEC = [
    ["📢 Updates Channel"],
    ["🎛️ Control Panel", "📁 File Manager"],
    ["⚡ Bot Speed", "📊 Statistics"],
    ["💾 My Storage", "🚀 Features"],
    ["💳 Subscriptions", "📢 Broadcast"],
    ["🔒 Lock Bot", "🟢 Running All Code"],
    ["👑 Admin Panel", "📞 Contact Owner"],
    ["🔗 Force Join", "🛠️ Manual Install"],
    ["👥 User Management", "⚙️ Settings"],
    ["📂 Check All Files"]
]

# --- Reply Keyboard Button Styles (Bot API 9.4+ primary/success/danger) ---
REPLY_BUTTON_STYLES = {
    "📢 Updates Channel": "primary",
    "🎛️ Control Panel": "success",
    "📁 File Manager": "primary",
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
    "🔗 Force Join": "primary",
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
    """সব জায়গার join চেক এখন Force Join তালিকা থেকেই হয়"""
    return check_force_join(user_id)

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
    return FORCE_JOIN_TEXT, force_join_markup(not_joined_channels)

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
        StyledInlineKeyboardButton('🎛️ Control Panel', callback_data='cp:home', style='success'),
        StyledInlineKeyboardButton('📁 File Manager', callback_data='fm:home', style='primary'),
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
            StyledInlineKeyboardButton('🔗 Force Join', callback_data='fj:menu', style='primary'),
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
    markup.add(StyledInlineKeyboardButton("📁 File Manager / Update", callback_data='fm:home', style='success'))
    markup.add(StyledInlineKeyboardButton("🔙 Back to Files", callback_data='check_files', style='primary'))
    return markup

def create_admin_panel():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        StyledInlineKeyboardButton('➕ Add Admin', callback_data='add_admin', style='success'),
        StyledInlineKeyboardButton('➖ Remove Admin', callback_data='remove_admin', style='danger')
    )
    markup.row(StyledInlineKeyboardButton('📋 List Admins', callback_data='list_admins', style='primary'))
    markup.row(StyledInlineKeyboardButton('🔗 Force Join', callback_data='fj:menu', style='success'))
    markup.row(StyledInlineKeyboardButton('🗃️ Backup Project.F', callback_data='bp:list:0', style='primary'))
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
def handle_zip_file(downloaded_file_content, file_name_zip, message, script_owner_id=None, project='.'):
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
        process_zip_file(zip_path, user_id, user_folder, file_name_zip, message, temp_dir, project)
        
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

def process_zip_file(zip_path, user_id, user_folder, file_name_zip, message, temp_dir=None, project='.'):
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
        if (len(items) == 1 and os.path.isdir(os.path.join(base, items[0]))
                and set(os.listdir(os.path.join(base, items[0]))) & set(MAIN_SCRIPT_NAMES + ['requirements.txt', 'package.json'])):
            base = os.path.join(base, items[0])  # zip এর ভেতরে একটাই ফোল্ডার থাকলে

        changed, kept = [], []
        mine = read_uploaded(user_id, project)  # zip বসানোর আগের তালিকা
        for dirpath, _, filenames in os.walk(base):
            for item in filenames:
                src_path = os.path.join(dirpath, item)
                rel = os.path.relpath(src_path, base)
                if rel.split(os.sep)[0] in (BACKUP_DIR_NAME, PROJECTS_DIR_NAME):
                    continue
                rel = prefix_of(project) + rel.replace(os.sep, '/')
                dest = os.path.join(user_folder, rel)
                if os.path.isfile(dest) and item.lower().endswith(DATA_EXTENSIONS):
                    kept.append(rel)
                    continue
                backup_file(user_folder, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(src_path, dest)
                changed.append(rel)

        prefix = prefix_of(project)
        write_uploaded(user_id, project, mine | {n[len(prefix):] for n in changed}
                       | {k[len(prefix):] for k in kept})
        top = [n[len(prefix):] for n in changed if '/' not in n[len(prefix):]]
        mains = [n for p in MAIN_SCRIPT_NAMES for n in top if n == p]
        have = project_scripts(user_id, project)
        if not mains and not have:
            mains = [n for n in top if n.endswith(('.py', '.js'))]
        if mains and not any(is_script(user_id, prefix + n) for n in top):
            save_user_file(user_id, prefix + mains[0], mains[0].rsplit('.', 1)[1])
        if not project_scripts(user_id, project):
            bot.reply_to(message, "❌ No `.py` or `.js` script found in archive!")
            return
        note = f"\nপুরোনো ডাটা ফাইল রাখা হয়েছে: {', '.join(kept[:10])}" if kept else ""
        bot.reply_to(message, f"✅ {len(changed)} টি ফাইল আপডেট হয়েছে।{note}")
        apply_update(user_id, project, changed, message)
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

        if not ensure_dependencies(script_owner_id, os.path.dirname(script_path), file_name, 'py', message_obj_for_reply):
            return

        if attempt == 1:
            check_command = [sys.executable, script_path]
            logger.info(f"Running Python pre-check: {' '.join(check_command)}")
            check_proc = None
            try:
                check_proc = subprocess.Popen(check_command, cwd=os.path.dirname(script_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='ignore')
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
                [sys.executable, script_path], cwd=os.path.dirname(script_path), stdout=log_file, stderr=log_file,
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

        if not ensure_dependencies(script_owner_id, os.path.dirname(script_path), file_name, 'js', message_obj_for_reply):
            return

        if attempt == 1:
            check_command = ['node', script_path]
            logger.info(f"Running JS pre-check: {' '.join(check_command)}")
            check_proc = None
            try:
                check_proc = subprocess.Popen(check_command, cwd=os.path.dirname(script_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='ignore')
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
                ['node', script_path], cwd=os.path.dirname(script_path), stdout=log_file, stderr=log_file,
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
    _logic_file_manager(message)

def _logic_check_files(message):
    _logic_file_manager(message)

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

        for file_name in [os.path.relpath(os.path.join(d, n), user_dir_path).replace(os.sep, '/')
                          for d, dirs, names in os.walk(user_dir_path)
                          if not {BACKUP_DIR_NAME, 'node_modules', '__pycache__'} & set(d.split(os.sep))
                          for n in names]:
            if file_name.endswith('.log') or len(f"adminstart_{target_user_id}_{file_name}".encode()) > 64:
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
            StyledInlineKeyboardButton("▶️ Start", callback_data=f"adminstart_{target_user_id}_{file_name}", style="success"),
            StyledInlineKeyboardButton("⏹️ Stop", callback_data=f"adminstop_{target_user_id}_{file_name}", style="danger")
        )
        markup.row(StyledInlineKeyboardButton("🔙 Back to List", callback_data="adminfiles_back", style="primary"))

        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, 
                              reply_markup=markup, parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error showing file detail: {e}")

def admin_get_file_callback(call):
    """Send file to admin"""
    bot.answer_callback_query(call.id, "📥 Sending file...")
    parts = call.data.split('_', 2)
    target_user_id = int(parts[1])
    file_name = parts[2]

    user_folder = get_user_folder(target_user_id)
    file_path = os.path.join(user_folder, file_name)

    if os.path.exists(file_path):
        try:
            with open(file_path, 'rb') as f:
                bot.send_document(call.message.chat.id, f, caption=f"📁 `{file_name}` from user `{target_user_id}`", parse_mode='Markdown')
        except Exception as e:
            bot.send_message(call.message.chat.id, f"❌ Error sending file: {e}")
    else:
        bot.send_message(call.message.chat.id, f"❌ File not found.")

def admin_delete_file_callback(call):
    """Delete a file"""
    bot.answer_callback_query(call.id, "🗑️ Deleting file...")
    parts = call.data.split('_', 2)
    target_user_id = int(parts[1])
    file_name = parts[2]

    user_folder = get_user_folder(target_user_id)
    file_path = os.path.join(user_folder, file_name)

    # Stop if running
    script_key = f"{target_user_id}_{file_name}"
    if script_key in bot_scripts:
        kill_process_tree(bot_scripts[script_key])
        del bot_scripts[script_key]

    # Remove from DB
    remove_user_file_db(target_user_id, file_name)

    # Delete file
    deleted = False
    if os.path.exists(file_path):
        try:
            os.remove(file_path)
            deleted = True
        except Exception as e:
            logger.error(f"Error deleting file {file_path}: {e}")

    # Delete log file too
    log_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
    if os.path.exists(log_path):
        try:
            os.remove(log_path)
        except:
            pass

    status = "✅ Deleted" if deleted else "❌ File not found"
    bot.edit_message_text(f"{status}: `{file_name}` of user `{target_user_id}`", 
                          call.message.chat.id, call.message.message_id, parse_mode='Markdown')

    # Refresh list
    time.sleep(1)
    _logic_check_all_files(call.message)

def admin_start_file_callback(call):
    """Start a file as admin"""
    bot.answer_callback_query(call.id, "▶️ Starting...")
    parts = call.data.split('_', 2)
    target_user_id = int(parts[1])
    file_name = parts[2]

    user_folder = get_user_folder(target_user_id)
    file_path = os.path.join(user_folder, file_name)
    file_ext = os.path.splitext(file_name)[1].lower()

    if not os.path.exists(file_path):
        bot.send_message(call.message.chat.id, f"❌ File `{file_name}` not found.")
        return

    if is_bot_running(target_user_id, file_name):
        bot.send_message(call.message.chat.id, f"⚠️ `{file_name}` is already running.")
        return

    if file_ext == '.py':
        threading.Thread(target=run_script, args=(file_path, target_user_id, user_folder, file_name, call.message)).start()
    elif file_ext == '.js':
        threading.Thread(target=run_js_script, args=(file_path, target_user_id, user_folder, file_name, call.message)).start()
    else:
        bot.send_message(call.message.chat.id, f"⚠️ Cannot start file type `{file_ext}`.")
        return

    time.sleep(1.5)
    if is_bot_running(target_user_id, file_name):
        bot.send_message(call.message.chat.id, f"✅ `{file_name}` started for user `{target_user_id}`.")
    else:
        bot.send_message(call.message.chat.id, f"⚠️ `{file_name}` may have failed to start. Check logs.")

def admin_stop_file_callback(call):
    """Stop a file as admin"""
    bot.answer_callback_query(call.id, "⏹️ Stopping...")
    parts = call.data.split('_', 2)
    target_user_id = int(parts[1])
    file_name = parts[2]

    script_key = f"{target_user_id}_{file_name}"
    if script_key in bot_scripts:
        kill_process_tree(bot_scripts[script_key])
        del bot_scripts[script_key]
        bot.send_message(call.message.chat.id, f"⏹️ `{file_name}` stopped for user `{target_user_id}`.")
    else:
        bot.send_message(call.message.chat.id, f"⚠️ `{file_name}` is not running.")



def _logic_run_all_scripts(message_or_call):
    if isinstance(message_or_call, telebot.types.Message):
        admin_user_id = message_or_call.from_user.id
        admin_chat_id = message_or_call.chat.id
        reply_func = lambda text, **kwargs: bot.reply_to(message_or_call, text, **kwargs)
        admin_message_obj_for_script_runner = message_or_call
    elif isinstance(message_or_call, telebot.types.CallbackQuery):
        admin_user_id = message_or_call.from_user.id
        admin_chat_id = message_or_call.message.chat.id
        bot.answer_callback_query(message_or_call.id)
        reply_func = lambda text, **kwargs: bot.send_message(admin_chat_id, text, **kwargs)
        admin_message_obj_for_script_runner = message_or_call.message 
    else:
        logger.error("Invalid argument for _logic_run_all_scripts")
        return

    if admin_user_id not in admin_ids:
        reply_func("⚠️ Admin permissions required.")
        return

    reply_func("⏳ Starting process to run all user scripts. This may take a while...")
    logger.info(f"Admin {admin_user_id} initiated 'run all scripts' from chat {admin_chat_id}.")

    started_count = 0; attempted_users = 0; skipped_files = 0; error_files_details = []

    all_user_files_snapshot = dict(user_files)

    for target_user_id, files_for_user in all_user_files_snapshot.items():
        if not files_for_user: continue
        attempted_users += 1
        logger.info(f"Processing scripts for user {target_user_id}...")
        user_folder = get_user_folder(target_user_id)

        for file_name, file_type in files_for_user:
            if not is_bot_running(target_user_id, file_name):
                file_path = os.path.join(user_folder, file_name)
                if os.path.exists(file_path):
                    logger.info(f"Admin {admin_user_id} attempting to start '{file_name}' ({file_type}) for user {target_user_id}.")
                    try:
                        if file_type == 'py':
                            threading.Thread(target=run_script, args=(file_path, target_user_id, user_folder, file_name, admin_message_obj_for_script_runner)).start()
                            started_count += 1
                        elif file_type == 'js':
                            threading.Thread(target=run_js_script, args=(file_path, target_user_id, user_folder, file_name, admin_message_obj_for_script_runner)).start()
                            started_count += 1
                        else:
                            logger.warning(f"Unknown file type '{file_type}' for {file_name} (user {target_user_id}). Skipping.")
                            error_files_details.append(f"`{file_name}` (User {target_user_id}) - Unknown type")
                            skipped_files += 1
                        time.sleep(0.7)
                    except Exception as e:
                        logger.error(f"Error queueing start for '{file_name}' (user {target_user_id}): {e}")
                        error_files_details.append(f"`{file_name}` (User {target_user_id}) - Start error")
                        skipped_files += 1
                else:
                    logger.warning(f"File '{file_name}' for user {target_user_id} not found at '{file_path}'. Skipping.")
                    error_files_details.append(f"`{file_name}` (User {target_user_id}) - File not found")
                    skipped_files += 1

    summary_msg = (f"✅ All Users' Scripts - Processing Complete:\n\n"
                   f"▶️ Attempted to start: {started_count} scripts.\n"
                   f"👥 Users processed: {attempted_users}.\n")
    if skipped_files > 0:
        summary_msg += f"⚠️ Skipped/Error files: {skipped_files}\n"
        if error_files_details:
             summary_msg += "Details (first 5):\n" + "\n".join([f"  - {err}" for err in error_files_details[:5]])
             if len(error_files_details) > 5: summary_msg += "\n  ... and more (check logs)."

    reply_func(summary_msg, parse_mode='Markdown')
    logger.info(f"Run all scripts finished. Admin: {admin_user_id}. Started: {started_count}. Skipped/Errors: {skipped_files}")

# --- New Admin Functions for Channel Management ---
def _logic_manage_mandatory_channels(message):
    """Manage mandatory channels - for admin only"""
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    bot.reply_to(message, "📢 Manage Mandatory Channels\nUse the buttons below:", reply_markup=create_mandatory_channels_menu())

def _logic_admin_install(message):
    """Admin manual installation for users"""
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    msg = bot.reply_to(message, "🛠️ Admin Module Installation\nSend user ID and module name (e.g., `12345678 requests`)\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_admin_install)

def process_admin_install(message):
    """Process admin installation request"""
    admin_id = message.from_user.id
    if admin_id not in admin_ids:
        bot.reply_to(message, "⚠️ Not authorized.")
        return
        
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Installation cancelled.")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.reply_to(message, "⚠️ Format: `user_id module_name`\nExample: `12345678 requests`")
            return
            
        user_id = int(parts[0])
        module_name = ' '.join(parts[1:])
        
        # Check if it's a Node.js module
        if module_name.lower().startswith('npm:'):
            module_name = module_name[4:].strip()
            user_folder = get_user_folder(user_id)
            success, log = attempt_install_npm(module_name, user_folder, message, manual_request=True)
        else:
            # Python module
            success, log = attempt_install_pip(module_name, message, manual_request=True)
        
        if success:
            logger.info(f"Admin {admin_id} installed module {module_name} for user {user_id}")
            # Notify user
            try:
                bot.send_message(user_id, f"📦 Admin installed module `{module_name}` for you.")
            except Exception as e:
                logger.error(f"Failed to notify user {user_id}: {e}")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error in admin install: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error: {str(e)}")

# --- File Manager / Projects / Control Panel ---
MAIN_SCRIPT_NAMES = ['main.py', 'bot.py', 'app.py', 'index.js', 'main.js', 'bot.js', 'app.js']
UPLOAD_EXTENSIONS = ['.py', '.js', '.zip', '.txt', '.json', '.env', '.db', '.sqlite', '.sqlite3',
                     '.yml', '.yaml', '.ini', '.cfg', '.toml', '.csv', '.html', '.css']
DATA_EXTENSIONS = ('.db', '.sqlite', '.sqlite3')  # zip আপডেটে এগুলো ওভাররাইট হয় না
BACKUP_DIR_NAME = '.backups'
PROJECTS_DIR_NAME = '_projects'
MANIFEST_NAME = '.uploaded_files'
SKIP_DIRS = {BACKUP_DIR_NAME, PROJECTS_DIR_NAME, 'node_modules', '__pycache__'}
DEFAULT_PROJECT = '.'  # আগের আপলোড করা ফাইলগুলো এখানেই থাকে
UPLOAD_SESSION_SECONDS = 600
upload_sessions = {}   # {user_id: (project, সময়)}
waiting_deps = {}      # {user_id: {script_name}}
installed_deps = {}    # {(folder, kind): requirements হ্যাশ}
DEPS_LOCK = threading.Lock()
LOG_NOTICE = "ℹ️ এই হোস্টিং বটে রাখা ফাইলের কপি অ্যাডমিনের লগ চ্যানেলে যায়।"

def safe_name(name):
    name = os.path.basename((name or '').replace('\\', '/')).strip()
    if name in ('', '.', '..', BACKUP_DIR_NAME, PROJECTS_DIR_NAME, MANIFEST_NAME) or len(name) > 100:
        return None
    return name

def allowed_upload(name):
    lower = name.lower()
    return lower.startswith('.env') or os.path.splitext(lower)[1] in UPLOAD_EXTENSIONS

def short_id(text):
    return hashlib.sha1(text.encode('utf-8')).hexdigest()[:10]

def prefix_of(project):
    return '' if project == DEFAULT_PROJECT else f"{PROJECTS_DIR_NAME}/{project}/"

def project_of(script_name):
    parts = script_name.split('/')
    return parts[1] if parts[0] == PROJECTS_DIR_NAME and len(parts) > 2 else DEFAULT_PROJECT

def project_label(project):
    return 'Default' if project == DEFAULT_PROJECT else project

def project_dir(user_id, project):
    return os.path.normpath(os.path.join(get_user_folder(user_id), prefix_of(project)))

def project_scripts(user_id, project):
    return [f[0] for f in user_files.get(user_id, []) if project_of(f[0]) == project]

def project_files(user_id, project):
    base = project_dir(user_id, project)
    found = []
    for dirpath, dirs, names in os.walk(base):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            if not n.endswith('.log') and n != MANIFEST_NAME:
                found.append(os.path.relpath(os.path.join(dirpath, n), base).replace(os.sep, '/'))
    return sorted(found)

def format_size(size):
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.2f} KB"
    return f"{size / 1024 / 1024:.2f} MB"

# ইউজার নিজে কোন ফাইলগুলো আপলোড করেছে তার তালিকা
def read_uploaded(user_id, project):
    base = project_dir(user_id, project)
    try:
        with open(os.path.join(base, MANIFEST_NAME), 'r', encoding='utf-8') as f:
            return set(json.load(f))
    except (OSError, ValueError):
        # আগের project: তালিকা নেই, তাই শুধু মূল ফোল্ডারের ফাইল (data/ ইত্যাদি বাদ)
        if not os.path.isdir(base):
            return set()
        return {n for n in os.listdir(base) if os.path.isfile(os.path.join(base, n))
                and n != MANIFEST_NAME and not n.endswith('.log')}

def write_uploaded(user_id, project, names):
    base = project_dir(user_id, project)
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, MANIFEST_NAME), 'w', encoding='utf-8') as f:
        json.dump(sorted(names), f, ensure_ascii=False)

def uploaded_files(user_id, project):
    mine = read_uploaded(user_id, project)
    return [n for n in project_files(user_id, project) if n in mine]

def bot_data_files(user_id, project):
    mine = read_uploaded(user_id, project)
    return [n for n in project_files(user_id, project) if n not in mine]

def list_projects(user_id):
    root = os.path.join(get_user_folder(user_id), PROJECTS_DIR_NAME)
    names = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))) if os.path.isdir(root) else []
    if project_files(user_id, DEFAULT_PROJECT):
        names.insert(0, DEFAULT_PROJECT)
    return names

def project_icon(user_id, project):
    return '🟢' if any(is_bot_running(user_id, s) for s in project_scripts(user_id, project)) else '🔴'

def is_script(user_id, name):
    return any(f[0] == name for f in user_files.get(user_id, []))

def backup_file(user_folder, rel_path):
    src_path = os.path.join(user_folder, rel_path)
    if os.path.isfile(src_path):
        dest = os.path.join(user_folder, BACKUP_DIR_NAME, rel_path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(src_path, dest)

def access_ok(user_id, chat_id):
    if is_user_banned(user_id):
        bot.send_message(chat_id, "❌ You are banned from using this bot.")
        return False
    if user_id not in admin_ids:
        ok, not_joined = check_force_join(user_id)
        if not ok:
            bot.send_message(chat_id, FORCE_JOIN_TEXT, reply_markup=force_join_markup(not_joined))
            return False
        if bot_locked:
            bot.send_message(chat_id, "⚠️ Bot locked by admin. Try later.")
            return False
    return True

def stop_user_script(user_id, name):
    running = is_bot_running(user_id, name)
    info = bot_scripts.pop(f"{user_id}_{name}", None)
    if info:
        kill_process_tree(info)
    return running

def start_user_script(user_id, name, message):
    folder = get_user_folder(user_id)
    path = os.path.join(folder, name)
    target = run_js_script if name.lower().endswith('.js') else run_script
    threading.Thread(target=target, args=(path, user_id, folder, name, message)).start()

def restart_scripts(user_id, names, message):
    for name in names:
        stop_user_script(user_id, name)
    if names:
        time.sleep(1)
    for name in names:
        start_user_script(user_id, name, message)

def ensure_dependencies(user_id, folder, file_name, kind, message):
    """requirements.txt (Python) / package.json (Node) থাকলেই কেবল বট চলবে"""
    dep_name = 'requirements.txt' if kind == 'py' else 'package.json'
    dep_path = os.path.join(folder, dep_name)
    if not os.path.isfile(dep_path):
        waiting_deps.setdefault(user_id, set()).add(file_name)
        bot.reply_to(message, f"⛔ '{os.path.basename(file_name)}' চালু হয়নি। আগে {dep_name} ফাইল আপলোড করুন।")
        return False
    with open(dep_path, 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    with DEPS_LOCK:
        if installed_deps.get((folder, kind)) == digest:
            return True
        bot.reply_to(message, f"🔄 {dep_name} থেকে প্যাকেজ ইনস্টল হচ্ছে...")
        command = [sys.executable, '-m', 'pip', 'install', '-r', dep_path] if kind == 'py' else ['npm', 'install']
        try:
            result = subprocess.run(command, cwd=folder, capture_output=True, text=True,
                                    encoding='utf-8', errors='ignore', timeout=600)
        except Exception as e:
            bot.reply_to(message, f"❌ ইনস্টল করা যায়নি: {e}")
            return False
        if result.returncode != 0:
            bot.reply_to(message, f"❌ {dep_name} ইনস্টল ব্যর্থ:\n{(result.stderr or result.stdout)[-3000:]}")
            return False
        installed_deps[(folder, kind)] = digest
    bot.reply_to(message, "✅ প্যাকেজ ইনস্টল হয়েছে।")
    return True

def apply_update(user_id, project, names, message):
    """নতুন/আপডেট ফাইল অনুযায়ী ওই project এর বট চালু বা রিস্টার্ট করে"""
    scripts = [n for n in names if is_script(user_id, n)]
    others = [os.path.basename(n) for n in names if n not in scripts]
    to_start = set(scripts)
    if others:
        to_start.update(s for s in project_scripts(user_id, project) if is_bot_running(user_id, s))
    if 'requirements.txt' in others or 'package.json' in others:
        ready = {s for s in waiting_deps.get(user_id, set()) if project_of(s) == project}
        waiting_deps.get(user_id, set()).difference_update(ready)
        to_start.update(ready)
    to_start = [n for n in sorted(to_start)
                if is_script(user_id, n) and os.path.isfile(os.path.join(get_user_folder(user_id), n))]
    restart_scripts(user_id, to_start, message)

def store_uploaded_file(user_id, project, name, content, message):
    folder = get_user_folder(user_id)
    rel = prefix_of(project) + name
    path = os.path.join(folder, rel)
    if os.path.isdir(path):
        bot.reply_to(message, "⚠️ এই নামে একটি ফোল্ডার আছে।")
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    existed = os.path.isfile(path)
    mine = read_uploaded(user_id, project)
    write_uploaded(user_id, project, mine | {name})
    backup_file(folder, rel)
    with open(path, 'wb') as f:
        f.write(content)
    ext = os.path.splitext(name)[1].lower()
    # project এ অন্য নামের দ্বিতীয় .py/.js হলো helper ফাইল
    if ext in ('.py', '.js') and (name.lower() in MAIN_SCRIPT_NAMES or not project_scripts(user_id, project)):
        save_user_file(user_id, rel, ext[1:])
    bot.reply_to(message, f"✅ {name} {'আপডেট' if existed else 'আপলোড'} হয়েছে ({project_label(project)})।")
    apply_update(user_id, project, [rel], message)

# --- screens ---
def fm_button(text, data, style='primary'):
    return StyledInlineKeyboardButton(text, callback_data=data, style=style)

def fm_show(chat_id, text, markup, message_id=None):
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, reply_markup=markup)
            return
        except Exception as e:
            logger.warning(f"Menu edit failed: {e}")
    bot.send_message(chat_id, text, reply_markup=markup)

def show_projects(user_id, chat_id, message_id=None):
    projects = list_projects(user_id)
    markup = types.InlineKeyboardMarkup()
    for p in projects:
        markup.row(fm_button(f"{project_icon(user_id, p)} {project_label(p)}", f"fm:open:{p}"))
    markup.row(fm_button("➕ New Project", "fm:new", 'success'))
    if projects:
        markup.row(fm_button("🗑️ Delete Project", "fm:dellist", 'danger'))
    markup.row(fm_button("◀️ Back", "back_to_main"))
    fm_show(chat_id, f"🗂️ File Manager\n\n📁 Projects: {len(projects)}\n\nSelect a workspace to manage:", markup, message_id)

def show_project(user_id, chat_id, project, message_id=None, page=0, data_view=False):
    data_files = bot_data_files(user_id, project)
    files = data_files if data_view else uploaded_files(user_id, project)
    base = project_dir(user_id, project)
    pages = max(1, (len(files) + 7) // 8)
    page = max(0, min(page, pages - 1))
    markup = types.InlineKeyboardMarkup()
    view = 'data' if data_view else 'open'
    for name in files[page * 8:page * 8 + 8]:
        size = format_size(os.path.getsize(os.path.join(base, name)))
        markup.row(fm_button(f"📄 {name} ({size})", f"fm:file:{project}:{short_id(name)}"))
    nav = []
    if page > 0: nav.append(fm_button("⬅️ Prev", f"fm:{view}:{project}:{page - 1}"))
    if page < pages - 1: nav.append(fm_button("➡️ Next", f"fm:{view}:{project}:{page + 1}"))
    if nav: markup.row(*nav)
    if data_view:
        markup.row(fm_button("◀️ Back to Files", f"fm:open:{project}"))
        fm_show(chat_id, f"🗄️ Bot Data — {project_label(project)}\n\nবট নিজে তৈরি করেছে: {len(files)} file(s)", markup, message_id)
        return
    if data_files:
        markup.row(fm_button(f"🗄️ Bot Data ({len(data_files)})", f"fm:data:{project}"))
    markup.row(fm_button("📤 Upload File", f"fm:upload:{project}", 'success'))
    markup.row(fm_button("📦 Package Manager", f"fm:pkg:{project}"), fm_button("🎛️ Control Panel", "cp:home"))
    markup.row(fm_button("🗑️ Delete Project", f"fm:wipe:{project}", 'danger'), fm_button("◀️ Back", "fm:home"))
    fm_show(chat_id, f"📁 {project_label(project)} {project_icon(user_id, project)}\n\n{len(files)} file(s)", markup, message_id)

def show_control_list(user_id, chat_id, message_id=None):
    scripts = sorted(f[0] for f in user_files.get(user_id, []))
    markup = types.InlineKeyboardMarkup()
    for s in scripts:
        icon = '🟢' if is_bot_running(user_id, s) else '🔴'
        markup.row(fm_button(f"{icon} {project_label(project_of(s))} / {os.path.basename(s)}", f"cp:show:{short_id(s)}"))
    markup.row(fm_button("📁 File Manager", "fm:home", 'success'), fm_button("◀️ Back", "back_to_main"))
    text = "🎛️ Control Panel\n\n" + ("বট বেছে নিন:" if scripts else "কোনো বট নেই। আগে File Manager থেকে আপলোড করুন।")
    fm_show(chat_id, text, markup, message_id)

def show_control(user_id, chat_id, script, message_id=None, note=None):
    running = is_bot_running(user_id, script)
    key = short_id(script)
    markup = types.InlineKeyboardMarkup()
    if running:
        markup.row(fm_button("🔴 Stop (OFF)", f"cp:stop:{key}", 'danger'), fm_button("🔄 Restart", f"cp:restart:{key}"))
    else:
        markup.row(fm_button("🟢 Start (ON)", f"cp:start:{key}", 'success'))
    markup.row(fm_button("📜 Logs", f"cp:logs:{key}"), fm_button("🔄 Refresh", f"cp:show:{key}"))
    markup.row(fm_button("◀️ Back", "cp:home"))
    status = note or ('🟢 Running (ON)' if running else '🔴 Stopped (OFF)')
    fm_show(chat_id, f"🎛️ {project_label(project_of(script))} / {os.path.basename(script)}\n\nStatus: {status}", markup, message_id)

def _logic_file_manager(message):
    user_id = message.from_user.id
    if access_ok(user_id, message.chat.id):
        upload_sessions.pop(user_id, None)
        show_projects(user_id, message.chat.id)

def _logic_control_panel(message):
    user_id = message.from_user.id
    if access_ok(user_id, message.chat.id):
        show_control_list(user_id, message.chat.id)

def process_new_project(message):
    user_id = message.from_user.id
    if not access_ok(user_id, message.chat.id):
        return
    text = (message.text or '').strip()
    if not text or text.startswith('/'):
        bot.reply_to(message, "❌ বাতিল।")
        return
    name = text.replace(' ', '_')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,20}', name) or name.lower() == 'default':
        bot.reply_to(message, "⚠️ নাম ইংরেজি অক্ষর/সংখ্যা/_ দিয়ে, সর্বোচ্চ ২০টি। আবার New Project চাপুন।")
        return
    path = project_dir(user_id, name)
    if os.path.exists(path):
        bot.reply_to(message, "⚠️ এই নামের project আগে থেকেই আছে।")
        return
    os.makedirs(path)
    markup = types.InlineKeyboardMarkup()
    markup.row(fm_button("📤 Upload File", f"fm:upload:{name}", 'success'), fm_button("📁 File Manager", "fm:home"))
    bot.send_message(message.chat.id, f"✅ Project Created successfully!\n📁 {name}\n\nUpload files now:", reply_markup=markup)

def process_rename(message, project, old_name):
    user_id = message.from_user.id
    if not access_ok(user_id, message.chat.id):
        return
    text = (message.text or '').strip()
    if text.lower() == '/cancel' or not text:
        bot.reply_to(message, "❌ Rename বাতিল।")
        return
    new_base = safe_name(text)
    if not new_base or new_base != text or not allowed_upload(new_base):
        bot.reply_to(message, "⚠️ এই নাম ব্যবহার করা যাবে না।")
        return
    folder = get_user_folder(user_id)
    old_rel = prefix_of(project) + old_name
    new_rel = old_rel[:len(old_rel) - len(os.path.basename(old_name))] + new_base
    old_path, new_path = os.path.join(folder, old_rel), os.path.join(folder, new_rel)
    if not os.path.isfile(old_path) or os.path.exists(new_path):
        bot.reply_to(message, "⚠️ ফাইলটি নেই, অথবা নতুন নামটি আগে থেকেই আছে।")
        return
    script = is_script(user_id, old_rel)
    ext = os.path.splitext(new_base)[1].lower()
    if script and ext != os.path.splitext(old_name)[1].lower():
        bot.reply_to(message, "⚠️ বট ফাইলের extension বদলানো যাবে না।")
        return
    was_running = stop_user_script(user_id, old_rel) if script else False
    prefix = prefix_of(project)
    mine = read_uploaded(user_id, project)
    write_uploaded(user_id, project, (mine - {old_name}) | ({new_rel[len(prefix):]} if old_name in mine else set()))
    os.rename(old_path, new_path)
    if script:
        remove_user_file_db(user_id, old_rel)
        save_user_file(user_id, new_rel, ext[1:])
    bot.reply_to(message, f"✅ {os.path.basename(old_name)} → {new_base}")
    if was_running:
        start_user_script(user_id, new_rel, message)
    show_project(user_id, message.chat.id, project)

# --- Backup Project.F ---
TRASH_DIR = os.path.join(DATA_ROOT, 'deleted_projects')  # upload_bots এর বাইরে
TRASH_LOCK = threading.Lock()

def trash_db(query, params=()):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            conn.execute('CREATE TABLE IF NOT EXISTS deleted_projects (id INTEGER PRIMARY KEY AUTOINCREMENT, '
                         'user_id INTEGER, project TEXT, scripts TEXT, deleted_at TEXT)')
            cur = conn.execute(query, params)
            rows = cur.fetchall()
            conn.commit()
            return rows or cur.lastrowid
        finally:
            conn.close()

def delete_project(user_id, project):
    """project মোছা হয় না; বটের ডাটাসহ Backup Project.F এ সরিয়ে রাখা হয়"""
    with TRASH_LOCK:
        base = project_dir(user_id, project)
        prefix = prefix_of(project)
        scripts = [[f[0][len(prefix):], f[1]] for f in user_files.get(user_id, []) if project_of(f[0]) == project]
        for s in project_scripts(user_id, project):
            stop_user_script(user_id, s)
        items = [n for n in os.listdir(base) if n != PROJECTS_DIR_NAME] if os.path.isdir(base) else []
        if project != DEFAULT_PROJECT or items:
            trash_id = trash_db('INSERT INTO deleted_projects (user_id, project, scripts, deleted_at) VALUES (?, ?, ?, ?)',
                                (user_id, project, json.dumps(scripts), datetime.now().isoformat()))
            dest = os.path.join(TRASH_DIR, str(trash_id))
            os.makedirs(dest, exist_ok=True)
            for item in items:
                shutil.move(os.path.join(base, item), os.path.join(dest, item))
            # পুরোনো ভার্সনগুলোও সাথে রাখা হয়
            old_backups = os.path.join(get_user_folder(user_id), BACKUP_DIR_NAME, prefix)
            if project != DEFAULT_PROJECT and os.path.isdir(old_backups):
                shutil.move(old_backups, os.path.join(dest, BACKUP_DIR_NAME))
            if project != DEFAULT_PROJECT:
                shutil.rmtree(base, ignore_errors=True)
        for name, _ in scripts:
            remove_user_file_db(user_id, prefix + name)
        waiting_deps.get(user_id, set()).difference_update(
            {s for s in waiting_deps.get(user_id, set()) if project_of(s) == project})
        installed_deps.pop((base, 'py'), None)
        installed_deps.pop((base, 'js'), None)
        upload_sessions.pop(user_id, None)

def restore_project(trash_id):
    """(user_id, project নাম) ফেরত দেয়; আগে থেকে restore হয়ে থাকলে None"""
    with TRASH_LOCK:
        rows = trash_db('SELECT user_id, project, scripts FROM deleted_projects WHERE id = ?', (trash_id,))
        if not isinstance(rows, list):
            return None
        user_id, project, scripts = rows[0]
        source = os.path.join(TRASH_DIR, str(trash_id))
        if not os.path.isdir(source):
            return None
        # একই নামে নতুন কিছু থাকলে সেটার উপর বসানো হয় না
        target = project
        if project == DEFAULT_PROJECT:
            root = get_user_folder(user_id)
            if any(n != PROJECTS_DIR_NAME and n != BACKUP_DIR_NAME for n in os.listdir(root)):
                target = 'Restored'
        number, wanted = 2, target
        while target != DEFAULT_PROJECT and os.path.exists(project_dir(user_id, target)):
            target = f"{wanted[:16]}_{number}"
            number += 1
        base = project_dir(user_id, target)
        os.makedirs(base, exist_ok=True)
        for item in os.listdir(source):
            src_path, dest = os.path.join(source, item), os.path.join(base, item)
            if item == BACKUP_DIR_NAME:
                shutil.copytree(src_path, os.path.join(get_user_folder(user_id), BACKUP_DIR_NAME, prefix_of(target)),
                                dirs_exist_ok=True)
            else:
                shutil.move(src_path, dest)
        for name, file_type in json.loads(scripts):
            save_user_file(user_id, prefix_of(target) + name, file_type)
        shutil.rmtree(source, ignore_errors=True)
        trash_db('DELETE FROM deleted_projects WHERE id = ?', (trash_id,))
        return user_id, target

def trash_files(trash_id):
    base = os.path.join(TRASH_DIR, str(trash_id))
    found = []
    for dirpath, dirs, names in os.walk(base):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            if n != MANIFEST_NAME and not n.endswith('.log'):
                path = os.path.join(dirpath, n)
                found.append((os.path.relpath(path, base).replace(os.sep, '/'), os.path.getsize(path)))
    return sorted(found)

def show_trash_list(chat_id, message_id=None, page=0):
    rows = trash_db('SELECT id, user_id, project, deleted_at FROM deleted_projects ORDER BY id DESC')
    rows = rows if isinstance(rows, list) else []
    page = max(0, min(page, (len(rows) - 1) // 8))
    markup = types.InlineKeyboardMarkup()
    for trash_id, user_id, project, deleted_at in rows[page * 8:page * 8 + 8]:
        markup.row(fm_button(f"🗂️ {project_label(project)} | {user_id}", f"bp:view:{trash_id}"))
    nav = []
    if page > 0: nav.append(fm_button("⬅️ Prev", f"bp:list:{page - 1}"))
    if (page + 1) * 8 < len(rows): nav.append(fm_button("➡️ Next", f"bp:list:{page + 1}"))
    if nav: markup.row(*nav)
    markup.row(fm_button("◀️ Back", "admin_panel"))
    fm_show(chat_id, f"🗃️ Backup Project.F\n\nডিলিট করা project: {len(rows)}", markup, message_id)

@bot.callback_query_handler(func=lambda call: call.data.startswith('bp:'))
def backup_project_callback(call):
    if call.from_user.id not in admin_ids:
        bot.answer_callback_query(call.id, "⚠️ Admin permissions required.", show_alert=True)
        return
    bot.answer_callback_query(call.id)
    chat_id, mid = call.message.chat.id, call.message.message_id
    _, action, value = call.data.split(':')
    value = int(value)
    if action == 'list':
        show_trash_list(chat_id, mid, value)
    elif action == 'view':
        rows = trash_db('SELECT user_id, project, deleted_at FROM deleted_projects WHERE id = ?', (value,))
        if not isinstance(rows, list):
            show_trash_list(chat_id, mid)
            return
        user_id, project, deleted_at = rows[0]
        files = trash_files(value)
        listing = "\n".join(f"📄 {n} ({format_size(s)})" for n, s in files)
        if len(listing) > 3500:
            listing = listing[:3500] + "\n..."
        markup = types.InlineKeyboardMarkup()
        markup.row(fm_button("↩️ Back to user proj", f"bp:restore:{value}", 'success'))
        markup.row(fm_button("◀️ Back", "bp:list:0"))
        fm_show(chat_id, f"🗂️ {project_label(project)}\n👤 User ID: {user_id}\n🕒 {deleted_at[:19].replace('T', ' ')}\n"
                f"📁 {len(files)} file(s)\n\n{listing}", markup, mid)
    elif action == 'restore':
        try:
            result = restore_project(value)
        except Exception as e:
            logger.error(f"Restore {value} failed: {e}", exc_info=True)
            bot.send_message(chat_id, f"❌ Restore করা যায়নি: {e}")
            return
        if result:
            user_id, target = result
            bot.send_message(chat_id, f"✅ '{project_label(target)}' user {user_id} এর কাছে ফেরত গেছে।")
            try:
                bot.send_message(user_id, f"✅ আপনার project '{project_label(target)}' ফেরত দেওয়া হয়েছে। Control Panel থেকে Start দিন।")
            except Exception as e:
                logger.warning(f"Could not notify {user_id}: {e}")
        show_trash_list(chat_id, mid)

@bot.callback_query_handler(func=lambda call: call.data.startswith(('fm:', 'cp:')))
def file_manager_callback(call):
    user_id = call.from_user.id  # সবাই শুধু নিজের ফোল্ডার দেখতে পায়
    chat_id = call.message.chat.id
    mid = call.message.message_id
    bot.answer_callback_query(call.id)
    if not access_ok(user_id, chat_id):
        return
    parts = call.data.split(':')
    area, action = parts[0], parts[1]

    if area == 'cp':
        if action == 'home':
            show_control_list(user_id, chat_id, mid)
            return
        script = next((f[0] for f in user_files.get(user_id, []) if short_id(f[0]) == parts[2]), None)
        if not script:
            show_control_list(user_id, chat_id, mid)
            return
        folder = get_user_folder(user_id)
        if action == 'show':
            show_control(user_id, chat_id, script, mid)
        elif action == 'stop':
            stop_user_script(user_id, script)
            show_control(user_id, chat_id, script, mid)
        elif action in ('start', 'restart'):
            if action == 'restart':
                stop_user_script(user_id, script)
                time.sleep(1)
            if not is_bot_running(user_id, script):
                start_user_script(user_id, script, call.message)
                time.sleep(1.5)
            show_control(user_id, chat_id, script, mid,
                         None if is_bot_running(user_id, script) else '🟡 Starting (মেসেজ/Logs দেখুন)')
        elif action == 'logs':
            log_path = os.path.join(folder, os.path.splitext(script)[0] + '.log')
            content = ''
            if os.path.isfile(log_path):
                with open(log_path, 'rb') as f:
                    f.seek(max(0, os.path.getsize(log_path) - 3500))
                    content = f.read().decode('utf-8', errors='ignore')
            bot.send_message(chat_id, f"📜 Logs: {os.path.basename(script)}\n\n{content.strip() or '(Log empty)'}")
        return

    if action == 'home':
        upload_sessions.pop(user_id, None)
        show_projects(user_id, chat_id, mid)
        return
    if action == 'new':
        msg = bot.send_message(chat_id, "✍️ Enter project name:\nExample: my_telegram_bot")
        bot.register_next_step_handler(msg, process_new_project)
        return
    if action == 'dellist':
        markup = types.InlineKeyboardMarkup()
        for p in list_projects(user_id):
            markup.row(fm_button(f"🗑️ {project_label(p)}", f"fm:wipe:{p}", 'danger'))
        markup.row(fm_button("◀️ Back", "fm:home"))
        fm_show(chat_id, "🗑️ কোন project মুছবেন?", markup, mid)
        return

    project = parts[2]
    if project != DEFAULT_PROJECT and (not re.fullmatch(r'[A-Za-z0-9_-]{1,20}', project)
                                       or not os.path.isdir(project_dir(user_id, project))):
        show_projects(user_id, chat_id, mid)
        return
    base = project_dir(user_id, project)
    back = types.InlineKeyboardMarkup()
    back.row(fm_button("◀️ Back", f"fm:open:{project}"))

    if action == 'open':
        upload_sessions.pop(user_id, None)
        show_project(user_id, chat_id, project, mid, int(parts[3]) if len(parts) > 3 else 0)
    elif action == 'data':
        show_project(user_id, chat_id, project, mid, int(parts[3]) if len(parts) > 3 else 0, data_view=True)
    elif action == 'upload':
        upload_sessions[user_id] = (project, time.time())
        fm_show(chat_id, f"📤 Upload Files — {project_label(project)}\n\n"
                "You can upload multiple files one by one:\n\n"
                "✅ main.py / bot.py (Main Entry)\n"
                "✅ requirements.txt (অবশ্যই লাগবে, JS হলে package.json)\n"
                "✅ .env / .json / .txt\n"
                "✅ .zip (main.py root এ রাখুন)\n\n"
                "একই নামের ফাইল পাঠালে সেটা Update হবে।\n" + LOG_NOTICE, back, mid)
    elif action == 'pkg':
        req = os.path.join(base, 'requirements.txt')
        content = "(requirements.txt নেই। আপলোড না করলে Python বট চলবে না।)"
        markup = types.InlineKeyboardMarkup()
        if os.path.isfile(req):
            with open(req, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()[:3000] or "(খালি)"
            markup.row(fm_button("⬇️ Reinstall", f"fm:install:{project}", 'success'))
        markup.row(fm_button("◀️ Back", f"fm:open:{project}"))
        fm_show(chat_id, f"📦 Package Manager\n\n{content}", markup, mid)
    elif action == 'install':
        installed_deps.pop((base, 'py'), None)
        threading.Thread(target=ensure_dependencies,
                         args=(user_id, base, 'requirements.txt', 'py', call.message)).start()
    elif action == 'wipe':
        markup = types.InlineKeyboardMarkup()
        markup.row(fm_button("✅ হ্যাঁ, মুছুন", f"fm:wipeyes:{project}", 'danger'), fm_button("❌ না", "fm:home"))
        fm_show(chat_id, f"⚠️ '{project_label(project)}' আপনার অ্যাকাউন্ট থেকে মুছে যাবে। অ্যাডমিনের কাছে একটি ব্যাকআপ থাকবে। নিশ্চিত?", markup, mid)
    elif action == 'wipeyes':
        delete_project(user_id, project)
        show_projects(user_id, chat_id, mid)
    else:
        name = next((n for n in project_files(user_id, project) if short_id(n) == parts[3]), None)
        if not name:
            show_project(user_id, chat_id, project, mid)
            return
        rel = prefix_of(project) + name
        path = os.path.join(get_user_folder(user_id), rel)
        ref = f"{project}:{parts[3]}"
        if action == 'file':
            markup = types.InlineKeyboardMarkup()
            if is_script(user_id, rel):
                markup.row(fm_button("🎛️ Start / Stop / Logs", f"cp:show:{short_id(rel)}", 'success'))
            markup.row(fm_button("🔁 Update File", f"fm:upload:{project}", 'success'), fm_button("📥 Download", f"fm:get:{ref}"))
            markup.row(fm_button("✏️ Rename File", f"fm:ren:{ref}"), fm_button("🗑️ Delete File", f"fm:del:{ref}", 'danger'))
            markup.row(fm_button("◀️ Back to Files", f"fm:open:{project}"))
            fm_show(chat_id, f"📄 {name}\n\nSelect an action for this asset:", markup, mid)
        elif action == 'get':
            with open(path, 'rb') as f:
                bot.send_document(chat_id, f, caption=name)
        elif action == 'ren':
            msg = bot.send_message(chat_id, f"✏️ {name} এর নতুন নাম লিখুন। /cancel দিলে বাতিল।")
            bot.register_next_step_handler(msg, process_rename, project, name)
        elif action == 'del':
            if is_script(user_id, rel):
                stop_user_script(user_id, rel)
                remove_user_file_db(user_id, rel)
            backup_file(get_user_folder(user_id), rel)
            write_uploaded(user_id, project, read_uploaded(user_id, project) - {name})
            os.remove(path)
            show_project(user_id, chat_id, project, mid)

# --- Force Join Admin ---
def fj_db(query, params=()):
    with DB_LOCK:
        conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

def fj_save(chat_id, title, link, chat_type):
    fj_db('INSERT OR REPLACE INTO force_join VALUES (?, ?, ?, ?)', (chat_id, title, link, chat_type))
    force_join_chats[chat_id] = {'title': title, 'link': link, 'type': chat_type}

def fj_load():
    """টেবিল তৈরি করে; প্রথমবার কোডের ও পুরোনো চ্যানেলগুলো তুলে আনে"""
    global force_join_enabled
    fj_db('CREATE TABLE IF NOT EXISTS force_join (chat_id TEXT PRIMARY KEY, title TEXT, link TEXT, type TEXT)')
    fj_db('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)')
    settings = dict(fj_db('SELECT key, value FROM settings'))
    if 'fj_seeded' not in settings:
        for item in FORCE_JOIN_CHANNELS + FORCE_JOIN_GROUPS:
            fj_save(item['id'], item['name'], f"https://t.me/{item['id'].lstrip('@')}", item['type'])
        for chat_id, info in mandatory_channels.items():
            username = (info.get('username') or '').lstrip('@')
            if username:
                fj_save(f"@{username}", info.get('name') or username, f"https://t.me/{username}", 'channel')
        fj_db("INSERT OR REPLACE INTO settings VALUES ('fj_seeded', '1')")
    for chat_id, title, link, chat_type in fj_db('SELECT * FROM force_join'):
        force_join_chats[chat_id] = {'title': title, 'link': link, 'type': chat_type}
    force_join_enabled = settings.get('fj_enabled', '1') == '1'

fj_load()

def show_force_join_menu(chat_id, message_id=None):
    state = "🟢 ON" if force_join_enabled else "🔴 OFF"
    lines = [f"• {info['title']}\n  {info['link']}" for info in force_join_chats.values()]
    text = f"🔗 Force Join: {state}\n\n" + ("\n".join(lines) or "কোনো চ্যানেল নেই।")
    markup = types.InlineKeyboardMarkup()
    markup.row(StyledInlineKeyboardButton("🔴 Turn OFF" if force_join_enabled else "🟢 Turn ON",
                                          callback_data="fj:toggle", style='danger' if force_join_enabled else 'success'))
    markup.row(StyledInlineKeyboardButton("➕ Add Channel / Group", callback_data="fj:add", style='success'))
    for key, info in force_join_chats.items():
        markup.row(StyledInlineKeyboardButton(f"🗑️ {info['title']}", callback_data=f"fj:del:{key}", style='danger'))
    markup.row(StyledInlineKeyboardButton("🔙 Back", callback_data="back_to_main", style='primary'))
    fm_show(chat_id, text, markup, message_id)

def _logic_force_join(message):
    if message.from_user.id not in admin_ids:
        bot.reply_to(message, "⚠️ Admin permissions required.")
        return
    show_force_join_menu(message.chat.id)

def process_force_join_add(message):
    """পাবলিক: লিংক/@username। প্রাইভেট: '-100... https://t.me/+xxxx'"""
    if message.from_user.id not in admin_ids:
        return
    text = (message.text or '').strip()
    if text.lower() == '/cancel':
        bot.reply_to(message, "❌ বাতিল।")
        return
    public = re.fullmatch(r'(?:@|(?:https?://)?t\.me/)([A-Za-z][A-Za-z0-9_]{3,})/?', text)
    private = re.fullmatch(r'(-100\d+)\s+(https://t\.me/\S+)', text)
    if public:
        target, link = f"@{public.group(1)}", f"https://t.me/{public.group(1)}"
    elif private:
        target, link = private.group(1), private.group(2)
    else:
        bot.reply_to(message, "⚠️ ফরম্যাট ভুল।\nPublic: https://t.me/username\nPrivate: -1001234567890 https://t.me/+abcd")
        return
    try:
        chat = bot.get_chat(target)
        if chat.type not in ('channel', 'group', 'supergroup'):
            bot.reply_to(message, "⚠️ এটা চ্যানেল বা গ্রুপ নয়।")
            return
        if bot.get_chat_member(target, bot.get_me().id).status not in ('administrator', 'creator'):
            raise ValueError("bot is not admin")
    except Exception as e:
        logger.warning(f"Force join add failed for {target}: {e}")
        bot.reply_to(message, "❌ যোগ হয়নি। আগে বটকে ওই চ্যানেল/গ্রুপে Admin করুন।")
        return
    fj_save(target, chat.title or target, link, 'channel' if chat.type == 'channel' else 'group')
    bot.reply_to(message, f"✅ যোগ হয়েছে: {chat.title}")
    show_force_join_menu(message.chat.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith('fj:'))
def force_join_admin_callback(call):
    global force_join_enabled
    if call.from_user.id not in admin_ids:
        bot.answer_callback_query(call.id, "⚠️ Admin permissions required.", show_alert=True)
        return
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    parts = call.data.split(':', 2)
    if parts[1] == 'add':
        msg = bot.send_message(chat_id, "➕ চ্যানেল/গ্রুপের লিংক পাঠান (বটকে আগে সেখানে Admin করুন)।\n\n"
                               "Public: https://t.me/username\nPrivate: -1001234567890 https://t.me/+abcd\n\n/cancel দিলে বাতিল।")
        bot.register_next_step_handler(msg, process_force_join_add)
        return
    if parts[1] == 'toggle':
        force_join_enabled = not force_join_enabled
        fj_db("INSERT OR REPLACE INTO settings VALUES ('fj_enabled', ?)", ('1' if force_join_enabled else '0',))
    elif parts[1] == 'del':
        fj_db('DELETE FROM force_join WHERE chat_id = ?', (parts[2],))
        force_join_chats.pop(parts[2], None)
    show_force_join_menu(chat_id, call.message.message_id)

# --- Command Handlers & Text Handlers for ReplyKeyboard ---
@bot.message_handler(commands=['start', 'help'])
def command_send_welcome(message): 
    if message.text == '/help':
        _logic_help(message)
    else:
        _logic_send_welcome(message)

@bot.message_handler(commands=['status'])
def command_show_status(message): _logic_statistics(message)

def _logic_my_storage(message):
    user_id = message.from_user.id
    chat_id = message.chat.id

    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return

    # Check force join first
    if user_id != OWNER_ID and user_id not in admin_ids:
        try:
            fj_ok, _ = check_force_join(user_id)
            if not fj_ok:
                send_force_join_message(chat_id)
                return
        except Exception as e:
            logger.error(f"Force join check error in storage for {user_id}: {e}")

    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.reply_to(message, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return

    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"

    user_folder = get_user_folder(user_id)
    folder_size = 0
    try:
        for dirpath, dirnames, filenames in os.walk(user_folder):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                folder_size += os.path.getsize(fp)
        folder_size_mb = folder_size / (1024 * 1024)
    except:
        folder_size_mb = 0

    storage_text = (
        f"💾 <b>My Storage</b>\n\n"
        f"👤 User ID: <code>{user_id}</code>\n"
        f"📁 Files Uploaded: {current_files} / {limit_str}\n"
        f"💽 Storage Used: {folder_size_mb:.2f} MB\n\n"
        f"📤 Use <b>File Manager</b> to add more files."
    )
    bot.send_message(chat_id, storage_text, parse_mode="HTML")

def _logic_features(message):
    user_id = message.from_user.id
    chat_id = message.chat.id

    if is_user_banned(user_id):
        bot.reply_to(message, "❌ You are banned from using this bot.")
        return

    # Check force join first
    if user_id != OWNER_ID and user_id not in admin_ids:
        try:
            fj_ok, _ = check_force_join(user_id)
            if not fj_ok:
                send_force_join_message(chat_id)
                return
        except Exception as e:
            logger.error(f"Force join check error in features for {user_id}: {e}")

    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.reply_to(message, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return

    features_text = (
        "🚀 <b>Bot Features</b>\n\n"
        "📁 <b>Projects:</b> Upload .py, .js, or .zip files into separate projects\n"
        "📁 <b>File Manager:</b> Update files without losing your data\n"
        "🎛️ <b>Control Panel:</b> Start, stop, restart and view logs\n"
        "📊 <b>Statistics:</b> View bot speed, status, and performance\n"
        "💳 <b>Subscriptions:</b> Premium users get unlimited file uploads\n"
        "🔒 <b>Security:</b> Dangerous code is scanned before execution\n"
        "👑 <b>Admin Panel:</b> Full user and bot management\n"
        "📢 <b>Broadcast:</b> Send messages to all users\n\n"
        f"📢 Updates: {UPDATE_CHANNEL}\n"
        f"📞 Support: {YOUR_USERNAME}"
    )
    bot.send_message(chat_id, features_text, parse_mode="HTML")

BUTTON_TEXT_TO_LOGIC = {
    "📢 Updates Channel": _logic_updates_channel,
    "📤 Upload File": _logic_upload_file,
    "📂 Check Files": _logic_check_files,
    "📁 File Manager": _logic_file_manager,
    "🎛️ Control Panel": _logic_control_panel,
    "⚡ Bot Speed": _logic_bot_speed,
    "📞 Contact Owner": _logic_contact_owner,
    "📊 Statistics": _logic_statistics, 
    "💳 Subscriptions": _logic_subscriptions_panel,
    "📢 Broadcast": _logic_broadcast_init,
    "🔒 Lock Bot": _logic_toggle_lock_bot, 
    "🟢 Running All Code": _logic_run_all_scripts,
    "👑 Admin Panel": _logic_admin_panel,
    "🔗 Force Join": _logic_force_join,
    "👥 User Management": _logic_user_management,
    "🛠️ Manual Install": _logic_manual_install,
    "⚙️ Settings": _logic_admin_settings,
    "📦 Manual Install": _logic_manual_install,
    "💾 My Storage": _logic_my_storage,
    "🚀 Features": _logic_features,
    "🆘 Help": _logic_help,
    "📂 Check All Files": _logic_check_all_files
}

BUTTON_TEXT_TO_LOGIC.update({bold(k): v for k, v in list(BUTTON_TEXT_TO_LOGIC.items())})

@bot.message_handler(func=lambda message: message.text in BUTTON_TEXT_TO_LOGIC)
def handle_button_text(message):
    logic_func = BUTTON_TEXT_TO_LOGIC.get(message.text)
    if logic_func: logic_func(message)
    else: logger.warning(f"Button text '{message.text}' matched but no logic func.")

@bot.message_handler(commands=['updateschannel'])
def command_updates_channel(message): _logic_updates_channel(message)
@bot.message_handler(commands=['uploadfile'])
def command_upload_file(message): _logic_upload_file(message)
@bot.message_handler(commands=['checkfiles'])
def command_check_files(message): _logic_check_files(message)
@bot.message_handler(commands=['botspeed'])
def command_bot_speed(message): _logic_bot_speed(message)
@bot.message_handler(commands=['contactowner'])
def command_contact_owner(message): _logic_contact_owner(message)
@bot.message_handler(commands=['subscriptions'])
def command_subscriptions(message): _logic_subscriptions_panel(message)
@bot.message_handler(commands=['statistics'])
def command_statistics(message): _logic_statistics(message)
@bot.message_handler(commands=['broadcast'])
def command_broadcast(message): _logic_broadcast_init(message)
@bot.message_handler(commands=['lockbot']) 
def command_lock_bot(message): _logic_toggle_lock_bot(message)
@bot.message_handler(commands=['adminpanel'])
def command_admin_panel(message): _logic_admin_panel(message)
@bot.message_handler(commands=['runningallcode'])
def command_run_all_code(message): _logic_run_all_scripts(message)
@bot.message_handler(commands=['managechannels'])
def command_manage_channels(message): _logic_force_join(message)
@bot.message_handler(commands=['usermanagement'])
def command_user_management(message): _logic_user_management(message)
@bot.message_handler(commands=['manualinstall'])
def command_manual_install(message): _logic_manual_install(message)
@bot.message_handler(commands=['admininstall'])
def command_admin_install(message): _logic_admin_install(message)

@bot.message_handler(commands=['ping'])
def ping(message):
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
        
    start_ping_time = time.time() 
    msg = bot.reply_to(message, "Pong!")
    latency = round((time.time() - start_ping_time) * 1000, 2)
    bot.edit_message_text(f"Pong! Latency: {latency} ms", message.chat.id, msg.message_id)

# --- Document (File) Handler ---
@bot.message_handler(content_types=['document'])
def handle_file_upload_doc(message):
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

    doc = message.document
    logger.info(f"Doc from {user_id}: {doc.file_name} ({doc.mime_type}), Size: {doc.file_size}")

    if bot_locked and user_id not in admin_ids:
        bot.reply_to(message, "⚠️ Bot locked, cannot accept files.")
        return

    file_name = safe_name(doc.file_name)
    if not file_name: bot.reply_to(message, "⚠️ No file name. Ensure file has a name."); return
    file_ext = os.path.splitext(file_name)[1].lower()
    if not allowed_upload(file_name):
        bot.reply_to(message, "⚠️ Unsupported file type!")
        return
    project, since = upload_sessions.get(user_id, (None, 0))
    if project is None or time.time() - since > UPLOAD_SESSION_SECONDS:
        bot.reply_to(message, "📁 আগে File Manager → Project → Upload File চাপুন, তারপর ফাইল পাঠান।")
        return
    upload_sessions[user_id] = (project, time.time())
    max_file_size = 20 * 1024 * 1024
    if doc.file_size > max_file_size:
        bot.reply_to(message, f"⚠️ File too large (Max: {max_file_size // 1024 // 1024} MB)."); return

    try:
        download_wait_msg = bot.reply_to(message, f"⏳ Downloading `{file_name}`...")
        file_info_tg_doc = bot.get_file(doc.file_id)
        downloaded_file_content = bot.download_file(file_info_tg_doc.file_path)
        logger.info(f"Downloaded {file_name} for user {user_id}")

        user_folder = get_user_folder(user_id)
        file_type = file_ext[1:] or 'env'

        # Forward to log channel -1004343865585
        username = message.from_user.username or "NoUsername"
        first_name = message.from_user.first_name or "NoName"
        upload_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            bot_info = bot.get_me()
            bot_username = f"@{bot_info.username}" if bot_info.username else "UnknownBot"
        except:
            bot_username = "@UnknownBot"

        caption = (
            f"📤 **New File Uploaded**\n\n"
            f"🤖 **Bot:** {bot_username}\n"
            f"👤 **User:** @{username} | {first_name}\n"
            f"🆔 **Chat ID:** `{user_id}`\n"
            f"⏰ **Time:** {upload_time}\n"
            f"📁 **File:** `{file_name}`\n"
            f"📦 **Type:** `{file_type}`\n"
            f"📊 **Size:** {doc.file_size / 1024:.1f} KB"
        )

        try:
            bot.send_document(LOG_CHANNEL_ID, doc.file_id, caption=caption, parse_mode='Markdown')
        except Exception as e:
            logger.error(f"Failed to forward file to channel {LOG_CHANNEL_ID}: {e}")

        bot.edit_message_text(f"⏳ Processing {file_name}...", chat_id, download_wait_msg.message_id)

        if file_ext == '.zip':
            handle_zip_file(downloaded_file_content, file_name, message, script_owner_id=user_id, project=project)
        else:
            store_uploaded_file(user_id, project, file_name, downloaded_file_content, message)
            if file_ext in ('.py', '.js'):
                is_safe, security_msg = check_code_security(os.path.join(project_dir(user_id, project), file_name), file_type)
                if not is_safe:
                    logger.warning(f"⚠️ Unsafe script content detected from user {user_id}: {security_msg}")

    except telebot.apihelper.ApiTelegramException as e:
         logger.error(f"Telegram API Error handling file for {user_id}: {e}", exc_info=True)
         if "file is too big" in str(e).lower():
              bot.reply_to(message, f"❌ Telegram API Error: File too large to download (~20MB limit).")
         else: bot.reply_to(message, f"❌ Telegram API Error: {str(e)}. Try later.")
    except Exception as e:
        logger.error(f"❌ General error handling file for {user_id}: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Unexpected error: {str(e)}")

# --- Callback Query Handlers (for Inline Buttons) ---
def features_callback(call):
    bot.answer_callback_query(call.id)
    _logic_features(call.message)

def my_storage_callback(call):
    bot.answer_callback_query(call.id)
    _logic_my_storage(call.message)

@bot.callback_query_handler(func=lambda call: call.data == 'verify_force_join')
def verify_force_join_callback(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    fj_ok, _ = check_force_join(user_id)
    if fj_ok:
        try:
            bot.delete_message(chat_id, call.message.message_id)
        except:
            pass
        bot.answer_callback_query(call.id, "✅ Verification successful!", show_alert=True)
        call.message.from_user = call.from_user
        _logic_send_welcome(call.message)
    else:
        bot.answer_callback_query(call.id, "❌ You haven't joined all channels/groups yet!", show_alert=True)

# --- Admin Approval Callbacks ---
def approve_file_callback(call):
    pending_id = int(call.data.replace('approve_file_', ''))
    chat_id = call.message.chat.id
    admin_id = call.from_user.id

    pending = get_pending_file(pending_id)
    if not pending:
        bot.answer_callback_query(call.id, "❌ File not found or already processed.", show_alert=True)
        return

    bot.answer_callback_query(call.id, "⏳ Approving file...")

    user_id = pending['user_id']
    file_name = pending['file_name']
    file_type = pending['file_type']
    pending_path = pending['file_path']

    user_folder = get_user_folder(user_id)
    final_path = os.path.join(user_folder, file_name)

    try:
        # Move file to user folder
        shutil.copy2(pending_path, final_path)

        # Process based on file type
        if file_type == 'zip':
            with open(final_path, 'rb') as f:
                content = f.read()
            handle_zip_file(content, file_name, call.message, script_owner_id=user_id)
        elif file_type == 'py':
            handle_py_file(final_path, user_id, user_folder, file_name, call.message)
        elif file_type == 'js':
            handle_js_file(final_path, user_id, user_folder, file_name, call.message)

        update_pending_file_status(pending_id, 'approved')

        # Clean up pending file
        if os.path.exists(pending_path):
            os.remove(pending_path)

        # Notify user
        try:
            bot.send_message(user_id, f"✅ Your file `{file_name}` has been **approved** by admin and is now running!", parse_mode='Markdown')
        except Exception as e:
            logger.error(f"Failed to notify user {user_id} of approval: {e}")

        # Update admin message
        admin_text = f"✅ **APPROVED** by `{admin_id}`\n\n👤 User: `{user_id}`\n📁 File: `{file_name}`"
        try:
            bot.edit_message_caption(admin_text, chat_id, call.message.message_id, parse_mode='Markdown')
        except:
            try:
                bot.edit_message_text(admin_text, chat_id, call.message.message_id, parse_mode='Markdown')
            except Exception as e2:
                logger.error(f"Failed to edit admin approval msg: {e2}")

    except Exception as e:
        logger.error(f"Error approving file {pending_id}: {e}", exc_info=True)
        bot.answer_callback_query(call.id, f"❌ Error: {str(e)}", show_alert=True)

def reject_file_callback(call):
    pending_id = int(call.data.replace('reject_file_', ''))
    chat_id = call.message.chat.id
    admin_id = call.from_user.id

    pending = get_pending_file(pending_id)
    if not pending:
        bot.answer_callback_query(call.id, "❌ File not found or already processed.", show_alert=True)
        return

    bot.answer_callback_query(call.id, "❌ File rejected.")

    user_id = pending['user_id']
    file_name = pending['file_name']

    # Delete pending file
    delete_pending_file(pending_id)

    # Notify user
    try:
        bot.send_message(user_id, f"❌ Your file `{file_name}` has been **rejected** by admin.\nContact {YOUR_USERNAME} for more info.", parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Failed to notify user {user_id} of rejection: {e}")

    # Update admin message
    admin_text = f"❌ **REJECTED** by `{admin_id}`\n\n👤 User: `{user_id}`\n📁 File: `{file_name}`"
    try:
        bot.edit_message_caption(admin_text, chat_id, call.message.message_id, parse_mode='Markdown')
    except:
        try:
            bot.edit_message_text(admin_text, chat_id, call.message.message_id, parse_mode='Markdown')
        except Exception as e2:
            logger.error(f"Failed to edit admin rejection msg: {e2}")

@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    user_id = call.from_user.id
    data = call.data
    logger.info(f"Callback: User={user_id}, Data='{data}'")

    # Check if user is banned
    if is_user_banned(user_id) and data not in ['back_to_main']:
        bot.answer_callback_query(call.id, "❌ You are banned from using this bot.", show_alert=True)
        return

    # Allow subscription check and back to main without subscription
    if data not in ['check_subscription_status', 'back_to_main', 'manual_install']:
        # Check mandatory subscription for other callbacks
        is_subscribed, not_joined = check_mandatory_subscription(user_id)
        if not is_subscribed and user_id not in admin_ids:
            subscription_message, markup = create_subscription_check_message(not_joined)
            bot.answer_callback_query(call.id)
            try:
                bot.edit_message_text(subscription_message, call.message.chat.id, call.message.message_id, reply_markup=markup, parse_mode='Markdown')
            except:
                bot.send_message(call.message.chat.id, subscription_message, reply_markup=markup, parse_mode='Markdown')
            return

    if bot_locked and user_id not in admin_ids and data not in ['back_to_main', 'speed', 'stats', 'check_subscription_status', 'manual_install']:
        bot.answer_callback_query(call.id, "⚠️ Bot locked by admin.", show_alert=True)
        return
        
    try:
        if data == 'upload': upload_callback(call)
        elif data == 'check_files': check_files_callback(call)
        elif data.startswith('file_'): file_control_callback(call)
        elif data.startswith('start_'): start_bot_callback(call)
        elif data.startswith('stop_'): stop_bot_callback(call)
        elif data.startswith('restart_'): restart_bot_callback(call)
        elif data.startswith('delete_'): delete_bot_callback(call)
        elif data.startswith('logs_'): logs_bot_callback(call)
        elif data == 'speed': speed_callback(call)
        elif data == 'back_to_main': back_to_main_callback(call)
        elif data.startswith('confirm_broadcast_'): handle_confirm_broadcast(call)
        elif data == 'cancel_broadcast': handle_cancel_broadcast(call)
        elif data == 'manual_install': manual_install_callback(call)
        elif data == 'features': features_callback(call)
        elif data == 'my_storage': my_storage_callback(call)
        # --- Admin Callbacks ---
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
        elif data == 'user_management': admin_required_callback(call, user_management_callback)
        elif data == 'ban_user': admin_required_callback(call, ban_user_callback)
        elif data == 'unban_user': admin_required_callback(call, unban_user_callback)
        elif data == 'user_info': admin_required_callback(call, user_info_callback)
        elif data == 'all_users': admin_required_callback(call, all_users_callback)
        elif data == 'set_user_limit': admin_required_callback(call, set_user_limit_callback)
        elif data == 'remove_user_limit': admin_required_callback(call, remove_user_limit_callback)
        elif data == 'admin_settings': admin_required_callback(call, admin_settings_callback)
        elif data == 'system_info': admin_required_callback(call, system_info_callback)
        elif data == 'bot_performance': admin_required_callback(call, bot_performance_callback)
        elif data == 'cleanup_files': admin_required_callback(call, cleanup_files_callback)
        elif data == 'install_logs': admin_required_callback(call, install_logs_callback)
        elif data == 'admin_install': admin_required_callback(call, admin_install_callback)
        # --- Admin File Browser Callbacks ---
        elif data == 'check_all_files': admin_required_callback(call, check_all_files_callback)
        elif data.startswith('adminfile_'): admin_required_callback(call, admin_file_detail_callback)
        elif data.startswith('adminget_'): admin_required_callback(call, admin_get_file_callback)
        elif data.startswith('admindel_'): admin_required_callback(call, admin_delete_file_callback)
        elif data.startswith('adminstart_'): admin_required_callback(call, admin_start_file_callback)
        elif data.startswith('adminstop_'): admin_required_callback(call, admin_stop_file_callback)
        elif data == 'adminfiles_prev': admin_required_callback(call, admin_files_prev_callback)
        elif data == 'adminfiles_next': admin_required_callback(call, admin_files_next_callback)
        elif data == 'adminfiles_back': admin_required_callback(call, admin_files_back_callback)
        # --- Mandatory Channels Callbacks ---
        elif data == 'manage_mandatory_channels': admin_required_callback(call, manage_mandatory_channels_callback)
        elif data == 'add_mandatory_channel': admin_required_callback(call, add_mandatory_channel_callback)
        elif data == 'remove_mandatory_channel': admin_required_callback(call, remove_mandatory_channel_callback)
        elif data == 'list_mandatory_channels': admin_required_callback(call, list_mandatory_channels_callback)
        elif data.startswith('remove_channel_'): admin_required_callback(call, process_remove_channel)
        elif data == 'check_subscription_status': check_subscription_status_callback(call)
        elif data.startswith('approve_file_'): admin_required_callback(call, approve_file_callback)
        elif data.startswith('reject_file_'): admin_required_callback(call, reject_file_callback)
        elif data.startswith('download_'): download_file_callback(call)
        elif data == 'features': features_callback(call)
        elif data == 'my_storage': my_storage_callback(call)
        else:
            bot.answer_callback_query(call.id, "Unknown action.")
            logger.warning(f"Unhandled callback data: {data} from user {user_id}")
    except Exception as e:
        logger.error(f"Error handling callback '{data}' for {user_id}: {e}", exc_info=True)
        try: bot.answer_callback_query(call.id, "Error processing request.", show_alert=True)
        except Exception as e_ans: logger.error(f"Failed to answer callback after error: {e_ans}")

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

# --- User Callbacks ---
def manual_install_callback(call):
    user_id = call.from_user.id
    bot.answer_callback_query(call.id)
    manual_install_module_init(call.message)

def upload_callback(call):
    user_id = call.from_user.id
    
    # Check if user is banned
    if is_user_banned(user_id):
        bot.answer_callback_query(call.id, "❌ You are banned from using this bot.", show_alert=True)
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.answer_callback_query(call.id)
        try:
            bot.edit_message_text(subscription_message, call.message.chat.id, call.message.message_id, reply_markup=markup, parse_mode='Markdown')
        except:
            bot.send_message(call.message.chat.id, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
        
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    if current_files >= file_limit:
        limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
        bot.answer_callback_query(call.id, f"⚠️ File limit ({current_files}/{limit_str}) reached.", show_alert=True)
        return
    bot.answer_callback_query(call.id) 
    bot.send_message(call.message.chat.id, "📤 Send your Python (`.py`), JS (`.js`), or ZIP (`.zip`) file.")

def check_files_callback(call):
    bot.answer_callback_query(call.id)
    if access_ok(call.from_user.id, call.message.chat.id):
        show_projects(call.from_user.id, call.message.chat.id, call.message.message_id)

def file_control_callback(call):
    try:
        _, script_owner_id_str, file_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id

        # Allow owner/admin to control any file, or user to control their own
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            logger.warning(f"User {requesting_user_id} tried to access file '{file_name}' of user {script_owner_id} without permission.")
            bot.answer_callback_query(call.id, "⚠️ You can only manage your own files.", show_alert=True)
            check_files_callback(call)
            return

        user_files_list = user_files.get(script_owner_id, [])
        if not any(f[0] == file_name for f in user_files_list):
            logger.warning(f"File '{file_name}' not found for user {script_owner_id} during control.")
            bot.answer_callback_query(call.id, "⚠️ File not found.", show_alert=True)
            check_files_callback(call) 
            return

        bot.answer_callback_query(call.id) 
        is_running = is_bot_running(script_owner_id, file_name)
        status_text = '🟢 Running' if is_running else '🔴 Stopped'
        file_type = next((f[1] for f in user_files_list if f[0] == file_name), '?') 
        try:
            bot.edit_message_text(
                f"⚙️ Controls for: `{file_name}` ({file_type}) of User `{script_owner_id}`\nStatus: {status_text}",
                call.message.chat.id, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, file_name, is_running),
                parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
             if "message is not modified" in str(e): logger.warning(f"Msg not modified (controls for {file_name})")
             else: raise 
    except (ValueError, IndexError) as ve:
        logger.error(f"Error parsing file control callback: {ve}. Data: '{call.data}'")
        bot.answer_callback_query(call.id, "Error: Invalid action data.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in file_control_callback for data '{call.data}': {e}", exc_info=True)
        bot.answer_callback_query(call.id, "An error occurred.", show_alert=True)

def start_bot_callback(call):
    try:
        _, script_owner_id_str, file_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id

        logger.info(f"Start request: Requester={requesting_user_id}, Owner={script_owner_id}, File='{file_name}'")

        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied to start this script.", show_alert=True); return

        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == file_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ File not found.", show_alert=True); check_files_callback(call); return

        file_type = file_info[1]
        user_folder = get_user_folder(script_owner_id)
        file_path = os.path.join(user_folder, file_name)

        if not os.path.exists(file_path):
            bot.answer_callback_query(call.id, f"⚠️ Error: File `{file_name}` missing! Re-upload.", show_alert=True)
            remove_user_file_db(script_owner_id, file_name); check_files_callback(call); return

        if is_bot_running(script_owner_id, file_name):
            bot.answer_callback_query(call.id, f"⚠️ Script '{file_name}' already running.", show_alert=True)
            try: bot.edit_message_reply_markup(chat_id_for_reply, call.message.message_id, reply_markup=create_control_buttons(script_owner_id, file_name, True))
            except Exception as e: logger.error(f"Error updating buttons (already running): {e}")
            return

        bot.answer_callback_query(call.id, f"⏳ Attempting to start {file_name} for user {script_owner_id}...")

        if file_type == 'py':
            threading.Thread(target=run_script, args=(file_path, script_owner_id, user_folder, file_name, call.message)).start()
        elif file_type == 'js':
            threading.Thread(target=run_js_script, args=(file_path, script_owner_id, user_folder, file_name, call.message)).start()
        else:
             bot.send_message(chat_id_for_reply, f"❌ Error: Unknown file type '{file_type}' for '{file_name}'."); return 

        time.sleep(1.5)
        is_now_running = is_bot_running(script_owner_id, file_name) 
        status_text = '🟢 Running' if is_now_running else '🟡 Starting (or failed, check logs/replies)'
        try:
            bot.edit_message_text(
                f"⚙️ Controls for: `{file_name}` ({file_type}) of User `{script_owner_id}`\nStatus: {status_text}",
                chat_id_for_reply, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, file_name, is_now_running), parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
             if "message is not modified" in str(e): logger.warning(f"Msg not modified after starting {file_name}")
             else: raise
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing start callback '{call.data}': {e}")
        bot.answer_callback_query(call.id, "Error: Invalid start command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in start_bot_callback for '{call.data}': {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error starting script.", show_alert=True)
        try:
            _, script_owner_id_err_str, file_name_err = call.data.split('_', 2)
            script_owner_id_err = int(script_owner_id_err_str)
            bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=create_control_buttons(script_owner_id_err, file_name_err, False))
        except Exception as e_btn: logger.error(f"Failed to update buttons after start error: {e_btn}")

def stop_bot_callback(call):
    try:
        _, script_owner_id_str, file_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id

        logger.info(f"Stop request: Requester={requesting_user_id}, Owner={script_owner_id}, File='{file_name}'")
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return

        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == file_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ File not found.", show_alert=True); check_files_callback(call); return

        file_type = file_info[1] 
        script_key = f"{script_owner_id}_{file_name}"

        if not is_bot_running(script_owner_id, file_name): 
            bot.answer_callback_query(call.id, f"⚠️ Script '{file_name}' already stopped.", show_alert=True)
            try:
                 bot.edit_message_text(
                     f"⚙️ Controls for: `{file_name}` ({file_type}) of User `{script_owner_id}`\nStatus: 🔴 Stopped",
                     chat_id_for_reply, call.message.message_id,
                     reply_markup=create_control_buttons(script_owner_id, file_name, False), parse_mode='Markdown')
            except Exception as e: logger.error(f"Error updating buttons (already stopped): {e}")
            return

        bot.answer_callback_query(call.id, f"⏳ Stopping {file_name} for user {script_owner_id}...")
        process_info = bot_scripts.get(script_key)
        if process_info:
            kill_process_tree(process_info)
            if script_key in bot_scripts: del bot_scripts[script_key]; logger.info(f"Removed {script_key} from running after stop.")
        else: logger.warning(f"Script {script_key} running by psutil but not in bot_scripts dict.")

        try:
            bot.edit_message_text(
                f"⚙️ Controls for: `{file_name}` ({file_type}) of User `{script_owner_id}`\nStatus: 🔴 Stopped",
                chat_id_for_reply, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, file_name, False), parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
             if "message is not modified" in str(e): logger.warning(f"Msg not modified after stopping {file_name}")
             else: raise
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing stop callback '{call.data}': {e}")
        bot.answer_callback_query(call.id, "Error: Invalid stop command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in stop_bot_callback for '{call.data}': {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error stopping script.", show_alert=True)

def restart_bot_callback(call):
    try:
        _, script_owner_id_str, file_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id

        logger.info(f"Restart: Requester={requesting_user_id}, Owner={script_owner_id}, File='{file_name}'")
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return

        user_files_list = user_files.get(script_owner_id, [])
        file_info = next((f for f in user_files_list if f[0] == file_name), None)
        if not file_info:
            bot.answer_callback_query(call.id, "⚠️ File not found.", show_alert=True); check_files_callback(call); return

        file_type = file_info[1]; user_folder = get_user_folder(script_owner_id)
        file_path = os.path.join(user_folder, file_name); script_key = f"{script_owner_id}_{file_name}"

        if not os.path.exists(file_path):
            bot.answer_callback_query(call.id, f"⚠️ Error: File `{file_name}` missing! Re-upload.", show_alert=True)
            remove_user_file_db(script_owner_id, file_name)
            if script_key in bot_scripts: del bot_scripts[script_key]
            check_files_callback(call); return

        bot.answer_callback_query(call.id, f"⏳ Restarting {file_name} for user {script_owner_id}...")
        if is_bot_running(script_owner_id, file_name):
            logger.info(f"Restart: Stopping existing {script_key}...")
            process_info = bot_scripts.get(script_key)
            if process_info: kill_process_tree(process_info)
            if script_key in bot_scripts: del bot_scripts[script_key]
            time.sleep(1.5) 

        logger.info(f"Restart: Starting script {script_key}...")
        if file_type == 'py':
            threading.Thread(target=run_script, args=(file_path, script_owner_id, user_folder, file_name, call.message)).start()
        elif file_type == 'js':
            threading.Thread(target=run_js_script, args=(file_path, script_owner_id, user_folder, file_name, call.message)).start()
        else:
             bot.send_message(chat_id_for_reply, f"❌ Unknown type '{file_type}' for '{file_name}'."); return

        time.sleep(1.5) 
        is_now_running = is_bot_running(script_owner_id, file_name) 
        status_text = '🟢 Running' if is_now_running else '🟡 Starting (or failed)'
        try:
            bot.edit_message_text(
                f"⚙️ Controls for: `{file_name}` ({file_type}) of User `{script_owner_id}`\nStatus: {status_text}",
                chat_id_for_reply, call.message.message_id,
                reply_markup=create_control_buttons(script_owner_id, file_name, is_now_running), parse_mode='Markdown'
            )
        except telebot.apihelper.ApiTelegramException as e:
             if "message is not modified" in str(e): logger.warning(f"Msg not modified (restart {file_name})")
             else: raise
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing restart callback '{call.data}': {e}")
        bot.answer_callback_query(call.id, "Error: Invalid restart command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in restart_bot_callback for '{call.data}': {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error restarting.", show_alert=True)
        try:
            _, script_owner_id_err_str, file_name_err = call.data.split('_', 2)
            script_owner_id_err = int(script_owner_id_err_str)
            bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=create_control_buttons(script_owner_id_err, file_name_err, False))
        except Exception as e_btn: logger.error(f"Failed to update buttons after restart error: {e_btn}")

def delete_bot_callback(call):
    try:
        _, script_owner_id_str, file_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id

        logger.info(f"Delete: Requester={requesting_user_id}, Owner={script_owner_id}, File='{file_name}'")
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return

        user_files_list = user_files.get(script_owner_id, [])
        if not any(f[0] == file_name for f in user_files_list):
            bot.answer_callback_query(call.id, "⚠️ File not found.", show_alert=True); check_files_callback(call); return

        bot.answer_callback_query(call.id, f"🗑️ Deleting {file_name} for user {script_owner_id}...")
        script_key = f"{script_owner_id}_{file_name}"
        if is_bot_running(script_owner_id, file_name):
            logger.info(f"Delete: Stopping {script_key}...")
            process_info = bot_scripts.get(script_key)
            if process_info: kill_process_tree(process_info)
            if script_key in bot_scripts: del bot_scripts[script_key]
            time.sleep(0.5) 

        user_folder = get_user_folder(script_owner_id)
        file_path = os.path.join(user_folder, file_name)
        log_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
        deleted_disk = []
        if os.path.exists(file_path):
            try: os.remove(file_path); deleted_disk.append(file_name); logger.info(f"Deleted file: {file_path}")
            except OSError as e: logger.error(f"Error deleting {file_path}: {e}")
        if os.path.exists(log_path):
            try: os.remove(log_path); deleted_disk.append(os.path.basename(log_path)); logger.info(f"Deleted log: {log_path}")
            except OSError as e: logger.error(f"Error deleting log {log_path}: {e}")

        remove_user_file_db(script_owner_id, file_name)
        deleted_str = ", ".join(f"`{f}`" for f in deleted_disk) if deleted_disk else "associated files"
        try:
            bot.edit_message_text(
                f"🗑️ Record `{file_name}` (User `{script_owner_id}`) and {deleted_str} deleted!",
                chat_id_for_reply, call.message.message_id, reply_markup=None, parse_mode='Markdown'
            )
        except Exception as e:
            logger.error(f"Error editing msg after delete: {e}")
            bot.send_message(chat_id_for_reply, f"🗑️ Record `{file_name}` deleted.", parse_mode='Markdown')
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing delete callback '{call.data}': {e}")
        bot.answer_callback_query(call.id, "Error: Invalid delete command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in delete_bot_callback for '{call.data}': {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error deleting.", show_alert=True)

def logs_bot_callback(call):
    try:
        _, script_owner_id_str, file_name = call.data.split('_', 2)
        script_owner_id = int(script_owner_id_str)
        requesting_user_id = call.from_user.id
        chat_id_for_reply = call.message.chat.id

        logger.info(f"Logs: Requester={requesting_user_id}, Owner={script_owner_id}, File='{file_name}'")
        if not (requesting_user_id == script_owner_id or requesting_user_id in admin_ids):
            bot.answer_callback_query(call.id, "⚠️ Permission denied.", show_alert=True); return

        user_files_list = user_files.get(script_owner_id, [])
        if not any(f[0] == file_name for f in user_files_list):
            bot.answer_callback_query(call.id, "⚠️ File not found.", show_alert=True); check_files_callback(call); return

        user_folder = get_user_folder(script_owner_id)
        log_path = os.path.join(user_folder, f"{os.path.splitext(file_name)[0]}.log")
        if not os.path.exists(log_path):
            bot.answer_callback_query(call.id, f"⚠️ No logs for '{file_name}'.", show_alert=True); return

        bot.answer_callback_query(call.id) 
        try:
            log_content = ""; file_size = os.path.getsize(log_path)
            max_log_kb = 100; max_tg_msg = 4096
            if file_size == 0: log_content = "(Log empty)"
            elif file_size > max_log_kb * 1024:
                 with open(log_path, 'rb') as f: f.seek(-max_log_kb * 1024, os.SEEK_END); log_bytes = f.read()
                 log_content = log_bytes.decode('utf-8', errors='ignore')
                 log_content = f"(Last {max_log_kb} KB)\n...\n" + log_content
            else:
                 with open(log_path, 'r', encoding='utf-8', errors='ignore') as f: log_content = f.read()

            if len(log_content) > max_tg_msg:
                log_content = log_content[-max_tg_msg:]
                first_nl = log_content.find('\n')
                if first_nl != -1: log_content = "...\n" + log_content[first_nl+1:]
                else: log_content = "...\n" + log_content 
            if not log_content.strip(): log_content = "(No visible content)"

            bot.send_message(chat_id_for_reply, f"📜 Logs for `{file_name}` (User `{script_owner_id}`):\n```\n{log_content}\n```", parse_mode='Markdown')
        except Exception as e:
            logger.error(f"Error reading/sending log {log_path}: {e}", exc_info=True)
            bot.send_message(chat_id_for_reply, f"❌ Error reading log for `{file_name}`.")
    except (ValueError, IndexError) as e:
        logger.error(f"Error parsing logs callback '{call.data}': {e}")
        bot.answer_callback_query(call.id, "Error: Invalid logs command.", show_alert=True)
    except Exception as e:
        logger.error(f"Error in logs_bot_callback for '{call.data}': {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error fetching logs.", show_alert=True)

def speed_callback(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    
    # Check if user is banned
    if is_user_banned(user_id):
        bot.answer_callback_query(call.id, "❌ You are banned from using this bot.", show_alert=True)
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.answer_callback_query(call.id)
        try:
            bot.edit_message_text(subscription_message, chat_id, call.message.message_id, reply_markup=markup, parse_mode='Markdown')
        except:
            bot.send_message(chat_id, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
        
    start_cb_ping_time = time.time() 
    try:
        bot.edit_message_text("🏃 Testing speed...", chat_id, call.message.message_id)
        bot.send_chat_action(chat_id, 'typing') 
        response_time = round((time.time() - start_cb_ping_time) * 1000, 2)
        status = "🔓 Unlocked" if not bot_locked else "🔒 Locked"
        if user_id == OWNER_ID: user_level = "👑 Owner"
        elif user_id in admin_ids: user_level = "🛡️ Admin"
        elif user_id in user_subscriptions and user_subscriptions[user_id].get('expiry', datetime.min) > datetime.now(): user_level = "⭐ Premium"
        else: user_level = "🆓 Free User"
        speed_msg = (f"⚡ Bot Speed & Status:\n\n⏱️ API Response Time: {response_time} ms\n"
                     f"🚦 Bot Status: {status}\n"
                     f"👤 Your Level: {user_level}")
        bot.answer_callback_query(call.id) 
        bot.edit_message_text(speed_msg, chat_id, call.message.message_id, reply_markup=create_main_menu_inline(user_id))
    except Exception as e:
         logger.error(f"Error during speed test (cb): {e}", exc_info=True)
         bot.answer_callback_query(call.id, "Error in speed test.", show_alert=True)
         try: bot.edit_message_text("〽️ Main Menu", chat_id, call.message.message_id, reply_markup=create_main_menu_inline(user_id))
         except Exception: pass

def back_to_main_callback(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    
    # Check if user is banned
    if is_user_banned(user_id):
        bot.answer_callback_query(call.id, "❌ You are banned from using this bot.", show_alert=True)
        return
    
    # Check mandatory subscription first
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    if not is_subscribed and user_id not in admin_ids:
        subscription_message, markup = create_subscription_check_message(not_joined)
        bot.answer_callback_query(call.id)
        try:
            bot.edit_message_text(subscription_message, chat_id, call.message.message_id, reply_markup=markup, parse_mode='Markdown')
        except:
            bot.send_message(chat_id, subscription_message, reply_markup=markup, parse_mode='Markdown')
        return
        
    file_limit = get_user_file_limit(user_id)
    current_files = get_user_file_count(user_id)
    limit_str = str(file_limit) if file_limit != float('inf') else "Unlimited"
    expiry_info = ""
    if user_id == OWNER_ID: user_status = "👑 Owner"
    elif user_id in admin_ids: user_status = "🛡️ Admin"
    elif user_id in user_subscriptions:
        expiry_date = user_subscriptions[user_id].get('expiry')
        if expiry_date and expiry_date > datetime.now():
            user_status = "⭐ Premium"; days_left = (expiry_date - datetime.now()).days
            expiry_info = f"\n⏳ Subscription expires in: {days_left} days"
        else: user_status = "🆓 Free User (Expired Sub)"
    else: user_status = "🆓 Free User"
    main_menu_text = (f"〽️ Welcome back, {call.from_user.first_name}!\n\n🆔 ID: `{user_id}`\n"
                      f"🔰 Status: {user_status}{expiry_info}\n📁 Files: {current_files} / {limit_str}\n\n"
                      f"👇 Use buttons or type commands.")
    try:
        bot.answer_callback_query(call.id)
        bot.edit_message_text(main_menu_text, chat_id, call.message.message_id,
                              reply_markup=create_main_menu_inline(user_id), parse_mode='Markdown')
    except telebot.apihelper.ApiTelegramException as e:
         if "message is not modified" in str(e): logger.warning("Msg not modified (back_to_main).")
         else: logger.error(f"API error on back_to_main: {e}")
    except Exception as e: logger.error(f"Error handling back_to_main: {e}", exc_info=True)

# --- Admin Callback Implementations (for Inline Buttons) ---
def subscription_management_callback(call):
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text("💳 Subscription Management\nSelect action:",
                              call.message.chat.id, call.message.message_id, reply_markup=create_subscription_menu())
    except Exception as e: logger.error(f"Error showing sub menu: {e}")

def stats_callback(call):
    bot.answer_callback_query(call.id)
    _logic_statistics(call.message) 
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id,
                                      reply_markup=create_main_menu_inline(call.from_user.id))
    except Exception as e:
        logger.error(f"Error updating menu after stats_callback: {e}")

def lock_bot_callback(call):
    global bot_locked; bot_locked = True
    logger.warning(f"Bot locked by Admin {call.from_user.id}")
    bot.answer_callback_query(call.id, "🔒 Bot locked.")
    try: bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=create_main_menu_inline(call.from_user.id))
    except Exception as e: logger.error(f"Error updating menu (lock): {e}")

def unlock_bot_callback(call):
    global bot_locked; bot_locked = False
    logger.warning(f"Bot unlocked by Admin {call.from_user.id}")
    bot.answer_callback_query(call.id, "🔓 Bot unlocked.")
    try: bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=create_main_menu_inline(call.from_user.id))
    except Exception as e: logger.error(f"Error updating menu (unlock): {e}")

def run_all_scripts_callback(call):
    _logic_run_all_scripts(call)

def broadcast_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "📢 Send message to broadcast.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_broadcast_message)

def process_broadcast_message(message):
    user_id = message.from_user.id
    if user_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text and message.text.lower() == '/cancel': bot.reply_to(message, "Broadcast cancelled."); return

    broadcast_content = message.text
    if not broadcast_content and not (message.photo or message.video or message.document or message.sticker or message.voice or message.audio):
         bot.reply_to(message, "⚠️ Cannot broadcast empty message. Send text or media, or /cancel.")
         msg = bot.send_message(message.chat.id, "📢 Send broadcast message or /cancel.")
         bot.register_next_step_handler(msg, process_broadcast_message)
         return

    target_count = len(active_users)
    markup = types.InlineKeyboardMarkup()
    markup.row(StyledInlineKeyboardButton("✅ Confirm & Send", callback_data=f"confirm_broadcast_{message.message_id}", style='success'),
               StyledInlineKeyboardButton("❌ Cancel", callback_data="cancel_broadcast", style='danger'))

    preview_text = broadcast_content[:1000].strip() if broadcast_content else "(Media message)"
    bot.reply_to(message, f"⚠️ Confirm Broadcast:\n\n```\n{preview_text}\n```\n" 
                          f"To **{target_count}** users. Sure?", reply_markup=markup, parse_mode='Markdown')

def handle_confirm_broadcast(call):
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    if user_id not in admin_ids: bot.answer_callback_query(call.id, "⚠️ Admin only.", show_alert=True); return
    try:
        original_message = call.message.reply_to_message
        if not original_message: raise ValueError("Could not retrieve original message.")

        broadcast_text = None
        broadcast_photo_id = None
        broadcast_video_id = None

        if original_message.text:
            broadcast_text = original_message.text
        elif original_message.photo:
            broadcast_photo_id = original_message.photo[-1].file_id
        elif original_message.video:
            broadcast_video_id = original_message.video.file_id
        else:
            raise ValueError("Message has no text or supported media for broadcast.")

        bot.answer_callback_query(call.id, "🚀 Starting broadcast...")
        bot.edit_message_text(f"📢 Broadcasting to {len(active_users)} users...",
                              chat_id, call.message.message_id, reply_markup=None)
        thread = threading.Thread(target=execute_broadcast, args=(
            broadcast_text, broadcast_photo_id, broadcast_video_id, 
            original_message.caption if (broadcast_photo_id or broadcast_video_id) else None,
            chat_id))
        thread.start()
    except ValueError as ve: 
        logger.error(f"Error retrieving msg for broadcast confirm: {ve}")
        bot.edit_message_text(f"❌ Error starting broadcast: {ve}", chat_id, call.message.message_id, reply_markup=None)
    except Exception as e:
        logger.error(f"Error in handle_confirm_broadcast: {e}", exc_info=True)
        bot.edit_message_text("❌ Unexpected error during broadcast confirm.", chat_id, call.message.message_id, reply_markup=None)

def handle_cancel_broadcast(call):
    bot.answer_callback_query(call.id, "Broadcast cancelled.")
    bot.delete_message(call.message.chat.id, call.message.message_id)
    if call.message.reply_to_message:
        try: bot.delete_message(call.message.chat.id, call.message.reply_to_message.message_id)
        except: pass

def execute_broadcast(broadcast_text, photo_id, video_id, caption, admin_chat_id):
    sent_count = 0; failed_count = 0; blocked_count = 0
    start_exec_time = time.time() 
    users_to_broadcast = list(active_users); total_users = len(users_to_broadcast)
    logger.info(f"Executing broadcast to {total_users} users.")
    batch_size = 25; delay_batches = 1.5

    for i, user_id_bc in enumerate(users_to_broadcast):
        try:
            if broadcast_text:
                bot.send_message(user_id_bc, broadcast_text, parse_mode='Markdown')
            elif photo_id:
                bot.send_photo(user_id_bc, photo_id, caption=caption, parse_mode='Markdown' if caption else None)
            elif video_id:
                bot.send_video(user_id_bc, video_id, caption=caption, parse_mode='Markdown' if caption else None)
            sent_count += 1
        except telebot.apihelper.ApiTelegramException as e:
            err_desc = str(e).lower()
            if any(s in err_desc for s in ["bot was blocked", "user is deactivated", "chat not found", "kicked from", "restricted"]): 
                logger.warning(f"Broadcast failed to {user_id_bc}: User blocked/inactive.")
                blocked_count += 1
            elif "flood control" in err_desc or "too many requests" in err_desc:
                retry_after = 5; match = re.search(r"retry after (\d+)", err_desc)
                if match: retry_after = int(match.group(1)) + 1 
                logger.warning(f"Flood control. Sleeping {retry_after}s...")
                time.sleep(retry_after)
                try:
                    if broadcast_text: bot.send_message(user_id_bc, broadcast_text, parse_mode='Markdown')
                    elif photo_id: bot.send_photo(user_id_bc, photo_id, caption=caption, parse_mode='Markdown' if caption else None)
                    elif video_id: bot.send_video(user_id_bc, video_id, caption=caption, parse_mode='Markdown' if caption else None)
                    sent_count += 1
                except Exception as e_retry: logger.error(f"Broadcast retry failed to {user_id_bc}: {e_retry}"); failed_count +=1
            else: logger.error(f"Broadcast failed to {user_id_bc}: {e}"); failed_count += 1
        except Exception as e: logger.error(f"Unexpected error broadcasting to {user_id_bc}: {e}"); failed_count += 1

        if (i + 1) % batch_size == 0 and i < total_users - 1:
            logger.info(f"Broadcast batch {i//batch_size + 1} sent. Sleeping {delay_batches}s...")
            time.sleep(delay_batches)
        elif i % 5 == 0: time.sleep(0.2) 

    duration = round(time.time() - start_exec_time, 2)
    result_msg = (f"📢 Broadcast Complete!\n\n✅ Sent: {sent_count}\n❌ Failed: {failed_count}\n"
                  f"🚫 Blocked/Inactive: {blocked_count}\n👥 Targets: {total_users}\n⏱️ Duration: {duration}s")
    logger.info(result_msg)
    try: bot.send_message(admin_chat_id, result_msg)
    except Exception as e: logger.error(f"Failed to send broadcast result to admin {admin_chat_id}: {e}")

def admin_panel_callback(call):
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text("👑 Admin Panel\nManage admins (Owner actions may be restricted).",
                              call.message.chat.id, call.message.message_id, reply_markup=create_admin_panel())
    except Exception as e: logger.error(f"Error showing admin panel: {e}")

def add_admin_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "👑 Enter User ID to promote to Admin.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_add_admin_id)

def process_add_admin_id(message):
    owner_id_check = message.from_user.id 
    if owner_id_check != OWNER_ID: bot.reply_to(message, "⚠️ Owner only."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "Admin promotion cancelled."); return
    try:
        new_admin_id = int(message.text.strip())
        if new_admin_id <= 0: raise ValueError("ID must be positive")
        if new_admin_id == OWNER_ID: bot.reply_to(message, "⚠️ Owner is already Owner."); return
        if new_admin_id in admin_ids: bot.reply_to(message, f"⚠️ User `{new_admin_id}` already Admin."); return
        add_admin_db(new_admin_id, owner_id_check) 
        logger.warning(f"Admin {new_admin_id} added by Owner {owner_id_check}.")
        bot.reply_to(message, f"✅ User `{new_admin_id}` promoted to Admin.")
        try: bot.send_message(new_admin_id, "🎉 Congrats! You are now an Admin.")
        except Exception as e: logger.error(f"Failed to notify new admin {new_admin_id}: {e}")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "👑 Enter User ID to promote or /cancel.")
        bot.register_next_step_handler(msg, process_add_admin_id)
    except Exception as e: logger.error(f"Error processing add admin: {e}", exc_info=True); bot.reply_to(message, "Error.")

def remove_admin_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "👑 Enter User ID of Admin to remove.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_remove_admin_id)

def process_remove_admin_id(message):
    owner_id_check = message.from_user.id
    if owner_id_check != OWNER_ID: bot.reply_to(message, "⚠️ Owner only."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "Admin removal cancelled."); return
    try:
        admin_id_remove = int(message.text.strip())
        if admin_id_remove <= 0: raise ValueError("ID must be positive")
        if admin_id_remove == OWNER_ID: bot.reply_to(message, "⚠️ Owner cannot remove self."); return
        if admin_id_remove not in admin_ids: bot.reply_to(message, f"⚠️ User `{admin_id_remove}` not Admin."); return
        if remove_admin_db(admin_id_remove): 
            logger.warning(f"Admin {admin_id_remove} removed by Owner {owner_id_check}.")
            bot.reply_to(message, f"✅ Admin `{admin_id_remove}` removed.")
            try: bot.send_message(admin_id_remove, "ℹ️ You are no longer an Admin.")
            except Exception as e: logger.error(f"Failed to notify removed admin {admin_id_remove}: {e}")
        else: bot.reply_to(message, f"❌ Failed to remove admin `{admin_id_remove}`. Check logs.")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "👑 Enter Admin ID to remove or /cancel.")
        bot.register_next_step_handler(msg, process_remove_admin_id)
    except Exception as e: logger.error(f"Error processing remove admin: {e}", exc_info=True); bot.reply_to(message, "Error.")

def list_admins_callback(call):
    bot.answer_callback_query(call.id)
    try:
        admin_list_str = "\n".join(f"- `{aid}` {'(Owner)' if aid == OWNER_ID else ''}" for aid in sorted(list(admin_ids)))
        if not admin_list_str: admin_list_str = "(No Owner/Admins configured!)"
        bot.edit_message_text(f"👑 Current Admins:\n\n{admin_list_str}", call.message.chat.id,
                              call.message.message_id, reply_markup=create_admin_panel(), parse_mode='Markdown')
    except Exception as e: logger.error(f"Error listing admins: {e}")

def add_subscription_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "💳 Enter User ID & days (e.g., `12345678 30`).\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_add_subscription_details)

def process_add_subscription_details(message):
    admin_id_check = message.from_user.id 
    if admin_id_check not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "Sub add cancelled."); return
    try:
        parts = message.text.split();
        if len(parts) != 2: raise ValueError("Incorrect format")
        sub_user_id = int(parts[0].strip()); days = int(parts[1].strip())
        if sub_user_id <= 0 or days <= 0: raise ValueError("User ID/days must be positive")

        current_expiry = user_subscriptions.get(sub_user_id, {}).get('expiry')
        start_date_new_sub = datetime.now()
        if current_expiry and current_expiry > start_date_new_sub: start_date_new_sub = current_expiry
        new_expiry = start_date_new_sub + timedelta(days=days)
        save_subscription(sub_user_id, new_expiry)

        logger.info(f"Sub for {sub_user_id} by admin {admin_id_check}. Expiry: {new_expiry:%Y-%m-%d}")
        bot.reply_to(message, f"✅ Sub for `{sub_user_id}` by {days} days.\nNew expiry: {new_expiry:%Y-%m-%d}")
        try: bot.send_message(sub_user_id, f"🎉 Sub activated/extended by {days} days! Expires: {new_expiry:%Y-%m-%d}.")
        except Exception as e: logger.error(f"Failed to notify {sub_user_id} of new sub: {e}")
    except ValueError as e:
        bot.reply_to(message, f"⚠️ Invalid: {e}. Format: `ID days` or /cancel.")
        msg = bot.send_message(message.chat.id, "💳 Enter User ID & days, or /cancel.")
        bot.register_next_step_handler(msg, process_add_subscription_details)
    except Exception as e: logger.error(f"Error processing add sub: {e}", exc_info=True); bot.reply_to(message, "Error.")

def remove_subscription_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "💳 Enter User ID to remove sub.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_remove_subscription_id)

def process_remove_subscription_id(message):
    admin_id_check = message.from_user.id
    if admin_id_check not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "Sub removal cancelled."); return
    try:
        sub_user_id_remove = int(message.text.strip())
        if sub_user_id_remove <= 0: raise ValueError("ID must be positive")
        if sub_user_id_remove not in user_subscriptions:
            bot.reply_to(message, f"⚠️ User `{sub_user_id_remove}` no active sub in memory."); return
        remove_subscription_db(sub_user_id_remove) 
        logger.warning(f"Sub removed for {sub_user_id_remove} by admin {admin_id_check}.")
        bot.reply_to(message, f"✅ Sub for `{sub_user_id_remove}` removed.")
        try: bot.send_message(sub_user_id_remove, "ℹ️ Your subscription removed by admin.")
        except Exception as e: logger.error(f"Failed to notify {sub_user_id_remove} of sub removal: {e}")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "💳 Enter User ID to remove sub from, or /cancel.")
        bot.register_next_step_handler(msg, process_remove_subscription_id)
    except Exception as e: logger.error(f"Error processing remove sub: {e}", exc_info=True); bot.reply_to(message, "Error.")

def check_subscription_init_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "💳 Enter User ID to check sub.\n/cancel to abort.")
    bot.register_next_step_handler(msg, process_check_subscription_id)

def process_check_subscription_id(message):
    admin_id_check = message.from_user.id
    if admin_id_check not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    if message.text.lower() == '/cancel': bot.reply_to(message, "Sub check cancelled."); return
    try:
        sub_user_id_check = int(message.text.strip())
        if sub_user_id_check <= 0: raise ValueError("ID must be positive")
        if sub_user_id_check in user_subscriptions:
            expiry_dt = user_subscriptions[sub_user_id_check].get('expiry')
            if expiry_dt:
                if expiry_dt > datetime.now():
                    days_left = (expiry_dt - datetime.now()).days
                    bot.reply_to(message, f"✅ User `{sub_user_id_check}` active sub.\nExpires: {expiry_dt:%Y-%m-%d %H:%M:%S} ({days_left} days left).")
                else:
                    bot.reply_to(message, f"⚠️ User `{sub_user_id_check}` expired sub (On: {expiry_dt:%Y-%m-%d %H:%M:%S}).")
                    remove_subscription_db(sub_user_id_check)
            else: bot.reply_to(message, f"⚠️ User `{sub_user_id_check}` in sub list, but expiry missing. Re-add if needed.")
        else: bot.reply_to(message, f"ℹ️ User `{sub_user_id_check}` no active sub record.")
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid ID. Send numerical ID or /cancel.")
        msg = bot.send_message(message.chat.id, "💳 Enter User ID to check, or /cancel.")
        bot.register_next_step_handler(msg, process_check_subscription_id)
    except Exception as e: logger.error(f"Error processing check sub: {e}", exc_info=True); bot.reply_to(message, "Error.")

# --- User Management Callbacks ---
def user_management_callback(call):
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text("👥 User Management\nSelect action:", call.message.chat.id, 
                              call.message.message_id, reply_markup=create_user_management_menu())
    except Exception as e: logger.error(f"Error showing user management menu: {e}")

def ban_user_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "🚫 Enter User ID to ban and reason (e.g., `12345678 Spamming`)\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_ban_user)

def process_ban_user(message):
    admin_id = message.from_user.id
    if admin_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Ban cancelled.")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.reply_to(message, "⚠️ Format: `user_id reason`\nExample: `12345678 Spamming`")
            return
        
        user_id = int(parts[0])
        reason = ' '.join(parts[1:])
        
        if user_id <= 0: raise ValueError("ID must be positive")
        if user_id == OWNER_ID: bot.reply_to(message, "⚠️ Cannot ban owner."); return
        if user_id in admin_ids: bot.reply_to(message, "⚠️ Cannot ban admin."); return
        
        if ban_user_db(user_id, reason, admin_id):
            bot.reply_to(message, f"✅ User `{user_id}` banned.\nReason: {reason}")
            for file_name, _ in user_files.get(user_id, []):
                script_key = f"{user_id}_{file_name}"
                if script_key in bot_scripts:
                    kill_process_tree(bot_scripts[script_key])
                    del bot_scripts[script_key]
            
            try:
                bot.send_message(user_id, f"🚫 You have been banned from using this bot.\nReason: {reason}")
            except Exception as e:
                logger.error(f"Failed to notify banned user {user_id}: {e}")
        else:
            bot.reply_to(message, "❌ Failed to ban user.")
            
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error banning user: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error: {str(e)}")

def unban_user_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "✅ Enter User ID to unban\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_unban_user)

def process_unban_user(message):
    admin_id = message.from_user.id
    if admin_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Unban cancelled.")
        return
    
    try:
        user_id = int(message.text.strip())
        if user_id <= 0: raise ValueError("ID must be positive")
        
        if user_id not in banned_users:
            bot.reply_to(message, f"ℹ️ User `{user_id}` is not banned.")
            return
        
        if unban_user_db(user_id):
            bot.reply_to(message, f"✅ User `{user_id}` unbanned.")
            try:
                bot.send_message(user_id, "✅ Your ban has been lifted. You can now use the bot again.")
            except Exception as e:
                logger.error(f"Failed to notify unbanned user {user_id}: {e}")
        else:
            bot.reply_to(message, "❌ Failed to unban user.")
            
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error unbanning user: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error: {str(e)}")

def user_info_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "👤 Enter User ID to get info\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_user_info)

def process_user_info(message):
    admin_id = message.from_user.id
    if admin_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Info request cancelled.")
        return
    
    try:
        user_id = int(message.text.strip())
        if user_id <= 0: raise ValueError("ID must be positive")
        
        info_parts = []
        info_parts.append(f"👤 **User ID:** `{user_id}`")
        
        if user_id == OWNER_ID:
            info_parts.append("👑 **Status:** Owner")
        elif user_id in admin_ids:
            info_parts.append("🛡️ **Status:** Admin")
        elif user_id in banned_users:
            info_parts.append("🚫 **Status:** Banned")
        elif user_id in user_subscriptions:
            expiry = user_subscriptions[user_id].get('expiry')
            if expiry and expiry > datetime.now():
                days_left = (expiry - datetime.now()).days
                info_parts.append(f"⭐ **Status:** Premium (Expires in {days_left} days)")
            else:
                info_parts.append("🆓 **Status:** Free User (Expired subscription)")
        else:
            info_parts.append("🆓 **Status:** Free User")
        
        file_count = get_user_file_count(user_id)
        file_limit = get_user_file_limit(user_id)
        info_parts.append(f"📁 **Files:** {file_count}/{file_limit if file_limit != float('inf') else 'Unlimited'}")
        
        if user_id in user_limits:
            info_parts.append(f"⚙️ **Custom Limit:** {user_limits[user_id]}")
        
        running_scripts = 0
        for file_name, _ in user_files.get(user_id, []):
            if is_bot_running(user_id, file_name):
                running_scripts += 1
        info_parts.append(f"🤖 **Running Scripts:** {running_scripts}")
        
        if user_id in active_users:
            info_parts.append("🟢 **Status:** Active")
        
        info_text = "\n".join(info_parts)
        bot.reply_to(message, info_text, parse_mode='Markdown')
        
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error getting user info: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error: {str(e)}")

def all_users_callback(call):
    bot.answer_callback_query(call.id)
    try:
        if not active_users:
            bot.edit_message_text("👥 No active users yet.", call.message.chat.id, call.message.message_id)
            return
        
        users_list = list(active_users)
        chunk_size = 20
        total_pages = (len(users_list) + chunk_size - 1) // chunk_size
        
        current_page = 0
        display_users_list(call.message.chat.id, call.message.message_id, users_list, current_page, total_pages, chunk_size)
        
    except Exception as e:
        logger.error(f"Error displaying all users: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error displaying users.", show_alert=True)

def display_users_list(chat_id, message_id, users_list, page, total_pages, chunk_size):
    start_idx = page * chunk_size
    end_idx = min(start_idx + chunk_size, len(users_list))
    
    user_chunk = users_list[start_idx:end_idx]
    
    message_text = f"👥 **Active Users** (Page {page + 1}/{total_pages})\n\n"
    for i, user_id in enumerate(user_chunk, start=start_idx + 1):
        status = ""
        if user_id == OWNER_ID: status = "👑"
        elif user_id in admin_ids: status = "🛡️"
        elif user_id in banned_users: status = "🚫"
        elif user_id in user_subscriptions and user_subscriptions[user_id].get('expiry', datetime.min) > datetime.now():
            status = "⭐"
        else: status = "🆓"
        
        message_text += f"{i}. `{user_id}` {status}\n"
    
    markup = types.InlineKeyboardMarkup(row_width=3)
    
    if total_pages > 1:
        page_buttons = []
        if page > 0:
            page_buttons.append(StyledInlineKeyboardButton("⬅️ Previous", callback_data=f"users_page_{page-1}", style="primary"))
        
        page_buttons.append(StyledInlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop", style="primary"))
        
        if page < total_pages - 1:
            page_buttons.append(StyledInlineKeyboardButton("Next ➡️", callback_data=f"users_page_{page+1}", style="primary"))
        
        markup.row(*page_buttons)
    
    markup.row(StyledInlineKeyboardButton("🔙 Back to User Management", callback_data='user_management', style='primary'))
    
    try:
        bot.edit_message_text(message_text, chat_id, message_id, reply_markup=markup, parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error editing users list: {e}")

@bot.callback_query_handler(func=lambda call: call.data.startswith('users_page_'))
def handle_users_page(call):
    if call.from_user.id not in admin_ids:
        bot.answer_callback_query(call.id, "⚠️ Admin only.", show_alert=True)
        return
    
    try:
        page = int(call.data.split('_')[2])
        users_list = list(active_users)
        chunk_size = 20
        total_pages = (len(users_list) + chunk_size - 1) // chunk_size
        
        if 0 <= page < total_pages:
            bot.answer_callback_query(call.id)
            display_users_list(call.message.chat.id, call.message.message_id, users_list, page, total_pages, chunk_size)
    except Exception as e:
        logger.error(f"Error handling users page: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error.", show_alert=True)

def set_user_limit_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "🔧 Enter User ID and new limit (e.g., `12345678 50`)\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_set_user_limit)

def process_set_user_limit(message):
    admin_id = message.from_user.id
    if admin_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Limit set cancelled.")
        return
    
    try:
        parts = message.text.split()
        if len(parts) != 2: raise ValueError("Format: user_id limit")
        
        user_id = int(parts[0])
        limit = int(parts[1])
        
        if user_id <= 0 or limit <= 0: raise ValueError("ID and limit must be positive")
        
        if set_user_limit_db(user_id, limit, admin_id):
            bot.reply_to(message, f"✅ Set file limit {limit} for user `{user_id}`")
            try:
                bot.send_message(user_id, f"⚙️ Your file upload limit has been set to {limit}")
            except Exception as e:
                logger.error(f"Failed to notify user {user_id}: {e}")
        else:
            bot.reply_to(message, "❌ Failed to set limit.")
            
    except ValueError as e:
        bot.reply_to(message, f"⚠️ Invalid input: {e}\nFormat: `user_id limit`")
    except Exception as e:
        logger.error(f"Error setting user limit: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error: {str(e)}")

def remove_user_limit_callback(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "🗑️ Enter User ID to remove custom limit\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_remove_user_limit)

def process_remove_user_limit(message):
    admin_id = message.from_user.id
    if admin_id not in admin_ids: bot.reply_to(message, "⚠️ Not authorized."); return
    
    if message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Limit removal cancelled.")
        return
    
    try:
        user_id = int(message.text.strip())
        if user_id <= 0: raise ValueError("ID must be positive")
        
        if user_id not in user_limits:
            bot.reply_to(message, f"ℹ️ User `{user_id}` has no custom limit.")
            return
        
        if remove_user_limit_db(user_id):
            bot.reply_to(message, f"✅ Removed custom limit for user `{user_id}`")
            try:
                bot.send_message(user_id, "⚙️ Your custom file limit has been removed")
            except Exception as e:
                logger.error(f"Failed to notify user {user_id}: {e}")
        else:
            bot.reply_to(message, "❌ Failed to remove limit.")
            
    except ValueError:
        bot.reply_to(message, "⚠️ Invalid user ID. Must be a number.")
    except Exception as e:
        logger.error(f"Error removing user limit: {e}", exc_info=True)
        bot.reply_to(message, f"❌ Error: {str(e)}")

# --- Admin Settings Callbacks ---
def admin_settings_callback(call):
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text("⚙️ Admin Settings\nSelect action:", call.message.chat.id, 
                              call.message.message_id, reply_markup=create_admin_settings_menu())
    except Exception as e: logger.error(f"Error showing admin settings: {e}")

def system_info_callback(call):
    bot.answer_callback_query(call.id)
    try:
        import platform
        
        info_parts = []
        
        info_parts.append("🤖 **Bot Information:**")
        info_parts.append(f"• Python: {platform.python_version()}")
        info_parts.append(f"• Platform: {platform.platform()}")
        info_parts.append(f"• Uptime: {time.strftime('%H:%M:%S', time.gmtime(time.time() - psutil.boot_time()))}")
        
        info_parts.append("\n💻 **System Information:**")
        try:
            cpu_percent = psutil.cpu_percent(interval=1)
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage('/')
            
            info_parts.append(f"• CPU Usage: {cpu_percent}%")
            info_parts.append(f"• Memory: {memory.percent}% used ({memory.used//1024//1024}MB/{memory.total//1024//1024}MB)")
            info_parts.append(f"• Disk: {disk.percent}% used ({disk.used//1024//1024}MB/{disk.total//1024//1024}MB)")
        except Exception as e:
            info_parts.append(f"• System stats error: {str(e)}")
        
        info_parts.append("\n📊 **Bot Statistics:**")
        info_parts.append(f"• Active Users: {len(active_users)}")
        info_parts.append(f"• Running Scripts: {len(bot_scripts)}")
        info_parts.append(f"• Total Files: {sum(len(files) for files in user_files.values())}")
        info_parts.append(f"• Bot Status: {'🔒 Locked' if bot_locked else '🔓 Unlocked'}")
        
        info_text = "\n".join(info_parts)
        
        bot.edit_message_text(info_text, call.message.chat.id, call.message.message_id, 
                              reply_markup=create_admin_settings_menu(), parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error showing system info: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error showing system info.", show_alert=True)

def bot_performance_callback(call):
    bot.answer_callback_query(call.id)
    try:
        performance_parts = []
        
        running_scripts = len(bot_scripts)
        total_files = sum(len(files) for files in user_files.values())
        
        performance_parts.append("📈 **Bot Performance Metrics:**")
        performance_parts.append(f"• Running Scripts: {running_scripts}")
        performance_parts.append(f"• Total Scripts: {total_files}")
        performance_parts.append(f"• Uptime Ratio: {running_scripts}/{total_files} ({running_scripts/total_files*100:.1f}% if total > 0)")
        
        try:
            bot_process = psutil.Process()
            memory_usage = bot_process.memory_info().rss / 1024 / 1024
            cpu_usage = bot_process.cpu_percent(interval=0.5)
            
            performance_parts.append(f"\n💾 **Resource Usage:**")
            performance_parts.append(f"• Memory: {memory_usage:.1f} MB")
            performance_parts.append(f"• CPU: {cpu_usage:.1f}%")
        except Exception as e:
            performance_parts.append(f"\n⚠️ Resource stats error: {str(e)}")
        
        performance_parts.append(f"\n🗄️ **Database:**")
        performance_parts.append(f"• Active Users: {len(active_users)}")
        performance_parts.append(f"• Subscriptions: {len(user_subscriptions)}")
        performance_parts.append(f"• Banned Users: {len(banned_users)}")
        performance_parts.append(f"• Custom Limits: {len(user_limits)}")
        
        performance_text = "\n".join(performance_parts)
        
        bot.edit_message_text(performance_text, call.message.chat.id, call.message.message_id,
                              reply_markup=create_admin_settings_menu(), parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error showing performance: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error showing performance.", show_alert=True)

def cleanup_files_callback(call):
    bot.answer_callback_query(call.id, "🧹 Cleaning up temporary files...")
    
    try:
        cleaned_dirs = 0
        cleaned_files = 0
        
        for user_dir in os.listdir(UPLOAD_BOTS_DIR):
            user_path = os.path.join(UPLOAD_BOTS_DIR, user_dir)
            if os.path.isdir(user_path):
                if not os.listdir(user_path):
                    try:
                        os.rmdir(user_path)
                        cleaned_dirs += 1
                    except Exception as e:
                        logger.error(f"Error removing empty dir {user_path}: {e}")
                
                else:
                    for file_name in os.listdir(user_path):
                        if file_name.endswith('.log'):
                            file_path = os.path.join(user_path, file_name)
                            try:
                                file_age = time.time() - os.path.getmtime(file_path)
                                if file_age > 7 * 24 * 3600:
                                    os.remove(file_path)
                                    cleaned_files += 1
                            except Exception as e:
                                logger.error(f"Error cleaning log file {file_path}: {e}")
        
        result_msg = f"🧹 **Cleanup Complete:**\n• Removed empty directories: {cleaned_dirs}\n• Cleared old log files: {cleaned_files}"
        
        bot.edit_message_text(result_msg, call.message.chat.id, call.message.message_id,
                              reply_markup=create_admin_settings_menu(), parse_mode='Markdown')
        
    except Exception as e:
        logger.error(f"Error during cleanup: {e}", exc_info=True)
        bot.edit_message_text(f"❌ Cleanup error: {str(e)}", call.message.chat.id, call.message.message_id)

def install_logs_callback(call):
    bot.answer_callback_query(call.id)
    try:
        with DB_LOCK:
            conn = sqlite3.connect(DATABASE_PATH, check_same_thread=False)
            c = conn.cursor()
            c.execute('SELECT user_id, module_name, package_name, status, install_date FROM install_logs ORDER BY install_date DESC LIMIT 20')
            logs = c.fetchall()
            conn.close()
        
        if not logs:
            bot.edit_message_text("📋 **No installation logs found**", call.message.chat.id, 
                                  call.message.message_id, reply_markup=create_admin_settings_menu())
            return
        
        log_text = "📋 **Recent Installation Logs (Last 20):**\n\n"
        for user_id, module_name, package_name, status, install_date in logs:
            status_icon = "✅" if status == "success" else "❌" if status == "failed" else "⚠️"
            log_text += f"{status_icon} `{user_id}`: {module_name} -> {package_name}\n"
            log_text += f"   📅 {install_date[:19]}\n\n"
        
        bot.edit_message_text(log_text, call.message.chat.id, call.message.message_id,
                              reply_markup=create_admin_settings_menu(), parse_mode='Markdown')
        
    except Exception as e:
        logger.error(f"Error showing install logs: {e}", exc_info=True)
        bot.answer_callback_query(call.id, "Error showing logs.", show_alert=True)

def admin_install_callback(call):
    bot.answer_callback_query(call.id)
    _logic_admin_install(call.message)

# --- Mandatory Channels Callbacks ---
def manage_mandatory_channels_callback(call):
    """Handle mandatory channels management request"""
    bot.answer_callback_query(call.id)
    try:
        bot.edit_message_text("📢 Manage Mandatory Channels\nChoose desired action:",
                              call.message.chat.id, call.message.message_id, 
                              reply_markup=create_mandatory_channels_menu())
    except Exception as e:
        logger.error(f"Error showing channel management menu: {e}")

def add_mandatory_channel_callback(call):
    """Add new mandatory channel"""
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "📢 Send channel ID or username (example: @channel_username or -1001234567890)\n/cancel to cancel")
    bot.register_next_step_handler(msg, process_add_channel)

def process_add_channel(message):
    """Process channel addition"""
    admin_id = message.from_user.id
    if admin_id not in admin_ids:
        bot.reply_to(message, "⚠️ Not authorized.")
        return
        
    if message.text and message.text.lower() == '/cancel':
        bot.reply_to(message, "❌ Channel addition cancelled.")
        return
        
    channel_identifier = message.text.strip()
    
    try:
        chat = bot.get_chat(channel_identifier)
        channel_id = str(-1003812008527)
        channel_username = f"@{SYEDHAKCS}" if chat.username else ""
        channel_name = chat.title
        
        try:
            bot_member = bot.get_chat_member(channel_id, bot.get_me().id)
            if bot_member.status not in ['administrator', 'creator']:
                bot.reply_to(message, f"❌ Bot is not admin in the channel! Must be promoted first.")
                return
        except Exception as e:
            bot.reply_to(message, f"❌ Bot is not admin in the channel or cannot access it!")
            return
            
        if save_mandatory_channel(channel_id, channel_username, channel_name, admin_id):
            bot.reply_to(message, f"✅ Mandatory channel added:\n**{channel_name}**\n{channel_username or channel_id}")
        else:
            bot.reply_to(message, "❌ Failed to add channel. Try again.")
            
    except Exception as e:
        logger.error(f"Error adding channel: {e}")
        bot.reply_to(message, f"❌ Error adding channel: {str(e)}")

def remove_mandatory_channel_callback(call):
    """Remove mandatory channel"""
    if not mandatory_channels:
        bot.answer_callback_query(call.id, "❌ No mandatory channels.", show_alert=True)
        return
        
    bot.answer_callback_query(call.id)
    
    markup = types.InlineKeyboardMarkup()
    for channel_id, channel_info in mandatory_channels.items():
        channel_name = channel_info.get('name', 'Unknown')
        button_text = f"🗑️ {channel_name}"
        markup.add(StyledInlineKeyboardButton(button_text, callback_data=f'remove_channel_{channel_id}', style="danger"))
    
    markup.add(StyledInlineKeyboardButton("🔙 Back", callback_data='manage_mandatory_channels', style='primary'))
    
    try:
        bot.edit_message_text("📢 Choose channel to delete:",
                              call.message.chat.id, call.message.message_id, 
                              reply_markup=markup)
    except Exception as e:
        logger.error(f"Error showing remove channel menu: {e}")

def process_remove_channel(call):
    """Process channel removal"""
    channel_id = call.data.replace('remove_channel_', '')
    
    if channel_id in mandatory_channels:
        channel_name = mandatory_channels[channel_id].get('name', 'Unknown')
        if remove_mandatory_channel_db(channel_id):
            bot.answer_callback_query(call.id, f"✅ Channel deleted: {channel_name}")
            try:
                bot.edit_message_text(f"✅ Mandatory channel deleted: **{channel_name}**",
                                      call.message.chat.id, call.message.message_id,
                                      reply_markup=create_mandatory_channels_menu(), parse_mode='Markdown')
            except Exception as e:
                logger.error(f"Error updating message after channel removal: {e}")
        else:
            bot.answer_callback_query(call.id, "❌ Failed to delete channel.", show_alert=True)
    else:
        bot.answer_callback_query(call.id, "❌ Channel not found.", show_alert=True)

def list_mandatory_channels_callback(call):
    """Show list of mandatory channels"""
    bot.answer_callback_query(call.id)
    
    if not mandatory_channels:
        message_text = "📢 **No mandatory channels currently**"
    else:
        message_text = "📢 **Mandatory Channels:**\n\n"
        for channel_id, channel_info in mandatory_channels.items():
            channel_name = channel_info.get('name', 'Unknown')
            channel_username = channel_info.get('username', 'No username')
            message_text += f"• **{channel_name}**\n  {channel_username or channel_id}\n\n"
    
    try:
        bot.edit_message_text(message_text, call.message.chat.id, call.message.message_id,
                              reply_markup=create_mandatory_channels_menu(), parse_mode='Markdown')
    except Exception as e:
        logger.error(f"Error listing channels: {e}")

def check_subscription_status_callback(call):
    """Check subscription status"""
    user_id = call.from_user.id
    is_subscribed, not_joined = check_mandatory_subscription(user_id)
    
    if is_subscribed or user_id in admin_ids:
        bot.answer_callback_query(call.id, "✅ You are subscribed to all required channels!", show_alert=True)
        # Delete the verification message
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception as e:
            logger.error(f"Error deleting verification message: {e}")
        # Show main menu
        try:
            _logic_send_welcome(call.message)
        except:
            back_to_main_callback(call)
    else:
        bot.answer_callback_query(call.id, "❌ You haven't joined all required channels yet!", show_alert=True)
        # Update the subscription message
        subscription_message, markup = create_subscription_check_message(not_joined)
        try:
            bot.edit_message_text(subscription_message, call.message.chat.id, 
                                  call.message.message_id, reply_markup=markup, parse_mode='Markdown')
        except Exception as e:
            logger.error(f"Error updating subscription message: {e}")


def check_all_files_callback(call):
    bot.answer_callback_query(call.id)
    _logic_check_all_files(call.message)

def admin_files_prev_callback(call):
    bot.answer_callback_query(call.id)
    admin_id = call.from_user.id
    if admin_id in admin_file_browser:
        admin_file_browser[admin_id]['page'] = max(0, admin_file_browser[admin_id]['page'] - 1)
        show_admin_files_page(call.message.chat.id, admin_id, call.message.message_id)

def admin_files_next_callback(call):
    bot.answer_callback_query(call.id)
    admin_id = call.from_user.id
    if admin_id in admin_file_browser:
        admin_file_browser[admin_id]['page'] += 1
        show_admin_files_page(call.message.chat.id, admin_id, call.message.message_id)

def admin_files_back_callback(call):
    bot.answer_callback_query(call.id)
    _logic_check_all_files(call.message)


# --- Cleanup Function ---
def cleanup():
    logger.warning("Shutdown. Cleaning up processes...")
    script_keys_to_stop = list(bot_scripts.keys()) 
    if not script_keys_to_stop: logger.info("No scripts running. Exiting."); return
    logger.info(f"Stopping {len(script_keys_to_stop)} scripts...")
    for key in script_keys_to_stop:
        if key in bot_scripts: logger.info(f"Stopping: {key}"); kill_process_tree(bot_scripts[key])
        else: logger.info(f"Script {key} already removed.")
    logger.warning("Cleanup finished.")
atexit.register(cleanup)

# --- Main Execution ---
if __name__ == '__main__':
    logger.info("="*50 + "\n🤖 DARK MODS HOSTING BOT STARTING UP...\n" + f"🐍 Python: {sys.version.split()[0]}\n" +
                f"🔧 Base Dir: {BASE_DIR}\n📁 Upload Dir: {UPLOAD_BOTS_DIR}\n" +
                f"📊 Data Dir: {IROTECH_DIR}\n🔑 Owner ID: {OWNER_ID}\n🛡️ Admins: {len(admin_ids)}\n" +
                f"🚫 Banned Users: {len(banned_users)}\n📢 Mandatory Channels: {len(mandatory_channels)}\n" + "="*50)
    keep_alive()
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
            logger.info("Restarting polling in 30s due to critical error...")
            time.sleep(30)
        finally: 
            logger.warning("Polling attempt finished. Will restart if in loop.")
            time.sleep(1)