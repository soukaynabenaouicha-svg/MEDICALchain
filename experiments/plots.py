"""Figures et tableaux du rapport, produits uniquement à partir de experiments/results/*.json."""
import json
import os
import statistics as S
from collections import defaultdict
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "rapport", "genere")
os.makedirs(OUT, exist_ok=True)
INK, MUTE, GRID = "#191919", "#666666", "#e4e4e4"
COL = {"cmc": "#257de0", "bft": "#f47230", "cmc_poids_egaux": "#00b894"}
NAME = {"cmc": "CMC", "bft": "BFT uniforme", "cmc_poids_egaux": "CMC, poids égaux"}
MK = {"cmc": "o", "bft": "s", "cmc_poids_egaux": "^"}
plt.rcParams.update({"font.family": "serif", "font.serif": ["Latin Modern Roman", "CMU Serif", "DejaVu Serif"],
                     "font.size": 9, "axes.edgecolor": MUTE, "axes.linewidth": .6, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID,
                     "grid.linewidth": .6, "axes.axisbelow": True, "xtick.color": MUTE, "ytick.color": MUTE,
                     "axes.labelcolor": MUTE, "text.color": INK, "lines.linewidth": 1.8, "lines.markersize": 5,
                     "legend.frameon": False, "axes.titlesize": 9, "axes.titlelocation": "left", "pdf.fonttype": 3})


def load(n):
    with open(os.path.join(HERE, "results", n + ".json")) as f:
        return json.load(f)


def group(rows, *keys):
    g = defaultdict(list)
    for r in rows:
        g[tuple(r[k] for k in keys)].append(r)
    return g


def mean(xs):
    xs = [x for x in xs if x is not None]
    return S.mean(xs) if xs else None


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))]


def nb(x, d=0):
    return "--" if x is None else f"{x:.{d}f}".replace(".", "{,}")


def save(fig, name):
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, name + ".pdf"))
    plt.close(fig)


def write(name, text):
    with open(os.path.join(OUT, name + ".tex"), "w") as f:
        f.write(text)


M = {}


def fig_charge():
    g = group(load("charge"), "cfg", "rate")
    rates = sorted({k[1] for k in g})
    fig, ax = plt.subplots(1, 2, figsize=(6.3, 2.5), sharey=False)
    y = lambda c, k: [mean([r[k] for r in g[c, x]]) for x in rates]
    ax[0].plot(rates, y("bft", "urg50"), "-s", color=COL["bft"], label="BFT uniforme, finalité")
    ax[0].plot(rates, y("cmc", "urg50"), "-o", color=COL["cmc"], label="CMC, finalité")
    ax[0].plot(rates, y("cmc", "pre50"), "--o", color=COL["cmc"], mfc="white", label="CMC, pré-autorisation")
    ax[0].set_title("(a) Urgences, médiane")
    for c in ("bft", "cmc"):
        ax[1].plot(rates, y(c, "p95"), "-" + MK[c], color=COL[c], label=NAME[c] + ", p95")
        ax[1].plot(rates, y(c, "p50"), "--" + MK[c], color=COL[c], mfc="white", label=NAME[c] + ", médiane")
    ax[1].set_title("(b) Toutes transactions")
    for a, top in zip(ax, (290, 520)):
        a.set_xscale("log", base=2)
        a.set_xticks(rates, [str(r) for r in rates])
        a.minorticks_off()
        a.set_ylim(0, top)
        a.set_xlabel("charge offerte (tx/s)")
        a.set_ylabel("latence (ms)")
        a.legend(fontsize=7.5, loc="upper left")
    save(fig, "charge")
    rows = [f"{r} & {nb(mean([x['tps'] for x in g['cmc', r]]))} & {nb(mean([x['p50'] for x in g['cmc', r]]))} & "
            f"{nb(mean([x['p95'] for x in g['cmc', r]]))} & {nb(mean([x['pre50'] for x in g['cmc', r]]))} & "
            f"{nb(mean([x['tps'] for x in g['bft', r]]))} & {nb(mean([x['p50'] for x in g['bft', r]]))} & "
            f"{nb(mean([x['p95'] for x in g['bft', r]]))} \\\\" for r in rates]
    write("tab_charge", "\n".join(rows))
    M["TpsMax"] = nb(mean([x["tps"] for x in g["cmc", rates[-1]]]))


