"""Materialize the already reviewed V34 source-only candidate; never run it or deploy."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from omega_v34_full354_ci import DEST, ROOT, reconstruct, apply_candidate_fix

EXPECTED_PATCH = '125c69fbdce826631f76aba5f1a76cdfcd07915b5cd9dc1bccf6d1b544fb2779'

def main():
    reconstruct()
    apply_candidate_fix()
    if hashlib.sha256((DEST/'omega_postgres.py').read_bytes()).hexdigest() != EXPECTED_PATCH:
        raise RuntimeError('canonical queue patch mismatch')
    out = ROOT/'v34_runtime_candidate'
    out.mkdir()
    rows = []
    for p in sorted(DEST.iterdir()):
        if not p.is_file() or p.suffix not in {'.py','.sql','.yaml'}:
            continue
        shutil.copyfile(p,out/p.name)
        data = p.read_bytes()
        rows.append({'path':p.name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
    report = {'schema':'omega.runtime-candidate.v1','source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
              'source_archive_sha256':hashlib.sha256((ROOT/'evidence/omega_v34_sourceonly.tar.br.b64').read_bytes()).hexdigest(),
              'canonical_queue_sha256':EXPECTED_PATCH,'files':rows,'runtime_executed':False,'production_accepted':False}
    (out/'runtime_manifest.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(f'V34_RUNTIME_SOURCE_FILES={len(rows)}; PRODUCTION_ACCEPTED=FALSE')

if __name__ == '__main__':
    main()
