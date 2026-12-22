// Every miss from the review's table (HIGH-2), plus the shapes scope_sentinel.py already hides.
import { describe, expect, test } from 'claude-code/testing';
import { goalFromMessages } from '../hooks/fast-jev-output.js';
import { classifyInformation } from '../src/retention.js';
import { hasSecret, looksSecret, redact } from '../src/secrets.js';

// Values for the shapes that carry no key name: made up, except WORDS, which is a published BIP39 test vector.
const HEX = 'ab12'.repeat(16);
const BYTES = Array.from({ length: 64 }, (_, i) => (i * 37) % 256);
const WORDS = 'legal winner thank year wave sausage worth useful legal winner thank yellow'.split(' ');
const DISCORD = `M${'Tk4'.repeat(8)}.GaBc12.${'x1Y'.repeat(10)}`;

// Shapes with no key name beside them: the filter must also drop a user message that holds one.
const BARE: string[] = [
  WORDS.join(' '),
  `Save this seed phrase to recover your new keypair:\n${WORDS.join(' ')}\n=====`,
  WORDS.map((word, i) => `${i + 1}. ${word}`).join('\n'),
  WORDS.map((word, i) => `${i + 1}) ${word}`).join(' '),
  JSON.stringify(BYTES),
  JSON.stringify(BYTES, null, 2),
  `Uint8Array(64) [\n  ${BYTES.map(String).join(', ')}\n]`,
  JSON.stringify(BYTES.slice(0, 32)),
  HEX,
  `key ${HEX.toUpperCase()} end`,
  `key ${HEX}${HEX} end`,
  `"log": "x\\n${HEX}\\n"`,
  DISCORD,
  'x_ghp_abcdefghijklmnop',
  'key vck_abcdefgh1234',
  'key rpa_abcdefgh1234',
  // A real line break still escaped inside JSON: the `n` of `\n` sits right before the token.
  '"log": "x\\nghp_abcdefghijklmnopqrstuv"',
  '"log": "x\\nAKIAIOSFODNN7EXAMPLE"',
  '"log": "x\\tsk-or-v1-abcdef0123456789abcdef"',
];

