import os
import re
import stat
import zipfile


_ARCHIVE_EXTENSIONS = ('.png', '.gif')
_TIMESTAMP = re.compile(r'^(\d{4}-\d{2}-\d{2}T\d{2}_\d{2}_\d{2}\.\d{3})')


def archive_files(directory, kind):
    with os.scandir(directory) as entries:
        names = [
            entry.name for entry in entries
            if entry.name.lower().endswith(_ARCHIVE_EXTENSIONS)
            and (kind != 'facememe' or entry.name.endswith('_face.png'))
            and entry.is_file(follow_symlinks=False)
        ]
    dated = [name for name in names if _TIMESTAMP.match(name)]
    undated = [name for name in names if not _TIMESTAMP.match(name)]
    return sorted(dated, reverse=True) + sorted(undated)


def open_archive_file(directory, name):
    if not name or os.path.basename(name) != name or not name.lower().endswith(_ARCHIVE_EXTENSIONS):
        raise ValueError('Invalid archive filename')
    flags = os.O_RDONLY | os.O_NOFOLLOW
    descriptor = os.open(os.path.join(directory, name), flags)
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise ValueError('Archive entry is not a regular file')
    return os.fdopen(descriptor, 'rb')


def archive_thumbnail_name(name):
    if not isinstance(name, str) or not name or os.path.basename(name) != name or not name.endswith(_ARCHIVE_EXTENSIONS):
        raise ValueError('Invalid archive filename')
    return name[:-4] + '.webp'


def open_archive_thumbnail(directory, name):
    thumbnail_name = archive_thumbnail_name(name)
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory_fd = os.open(os.path.join(directory, 'thumbnail'), flags | os.O_DIRECTORY)
    try:
        descriptor = os.open(thumbnail_name, flags, dir_fd=directory_fd)
    finally:
        os.close(directory_fd)
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise ValueError('Archive thumbnail is not a regular file')
    return os.fdopen(descriptor, 'rb')


def remove_archive_files(directory, names, thumbnail_name, base_dir=None, base_names=()):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    directory_fd = os.open(directory, flags)
    thumbnail_fd = None
    base_fd = None
    try:
        try:
            thumbnail_fd = os.open('thumbnail', flags, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
        files = [(directory_fd, name) for name in names]
        if thumbnail_fd is not None:
            files.append((thumbnail_fd, archive_thumbnail_name(thumbnail_name)))
        if base_dir is not None and base_names:
            try:
                base_fd = os.open(base_dir, flags)
            except FileNotFoundError:
                pass
            if base_fd is not None:
                files.extend((base_fd, name) for name in base_names)
        existing = []
        for parent, name in files:
            if not isinstance(name, str) or not name or os.path.basename(name) != name:
                raise ValueError('Invalid archive filename')
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('Archive entry is not a regular file')
            existing.append((parent, name))
        for parent, name in existing:
            os.unlink(name, dir_fd=parent)
        return bool(existing)
    finally:
        if base_fd is not None:
            os.close(base_fd)
        if thumbnail_fd is not None:
            os.close(thumbnail_fd)
        os.close(directory_fd)


def clear_archive_files(directory, names, primary_name):
    """Remove generated archive images and their thumbnails only.

    Thumbnails are removed first and the primary image last, so a failure part
    way through leaves the primary image listed and the clear can be retried.
    """
    if primary_name not in names:
        raise ValueError('Invalid archive filename')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    directory_fd = os.open(directory, flags)
    thumbnail_fd = None
    try:
        try:
            thumbnail_fd = os.open('thumbnail', flags, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
        ordered = [name for name in names if name != primary_name] + [primary_name]
        files = []
        if thumbnail_fd is not None:
            files.extend((thumbnail_fd, archive_thumbnail_name(name)) for name in ordered)
        files.extend((directory_fd, name) for name in ordered)
        existing = []
        for parent, name in files:
            if not isinstance(name, str) or not name or os.path.basename(name) != name:
                raise ValueError('Invalid archive filename')
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('Archive entry is not a regular file')
            existing.append((parent, name))
        for parent, name in existing:
            os.unlink(name, dir_fd=parent)
        return bool(existing)
    finally:
        if thumbnail_fd is not None:
            os.close(thumbnail_fd)
        os.close(directory_fd)


class _ZipSink:
    def __init__(self):
        self.chunks = []
        self.position = 0

    def write(self, data):
        self.chunks.append(data)
        self.position += len(data)
        return len(data)

    def tell(self):
        return self.position

    def flush(self):
        pass

    def drain(self):
        chunks, self.chunks = self.chunks, []
        return chunks


def stream_archive_zip(directory, names):
    sink = _ZipSink()
    with zipfile.ZipFile(sink, mode='w', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for name in names:
            with open_archive_file(directory, name) as source, archive.open(name, 'w', force_zip64=True) as target:
                yield from sink.drain()
                while True:
                    chunk = source.read(64 * 1024)
                    if not chunk:
                        break
                    target.write(chunk)
                    yield from sink.drain()
            yield from sink.drain()
    yield from sink.drain()
