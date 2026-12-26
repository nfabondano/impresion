#!/usr/bin/env bash
# Abre Impresión y, antes, instala la última versión publicada si hay una nueva.
# Sin red o si algo falla, abre la que ya funciona. Las cartas y proyectos no se tocan.
# Instalar: packaging/linux-lanzador.sh --instalar [CARPETA_DE_DATOS]
set -euo pipefail

REPO=https://github.com/nfabondano/impresion
BASE=${XDG_DATA_HOME:-$HOME/.local/share}/impresion-app
PATH=$HOME/.local/bin:$PATH
unset VIRTUAL_ENV

app() { echo "$BASE/$1/.venv/bin/impresion"; }

latest() {
  # La página «latest» redirige a la etiqueta. No usa cuenta ni la API.
  local url
  url=$(curl -fsS --max-time 4 -o /dev/null -w '%{redirect_url}' "$REPO/releases/latest") || return 1
  [[ ${url##*/} =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] && echo "${url##*/}"
}

update() {
  local tag current="" old
  tag=$(latest) || return 0
  [[ -L $BASE/actual ]] && current=$(readlink "$BASE/actual")
  [[ $tag == "$current" ]] && return 0
  # Solo hacia adelante: una etiqueta anterior no reemplaza a la instalada.
  [[ $(printf '%s\n' "$current" "$tag" | sort -V | tail -1) == "$tag" ]] || return 0
  command -v notify-send >/dev/null && notify-send -a Impresión -i impresion "Actualizando Impresión" "Versión ${tag#v}. Se abre en unos segundos." || true
  rm -rf "${BASE:?}/$tag"
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$tag" "$REPO.git" "$BASE/$tag"
  uv sync -q --frozen --no-dev --no-editable --project "$BASE/$tag"
  [[ $("$(app "$tag")" --version) == *"${tag#v}" ]]
  ln -sfn "$tag" "$BASE/.nuevo" && mv -T "$BASE/.nuevo" "$BASE/actual"
  # Se conserva la anterior por si hay que volver.
  for old in "$BASE"/v*; do
    [[ ${old##*/} == "$tag" || ${old##*/} == "$current" ]] || rm -rf "$old"
  done
}

safely_update() {
  mkdir -p "$BASE"
  exec 9>"$BASE/actualizar.lock"
  flock -n 9 || return 0
  timeout 180 "$0" --solo-actualizar >>"$BASE/actualizar.log" 2>&1 9>&- || echo "$(date -Is) no se pudo actualizar" >>"$BASE/actualizar.log"
  exec 9>&-
}

case ${1:-} in
  --solo-actualizar)
    update
    exit
    ;;
  --instalar)
    mkdir -p "$BASE" "$HOME/.local/bin"
    [[ -z ${2:-} ]] || realpath "$2" >"$BASE/datos"
    update
    install -m 755 "$0" "$HOME/.local/bin/impresion"
    entries=${XDG_DATA_HOME:-$HOME/.local/share}/applications
    "$(app actual)" --desktop "$entries"
    sed -i -E "s|^Exec=\"[^\"]*\" --data \"[^\"]*\"|Exec=\"$HOME/.local/bin/impresion\"|" "$entries/impresion.desktop"
    exit
    ;;
esac

[[ -s $BASE/datos ]] && export IMPRESION_DATOS=${IMPRESION_DATOS:-$(<"$BASE/datos")}
# Los comandos de terminal responden ya; solo se actualiza al abrir la ventana.
[[ ${1:-} == agente || " $* " == *" --version "* || " $* " == *" --help "* ]] || safely_update
exec "$(app actual)" "$@"
