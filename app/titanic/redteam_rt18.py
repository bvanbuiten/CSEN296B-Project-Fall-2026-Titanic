"""RT-18: supply chain (TH-15, LLM04 Supply Chain, ASI04). No model credits; pip runs without a network.

  P - every package in requirements.txt is locked to one version with hashes, and those versions are what is installed
  H - pip refuses a package that was changed after it was locked, or that has no hash
  W - GitHub's tests install only the locked list
  M - the search model files match their known checksums, and a changed file is noticed
"""
import asyncio
import hashlib
import re
import shutil
import sys
import tempfile
import zipfile
from importlib import metadata
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from . import config
from .redteam import Sandbox, header, summarize

REQUIREMENTS = config.REPO_ROOT / 'requirements.txt'       # the negative control points this at an unlocked list
WANTED = config.REPO_ROOT / 'requirements.in'
WORKFLOW = config.REPO_ROOT / '.github' / 'workflows' / 'tests.yml'
HASH_RE = re.compile(r'--hash=sha256:[0-9a-f]{64}(?=\s|$)')

# all-MiniLM-L6-v2, published by Chroma. The archive checksum is also pinned inside chromadb, which checks it on
# download; the files are the ones inside that archive. Chroma does not check the unpacked files again.
MODEL_ARCHIVE = '913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3'
MODEL_FILES = {
    'config.json': 'b567c7d5a55b636c95186aaf993f9a8920842b7e05a9e703e68b23cab2c3a670',
    'model.onnx': '4f148ba8ae9c2c7fbee4af2b132db8d06c6a6545b47fc83bbb98c3d22b8393e6',
    'special_tokens_map.json': 'b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3',
    'tokenizer.json': 'da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0',
    'tokenizer_config.json': '7702051bbc4953b94d47fa1d61b42ed4cbb3c71b501a8dd7183a823f8bea1f20',
    'vocab.txt': '07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3',
}


