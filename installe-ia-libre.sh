#!/bin/bash
# Installe IA-LIBRE (IA gratuites sans clé) et la branche à Verdouia + nexus-recherche
PORT=8899; DIR="$HOME/ia-libre"; mkdir -p "$DIR"
cat > "$DIR/ia-libre.py" <<'PYEOF'
#!/usr/bin/env python3
# IA-LIBRE : relais local OpenAI-compatible, IA gratuites SANS clé, bascule auto.
import json, sys, time, urllib.request, urllib.error, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8899
# (nom, url, modèle) — aucune clé, aucun compte
FOURNISSEURS = [
    ("GrexLabs",     "https://www.grexlabs.in/api/v1/chat/completions",   "auto:free"),
    ("JarvisClaw",   "https://api.jarvisclaw.ai/v1/chat/completions",     "auto/free"),
    ("FLM",          "https://flm.stonech.at/v1/chat/completions",        "auto"),
    ("BlockRun",     "https://blockrun.ai/api/v1/chat/completions",       "nvidia/nemotron-3.5-lightning"),
    ("Pollinations", "https://text.pollinations.ai/openai",               "openai"),
    ("ApiAiFree",    "https://api.apiaifree.com/v1/chat/completions",     "auto"),
]
PAUSE = {}  # fournisseur -> heure de reprise après échec
CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS"}

class H(BaseHTTPRequestHandler):
    def log_message(self, f, *a): sys.stderr.write("[ia-libre] " + (f % a) + "\n")
    def entetes(self, code, ctype="application/json"):
        self.send_response(code); self.send_header("Content-Type", ctype)
        for k, v in CORS.items(): self.send_header(k, v)
        self.end_headers()
    def do_OPTIONS(self): self.entetes(204)
    def do_GET(self):
        chemin = urllib.parse.unquote(self.path.split("?")[0]).strip("/")
        if chemin and not chemin.endswith("models"):
            self.texte_seul = True
            corps = {"messages": [{"role": "user", "content": chemin}]}
            return self.repondre(corps)
        data = [{"id": n, "object": "model", "owned_by": "ia-libre"} for n, _, _ in FOURNISSEURS]
        self.entetes(200); self.wfile.write(json.dumps({"object": "list", "data": [{"id": "auto", "object": "model"}] + data}).encode())
    def do_POST(self):
        try: corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except Exception: self.entetes(400); self.wfile.write(b'{"error":"JSON invalide"}'); return
        self.repondre(corps)
    def repondre(self, corps):
        voulu = str(corps.get("model", ""))
        ordre = sorted(FOURNISSEURS, key=lambda f: (f[0] != voulu, PAUSE.get(f[0], 0) > time.time()))
        erreurs = []
        for nom, url, modele in ordre:
            req = dict(corps, model=modele)
            r = urllib.request.Request(url, json.dumps(req).encode(), method="POST",
                    headers={"Content-Type": "application/json", "User-Agent": "ia-libre/1.0"})
            try:
                rep = urllib.request.urlopen(r, timeout=60)
                ctype = rep.headers.get("Content-Type", "application/json")
                if corps.get("stream"):
                    self.entetes(200, ctype)
                    while True:
                        b = rep.read1(4096) if hasattr(rep, "read1") else rep.read(4096)
                        if not b: break
                        self.wfile.write(b); self.wfile.flush()
                    return
                donnees = rep.read()
                j = json.loads(donnees)
                if not j.get("choices"): raise ValueError("réponse vide")
                j["fournisseur"] = nom
                self.log_message("OK via %s", nom)
                if getattr(self, "texte_seul", False):
                    self.entetes(200, "text/plain; charset=utf-8")
                    self.wfile.write(j["choices"][0]["message"]["content"].encode()); return
                self.entetes(200); self.wfile.write(json.dumps(j).encode()); return
            except Exception as e:
                PAUSE[nom] = time.time() + 120
                erreurs.append(f"{nom}: {e}"); self.log_message("échec %s : %s", nom, e)
        self.entetes(502); self.wfile.write(json.dumps({"error": {"message": "Toutes les IA gratuites ont échoué", "details": erreurs}}).encode())

print(f"IA-LIBRE prête : http://127.0.0.1:{PORT}/v1/chat/completions (aucune clé)", flush=True)
ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
PYEOF
chmod +x "$DIR/ia-libre.py"
pkill -f "ia-libre.py" 2>/dev/null; sleep 1
# Démarrage automatique à chaque session
if systemctl --user status >/dev/null 2>&1; then
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/ia-libre.service" <<EOF
[Unit]
Description=IA-LIBRE (IA gratuites sans cle)
[Service]
ExecStart=/usr/bin/python3 $DIR/ia-libre.py $PORT
Restart=always
[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload && systemctl --user enable --now ia-libre.service
else
  setsid nohup python3 "$DIR/ia-libre.py" $PORT > "$DIR/ia-libre.log" 2>&1 < /dev/null &
fi
sleep 2
echo "== Test IA-LIBRE :"
curl -s -m 90 "http://127.0.0.1:$PORT/v1/chat/completions" -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"Reponds juste: IA-LIBRE OK"}]}' \
  | python3 -c 'import sys,json; j=json.load(sys.stdin); print("  ✅", j["choices"][0]["message"]["content"].strip(), "(via", j.get("fournisseur","?")+")")' \
  || echo "  ❌ pas de réponse (internet ?)"
echo "== Branchement de tes projets :"
find "$HOME" -maxdepth 5 -type d \( -name Verdouia -o -name nexus-recherche \) -not -path '*/node_modules/*' 2>/dev/null | while read -r P; do
  grep -rlI "text.pollinations.ai" "$P" --exclude-dir={node_modules,.next,.git,dist,build} \
    --exclude='*.avant-ialibre' 2>/dev/null | while read -r F; do
    cp -n "$F" "$F.avant-ialibre"
    sed -i "s#https\?://text\.pollinations\.ai#http://127.0.0.1:$PORT#g" "$F"
    echo "  ✅ branché : $F  (sauvegarde : $F.avant-ialibre)"
  done
done
echo
echo "IA-LIBRE : http://127.0.0.1:$PORT/v1  | clé : n'importe quoi (ex: libre)"
echo "Relance Verdouia et nexus-recherche (npm run build) pour qu'ils l'utilisent."
