from pymongo import MongoClient
from pymongo.errors import CollectionInvalid, DuplicateKeyError, PyMongoError
import logging
import os
import uuid

logging.basicConfig(level=logging.INFO)

APPLICATION_COLLECTIONS = (
    'facememe',
    'imagememe',
    'ttsmeme',
    'chat',
    'users',
    'ranks',
    'permissions',
    'settings',
    'pricing',
    'point_transactions',
    'sound_actions',
    'sounds',
    'emojis',
    'themes',
    'asset_ownership',
    'shop_purchases',
    'button_actions',
    'sound_favorites',
    'badges',
    'running_meme_assets',
    'running_memes',
)
CORE_COLLECTIONS = APPLICATION_COLLECTIONS + (
    'chat_events',
    'meme_archives',
    'activity_events',
    'stream_sessions',
    'user_achievements',
    'achievement_tiers',
    'achievements',
)
OPTIONAL_OBS_COLLECTIONS = (
    'obs_reward_jobs',
    'obs_videos',
    'obs_filter_presets',
    'obs_jumpscare_presets',
)
_mongo_clients = {}


def get_database():
    connection_string_file = os.getenv('ATS_MONGODB_URI_FILE')
    if connection_string_file:
        try:
            with open(connection_string_file, encoding='utf-8') as uri_file:
                connection_string = uri_file.read().strip()
        except OSError as error:
            raise RuntimeError(
                'Could not read MongoDB connection URI file '
                f'({type(error).__name__}); check ATS_MONGODB_URI_FILE.'
            ) from None
    else:
        connection_string = os.getenv(
            'ATS_MONGODB_URI',
            'mongodb://127.0.0.1:27017/',
        )
    database_name = os.getenv('ATS_MONGODB_DATABASE', 'annoythestreamer')
    if not connection_string.strip() or not database_name.strip():
        raise RuntimeError(
            'MongoDB connection URI and ATS_MONGODB_DATABASE must not be empty.'
        )

    try:
        client = _mongo_clients.get(connection_string)
        if client is None:
            client = MongoClient(connection_string)
            _mongo_clients[connection_string] = client
    except PyMongoError as error:
        raise RuntimeError(
            f'Invalid MongoDB connection configuration ({type(error).__name__}). '
            'Check ATS_MONGODB_URI.'
        ) from None
    return client[database_name]


def migrate_legacy_imagememe_collection(database):
    collection_names = set(database.list_collection_names())
    has_legacy_collection = 'normalmeme' in collection_names
    has_imagememe_collection = 'imagememe' in collection_names
    if has_legacy_collection and has_imagememe_collection:
        raise RuntimeError(
            "Both 'normalmeme' and 'imagememe' collections exist; "
            "refusing to overwrite or merge either collection."
        )
    if has_legacy_collection:
        database['normalmeme'].rename('imagememe')


def get_collections(database=None):
    if database is None:
        database = get_database()
    return tuple(database[name] for name in APPLICATION_COLLECTIONS)


def _ensure_collections_exist(database, collection_names):
    existing_names = set(database.list_collection_names())
    created = set()
    for name in collection_names:
        if name in existing_names:
            continue
        try:
            database.create_collection(name)
        except CollectionInvalid:
            if name not in database.list_collection_names():
                raise
        existing_names.add(name)
        created.add(name)
    return created


def _seed_achievements(database):
    # Imports achievements_catalog.json (and default tier rewards). Only missing ids are
    # inserted, so admin edits survive; achievements added to the JSON later are picked up.
    import achievements as achievements_module

    achievements_module.seed_tiers(database['achievement_tiers'])
    added = achievements_module.seed_definitions(database['achievements'], database['settings'])
    if added:
        logging.info('Imported %s achievements from achievements_catalog.json', added)


