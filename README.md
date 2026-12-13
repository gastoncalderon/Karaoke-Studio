# Karaoke Studio

Programa para Windows que corre en tu PC: toma una canción, separa la voz del instrumental,
busca la letra (LRCLIB), la sincroniza palabra por palabra con Whisper, te deja editarla y
exporta un video de karaoke (letra sobre color liso o una imagen tuya).

## 1. Compilar el .exe en GitHub

1. Creá un repositorio en GitHub y subí **todo el contenido de esta carpeta** (con `.github/`).
2. Entrá a **Actions → Compilar Karaoke Studio (Windows) → Run workflow**.
3. Cuando termine (unos 15–30 min), abrí la ejecución y descargá el artefacto **KaraokeStudio-windows**.
   - Alternativa: subí una etiqueta `v1.0.0` y el `.zip` queda en la sección **Releases**.
4. Descomprimí el `.zip` y abrí `KaraokeStudio.exe`.

Si el paso "Prueba rápida" del workflow sale en amarillo/rojo, copiá el error del log y pasámelo:
significa que a PyInstaller le faltó incluir algún módulo y se arregla con una línea.

**Plan B sin compilar:** instalá Python 3.11 y ejecutá `Iniciar_desde_codigo.bat`.

## 2. Usarlo

1. Abrí `KaraokeStudio.exe`. Se abre una ventana negra (no la cierres) y tu navegador.
2. **Nueva canción**: elegí un archivo, un link de YouTube, o subí tus propios stems.
3. Esperá el procesado. Mientras tanto podés agregar más canciones: se hacen de a una (cola).
4. **Editor**: corregí el texto, ajustá tiempos, o usá «Modo marcar» (Espacio) para sincronizar a mano.
5. **Exportar**: elegí fondo, fuente y colores, y generá el `.mp4`.

### Si ya tenés los stems
En «Nueva canción» → «Ya tengo los stems» subí el instrumental (y, si querés, la voz sola).
Se saltea la separación; con la voz sola la sincronización queda mejor.

## 3. Primera vez y tiempos (PC sin GPU)

- La primera vez se descargan los modelos: Whisper `large-v3-turbo` (~1,6 GB) y el separador (~60 MB).
- Tiempos orientativos por canción de 4 min en un A10-7850K: separación 5–15 min; Whisper unos
  5–15 min con `large-v3-turbo` (con `small` es bastante menos). Si LRCLIB ya tiene la letra,
  Whisper solo sirve para afinar los tiempos: podés elegir `small` en «Opciones avanzadas».
- Cada canción se procesa una sola vez; queda guardada.
- Los datos están en `%LOCALAPPDATA%\KaraokeStudio` (canciones y modelos).

## 4. Problemas conocidos

- **Windows SmartScreen / antivirus**: el `.exe` no está firmado. «Más información → Ejecutar de todas formas».
- **Se cierra sin avisar al procesar**: puede ser una librería que exija instrucciones AVX2 (tu CPU
  no las tiene). Avisame con el texto de la ventana negra.
- **YouTube falla**: yt-dlp cambia seguido. Recompilar en GitHub trae la última versión. Si falla
  igual, bajá el audio por otro lado y subilo como archivo.
- **Letra incorrecta o desfasada**: usá «Buscar o pegar letra» y el editor.
