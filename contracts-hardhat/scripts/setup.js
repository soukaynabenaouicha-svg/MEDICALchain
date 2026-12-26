// Déploiement et câblage des huit contrats, partagé par les tests et le script de déploiement.
module.exports = async function setup(ethers, regulator) {
  const d = async (n, ...a) => (await ethers.deployContract(n, a, regulator)).waitForDeployment();
  const roles = await d("MedRoles", regulator.address);
  const nft = await d("PatientRecordNFT", roles);
  const cons = await d("MedToken", "Consentement", "CONS", regulator.address);
  const acc = await d("MedToken", "Acces temporaire", "ACC", regulator.address);
  const rech = await d("MedToken", "Droit de recherche", "RECH", regulator.address);
  const audit = await d("AuditLog", roles);
  const rep = await d("InstitutionReputation", roles);
  const mgr = await d("ConsentManager", roles, nft, cons, acc, rech, audit, rep);
  await (await roles.grantRole(await roles.SYSTEM(), mgr)).wait();
  for (const t of [cons, acc, rech]) await (await t.grantRole(await t.MINTER(), mgr)).wait();
  return { roles, nft, cons, acc, rech, audit, rep, mgr };
};