const FLAGGED: [string, string][] = [
  ...BARE.map((text): [string, string] => ['make', text]),
  ['make', "('API_KEY', 'x')"],
  ['make', '"token" => "x"'],
  ['make', '"password" to "abcdefghijklmnop"'],
  ['make', 'ApiKey("abcdefghijklmnop")'],
  ['make', 'AUTH=abc123'],
  ['make', 'REDIS_AUTH=abc123'],
  ['make', '//registry.example/:_auth=dXNlcjpwYXNz'],
  ['make', 'DB_PASS=abcdefghijklmnop'],
  ['make', 'token abcdef1234567890abcd'],
  ['make', '<token>x</token>'],
  ['make', '<ns:clientSecret type="a">x</ns:clientSecret>'],
  ['make', 'token%3Dx'],
  ['make', 'postgres://alex:pa/ss@db'],
  ['make', `https://x-access-token:${'aB3'.repeat(200)}@github.com/a/b`],
  ['make', `https://me:${'aB3'.repeat(200)}@host/x`],
  ['cat /proc/self/environ', 'ok'],
  ["tr '\\0' '\\n' < /proc/1234/environ", 'ok'],
  ['ps eww', 'ok'],
  ['ps auxe', 'ok'],
  ['ps -p 12 e', 'ok'],
  ['ps axeo pid,command', 'ok'],
  ['ps agxe', 'ok'],
  ['ps axeT', 'ok'],
  ['ps axek pid', 'ok'],
  ['ps -uroot eww', 'ok'],
  ['ps -p 12 -ostat e', 'ok'],
  ['ps -p $(pidof bot) e', 'ok'],
  ['ssh h "sh -c \\"ps eww\\""', 'ok'],
  ['ssh h "sh -c \\"ps axeo pid\\""', 'ok'],
  ['ps -u root axeT', 'ok'],
  ['ps -p $(lsof -ti :8080 | head -1) eww', 'ok'],
  ['ps -p `pgrep -f bot | head -1` eww', 'ok'],
  ['ps -p 1 \\\neww', 'ok'],
  ['ps 2>&1 eww', 'ok'],
  ['ps ewwp1234', 'ok'],
  ['ps eU1000', 'ok'],
  ['ps axeopid,command', 'ok'],
  ['echo $(ps e)', 'ok'],
  ['echo "$(ps -p $(pgrep bot | head -1) eww)"', 'ok'],
  ['echo $(ps -p 1 \\\neww)', 'ok'],
  ['ps eww1234', 'ok'],
  ['ps e1234', 'ok'],
  [`ps -p $(pgrep -f 'x)y|z') e`, 'ok'],
  [`ps -o 'pid;comm' e`, 'ok'],
  [`ps -p "$(pgrep 'a|b')" e`, 'ok'],
  [`ps -o user:32,pid:10,ppid:10,pgid:10,pcpu:8,pmem:8,vsz:12,rss:12,tty:10,stat:6 e`, 'ok'],
  ['npm test', 'OPENAI_API_KEY=sk-abc123'],
  ['npm test', 'DB_PASSWORD=hunter2'],
  ['npm test', 'GITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789'],
  ['npm test', 'AKIAIOSFODNN7EXAMPLE'],
  ['curl -v https://x', '> Authorization: Bearer eyJhbGciOi.xxx.yyy'],
  ['npm test', 'api_key: abc'],
  ['npm test', 'password=abc'],
  ['npm test', 'export STRIPE_SECRET_KEY=sk_live_abc'],
  ['npm test', 'SECRET_KEY=abc'],
  ['npm test', 'postgres://user:pw@host/db'],
  ['npm test', 'redis://:pw@host:6379'],
  ['cat key.pem', '-----BEGIN OPENSSH PRIVATE KEY-----'],
  ['set', 'sk-or-v1-abcdef'],
  ['docker inspect c', '"Env": ["TYPESAFE_API_KEY=abc"]'],
  ['npm test', '"password": "abc"'],
  ['npm test', 'password : abc'],
  ['npm test', 'xoxb-123-456-abc'],
  ['git remote -v', 'origin https://ghp_abc@github.com/x/y'],
  ['npm test', 'NPM_TOKEN: npm_abc'],
  ['printenv', 'FOO=bar'],
  ['sh -c env', 'FOO=bar'],
  ['bash -c "env | sort"', 'FOO=bar'],
  ['export', 'declare -x FOO=bar'],
  ['npm test', 'ANTHROPIC_API_KEY=sk-ant-x'],
  ['curl -H "Authorization: Bearer abcdefghijklmnopqrst" https://x', 'ok'],
  ['make', "environ({'DISCORD_BOT_TOKEN': 'MTIz.Gabc.xyz'})"],
  ['make', "{'RUNPOD_API_KEY': 'rpa_abc'}"],
  ['make', '{"DISCORD_BOT_TOKEN": "abc"}'],
  ['make', '"access_token": "abc"'],
  ['make', '"refresh_token": "abc"'],
  ['make', '"client_secret": "abc"'],
  ['make', '"auth_token": "abc"'],
  ['make', '"private_key": "abc"'],
  ['make', '"id_token": "abc"'],
  ['make', '"SessionToken": "abc"'],
  ['make', '{\\"access_token\\":\\"abc\\"}'],
  ['make', `PRIVATE_KEY=0x${'ab12'.repeat(16)}`],
  ['make', `HYPERLIQUID_PRIVATE_KEY=0x${'ab12'.repeat(16)}`],
  ['make', `0x${'ab12'.repeat(16)}`],
  ['make', '4'.repeat(88)],
  ['make', 'MNEMONIC="abandon ability able"'],
  ['make', 'rpa_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345'],
  ['make', 'hf_abcdefghijklmnopqrstuvwxyz0123456789'],
  ['make', 'AIzaSyA1234567890abcdefghijklmnopqrstuv'],
  ['make', 'ya29.a0AfH6SMBabcdefghijklmnop'],
  ['make', 'xapp-1-A0123456-abcdef'],
  ['make', 'SG.abcdefghijklmnopqrstuv.abcdefghijklmnopqrstuvwxyz0123456789'],
  ['make', 'https://hooks.slack.com/services/T00000000/B00000000/XXXXXXXXXXXXXXXXXXXXXXXX'],
  ['make', 'https://discord.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz'],
  ['make', 'https://api.telegram.org/bot123456789:AAEabcdefghijklmnopqrstuvwxyz012345/getMe'],
  ['make', 'DefaultEndpointsProtocol=https;AccountName=x;AccountKey=abc123==;'],
  ['make', 'Cookie: session=abc'],
  ['make', 'Set-Cookie: sid=abc; Path=/'],
  ['make', 'passphrase=abc'],
  ['make', 'pwd=abc'],
  ['make', 'Server=x;UID=u;PWD=abc;'],
  ['make', 'docker login -u me -p abc reg.io'],
  ['make', 'mysql -u root -pPASS db'],
  ['make', `sk-${'a'.repeat(48)}`],
  ['/usr/bin/env', 'ok'],
  ['FOO=1 env', 'ok'],
  ['time env', 'ok'],
  ['sudo env', 'ok'],
  ['echo $(env)', 'ok'],
  ['cat ~/.ssh/id_ed25519', 'ok'],
  ['make', 'ENCRYPTION_KEY=abc'],
  ['make', 'SIGNING_KEY: abc'],
  ['make', 'JWT_KEY=abc'],
  ['make', 'MASTER_KEY=abc'],
  ['make', 'GITHUB_PAT=abc'],
  ['make', 'AWS_CREDENTIALS=abc'],
  ['make', `npm_${'aB3'.repeat(12)}`],
  ['make', `pypi-AgEIcHlwaS5vcmc${'a'.repeat(30)}`],
  ['make', `whsec_${'a'.repeat(24)}`],
  ['make', `dckr_pat_${'a'.repeat(20)}`],
  ['make', `shpat_${'a'.repeat(32)}`],
  ['make', `dop_v1_${'a'.repeat(64)}`],
  ['make', `sbp_${'a'.repeat(40)}`],
  ['make', `lin_api_${'a'.repeat(40)}`],
  ['make', 'client-key-data: LS0tLS1CRUdJTiBSU0EgUFJJVkFURSBLRVktLS0tLQpNSUlF'],
  ['make', '-----BEGIN PGP PRIVATE KEY BLOCK-----'],
  ['make', 'Authorization: abcdef123456'],
  ['make', '--password "hunter2"'],
  ['make', "--token 'abc'"],
  ['make', '--token "x y"'],
  ['sshpass -p "my pw" ssh host', 'ok'],
  ['declare -p', 'ok'],
  ['export -p', 'ok'],
];

