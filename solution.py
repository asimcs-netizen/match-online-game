#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import hashlib
import http.server
import json
import random
import threading
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

# ==========================================
# 1. 業務邏輯引擎 (MemoryGameEngine)
# ==========================================

class MemoryGameEngine:
    """記憶體遊戲的核心引擎，負責使用者、圖庫、主題、關卡牌組與排行榜管理，具備執行緒安全性。"""
    
    VALID_THEMES = {"dark_space", "forest_light", "sakura_pink"}
    
    def __init__(self):
        self.lock = threading.Lock()
        # Users 字典: { username: { "password_hash": str, "gallery": [str,...], "theme": str } }
        self.users = {}
        # Scores 字典: { level_int: [ { "username": str, "score": int, "moves": int, "seconds": float, "timestamp": float }, ... ] }
        self.scores = {1: [], 2: [], 3: [], 4: [], 5: []}

    def _hash_password(self, password: str) -> str:
        return hashlib.sha256(password.encode('utf-8')).hexdigest()

    def _generate_gallery(self, username: str) -> list:
        # 產生 12 張專屬 Picsum Photos URL，透過 seed 隔離
        gallery = []
        for i in range(12):
            seed = hashlib.md5(f"{username}_{i}".encode('utf-8')).hexdigest()[:8]
            url = f"https://picsum.photos/seed/{seed}/300/300"
            gallery.append(url)
        return gallery

    def register(self, username: str, password: str) -> dict:
        if not username or not password:
            raise ValueError("使用者名稱與密碼不得為空")
        
        with self.lock:
            if username in self.users:
                raise ValueError("使用者名稱已存在")
            
            pwd_hash = self._hash_password(password)
            gallery = self._generate_gallery(username)
            theme = "dark_space"  # 預設主題
            
            self.users[username] = {
                "password_hash": pwd_hash,
                "gallery": gallery,
                "theme": theme
            }
            return {"username": username, "gallery": gallery}

    def login(self, username: str, password: str) -> dict:
        if not username or not password:
            raise ValueError("使用者名稱與密碼不得為空")
            
        with self.lock:
            user = self.users.get(username)
            if not user or user["password_hash"] != self._hash_password(password):
                raise ValueError("帳號或密碼錯誤")
            return {"status": "success", "username": username}

    def get_theme(self, username: str) -> str:
        with self.lock:
            user = self.users.get(username)
            if not user:
                raise KeyError("使用者不存在")
            return user["theme"]

    def set_theme(self, username: str, theme: str) -> str:
        if theme not in self.VALID_THEMES:
            raise ValueError("不合法的主題")
            
        with self.lock:
            user = self.users.get(username)
            if not user:
                raise KeyError("使用者不存在")
            user["theme"] = theme
            return theme

    def get_level_pairs(self, level: int) -> int:
        # 定義各關卡卡片對數 N
        # 1 關: 3對 (6張), 2關: 4對 (8張), 3關: 6對 (12張), 4關: 8對 (16張), 5關: 12對 (24張)
        mapping = {1: 3, 2: 4, 3: 6, 4: 8, 5: 12}
        if level not in mapping:
            raise ValueError("無效的關卡編號 (1-5)")
        return mapping[level]

    def get_deck(self, username: str, level: int) -> list:
        if level not in [1, 2, 3, 4, 5]:
            raise ValueError("無效的關卡")
            
        with self.lock:
            user = self.users.get(username)
            if not user:
                raise KeyError("使用者不存在")
            gallery = user["gallery"]
            
        pairs_needed = self.get_level_pairs(level)
        if pairs_needed > len(gallery):
            pairs_needed = len(gallery)
            
        # 隨機抽取 N 張圖片
        chosen_images = random.sample(gallery, pairs_needed)
        # 每張複製兩張 (共 2N 張)
        deck = chosen_images * 2
        # Fisher-Yates 隨機洗牌
        random.shuffle(deck)
        return deck

    def submit_score(self, username: str, level: int, moves: int, seconds: float) -> dict:
        if level not in [1, 2, 3, 4, 5]:
            raise ValueError("無效的關卡")
        if moves <= 0 or seconds <= 0:
            raise ValueError("步數與秒數必須大於 0")
            
        with self.lock:
            if username not in self.users:
                raise KeyError("使用者不存在")
                
            # 計算分數公式：基礎分 10000 - (秒數 * 10) - (步數 * 50)，最低 100 分
            raw_score = 10000 - int(seconds * 10) - (moves * 50)
            score = max(100, raw_score)
            
            import time
            record = {
                "username": username,
                "score": score,
                "moves": moves,
                "seconds": seconds,
                "timestamp": time.time()
            }
            
            level_scores = self.scores[level]
            level_scores.append(record)
            # 排序：分數由高到低，同分者秒數由少到多
            level_scores.sort(key=lambda x: (-x["score"], x["seconds"], x["moves"]))
            
            # 找出該使用者在該關卡最佳成績
            user_bests = [s for s in level_scores if s["username"] == username]
            personal_best = user_bests[0] if user_bests else record
            
            return {
                "score": score,
                "personal_best": personal_best
            }

    def get_leaderboard(self, level: int, top_n: int = 10) -> list:
        if level not in self.scores:
            raise ValueError("無效的關卡")
        with self.lock:
            board = self.scores[level][:top_n]
            return board


