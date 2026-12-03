cat << 'EOF' > ~/lancer_verdouia.sh
#!/usr/bin/env bash
set -uo pipefail
trap 'echo; echo "[err] échec ligne $LINENO — voir ~/Verdouia/*.log"; read -rp "Entrée pour fermer..."' ERR

ZIP="${1:-$HOME/Téléchargements/verdouia.zip}"
APP="$HOME/Verdouia"
PORT_WEB=8090

echo "== 1/6 Extraction =="
if [ -f "$ZIP" ]; then
  rm -rf "$APP"; mkdir -p "$APP"
  unzip -q -o "$ZIP" -d "$APP"
  # aplatir si un seul sous-dossier
  if [ "$(ls -A "$APP" | wc -l)" -eq 1 ] && [ -d "$APP/$(ls "$APP")" ]; then
    SUB="$APP/$(ls "$APP")"; mv "$SUB"/* "$SUB"/.[!.]* "$APP"/ 2>/dev/null || true; rmdir "$SUB" 2>/dev/null || true
  fi
  echo "  [ok] extrait dans $APP"
else
  echo "  [warn] zip absent ($ZIP) — j'utilise les fichiers déjà dans $APP"
  mkdir -p "$APP"
  for f in verdouia.html verdouia-moteur.py index.html architecture.json plan.md rapport-qa.md; do
    [ -f "$HOME/Téléchargements/$f" ] && cp -n "$HOME/Téléchargements/$f" "$APP/"
  done
fi
cd "$APP"
ls -la

echo "== 2/6 Documentation =="
for d in plan.md rapport-qa.md README.md; do
  F=$(find . -maxdepth 2 -name "$d" | head -1)
  [ -n "$F" ] && { echo "--- $F ---"; head -40 "$F"; echo; }
done

MOTEUR=$(find . -maxdepth 2 -name 'verdouia-moteur.py' | head -1)
[ -z "$MOTEUR" ] && MOTEUR=$(find . -maxdepth 2 -name '*.py' | head -1)
[ -z "$MOTEUR" ] && { echo "[err] aucun .py trouvé"; false; }
echo "  moteur : $MOTEUR"

echo "== 3/6 Python et dépendances =="
command -v python3 >/dev/null || { echo "sudo apt install python3 python3-venv"; false; }
python3 -m py_compile "$MOTEUR" && echo "  [ok] syntaxe Python valide"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q --upgrade pip
if [ -f requirements.txt ]; then
  pip install -q -r requirements.txt
else
  # détecte les imports non standard
  MODS=$(python3 - "$MOTEUR" <<'PY'
import ast, sys
std = set(sys.stdlib_module_names)
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read())
mods = set()
for n in ast.walk(tree):
    if isinstance(n, ast.Import):
        mods |= {a.name.split('.')[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
        mods.add(n.module.split('.')[0])
alias = {"cv2":"opencv-python","PIL":"pillow","yaml":"pyyaml","sklearn":"scikit-learn","bs4":"beautifulsoup4","dotenv":"python-dotenv"}
print(" ".join(alias.get(m, m) for m in sorted(mods - std)))
PY
)
  if [ -n "$MODS" ]; then echo "  modules : $MODS"; pip install -q $MODS; else echo "  [ok] stdlib uniquement"; fi
fi

echo "== 4/6 Ollama (si utilisé) =="
if grep -qiE 'ollama|11434' "$MOTEUR" *.html 2>/dev/null; then
  command -v ollama >/dev/null || { echo "  installe : curl -fsSL https://ollama.com/install.sh | sh"; false; }
  curl -s localhost:11434/api/tags >/dev/null || { nohup ollama serve > ollama.log 2>&1 & sleep 3; }
  MODEL=$(grep -ohE '(llama|mistral|qwen|gemma|phi)[a-z0-9.]*:[a-z0-9.]+' "$MOTEUR" | head -1)
  [ -n "$MODEL" ] && { echo "  modèle : $MODEL"; ollama pull "$MODEL"; }
else
  echo "  [ok] pas d'Ollama requis"
fi

echo "== 5/6 Lancement du moteur =="
pkill -f "$(basename "$MOTEUR")" 2>/dev/null || true
nohup python3 "$MOTEUR" > moteur.log 2>&1 &
PID=$!; sleep 3
if kill -0 $PID 2>/dev/null; then
  echo "  [ok] moteur actif (PID $PID)"
  ss -ltnp 2>/dev/null | grep "pid=$PID" | awk '{print "  écoute sur " $4}'
else
  echo "  [warn] le moteur s'est arrêté tout de suite :"; tail -20 moteur.log
fi

echo "== 6/6 Interface web =="
PAGE=$(find . -maxdepth 2 -name 'verdouia.html' | head -1)
[ -z "$PAGE" ] && PAGE=$(find . -maxdepth 2 -name 'index.html' | head -1)
fuser -k $PORT_WEB/tcp 2>/dev/null || true
nohup python3 -m http.server $PORT_WEB > web.log 2>&1 &
sleep 1
URL="http://localhost:$PORT_WEB/${PAGE#./}"
echo "  [ok] $URL"
xdg-open "$URL" >/dev/null 2>&1 &

echo
echo "Logs : $APP/moteur.log  |  $APP/web.log"
echo "Arrêter : pkill -f verdouia-moteur.py; fuser -k $PORT_WEB/tcp"
read -rp "Entrée pour fermer ce terminal (l'app continue)..."
EOF
chmod +x ~/lancer_verdouia.sh && ~/lancer_verdouia.sh
