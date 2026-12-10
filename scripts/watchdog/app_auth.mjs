// Installation credentials stay in isolate memory and never enter the journal.
const api = 'https://api.github.com';
const encoder = new TextEncoder();
const id = value => typeof value === 'string' && /^[1-9][0-9]{0,14}$/.test(value);
const b64 = body => btoa(String.fromCharCode(...body)).replace(/=+$/, '').replaceAll('+', '-').replaceAll('/', '_');
const json64 = value => b64(encoder.encode(JSON.stringify(value)));

export async function appJwt(key, issuer, seconds) {
  const unsigned = `${json64({alg: 'RS256', typ: 'JWT'})}.${json64({iat: seconds - 60, exp: seconds + 300, iss: issuer})}`;
  const algorithm = {name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256'};
  const match = /^-----BEGIN PRIVATE KEY-----\s+([A-Za-z0-9+/=\s]+)-----END PRIVATE KEY-----\s*$/.exec(key);
  if (!match || match[1].length > 8192) throw Error('invalid app key format');
  const der = Uint8Array.from(atob(match[1].replace(/\s/g, '')), n => n.charCodeAt(0));
  const signingKey = await crypto.subtle.importKey('pkcs8', der, algorithm, false, ['sign']);
  return `${unsigned}.${b64(new Uint8Array(await crypto.subtle.sign(algorithm, signingKey, encoder.encode(unsigned))))}`;
}

export function appTokens(env, {sign = appJwt, fetcher = (...args) => fetch(...args), clock = Date.now} = {}) {
  const permission = env.MODE === 'shadow' ? 'read' : 'write';
  const permissions = {actions: permission, contents: 'read'};
  let cached, renewing;

  async function mint(signal, transport) {
    if (!id(env.APP_INSTALLATION_ID) || !id(env.APP_REPOSITORY_ID)
        || typeof env.APP_CLIENT_ID !== 'string' || !/^[A-Za-z0-9_]{1,80}$/.test(env.APP_CLIENT_ID)
        || typeof env.APP_PRIVATE_KEY !== 'string') throw Error('invalid app configuration');
    const jwt = await sign(env.APP_PRIVATE_KEY, env.APP_CLIENT_ID, Math.floor(clock() / 1000));
    const response = await transport(`${api}/app/installations/${env.APP_INSTALLATION_ID}/access_tokens`, {
      method: 'POST', redirect: 'error', signal,
      headers: {Authorization: `Bearer ${jwt}`, Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2026-03-10', 'Content-Type': 'application/json', 'User-Agent': 'Casares-watchdog'},
      body: JSON.stringify({repository_ids: [Number(env.APP_REPOSITORY_ID)], permissions}),
    });
    if (response.status !== 201) {
      await response.body?.cancel().catch(() => {});
      throw Object.assign(Error('installation token issuance failed'), {status: response.status, headers: response.headers});
    }
    const value = await response.json();
    const expires = Date.parse(value.expires_at);
    const granted = value.permissions;
    if (typeof value.token !== 'string' || !/^[A-Za-z0-9_.-]{20,4096}$/.test(value.token)
        || !Number.isFinite(expires) || expires <= clock() + 120_000 || expires > clock() + 3_900_000
        || granted?.actions !== permission || granted.contents !== 'read'
        || Object.keys(granted).some(key => !['actions', 'contents', 'metadata'].includes(key))
        || (granted.metadata !== undefined && granted.metadata !== 'read')) {
      throw Error('installation token scope failed validation');
    }
    let repositories = value.repositories;
    if (repositories === undefined) {
      const lookup = await transport(`${api}/installation/repositories?per_page=2`, {
        redirect: 'error', signal,
        headers: {Authorization: `Bearer ${value.token}`, Accept: 'application/vnd.github+json',
          'X-GitHub-Api-Version': '2026-03-10', 'User-Agent': 'Casares-watchdog'},
      });
      if (!lookup.ok) {
        await lookup.body?.cancel().catch(() => {});
        throw Object.assign(Error('installation scope lookup failed'), {status: lookup.status, headers: lookup.headers});
      }
      const scope = await lookup.json();
      repositories = scope.total_count === 1 ? scope.repositories : null;
    }
    if (!Array.isArray(repositories) || repositories.length !== 1
        || repositories[0].id !== Number(env.APP_REPOSITORY_ID)
        || repositories[0].full_name !== 'LGblissed/casares-news-revival') throw Error('installation repository differs');
    cached = {value: value.token, expires};
    return cached.value;
  }
  return {
    async get(signal, transport = fetcher) {
      if (cached && clock() < cached.expires - 120_000) return cached.value;
      renewing ??= mint(signal, transport).finally(() => {renewing = undefined;});
      return renewing;
    },
    invalidate(value) {
      if (cached?.value === value) cached = undefined;
    },
  };
}