# 全域引擎實例
engine = MemoryGameEngine()


# ==========================================
# 2. HTTP Server & Router
# ==========================================

class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    """支援多執行緒並發請求的 HTTP 伺服器"""
    daemon_threads = True


class MemoryGameRequestHandler(BaseHTTPRequestHandler):
    """HTTP 請求分派與處理器"""

    def do_GET(self):
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path
        query = urllib.parse.parse_qs(parsed_url.query)

        try:
            if path == "/" or path == "":
                self.send_html_response(FRONTEND_HTML)
            elif path == "/api/theme":
                username = query.get("username", [None])[0]
                if not username:
                    raise ValueError("缺少 username 參數")
                theme = engine.get_theme(username)
                self.send_json_response(200, {"theme": theme})
            elif path == "/api/deck":
                username = query.get("username", [None])[0]
                level_str = query.get("level", [None])[0]
                if not username or not level_str:
                    raise ValueError("缺少 username 或 level 參數")
                level = int(level_str)
                deck = engine.get_deck(username, level)
                self.send_json_response(200, {"deck": deck})
            elif path == "/api/leaderboard":
                level_str = query.get("level", [1])[0]
                top_n_str = query.get("top_n", [10])[0]
                level = int(level_str)
                top_n = int(top_n_str)
                leaderboard = engine.get_leaderboard(level, top_n)
                self.send_json_response(200, {"leaderboard": leaderboard})
            else:
                self.send_error_response(404, "Not Found")
        except (ValueError, KeyError) as e:
            self.send_error_response(400, str(e))
        except Exception as e:
            self.send_error_response(500, f"Internal Server Error: {str(e)}")

    def do_POST(self):
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        try:
            content_length = int(self.headers.get('Content-Length', 0))
            body_data = self.rfile.read(content_length) if content_length > 0 else b"{}"
            data = json.loads(body_data.decode('utf-8')) if body_data else {}

            if path == "/api/register":
                username = data.get("username")
                password = data.get("password")
                res = engine.register(username, password)
                self.send_json_response(200, res)
            elif path == "/api/login":
                username = data.get("username")
                password = data.get("password")
                res = engine.login(username, password)
                self.send_json_response(200, res)
            elif path == "/api/theme":
                username = data.get("username")
                theme = data.get("theme")
                res_theme = engine.set_theme(username, theme)
                self.send_json_response(200, {"theme": res_theme})
            elif path == "/api/score":
                username = data.get("username")
                level = int(data.get("level", 1))
                moves = int(data.get("moves", 0))
                seconds = float(data.get("seconds", 0.0))
                res = engine.submit_score(username, level, moves, seconds)
                self.send_json_response(200, res)
            else:
                self.send_error_response(404, "Not Found")
        except (ValueError, KeyError) as e:
            # 依規格：帳密錯誤回傳 401，其餘 400
            err_msg = str(e)
            status_code = 401 if "帳號或密碼錯誤" in err_msg else 400
            self.send_error_response(status_code, err_msg)
        except json.JSONDecodeError:
            self.send_error_response(400, "無效的 JSON 格式")
        except Exception as e:
            self.send_error_response(500, f"Internal Server Error: {str(e)}")

    def send_json_response(self, status_code: int, data: dict):
        response_bytes = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response_bytes)))
        self.end_headers()
        self.wfile.write(response_bytes)

    def send_html_response(self, html_content: str):
        response_bytes = html_content.encode('utf-8')
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(response_bytes)))
        self.end_headers()
        self.wfile.write(response_bytes)

    def send_error_response(self, status_code: int, message: str):
        error_data = {"error": message}
        response_bytes = json.dumps(error_data, ensure_ascii=False).encode('utf-8')
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response_bytes)))
        self.end_headers()
        self.wfile.write(response_bytes)

    def log_message(self, format, *args):
        # 簡化記錄輸出，保持日誌乾淨
        return


