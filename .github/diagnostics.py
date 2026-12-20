"""Bounded, redacted excerpts for verified private destinations."""
import re

LOCATION = re.compile(
    r'\.(?:dart|java|kt|kts|gradle|tsx?|jsx?|mjs|py|swift|m|mm|cc|cpp|ets|yaml)'
    r'(?::\d+|\(\d+,\d+\)|[\'"]?,? line:?\s+\d+)', re.I)
ERROR = re.compile(
    r'^(?:\* (?:Where|What went wrong):|Execution failed|Caused by:|Could not |'
    r'Couldn\'t |Cannot |Unable to |Exception in thread|npm (?:ERR!|error)|'
    r'Exception:|\|\s+Inno Setup|fatal:|curl:|##\[error\]|E: |CMake Error|Expected:|Actual:|Which:|Matcher:|FAILURE:|FAIL |The following |'
    r'Verification of Gradle|Because |[✖×]|not ok )'
    r'|\b(?:error\b|[\w.]+(?:Exception|Error):|TS\d{4,5}|CVE-\d{4}-|GHSA-)'
    r'|\[E\]|\bFAILED\b', re.I)
SENSITIVE = re.compile(
    r'authorization|cookie|password|passwd|secret|token|credential|private[ _-]?key|'
    r'keystore|signing[ _-]?key|storepass|keypass|api[ _-]?key|access[ _-]?key|bearer\s|github_pat_|gh[pousr]_|AKIA[A-Z0-9]{16}', re.I)


def excerpt(log):
    log = re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]', '', log)
    log = re.sub(r'-----BEGIN [^-]+-----.*?(?:-----END [^-]+-----|\Z)', '', log, flags=re.S)
    lines = []
    reason = in_gradle = False
    for raw in log.splitlines():
        line = raw.strip()
        if not line or len(line) > 4096:
            continue
        if line.startswith('* '):
            in_gradle = line == '* What went wrong:'
        include = (reason or (in_gradle and line.startswith('> '))
                   or LOCATION.search(line) or ERROR.search(line))
        reason = line == '* What went wrong:'
        if not include or SENSITIVE.search(line):
            continue
        line = line.replace('file:///', '/').replace('\\', '/')
        line = re.sub(r'(?i)\b[A-Z]:/Users/[^/]+/', '/', line)
        line = re.sub(r'\b[a-zA-Z][\w+.-]{0,20}://\S+', '[url]', line)
        line = re.sub(r'/(?:home|Users|private|tmp|var)/[^\s\'"]*?/source/', '', line)
        line = re.sub(r'/(?:home|Users|private|tmp|var)/[^\s\'"]*/', '', line)
        line = re.sub(r'\b[\w.+-]+@[\w.-]+|[A-Za-z0-9_+=-]{40,}', '[redacted]', line)
        line = ''.join(c for c in line if c.isprintable()).translate(
            str.maketrans({'@': '＠', chr(96): '′', '<': '‹', '>': '›'}))
        lines.append(line[:500])
    unique = list(dict.fromkeys(lines))
    if len(unique) > 40:
        unique = unique[:20] + ['…'] + unique[-20:]
    return '\n'.join(unique)
