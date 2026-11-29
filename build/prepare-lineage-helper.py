"""Create a CI-safe copy of the pinned upstream builder, retaining upstream patches."""
import argparse
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('source',type=Path)
p.add_argument('out',type=Path)
a = p.parse_args()
text = a.source.read_text()
if 'SIGNABLE=true' not in text or '~/build-output' not in text:
    raise ValueError('Upstream builder changed; review the wrapper')
text = text.replace('SIGNABLE=true','SIGNABLE=false')
text = '\n'.join('    : # Noninteractive local build; signing remains disabled' if line.lstrip().startswith('read -n1 -r -p ') else line for line in text.splitlines())+'\n'
text = text.replace('~/build-output','"$R10D_ARTIFACT_DIR"')
text = text.replace('WITH_ADB_INSECURE=true','WITH_ADB_INSECURE=false')
text = text.replace('repo sync -c --force-sync --no-clone-bundle --no-tags -j$(nproc --all)','repo sync -c --no-clone-bundle --no-tags -j${R10D_SYNC_JOBS:-6}')
text = text.replace("make -j$(lscpu -b -p=Core,Socket | grep -v '^#' | sort -u | wc -l)",'make -j${R10D_BUILD_JOBS:-8}')
a.out.write_text(text)
