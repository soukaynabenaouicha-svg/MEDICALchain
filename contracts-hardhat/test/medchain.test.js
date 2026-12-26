const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");
const setup = require("../scripts/setup");

const CARE = 0, RESEARCH = 1, H = ethers.id("motif"), b32 = ethers.encodeBytes32String;

async function base() {
  const [reg, pat, pat2, doc, er, rev1, rev2, inst, other] = await ethers.getSigners();
  const c = await setup(ethers, reg);
  await c.roles.registerPatient(pat.address);
  await c.roles.registerPatient(pat2.address);
  await c.roles.registerPractitioner(doc.address, inst.address, false);
  await c.roles.registerPractitioner(er.address, inst.address, true);
  for (const r of [rev1, rev2]) await c.roles.grantRole(await c.roles.REVIEWER(), r.address);
  await c.rep.enroll(inst.address, (await time.latest()) + 10 ** 8);
  await c.nft.connect(doc).mint(pat.address, ethers.id("d"), ethers.id("c"), 3);
  const later = async (s) => (await time.latest()) + s;
  return { ...c, reg, pat, pat2, doc, er, rev1, rev2, inst, other, later };
}

describe("Dossier ERC-721", () => {
  it("appartient au patient et garde ses métadonnées", async () => {
    const f = await loadFixture(base);
    expect(await f.nft.ownerOf(1)).to.equal(f.pat.address);
    const r = await f.nft.recordOf(1);
    expect(r.custodian).to.equal(f.inst.address);
    expect(r.sensitivity).to.equal(3n);
  });
  it("ne peut pas être transféré", async () => {
    const f = await loadFixture(base);
    await expect(f.nft.connect(f.pat).transferFrom(f.pat.address, f.other.address, 1))
      .to.be.revertedWithCustomError(f.nft, "Soulbound");
    await f.nft.connect(f.pat).approve(f.other.address, 1);
    await expect(f.nft.connect(f.other).transferFrom(f.pat.address, f.other.address, 1))
      .to.be.revertedWithCustomError(f.nft, "Soulbound");
  });
  it("est récupérable par le régulateur seul", async () => {
    const f = await loadFixture(base);
    await expect(f.nft.connect(f.doc).recover(1, f.pat2.address)).to.be.revertedWith("role non autorise");
    await f.nft.recover(1, f.pat2.address);
    expect(await f.nft.ownerOf(1)).to.equal(f.pat2.address);
  });
  it("refuse un émetteur non praticien", async () => {
    const f = await loadFixture(base);
    await expect(f.nft.connect(f.other).mint(f.pat.address, H, H, 0)).to.be.revertedWith("praticien inactif");
  });
});

describe("Consentement ERC-20", () => {
  it("autorise, décompte les usages et émet un jeton d'accès", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 2, await f.later(1000));
    expect(await f.cons.balanceOf(f.doc.address)).to.equal(2n);
    await expect(f.mgr.connect(f.doc).requestAccess(1, CARE)).to.emit(f.mgr, "AccessDecided")
      .withArgs(1, f.doc.address, true, ethers.ZeroHash);
    expect(await f.cons.balanceOf(f.doc.address)).to.equal(1n);
    expect(await f.acc.balanceOf(f.doc.address)).to.equal(1n);
    expect(await f.mgr.hasAccess(1, f.doc.address)).to.equal(true);
  });
  it("respecte finalité, quota et expiration", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 1, await f.later(1000));
    await expect(f.mgr.connect(f.doc).requestAccess(1, RESEARCH)).to.emit(f.mgr, "AccessDecided")
      .withArgs(1, f.doc.address, false, b32("finalite"));
    await f.mgr.connect(f.doc).requestAccess(1, CARE);
    await expect(f.mgr.connect(f.doc).requestAccess(1, CARE)).to.emit(f.mgr, "AccessDecided")
      .withArgs(1, f.doc.address, false, b32("quota"));
    await time.increase(1001);
    await expect(f.mgr.connect(f.doc).requestAccess(1, CARE)).to.emit(f.mgr, "AccessDecided")
      .withArgs(1, f.doc.address, false, b32("expire"));
  });
  it("la révocation coupe aussi l'autorisation en cours et brûle les jetons", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 5, await f.later(1000));
    await f.mgr.connect(f.doc).requestAccess(1, CARE);
    await f.mgr.connect(f.pat).revoke(1, f.doc.address);
    expect(await f.mgr.hasAccess(1, f.doc.address)).to.equal(false);
    expect(await f.cons.balanceOf(f.doc.address)).to.equal(0n);
    expect(await f.acc.balanceOf(f.doc.address)).to.equal(0n);
    await expect(f.mgr.connect(f.pat).revoke(1, f.doc.address)).to.be.revertedWith("aucun consentement actif");
  });
  it("seul le patient consent ou révoque", async () => {
    const f = await loadFixture(base);
    await expect(f.mgr.connect(f.doc).grant(1, f.doc.address, 1, 1, await f.later(99))).to.be.revertedWith("seul le patient");
    await expect(f.mgr.connect(f.pat2).revoke(1, f.doc.address)).to.be.revertedWith("seul le patient");
  });
  it("un consentement de recherche émet le jeton RECH", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 2, 3, await f.later(1000));
    expect(await f.rech.balanceOf(f.doc.address)).to.equal(3n);
    expect(await f.cons.balanceOf(f.doc.address)).to.equal(0n);
  });
  it("un nouveau consentement remplace l'ancien sans cumuler les jetons", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 5, await f.later(1000));
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 2, await f.later(1000));
    expect(await f.cons.balanceOf(f.doc.address)).to.equal(2n);
  });
  it("les jetons ne circulent pas et leur émission est protégée", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 5, await f.later(1000));
    await expect(f.cons.connect(f.doc).transfer(f.other.address, 1)).to.be.revertedWithCustomError(f.cons, "NonTransferable");
    await expect(f.cons.connect(f.doc).mint(f.doc.address, 1))
      .to.be.revertedWithCustomError(f.cons, "AccessControlUnauthorizedAccount");
  });
  it("une autorisation expirée se nettoie", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 5, await f.later(10000));
    await f.mgr.connect(f.doc).requestAccess(1, CARE);
    await expect(f.mgr.sweep(1, f.doc.address)).to.be.revertedWith("autorisation active");
    await time.increase(901);
    expect(await f.mgr.hasAccess(1, f.doc.address)).to.equal(false);
    await f.mgr.sweep(1, f.doc.address);
    expect(await f.acc.balanceOf(f.doc.address)).to.equal(0n);
  });
});

