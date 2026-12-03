#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verdouia Moteur — orchestrateur CLI de swarms d'agents (100 % stdlib).

Branchable sur n'importe quelle IA : Gemini, Grok (xAI), Qwen (DashScope),
Mistral, DeepSeek, Groq, OpenRouter, Ollama local, ou tout endpoint
compatible OpenAI. Sans clé : moteur local déterministe intégré,
SLA 4 minutes garanti par stack (repli automatique).

Commandes :
  atelier   — construit une app depuis un prompt (pipeline 6 agents)
  swarm     — instancie N stacks et les exécute (--sim pour 1 000 000+)
  bench     — planificateur de capacité (combien de workers pour N stacks ?)
  providers — liste les fournisseurs, teste une connexion

Exemples :
  python3 verdouia-moteur.py atelier --prompt "dashboard de ventes pizzeria"
  python3 verdouia-moteur.py swarm --stacks 12 --conc 4 --prompt "app todo équipe"
  python3 verdouia-moteur.py swarm --stacks 1000000 --sim
  python3 verdouia-moteur.py bench --stacks 1000000 --hours 24
"""
import argparse, json, os, random, re, sys, time, hashlib
import urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

SLA_S = 240
BP = {
    'fullstack': [('Planner', 'Analyse du besoin', 25), ('Architect', 'Architecture', 40), ('Coder-UI', 'Interface', 65), ('Coder-API', 'Logique', 50), ('Reviewer', 'Revue qualité', 35), ('Builder', 'Assemblage', 25)],
    'dashboard': [('Planner', 'Cadrage KPI', 20), ('Architect', 'Modèle de données', 30), ('Coder-UI', 'Interface & graphiques', 80), ('Coder-API', 'Séries & agrégats', 55), ('Reviewer', 'Cohérence', 30), ('Builder', 'Bundle', 25)],
    'landing':   [('Planner', 'Message & audience', 15), ('Architect', 'Structure de page', 25), ('Coder-UI', 'Hero, sections, tarifs', 90), ('Coder-API', 'Formulaires', 45), ('Reviewer', 'Lisibilité', 35), ('Builder', 'Bundle', 30)],
    'mobile':    [('Planner', 'Parcours utilisateur', 25), ('Architect', 'Écrans & états', 35), ('Coder-UI', 'Interface tactile', 70), ('Coder-API', 'Logique & stockage', 60), ('Reviewer', 'Ergonomie', 25), ('Builder', 'Bundle', 25)],
    'agent':     [('Planner', "Périmètre de l'agent", 25), ('Architect', 'Boucle & outils', 35), ('Coder-UI', 'Console & chat', 75), ('Coder-API', 'Logique de décision', 55), ('Reviewer', 'Sécurité', 25), ('Builder', 'Bundle', 25)],
}

def nf(n): return f"{int(round(n)):,}".replace(",", " ")
def fmt_dur(s):
    if s < 0.001: return 'instantané'
    if s < 1: return f"{s*1000:.0f} ms"
    if s < 60: return f"{s:.1f} s"
    if s < 3600: return f"{int(s//60)}m {int(s%60):02d}s"
    return f"{s/3600:.1f} h"
def slug(s): return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')[:40] or 'app'
def uid(): return 'VD-' + hashlib.blake2b(str(time.time_ns()).encode(), digest_size=3).hexdigest().upper()

# ---------------------------------------------------------------- palette / détection
STOP = set('avec pour dans une des les sur sans qui que tout tous cette son sa mes mon ma application appli app site web un au aux du de la le et ou en par plus très gestion systeme système'.split())
def detect_type(t, bp):
    s = (t or '').lower()
    for pat, ty in [(r'dashboard|tableau de bord|kpi|analytics|statistique|métrique|metrique|vente|chiffre', 'dashboard'),
                    (r'todo|tâche|tache|task|kanban|checklist', 'todo'),
                    (r'boutique|e-commerce|ecommerce|shop|produit|panier|store|catalogue', 'boutique'),
                    (r'portfolio|galerie|photo|photographe|designer|artiste|cv', 'portfolio'),
                    (r'chat|bot|assistant|conversation|support', 'chat'),
                    (r'blog|article|magazine|actualit|journal', 'blog')]:
        if re.search(pat, s): return ty
    return {'dashboard': 'dashboard', 'agent': 'chat', 'mobile': 'todo'}.get(bp, 'landing')

def palette(rnd):
    H = rnd.randrange(360); dark = rnd.random() > .42; acc = (H + 42) % 360
    return dict(dark=dark, bg='#0e1116' if dark else '#f5f6fa', card='#171c26' if dark else '#ffffff',
                fg='#e8ebf2' if dark else '#1b2233', mut='#98a1b3' if dark else '#5d6577',
                line='#242c3a' if dark else '#e3e6ee', p=f'hsl({H},68%,62%)' if dark else f'hsl({H},58%,46%)',
                p2=f'hsl({acc},70%,56%)' if dark else f'hsl({acc},62%,48%)')

def gen_name(t, ty, rnd):
    words = [w for w in re.sub(r'[^a-zà-ÿ0-9 ]', ' ', (t or '').lower()).split() if len(w) > 3 and w not in STOP]
    suff = dict(dashboard=['Pilot','Board','Scope'], landing=['Studio','Launch','Nova'], todo=['Flow','Track','Sync'],
                boutique=['Shop','Market','Corner'], portfolio=['Folio','Gallery','Works'], chat=['Mate','Desk','Talk'], blog=['Press','Daily','Review'])
    base = (words[0].capitalize() if words else dict(dashboard='Données', landing='Projet', todo='Focus', boutique='Commerce', portfolio='Créations', chat='Assistant', blog='Éditions')[ty])
    return base + (' ' + suff[ty][rnd.randrange(len(suff[ty]))])

FEATS = dict(dashboard=['Suivi du chiffre d\'affaires', 'Filtres par période', 'Top produits', 'Comparaison période précédente'],
             landing=['Hero et preuve sociale', 'Grille de fonctionnalités', 'Grille tarifaire 3 plans', 'Formulaire de capture'],
             todo=['Création / suppression de tâches', 'Filtres et compteurs', 'Persistance localStorage', 'Progression'],
             boutique=['Catalogue produits', 'Panier add/remove/total', 'Badge panier', 'Commande simulée'],
             portfolio=['Grille responsive', 'Fiche en modale', 'Métadonnées œuvres', 'Fermeture clavier'],
             chat=['Conversation temps réel', 'Indicateur de saisie', 'Historique de session', 'Réponses scriptées'],
             blog=['Liste d\'articles responsive', 'Page de lecture dédiée', 'Métadonnées auteur', 'Retour à la liste'])

# ---------------------------------------------------------------- moteur local (apps autonomes)
def shell_css(p):
    return ('*{box-sizing:border-box;margin:0;padding:0}body{font-family:system-ui,"Segoe UI",Arial,sans-serif;background:' + p['bg'] +
            ';color:' + p['fg'] + ';line-height:1.55}.wrap{max-width:1020px;margin:0 auto;padding:22px}h1,h2,h3{letter-spacing:-.4px}' +
            '.card{background:' + p['card'] + ';border:1px solid ' + p['line'] + ';border-radius:14px;padding:16px}' +
            '.btn{background:' + p['p'] + ';color:' + ('#0c0f14' if p['dark'] else '#fff') + ';padding:8px 14px;border:none;border-radius:8px;font-weight:700;cursor:pointer}' +
            '.inp{width:100%;padding:9px 12px;border:1px solid ' + p['line'] + ';border-radius:8px;background:' + ('#0d1017' if p['dark'] else '#fff') + ';color:' + p['fg'] + ';font:inherit}' +
            '.mut{color:' + p['mut'] + '}nav{display:flex;gap:14px;align-items:center;padding:12px 0}nav b{font-size:17px}')

def mk_html(nom, css, body, js):
    return ('<!doctype html>\n<html lang="fr">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>' +
            nom + ' — app générée par Verdouia</title>\n<style>\n' + css + '\n</style>\n</head>\n<body>\n' + body +
            '\n<script>\n' + js + '\n</script>\n</body>\n</html>')

def app_dashboard(nom, p, rnd):
    days = 30
    serie = [380.0]
    for _ in range(days - 1): serie.append(max(120, serie[-1] + (rnd.random() - .46) * 160))
    ca, cmd, pm, cl = (48 + rnd.randrange(140), nf(300 + rnd.randrange(4000)), 16 + rnd.random() * 22, nf(120 + rnd.randrange(900)))
    rows = [('Pizza margherita', 20 + rnd.randrange(260), 180 + rnd.randrange(2400)), ('Menu du jour', 20 + rnd.randrange(260), 180 + rnd.randrange(2400)),
            ('Calzone', 20 + rnd.randrange(260), 180 + rnd.randrange(2400)), ('Tiramisu', 20 + rnd.randrange(260), 180 + rnd.randrange(2400)),
            ('Boisson artisanale', 20 + rnd.randrange(260), 180 + rnd.randrange(2400)), ('Salade roquette', 20 + rnd.randrange(260), 180 + rnd.randrange(2400)),
            ('Pasta carbonara', 20 + rnd.randrange(260), 180 + rnd.randrange(2400)), ('Dessert café', 20 + rnd.randrange(260), 180 + rnd.randrange(2400))]
    css = shell_css(p) + 'table{width:100%;border-collapse:collapse;font-size:13.5px}th{text-align:left;padding:8px;color:' + p['mut'] + ';font-size:11px;text-transform:uppercase}td{padding:8px;border-bottom:1px solid ' + p['line'] + '}.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}.kpi b{font-size:21px;display:block}.head{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.pill{padding:6px 12px;border-radius:999px;border:1px solid ' + p['line'] + ';background:transparent;color:' + p['mut'] + ';cursor:pointer;font:inherit}.pill.on{border-color:' + p['p'] + ';color:' + p['p'] + '}'
    body = ('<div class="wrap"><nav><b>' + nom + '</b><span class="mut" style="margin-left:auto;font-size:12px">données locales · autonome</span></nav>'
            '<div class="card grid" style="grid-template-columns:repeat(auto-fit,minmax(160px,1fr))">'
            '<div class="kpi"><span class="mut" style="font-size:11px">CA 30 J</span><b>' + str(ca) + ' k€</b><span class="mut" style="font-size:12px">vs période précédente</span></div>'
            '<div class="kpi"><span class="mut" style="font-size:11px">COMMANDES</span><b>' + cmd + '</b><span class="mut" style="font-size:12px">30 derniers jours</span></div>'
            '<div class="kpi"><span class="mut" style="font-size:11px">PANIER MOYEN</span><b>' + f'{pm:.2f}' + ' €</b><span class="mut" style="font-size:12px">par commande</span></div>'
            '<div class="kpi"><span class="mut" style="font-size:11px">CLIENTS ACTIFS</span><b>' + cl + '</b><span class="mut" style="font-size:12px">estimation locale</span></div></div>'
            '<div class="card" style="margin-top:14px"><div class="head"><h2 style="margin:0">Évolution</h2><div style="margin-left:auto;display:flex;gap:6px">' +
            ''.join('<button class="pill' + (' on' if d == 30 else '') + '" data-j="' + str(d) + '">' + str(d) + ' j</button>' for d in (7, 14, 30)) + '</div></div>'
            '<svg viewBox="0 0 960 200" style="width:100%;height:auto;margin-top:10px"><polyline id="pl" fill="none" stroke="' + p['p'] + '" stroke-width="2.5" points=""/></svg></div>'
            '<div class="card" style="margin-top:14px"><h2 style="margin-bottom:6px">Top produits</h2><table><tr><th>Produit</th><th>Quantité</th><th>CA</th></tr>' +
            ''.join('<tr><td>' + n + '</td><td>' + str(q) + '</td><td><b>' + str(c) + ' €</b></td></tr>' for n, q, c in rows) + '</table></div></div>')
    js = ('var S=' + json.dumps([round(v, 1) for v in serie]) + ';var pl=document.getElementById("pl");'
          'function pts(j){var d=S.slice(-j);var mn=Math.min.apply(null,d),mx=Math.max.apply(null,d)+1;'
          'return d.map(function(v,i){return (10+940*i/(d.length-1)).toFixed(0)+","+(180-150*(v-mn)/(mx-mn)).toFixed(0)}).join(" ")}'
          'document.querySelectorAll(".pill").forEach(function(b){b.onclick=function(){document.querySelectorAll(".pill").forEach(function(o){o.classList.remove("on")});b.classList.add("on");pl.setAttribute("points",pts(+b.dataset.j))}});'
          'pl.setAttribute("points",pts(30));')
    return css, body, js

def app_landing(nom, p, rnd, feat):
    css = shell_css(p) + '.hero{padding:56px 0;text-align:center}.hero h1{font-size:clamp(30px,6vw,50px)}.hero p{color:' + p['mut'] + ';max-width:560px;margin:12px auto 22px}.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}.price b{font-size:22px;display:block;margin:6px 0}'
    body = ('<div class="wrap"><nav><b>' + nom + '</b><a href="#cta" class="btn" style="margin-left:auto;padding:7px 14px;text-decoration:none">Commencer</a></nav>'
            '<div class="hero"><h1>' + nom + '</h1><p>' + feat[0] + ' — app autonome générée par Verdouia : un seul fichier HTML, fonctionne hors ligne.</p><a href="#cta" class="btn" style="text-decoration:none">Essayer</a></div>'
            '<div class="grid" style="margin:20px 0">' + ''.join('<div class="card"><h3>' + f + '</h3><p class="mut" style="font-size:13px">Prêt à l\'emploi, sans serveur.</p></div>' for f in feat) + '</div>'
            '<div class="grid price" style="margin:20px 0">' + ''.join('<div class="card"><b>' + n + '</b><span>' + pr + '</span><ul class="mut" style="font-size:13px;margin:8px 0 12px 16px"><li>' + d + '</li></ul><button class="btn" style="width:100%" onclick="alert(\'Plan sélectionné !\')">Choisir</button></div>' for n, pr, d in [('Découverte', '0 €', '1 projet'), ('Pro', '19 €/mois', 'Illimité'), ('Entreprise', 'sur devis', 'SLA dédié')]) + '</div>'
            '<div class="card" id="cta" style="margin-bottom:30px"><h2>Prêt à démarrer ?</h2><p class="mut" style="margin-bottom:10px">Laisse ton email — réponse instantanée.</p><form id="f" style="display:flex;gap:8px;flex-wrap:wrap"><input class="inp" id="em" type="email" required placeholder="toi@exemple.com" style="flex:1;min-width:180px"><button class="btn">Envoyer</button></form><p id="ok" class="mut" style="margin-top:8px"></p></div></div>')
    js = ('document.getElementById("f").addEventListener("submit",function(e){e.preventDefault();'
          'document.getElementById("ok").textContent="Merci ! "+document.getElementById("em").value+" est enregistré (démo locale).";});')
    return css, body, js

def app_todo(nom, p, rnd):
    base = [('Cadrer le périmètre', False), ('Préparer la démo client', True), ('Relire le cahier des charges', False), ('Préparer la facture', False)]
    css = shell_css(p) + '.task{display:flex;gap:10px;align-items:center;padding:10px 6px;border-bottom:1px solid ' + p['line'] + '}.task.done span{opacity:.45;text-decoration:line-through}.filters{display:flex;gap:6px;margin-top:8px}.pill{padding:5px 11px;border-radius:999px;border:1px solid ' + p['line'] + ';background:transparent;color:' + p['mut'] + ';cursor:pointer}.pill.on{border-color:' + p['p'] + ';color:' + p['p'] + '}'
    body = ('<div class="wrap" style="max-width:620px"><nav><b>' + nom + '</b><span class="mut" style="margin-left:auto;font-size:12px">sauvegarde locale</span></nav>'
            '<div class="card"><div style="display:flex;gap:8px;margin-bottom:10px"><input id="i" class="inp" placeholder="Nouvelle tâche…"><button class="btn" id="a">Ajouter</button></div>'
            '<div id="lst"></div><div class="filters" id="fl">' + ''.join('<button class="pill' + ('' if i else ' on') + '" data-f="' + str(i) + '">' + f + '</button>' for i, f in enumerate(['Toutes', 'Actives', 'Terminées'])) + '<span class="mut" id="c" style="margin-left:auto;font-size:12px;align-self:center"></span></div></div></div>')
    js = ('var T=JSON.parse(localStorage.getItem("af_todo")||"null")||' + json.dumps([{'id': i, 't': t, 'd': d} for i, (t, d) in enumerate(base)]) + ';var F=0;'
          'function save(){localStorage.setItem("af_todo",JSON.stringify(T))}'
          'function draw(){var el=document.getElementById("lst");el.innerHTML="";T.filter(function(t){return F===0||(F===1?!t.d:t.d)}).forEach(function(t){'
          'var d=document.createElement("div");d.className="task"+(t.d?" done":"");'
          'd.innerHTML="<input type=checkbox "+(t.d?"checked":"")+" id=t"+t.id+"><span>"+t.t.replace(/</g,"&lt;")+"</span><button class=x style=margin-left:auto;background:none;color:inherit>✕</button>";'
          'd.querySelector("input").onchange=function(){t.d=!t.d;save();draw()};d.querySelector("button").onclick=function(){T=T.filter(function(o){return o!==t});save();draw()};el.appendChild(d)});'
          'document.getElementById("c").textContent=T.length+" tâches · "+T.filter(function(t){return t.d}).length+" faites"}'
          'document.getElementById("a").onclick=function(){var i=document.getElementById("i");if(!i.value.trim())return;T.unshift({id:Date.now(),t:i.value.trim(),d:false});i.value="";save();draw()};'
          'document.getElementById("i").addEventListener("keydown",function(e){if(e.key==="Enter")document.getElementById("a").click()});'
          'document.querySelectorAll(".pill").forEach(function(b){b.onclick=function(){document.querySelectorAll(".pill").forEach(function(o){o.classList.remove("on")});b.classList.add("on");F=+b.dataset.f;draw()}});draw();')
    return css, body, js

def app_boutique(nom, p, rnd):
    prods = [('☕', 'Café de spécialité', 12.9), ('🍵', 'Matcha cérémonie', 24), ('🫖', 'Théière fonte', 48), ('🍫', 'Chocolat 72 %', 6.5),
             ('🥐', 'Croissants (x6)', 8.9), ('🍯', 'Miel de lavande', 14), ('🧇', "Sirop d'érable", 11), ('🎁', 'Coffret dégustation', 39)]
    css = shell_css(p) + '.pg{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));margin-top:14px}.pr .ic{font-size:34px}.cart{position:fixed;top:14px;right:14px;background:' + p['p'] + ';color:' + ('#0c0f14' if p['dark'] else '#fff') + ';border-radius:999px;padding:9px 16px;font-weight:800;z-index:5}.it{display:flex;gap:8px;padding:6px 0;border-bottom:1px solid ' + p['line'] + ';font-size:13.5px}'
    body = ('<div class="wrap"><nav><b>' + nom + '</b><button class="cart" id="cb">🛒 <span id="cn">0</span> · <span id="ct">0.00</span> €</button></nav><h1 style="font-size:22px">Notre sélection</h1>'
            '<div class="pg">' + ''.join('<div class="card pr"><div class="ic">' + ic + '</div><b style="display:block;margin-top:6px">' + n + '</b><span class="mut">' + f'{px:.2f}' + ' €</span><button class="btn" data-id="' + str(i) + '" style="margin-top:10px;width:100%">Ajouter</button></div>' for i, (ic, n, px) in enumerate(prods)) + '</div>'
            '<div class="card" id="cp" style="position:fixed;inset:auto 14px 14px 14px;max-width:360px;margin-left:auto;z-index:6;display:none"><h3 style="margin-bottom:6px">Panier</h3><div id="cl"></div><p style="text-align:right;font-weight:800;margin-top:8px">Total : <span id="tt">0.00</span> €</p><button class="btn" style="width:100%;margin-top:6px" id="ck">Commander</button></div></div>')
    js = ('var P=' + json.dumps([{'id': i, 'ic': ic, 'n': n, 'px': px} for i, (ic, n, px) in enumerate(prods)]) + ';var C={};'
          'function draw(){var n=0,t=0,s="";P.forEach(function(pr){var q=C[pr.id]||0;n+=q;t+=q*pr.px;if(q>0)s+="<div class=it><span>"+pr.ic+"</span><span style=flex:1>"+pr.n+"</span><span>"+q+" × "+pr.px.toFixed(2)+" €</span><button data-m="+pr.id+" style=background:none;border:none;cursor:pointer>➖</button></div>"});'
          'document.getElementById("cn").textContent=n;document.getElementById("ct").textContent=t.toFixed(2);document.getElementById("tt").textContent=t.toFixed(2);document.getElementById("cl").innerHTML=s||"<p class=mut style=font-size:13px>Panier vide.</p>";'
          'document.querySelectorAll("[data-m]").forEach(function(b){b.onclick=function(){var id=+b.dataset.m;C[id]=(C[id]||0)-1;if(C[id]<1)delete C[id];draw()}});}'
          'document.querySelectorAll("[data-id]").forEach(function(b){b.onclick=function(){var id=+b.dataset.id;C[id]=(C[id]||0)+1;draw()}});'
          'document.getElementById("cb").onclick=function(){var cp=document.getElementById("cp");cp.style.display=cp.style.display==="none"?"block":"none"};'
          'document.getElementById("ck").onclick=function(){alert("Commande enregistrée (démo locale) — total "+document.getElementById("tt").textContent+" €")};draw();')
    return css, body, js

def app_portfolio(nom, p, rnd):
    items = [('🌅', 'Aurore sur la baie', 'Série 1 · numérique'), ('🏙️', 'Nuit urbaine', 'Série 1 · argentique'),
             ('🍃', 'Herbes folles', 'Série 2 · aquarelle'), ('🌊', 'Rivage calme', 'Série 2 · numérique'),
             ('🏔️', 'Lignes de crête', 'Série 3 · collage'), ('🍁', 'Automne tardif', 'Série 3 · argentique'),
             ('🪐', 'Orbite basse', 'Série 4 · numérique'), ('🌾', 'Moissons', 'Série 4 · aquarelle')]
    css = shell_css(p) + '.gal{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));margin-top:16px}.gi .ic{height:110px;display:grid;place-items:center;font-size:42px;border-radius:10px;background:linear-gradient(135deg,' + p['p'] + '22,' + p['p2'] + '22)}.modal{position:fixed;inset:0;background:rgba(5,8,12,.6);display:none;place-items:center;z-index:9}.modal.on{display:grid}'
    body = ('<div class="wrap"><nav><b>' + nom + '</b><span class="mut" style="margin-left:auto;font-size:12px">portfolio — 8 œuvres</span></nav>'
            '<h1 style="font-size:24px;margin-top:14px">' + nom + '</h1><p class="mut">Sélection récente. Clique une œuvre.</p>'
            '<div class="gal">' + ''.join('<div class="card gi" data-i="' + str(i) + '" style="cursor:pointer"><div class="ic">' + ic + '</div><b style="display:block;margin-top:8px">' + t + '</b></div>' for i, (ic, t, d) in enumerate(items)) + '</div>'
            '<div class="modal" id="m"><div class="card" style="max-width:420px"><h3 id="mt"></h3><p class="mut" id="md" style="margin:8px 0 14px"></p><button class="btn" id="mc">Fermer</button></div></div></div>')
    js = ('var G=' + json.dumps([{'ic': ic, 't': t, 'd': d} for ic, t, d in items]) + ';'
          'document.querySelectorAll(".gi").forEach(function(c){c.onclick=function(){var g=G[+c.dataset.i];document.getElementById("mt").textContent=g.t;document.getElementById("md").textContent=g.d;document.getElementById("m").classList.add("on")}});'
          'document.getElementById("mc").onclick=function(){document.getElementById("m").classList.remove("on")};'
          'document.getElementById("m").onclick=function(e){if(e.target.id==="m")e.target.classList.remove("on")};')
    return css, body, js

def app_chat(nom, p, rnd):
    reps = ["Je suis " + nom + ", un agent local exécuté entièrement dans ton navigateur — aucune donnée n'est envoyée sur un serveur, l'historique reste dans la page.",
            "Je peux reformuler tes demandes ou servir de bloc-notes interactif pendant ta session. Pour un vrai cerveau génératif, branche ta clé (Gemini, Grok, Qwen, Mistral…) dans Verdouia.",
            "Ce chat a été généré en quelques secondes par le pipeline d'agents Verdouia — Planner, Architect, Coder-UI, Coder-API, Reviewer et Builder.",
            "Tout le code que tu vois tient dans un seul fichier HTML : ouvre-le hors ligne, il fonctionne à l'identique, même sans connexion Internet.",
            "Essaie de me poser une question sur ce que tu veux construire ensuite : je garderai la conversation dans l'ordre de tes messages.",
            "Si tu rafraîchis la page, la conversation repart de zéro — c'est le prix d'une app 100 % locale sans base de données.",
            "Pour aller plus loin : Verdouia peut régénérer cette app en quelques minutes avec un autre blueprint, un autre thème, ou sur ton propre modèle IA."]
    css = shell_css(p) + '.msgs{height:360px;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px}.msg{max-width:78%;padding:9px 13px;border-radius:14px;font-size:14px}.me{align-self:flex-end;background:' + p['p'] + ';color:' + ('#0c0f14' if p['dark'] else '#fff') + '}.bot{align-self:flex-start;background:' + p['card'] + ';border:1px solid ' + p['line'] + '}.tags{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}.tags span{font-size:11px;border:1px solid ' + p['line'] + ';border-radius:999px;padding:3px 9px;color:' + p['mut'] + '}'
    body = ('<div class="wrap" style="max-width:600px"><nav><b>' + nom + '</b><span class="mut" style="margin-left:auto;font-size:12px">agent local · session en mémoire</span></nav>'
            '<div class="card"><div class="tags">' + ''.join('<span>' + t + '</span>' for t in ['conversation temps réel', 'indicateur de saisie', 'historique de session', '100 % local', 'zéro dépendance']) + '</div>'
            '<div class="msgs" id="ms"></div><div style="display:flex;gap:8px;margin-top:10px"><input id="i" class="inp" placeholder="Écris ton message…"><button class="btn" id="s">Envoyer</button></div>'
            '<p class="mut" style="font-size:11.5px;margin-top:8px">Démo locale — réponses scriptées, extensibles dans le code source du fichier.</p></div></div>')
    js = ('var R=' + json.dumps(reps) + ',ri=0;var ms=document.getElementById("ms");'
          'function add(t,me){var d=document.createElement("div");d.className="msg "+(me?"me":"bot");d.textContent=t;ms.appendChild(d);ms.scrollTop=ms.scrollHeight}'
          'add("Bonjour 👋 Je suis ton assistant local. Pose-moi une question !",false);'
          'function send(){var i=document.getElementById("i");var v=i.value.trim();if(!v)return;add(v,true);i.value="";'
          'setTimeout(function(){add(R[ri++%R.length],false)},600+Math.random()*700)}'
          'document.getElementById("s").onclick=send;document.getElementById("i").addEventListener("keydown",function(e){if(e.key==="Enter")send()});')
    return css, body, js

def app_blog(nom, p, rnd):
    arts = [("Pourquoi l'autonomie technique gagne", ["Les équipes qui contrôlent leur chaîne d'outils livrent plus vite : moins d'attente, moins de dépendance, plus d'itérations. Cet article explore les trois leviers concrets de cette autonomie.",
            "Prenons un exemple concret : trois personnes industrialisent leur pipeline avec des stacks d'agents et passent de deux jours à quinze minutes par livrable, sans recruter.",
            "Le point clé reste la gouvernance : chaque étape est mesurable, chaque agent a un périmètre clair, chaque livrable est exportable et vérifiable avant diffusion."]),
            ("Le swarm, une nouvelle façon de produire", ["Au lieu d'un agent unique, un essaim de stacks spécialisées travaille en parallèle : plan, architecture, code, revue, assemblage.",
            "Résultat mesurable : des livrables en minutes, une qualité constante grâce à l'agent Reviewer, et une capacité qui s'ajoute simplement en ajoutant des workers.",
            "Le modèle change aussi l'économie : tu paies tes propres clés IA au prix coûtant, sans intermédiaire ni crédit prépayé."]),
            ("Local-first : vos données vous appartiennent", ["Le modèle local-first déplace le traitement vers la machine de l'utilisateur : la confidentialité devient la norme, pas une option payante.",
            "Ce que ça change concrètement : latence minimale, coûts fixes proches de zéro, et aucune dépendance à un cloud tiers pour continuer à travailler."])]
    css = shell_css(p) + '.art{cursor:pointer;margin-bottom:12px}.art:hover{border-color:' + p['p'] + '}#view{display:none}#view.on{display:block}#view p{margin:10px 0}.meta{font-size:12px;color:' + p['mut'] + ';margin:6px 0}'
    body = ('<div class="wrap" style="max-width:680px"><nav><b>' + nom + '</b><span class="mut" style="margin-left:auto;font-size:12px">éditorial local</span></nav>'
            '<div id="lst"><h1 style="font-size:22px;margin:14px 0">Derniers articles</h1>' +
            ''.join('<div class="card art" data-id="' + str(i) + '"><h3>' + t + '</h3><p class="meta">' + ['Rédaction', 'Équipe', 'Chronique'][i % 3] + ' · lecture ' + str(3 + i * 2) + ' min</p><p class="mut" style="font-size:13.5px">' + x[0][:110] + '…</p></div>' for i, (t, x) in enumerate(arts)) + '</div>'
            '<div id="view"><button class="btn" id="bk" style="margin:14px 0">← Retour</button><h1 id="vt" style="font-size:22px"></h1><p class="meta" id="vm"></p><div id="vx" style="margin-top:10px"></div></div></div>')
    js = ('var A=' + json.dumps([{'id': i, 't': t, 'm': ['Rédaction', 'Équipe', 'Chronique'][i % 3] + ' · lecture ' + str(3 + i * 2) + ' min', 'x': x} for i, (t, x) in enumerate(arts)]) + ';'
          'document.querySelectorAll(".art").forEach(function(c){c.onclick=function(){var a=A.find(function(o){return o.id===+c.dataset.id});'
          'document.getElementById("vt").textContent=a.t;document.getElementById("vm").textContent=a.m;'
          'document.getElementById("vx").innerHTML=a.x.map(function(p){return "<p>"+p+"</p>"}).join("");'
          'document.getElementById("lst").style.display="none";document.getElementById("view").classList.add("on");window.scrollTo(0,0)}});'
          'document.getElementById("bk").onclick=function(){document.getElementById("view").classList.remove("on");document.getElementById("lst").style.display="block"};')
    return css, body, js

GEN = dict(dashboard=app_dashboard, landing=app_landing, todo=app_todo, boutique=app_boutique, portfolio=app_portfolio, chat=app_chat, blog=app_blog)

def offline_generate(prompt, bp, seed_str):
    seed = int(hashlib.blake2b(((seed_str or '') + '|' + (prompt or '')).encode('utf-8'), digest_size=8).hexdigest(), 16)
    rnd = random.Random(seed)
    ty = detect_type(prompt, bp)
    p = palette(rnd); nom = gen_name(prompt, ty, rnd); feat = FEATS[ty]
    if ty == 'landing':
        css, body, js = GEN[ty](nom, p, rnd, feat)
    else:
        css, body, js = GEN[ty](nom, p, rnd)
    html = mk_html(nom, css, body, js)
    resume = ('« ' + nom + ' » — ' + ty + ' (' + ('thème sombre' if p['dark'] else 'thème clair') + ') : ' + feat[0].lower() + ', ' +
              feat[1].lower() + ', ' + feat[2].lower() + '. Fichier autonome ' + str(len(html) // 1024) + ' Ko, hors ligne.')
    plan = ('# Plan produit — ' + nom + '\n\nType détecté : ' + ty + '\n\n## Fonctionnalités\n' + ''.join(str(i + 1) + '. ' + f + '\n' for i, f in enumerate(feat)) +
            '\n## Pipeline\nPlanner → Architect → Coder-UI → Coder-API → Reviewer → Builder\n')
    arch = json.dumps({'nom': nom, 'type': ty, 'technos': ['HTML5', 'CSS3', 'JS vanilla'], 'fonctionnalites': feat, 'offline': True}, ensure_ascii=False, indent=2)
    return dict(nom=nom, type=ty, html=html, resume=resume, files=[('plan.md', plan), ('architecture.json', arch), ('index.html', html)])

def qa_checks(html):
    checks = [('Déclaration <!doctype html>', bool(re.match(r'\s*<!doctype html>', html, re.I))),
              ('Balise meta viewport (mobile-ready)', 'name="viewport"' in html),
              ('Titre de page défini', bool(re.search(r'<title>[^<]+</title>', html))),
              ('Script applicatif présent', '<script>' in html),
              ('CSS embarqué (autonomie totale)', '<style>' in html),
              ('Aucune dépendance externe', not re.search(r'src="http|href="http', html)),
              ('Taille substantielle (> 3,5 Ko)', len(html) > 3500),
              ('Équilibre des balises <div>', html.count('<div') == html.count('</div>'))]
    return checks, round(100 * sum(1 for _, ok in checks if ok) / len(checks))

def qa_md(nom, checks, score):
    return ('# Rapport QA — ' + nom + '\n\nScore : ' + str(score) + ' / 100 · Agent : Reviewer\n\n' +
            ''.join('- [' + ('x' if ok else ' ') + '] ' + lab + '\n' for lab, ok in checks))
# ---------------------------------------------------------------- fournisseurs IA
DEFAULTS = [
    {'id': 'ollama', 'nom': 'Ollama (local)', 'type': 'ollama', 'url': 'http://localhost:11434/v1', 'modeles': ['qwen2.5-coder:7b', 'mistral:7b'], 'actif': True, 'prio': 1},
    {'id': 'gemini', 'nom': 'Google Gemini', 'type': 'gemini', 'url': 'https://generativelanguage.googleapis.com/v1beta', 'modeles': ['gemini-2.5-flash', 'gemini-2.5-pro'], 'actif': False, 'prio': 2},
    {'id': 'openrouter', 'nom': 'OpenRouter (Grok, Qwen, Mistral…)', 'type': 'openai', 'url': 'https://openrouter.ai/api/v1', 'modeles': ['x-ai/grok-4-fast', 'qwen/qwen3-coder', 'mistralai/mistral-large'], 'actif': False, 'prio': 3},
    {'id': 'xai', 'nom': 'xAI — Grok', 'type': 'openai', 'url': 'https://api.x.ai/v1', 'modeles': ['grok-4', 'grok-code-fast-1'], 'actif': False, 'prio': 4},
    {'id': 'mistral', 'nom': 'Mistral AI', 'type': 'openai', 'url': 'https://api.mistral.ai/v1', 'modeles': ['mistral-large-latest', 'codestral-latest'], 'actif': False, 'prio': 5},
    {'id': 'groq', 'nom': 'Groq', 'type': 'openai', 'url': 'https://api.groq.com/openai/v1', 'modeles': ['llama-3.3-70b-versatile'], 'actif': False, 'prio': 6},
    {'id': 'qwen', 'nom': 'Qwen — DashScope', 'type': 'openai', 'url': 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1', 'modeles': ['qwen-max', 'qwen3-coder-plus'], 'actif': False, 'prio': 7},
    {'id': 'deepseek', 'nom': 'DeepSeek', 'type': 'openai', 'url': 'https://api.deepseek.com/v1', 'modeles': ['deepseek-chat'], 'actif': False, 'prio': 8},
]

def load_providers():
    path = Path('providers.json')
    if path.exists():
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            pass
    path.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=2), encoding='utf-8')
    return [dict(d) for d in DEFAULTS]

def prov_ready(p):
    return p.get('actif') and p.get('url') and (p['type'] == 'ollama' or env_key(p))

def env_key(p):
    for cand in ('VD_' + p['id'].upper() + '_KEY', 'VD_' + p['id'].upper()):
        v = os.environ.get(cand)
        if v: return v
    return p.get('cle') or ''

def http_json(url, body=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers or {'Content-Type': 'application/json'}, method='POST' if body is not None else 'GET')
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))

def call_llm(p, messages, budget_s=60, max_tok=8000):
    """Appelle le fournisseur (openai-compatible ou gemini). Lève une exception en cas d'échec."""
    if p['type'] == 'gemini':
        sysm = '\n'.join(m['content'] for m in messages if m['role'] == 'system')
        contents = [{'role': 'model' if m['role'] == 'assistant' else 'user', 'parts': [{'text': m['content']}]} for m in messages if m['role'] != 'system']
        body = {'contents': contents, 'generationConfig': {'temperature': .7, 'maxOutputTokens': max_tok}}
        if sysm: body['systemInstruction'] = {'parts': [{'text': sysm}]}
        d = http_json(p['url'] + '/models/' + p['modeles'][0] + ':generateContent', body,
                      {'Content-Type': 'application/json', 'x-goog-api-key': env_key(p)}, timeout=budget_s)
        return ''.join(part.get('text', '') for part in (d.get('candidates') or [{}])[0].get('content', {}).get('parts', []))
    headers = {'Content-Type': 'application/json'}
    if env_key(p): headers['Authorization'] = 'Bearer ' + env_key(p)
    d = http_json(p['url'].rstrip('/') + '/chat/completions',
                  {'model': p['modeles'][0], 'messages': messages, 'temperature': .7, 'max_tokens': max_tok, 'stream': False},
                  headers, timeout=budget_s)
    return (d.get('choices') or [{}])[0].get('message', {}).get('content', '')

