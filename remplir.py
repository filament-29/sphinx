import os
import time
import random
import json
import requests
from playwright.sync_api import sync_playwright

URL_QUESTIONNAIRE = "https://educ.sphinxonline.net/tiny/a/wvjfdvmi"
NOMBRE_REPONDANTS = 2
SUJET_QUESTIONNAIRE = "Le tourisme a Binic-Etables-sur-Mer et Saint-Quay-Portrieux en Bretagne : sejours, frequence, attentes des visiteurs"

# Mode debug : True => dump complet du DOM des questions a chaque etape bloquee
DEBUG_DUMP = True

PROFILS = [
    "Sophie, 34 ans, infirmiere de Rennes, vient en famille l'ete, apprecie les plages et la tranquillite",
    "Marc, 52 ans, cadre parisien, sejours courts hors saison, recherche gastronomie et patrimoine",
    "Lea, 23 ans, etudiante nantaise, week-ends entre amis, budget serre, fan de randonnee cotiere",
    "Karim, 41 ans, artisan lyonnais, deux semaines en aout en location, vacances familiales classiques",
    "Isabelle, 67 ans, retraitee de Paris, residence secondaire a Binic, vient plusieurs fois par an",
    "Thomas, 29 ans, ingenieur breton, locale qui redecouvre sa region, sportif, mer et velo",
    "Fatima, 38 ans, enseignante de Brest, vacances familiales, prefere le calme aux animations",
    "Pierre, 45 ans, agriculteur du Centre, premiere fois en Bretagne, hebergement camping",
    "Camille, 31 ans, graphiste freelance, teletravaille depuis Saint-Quay une semaine par an",
    "Jean-Luc, 58 ans, chef d'entreprise, vient en couple en hotel, recherche restauration de qualite",
]


def generer_reponse_ouverte(question_texte, profil):
    try:
        resp = requests.post(
            "https://api.mistral.ai/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['MISTRAL_API_KEY']}", "Content-Type": "application/json"},
            json={
                "model": "mistral-small-latest",
                "max_tokens": 200,
                "messages": [{"role": "user", "content": f"Tu incarnes ce repondant : {profil}. Le questionnaire porte sur : {SUJET_QUESTIONNAIRE}. Question posee : {question_texte}. Reponds en 1 a 3 phrases, ton naturel. Reponds UNIQUEMENT par la reponse, sans guillemets, sans preambule."}]
            },
            timeout=30,
        )
        time.sleep(1)
        return resp.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        print(f"  Erreur IA : {e}")
        return "Pas d'avis particulier."


def scroll_complet(page):
    page.evaluate("""
        async () => {
            await new Promise(resolve => {
                let total = 0;
                const timer = setInterval(() => {
                    window.scrollBy(0, 300);
                    total += 300;
                    if (total >= document.body.scrollHeight) { clearInterval(timer); resolve(); }
                }, 80);
            });
        }
    """)
    time.sleep(1)
    page.evaluate("window.scrollTo(0, 0)")
    time.sleep(0.5)


# ============================================================================
# QUESTIONS "ORDERED" (drag-and-drop Sphinx via jquery.sphinx.ordered.js)
# ----------------------------------------------------------------------------
# Le plugin Sphinx transforme une question a choix en interface drag-and-drop.
# Structure typique du DOM dans la question wrapper :
#   <ul class="ui-sortable" id="...source...">  <- items disponibles
#     <li data-id="N" class="ui-sortable-handle">label</li>
#   </ul>
#   <ul class="ui-sortable" id="...target...">  <- zone "Glissez-deposez ici"
#   </ul>
#   <input type="hidden" name="XXX"> ou <select name="XXX">
#
# Le plugin ecoute les events 'sortupdate' / 'sortreceive' / 'sortstop' de
# jQuery UI Sortable sur la liste cible. Pour soumettre programmatiquement :
#   1. Deplacer N items du source vers le target dans le DOM
#   2. Declencher 'sortupdate' (et 'sortreceive') via jQuery
#   3. Verifier que le champ cache est rempli, sinon fallback drag-souris
# ============================================================================

