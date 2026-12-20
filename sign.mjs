import { createHash, sign, verify } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';

const read = path => readFileSync(new URL(path, import.meta.url));
const { version } = JSON.parse(read('catalog.json'));
const zip = read('dist/icons.zip');
// Existing clients verify this collection ID independently of its repository URL.
const manifest = {
  schema: 1, collection: 'tv-launcher-icons', version,
  size: zip.length,
  sha256: createHash('sha256').update(zip).digest('hex'),
};
const header = Buffer.from('{"alg":"RS256"}').toString('base64url');
const payload = Buffer.from(JSON.stringify(manifest)).toString('base64url');
const message = Buffer.from(header + '.' + payload);
const signature = sign('RSA-SHA256', message, process.env.ICON_SIGNING_KEY);
if (!verify('RSA-SHA256', message, read('icons-public.pem'), signature)) {
  throw new Error('The signing key does not match the public key.');
}
writeFileSync('dist/icons.json', JSON.stringify({
  protected: header, payload, signature: signature.toString('base64url'),
}) + '\n');
