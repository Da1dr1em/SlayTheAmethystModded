"""Stage the pinned, experimental runtime; never fetch or include game files."""
import argparse, hashlib, json, shutil, subprocess, zipfile
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('upstream',type=Path);p.add_argument('python_prefix',type=Path)
p.add_argument('artifacts',type=Path);p.add_argument('numpy_wheel',type=Path)
p.add_argument('readelf',type=Path);p.add_argument('output',type=Path)
p.add_argument('--profile', choices=('policy','map','full'), default='full')
a=p.parse_args()
src,py,art,out=map(Path.resolve,(a.upstream,a.python_prefix,a.artifacts,a.output))
assert subprocess.check_output(['git','-C',str(src),'rev-parse','HEAD'],text=True).strip()=='ba82b87f88818657d3c4fc873dbd2e1fde564421'
out.mkdir(parents=True,exist_ok=False)
runtime=out/'runtime'; jni=out/'jniLibs'/'arm64-v8a'; jni.mkdir(parents=True)
stdlib=runtime/'lib'/'python3.14'; shutil.copytree(py/'lib'/'python3.14',stdlib,ignore=shutil.ignore_patterns('__pycache__','*.pyc','test','tests'))
site=stdlib/'site-packages';site.mkdir(exist_ok=True)
for name in ('sts_bridge','sts_train'):
    shutil.copytree(src/'python'/name,site/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','tests'))
shutil.copytree(src/'engine'/'python'/'sts_env',site/'sts_env',ignore=shutil.ignore_patterns('__pycache__','*.pyc','tests'))
shutil.copy2(art/'_native.abi3.so',site/'sts_env'/'_native.abi3.so')
shutil.copy2(Path(__file__).parent/'mobile_agent.py',site/'mobile_agent.py')
with zipfile.ZipFile(a.numpy_wheel) as z:
    for n in z.namelist():
        dest=(site/n).resolve()
        if not dest.is_relative_to(site): raise ValueError('unsafe wheel path')
        # Keep NumPy's licenses, metadata, and runtime; omit test modules.
        if 'tests' in Path(n).parts or 'test' in Path(n).parts: continue
        z.extract(n,site)
# CPython dependencies must reside beside the executable in the APK native-lib directory.
for f in (py/'lib').glob('*.so'):
    # Official CPython Android prefix ships Python-namespaced OpenSSL/sqlite duplicates.
    # Avoid the unnamespaced duplicates colliding with the launcher's own libraries.
    if f.name in {'libcrypto.so','libssl.so','libsqlite3.so'}:continue
    shutil.copy2(f,jni/f.name)
shutil.copy2(art/'libapotheosis_runner.so',jni/'libapotheosis_runner.so')
profiles={'policy':('pi3c10',),'map':('pi3c10','w_p3c10'),'full':('pi3c10','w_p3c10','v_c10')}
(runtime/'runtime-profile.json').write_text(json.dumps({'profile':a.profile,'models':profiles[a.profile]},indent=2)+'\n')
for name in profiles[a.profile]:
    d=runtime/'models'/name;d.mkdir(parents=True)
    for f in ('agent.npz','agent.json','parity.npz'):shutil.copy2(src/'models'/name/f,d/f)
mods=out/'mods';mods.mkdir();shutil.copy2(src/'mod'/'SelfStsBridge.jar',mods/'SelfStsBridge.jar')
for f in ('LICENSE','NOTICE.md','RELEASE.json'):shutil.copy2(src/f,out/f'Apotheosis-{f}')
shutil.copy2(Path(__file__).parent/'README.md',out/'README.md')
# Static verification only. Libraries provided by Android NDK are not shipped.
import re
libs=list(out.rglob('*.so'));names={x.name for x in libs}
system={'libc.so','libm.so','libdl.so','liblog.so','libandroid.so','libz.so','libgcc.so','libstdc++.so'}
errors=[]; records=[]
for f in sorted(libs):
    t=subprocess.check_output([str(a.readelf.absolute()),'-h','-l','-d',str(f)],text=True)
    aligns=[int(x.split()[-1],16) for x in t.splitlines() if x.strip().startswith('LOAD ')]
    needed=re.findall(r'\(NEEDED\).*?\[(.*?)\]',t)
    if 'AArch64' not in t or not aligns or min(aligns)<16384: errors.append(f'{f.relative_to(out)} invalid ELF alignment/arch')
    missing=set(needed)-names-system
    if missing:errors.append(f'{f.relative_to(out)} missing {sorted(missing)}')
    records.append({'path':str(f.relative_to(out)),'min_load_alignment':min(aligns,default=0),'needed':needed})
(out/'elf-audit.json').write_text(json.dumps({'libraries':records,'errors':errors},indent=2)+'\n')
manifest={str(x.relative_to(out)):hashlib.file_digest(x.open('rb'),'sha256').hexdigest() for x in sorted(out.rglob('*')) if x.is_file()}
(out/'SHA256SUMS.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(f'{len(libs)} shared libraries scanned, {len(errors)} unresolved static errors, {len(manifest)} files hashed')
for err in errors:print(err)
if errors:raise SystemExit(1)
