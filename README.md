# Reels Clip Studio

[![Pruebas](https://github.com/WanDex06/Reels-Clip-Studio/actions/workflows/pruebas.yml/badge.svg)](https://github.com/WanDex06/Reels-Clip-Studio/actions/workflows/pruebas.yml)
[![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](LICENSE)

App de Windows que convierte videos largos en clips listos para Reels, TikTok y Shorts. Encuentra los momentos con más ruido, los recorta en vertical u horizontal y los exporta. Todo se procesa en tu PC.

![Pantalla de edición de clips](docs/clips-claro.png)

## Funciones

- Carga un archivo de tu PC o un link de YouTube, Twitch, Kick, X, Instagram y otros sitios.
- Propone clips donde el audio sube (gritos, risas) o repartidos por igual.
- Formato vertical 9:16 u horizontal 16:9, recortado o con fondo borroso.
- Muestra las zonas que Reels tapa con sus botones.
- Añade subtítulos desde un archivo `.srt`.
- Iguala el volumen de todos los clips.
- Descarga solo un tramo de los videos de varias horas.
- Modo claro y oscuro.

![Pantalla inicial en modo oscuro](docs/inicio-oscuro.png)

## Instalar

1. Descarga `ReelsClipStudio-Setup.exe` desde [Releases](https://github.com/WanDex06/Reels-Clip-Studio/releases/latest).
2. Ábrelo y sigue los pasos. No pide permisos de administrador.
3. Abre **Reels Clip Studio** desde el menú Inicio.

Requiere Windows 10 (1809) u 11 de 64 bits y [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/), que Windows 11 ya trae. FFmpeg y yt-dlp vienen incluidos.

> [!NOTE]
> El instalador no tiene firma digital, así que Windows puede mostrar «Windows protegió su PC». Toca **Más información** y luego **Ejecutar de todas formas**.

## Usar

1. **Video:** pega un link o arrastra un archivo.
2. **Clips:** toca **Proponer clips**, ajusta los tiempos y arrastra la vista previa para mover el encuadre.
3. **Exportar:** toca **Crear clips**. Se guardan en `Videos\ReelsClipStudio`.

| Problema | Solución |
|---|---|
| Un link deja de funcionar | En la pantalla Video, toca **Actualizar** en Descargador |
| El sitio pide iniciar sesión | La app no usa tus cuentas: descarga el video aparte y arrástralo |
| YouTube falla a ratos | Espera unos minutos y prueba otra vez |

### Límites

- Clips de 3 a 180 segundos, hasta 30 por video.
- Descarga hasta 1080p. No graba directos en vivo.
- Salida 1080x1920 o 1920x1080, 30 fps, H.264 y AAC, a -14 LUFS.

## Desarrollo

Necesitas Python 3.10 o posterior y FFmpeg (`winget install Gyan.FFmpeg`).

```powershell
git clone https://github.com/WanDex06/Reels-Clip-Studio.git
cd Reels-Clip-Studio
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python src\app.py
```

Desde el código, la app se abre en el navegador. La ventana propia es de la versión instalada.

Para ejecutar las pruebas, que no usan internet:

```powershell
.venv\Scripts\python src\app.py --self-test
```

### Crear el instalador

Necesitas Python 3.12, FFmpeg e Inno Setup 6 (`winget install JRSoftware.InnoSetup`).

```powershell
powershell -ExecutionPolicy Bypass -File instalador\construir.ps1
```

El resultado queda en `dist\ReelsClipStudio-Setup.exe`. Con `-Rapido` comprime menos y tarda menos.

### Estructura

| Ruta | Contenido |
|---|---|
| `src/app.py` | Ventana de escritorio y servidor local |
| `src/engine.py` | Descarga, análisis de audio y render |
| `src/index.html` | Interfaz |
| `src/selftest.py` | Pruebas |
| `instalador/` | Icono, script de compilación e instalador |

## Privacidad

El servidor interno solo escucha en `127.0.0.1`. La app no envía tus videos a ningún sitio. Se conecta a internet para descargar los links que pegas y para actualizar el descargador.

## Uso responsable

Usa videos propios o con permiso de su autor, y respeta las condiciones de cada sitio.

## Contribuir

Lee [CONTRIBUTING.md](CONTRIBUTING.md). Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md).

## Licencia

El código usa la licencia [MIT](LICENSE). El instalador incluye programas con sus propias licencias: consulta [AVISOS_DE_TERCEROS.md](AVISOS_DE_TERCEROS.md).
