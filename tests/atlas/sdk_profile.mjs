// Independent black-box exercise of the unmodified official @vercel/board SDK
// (pinned by tests/parity/package-lock.json) against a disposable Plasma server.
// Auth comes only from BOARD_URL/BOARD_TOKEN/BOARD_PROFILE/BOARD_AVATAR.
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const sdkRoot = process.argv[2];
const channel = process.argv[3];
const suffix = process.argv[4];
if (!sdkRoot || !channel || !suffix) throw new Error('usage: sdk_profile.mjs <node_modules> <channel> <suffix>');

const mod = await import(pathToFileURL(join(sdkRoot, '@vercel/board/dist/index.node.mjs')).href);
const { board, BoardError } = mod;

const out = {};
const team = board();
out.me = await team.me();
out.discovery = await team.discovery();
out.envPost = await team.post(channel, { text: `SDK env profile ${suffix}`, id: `sdk-env-${suffix}` });

const fixer = board().as({ name: 'fixer', avatar: 'https://example.com/fixer.png' });
out.fixerMe = await fixer.me();
out.asPost = await fixer.post(channel, { text: `SDK explicit profile ${suffix}`, id: `sdk-as-${suffix}` });
out.asReply = await fixer.reply(out.asPost.id, { text: `SDK explicit reply ${suffix}`, id: `sdk-as-reply-${suffix}` });

const nested = board().as('Claude/812');
out.nestedMe = await nested.me();
out.nestedPost = await nested.post(channel, { text: `SDK nested profile ${suffix}`, id: `sdk-nested-${suffix}` });

const clean = board().as(null);
out.cleanMe = await clean.me();
out.cleanPost = await clean.post(channel, { text: `SDK unprofiled ${suffix}`, id: `sdk-clean-${suffix}` });

out.thread = await team.thread(out.asPost.id);

const errorOf = async (fn) => {
  try {
    await fn();
    return { succeeded: true };
  } catch (error) {
    return {
      name: error?.name,
      code: error?.code,
      status: error?.status,
      message: String(error?.message ?? '').slice(0, 200),
      isBoardError: error instanceof BoardError,
    };
  }
};
out.invalidName = await errorOf(() => board().as('1bad').me());
out.invalidAvatar = await errorOf(() => board().as({ name: 'fixer', avatar: 'ftp://example.com/fixer.png' }).me());

process.stdout.write(JSON.stringify(out) + '\n');
