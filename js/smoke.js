// Read-only smoke test: testnet-10 only. Usage: node js/smoke.js [kaspatest:address]
// Node >= 22 provides a global WebSocket; fall back to nothing otherwise.
const { RpcClient, Resolver, Address, initConsolePanicHook } = require('kaspa-wasm');
initConsolePanicHook();

const NETWORK = 'testnet-10';
const replacer = (_k, v) => (typeof v === 'bigint' ? v.toString() : v);

(async () => {
  const addr = process.argv[2];
  if (addr) {
    if (!Address.validate(addr) || !addr.startsWith('kaspatest:')) {
      console.error('Refusing: address must be a valid kaspatest: (testnet) address');
      process.exit(2);
    }
  }
  const rpc = new RpcClient({ resolver: new Resolver(), networkId: NETWORK });
  const timer = setTimeout(() => { console.error('timeout'); process.exit(3); }, 30000);
  try {
    await rpc.connect();
    console.log('connected to', rpc.url, 'network', NETWORK);
    console.log('getServerInfo:', JSON.stringify(await rpc.getServerInfo(), replacer, 2));
    console.log('getBlockDagInfo:', JSON.stringify(await rpc.getBlockDagInfo(), replacer, 2));
    if (addr) {
      const { balance } = await rpc.getBalanceByAddress({ address: addr });
      console.log('balance', addr, balance.toString(), 'sompi =', Number(balance) / 1e8, 'tKAS');
    }
  } finally {
    clearTimeout(timer);
    await rpc.disconnect().catch(() => {});
  }
  process.exit(0);
})().catch((e) => { console.error('smoke failed:', e); process.exit(1); });