def gerer_questions_ordered(page):
    """
    Detecte les questions Sphinx "ordered" et y depose 1-3 items dans la zone
    cible via manipulation DOM + events jQuery UI.
    Retourne le nombre de questions traitees.
    """
    nb_traitees = page.evaluate("""
        () => {
            const $ = window.jQuery;
            if (!$) return -1;

            // Une question "ordered" contient au moins 2 ul.ui-sortable :
            // une source (avec items) et une cible (zone de depot).
            const wrappers = document.querySelectorAll(
                'section.question, div.question, [class*="wrapper-"]'
            );
            let nb = 0;

            wrappers.forEach(wrap => {
                const lists = wrap.querySelectorAll('ul.ui-sortable, ol.ui-sortable');
                if (lists.length < 2) return;

                // Heuristique : la source contient des items, la cible est vide
                // ou contient un placeholder. On prend la liste avec le PLUS
                // d'items comme source et la liste avec le MOINS comme cible.
                const listsArr = Array.from(lists);
                listsArr.sort((a, b) => b.children.length - a.children.length);
                const source = listsArr[0];
                const target = listsArr[listsArr.length - 1];
                if (source === target) return;
                if (source.children.length === 0) return;
                if (target.children.length > 0) return;  // deja rempli

                // Combien d'items deposer ? 1 a min(3, dispo-1) pour rester realiste
                const dispo = source.children.length;
                const nMax = Math.min(3, Math.max(1, dispo - 1));
                const nb_drop = 1 + Math.floor(Math.random() * nMax);

                // Choix aleatoire des items a deplacer
                const items = Array.from(source.children);
                const shuffled = [...items].sort(() => Math.random() - 0.5);
                const choisis = shuffled.slice(0, nb_drop);

                choisis.forEach(item => {
                    // Deplace l'item dans le DOM
                    target.appendChild(item);
                    // Declenche les events jQuery UI que le plugin Sphinx ecoute
                    const ui = { item: $(item), sender: $(source) };
                    try { $(target).trigger('sortreceive', ui); } catch(e) {}
                    try { $(target).trigger('sortupdate', ui); } catch(e) {}
                    try { $(target).trigger('sortstop',   ui); } catch(e) {}
                    try { $(source).trigger('sortupdate', { item: $(item) }); } catch(e) {}
                });

                // Si le plugin a un hook custom global, on tente aussi
                try { $(target).trigger('change'); } catch(e) {}

                // Verifie que les champs caches associes a la question
                // ont bien ete mis a jour. Si non, on fait un fallback brut :
                // ecrire l'ordre dans le 1er input/select hidden de la wrapper.
                const hiddenInputs = wrap.querySelectorAll(
                    'input[type=hidden], input[type=text]:not([style*="display:none"])'
                );
                const selects = wrap.querySelectorAll('select');
                const valeursOrdre = Array.from(target.children).map(li => {
                    return li.dataset.id || li.dataset.value || li.getAttribute('data-id')
                        || li.getAttribute('value') || li.id || li.innerText.trim();
                });

                if (valeursOrdre.length > 0) {
                    // Fallback : remplir le 1er hidden de la wrapper avec
                    // l'ordre sous plusieurs formats possibles
                    if (hiddenInputs.length > 0 && !hiddenInputs[0].value) {
                        hiddenInputs[0].value = valeursOrdre.join('|');
                        hiddenInputs[0].dispatchEvent(new Event('change', {bubbles: true}));
                    }
                    // Pour chaque select, selectionne l'option correspondant au 1er ordre
                    selects.forEach((sel, idx) => {
                        if (sel.value && sel.value !== '0' && sel.value !== '') return;
                        const v = valeursOrdre[idx % valeursOrdre.length];
                        const opt = Array.from(sel.options).find(o =>
                            o.value === v || o.value === String(v) || o.text.trim() === v
                        );
                        if (opt) {
                            sel.value = opt.value;
                            sel.dispatchEvent(new Event('change', {bubbles: true}));
                            try { $(sel).trigger('change'); } catch(e) {}
                        }
                    });
                }

                nb++;
            });

            return nb;
        }
    """)

    if nb_traitees == -1:
        print("  jQuery indisponible, skip questions ordered")
        return 0
    if nb_traitees > 0:
        print(f"  Questions ordered traitees : {nb_traitees}")
    return nb_traitees


