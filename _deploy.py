import io
import paramiko
from pathlib import Path
from stat import S_ISDIR

env_text = Path(r"D:\CursorProjects\Myservers\.env").read_text(encoding="utf-8")
host = user = pwd = None
port = 22
for line in env_text.splitlines():
    if ":" not in line:
        continue
    k, v = line.split(":", 1)
    k, v = k.strip(), v.strip()
    if k == "ip":
        host = v
    elif k == "username":
        user = v
    elif k == "password":
        pwd = v
    elif k == "port":
        port = int(v)

local_root = Path(r"D:\CursorProjects\Conversation")
remote_root = "/root/Conversation"
skip = {".git", ".venv", "venv", "__pycache__", ".env"}

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(host, port=port, username=user, password=pwd, timeout=20, allow_agent=False, look_for_keys=False)
sftp = c.open_sftp()

def exists(path):
    try:
        sftp.stat(path)
        return True
    except FileNotFoundError:
        return False

def mkdir_p(path):
    parts = path.strip("/").split("/")
    cur = ""
    for p in parts:
        cur += "/" + p
        if not exists(cur):
            sftp.mkdir(cur)

mkdir_p(remote_root)

def upload_dir(src: Path, dst: str):
    mkdir_p(dst)
    for item in src.iterdir():
        if item.name in skip or item.name.startswith("."):
            if item.name not in {".gitignore"}:
                continue
        if item.name == ".gitignore":
            sftp.put(str(item), dst + "/.gitignore")
            continue
        if item.is_dir():
            if item.name in skip:
                continue
            upload_dir(item, dst + "/" + item.name)
        else:
            sftp.put(str(item), dst + "/" + item.name)
            print("put", item.relative_to(local_root))

upload_dir(local_root, remote_root)

# env: never overwrite an existing server .env; for a first deploy take the values
# from the local environment (no defaults are stored in the repository).
try:
    sftp.stat(remote_root + "/.env")
    print("keep existing .env")
except IOError:
    import os
    import secrets as _secrets
    admin_pw = (os.environ.get("CONVERSATION_ADMIN_PASSWORD") or "").strip()
    if not admin_pw:
        raise SystemExit("Set CONVERSATION_ADMIN_PASSWORD locally for the first deploy")
    env_body = (
        f"CONVERSATION_ADMIN_PASSWORD={admin_pw}\n"
        f"CONVERSATION_SECRET_KEY={_secrets.token_urlsafe(48)}\n"
        "PORT=8020\n"
    )
    with sftp.open(remote_root + "/.env", "w") as fh:
        fh.write(env_body.encode("utf-8"))

sftp.close()

def run(cmd, timeout=180):
    print("\n=====", cmd[:180], flush=True)
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    print((out + (("\nSTDERR:\n" + err) if err.strip() else "")).encode("ascii", "replace").decode("ascii"), flush=True)
    return out, err

run("chmod +x /root/Conversation/start.sh")
run("python3 -m venv /root/Conversation/.venv")
run("/root/Conversation/.venv/bin/pip install -U pip wheel", timeout=120)
run("/root/Conversation/.venv/bin/pip install -r /root/Conversation/requirements.txt", timeout=180)

# nginx insert
run(r"""python3 - <<'PY'
from pathlib import Path
p = Path("/etc/nginx/sites-available/default")
t = p.read_text()
marker = "location /conversation"
if marker in t:
    print("nginx location already present")
else:
    needle = "    location / {\n    add_header X-Debug"
    insert = '''    location /conversation {
        proxy_pass http://127.0.0.1:8020;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 180s;
        proxy_send_timeout 180s;
    }

'''
    if needle not in t:
        raise SystemExit("could not find insert point in nginx default")
    p.write_text(t.replace(needle, insert + needle, 1))
    print("nginx location inserted")
PY""")
run("nginx -t && systemctl reload nginx")
run("""export NVM_DIR=/root/.nvm; . /root/.nvm/nvm.sh
cd /root/Conversation
pm2 delete conversation >/dev/null 2>&1 || true
pm2 start /root/Conversation/.venv/bin/gunicorn --name conversation --cwd /root/Conversation -- -b 127.0.0.1:8020 --timeout 180 --workers 1 --threads 4 app:app
pm2 save
pm2 list
""")
run("sleep 2; curl -sS -o /tmp/c.html -w 'local:%{http_code}\\n' http://127.0.0.1:8020/conversation/; python3 -c \"t=open('/tmp/c.html',encoding='utf-8',errors='replace').read(); print('ui' , 'Harbor Labs' in t)\"")
run("curl -sS -k --resolve ralovich.com:443:127.0.0.1 -o /tmp/cp.html -w 'pub:%{http_code}\\n' https://ralovich.com/conversation/; python3 -c \"t=open('/tmp/cp.html',encoding='utf-8',errors='replace').read(); print('pub_ui', 'Войти в звонок' in t)\"")
run("curl -sS -o /dev/null -w 'admin:%{http_code}\\n' http://127.0.0.1:8020/conversation/admin")
c.close()
print("DONE")
