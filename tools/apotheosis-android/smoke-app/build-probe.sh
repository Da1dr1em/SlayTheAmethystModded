#!/usr/bin/env bash
# Rebuild the smoke APK from checked runtime-stage output. Does not include a signing key.
set -euo pipefail
if [[ $# != 5 ]]; then echo 'usage: build-probe.sh RUNTIME_STAGE ECJ_JAR ANDROID_JAR BUILD_TOOLS OUTPUT_DIR' >&2; exit 2; fi
STAGE=$(realpath "$1"); ECJ=$(realpath "$2"); PLATFORM=$(realpath "$3"); SDK=$(realpath "$4"); mkdir -p "$5"; OUT=$(realpath "$5"); APP=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$OUT/classes" "$OUT/dex"
(cd "$STAGE/runtime" && zip -q -r "$OUT/runtime.zip" .)
java -jar "$ECJ" -source 1.8 -target 1.8 -bootclasspath "$PLATFORM" -d "$OUT/classes" "$APP/src/io/stamethyst/apotheosis/probe/MainActivity.java"
mapfile -t classes < <(find "$OUT/classes" -name '*.class')
"$SDK/d8" --min-api 26 --lib "$PLATFORM" --output "$OUT/dex" "${classes[@]}"
"$SDK/aapt2" link -I "$PLATFORM" --manifest "$APP/AndroidManifest.xml" --min-sdk-version 26 --target-sdk-version 35 -o "$OUT/unsigned.apk"
python3 - "$OUT" "$STAGE" <<'PY'
import zipfile,pathlib,sys
p=pathlib.Path(sys.argv[1]);stage=pathlib.Path(sys.argv[2])
with zipfile.ZipFile(p/'unsigned.apk','a') as z:
    z.write(p/'dex/classes.dex','classes.dex',compress_type=zipfile.ZIP_DEFLATED)
    z.write(p/'runtime.zip','assets/runtime.zip',compress_type=zipfile.ZIP_STORED)
    for x in stage.glob('Apotheosis-*'): z.write(x,'assets/licenses/'+x.name,compress_type=zipfile.ZIP_DEFLATED)
    for f in (stage/'jniLibs'/'arm64-v8a').glob('*.so'):z.write(f,'lib/arm64-v8a/'+f.name,compress_type=zipfile.ZIP_STORED)
PY
"$SDK/zipalign" -P 16 -f 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
printf 'Unsigned aligned APK at %s. Sign with a locally managed test certificate, and verify with apksigner and zipalign. Include all dependency notices for distribution.\n' "$OUT/aligned.apk"