# ==========================================
# 3. 前端 SPA HTML / CSS / JavaScript
# ==========================================

FRONTEND_HTML = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>記憶翻牌大挑戰 (Memory Card Game)</title>
    <style>
        /* 主題變數定義 */
        :root {
            --bg-color: #0b0f19;
            --panel-bg: rgba(17, 24, 39, 0.75);
            --text-color: #f3f4f6;
            --accent-color: #6366f1;
            --accent-hover: #4f46e5;
            --card-back: #1f2937;
            --border-color: #374151;
            --shadow: 0 8px 32px rgba(0, 0, 0, 0.37);
        }

        [data-theme="forest_light"] {
            --bg-color: #e8f5e9;
            --panel-bg: rgba(255, 255, 255, 0.85);
            --text-color: #1b5e20;
            --accent-color: #4caf50;
            --accent-hover: #388e3c;
            --card-back: #c8e6c9;
            --border-color: #a5d6a7;
            --shadow: 0 8px 32px rgba(76, 175, 80, 0.15);
        }

        [data-theme="sakura_pink"] {
            --bg-color: #fce4ec;
            --panel-bg: rgba(255, 255, 255, 0.85);
            --text-color: #880e4f;
            --accent-color: #ec407a;
            --accent-hover: #d81b60;
            --card-back: #f8bbd0;
            --border-color: #f48fb1;
            --shadow: 0 8px 32px rgba(236, 64, 122, 0.15);
        }

        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            transition: background-color 0.3s, color 0.3s;
        }

        body {
            background-color: var(--bg-color);
            color: var(--text-color);
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: flex-start;
            padding: 20px;
        }

        .container {
            width: 100%;
            max-width: 900px;
            background: var(--panel-bg);
            backdrop-filter: blur(12px);
            border: 1px solid var(--border-color);
            border-radius: 16px;
            padding: 24px;
            box-shadow: var(--shadow);
            margin-top: 10px;
        }

        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            border-bottom: 1px solid var(--border-color);
            padding-bottom: 15px;
        }

        h1 {
            font-size: 1.8rem;
            font-weight: 700;
        }

        .user-panel, .controls-panel, .game-panel, .gallery-panel, .leaderboard-panel {
            display: none;
        }

        .active {
            display: block;
        }

        button, select, input {
            padding: 10px 16px;
            border-radius: 8px;
            border: 1px solid var(--border-color);
            background: var(--panel-bg);
            color: var(--text-color);
            font-size: 1rem;
            outline: none;
            cursor: pointer;
        }

        button {
            background-color: var(--accent-color);
            color: white;
            border: none;
            font-weight: 600;
        }

        button:hover {
            background-color: var(--accent-hover);
        }

        input {
            background: var(--bg-color);
        }

        .form-group {
            margin-bottom: 15px;
            display: flex;
            flex-direction: column;
            gap: 5px;
        }

        .btn-group {
            display: flex;
            gap: 10px;
            margin-top: 15px;
        }

        /* 遊戲介面配置 */
        .game-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            font-size: 1.1rem;
            font-weight: 600;
        }

        .grid {
            display: grid;
            gap: 12px;
            justify-content: center;
            margin-bottom: 20px;
        }

        /* 卡片翻牌動畫 */
        .card {
            width: 80px;
            height: 80px;
            perspective: 1000px;
            cursor: pointer;
        }

        @media (min-width: 600px) {
            .card {
                width: 100px;
                height: 100px;
            }
        }

        .card-inner {
            position: relative;
            width: 100%;
            height: 100%;
            text-align: center;
            transition: transform 0.6s;
            transform-style: preserve-3d;
            border-radius: 10px;
            box-shadow: 0 4px 8px rgba(0,0,0,0.1);
        }

        .card.flipped .card-inner, .card.matched .card-inner {
            transform: rotateY(180deg);
        }

        .card-front, .card-back {
            position: absolute;
            width: 100%;
            height: 100%;
            backface-visibility: hidden;
            border-radius: 10px;
            display: flex;
            align-items: center;
            justify-content: center;
        }

        .card-back {
            background-color: var(--card-back);
            border: 2px solid var(--border-color);
            font-size: 1.5rem;
        }

        .card-front {
            background-color: white;
            transform: rotateY(180deg);
            overflow: hidden;
        }

        .card-front img {
            width: 100%;
            height: 100%;
            object-fit: cover;
        }

        /* 圖庫預覽格 */
        .gallery-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(100px, 1fr));
            gap: 12px;
            margin-top: 15px;
        }

        .gallery-item {
            aspect-ratio: 1;
            border-radius: 8px;
            overflow: hidden;
            border: 2px solid var(--border-color);
        }

        .gallery-item img {
            width: 100%;
            height: 100%;
            object-fit: cover;
        }

        /* 排行榜表格 */
        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 15px;
        }

        th, td {
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid var(--border-color);
        }

        th {
            font-weight: 600;
        }

        .error-msg {
            color: #ef4444;
            font-size: 0.9rem;
            margin-top: 5px;
        }

        .success-msg {
            color: #10b981;
            font-size: 0.9rem;
            margin-top: 5px;
        }

        .nav-bar {
            display: flex;
            gap: 10px;
            margin-bottom: 20px;
            flex-wrap: wrap;
        }
    </style>