def tab_types():
    rows, g = [], group(load("modes"), "cfg")
    lab = {"URGENT": "Bris de glace (finalité)", "ADMIN": "Administratif", "clinical": "Clinique",
           "imaging": "Imagerie", "genetic": "Génétique"}
    for k, l in lab.items():
        a, b = (sum((r["lat"][k] for r in g[c,]), []) for c in ("cmc", "bft"))
        rows.append(f"{l} & {len(a)} & {nb(pct(a, .5))} & {nb(pct(a, .95))} & {nb(pct(b, .5))} & {nb(pct(b, .95))} \\\\")
        M["Lat" + {"URGENT": "Urg", "ADMIN": "Admin", "clinical": "Clin", "imaging": "Imag", "genetic": "Gen"}[k]] = nb(pct(a, .5))
        if k == "URGENT":
            M["BftUrg"] = nb(pct(b, .5))
            base = pct(b, .5)
        if k == "genetic":
            M["BftGen"] = nb(pct(b, .5))
    p = sum((r["pre"] for r in g["cmc",]), [])
    rows.insert(0, f"Bris de glace (pré-autorisation) & {len(p)} & {nb(pct(p, .5))} & {nb(pct(p, .95))} & -- & -- \\\\")
    M["Pre"], M["PreNf"], M["PreRatio"] = nb(pct(p, .5)), nb(pct(p, .95)), nb(base / pct(p, .5), 1)
    write("tab_types", "\n".join(rows))
    for c in ("cmc", "bft"):
        t = sum(r["total"] for r in g[c,])
        M["Msg" + c.capitalize()] = nb(sum(r["msgs"] for r in g[c,]) / t, 1)
        M["Oct" + c.capitalize()] = nb(sum(r["bytes"] for r in g[c,]) / t / 1000, 1)


def tab_cout():
    g, rows = group(load("voies"), "kind"), []
    for k, l in (("URGENT", "Urgence"), ("ADMIN", "Routine"), ("clinical", "Sensible"), ("genetic", "Strict"),
                 ("bft", "BFT uniforme")):
        R = g[k,]
        s = lambda f: sum(r[f] for r in R)
        lat = sum((r["lat"] for r in R), [])
        rows.append(f"{l} & {nb(pct(lat, .5))} & {nb(pct(lat, .95))} & {nb(s('txs') / s('blocs'), 1)} & "
                    f"{nb(s('msgs') / s('blocs'))} & {nb(s('msgs') / s('txs'), 1)} & {nb(s('total') / s('txs'), 1)} & "
                    f"{nb(s('octets') / s('txs') / 1000, 1)} \\\\")
        if k == "ADMIN":
            M["RoutineMsg"] = nb(s("msgs") / s("txs"), 1)
        if k == "bft":
            M["BftMsg"] = nb(s("msgs") / s("txs"), 1)
    rows.insert(-1, "\\midrule")
    write("tab_cout", "\n".join(rows))


def fig_byz():
    g = group(load("byzantins"), "kind", "n", "b", "cfg")
    fig, ax = plt.subplots(1, 2, figsize=(6.3, 2.5), sharey=True)
    for a, k, t in zip(ax, ("crash", "equivocate"), ("(a) Pannes franches", "(b) Double signature")):
        for c in ("bft", "cmc_poids_egaux", "cmc"):
            a.plot(range(4), [mean([r["p50"] for r in g[k, 10, b, c]]) for b in range(4)], "-" + MK[c], color=COL[c], label=NAME[c])
        a.set_xticks(range(4), ["0", "10 %", "20 %", "30 %"])
        a.set_title(t)
        a.set_xlabel("part de nœuds fautifs (n = 10)")
        a.set_ylim(0, 900)
    ax[0].set_ylabel("latence médiane (ms)")
    ax[0].legend(fontsize=7.5, loc="upper left")
    save(fig, "byzantins")
    rows = []
    for k, l in (("crash", "Panne franche"), ("equivocate", "Double signature")):
        for b in (1, 2, 3):
            cells = []
            for c in ("cmc", "cmc_poids_egaux", "bft"):
                R = g[k, 10, b, c]
                cells += [nb(mean([r["success"] for r in R]), 1), nb(mean([r["strict"] for r in R]), 1), nb(mean([r["p50"] for r in R]))]
            rows.append(f"{l if b == 1 else ''} & {b}0\\,\\% & " + " & ".join(cells) + " \\\\")
        if k == "crash":
            rows.append("\\midrule")
    write("tab_byz", "\n".join(rows))
    allr = load("byzantins")
    M["ByzFautes"] = str(sum(r["b"] > 0 for r in allr))
    M["ByzRuns"], M["Forks"] = str(len(allr)), str(sum(r["forks"] for r in allr))
    M["Innocents"] = str(sum(len(r["injustes"]) for r in allr))
    d = [x for b in (1, 2, 3) for r in g["equivocate", 10, b, "cmc"] for x in r["detection"].values() if x is not None]
    M["DetN"], M["DetMed"], M["DetMax"] = str(len(d)), nb(S.median(d), 1), nb(max(d), 1)
    M["CrashCmc"], M["CrashBft"], M["CrashEg"] = (nb(mean([r["p50"] for r in g["crash", 10, 3, c]])) for c in ("cmc", "bft", "cmc_poids_egaux"))
    M["CrashStrict"] = nb(mean([r["strict"] for r in g["crash", 10, 3, "cmc"]]), 1)
    M["EquivCmc"], M["EquivBft"] = (nb(mean([r["p50"] for r in g["equivocate", 10, 3, c]])) for c in ("cmc", "bft"))
    M["VuesCmc"], M["VuesBft"] = (nb(mean([r["vues"] for r in g["crash", 10, 3, c]]), 1) for c in ("cmc", "bft"))
    q = g["crash", 12, 4, "cmc"]
    M["TiersStop"], M["TiersRuns"] = str(sum(r["success"] < 5 for r in q)), str(len(q))
    M["TiersEquiv"] = nb(mean([r["success"] for r in g["equivocate", 12, 4, "cmc"]]), 0)
    dg = g["downgrade", 10, 3, "cmc"]
    M["Downgrade"], M["DowngradeLat"] = nb(mean([r["success"] for r in dg]), 0), nb(mean([r["p50"] for r in dg]))


