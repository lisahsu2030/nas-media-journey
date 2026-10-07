"""Read existing adjacent artwork without fetching or changing media files."""
from pathlib import Path

def locate(root,media_path,wide=False):
    root=Path(root).resolve();media=(root/media_path).resolve()
    if root not in media.parents:raise ValueError('媒体路径无效')
    stems=['backdrop','fanart','landscape'] if wide else []
    stems += [media.stem,'poster','folder','cover']
    for stem in stems:
        for ext,mime in (('.jpg','image/jpeg'),('.jpeg','image/jpeg'),('.png','image/png'),('.webp','image/webp')):
            p=media.parent/(stem+ext)
            if not p.is_symlink() and p.is_file() and 0<p.stat().st_size<=10*1024*1024:return p,mime
    return None