</head>
<body data-theme="dark_space">

    <div class="container">
        <header>
            <h1>🎴 記憶翻牌大挑戰</h1>
            <div id="user-display" style="display: none;">
                <span id="current-username" style="font-weight: 600; margin-right: 15px;"></span>
                <button onclick="logout()" style="padding: 6px 12px; font-size: 0.9rem;">登出</button>
            </div>
        </header>

        <!-- 1. 登入/註冊面板 -->
        <div id="auth-panel" class="user-panel active">
            <h2>會員登入與註冊</h2>
            <p style="margin: 10px 0 20px 0; opacity: 0.8;">請輸入帳號密碼以開始您的記憶挑戰，系統將為您產生專屬 12 張圖庫！</p>
            <div class="form-group">
                <label>使用者名稱</label>
                <input type="text" id="username-input" placeholder="請輸入帳號">
            </div>
            <div class="form-group">
                <label>密碼</label>
                <input type="password" id="password-input" placeholder="請輸入密碼">
            </div>
            <div id="auth-error" class="error-msg"></div>
            <div class="btn-group">
                <button onclick="handleLogin()">登入</button>
                <button onclick="handleRegister()" style="background-color: transparent; border: 1px solid var(--accent-color); color: var(--text-color);">註冊新帳號</button>
            </div>
        </div>

        <!-- 2. 主選單面板 -->
        <div id="menu-panel" class="controls-panel">
            <h2>遊戲主選單</h2>
            <div class="form-group" style="margin-top: 20px;">
                <label>選擇遊戲主題風格</label>
                <select id="theme-select" onchange="changeTheme()">
                    <option value="dark_space">深色星空 (Dark Space)</option>
                    <option value="forest_light">明亮森林 (Forest Light)</option>
                    <option value="sakura_pink">櫻花粉嫩 (Sakura Pink)</option>
                </select>
            </div>

            <div class="form-group" style="margin-top: 20px;">
                <label>選擇挑戰關卡 (1-5 關)</label>
                <select id="level-select">
                    <option value="1">第 1 關 (3 對 / 6 張卡片)</option>
                    <option value="2">第 2 關 (4 對 / 8 張卡片)</option>
                    <option value="3">第 3 關 (6 對 / 12 張卡片)</option>
                    <option value="4">第 4 關 (8 對 / 16 張卡片)</option>
                    <option value="5">第 5 關 (12 對 / 24 張卡片)</option>
                </select>
            </div>

            <div class="btn-group" style="margin-top: 25px;">
                <button onclick="startGame()">開始遊戲</button>
                <button onclick="openGallery()" style="background-color: #3b82f6;">查看專屬圖庫</button>
                <button onclick="openLeaderboard()" style="background-color: #10b981;">查看排行榜</button>
            </div>
        </div>

        <!-- 3. 遊戲進行面板 -->
        <div id="game-panel" class="game-panel">
            <div class="game-header">
                <span id="game-level-title">第 1 關</span>
                <span>步數: <span id="move-count">0</span></span>
                <span>時間: <span id="timer-display">0.0</span>s</span>
            </div>
            <div id="card-grid" class="grid"></div>
            <div class="btn-group">
                <button onclick="backToMenu()">返回主選單</button>
            </div>
        </div>

        <!-- 4. 圖庫預覽面板 -->
        <div id="gallery-panel" class="gallery-panel">
            <h2>我的專屬 12 張圖庫</h2>
            <p style="margin: 10px 0; opacity: 0.8;">這些圖片由您的帳號專屬產生，並隨機抽取作為遊戲牌組。</p>
            <div id="gallery-grid" class="gallery-grid"></div>
            <div class="btn-group" style="margin-top: 20px;">
                <button onclick="backToMenu()">返回主選單</button>
            </div>
        </div>

        <!-- 5. 排行榜面板 -->
        <div id="leaderboard-panel" class="leaderboard-panel">
            <h2>排行榜</h2>
            <div class="form-group" style="margin: 15px 0;">
                <label>選擇查看關卡</label>
                <select id="lb-level-select" onchange="loadLeaderboard()">
                    <option value="1">第 1 關</option>
                    <option value="2">第 2 關</option>
                    <option value="3">第 3 關</option>
                    <option value="4">第 4 關</option>
                    <option value="5">第 5 關</option>
                </select>
            </div>
            <table>
                <thead>
                    <tr>
                        <th>排名</th>
                        <th>玩家</th>
                        <th>得分</th>
                        <th>步數</th>
                        <th>秒數</th>
                    </tr>
                </thead>
                <tbody id="leaderboard-tbody">
                    <tr><td colspan="5" style="text-align: center;">載入中...</td></tr>
                </tbody>
            </table>
            <div class="btn-group" style="margin-top: 20px;">
                <button onclick="backToMenu()">返回主選單</button>
            </div>
        </div>
    </div>

    <script>
        let currentUser = null;
        let currentTheme = 'dark_space';
        let currentLevel = 1;
        let deck = [];
        let flippedCards = [];
        let matchedPairs = 0;
        let totalPairs = 0;
        let moves = 0;
        let startTime = null;
        let timerInterval = null;
        let isProcessing = false;
        let userGallery = [];

        function showPanel(panelId) {
            document.querySelectorAll('.container > div:not(header)').forEach(el => el.classList.remove('active'));
            document.getElementById(panelId).classList.add('active');
        }

        async function handleLogin() {
            const username = document.getElementById('username-input').value.trim();
            const password = document.getElementById('password-input').value.trim();
            const errEl = document.getElementById('auth-error');
            errEl.textContent = '';

            if (!username || !password) {
                errEl.textContent = '請輸入帳號與密碼';
                return;
            }

            try {
                const res = await fetch('/api/login', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({username, password})
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.error || '登入失敗');
                
                loginSuccess(data.username);
            } catch (err) {
                errEl.textContent = err.message;
            }
        }

        async function handleRegister() {
            const username = document.getElementById('username-input').value.trim();
            const password = document.getElementById('password-input').value.trim();
            const errEl = document.getElementById('auth-error');
            errEl.textContent = '';

            if (!username || !password) {
                errEl.textContent = '請輸入帳號與密碼';
                return;
            }

            try {
                const res = await fetch('/api/register', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({username, password})
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.error || '註冊失敗');
                
                loginSuccess(data.username);
            } catch (err) {
                errEl.textContent = err.message;
            }
        }

        async function loginSuccess(username) {
            currentUser = username;
            document.getElementById('current-username').textContent = `玩家: ${username}`;
            document.getElementById('user-display').style.display = 'block';
            await loadTheme();
            showPanel('menu-panel');
        }

        function logout() {
            currentUser = null;
            document.getElementById('user-display').style.display = 'none';
            document.getElementById('username-input').value = '';
            document.getElementById('password-input').value = '';
            showPanel('auth-panel');
        }

        async function loadTheme() {
            try {
                const res = await fetch(`/api/theme?username=${encodeURIComponent(currentUser)}`);
                const data = await res.json();
                if (res.ok && data.theme) {
                    currentTheme = data.theme;
                    document.body.setAttribute('data-theme', currentTheme);
                    document.getElementById('theme-select').value = currentTheme;
                }
            } catch (e) {
                console.error('載入主題失敗', e);
            }
        }

        async function changeTheme() {
            const theme = document.getElementById('theme-select').value;
            try {
                const res = await fetch('/api/theme', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({username: currentUser, theme})
                });
                const data = await res.json();
                if (res.ok) {
                    currentTheme = data.theme;
                    document.body.setAttribute('data-theme', currentTheme);
                }
            } catch (e) {
                console.error('更新主題失敗', e);
            }
        }

        function backToMenu() {
            stopTimer();
            showPanel('menu-panel');
        }

        async function startGame() {
            currentLevel = parseInt(document.getElementById('level-select').value);
            try {
                const res = await fetch(`/api/deck?username=${encodeURIComponent(currentUser)}&level=${currentLevel}`);
                const data = await res.json();
                if (!res.ok) throw new Error(data.error || '取得牌組失敗');
                
                deck = data.deck;
                initGameUI();
                showPanel('game-panel');
                startTimer();
            } catch (e) {
                alert(e.message);
            }
        }

        function initGameUI() {
            matchedPairs = 0;
            totalPairs = deck.length / 2;
            moves = 0;
            flippedCards = [];
            isProcessing = false;
            document.getElementById('move-count').textContent = moves;
            document.getElementById('game-level-title').textContent = `第 ${currentLevel} 關 (${totalPairs} 對)`;

            const grid = document.getElementById('card-grid');
            grid.innerHTML = '';

            // 依關卡調整網格排版
            let cols = 3;
            if (currentLevel === 2) cols = 4;
            else if (currentLevel === 3) cols = 4;
            else if (currentLevel === 4) cols = 4;
            else if (currentLevel === 5) cols = 6;
            grid.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;

            deck.forEach((imgUrl, idx) => {
                const card = document.createElement('div');
                card.className = 'card';
                card.dataset.index = idx;
                card.dataset.url = imgUrl;

                card.innerHTML = `
                    <div class="card-inner">
                        <div class="card-back">❓</div>
                        <div class="card-front"><img src="${imgUrl}" alt="card"></div>
                    </div>
                `;
                card.addEventListener('click', () => flipCard(card));
                grid.appendChild(card);
            });
        }

        function flipCard(card) {
            if (isProcessing) return;
            if (card.classList.contains('flipped') || card.classList.contains('matched')) return;

            card.classList.add('flipped');
            flippedCards.push(card);

            if (flippedCards.length === 2) {
                moves++;
                document.getElementById('move-count').textContent = moves;
                checkMatch();
            }
        }

        function checkMatch() {
            isProcessing = true;
            const [card1, card2] = flippedCards;
            const url1 = card1.dataset.url;
            const url2 = card2.dataset.url;

            if (url1 === url2) {
                card1.classList.add('matched');
                card2.classList.add('matched');
                matchedPairs++;
                flippedCards = [];
                isProcessing = false;

                if (matchedPairs === totalPairs) {
                    winGame();
                }
            } else {
                setTimeout(() => {
                    card1.classList.remove('flipped');
                    card2.classList.remove('flipped');
                    flippedCards = [];
                    isProcessing = false;
                }, 800);
            }
        }

        function startTimer() {
            stopTimer();
            startTime = Date.now();
            timerInterval = setInterval(() => {
                const elapsed = (Date.now() - startTime) / 1000;
                document.getElementById('timer-display').textContent = elapsed.toFixed(1);
            }, 100);
        }

        function stopTimer() {
            if (timerInterval) {
                clearInterval(timerInterval);
                timerInterval = null;
            }
        }

        async function winGame() {
            stopTimer();
            const seconds = parseFloat(((Date.now() - startTime) / 1000).toFixed(2));

            try {
                const res = await fetch('/api/score', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({
                        username: currentUser,
                        level: currentLevel,
                        moves: moves,
                        seconds: seconds
                    })
                });
                const data = await res.json();
                if (res.ok) {
                    setTimeout(() => {
                        alert(`恭喜通關！\\n得分: ${data.score}\\n總步數: ${moves} 步\\n所花時間: ${seconds} 秒`);
                        backToMenu();
                    }, 300);
                }
            } catch (e) {
                console.error('提交分數失敗', e);
            }
        }

        async function openGallery() {
            try {
                // 利用 deck API 順便取得圖庫 (或由註冊時取得)
                const res = await fetch(`/api/deck?username=${encodeURIComponent(currentUser)}&level=5`);
                const data = await res.json();
                if (res.ok) {
                    // level 5 回傳 12 對共 24 張，取前 12 張不重複的專屬圖庫
                    const uniqueGallery = [...new Set(data.deck)];
                    const galleryGrid = document.getElementById('gallery-grid');
                    galleryGrid.innerHTML = '';
                    uniqueGallery.forEach(url => {
                        const item = document.createElement('div');
                        item.className = 'gallery-item';
                        item.innerHTML = `<img src="${url}" alt="Gallery item">`;
                        galleryGrid.appendChild(item);
                    });
                    showPanel('gallery-panel');
                }
            } catch (e) {
                alert('載入圖庫失敗');
            }
        }

        async function openLeaderboard() {
            document.getElementById('lb-level-select').value = currentLevel;
            await loadLeaderboard();
            showPanel('leaderboard-panel');
        }

        async function loadLeaderboard() {
            const level = document.getElementById('lb-level-select').value;
            const tbody = document.getElementById('leaderboard-tbody');
            tbody.innerHTML = `<tr><td colspan="5" style="text-align: center;">載入中...</td></tr>`;

            try {
                const res = await fetch(`/api/leaderboard?level=${level}&top_n=10`);
                const data = await res.json();
                if (res.ok && data.leaderboard) {
                    tbody.innerHTML = '';
                    if (data.leaderboard.length === 0) {
                        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center;">目前尚無記錄</td></tr>`;
                        return;
                    }
                    data.leaderboard.forEach((item, index) => {
                        const tr = document.createElement('tr');
                        tr.innerHTML = `
                            <td>#${index + 1}</td>
                            <td>${item.username}</td>
                            <td>${item.score}</td>
                            <td>${item.moves}</td>
                            <td>${item.seconds}s</td>
                        `;
                        tbody.appendChild(tr);
                    });
                }
            } catch (e) {
                tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: red;">載入排行榜失敗</td></tr>`;
            }
        }
    </script>
</body>
</html>
"""


# ==========================================
# 4. 主程式執行進入點
# ==========================================

def main():
    parser = argparse.ArgumentParser(description="記憶翻牌大挑戰伺服器")
    parser.add_argument("--port", type=int, default=8765, help="伺服器連接埠 (預設: 8765)")
    args = parser.parse_args()

    server_address = ("0.0.0.0", args.port)
    httpd = ThreadingHTTPServer(server_address, MemoryGameRequestHandler)
    
    print(f"==================================================")
    print(f" 記憶翻牌大挑戰 (Memory Card Game) 伺服器啟動中...")
    print(f" 本地存取網址: http://127.0.0.1:{args.port}")
    print(f" 支援執行緒安全與多執行緒並發請求")
    print(f" 按下 Ctrl+C 可停止伺服器")
    print(f"==================================================")
    
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n伺服器正在關閉...")
        httpd.server_close()
        print("伺服器已安全關閉。")


if __name__ == "__main__":
    main()