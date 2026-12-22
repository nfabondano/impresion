from pathlib import Path

from proxies.store import ImageStore, ProjectRepo


def stores(root: Path) -> tuple[ImageStore, ProjectRepo]:
    images = ImageStore(root)
    if not (root / "images").exists():
        images.images_dir = root / "imagenes"
    repo = ProjectRepo(root)
    if not (root / "projects").exists():
        repo.dir = root / "proyectos"
    return images, repo