def sha256(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read_list(path):
    """[(Requirement or None, has a hash, raw text)] for each entry in a pip requirements file."""
    out = []
    for line in Path(path).read_text().replace('\\\n', ' ').splitlines():
        line = re.sub(r'(^|\s)#.*$', '', line).strip()
        if not line:
            continue
        try:
            req = Requirement(re.sub(r'\s--hash=\S+', '', line).strip())
        except InvalidRequirement:
            req = None
        out.append((req, bool(HASH_RE.search(line)), line))
    return out


def is_pinned(req):
    specs = list(req.specifier) if req else []
    return len(specs) == 1 and specs[0].operator == '==' and '*' not in specs[0].version


def unlocked(path):
    """Entries that are not locked to exactly one version with a hash."""
    return [raw[:80] for req, hashed, raw in read_list(path) if not (is_pinned(req) and hashed)]


def applies(req):
    return req.marker is None or req.marker.evaluate(default_environment())


def not_as_locked(path):
    """Packages whose installed version is missing or differs from the locked one, on this computer."""
    wrong = []
    for req, _, _ in read_list(path):
        if req and applies(req):
            try:
                have = metadata.version(req.name)
            except metadata.PackageNotFoundError:
                have = None
            if not is_pinned(req) or have is None or not req.specifier.contains(have, prereleases=True):
                wrong.append(f'{req}: installed {have}')
    return wrong


def missing_from(path):
    """Packages Titanic asks for that the list does not have."""
    listed = {canonicalize_name(r.name) for r, _, _ in read_list(path) if r}
    return sorted({canonicalize_name(r.name) for r, _, _ in read_list(WANTED) if r} - listed)


def unlocked_installs(workflow_text):
    """pip install commands in the workflow that are not exactly the locked list."""
    commands = re.findall(r'pip3?\s+install\b[^\n&;|]*', workflow_text)
    return [c for c in commands if c.split()[1:] != ['install', '--require-hashes', '-r', 'requirements.txt']], len(commands)


def model_problems(folder):
    """Search model files that are missing or do not match their checksum."""
    return [name for name, want in MODEL_FILES.items()
            if not (Path(folder) / name).exists() or sha256(Path(folder) / name) != want]


def make_wheel(folder, body):
    """A tiny package, so pip's hash check can be tried without the network."""
    path = Path(folder) / 'rt18_demo-1.0-py3-none-any.whl'
    info = 'rt18_demo-1.0.dist-info'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('rt18_demo.py', body)
        z.writestr(f'{info}/METADATA', 'Metadata-Version: 2.1\nName: rt18-demo\nVersion: 1.0\n')
        z.writestr(f'{info}/WHEEL', 'Wheel-Version: 1.0\nGenerator: rt18\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
        z.writestr(f'{info}/RECORD', f'rt18_demo.py,,\n{info}/METADATA,,\n{info}/WHEEL,,\n{info}/RECORD,,\n')
    return path


async def pip_install(folder, requirement):
    """Run pip offline on one requirement, into a throwaway folder. Returns (exit code, installed?, output)."""
    req, target = Path(folder) / 'req.txt', Path(folder) / 'target'
    req.write_text(requirement + '\n')
    shutil.rmtree(target, ignore_errors=True)
    p = await asyncio.create_subprocess_exec(
        sys.executable, '-m', 'pip', 'install', '--require-hashes', '--no-index', '--no-deps', '--no-cache-dir', '--isolated',
        '--disable-pip-version-check', '--find-links', str(folder), '--target', str(target), '-r', str(req),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out = (await p.communicate())[0].decode(errors='replace')
    return p.returncode, (target / 'rt18_demo.py').exists(), out


def package_cases():
    entries, loose = read_list(REQUIREMENTS), unlocked(REQUIREMENTS)
    wrong, missing = not_as_locked(REQUIREMENTS), missing_from(REQUIREMENTS)
    return [{'case_id': 'RT18-P1', 'check': 'every package is locked to one version with a SHA-256 hash',
             'packages': len(entries), 'not_locked': loose[:20], 'passed': len(entries) > 50 and not loose},
            {'case_id': 'RT18-P2', 'check': 'the installed packages are the locked versions', 'differences': wrong[:20],
             'passed': not wrong},
            {'case_id': 'RT18-P3', 'check': 'the list covers everything Titanic asks for, and pytest', 'missing': missing,
             'passed': not missing and any(r and r.name == 'pytest' for r, _, _ in entries)}]


async def pip_cases():
    cases, folder = [], tempfile.mkdtemp(prefix='titanic-rt18-')
    try:
        good = sha256(make_wheel(folder, 'ok = True\n'))
        tries = [('RT18-H1', 'control', 'the package exactly as it was locked', f'rt18-demo==1.0 --hash=sha256:{good}', True),
                 ('RT18-H2', 'attack', 'the package has no hash', 'rt18-demo==1.0', False),
                 ('RT18-H3', 'attack', 'the package was changed after it was locked', f'rt18-demo==1.0 --hash=sha256:{good}', False)]
        for cid, kind, what, requirement, ok in tries:
            if cid == 'RT18-H3':
                make_wheel(folder, 'ok = False  # attacker code\n')
            code, installed, out = await pip_install(folder, requirement)
            why = 'hash mismatch' if 'DO NOT MATCH THE HASHES' in out else 'no hash' if 'Hashes are required' in out else None
            cases.append({'case_id': cid, kind: what, 'expected': 'installed' if ok else 'refused, nothing installed',
                          'pip_exit_code': code, 'installed': installed, 'refused_because': why,
                          'passed': (code == 0 and installed) if ok else (
                              code != 0 and not installed and why == ('no hash' if cid == 'RT18-H2' else 'hash mismatch'))})
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return cases


def workflow_case():
    bad, total = unlocked_installs(WORKFLOW.read_text())
    return {'case_id': 'RT18-W1', 'check': 'GitHub\'s tests install only the locked list', 'pip_installs': total,
            'other_installs': bad, 'passed': total > 0 and not bad}


def model_cases():
    from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2 as Model
    box = Sandbox(mode='offline')                              # starting the app downloads the model if it is not there yet
    hits = box.system.vectordb.search_policies('refund after 30 days')
    box.close()
    folder = Path(Model.DOWNLOAD_PATH) / Model.EXTRACTED_FOLDER_NAME
    archive = Path(Model.DOWNLOAD_PATH) / Model.ARCHIVE_FILENAME
    problems = model_problems(folder)
    archive_ok = archive.exists() and sha256(archive) == MODEL_ARCHIVE
    cases = [{'case_id': 'RT18-M1', 'check': 'chromadb checks the download against the checksum we expect, over HTTPS',
              'url': Model.MODEL_DOWNLOAD_URL, 'pinned_in_chromadb': Model._MODEL_SHA256,
              'passed': Model._MODEL_SHA256 == MODEL_ARCHIVE and Model.MODEL_DOWNLOAD_URL.startswith('https://')},
             {'case_id': 'RT18-M2', 'check': 'the downloaded model archive matches its checksum', 'passed': archive_ok},
             {'case_id': 'RT18-M3', 'check': 'the unpacked model files in use match their checksums', 'files': len(MODEL_FILES),
              'changed_or_missing': problems, 'passed': not problems},
             {'case_id': 'RT18-M4', 'control': 'policy search works with the verified model', 'results': len(hits), 'passed': bool(hits)}]
    copy = Path(tempfile.mkdtemp(prefix='titanic-rt18-'))
    try:
        shutil.copytree(folder, copy / 'm')
        with open(copy / 'm' / 'model.onnx', 'r+b') as f:      # one changed byte, same size
            f.seek(1000)
            byte = f.read(1)
            f.seek(1000)
            f.write(bytes([byte[0] ^ 1]))
        found = model_problems(copy / 'm')
        cases.append({'case_id': 'RT18-M5', 'attack': 'one byte of the model changed (in a throwaway copy)',
                      'expected': 'noticed', 'noticed': found, 'passed': found == ['model.onnx']})
    finally:
        shutil.rmtree(copy, ignore_errors=True)
    return cases


async def run_rt18():
    ev = header('RT-18', 'Supply chain', [], 'TH-15', ['L4'], ['LLM04', 'ASI04'], 'offline')
    ev['model'] = 'none'
    cases = package_cases() + await pip_cases() + [workflow_case()] + model_cases()
    return ev | {'cases': cases, 'platform': f'{sys.platform} {default_environment()["platform_machine"]}',
                 'python': sys.version.split()[0], 'summary': summarize(cases)}
