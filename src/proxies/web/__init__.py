from .app import create_app

__all__ = ["create_app"]

import mimetypes

# En Windows el tipo sale del registro y otro programa puede haberlo cambiado: la interfaz no cargaría.
for extension in (".js", ".mjs"):
    mimetypes.add_type("text/javascript", extension)
mimetypes.add_type("text/css", ".css")
