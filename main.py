from fastapi import Request, Path, FastAPI as fastapi
from fastapi.responses import StreamingResponse
from a2wsgi import WSGIMiddleware as WSGIMount
from flask import Flask, render_template, request as flask_request
import sqlite3, hashlib, string, random
import socket, re, requests, json
import configparser

def get_supported_codecs(ua_string):
    url = "https://raw.githubusercontent.com/Fyrd/caniuse/main/fulldata-json/data-2.0.json"
    try:
        response = requests.get(url, timeout=15)
        response.raise_for_status()
        data = response.json().get("data", {})
    except Exception as e:
        return [f"Error fetching data: {e}"]

    ua = ua_string.lower()
    browser_key, version = None, None

    if 'edg/' in ua:
        browser_key = 'edge'
        version = re.search(r'edg/(\d+)', ua).group(1)
    elif 'chrome/' in ua:
        browser_key = 'chrome'
        version = re.search(r'chrome/(\d+)', ua).group(1)
    elif 'firefox/' in ua:
        browser_key = 'firefox'
        version = re.search(r'firefox/(\d+)', ua).group(1)
    elif 'safari/' in ua and 'chrome/' not in ua:
        browser_key = 'safari'
        match = re.search(r'version/(\d+)', ua)
        version = match.group(1) if match else None

    if not browser_key or not version:
        return ["Unknown Browser/Version"]

    supported = []
    for slug, info in data.items():
        categories = info.get('categories', [])
        title = info.get("title", slug)
        is_media_format = any(word in slug.lower() or word in title.lower() 
                             for word in ['video', 'audio', 'mpeg', 'webm', 'ogg', 'av1', 'hevc', 'h.264'])
        
        if is_media_format or 'Media' in categories:
            stats = info.get("stats", {}).get(browser_key, {})
            status = stats.get(version, "n")
            if status.startswith("y") or status.startswith("a"):
                supported.append(title)

    return sorted(list(set(supported)))

flask_app = Flask(__name__)
app = fastapi()

connections = []
connection = sqlite3.connect('database.db', check_same_thread=False)
cursor = connection.cursor()

create_table_query = '''
    CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    pin TEXT NOT NULL,
    email TEXT
    );
    '''
cursor.execute(create_table_query)
connection.commit()
cursor.execute("SELECT * FROM users WHERE username = ?", ("admin",))
admin = cursor.fetchone()
config = configparser.ConfigParser()
config.read('stremio.conf')
# Get all servers as a list
addons = [url for key, url in config.items('stremio_servers')]

# Prepare output lists
stream_addons = []
subtitle_addons = []

# Fetch each manifest and categorize
for url in addons:
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        manifest = resp.json()
        resources = manifest.get("resources", [])

        if "stream" in resources:
            url = f"{url.replace("/manifest.json", "")}/stream/" 
            stream_addons.append(url)
        if "subtitles" in resources:
            url = f"{url.replace("/manifest.json", "")}/subtitles/" 
            subtitle_addons.append(url)

    except Exception as e:
        print(f"Failed to fetch {url}: {e}")

if not admin:
    print("No admin user found. Please create one to get started.")
    while True:
        password_input = input("PIN (4 Digits): ")
        if password_input.isdigit() and len(password_input) == 4:
            break
        else:
            print("Not valid pin. Try again.")
    password_hash = hashlib.sha256(password_input.encode()).hexdigest()
    email_input = input("Email: ")
    cursor.execute(
    "INSERT INTO users (username, pin, email) VALUES (?, ?, ?)",
    ("admin", password_hash, email_input)
    )
    connection.commit()

@app.get("/users/login/{username}/{pin}")
async def login_user(username: str, pin: str, request: Request):
    cursor.execute("SELECT pin FROM users WHERE username = ?", (username,))
    result = cursor.fetchone()
    if result:
        hashed_pin = hashlib.sha256(pin.encode()).hexdigest()
        if result[0] == hashed_pin:
            print(f"New login from: {username}")
            characters = string.ascii_letters + string.digits
            code = ''.join(random.choice(characters) for _ in range(6))
            client_ip = request.client.host

            ipinfo_url = f"http://ipinfo.io/{client_ip}/json"
            try:
                ipinfo_response = requests.get(ipinfo_url)
                ipinfo_data = ipinfo_response.json() if ipinfo_response.status_code == 200 else {"error": "Failed"}
            except:
                ipinfo_data = {"error": "Connection failed"}
    
            user_agent = request.headers.get("user-agent", "Unknown")
            codecs = get_supported_codecs(user_agent)
            connections.append(f"{username}:{code}|{codecs}")
            return code
        else:
            return "NO"
    else:
        return None

@app.get("/users/create/{username}/{pin}/{email}/{code}")
async def create_user(username: str, pin: str, email: str, code: str):
    for pair in connections:
        loginfo, codecs = pair.split("|")
        conusr, concode = loginfo.split(":")
        if (conusr == "admin") and (code == concode) and (username != "admin"):
            hashed_pin = hashlib.sha256(pin.encode()).hexdigest()
            cursor.execute(
                "INSERT INTO users (username, pin, email) VALUES (?, ?, ?)",
                (username, hashed_pin, email)
            )
            cursor.execute(f'''
            CREATE TABLE IF NOT EXISTS {username} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            imdb_id TEXT NOT NULL,
            name TEXT NOT NULL,
            rating INTEGER CHECK(rating >= 1 AND rating <= 10)
            );
            ''')
            connection.commit()
            return "OK"
    return "NO"

@app.get("/reccomendations/{code}")
async def reccomendations(code: str):
    for pair in connections:
        loginfo, codecs = pair.split("|")
        conusr, concode = loginfo.split(":")
        if code == concode:
            found_username = conusr
            results = []
            cursor.execute(f"SELECT imdb_id, rating FROM {found_username}")
            imdb_rating_list = [f"{row[0]}:{row[1]}" for row in cursor.fetchall()]
            imdb_rating_list.sort(key=lambda x: float(x.split(":")[1]), reverse=True)
            for movie in imdb_rating_list:
                m_id, m_rating = movie.split(":")
                recid = "tt123456"
                recrating = 8
                final_rating = (recrating + float(m_rating))/2
                results.append(f"{recid}:{final_rating}")
            results.sort(key=lambda x: float(x.split(":")[1]), reverse=True)
            return results
    return []

@flask_app.route('/<int:id>')
def index(id):
    
    # Fetch streams data from all stream addons
    streams_data = {}
    for url in stream_addons:
        try:
            response = requests.get(f"{url}/{id}.json", timeout=10)
            if response.status_code == 200:
                addon_data = response.json()
                # Merge the addon data into streams_data
                streams_data.update(addon_data)
        except Exception as e:
            print(f"Failed to fetch streams from {url}: {e}")
    
    # Fetch subtitles data from all subtitle addons
    subtitles_data = {}
    for url in subtitle_addons:
        try:
            response = requests.get(f"{url}/{id}.json", timeout=10)
            if response.status_code == 200:
                addon_data = response.json()
                # Merge the addon data into subtitles_data
                subtitles_data.update(addon_data)
        except Exception as e:
            print(f"Failed to fetch subtitles from {url}: {e}")
    
    return render_template('player.html', 
                         id=id,
                         streams=json.dumps(streams_data),
                         subtitles=json.dumps(subtitles_data))

app.mount("/", WSGIMount(flask_app))