def fig_pannes():
    g = group(load("pannes"), "cfg")
    fig, a = plt.subplots(figsize=(6.3, 2.3))
    for c, l in (("cmc_poids_egaux", "poids égaux"), ("cmc", "poids selon la réputation")):
        ser = [r["serie"] for r in g[c,]]
        y = [mean([sum(s[t:t + 2]) / 2 for s in ser]) for t in range(0, 56, 2)]
        a.plot([t + 1 for t in range(0, 56, 2)], y, "-", color=COL[c], label=l)
    for k in range(5):
        a.axvline(8 * (k + 1), color=MUTE, lw=.6, ls=":")
        a.text(8 * (k + 1) + .4, 113, f"{k + 1} panne{'s' if k else ''}", fontsize=7, color=MUTE)
    a.set_ylim(0, 122)
    a.set_xlim(0, 56)
    a.set_xlabel("temps simulé (s)")
    a.set_ylabel("tx finalisées par seconde")
    a.legend(fontsize=7.5, loc="lower left")
    save(fig, "pannes")
    M["PanneCmc"] = nb(mean([mean(r["succes"][5:]) for r in g["cmc",]]), 0)
    M["PanneEg"] = nb(mean([mean(r["succes"][5:]) for r in g["cmc_poids_egaux",]]), 0)
    gen = [r["gen"] for r in g["cmc",]]
    M["PanneGen"] = nb(mean(gen), 0)


def fig_echelle():
    g = group(load("echelle"), "n")
    ns = sorted(k[0] for k in g)
    fig, ax = plt.subplots(1, 3, figsize=(6.3, 2.2), gridspec_kw={"width_ratios": [1, 1, 1.35]})
    y = lambda k: [mean([r[k] for r in g[n,]]) for n in ns]
    ax[0].plot(ns, y("p50"), "-o", color=COL["cmc"])
    ax[0].plot(ns, y("pre50"), "--o", color=COL["cmc"], mfc="white")
    ax[0].text(17, 188, "finalité", fontsize=7.5)
    ax[0].text(12, 53, "pré-autorisation", fontsize=7.5)
    ax[0].set_ylim(0, 230); ax[0].set_title("(a) Latence médiane (ms)"); ax[0].set_xlabel("établissements")
    ax[1].plot(ns, y("msgs"), "-o", color=COL["cmc"])
    ax[1].set_ylim(0, 170); ax[1].set_title("(b) Messages / tx"); ax[1].set_xlabel("établissements")
    d = load("dynamique")
    t = range(32)
    ax[2].step(t, [d[0]["taille"][i] for i in t], where="mid", color=MUTE, lw=1.4)
    ax[2].set_ylim(0, 15); ax[2].set_title("(c) Taille du réseau variable"); ax[2].set_xlabel("temps simulé (s)")
    ax[2].text(1, 1.2, "tx finalisées en moins de 5 s : " + nb(mean([r["succes"] for r in d])).replace("{,}", ",") + " %", fontsize=7.5)
    save(fig, "echelle")
    M["MsgPetit"], M["MsgGrand"] = nb(y("msgs")[0], 1), nb(y("msgs")[-1], 0)
    M["DynPic"] = nb(max(x for r in d for x in r["p50"]))
    M["DynMed"] = nb(S.median([x for r in d for x in r["p50"]]))