const CLEAN: [string, string][] = [
  ['npm test', 'Tests: 12 passed, 12 total'],
  ['npm run build', 'compiled module 3 successfully'],
  ['git log', 'fix(auth): refresh token rotation'],
  ['grep -rn tokenize src', 'src/lexer.ts:12: function tokenize(text) {'],
  ['pytest', 'tests/test_env.py::test_loads PASSED'],
  ['make', 'PWD=/home/alex/x'],
  ['make', `Digest: sha256:${'ab12'.repeat(16)}`],
  ['git log', `commit ${'ab12'.repeat(10)}`],
  ['mysql -u root -p', 'ok'],
  ['./env/bin/python x.py', 'ok'],
  ['node src/env.ts', 'ok'],
  ['make', 'SORT_KEY=x'],
  ['make', 'PRIMARY_KEY=id'],
  ['make', 'primary_key=True'],
  ['make', 'PATH=/usr/bin'],
  ['make', 'patch=1 pattern=a compat=2'],
  ['make', `npm_config_${'a'.repeat(30)}`],
  ['make', 'author_key=x'],
  ['set -e; npm test', 'ok'],
  // These two print no value: variable names only, and masked keys.
  ['compgen -e', 'ok'],
  ['aws configure list', 'access_key ****************ABCD shared-credentials-file'],
  ['gh auth status', 'Logged in to github.com account x (keyring)\n- Token: '],
  ['make', 'please make sure that the tests pass before you open the pull request again when ready'],
  ['make', WORDS.slice(0, 11).join(' ')],
  ['make', JSON.stringify(BYTES.slice(0, 31))],
  ['make', `row ${Array.from({ length: 64 }, (_, i) => i + 300).join(', ')}`],
  ['make', `--hash=sha256:${HEX}`],
  ['make', `sha512:${HEX}${HEX}`],
  ['make', `${HEX}ab`],
  ['make', '550e8400-e29b-41d4-a716-446655440000'],
  ['make', 'task-1234567890abcdefghijkl\\ntask-1234567890abcdefghijkl'],
  ['make', 'if AUTH == x'],
  ['make', 'const map: Array<Token> = load();'],
  ['make', 'http://localhost:5173/@vite/client'],
  ['make', 'tests_passed: 12'],
  ['ps -ef', 'ok'],
  ['ps -eo pid,comm', 'ok'],
  ['ps -o pid,time -C node', 'ok'],
  ['ps aux', 'ok'],
  ['ps aux | grep server', 'ok'],
  ['ps aux | grep "node server"', 'ok'],
  ['docker compose ps redis', 'ok'],
];