def gerer_questions_ordered_fallback_souris(page):
    """
    Fallback : si la manipulation DOM ci-dessus n'a pas suffi (champs caches
    toujours vides), on simule un vrai drag-and-drop souris sur les items.
    Identifie les paires source/target par classe ui-sortable et deplace
    1 item par questions.
    """
    paires = page.evaluate("""
        () => {
            const wrappers = document.querySelectorAll(
                'section.question, div.question, [class*="wrapper-"]'
            );
            const res = [];
            wrappers.forEach((wrap, idx) => {
                const lists = wrap.querySelectorAll('ul.ui-sortable, ol.ui-sortable');
                if (lists.length < 2) return;
                const arr = Array.from(lists).sort(
                    (a,b) => b.children.length - a.children.length
                );
                const src = arr[0], tgt = arr[arr.length - 1];
                if (src === tgt || src.children.length === 0) return;
                if (tgt.children.length > 0) return;
                // Verifie si un champ cache de cette wrapper est encore vide
                const hidden = wrap.querySelector('input[type=hidden]');
                const tousVides = !hidden || !hidden.value || hidden.value === '0';
                if (!tousVides) return;
                // Marqueur unique
                src.setAttribute('data-auto-src', 'src-' + idx);
                tgt.setAttribute('data-auto-tgt', 'tgt-' + idx);
                res.push({ idx, srcSel: '[data-auto-src="src-'+idx+'"]',
                                   tgtSel: '[data-auto-tgt="tgt-'+idx+'"]' });
            });
            return res;
        }
    """)

    for p in paires:
        try:
            items = page.locator(f"{p['srcSel']} > li, {p['srcSel']} > .ui-sortable-handle").all()
            if not items:
                continue
            target = page.locator(p["tgtSel"]).first
            tb = target.bounding_box()
            if not tb:
                continue
            tx = tb["x"] + tb["width"] / 2
            ty = tb["y"] + tb["height"] / 2
            n_drop = min(2, len(items))
            for item in random.sample(items, n_drop):
                sb = item.bounding_box()
                if not sb:
                    continue
                sx = sb["x"] + sb["width"] / 2
                sy = sb["y"] + sb["height"] / 2
                page.mouse.move(sx, sy)
                page.mouse.down()
                # Mouvement progressif (jQuery UI necessite plusieurs mousemove)
                for step in range(1, 21):
                    page.mouse.move(
                        sx + (tx - sx) * step / 20,
                        sy + (ty - sy) * step / 20,
                    )
                    time.sleep(0.02)
                page.mouse.move(tx, ty)
                time.sleep(0.1)
                page.mouse.up()
                time.sleep(0.3)
            print(f"  Fallback souris drag sur paire #{p['idx']}")
        except Exception as e:
            print(f"  Fallback souris echoue : {e}")


# ============================================================================
# DUMP DIAGNOSTIC
# ============================================================================