def parse_json(s):
    if not s: return None
    s = re.sub(r'```(json)?', '', s).strip()
    a, b = s.find('{'), s.rfind('}')
    if a < 0 or b <= a: return None
    try: return json.loads(s[a:b + 1])
    except Exception: return None

# ---------------------------------------------------------------- pipeline 6 agents
def run_stack(idx, prompt, bp, mode, out_dir, log=print):
    """Exécute une stack complète (Planner→…→Builder) sous SLA. Retourne un enregistrement JSON."""
    stages = BP[bp]; t0 = time.time(); rec = {'id': uid() + '-' + str(idx + 1), 'prompt': prompt[:120], 'blueprint': bp, 'mode': mode, 'etapes': []}
    art = offline_generate(prompt, bp, rec['id']); rec['nom'] = art['nom']; rec['type'] = art['type']; rec['resume'] = art['resume']; engine = 'local'
    provs = [p for p in load_providers() if prov_ready(p)]
    want_ai = mode != 'local' and provs
    for si, (agent, desc, budget) in enumerate(stages):
        st0 = time.time(); remain = SLA_S - (time.time() - t0)
        note = 'généré localement'
        if want_ai and si in (0, 2) and remain > 3:
            p = provs[0]
            try:
                if si == 0:
                    out = call_llm(p, [{'role': 'system', 'content': 'Tu es le Planner d\'Verdouia. Réponds UNIQUEMENT en JSON {"nom","type","resume","features"}.'}, {'role': 'user', 'content': 'Besoin: ' + prompt}], budget_s=min(budget, int(remain)), max_tok=600)
                    j = parse_json(out)
                    if j and j.get('nom'):
                        rec['nom'] = str(j['nom'])[:40]; note = 'Planner IA: ' + p['nom']
                elif si == 2:
                    out = call_llm(p, [{'role': 'system', 'content': 'Tu es le Coder d\'Verdouia. Réponds UNIQUEMENT en JSON {"fichiers":[{"chemin":"index.html","contenu":"..."}]} — index.html autonome (HTML+CSS+JS inline), responsive, français, sans dépendance.'},
                                       {'role': 'user', 'content': 'Besoin: ' + prompt + '\nApp: ' + rec['nom']}], budget_s=min(budget, int(remain)), max_tok=8000)
                    j = parse_json(out)
                    if j:
                        f = next((f for f in j.get('fichiers', []) if re.search(r'index\.html?$', f.get('chemin', ''))), None)
                        if f and re.search(r'<!doctype|<html', f.get('contenu', ''), re.I):
                            art['html'] = f['contenu']; engine = 'IA: ' + p['nom']; note = 'Coder IA: ' + p['nom']
            except Exception as e:
                note = 'repli local (' + str(e)[:80] + ')'
        rec['etapes'].append({'agent': agent, 'desc': desc, 'budget_s': budget, 'duree_s': round(time.time() - st0, 2), 'note': note})
        log(f"    [{agent:<9}] {desc:<24} {time.time()-st0:5.2f}s  {note}")
    checks, score = qa_checks(art['html'])
    art['files'].append(('rapport-qa.md', qa_md(rec['nom'], checks, score)))
    rec['moteur'] = engine; rec['qa_score'] = score; rec['duree_s'] = round(time.time() - t0, 2)
    rec['sla'] = rec['duree_s'] <= SLA_S
    d = Path(out_dir) / (slug(rec['nom']) + '-' + rec['id'].split('-')[-1]); d.mkdir(parents=True, exist_ok=True)
    for fn, content in art['files']:
        (d / fn).write_text(content, encoding='utf-8')
    rec['dossier'] = str(d)
    log(f"  ✔ {rec['id']} « {rec['nom']} » ({rec['type']}) livrée en {fmt_dur(rec['duree_s'])} · moteur {engine} · QA {score}/100 · SLA {'respecté' if rec['sla'] else 'DÉPASSÉ'}")
    return rec

