# Contribuir

1. Abre un *issue* antes de empezar un cambio grande.
2. Crea una rama desde `main`.
3. Prepara el entorno como indica el [README](README.md#desarrollo).
4. Ejecuta `python src\app.py --self-test`. Todas las pruebas deben pasar.
5. Si cambias la interfaz, revísala a 480, 760 y 1360 px de ancho, en claro y en oscuro.
6. Anota el cambio en `CHANGELOG.md` y abre un *pull request*.

No subas videos, ejecutables ni las carpetas `build` y `dist`.

## Publicar una versión

1. Cambia `Version` en `instalador/instalador.iss` y completa `CHANGELOG.md`.
2. Ejecuta `instalador\construir.ps1`.
3. Crea una *release* con la etiqueta `vX.Y.Z` y adjunta `dist\ReelsClipStudio-Setup.exe`. El archivo supera los 100 MB que GitHub admite dentro del repositorio, así que solo puede ir ahí.