def dump_etat_questions(page, numero, etape):
    """Quand une etape boucle, dump la structure des questions obligatoires."""
    rapport = page.evaluate("""
        () => {
            const out = [];
            // Toutes les questions visibles
            const wrappers = document.querySelectorAll(
                'section.question, div.question, [class*="wrapper-"]'
            );
            wrappers.forEach((w, i) => {
                if (w.offsetParent === null) return;
                const erreur = w.querySelector('.field_error, [class*="error"]');
                const erreurTxt = erreur ? erreur.innerText.trim().slice(0, 200) : '';

                const inputs = [];
                w.querySelectorAll('input, select, textarea').forEach(el => {
                    const tag = el.tagName.toLowerCase();
                    const type = el.type || '';
                    const name = el.name || '';
                    const val = (el.value || '').slice(0, 80);
                    const checked = el.checked || false;
                    const visible = el.offsetParent !== null;
                    inputs.push({tag, type, name, value: val, checked, visible});
                });

                const sortables = [];
                w.querySelectorAll('ul.ui-sortable, ol.ui-sortable').forEach(ul => {
                    sortables.push({
                        id: ul.id,
                        cls: ul.className,
                        nbItems: ul.children.length,
                        items: Array.from(ul.children).slice(0, 5).map(li => ({
                            txt: (li.innerText || '').trim().slice(0, 40),
                            dataId: li.dataset.id || '',
                            dataValue: li.dataset.value || '',
                            cls: li.className,
                        })),
                    });
                });

                const titre = (w.querySelector('.title, .libelle, h1, h2, h3, label')
                                || {innerText: ''}).innerText.trim().slice(0, 120);

                // N'inclut que questions avec erreur OU champs requis non remplis
                const hasError = !!erreurTxt;
                const hasUnfilledRequired = inputs.some(i =>
                    i.visible && i.tag === 'input' && (i.type === 'text' || i.type === 'number')
                    && !i.value && i.name && !i.name.startsWith('ssv')
                );
                const hasEmptyTarget = sortables.length >= 2 &&
                    sortables.some(s => s.nbItems === 0);

                if (hasError || hasUnfilledRequired || hasEmptyTarget) {
                    out.push({
                        idx: i,
                        classes: w.className,
                        titre,
                        erreur: erreurTxt,
                        inputs,
                        sortables,
                    });
                }
            });
            return out;
        }
    """)

    print(f"\n  === DUMP repondant {numero} etape {etape} ({len(rapport)} questions a probleme) ===")
    for q in rapport:
        print(f"\n  -- Q#{q['idx']} (classes: {q['classes'][:80]}) --")
        print(f"     Titre : {q['titre']}")
        if q["erreur"]:
            print(f"     ERREUR : {q['erreur']}")
        print(f"     Inputs ({len(q['inputs'])}) :")
        for inp in q["inputs"][:15]:
            print(f"       {inp['tag']}[type={inp['type']}] name={inp['name']!r} "
                  f"val={inp['value']!r} checked={inp['checked']} vis={inp['visible']}")
        if q["sortables"]:
            print(f"     Sortables ({len(q['sortables'])}) :")
            for s in q["sortables"]:
                print(f"       ul#{s['id']} cls={s['cls'][:60]} items={s['nbItems']}")
                for item in s["items"]:
                    print(f"         -> {item['txt']!r} dataId={item['dataId']!r}")

    # Dump JSON complet sur disque pour analyse hors-ligne
    path = f"dump_{numero}_etape{etape}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rapport, f, ensure_ascii=False, indent=2)
    print(f"  Dump JSON : {path}")


# ============================================================================
# AUTRES WIDGETS NON-STANDARDS
# ============================================================================

def gerer_carrousel_images(page):
    """Q18-style : carrousel d'images cliquables (choix unique ou multiple)."""
    nb = page.evaluate("""
        () => {
            let n = 0;
            // Patterns Sphinx pour image-choice
            const imgQs = document.querySelectorAll(
                '.carousel, [class*="image-choice"], [class*="picture"], .choix-image'
            );
            imgQs.forEach(q => {
                const imgs = q.querySelectorAll('img, .item, [role="option"]');
                if (imgs.length === 0) return;
                // Verifie qu'aucun n'est deja selectionne
                const dejaSel = q.querySelector('.selected, [aria-selected="true"], .active');
                if (dejaSel) return;
                const choisi = imgs[Math.floor(Math.random() * imgs.length)];
                try { choisi.click(); n++; } catch(e) {}
            });
            return n;
        }
    """)
    if nb > 0:
        print(f"  Carrousels images cliques : {nb}")
    return nb


