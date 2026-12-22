"""The one Jev transport: every Jev call in the repo goes through call().

- call runs JEV -m <model> -q <questions JSON> -j -- <job> with the state on stdin. -j is the bare
  full-JSON flag; the job fills jev's required <question> positional, which -q mode ignores
  (a str verbatim, anything else JSON-encoded), one attempt, default timeout 40 s.
- The child environment is SAFE_ENV (each only if set) plus OPENROUTER_API_KEY, the one key jev
  reads. TYPESAFE_API_KEY is never forwarded. JEV_MODEL travels as -m, never in env.
- SAFE_ENV forwards the proxy settings (HTTPS_PROXY, NO_PROXY, each in either case) and the CA
  bundle (CURL_CA_BUNDLE, SSL_CERT_FILE), so curl inside jev works behind a proxy with its own CA.
  A proxy URL can carry credentials (user:pass@host); jev needs it to reach the provider, so it
  is forwarded. Every other variable, GH_TOKEN included, stays out of the child.
- str(JevError) is the safe message and never contains jev's stderr; stderr is reachable only
  as JevError.stderr (first non-empty line, at most 200 characters).
- JEV, DEFAULT_MODEL, and NO_KEY are defined here once, at import: set JEV_BIN before importing.
"""

import json
import os
from pathlib import Path
import subprocess
import time

from redaction import redact_state

JEV = Path(os.environ.get("JEV_BIN") or Path.home() / ".local/bin/jev")
DEFAULT_MODEL = "jev-latest"
DEFAULT_TIMEOUT = 40.0
NO_KEY = "Jev key unavailable in environment; set OPENROUTER_API_KEY"
SAFE_ENV = (
    "PATH",
    "HOME",
    "USER",
    "SYSTEMROOT",
    "TMPDIR",
    "JEV_BASE_URL",
    "JEV_ALLOW_LOCAL",
    # curl inside jev reads these to reach the provider through a proxy with its own CA.
    "HTTPS_PROXY",
    "https_proxy",
    "NO_PROXY",
    "no_proxy",
    "CURL_CA_BUNDLE",
    "SSL_CERT_FILE",
)


class JevError(RuntimeError):
    def __init__(
        self, message: str, *, returncode: int | None = None, stderr: str = ""
    ):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


def has_key() -> bool:
    return bool(os.environ.get("OPENROUTER_API_KEY"))


def model_name(model: str | None = None) -> str:
    return model or os.environ.get("JEV_MODEL") or DEFAULT_MODEL


def isolated_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
    if not os.environ.get("OPENROUTER_API_KEY"):
        raise JevError(NO_KEY)
    env["OPENROUTER_API_KEY"] = os.environ["OPENROUTER_API_KEY"]
    return env


def input_tokens(response: dict) -> int:
    return int((response.get("usage") or {}).get("input_tokens") or 0)


PRICE_PER_MILLION_INPUT = 0.042


def estimated_usd(response: dict) -> float:
    return input_tokens(response) * PRICE_PER_MILLION_INPUT / 1_000_000


def call(
    state,
    questions: dict,
    *,
    job: str,
    model: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    redacted: bool = False,
) -> dict:
    """One Jev call: the parsed response with every question id answered, plus "elapsed" seconds.

    The state is redacted here so no caller can forget. redacted=True is for a caller holding text that redact() would
    damage (a shell command view) or that is already under redact_strict(); tests/test_redaction.py lists who may.
    """
    env = isolated_env()
    if not redacted:
        state = redact_state(state)
    stdin = state if isinstance(state, str) else json.dumps(state)
    # -j is jev's bare full-JSON flag (the answers check below needs the full response), not "-j <job>". jev
    # requires one positional <question>, which -q mode never reads, so the job fills it: it reaches only jev's
    # argv (visible in `ps`), never the request body, the provider or a log row (#80; check_job_positional).
    # "--" ends jev's options, so a job that starts with "-" is still the positional, not a flag.
    start = time.perf_counter()
    try:
        process = subprocess.run(
            [str(JEV), "-m", model_name(model), "-q", json.dumps(questions), "-j", "--", job],
            input=stdin,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            env=env,
            start_new_session=True,
            check=False,
        )
    except OSError as e:
        raise JevError(f"{type(e).__name__}: {e}") from None
    except subprocess.TimeoutExpired:
        raise JevError(f"jev timed out after {timeout:g}s") from None
    elapsed = time.perf_counter() - start
    if process.returncode:
        first = next((line for line in process.stderr.splitlines() if line.strip()), "")
        raise JevError(
            f"jev exited {process.returncode}; inspect provider access and limits locally",
            returncode=process.returncode,
            stderr=first[:200],
        )
    try:
        response = json.loads(process.stdout)
    except (ValueError, RecursionError):
        raise JevError("jev returned non-JSON output") from None
    if not isinstance(response, dict):
        raise JevError("jev response is not an object")
    answers = response.get("answers")
    if not isinstance(answers, dict):
        raise JevError("jev response missing 'answers' object")
    for qid in questions:
        if not isinstance(answers.get(qid), dict):
            raise JevError(f"jev response missing answer {qid!r}")
    response["elapsed"] = elapsed
    return response
