// Test différentiel : la machine à états Python et les contrats doivent prendre les mêmes décisions.
const { expect } = require("chai");
const { ethers } = require("hardhat");
const { time } = require("@nomicfoundation/hardhat-network-helpers");
const fs = require("fs");
const setup = require("../scripts/setup");

const FILE = __dirname + "/../../experiments/results/conformance.json";
const DOCS = ["DR00a", "DR01a", "DR02b"], RECS = ["PAT000/clinical", "PAT001/clinical"];
const PURPOSE = { CARE: 0, RESEARCH: 1, ADMIN: 2 };

describe("Conformité Python / Solidity", () => {
  it("décisions identiques sur des séquences aléatoires", async function () {
    this.timeout(300000);
    expect(fs.existsSync(FILE), "lancer d'abord python3 experiments/conformance.py").to.equal(true);
    const s = await ethers.getSigners();
    const names = ["REG", "PAT000", "PAT001", ...DOCS, "REV1", "REV2"];
    const A = Object.fromEntries(names.map((n, i) => [n, s[i]]));
    let n = 0;
    for (const seq of JSON.parse(fs.readFileSync(FILE))) {
      const c = await setup(ethers, A.REG);
      for (const p of ["PAT000", "PAT001"]) await c.roles.registerPatient(A[p].address);
      for (const [i, d] of DOCS.entries()) await c.roles.registerPractitioner(A[d].address, s[10 + i].address, d.endsWith("a"));
      for (const r of ["REV1", "REV2"]) await c.roles.grantRole(await c.roles.REVIEWER(), A[r].address);
      await c.nft.connect(A.DR00a).mint(A.PAT000.address, ethers.id("a"), ethers.id("a"), 3);
      await c.nft.connect(A.DR01a).mint(A.PAT001.address, ethers.id("b"), ethers.id("b"), 3);
      const t0 = (await time.latest()) + 100;
      for (const o of seq) {
        const d = o.data, id = d.record ? RECS.indexOf(d.record) + 1 : 0, m = c.mgr.connect(A[o.who]);
        const call = {
          CONSENT_GRANT: () => m.grant(id, A[d.to].address, d.purposes.reduce((x, p) => x | (1 << PURPOSE[p]), 0), d.uses, t0 + d.expiry / 1000),
          CONSENT_REVOKE: () => m.revoke(id, A[d.to].address),
          ACCESS: () => m.requestAccess(id, PURPOSE[d.purpose]),
          BREAK_GLASS: () => m.breakGlass(id, ethers.id(d.reason || "")),
          BG_REVIEW: () => m.review(d.index, d.justified),
          REINSTATE: () => c.roles.connect(A.REG).reinstate(A[d.id].address),
        }[o.kind];
        await time.setNextBlockTimestamp(t0 + o.t);
        let ok = true;
        try {
          await (await call()).wait();
          if (o.kind === "ACCESS" || o.kind === "BREAK_GLASS") {
            ok = (await c.audit.entry((await c.audit.count()) - 1n)).allowed;
          }
        } catch (e) {
          if (!/revert/.test(e.message)) throw e;
          ok = false;
          if ((await time.latest()) < t0 + o.t) await time.increaseTo(t0 + o.t);
        }
        const at = `séquence, opération ${n} ${o.kind}`;
        expect(ok, at).to.equal(o.ok);
        for (const [i, x] of DOCS.entries()) {
          expect(await c.roles.isActive(A[x].address), at + " actif").to.equal(o.active[i]);
          for (const r of [0, 1]) expect(await c.mgr.hasAccess(r + 1, A[x].address), at + " accès").to.equal(o.access[i][r]);
        }
        n++;
      }
    }
    console.log(`      ${n} opérations comparées`);
  });
});