# ============================================================================
# REMPLISSAGE PRINCIPAL
# ============================================================================

def remplir_tous_les_champs(page, profil):
    # 1. Q1 sur Oui
    q1_label = page.locator("label[for='1588299720_1']")
    if q1_label.count() > 0:
        try:
            q1_label.click(force=True)
            print("  Q1 (Oui) cliquee")
            time.sleep(1.5)
        except:
            pass

    # 2. Radios via labels
    radio_names = page.evaluate("""
        () => {
            const g = {};
            document.querySelectorAll('input[type=radio]:not([disabled])').forEach(r => {
                if (r.offsetParent !== null) g[r.name] = true;
            });
            return Object.keys(g);
        }
    """)
    print(f"  Radios : {len(radio_names)}")
    for name in radio_names:
        if name == "1588299720":
            continue
        already = page.locator(f"input[type='radio'][name='{name}']:checked").count()
        if already > 0:
            continue
        ids = page.evaluate(f"() => Array.from(document.querySelectorAll('input[type=radio][name=\"{name}\"]')).filter(r => r.offsetParent !== null).map(r => r.id)")
        if ids:
            chosen_id = random.choice(ids)
            try:
                page.locator(f"label[for='{chosen_id}']").first.click(force=True)
                time.sleep(0.15)
            except:
                try:
                    page.evaluate(f"() => {{ const el = document.getElementById('{chosen_id}'); if (el) {{ el.checked = true; el.click(); el.dispatchEvent(new Event('change', {{bubbles: true}})); }} }}")
                except:
                    pass
    time.sleep(0.8)

    # 3a. Checkboxes visibles via labels
    checkbox_names = page.evaluate("""
        () => {
            const g = {};
            document.querySelectorAll('input[type=checkbox]:not([disabled])').forEach(r => {
                if (r.offsetParent !== null) g[r.name] = true;
            });
            return Object.keys(g);
        }
    """)
    print(f"  Checkboxes visibles : {len(checkbox_names)}")
    for name in checkbox_names:
        ids = page.evaluate(f"() => Array.from(document.querySelectorAll('input[type=checkbox][name=\"{name}\"]')).filter(c => c.offsetParent !== null).map(c => c.id)")
        if not ids:
            continue
        candidates = ids[:-1] if len(ids) > 1 else ids
        nb = min(len(candidates), random.randint(1, min(3, len(candidates))))
        for chosen_id in random.sample(candidates, nb):
            try:
                page.locator(f"label[for='{chosen_id}']").first.click(force=True)
                time.sleep(0.15)
            except:
                try:
                    page.evaluate(f"() => {{ const el = document.getElementById('{chosen_id}'); if (el) {{ el.checked = true; el.click(); el.dispatchEvent(new Event('change', {{bubbles: true}})); }} }}")
                except:
                    pass

    # 3b. Checkboxes cachees en JS pur
    nb_caches = page.evaluate("""
        () => {
            const groupes = {};
            document.querySelectorAll('input[type=checkbox]:not([disabled])').forEach(c => {
                groupes[c.name] = groupes[c.name] || [];
                groupes[c.name].push(c);
            });
            let count = 0;
            for (const name in groupes) {
                const cbs = groupes[name];
                if (cbs.some(c => c.checked)) continue;
                const candidates = cbs.length > 1 ? cbs.slice(0, -1) : cbs;
                const nb = Math.min(candidates.length, 2 + Math.floor(Math.random() * 2));
                const shuffled = [...candidates].sort(() => Math.random() - 0.5);
                for (let i = 0; i < nb; i++) {
                    shuffled[i].checked = true;
                    try { shuffled[i].click(); } catch(e) {}
                    shuffled[i].dispatchEvent(new Event('change', {bubbles: true}));
                    shuffled[i].dispatchEvent(new Event('input', {bubbles: true}));
                }
                count++;
            }
            return count;
        }
    """)
    print(f"  Groupes caches coches : {nb_caches}")

    # 3c. Questions "ordered" (drag-and-drop Sphinx) AVANT les selects gen.
    gerer_questions_ordered(page)
    time.sleep(0.5)
    # Fallback souris si certaines questions ordered restent vides
    gerer_questions_ordered_fallback_souris(page)
    time.sleep(0.3)

    # 3d. Carrousel images
    gerer_carrousel_images(page)

    # 4. Selects "libres" (non lies a une question ordered deja traitee)
    nb_selects = page.evaluate("""
        () => {
            const selects = document.querySelectorAll('select');
            let count = 0;
            selects.forEach(sel => {
                if (sel.disabled) return;
                // Skip si le select est dans une question ordered avec target rempli
                const wrap = sel.closest('section.question, div.question, [class*="wrapper-"]');
                if (wrap) {
                    const tgts = wrap.querySelectorAll('ul.ui-sortable, ol.ui-sortable');
                    if (tgts.length >= 2) {
                        const tgtRempli = Array.from(tgts).some(u => u.children.length > 0
                            && Array.from(tgts).filter(o => o.children.length > 0).length < tgts.length);
                        if (tgtRempli) return;  // deja gere par ordered
                    }
                }
                const options = Array.from(sel.options).filter(o => o.value && o.value !== "0");
                if (options.length === 0) return;
                if (sel.value && sel.value !== "0" && sel.value !== "") return;
                const chosen = options[Math.floor(Math.random() * options.length)];
                sel.value = chosen.value;
                sel.dispatchEvent(new Event('change', {bubbles: true}));
                sel.dispatchEvent(new Event('input', {bubbles: true}));
                if (window.jQuery) {
                    try { window.jQuery(sel).trigger('change'); } catch(e) {}
                }
                count++;
            });
            return count;
        }
    """)
    if nb_selects > 0:
        print(f"  Selects remplis : {nb_selects}")

    # 5. Textareas
    textareas = page.locator("textarea").all()
    if textareas:
        print(f"  Textareas : {len(textareas)}")
    for ta in textareas:
        try:
            label = ta.evaluate("el => (el.closest('section.question, [class*=\"question\"]')?.innerText || '').trim()")[:300]
            reponse = generer_reponse_ouverte(label or "Donnez votre avis", profil)
            ta.fill(reponse)
            print(f"    -> {reponse[:60]}...")
        except:
            pass

    # 6. Inputs texte/nombre
    for inp in page.locator("input[type='text'], input[type='number']").all():
        try:
            if not inp.is_visible():
                continue
            type_attr = inp.get_attribute("type") or "text"
            name = inp.get_attribute("name") or ""
            if name.startswith("ssv") or name.startswith("__") or name == "CurrentObservation":
                continue
            # Skip si deja rempli (peut etre le cas pour les champs ordered serialises)
            current = inp.evaluate("el => el.value")
            if current:
                continue
            if type_attr == "number":
                inp.fill(str(random.randint(1, 10)))
            else:
                label = inp.evaluate("el => (el.closest('section.question, [class*=\"question\"]')?.innerText || '').trim()")[:200]
                reponse = generer_reponse_ouverte(label or "Reponse", profil)
                inp.fill(reponse[:100])
        except:
            pass

    # 7. Sliders (Q22 echelle 1-10 type ui-slider)
    sliders = page.locator(".ui-slider").all()
    if sliders:
        print(f"  Sliders : {len(sliders)}")
    for sl in sliders:
        try:
            box = sl.bounding_box()
            if box:
                x = box["x"] + random.uniform(0.2, 0.8) * box["width"]
                y = box["y"] + box["height"] / 2
                page.mouse.click(x, y)
                # Trigger jQuery UI slider events
                try:
                    page.evaluate("""(el) => {
                        const $ = window.jQuery;
                        if ($) { try { $(el).trigger('slidestop'); $(el).trigger('slidechange'); } catch(e) {} }
                    }""", sl.element_handle())
                except:
                    pass
        except:
            pass