def _initialize_core_indexes(database):
    (
        colfacememe,
        colimagememe,
        colttsmeme,
        colchat,
        colusers,
        colranks,
        colpermissions,
        colsettings,
        colpricing,
        colpointtransactions,
        colsoundactions,
        colsounds,
        colemojis,
        colthemes,
        colassetownership,
        colshoppurchases,
        colbuttonactions,
        colsoundfavorites,
        colbadges,
        colrunningmemeassets,
        colrunningmemes,
    ) = get_collections(database)
    colchatevents = database['chat_events']
    colmemearchives = database['meme_archives']

    colmemearchives.create_index(
        [('user_id', 1), ('source_request_id', 1), ('kind', 1)],
        unique=True,
        partialFilterExpression={'source_request_id': {'$type': 'string'}},
    )
    colusers.create_index('username', unique=True)
    colusers.create_index(
        'first_account_admin',
        unique=True,
        partialFilterExpression={'first_account_admin': True},
    )
    colranks.create_index('rank', unique=True)
    colpermissions.create_index('rank_id', unique=True)
    colsounds.create_index('name', unique=True)
    colsounds.create_index('file', unique=True)
    colemojis.create_index('name', unique=True)
    colemojis.create_index('file', unique=True)
    colbadges.create_index('name_key', unique=True)
    colbadges.create_index('file', unique=True)
    colthemes.create_index('name_key', unique=True)
    colrunningmemeassets.create_index('filename', unique=True)
    colrunningmemeassets.create_index(
        'content_sha256',
        unique=True,
        partialFilterExpression={'content_sha256': {'$type': 'string'}},
    )
    colrunningmemes.create_index('name_key', unique=True)
    colrunningmemes.create_index('asset_id', unique=True)
    for asset_collection in (colsounds, colemojis):
        asset_collection.create_index(
            [('proposal_user_id', 1), ('proposal_request_id', 1)],
            unique=True,
            sparse=True,
        )
    colassetownership.create_index(
        [('user_id', 1), ('asset_type', 1), ('asset_id', 1)],
        unique=True,
    )
    colshoppurchases.create_index(
        [('user_id', 1), ('asset_type', 1), ('asset_id', 1)],
        unique=True,
    )
    colsoundfavorites.update_many(
        {'asset_type': {'$exists': False}},
        {'$set': {'asset_type': 'sound'}},
    )
    if 'user_id_1_asset_id_1' in colsoundfavorites.index_information():
        colsoundfavorites.drop_index('user_id_1_asset_id_1')
    colsoundfavorites.create_index(
        [('user_id', 1), ('asset_type', 1), ('asset_id', 1)],
        unique=True,
    )
    colsoundfavorites.create_index(
        [('user_id', 1), ('created_at', 1), ('_id', 1)],
    )
    colshoppurchases.create_index(
        [('user_id', 1), ('request_id', 1)],
        unique=True,
        partialFilterExpression={'request_id': {'$type': 'string'}},
    )
    colbuttonactions.create_index(
        [('user_id', 1), ('request_id', 1)],
        unique=True,
    )
    colchat.create_index(
        'activity_id',
        unique=True,
        sparse=True,
    )
    for action_collection in (
        colfacememe,
        colimagememe,
        colttsmeme,
        colsoundactions,
    ):
        action_collection.create_index(
            [('user_id', 1), ('request_id', 1)],
            unique=True,
            partialFilterExpression={'request_id': {'$type': 'string'}},
        )
    colpointtransactions.create_index(
        [('user_id', 1), ('request_id', 1)],
        unique=True,
        partialFilterExpression={'request_id': {'$type': 'string'}},
    )
    database['activity_events'].create_index(
        [('user_id', 1), ('request_id', 1)],
        unique=True,
    )
    database['activity_events'].create_index([('user_id', 1), ('kind', 1)])
    database['stream_sessions'].create_index('started_at', unique=True)
    database['user_achievements'].create_index(
        [('user_id', 1), ('achievement_id', 1)],
        unique=True,
    )
    database['user_achievements'].create_index([('user_id', 1), ('notified_at', 1)])
    database['achievements'].create_index('order')
    colchatevents.create_index('active_bet_key', unique=True, sparse=True)
    colchatevents.create_index([('status', 1), ('expires_at', 1)])
    colchat.create_index(
        [('chat_event_id', 1), ('chat_event_log_type', 1)],
        unique=True,
        partialFilterExpression={'chat_event_id': {'$type': 'objectId'}},
    )


def initialize_database(database=None):
    if database is None:
        database = get_database()
    try:
        database.client.admin.command('ping')
        migrate_legacy_imagememe_collection(database)
        _ensure_collections_exist(database, CORE_COLLECTIONS)
        _initialize_core_indexes(database)
        _seed_achievements(database)
    except PyMongoError as error:
        raise RuntimeError(
            f'MongoDB bootstrap failed for database {database.name} '
            f'({type(error).__name__}); check availability, permissions, and '
            'existing data/index compatibility.'
        ) from None
    return database


def initialize_optional_collections(database=None):
    if database is None:
        database = get_database()
    try:
        _ensure_collections_exist(database, OPTIONAL_OBS_COLLECTIONS)
        database['obs_videos'].create_index('slug', unique=True)
        database['obs_videos'].create_index('created_at')
        database['obs_filter_presets'].create_index('name', unique=True)
        database['obs_jumpscare_presets'].create_index('name', unique=True)
        database['obs_jumpscare_presets'].create_index(
            'name_key',
            unique=True,
            partialFilterExpression={'name_key': {'$type': 'string'}},
        )
        database['obs_reward_jobs'].create_index(
            [('user_id', 1), ('request_id', 1)],
            unique=True,
        )
        database['obs_reward_jobs'].create_index(
            [('execution_state', 1), ('timestamp', 1)],
        )
    except PyMongoError as error:
        raise RuntimeError(
            f'Optional OBS MongoDB initialization failed '
            f'({type(error).__name__}).'
        ) from None