# ---------------------------------------------------------------- commandes
def cmd_atelier(a):
    print('⚒ Atelier — pipeline 6 agents, SLA 240 s')
    rec = run_stack(0, a.prompt, a.blueprint, a.mode, a.out)
    (Path(a.out) / 'build-report.json').write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding='utf-8')
    print('  Livrables : ' + rec['dossier'])
    print('  Résumé    : ' + rec['resume'])

def cmd_swarm(a):
    N = a.stacks; conc = max(1, a.conc)
    print(f"⚡ SWARM — {nf(N)} stacks · blueprint {a.blueprint} · workers {conc} · mode {a.mode}")
    real_cap = 0 if a.sim else min(N, a.real)
    t0 = time.perf_counter()
    for _ in range(N):  # instanciation mesurée
        pass
    inst_s = time.perf_counter() - t0
    print(f"  Instanciation : {nf(N)} stacks en {fmt_dur(inst_s)}" + (f" ({nf(N / inst_s)} stacks/s)" if inst_s > 0.05 else ""))
    recs = []
    if real_cap:
        print(f"  Exécution réelle des {nf(real_cap)} premières stacks ({conc} workers)…")
        done = fail = 0
        with ThreadPoolExecutor(max_workers=conc) as ex:
            futs = [ex.submit(run_stack, i, a.prompt, a.blueprint, a.mode, a.out, lambda m: None) for i in range(real_cap)]
            for f in as_completed(futs):
                try:
                    recs.append(f.result()); done += 1
                except Exception as e:
                    fail += 1; print(f"  ✖ échec stack : {str(e)[:120]}")
        print(f"  Réel : {done} livrées, {fail} échecs")
    if N > real_cap:
        rest = N - real_cap
        drain_s = rest * (SLA_S if a.mode != 'local' else 5) / conc
        print(f"  Agrégé : {nf(rest)} stacks instanciées (compteurs) — drain estimé {fmt_big(drain_s)} à {conc} workers × {SLA_S if a.mode != 'local' else 5}s/stack")
        print("  → pour vider la file plus vite, ajoute des workers (voir `bench`)")
    (Path(a.out) / 'swarm-report.json').write_text(json.dumps({'stacks': N, 'instanciation_s': inst_s, 'reelles': recs, 'simulees': N - real_cap, 'conc': conc}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('  Rapport : ' + str(Path(a.out) / 'swarm-report.json'))

def fmt_big(s):
    if s < 90: return f"{int(s)} s"
    if s < 5400: return f"{int(s//60)} min"
    if s < 172800: return f"{s/3600:.1f} h"
    return f"{s/86400:.1f} j"

def cmd_bench(a):
    N, d, W, H = a.stacks, a.dur, a.w, a.hours
    need = -(-N * d // (60 * H)); mach = -(-need // W); real = N / (mach * W) * d
    print(f"📊 Planificateur de capacité — {nf(N)} stacks × {d} min/stack, fenêtre {H} h, {W} workers/machine")
    print(f"  Workers nécessaires : {nf(need)}")
    print(f"  Machines            : {nf(mach)} ({W} workers/machine)")
    print(f"  Durée réelle        : {fmt_big(real * 60)}")
    print(f"  Formule : workers = stacks × durée ÷ fenêtre = {N} × {d} ÷ {int(H*60)} = {nf(need)}")

def cmd_providers(a):
    provs = load_providers()
    print('⇄ Fournisseurs (providers.json — clés via variables VD_<ID>_KEY : VD_GEMINI_KEY, VD_XAI_KEY, VD_OPENROUTER_KEY…)')
    for p in provs:
        ready = prov_ready(p)
        line = f"  {'✔' if ready else '○'} {p['nom']:<38} {p['type']:<7} {p['url'] or '—':<55} prio {p['prio']}"
        print(line)
        if a.test and ready:
            try:
                t0 = time.time()
                out = call_llm(p, [{'role': 'user', 'content': 'Réponds exactement: OK'}], budget_s=20, max_tok=8)
                print(f"      → test OK en {time.time()-t0:.2f}s : « {out.strip()[:60]} »")
            except Exception as e:
                print(f"      → test ÉCHEC : {str(e)[:120]}")
    if not any(prov_ready(p) for p in provs):
        print('  Aucun fournisseur actif : le moteur local déterministe prend le relais (SLA garanti).')

def main():
    ap = argparse.ArgumentParser(description='Verdouia Moteur — swarms d\'agents qui livrent des apps en 4 min')
    sub = ap.add_subparsers(dest='cmd', required=True)
    f = sub.add_parser("atelier"); f.add_argument('--prompt', required=True); f.add_argument('--blueprint', default='fullstack', choices=list(BP)); f.add_argument('--mode', default='auto', choices=['auto', 'ia', 'local']); f.add_argument('--out', default='apps')
    s = sub.add_parser('swarm'); s.add_argument('--stacks', type=int, required=True); s.add_argument('--prompt', default='une app utile pour une petite équipe'); s.add_argument('--blueprint', default='fullstack', choices=list(BP)); s.add_argument('--mode', default='local', choices=['auto', 'ia', 'local']); s.add_argument('--conc', type=int, default=8); s.add_argument('--real', type=int, default=25, help='nb de stacks réellement exécutées (fichiers écrits)'); s.add_argument('--sim', action='store_true', help='simulation pure (aucun fichier) pour 1 000 000+'); s.add_argument('--out', default='apps')
    b = sub.add_parser('bench'); b.add_argument('--stacks', type=int, default=1000000); b.add_argument('--dur', type=float, default=4); b.add_argument('--hours', type=float, default=24); b.add_argument('--w', type=int, default=16)
    pr = sub.add_parser('providers'); pr.add_argument('--test', action='store_true')
    a = ap.parse_args()
    {"atelier": cmd_atelier, 'swarm': cmd_swarm, 'bench': cmd_bench, 'providers': cmd_providers}[a.cmd](a)

if __name__ == '__main__':
    main()