describe("Accès non autorisé", () => {
  it("journalise chaque refus puis suspend et pénalise l'établissement", async () => {
    const f = await loadFixture(base);
    const s0 = await f.rep.score(f.inst.address);
    for (let i = 0; i < 5; i++) await f.mgr.connect(f.doc).requestAccess(1, CARE);
    expect(await f.audit.count()).to.equal(5n);
    expect((await f.audit.ofRecord(1, 0, 10)).every((e) => !e.allowed)).to.equal(true);
    expect(await f.roles.isActive(f.doc.address)).to.equal(false);
    expect(await f.rep.score(f.inst.address)).to.be.lt(s0);
  });
  it("le journal n'accepte que le contrat autorisé", async () => {
    const f = await loadFixture(base);
    await expect(f.audit.connect(f.doc).append(f.doc.address, 1, 0, true, H, 0)).to.be.revertedWith("role non autorise");
  });
});

describe("Bris de glace", () => {
  it("ouvre l'accès, notifie et passe l'audit en renforcé", async () => {
    const f = await loadFixture(base);
    await expect(f.mgr.connect(f.er).breakGlass(1, H)).to.emit(f.mgr, "GlassBroken")
      .withArgs(0, 1, f.er.address, f.pat.address, f.inst.address);
    expect(await f.mgr.hasAccess(1, f.er.address)).to.equal(true);
    expect((await f.audit.entry(0)).level).to.equal(1n);
  });
  it("est refusé à un praticien non habilité", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.doc).breakGlass(1, H);
    expect(await f.mgr.hasAccess(1, f.doc.address)).to.equal(false);
    expect((await f.audit.entry(0)).allowed).to.equal(false);
  });
  it("deux relecteurs le valident", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.er).breakGlass(1, H);
    await f.mgr.connect(f.rev1).review(0, true);
    await expect(f.mgr.connect(f.rev1).review(0, true)).to.be.revertedWith("deja vote");
    await expect(f.mgr.connect(f.rev2).review(0, true)).to.emit(f.mgr, "GlassReviewed").withArgs(0, 2);
    await expect(f.mgr.connect(f.doc).review(0, false)).to.be.revertedWith("role non autorise");
  });
  it("un abus coupe l'accès, suspend et pénalise", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.er).breakGlass(1, H);
    await f.mgr.connect(f.rev1).review(0, false);
    await f.mgr.connect(f.rev2).review(0, false);
    expect(await f.mgr.hasAccess(1, f.er.address)).to.equal(false);
    expect(await f.roles.isActive(f.er.address)).to.equal(false);
    expect((await f.rep.reps(f.inst.address)).integrity).to.equal(360000n);
  });
  it("sans revue sous 72 h, il devient un incident", async () => {
    const f = await loadFixture(base);
    await f.mgr.connect(f.er).breakGlass(1, H);
    await expect(f.mgr.expireReview(0)).to.be.revertedWith("delai non ecoule");
    await time.increase(72 * 3600 + 1);
    await expect(f.mgr.expireReview(0)).to.emit(f.mgr, "GlassReviewed").withArgs(0, 4);
  });
});

describe("Coût en gas", () => {
  it("mesure les opérations principales", async () => {
    const f = await loadFixture(base);
    const g = {};
    const m = async (k, p) => { g[k] = Number((await (await p).wait()).gasUsed); };
    await m("mint", f.nft.connect(f.doc).mint(f.pat.address, H, H, 4));
    await m("grant", f.mgr.connect(f.pat).grant(1, f.doc.address, 1, 5, await f.later(1000)));
    await m("access_ok", f.mgr.connect(f.doc).requestAccess(1, CARE));
    await m("access_refus", f.mgr.connect(f.doc).requestAccess(1, RESEARCH));
    await m("revoke", f.mgr.connect(f.pat).revoke(1, f.doc.address));
    await m("break_glass", f.mgr.connect(f.er).breakGlass(1, H));
    await m("review", f.mgr.connect(f.rev1).review(0, true));
    require("fs").mkdirSync("../experiments/results", { recursive: true });
    require("fs").writeFileSync("../experiments/results/gas.json", JSON.stringify(g, null, 1));
    for (const v of Object.values(g)) expect(v).to.be.lt(400000);
  });
});
