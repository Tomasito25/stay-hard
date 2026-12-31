#!/usr/bin/env bash
# Crea la app del móvil con las herramientas de Android, sin Gradle ni descargas:
#   android/build.sh            → ~/.local/share/focus/stayhard.apk (y se baja en <tu dirección>/panel/stayhard.apk)
#   android/build.sh URL SALIDA → contra otra dirección (para probarla)
# La dirección de este ordenador y la firma van fuera del repositorio.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
data="${XDG_DATA_HOME:-$HOME/.local/share}/focus"
sdk="${ANDROID_HOME:-$HOME/Android/Sdk}"
tools="$(ls -d "$sdk"/build-tools/* | sort -V | tail -1)"
platform="$(ls -d "$sdk"/platforms/android-* | sort -V | tail -1)/android.jar"

url="${1:-}"
if [ -z "$url" ]; then
    host="$(cd "$repo" && python3 -c 'from focus import tailnet; print((tailnet.owner() or [""])[0])')"
    [ -n "$host" ] || { echo "Tailscale no está en marcha: no sé qué dirección ponerle a la app." >&2; exit 1; }
    url="https://$host"
fi
out="${2:-$data/stayhard.apk}"
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$repo/focus/__init__.py")"
# Android solo deja actualizar a un número mayor: 1.2.3 → 10203
code="$(echo "$version" | awk -F. '{ print $1 * 10000 + $2 * 100 + $3 }')"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work"/{gen/app/stayhard,classes,test,dex}
cp -r "$here/res" "$work/res"
mkdir -p "$work/res/drawable-nodpi"
cp "$repo/focus/panel/icono-512-redondo.png" "$work/res/drawable-nodpi/icono.png"
cp "$here/AndroidManifest.xml" "$work/AndroidManifest.xml"
# Solo en las pruebas, contra http://…; la de verdad va siempre cifrada.
case "$url" in http://*) sed -i 's/usesCleartextTraffic="false"/usesCleartextTraffic="true"/' "$work/AndroidManifest.xml" ;; esac
cat > "$work/gen/app/stayhard/Config.java" <<JAVA
package app.stayhard;

final class Config {
    static final String URL = "$url";
}
JAVA

javac --release 17 -d "$work/test" "$here"/src/app/stayhard/{Usage,Rules,Agenda}.java "$here"/test/app/stayhard/SelfTest.java
java -cp "$work/test" app.stayhard.SelfTest

"$tools/aapt2" compile --dir "$work/res" -o "$work/res.zip"
"$tools/aapt2" link -o "$work/base.apk" -I "$platform" --manifest "$work/AndroidManifest.xml" --java "$work/gen" \
    --min-sdk-version 29 --target-sdk-version 34 --version-code "$code" --version-name "$version" "$work/res.zip"
javac --release 17 -Xlint:all,-options -classpath "$platform" -d "$work/classes" "$here"/src/app/stayhard/*.java "$work"/gen/app/stayhard/*.java
find "$work/classes" -name '*.class' -print0 | xargs -0 "$tools/d8" --release --min-api 29 --lib "$platform" --output "$work/dex"
(cd "$work/dex" && zip -q "$work/base.apk" classes.dex)
"$tools/zipalign" -f 4 "$work/base.apk" "$work/aligned.apk"

# La firma: sin ella Android no deja actualizar la app sin desinstalarla antes. Se crea una vez.
mkdir -p "$data"
key="$data/android-firma.jks"
if [ ! -f "$key" ]; then
    (umask 077 && head -c 24 /dev/urandom | base64 > "$key.clave" && keytool -genkeypair -keystore "$key" -storepass:file "$key.clave" \
        -alias stayhard -keyalg RSA -keysize 3072 -validity 20000 -dname "CN=Stay Hard" 2> /dev/null)
fi
"$tools/apksigner" sign --ks "$key" --ks-pass "file:$key.clave" --out "$work/stayhard.apk" "$work/aligned.apk"
"$tools/apksigner" verify "$work/stayhard.apk"
install -m 600 "$work/stayhard.apk" "$out"
echo "Lista: $out (versión $version, $(stat -c %s "$out" | numfmt --to=iec))"