def fig_attaque():
    g = group(load("attaque"), "cfg")
    fig, a = plt.subplots(figsize=(6.3, 1.7))
    for y, c, l in ((1, "cmc", "avec hystérésis"), (0, "cmc_sans_hysteresis", "sans hystérésis")):
        r = next(r for r in g[c,] if r["seed"] == 4)
        tr = r["transitions"] + [[45, False]]
        for (t0, on), (t1, _) in zip(tr, tr[1:]):
            if on:
                a.barh(y, t1 - t0, left=t0, height=.42, color="#dc3c3d")
        a.text(24.5, y, f"{len(r['transitions'])} bascules", va="center", fontsize=8)
    a.axvspan(8, 20, color="#efefef", zorder=0)
    a.text(8.15, 1.5, "vague d'accès non autorisés", fontsize=7.5, color=MUTE)
    a.set_yticks([0, 1], ["sans hystérésis", "avec hystérésis"], color=INK)
    a.set_ylim(-.5, 1.8); a.set_xlim(5, 30); a.grid(False)
    a.set_xlabel("temps simulé (s) ; en rouge, réseau en alerte")
    save(fig, "attaque")
    R = g["cmc",]
    M["Attaques"], M["Reussies"] = str(sum(r["attaques"] for r in R)), str(sum(r["reussies"] for r in R))
    M["Auditees"], M["Suspendus"] = str(sum(r["auditees"] for r in R)), str(sum(r["suspendus"] for r in R))
    M["BascAvec"], M["BascSans"] = (nb(mean([len(r["transitions"]) for r in g[c,]]), 1) for c in ("cmc", "cmc_sans_hysteresis"))
    M["AttSucces"] = nb(mean([r["succes"] for r in R]))


def divers():
    e = load("equite")
    M["JainMin"], M["JainMax"] = nb(min(r["jain"] for r in e), 3), nb(max(r["jain"] for r in e), 3)
    m = load("micro")
    for k, n, f, d in (("sign", "CpuSign", 1e6, 0), ("verify", "CpuVerify", 1e6, 0), ("exec", "CpuExec", 1e6, 1),
                       ("zkp_prove", "CpuZkp", 1e3, 0), ("zkp_check", "CpuZkv", 1e3, 0),
                       ("shamir_combine", "CpuShamir", 1e6, 0), ("aes_1mo", "CpuAes", 1e3, 2)):
        M[n] = nb(m[k] * f, d)
    t = load("tcp")
    write("tab_tcp", " \\\\\n".join(f"{l} & {nb(t[k]['p50'], 1 if k == 'PREAUTH' else 0)} & {nb(t[k]['p95'], 1 if k == 'PREAUTH' else 0)}" for k, l in
                                  (("PREAUTH", "Pré-autorisation d'urgence"), ("URGENT", "Urgence, finalité"), ("SENSITIVE", "Sensible"),
                                   ("STRICT", "Strict"), ("ROUTINE", "Routine"))) + " \\\\")
    M["TcpPre"] = nb(t["PREAUTH"]["p50"], 1)
    gas = load("gas")
    lab = {"mint": "Création d'un dossier (ERC-721)", "grant": "Consentement", "access_ok": "Accès autorisé",
           "access_refus": "Accès refusé (journalisé)", "revoke": "Révocation", "break_glass": "Bris de glace", "review": "Avis d'un relecteur"}
    write("tab_gas", "\n".join(f"{l} & {gas[k] // 1000}\\,{gas[k] % 1000:03d} \\\\" for k, l in lab.items()))
    c = load("conformance")
    M["ConfSeq"], M["ConfOps"] = str(len(c)), str(sum(map(len, c)))


if __name__ == "__main__":
    for f in (fig_charge, tab_types, tab_cout, fig_byz, fig_pannes, fig_echelle, fig_attaque, divers):
        f()
    write("chiffres", "\n".join(f"\\newcommand{{\\v{k}}}{{{v}}}" for k, v in M.items()) + "\n")
    print(json.dumps(M, indent=0, ensure_ascii=False))
