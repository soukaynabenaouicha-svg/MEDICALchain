"use strict";
const lang = "en";
let user = null, demo = false, sel = {patient: "PAT-AHMED", doctor: "DR-KARIM"}, sites = [], tab = "", timer = null, patient = null, lastSteps = null, stamp = "";
const T = (en, fr) => lang === "fr" ? fr : en;
const $ = (s, r = document) => r.querySelector(s);

/* Construction du DOM sans innerHTML : aucun texte saisi n'est interprété comme du HTML. */
function h(tag, props, ...kids) {
  const [t, ...cls] = tag.split("."), e = document.createElement(t || "div");
  if (cls.length) e.className = cls.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith("on")) e[k] = v; else if (v === true) e.setAttribute(k, ""); else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const c of kids.flat(9)) if (c != null && c !== false) e.append(c);
  return e;
}
function icon(n) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true"); s.innerHTML = ICONS[n]; return s;
}
const ERR = {"aucun consentement": "No consent from the patient", "consentement expiré": "The consent has expired", "finalité non autorisée": "The patient did not allow this purpose",
  "quota épuisé": "No accesses left on this consent", "praticien suspendu": "This doctor is suspended", "rôle non autorisé": "Not allowed for this role", "déjà voté": "You have already voted",
  "revue close": "This review is closed", "e-mail ou mot de passe incorrect": "Wrong email or password", "cette adresse a déjà un compte": "This email already has an account",
  "mot de passe : 8 caractères au minimum": "Password: at least 8 characters", "nom ou adresse e-mail invalide": "Invalid name or email", "motif obligatoire (5 caractères au minimum)": "A reason is required (at least 5 characters)",
  "médecin non habilité aux urgences": "This doctor is not certified for emergencies", "demande déjà envoyée": "Request already sent", "trop d'essais : attendez 30 secondes": "Too many attempts: wait 30 seconds",
  "consentement vide ou expiré": "Choose at least one purpose", "identité refusée": "This identity was refused", "patient inconnu": "Unknown patient", "dossier inconnu": "Unknown record", "établissement invalide": "Choose a hospital", "requête invalide": "Invalid request", "pré-autorisation refusée": "Emergency refused by the network", "aucun consentement actif": "No active consent", "demande introuvable": "Request not found", "urgence non recevable": "Emergency not accepted", "dossier refusé": "Record refused", "durée ou nombre d'accès invalide": "Invalid duration or number of accesses", "page inconnue": "Unknown page",
  "connexion requise": "Please sign in", "titre obligatoire": "A title is required", "transaction non finalisée": "The transaction was not finalised in time"};
