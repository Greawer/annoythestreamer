import base64
import binascii
import hashlib
import http.client
import ipaddress
import io
import mimetypes
import os
import re
import socket
import tempfile
import urllib.parse
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from archive_gallery import archive_thumbnail_name, open_archive_thumbnail
import meme_render


MAX_IMAGEMEME_IMAGE_BYTES = 16 * 1024 * 1024
MAX_IMAGEMEME_IMAGE_PIXELS = 40_000_000
_DATA_URI = re.compile(
    r'^data:image/(?:jpeg|png|gif|webp|bmp);base64,([A-Za-z0-9+/]*={0,2})$',
    re.IGNORECASE,
)
_HISTORICAL_DATA_URI = re.compile(
    r'^data:(image/[a-z0-9.+-]+);base64,([A-Za-z0-9+/]*={0,2})$',
    re.IGNORECASE,
)
_ARCHIVE_ID = re.compile(r'^[0-9a-f]{64}$')
MEME_ARCHIVE_SIZE = (800, 600)
_IMAGE_FORMAT_MIME = {
    'JPEG': ('image/jpeg', 'jpg'),
    'PNG': ('image/png', 'png'),
    'GIF': ('image/gif', 'gif'),
    'WEBP': ('image/webp', 'webp'),
    'BMP': ('image/bmp', 'bmp'),
    'AVIF': ('image/avif', 'avif'),
}
_ARCHIVE_IMAGE_MIME_EXTENSIONS = {
    'image/jpeg': 'jpg',
    'image/png': 'png',
    'image/gif': 'gif',
    'image/webp': 'webp',
    'image/bmp': 'bmp',
    'image/avif': 'avif',
    'image/svg+xml': 'svg',
}


class ImageMemeDownloadError(ValueError):
    pass


class PreparedImageMeme:
    """A normalised 800 x 600 base image: a JPEG, or a looping GIF for animations."""

    def __init__(self, content, active_url, extension='jpg'):
        self.content = content
        self.active_url = active_url
        self.extension = extension
        self.mimetype = 'image/gif' if extension == 'gif' else 'image/jpeg'


def normalize_imagememe_public_path(relative_path):
    legacy_prefix = 'img/meme/normalmeme/'
    if not relative_path.startswith(legacy_prefix):
        return relative_path
    suffix = relative_path[len(legacy_prefix):]
    legacy_filenames = {
        'normalmeme-template.avif': 'imagememe-template.avif',
        'normalmeme-template-placeholder.png': 'imagememe-template-placeholder.png',
    }
    suffix = legacy_filenames.get(suffix, suffix)
    return f'img/meme/imagememe/{suffix}'


def imagememe_image_digest(image):
    value = image if isinstance(image, str) else ''
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _request_id_hex(request_id):
    try:
        parsed = uuid.UUID(request_id)
    except (AttributeError, TypeError, ValueError) as error:
        raise ValueError('A valid Image Meme request ID is required') from error
    if str(parsed) != request_id:
        raise ValueError('A valid Image Meme request ID is required')
    return parsed.hex


