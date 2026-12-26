# MEDICALchain : blockchain médicale à consensus contextuel (Projet 2)

Blockchain de consortium en Python dont la validation dépend du contexte médical (urgence, type de donnée, risque), avec contrats ERC-721 / ERC-20 en Solidity.

## Installation

Python 3.10 ou plus, Node.js 20 ou 22.

```bash
pip install -r requirements.txt
cd contracts-hardhat && npm ci && cd ..
```

## Démonstration

```bash
python3 -m medchain.app.demo                  # les quatre scénarios, en console
python3 -m medchain.app.web                   # application complète : http://127.0.0.1:8080
```

Sous Windows : `python` au lieu de `python3`, ou double-clic sur `lancer.bat`. L'application est en anglais. Le menu mène au tableau de bord et à une page par rôle (médecin, patient, leader) ; une pastille verte signale une nouveauté. `--separate` donne à chaque rôle son propre espace. Les données restent dans `data_app/` ; `--reset` repart de zéro.

Comptes de démonstration (mot de passe `demo1234`) :

| Compte | Rôle |
|---|---|
| ahmed@demo.ma | patient |
| karim@demo.ma | médecin urgentiste, Marrakech |
| yasmine@demo.ma | médecin, Rabat |
| hopital.rabat@demo.ma, clinique.marrakech@demo.ma | établissements |
| comite1@demo.ma, comite2@demo.ma | comité de revue |

Fichiers : `app/web.py` (serveur), `app/accounts.py` (comptes), `app/static/` (interface). Icônes Lucide, licence ISC. Remplacer `app/static/fond.jpg` pour changer l'image de connexion.

Ancien tableau de bord : `python3 -m medchain.app.fhir --malveillant`.

Ordre conseillé à l'oral : urgence, révocation, intrusion, établissement malveillant. Le tableau de bord montre en direct la réputation et les blocs.

## Pipeline d'une transaction

1. Le praticien ou le patient signe la transaction (Ed25519).
2. Chaque noeud vérifie la signature et calcule le contexte : `consensus/context.py`.
3. Le contexte donne un mode : URGENT, ROUTINE, SENSITIVE ou STRICT (`consensus/policy.py`).
4. Pour un bris de glace, les noeuds signent d'abord une pré-autorisation ; plus de 1/3 du poids ouvre l'accès.
5. Le leader propose un bloc, puis deux tours de vote pondérés par la réputation : `consensus/engine.py`.
6. Le bloc est exécuté : consentement, audit, réputation (`execution/state.py`).
7. Les gardiens de clé remettent leurs parts si la chaîne montre une autorisation : `app/keyguard.py`.

## Organisation

| Dossier | Contenu |
|---|---|
| `medchain/network` | TCP authentifié et simulateur |
| `medchain/consensus` | contexte, politiques, moteur BFT, réputation, comportements byzantins |
| `medchain/execution` | machine à états |
| `medchain/storage` | journal des blocs, contenu chiffré hors chaîne |
| `medchain/crypto` | signatures, Shamir, AES-GCM, ZKP, pseudonymes |
| `medchain/app` | réseau local, FHIR, tableau de bord, scénarios |
| `contracts-hardhat` | contrats Solidity et tests |
| `experiments` | campagne, résultats JSON, figures |
| `rapport` | rapport LaTeX |

## Tests et expériences

```bash
python3 -m pytest
python3 experiments/conformance.py            # à lancer avant les tests Hardhat
cd contracts-hardhat && npx hardhat test && cd ..
python3 experiments/stress.py                 # 200 exécutions aléatoires
python3 experiments/run.py                    # campagne complète, environ 9 min
python3 experiments/plots.py                  # figures et tableaux du rapport
```

Prototype pédagogique : clés de test déterministes, données synthétiques. Ne pas utiliser avec de vraies données de patients. Les limites connues sont listées dans le rapport.