/* Étapes des scénarios : le serveur les écrit en français, on les traduit pour l'affichage anglais. */
const STEPS = [[/Dossier chiffré créé, aucun consentement donné à/, "Encrypted record created, no consent given to"], [/Lecture sans autorisation refusée/, "Reading without permission refused"], [/Pré-autorisation d'urgence obtenue/, "Emergency pre-authorisation obtained"], [/Dossier déchiffré/, "Record decrypted"],
  [/contenu lisible par l'urgentiste/, "readable by the emergency doctor"], [/Accès inscrit définitivement/, "Access permanently recorded"], [/Notification multi-parties/, "Parties notified"], [/Revue a posteriori par deux relecteurs/, "Checked afterwards by two reviewers"], [/JUSTIFIE/, "justified"],
  [/Le patient consent \(soins, 5 usages, 1 h\)/, "Patient agrees (care, 5 uses, 1 h)"], [/Accès autorisé et déchiffré/, "Access allowed and decrypted"], [/Finalité recherche refusée/, "Research purpose refused"], [/^Révocation/, "Consent withdrawn"], [/La clé n'est plus délivrée/, "The key is no longer given"], [/Nouvel accès refusé/, "New access refused"],
  [/Tentative (\d) refusée/, "Attempt $1 refused"], [/Praticien suspendu automatiquement/, "Doctor suspended automatically"], [/après (\d+) refus/, "after $1 refusals"], [/Le patient voit les tentatives dans son journal/, "The patient sees the attempts in the log"], [/(\d+) entrées/, "$1 entries"],
  [/signe deux blocs concurrents : preuve inscrite/, "signs two conflicting blocks: proof recorded"], [/après (\d+) blocs/, "after $1 block(s)"], [/Conformité dégradée et quarantaine/, "Lower rules score and quarantine"], [/exclu jusqu'au bloc/, "excluded until block"], [/Aucune divergence entre noeuds honnêtes/, "Honest nodes all agree"], [/même empreinte d'état/, "same state fingerprint"],
  [/part\(s\) de clé obtenue\(s\), (\d+) nécessaires/, "key part(s) obtained, $1 needed"], [/établissements/, "hospitals"], [/aucun consentement/, "no consent"], [/finalité non autorisée/, "purpose not allowed"], [/praticien suspendu/, "doctor suspended"], [/bloc (\d+)/, "block $1"], [/Aucun noeud malveillant dans ce réseau/, "No malicious node in this network"], [/relancer avec --malveillant/, "restart without --sans-malveillant"]];
const step = s => lang === "fr" ? s : STEPS.reduce((x, [a, b]) => x.replace(a, b), s).replace(" : ", ": ");
const err = m => ERR[m] || step(m);
async function api(path, body, act_as) {
  let r, d;
  const headers = {"Content-Type": "application/json"}, role = path.split("/")[0];
  if (demo) { const as = act_as || sel[role] || (role === "scenario" ? "REV1" : ""); if (as) headers["X-Act-As"] = as; }
  try {
    r = await fetch("/app/" + path, body === undefined ? {headers} : {method: "POST", headers, body: JSON.stringify(body)});
    d = await r.json();
  } catch (e) { throw new Error(T("The server does not answer. Is the program still running?", "Le serveur ne répond pas. Le programme tourne-t-il encore ?")); }
  if (r.status === 401 && user) { user = null; draw(); }
  if (!r.ok) throw new Error(err(d.error));
  return d;
}
let tt;
function toast(m, bad) { const t = $("#toast"); t.textContent = m; t.className = "on" + (bad ? " bad" : ""); clearTimeout(tt); tt = setTimeout(() => t.className = "", 4500); }
/* Désactive le bouton pendant l'action et affiche l'erreur éventuelle. */
const act = fn => async ev => {
  ev.preventDefault();
  const b = ev.submitter || ev.currentTarget; b.disabled = true;
  try { await fn(ev); } catch (e) { toast(e.message, true); } finally { b.disabled = false; }
};
const btn = (label, ic, fn, cls = "") => h("button.btn" + cls, {type: "button", onclick: act(fn)}, ic && icon(ic), label);
const val = f => Object.fromEntries(new FormData(f));
function modal(title, ...kids) { const d = $("#dlg"); d.replaceChildren(h("h2", {}, title), ...kids.flat().filter(Boolean)); if (!d.open) d.showModal(); return d; }
const close = () => $("#dlg").close();
const closeBtn = l => h("button.btn.o", {type: "button", onclick: close}, l || T("Close", "Fermer"));
const field = (label, input, hint) => h("label", {}, label, hint && h("small", {}, " " + hint), input);
const when = ms => new Date(ms).toLocaleString(lang === "fr" ? "fr-FR" : "en-GB", {day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"});
const site = s => s ? `${s.name}, ${s.city}` : "";
const type = t => ({clinical: T("Clinical record", "Dossier clinique"), imaging: T("Medical imaging", "Imagerie médicale"), genetic: T("Genetic data", "Données génétiques")})[t] || t;
const TIC = {clinical: "file-heart", imaging: "scan-heart", genetic: "dna"};
const purpose = p => p === "RESEARCH" ? T("research", "recherche") : T("care", "soins");
const review = r => ({A_REVOIR: h("span.tag.warn", {}, T("Review pending", "À vérifier")), JUSTIFIE: h("span.tag", {}, T("Justified", "Justifié")), ABUSIF: h("span.tag.bad", {}, T("Abuse", "Abusif")), NON_REVU: h("span.tag.bad", {}, T("Not reviewed", "Non vérifié"))})[r];
const card = (ic, title, side, ...kids) => h("section.card", {}, h("div.row.sp.wrap", {}, h("h2.row", {}, icon(ic), title), side), ...kids);
const item = (ic, cls, title, sub, ...side) => h("div.li", {}, h("span.ic" + cls, {}, icon(ic)), h("div.grow", {}, h("h3", {}, title), h("div.m.s", {}, sub)), ...side);
const empty = t => h("p.empty", {}, t);
const mins = t => { const m = Math.ceil((t - Date.now()) / 60000); return T(`Open for ${m} min`, `Ouvert encore ${m} min`); };

/* ------------------------------------------------------------ connexion */
function intro() {
  const li = (ic, t, d) => h("li", {}, h("span.ic", {}, icon(ic)), h("span", {}, h("strong", {}, t), h("span", {}, d)));
  return h("section.intro", {}, brand(), h("p", {}, "Hospitals share medical records safely, and the patient stays in control."),
    h("ul", {}, li("user-check", "Your consent", "The patient chooses who reads the record."), li("siren", "Fast in an emergency", "A certified doctor gets in at once, and the access is checked later."),
      li("lock", "Encrypted records", "No hospital can open a record alone."), li("blocks", "Everything is recorded", "Each access is written in a shared blockchain.")));
}
function login(mode = "in") {
  let role = "patient";
  const swap = m => $("#app").replaceChildren(login(m));
  const done = async u => { user = u; tab = ""; patient = null; if (u.role === "patient" || u.role === "doctor") sel[u.role] = u.id; draw(); };
  const email = () => field(T("Email", "E-mail"), h("input", {name: "email", type: "email", required: true, autocomplete: "username"}));
  const pw = n => field(T("Password", "Mot de passe"), h("input", {name: "password", type: "password", required: true, minlength: n && 8, autocomplete: n ? "new-password" : "current-password"}), n && T("8 characters or more", "8 caractères ou plus"));
  if (mode === "in") {
    return h("main.login", {}, intro(), h("div.panel", {}, h("h1", {}, T("Sign in", "Connexion")), h("p.m", {}, T("Enter your email and password.", "Entrez votre e-mail et votre mot de passe.")),
      h("form", {onsubmit: act(async e => done(await api("login", val(e.target))))}, email(), pw(false), h("button.btn", {}, icon("lock"), T("Sign in", "Se connecter"))),
      h("p", {style: "margin-top:10px"}, T("New here? ", "Pas encore de compte ? "), h("button.lnk", {type: "button", onclick: () => swap("up")}, T("Create an account", "Créer un compte")))));
  }
  const extra = h("div", {});
  const pick = (r, ic, l) => h("button.pick", {type: "button", "aria-pressed": String(r === role), onclick: e => { role = r; e.currentTarget.parentNode.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", b === e.currentTarget)); fill(); }}, icon(ic), l);
  function fill() {
    extra.replaceChildren(...(role === "patient" ? [field(T("Phone", "Téléphone"), h("input", {name: "phone", type: "tel", autocomplete: "tel"}), T("for the simulated SMS", "pour le SMS simulé"))]
      : [field(T("Hospital", "Établissement"), h("select", {name: "inst"}, sites.map(s => h("option", {value: s.id}, site(s))))), field(T("Speciality", "Spécialité"), h("input", {name: "speciality"})),
         h("p.m.s", {style: "margin-bottom:14px"}, T("Your hospital must approve your account before you can use it.", "Votre établissement doit valider votre compte avant que vous puissiez l'utiliser."))]));
  }
  fill();
  return h("main.login", {}, intro(), h("div.panel", {}, h("h1", {}, T("Create an account", "Créer un compte")),
    h("form", {onsubmit: act(async e => done(await api("signup", {...val(e.target), role})))}, h("div.roles", {}, pick("patient", "user", T("Patient", "Patient")), pick("doctor", "stethoscope", T("Doctor", "Médecin"))),
      field(T("Full name", "Nom complet"), h("input", {name: "name", required: true, minlength: 2, autocomplete: "name"})), email(), pw(true), extra, h("button.btn", {}, icon("user-plus"), T("Create account", "Créer le compte"))),
    h("p", {style: "margin-top:10px"}, h("button.lnk", {type: "button", onclick: () => swap("in")}, T("I already have an account", "J'ai déjà un compte")))));
}

/* ------------------------------------------------------------ patient */
function jline(j, forPatient) {
  const bg = j.kind === "BREAK_GLASS", who = forPatient ? j.doctor : j.patient_name;
  const what = !j.ok ? T("Refused", "Refusé") : bg ? T("Emergency access", "Accès d'urgence") : T("Access", "Accès");
  return item(!j.ok ? "x" : bg ? "siren" : "eye", !j.ok ? ".bad" : bg ? ".warn" : "", `${what} : ${who}`.replace(" :", T(":", " :")),
    [forPatient && j.site ? site(j.site) + " · " : "", type(j.type), " · ", when(j.ts), " · ", T("block ", "bloc "), j.height, h("br"),
     !j.ok ? T("Reason for refusal: ", "Motif du refus : ") + err(j.why) : j.reason ? T("Emergency reason: ", "Motif de l'urgence : ") + j.reason.text : T("Purpose: ", "Finalité : ") + purpose(j.purpose)], review(j.review));
}
const PAGES = {
  async "patient:records"() {
    const d = await api("patient/home");
    return [card("file-heart", T("My records", "Mes dossiers"), null, d.records.length ? d.records.map(r => item(TIC[r.type], "", type(r.type), T("Kept by ", "Conservé par ") + site(r.site),
        btn(T("Read", "Lire"), "eye", async () => showDoc((await api("patient/read", {record: r.id})).content), ".o"), btn(T("Allow a doctor", "Autoriser un médecin"), "user-check", () => grantForm(d, {record: r.id}))))
        : empty(T("No record yet. A doctor adds the first one using your code: ", "Aucun dossier. Un médecin ajoute le premier avec votre code : ") + user.id)),
      card("key-round", T("Doctors I allowed", "Médecins autorisés"), null, d.consents.length ? d.consents.map(c => item("stethoscope", c.expired ? ".warn" : "", c.doctor,
        [site(c.site), h("br"), type(c.record.split("/")[1].split("-")[0]), " · ", c.purposes.map(purpose).join(", "), " · ", c.expired ? T("expired", "expiré") : T(`until ${when(c.expiry)}, ${c.uses} accesses left`, `jusqu'au ${when(c.expiry)}, ${c.uses} accès restants`)],
        btn(T("Withdraw", "Retirer"), "x", async () => { await api("patient/revoke", {record: c.record, to: c.to}); toast(T("Consent withdrawn. The key is no longer given.", "Consentement retiré. La clé n'est plus délivrée.")); await refresh(true); }, ".od")))
        : empty(T("Nobody can read your records without your agreement, except in an emergency.", "Personne ne peut lire vos dossiers sans votre accord, sauf en urgence.")))];
  },
  async "patient:alerts"() {
    const d = await api("patient/home"), last = d.journal.find(j => j.ok && j.kind === "BREAK_GLASS") || d.journal[0];
    if (d.journal[0] && d.journal[0].ts > d.seen) await api("patient/seen", {});
    return [d.requests.length > 0 && card("bell", T("Doctors asking for access", "Demandes d'accès"), null, d.requests.map(r => item("user-check", ".warn", r.doctor_name,
        [site(r.site), h("br"), type(r.record.split("/")[1].split("-")[0]), " · ", purpose(r.purpose), r.note ? " · " + r.note : ""], btn(T("Decline", "Refuser"), null, async () => { await api("patient/decline", {record: r.record, to: r.doctor}); await refresh(true); }, ".o"),
        btn(T("Allow", "Autoriser"), "check", () => grantForm(d, {record: r.record, to: r.doctor, purpose: r.purpose}))))),
      h("div.two", {}, card("clipboard-list", T("Who opened my records", "Qui a ouvert mes dossiers"), null, d.journal.length ? d.journal.map(j => jline(j, true)) : empty(T("No access yet.", "Aucun accès pour le moment."))),
        h("div.phone", {}, h("div.row", {}, icon("smartphone"), h("strong", {}, T("SMS preview (simulation)", "Aperçu du SMS (simulation)"))), h("p.m.s", {}, d.phone || T("no phone number", "aucun numéro")),
          h("div.sms", {}, last ? T("MEDICALchain: ", "MEDICALchain : ") + (last.ok ? (last.kind === "BREAK_GLASS" ? T("your record was opened in an emergency", "votre dossier a été ouvert en urgence") : T("your record was opened", "votre dossier a été consulté")) : T("an access to your record was refused", "un accès à votre dossier a été refusé")) + T(" on ", " le ") + when(last.ts) + T(". Sign in for details.", ". Connectez-vous pour les détails.")
            : T("You will see here the message sent after each access.", "Le message envoyé après chaque accès s'affichera ici.")), h("p.m.s", {style: "margin-top:10px"}, T("No real SMS is sent. The message never contains medical details.", "Aucun vrai SMS n'est envoyé. Le message ne contient jamais de détail médical."))))];
  },
  async "doctor:patients"() {
    const out = h("div", {});
    const results = l => out.replaceChildren(...(l.length ? l.map(p => item("user", "", p.name, p.id, btn(T("Open file", "Voir ses dossiers"), "file-heart", async () => { patient = p.id; await refresh(true); }, ".o"))) : [empty(T("No patient found.", "Aucun patient trouvé."))]));
    const find = card("search", T("Find a patient", "Chercher un patient"), null, h("form.row.wrap", {onsubmit: act(async e => results(await api("doctor/search", val(e.target))))},
      h("div.grow", {style: "min-width:200px"}, h("input", {name: "q", required: true, minlength: 2, "aria-label": T("Name or patient code", "Nom ou code du patient"), placeholder: T("Name or patient code, for example Ahmed", "Nom ou code du patient, par exemple Ahmed"), style: "margin:0"})), h("button.btn", {}, icon("search"), T("Search", "Chercher"))), out);
    if (!patient) return [user.suspended && h("div.note.bad", {}, icon("triangle-alert"), T("Your account is suspended. The review committee can restore it.", "Votre compte est suspendu. Le comité de revue peut le rétablir.")), find];
    const p = await api("doctor/patient", {id: patient});
    return [user.suspended && h("div.note.bad", {}, icon("triangle-alert"), T("Your account is suspended. The review committee can restore it.", "Votre compte est suspendu. Le comité de revue peut le rétablir.")), find,
      card("user", p.name, btn(T("Add a record", "Ajouter un dossier"), "file-plus", () => recordForm(p)), p.records.length ? p.records.map(r => { const live = r.until > Date.now(); return item(TIC[r.type], "", type(r.type),
        [T("Kept by ", "Conservé par ") + site(r.site), h("br"), live ? h("span.tag", {}, icon2("clock"), mins(r.until)) : r.consent ? h("span.tag", {}, T("Patient agreed", "Patient d'accord")) : r.pending ? h("span.tag.warn", {}, T("Request sent", "Demande envoyée")) : h("span.tag.n", {}, T("No consent", "Pas de consentement"))],
        !live && !r.consent && !r.pending && btn(T("Ask the patient", "Demander au patient"), "send", () => requestForm(r), ".o"),
        btn(T("Open", "Ouvrir"), "eye", () => openForm(r)), user.emergency && !live && btn(T("Emergency", "Urgence"), "siren", () => emergencyForm(r), ".d")); }) : empty(T("This patient has no record yet.", "Ce patient n'a pas encore de dossier.")))];
  },
  async "doctor:history"() {
    const d = await api("doctor/home");
    return [card("clock", T("My accesses", "Mes accès"), null, d.journal.length ? d.journal.map(j => jline(j, false)) : empty(T("No access yet.", "Aucun accès pour le moment."))),
      card("send", T("My requests to patients", "Mes demandes aux patients"), null, d.requests.length ? d.requests.map(r => item("user", "", r.patient_name, type(r.record.split("/")[1].split("-")[0]) + " · " + purpose(r.purpose) + " · " + when(r.ts),
        r.status === "PENDING" ? h("span.tag.warn", {}, T("Waiting", "En attente")) : r.status === "ACCEPTED" ? h("span.tag", {}, T("Accepted", "Acceptée")) : h("span.tag.bad", {}, T("Declined", "Refusée")))) : empty(T("No request sent.", "Aucune demande envoyée.")))];
  },
  async "hospital:home"() {
    const d = await api("hospital/home"), pend = d.doctors.filter(x => x.status === "PENDING"), rest = d.doctors.filter(x => x.status === "ACTIVE"), v = d.reputation;
    return [stats([[rest.length, T("Doctors", "Médecins"), "stethoscope"], [d.records.length, T("Records kept", "Dossiers conservés"), "file-heart"], [pend.length, T("To approve", "À valider"), "user-check"], [v.poids.toFixed(2), T("Voting weight", "Poids de vote"), "scale"]]),
      pend.length > 0 && card("user-check", T("Doctors to approve", "Médecins à valider"), null, pend.map(x => item("user-plus", ".warn", x.name, [x.email, x.speciality && " · " + x.speciality],
        btn(T("Reject", "Refuser"), null, async () => { await api("hospital/approve", {id: x.id, accept: false}); await refresh(true); }, ".o"), btn(T("Approve", "Valider"), "check", async () => { await api("hospital/approve", {id: x.id, accept: true}); await refresh(true); }, ".o"),
        btn(T("Approve for emergencies", "Valider pour les urgences"), "siren", async () => { await api("hospital/approve", {id: x.id, accept: true, emergency: true}); await refresh(true); })))),
      h("div.two", {}, card("stethoscope", T("Our doctors", "Nos médecins"), null, rest.map(x => item("user", x.suspended ? ".bad" : "", x.name, x.id, x.emergency && h("span.tag.n", {}, T("Emergencies", "Urgences")), x.suspended ? h("span.tag.bad", {}, T("Suspended", "Suspendu")) : h("span.tag", {}, T("Active", "Actif")))), !rest.length && empty(T("No doctor yet.", "Aucun médecin."))),
        card("lock", T("Encrypted records", "Dossiers chiffrés"), null, d.records.map(r => item(TIC[r.type], "", type(r.type), [r.patient, h("br"), T("Fingerprint ", "Empreinte "), r.hash.slice(0, 16), "…"])), !d.records.length && empty(T("No record kept here.", "Aucun dossier conservé ici.")))),
      card("clipboard-list", T("Access log of the hospital", "Journal d'accès de l'hôpital"), null, table([T("Date", "Date"), T("Doctor", "Médecin"), T("Patient code", "Code patient"), T("Record", "Dossier"), T("Decision", "Décision"), T("Block", "Bloc")],
        d.journal.map(j => [when(j.ts), j.doctor, j.patient, type(j.type), !j.ok ? h("span.tag.bad", {}, err(j.why)) : j.kind === "BREAK_GLASS" ? h("span.tag.warn", {}, T("Emergency", "Urgence")) : h("span.tag", {}, T("Allowed", "Autorisé")), j.height])))];
  },
  async "committee:home"() {
    const d = await api("committee/home");
    return [card("siren", T("Emergency accesses to check", "Accès d'urgence à vérifier"), null, h("p.m", {}, T("Two members must agree. If both say abuse, the doctor is suspended and the hospital loses reputation. After 72 hours without review, the access counts as an incident.", "Deux membres doivent être d'accord. Si les deux concluent à un abus, le médecin est suspendu et l'hôpital perd en réputation. Sans revue sous 72 h, l'accès compte comme un incident.")),
        d.cases.length ? d.cases.map(c => item("siren", ".warn", c.doctor, [site(c.site), " · ", when(c.ts), h("br"), T("Patient ", "Patient "), c.patient, " · ", type(c.type), h("br"), T("Reason: ", "Motif : "), c.reason ? c.reason.text : "–"],
          c.review !== "A_REVOIR" ? review(c.review) : c.voted ? h("span.tag.warn", {}, T("Waiting for the other member", "En attente de l'autre membre"))
            : [btn(T("Abuse", "Abusif"), "x", async () => { await api("committee/review", {tx: c.tx, justified: false}); await refresh(true); }, ".od"), btn(T("Justified", "Justifié"), "check", async () => { await api("committee/review", {tx: c.tx, justified: true}); await refresh(true); })])) : empty(T("No emergency access yet.", "Aucun accès d'urgence."))),
      d.suspended.length > 0 && card("triangle-alert", T("Suspended doctors", "Médecins suspendus"), null, d.suspended.map(x => item("user", ".bad", x.name, site(x.site), btn(T("Restore", "Rétablir"), "check", async () => { await api("committee/reinstate", {id: x.id}); await refresh(true); }, ".o"))))];
  },
  async overview() {
    const d = await api("overview"), t = d.totaux;
    const sc = (n, ic, l) => btn(l, ic, async () => { lastSteps = {l, s: await api("scenario", {name: n})}; await refresh(true); }, ".o");
    return [d.alerte && h("div.note.bad", {}, icon("triangle-alert"), T("Network alert: too many refused accesses. Checks are stricter for now.", "Réseau en alerte : trop d'accès refusés. Les contrôles sont renforcés.")),
      stats([[t.patients, T("Patients", "Patients"), "user"], [t.medecins, T("Doctors", "Médecins"), "stethoscope"], [t.dossiers, T("Records", "Dossiers"), "file-heart"], [t.autorises, T("Accesses allowed", "Accès autorisés"), "check"], [t.urgences, T("Emergencies", "Urgences"), "siren"], [t.refuses, T("Refused", "Refusés"), "x"]]),
      card("blocks", T("Latest blocks", "Derniers blocs"), h("span.m.s", {}, T("Height ", "Hauteur ") + d.hauteur), h("div.chain", {}, d.blocs.slice(0, 10).reverse().map(b => h("div.blk." + b.mode, {}, h("strong", {}, "#" + b.h), h("div", {}, mode(b.mode)), h("div.m", {}, `${b.tx} tx, ${b.votes} votes`), h("div.m", {}, T("Leader ", "Leader ") + b.leader))))),
      card("network", T("Hospitals and reputation", "Établissements et réputation"), null, table([T("Hospital", "Établissement"), T("Voting weight", "Poids de vote"), T("Presence", "Participation"), T("Rules", "Conformité"), T("Integrity", "Intégrité"), T("Status", "État")],
        d.validateurs.map(v => [`${v.id}  ${v.site.name}, ${v.site.city}`, h("span", {}, h("span.bar", {}, h("i", {style: `width:${v.poids * 100}%`})), v.poids.toFixed(2)), v.P.toFixed(2), v.C.toFixed(2), v.I.toFixed(2),
          v.quarantaine ? h("span.tag.bad", {}, T(`Quarantine, ${v.quarantaine} blocks`, `Quarantaine, ${v.quarantaine} blocs`)) : h("span.tag", {}, T("Active", "Actif"))]))),
      card("activity", T("Automatic scenarios", "Scénarios automatiques"), null, h("div.row.wrap", {}, sc("urgence", "siren", T("Emergency", "Urgence vitale")), sc("revocation", "x", T("Consent withdrawn", "Révocation")), sc("intrusion", "shield-check", T("Unauthorised access", "Accès non autorisé")), sc("malveillant", "triangle-alert", T("Malicious hospital", "Établissement malveillant"))),
        lastSteps && h("ul.steps", {}, h("li", {}, h("strong", {}, lastSteps.l)), lastSteps.s.map(s => h("li" + (s.ok ? "" : ".bad"), {}, icon(s.ok ? "check" : "x"), h("span", {}, step(s.etape) + T(": ", " : ") + step(s.detail))))))];
  }
};
const mode = m => ({URGENT: T("Urgent", "Urgence"), ROUTINE: T("Routine", "Routine"), SENSITIVE: T("Sensitive", "Sensible"), STRICT: T("Strict", "Strict")})[m];
function icon2(n) { const i = icon(n); i.style.cssText = "width:14px;height:14px;vertical-align:-2px;margin-right:5px"; return i; }
const stats = l => h("section.stats", {}, l.map(([n, t, ic]) => h("div", {}, h("div.row.m.s", {}, icon(ic), t), h("strong", {}, String(n)))));
const table = (head, rows) => rows.length ? h("div.tw", {}, h("table", {}, h("thead", {}, h("tr", {}, head.map(x => h("th", {}, x)))), h("tbody", {}, rows.map(r => h("tr", {}, r.map(c => h("td", {}, c instanceof Node ? c : String(c)))))))) : empty(T("Nothing yet.", "Rien pour le moment."));

/* ------------------------------------------------------------ fenêtres */
function showDoc(c, info) {
  const row = (k, l) => c[k] ? [h("dt", {}, l), h("dd", {}, c[k])] : null;
  modal(c.title || T("Medical record", "Dossier médical"), info && h("div.note.ok", {style: "margin:12px 0"}, icon("shield-check"), h("div.s", {}, info)),
    h("dl", {style: "margin:16px 0 20px"}, row("blood", T("Blood group", "Groupe sanguin")), row("allergies", T("Allergies", "Allergies")), row("treatments", T("Treatments", "Traitements")), row("notes", T("Notes", "Notes")), row("author", T("Written by", "Rédigé par")), row("date", T("Date", "Date"))), closeBtn());
}
function grantForm(d, pre) {
  if (!d.doctors.length) return toast(T("No doctor is registered yet.", "Aucun médecin inscrit."), true);
  const opt = (v, l, s) => h("option", {value: v, selected: s === v}, l);
  modal(T("Allow a doctor", "Autoriser un médecin"), h("p.m", {}, T("You can withdraw this at any time.", "Vous pouvez retirer cet accord à tout moment.")),
    h("form", {onsubmit: act(async e => { const v = val(e.target), p = ["CARE", "RESEARCH"].filter(x => v[x]); if (!p.length) throw new Error(T("Choose at least one purpose", "Choisissez au moins une finalité"));
      const r = await api("patient/grant", {record: v.record, to: v.to, purposes: p, minutes: v.minutes, uses: v.uses}); close(); toast(T(`Agreement written in block ${r.height}.`, `Accord inscrit dans le bloc ${r.height}.`)); await refresh(true); })},
      field(T("Record", "Dossier"), h("select", {name: "record"}, d.records.map(r => opt(r.id, type(r.type) + " (" + r.site.name + ")", pre.record)))), field(T("Doctor", "Médecin"), h("select", {name: "to"}, d.doctors.map(x => opt(x.id, x.name + ", " + site(x.site), pre.to)))),
      h("label.ck", {}, h("input", {type: "checkbox", name: "CARE", checked: pre.purpose !== "RESEARCH"}), T("For my care", "Pour mes soins")), h("label.ck", {}, h("input", {type: "checkbox", name: "RESEARCH", checked: pre.purpose === "RESEARCH"}), T("For research", "Pour la recherche")),
      h("div.two", {style: "gap:14px"}, field(T("For how long", "Durée"), h("select", {name: "minutes"}, opt(60, T("1 hour", "1 heure")), opt(1440, T("1 day", "1 jour")), opt(43200, T("30 days", "30 jours")))), field(T("Number of accesses", "Nombre d'accès"), h("input", {name: "uses", type: "number", min: 1, max: 1000, value: 5, required: true}))),
      h("div.row", {}, h("button.btn", {}, icon("check"), T("Allow", "Autoriser")), closeBtn(T("Cancel", "Annuler")))));
}
const purposeSel = () => h("select", {name: "purpose"}, h("option", {value: "CARE"}, T("Care", "Soins")), h("option", {value: "RESEARCH"}, T("Research", "Recherche")));
function openForm(r) {
  modal(T("Open the record", "Ouvrir le dossier"), h("p.m", {}, T("Every attempt is logged, even a refused one. After 5 refusals the account is suspended.", "Chaque tentative est enregistrée, même refusée. Après 5 refus, le compte est suspendu.")),
    h("form", {onsubmit: act(async e => { try { const x = await api("doctor/open", {record: r.id, ...val(e.target)}); showDoc(x.content, x.height ? T(`Allowed in ${x.ms} ms, written in block ${x.height}. `, `Autorisé en ${x.ms} ms, inscrit dans le bloc ${x.height}. `) + mins(x.until) : mins(x.until)); } catch (er) { close(); throw er; } finally { await me(); await refresh(true); } })},
      field(T("Purpose", "Finalité"), purposeSel()), h("div.row", {}, h("button.btn", {}, icon("eye"), T("Open", "Ouvrir")), closeBtn(T("Cancel", "Annuler")))));
}
function requestForm(r) {
  modal(T("Ask the patient", "Demander au patient"), h("form", {onsubmit: act(async e => { await api("doctor/request", {record: r.id, ...val(e.target)}); close(); toast(T(demo ? "Request sent. A green dot appears next to Patient." : "Request sent. The patient sees it in Alerts.", "Demande envoyée. Le patient la voit dans Alertes.")); await refresh(true); })},
    field(T("Purpose", "Finalité"), purposeSel()), field(T("Message to the patient", "Message au patient"), h("textarea", {name: "note", maxlength: 200})), h("div.row", {}, h("button.btn", {}, icon("send"), T("Send", "Envoyer")), closeBtn(T("Cancel", "Annuler")))));
}
function emergencyForm(r) {
  modal(T("Emergency access", "Accès d'urgence"), h("div.note.bad", {style: "margin-top:12px"}, icon("triangle-alert"), h("div.s", {}, T("The patient's agreement is not needed, but the patient, both hospitals and the regulator are notified, and two reviewers check this access.", "L'accord du patient n'est pas requis, mais le patient, les deux hôpitaux et le régulateur sont avertis, et deux relecteurs vérifient cet accès."))),
    h("form", {onsubmit: act(async e => { const x = await api("doctor/emergency", {record: r.id, ...val(e.target)}); showDoc(x.content, T(`Opened after ${x.preauth_ms} ms with ${x.votes} hospital signatures. Written in block ${x.height}. `, `Ouvert après ${x.preauth_ms} ms avec ${x.votes} signatures d'établissements. Inscrit dans le bloc ${x.height}. `) + mins(x.until)); await refresh(true); })},
      field(T("Why is it an emergency?", "Pourquoi est-ce une urgence ?"), h("textarea", {name: "reason", required: true, minlength: 5, maxlength: 300, placeholder: T("Cardiac arrest, unconscious patient", "Arrêt cardiaque, patient inconscient")})), h("div.row", {}, h("button.btn.d", {}, icon("siren"), T("Open now", "Ouvrir maintenant")), closeBtn(T("Cancel", "Annuler")))));
}
function recordForm(p) {
  const inp = (n, l, req) => field(l, h("input", {name: n, required: req}));
  modal(T("Add a record for ", "Ajouter un dossier pour ") + p.name, h("form", {onsubmit: act(async e => { const x = await api("doctor/record", {patient: p.id, ...val(e.target)}); close(); toast(T(`Record encrypted. Only its fingerprint is in block ${x.height}.`, `Dossier chiffré. Seule son empreinte est dans le bloc ${x.height}.`)); await refresh(true); })},
    field(T("Type", "Type"), h("select", {name: "type"}, ["clinical", "imaging", "genetic"].map(t => h("option", {value: t}, type(t))))), inp("title", T("Title", "Titre"), true), h("div.two", {style: "gap:0 14px"}, inp("blood", T("Blood group", "Groupe sanguin")), inp("allergies", T("Allergies", "Allergies"))),
    inp("treatments", T("Treatments", "Traitements")), field(T("Notes", "Notes"), h("textarea", {name: "notes"})), h("div.row", {}, h("button.btn", {}, icon("lock"), T("Encrypt and save", "Chiffrer et enregistrer")), closeBtn(T("Cancel", "Annuler")))));
}

/* ------------------------------------------------------------ structure */
const NAV = () => ({patient: [["patient:records", "file-heart", T("My records", "Mes dossiers")], ["patient:alerts", "bell", T("Alerts", "Alertes")]],
  doctor: [["doctor:patients", "users", T("Patients", "Patients")], ["doctor:history", "clock", T("My history", "Mon historique")]],
  hospital: [["hospital:home", "hospital", T("Hospital", "Hôpital")], ["overview", "layout-dashboard", T("Dashboard", "Tableau de bord")]],
  committee: [["committee:home", "scale", T("Reviews", "Vérifications")], ["overview", "layout-dashboard", T("Dashboard", "Tableau de bord")]]})[user.role];
async function me() { const d = await api("me"); user = d.user; sites = d.sites; demo = d.demo; }
async function refresh(force) {
  if (!user || !tab) return;
  const at = tab, nodes = (await PAGES[at]()).filter(Boolean);
  if (at !== tab || !$("#body")) return;
  const s = nodes.map(n => n.outerHTML).join("");
  if (!force && s === stamp) return;            // rien de neuf : on ne redessine pas
  stamp = s; $("#body").replaceChildren(...nodes);
  const c = $("#chain"); if (c) c.scrollLeft = c.scrollWidth;
}
async function badge() {
  if (!user || user.role !== "patient") return;
  const d = await api("patient/home"), n = d.requests.length + (tab === "patient:alerts" ? 0 : d.journal.filter(j => j.ts > d.seen).length), b = $("#bell");
  if (b) { b.textContent = n; b.hidden = !n; }
}
function ecg() {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("class", "ecg"); s.setAttribute("viewBox", "0 0 600 100"); s.setAttribute("preserveAspectRatio", "none"); s.setAttribute("aria-hidden", "true");
  s.innerHTML = '<path vector-effect="non-scaling-stroke" d="M0 55H120L135 45L150 55H190L205 12L225 90L240 55H340L355 45L370 55H410L425 12L445 90L460 55H600"/>'; return s;
}
function draw() {
  document.documentElement.lang = lang; clearInterval(timer); if ($("#dlg").open) close();
  if (!user) return $("#app").replaceChildren(login());
  if (demo) return drawOne();
  if (user.status !== "ACTIVE") return $("#app").replaceChildren(h("main.login", {}, h("div.panel", {}, brand(), h("h1", {}, user.status === "PENDING" ? T("Waiting for approval", "En attente de validation") : T("Account rejected", "Compte refusé")),
    h("p.m", {style: "margin-bottom:20px"}, user.status === "PENDING" ? T("Your account must be approved by ", "Votre compte doit être validé par ") + site(user.site) + "." : T("Your hospital did not approve this account.", "Votre établissement n'a pas validé ce compte.")),
    user.status === "PENDING" && h("div", {style: "margin-bottom:10px"}, btn(T("Check again", "Vérifier à nouveau"), "clock", async () => { await me(); draw(); })), btn(T("Sign out", "Se déconnecter"), "log-out", logout, ".o"))));
  const nav = NAV(); if (!nav.some(n => n[0] === tab)) tab = nav[0][0];
  const cur = nav.find(n => n[0] === tab);
  $("#app").replaceChildren(h("div.shell", {}, h("nav.side", {"aria-label": "Menu"}, brand(),
      nav.map(([id, ic, l]) => h("button.nav", {type: "button", "aria-current": id === tab && "page", onclick: () => { tab = id; draw(); }}, icon(ic), l, id === "patient:alerts" && h("b", {id: "bell", hidden: true}))),
      h("div.push", {style: "flex:1"}), h("button.nav", {type: "button", onclick: act(logout)}, icon("log-out"), T("Sign out", "Se déconnecter"))),
    h("main.main", {}, h("header.head", {}, ecg(), h("div", {}, h("h1", {}, cur[2]), h("p.m", {}, user.name + (user.site && user.site.name !== user.name ? ", " + site(user.site) : user.site ? ", " + user.site.city : "") + (user.role === "patient" ? T(". Code: ", ". Code : ") + user.id : "")))),
      h("div.body", {id: "body"}, h("p.m", {}, T("Loading…", "Chargement…"))))));
  stamp = "";
  const go = async () => { try { await refresh(); await badge(); } catch (e) { if (user) toast(e.message, true); } };
  go(); timer = setInterval(() => { const a = document.activeElement; if (!document.hidden && !$("#dlg").open && !(a && a.closest("#body form"))) go(); }, 3000);
}

/* ------------------------------------------------------------ page unique : tous les rôles ensemble */
const MODE_TEXT = {URGENT: "Goes first. More than 2/3 of the voting weight.", ROUTINE: "Simple check. More than 2/3 of the voting weight.", SENSITIVE: "Medical data. More than 2/3 of the weight and half of the hospitals.", STRICT: "Strongest check. At least 3/4 of the weight and 3 kinds of hospitals."};
const pickOne = (label, list, value, on, add) => h("div.row.pickone", {}, h("label.grow", {}, label, h("select", {onchange: e => { on(e.target.value); e.target.blur(); refresh(true).catch(x => toast(x.message, true)); }}, list.map(x => h("option", {value: x.id, selected: x.id === value}, x.name + (x.site ? ", " + x.site.city : "") + (x.status === "PENDING" ? " (waiting)" : ""))))), add);
const row = (ic, cls, title, text, ...b) => h("div.mini", {}, h("span.ic" + cls, {}, icon(ic)), h("div.grow", {}, h("strong", {}, title), h("div.m.s", {}, text)), b.flat().filter(Boolean).length > 0 && h("div.acts", {}, b));

function newPerson(role) {
  modal(role === "patient" ? "New patient" : "New doctor", h("p.m", {}, role === "patient" ? "The file starts empty. A doctor adds the first record." : "The doctor is approved by the hospital and registered on the blockchain."),
    h("form", {onsubmit: act(async e => { const x = await api("demo/new", {...val(e.target), role, emergency: Boolean(e.target.emergency && e.target.emergency.checked)}); sel[role] = x.id; close(); toast(role === "patient" ? "Patient added. Next step: Doctor page, Add a record." : "Doctor added."); await refresh(true); })},
      field("Full name", h("input", {name: "name", required: true, minlength: 2})),
      role === "patient" ? field("Phone", h("input", {name: "phone", type: "tel"}), "for the simulated SMS") : [field("Hospital", h("select", {name: "inst"}, sites.map(s => h("option", {value: s.id}, site(s))))), h("label.ck", {}, h("input", {type: "checkbox", name: "emergency", checked: true}), "Certified for emergencies")],
      h("div.row", {}, h("button.btn", {}, icon("user-plus"), "Add"), closeBtn("Cancel"))));
}

const count = {home: 0, patient: 0, doctor: 0, leader: 0}, known = {};
/* Compare ce que montre un espace à ce qui y a déjà été vu : la différence est le nombre dans la pastille verte. */
function track(page, id, items) {
  const k = page + id;
  if (!known[k] || tab === "one:" + page) known[k] = new Set(items);
  count[page] = items.filter(x => !known[k].has(x)).length;
}
async function load() {
  const d = await api("demo/home"), o = d.overview;
  if (!d.patients.some(p => p.id === sel.patient)) sel.patient = d.patients[0].id;
  if (!d.doctors.some(p => p.id === sel.doctor)) sel.doctor = d.doctors[0].id;
  d.pat = d.patients.find(p => p.id === sel.patient); d.doc = d.doctors.find(x => x.id === sel.doctor); d.ok = d.doc.status === "ACTIVE";
  [d.ph, d.pf, d.dh] = await Promise.all([api("patient/home"), d.ok ? api("doctor/patient", {id: d.pat.id}) : {records: []}, d.ok ? api("doctor/home") : {requests: [], journal: []}]);
  track("patient", sel.patient, [...d.ph.requests.map(r => "q" + r.id), ...d.ph.journal.map(j => j.tx), ...d.ph.records.map(r => r.id)]);
  track("doctor", sel.doctor + sel.patient, [...d.dh.requests.filter(r => r.status === "DECLINED").map(r => r.id), ...d.pf.records.map(r => r.id + (r.consent ? r.consent.expiry : "-"))]);
  track("leader", "", [...o.blocs.map(b => "b" + b.h), ...d.cases.map(c => c.tx)]);
  document.querySelectorAll("[data-dot]").forEach(e => dot(e, count[e.dataset.dot]));
  return d;
}
function dot(e, n) { e.hidden = !n; e.textContent = n > 9 ? "9+" : n; e.setAttribute("aria-label", n + " new"); return e; }
const goTo = id => () => { tab = "one:" + id; draw(); };
const patientPick = d => pickOne("Patient", d.patients, sel.patient, v => sel.patient = v, btn("New", "user-plus", () => newPerson("patient"), ".o"));
const chainCard = o => card("blocks", "Latest blocks", h("span.m.s", {}, `${o.hauteur} blocks in the chain`), o.blocs.length ? h("div.chain", {id: "chain"}, o.blocs.slice().reverse().map(x => h("div.blk." + x.mode, {}, h("strong", {}, "Block " + x.h), h("div", {}, mode(x.mode)), h("div.m", {}, "Leader " + x.leader), h("div.m", {}, `${x.tx} transaction${x.tx === 1 ? "" : "s"}`), h("div.m", {}, `${x.votes} votes`), x.preuves > 0 && h("span.tag.bad", {}, `${x.preuves} fraud proof${x.preuves > 1 ? "s" : ""}`)))) : empty("No block yet."));

PAGES["one:home"] = async () => {
  const d = await load(), o = d.overview, t = o.totaux, b = o.blocs[0];
  const tile = (ic, l, n, cls = "") => h("div.tile" + cls, {}, h("span.ic", {}, icon(ic)), h("strong", {}, String(n)), h("span", {}, l));
  const door = (id, ic, title, text) => h("button.door", {type: "button", onclick: goTo(id)}, h("span.ic", {}, icon(ic)), h("span.grow", {}, h("strong", {}, title), h("span.m.s", {}, text)), dot(h("b.dot", {}), count[id]));
  const sc = (n, ic, l) => btn(l, ic, async () => { lastSteps = {l, s: await api("scenario", {name: n})}; await refresh(true); }, ".o");
  return [o.alerte && h("div.note.bad", {}, icon("triangle-alert"), "Alert: many refused accesses. Checks are stricter for now."),
    h("section.tiles", {}, tile("user", "Patients", t.patients), tile("stethoscope", "Doctors", t.medecins), tile("file-heart", "Records", t.dossiers), tile("check", "Allowed", t.autorises), tile("siren", "Emergencies", t.urgences, ".warn"), tile("x", "Refused", t.refuses, ".bad"), tile("blocks", "Blocks", o.hauteur)),
    h("section.doors", {}, door("doctor", "stethoscope", "Doctor", "Open a record, ask the patient, or declare an emergency"), door("patient", "user", "Patient", "Allow or refuse a doctor, and see who opened the records"), door("leader", "hospital", "Leader", b ? `${b.leader} proposed block ${b.h}` : "No block yet")),
    chainCard(o),
    card("activity", "Scenarios", null, h("p.m.s", {style: "margin-bottom:12px"}, "One click runs a complete story on the blockchain, with test patients."), h("div.row.wrap", {}, sc("urgence", "siren", "Life-threatening emergency"), sc("revocation", "x", "Consent withdrawn"), sc("intrusion", "shield-check", "Unauthorised access"), sc("malveillant", "triangle-alert", "Malicious hospital")),
      lastSteps && h("ul.steps", {}, h("li", {}, h("strong", {}, lastSteps.l)), lastSteps.s.map(s => h("li" + (s.ok ? "" : ".bad"), {}, icon(s.ok ? "check" : "x"), h("span", {}, step(s.etape) + ": " + step(s.detail)))))),
    card("clipboard-list", "Access log", null, table(["Date", "Doctor", "Patient", "Record", "Decision", "Reason", "Block"], d.journal.map(j => [when(j.ts), j.doctor, j.patient_name, type(j.type), !j.ok ? h("span.tag.bad", {}, "Refused") : j.kind === "BREAK_GLASS" ? h("span.tag.warn", {}, "Emergency") : h("span.tag", {}, "Allowed"), !j.ok ? err(j.why) : j.reason ? j.reason.text : j.purpose ? "For " + purpose(j.purpose) : "Emergency", j.height])))];
};

PAGES["one:patient"] = async () => {
  const d = await load(), ph = d.ph, last = ph.journal[0];
  return [h("section.card.box", {}, patientPick(d)),
    h("div.two", {}, h("div.col", {},
      card("file-heart", "My records", null, ph.records.length ? ph.records.map(r => row(TIC[r.type], "", type(r.type), "Kept by " + site(r.site), btn("Read", "eye", async () => showDoc((await api("patient/read", {record: r.id})).content), ".o"), btn("Allow a doctor", "user-check", () => grantForm(ph, {record: r.id, to: sel.doctor}), ".o")))
        : empty("Empty: a patient does not write medical records. A doctor adds the first one, in the Doctor page.")),
      card("key-round", "Doctors I allowed", null, ph.consents.length ? ph.consents.map(c => row("stethoscope", c.expired ? ".warn" : "", c.doctor, `${type(c.record.split("/")[1].split("-")[0])}, ${c.purposes.map(purpose).join(" and ")}, ` + (c.expired ? "expired" : `until ${when(c.expiry)}, ${c.uses} accesses left`), btn("Withdraw", "x", async () => { await api("patient/revoke", {record: c.record, to: c.to}); toast("Consent withdrawn. The key is no longer given."); await refresh(true); }, ".od"))) : empty("Nobody for now."))),
    h("div.col", {},
      card("bell", "Requests from doctors", null, ph.requests.length ? ph.requests.map(r => h("div.note.ok.ask", {}, icon("user-check"), h("div.grow", {}, h("strong", {}, r.doctor_name + " asks for access"), h("div.s", {}, `${type(r.record.split("/")[1].split("-")[0])}, for ${purpose(r.purpose)}. ${r.note}`),
        h("div.acts", {}, btn("Allow", "check", () => grantForm(ph, {record: r.record, to: r.doctor, purpose: r.purpose})), btn("Decline", null, async () => { await api("patient/decline", {record: r.record, to: r.doctor}); await refresh(true); }, ".o"))))) : empty("No request for now.")),
      card("smartphone", "Notifications", null, last ? [h("div.sms", {}, h("strong.s", {}, `SMS to ${d.pat.phone || "the patient"} (simulated)`), h("div", {}, `MEDICALchain: ${last.ok ? (last.kind === "BREAK_GLASS" ? "your record was opened in an emergency" : "your record was opened") : "an access to your record was refused"} on ${when(last.ts)}.`)),
        ph.journal.slice(0, 6).map(j => row(!j.ok ? "x" : j.kind === "BREAK_GLASS" ? "siren" : "eye", !j.ok ? ".bad" : j.kind === "BREAK_GLASS" ? ".warn" : "", (!j.ok ? "Refused: " : j.kind === "BREAK_GLASS" ? "Emergency: " : "Opened: ") + j.doctor, [!j.ok ? err(j.why) : j.reason ? "Reason: " + j.reason.text : "For " + purpose(j.purpose), ` · ${when(j.ts)} · block ${j.height}`]))] : empty("No access yet."))))];
};

PAGES["one:doctor"] = async () => {
  const d = await load(), doc = d.doc, pat = d.pat;
  return [h("section.card.box", {}, h("div.two", {}, pickOne("Doctor", d.doctors, sel.doctor, v => sel.doctor = v, btn("New", "user-plus", () => newPerson("doctor"), ".o")), patientPick(d)),
      h("p.s", {}, h("span.tag.n", {}, doc.site.name), " ", h("span.tag" + (doc.emergency ? "" : ".n"), {}, doc.emergency ? "Certified for emergencies" : "Not certified for emergencies"))),
    !d.ok && h("div.note", {}, icon("user-check"), h("div.grow", {}, h("strong", {}, "Waiting for the hospital"), h("div.acts", {}, btn("Approve", "check", async () => { await api("demo/approve", {id: doc.id}); await refresh(true); }, ".o"), btn("Approve for emergencies", "siren", async () => { await api("demo/approve", {id: doc.id, emergency: true}); await refresh(true); })))),
    doc.suspended && h("div.note.bad", {}, icon("triangle-alert"), h("div.grow", {}, h("strong", {}, "This doctor is suspended"), h("div.acts", {}, btn("Restore", "check", async () => { await api("committee/reinstate", {id: doc.id}, "REV1"); await refresh(true); }, ".o")))),
    d.ok && card("file-heart", "Records of " + pat.name, btn("Add a record", "file-plus", () => recordForm({id: pat.id, name: pat.name})), d.pf.records.length ? d.pf.records.map(r => { const live = r.until > Date.now(); return row(TIC[r.type], "", type(r.type), [live ? h("span.tag", {}, mins(r.until)) : r.consent ? h("span.tag", {}, "The patient agreed") : r.pending ? h("span.tag.warn", {}, "Request sent, waiting for the patient") : h("span.tag.n", {}, "No consent from the patient")],
      btn("Open", "eye", () => openForm(r)), !live && !r.consent && !r.pending && btn("Ask the patient", "send", () => requestForm(r), ".o"), doc.emergency && !live && btn("Emergency", "siren", () => emergencyForm(r), ".d")); }) : empty("This patient has no record yet. Click Add a record.")),
    d.ok && h("div.two", {}, card("send", "My requests", null, d.dh.requests.length ? d.dh.requests.map(r => row("user", "", r.patient_name, type(r.record.split("/")[1].split("-")[0]) + ", " + when(r.ts), h("span.tag" + ({PENDING: ".warn", DECLINED: ".bad"}[r.status] || ""), {}, {PENDING: "Waiting", ACCEPTED: "Accepted", DECLINED: "Declined"}[r.status]))) : empty("No request sent.")),
      card("clock", "My accesses", null, d.dh.journal.length ? d.dh.journal.slice(0, 6).map(j => row(!j.ok ? "x" : j.kind === "BREAK_GLASS" ? "siren" : "eye", !j.ok ? ".bad" : j.kind === "BREAK_GLASS" ? ".warn" : "", j.patient_name, `${!j.ok ? err(j.why) : j.kind === "BREAK_GLASS" ? "Emergency" : "Allowed"} · ${type(j.type)} · block ${j.height}`)) : empty("No access yet.")))];
};

PAGES["one:leader"] = async () => {
  const d = await load(), o = d.overview, b = o.blocs[0], names = Object.fromEntries(o.validateurs.map(v => [v.id, v.site]));
  const vote = (c, who, yes) => btn(yes ? "Justified" : "Abuse", yes ? "check" : "x", async () => { await api("committee/review", {tx: c.tx, justified: yes}, who); toast("Vote recorded."); await refresh(true); }, yes ? ".o" : ".od");
  return [d.cases.length > 0 && card("scale", "Emergency accesses to check", null, h("p.m.s", {}, "Work of the review committee. Two reviewers must agree. If both say abuse, the doctor is suspended."), d.cases.map(c => row("siren", ".warn", `${c.doctor}, for ${c.patient_name}`, "Reason: " + (c.reason ? c.reason.text : "–") + `. Votes: ${c.votes} of 2.`, vote(c, c.votes ? "REV2" : "REV1", true), vote(c, c.votes ? "REV2" : "REV1", false)))),
    b ? h("div.two", {}, card("hospital", "Leader of the last block", null, h("div.lead", {}, h("span.ic", {}, icon("hospital")), h("div", {}, h("strong", {}, `${b.leader}, ${names[b.leader].name}`), h("div.m.s", {}, `${names[b.leader].city}, block ${b.h}`))),
        h("div.modebox." + b.mode, {}, h("strong", {}, "Mode: " + mode(b.mode)), h("div.s", {}, MODE_TEXT[b.mode])), h("p.m.s", {style: "margin-top:14px"}, "The network picks the leader automatically for each block. A better reputation gives more chances."), b.vue > 0 && h("p.m.s", {}, `${b.vue} leader(s) failed before this one.`)),
      card("check", `Votes recorded: ${b.votes} of ${o.validateurs.length}`, null, h("div.votes", {}, o.validateurs.map(v => { const y = b.signataires.includes(v.id); return h("div" + (y ? ".y" : ""), {}, icon(y ? "check" : v.quarantaine ? "lock" : "clock"), h("span", {}, v.id + " " + v.site.name), h("span.m.s", {}, y ? "voted yes" : v.quarantaine ? "in quarantine" : "vote not needed")); })))) : empty("No block yet."),
    chainCard(o),
    card("network", "Hospital reputation", null, table(["Hospital", "Voting weight", "P: presence", "C: follows the rules", "I: integrity", "Status"], o.validateurs.map(v => [`${v.id}  ${v.site.name}, ${v.site.city}`, h("span", {}, h("span.bar", {}, h("i", {style: `width:${v.poids * 100}%`})), v.poids.toFixed(2)), v.P.toFixed(2), v.C.toFixed(2), v.I.toFixed(2), v.quarantaine ? h("span.tag.bad", {}, `Quarantine, ${v.quarantaine} blocks left`) : h("span.tag", {}, "Active")])))];
};

const MENU = [["home", "layout-dashboard", "Dashboard", "Everything that happens on the network."], ["doctor", "stethoscope", "Doctor", "The doctor asks for access, or declares an emergency."], ["patient", "user", "Patient", "The patient decides who can read the records."], ["leader", "hospital", "Leader", "Each new block arrives here, with the hospital that proposed it."]];
function drawOne() {
  if (!tab.startsWith("one:")) tab = "one:home";
  stamp = "";
  const cur = MENU.find(m => "one:" + m[0] === tab);
  $("#app").replaceChildren(h("div.shell", {}, h("nav.side.one", {"aria-label": "Menu"}, brand(), MENU.map(([id, ic, l]) => h("button.nav", {type: "button", "aria-current": "one:" + id === tab && "page", onclick: goTo(id)}, icon(ic), l, id !== "home" && dot(h("b.dot", {"data-dot": id}), "one:" + id === tab ? 0 : count[id]))),
      h("div.push", {style: "flex:1"}), h("div.m.s.push", {style: "padding:0 10px"}, "Signed in as " + user.name), h("button.nav", {type: "button", onclick: act(logout)}, icon("log-out"), "Sign out")),
    h("main.main", {}, h("header.head", {}, ecg(), h("div", {}, h("h1", {}, cur[2]), h("p.m", {}, cur[3]))), h("div.body.wide", {id: "body"}, h("p.m", {}, "Loading…")))));
  scrollTo(0, 0);
  const go = async () => { try { await refresh(); } catch (e) { if (user) toast(e.message, true); } };
  go(); timer = setInterval(() => { const a = document.activeElement; if (!document.hidden && !$("#dlg").open && !document.querySelector("#body button:disabled") && !(a && a.tagName === "SELECT")) go(); }, 3000);
}
const brand = () => h("div.brand", {}, icon("heart-pulse"), h("span", {}, "MEDICAL", h("em", {}, "chain")));
async function logout() { await api("logout", {}); user = null; tab = ""; patient = null; lastSteps = null; for (const k in known) delete known[k]; for (const k in count) count[k] = 0; draw(); }
me().then(draw, e => { document.body.textContent = e.message; });
