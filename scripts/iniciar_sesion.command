#!/bin/bash
# Abre Chrome con el perfil del bot para iniciar sesión en TikTok a mano (para el bot mientras tanto).
# Si se abre desde la carpeta original (p. ej. Descargas), el instalador se fue a la copia segura y aquí no hay
# .venv: se recurre a uv, como desinstalar.command (auditoría #27). Iniciar sesión solo usa la carpeta de datos y el
# servicio del bot, así que da igual desde qué copia de la carpeta se abra.
cd "$(dirname "$0")/.." || exit 1
export PATH="$HOME/.local/bin:$PATH"
codigo=0
if [ -x ".venv/bin/python" ]; then
  ".venv/bin/python" -m bot iniciar-sesion || codigo=$?
elif command -v uv >/dev/null 2>&1; then
  uv run --frozen --no-dev python -m bot iniciar-sesion || codigo=$?
else
  echo "El bot aún no está instalado en esta computadora: abre primero MAC/INSTALAR."
  codigo=1
fi
echo
read -n 1 -s -r -p "Pulsa cualquier tecla para cerrar esta ventana..."
exit "$codigo"