describe('looksSecret', () => {
  for (const [command, output] of FLAGGED) {
    test(`flags ${command} / ${output}`, () => {
      expect(looksSecret(command, output)).toBe(true);
    });
  }
  for (const [command, output] of CLEAN) {
    test(`passes ${command} / ${output}`, () => {
      expect(looksSecret(command, output)).toBe(false);
    });
  }
});

describe('hostile output', () => {
  const HOSTILE = [
    '\n'.repeat(2_000_000),
    'x\n' + ' \n'.repeat(1_000_000),
    'token-'.repeat(600_000),
    'error\n\n'.repeat(500_000),
    ' '.repeat(200_000),
    `at ${'('.repeat(200_000)}`,
    `a::b${':'.repeat(200_000)}`,
    `= 1 passed ${'='.repeat(200_000)}x`,
    '*** ['.repeat(80_000),
    `${'1'.repeat(200_000)} failure`,
    '9 9 9 '.repeat(40_000),
    'Failed t'.repeat(25_000),
    // One element short of a seed phrase or a byte array, over and over, then runs with no end.
    `${WORDS.slice(0, 11).join(' ')} X `.repeat(14_000),
    `${BYTES.slice(0, 31).join(', ')}; `.repeat(8_000),
    'word '.repeat(200_000),
    'a'.repeat(1_000_000),
    `1${' '.repeat(100)}`.repeat(10_000),
    'ab'.repeat(500_000),
    '://a:'.repeat(200_000),
    '<token'.repeat(160_000),
    '<token>x'.repeat(120_000),
    'token '.repeat(160_000),
    'token("'.repeat(140_000),
    '"token",'.repeat(120_000),
    '\\n'.repeat(500_000),
    `M${'a'.repeat(25)}.`.repeat(36_000),
  ];
  for (const [index, text] of HOSTILE.entries()) {
    test(`classifies and redacts in linear time #${index}`, () => {
      const started = Date.now();
      classifyInformation(text);
      hasSecret(text);
      expect(Date.now() - started).toBeLessThan(3_000);
    });
  }
});

test('a hostile command is checked in linear time', () => {
  const started = Date.now();
  for (const command of ['ps '.repeat(330_000), `ps ${'a'.repeat(990_000)}`, 'ps a '.repeat(200_000), `ps ${'e'.repeat(500_000)}1`, `ps ${'$('.repeat(300_000)}`]) looksSecret(command, '');
  expect(Date.now() - started).toBeLessThan(3_000);
});

describe('user messages', () => {
  for (const text of BARE) {
    test(`drops a message holding ${JSON.stringify(text).slice(0, 60)}`, () => {
      expect(goalFromMessages([{ role: 'user', text: `use this ${text}`, toolUses: [] }])).toBe('');
    });
  }
});

describe('redact', () => {
  test('hides keyed values and token shapes, keeps the rest', () => {
    const text = redact('Build it. OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz0123 and ghp_abcdefghijklmnopqrstuvwxyz0123456789 now');
    expect(text).toContain('Build it.');
    expect(text).toContain('now');
    expect(text.includes('sk-abcdefghij')).toBe(false);
    expect(text.includes('ghp_abcdefghij')).toBe(false);
  });
});