_database = get_database()
(
    colfacememe,
    colimagememe,
    colttsmeme,
    colchat,
    colusers,
    colranks,
    colpermissions,
    colsettings,
    colpricing,
    colpointtransactions,
    colsoundactions,
    colsounds,
    colemojis,
    colthemes,
    colassetownership,
    colshoppurchases,
    colbuttonactions,
    colsoundfavorites,
    colbadges,
    colrunningmemeassets,
    colrunningmemes,
) = get_collections(_database)
colchatevents = _database['chat_events']
colmemearchives = _database['meme_archives']
colactivityevents = _database['activity_events']
colstreamoverlays = _database['stream_overlays']
colstreamoverlayframes = _database['stream_overlay_frames']
colstreamsessions = _database['stream_sessions']
coluserachievements = _database['user_achievements']
colachievementtiers = _database['achievement_tiers']
colobsrewardjobs = _database['obs_reward_jobs']
colobsvideos = _database['obs_videos']
colobsfilterpresets = _database['obs_filter_presets']
colobsjumpscarepresets = _database['obs_jumpscare_presets']


def migrate_legacy_sound_actions():
    for action in colpointtransactions.find({
        'action_type': 'soundmeme',
        'file': {'$exists': True},
        'source_request_id': {'$exists': False},
    }):
        user_id = action.get('user_id')
        request_id = action.get('request_id')
        if user_id is None or not isinstance(request_id, str):
            logging.error("Skipping legacy sound action without user or request reference")
            continue

        try:
            existing = colsoundactions.find_one({
                'user_id': user_id,
                'request_id': request_id,
            })
            if not existing:
                try:
                    colsoundactions.insert_one(action)
                except DuplicateKeyError:
                    existing = colsoundactions.find_one({
                        'user_id': user_id,
                        'request_id': request_id,
                    })
                    if not existing:
                        raise

            cost = action.get('point_cost', 0)
            if action.get('charged') and cost:
                charge_id = str(uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"paid-action:{user_id}:{request_id}",
                ))
                colpointtransactions.update_one(
                    {'user_id': user_id, 'request_id': charge_id},
                    {'$setOnInsert': {
                        'user_id': user_id,
                        'request_id': charge_id,
                        'action_type': 'soundmeme',
                        'amount': -cost,
                        'source_request_id': request_id,
                        'state': 'applied',
                        'timestamp': action.get('timestamp'),
                    }},
                    upsert=True,
                )
                refund_applied = (
                    action.get('refund_status') == 'refunded'
                    or colusers.find_one(
                        {'_id': user_id, 'refunded_action_ids': request_id},
                        {'_id': 1},
                    ) is not None
                )
                if refund_applied:
                    refund_id = str(uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"paid-action-refund:{user_id}:{request_id}",
                    ))
                    colpointtransactions.update_one(
                        {'user_id': user_id, 'request_id': refund_id},
                        {'$setOnInsert': {
                            'user_id': user_id,
                            'request_id': refund_id,
                            'action_type': 'action_refund',
                            'amount': cost,
                            'source_request_id': request_id,
                            'state': 'applied',
                        }},
                        upsert=True,
                    )

            colpointtransactions.delete_one({
                '_id': action['_id'],
                'user_id': user_id,
                'request_id': request_id,
            })
        except Exception:
            logging.exception("Could not migrate a legacy sound action")


# Insert functions
def addfacememe(**kwargs):
    try:
        colfacememe.insert_one(kwargs)
    except Exception as e:
        logging.error(f"Error writing Face Meme: {e}")

def addimagememe(**kwargs):
    try:
        colimagememe.insert_one(kwargs)
    except Exception as e:
        logging.error(f"Error writing Image Meme: {e}")

def addttsmeme(**kwargs):
    colttsmeme.insert_one(kwargs)

def lastfacememe():
    try:
        meme = colfacememe.find_one(
            {'done': False},
            {'_id': 1, 'user': 1, 'toptext': 1, 'bottomtext': 1, 'timestamp': 1},
            sort=[('_id', -1)],
        )
        if meme: meme['_id'] = str(meme['_id'])
        return meme
    except Exception as e:
        logging.error(f"Error fetching last facememe: {e}")
        return None

def lastimagememe():
    try:
        meme = colimagememe.find_one(
            {'done': False},
            {'_id': 1, 'user': 1, 'image': 1, 'toptext': 1, 'bottomtext': 1, 'timestamp': 1},
            sort=[('_id', -1)],
        )
        if meme: meme['_id'] = str(meme['_id'])
        return meme
    except Exception as e:
        logging.error(f"Error fetching last Image Meme: {e}")
        return None

def refresh_collections():
    global colfacememe, colimagememe, colttsmeme, colchat, colusers, colranks, colpermissions, colsettings, colpricing, colpointtransactions, colsoundactions, colsounds, colemojis, colthemes, colassetownership, colshoppurchases, colbuttonactions, colsoundfavorites
    (
        colfacememe,
        colimagememe,
        colttsmeme,
        colchat,
        colusers,
        colranks,
        colpermissions,
        colsettings,
        colpricing,
        colpointtransactions,
        colsoundactions,
        colsounds,
        colemojis,
        colthemes,
        colassetownership,
        colshoppurchases,
        colbuttonactions,
        colsoundfavorites,
    ) = get_collections()
    print("Collections refreshed")