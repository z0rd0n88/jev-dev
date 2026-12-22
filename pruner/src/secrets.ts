const SECRET_COMMAND =
  /(?:^|[\s|;&'"(`/])(?:printenv|env|sshpass)(?![\w./=-])|(?:^|[|;&'"]\s*)(?:export|set|declare)\s*(?:$|[|;&'"])|(?:^|[|;&'"]\s*)(?:export|declare|typeset)\s+-[a-z]*p\b|\.env\b|\/environ\b|(?:^|[\s|;&'"(`/])ps[ \t][^|;&\n]{0,64}?(?<=[ \t])[auxwfhlj]{0,8}e[auxwfhlj]{0,8}(?![\w./=-])|(?:^|[^a-z])(?:secrets?|credentials?|password|token|keychain|netrc|id_(?:rsa|dsa|ecdsa|ed25519)|private[_-]?key)(?:$|[^a-z])/i;

// `ps` prints every process's environment when an option group without a dash holds `e`: `ps e`, `ps axeo pid`,
// `ps -o pid,comm e`. SECRET_COMMAND's `ps` pattern sees only short groups near the start, so this looks at every word.
// It does not work out which words are an option's value: a parser that guesses that differently from `ps` lets a
// command through. So a value that reads like a group (`ps -u peter`, `docker compose ps cache`) is a false hit, which
// skips one pruning.
const PS = /(?:^|[\s|;&'"(`/])ps[ \t]+([^|;&\n]*)/g;
// The letters procps reads as options without a dash, so a service name (`docker compose ps redis`) is not a group.
const PS_GROUP = /^[acefghjklmnoprstuvwxALMNOSTUVXZ]+$/;
// A group with `e` that runs into an attached value: `ps ewwp1234`, `ps axeopid,command`, `ps e1234`.
const PS_ATTACHED = /^[acfghjlmnrsuvwxALMNSTVXZ]*e[acefghjlmnrsuvwxALMNSTVXZ]*[oOptUk\d]/;

function psShowsEnvironment(command: string): boolean {
  // A line continuation is joined, and the `&` of `2>&1` ends nothing.
  const flat = command.replace(/\\\r?\n/g, ' ').replace(/[<>]&[\d-]*/g, ' ');
  for (const match of flat.matchAll(PS)) {
    const args = match[1]!;
    // The arguments end at `|`, `;`, `&` or a line break. Inside a `$(...)`, a backtick span or a quoted string those
    // characters end nothing, and this does not parse the shell to tell. So where the arguments hold a substitution or
    // an unpaired quote, every word to the end of the command is read, and that answer is final.
    if (/\$\(|`/.test(args) || args.split(/['"]/).length % 2 === 0) return hasPsEnvironmentWord(flat.slice(match.index));
    if (hasPsEnvironmentWord(args)) return true;
  }
  return false;
}

function hasPsEnvironmentWord(text: string): boolean {
  // A backslash is shell quoting (`sh -c \"ps e\"`), never part of an option.
  return text.replace(/\\/g, '').split(/[\s'"()`<>|;&]+/)
    .some(word => (word.includes('e') && PS_GROUP.test(word)) || PS_ATTACHED.test(word));
}

const VALUE = String.raw`(?:[^\s'";,\`$]|\$(?!\()|,(?![A-Za-z_][\w.]{0,64}[(= \t])){1,4096}`;
const NAME = 'token|secret|password|passwd|api[_-]?key|private[_-]?key|access[_-]?key|account[_-]?key|passphrase|mnemonic|seed[_-]?phrase|credentials?|(?:encryption|signing|jwt|master|hmac|session|auth)[_-]?key|(?<![a-z])pat(?![a-z])|[_-]pass(?![a-z])';

// One seed-phrase word by shape: every BIP39 word is 3 to 8 lowercase letters. The words excluded here are common English
// that the BIP39 list does not hold, so prose breaks the run and a phrase never does.
const SEED_WORD = String.raw`(?!(?:the|and|for|are|was|were|not|but|has|had|its|from|with|been|your|our|their|them|than|these|those|which|while|would|could|should|does|did|done|each|per|via|new|may|how|some|both|after|out)(?![a-z]))[a-z]{3,8}`;
const BYTE = String.raw`(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)`;

// The patterns of redaction.py's SECRETS, so the pruner and the gates hide the same shapes. Keep the two lists in step.
// A false hit here only skips one pruning and a miss sends a secret, so this list is the wider one. Added here: a bare or
// PGP PEM header, a token used as a URL's user name, the wider NAME, a quoted flag value, a scheme-less Authorization, a
// prefixed or escaped quoted key, and every pattern after the PEM line. A denylist: see pruner/README.md for what still passes.
const SECRETS = [
  new RegExp(String.raw`(^[+-]?[ \t]*['"]?\w{0,64}(?:${NAME})\w{0,64}['"]?[ \t]*(?::[ \t]{0,64}(?:[|>][+-]?[ \t]{0,64})?|=[ \t]{0,64}\([ \t]{0,64})\r?\n[+-]?[ \t]+)(?:(['"])[^'"\n]{1,4096}\2|${VALUE})(?=[ \t]*\r?$)`, 'gim'),
  new RegExp(String.raw`(authorization:[ \t]*(?:\S{1,64}[ \t]+)?)${VALUE}`, 'gi'),
  /(bearer[ \t]+)[A-Za-z0-9._~+/=-]{16,}/gi,
  new RegExp(String.raw`((?:${NAME})\w{0,64}[ \t]*(?:=(?!=)|:=?|%3[AD])[ \t]*)(?:(['"])[^'"\n]{1,4096}\2|['"]?${VALUE})`, 'gi'),
  new RegExp(String.raw`(["'][\w.-]{0,64}(?:${NAME})\w{0,64}\\?["'][ \t]*(?::|,|=>|to)[ \t]*\\?["'])[^"'\n]+`, 'gi'),
  new RegExp(String.raw`(--(?:password|passwd|token|secret|api[-_]?key)[= \t]+)(?:(['"])[^'"\n]{1,4096}\2|${VALUE})`, 'gi'),
  new RegExp(String.raw`(\s-u[ \t]+[^\s:'"]{1,64}:)${VALUE}`, 'g'),
  // A password may hold a `/`; a port and a path (`localhost:5173/@vite`) is not one.
  /(:\/\/[^/\s:@]*:)(?:[^/\s@]+|(?!\d{1,5}\/)[^\s@]{1,256})(?=@)/g,
  /(:\/\/)(?!git@)[^/\s:@]+(?=@)/g,
  /()(?<![A-Za-z0-9])(?:gh[pousr]_|github_pat_|glpat-)[\w-]{10,}/g,
  /()(?<![A-Za-z0-9])(?:vck|rpa)_[\w-]{8,}/g,
  /()\bsk[-_](?=[\w-]{0,64}\d)[\w-]{20,}/g,
  /()\bts_[\w-]{16,}/g,
  /()\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/g,
  /()\b(?:xox[abposr]|xapp)-[\w-]{10,}/g,
  /()\beyJ[\w-]{10,256}\.[\w-]{10,}\.[\w-]{10,}/g,
  /(-----BEGIN [A-Z ]{0,32}PRIVATE KEY(?: BLOCK)?-----)(?:\r?\n[+-]? ?[A-Za-z0-9+/=]{12,}[ \t]*(?![^\r\n]))*/g,
  // A wallet key has no prefix: these also match every EVM transaction hash, bare SHA-256 and Solana signature, which only
  // skips a pruning. A digest labelled `sha256:` or `sha512:` is not a key, and fills Docker and lock-file output.
  // 128 characters is a 64-byte keypair in hex.
  /()(?<!sha(?:256|512)[:=-])(?<![0-9a-f])(?:[0-9a-f]{128}|[0-9a-f]{64})(?![0-9a-f])/gi,
  /()\b[1-9A-HJ-NP-Za-km-z]{87,88}\b/g,
  // The same key as a list of byte values (a Solana keypair file), 32 or more of them.
  new RegExp(String.raw`()(?<!\d)(?:${BYTE}\s{0,64},\s{0,64}){31,}${BYTE}(?!\d)`, 'g'),
  // A seed phrase: 12 or more words split by blanks, line breaks, quotes, commas or list numbers.
  new RegExp(String.raw`()(?<![A-Za-z])${SEED_WORD}(?:[\s\d.,:)"']{1,12}${SEED_WORD}){11,}(?![A-Za-z])`, 'g'),
  /()(?<![\w-])[MNO][\w-]{23,27}\.[\w-]{6}\.[\w-]{27,}/g,
  new RegExp(String.raw`((?<![A-Za-z])AUTH[ \t]*=(?!=)[ \t]*|\b_auth[ \t]*=(?!=)[ \t]*)['"]?${VALUE}`, 'g'),
  new RegExp(String.raw`((?:${NAME})\w{0,64}\\?\(\\?['"])[^'"\s]{12,}`, 'gi'),
  new RegExp(String.raw`((?:${NAME})[ \t]+)(?=[\w.~+=-]{0,64}\d)[\w.~+=-]{16,}`, 'gi'),
  new RegExp(String.raw`(<[\w:.-]{0,64}(?:${NAME})\w{0,64}(?:[ \t][^<>\n]{0,256})?>)[^<\n]{1,4096}(?=<\/)`, 'gi'),
  /()\b(?:hf_[A-Za-z0-9]{16,}|AIza[\w-]{30,}|ya29\.[\w-]{16,}|SG\.[\w-]{16,}\.[\w-]{16,}|sk-[A-Za-z]{40,}|npm_[A-Za-z0-9]{36}|pypi-AgEI[\w-]{20,}|whsec_[\w]{16,}|dckr_pat_[\w-]{16,}|shp(?:at|ca|ss|pa)_[0-9a-f]{20,}|dop_v1_[0-9a-f]{20,}|sbp_[0-9a-f]{20,}|lin_api_[A-Za-z0-9]{20,}|LS0tLS1CRUdJTi[A-Za-z0-9+/=]{16,})/g,
  /()(?:hooks\.slack\.com\/services|discord(?:app)?\.com\/api\/webhooks)\/[\w/-]{16,}/g,
  /()(?<!\d)\d{6,12}:[\w-]{35,}/g,
  new RegExp(String.raw`(\b(?:set-)?cookie:[ \t]*)${VALUE}`, 'gi'),
  new RegExp(String.raw`(\b[Pp]wd[ \t]*=[ \t]*|;[ \t]*PWD=)${VALUE}`, 'g'),
  new RegExp(String.raw`(\b(?:docker[ \t]+login|mysql\w{0,16})\b[^\n]{0,256}?[ \t]-p[= \t]*)${VALUE}`, 'g'),
];

export function redact(text: string): string {
  return SECRETS.reduce((current, pattern) => current.replace(pattern, '$1[REDACTED]'), text);
}

// A bare PEM header redacts to itself plus the marker, so a change always means a hit. The second look decodes line breaks
// still escaped inside JSON, whose `n` would otherwise join the token after it.
export function hasSecret(text: string): boolean {
  return [text, text.replace(/\\[nrt]/g, '\n')].some(view => redact(view) !== view);
}

export function looksSecret(command: string, output: string): boolean {
  return SECRET_COMMAND.test(command) || psShowsEnvironment(command) || hasSecret(command) || hasSecret(output);
}