def soumettre_etape(page):
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    time.sleep(1)
    for txt in ["Suivant", "Valider", "Envoyer", "Terminer", "Continuer"]:
        btn = page.locator(f"button:visible:has-text('{txt}'), a:visible:has-text('{txt}')").first
        if btn.count() > 0:
            try:
                btn.click(timeout=3000)
                return txt
            except:
                pass
    soumis = page.evaluate("""
        () => {
            const next = document.querySelector('input[name="ssvnext"], #ssvnext');
            if (next) { next.click(); return 'ssvnext'; }
            const form = document.querySelector('form');
            if (form) { form.submit(); return 'form_submit'; }
            return null;
        }
    """)
    return soumis


def est_termine(page):
    titre = page.title().lower()
    if "etape" in titre or "step" in titre:
        return False
    contenu = page.content().lower()
    phrases = ["merci d'avoir", "merci pour votre", "merci de votre", "votre reponse a bien", "reponse enregistree", "questionnaire est termin", "fin du questionnaire"]
    return any(p in contenu for p in phrases)


def traiter_un_repondant(page, profil, numero):
    print(f"\n=== Repondant {numero} : {profil[:60]}... ===")
    page.goto(URL_QUESTIONNAIRE)
    page.wait_for_load_state("networkidle")
    time.sleep(3)
    print(f"  Titre: {page.title()}")
    max_etapes = 7
    for etape in range(1, max_etapes + 1):
        print(f"\n  --- Etape {etape} ---")
        scroll_complet(page)
        remplir_tous_les_champs(page, profil)
        if est_termine(page):
            print(f"  Termine a l'etape {etape}")
            page.screenshot(path=f"fin_{numero}.png")
            return
        ancienne_page = page.evaluate("() => document.querySelector('#CurrentObservation_CurrentPage')?.value")
        resultat = soumettre_etape(page)
        if not resultat:
            print(f"  Soumission impossible")
            page.screenshot(path=f"debug_{numero}_etape{etape}.png", full_page=True)
            if DEBUG_DUMP:
                dump_etat_questions(page, numero, etape)
            return
        print(f"  Etape {etape} soumise ({resultat})")
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except:
            pass
        time.sleep(2)
        nouvelle_page = page.evaluate("() => document.querySelector('#CurrentObservation_CurrentPage')?.value")
        print(f"  Page Sphinx : {ancienne_page} -> {nouvelle_page}")
        if nouvelle_page == ancienne_page:
            erreurs = page.evaluate("""
                () => {
                    const msgs = [];
                    document.querySelectorAll('.field_error, [class*="error"]').forEach(el => {
                        const txt = el.innerText.trim();
                        if (txt && txt.length > 0 && txt.length < 200) msgs.push(txt);
                    });
                    return msgs;
                }
            """)
            print(f"  Boucle Sphinx, erreurs :")
            for e in erreurs[:5]:
                print(f"    - {e}")
            page.screenshot(path=f"erreur_{numero}_etape{etape}.png", full_page=True)
            if DEBUG_DUMP:
                dump_etat_questions(page, numero, etape)
            return
        if est_termine(page):
            print(f"  Termine apres etape {etape}")
            page.screenshot(path=f"fin_{numero}.png")
            return


with sync_playwright() as p:
    navigateur = p.chromium.launch(
        headless=True,
        args=['--disable-blink-features=AutomationControlled', '--no-sandbox']
    )
    for i in range(NOMBRE_REPONDANTS):
        ctx = navigateur.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            locale="fr-FR",
            timezone_id="Europe/Paris",
            viewport={"width": 1366, "height": 768},
        )
        ctx.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            Object.defineProperty(navigator, 'languages', {get: () => ['fr-FR', 'fr']});
        """)
        page = ctx.new_page()
        try:
            traiter_un_repondant(page, PROFILS[i], i + 1)
        except Exception as e:
            print(f"Erreur repondant {i+1} : {e}")
        ctx.close()
        time.sleep(random.uniform(10, 20))
    navigateur.close()

print("\nTermine !")
