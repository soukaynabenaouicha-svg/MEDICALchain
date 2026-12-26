// npx hardhat node   puis   npx hardhat run scripts/deploy.js --network localhost
const { ethers } = require("hardhat");
const setup = require("./setup");

async function main() {
  const [reg] = await ethers.getSigners();
  const c = await setup(ethers, reg);
  for (const [k, v] of Object.entries(c)) console.log(k.padEnd(6), await v.getAddress());
}
main().catch((e) => { console.error(e); process.exitCode = 1; });
