#!/usr/bin/env python3
"""Run the upstream build stages and final image customization on Proxmox."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[2]
STAGES = ('part2', 'part3luser', 'part3shadow', 'part3gcc', 'part3remaining', 'part4')
WORK = '/home/ubuntu/lfs-cicd'
BOOT_TEST = 'test lfs boot'
BOOT_DEPENDENCIES = 'install the lfs boot test dependencies'
KERNEL_BUILD = 'make mk_BOOT'
ENABLE_VIRTIO_NET = '''docker compose exec -T jhalfs bash -e -c '
    source /vagrant/jhalfs/jhalfs.sh
    bash /vagrant/scripts/image/enable-virtio-net.sh "$LFS"
'
'''
# These steps manage the hosted runner or publish repository changes, not LFS.
# The source workflow is never edited. Publishing needs separate authorization.
PLATFORM_STEPS = {'increase runner disk space', 'git config', 'commit sbu report'}


def expand(value, sha):
    replacements = {'github.workspace': WORK, 'github.sha': sha, 'runner.os': 'Linux'}
    def replace(match):
        key = match.group(1).strip()
        if key not in replacements:
            raise ValueError(f'unsupported workflow expression: {key}')
        return replacements[key]
    return re.sub(r'\$\{\{\s*(.*?)\s*\}\}', replace, str(value))


def condition(value, failed):
    if value is None:
        return not failed
    text = str(value).strip().removeprefix('${{').removesuffix('}}').strip()
    if text in {'false', 'False'}:
        return False
    if text == 'always()':
        return True
    raise ValueError(f'unsupported condition: {value}')


class Client:
    def __init__(self, host, key, run):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*', host):
            raise ValueError('host must be a hostname or IPv4 address, without a username')
        if not re.fullmatch(r'[0-9]{1,20}-[0-9]{1,5}', run):
            raise ValueError('invalid run ID-attempt')
        self.base = ['ssh', '-F', '/dev/null', '-T', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
                     '-o', 'ForwardAgent=no', '-o', 'ClearAllForwardings=yes',
                     '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=10',
                     '-o', 'IdentityAgent=none',
                     '-i', str(Path(key).expanduser().resolve()), f'root@{host}']
        self.run = run

    def call(self, op, stage=None, **kwargs):
        io = {k: kwargs.pop(k) for k in ('stdin', 'stdout', 'stderr', 'input') if k in kwargs}
        req = {'op': op, 'run': self.run, 'stage': stage, **kwargs}
        # The forced command parses SSH_ORIGINAL_COMMAND as JSON, not shell code.
        # Send raw JSON; additional shell quoting would change the protocol.
        return subprocess.run(self.base + [json.dumps(req)], check=True, **io)


def upload(client, stage):
    # Only committed files; no .git, checkout token, local keys, or runner state.
    archive = subprocess.Popen(['git', 'archive', '--format=tar', 'HEAD'],
                               cwd=ROOT, stdout=subprocess.PIPE)
    try:
        client.call('upload', stage, stdin=archive.stdout)
    finally:
        archive.stdout.close()
        if archive.wait() != 0:
            raise RuntimeError('source archive failed')


def artifact(client, stage, name, destination):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', name) or name in {'.', '..'}:
        raise ValueError('invalid artifact basename')
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    maximum_gib = 32 if name == 'build_dir.img' else 2
    if shutil.disk_usage(destination).free < (maximum_gib + 10) * 2**30:
        raise ValueError('insufficient local artifact space with a 10 GiB reserve')
    target = destination / name
    temporary = destination / (name + '.partial')
    try:
        with temporary.open('xb') as stream:
            client.call('artifact', stage, name=name, stdout=stream)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def validate_workflow(workflow):
    jobs = workflow['jobs']
    if tuple(jobs) != STAGES:
        raise ValueError('upstream stages changed; review the adapter before building')
    final_names = [step.get('name') for step in jobs['part4']['steps']]
    anchors = (KERNEL_BUILD, BOOT_DEPENDENCIES,
               BOOT_TEST, 'save jhalfs:part4 image')
    if (any(final_names.count(name) != 1 for name in anchors)
            or sorted(anchors, key=final_names.index) != list(anchors)):
        raise ValueError('upstream final-stage kernel or boot test ordering changed')
    for stage, job in jobs.items():
        expected = None if stage == STAGES[0] else STAGES[STAGES.index(stage) - 1]
        if job.get('needs') != expected:
            raise ValueError(f'upstream dependencies changed in {stage}')
        for step in job['steps']:
            condition(step.get('if'), False)
            if 'uses' in step and not step['uses'].startswith(
                ('actions/checkout@', 'actions/cache@', 'actions/upload-artifact@')
            ):
                raise ValueError(f'unsupported upstream action: {step["uses"]}')
            if 'shell' in step and step['shell'] != 'script -q -e -c "bash {0}"':
                raise ValueError(f'upstream shell changed: {step["shell"]}')


def compile_jobs(value):
    if not re.fullmatch(r'[1-9][0-9]{0,2}', value) or int(value) > 256:
        raise argparse.ArgumentTypeError('compile jobs must be an integer from 1 to 256')
    return int(value)


def override_script(jobs):
    # Applied only to the uploaded guest checkout, before jhalfs reads it.
    return """python3 - <<'PY'