def _read_image_source(image, public_dir):
    if not isinstance(image, str):
        raise ValueError('Choose a valid image or image URL')
    if len(image) > (MAX_IMAGEMEME_IMAGE_BYTES * 4 // 3) + 4096:
        raise ValueError('Images must be no larger than 16 MB')

    data_match = _DATA_URI.fullmatch(image)
    if data_match:
        try:
            content = base64.b64decode(data_match.group(1), validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError('The selected image is not valid base64 data') from error
        if len(content) > MAX_IMAGEMEME_IMAGE_BYTES:
            raise ValueError('Images must be no larger than 16 MB')
        return content

    parsed = urllib.parse.urlsplit(image)
    if parsed.scheme.lower() in {'http', 'https'}:
        return _download_public_image(image)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith('/img/'):
        raise ValueError('Choose a valid image or image URL')

    relative_path = urllib.parse.unquote(parsed.path).lstrip('/')
    relative_path = normalize_imagememe_public_path(relative_path)
    public_root = Path(public_dir).resolve()
    source_path = public_root / relative_path
    try:
        resolved_path = source_path.resolve(strict=True)
        try:
            common_path = os.path.commonpath((str(public_root), str(resolved_path)))
        except ValueError as error:
            raise ValueError('The image path is not available') from error
        if common_path != str(public_root):
            raise ValueError('The image path is not available')
        if not resolved_path.is_file() or resolved_path.stat().st_size > MAX_IMAGEMEME_IMAGE_BYTES:
            raise ValueError('Images must be valid files no larger than 16 MB')
        return resolved_path.read_bytes()
    except (OSError, ValueError) as error:
        if isinstance(error, ValueError) and (
            str(error) == 'The image path is not available'
            or isinstance(error.__cause__, ValueError)
        ):
            raise
        raise ValueError('The local image could not be read') from error


def _download_public_image(source_url, include_content_type=False, timeout=10):
    for _ in range(6):
        try:
            parsed = urllib.parse.urlsplit(source_url)
            port = parsed.port
        except ValueError as error:
            raise ValueError('Enter a valid image URL') from error
        scheme = parsed.scheme.lower()
        default_port = 443 if scheme == 'https' else 80
        if (
            scheme not in {'http', 'https'}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or port not in (None, default_port)
        ):
            raise ValueError('Image URLs must use HTTP or HTTPS without credentials or a custom port')

        try:
            addresses = socket.getaddrinfo(parsed.hostname, default_port, type=socket.SOCK_STREAM)
        except (OSError, ValueError) as error:
            raise ImageMemeDownloadError('The image URL host could not be resolved') from error
        if not addresses or any(
            not ipaddress.ip_address(address[4][0]).is_global
            for address in addresses
        ):
            raise ValueError('Image URLs must resolve only to public addresses')
        addresses = sorted(addresses, key=lambda address: address[0] != socket.AF_INET)

        def connect(connection, secure):
            last_error = None
            for family, socket_type, protocol, _, address in addresses:
                image_socket = socket.socket(family, socket_type, protocol)
                try:
                    image_socket.settimeout(timeout)
                    image_socket.connect(address)
                    if secure:
                        image_socket = connection._context.wrap_socket(
                            image_socket,
                            server_hostname=parsed.hostname,
                        )
                    connection.sock = image_socket
                    return
                except OSError as error:
                    image_socket.close()
                    last_error = error
            if last_error:
                raise last_error
            raise OSError('The image URL host has no usable address')

        if scheme == 'https':
            class PinnedHTTPSConnection(http.client.HTTPSConnection):
                def connect(self):
                    connect(self, True)

            connection = PinnedHTTPSConnection(parsed.hostname, port=default_port, timeout=timeout)
        else:
            class PinnedHTTPConnection(http.client.HTTPConnection):
                def connect(self):
                    connect(self, False)

            connection = PinnedHTTPConnection(parsed.hostname, port=default_port, timeout=timeout)

        request_path = f'/{parsed.path.lstrip("/")}' if parsed.path else '/'
        if parsed.query:
            request_path = f'{request_path}?{parsed.query}'
        headers = {
            'User-Agent': 'AnnoyTheStreamer-Image Meme/1.0',
            'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
        }
        hostname = parsed.hostname.lower().rstrip('.')
        if hostname == 'gelbooru.com' or hostname.endswith('.gelbooru.com'):
            headers['Referer'] = 'https://gelbooru.com/'
        redirected_url = None
        try:
            connection.request(
                'GET',
                request_path,
                headers=headers,
            )
            with connection.getresponse() as response:
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.getheader('Location')
                    if not location:
                        raise ImageMemeDownloadError('The image URL returned an invalid redirect')
                    redirected_url = urllib.parse.urljoin(source_url, location)
                elif response.status != 200:
                    raise ImageMemeDownloadError('The image URL did not return a successful response')
                else:
                    content_type = response.getheader('Content-Type', '').split(';', 1)[0].strip().lower()
                    content = response.read(MAX_IMAGEMEME_IMAGE_BYTES + 1)
        except TimeoutError as error:
            raise ImageMemeDownloadError('The image URL timed out while downloading') from error
        except (http.client.HTTPException, OSError) as error:
            raise ImageMemeDownloadError('The image URL could not be downloaded') from error
        finally:
            connection.close()
        if redirected_url:
            source_url = redirected_url
            continue
        if len(content) > MAX_IMAGEMEME_IMAGE_BYTES:
            raise ValueError('Images must be no larger than 16 MB')
        return (content, content_type) if include_content_type else content
    raise ImageMemeDownloadError('The image URL redirected too many times')


def read_historical_imagememe_source(image, public_dir, timeout=10):
    if not isinstance(image, str) or len(image) > (MAX_IMAGEMEME_IMAGE_BYTES * 4 // 3) + 4096:
        raise ValueError('The historical image source is invalid or too large')

    data_match = _HISTORICAL_DATA_URI.fullmatch(image)
    if data_match:
        try:
            content = base64.b64decode(data_match.group(2), validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError('The historical image source is invalid') from error
        content_type = data_match.group(1).lower()
        source_path = ''
    else:
        parsed = urllib.parse.urlsplit(image)
        if parsed.scheme.lower() in {'http', 'https'}:
            content, content_type = _download_public_image(image, include_content_type=True, timeout=timeout)
            source_path = parsed.path
        else:
            content = _read_image_source(image, public_dir)
            content_type = ''
            source_path = parsed.path

    if not content or len(content) > MAX_IMAGEMEME_IMAGE_BYTES:
        raise ValueError('The historical image source is invalid or too large')

    content_type = content_type.split(';', 1)[0].strip().lower()
    if content_type == 'image/jpg':
        content_type = 'image/jpeg'
    if not content_type.startswith('image/'):
        source_extension = Path(urllib.parse.unquote(source_path)).suffix.lower()
        content_type = {
            '.avif': 'image/avif',
            '.svg': 'image/svg+xml',
        }.get(source_extension) or mimetypes.guess_type(source_path)[0] or content_type

    try:
        with Image.open(io.BytesIO(content)) as source_image:
            image_format = (source_image.format or '').upper()
            width, height = source_image.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGEMEME_IMAGE_PIXELS:
                raise ValueError('The historical image dimensions are too large')
            known_format = _IMAGE_FORMAT_MIME.get(image_format)
            if known_format:
                source_image.seek(0)
                source_image.load()
                return content, known_format[0], known_format[1]
            source_image.seek(0)
            source_image.load()
            rendered = source_image.convert(
                'RGBA' if 'A' in source_image.getbands() else 'RGB',
            )
            output = io.BytesIO()
            rendered.save(output, format='PNG')
            return output.getvalue(), 'image/png', 'png'
    except (OSError, Image.DecompressionBombError):
        if content_type == 'image/avif' and (
            b'ftypavif' in content[:32] or b'ftypavis' in content[:32]
        ):
            return content, 'image/avif', 'avif'
        if content_type == 'image/svg+xml' and b'<svg' in content[:4096].lower():
            return content, 'image/svg+xml', 'svg'
        raise ValueError('The historical source is not a supported image')


def _encode_jpeg(content):
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in {'JPEG', 'PNG', 'GIF', 'WEBP', 'BMP'}:
                raise ValueError('Choose a JPEG, PNG, GIF, WebP, or BMP image')
            image = ImageOps.exif_transpose(image)
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGEMEME_IMAGE_PIXELS:
                raise ValueError('The image dimensions are too large')
            image.seek(0)
            image.load()
            rgba = image.convert('RGBA').resize(
                (800, 600),
                Image.Resampling.LANCZOS,
            )
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The selected file is not a valid supported image') from error

    background = Image.new('RGBA', (800, 600), (0, 0, 0, 255))
    background.alpha_composite(rgba)
    output = io.BytesIO()
    background.convert('RGB').save(output, format='JPEG', quality=90)
    return output.getvalue()


def _empty_meme_jpeg():
    image = Image.new('RGB', (800, 600))
    draw = ImageDraw.Draw(image)
    for y in range(600):
        shade = 51 + (51 * y // 599)
        draw.line((0, y, 799, y), fill=(shade, shade, shade))
    output = io.BytesIO()
    image.save(output, format='JPEG', quality=90)
    return output.getvalue()


def _animated_gif(source):
    """Return a normalised looping GIF if ``source`` is animated, else None."""
    try:
        with Image.open(io.BytesIO(source)) as probe:
            if probe.format not in {'GIF', 'PNG', 'WEBP'} or getattr(probe, 'n_frames', 1) < 2:
                return None
    except (OSError, Image.DecompressionBombError):
        return None
    try:
        return meme_render.normalize_animated_base(source)
    except meme_render.MemeRenderError as error:
        raise ValueError(str(error)) from error


def prepare_imagememe_image(image, request_id, public_dir):
    request_hex = _request_id_hex(request_id)
    if image:
        source = _read_image_source(image, public_dir)
        gif_bytes = _animated_gif(source)
        if gif_bytes is not None:
            content, extension = gif_bytes, 'gif'
        else:
            content, extension = _encode_jpeg(source), 'jpg'
        active_url = f'/img/meme/imagememe/base/{request_hex}.{extension}'
    else:
        content, extension = _empty_meme_jpeg(), 'jpg'
        active_url = None
    return PreparedImageMeme(content, active_url, extension)


def render_facememe_transparent(toptext, bottomtext):
    """The Face Meme caption as a transparent 800 x 600 PNG, drawn by the server."""
    try:
        overlay = meme_render.render_overlay(toptext, bottomtext)
    except meme_render.MemeRenderError as error:
        raise ValueError(str(error)) from error
    output = io.BytesIO()
    overlay.save(output, format='PNG')
    return output.getvalue()


def render_imagememe_archive(source_bytes, toptext, bottomtext):
    """Render the finished Image Meme on the server: ``(bytes, 'png' | 'gif')``."""
    try:
        return meme_render.render_archive(source_bytes, toptext, bottomtext)
    except meme_render.MemeRenderError as error:
        raise ValueError(str(error)) from error


def _ensure_directory(path):
    path = Path(path).absolute()
    path.mkdir(parents=True, exist_ok=True)
    if path.resolve() != path:
        raise ValueError('The Image Meme storage directory must not be a symbolic link')
    return path


def _create_managed_file(path, content):
    created = False
    try:
        with path.open('xb') as output:
            created = True
            output.write(content)
        return True
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != content:
            raise ValueError('A Image Meme storage file already exists')
        return False
    except OSError as error:
        if created:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as cleanup_error:
                raise ValueError(
                    'A partial Image Meme image could not be removed'
                ) from cleanup_error
        raise ValueError('Image Meme image could not be stored') from error


def store_archive_thumbnail(content, archive_dir, filename):
    thumbnail_name = archive_thumbnail_name(filename)
    if not isinstance(content, bytes) or not content or len(content) > 8 * 1024 * 1024:
        raise ValueError('The archive image is invalid or too large')
    fingerprint = f'ats-thumbnail-v1:{hashlib.sha256(content).hexdigest()}'.encode('ascii')
    thumbnail_dir = _ensure_directory(Path(archive_dir) / 'thumbnail')

    def existing_matches():
        try:
            with open_archive_thumbnail(archive_dir, filename) as existing:
                with Image.open(existing) as image:
                    if image.format != 'WEBP' or image.size != (320, 240) or image.info.get('xmp') != fingerprint:
                        raise ValueError('An existing archive thumbnail conflicts with its original')
                    image.load()
            return True
        except FileNotFoundError:
            return False
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError('The existing archive thumbnail could not be read') from error

    if existing_matches():
        return False
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in {'PNG', 'GIF'} or image.size != MEME_ARCHIVE_SIZE:
                raise ValueError('The archive image is not a valid 800 x 600 PNG or GIF')
            image.seek(0)
            image.load()
            if image.format == 'GIF':
                image = image.convert('RGB')  # first frame; PNG keeps any transparency
            image.thumbnail((320, 240), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format='WEBP', quality=80, method=4, xmp=fingerprint)
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The archive thumbnail could not be generated') from error

    descriptor, temporary_name = tempfile.mkstemp(prefix='.thumbnail-', dir=thumbnail_dir)
    try:
        with os.fdopen(descriptor, 'wb') as temporary:
            temporary.write(output.getvalue())
        try:
            os.link(temporary_name, thumbnail_dir / thumbnail_name)
        except FileExistsError:
            if not existing_matches():
                raise ValueError('The archive thumbnail could not be published')
            return False
    finally:
        os.unlink(temporary_name)
    return True


def create_active_imagememe_image(prepared, request_id, public_dir):
    if prepared.active_url is None:
        return False
    filename = f'{_request_id_hex(request_id)}.{prepared.extension}'
    base_dir = _ensure_directory(
        Path(public_dir) / 'img' / 'meme' / 'imagememe' / 'base'
    )
    created = _create_managed_file(base_dir / filename, prepared.content)
    return created


def imagememe_archive_id(user_id, request_id):
    request_id_hex = _request_id_hex(request_id)
    return hashlib.sha256(
        f'normalmeme:{user_id}:{request_id_hex}'.encode('utf-8')
    ).hexdigest()


def facememe_archive_id(user_id, request_id):
    request_id_hex = _request_id_hex(request_id)
    return hashlib.sha256(
        f'facememe:{user_id}:{request_id_hex}'.encode('utf-8')
    ).hexdigest()


def facememe_composite_archive_id(archive_id):
    if not isinstance(archive_id, str) or not _ARCHIVE_ID.fullmatch(archive_id):
        raise ValueError('A valid Facememe archive ID is required')
    return hashlib.sha256(f'facememe-face:{archive_id}'.encode('utf-8')).hexdigest()


def encode_imagememe_archive(content):
    if not isinstance(content, bytes) or not content or len(content) > 8 * 1024 * 1024:
        raise ValueError('The rendered Image Meme image is invalid or too large')
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in {'PNG', 'JPEG', 'GIF'} or image.size != MEME_ARCHIVE_SIZE:
                raise ValueError('Rendered Image Meme images must be 800 × 600 PNG, JPEG or GIF')
            if image.format == 'GIF':
                image.seek(image.n_frames - 1)  # every frame must decode
                return content  # keep the animation byte for byte
            image.load()
            rendered = image.convert('RGBA' if 'A' in image.getbands() else 'RGB')
            output = io.BytesIO()
            rendered.save(output, format='PNG')
            return output.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The rendered Image Meme image is invalid') from error


def encode_facememe_archive(content, require_visible_text=True):
    if not isinstance(content, bytes) or not content or len(content) > 8 * 1024 * 1024:
        raise ValueError('The rendered Facememe image is invalid or too large')
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format != 'PNG' or image.size != MEME_ARCHIVE_SIZE:
                raise ValueError('Rendered Facememe images must be 800 × 600 PNG')
            image.load()
            rendered = image.convert('RGBA')
            alpha_min, alpha_max = rendered.getchannel('A').getextrema()
            if alpha_min == 255 or (
                require_visible_text and alpha_max == 0
            ):
                raise ValueError('Rendered Facememe images must contain visible text and transparency')
            output = io.BytesIO()
            rendered.save(output, format='PNG')
            return output.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The rendered Facememe image is invalid') from error


def compose_facememe_archive(content, template_path):
    try:
        with Image.open(io.BytesIO(content)) as transparent:
            foreground = transparent.convert('RGBA')
        with Image.open(template_path) as template:
            if template.format != 'PNG':
                raise ValueError('The Facememe template must be a PNG')
            background = template.convert('RGBA').resize(
                MEME_ARCHIVE_SIZE,
                Image.Resampling.BILINEAR,
            )
        background.alpha_composite(foreground)
        output = io.BytesIO()
        background.save(output, format='PNG')
        return output.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('The Facememe template could not be composited') from error


def store_imagememe_base_image(prepared, request_id, base_dir):
    filename = f'{_request_id_hex(request_id)}.{prepared.extension}'
    base_dir = _ensure_directory(Path(base_dir))
    return _create_managed_file(base_dir / filename, prepared.content)


def store_historical_imagememe_source(content, source_id, extension, base_dir):
    extension = extension.lower().lstrip('.')
    if extension not in set(_ARCHIVE_IMAGE_MIME_EXTENSIONS.values()):
        raise ValueError('The historical image extension is not supported')
    if not isinstance(source_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', source_id):
        raise ValueError('A valid historical Image Meme source ID is required')
    filename = f'{source_id}.{extension}'
    base_dir = _ensure_directory(Path(base_dir))
    _create_managed_file(base_dir / filename, content)
    return filename


def store_imagememe_archive_image(image_bytes, archive_id, archive_dir, filename=None):
    if not isinstance(archive_id, str) or not _ARCHIVE_ID.fullmatch(archive_id):
        raise ValueError('A valid Image Meme archive ID is required')
    if filename is None:
        filename = f'{archive_id}.png'
    elif not re.fullmatch(
        r'(?:[0-9a-f]{64}|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}_[0-9]{2}_[0-9]{2}(?:\.[0-9]{1,6})?(?:[+-][0-9]{2}_[0-9]{2})?(?:_[A-Za-z0-9_-]+)?)\.(?:png|gif)',
        filename,
    ):
        raise ValueError('A valid Image Meme archive filename is required')
    archive_dir = _ensure_directory(Path(archive_dir))
    return _create_managed_file(archive_dir / filename, image_bytes)


def store_facememe_archive_image(image_bytes, archive_id, archive_dir, suffix='', filename=None):
    if not isinstance(archive_id, str) or not _ARCHIVE_ID.fullmatch(archive_id):
        raise ValueError('A valid Facememe archive ID is required')
    if suffix not in ('', '_face'):
        raise ValueError('A valid Facememe archive suffix is required')
    if filename is None:
        filename = f'{archive_id}{suffix}.png'
    elif not re.fullmatch(
        r'(?:[0-9a-f]{64}|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}_[0-9]{2}_[0-9]{2}(?:\.[0-9]{1,6})?(?:[+-][0-9]{2}_[0-9]{2})?(?:_[A-Za-z0-9_-]+)?(?:_face)?)\.png',
        filename,
    ):
        raise ValueError('A valid Facememe archive filename is required')
    archive_dir = _ensure_directory(Path(archive_dir))
    return _create_managed_file(archive_dir / filename, image_bytes)


def remove_active_imagememe_image(request_id, public_dir):
    base_dir = Path(public_dir).absolute() / 'img' / 'meme' / 'imagememe' / 'base'
    if base_dir.exists() and base_dir.resolve() != base_dir:
        raise ValueError('The Image Meme base directory must not be a symbolic link')
    for extension in ('jpg', 'gif'):
        path = base_dir / f'{_request_id_hex(request_id)}.{extension}'
        if path.is_symlink():
            raise ValueError('A Image Meme base path is not a regular file')
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def is_managed_active_imagememe_image(image, request_id):
    request_paths = [
        f'/base/{_request_id_hex(request_id)}.{extension}' for extension in ('jpg', 'gif')
    ]
    return image in {
        f'{prefix}{request_path}'
        for request_path in request_paths
        for prefix in ('/img/meme/imagememe', '/img/meme/normalmeme')
    }
