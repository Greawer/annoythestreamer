"""Re-render the Image Meme (or, with --kind facememe, Face Meme) archive on the server.

Run inside the backend container:

    python backend/rerender_imagememe_archives.py --dry-run     # only count
    python backend/rerender_imagememe_archives.py --limit 1     # clear + backfill one image
    python backend/rerender_imagememe_archives.py               # everything

It does exactly what the admin console does, through the same code paths:

1. "Clear" every Image Meme archive image (generated image + thumbnail only; the
   base picture, database records and point accounting stay), then
2. "Backfill" (``/admin/meme-archives/backfill/next``), which renders each cleared
   meme on the server with the current fonts. Animated bases become GIFs.

Nothing is deleted from the base-image folder or from the database.
"""
import argparse
import logging
import sys

import client
from flask import Flask
from flask_socketio import SocketIO

client.initialize_database()
import routes  # noqa: E402  (needs the database initialised first)


def build_client():
    app = Flask(__name__)
    app.secret_key = 'rerender-imagememe-archives'
    socketio = SocketIO(app)
    routes.registerroutes(app, socketio)
    admin = next(
        (
            user for user in routes.colusers.find({})
            if routes.has_permission(user, 'admin_console')
        ),
        None,
    )
    if admin is None:
        raise SystemExit('No user with the admin_console permission was found')
    test_client = app.test_client()
    with test_client.session_transaction() as session:
        session['user_id'] = str(admin['_id'])
        session['admin_user_id'] = str(admin['_id'])
    return test_client


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kind', choices=('imagememe', 'facememe'), default='imagememe')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--limit', type=int, default=0, help='only handle this many images')
    arguments = parser.parse_args()
    logging.getLogger().setLevel(logging.ERROR)

    kind = arguments.kind
    directory = routes.IMAGEMEME_ARCHIVE_DIR if kind == 'imagememe' else routes.FACEMEME_ARCHIVE_DIR
    backfill_kind = 'normalmeme' if kind == 'imagememe' else 'facemememe'
    names = routes.archive_files(directory, kind)
    if arguments.limit:
        names = names[:arguments.limit]
    print(f'{len(names)} {kind} archive images')
    if arguments.dry_run:
        return 0

    web = build_client()
    cleared = failed = 0
    for name in names:
        response = web.post(f'/archive/{kind}/files/{name}/clear')
        if response.status_code == 200:
            cleared += 1
        else:
            failed += 1
            print('clear failed', name, response.status_code, response.get_json(silent=True))
    print(f'cleared {cleared}, failed {failed}')

    rendered = skipped = errors = 0
    cursor = ''
    while True:
        response = web.get(f'/admin/meme-archives/backfill/next?kind={backfill_kind}&after={cursor}')
        data = response.get_json(silent=True) or {}
        if response.status_code != 200:
            print('backfill error', response.status_code, data)
            errors += 1
            break
        skipped += int(data.get('skipped') or 0)
        item = data.get('item')
        if item:
            if backfill_kind == 'facemememe' and item.get('id') and not item.get('error') and not item.get('skipped'):
                saved = web.post('/admin/meme-archives/backfill/save', data={'kind': backfill_kind, 'action_id': item['id']})
                if saved.status_code in (200, 201):
                    rendered += 1
                else:
                    errors += 1
                    print('save failed', item['id'], saved.status_code, saved.get_json(silent=True))
            elif item.get('rendered'):
                rendered += 1
                if rendered % 25 == 0:
                    print(f'  rendered {rendered}')
            elif item.get('error'):
                errors += 1
                print('item error', item)
        if data.get('done'):
            break
        new_cursor = data.get('cursor')
        if not isinstance(new_cursor, str) or new_cursor == cursor:
            print('cursor did not advance', cursor, new_cursor)
            errors += 1
            break
        cursor = new_cursor
        if arguments.limit and rendered >= arguments.limit:
            break
    print(f'rendered {rendered}, skipped {skipped}, errors {errors}')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