from pathlib import Path
import re
p = Path('configuration')
original = p.read_text()
updated, count = re.subn(r'^N_PARALLEL=[0-9]+$', 'N_PARALLEL=%d', original, flags=re.MULTILINE)
if count != 1:
    raise SystemExit('expected exactly one N_PARALLEL setting')
p.write_text(updated)
PY""" % jobs


def ports_pin(url, digest):
    if not url and not digest:
        return None
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
            or re.search(r'\s', url) or not re.fullmatch(r'[0-9a-fA-F]{64}', digest)):
        raise ValueError('supply an HTTPS URL without user information and a 64-digit SHA-256')
    return {'url': url, 'sha256': digest.lower()}


def default_ports_pin():
    pin = json.loads((ROOT / 'scripts/image/ports-pin.json').read_text())
    result = ports_pin(pin.get('url', ''), pin.get('sha256', ''))
    if result is None:
        raise ValueError('default ports archive pin is empty')
    return result


def read_public_key(path):
    path = Path(path).expanduser()
    if not path.is_file():
        raise ValueError(f'SSH public key not found: {path}')
    lines = path.read_text().splitlines()
    if len(lines) != 1 or len(lines[0]) > 8192:
        raise ValueError('SSH public key must contain exactly one public key')
    fields = lines[0].split()
    if len(fields) < 2 or not (fields[0].startswith('ssh-') or fields[0].startswith('ecdsa-')):
        raise ValueError('SSH key file must contain a public key without options')
    try:
        result = subprocess.run(['ssh-keygen', '-lf', str(path)], check=True,
                                capture_output=True, text=True)
        fingerprint = result.stdout.split()[1]
    except (subprocess.CalledProcessError, IndexError) as error:
        raise ValueError('invalid SSH public key') from error
    return {'key': lines[0], 'fingerprint': fingerprint}


def wait_for_apt_lock(script):
    command = 'sudo apt-get install -y --no-install-recommends qemu-system expect'
    if script.count(command) != 1:
        raise ValueError('upstream boot dependency installation changed')
    return script.replace(command, 'sudo apt-get -o DPkg::Lock::Timeout=600 install -y '
                          '--no-install-recommends qemu-system expect')


def run_stage(client, stage, job, sha, destination, smoke=False, jobs=None, ports=None, ssh_key=None):
    failed = False
    created = False
    deferred = []
    try:
        # A failed create may have left an ownership-marked VM; cleanup still runs.
        created = True
        client.call('create', stage)
        for attempt in range(60):
            try:
                client.call('ready', stage, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                break
            except subprocess.CalledProcessError:
                if attempt == 59:
                    raise RuntimeError('guest not ready after ten minutes')
                time.sleep(10)
        client.call('verify', stage)
        if smoke:
            client.call('exec', stage, script='uname -r; cloud-init status --long || test "$?" -eq 2; '
                        'docker --version; docker compose version; '
                        'qemu-system-x86_64 --version; test -s /etc/machine-id', timeout=60)
            return
        upload(client, stage)
        if stage == 'part2' and jobs is not None:
            client.call('exec', stage, script=override_script(jobs), timeout=60)
        for step in job['steps']:
            name = step.get('name', step.get('uses', 'unnamed'))
            if not condition(step.get('if'), failed):
                continue
            print(f'[{stage}] {name}', flush=True)
            if name in PLATFORM_STEPS:
                print('  Deployment-only step skipped; upstream source is unchanged.', flush=True)
                continue
            try:
                if 'run' in step:
                    script = expand(step['run'], sha)
                    env = {k: expand(v, sha) for k, v in step.get('env', {}).items()}
                    if stage == 'part4' and name == KERNEL_BUILD:
                        script = ENABLE_VIRTIO_NET + script
                    if stage == 'part4' and name == BOOT_DEPENDENCIES:
                        script = wait_for_apt_lock(script)
                    if stage == 'part4' and name == BOOT_TEST:
                        script = 'source scripts/image/upstream-boot-snapshot.sh\n' + script
                    client.call('exec', stage, script=script, env=env,
                                timeout=int(step.get('timeout-minutes', 360)) * 60)
                elif step['uses'].startswith('actions/checkout@'):
                    pass  # git archive uploaded the exact committed checkout.
                elif step['uses'].startswith('actions/cache@'):
                    opts = step['with']
                    key = f'{client.run}-' + expand(opts['key'], sha)
                    paths = opts['path'].strip().splitlines()
                    if len(paths) != 1:
                        raise ValueError('adapter expects one path per upstream cache step')
                    path = paths[0].strip()
                    if name.startswith('read cache'):
                        client.call('restore', stage, key=key, path=path)
                    elif name.startswith('write cache'):
                        deferred.append((key, path))
                    else:
                        raise ValueError('unknown upstream cache operation')
                elif step['uses'].startswith('actions/upload-artifact@'):
                    name = Path(expand(step['with']['path'], sha)).name
                    if name == '*SBU_DU*.report':
                        client.call('exec', stage, script='cp -- *SBU_DU*.report sbu.report', timeout=60)
                        name = 'sbu.report'
                    artifact(client, stage, name, destination / stage)
                if stage == 'part4' and name == BOOT_TEST:
                    pin = ports or {'url': '', 'sha256': ''}
                    client.call('exec', stage, script='bash scripts/image/prepare-image.sh',
                                env={'LFS_PORTS_URL': pin['url'], 'LFS_PORTS_SHA256': pin['sha256'],
                                     'LFS_SSH_PUBLIC_KEY': (ssh_key or {}).get('key', ''),
                                     'LFS_SSH_KEY_FINGERPRINT': (ssh_key or {}).get('fingerprint', '')},
                                timeout=300)
                    client.call('exec', stage,
                                script='TERM=linux expect -f scripts/image/test-boot.exp build_dir.img',
                                timeout=600)
            except (subprocess.CalledProcessError, ValueError, OSError) as exc:
                failed = True
                print(f'[{stage}] step failed: {exc}', file=sys.stderr, flush=True)
        if failed:
            raise RuntimeError(f'{stage} failed; completed checkpoints remain available')
        # actions/cache saves at job completion, not at the point it appears.
        for key, path in deferred:
            client.call('save', stage, key=key, path=path)
        if stage == 'part4':
            artifact(client, stage, 'image-manifest.json', destination)
            artifact(client, stage, 'build_dir.img', destination)
    finally:
        if created:
            try:
                client.call('destroy', stage)
            except subprocess.CalledProcessError:
                print('CLEANUP FAILED: investigate the designated builder slot; '
                      'no other VM will be deleted.', file=sys.stderr)
                raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=('plan', 'smoke', 'build', 'cleanup'), default='plan')
    p.add_argument('--stage', choices=STAGES)
    p.add_argument('--compile-jobs', type=compile_jobs,
                   default=os.getenv('LFS_COMPILE_JOBS') or None,
                   help='override jhalfs N_PARALLEL in the guest (default: upstream configuration)')
    p.add_argument('--ssh-public-key', default=os.getenv('LFS_SSH_PUBLIC_KEY_PATH') or None,
                   help='public key to authorize for the LFS SSH user')
    p.add_argument('--ports-url', default=os.getenv('LFS_PORTS_URL', ''))
    p.add_argument('--ports-sha256', default=os.getenv('LFS_PORTS_SHA256', ''))
    p.add_argument('--run', default=f'{os.getenv("GITHUB_RUN_ID", str(int(time.time())))}-'
                   f'{os.getenv("GITHUB_RUN_ATTEMPT", "1")}')
    args = p.parse_args()
    if args.compile_jobs is not None and args.stage not in (None, 'part2'):
        p.error('compile jobs must be set when starting at part2')
    if args.mode == 'cleanup':
        client = Client(os.environ['LFS_PROXMOX_HOST'], os.environ['LFS_PROXMOX_KEY_PATH'], args.run)
        client.call('cleanup', STAGES[0])
        return
    workflow_path = ROOT / '.github/workflows/linux-gha.yaml'
    workflow = yaml.safe_load(workflow_path.read_text())
    validate_workflow(workflow)
    stages = (args.stage,) if args.stage else STAGES
    if args.mode == 'plan':
        for stage in stages:
            print(f'{stage}: {len(workflow["jobs"][stage]["steps"])} upstream steps; '
                  'fresh VM, isolation check, existing checkpoint boundaries, cleanup')
            if stage == 'part4':
                print('  Enable VirtIO networking, customize and boot-test the image before export')
        return
    # Refuse to silently build a different checkout from the one being reviewed.
    dirty = subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True)
    if args.mode == 'build' and dirty:
        p.error('commit the reviewed adapter and checkout before building; local secrets must be ignored')
    client = Client(os.environ['LFS_PROXMOX_HOST'], os.environ['LFS_PROXMOX_KEY_PATH'], args.run)
    sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    destination = (Path(os.getenv('LFS_PROXMOX_ARTIFACTS') or
        str(Path.home() / '.local/share/lfs-proxmox/artifacts')).expanduser().resolve()
        / args.run)
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest_path = destination / ('smoke-manifest.json' if args.mode == 'smoke' else 'manifest.json')
    build_jobs = args.compile_jobs
    try:
        ports = ports_pin(args.ports_url, args.ports_sha256)
        default_key = Path.home() / '.ssh/id_ed25519.pub'
        key_path = args.ssh_public_key or (str(default_key) if default_key.is_file() else None)
        ssh_key = read_public_key(key_path) if key_path and args.mode == 'build' else None
        previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
        if previous and args.mode == 'build':
            if previous['repository_commit'] != sha:
                raise ValueError('resume must use the original repository commit')
            if ports is not None and ports != previous.get('ports'):
                raise ValueError('resume must use the original ports pin')
            ports = previous.get('ports')
            previous_key = previous.get('ssh_public_key')
            if args.ssh_public_key and ssh_key != previous_key:
                raise ValueError('resume must use the original SSH public key')
            ssh_key = previous_key
            build_jobs = previous.get('compile_jobs')
            if args.compile_jobs is not None and args.compile_jobs != build_jobs:
                raise ValueError('resume must use the original compile jobs setting')
        elif ports is None:
            ports = default_ports_pin()
    except ValueError as error:
        p.error(str(error))
    manifest = dict(repository_commit=sha, run=args.run, stages=stages,
                    compile_jobs=build_jobs,
                    upstream_workflow=str(workflow_path.relative_to(ROOT)), ports=ports,
                    ssh_public_key=ssh_key)
    client.call('health')
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
    print(f'Compile jobs: {build_jobs if build_jobs is not None else "upstream default"}', flush=True)
    for stage in stages:
        run_stage(client, stage, workflow['jobs'][stage], sha, destination,
                  smoke=args.mode == 'smoke', jobs=build_jobs, ports=ports, ssh_key=ssh_key)
        if stage == 'part4' and args.mode == 'build':
            manifest.update(json.loads((destination / 'image-manifest.json').read_text()))
            manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
        if args.mode == 'smoke':
            break
    print(f'Artifacts: {destination}', flush=True)


if __name__ == '__main__':
    def cancel(*_):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, cancel)
    main()
